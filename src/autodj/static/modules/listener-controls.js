import { registerSettingsGroup } from "./settings-drafts.js";
// Settings > Stream listener admission and ban controls.
import { failureText, requestJson } from "./api-client.js";
import { makeSay } from "./live-region.js";
import { clearFieldError, showFieldError } from "./dom-helpers.js";
import { createCollectionTable } from "./collection-table.js";

const FORMAT_NAMES = { aac: "AAC", opus: "Opus" };

export function createListenerControls(doc, status) {
  const list = doc.getElementById("listener-control-list");
  const bans = doc.getElementById("listener-ban-list");
  const heading = doc.getElementById("listener-control-title");
  const banHeading = doc.getElementById("listener-bans-title");
  const form = doc.getElementById("listener-ban-form");
  const address = doc.getElementById("listener-ban-address");
  let banError = doc.getElementById("listener-ban-error");
  if (!banError && address) {
    banError = doc.createElement("p");
    banError.id = "listener-ban-error";
    banError.className = "field-error";
    banError.hidden = true;
    address.after(banError);
  }
  const duration = doc.getElementById("listener-ban-duration");
  const note = doc.getElementById("listener-ban-note");
  const limit = doc.getElementById("stream-per-address");
  const limitDraft = registerSettingsGroup({ panel: limit?.closest('[id^="spanel-"]'), group: "stream", controls: [limit],
    read: () => ({ max_listeners_per_address: Number(limit.value) }),
    write: (value) => { if (value.max_listeners_per_address != null) limit.value = value.max_listeners_per_address; },
  });
  const listenersEmpty = doc.getElementById("listener-control-empty");
  const bansEmpty = doc.getElementById("listener-ban-empty");
  let revision = null;
  let loadedOnce = false;
  let failedSpoken = false;
  let requestSequence = 0;
  let active = false;
  let opener = null;
  let listeners = [];
  let blockedAddresses = [];

  const say = makeSay(status, { dwellMs: 6000 });

  function openBan(target, trigger) {
    opener = trigger;
    clearFieldError(address, banError);
    address.value = target;
    note.value = "";
    form.hidden = false;
    address.focus();
  }

  function renderListeners(items) {
    listeners = items;
    const counts = new Map();
    const sessions = new Map();
    for (const item of items) {
      const key = `${item.address}\0${item.player}`;
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    listenerTable.update(items.map((item) => {
      const name = `${item.address}, ${item.player}`;
      const key = `${item.address}\0${item.player}`;
      const connected = new Date(item.connected_at * 1000).toLocaleString();
      const timeKey = `${key}\0${connected}`;
      const session = (sessions.get(timeKey) || 0) + 1;
      sessions.set(timeKey, session);
      const sameTime = items.some((other) => other.id !== item.id
        && other.address === item.address && other.player === item.player
        && new Date(other.connected_at * 1000).toLocaleString() === connected);
      return { ...item, rowName: name + (counts.get(key) > 1 ? `, connected ${connected}` : "")
        + (sameTime ? `, session ${session}` : "") };
    }));
    listenersEmpty.hidden = items.length > 0;
  }

  async function disconnect(item) {
    try {
      await requestJson(`/api/stream/listeners/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      renderListeners(listeners.filter((listener) => listener.id !== item.id));
      say(`Disconnected listener ${item.address}`);
      await refresh();
    } catch (error) { say(failureText("disconnect listener", error), "error"); }
  }

  function renderBans(items) {
    blockedAddresses = items;
    banTable.update(items);
    bansEmpty.hidden = items.length > 0;
  }

  async function removeBan(item) {
    try {
      await requestJson(`/api/stream/bans?address=${encodeURIComponent(item.address)}`, { method: "DELETE" });
      renderBans(blockedAddresses.filter((ban) => ban.address !== item.address));
      say(`Removed ban for ${item.address}`);
      await refresh();
    } catch (error) { say(failureText("remove ban", error), "error"); }
  }

  const listenerTable = createCollectionTable({
    host: list, label: "Connected listeners", hideCaption: true, keyOf: (item) => item.id,
    nameOf: (item) => item.rowName, fallback: heading, status,
    emptyText: "No listeners connected.",
    columns: [{ key: "listener", label: "Listener", value: (item) => {
      const connected = new Date(item.connected_at * 1000).toLocaleString();
      // The AAC and Opus streams (#50) are named; the MP3 one is the usual stream.
      const format = FORMAT_NAMES[item.format] ? `, ${FORMAT_NAMES[item.format]}` : "";
      return `${item.address}, ${item.player}${format}, connected ${connected}.`;
    } }],
    actions: (item) => [
      { id: "disconnect", label: "Disconnect", run: () => void disconnect(item) },
      { id: "ban", label: "Ban", run: (button, origin) => openBan(item.address, origin || button.closest("td")) },
    ],
  });
  const banTable = createCollectionTable({
    host: bans, label: "Banned addresses", hideCaption: true, keyOf: (item) => item.address,
    nameOf: (item) => `ban ${item.address}`, fallback: banHeading, status, emptyText: "No bans.",
    columns: [{ key: "ban", label: "Ban", value: (item) => {
      const ending = item.expires_at ? `until ${new Date(item.expires_at * 1000).toLocaleString()}` : "until removed";
      return `${item.address}, ${ending}${item.note ? `, ${item.note}` : ""}.`;
    } }],
    actions: (item) => [{ id: "remove", label: "Remove ban", run: () => void removeBan(item) }],
  });

  async function refresh() {
    if (!active) return;
    const sequence = ++requestSequence;
    loadedOnce = true;
    try {
      const [people, blocked] = await Promise.all([
        requestJson("/api/stream/listeners"), requestJson("/api/stream/bans"),
      ]);
      if (!active || sequence !== requestSequence) return;
      revision = people.revision;
      failedSpoken = false;
      renderListeners(people.listeners);
      renderBans(blocked.bans);
      const password = doc.getElementById("listener-password-state");
      password.textContent = people.password_set ? "Listener password set." : "Listener password not set.";
      doc.getElementById("stream-url-desc").textContent = people.password_set
        ? "This stream requires HTTP Basic credentials. Add user:password to the URL in a player that supports it."
        : "Add this address to Sonos or any player as a radio station. Anyone who can reach AutoDJ can listen.";
      limitDraft.accept({ max_listeners_per_address: people.max_per_address });
    } catch (error) {
      if (!active || sequence !== requestSequence) return;
      if (!failedSpoken && error.name !== "AuthenticationRequiredError") {
        say(failureText("load listeners", error), "error");
        failedSpoken = true;
      }
    }
  }

  function apply(state) {
    active = Boolean(state?.stream_mode);
    if (!active) return;
    const hasRevision = Object.hasOwn(state, "stream_listener_revision");
    if (!loadedOnce || (hasRevision && revision !== state.stream_listener_revision)) {
      if (hasRevision) revision = state.stream_listener_revision;
      void refresh();
    }
  }

  function reset() {
    active = false;
    revision = null;
    loadedOnce = false;
    failedSpoken = false;
    requestSequence++;
    listenerTable.clear();
    banTable.clear();
    form.hidden = true;
  }

  doc.getElementById("listener-ban-cancel").addEventListener("click", () => {
    form.hidden = true;
    (opener?.isConnected ? opener : heading).focus();
  });
  doc.getElementById("listener-ban-new").addEventListener("click", (event) => {
    openBan("", event.currentTarget);
  });
  address.addEventListener("input", () => clearFieldError(address, banError));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const target = address.value.trim();
    // The form is novalidate (index.html says why): an empty address is
    // refused here, linked to the field and focused.
    if (!target) {
      showFieldError(address, "Enter an address or CIDR range to ban.", banError, status);
      return;
    }
    const chosen = duration.selectedOptions[0].textContent;
    try {
      await requestJson("/api/stream/bans", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ address: target, minutes: duration.value ? Number(duration.value) : null, note: note.value }),
      });
      form.hidden = true;
      banHeading.focus();
      say(duration.value ? `Banned ${target} for ${chosen}` : `Banned ${target} until removed`);
      await refresh();
    } catch (error) { say(failureText("ban address", error), "error"); }
  });

  return { apply, reset, refresh };
}
