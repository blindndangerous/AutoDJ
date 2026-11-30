import { createCollectionTable } from "./collection-table.js";
import { confirmAction } from "./confirm-dialog.js";
import { failureText, captureAuthenticatedRequestEpoch, isAuthenticatedRequestCurrent, withDisabled } from "./api-client.js";
import { clearFieldError, clearFormErrors, showFieldError } from "./dom-helpers.js";
import { stationEpoch } from "./stations.js";
import { registerSettingsGroup } from "./settings-drafts.js";

const root = (slug) => slug === "default" ? "/api" : `/api/stations/${encodeURIComponent(slug)}`;

export function installRelaySettings({ doc, request, post, remove, announce, slug = "default" }) {
  const id = (name) => doc.getElementById(`stream-${name}`);
  const rows = id("relay-rows");
  const form = id("relay-form");
  const formError = id("relay-form-error");
  const metadata = [id("station-genre"), id("station-description"), id("station-url")];
  const metadataKeys = ["genre", "description", "url"];
  metadata.forEach((control, index) => {
    const key = metadataKeys[index];
    registerSettingsGroup({
      panel: doc.getElementById("spanel-stream"),
      group: "stream",
      controls: [control],
      read: () => ({ [key]: control.value }),
      write: (body) => { if (body[key] != null) control.value = body[key]; },
    });
  });
  const table = createCollectionTable({
    host: rows, label: "Stream relays", hideCaption: true,
    columns: [
      { key: "name", label: "Relay", value: (relay) => relay.name },
      { key: "status", label: "Status and error", value: (relay) => {
        const status = statuses.get(relay.name) || relay;
        return [status.state || "off", status.error, status.title_error].filter(Boolean).join(" — ");
      } },
      { key: "enabled", label: "Enabled", value: (relay) => relay.enabled ? "Enabled" : "Disabled", toggle: {
        checked: (relay) => Boolean(relay.enabled), label: (relay) => `${relay.enabled ? "Disable" : "Enable"} relay ${relay.name}`,
        run: (relay, enabled) => save({ ...relay, is_edit: true, password: null, enabled }),
      } },
    ],
    keyOf: (relay) => relay.name, nameOf: (relay) => relay.name,
    actions: (relay) => [
      { id: "edit", label: "Edit", primary: true, run: (button, origin) => showForm(relay, origin || button) },
      { id: "remove", label: "Remove", run: (button, origin) => void removeRelay(relay, origin || button) },
    ], fallback: id("relay-add"), status: doc.getElementById("settings-status"), emptyText: "No stream relays yet.",
  });
  table.table.id = "stream-relay-table";
  rows.id = "stream-relay-collection";
  table.body.id = "stream-relay-rows";
  let relays = [];
  let statuses = new Map();
  let editing = null;
  let returnFocus = null;
  let available = false;
  let generation = 0;
  let saving = false;
  let formSaveId = 0;
  let pending = new AbortController();
  function validationError(error) {
    const named = ["name", "type", "host", "port", "password", "mount", "user", "stream_id", "bitrate", "reconnect_seconds"].includes(error.field)
      ? error.field.replaceAll("_", "-") : null;
    const key = named || (error.message.toLowerCase().includes("password") ? "password"
      : error.message.toLowerCase().includes("host") ? "host"
      : error.message.toLowerCase().includes("port") ? "port"
      : error.message.toLowerCase().includes("mount") ? "mount"
      : error.message.toLowerCase().includes("user") ? "user"
      : error.message.toLowerCase().includes("stream_id") ? "stream-id"
      : error.message.toLowerCase().includes("bitrate") ? "bitrate"
      : error.message.toLowerCase().includes("reconnect_seconds") ? "reconnect-seconds"
      : error.message.toLowerCase().includes("type") ? "type" : "name");
    clearFormErrors(form, formError);
    showFieldError(id(`relay-${key}`), error.message, formError, doc.getElementById("settings-status"));
  }

  function values() {
    return {
      name: id("relay-name").value.trim(), type: id("relay-type").value,
      host: id("relay-host").value.trim(), port: Number(id("relay-port").value),
      password: id("relay-password").value || null,
      mount: id("relay-type").value === "icecast" ? id("relay-mount").value.trim() : null,
      user: id("relay-type").value === "icecast" ? id("relay-user").value.trim() : null,
      stream_id: id("relay-type").value === "shoutcast2" ? Number(id("relay-stream-id").value) : null,
      bitrate: id("relay-bitrate").value ? Number(id("relay-bitrate").value) : null,
      reconnect_seconds: Number(id("relay-reconnect-seconds").value),
      public: id("relay-public").checked, enabled: id("relay-enabled").checked,
    };
  }

  function showForm(relay = null, opener = null) {
    if (saving) return;
    clearFormErrors(form, formError);
    editing = relay?.name ?? null;
    id("relay-form-title").textContent = relay ? `Edit ${relay.name}` : "Add relay";
    id("relay-name").value = relay?.name || "";
    id("relay-name").readOnly = Boolean(relay);
    id("relay-type").value = relay?.type || "icecast";
    id("relay-host").value = relay?.host || "";
    id("relay-port").value = relay?.port || 8000;
    id("relay-password").value = "";
    id("relay-password").readOnly = Boolean(relay?.password_managed);
    id("relay-password-help").textContent = relay?.password_managed
      ? "This password is managed by the server environment and cannot be changed here."
      : relay?.password_configured ? "A password is saved. Leave blank to keep it." : "Enter the relay source password.";
    id("relay-mount").value = relay?.mount || "/live";
    id("relay-user").value = relay?.user || "source";
    id("relay-stream-id").value = relay?.stream_id || 1;
    id("relay-bitrate").value = relay?.bitrate == null ? "" : String(relay.bitrate);
    id("relay-reconnect-seconds").value = relay?.reconnect_seconds ?? 10;
    id("relay-public").checked = Boolean(relay?.public);
    id("relay-enabled").checked = relay ? Boolean(relay.enabled) : true;
    updateType();
    form.hidden = false;
    returnFocus = opener?.closest("td") || id("relay-add");
    id("relay-name").focus();
  }

  function updateType() {
    const type = id("relay-type").value;
    id("relay-icecast").hidden = type !== "icecast";
    id("relay-shoutcast2").hidden = type !== "shoutcast2";
    id("relay-port").max = type === "icecast" ? "65535" : "65534";
  }

  function render() {
    table.update(relays);

  }

  async function refresh() {
    if (!available) return;
    const mine = ++generation;
    try {
      const result = await request(`${root(slug)}/stream/relays`);
      if (!available || mine !== generation) return;
      relays = Array.isArray(result.relays) ? result.relays : [];
      render();
    } catch (err) {
      if (available && mine === generation) announce(failureText("load relays", err), "error");
    }
  }

  // *fromForm*: the form's own Save; a row's Enable or Disable keeps focus
  // on that button.
  async function save(payload, fromForm = false) {
    if (fromForm && saving) return false;
    const saveId = fromForm ? ++formSaveId : null;
    const auth = captureAuthenticatedRequestEpoch();
    const station = stationEpoch();
    const current = () => isAuthenticatedRequestCurrent(auth) && stationEpoch() === station
      && (!fromForm || saveId === formSaveId);
    if (fromForm) saving = true;
    const onError = fromForm
      ? (error) => { if (current()) validationError(error); }
      : (error) => { if (current()) announce(error.message, "error"); };
    const signal = pending.signal;
    return withDisabled(fromForm ? form.querySelector('button[type="submit"]') : null, () =>
      withDisabled(fromForm ? form : null, async () => {
        try {
          const ok = await post(`${root(slug)}/stream/relays`, payload, form, { onError });
          if (!current()) return false;
          if (!ok) return false;
          if (fromForm) {
            form.hidden = true;
            id("relay-password").value = "";
          }
          await refresh();
          if (!current()) return false;
          if (fromForm) {
            (editing && returnFocus?.isConnected ? returnFocus : table.target(payload.name, "name") || id("relay-add")).focus();
          }
          announce("Relay settings saved.");
          return true;
        } finally {
          if (fromForm && saveId === formSaveId) saving = false;
        }
      }, { signal, pendingText: fromForm ? "Saving relay settings\u2026" : "",
        say: (message) => { if (current()) announce(message); } }), { signal });
  }

  async function removeRelay(relay, opener) {
    await confirmAction(doc, {
      opener,
      title: "Remove relay?", message: `Remove ${relay.name} and disconnect it?`,
      confirmLabel: "Remove relay",
      onConfirm: async () => {
        if (!await remove(`${root(slug)}/stream/relays/${encodeURIComponent(relay.name)}`)) return null;
        await refresh();
        announce(`Relay ${relay.name} removed.`);
        return id("relay-add");
      },
    });
  }

  id("relay-add").addEventListener("click", () => showForm());
  id("relay-cancel").addEventListener("click", () => {
    if (saving) return;
    form.hidden = true;
    (returnFocus?.isConnected ? returnFocus : id("relay-add")).focus();
  });
  id("relay-type").addEventListener("change", updateType);
  form.addEventListener("input", (event) => {
    if (event.target.getAttribute("aria-invalid") === "true") clearFieldError(event.target, formError);
  });
  // The form is novalidate (index.html says why), so its required fields
  // are checked here, the first missing one said and focused.
  function missingField(payload) {
    if (!payload.name) return { field: "name", message: "Enter a name for the relay." };
    if (!payload.host) return { field: "host", message: "Enter the relay server's host." };
    if (!Number.isInteger(payload.port) || payload.port < 1 || payload.port > 65535) {
      return { field: "port", message: "Enter a listener port from 1 to 65535." };
    }
    if (!Number.isInteger(payload.reconnect_seconds) || payload.reconnect_seconds < 1) {
      return { field: "reconnect_seconds", message: "Enter a reconnect interval of at least 1 whole second." };
    }
    return null;
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (saving) return;
    const payload = values();
    const missing = missingField(payload);
    if (missing) { validationError(missing); return; }
    payload.is_edit = editing !== null;
    if (editing && !payload.password) payload.password = null;
    await save(payload, true);
  });

  return {
    setAvailable(value) {
      available = Boolean(value);
      if (available) void refresh();
      else {
        generation++;
        formSaveId++;
        saving = false;
        pending.abort(); pending = new AbortController();
      }
    },
    applyStatuses(value) {
      statuses = new Map((Array.isArray(value) ? value : []).map((item) => [item.name, item]));
      render();
    },
    refresh,
    reset() {
      available = false; generation++; formSaveId++; saving = false;
      pending.abort(); pending = new AbortController();
      clearFormErrors(form, formError); statuses.clear(); relays = []; render(); form.hidden = true;
    },
  };
}
