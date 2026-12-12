// One draft per Settings tab; server configuration and browser preferences keep their owners.
import { failureText, requestJson, captureAuthenticatedRequestEpoch, isAuthenticatedRequestCurrent, withDisabled } from "./api-client.js";
import { currentStation, stationName } from "./stations.js";
import { makeSay } from "./live-region.js";
import { onCardOpen } from "./card-state.js";
import { chooseAction } from "./confirm-dialog.js";
import { clearFieldError, showFieldError, applyServerFieldError, fieldValidationMessage } from "./dom-helpers.js";

const editors = new WeakMap();
const clone = (value) => JSON.parse(JSON.stringify(value));
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function editorFor(doc) {
  if (editors.has(doc)) return editors.get(doc);
  const editor = { doc, panels: new Map(), revision: null, values: {}, loading: null, generation: 0, profile: "" };
  editors.set(doc, editor);
  doc.defaultView?.addEventListener("beforeunload", (event) => {
    if (![...editor.panels.values()].some(dirtyPanel)) return;
    event.preventDefault();
    event.returnValue = "";
  });
  return editor;
}

function invalidEdits(part) {
  return [...part.invalidEdited].some((control) => fieldValidationMessage(control));
}

function dirty(part) {
  // Number("") is zero, but clearing a required zero is still an invalid
  // edit. Keep it as a draft so Save can report it instead of doing nothing.
  return part.baseline !== null && (invalidEdits(part)
    || !equal(part.read(), part.baseline));
}

function dirtyPanel(panel) {
  return panel.parts.some(dirty);
}

// aria-disabled, not disabled: Save or Discard is usually the focused
// control when its press empties the draft, and disabling it dropped focus
// to the page body, so NVDA lost the result.  While a save is out the
// buttons keep their state, or NVDA calls the pressed button unavailable
// (#331); aria-busy and .is-pending say it is busy.  The click handlers
// honour the attribute.
function unavailable(button) {
  return button.getAttribute("aria-disabled") === "true";
}

function refresh(panel) {
  const changed = dirtyPanel(panel);
  for (const button of [panel.save, panel.discard]) {
    if (!panel.saving) button.setAttribute("aria-disabled", String(!changed));
  }
  panel.note.textContent = panel.saving ? "Saving changes…" : changed ? "Unsaved changes" : "No unsaved changes";
  const scopes = [];
  if (panel.parts.some((part) => part.group && part.scope !== "server")) scopes.push(`Station: ${stationName()}`);
  if (panel.parts.some((part) => !part.group && part.scope !== "server" && part.scope !== "library")) scopes.push("this browser");
  if (panel.parts.some((part) => part.scope === "server")) scopes.push("shared server settings");
  for (const part of panel.parts) {
    if (part.scope === "library") {
      const label = typeof part.scopeName === "function" ? part.scopeName() : "current library";
      if (!scopes.includes(label)) scopes.push(label);
    }
  }
  panel.scope.textContent = scopes.join(" · ");
  for (const part of panel.parts) {
    for (const control of controls(part)) control.classList.toggle("settings-dirty", dirty(part));
  }
}

function controls(part) {
  return (typeof part.controls === "function" ? part.controls() : part.controls).filter(Boolean);
}

// The control for a setting the server refused, found by the setting's
// name: the part's own *fields* map, then a control named for it, then the
// only control of a part that reads only that setting.  Null when none is
// certain; the refusal is then said in the panel status instead.
function fieldControl(part, key) {
  const mapped = part.fields?.[key];
  if (mapped) return mapped;
  const all = controls(part);
  const named = all.find((control) => control.name === key || control.dataset?.setting === key);
  if (named) return named;
  return all.length === 1 && Object.keys(part.read()).length === 1 ? all[0] : null;
}

function accept(part, value) {
  if (value == null) return;
  if (part.echoUntil > Date.now()) {
    const matches = Object.entries(part.baseline).every(([key, item]) => equal(value[key], item));
    // Ignore state pushes sent before the save until the server echoes it.
    if (!matches) return;
  }
  part.echoUntil = 0;
  part.latest = clone(value);
  // A draft the server now holds is no longer a change.  Without this a
  // part that once differed stayed dirty for good, and Settings asked to
  // save changes that were not there.
  if (dirty(part) && Object.entries(part.read()).every(([key, item]) => equal(value[key], item))) {
    part.baseline = clone(part.read());
    if (!invalidEdits(part)) part.invalidEdited.clear();
    return;
  }
  if (!dirty(part)) {
    const unchanged = part.baseline !== null && Object.entries(part.baseline).every(([key, item]) => equal(value[key], item));
    if (!unchanged) part.write(value);
    part.baseline = clone(part.read());
    part.invalidEdited.clear();
  }
}

export function applySettingsDrafts(settings, doc = document) {
  if (!settings?.values || !settings.revision) return;
  const editor = editorFor(doc);
  // Runtime pushes describe what is on air. A selected profile is only the
  // editing target, so pushes without that target must never retarget drafts.
  if (settings.profile !== editor.profile) return;
  const pending = [...editor.panels.values()].some(dirtyPanel);
  editor.values = clone(settings.values);
  if (!pending || !editor.revision) editor.revision = settings.revision;
  for (const panel of editor.panels.values()) {
    for (const part of panel.parts) if (part.group) accept(part, settings.values[part.group]);
    refresh(panel);
  }
}

export async function loadSettingsDrafts(doc = document, profile = editorFor(doc).profile) {
  const editor = editorFor(doc);
  if (editor.loading) return editor.loading;
  const generation = editor.generation;
  const query = `?profile=${encodeURIComponent(profile)}`;
  editor.loading = requestJson(`/api/settings${query}`).then((settings) => {
    if (generation === editor.generation) applySettingsDrafts(settings, doc);
  }).catch((error) => {
    if (generation !== editor.generation) return;
    for (const panel of editor.panels.values()) {
      if (!panel.element.hidden) panel.say(failureText("load settings", error), "error");
    }
  }).finally(() => { if (generation === editor.generation) editor.loading = null; });
  return editor.loading;
}

export async function setSettingsProfile(profile, doc = document) {
  const editor = editorFor(doc);
  editor.generation += 1;
  editor.loading = null;
  editor.profile = profile || "";
  doc.dispatchEvent(new CustomEvent("autodj:settings-profile", { detail: { profile: editor.profile } }));
  editor.revision = null;
  editor.values = {};
  await loadSettingsDrafts(doc, editor.profile);
}

export function registerSettingsGroup(spec) {
  const element = spec.panel?.closest('[id^="spanel-"][role="tabpanel"]') || spec.panel;
  if (!element) return { accept() {}, dirty: () => false };
  const editor = editorFor(element.ownerDocument);
  let panel = editor.panels.get(element);
  if (!panel) {
    const doc = editor.doc;
    const bar = doc.createElement("div");
    bar.className = "settings-save-bar";
    const note = doc.createElement("p");
    const scope = doc.createElement("p");
    const actions = doc.createElement("div");
    actions.className = "dialog-actions";
    const save = doc.createElement("button");
    save.type = "button";
    save.textContent = "Save changes";
    save.dataset.settingsSave = "";
    const discard = doc.createElement("button");
    discard.type = "button";
    discard.textContent = "Discard changes";
    discard.dataset.settingsDiscard = "";
    const status = doc.createElement("p");
    status.setAttribute("role", "status");
    status.className = "settings-save-status";
    const error = doc.createElement("p");
    error.id = `${element.id}-save-error`;
    error.className = "field-error";
    error.hidden = true;
    actions.append(discard, save);
    bar.append(scope, note, actions, error, status);
    element.append(bar);
    panel = { element, parts: [], save, discard, status, error, note, scope, saving: false, say: makeSay(status), busyController: null };
    editor.panels.set(element, panel);
    save.addEventListener("click", () => { if (!unavailable(save)) void saveSettingsPanel(element); });
    discard.addEventListener("click", () => { if (!unavailable(discard)) discardSettingsPanel(element); });
    for (const type of ["input", "change"]) element.addEventListener(type, (event) => {
      if ((event.target.getAttribute?.("aria-describedby") || "").split(/\s+/).includes(panel.error.id)) clearFieldError(event.target, panel.error);
      for (const part of panel.parts) {
        if (!controls(part).includes(event.target)) continue;
        if (part.baseline === null) part.baseline = clone(part.initial);
        if (fieldValidationMessage(event.target)) part.invalidEdited.add(event.target);
        else part.invalidEdited.delete(event.target);
      }
      refresh(panel);
    });
    if (spec.loadSettings !== false) {
      onCardOpen(element, () => loadSettingsDrafts(doc));
    }
  }
  const part = { ...spec, baseline: null, latest: null, initial: clone(spec.read()), echoUntil: 0, invalidEdited: new Set() };
  panel.parts.push(part);
  if (part.group) accept(part, editor.values[part.group]);
  else {
    part.baseline = clone(part.read());
    part.latest = clone(part.baseline);
  }
  refresh(panel);
  return {
    accept(value) {
      const settingsView = editor.doc.getElementById("panel-settings");
      if (part.group && (editor.profile || (settingsView && !settingsView.hidden))) return;
      accept(part, value);
      refresh(panel);
    },
    dirty: () => dirty(part),
  };
}

export function settingsDraftHolds(control) {
  if (!control) return false;
  const editor = editors.get(control.ownerDocument);
  if (!editor) return false;
  const settingsView = editor.doc.getElementById("panel-settings");
  const editing = editor.profile || (settingsView && !settingsView.hidden);
  for (const panel of editor.panels.values()) {
    for (const part of panel.parts) {
      if ((panel.saving || dirty(part) || part.echoUntil > Date.now() || (editing && part.group))
          && controls(part).some((item) => item === control || item.contains(control))) return true;
    }
  }
  return false;
}

export function discardSettingsPanel(element) {
  const editor = editorFor(element.ownerDocument);
  const panel = editor.panels.get(element);
  if (!panel || panel.saving) return;
  for (const part of panel.parts) {
    if (part.latest === null) continue;
    if (part.persisted) part.latest = clone(part.persisted());
    part.echoUntil = 0;
    part.write(part.latest);
    part.baseline = clone(part.read());
    part.invalidEdited.clear();
    for (const control of controls(part)) clearFieldError(control, panel.error);
  }
  refresh(panel);
  panel.say("Changes discarded.");
  void loadSettingsDrafts(editor.doc);
}

export async function saveSettingsPanel(element) {
  const editor = editorFor(element.ownerDocument);
  const panel = editor.panels.get(element);
  if (!panel || panel.saving) return false;
  const parts = panel.parts.filter(dirty);
  if (!parts.length) return true;
  const changes = {};
  const submitted = new Map();
  // What each part's save did, in words, for parts that say so.
  const described = new Map();
  try {
    for (const part of parts) {
      if (part.persisted && !equal(part.persisted(), part.baseline)) {
        throw new Error("Browser settings changed in another tab. Discard your draft and try again.");
      }
      if (part.validate?.() === false) return false;
      for (const control of controls(part)) {
        const message = fieldValidationMessage(control);
        if (!message) continue;
        showFieldError(control, message, panel.error, panel.status);
        return false;
      }
      const value = clone(part.read());
      submitted.set(part, value);
      const words = part.describe?.(value, part.baseline);
      if (words) described.set(part, words);
      if (!part.group) continue;
      const patch = changes[part.group] ||= {};
      for (const [key, item] of Object.entries(value)) {
        if (!equal(item, part.baseline[key])) patch[key] = item;
      }
    }
  } catch (error) {
    panel.say(error.message, "error");
    return false;
  }
  const station = currentStation();
  const profile = editor.profile;
  const epoch = captureAuthenticatedRequestEpoch();
  const generation = editor.generation;
  const current = () => generation === editor.generation && station === currentStation() && isAuthenticatedRequestCurrent(epoch);
  const decisions = new Map();
  panel.saving = true;
  refresh(panel);
  panel.busyController = new AbortController();
  const signal = panel.busyController.signal;
  // keepEnabled: Save or Discard may not hold focus (a save confirmed from
  // the leave-page dialog), and a disabled one is reported unavailable (#331).
  return withDisabled(panel.save, () => withDisabled(panel.discard, async () => {
    try {
      for (const part of parts) {
        if (!part.beforeSave) continue;
        const decision = await part.beforeSave(submitted.get(part), part.baseline, { station, current });
        if (!current()) return false;
        if (decision === false || decision == null) return false;
        decisions.set(part, decision);
      }
      let result = { applied: [], failed: {} };
      if (Object.keys(changes).length) {
        if (!editor.revision) throw new Error("Reload settings before saving.");
        result = await requestJson("/api/settings", {
          method: "PATCH", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ revision: editor.revision, changes, profile }),
        });
        if (!current()) return false;
        editor.revision = result.revision;
        editor.values = clone(result.settings.values);
      }
      for (const [part, value] of submitted) {
        if (part.group && !result.applied.includes(part.group)) continue;
        if (!part.group && await part.commit(value) === false) throw new Error("Settings could not be applied.");
        if (!current()) return false;
        const unchanged = !invalidEdits(part) && equal(part.read(), value);
        part.latest = clone(part.group ? editor.values[part.group] : value);
        part.baseline = value;
        if (unchanged) {
          part.write(part.latest);
          part.baseline = clone(part.read());
          part.invalidEdited.clear();
        }
        // shortcut: legacy pushes have no revision; hold old echoes for five seconds.
        if (part.group) part.echoUntil = Date.now() + 5000;
      }
      if (Object.keys(result.failed || {}).length) {
        const saved = result.applied.length || parts.some((part) => !part.group);
        panel.say(`${saved ? "Some settings were saved." : "No settings were saved."} ${Object.values(result.failed).join(" ")} Unsaved changes remain.`, "error");
        return false;
      }
      const afterMessages = [];
      for (const part of parts) {
        if (!part.afterSave) continue;
        try {
          const message = await part.afterSave(submitted.get(part), {
            station, current, decision: decisions.get(part),
          });
          if (!current()) return false;
          if (message) afterMessages.push(message);
        } catch (error) {
          if (!current()) return false;
          panel.say(`Settings saved, but ${failureText("complete the requested action", error)}.`, "error");
          return false;
        }
      }
      for (const other of editor.panels.values()) {
        for (const part of other.parts) if (part.group && !submitted.has(part)) accept(part, editor.values[part.group]);
        refresh(other);
      }
      const libraryScopes = [...new Set(parts.filter((part) => part.scope === "library")
        .map((part) => typeof part.scopeName === "function" ? part.scopeName() : "this library"))];
      const scope = libraryScopes.length && parts.every((part) => part.scope === "library") ? `for ${libraryScopes.join(", ")}`
        : parts.every((part) => part.scope === "server") ? "for this server"
        : parts.some((part) => part.scope === "server") ? ""
          : parts.some((part) => part.group) ? `for ${stationName()}` : "in this browser";
      const done = [...described].filter(([part]) => !part.group || result.applied.includes(part.group))
        .map(([, words]) => words);
      panel.say([`Settings saved${scope ? ` ${scope}` : ""}.`, ...done, ...afterMessages, result.message || ""].join(" ").trim());
      return true;
    } catch (error) {
      if (current()) {
        const part = error.field && parts.find((item) => Object.hasOwn(item.read(), error.field));
        const control = part && fieldControl(part, error.field);
        if (control && applyServerFieldError(error, { [error.field]: control }, panel.error, panel.status)) return false;
        panel.say(error.status === 409
          ? "Settings changed elsewhere. Your draft is kept. Discard to load the current settings, then edit again."
          : `${failureText("save all settings", error)} Unsaved changes remain.`, "error");
      }
      return false;
    } finally {
      if (generation === editor.generation) { panel.busyController.abort(); panel.saving = false; refresh(panel); }
    }
  }, { signal, keepEnabled: true }), { signal, keepEnabled: true, pendingText: "Saving changes\u2026", say: (text) => { if (current()) panel.say(text); } });
}

// For diagnostics (the browser audits): every part with unsaved changes,
// with what it reads now and the baseline it is compared against.
export function dirtySettingsParts(doc = document) {
  const editor = editors.get(doc);
  if (!editor) return [];
  const found = [];
  for (const panel of editor.panels.values()) {
    for (const part of panel.parts) {
      if (!dirty(part)) continue;
      found.push({
        panel: panel.element.id, group: part.group || null,
        controls: controls(part).map((control) => control.id || control.name || control.tagName.toLowerCase()),
        read: clone(part.read()), baseline: clone(part.baseline),
      });
    }
  }
  return found;
}

export function settingsHaveChanges(doc = document) {
  return [...editorFor(doc).panels.values()].some(dirtyPanel);
}

export function settingsPanelHasChanges(element) {
  if (!element) return false;
  const panel = editorFor(element.ownerDocument).panels.get(element);
  return Boolean(panel && dirtyPanel(panel));
}

export async function confirmSettingsNavigation(doc = document) {
  const editor = editorFor(doc);
  const changed = [...editor.panels.values()].filter(dirtyPanel);
  if (!changed.length) return true;
  if (changed.some((panel) => panel.saving)) return false;
  const answer = await chooseAction(doc, {
    title: "Unsaved settings", message: "Save your settings changes before leaving, or discard them.",
    choices: ["Save changes", "Discard changes", "Stay"],
  });
  if (answer === "accept") {
    for (const panel of changed) if (!await saveSettingsPanel(panel.element)) return false;
    return !settingsHaveChanges(doc);
  }
  if (answer === "alternate") {
    for (const panel of changed) discardSettingsPanel(panel.element);
    return true;
  }
  return false;
}

export function resetSettingsDrafts(doc = document) {
  const editor = editorFor(doc);
  editor.generation += 1;
  editor.revision = null;
  editor.values = {};
  editor.profile = "";
  doc.dispatchEvent(new CustomEvent("autodj:settings-profile", { detail: { profile: "" } }));
  editor.loading = null;
  for (const panel of editor.panels.values()) {
    panel.busyController?.abort();
    panel.saving = false;
    for (const part of panel.parts) if (part.group) {
      part.baseline = null; part.latest = null; part.echoUntil = 0;
      part.invalidEdited.clear();
    }
    refresh(panel);
  }
}
