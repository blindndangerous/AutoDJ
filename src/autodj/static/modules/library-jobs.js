// Library tools panel: index / enrich / analyse / prune / stats jobs.
// All controls are no-ops on pages that don't include the library
// section markup, so this module is safe to wire unconditionally.
//
import { confirmAction } from "./confirm-dialog.js";

// Live-region contract (NVDA repeat fix):
//   #lib-job-status is the ONLY announcing node in this panel.  It is
//   keyed on the job *phase* (idle / running / finished), never on the
//   clock, so a job that runs for two hours speaks exactly once when it
//   starts and once when it ends.  The ticking elapsed counter lives in
//   the sibling #lib-job-elapsed, which is aria-live="off" and therefore
//   silent no matter how often it changes.
//   #library-log is a named region, not a live one, holding one block
//   element per line, so NVDA's browse mode reads it a line per Down
//   Arrow.  Lines are appended, never rebuilt, so a reader inside the log
//   keeps their reading cursor.  It takes no focus: a focused log was read
//   whole.  Its name carries the line count ("Output, 42 lines").

import { failureText,
  captureAuthenticatedRequestEpoch,
  isAuthenticatedRequestCurrent,
  requestJson,
  withDisabled,
} from "./api-client.js";
import { fmtTime, setNoValue } from "./dom-helpers.js";
import { announceStatus, writeLive, writeQuietly } from "./live-region.js";

// The page has one Library panel.  Its memory: the phase last spoken, the
// log lines on screen, whether installLibraryJobs ran (only then does the
// panel fetch on its own; applyLibraryJobState alone just renders what it
// is given), and the latest job snapshot with which finished job has been
// followed up (full log, fresh stats) and which job's full log is shown.
let spokenPhase = null;
let shownLines = null;
let installed = false;
let latest = null;
let libraryRequest = requestJson;

function requestCurrent(epoch, request) {
  return isAuthenticatedRequestCurrent(epoch) && (!request.isCurrent || request.isCurrent());
}

// Write `text` into the live region only when the phase actually
// changed.  Repeated ticks carrying the same phase are silent.  quiet: the
// phase the page finds when it loads, shown but not said, so a reload does
// not say the last job's result (or its start) a second time (#329).
function setJobPhase(jobStatus, phase, text, { quiet = false } = {}) {
  if (!jobStatus) return;
  if (spokenPhase === phase) return;
  spokenPhase = phase;
  if (quiet) {
    writeQuietly(jobStatus, text);
    return;
  }
  writeLive(jobStatus, text);
}

// Errors are user-visible failures of a specific action, not a job
// phase.  They must always land, and they must not be wiped by the very
// next websocket tick — so they clear the phase memory instead of
// setting one, and the following tick re-establishes the real phase.
function reportJobError(jobStatus, text) {
  if (!jobStatus) return;
  spokenPhase = null;
  writeLive(jobStatus, text);
}

// The runner's own lines: the command it started ("[autodj-jobs] $ ...")
// and its exit trailer ("[autodj-jobs] exit 1 (elapsed 1.0s)").  Neither
// says why a job failed; its spawn and read errors do, so they stay.
const RUNNER_NOISE = /^\[autodj-jobs\] (\$ |exit )/;

// The last line the job itself printed, which carries a failure's reason
// (a prune safety abort, "No beets_db in config").
function lastOutputLine(job) {
  const lines = job.lines || [];
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = String(lines[i]).trim();
    if (line && !RUNNER_NOISE.test(line)) return line;
  }
  return "";
}

function finishedText(job) {
  const took = fmtTime(job.elapsed_seconds);
  if (job.exit_code === 0) return `${job.name} finished cleanly in ${took}.`;
  // A job the user stopped exits non-zero (1 on Windows), which is not
  // a failure worth an exit code.
  if (job.stopped) return `${job.name} stopped after ${took}.`;
  const reason = lastOutputLine(job);
  return `${job.name} exited with code ${job.exit_code} after ${took}.`
    + (reason ? ` ${reason}` : "");
}

// Shift+J: the job's state on demand.  A running job's progress is the
// percentage from its progress bar when it prints one; the bar itself
// (block characters, counts, "1477.44file/s") is noise when spoken.
export function libraryJobStatusText(job) {
  if (!job || !job.name) return "No library job has run.";
  if (job.running) {
    const percent = /(\d{1,3})(?:\.\d+)?%/.exec(lastOutputLine(job));
    return `${job.name} running, ${fmtTime(job.elapsed_seconds)} elapsed`
      + (percent ? `, ${percent[1]} percent done.` : ".");
  }
  if (job.exit_code != null) return finishedText(job);
  return "No library job has run.";
}

function updateJobStatus(job, jobStatus, jobElapsed, quiet = false) {
  // Silent clock.  Never announced: the node is aria-live="off".
  if (jobElapsed) {
    const elapsed = job.running
      ? `${fmtTime(Number(job.elapsed_seconds) || 0)} elapsed`
      : "";
    if (jobElapsed.textContent !== elapsed) jobElapsed.textContent = elapsed;
  }
  if (!jobStatus) return;

  if (job.running) {
    setJobPhase(jobStatus, `running:${job.name}`, `${job.name} running.`, { quiet });
    return;
  }
  if (job.exit_code != null) {
    setJobPhase(jobStatus, `finished:${job.name}:${job.exit_code}`, finishedText(job), { quiet });
    return;
  }
  if (!job.name) setJobPhase(jobStatus, "idle", "Idle.", { quiet });
}

// The count rides in the log's heading, which also names the region, so
// reaching either says how long the log is.  Not live: never spoken on
// its own as lines arrive.
function renderLogCount(libLog, count) {
  const counter = libLog.ownerDocument.getElementById("library-log-count");
  if (!counter) return;
  const text = count ? `, ${count} line${count === 1 ? "" : "s"}` : "";
  if (counter.textContent !== text) counter.textContent = text;
}

function emptyLogNote(libLog) {
  const note = libLog.ownerDocument.createElement("p");
  note.className = "lib-log-empty";
  note.textContent = "No job has run yet.";
  return note;
}

function logLine(libLog, text) {
  const line = libLog.ownerDocument.createElement("div");
  line.textContent = text;
  return line;
}

// Index of the first rendered line inside `lines`, or -1 when the two
// windows do not overlap (a brand-new job, or a reset log).
function slideOffset(rendered, lines) {
  for (let offset = 0; offset < rendered.length; offset++) {
    const tail = rendered.length - offset;
    if (tail > lines.length) continue;
    let matches = true;
    for (let i = 0; i < tail; i++) {
      if (rendered[offset + i] !== lines[i]) { matches = false; break; }
    }
    if (matches) return offset;
  }
  return -1;
}

// Append-only render.  The server sends a sliding 25-line window, so the
// head may fall off; drop exactly the vanished nodes and append exactly
// the new ones rather than replacing the whole subtree every second.
function renderLog(libLog, lines) {
  const rendered = shownLines;

  renderLogCount(libLog, lines.length);
  if (lines.length === 0) {
    if (!rendered || rendered.length !== 0) {
      libLog.replaceChildren(emptyLogNote(libLog));
      shownLines = [];
    }
    return;
  }

  const offset = rendered && rendered.length ? slideOffset(rendered, lines) : -1;
  let kept = 0;
  if (offset < 0) {
    libLog.replaceChildren();
  } else {
    kept = rendered.length - offset;
    for (let i = 0; i < offset; i++) {
      if (libLog.firstChild) libLog.removeChild(libLog.firstChild);
    }
  }
  for (let i = kept; i < lines.length; i++) {
    libLog.appendChild(logLine(libLog, lines[i]));
  }
  shownLines = lines.slice();
}

// The websocket carries only the last 25 log lines, which cut a Stats
// report short.  Once a job has finished, fetch the log the server keeps
// (GET /api/library/job) and add the missing head in front of what is
// already shown, so a reader part-way down the log keeps their place.
function renderFullLog(libLog, lines) {
  const rendered = shownLines || [];
  const head = lines.length - rendered.length;
  const isSuffix = rendered.length > 0 && head >= 0
    && rendered.every((line, i) => line === lines[head + i]);
  if (!isSuffix) {
    shownLines = null;
    renderLog(libLog, lines);
    return;
  }
  if (head === 0) return;
  renderLogCount(libLog, lines.length);
  const fragment = libLog.ownerDocument.createDocumentFragment();
  for (const line of lines.slice(0, head)) fragment.appendChild(logLine(libLog, line));
  libLog.insertBefore(fragment, libLog.firstChild);
  shownLines = lines.slice();
}

async function followUpFinishedJob(els, job, request = libraryRequest) {
  const epoch = captureAuthenticatedRequestEpoch();
  // Index stats change after index, enrich, analyse and prune.  Quiet: the
  // finish announcement is the one thing said.
  void refreshLibStats(els, null, { quiet: true, request });
  if (!els.libLog) return;
  let full;
  try {
    full = await request("/api/library/job");
  } catch (_errorValue) {
    return;  // The last 25 lines stay on screen.
  }
  if (!requestCurrent(epoch, request)) return;
  const current = latest;
  if (!full || full.running || full.started_at !== job.started_at
      || !current || current.job.started_at !== job.started_at) return;
  current.fullLogFor = job.started_at;
  renderFullLog(els.libLog, Array.isArray(full.lines) ? full.lines : []);
}

function runningJobName() {
  return latest && latest.job.running ? latest.job.name : null;
}

// Run buttons stay enabled while a job runs (a disabled button drops
// focus and says nothing about why).  Pressing one says which job holds
// the single slot, through the page status region so #lib-job-status
// keeps its one-announcement-per-phase contract.
function reportBusy(els, name) {
  const doc = (els.jobStatus || els.libLog)?.ownerDocument || globalThis.document;
  announceStatus(doc.getElementById("sr-status"),
    `A job is already running: ${name}.  Wait for it to finish, or press Stop running job.`,
    { dwellMs: 5000, force: true });
}

export function installLibraryJobs(els, { request = requestJson, getLibrary = null, now = () => Date.now(),
  interval = (callback, delay) => setInterval(callback, delay), cancelInterval = clearInterval } = {}) {
  const {
    runIndex, runEnrich, runAnalyse, runPrune, runStats, runStop,
    indexLimit, statsRefresh,
    statCount,
  } = els;
  libraryRequest = request;
  installed = true;
  let owner = getLibrary?.();
  let generation = 0;
  let polling = null;
  let lastPollAt = -Infinity;
  let snapshot = null;
  let snapshotAt = -Infinity;
  let snapshotGeneration = 0;
  let loadError = null;
  const doc = els.libLog?.ownerDocument;
  let timer = null;

  function start() {
    if (timer === null && getLibrary && els.libLog) timer = interval(() => { void update(); }, 2000);
  }

  function visible() {
    return doc?.visibilityState !== "hidden"
      && !els.libLog?.closest("[hidden], details:not([open])");
  }

  function captureRequest() {
    if (!getLibrary) return request;
    const library = getLibrary();
    const mine = generation;
    const captured = (url, options) => request(`${url}${url.includes("?") ? "&" : "?"}library=${encodeURIComponent(library)}`, options);
    captured.isCurrent = () => generation === mine && getLibrary() === library;
    return captured;
  }

  function clear() {
    if (timer !== null) cancelInterval(timer);
    timer = null;
    generation += 1;
    owner = getLibrary?.();
    polling = null;
    lastPollAt = -Infinity;
    snapshot = null;
    snapshotAt = -Infinity;
    snapshotGeneration += 1;
    loadError = null;
    spokenPhase = null;
    shownLines = null;
    latest = null;
    if (els.libLog) renderLog(els.libLog, []);
    if (els.jobElapsed) els.jobElapsed.textContent = "";
    if (els.jobStatus) writeQuietly(els.jobStatus, "Loading library job status.");
    for (const node of [els.statCount, els.statAvgBpm, els.statWithKey, els.statWithGenre, els.statWithEnergy]) {
      if (node) node.textContent = "";
    }
  }

  function resetSelection() {
    const running = timer !== null;
    clear();
    if (running) start();
  }

  async function update(state = null, { force = false } = {}) {
    if (!getLibrary || !els.libLog) return;
    if (owner !== getLibrary()) resetSelection();
    if (state?.library_job) {
      snapshot = state.library_job;
      snapshotAt = now();
    }
    if (snapshot?.library_id === owner && now() - snapshotAt < 2000) {
      snapshotGeneration += 1;
      loadError = null;
      applyLibraryJobState({ library_job: snapshot }, els, captureRequest());
      return;
    }
    if (!force && (!visible() || now() - lastPollAt < 2000)) return;
    if (polling) return polling;
    lastPollAt = now();
    const seen = snapshotGeneration;
    const selectedRequest = captureRequest();
    const epoch = captureAuthenticatedRequestEpoch();
    const task = (async () => {
      try {
        const job = await selectedRequest("/api/library/job?tail=25");
        if (requestCurrent(epoch, selectedRequest) && seen === snapshotGeneration) {
          loadError = null;
          applyLibraryJobState({ library_job: job }, els, selectedRequest);
        }
      } catch (error) {
        if (requestCurrent(epoch, selectedRequest) && seen === snapshotGeneration) {
          loadError = failureText("load current library job status", error);
          setJobPhase(els.jobStatus, "load-error", loadError);
        }
      }
    })();
    polling = task;
    try { await task; } finally { if (polling === task) polling = null; }
  }

  if (runIndex) {
    runIndex.addEventListener("click", (event) => {
      const limit = parseInt(indexLimit && indexLimit.value, 10);
      const args = !isNaN(limit) && limit > 0 ? ["--limit", String(limit)] : [];
      void _run(els, "index", args, event.currentTarget, captureRequest());
    });
  }
  if (runEnrich) runEnrich.addEventListener("click", (event) => void _run(els, "enrich", [], event.currentTarget, captureRequest()));
  if (runAnalyse) runAnalyse.addEventListener("click", (event) => void _run(els, "analyse", [], event.currentTarget, captureRequest()));
  if (runPrune) runPrune.addEventListener("click", (event) => void _removeMissing(els, event.currentTarget, captureRequest()));
  if (runStats)  runStats.addEventListener("click",  (event) => void _run(els, "stats", [], event.currentTarget, captureRequest()));
  if (runStop) {
    runStop.addEventListener("click", (event) => {
      const control = event.currentTarget;
      const request = captureRequest();
      const epoch = captureAuthenticatedRequestEpoch();
      void withDisabled(control, () => request(
        "/api/library/stop", { method: "POST" },
      )).catch((errorValue) => {
        if (!requestCurrent(epoch, request)) return;
        reportJobError(
          els.jobStatus,
          failureText("stop library job", errorValue),
        );
      });
    });
  }
  if (statsRefresh) statsRefresh.addEventListener("click", (event) => {
    void refreshLibStats(els, event.currentTarget, { request: captureRequest() });
  });
  if (statCount) void refreshLibStats(els, null, { request: captureRequest() });
  return {
    start,
    update,
    clear,
    statusText: () => libraryJobStatusText(latest?.job),
    readStatus: async () => {
      if (owner !== getLibrary?.()) resetSelection();
      const selectedRequest = captureRequest();
      const epoch = captureAuthenticatedRequestEpoch();
      await update(null, { force: true });
      return requestCurrent(epoch, selectedRequest)
        ? loadError || libraryJobStatusText(latest?.job) : null;
    },
    refresh: async () => {
      if (getLibrary) resetSelection();
      await Promise.all([update(null, { force: true }), refreshLibStats(els, null, { quiet: true, request: captureRequest() })]);
    },
  };
}

async function _removeMissing(els, control, request = libraryRequest) {
  const epoch = captureAuthenticatedRequestEpoch();
  try {
    const preview = await withDisabled(control, () => request("/api/library/missing"));
    if (!requestCurrent(epoch, request)) return;
    if (!preview.ready) {
      reportJobError(els.jobStatus, "Run a complete, successful rescan before reviewing missing tracks.");
      return;
    }
    if (!preview.count) {
      setJobPhase(els.jobStatus, "missing:none", "No missing tracks to remove.");
      return;
    }
    const names = preview.tracks.map((track) =>
      `${[track.artist, track.title].filter(Boolean).join(" — ")}\n  ${track.path}`,
    );
    const remainder = preview.count > names.length ? `\n…and ${preview.count - names.length} more` : "";
    const doc = control.ownerDocument;
    const message = `Remove ${preview.count} missing catalog tracks? Saved cues and analysis are removed with their catalog records; audio files and play history are kept. Disconnected folders are protected.\n\n${names.join("\n")}${remainder}`;
    if (!await confirmAction(doc, {
      title: "Remove missing tracks",
      message,
      confirmLabel: "Remove tracks",
    })) return;
    if (!requestCurrent(epoch, request)) return;
    const allowMass = preview.requires_override && await confirmAction(doc, {
      title: "Confirm large removal",
      message: `${preview.percentage.toFixed(1)}% of catalog tracks are missing. Confirm removal of this large set? Audio files and play history remain unchanged.`,
      confirmLabel: "Confirm large removal",
    });
    if (!requestCurrent(epoch, request) || (preview.requires_override && !allowMass)) return;
    const result = await withDisabled(control, () => request("/api/library/remove-missing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: preview.token, confirmed: true, allow_mass: allowMass }),
    }));
    if (!requestCurrent(epoch, request)) return;
    setJobPhase(els.jobStatus, "missing:removed", `Removed ${result.removed} missing tracks; play history was kept.`);
    await refreshLibStats(els, null, { request });
  } catch (errorValue) {
    if (!requestCurrent(epoch, request)) return;
    reportJobError(els.jobStatus, failureText("remove missing tracks", errorValue));
  }
}

async function _run(els, name, args = [], control = null, request = libraryRequest) {
  const { jobStatus } = els;
  const running = runningJobName();
  if (running) {
    reportBusy(els, running);
    return;
  }
  const epoch = captureAuthenticatedRequestEpoch();
  try {
    await withDisabled(control, () => request("/api/library/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, args }),
    }));
    if (!requestCurrent(epoch, request)) return;
    // Seed the phase so the websocket tick that lands a fraction of a
    // second later does not speak the same thing again.
    setJobPhase(jobStatus, `running:${name}`, `${name} started.`);
  } catch (err) {
    if (!requestCurrent(epoch, request)) return;
    // Another page (or the CLI) started a job since the last push.
    if (err.status === 409 && runningJobName()) {
      reportBusy(els, runningJobName());
      return;
    }
    reportJobError(jobStatus, `Error starting ${name}: ${err.message || err}`);
  }
}

async function refreshLibStats(els, control = null, { quiet = false, request = libraryRequest } = {}) {
  const {
    statCount, statAvgBpm, statWithKey, statWithGenre, statWithEnergy,
  } = els;
  if (!statCount) return;
  const epoch = captureAuthenticatedRequestEpoch();
  try {
    const s = await withDisabled(control, () => request("/api/library/stats"));
    if (!requestCurrent(epoch, request)) return;
    statCount.textContent       = s.track_count;
    if (s.average_bpm) {
      statAvgBpm.textContent = `${s.average_bpm} (${s.tracks_with_bpm} tracks)`;
    } else {
      setNoValue(statAvgBpm, "None");
    }
    statWithKey.textContent     = s.tracks_with_key;
    statWithGenre.textContent   = s.tracks_with_genre;
    statWithEnergy.textContent  = s.tracks_with_energy;
    // Pressing Refresh stats when nothing changed rewrote identical
    // numbers, which is silent and looks like a dead button.  Confirm
    // every press (force), through the page-wide status region so the
    // job-phase region above keeps its own contract.
    if (control) {
      announceStatus(control.ownerDocument.getElementById("sr-status"),
        "Stats refreshed.", { dwellMs: 3000, force: true });
    }
  } catch (errorValue) {
    if (!requestCurrent(epoch, request) || quiet) return;
    reportJobError(
      els.jobStatus,
      failureText("load library stats", errorValue),
    );
  }
}

export function applyLibraryJobState(s, els, request = libraryRequest) {
  const { libLog, jobStatus, jobElapsed } = els;
  const job = s && s.library_job;
  if (!job || !libLog) return;
  const previous = latest;
  const current = {
    job,
    finishedFor: previous ? previous.finishedFor : null,
    fullLogFor: previous ? previous.fullLogFor : null,
  };
  latest = current;
  // The first state after the page loads was said on the page before.
  updateJobStatus(job, jobStatus, jobElapsed, previous === null);
  // The full log of this finished job is already shown; the websocket's
  // 25-line window would cut it back down.
  if (job.running || current.fullLogFor !== job.started_at) {
    renderLog(libLog, job.lines || []);
  }
  const finished = !job.running && job.exit_code != null && job.started_at != null;
  if (finished && current.finishedFor !== job.started_at && installed) {
    current.finishedFor = job.started_at;
    void followUpFinishedJob(els, job, request);
  }
}
