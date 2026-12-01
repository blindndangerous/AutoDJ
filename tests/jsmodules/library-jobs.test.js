import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeEach, describe, expect, it, vi } from "vitest";

// The module remembers the page's one Library panel, so every test gets
// a fresh copy.
let applyLibraryJobState;
let installLibraryJobs;
let libraryJobStatusText;
beforeEach(async () => {
  vi.resetModules();
  ({ applyLibraryJobState, installLibraryJobs, libraryJobStatusText } = await import(
    "../../src/autodj/static/modules/library-jobs.js"));
});

function makeEls() {
  document.body.innerHTML =
    '<p id="status">Idle.</p><p id="elapsed" aria-live="off"></p><div id="log"></div>';
  return {
    jobStatus: document.querySelector("#status"),
    jobElapsed: document.querySelector("#elapsed"),
    libLog: document.querySelector("#log"),
  };
}

// One element per line: NVDA's browse mode reads one per Down Arrow.
// Text nodes joined by newlines in a <pre> are not a line each for it.
function logLines(log) {
  return [...log.childNodes].map((node) => {
    expect(node.tagName).toBe("DIV");
    return node.textContent;
  });
}

// One live-region announcement == one batch of text landing in the node.
// Replacing textContent removes the old text node and adds a new one, so
// count the additions: that is exactly the number of times a screen
// reader would speak.
function watch(node) {
  const records = [];
  const observer = new window.MutationObserver((r) => records.push(...r));
  observer.observe(node, { childList: true, characterData: true, subtree: true });
  return {
    records,
    // Count text landing in the node whichever way it got there: replacing
    // textContent swaps the child node, but a firstChild.data write would
    // report as characterData and must not slip past as "silent".
    announcements: () => records.filter(
      (r) => r.addedNodes.length > 0 || r.type === "characterData",
    ).length,
    stop: () => observer.disconnect(),
  };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("selected library job ownership", () => {
  it("continues visible-panel polling without station state updates and stops after auth clearing", async () => {
    const els = makeEls();
    const request = vi.fn(async () => ({ name: "analyse", running: true, lines: ["current output"] }));
    let tick;
    const interval = vi.fn(callback => { tick = callback; return 17; });
    const cancelInterval = vi.fn();
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other", interval, cancelInterval });
    controls.start();
    expect(interval).toHaveBeenCalledWith(expect.any(Function), 2000);
    tick();
    await settle();
    expect(els.libLog.textContent).toBe("current output");
    controls.clear();
    expect(cancelInterval).toHaveBeenCalledWith(17);
    expect(controls.statusText()).toBe("No library job has run.");
  });

  it("reuses matching station snapshots and limits another library to a short poll every two seconds", async () => {
    const els = makeEls();
    const request = vi.fn(async () => ({ name: null, running: false, lines: [] }));
    let time = 0;
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other", now: () => time });
    await controls.update({ library_job: { library_id: "other", name: "index", running: true, lines: ["station tail"] } });
    expect(request).not.toHaveBeenCalled();
    expect(els.libLog.textContent).toBe("station tail");
    await controls.update({ library_job: { library_id: "main", name: null, running: false, lines: [] } });
    expect(request).toHaveBeenCalledWith("/api/library/job?tail=25&library=other", undefined);
    time = 1000;
    await controls.update();
    expect(request).toHaveBeenCalledTimes(1);
    time = 2000;
    await controls.update();
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("skips hidden-panel polling and refreshes spoken status on demand", async () => {
    const els = makeEls();
    els.libLog.hidden = true;
    const request = vi.fn(async () => ({ name: "analyse", running: true, elapsed_seconds: 12, lines: [] }));
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other" });
    await controls.update();
    expect(request).not.toHaveBeenCalled();
    expect(await controls.readStatus()).toContain("analyse running");
    expect(request).toHaveBeenCalledTimes(1);
    controls.clear();
    expect(controls.statusText()).toBe("No library job has run.");
  });

  it("pauses polling inside a collapsed tools card and reads status on demand", async () => {
    const els = makeEls();
    const card = document.createElement("details");
    card.innerHTML = "<summary>Library tools</summary>";
    document.body.append(card);
    card.append(els.libLog);
    const request = vi.fn(async () => ({ name: "analyse", running: true, lines: [] }));
    let time = 0;
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other", now: () => time });
    for (time of [0, 2000, 4000]) await controls.update();
    expect(request).not.toHaveBeenCalled();
    expect(await controls.readStatus()).toContain("analyse running");
    card.open = true;
    time = 6000;
    await controls.update();
    expect(request).toHaveBeenCalledTimes(2);
    card.open = false;
    time = 8000;
    await controls.update();
    expect(request).toHaveBeenCalledTimes(2);
  });

  it.each([false, true])("reports a failed status request with a cached job of %s", async (cached) => {
    const els = makeEls();
    const request = vi.fn(async () => {
      throw new Error("Offline");
    });
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other", now: () => 3000 });
    if (cached) applyLibraryJobState({
      library_job: { name: "analyse", running: true, elapsed_seconds: 12, lines: [] },
    }, els);
    expect(await controls.readStatus()).toBe("Could not load current library job status: Offline");
    request.mockResolvedValue({ name: "index", running: true, elapsed_seconds: 2, lines: [] });
    expect(await controls.readStatus()).toContain("index running");
  });

  it("reports the failure shared by a poll and simultaneous status requests", async () => {
    const els = makeEls();
    const delayed = Promise.withResolvers();
    const request = vi.fn(() => delayed.promise);
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other" });
    const poll = controls.update();
    const first = controls.readStatus();
    const second = controls.readStatus();
    delayed.reject(new Error("Offline"));
    await poll;
    expect(await first).toBe("Could not load current library job status: Offline");
    expect(await second).toBe("Could not load current library job status: Offline");
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("reads a newer station snapshot when the joined poll fails late", async () => {
    const els = makeEls();
    const delayed = Promise.withResolvers();
    const request = vi.fn(() => delayed.promise);
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other" });
    const poll = controls.update();
    const spoken = controls.readStatus();
    await controls.update({ library_job: {
      library_id: "other", name: "index", running: true, elapsed_seconds: 8, lines: [],
    } });
    delayed.reject(new Error("Offline"));
    await poll;
    expect(await spoken).toBe("index running, 0:08 elapsed.");
    expect(request).toHaveBeenCalledTimes(1);
  });

  it.each(["success", "failure"])("keeps a newer matching station snapshot after a late poll %s", async (outcome) => {
    const els = makeEls();
    const delayed = Promise.withResolvers();
    const request = vi.fn(() => delayed.promise);
    const controls = installLibraryJobs(els, { request, getLibrary: () => "other" });
    const poll = controls.update();
    await controls.update({ library_job: { library_id: "other", name: "index", running: true, lines: ["new snapshot"] } });
    if (outcome === "success") delayed.resolve({ name: "index", running: true, lines: ["old poll"] });
    else delayed.reject(new Error("Offline"));
    await poll;
    expect(els.libLog.textContent).toBe("new snapshot");
    expect(els.jobStatus.textContent).toBe("index running.");
  });

  it("does not let delayed statistics replace the newly selected library", async () => {
    const els = makeEls();
    for (const key of ["statCount", "statAvgBpm", "statWithKey", "statWithGenre", "statWithEnergy"]) {
      els[key] = document.createElement("span");
      document.body.append(els[key]);
    }
    let library = "main";
    const old = Promise.withResolvers();
    const request = vi.fn(async url => {
      if (url === "/api/library/stats?library=main") return old.promise;
      if (url.includes("/stats")) return { track_count: 7, tracks_with_key: 4, tracks_with_genre: 5, tracks_with_energy: 6 };
      return { name: null, running: false, lines: [] };
    });
    const controls = installLibraryJobs(els, { request, getLibrary: () => library });
    library = "other";
    await controls.refresh();
    old.resolve({ track_count: 99 });
    await settle();
    expect(els.statCount.textContent).toBe("7");
  });

  // ADR-0023-13.
  it("loads the selected library job and uses its owner for Stop and the spoken status", async () => {
    const els = makeEls();
    els.runStop = document.createElement("button");
    document.body.append(els.runStop);
    let library = "other";
    const request = vi.fn(async (url) => url.endsWith("/job?tail=25&library=other")
      ? { name: "analyse", running: true, elapsed_seconds: 12, lines: ["other analysis"] }
      : { stopped: true });
    const controls = installLibraryJobs(els, { request, getLibrary: () => library });
    await controls.update();
    expect(els.jobStatus.textContent).toBe("analyse running.");
    expect(els.libLog.textContent).toBe("other analysis");
    expect(controls.statusText()).toContain("analyse running");
    els.runStop.click();
    await settle();
    expect(request).toHaveBeenCalledWith("/api/library/stop?library=other", { method: "POST" });
    library = "main";
    await controls.refresh();
    expect(controls.statusText()).toBe("No library job has run.");
  });

  it("discards old library replies even after a switch away and back", async () => {
    const els = makeEls();
    let library = "main";
    const old = Promise.withResolvers();
    const request = vi.fn().mockImplementationOnce(() => old.promise)
      .mockResolvedValue({ name: "index", running: true, elapsed_seconds: 1, lines: ["new owner"] });
    const controls = installLibraryJobs(els, { request, getLibrary: () => library });
    const previous = controls.update();
    library = "other";
    await controls.refresh();
    library = "main";
    await controls.refresh();
    old.resolve({ name: "analyse", running: true, elapsed_seconds: 900, lines: ["old owner"] });
    await previous;
    expect(els.libLog.textContent).toBe("new owner");
    expect(controls.statusText()).toContain("index running");
  });

  it("clears a previous library's busy state before starting a job in the new library", async () => {
    const els = makeEls();
    els.runAnalyse = document.createElement("button");
    document.body.append(els.runAnalyse);
    let library = "main";
    const request = vi.fn(async (url) => url === "/api/library/job?tail=25&library=main"
      ? { name: "index", running: true, elapsed_seconds: 1, lines: [] }
      : { name: null, running: false, lines: [] });
    const controls = installLibraryJobs(els, { request, getLibrary: () => library });
    await controls.update();
    library = "other";
    await controls.refresh();
    els.runAnalyse.click();
    await settle();
    expect(request).toHaveBeenCalledWith("/api/library/run?library=other", expect.objectContaining({ method: "POST" }));
  });
});

describe("library job live region", () => {
  it("announces a running job exactly once no matter how long it runs", async () => {
    const els = makeEls();
    const seen = watch(els.jobStatus);

    for (let t = 1; t <= 120; t++) {
      applyLibraryJobState(
        { library_job: { name: "index", running: true, elapsed_seconds: t, lines: [] } },
        els,
      );
    }
    await settle();

    expect(els.jobStatus.textContent).toBe("index running.");
    expect(seen.announcements()).toBe(1);
    expect(els.jobElapsed.textContent).toBe("2:00 elapsed");
    seen.stop();
  });

  it("keeps the ticking clock out of the live region", async () => {
    const els = makeEls();
    const seen = watch(els.jobElapsed);

    for (const t of [1, 2, 3]) {
      applyLibraryJobState(
        { library_job: { name: "index", running: true, elapsed_seconds: t, lines: [] } },
        els,
      );
    }
    await settle();

    // The clock node mutates freely; it is aria-live="off" so nothing speaks.
    expect(seen.records.length).toBeGreaterThan(1);
    expect(els.jobElapsed.getAttribute("aria-live")).toBe("off");
    expect(els.jobStatus.textContent).toBe("index running.");
    seen.stop();
  });

  it("announces each phase change exactly once and repeats nothing", async () => {
    const els = makeEls();
    const seen = watch(els.jobStatus);

    applyLibraryJobState(
      { library_job: { name: "index", running: true, elapsed_seconds: 1, lines: [] } },
      els,
    );
    await settle();
    expect(seen.announcements()).toBe(1);

    const finished = {
      library_job: {
        name: "index", running: false, elapsed_seconds: 61.4, exit_code: 0, lines: [],
      },
    };
    applyLibraryJobState(finished, els);
    // The first phase was shown quietly; the region is turned on and the
    // finish goes in a moment later.
    await vi.waitFor(() => expect(els.jobStatus.textContent).toBe("index finished cleanly in 1:01."));
    expect(seen.announcements()).toBe(2);

    for (let i = 0; i < 10; i++) applyLibraryJobState(finished, els);
    await settle();
    expect(seen.announcements()).toBe(2);
    expect(els.jobElapsed.textContent).toBe("");
    seen.stop();
  });

  it("announces a non-zero exit once, in whole seconds, with its reason", async () => {
    const els = makeEls();
    const seen = watch(els.jobStatus);

    applyLibraryJobState({
      library_job: {
        name: "prune", running: false, elapsed_seconds: 4.7, exit_code: 2,
        lines: ["Scanning index", "Refusing to prune: most files are missing.", ""],
      },
    }, els);
    await settle();

    expect(els.jobStatus.textContent).toBe(
      "prune exited with code 2 after 0:04. Refusing to prune: most files are missing.",
    );
    expect(seen.announcements()).toBe(1);
    seen.stop();
  });

  it("gives a failure's own last line as the reason, not the runner's trailer", () => {
    const els = makeEls();
    applyLibraryJobState({
      library_job: {
        name: "enrich", running: false, elapsed_seconds: 1, exit_code: 1,
        lines: [
          "[autodj-jobs] $ autodj enrich",
          "Error: No [library] beets_db in config — enrich requires beets.",
          "[autodj-jobs] exit 1 (elapsed 1.0s)",
        ],
      },
    }, els);

    expect(els.jobStatus.textContent).toBe(
      "enrich exited with code 1 after 0:01. Error: No [library] beets_db in config — enrich requires beets.",
    );
  });

  it("speaks a running job's percentage on Shift+J instead of its progress bar", () => {
    expect(libraryJobStatusText({
      name: "prune", running: true, elapsed_seconds: 27.2,
      lines: ["Pruning:  43%|████▎     | 32919/76728 [00:22<00:29, 1477.44file/s]"],
    })).toBe("prune running, 0:27 elapsed, 43 percent done.");
    expect(libraryJobStatusText({
      name: "stats", running: true, elapsed_seconds: 65,
      lines: ["[autodj-jobs] $ autodj stats", "Loading faiss."],
    })).toBe("stats running, 1:05 elapsed.");
  });

  it("reports a job the user stopped as stopped, not as an exit code", () => {
    const els = makeEls();
    applyLibraryJobState({
      library_job: {
        name: "enrich", running: false, elapsed_seconds: 417, exit_code: 1,
        stopped: true, lines: [],
      },
    }, els);

    expect(els.jobStatus.textContent).toBe("enrich stopped after 6:57.");
  });

  it("does not re-announce the start click on the next websocket tick", async () => {
    document.body.innerHTML = `
      <button id="run-index">Index</button>
      <p id="status">Idle.</p><p id="elapsed" aria-live="off"></p><div id="log"></div>`;
    const els = {
      runIndex: document.querySelector("#run-index"),
      jobStatus: document.querySelector("#status"),
      jobElapsed: document.querySelector("#elapsed"),
      libLog: document.querySelector("#log"),
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(
      new globalThis.Response("{}", { headers: { "Content-Type": "application/json" } }),
    )));
    installLibraryJobs(els);
    const seen = watch(els.jobStatus);

    els.runIndex.click();
    await vi.waitFor(() => expect(els.jobStatus.textContent).toBe("index started."));
    const afterClick = seen.announcements();
    expect(afterClick).toBe(1);

    applyLibraryJobState(
      { library_job: { name: "index", running: true, elapsed_seconds: 0.6, lines: [] } },
      els,
    );
    await settle();
    expect(els.jobStatus.textContent).toBe("index started.");
    expect(seen.announcements()).toBe(afterClick);
    seen.stop();
    vi.unstubAllGlobals();
  });

  it("says a phase that comes while the reload's result is still quiet (#329)", async () => {
    vi.useFakeTimers();
    try {
      const els = makeEls();
      els.jobStatus.setAttribute("aria-live", "polite");
      const written = [];
      new window.MutationObserver(() => written.push(
        [els.jobStatus.textContent, els.jobStatus.getAttribute("aria-live")],
      )).observe(els.jobStatus, { childList: true, characterData: true, subtree: true });
      applyLibraryJobState({ library_job: {
        name: "analyse", running: false, elapsed_seconds: 92, exit_code: 0, started_at: 1, lines: [],
      } }, els);
      await vi.advanceTimersByTimeAsync(200);
      expect(els.jobStatus.getAttribute("aria-live")).toBe("off");
      // A new job starts inside the quiet second: the region is on before
      // its words go in, so they are said.
      applyLibraryJobState({ library_job: {
        name: "index", running: true, elapsed_seconds: 0, started_at: 2, lines: [],
      } }, els);
      expect(els.jobStatus.getAttribute("aria-live")).toBe("polite");
      expect(els.jobStatus.textContent).toBe("analyse finished cleanly in 1:32.");
      await vi.advanceTimersByTimeAsync(100);
      expect(written).toEqual([
        ["analyse finished cleanly in 1:32.", "off"],
        ["index running.", "polite"],
      ]);
      // The quiet second's own timer changes nothing afterwards.
      await vi.advanceTimersByTimeAsync(1000);
      expect(els.jobStatus.getAttribute("aria-live")).toBe("polite");
      expect(written).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the last job's result after a reload without saying it again (#329)", async () => {
    vi.useFakeTimers();
    try {
      const els = makeEls();
      els.jobStatus.setAttribute("aria-live", "polite");
      const written = [];
      new window.MutationObserver(() => written.push(
        [els.jobStatus.textContent, els.jobStatus.getAttribute("aria-live")],
      )).observe(els.jobStatus, { childList: true, characterData: true, subtree: true });
      const finished = (startedAt) => ({ library_job: {
        name: "analyse", running: false, elapsed_seconds: 92, exit_code: 0,
        started_at: startedAt, lines: [],
      } });

      // The page's first state: shown with the region off.
      applyLibraryJobState(finished(1), els);
      await vi.advanceTimersByTimeAsync(0);
      expect(els.jobStatus.textContent).toBe("analyse finished cleanly in 1:32.");
      expect(written).toEqual([["analyse finished cleanly in 1:32.", "off"]]);
      await vi.advanceTimersByTimeAsync(1000);
      expect(els.jobStatus.getAttribute("aria-live")).toBe("polite");

      // The next job's start and end are said, once each.
      applyLibraryJobState({ library_job: {
        name: "index", running: true, elapsed_seconds: 1, started_at: 2, lines: [],
      } }, els);
      await vi.advanceTimersByTimeAsync(0);
      applyLibraryJobState({ library_job: {
        name: "index", running: false, elapsed_seconds: 2, exit_code: 0, started_at: 2, lines: [],
      } }, els);
      await vi.advanceTimersByTimeAsync(0);
      expect(written.slice(1)).toEqual([
        ["index running.", "polite"],
        ["index finished cleanly in 0:02.", "polite"],
      ]);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("library job log", () => {
  it("appends new lines instead of rewriting the whole log", async () => {
    const els = makeEls();
    const seen = watch(els.libLog);

    applyLibraryJobState({
      library_job: { name: "index", running: true, elapsed_seconds: 1, lines: ["one"] },
    }, els);
    await settle();
    expect(logLines(els.libLog)).toEqual(["one"]);
    const afterFirst = seen.records.length;

    // Identical payload -> no DOM work at all.
    for (let i = 0; i < 5; i++) {
      applyLibraryJobState({
        library_job: { name: "index", running: true, elapsed_seconds: 2, lines: ["one"] },
      }, els);
    }
    await settle();
    expect(seen.records).toHaveLength(afterFirst);

    // One new line -> exactly one appended node, nothing removed.
    applyLibraryJobState({
      library_job: {
        name: "index", running: true, elapsed_seconds: 3, lines: ["one", "two"],
      },
    }, els);
    await settle();
    expect(logLines(els.libLog)).toEqual(["one", "two"]);
    const appended = seen.records.slice(afterFirst);
    expect(appended).toHaveLength(1);
    expect(appended[0].addedNodes).toHaveLength(1);
    expect(appended[0].removedNodes).toHaveLength(0);
    seen.stop();
  });

  it("drops only the trimmed head when the server window slides", async () => {
    const els = makeEls();
    applyLibraryJobState({
      library_job: {
        name: "index", running: true, elapsed_seconds: 1, lines: ["a", "b", "c"],
      },
    }, els);
    await settle();
    const seen = watch(els.libLog);

    // Server keeps only the last 25 lines; here the window slides by one.
    applyLibraryJobState({
      library_job: {
        name: "index", running: true, elapsed_seconds: 2, lines: ["b", "c", "d"],
      },
    }, els);
    await settle();

    expect(logLines(els.libLog)).toEqual(["b", "c", "d"]);
    const removed = seen.records.reduce((n, r) => n + r.removedNodes.length, 0);
    const added = seen.records.reduce((n, r) => n + r.addedNodes.length, 0);
    expect(removed).toBe(1);
    expect(added).toBe(1);
    seen.stop();
  });

  it("names the log with its line count instead of taking focus", async () => {
    // A focusable log was read whole, in one utterance, when it got focus.
    // The log takes no focus; its heading, which names the region, says
    // how many lines it holds.
    const html = readFileSync(join(process.cwd(), "src/autodj/static/index.html"), "utf8");
    const template = document.createElement("template");
    template.innerHTML = html;
    const log = template.content.querySelector("#library-log");
    expect(log.hasAttribute("tabindex")).toBe(false);
    const heading = template.content.querySelector(`#${log.getAttribute("aria-labelledby")}`);
    expect(heading.querySelector("#library-log-count")).not.toBeNull();

    const els = makeEls();
    document.body.insertAdjacentHTML("afterbegin",
      '<h3 id="heading">Output<span id="library-log-count"></span></h3>');
    const name = () => document.querySelector("#heading").textContent;
    applyLibraryJobState({ library_job: { name: "", running: false, lines: [] } }, els);
    expect(name()).toBe("Output");
    applyLibraryJobState({
      library_job: { name: "stats", running: true, elapsed_seconds: 1, lines: ["one"] },
    }, els);
    expect(name()).toBe("Output, 1 line");
    applyLibraryJobState({
      library_job: { name: "stats", running: true, elapsed_seconds: 2, lines: ["one", "two"] },
    }, els);
    expect(name()).toBe("Output, 2 lines");
  });

  it("shows the empty note when no job has run", async () => {
    const els = makeEls();
    applyLibraryJobState({
      library_job: { name: "", running: false, lines: [] },
    }, els);
    await settle();
    expect(els.libLog.textContent).toContain("No job has run yet");
    expect(els.jobStatus.textContent).toBe("Idle.");
  });
});

describe("library job controls", () => {
  it("restores the clicked control and announces checked request failures", async () => {
    document.body.innerHTML = '<button id="stop">Stop</button><p id="status"></p>';
    let resolve;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((done) => { resolve = done; })));
    const runStop = document.querySelector("#stop");
    const jobStatus = document.querySelector("#status");
    installLibraryJobs({ runStop, jobStatus });

    runStop.click();
    expect(runStop.disabled).toBe(true);
    resolve(new globalThis.Response(JSON.stringify({ detail: "Nothing is running" }), {
      status: 409,
      headers: { "Content-Type": "application/json" },
    }));
    await vi.waitFor(() => expect(jobStatus.textContent)
      .toContain("Nothing is running"));
    expect(runStop.disabled).toBe(false);
    vi.unstubAllGlobals();
  });

  it("does not render stats completed after authenticated expiry", async () => {
    document.body.innerHTML = `
      <button id="stats">Stats</button>
      <p id="status"></p>
      <span id="count"></span>
      <span id="average"></span>
      <span id="key"></span>
      <span id="genre"></span>
      <span id="energy"></span>
    `;
    let resolveStats;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => {
      resolveStats = resolve;
    })));
    const apiClient = await import("../../src/autodj/static/modules/api-client.js");
    const statCount = document.querySelector("#count");
    installLibraryJobs({
      jobStatus: document.querySelector("#status"),
      statCount,
      statAvgBpm: document.querySelector("#average"),
      statWithKey: document.querySelector("#key"),
      statWithGenre: document.querySelector("#genre"),
      statWithEnergy: document.querySelector("#energy"),
    });

    await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    apiClient.invalidateAuthenticatedRequestEpoch?.();
    resolveStats(new globalThis.Response(JSON.stringify({
      average_bpm: 120,
      track_count: 99,
      tracks_with_bpm: 80,
      tracks_with_energy: 60,
      tracks_with_genre: 70,
      tracks_with_key: 50,
    }), {
      headers: { "Content-Type": "application/json" },
    }));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(statCount.textContent).toBe("");
    vi.unstubAllGlobals();
  });

  it("confirms every Refresh stats press, even when the numbers are unchanged", async () => {
    document.body.innerHTML = `
      <button id="refresh">Refresh stats</button>
      <p id="status"></p><div id="sr-status"></div>
      <span id="count"></span><span id="average"></span><span id="key"></span>
      <span id="genre"></span><span id="energy"></span>`;
    const stats = {
      average_bpm: 120, track_count: 99, tracks_with_bpm: 80,
      tracks_with_energy: 60, tracks_with_genre: 70, tracks_with_key: 50,
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new globalThis.Response(
      JSON.stringify(stats), { headers: { "Content-Type": "application/json" } },
    ))));
    const region = document.querySelector("#sr-status");
    installLibraryJobs({
      jobStatus: document.querySelector("#status"),
      statsRefresh: document.querySelector("#refresh"),
      statCount: document.querySelector("#count"),
      statAvgBpm: document.querySelector("#average"),
      statWithKey: document.querySelector("#key"),
      statWithGenre: document.querySelector("#genre"),
      statWithEnergy: document.querySelector("#energy"),
    });
    // The automatic load on install is not announced.
    await vi.waitFor(() => expect(document.querySelector("#count").textContent).toBe("99"));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(region.textContent).toBe("");

    const landed = [];
    new window.MutationObserver((records) => {
      for (const record of records) if (region.textContent) landed.push(record);
    }).observe(region, { childList: true, characterData: true, subtree: true });
    for (const expected of [1, 2]) {
      document.querySelector("#refresh").click();
      await vi.waitFor(() => expect(landed).toHaveLength(expected));
    }
    expect(region.textContent.trim()).toBe("Stats refreshed.");
    expect(document.querySelector("#status").textContent).toBe("");
    vi.unstubAllGlobals();
  });
});

describe("library job follow-up", () => {
  const json = (body, status = 200) => Promise.resolve(new globalThis.Response(
    JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } },
  ));
  const stats = {
    track_count: 7, average_bpm: 120, tracks_with_bpm: 7,
    tracks_with_key: 1, tracks_with_genre: 2, tracks_with_energy: 3,
  };

  function setup(onJob) {
    document.body.innerHTML = `
      <p id="status">Idle.</p><p id="elapsed"></p><div id="log"></div>
      <span id="count"></span><span id="avg"></span><span id="key"></span>
      <span id="genre"></span><span id="energy"></span>
      <button id="run-stats">Stats</button><p id="sr-status"></p>
      <div id="status-toast" hidden></div>`;
    const fetchImpl = vi.fn((url) => (url === "/api/library/job?station=default" ? onJob() : json(stats)));
    vi.stubGlobal("fetch", fetchImpl);
    const $ = (id) => document.getElementById(id);
    const els = {
      jobStatus: $("status"), jobElapsed: $("elapsed"), libLog: $("log"),
      statCount: $("count"), statAvgBpm: $("avg"), statWithKey: $("key"),
      statWithGenre: $("genre"), statWithEnergy: $("energy"), runStats: $("run-stats"),
    };
    installLibraryJobs(els);
    return { els, fetchImpl };
  }

  const allLines = Array.from({ length: 40 }, (_, i) => `line ${i + 1}`);
  const finished = (lines) => ({ library_job: {
    name: "stats", running: false, exit_code: 0, started_at: 100,
    elapsed_seconds: 3, lines,
  } });

  it("fetches the full log once the job finishes and keeps the shown lines", async () => {
    const { els, fetchImpl } = setup(() => json({ ...finished(allLines).library_job }));
    applyLibraryJobState(finished(allLines.slice(-25)), els);
    const firstShown = els.libLog.firstChild;

    await vi.waitFor(() => expect(logLines(els.libLog)).toEqual(allLines));
    // The 25 lines already on screen are the same nodes: a reader inside
    // the log keeps their place.
    expect(els.libLog.childNodes[15]).toBe(firstShown);
    // The next push still carries only 25 lines; the full log stays.
    applyLibraryJobState(finished(allLines.slice(-25)), els);
    expect(logLines(els.libLog)).toEqual(allLines);
    expect(fetchImpl.mock.calls.filter(([url]) => url === "/api/library/job?station=default")).toHaveLength(1);
    await vi.waitFor(() => expect(els.statCount.textContent).toBe("7"));
    vi.unstubAllGlobals();
  });

  it("says which job is running instead of starting another", async () => {
    const { els, fetchImpl } = setup(() => json({}));
    applyLibraryJobState({ library_job: {
      name: "index", running: true, started_at: 5, elapsed_seconds: 1, lines: [],
    } }, els);
    const calls = fetchImpl.mock.calls.length;

    els.runStats.click();

    await vi.waitFor(() => expect(document.getElementById("sr-status").textContent)
      .toContain("A job is already running: index."));
    expect(fetchImpl.mock.calls.length).toBe(calls);
    expect(els.runStats.disabled).toBe(false);
    vi.unstubAllGlobals();
  });
});

describe("missing catalog track confirmation", () => {
  it("shows paths and data-retention details in the shared modal before removal", async () => {
    document.body.innerHTML = `
      <p id="status">Idle.</p><p id="elapsed" aria-live="off"></p><div id="log"></div>
      <button id="prune">Remove missing tracks</button>
      <dialog id="confirm-dialog" aria-labelledby="confirm-title" aria-describedby="confirm-message">
        <h2 id="confirm-title"></h2><p id="confirm-message"></p>
        <button id="confirm-accept"></button><button id="confirm-cancel"></button>
      </dialog>`;
    const dialog = document.querySelector("#confirm-dialog");
    dialog.showModal = () => { dialog.open = true; };
    dialog.close = () => {
      dialog.open = false;
      dialog.dispatchEvent(new Event("close"));
    };
    const fetchImpl = vi.fn((url) => Promise.resolve(new globalThis.Response(
      JSON.stringify(url === "/api/library/missing?station=default"
        ? { ready: true, count: 1, total: 20, percentage: 5, requires_override: false,
          tracks: [{ artist: "Artist", title: "Track", path: "Z:/Music/Track.flac" }], token: "fresh" }
        : { removed: 1, remaining: 19 }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    vi.stubGlobal("fetch", fetchImpl);
    const els = {
      jobStatus: document.querySelector("#status"),
      jobElapsed: document.querySelector("#elapsed"),
      libLog: document.querySelector("#log"),
      runPrune: document.querySelector("#prune"),
    };
    installLibraryJobs(els);

    els.runPrune.click();
    await vi.waitFor(() => expect(dialog.open).toBe(true));
    expect(document.querySelector("#confirm-message").textContent).toContain("Z:/Music/Track.flac");
    expect(document.querySelector("#confirm-message").textContent).toContain("play history are kept");
    document.querySelector("#confirm-accept").click();
    await vi.waitFor(() => expect(fetchImpl.mock.calls.some(([url]) => url === "/api/library/remove-missing?station=default")).toBe(true));
    expect(JSON.parse(fetchImpl.mock.calls.find(([url]) => url === "/api/library/remove-missing?station=default")[1].body))
      .toEqual({ token: "fresh", confirmed: true, allow_mass: false });
    vi.unstubAllGlobals();
  });
});
