import { captureAuthenticatedRequestEpoch, failureText, isAuthenticatedRequestCurrent } from "./api-client.js";
import { closeDialog, openDialog } from "./dialog-guard.js";
import { focusAfterDialog } from "./dom-helpers.js";
import { clearAnnouncedStatus, makeSay } from "./live-region.js";

export function folderKindLabel(kind) {
  if (kind === "liner") return "Voice liner";
  if (kind === "bed") return "Bed";
  return kind === "music" ? "Music" : kind;
}

export function installFolderTransfer({ document: doc, request, getLibrary, refresh, fallback, announce }) {
  const dialog = doc.createElement("dialog");
  dialog.id = "folder-transfer-dialog";
  dialog.className = "editor-dialog";
  dialog.setAttribute("aria-labelledby", "folder-transfer-heading");
  const form = doc.createElement("form");
  form.innerHTML = `<h1 id="folder-transfer-heading"></h1>
    <p id="folder-transfer-source"></p>
    <label for="folder-transfer-destination">Destination library</label>
    <select id="folder-transfer-destination"></select>
    <section id="folder-transfer-preview" aria-label="Transfer preview" hidden></section>
    <p id="folder-transfer-status" role="status" aria-live="polite" aria-atomic="true"></p>
    <button id="folder-transfer-retry" type="button" hidden>Refresh preview</button>
    <div class="dialog-actions"><button id="folder-transfer-confirm" type="submit" disabled></button>
    <button id="folder-transfer-cancel" type="button">Cancel</button></div>`;
  dialog.append(form);
  doc.body.append(dialog);
  const find = (id) => form.querySelector(`#folder-transfer-${id}`);
  const heading = find("heading");
  const sourceText = find("source");
  const destination = find("destination");
  const preview = find("preview");
  const confirm = find("confirm");
  const cancel = find("cancel");
  const retry = find("retry");
  const say = makeSay(find("status"));
  let generation = 0;
  let previewGeneration = 0;
  let active = null;
  let result = null;
  let applying = false;

  function close({ restore = true } = {}) {
    generation += 1;
    previewGeneration += 1;
    const opener = active?.opener;
    active = null;
    result = null;
    clearAnnouncedStatus(find("status"));
    closeDialog(dialog, { opener: restore && opener?.isConnected ? opener : null, handOff: !restore });
    if (restore && !opener?.isConnected) focusAfterDialog(fallback);
  }

  function current(state) {
    return active === state && state.generation === generation
      && getLibrary() === state.source && isAuthenticatedRequestCurrent(state.epoch);
  }

  const endpoint = (state) => `/api/libraries/${encodeURIComponent(state.source)}/folders/${encodeURIComponent(state.folder.id)}/transfer`;
  const post = (url, body) => request(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });

  async function loadPreview() {
    const state = active;
    const mine = ++previewGeneration;
    result = null;
    confirm.disabled = true;
    retry.hidden = true;
    preview.hidden = true;
    preview.replaceChildren();
    if (!state || !destination.value) return;
    const destinationId = destination.value;
    say("Loading preview.");
    try {
      const data = await post(`${endpoint(state)}/preview`, { destination_id: destinationId, operation: state.operation });
      if (!current(state) || mine !== previewGeneration) return;
      result = { ...data, destination_id: destinationId };
      const summary = doc.createElement("p");
      summary.textContent = `${Number(data.new_count || 0)} new items. ${Number(data.existing_count || 0)} already in the destination. Existing destination edits are preserved.`;
      const target = doc.createElement("p");
      target.textContent = `Destination: ${destination.selectedOptions[0].textContent}.`;
      preview.append(target, summary);
      for (const message of [...(data.preserved || []), ...(data.conflicts || []), ...(data.station_warnings || [])]) {
        const line = doc.createElement("p");
        line.textContent = message;
        preview.append(line);
      }
      preview.hidden = false;
      confirm.disabled = !data.can_apply || !data.preview_token;
      say(data.can_apply ? "Preview ready. Review it before confirming." : "Resolve the conflicts before transferring this folder.");
    } catch (error) {
      if (current(state) && mine === previewGeneration) {
        retry.hidden = false;
        say(failureText("preview the folder transfer", error), "error");
      }
    }
  }

  async function open(folder, operation, opener) {
    if (dialog.open || applying) return;
    const state = { folder, operation, opener, source: getLibrary(), epoch: captureAuthenticatedRequestEpoch(), generation: ++generation };
    active = state;
    result = null;
    heading.textContent = operation === "move" ? "Move to library" : "Copy to library";
    confirm.textContent = heading.textContent;
    confirm.disabled = true;
    retry.hidden = true;
    destination.disabled = true;
    destination.replaceChildren();
    preview.hidden = true;
    const kind = folderKindLabel(folder.kind);
    sourceText.textContent = `${kind}: ${folder.path}. Source library: ${state.source}.`;
    openDialog(dialog, { home: cancel });
    say("Loading libraries.");
    try {
      const data = await request("/api/libraries");
      if (!current(state)) return;
      const libraries = data.libraries || [];
      const source = libraries.find((item) => item.id === state.source);
      sourceText.textContent = `${kind}: ${folder.path}. Source library: ${source?.name || state.source}.`;
      for (const item of libraries.filter((item) => item.id !== state.source)) {
        const option = doc.createElement("option");
        option.value = item.id;
        option.textContent = item.name;
        destination.append(option);
      }
      destination.disabled = !destination.options.length;
      if (destination.disabled) { say("Create another library before transferring this folder."); return; }
      destination.focus();
      await loadPreview();
    } catch (error) {
      if (current(state)) say(failureText("load libraries", error), "error");
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const state = active;
    if (!state || !current(state) || applying || confirm.disabled || !result) return;
    const data = result;
    applying = true;
    confirm.disabled = true;
    cancel.disabled = true;
    destination.disabled = true;
    form.setAttribute("aria-busy", "true");
    say(state.operation === "move" ? "Moving folder." : "Copying folder.");
    try {
      await post(endpoint(state), { destination_id: data.destination_id, operation: state.operation, preview_token: data.preview_token });
      if (!current(state)) return;
      close({ restore: false });
      await refresh();
      if (isAuthenticatedRequestCurrent(state.epoch) && getLibrary() === state.source) {
        if (!focusAfterDialog(state.opener)) focusAfterDialog(fallback);
        announce(state.operation === "move" ? "Folder moved to the destination library." : "Folder copied to the destination library.");
      }
    } catch (error) {
      if (current(state)) {
        result = null;
        preview.hidden = true;
        retry.hidden = false;
        say(failureText("transfer the folder; refresh the preview before trying again", error), "error");
      }
    } finally {
      applying = false;
      cancel.disabled = false;
      destination.disabled = !destination.options.length;
      form.removeAttribute("aria-busy");
    }
  });
  destination.addEventListener("change", () => { if (!applying) void loadPreview(); });
  retry.addEventListener("click", () => { if (!applying) void loadPreview(); });
  const cancelTransfer = (event) => { event.preventDefault(); if (!applying) close(); };
  cancel.addEventListener("click", cancelTransfer);
  dialog.addEventListener("cancel", cancelTransfer);
  return { open, close, destroy() { close({ restore: false }); dialog.remove(); } };
}
