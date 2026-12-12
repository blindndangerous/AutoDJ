import { afterEach, describe, expect, it, vi } from "vitest";
import { installIndexMarkup } from "./helpers.js";
import { installVoiceBeds, installBedSettings } from "../../src/autodj/static/modules/voice-beds.js";
import { applySettingsDrafts, dirtySettingsParts } from "../../src/autodj/static/modules/settings-drafts.js";

afterEach(() => {
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

const choices = {
  bed_source: "all",
  folders: [{ id: "folder-a", label: "Acoustic" }],
  beds: [
    { id: "one", label: "First", folders: ["folder-a"] },
    { id: "two", label: "Second", folders: [] },
  ],
};
const get = (id) => document.getElementById(id);
const change = (id, value) => {
  get(id).value = value;
  get(id).dispatchEvent(new Event("change", { bubbles: true }));
};

describe("voice bed selection", () => {
  it("freezes random selections and chooses another from the remaining recordings", async () => {
    installIndexMarkup();
    const request = vi.fn(async () => choices);
    const random = vi.fn(() => 0);
    const controls = installVoiceBeds(get("voice-tracker"), { request, random });
    expect(await controls.selection()).toBe("one");
    expect(await controls.selection()).toBe("one");
    expect(random).toHaveBeenCalledOnce();
    get("vt-bed-another").click();
    expect(await controls.selection()).toBe("two");
    expect(get("vt-bed-chosen").textContent).toContain("Second");
  });

  it("waits for a new take's selection even when previous choices are cached", async () => {
    installIndexMarkup();
    const pending = Promise.withResolvers();
    const request = vi.fn().mockResolvedValueOnce(choices).mockReturnValueOnce(pending.promise);
    const random = vi.fn().mockReturnValueOnce(0).mockReturnValueOnce(0.99);
    const controls = installVoiceBeds(get("voice-tracker"), { request, random });
    expect(await controls.selection()).toBe("one");
    const refresh = controls.newTake();
    const preview = controls.selection();
    pending.resolve(choices);
    await refresh;
    expect(await preview).toBe("two");
    expect(await controls.selection()).toBe("two");
  });

  it("limits folder choices and supports explicit dry and individual selections", async () => {
    installIndexMarkup();
    const controls = installVoiceBeds(get("voice-tracker"), { request: async () => choices, random: () => 0.99 });
    await controls.load();
    change("vt-bed", "folder");
    expect(get("vt-bed-folder-row").hidden).toBe(false);
    expect(await controls.selection()).toBe("one");
    change("vt-bed", "specific");
    change("vt-bed-track", "two");
    expect(await controls.selection()).toBe("two");
    expect(get("vt-bed-another").hidden).toBe(true);
    change("vt-bed", "off");
    expect(await controls.selection()).toBe("");
  });

  it("discards an old station's pending choice reply", async () => {
    installIndexMarkup();
    const pending = Promise.withResolvers();
    const controls = installVoiceBeds(get("voice-tracker"), { request: () => pending.promise });
    const loading = controls.load();
    controls.clear();
    pending.resolve(choices);
    await loading;
    expect(get("vt-bed-chosen").textContent).toBe("No bed selected.");
  });

  it("refreshes a new take's choices and preserves a deliberate reroll made before recording", async () => {
    installIndexMarkup();
    const request = vi.fn(async () => choices);
    const controls = installVoiceBeds(get("voice-tracker"), { request, random: () => 0 });
    await controls.load();
    get("vt-bed-another").click();
    expect(await controls.selection()).toBe("two");
    await controls.newTake();
    expect(request).toHaveBeenCalledTimes(2);
    expect(await controls.selection()).toBe("two");
    request.mockResolvedValue({ ...choices, beds: [choices.beds[0]] });
    await controls.newTake();
    expect(await controls.selection()).toBe("one");
  });

  it("allows explicit No bed even if discovery fails", async () => {
    installIndexMarkup();
    const request = vi.fn(async () => { throw new Error("Unavailable"); });
    const controls = installVoiceBeds(get("voice-tracker"), { request });
    await expect(controls.load()).rejects.toThrow("Unavailable");
    change("vt-bed", "off");
    expect(await controls.selection()).toBe("");
    expect(request).toHaveBeenCalledOnce();
  });

  it("preserves a removed folder and refuses silent substitution", async () => {
    installIndexMarkup();
    const request = vi.fn(async () => choices);
    const controls = installVoiceBeds(get("voice-tracker"), { request, random: () => 0 });
    await controls.load();
    change("vt-bed", "folder");
    request.mockResolvedValue({ bed_source: "all", folders: [], beds: [choices.beds[1]] });
    await controls.newTake();
    expect(get("vt-bed-folder").value).toBe("folder-a");
    await expect(controls.selection()).rejects.toThrow("folder is unavailable");
  });
});

describe("station bed settings", () => {
  it("shares the Sound draft with explicit station-level values", () => {
    installIndexMarkup();
    installBedSettings();
    applySettingsDrafts({
      revision: "rev-a", profile: "", values: { playback: { bed_level_db: -12, bed_min_seconds: 5, bed_source: "all" } },
    });
    change("bed-level", "-15");
    expect(dirtySettingsParts()).toEqual(expect.arrayContaining([
      expect.objectContaining({ read: expect.objectContaining({ bed_level_db: -15 }) }),
    ]));
  });

  it("hides station-only values when a named profile is selected", () => {
    installIndexMarkup();
    installBedSettings();
    const select = get("settings-profile");
    const option = document.createElement("option");
    option.value = "Night"; option.textContent = "Night";
    select.append(option);
    select.value = "Night";
    document.dispatchEvent(new CustomEvent("autodj:settings-profile", { detail: { profile: "Night" } }));
    applySettingsDrafts({
      revision: "rev-b", profile: "", values: { playback: { bed_level_db: -12, bed_min_seconds: 5, bed_source: "all" } },
    });
    expect(get("bed-settings").hidden).toBe(true);
  });
});
