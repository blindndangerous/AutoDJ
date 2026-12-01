// Settings > Global > Stations (#797): station management for this server.
//
// The table and the Start from choice come from the station list the page
// already keeps (stations.js), so they follow the switcher; render() is
// called whenever that list changes.  Each row is built once and its cells
// change in place, so focus stays where it is.  Start with the server and
// Start or Stop say their result once through #stations-status; Stop asks
// first, since it takes the station off the air.  Start from is AutoDJ defaults or a
// copy of a station; Also copy (clockwheels, schedule, carts) shows only
// for a copy.  The server checks everything again (POST /api/stations).
//
// A refused field gets aria-invalid, the error words linked to it, and
// focus, so the field and its error are read together once; nothing else
// says it.  An error that names no field is said once through
// #stations-status and shown above the form.  A created station is said
// through #stations-status, and focus moves to Switch to <name>, the next
// step: the station is created stopped, to be reviewed and then started.
// Switching moves focus to the Station button, which names the station.

import {
  captureAuthenticatedRequestEpoch, isAuthenticatedRequestCurrent, requestJson, withDisabled, failureText,
} from "./api-client.js";
import { confirmAction } from "./confirm-dialog.js";
import { closeDialog, openDialog } from "./dialog-guard.js";
import { clearAnnouncedStatus, makeSay } from "./live-region.js";
import { isOnAir, knownStations } from "./stations.js";
import { createCollectionTable } from "./collection-table.js";
import { onCardOpen } from "./card-state.js";
import {
  applyServerFieldError, clearFieldError, dialogReturnPlace, dialogStatusLine, showFieldError,
} from "./dom-helpers.js";

const SLUG_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;
const NAME_MAX = 80;
const FIELD_IDS = Object.freeze({
  source: "station-create-source",
  name: "station-create-name",
  slug: "station-create-slug",
});
const COPY_IDS = Object.freeze({
  copy_clockwheels: "station-create-clockwheels",
  copy_schedule: "station-create-schedule",
  copy_carts: "station-create-carts",
});

// A station ID made from a name: "Night Owl Radio" -> "night-owl-radio".
// Empty when nothing usable is left.
export function slugFromName(name) {
  const slug = String(name || "")
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 32)
    .replace(/-+$/, "");
  return SLUG_PATTERN.test(slug) ? slug : "";
}

// What is wrong with the form before it is sent, or null: {field, message}.
export function checkNewStation({ slug, name }, stations) {
  const trimmed = name.trim();
  if (!trimmed) return { field: "name", message: "Enter a name for the new station." };
  if (trimmed.length > NAME_MAX) {
    return { field: "name", message: `Use a name of up to ${NAME_MAX} characters.` };
  }
  const folded = trimmed.toLowerCase();
  const sameName = stations.find((station) => String(station.name).trim().toLowerCase() === folded);
  if (sameName) {
    return { field: "name", message: `${sameName.name} already has that name. Choose another name.` };
  }
  if (!SLUG_PATTERN.test(slug)) {
    return {
      field: "slug",
      message: "Use lower-case letters, digits and hyphens for the Station ID, up to 32, starting and ending with a letter or digit.",
    };
  }
  if (slug === "default" || stations.some((station) => station.slug === slug)) {
    return { field: "slug", message: `A station already has the ID ${slug}. Choose another ID.` };
  }
  return null;
}

// The Now playing and Listeners cells of a station's row.
export function stationCells(station) {
  if (!isOnAir(station)) return [station.state === "stopped" ? "Off air" : "Stopping", ""];
  return [station.title || "Nothing playing", String(station.listeners ?? 0)];
}

// "Created Night Owl Radio, off air. Copied saved settings and carts."
export function createdText(entry) {
  const copied = Array.isArray(entry.copied) ? entry.copied.filter(Boolean) : [];
  let text = `Created ${entry.name}, off air.`;
  if (copied.length === 1) text += ` Copied ${copied[0]}.`;
  else if (copied.length > 1) {
    text += ` Copied ${copied.slice(0, -1).join(", ")} and ${copied[copied.length - 1]}.`;
  }
  return text;
}

export function installStationCreator({
  doc = document,
  request = requestJson,
  stations = knownStations,
  onCreated = async () => {},
  onChanged = async () => {},
  onSwitch = async () => false,
} = {}) {
  const get = (id) => doc.getElementById(id);
  const panel = get("spanel-station-management");
  const status = get("stations-status");
  const host = get("stations-list");
  const form = get("station-create-form");
  const errorText = get("station-create-error");
  const source = get(FIELD_IDS.source);
  const nameInput = get(FIELD_IDS.name);
  const slugInput = get(FIELD_IDS.slug);
  const copies = get("station-create-copies");
  const autostart = get("station-create-autostart");
  const submit = get("station-create-submit");
  const done = get("station-create-done");
  const doneText = get("station-create-done-text");
  const switchButton = get("station-create-switch");
  if (!panel || !status || !host || !form || !errorText || !source || !nameInput || !slugInput
      || !copies || !autostart || !submit || !done || !doneText || !switchButton) {
    return { render: () => {} };
  }
  let createdSlug = null;
  get("stations-list-heading").tabIndex = -1;
  const say = makeSay(status, { dwellMs: 6000 });
  const stationRows = new Map();
  const table = createCollectionTable({
    host, label: "Stations on this server", hideCaption: true, status,
    fallback: get("stations-list-heading"), keyOf: (station) => station.slug,
    nameOf: (station) => station.name,
    columns: [
      { key: "station", label: "Station", value: (station) => station.archived ? `${station.name} (archived)` : station.name },
      { key: "playing", label: "Now playing", value: (station) => stationCells(station)[0] },
      { key: "listeners", label: "Listeners", value: (station) => stationCells(station)[1] },
      { key: "autostart", label: "Start with the server", control: {
        create() {
          const box = doc.createElement("input");
          box.type = "checkbox";
          box.addEventListener("change", () => editAutostart(box.closest("tr")));
          return box;
        },
        update(box, station) {
          const row = box.closest("tr");
          row.station = station;
          stationRows.set(station.slug, row);
          row.dataset.station = station.slug;
          row.autostartDraft ??= null;
          row.autostartBaseline = Boolean(station.autostart);
          if (row.autostartDraft === row.autostartBaseline) row.autostartDraft = null;
          box.checked = row.autostartDraft ?? row.autostartBaseline;
          box.disabled = Boolean(station.autostart_locked || station.archived || row.autostartSaving);
          box.setAttribute("aria-label", `Start ${station.name} with the server`);
        },
      } },
    ],
    actions: (station) => stationActions(station),
  });
  table.table.id = "stations-table";
  host.id = "stations-collection";
  table.body.id = "stations-list";
  const list = table.body;
  const deleteDialog = doc.createElement("dialog");
  deleteDialog.id = "station-delete-dialog";
  deleteDialog.className = "editor-dialog";
  const deleteTitle = doc.createElement("h1");
  deleteTitle.id = "station-delete-title";
  deleteDialog.setAttribute("aria-labelledby", deleteTitle.id);
  const deleteSummary = doc.createElement("p");
  deleteSummary.id = "station-delete-summary";
  const deleteExplanation = "Removes this station's configuration and history. Shared library folders must be resolved before deletion, regardless of the voice-recording choice.";
  deleteSummary.textContent = deleteExplanation;
  const deleteForm = doc.createElement("form");
  deleteForm.noValidate = true;
  deleteForm.setAttribute("role", "none");
  const deleteLabel = doc.createElement("label");
  const deleteText = doc.createElement("input");
  deleteText.type = "text";
  deleteText.autocomplete = "off";
  deleteLabel.append("Type DELETE to confirm: ", deleteText);
  const voiceLabel = doc.createElement("label");
  const deleteVoice = doc.createElement("input");
  deleteVoice.type = "checkbox";
  voiceLabel.append(deleteVoice, " Delete voice recordings");
  const deleteError = doc.createElement("p");
  deleteError.id = "station-delete-error";
  deleteError.className = "field-error";
  deleteError.hidden = true;
  const deleteActions = doc.createElement("div");
  deleteActions.className = "dialog-actions";
  const deleteButton = doc.createElement("button");
  deleteButton.type = "submit";
  deleteButton.textContent = "Confirm permanent deletion";
  const deleteCancel = doc.createElement("button");
  deleteCancel.type = "button";
  deleteCancel.textContent = "Cancel";
  deleteActions.append(deleteButton, deleteCancel);
  deleteForm.append(deleteLabel, voiceLabel, deleteError, deleteActions);
  deleteDialog.append(deleteTitle, deleteSummary, deleteForm);
  const deleteStatus = dialogStatusLine(deleteDialog, "station-delete-status");
  doc.body.append(deleteDialog);
  let deleteRow = null;
  let deleteOpener = null;
  let deleteEpoch = null;
  let deleteGeneration = 0;
  let deletePending = false;
  let deletePreviewReady = false;

  function finishDelete({ target = null } = {}) {
    const opener = deleteOpener?.isConnected ? deleteOpener : null;
    const place = dialogReturnPlace(deleteOpener);
    deleteGeneration += 1;
    deletePending = false;
    deleteDialog.removeAttribute("aria-busy");
    deleteButton.removeAttribute("aria-disabled");
    deleteButton.textContent = "Confirm permanent deletion";
    deleteCancel.removeAttribute("aria-disabled");
    closeDialog(deleteDialog, target ? { opener, target } : { opener, place });
    clearAnnouncedStatus(deleteStatus);
    deleteRow = null;
    deleteOpener = null;
    deleteEpoch = null;
  }

  function clearDeleteError() {
    clearFieldError(deleteText, deleteError);
    clearAnnouncedStatus(deleteStatus);
  }

  function showDeleteMessage(message) {
    deleteError.textContent = message;
    deleteError.hidden = false;
    deleteStatus.textContent = message;
  }

  async function openDelete(row, opener) {
    deleteRow = row;
    deleteOpener = opener;
    deleteEpoch = captureAuthenticatedRequestEpoch();
    deleteGeneration += 1;
    const mine = deleteGeneration;
    deletePreviewReady = false;
    deleteButton.setAttribute("aria-disabled", "true");
    deleteText.value = "";
    deleteVoice.checked = false;
    deleteSummary.textContent = deleteExplanation;
    clearDeleteError();
    deleteTitle.textContent = `Delete ${row.station.name} permanently?`;
    deleteText.setAttribute("autofocus", "");
    try {
      openDialog(deleteDialog, { home: deleteText });
    } finally {
      deleteText.removeAttribute("autofocus");
    }
    if (doc.activeElement !== deleteText) deleteText.focus();
    deleteStatus.textContent = "Checking shared library folders.";
    try {
      const preview = await request(`/api/stations/${encodeURIComponent(row.station.slug)}/delete-preview`);
      if (mine !== deleteGeneration || !deleteDialog.open || !isAuthenticatedRequestCurrent(deleteEpoch)) return;
      deletePreviewReady = preview.can_delete === true;
      if (deletePreviewReady) {
        deleteButton.removeAttribute("aria-disabled");
        clearAnnouncedStatus(deleteStatus);
      } else {
        const message = (preview.conflicts || []).join(" ") || "Shared folders prevent station deletion.";
        deleteSummary.textContent = message;
        showDeleteMessage(message);
      }
    } catch (errorValue) {
      if (mine === deleteGeneration && deleteDialog.open) {
        showDeleteMessage(failureText("check shared folders before deletion.", errorValue, ""));
      }
    }
  }

  deleteCancel.addEventListener("click", () => {
    if (!deletePending && deleteDialog.open) finishDelete();
  });
  deleteDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    if (!deletePending && deleteDialog.open) finishDelete();
  });
  deleteText.addEventListener("input", clearDeleteError);
  deleteForm.addEventListener("submit", (event) => {
    event.preventDefault();
    void deleteStation();
  });

  function syncAutostart() {
    table.update(stations(), { announceFocus: false });
  }

  function editAutostart(row) {
    const box = row.children[3].querySelector("input");
    row.autostartDraft = box.checked === row.autostartBaseline ? null : box.checked;
    syncAutostart(row);
  }

  function discardAutostart(row) {
    if (row.autostartSaving) return;
    row.autostartDraft = null;
    row.children[3].querySelector("input").checked = row.autostartBaseline;
    syncAutostart(row);
    say(`Discarded the Start with the server change for ${row.station.name}.`);
  }

  async function saveAutostart(row, control) {
    if (row.autostartSaving || row.autostartDraft === null) return;
    const station = row.station;
    const enabled = row.autostartDraft;
    const epoch = captureAuthenticatedRequestEpoch();
    const pending = {};
    row.autostartSaving = pending;
    syncAutostart(row);
    try {
      await withDisabled(control, () => request(`/api/stations/${encodeURIComponent(station.slug)}/autostart`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      }));
    } catch (errorValue) {
      if (isAuthenticatedRequestCurrent(epoch) && row.isConnected && row.station.slug === station.slug) {
        say(failureText(`save the Start with the server change for ${station.name}.`, errorValue, ""), "error");
      }
      return;
    } finally {
      if (row.autostartSaving === pending) {
        row.autostartSaving = null;
        syncAutostart(row);
      }
    }
    if (!isAuthenticatedRequestCurrent(epoch) || !row.isConnected || row.station.slug !== station.slug) return;
    row.autostartBaseline = enabled;
    row.autostartDraft = null;
    row.station.autostart = enabled;
    syncAutostart(row);
    say(enabled ? `${station.name} starts with the server.`
      : `${station.name} no longer starts with the server.`);
    await onChanged();
  }

  async function startOrStop(station, opener) {
    if (station.archived) return;
    const stop = isOnAir(station);
    if (stop && !await confirmAction(doc, {
      opener,
      title: `Stop ${station.name}?`,
      message: "It goes off the air and its listeners are disconnected.",
      confirmLabel: "Stop station",
    })) return;
    let entry;
    try {
      entry = await request(`/api/stations/${encodeURIComponent(station.slug)}/${stop ? "stop" : "start"}`,
        { method: "POST" });
    } catch (errorValue) {
      say(failureText(`${stop ? "stop" : "start"} ${station.name}.`, errorValue, ""), "error");
      return;
    }
    const warnings = Array.isArray(entry?.warnings) ? entry.warnings.join(" ") : "";
    say(`${stop ? "Stopped" : "Started"} ${station.name}.${warnings ? ` ${warnings}` : ""}`);
    await onChanged();
  }

  async function archiveStation(row, control, opener) {
    const station = row.station;
    const epoch = captureAuthenticatedRequestEpoch();
    if (!await confirmAction(doc, {
      opener,
      title: `Archive ${station.name}?`,
      message: "This stops the station and removes it from the station selector. Its settings, history and assets remain available to restore.",
      confirmLabel: "Archive station",
    })) return;
    if (!isAuthenticatedRequestCurrent(epoch) || !row.isConnected || row.station.slug !== station.slug) return;
    await withDisabled(control, async () => {
      try {
        await request(`/api/stations/${encodeURIComponent(station.slug)}/archive`, { method: "POST" });
        if (!isAuthenticatedRequestCurrent(epoch) || !row.isConnected || row.station.slug !== station.slug) return;
        say(`Archived ${station.name}.`);
        await onChanged(station, "archive");
      } catch (errorValue) {
        if (isAuthenticatedRequestCurrent(epoch) && row.isConnected && row.station.slug === station.slug) {
          say(failureText(`archive ${station.name}.`, errorValue, ""), "error");
        }
      }
    }, { keepEnabled: true });
  }

  async function restoreStation(row, control) {
    const station = row.station;
    const epoch = captureAuthenticatedRequestEpoch();
    await withDisabled(control, async () => {
      try {
        await request(`/api/stations/${encodeURIComponent(station.slug)}/restore`, { method: "POST" });
        if (!isAuthenticatedRequestCurrent(epoch) || !row.isConnected || row.station.slug !== station.slug) return;
        say(`Restored ${station.name}. It remains off air until you start it.`);
        await onChanged(station, "restore");
      } catch (errorValue) {
        if (isAuthenticatedRequestCurrent(epoch) && row.isConnected && row.station.slug === station.slug) {
          say(failureText(`restore ${station.name}.`, errorValue, ""), "error");
        }
      }
    }, { keepEnabled: true });
  }

  async function deleteStation() {
    const row = deleteRow;
    if (deletePending || !deleteDialog.open || !row) return;
    const station = row.station;
    if (deleteText.value !== "DELETE") {
      showFieldError(
        deleteText,
        "Type DELETE exactly to confirm permanent deletion.",
        deleteError,
        deleteStatus,
      );
      return;
    }
    if (!deletePreviewReady) return;
    const epoch = deleteEpoch;
    if (!isAuthenticatedRequestCurrent(epoch) || !row.isConnected || row.station.slug !== station.slug) {
      showDeleteMessage("Your sign-in or this station changed. Close this dialog and try again.");
      return;
    }
    const mine = deleteGeneration;
    deletePending = true;
    deleteDialog.setAttribute("aria-busy", "true");
    deleteButton.setAttribute("aria-disabled", "true");
    deleteButton.textContent = "Deleting…";
    deleteCancel.setAttribute("aria-disabled", "true");
    clearDeleteError();
    try {
      const result = await request(`/api/stations/${encodeURIComponent(station.slug)}`, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation: deleteText.value, delete_voice_recordings: deleteVoice.checked }),
      });
      if (mine !== deleteGeneration || !deleteDialog.open
          || !isAuthenticatedRequestCurrent(epoch) || !row.isConnected
          || row.station.slug !== station.slug) return;
      const rows = [...list.children];
      const index = rows.indexOf(row);
      const fallback = rows[index + 1]?.children[4]
        || rows[index - 1]?.children[4]
        || get("stations-list-heading");
      finishDelete({ target: fallback });
      say(result?.cleanup_pending
        ? `Permanently deleted ${station.name}. Cleanup is pending.`
        : `Permanently deleted ${station.name}.`);
      await onChanged(station, "delete");
    } catch (errorValue) {
      if (mine === deleteGeneration && deleteDialog.open
          && isAuthenticatedRequestCurrent(epoch) && row.isConnected
          && row.station.slug === station.slug) {
        showDeleteMessage(failureText(`permanently delete ${station.name}.`, errorValue, ""));
      }
    } finally {
      if (mine === deleteGeneration) {
        deletePending = false;
        deleteDialog.removeAttribute("aria-busy");
        deleteButton.removeAttribute("aria-disabled");
        deleteButton.textContent = "Confirm permanent deletion";
        deleteCancel.removeAttribute("aria-disabled");
      }
    }
  }

  function stationActions(station) {
    const row = stationRows.get(station.slug);
    const changed = row?.autostartDraft !== null && row?.autostartDraft !== row?.autostartBaseline;
    const saving = row?.autostartSaving;
    return [
      ...(!station.archived ? [{
        id: "run", label: isOnAir(station) ? "Stop" : "Start",
        run: (button, origin) => void withDisabled(button, () => startOrStop(station, origin || button)),
      }, { id: "archive", label: "Archive", run: (button, origin) => void archiveStation(row, button, origin || button) }]
        : [{ id: "restore", label: "Restore", run: (button) => void restoreStation(row, button) },
          ...(station.slug !== "default" ? [{ id: "delete", label: "Delete permanently",
            run: (_button, origin) => openDelete(row, origin) }] : [])]),
      ...(!station.archived && !station.autostart_locked ? [{
        id: "save-autostart", label: "Save Start with the server",
        disabledReason: saving ? "Saving the Start with the server change." : changed ? "" : "Change Start with the server first.",
        run: (button) => void saveAutostart(row, button),
      }, {
        id: "discard-autostart", label: "Discard Start with the server change",
        disabledReason: saving ? "Saving the Start with the server change." : changed ? "" : "No Start with the server change to discard.",
        run: () => discardAutostart(row),
      }] : []),
    ];
  }

  function renderList(all) {
    const previousRows = [...list.children];
    for (const slug of stationRows.keys()) {
      if (!all.some((station) => station.slug === slug)) stationRows.delete(slug);
    }
    if (deleteDialog.open && deleteRow) {
      const station = all.find((entry) => entry.slug === deleteRow.station.slug);
      if (!station || !station.archived || station.slug === "default") {
        const index = previousRows.indexOf(deleteRow);
        const fallback = previousRows[index + 1]?.children[4]
          || previousRows[index - 1]?.children[4] || get("stations-list-heading");
        finishDelete({ target: fallback });
      }
    }
    table.update(all);
  }

  function renderSources(all) {
    const chosen = source.value;
    const wanted = [["", "AutoDJ defaults"],
      ...all.map((station) => [station.slug, `Copy of ${station.name}`])];
    const options = [...source.options];
    wanted.forEach(([value, text], index) => {
      let option = options.find((item) => item.value === value);
      if (!option) {
        option = doc.createElement("option");
        option.value = value;
      }
      if (option.textContent !== text) option.textContent = text;
      if (source.options[index] !== option) source.insertBefore(option, source.options[index] || null);
    });
    for (const option of [...source.options]) {
      if (!wanted.some(([value]) => value === option.value)) option.remove();
    }
    source.value = wanted.some(([value]) => value === chosen) ? chosen : "";
    showCopies();
  }

  function showCopies() {
    const copy = source.value !== "";
    if (copies.hidden === copy) copies.hidden = !copy;
  }

  function render() {
    const all = stations();
    renderList(all);
    renderSources(all);
  }

  const fieldControls = Object.fromEntries(Object.entries(FIELD_IDS).map(([field, id]) => [field, get(id)]));
  function clearErrors() { clearFieldError(Object.values(fieldControls), errorText); }
  function showError(field, message) {
    clearErrors();
    showFieldError(fieldControls[field], message, errorText, status);
  }

  function hideDone() {
    createdSlug = null;
    done.hidden = true;
    doneText.textContent = "";
  }

  function body() {
    const copy = source.value !== "";
    const payload = {
      slug: slugInput.value.trim(),
      name: nameInput.value.trim(),
      source: copy ? source.value : null,
      autostart: autostart.checked,
    };
    for (const [key, id] of Object.entries(COPY_IDS)) payload[key] = copy && get(id).checked;
    return payload;
  }

  function reset() {
    nameInput.value = "";
    slugInput.value = "";
    source.value = "";
    autostart.checked = false;
    for (const id of Object.values(COPY_IDS)) get(id).checked = false;
    showCopies();
  }

  async function create() {
    if (!slugInput.value.trim()) slugInput.value = slugFromName(nameInput.value);
    const payload = body();
    const problem = checkNewStation(payload, stations());
    if (problem) {
      showError(problem.field, problem.message);
      return;
    }
    clearErrors();
    hideDone();
    let entry;
    try {
      entry = await request("/api/stations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    } catch (errorValue) {
      const message = failureText("create the station.", errorValue, "");
      if (!applyServerFieldError({ field: errorValue?.field, message }, fieldControls, errorText, status)) showError(null, message);
      return;
    }
    reset();
    createdSlug = entry.slug;
    await onCreated(entry);
    render();
    doneText.textContent = `${entry.name} is off air until you start it.`;
    switchButton.textContent = `Switch to ${entry.name}`;
    done.hidden = false;
    switchButton.focus();
    say(createdText(entry));
  }

  source.addEventListener("change", showCopies);
  for (const control of [nameInput, slugInput]) {
    control.addEventListener("input", () => {
      if (control.getAttribute("aria-invalid") !== "true") return;
      clearFieldError(control, errorText);
    });
  }
  // A name typed with the ID still empty suggests an ID, once the name is left.
  nameInput.addEventListener("change", () => {
    if (!slugInput.value.trim()) slugInput.value = slugFromName(nameInput.value);
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void withDisabled(submit, create);
  });
  // onSwitch moves focus once the page controls the station; a switch
  // turned down (browser playback asks first) leaves the button in place.
  switchButton.addEventListener("click", () => void withDisabled(switchButton, async () => {
    const slug = createdSlug;
    if (slug && await onSwitch(slug)) hideDone();
  }));
  onCardOpen(panel, render);
  render();
  return { render };
}
