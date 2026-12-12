import { requestJson, isStaleStationReply } from "./api-client.js";
import { registerSettingsGroup } from "./settings-drafts.js";
import { clearFieldError, showFieldError } from "./dom-helpers.js";
import { onCardOpen } from "./card-state.js";

function options(select, rows, empty) {
  if (!select) return;
  const previous = select.value;
  select.replaceChildren();
  if (!rows.length) rows = [{ id: "", label: empty }];
  for (const row of rows) {
    const option = select.ownerDocument.createElement("option");
    option.value = row.id;
    option.textContent = row.label;
    select.append(option);
  }
  select.value = rows.some((row) => row.id === previous) ? previous : rows[0].id;
}

export function installBedSettings({ doc = document, request = requestJson } = {}) {
  const section = doc.getElementById("bed-settings");
  if (!section) return { clear() {} };
  const panel = section.closest('[role="tabpanel"]');
  const profile = doc.getElementById("settings-profile");
  const source = doc.getElementById("bed-source");
  const level = doc.getElementById("bed-level");
  const minimum = doc.getElementById("bed-minimum");
  let generation = 0;
  let savedSource = "all";
  doc.addEventListener("autodj:settings-profile", (event) => {
    section.hidden = Boolean(event.detail?.profile);
  });
  function write(value) {
    section.hidden = Boolean(profile?.value);
    if (section.hidden) return;
    savedSource = value.bed_source ?? "all";
    if (![...source.options].some((option) => option.value === savedSource)) {
      const option = doc.createElement("option");
      option.value = savedSource;
      option.textContent = "Selected bed folder";
      source.append(option);
    }
    source.value = savedSource;
    level.value = String(value.bed_level_db ?? -12);
    minimum.value = String(value.bed_min_seconds ?? 5);
  }
  const read = () => ({
    bed_source: source.value,
    bed_level_db: level.value === "" ? null : Number(level.value),
    bed_min_seconds: minimum.value === "" ? null : Number(minimum.value),
  });
  const fields = { bed_source: source, bed_level_db: level, bed_min_seconds: minimum };
  const draft = registerSettingsGroup({
    panel, group: "playback", controls: [source, level, minimum], fields, read, write,
    validate() {
      if (profile?.value) return true;
      for (const [control, low, high, message] of [
        [level, -30, 0, "Enter a bed volume from -30 to 0 dB."],
        [minimum, 0, 600, "Enter a minimum gap from 0 to 600 seconds."],
      ]) {
        const error = doc.getElementById(`${control.id}-error`);
        clearFieldError(control, error);
        if (control.value === "" || !Number.isFinite(Number(control.value))
            || Number(control.value) < low || Number(control.value) > high) {
          showFieldError(control, message, error, panel.querySelector(".settings-save-status"));
          return false;
        }
      }
      return true;
    },
  });
  async function refresh() {
    const mine = ++generation;
    try {
      const result = await request("/api/beds/choices");
      if (mine !== generation) return;
      const chosen = source.value;
      const retained = draft.dirty() ? chosen : savedSource;
      const rows = [{ id: "all", label: "All beds" }, { id: "off", label: "Off" }, ...(result.folders || [])];
      if (retained && !rows.some((row) => row.id === retained)) rows.push({ id: retained, label: "Unavailable bed folder" });
      options(source, rows, "");
      source.value = retained;
    } catch (error) {
      if (mine !== generation || isStaleStationReply(error)) return;
      // Settings remain editable when folder discovery is unavailable.
    }
  }
  onCardOpen(panel, refresh);
  return { clear() { generation += 1; options(source, [{ id: "all", label: "All beds" }, { id: "off", label: "Off" }], ""); } };
}

export function installVoiceBeds(root, { request = requestJson, random = Math.random, changed = () => {}, prefix = "vt" } = {}) {
  const get = (id) => root.querySelector(`#${prefix}-bed${id}`);
  const mode = get("");
  if (!mode) return { load: async () => {}, selection: () => "", clear() {}, setBusy() {} };
  const folder = get("-folder");
  const track = get("-track");
  const another = get("-another");
  const chosen = get("-chosen");
  let choices = null;
  let selected = null;
  let loading = null;
  let generation = 0;
  let manualChoice = false;
  function pool() {
    const all = choices?.beds || [];
    if (mode.value === "off" || (mode.value === "default" && choices?.bed_source === "off")) return [];
    if (mode.value === "specific") return all.filter((bed) => bed.id === track.value);
    const source = mode.value === "folder" ? folder.value : mode.value === "default" ? choices?.bed_source : "all";
    return source && source !== "all" ? all.filter((bed) => bed.folders.includes(source)) : all;
  }
  function render() {
    get("-folder-row").hidden = mode.value !== "folder";
    get("-track-row").hidden = mode.value !== "specific";
    const eligible = pool();
    const fixed = mode.value === "off" || mode.value === "specific";
    another.hidden = fixed || eligible.length < 2;
    chosen.textContent = selected ? `Selected bed: ${selected.label}.` : "No bed selected.";
  }
  function choose(reroll = false, notify = true) {
    let eligible = pool();
    if (reroll && eligible.length > 1) eligible = eligible.filter((bed) => bed.id !== selected?.id);
    selected = eligible.length ? eligible[Math.floor(random() * eligible.length)] : null;
    render();
    if (notify) changed();
  }
  async function load({ refresh = false, preserve = true } = {}) {
    if (loading) return loading;
    if (choices && !refresh) return;
    const mine = generation;
    loading = request("/api/beds/choices").then((result) => {
      if (mine !== generation) return;
      const retained = preserve || manualChoice ? selected : null;
      const folderId = folder.value;
      const trackId = track.value;
      choices = result;
      const folders = [...(result.folders || [])];
      const beds = [...(result.beds || [])];
      if (mode.value === "folder" && folderId && !folders.some((item) => item.id === folderId)) {
        folders.push({ id: folderId, label: "Unavailable bed folder" });
      }
      if (mode.value === "specific" && trackId && !beds.some((item) => item.id === trackId)) {
        beds.push({ id: trackId, label: "Unavailable bed" });
      }
      options(folder, folders, "No bed folders");
      options(track, beds, "No beds");
      if (retained) { selected = (result.beds || []).find((bed) => bed.id === retained.id) || retained; render(); }
      else choose(false, false);
    }).catch((error) => {
      if (mine === generation) choices = null;
      throw error;
    }).finally(() => { if (mine === generation) loading = null; });
    return loading;
  }
  for (const control of [mode, folder, track]) control.addEventListener("change", () => { manualChoice = true; choose(); });
  another.addEventListener("click", () => { manualChoice = true; choose(true); });
  render();
  return {
    load,
    setMode(value) { mode.value = value; choose(); },
    async newTake() {
      const preserve = manualChoice || mode.value === "specific" || mode.value === "off";
      manualChoice = false;
      await load({ refresh: true, preserve });
    },
    setBusy(value) { for (const control of [mode, folder, track, another]) control.disabled = value; },
    async selection() {
      if (mode.value === "off") return "";
      await load();
      const source = mode.value === "folder" ? folder.value
        : mode.value === "default" ? choices?.bed_source : null;
      if (mode.value === "folder" && !source
          || source && !["all", "off"].includes(source) && !(choices?.folders || []).some((row) => row.id === source)) {
        throw new Error("The selected bed folder is unavailable. Choose another folder or No bed.");
      }
      if (mode.value === "specific" && !selected) throw new Error("The selected bed is unavailable. Choose another bed or No bed.");
      if (selected && !pool().some((bed) => bed.id === selected.id)) throw new Error("The selected bed is unavailable. Choose another bed or No bed.");
      return selected?.id || "";
    },
    clear() {
      generation += 1;
      choices = null; loading = null; selected = null; manualChoice = false;
      mode.value = "default";
      for (const control of [mode, folder, track, another]) control.disabled = false;
      options(folder, [], "No bed folders"); options(track, [], "No beds");
      render();
    },
  };
}
