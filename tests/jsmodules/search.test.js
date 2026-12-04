import { beforeEach, describe, expect, it, vi } from "vitest";

import { installSearch } from "../../src/autodj/static/modules/search.js";
import { selectStation, setKnownStations } from "../../src/autodj/static/modules/stations.js";

function jsonResponse(body, status = 200) {
  return new globalThis.Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function setup() {
  document.body.innerHTML = `
    <input id="search"><button id="go">Search</button>
    <p id="count"></p><p id="announce"></p><table><tbody id="results"></tbody></table>
    <div id="status-toast" aria-hidden="true" hidden></div>`;
  const els = {
    searchInput: document.querySelector("#search"),
    btnSearch: document.querySelector("#go"),
    searchResults: document.querySelector("#results"),
    searchCount: document.querySelector("#count"),
    queueAnnounce: document.querySelector("#announce"),
  };
  els.controls = installSearch(els);
  return els;
}

function setupBrowser({ view = false, isEnabled = () => true } = {}) {
  document.body.innerHTML = `
    <select id="kind"><option value="music">Music</option><option value="liner">Voice liners</option><option value="bed">Beds</option></select>
    <select id="folder"><option value="all">All folders</option><option value="folder:9">N:/voice</option></select>
    <input id="search"><button id="go">Browse</button><button id="previous" disabled>Previous</button><button id="next" disabled>Next</button>
    <p id="count"></p><p id="announce"></p><table><tbody id="results"></tbody></table><div id="status-toast" aria-hidden="true" hidden></div>`;
  const els = {
    searchInput: document.querySelector("#search"), btnSearch: document.querySelector("#go"),
    searchResults: document.querySelector("#results"), searchCount: document.querySelector("#count"),
    queueAnnounce: document.querySelector("#announce"), folderSelect: document.querySelector("#folder"), kindSelect: document.querySelector("#kind"),
    previousPage: document.querySelector("#previous"), nextPage: document.querySelector("#next"),
  };
  if (view) {
    const section = document.createElement("section");
    section.dataset.view = "queue";
    section.hidden = true;
    section.append(...document.body.children);
    document.body.append(section);
    const sort = document.createElement("select");
    sort.innerHTML = '<option value="title">Title</option><option value="artist">Artist</option><option value="recently_added">Most recently added</option><option value="most_played">Most played (30 days)</option>';
    section.prepend(sort);
    els.sortSelect = sort;
    els.view = section;
  }
  els.controls = installSearch({ ...els, isEnabled });
  return els;
}

const optionsButton = ({ searchResults }) => searchResults.querySelector('[aria-haspopup="menu"]');

async function searchFor(els, query) {
  els.searchInput.value = query;
  els.btnSearch.click();
  await vi.waitFor(() => expect(optionsButton(els)).not.toBeNull());
}

function menuItem(els, action) {
  optionsButton(els).click();
  return els.searchResults.querySelector(`[role="menuitem"][data-action="${action}"]`);
}

describe("search requests", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders only the newest search response", async () => {
    const resolvers = [];
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => {
      resolvers.push(resolve);
    })));
    const els = setup();
    els.searchInput.value = "old";
    els.btnSearch.click();
    els.searchInput.value = "new";
    els.searchInput.dispatchEvent(new KeyboardEvent("keydown", {
      key: "Enter",
      bubbles: true,
    }));

    resolvers[1](jsonResponse({ results: [{ path: "new.mp3", title: "Newest" }] }));
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Newest"));
    resolvers[0](jsonResponse({ results: [{ path: "old.mp3", title: "Stale" }] }));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(els.searchResults.textContent).not.toContain("Stale");
    vi.unstubAllGlobals();
  });

  it("puts Track info first in one Options menu and opens it from the track cell", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({
      results: [{ path: "M:/music/song.flac", title: "Song" }],
    }))));
    const els = setup();
    const onEditPoints = vi.fn();
    els.searchResults.addEventListener("autodj:edit-points", (event) => onEditPoints(event.detail));
    await searchFor(els, "song");
    const row = els.searchResults.firstElementChild;
    const [track, actions] = row.cells;
    expect(row.cells).toHaveLength(2);
    expect(actions.querySelectorAll('button:not([role="menuitem"])')).toHaveLength(1);
    expect(optionsButton(els).getAttribute("aria-label")).toBe("Options for Song");
    const menu = actions.querySelector('[role="menu"]');
    expect(menu.hidden).toBe(true);
    expect([...menu.children].map((item) => item.textContent)).toEqual(["Track info", "Play now", "Play next", "Add to queue"]);
    track.focus();
    track.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    const details = { path: "M:/music/song.flac", kind: "music" };
    expect(onEditPoints).toHaveBeenLastCalledWith({ ...details, opener: track });
    menuItem(els, "info").click();
    expect(onEditPoints).toHaveBeenLastCalledWith({ ...details, opener: actions });
    vi.unstubAllGlobals();
  });

  it("does not render a response after the search input is cleared", async () => {
    let resolveSearch;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => {
      resolveSearch = resolve;
    })));
    const els = setup();
    els.searchInput.value = "old";
    els.btnSearch.click();
    els.searchInput.value = "";
    els.searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    resolveSearch(jsonResponse({
      results: [{ path: "old.mp3", title: "Stale result" }],
    }));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(els.searchResults.textContent).toBe("");
    // A plain search input is not a combobox: aria-expanded on it makes
    // NVDA announce "collapsed" on a field with no popup.
    expect(els.searchInput.hasAttribute("aria-expanded")).toBe(false);
    vi.unstubAllGlobals();
  });

  it("announces a failed mutation, restores its control and leaves focus alone", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        results: [{ path: "song.mp3", title: "Song" }],
      }))
      .mockResolvedValueOnce(jsonResponse({ detail: "Queue unavailable" }, 503)));
    const els = setup();
    await searchFor(els, "song");
    const mutation = menuItem(els, "play-now");
    mutation.click();
    els.searchInput.focus();

    await vi.waitFor(() => expect(els.queueAnnounce.textContent)
      .toContain("Queue unavailable"));
    expect(mutation.getAttribute("aria-disabled")).toBe("false");
    expect(document.activeElement).toBe(els.searchInput);
    vi.unstubAllGlobals();
  });
});

describe("search feedback is visible", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("says the result list is capped when the server returns a full page", async () => {
    const results = Array.from({ length: 100 }, (_, i) => ({
      path: `/m/${i}.mp3`, artist: "A", title: `T${i}`,
    }));
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ results }))));
    const els = setup();
    els.searchInput.value = "love";
    els.btnSearch.click();

    await vi.waitFor(() => expect(els.searchCount.textContent).not.toBe(""));
    expect(els.searchCount.textContent).toContain("the first 100 matches");
    // The count stays on screen instead of being wiped after a dwell.
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(els.searchCount.textContent).not.toBe("");
    vi.unstubAllGlobals();
  });

  it("shows a failed queue add in the sighted status line", async () => {
    const els = setup();
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({ results: [{ path: "/m/gone.mp3", title: "Gone Track" }] }))
      .mockResolvedValueOnce(jsonResponse({ detail: "That track is no longer in the library." }, 404)));
    await searchFor(els, "gone");

    menuItem(els, "add").click();
    const toast = document.querySelector("#status-toast");
    await vi.waitFor(() => expect(toast.textContent).toBe(
      "Could not add Gone Track to the queue. That track is no longer in the library.",
    ));
    expect(toast.hidden).toBe(false);
    expect(els.queueAnnounce.textContent).toBe(toast.textContent);
    vi.unstubAllGlobals();
  });

  it("says a failed Play next did not play next", async () => {
    const els = setup();
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({ results: [{ path: "/m/gone.mp3", title: "Gone Track" }] }))
      .mockResolvedValueOnce(jsonResponse({ detail: "That track is no longer in the library." }, 404)));
    await searchFor(els, "gone");

    menuItem(els, "play-next").click();
    await vi.waitFor(() => expect(els.queueAnnounce.textContent).toBe(
      "Could not play Gone Track next. That track is no longer in the library.",
    ));
    vi.unstubAllGlobals();
  });
});

describe("an add answered after a station switch (#70)", () => {
  it("says it was done on the station left, not that it could not be done", async () => {
    const els = setup();
    setKnownStations([{ slug: "default", name: "Main" }, { slug: "night", name: "Night" }]);
    let answer;
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({ results: [{ path: "/m/some.mp3", title: "Some Track" }] }))
      .mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; })));
    try {
      await searchFor(els, "some");
      menuItem(els, "add").click();
      await vi.waitFor(() => expect(answer).toBeTypeOf("function"));
      selectStation("night");
      answer(jsonResponse({ ok: true }));
      await vi.waitFor(() => expect(els.queueAnnounce.textContent)
        .toBe("Done on Main, the station this page has just left."));
    } finally {
      selectStation("default");
      vi.unstubAllGlobals();
    }
  });
});

describe("search result actions", () => {
  it("explains unavailable queue actions while keeping Track info usable", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse({ results: [{ path: "a.mp3", title: "Alpha" }] }));
    vi.stubGlobal("fetch", fetchImpl);
    const els = setup();
    await searchFor(els, "alpha");
    const reason = "Start the station to change the queue.";
    els.controls.setQueueDisabledReason(reason);
    const add = menuItem(els, "add");
    expect(add.getAttribute("aria-disabled")).toBe("true");
    expect(document.getElementById(add.getAttribute("aria-describedby")).textContent).toBe(reason);
    add.click();
    await vi.waitFor(() => expect(els.queueAnnounce.textContent).toBe(reason));
    expect(fetchImpl).toHaveBeenCalledOnce();

    const info = els.searchResults.querySelector('[role="menuitem"][data-action="info"]');
    expect(info.getAttribute("aria-disabled")).toBe("false");
    const edit = vi.fn();
    els.searchResults.addEventListener("autodj:edit-points", edit);
    info.click();
    expect(edit).toHaveBeenCalledOnce();
    els.controls.setQueueDisabledReason("");
    expect(add.getAttribute("aria-disabled")).toBe("false");
    vi.unstubAllGlobals();
  });

  it("confirms Play next without claiming another track was replaced", async () => {
    const fetchImpl = vi.fn((url) => Promise.resolve(url.startsWith("/api/search")
      ? jsonResponse({ results: [{ path: "a.mp3", title: "Alpha", artist: "Band" }] })
      : jsonResponse({ ok: true })));
    vi.stubGlobal("fetch", fetchImpl);
    const els = setup();
    els.searchInput.value = "alpha";
    els.btnSearch.click();
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Alpha"));
    menuItem(els, "play-next").click();
    await vi.waitFor(() => expect(els.queueAnnounce.textContent)
      .toBe("Band — Alpha plays next."));
  });

  it("Play next puts the track after the current one; Add to queue appends", async () => {
    const fetchImpl = vi.fn((url) => Promise.resolve(url.startsWith("/api/search")
      ? jsonResponse({ results: [{ path: "a.mp3", title: "Alpha" }] })
      : jsonResponse({ ok: true })));
    vi.stubGlobal("fetch", fetchImpl);
    const els = setup();
    els.searchInput.value = "alpha";
    els.btnSearch.click();
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Alpha"));

    menuItem(els, "play-next").click();
    await vi.waitFor(() => expect(els.queueAnnounce.textContent).toBe("Alpha plays next."));
    menuItem(els, "add").click();
    await vi.waitFor(() => expect(els.queueAnnounce.textContent).toBe("Added Alpha to queue."));

    const posts = fetchImpl.mock.calls.filter(([url]) => !url.startsWith("/api/search"))
      .map(([url, init]) => [url, JSON.parse(init.body)]);
    expect(posts).toEqual([
      ["/api/play-next", { path: "a.mp3", now: false }],
      ["/api/queue/add", { path: "a.mp3" }],
    ]);
    vi.unstubAllGlobals();
  });
});

describe("library browsing", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("keeps the focused result menu and Track info shortcut through a quiet refresh", async () => {
    const a = { path: "a.mp3", title: "A" };
    const b = { path: "b.mp3", title: "B" };
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({ results: [a, b], total: 2 }))
      .mockResolvedValueOnce(jsonResponse({ results: [b, { ...a, title: "Updated A" }], total: 2 })));
    const els = setupBrowser({ view: true });
    els.view.hidden = false;
    await els.controls.refresh();
    const row = els.searchResults.firstElementChild;
    const track = row.cells[0];
    track.focus();
    track.dispatchEvent(new Event("contextmenu", { bubbles: true, cancelable: true }));
    const info = track.querySelector('[role="menuitem"][data-action="info"]');
    await vi.waitFor(() => expect(document.activeElement).toBe(info));
    await els.controls.refresh();
    expect(els.searchResults.lastElementChild).toBe(row);
    expect(document.activeElement).toBe(info);
    expect(track.getAttribute("aria-label")).toBe("Updated A");
    info.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(document.activeElement).toBe(track);
    const onEdit = vi.fn();
    els.searchResults.addEventListener("autodj:edit-points", (event) => onEdit(event.detail));
    track.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(onEdit).toHaveBeenCalledWith({ path: "a.mp3", kind: "music", opener: track });
    vi.unstubAllGlobals();
  });

  it("loads when its view opens, sorts quietly, and retains rows while cancelling late replies", async () => {
    const pending = [];
    const fetchImpl = vi.fn(() => new Promise((resolve) => pending.push(resolve)));
    vi.stubGlobal("fetch", fetchImpl);
    let enabled = false;
    const els = setupBrowser({ view: true, isEnabled: () => enabled });
    els.view.hidden = false;
    document.dispatchEvent(new CustomEvent("autodj:view"));
    expect(fetchImpl).not.toHaveBeenCalled();
    enabled = true;
    void els.controls.refresh();
    expect(fetchImpl.mock.calls[0][0]).toContain("sort=title");
    pending[0](jsonResponse({ results: [{ path: "a.mp3", title: "A" }], total: 101, offset: 0 }));
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("A"));
    els.sortSelect.value = "most_played";
    els.sortSelect.focus();
    els.sortSelect.dispatchEvent(new Event("change"));
    expect(fetchImpl.mock.calls[1][0]).toContain("sort=most_played&station=");
    expect(fetchImpl.mock.calls[1][0]).toContain("offset=0");
    pending[1](jsonResponse({ results: [{ path: "b.mp3", title: "B" }], total: 1, offset: 0 }));
    await vi.waitFor(() => expect(els.searchCount.textContent).toContain("1 track"));
    expect(els.searchCount.getAttribute("aria-live")).toBe("off");
    expect(els.queueAnnounce.textContent).toBe("");
    expect(document.activeElement).toBe(els.sortSelect);
    els.sortSelect.value = "artist";
    els.sortSelect.dispatchEvent(new Event("change"));
    els.view.hidden = true;
    document.dispatchEvent(new CustomEvent("autodj:view"));
    pending[2](jsonResponse({ results: [{ path: "late.mp3", title: "Late" }], total: 1 }));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(els.searchResults.textContent).toContain("B");
    expect(els.searchResults.textContent).not.toContain("Late");
    expect(els.searchCount.textContent).toBe("");
    const row = els.searchResults.firstElementChild;
    els.view.hidden = false;
    document.dispatchEvent(new CustomEvent("autodj:view"));
    expect(els.searchResults.firstElementChild).toBe(row);
    expect(fetchImpl).toHaveBeenCalledTimes(3);
    vi.unstubAllGlobals();
  });

  it("delays only the latest Browse selection and cancels speech when leaving", async () => {
    vi.useFakeTimers();
    try {
      const pending = [];
      vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => pending.push(resolve))));
      const els = setupBrowser({ view: true });
      els.view.hidden = false;
      const change = (control, value) => {
        control.value = value;
        control.focus();
        control.dispatchEvent(new Event("change"));
      };
      change(els.kindSelect, "liner");
      pending[0](jsonResponse({ results: [{ path: "a", title: "A" }], total: 12 }));
      await vi.advanceTimersByTimeAsync(0);
      expect(els.searchCount.textContent).toContain("12 tracks");
      await vi.advanceTimersByTimeAsync(499);
      expect(els.queueAnnounce.textContent).toBe("");
      change(els.folderSelect, "folder:9");
      pending[1](jsonResponse({ results: [], total: 0 }));
      await vi.advanceTimersByTimeAsync(499);
      expect(els.queueAnnounce.textContent).toBe("");
      await vi.advanceTimersByTimeAsync(2);
      expect(els.queueAnnounce.textContent).toBe("No tracks");
      expect(document.activeElement).toBe(els.folderSelect);
      change(els.sortSelect, "artist");
      pending[2](jsonResponse({ results: [{ path: "b", title: "B" }], total: 3 }));
      await vi.advanceTimersByTimeAsync(0);
      await vi.advanceTimersByTimeAsync(501);
      expect(els.queueAnnounce.textContent).toBe("No tracks");
      els.view.hidden = true;
      document.dispatchEvent(new CustomEvent("autodj:view"));
      await vi.advanceTimersByTimeAsync(600);
      expect(els.queueAnnounce.textContent).toBe("No tracks");
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });

  it("browses blank queries by kind, carries liner kind to Edit points, and pages by 100", async () => {
    const fetchImpl = vi.fn((url) => {
      const parsed = new URL(url, "http://localhost");
      const offset = Number(parsed.searchParams.get("offset"));
      return Promise.resolve(jsonResponse({
        results: [{ path: offset ? "N:/voice/next.wav" : "N:/voice/liner.wav", title: offset ? "Next liner" : "Liner", kind: "liner" }],
        total: 101, offset, limit: 100,
      }));
    });
    vi.stubGlobal("fetch", fetchImpl);
    const els = setupBrowser();
    els.kindSelect.value = "liner";
    els.folderSelect.value = "folder:9";
    els.btnSearch.click();
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Liner"));
    expect(fetchImpl.mock.calls[0][0]).toBe("/api/library/tracks?kind=liner&offset=0&limit=100&source_id=9&station=default");
    expect(els.nextPage.disabled).toBe(false);
    let editDetail;
    els.searchResults.addEventListener("autodj:edit-points", (event) => { editDetail = event.detail; }, { once: true });
    const edit = menuItem(els, "info");
    edit.click();
    expect(editDetail).toEqual({ path: "N:/voice/liner.wav", kind: "liner", opener: edit.closest("td") });
    els.nextPage.focus();
    els.nextPage.click();
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Next liner"));
    expect(fetchImpl.mock.calls[1][0]).toContain("offset=100");
    expect(document.activeElement).toBe(els.previousPage);
    vi.unstubAllGlobals();
  });

  it("allows manual queue actions for beds while keeping Track info available", async () => {
    const fetchImpl = vi.fn(() => Promise.resolve(jsonResponse({
      results: [{ path: "N:/beds/ambience.wav", title: "Rain", kind: "bed" }], total: 1, offset: 0,
    })));
    vi.stubGlobal("fetch", fetchImpl);
    const els = setupBrowser();
    els.kindSelect.value = "bed";
    els.btnSearch.click();
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Rain"));
    expect(fetchImpl.mock.calls[0][0]).toBe("/api/library/tracks?kind=bed&offset=0&limit=100&station=default");
    optionsButton(els).click();
    expect([...els.searchResults.querySelector('[role="menu"]').children].map((item) => item.textContent)).toEqual(["Track info", "Play now", "Play next", "Add to queue"]);
    let editDetail;
    els.searchResults.addEventListener("autodj:edit-points", (event) => { editDetail = event.detail; });
    els.searchResults.querySelector('[role="menuitem"][data-action="info"]').click();
    expect(editDetail).toMatchObject({ path: "N:/beds/ambience.wav", kind: "bed" });
    menuItem(els, "add").click();
    await vi.waitFor(() => expect(fetchImpl).toHaveBeenCalledTimes(2));
    expect(fetchImpl.mock.calls[1][0]).toBe("/api/queue/add");
    expect(JSON.parse(fetchImpl.mock.calls[1][1].body)).toEqual({ path: "N:/beds/ambience.wav" });
    vi.unstubAllGlobals();
  });

  it("ignores stale browser replies and failures after a newer browse starts", async () => {
    const resolvers = [];
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve, reject) => resolvers.push({ resolve, reject }))));
    const els = setupBrowser();
    els.btnSearch.click();
    els.kindSelect.value = "liner";
    els.kindSelect.dispatchEvent(new Event("change", { bubbles: true }));
    resolvers[1].resolve(jsonResponse({ results: [{ path: "new.wav", title: "Newest", kind: "liner" }], total: 1, offset: 0 }));
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Newest"));
    resolvers[0].reject(new Error("aborted old request"));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(els.searchResults.textContent).toContain("Newest");
    expect(els.searchCount.textContent).not.toContain("Could not");
    vi.unstubAllGlobals();
  });

  it("does not steal focus when a page request finishes after the user moved to the query", async () => {
    let resolvePage;
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({ results: [{ path: "first.wav", title: "First" }], total: 101, offset: 0 }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolvePage = resolve; })));
    const els = setupBrowser();
    els.btnSearch.click();
    await vi.waitFor(() => expect(els.nextPage.disabled).toBe(false));
    els.nextPage.focus();
    els.nextPage.click();
    els.searchInput.focus();
    resolvePage(jsonResponse({ results: [{ path: "last.wav", title: "Last" }], total: 101, offset: 100 }));
    await vi.waitFor(() => expect(els.searchResults.textContent).toContain("Last"));
    expect(document.activeElement).toBe(els.searchInput);
    vi.unstubAllGlobals();
  });

  it("runs the search when Enter is pressed in Search text", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse({
      total: 2, offset: 0, results: [{ path: "a.mp3", title: "A" }, { path: "b.mp3", title: "B" }],
    })));
    vi.stubGlobal("fetch", fetchMock);
    const els = setupBrowser();
    els.searchInput.value = "song";
    els.searchInput.focus();
    els.searchInput.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await vi.waitFor(() => expect(els.searchCount.textContent).toBe("2 tracks"));
    expect(String(fetchMock.mock.calls[0][0])).toContain("q=song");
    vi.unstubAllGlobals();
  });

  it.each([
    ["composition", { isComposing: true }],
    ["legacy IME key code", { keyCode: 229 }],
  ])("leaves Enter for %s without searching", async (_label, composition) => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse({ results: [] })));
    vi.stubGlobal("fetch", fetchMock);
    const els = setupBrowser();
    els.searchInput.value = "song";
    const event = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...composition });
    els.searchInput.dispatchEvent(event);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(event.defaultPrevented).toBe(false);
    els.searchInput.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    vi.unstubAllGlobals();
  });

  it("selects Search text when focus arrives by keyboard or returns, not on a click", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    const els = setup();
    const input = els.searchInput;
    input.value = "old search";
    input.focus();
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, "old search".length]);
    // Focus put back after leaving (Tab away and back, or a return from results).
    els.btnSearch.focus();
    input.setSelectionRange(3, 3);
    input.focus();
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, "old search".length]);
    // A click into the unfocused field leaves the caret to the browser.
    els.btnSearch.focus();
    input.setSelectionRange(3, 3);
    input.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    input.focus();
    expect([input.selectionStart, input.selectionEnd]).toEqual([3, 3]);
    // The next keyboard focus selects again.
    els.btnSearch.focus();
    input.focus();
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, "old search".length]);
    vi.unstubAllGlobals();
  });
});
