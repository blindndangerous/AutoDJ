
import { beforeEach, describe, expect, it, vi } from "vitest";

import { installIndexMarkup as installIndex } from "./helpers.js";

import {
  installHourPreview,
  renderPoints,
  renderRows,
  rowCells,
  spokenSummary,
} from "../../src/autodj/static/modules/hour-preview.js";

const byId = (id) => document.getElementById(id);

function item(title, status, fixed, starts = ["12:09:10", "12:09:10"]) {
  return {
    kind: "song",
    status,
    fixed,
    status_text: fixed ? `Fixed: ${status.replace("_", " ")}` : "Predicted",
    title,
    starts_text: starts[0],
    length_text: "3:20",
  };
}

function view(overrides = {}) {
  return {
    minutes: 60,
    reason: null,
    summary: "Top of the hour, 13:00: lands about 0:35 early. Next hour: 2 fixed and 1 predicted, until 13:10.",
    items: [
      item("Gold 0, Song 100", "on_air", true),
      item("Gold 1, Song 101", "picked", true, ["12:12:30", "12:12:30"]),
      item("Gold 9, Song 109", "predicted", false, ["12:15:50", "12:15:50"]),
    ],
    points: [{ kind: "hour", text: "Top of the hour, 13:00: lands about 0:35 early." }],
    notes: ["Predicted songs come from a dry run."],
    stopped: null,
    ...overrides,
  };
}

function harness(answers) {
  const timers = [];
  const request = vi.fn(async () => {
    const answer = answers.shift();
    if (answer instanceof Error) throw answer;
    return answer;
  });
  const spoken = [];
  let clock = 1_000_000;
  const controls = installHourPreview({
    request,
    speak: (text) => spoken.push(text),
    setTimer: (fn, ms) => {
      timers.push({ fn, ms });
      return timers.length;
    },
    clearTimer: (id) => {
      if (timers[id - 1]) timers[id - 1].cleared = true;
    },
    now: () => clock,
  });
  return {
    controls,
    request,
    spoken,
    timers,
    advance: (ms) => { clock += ms; },
    live: () => timers.filter((timer) => !timer.cleared),
  };
}

async function settle() {
  for (let index = 0; index < 20; index += 1) await Promise.resolve();
}

async function open() {
  const card = byId("hour-preview-card");
  card.open = true;
  card.dispatchEvent(new Event("toggle"));
  await settle();
}

describe("hour preview rendering", () => {
  it("uses the same numeric text for both time columns and assistive technology", () => {
    const cells = rowCells(item("Gold 0, Song 100", "on_air", true));
    expect(cells).toEqual([
      "12:09:10",
      "Gold 0, Song 100",
      "3:20",
      "Fixed: on air",
    ]);
    const tbody = document.createElement("tbody");
    renderRows(document, tbody, [item("Gold 0, Song 100", "on_air", true)]);
    expect(tbody.children[0].children[0].textContent).toBe("12:09:10");
    expect(tbody.children[0].children[2].textContent).toBe("3:20");
    expect(tbody.querySelector("[aria-hidden], .visually-hidden")).toBeNull();
    expect(tbody.children[0].className).toBe("is-fixed is-on-air");
  });

  it("offers Track info in the last cell of each song row", () => {
    const tbody = document.createElement("tbody");
    const song = { ...item("Gold 0, Song 100", "on_air", true), path: "/music/gold0.mp3" };
    renderRows(document, tbody, [song, { ...item("Break", "queued", true), kind: "break" }]);
    const action = tbody.children[0].lastElementChild.querySelector("button");
    expect(action?.textContent).toBe("Options");
    expect(action?.getAttribute("aria-label")).toBe("Options for Gold 0, Song 100");
    expect(tbody.children[0].querySelector('[role="menuitem"]').textContent).toBe("Track info");
    expect(tbody.children[1].lastElementChild.querySelector("button")).toBeNull();
  });

  it("changes only the cells whose text changed, keeping the rows", () => {
    const tbody = document.createElement("tbody");
    const first = view().items;
    renderRows(document, tbody, first);
    const rows = [...tbody.children];
    const titleCell = rows[1].children[1];
    const timeSpan = rows[1].children[0].firstChild;
    const changed = first.map((entry, index) => (index === 2
      ? { ...entry, title: "Gold 12, Song 112" }
      : entry));
    renderRows(document, tbody, changed);
    expect([...tbody.children]).toEqual(rows);
    expect(rows[1].children[1]).toBe(titleCell);
    expect(rows[1].children[0].firstChild).toBe(timeSpan);
    expect(rows[2].children[1].textContent).toBe("Gold 12, Song 112");
    renderRows(document, tbody, changed.slice(0, 1));
    expect(tbody.children).toHaveLength(1);
    expect(tbody.children[0]).toBe(rows[0]);
  });

  it("keeps data-cell focus when a closed menu row changes identity", () => {
    const tbody = document.createElement("tbody");
    const table = document.createElement("table");
    table.append(tbody);
    document.body.append(table);
    const first = { ...item("Song", "picked", true), path: "/music/one.flac" };
    renderRows(document, tbody, [first]);
    const row = tbody.querySelector("tr");
    const titleCell = row.children[1];
    titleCell.tabIndex = 0;
    titleCell.focus();
    renderRows(document, tbody, [{ ...first, title: "Replacement", path: "/music/two.flac" }]);
    expect(document.activeElement).toBe(titleCell);
    expect(titleCell.textContent).toBe("Replacement");
    const options = row.querySelector('[aria-haspopup="menu"]');
    options.click();
    const info = row.querySelector('[role="menuitem"][data-action="info"]');
    info.focus();
    renderRows(document, tbody, [{ ...first, title: "Third", path: "/music/three.flac" }]);
    expect(document.activeElement).toBe(options.closest("td"));
  });

  it("marks predicted rows in words as well as by style", () => {
    const tbody = document.createElement("tbody");
    renderRows(document, tbody, view().items);
    const last = tbody.children[2];
    expect(last.className).toBe("is-predicted");
    expect(last.children[3].textContent).toBe("Predicted");
  });

  it("keeps list items that did not change", () => {
    const list = document.createElement("ul");
    renderPoints(document, list, [{ text: "A" }, { text: "B" }]);
    const kept = list.children[0];
    renderPoints(document, list, [{ text: "A" }]);
    expect(list.children).toHaveLength(1);
    expect(list.children[0]).toBe(kept);
  });

  it("says the reason when there is nothing to time", () => {
    expect(spokenSummary({ reason: "Nothing is playing." })).toBe("Nothing is playing.");
    expect(spokenSummary(null)).toBe("No hour preview yet.");
  });
});

describe("hour preview card", () => {
  beforeEach(() => {
    installIndex();
    byId("panel-now").hidden = false;
  });

  it("asks for nothing until the card is opened, then fills it quietly", async () => {
    const { request, timers } = harness([view()]);
    expect(request).not.toHaveBeenCalled();
    await open();
    expect(request).toHaveBeenCalledWith("/api/hour-preview?minutes=60");
    expect(byId("hour-preview-table").hidden).toBe(false);
    expect(byId("hour-preview-tbody").children).toHaveLength(3);
    expect(byId("hour-preview-summary").textContent).toContain("lands about 0:35 early");
    expect(byId("hour-preview-backtiming").hidden).toBe(false);
    expect(byId("hour-preview-status").textContent).toBe("");
    expect(timers.at(-1).ms).toBe(30000);
  });

  it("opens Track info from a song row", async () => {
    const next = view();
    next.items[0].path = "/music/gold0.mp3";
    const opened = vi.fn();
    document.addEventListener("autodj:edit-points", opened, { once: true });
    harness([next]);
    await open();
    const cell = byId("hour-preview-tbody").firstElementChild.children[2];
    cell.focus();
    cell.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(opened).toHaveBeenCalledOnce();
    expect(opened.mock.calls[0][0].detail).toEqual({
      path: next.items[0].path, kind: "music", opener: cell,
    });
  });

  it("opens Track info for a liner row as a liner", async () => {
    const next = view();
    Object.assign(next.items[1], { kind: "liner", title: "Liner: ID 1", path: "/liners/id1.mp3" });
    const opened = vi.fn();
    document.addEventListener("autodj:edit-points", opened, { once: true });
    harness([next]);
    await open();
    const button = byId("hour-preview-tbody").children[1].querySelector("button");
    expect(button.getAttribute("aria-label")).toBe("Options for Liner: ID 1");
    button.click();
    button.closest("td").querySelector('[role="menuitem"]').click();
    expect(opened.mock.calls[0][0].detail).toEqual({
      path: "/liners/id1.mp3", kind: "liner", opener: button.closest("td"),
    });
  });

  it("labels a bed row and opens its Bed Track info", async () => {
    const next = view();
    Object.assign(next.items[0], { kind: "bed", title: "Bed: Underscore", path: "/beds/underscore.wav" });
    const opened = vi.fn();
    document.addEventListener("autodj:edit-points", opened, { once: true });
    harness([next]);
    await open();
    const row = byId("hour-preview-tbody").firstElementChild;
    expect(row.children[1].textContent).toBe("Bed: Underscore");
    const cell = row.children[2];
    cell.focus();
    cell.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(opened.mock.calls[0][0].detail).toEqual({
      path: "/beds/underscore.wav", kind: "bed", opener: cell,
    });
  });

  it("opens the liner cue editor for the exact registered matched intro", async () => {
    const intro = {
      ...item("Matched intro: Year 2000", "predicted", false),
      kind: "intro", asset_id: "abc123", path: null,
      details_path: "/library/liners/year.wav", details_kind: "liner",
    };
    harness([view({ items: [intro] })]);
    await open();
    const button = byId("hour-preview-tbody").querySelector("button");
    expect(button.getAttribute("aria-label")).toBe("Options for Matched intro: Year 2000");
    const opened = vi.fn();
    document.addEventListener("autodj:edit-points", opened, { once: true });
    const cell = button.closest("td");
    const origin = cell.parentElement.children[1];
    origin.focus();
    origin.dispatchEvent(new window.MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
    origin.querySelector('[role="menuitem"]').click();
    expect(opened.mock.calls[0][0].detail).toEqual({
      path: "/library/liners/year.wav", kind: "liner", opener: origin,
    });
    expect(document.activeElement).toBe(origin);
  });

  it("does not expose a private matched intro path as music", () => {
    const tbody = document.createElement("tbody");
    renderRows(document, tbody, [{
      ...item("Matched intro: Artist upload", "predicted", false),
      kind: "intro",
      asset_id: "private-id",
      path: null,
    }]);
    expect(tbody.children[0].lastElementChild.querySelector("button")).toBeNull();
    expect(tbody.children[0].lastElementChild.textContent).toBe("Track info unavailable");
  });

  it("refreshes on its timer without speaking or moving focus", async () => {
    const { request, timers } = harness([view(), view({ summary: "Changed." })]);
    await open();
    const button = byId("hour-preview-refresh");
    button.focus();
    await timers.at(-1).fn();
    await settle();
    expect(request).toHaveBeenCalledTimes(2);
    expect(byId("hour-preview-summary").textContent).toBe("Changed.");
    expect(byId("hour-preview-status").textContent).toBe("");
    expect(document.activeElement).toBe(button);
  });

  it("does not refresh while Now Playing is hidden", async () => {
    const { request, timers } = harness([view()]);
    await open();
    byId("panel-now").hidden = true;
    await timers.at(-1).fn();
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("catches up quietly when Now Playing is shown again", async () => {
    const { request, spoken } = harness([view(), view()]);
    await open();
    byId("panel-now").hidden = true;
    document.dispatchEvent(new CustomEvent("autodj:view", { detail: { view: "history" } }));
    byId("panel-now").hidden = false;
    document.dispatchEvent(new CustomEvent("autodj:view", { detail: { view: "now" } }));
    await settle();
    expect(request).toHaveBeenCalledTimes(2);
    expect(spoken).toEqual([]);
  });

  it("says the summary once when Refresh preview is pressed", async () => {
    vi.useFakeTimers();
    try {
      const { request } = harness([view(), view()]);
      await open();
      byId("hour-preview-refresh").click();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(request).toHaveBeenLastCalledWith("/api/hour-preview?minutes=60&refresh=true");
      expect(byId("hour-preview-status").textContent).toBe(
        `Hour preview updated. ${view().summary}`,
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("says a failed quiet refresh once, and a failed Refresh preview each time", async () => {
    vi.useFakeTimers();
    try {
      const failure = new Error("The AutoDJ server is not reachable.");
      const words = "The hour preview could not be loaded: The AutoDJ server is not reachable.";
      const { timers } = harness([failure, failure, failure, view(), failure]);
      await open();
      expect(byId("hour-preview-summary").textContent).toBe(words);
      expect(byId("hour-preview-status").textContent).toBe(words);
      byId("hour-preview-status").textContent = "";
      // The next timed refresh fails the same way: nothing is said again.
      await timers.at(-1).fn();
      await settle();
      expect(byId("hour-preview-status").textContent).toBe("");
      // Refresh preview is the user's own ask: its failure is said.
      byId("hour-preview-refresh").click();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toBe(words);
      byId("hour-preview-status").textContent = "";
      // A success, then a new failure, is said again.
      await timers.at(-1).fn();
      await settle();
      await timers.at(-1).fn();
      await settle();
      expect(byId("hour-preview-status").textContent).toBe(words);
    } finally {
      vi.useRealTimers();
    }
  });

  it("announces the chosen span after a short delay while keeping the result visible", async () => {
    vi.useFakeTimers();
    try {
      const counts = "3 fixed items, 9 predicted, through 14:10.";
      const { request } = harness([view(), view({ minutes: 120, summary: "Two hours.", counts_text: counts })]);
      await open();
      const span = byId("hour-preview-span");
      span.value = "120";
      span.dispatchEvent(new Event("change"));
      await settle();
      expect(request).toHaveBeenLastCalledWith("/api/hour-preview?minutes=120");
      expect(byId("hour-preview-status").textContent).toBe("");
      expect(byId("hour-preview-summary").textContent).toBe(counts);
      await vi.advanceTimersByTimeAsync(499);
      expect(byId("hour-preview-status").textContent).toBe("");
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toBe("");
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toBe(counts);
    } finally {
      vi.useRealTimers();
    }
  });

  it("only announces the newest span when one overtakes another", async () => {
    vi.useFakeTimers();
    try {
      let release;
      const slow = new Promise((resolve) => { release = resolve; });
      const answers = [view(), slow, view({ summary: "Three hours." })];
      const request = vi.fn(() => answers.shift());
      installHourPreview({ request, setTimer: () => 1, clearTimer: () => {} });
      await open();
      const span = byId("hour-preview-span");
      span.value = "120";
      span.dispatchEvent(new Event("change"));
      span.value = "180";
      span.dispatchEvent(new Event("change"));
      await settle();
      release(view({ summary: "Two hours." }));
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toBe("");
      expect(byId("hour-preview-summary").textContent).toBe("Three hours.");
      await vi.advanceTimersByTimeAsync(500);
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toContain("Three hours.");
    } finally {
      vi.useRealTimers();
    }
  });

  // ADR-0009-13
  it("cancels a filling preview's delayed completion speech when the span changes", async () => {
    vi.useFakeTimers();
    try {
      const filling = "Still working out the rest of the preview.";
      const { timers } = harness([
        view(),
        view({ filling }),
        view({ minutes: 120, summary: "Two hours." }),
        view({ summary: "Filled." }),
      ]);
      await open();
      byId("hour-preview-refresh").click();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      const status = byId("hour-preview-status");
      expect(status.textContent).toContain("Hour preview updated.");
      status.textContent = "";

      const span = byId("hour-preview-span");
      span.value = "120";
      span.dispatchEvent(new Event("change"));
      await settle();
      expect(byId("hour-preview-summary").textContent).toBe("Two hours.");
      expect(status.textContent).toBe("");

      await timers.filter((timer) => !timer.cleared).at(-1).fn();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-summary").textContent).toBe("Filled.");
      expect(status.textContent).toBe("");
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not revive selected-span completion speech after closing and reopening", async () => {
    vi.useFakeTimers();
    try {
      let release;
      const pending = new Promise((resolve) => { release = resolve; });
      const { timers } = harness([view(), pending, view({ summary: "Reopened preview." })]);
      await open();
      byId("hour-preview-span").value = "120";
      byId("hour-preview-span").dispatchEvent(new Event("change"));
      const card = byId("hour-preview-card");
      card.open = false;
      card.dispatchEvent(new Event("toggle"));
      release(view({ filling: "Still working out the rest of the preview." }));
      await settle();
      await open();
      await vi.advanceTimersByTimeAsync(1000);
      expect(byId("hour-preview-summary").textContent).toBe("Reopened preview.");
      expect(byId("hour-preview-status").textContent).toBe("");
      expect(timers.filter((timer) => !timer.cleared)).not.toHaveLength(0);
    } finally { vi.useRealTimers(); }
  });

  it("announces when a selected span finishes filling", async () => {
    vi.useFakeTimers();
    try {
      const filling = "Still working out the rest of the preview.";
      const { timers } = harness([
        view(),
        view({ minutes: 120, filling }),
        view({ minutes: 120, summary: "Filled span." }),
      ]);
      await open();
      const span = byId("hour-preview-span");
      span.value = "120";
      span.dispatchEvent(new Event("change"));
      await settle();
      await vi.advanceTimersByTimeAsync(500);
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toContain(filling);

      await timers.filter((timer) => !timer.cleared).at(-1).fn();
      await settle();
      await vi.advanceTimersByTimeAsync(500);
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toBe("Hour preview finished. Filled span.");
    } finally {
      vi.useRealTimers();
    }
  });

  it("says when more fixed points fall in the span than are timed", async () => {
    harness([view({ points_note: "Only the first 24 of 30 fixed points are timed." })]);
    await open();
    const note = byId("hour-preview-points-note");
    expect(note.hidden).toBe(false);
    expect(note.textContent).toBe("Only the first 24 of 30 fixed points are timed.");
    expect(note.closest("[aria-live], [role=status]")).toBeNull();
  });

  it("refreshes soon after the song changes", async () => {
    const { controls, request, timers } = harness([view(), view()]);
    await open();
    const state = (path) => ({ current_track: { path }, next_track: null, queue: [] });
    const songTimers = () => timers.filter((timer) => timer.ms === 2000);
    // The first push only records what is playing; the same song again does nothing.
    controls.noteState(state("/a.flac"));
    controls.noteState(state("/a.flac"));
    expect(songTimers()).toHaveLength(0);
    controls.noteState(state("/b.flac"));
    expect(songTimers()).toHaveLength(1);
    songTimers()[0].fn();
    await settle();
    expect(request).toHaveBeenCalledTimes(2);
    expect(byId("hour-preview-status").textContent).toBe("");
  });

  it("forces a quiet refresh after a seek", async () => {
    const { controls, request, timers } = harness([view(), view()]);
    await open();
    controls.noteSeek();
    const seekTimer = timers.filter((timer) => timer.ms === 2000).at(-1);
    seekTimer.fn();
    await settle();
    expect(request).toHaveBeenLastCalledWith("/api/hour-preview?minutes=60&refresh=true");
    expect(byId("hour-preview-status").textContent).toBe("");
  });

  it("keeps the newest seek result visible and confirms the explicit refresh", async () => {
    vi.useFakeTimers();
    try {
      let finishManual;
      let finishQuiet;
      const manual = new Promise((resolve) => { finishManual = resolve; });
      const quiet = new Promise((resolve) => { finishQuiet = resolve; });
      const { controls, request, timers } = harness([view(), manual, quiet]);
      await open();
      byId("hour-preview-refresh").click();
      await settle();
      controls.noteSeek();
      timers.filter((timer) => timer.ms === 2000).at(-1).fn();
      await settle();
      expect(request).toHaveBeenCalledTimes(3);
      finishQuiet(view({ summary: "Quiet seek result." }));
      await settle();
      finishManual(view({ summary: "Manual refresh result." }));
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-summary").textContent).toBe("Quiet seek result.");
      expect(byId("hour-preview-status").textContent).toContain(
        "Hour preview updated. Quiet seek result.",
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("speaks a recent preview on Shift+H, or asks for a new one", async () => {
    const { controls, request, spoken, advance } = harness([view(), view({ summary: "Later." })]);
    await open();
    await controls.speakSummary();
    expect(spoken).toEqual([view().summary]);
    expect(request).toHaveBeenCalledTimes(1);
    advance(21000);
    await controls.speakSummary();
    expect(spoken.at(-1)).toBe("Later.");
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("forgets the preview on sign-out", async () => {
    const { controls } = harness([view()]);
    await open();
    controls.clear();
    expect(byId("hour-preview-tbody").children).toHaveLength(0);
    expect(byId("hour-preview-table").hidden).toBe(true);
    expect(byId("hour-preview-summary").textContent).toBe("Open this card to see the hour ahead.");
  });

  // ADR-0009-13
  it("says the rest is still coming, asks again sooner and adds the rows in place quietly", async () => {
    const filling = "Still working out the rest of the preview. So far the list runs to 12:15:50.";
    const partial = view({ filling, items: view().items.slice(0, 2) });
    const { request, timers } = harness([partial, view({ filling: null })]);
    await open();
    const stopped = byId("hour-preview-stopped");
    expect(stopped.hidden).toBe(false);
    expect(stopped.textContent).toBe(filling);
    expect(byId("hour-preview-tbody").children).toHaveLength(2);
    const rows = [...byId("hour-preview-tbody").children];
    expect(timers.filter((timer) => !timer.cleared).at(-1).ms).toBe(5000);
    await timers.filter((timer) => !timer.cleared).at(-1).fn();
    await settle();
    expect(request).toHaveBeenCalledTimes(2);
    // The rows already shown stay; the new one joins them, and nothing is said.
    const tbody = byId("hour-preview-tbody");
    expect(tbody.children).toHaveLength(3);
    expect([...tbody.children].slice(0, 2)).toEqual(rows);
    expect(stopped.hidden).toBe(true);
    expect(byId("hour-preview-status").textContent).toBe("");
    expect(timers.filter((timer) => !timer.cleared).at(-1).ms).toBe(30000);
  });

  // ADR-0009-13
  it("says once when a preview someone asked for has filled in", async () => {
    vi.useFakeTimers();
    try {
      const filling = "Still working out the rest of the preview. So far the list runs to 12:15:50.";
      const { timers } = harness([
        view(),
        view({ filling }),
        view({ filling }),
        view({ summary: "Filled." }),
        view({ summary: "Filled." }),
      ]);
      await open();
      byId("hour-preview-refresh").click();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      const status = byId("hour-preview-status");
      expect(status.textContent).toBe(
        `Hour preview updated. ${view().summary} Still working out the rest of the preview.`,
      );
      status.textContent = "";
      const next = () => timers.filter((timer) => !timer.cleared).at(-1);
      expect(next().ms).toBe(5000);
      // Still filling: nothing more is said.
      await next().fn();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(status.textContent).toBe("");
      // Filled in: said once, then quiet again.
      await next().fn();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(status.textContent).toBe("Hour preview finished. Filled.");
      status.textContent = "";
      await next().fn();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(status.textContent).toBe("");
    } finally {
      vi.useRealTimers();
    }
  });

  // ADR-0009-13
  it("says nothing when a preview it only refreshed for itself fills in", async () => {
    vi.useFakeTimers();
    try {
      const filling = "Still working out the rest of the preview. So far the list runs to 12:15:50.";
      const { timers, spoken, controls } = harness([view({ filling }), view()]);
      await open();
      await timers.filter((timer) => !timer.cleared).at(-1).fn();
      await settle();
      await vi.advanceTimersByTimeAsync(1);
      expect(byId("hour-preview-status").textContent).toBe("");
      await controls.speakSummary();
      expect(spoken).toEqual([view().summary]);
    } finally {
      vi.useRealTimers();
    }
  });
});
