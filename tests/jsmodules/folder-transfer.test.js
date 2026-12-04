import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFolderTransfer } from "../../src/autodj/static/modules/folder-transfer.js";

const byId = (id) => document.getElementById(`folder-transfer-${id}`);
let controls;
let request;
let refresh;
let announce;
let opener;
let library;
const folder = { id: "drops", path: "M:/Drops", kind: "liner" };
const ready = { new_count: 3, existing_count: 1, can_apply: true, preview_token: "checked", conflicts: [], station_warnings: ["Station One has two queued items from this folder."] };

beforeEach(() => {
  document.body.innerHTML = '<button id="origin">Options</button><button id="fallback">Add folder</button>';
  opener = document.getElementById("origin");
  library = "main";
  request = vi.fn(async (url) => url === "/api/libraries"
    ? { libraries: [{ id: "main", name: "Main" }, { id: "other", name: "Other" }, { id: "third", name: "Third" }] }
    : url.endsWith("/preview") ? ready : {});
  refresh = vi.fn(async () => {});
  announce = vi.fn();
  controls = installFolderTransfer({ document, request, refresh, announce, getLibrary: () => library, fallback: document.getElementById("fallback") });
  const dialog = byId("dialog");
  dialog.show = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; dialog.dispatchEvent(new Event("close")); };
});
afterEach(() => controls.destroy());

describe("folder transfer preview and confirmation", () => {
  it("previews drops in a guarded modal and copies only after confirmation", async () => {
    await controls.open(folder, "copy", opener);
    expect(byId("dialog").getAttribute("aria-modal")).toBe("true");
    expect(byId("source").textContent).toContain("Voice liner: M:/Drops. Source library: Main.");
    expect([...byId("destination").options].map((option) => option.value)).toEqual(["other", "third"]);
    expect(byId("preview").textContent).toContain("3 new items. 1 already");
    expect(byId("preview").textContent).toContain(ready.station_warnings[0]);
    expect(request).toHaveBeenLastCalledWith("/api/libraries/main/folders/drops/transfer/preview", expect.objectContaining({ body: JSON.stringify({ destination_id: "other", operation: "copy" }) }));
    expect(request.mock.calls.some(([url]) => url.endsWith("/transfer"))).toBe(false);
    byId("confirm").click();
    await vi.waitFor(() => expect(announce).toHaveBeenCalledWith("Folder copied to the destination library."));
    expect(request).toHaveBeenLastCalledWith("/api/libraries/main/folders/drops/transfer", expect.objectContaining({ body: JSON.stringify({ destination_id: "other", operation: "copy", preview_token: "checked" }) }));
    expect(refresh).toHaveBeenCalledOnce();
    expect(document.activeElement).toBe(opener);
  });

  it("names transferred bed folders and uses their selected source library", async () => {
    await controls.open({ id: "beds", path: "N:/Beds", kind: "bed" }, "copy", opener);
    expect(byId("source").textContent).toContain("Bed: N:/Beds. Source library: Main.");
    expect(request).toHaveBeenLastCalledWith("/api/libraries/main/folders/beds/transfer/preview", expect.objectContaining({
      body: JSON.stringify({ destination_id: "other", operation: "copy" }),
    }));
  });

  it("cancels a pending preview and restores its originating cell", async () => {
    const deferred = Promise.withResolvers();
    request.mockImplementation(async (url) => url === "/api/libraries"
      ? { libraries: [{ id: "other", name: "Other" }] } : deferred.promise);
    const opening = controls.open(folder, "move", opener);
    await vi.waitFor(() => expect(byId("destination").disabled).toBe(false));
    byId("dialog").dispatchEvent(new Event("cancel", { cancelable: true }));
    expect(byId("dialog").open).toBe(false);
    expect(document.activeElement).toBe(opener);
    deferred.resolve(ready);
    await opening;
    expect(byId("confirm").disabled).toBe(true);
    expect(request.mock.calls.some(([url]) => url.endsWith("/transfer"))).toBe(false);
  });

  it("rejects stale destination previews and disables confirmation for conflicts", async () => {
    await controls.open(folder, "move", opener);
    const deferred = Promise.withResolvers();
    request.mockImplementationOnce(() => deferred.promise);
    byId("destination").value = "third";
    byId("destination").dispatchEvent(new Event("change"));
    expect(byId("confirm").disabled).toBe(true);
    request.mockResolvedValueOnce({ ...ready, can_apply: false, conflicts: ["The destination folder uses a different media type."] });
    byId("destination").value = "other";
    byId("destination").dispatchEvent(new Event("change"));
    await vi.waitFor(() => expect(byId("preview").textContent).toContain("different media type"));
    deferred.resolve(ready);
    await Promise.resolve();
    expect(byId("confirm").disabled).toBe(true);
    expect(byId("preview").textContent).toContain("different media type");
  });

  it("sends a move once, prevents cancellation while applying and restores fallback after removal", async () => {
    await controls.open(folder, "move", opener);
    const deferred = Promise.withResolvers();
    request.mockImplementationOnce(() => deferred.promise);
    refresh.mockImplementation(async () => opener.remove());
    byId("confirm").click();
    byId("confirm").click();
    byId("dialog").dispatchEvent(new Event("cancel", { cancelable: true }));
    expect(byId("dialog").open).toBe(true);
    expect(byId("cancel").disabled).toBe(true);
    expect(request.mock.calls.filter(([url]) => url.endsWith("/transfer"))).toHaveLength(1);
    deferred.resolve({});
    await vi.waitFor(() => expect(announce).toHaveBeenCalledWith("Folder moved to the destination library."));
    expect(document.activeElement).toBe(document.getElementById("fallback"));
  });

  it("requires a fresh preview after a failed transfer", async () => {
    await controls.open(folder, "move", opener);
    request.mockRejectedValueOnce(new Error("The folder changed."));
    byId("confirm").click();
    await vi.waitFor(() => expect(byId("status").textContent).toContain("The folder changed."));
    expect(byId("dialog").open).toBe(true);
    expect(byId("confirm").disabled).toBe(true);
    expect(byId("destination").disabled).toBe(false);
    expect(refresh).not.toHaveBeenCalled();
    expect(byId("retry").hidden).toBe(false);
    byId("retry").click();
    await vi.waitFor(() => expect(byId("confirm").disabled).toBe(false));
  });

  it("ignores completion after the selected library changes", async () => {
    await controls.open(folder, "copy", opener);
    const deferred = Promise.withResolvers();
    request.mockImplementationOnce(() => deferred.promise);
    byId("confirm").click();
    library = "other";
    controls.close({ restore: false });
    deferred.resolve({});
    await Promise.resolve();
    await Promise.resolve();
    expect(refresh).not.toHaveBeenCalled();
    expect(announce).not.toHaveBeenCalled();
    expect(byId("dialog").open).toBe(false);
  });
});
