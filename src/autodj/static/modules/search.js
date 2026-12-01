// Track search and browse share one result grid and its row actions.

import { fmtTrack, reconcileRows, selectOnFocus } from "./dom-helpers.js";
import { tableRow } from "./table-row.js";
import { installTableNavigation } from "./table-navigation.js";
import { createRowActionsMenu, installRowActionMenus, rowActionsCell } from "./row-actions-menu.js";
import { trackInfoAction } from "./track-info-action.js";
import { makeSay, announceStatus, writeQuietly, writeLive, showVisibleStatus, createSelectionAnnouncer } from "./live-region.js";
import { currentStation, onStationChange } from "./stations.js";
import { sendWithDmcaConfirm } from "./dmca-ui.js";
import { failureText,
  captureAuthenticatedRequestEpoch,
  isAuthenticatedRequestCurrent,
  markPending,
  requestJson,
  staleActionText,
  withDisabled,
} from "./api-client.js";

// Mirrors the `limit` default of GET /api/search (server.py).
const SEARCH_RESULT_LIMIT = 100;

// playNow(request) runs the Play now request and starts this page's
// audio in the same click; it resolves false when it has already said
// why nothing plays.
export function installSearch({
  searchInput, btnSearch, searchResults, searchCount, queueAnnounce,
  searchStatus = queueAnnounce,
  folderSelect, kindSelect, sortSelect, previousPage, nextPage,
  isEnabled = () => true,
  queueDisabledReason = "",
  playNow = async (request) => { await request(); return true; },
}) {
  if (!searchInput || !searchResults) return;
  // Typing after Tab, or after focus returns here, replaces the old search.
  selectOnFocus(searchInput);
  const browsing = Boolean(folderSelect && kindSelect && previousPage && nextPage);
  // The search in flight: a newer one, or emptying the field, aborts it.
  let searchRequest = null;
  let offset = 0;
  let total = 0;
  const tableNavigation = installTableNavigation(searchResults);
  installRowActionMenus(searchResults);
  const doc = searchResults.ownerDocument;
  const resultRows = new WeakMap();
  const selectionSpeech = createSelectionAnnouncer((message, request, epoch, station) => {
    if (request.signal.aborted || searchRequest !== request || !isEnabled()
      || !isAuthenticatedRequestCurrent(epoch) || station !== currentStation()
      || view?.hidden || searchResults.closest("details")?.open === false
      || searchResults.ownerDocument.hidden || !searchResults.isConnected) return;
    announceStatus(searchStatus, message, { mirror: false, force: true, dwellMs: 3000 });
  });

  // Announced once and shown once: announceStatus writes the region and
  // copies the same string into the visible #status-toast, so a failed
  // "Next" is no longer silent for a sighted user.
  const announce = makeSay(queueAnnounce, { dwellMs: 3000 });

  // #search-count is visible, so it keeps its text instead of being
  // wiped after a dwell; announceStatus still guarantees one write per
  // real change.
  // Searching again and getting the same number of hits is still a
  // completed search, so a repeated count has to be announced again --
  // except when the field is simply being emptied.
  function setCount(message, { mirror = false, tone = "info" } = {}) {
    announceStatus(searchCount, message,
      { mirror, tone, force: Boolean(message) });
  }

  function clearBrowse() {
    selectionSpeech.cancel();
    searchRequest?.abort();
    renderResults([]);
    setCount("");
    if (previousPage) previousPage.disabled = true;
    if (nextPage) nextPage.disabled = true;
  }

  async function doSearch(pageOffset = 0, { quiet = false, selection = false } = {}) {
    const selected = selection ? selectionSpeech.start() : null;
    if (!selection) selectionSpeech.cancel();
    if (!isEnabled()) return;
    const q = searchInput.value.trim();
    if (!q && !browsing) {
      clearBrowse();
      return;
    }
    searchRequest?.abort();
    const request = searchRequest = new AbortController();
    const epoch = captureAuthenticatedRequestEpoch();
    const station = currentStation();
    const count = (message) => {
      if (selection) {
        writeQuietly(searchCount, message);
        selected(message, request, epoch, station);
      } else if (quiet) writeQuietly(searchCount, message);
      else writeLive(searchCount, message);
    };
    setCount("");
    let data;
    try {
      let url;
      if (browsing) {
        const params = new URLSearchParams({ kind: kindSelect.value, offset: String(pageOffset), limit: "100" });
        if (sortSelect) params.set("sort", sortSelect.value);
        if (sortSelect?.value === "most_played") params.set("station", station);
        if (q) params.set("q", q);
        if (folderSelect.value.startsWith("folder:")) params.set("source_id", folderSelect.value.slice("folder:".length));
        url = `/api/library/tracks?${params}`;
      } else url = `/api/search?q=${encodeURIComponent(q)}`;
      data = await withDisabled(btnSearch, () => requestJson(url, { signal: request.signal }));
    } catch (errorValue) {
      if (request.signal.aborted || !isAuthenticatedRequestCurrent(epoch) || station !== currentStation()) return;
      if (browsing && searchRequest !== request) return;
      const message = failureText("search", errorValue);
      if (browsing) {
        writeLive(searchCount, message);
        showVisibleStatus(message, searchResults.ownerDocument, { tone: "error" });
      } else setCount(message, { mirror: true, tone: "error" });
      if (!browsing) searchInput.focus();
      return;
    }
    if (request.signal.aborted || searchRequest !== request || !isAuthenticatedRequestCurrent(epoch) || station !== currentStation()) return;
    const results = data.results || [];

    if (results.length === 0) {
      renderResults([], browsing ? "No tracks" : `No results for "${q}".`);
      total = browsing ? Number(data.total || 0) : 0;
      offset = browsing ? Number(data.offset ?? pageOffset) : 0;
      if (browsing) {
        count("No tracks");
        updatePages();
      } else setCount(`No results for "${q}".`);
      return;
    }

    renderResults(results);
    if (browsing) {
      total = Number(data.total ?? results.length);
      offset = Number(data.offset ?? pageOffset);
      count(`${total} track${total === 1 ? "" : "s"}`);
      updatePages();
      return;
    }
    // The server caps at SEARCH_RESULT_LIMIT; say so, otherwise a full
    // page of results silently pretends to be the whole library.
    const plural = results.length === 1 ? "" : "s";
    setCount(results.length >= SEARCH_RESULT_LIMIT
      ? `${results.length} result${plural} shown — the first `
        + `${SEARCH_RESULT_LIMIT} matches.  Refine the search to narrow it.`
      : `${results.length} result${plural} found.`);
  }

  function updatePages() {
    if (!browsing) return;
    const focused = searchResults.ownerDocument.activeElement;
    previousPage.disabled = offset <= 0;
    nextPage.disabled = offset + 100 >= total;
    if ((focused === previousPage || focused === nextPage) && focused.disabled) {
      const target = !previousPage.disabled ? previousPage : !nextPage.disabled ? nextPage : btnSearch;
      target?.focus();
    }
  }

  function changePage(delta) {
    const nextOffset = Math.max(0, offset + delta * 100);
    void doSearch(nextOffset);
  }

  if (btnSearch) btnSearch.addEventListener("click", () => doSearch());
  searchInput.addEventListener("keydown", (e) => {
    // Enter can confirm an IME candidate instead of requesting a search.
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") doSearch();
  });
  // Collapse results when input is cleared.
  searchInput.addEventListener("input", () => {
    if (browsing) {
      offset = 0;
      clearBrowse();
    } else if (!searchInput.value.trim()) clearBrowse();
  });
  if (browsing) {
    for (const select of [folderSelect, kindSelect].filter(Boolean)) {
      select.addEventListener("change", () => { offset = 0; void doSearch(0, { selection: true }); });
    }
    sortSelect?.addEventListener("change", () => { offset = 0; void doSearch(0, { quiet: true }); });
    previousPage.addEventListener("click", () => changePage(-1));
    nextPage.addEventListener("click", () => changePage(1));
  }

  const view = searchResults.closest("section[data-view]");
  const browseCard = searchResults.closest("details");
  browseCard?.addEventListener("toggle", () => {
    if (!browseCard.open) selectionSpeech.cancel();
  });
  function refresh() {
    if (browsing && view && !view.hidden && isEnabled()) return doSearch(0, { quiet: true });
  }
  if (browsing && view) {
    searchResults.ownerDocument.addEventListener("autodj:view", () => {
      // Track info keeps a return target in these rows. Cancel late replies
      // when leaving, but retain completed results and their focus targets.
      if (view.hidden) { selectionSpeech.cancel(); searchRequest?.abort(); }
      else if (!searchResults.childElementCount) void refresh();
    });
    onStationChange(() => { clearBrowse(); queueMicrotask(() => void refresh()); });
  }

  function createResultRow(track) {
    const kind = track.kind || "music";
    const info = trackInfoAction(searchResults, { path: track.path, kind });
    const text = doc.createTextNode("");
    const row = tableRow(doc, [text]);
    const menu = createRowActionsMenu({ doc, name: "", status: queueAnnounce });
    row.append(rowActionsCell(doc, menu));
    const pending = new Set();
    const play = (id, label) => ({ id, label, disabled: pending.has(id),
      disabledReason: queueDisabledReason,
      run: (button, origin) => {
        pending.add(id);
        update();
        markPending(button, true);
        return playResult(track, row.dataset.rowName, id, origin).finally(() => {
          pending.delete(id);
          update();
          if (!pending.size) markPending(button, false);
        });
      },
    });
    const update = () => menu.update(row.dataset.rowName, [
      { ...info, run(button, opener) {
        selectionSpeech.cancel();
        // The editor loads before switching views. A pending browse must
        // keep its opener while that request completes.
        searchRequest?.abort();
        return info.run(button, opener);
      } },
      play("play-now", "Play now"),
      play("play-next", "Play next"),
      play("add", "Add to queue"),
    ]);
    resultRows.set(row, { menu, text, update });
    return row;
  }

  function updateResultRow(row, track) {
    const name = fmtTrack(track);
    if (row.dataset.rowName === name) return;
    const { text, update } = resultRows.get(row);
    row.dataset.rowName = name;
    text.data = name;
    // Keep a context menu in the Track cell while its label changes.
    const cell = row.cells[0];
    if ("menuLabel" in cell.dataset) cell.setAttribute("aria-label", name);
    update();
  }

  function renderResults(tracks, emptyText = "") {
    const previous = [...searchResults.children];
    const { rows } = reconcileRows(searchResults, tracks, (track) => JSON.stringify([track.kind || "music", track.path]),
      createResultRow, updateResultRow, {
        rowSelector: "tr", controlSelector: ":scope > td", focusSelector: ":scope > td",
        focusControl: (active) => active?.closest?.("td"), fallback: searchInput,
      });
    const retained = new Set(rows);
    for (const row of previous) if (!retained.has(row)) resultRows.get(row)?.menu.close();
    if (emptyText) {
      const row = tableRow(doc, [emptyText], { colspan: [2], nameIndex: -1 });
      row.cells[0].className = "no-results";
      searchResults.append(row);
    }
    tableNavigation.refresh();
  }

  async function playResult({ path }, name, action, opener) {
    selectionSpeech.cancel();
    const epoch = captureAuthenticatedRequestEpoch();
    const now = action === "play-now";
    const next = action === "play-next";
    // Play now and Play next go to the head of the queue; Add to queue
    // appends.  In DMCA mode a song over a limit waits for "Queue anyway".
    const url = now || next ? "/api/play-next" : "/api/queue/add";
    const fields = now || next ? { path, now } : { path };
    const request = (confirm, voice = {}) => requestJson(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...fields, ...(confirm ? { confirm: true } : {}), ...voice }),
    });
    // Called synchronously in the click (and in the "Play anyway" click):
    // a page that never pressed Play unlocks its audio inside the gesture.
    const send = (confirm, voice) => now ? playNow(() => request(confirm, voice)) : request(confirm, voice);
    try {
      const sent = await sendWithDmcaConfirm(doc, send, { now, opener });
      if (!isAuthenticatedRequestCurrent(epoch)) return;
      if (!sent) {
        announce(`${name} was not ${now ? "played" : "queued"}.`);
        return;
      }
      // Play now resolves false when it has already said why nothing plays.
      if (now && !sent.value) return;
      const over = sent.confirmed ? ", over the DMCA limit" : "";
      announce(now ? `Playing ${name} now${over}.`
        : next ? `${name} plays next${over}.`
          : `Added ${name} to queue${over}.`);
    } catch (errorValue) {
      if (!isAuthenticatedRequestCurrent(epoch)) return;
      // Answered after a station switch: done, or not, on the old station.
      const left = staleActionText(errorValue);
      if (left) {
        announce(left, errorValue.actionDone ? "info" : "error");
        return;
      }
      const failed = now ? `Could not play ${name} now.`
        : next ? `Could not play ${name} next.`
          : `Could not add ${name} to the queue.`;
      announce(`${failed} ${errorValue.message}`, "error");
    }
  }
  function setQueueDisabledReason(reason) {
    if (reason === queueDisabledReason) return;
    queueDisabledReason = reason;
    for (const row of searchResults.children) resultRows.get(row)?.update();
  }
  return { refresh, clear: clearBrowse, setQueueDisabledReason };
}
