import { beforeEach, describe, expect, it, vi } from "vitest";
import { installRelaySettings } from "../../src/autodj/static/modules/relay-settings.js";
import { applySettingsDrafts } from "../../src/autodj/static/modules/settings-drafts.js";

function markup() {
  document.body.innerHTML = `
    <div id="spanel-stream"><details class="card" id="relay-card" open><summary><h4>Relays</h4></summary>
    <button id="stream-relay-add"></button><form id="stream-relay-form" hidden>
      <h5 id="stream-relay-form-title"></h5>
      <input id="stream-relay-name"><select id="stream-relay-type"><option value="icecast">Icecast</option><option value="shoutcast2">Shoutcast 2</option></select>
      <input id="stream-relay-host"><input id="stream-relay-port"><input id="stream-relay-password"><p id="stream-relay-password-help"></p>
      <div id="stream-relay-icecast"><input id="stream-relay-mount"><input id="stream-relay-user"></div>
      <div id="stream-relay-shoutcast2"><input id="stream-relay-stream-id"></div>
      <select id="stream-relay-bitrate"><option value=""></option><option value="128"></option></select>
      <input id="stream-relay-reconnect-seconds" type="number" min="1" step="1" value="10">
      <input id="stream-relay-public" type="checkbox"><input id="stream-relay-enabled" type="checkbox">
      <p id="stream-relay-form-error" class="field-error" hidden></p>
      <button type="submit"></button><button type="button" id="stream-relay-cancel"></button>
    </form>
    <input id="stream-station-genre"><input id="stream-station-description"><input id="stream-station-url">
    <div id="stream-relay-rows"></div>
    </details></div>
    <dialog id="confirm-dialog"><h2 id="confirm-title"></h2><p id="confirm-message"></p>
      <button id="confirm-accept"></button><button id="confirm-cancel"></button></dialog>`;
}

function rowAction(row, id) {
  const options = row.querySelector('button[aria-haspopup="menu"]');
  if (options.getAttribute("aria-expanded") !== "true") options.click();
  return row.querySelector(`[role="menuitem"][data-action="${id}"]`);
}

describe("relay settings", () => {
  beforeEach(markup);

  it.each(["cancel", "save"])("returns the relay primary editor to its data cell after %s", async (finish) => {
    const announce = vi.fn();
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [{ name: "main", type: "icecast", host: "relay.example", port: 8000, reconnect_seconds: 75 }] })),
      post: vi.fn(async () => true), remove: vi.fn(), announce,
    });
    ui.setAvailable(true);
    await vi.waitFor(() => expect(document.querySelector('#stream-relay-rows tr[data-row-key]')).toBeTruthy());
    const cell = document.querySelector('#stream-relay-rows tr[data-row-key]').cells[1];
    cell.focus();
    cell.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    expect(document.getElementById("stream-relay-form").hidden).toBe(false);
    if (finish === "cancel") document.getElementById("stream-relay-cancel").click();
    else {
      document.getElementById("stream-relay-form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      await vi.waitFor(() => expect(announce).toHaveBeenCalledWith("Relay settings saved."));
    }
    expect(document.activeElement).toBe(cell);
    ui.reset();
  });

  it("stages the relay metadata fields without using relay CRUD", () => {
    const post = vi.fn(async () => true);
    installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [] })), post,
      remove: vi.fn(), announce: vi.fn(),
    });
    applySettingsDrafts({
      profile: "",
      revision: "test-revision",
      values: { stream: {
        genre: "", description: "", url: "",
      } },
    });
    const genre = document.getElementById("stream-station-genre");
    genre.value = "Night Radio";
    genre.dispatchEvent(new Event("input", { bubbles: true }));
    expect(document.querySelector("#spanel-stream .settings-save-bar").textContent)
      .toContain("Unsaved changes");
    expect(post).not.toHaveBeenCalled();
  });

  it("saves a relay without putting its password in a returned row", async () => {
    const post = vi.fn(async () => true);
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [] })), post,
      remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    await vi.waitFor(() => expect(document.getElementById("stream-relay-add")).toBeTruthy());
    document.getElementById("stream-relay-add").click();
    document.getElementById("stream-relay-name").value = "main";
    document.getElementById("stream-relay-host").value = "ice.example";
    document.getElementById("stream-relay-password").value = "never-return-this";
    document.getElementById("stream-relay-form").dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );
    await vi.waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][1].password).toBe("never-return-this");
    expect(post.mock.calls[0][1].reconnect_seconds).toBe(10);
    expect(document.getElementById("stream-relay-rows").textContent).not.toContain("never-return-this");
    ui.reset();
  });

  it("edits and saves a relay's reconnect interval without a configured maximum", async () => {
    const post = vi.fn(async () => true);
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [{ name: "main", host: "relay.example", reconnect_seconds: 75 }] })),
      post, remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    await vi.waitFor(() => expect(document.querySelector("#stream-relay-rows button")).toBeTruthy());
    rowAction(document.querySelector("#stream-relay-rows tr"), "edit").click();
    const interval = document.getElementById("stream-relay-reconnect-seconds");
    expect(interval.value).toBe("75");
    interval.value = "1000000000";
    document.getElementById("stream-relay-form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][1].reconnect_seconds).toBe(1000000000);
    ui.reset();
  });

  it.each(["", "0", "-1", "1.5"])("refuses reconnect interval %s at its field", (value) => {
    const post = vi.fn();
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [] })),
      post, remove: vi.fn(), announce: vi.fn(),
    });
    document.getElementById("stream-relay-add").click();
    document.getElementById("stream-relay-name").value = "main";
    document.getElementById("stream-relay-host").value = "relay.example";
    const interval = document.getElementById("stream-relay-reconnect-seconds");
    interval.value = value;
    document.getElementById("stream-relay-form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    expect(post).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(interval);
    expect(interval.getAttribute("aria-invalid")).toBe("true");
    ui.reset();
  });

  it("opens the closed Relays card before focusing a refused field", async () => {
    const post = vi.fn(async (_path, _payload, _form, { onError }) => {
      onError(new Error("host is required"));
      return false;
    });
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [] })), post,
      remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    document.getElementById("stream-relay-add").click();
    document.getElementById("stream-relay-name").value = "main";
    document.getElementById("stream-relay-host").value = "relay.example";
    const card = document.getElementById("relay-card");
    card.open = false;
    document.getElementById("stream-relay-form").dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );
    await vi.waitFor(() => expect(post).toHaveBeenCalled());
    const host = document.getElementById("stream-relay-host");
    await vi.waitFor(() => expect(host.getAttribute("aria-invalid")).toBe("true"));
    expect(card.open).toBe(true);
    expect(document.activeElement).toBe(host);
    expect(host.getAttribute("aria-describedby")).toContain("stream-relay-form-error");
    expect(document.getElementById("stream-relay-form-error").textContent).toBe("host is required");
    ui.reset();
  });

  it("refuses a missing name or host itself, as its fields are not natively required", async () => {
    // Firefox read the whole Stream group as "invalid entry" before anything
    // was typed, because the closed Add relay form had empty required fields.
    const post = vi.fn(async () => true);
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [] })), post,
      remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    const form = document.getElementById("stream-relay-form");
    document.getElementById("stream-relay-add").click();
    const card = document.getElementById("relay-card");
    card.open = false;
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    const name = document.getElementById("stream-relay-name");
    expect(name.getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(name);
    expect(card.open).toBe(true);
    expect(document.getElementById("stream-relay-form-error").textContent).toBe("Enter a name for the relay.");
    name.value = "main";
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    expect(document.activeElement).toBe(document.getElementById("stream-relay-host"));
    expect(document.getElementById("stream-relay-form-error").textContent).toBe("Enter the relay server's host.");
    expect(name.hasAttribute("aria-invalid")).toBe(false);
    expect(post).not.toHaveBeenCalled();
    ui.reset();
  });

  it("does not paint a refused save into a reset relay form", async () => {
    let onError;
    let finish;
    const post = vi.fn((_url, _payload, _form, options) => {
      onError = options.onError;
      return new Promise((resolve) => { finish = resolve; });
    });
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [] })), post,
      remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    document.getElementById("stream-relay-add").click();
    document.getElementById("stream-relay-name").value = "main";
    document.getElementById("stream-relay-host").value = "relay.example";
    document.getElementById("stream-relay-form").dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );
    expect(document.getElementById("stream-relay-form").getAttribute("aria-busy")).toBe("true");
    ui.reset();
    onError(new Error("host is required"));
    expect(document.getElementById("stream-relay-form-error").hidden).toBe(true);
    expect(document.getElementById("stream-relay-host").hasAttribute("aria-invalid")).toBe(false);
    finish(false);
    await Promise.resolve();
  });

  it("keeps rows and focus stable while relay status changes", async () => {
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [{ name: "main", enabled: true }] })),
      post: vi.fn(), remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    await vi.waitFor(() => expect(document.querySelector("#stream-relay-rows tr")).toBeTruthy());
    const row = document.querySelector("#stream-relay-rows tr");
    const button = row.querySelector("button");
    button.focus();
    ui.applyStatuses([{ name: "main", state: "connected" }]);
    expect(document.querySelector("#stream-relay-rows tr")).toBe(row);
    expect(document.activeElement).toBe(button.closest("td"));
    ui.reset();
  });

  it("ignores a relay refresh that finishes after reset", async () => {
    let finish;
    const request = vi.fn(() => new Promise((resolve) => { finish = resolve; }));
    const ui = installRelaySettings({ doc: document, request, post: vi.fn(), remove: vi.fn(), announce: vi.fn() });
    ui.setAvailable(true);
    ui.reset();
    finish({ relays: [{ name: "stale", enabled: true }] });
    await Promise.resolve();
    expect(document.getElementById("stream-relay-rows").textContent).not.toContain("stale");
  });

  it("keeps focus on a row's Enable or Disable button after it saves", async () => {
    const post = vi.fn(async () => true);
    const ui = installRelaySettings({
      doc: document, request: vi.fn(async () => ({ relays: [{ name: "main", enabled: true, reconnect_seconds: 75 }] })),
      post, remove: vi.fn(), announce: vi.fn(),
    });
    ui.setAvailable(true);
    await vi.waitFor(() => expect(document.querySelector("#stream-relay-rows tr")).toBeTruthy());
    const toggle = document.querySelector("#stream-relay-rows tr input[type=checkbox]");
    toggle.focus();
    toggle.click();
    await vi.waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][1].reconnect_seconds).toBe(75);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(document.activeElement).toBe(toggle);
    ui.reset();
  });
});
