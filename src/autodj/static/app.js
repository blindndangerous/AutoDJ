import { registerSettingsGroup, applySettingsDrafts, loadSettingsDrafts, resetSettingsDrafts, confirmSettingsNavigation, settingsDraftHolds, setSettingsProfile } from "./modules/settings-drafts.js";
// Pure helpers live in ./modules/dom-helpers.js.
import {
  isDebug,
  dbg,
  fmtTime,
  fmtTrack,
  escHtml,
  setNoValue,
  srSpeak,
} from "./modules/dom-helpers.js";
import {
  SIGNED_OUT_TEXT,
  bootstrapAuthenticatedApp,
  handleWebSocketAuthenticationClose,
  initAuthDialog,
  reconnectWebSocketAfterClose,
} from "./modules/auth.js";
import { failureText,
  captureAuthenticatedRequestEpoch,
  invalidateAuthenticatedRequestEpoch,
  isAuthenticatedRequestCurrent,
  isStaleStationReply,
  postJsonBestEffort,
  requestJson,
  requestJsonBestEffort,
  setAuthRequiredHandler,
  withDisabled,
} from "./modules/api-client.js";
import { installSeekController } from "./modules/seek-controller.js";
import { tableRow } from "./modules/table-row.js";
import { installTableNavigation } from "./modules/table-navigation.js";
import { createRowActionsMenu, installRowActionMenus, rowActionsCell } from "./modules/row-actions-menu.js";
import { trackInfoAction } from "./modules/track-info-action.js";
import { installLibraryFolders } from "./modules/library-folders.js";
import { installLibraries } from "./modules/libraries.js";
import { installLibrarySettings } from "./modules/library-settings.js";
import { showStaticText } from "./modules/beets-paths.js";
import { installCategoriesPanel } from "./modules/categories-panel.js";
import { installIntroRulesPanel } from "./modules/intro-rules-panel.js";
import { installShowsPanel } from "./modules/shows-panel.js";
import { installClockwheelPanel } from "./modules/clockwheel-panel.js";
import { describeStep } from "./modules/clockwheel-step.js";
import { installRotationTest } from "./modules/rotation-test.js";
import { installHourPreview } from "./modules/hour-preview.js";
import { installProgrammeReview } from "./modules/programme-review.js";
import { installSchedulerPanel } from "./modules/scheduler-panel.js";
import { installCartWall } from "./modules/cart-wall.js";
import { installVoiceTracker } from "./modules/voice-tracker.js";
import { installBedSettings } from "./modules/voice-beds.js";
import { installAdsPanel } from "./modules/ads-panel.js";
import { createStreamMode, createStreamSettings } from "./modules/stream-mode.js";
import { createRecordingControls } from "./modules/recording-controls.js";
import { installRelaySettings } from "./modules/relay-settings.js";
import { installLiveDesk } from "./modules/live-talk.js";
import { installLiveSettings } from "./modules/live-settings.js";
import { installNowPlayingSettings } from "./modules/nowplaying-settings.js";
import { createListenerControls } from "./modules/listener-controls.js";
import { installStreamFormats } from "./modules/stream-formats.js";
import { installListenerStats } from "./modules/listener-stats.js";
import { installPublicSettings } from "./modules/public-settings.js";
import { initSubtabs } from "./modules/subtabs.js";
import { installCardState } from "./modules/card-state.js";
import { installThemeSetting } from "./modules/theme.js";
import { confirmAction } from "./modules/confirm-dialog.js";
import { installSecureConnections } from "./modules/secure-connections.js";
import {
  DEFAULT_STATION,
  availableStations,
  controllingText,
  currentStation,
  installStationSwitcher,
  isOnAir,
  knownStations,
  onStationChange,
  rememberStationInAddress,
  selectStation,
  setKnownStations,
  pinnedStationApi,
  severalStations,
  stationEntry,
  stationFromAddress,
  stationName,
  stationWsPath,
} from "./modules/stations.js";

installCardState();

if (isDebug()) {
  console.log("[autodj] debug logging ENABLED " +
    "(disable with localStorage.removeItem('autodjDebug') " +
    "or remove ?debug=1 from URL).");
}

// ----------------------------------------------------------------
// DOM refs
// ----------------------------------------------------------------

const connStatus   = document.getElementById("conn-status");
const npTitle      = document.getElementById("now-playing-title");
const trackAnnounce = document.getElementById("track-announce");
const panelNow     = document.getElementById("panel-now");
const npIdle       = document.getElementById("now-playing-idle");
const npMeta       = document.getElementById("now-playing-meta");
const cueSummary   = document.getElementById("cue-summary");
const cueDetails   = document.getElementById("cue-details");
const progressFill = document.getElementById("progress-fill");
const progressLbl  = document.getElementById("progress-bar-label");
const nextText     = document.getElementById("next-track-text");
const btnPause     = document.getElementById("btn-pause");
const btnSkip      = document.getElementById("btn-skip");
const btnDiscovery = document.getElementById("btn-discovery");
const volSlider    = document.getElementById("vol");
const volPct       = document.getElementById("vol-pct");
const btnMute      = document.getElementById("btn-mute");
const searchInput  = document.getElementById("search-input");
const btnSearch    = document.getElementById("btn-search");
const searchResults= document.getElementById("search-results");
const searchCount  = document.getElementById("search-count");
const whyList      = document.getElementById("why-list");
const lyricsCard   = document.getElementById("lyrics-card");
const lyricsList   = document.getElementById("lyrics-list");
const queueList    = document.getElementById("queue-list");
const queueCount   = document.getElementById("queue-count");
const queueAnnounce= document.getElementById("queue-announce");
const badgesRow    = document.getElementById("now-playing-badges");
const eqLow        = document.getElementById("eq-low");
const eqMid        = document.getElementById("eq-mid");
const eqHigh       = document.getElementById("eq-high");
const eqLowVal     = document.getElementById("eq-low-value");
const eqMidVal     = document.getElementById("eq-mid-value");
const eqHighVal    = document.getElementById("eq-high-value");
const eqAnnounce   = document.getElementById("eq-announce");
// Settings card
const presetSelect    = document.getElementById("preset-select");
const transitionSelect= document.getElementById("transition-select");
const harmonicMode    = document.getElementById("harmonic-mode");
const djBeatmatch     = document.getElementById("dj-beatmatch");
const djDropMix       = document.getElementById("dj-drop-mix");
const djKeyShift      = document.getElementById("dj-key-shift");
const djPhraseAlign   = document.getElementById("dj-phrase-align");
const djOutroIntro    = document.getElementById("dj-outro-intro");
const djVocalGuard    = document.getElementById("dj-vocal-guard");
const pbEqDuck        = document.getElementById("pb-eq-duck");
const pbPickMode      = document.getElementById("pb-pick-mode");
const pbShowLyrics    = document.getElementById("pb-show-lyrics");
const pbAnchorSeed    = document.getElementById("pb-anchor-seed");
const pbReplayGain    = document.getElementById("pb-replaygain");
const pbBeatSyncFx    = document.getElementById("pb-beat-sync-fx");
const pbKeySyncFx     = document.getElementById("pb-key-sync-fx");
const pbBeatmatchSkip = document.getElementById("pb-beatmatch-on-skip");
const pbSkipStyle     = document.getElementById("pb-skip-style");
const lnTalkUp        = document.getElementById("ln-talk-up");
const lnMatchedIntroOnlyWithoutLiner = document.getElementById("ln-matched-intro-only-without-liner");
const pbTransitionMode = document.getElementById("pb-transition-mode");
const pbPostQueueSeed  = document.getElementById("pb-post-queue-seed");
const keyNotation     = document.getElementById("key-notation");
const keyPreferFlats  = document.getElementById("key-prefer-flats");
const bpmLo           = document.getElementById("bpm-lo");
const bpmHi           = document.getElementById("bpm-hi");
const discEnabled     = document.getElementById("disc-enabled");
const discEvery       = document.getElementById("disc-every");
const settingsStatus  = document.getElementById("settings-status");
const volAnnounce     = document.getElementById("vol-announce");
const btnListen       = document.getElementById("btn-listen");
const streamAudio     = document.getElementById("stream-audio");

// The browser gives an AudioWorklet only to an HTTPS or localhost page;
// without one the audio engine skips the four effects built on it.
document.getElementById("fx-https-note").hidden = "AudioWorkletNode" in window;

// Settings > Display and keys > Theme.  Kept per browser.
installThemeSetting();

// Settings > Announcements: track changes spoken on every tab, only while
// Now Playing shows (the default), or not at all.  Kept per browser; the
// old checkbox's "on" still means every tab.
const ANNOUNCE_KEY = "autodj.announceTrackChanges";
const OLD_ANNOUNCE_KEY = "autodj.announceTrackChangesEverywhere";
const announceTrackChanges = document.getElementById("announce-track-changes");
try {
  const storage = globalThis.localStorage;
  const canonical = storage?.getItem(ANNOUNCE_KEY);
  const legacy = storage?.getItem(OLD_ANNOUNCE_KEY);
  const saved = ["all", "now", "off"].includes(canonical) ? canonical : legacy === "on" ? "all" : "now";
  announceTrackChanges.value = saved;
  if (legacy != null) {
    if (canonical !== saved) storage.setItem(ANNOUNCE_KEY, saved);
    storage.removeItem(OLD_ANNOUNCE_KEY);
  }
} catch (_) {
  // Blocked storage: the default, for this page load.
}
let savedAnnouncementChoice = announceTrackChanges.value;
registerSettingsGroup({ panel: announceTrackChanges.closest('[id^="spanel-"]'), controls: [announceTrackChanges],
  read: () => ({ choice: announceTrackChanges.value }),
  write: (value) => { announceTrackChanges.value = value.choice; },
  persisted: () => ({ choice: localStorage.getItem(ANNOUNCE_KEY) || "now" }),
  commit(value) {
    localStorage.setItem(ANNOUNCE_KEY, value.choice);
    localStorage.removeItem(OLD_ANNOUNCE_KEY);
    savedAnnouncementChoice = value.choice;
  },
});

// Stream mode (`autodj serve --stream`): the server mixes, so this page is
// a remote plus an optional listener.  See modules/stream-mode.js.
const streamMode = createStreamMode({
  audio: streamAudio,
  button: btnListen,
  idleNote: document.getElementById("stream-idle-note"),
  srStatus: document.getElementById("sr-status"),
  // Listen here plays the station it was started on, whichever station the
  // page controls later (#70); a reconnect asks that station again.
  fetchInfo: () => requestJson(pinnedStationApi("/api/stream", listenStation)),
  // The stream never starts before it has the page's volume and mute.
  beforePlay: () => applyPageLevel(),
  canListen: () => !localOwner.owned && !localOwner.acquiring,
});
const relaySettings = installRelaySettings({
  doc: document,
  request: requestJson,
  post: (url, body, control, options) => postSettings(url, body, control, options),
  remove: async (url) => {
    try { await requestJson(url, { method: "DELETE" }); return true; }
    catch (err) { announceStatus(settingsStatus, failureText("remove relay", err), { tone: "error", force: true }); return false; }
  },
  announce: makeSay(settingsStatus, { tone: "success" }),
});
// Whether the listener has started playback with Play or Pause (or its
// hotkey), or pressed Listen here, on this page since signing in.  A page
// plays only after that: server pushes never start a deck
// (playbackEnabled), and the OS media Play key, which the system can send
// to any tab, restarts playback only on a page that opted in here.
let _playOptedIn = false;
let _listenOptedIn = false;
// The station Listen here plays: set when it starts.
let listenStation = DEFAULT_STATION;
btnListen.addEventListener("click", () => {
  _listenOptedIn = true;
  if (!streamMode.isListening()) listenStation = currentStation();
  void streamMode.toggleListen();
  renderListenContext();
});
// Settings subtabs (./modules/subtabs.js).  Stream shows only in stream mode.
initSubtabs(document.getElementById("settings-tabs"));
const settingsProfile = document.getElementById("settings-profile");
let settingsProfileTarget = "";
function resetSettingsProfileTarget() {
  settingsProfileTarget = "";
  if (settingsProfile) settingsProfile.value = "";
}
settingsProfile?.addEventListener("change", async () => {
  const next = settingsProfile.value;
  if (next === settingsProfileTarget) return;
  if (!await confirmSettingsNavigation()) {
    settingsProfile.value = settingsProfileTarget;
    return;
  }
  settingsProfileTarget = next;
  await setSettingsProfile(next);
});
// Settings > Stream > More formats: the AAC and Opus streams (#50).
const streamFormats = installStreamFormats({
  doc: document,
  refresh: () => { void streamSettings.refresh(); },
  srStatus: document.getElementById("sr-status"),
  settingsStatus,
});
// Settings > Stream.
const streamSettings = createStreamSettings({
  doc: document,
  fetchInfo: async () => {
    const info = await requestJson("/api/stream");
    streamFormats.fill(info);
    return info;
  },
  setAvailable: (available) => {
    relaySettings.setAvailable(available);
  },
  onRelays: (relays) => relaySettings.applyStatuses(relays),
  srStatus: document.getElementById("sr-status"),
  settingsStatus,
});
// Settings > Stream > Now-playing feed: its link, show-next and webhooks.
const nowPlayingSettings = installNowPlayingSettings({
  doc: document,
  request: requestJson,
  srStatus: document.getElementById("sr-status"),
  settingsStatus,
});
const publicSettings = installPublicSettings();
const listenerControls = createListenerControls(document, settingsStatus);
const recordingControls = createRecordingControls(document, document.getElementById("sr-status"));
// Settings > Stream > Listener statistics (#50).
const listenerStats = installListenerStats({
  doc: document,
  settingsStatus,
});
// A lookup that failed while another tab showed was never heard; opening
// Settings tries again.
window.addEventListener("hashchange", () => {
  if (location.hash === "#settings") streamSettings.retryIfMissing();
});
// Last pushed stream_mode, for the handlers that run between pushes.
let _lastStreamMode = false;
// Stream mode with --server-audio: the page's volume and Mute also drive
// the machine's own speakers.
let _lastStreamServerAudio = false;
// Live configuration stays editable off air; Talk follows runtime availability.
const liveDesk = installLiveDesk({ doc: document, srStatus: document.getElementById("sr-status") });
const liveSettings = installLiveSettings({
  doc: document,
  request: requestJson,
  announce: makeSay(settingsStatus, { tone: "success", dwellMs: 6000 }),
  onInfo: (info) => {
    liveDesk?.setInfo(info);
  },
});

const auth = initAuthDialog({ document });
let authExpiryHandled = false;
let libraryFoldersControls = null;
let libraryJobControls = null;
let librariesControls = null;
let librarySettingsControls = null;
let librarySearchControls = null;
let clockwheelPanelControls = null;
let categoriesPanelControls = null;
let introRulesControls = null;
let showsPanelControls = null;
let schedulerPanelControls = null;
let rotationTestControls = null;
let hourPreviewControls = null;
let programmeReviewControls = null;
let cartWallControls = null;
let voiceTrackerControls = null;
let adsControls = null;
let speechControls = null;
let listenerRequestControls = null;
let breakSettingsControls = null;
let bedSettingsControls = null;
let reconnectGeneration = 0;
let reconnectTimer = null;

function invalidateReconnectAttempt() {
  reconnectGeneration += 1;
  if (reconnectTimer !== null) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

// Everything this page plays stops when the session ends (it expired or
// was revoked), and stays stopped: the listener presses Play (or Listen
// here) to start again.  The level the page was playing at becomes a
// ceiling for the volumes the server pushes afterwards (see applyState).
// A link that only drops stops nothing (see ws.onclose).
function stopProtectedPlayback() {
  holdVolumeCeiling();
  localOwner.stop("Session ended; returning to automation");
  stopAllDecks();
  streamMode.stop();
  stopActiveLiners();
  resetTransitionCaches();
}

// What one station showed: cleared when the page switches to another
// station (#70), and as part of clearing a session that ended.  Listen
// here, the page's own volume and mute, search and the shared library
// views are not the station's, so they stay.
function clearStationViews({ keepSettings = false } = {}) {
  _seekController?.cancel();
  if (!keepSettings) {
    streamSettings.reset();
    streamFormats.reset();
    relaySettings.reset();
    recordingControls.reset();
    liveSettings?.reset();
    nowPlayingSettings?.reset();
    listenerControls.reset();
    listenerStats.reset();
  }
  // Stopping, switching or signing out releases the microphone.
  liveDesk?.clear();
  resetTrackCaches();
  historyRequest?.abort();
  historySelection.cancel();
  clearTimeout(historyFilterTimer);
  historyFilterTimer = null;
  _histPlayingPath = null;
  resetLyricState();
  renderLyricsList(_lyricEls);
  loadCoverArt(null);
  _lastState = null;
  lastTrackKey = null;
  npTitle.textContent = "";
  trackAnnounce.textContent = "";
  npIdle.hidden = true;
  npMeta.textContent = "";
  setPlaybackStale(false);
  setNoValue(nextText, "None");
  progressFill.style.width = "0%";
  progressLbl.textContent = "0:00 / 0:00";
  const progressTrack = document.getElementById("progress-track");
  if (progressTrack) {
    progressTrack.setAttribute("aria-valuenow", "0");
    progressTrack.setAttribute("aria-valuetext", "0:00 of 0:00");
  }
  badgesRow.replaceChildren();
  renderPlayPause(false);
  btnDiscovery.style.display = "none";
  btnDiscovery.setAttribute("aria-pressed", "false");
  for (const [slider, value] of [
    [eqLow, eqLowVal], [eqMid, eqMidVal], [eqHigh, eqHighVal],
  ]) {
    slider.value = slider.defaultValue;
    slider.setAttribute("aria-valuetext", "Unity");
    value.textContent = "Unity";
  }
  eqAnnounce.textContent = "";
  whyList.replaceChildren();
  renderCueStrip(null);
  applyCamelotWheel(null, "compatible");
  resetQueueState(_queueEls);
  if (!keepSettings) {
    resetMixSettings(_mixEls);
    _stereoToolPresets?.reset();
    resetRepeatSettings(_repeatEls);
    resetSettingsState(_settingsEls());
    timeCheckControls?.clear();
    breakSettingsControls?.clear();
    bedSettingsControls?.clear();
    publicSettings.clear();
    linerControls?.clear();
  }
  // Undefined when the page has no Profiles markup.
  profileControls?.clear();
  if (_profileEls.status) _profileEls.status.textContent = "";
  queueAnnounce.textContent = "";
  settingsStatus.textContent = "";
  clockwheelPanelControls?.clearProtectedData();
  introRulesControls?.clear();
  // Shows are the station's own (#106).
  showsPanelControls?.clearProtectedData();
  if (!keepSettings) schedulerPanelControls?.clear();
  rotationTestControls?.clear();
  hourPreviewControls?.clear();
  programmeReviewControls?.clear();
  cartWallControls?.clear();
  // Signing out or switching stations stops a recording and lets the
  // microphone go.
  voiceTrackerControls?.clear();
  adsControls?.clear();
  listenerRequestControls?.clear();
  updateMediaSession({ current_track: null });
  lastNextKey = null;
  _lastWhyKey = "";
  _lastDuration = 0;
  _betweenTracks = false;
  setPageTitle(pageTitle([]));
}

function clearProtectedSessionData() {
  resetSettingsDrafts();
  resetSettingsProfileTarget();
  streamMode.stop();
  clearStationViews();
  btnMute.innerHTML = '<span aria-hidden="true">🔊</span> Mute';
  btnMute.setAttribute("aria-pressed", "false");
  volSlider.value = volSlider.defaultValue;
  volPct.textContent = `${volSlider.value}%`;
  volSlider.setAttribute("aria-valuetext", `${volSlider.value}%`);
  // Silent until the next session's first state says otherwise.
  _pageGain = 0;
  _pageMuted = false;
  _pageLevelSet = false;
  applyPageLevel();
  volAnnounce.textContent = "";
  // Undefined when the page has no Browser access markup.
  accessControls?.clear();
  if (_accessEls.status) _accessEls.status.textContent = "";
  searchInput.value = "";
  librarySearchControls?.clear();
  searchInput.dispatchEvent(new Event("input"));
  registeredLibraryFolders = [];
  libraryKind.value = "music";
  libraryFoldersControls?.clearProtectedData();
  libraryJobControls?.clear();
  categoriesPanelControls?.clearProtectedData();
  introRulesControls?.clearProtectedData();
  const browseFolder = document.getElementById("library-folder");
  if (browseFolder) {
    const option = (value, label) => {
      const element = document.createElement("option");
      element.value = value;
      element.textContent = label;
      return element;
    };
    browseFolder.replaceChildren(option("all", "All folders"));
    browseFolder.value = "all";
  }
  for (const element of Object.values(_libEls)) {
    if (element && !element.matches("button, input")) element.textContent = "";
  }
  _playOptedIn = false;
  _listenOptedIn = false;
}

function expireAuthenticatedSession() {
  speechControls?.pause();
  if (!authExpiryHandled) {
    authExpiryHandled = true;
    invalidateAuthenticatedRequestEpoch();
    invalidateReconnectAttempt();
    authenticatedActivityActive = false;
    stopProtectedPlayback();
    clearProtectedSessionData();
    const socket = _ws;
    _ws = null;
    if (socket && socket.readyState <= WebSocket.OPEN) {
      socket.close(4401, "Authentication required");
    }
    setConnStatus("error", "Authentication required");
  }
}

function requireAuthentication() {
  expireAuthenticatedSession();
  auth.show(SIGNED_OUT_TEXT);
}

setAuthRequiredHandler(requireAuthentication);

// Background failures repeat: a broken /api/seek fails on every attempt.
// A fixed 4 s dedupe window still re-announced the identical sentence
// fifteen times a minute, so the window doubles for each consecutive
// repeat (4 s, 8 s, 16 s … capped at one minute) and resets as soon as a
// different message arrives or one succeeds long enough to lapse.
const BACKGROUND_FAILURE_MIN_MS = 4000;
const BACKGROUND_FAILURE_MAX_MS = 60000;
let lastBackgroundFailure = { message: "", at: 0, windowMs: 0 };

function reportBackgroundRequestError(errorValue) {
  // A reply for the station the page has just left says nothing (#70).
  if (isStaleStationReply(errorValue)) return;
  const message = errorValue.message || String(errorValue);
  const now = Date.now();
  const repeated = lastBackgroundFailure.at !== 0
    && message === lastBackgroundFailure.message;
  if (repeated && now - lastBackgroundFailure.at < lastBackgroundFailure.windowMs) {
    return;
  }
  lastBackgroundFailure = {
    message,
    at: now,
    windowMs: repeated
      ? Math.min(lastBackgroundFailure.windowMs * 2, BACKGROUND_FAILURE_MAX_MS)
      : BACKGROUND_FAILURE_MIN_MS,
  };
  announceStatus(
    document.getElementById("sr-status"),
    message,
    { dwellMs: 8000, tone: "error" },
  );
}

// ----------------------------------------------------------------
// State
// ----------------------------------------------------------------

let lastTrackKey = null;   // detect track changes for aria-live announce
let lastNextKey  = null;   // suppress aria-live re-announce of unchanged next track

// ----------------------------------------------------------------
// State update — called on every WS push and on manual API calls
// ----------------------------------------------------------------

let _lastState = null;
let _stateApplicationGeneration = 0;
let _seekController = null;

// The seek slider is role="slider" with tabindex="0", so rewriting
// aria-valuetext on every 1 Hz websocket tick makes NVDA read the new
// position once per second for as long as the control holds focus.  The
// clock is already visible in #progress-bar-label, so the attributes are
// refreshed only while the slider is NOT focused, plus once on blur and
// on every user-driven seek (see _seekToFrac).  The value is therefore
// current whenever it can actually be queried, and silent otherwise.
let _pendingProgressValue = null;

function queueProgressValue(valueNow, valueText) {
  _pendingProgressValue = { valueNow, valueText };
}

function flushProgressValue(track) {
  if (!track || !_pendingProgressValue) return;
  if (track.ownerDocument?.activeElement === track) return;
  const { valueNow, valueText } = _pendingProgressValue;
  if (track.getAttribute("aria-valuenow") !== valueNow) {
    track.setAttribute("aria-valuenow", valueNow);
  }
  if (track.getAttribute("aria-valuetext") !== valueText) {
    track.setAttribute("aria-valuetext", valueText);
  }
}

// The websocket pushes state every second.  Rewriting a button with the
// markup it already has still replaces its child nodes, which NVDA hears
// as a name change on the focused button and reads out again, so the
// transport buttons are only touched when their content really changes.
function setButtonContent(button, html) {
  if (button.innerHTML !== html) button.innerHTML = html;
}

// Play / Pause is always named "Play or Pause"; only the hidden glyph
// follows the state, so no browser speaks the button again when the
// state flips, and announcePlayState says "Playing" or "Paused" once.
// The name is the button's aria-label (index.html) and all of its text
// is hidden: built from the visible words and a hidden " or ", browse
// mode read "PlayorPause" in Chrome and three lines in Firefox (D16).
// The visible words are the name itself, so a speech-input user who says
// what they see ("click Play or Pause") reaches it (WCAG 2.5.3).
function renderPlayPause(playing) {
  const listen = _lastStreamMode && !localOwner.owned;
  const pauseKey = listen ? "" : "k";
  const listenKey = listen ? "k" : "";
  if (btnPause.dataset.shortcut !== pauseKey) btnPause.dataset.shortcut = pauseKey;
  if (btnListen.dataset.shortcut !== listenKey) btnListen.dataset.shortcut = listenKey;
  updateShortcutHints();
  setButtonContent(btnPause,
    `<span aria-hidden="true">${playing ? "\u23F8" : "\u25B6"} Play or Pause</span>`);
}

function setAttributeIfChanged(element, name, value) {
  if (element.getAttribute(name) !== value) element.setAttribute(name, value);
}

// announceTrack false: a station switch, whose "Now controlling ..." line
// already names the song (#327).
function applyState(s, { announceTrack = true } = {}) {
  // A push that left the server before it took this page's advance still
  // names the track the page has just faded out of.  Applied, it brought
  // that track back on the decks and said its name a second time; the
  // next push (or the advance's own answer) carries the real state.
  if (isStaleAdvanceState(s)) return;
  _stateApplicationGeneration += 1;
  _lastState = s;
  bumpLinerTrackCount(s);
  timeCheckControls?.noteTrack(s);
  hourPreviewControls?.noteState(s);
  noteTrackForHistory(s);

  // Stream mode never starts the deck engine, whatever browser_playback
  // says, so every browser-playback branch below reads browserMode.
  const inStream = Boolean(s.stream_mode);
  // A mode flip (server restart) can hide the control that has focus:
  // Listen here leaving stream mode, or the seek slider entering it.
  // Focus goes to Play / Pause instead of falling to the page top.
  const focused = document.activeElement;
  const losesFocus = (!inStream && focused === btnListen)
    || (inStream && focused && focused.id === "progress-track");
  _lastStreamMode = inStream;
  _lastStreamServerAudio = inStream && Boolean(s.stream_server_audio);
  streamMode.apply(s);
  localProgrammeControls.apply(s);
  streamSettings.apply(s);
  recordingControls.apply(s.stream_mode ? { ...s.recording, available: true } : { running: false, available: false });
  liveDesk?.applyState(s);
  nowPlayingSettings?.apply(s);
  listenerControls.apply(s);
  streamFormats.apply(s);
  listenerStats.apply(s);
  const browserMode = Boolean(s.browser_playback) && !inStream;

  // Now Playing
  const trackKey   = s.current_track ? s.current_track.path : null;
  const trackLabel = fmtTrack(s.current_track);
  // Stream mode with nothing playing: the fixed idle line replaces the
  // title and nothing is announced.  "Set stopped" is the one spoken
  // report, and a page loaded while idle loses "Loading…" without a word.
  const streamIdle = inStream && !trackKey;
  if (npIdle.hidden === streamIdle) npIdle.hidden = !streamIdle;
  if (streamIdle && npTitle.firstChild) npTitle.replaceChildren();

  if (!trackKey || trackKey !== lastTrackKey) _seekController?.cancel();
  if (trackKey !== lastTrackKey) {
    // Track changed -- one announcement carries everything, so NVDA
    // reads "<artist> -- <title>, 128 BPM, key A minor" in one breath.
    // The visible title shows the BPM; the metadata line shows the rest.
    const bpmTail = s.current_track && s.current_track.bpm
      ? `, ${Math.round(s.current_track.bpm)} BPM`
      : "";
    if (!streamIdle) npTitle.textContent = trackLabel + bpmTail;
    // Spoken from #track-announce at body level: a live region inside
    // the hidden Now Playing panel never spoke on another tab.  Other
    // tabs hear it only when Settings > Announcements asks for it.
    const announce = savedAnnouncementChoice;
    if (announceTrack && trackKey
      && (announce === "all" || (announce === "now" && !panelNow.hidden))) {
      announceStatus(trackAnnounce, trackLabel + trackChangeDetails(s),
        { mirror: false, dwellMs: 10000 });
    }
    lastTrackKey = trackKey;
    setPageTitle(pageTitle(titleSegments(s.current_track)));
    // Reset lyric tracking — new track may have different lyrics
    resetLyricState(_lyricEls);
    // Refresh cover art and full lyric list for the new track
    if (trackKey) {
      loadCoverArt(trackKey);
      void loadLyrics(trackKey, _lyricEls);
    } else {
      loadCoverArt(null);
    }
  }

  const metadata = formatPersistentMetadata(s.current_track);
  if (npMeta.textContent !== metadata) npMeta.textContent = metadata;

  // Visible badge row (aria-hidden) and cue strip.
  applyBadges(s, { badgesRow }, { renderCueStrip });

  // Camelot wheel — decorative only.  Pull harmonic_mode from settings
  // so the highlighted "compatible" set matches what the picker uses.
  const _hm = s.settings?.djmix.harmonic_mode;
  // Wheel is Camelot-shaped regardless of display notation, so it
  // always reads the dedicated camelot_cell field, never key_label.
  const _cell = s.current_track ? s.current_track.camelot_cell : null;
  applyCamelotWheel(_cell, _hm);

  // EQ slider state from server
  applyEqState(s.eq);

  // Progress bar — in browser-playback mode the deck is the real audio
  // clock, so read elapsed/duration from there.  Server's elapsed is
  // 0 in headless mode (deliberate — see Player._run_headless).  In
  // stream mode the listener hears the mix a few seconds late, so the
  // clock (and the lyrics that follow it) runs that far behind.
  let elapsed = s.elapsed || 0;
  let dur = s.duration || 0;
  if (inStream) {
    elapsed = Math.max(0, elapsed - streamMode.delaySeconds());
  } else if (browserMode && playbackEnabled && _ctx) {
    const a = decks[activeIdx].audio;
    if (a && isFinite(a.duration) && a.duration > 0) {
      elapsed = a.currentTime;
      dur = a.duration;
    } else {
      elapsed = 0;
    }
  }
  // Between tracks (#428): the server mix keeps counting while a liner,
  // ID or break plays after the song has ended, so its clock passes the
  // song's length until the next song starts.  Show 0:00 / 0:00 then, and
  // give the seek slider and the position keys no duration to work from.
  // The real clock stays in `elapsed` and `_lastElapsed`: past the end, the
  // landmark keys find no landmark left and the lyrics hold the last line.
  _betweenTracks = dur > 0 && elapsed > dur;
  const shownElapsed = _betweenTracks ? 0 : elapsed;
  const shownDur = _betweenTracks ? 0 : dur;
  const pct = shownDur > 0 ? Math.min(100, (shownElapsed / shownDur) * 100) : 0;
  // Nothing can seek a live stream, so the slider goes and the visible
  // clock (normally aria-hidden beside it) becomes the readable position.
  // It is plain text, never a live region, so the 1 Hz tick stays silent.
  const progressTrackEl = document.getElementById("progress-track");
  if (progressTrackEl && progressTrackEl.hidden !== inStream) {
    progressTrackEl.hidden = inStream;
  }
  if (inStream) {
    if (progressLbl.hasAttribute("aria-hidden")) progressLbl.removeAttribute("aria-hidden");
  } else {
    setAttributeIfChanged(progressLbl, "aria-hidden", "true");
  }
  // Cache for the seek slider — its keyboard / pointer handlers need
  // the current duration in seconds even when no deck is unlocked yet
  // (server-audio mode, pre-Play state).
  _lastDuration = shownDur;
  _lastElapsed = elapsed;
  // Suppress live progress updates while the user is actively
  // dragging the seek slider so the UI doesn't yo-yo between the
  // drag position and a stale server-broadcast position.
  if (!_seekController?.isDragging()) {
    progressFill.style.width = pct.toFixed(1) + "%";
    const timeText = `${fmtTime(shownElapsed)} / ${fmtTime(shownDur)}`;
    progressLbl.textContent  = timeText;
    // A11y C1: expose progressbar value + valuetext so NVDA users can query
    // track position (insert+T / NVDA+Tab).  pct is 0–100 — matches valuemax=100.
    const progressTrack = document.getElementById("progress-track");
    if (progressTrack) {
      queueProgressValue(pct.toFixed(0), `${fmtTime(shownElapsed)} of ${fmtTime(shownDur)}`);
      flushProgressValue(progressTrack);
    }
  }

  // Snapshot for first-click unlock branch in btnPause handler
  setLastBrowserPlayback(browserMode);

  // Play / Pause keeps the name "Play or Pause" in every state; only the
  // hidden glyph shows whether it is playing.  Disabled with no track;
  // in browser mode before the first click, that click unlocks the
  // AudioContext and starts the deck.
  btnPause.disabled = s.current_track == null;
  renderPlayPause(s.current_track != null && !s.is_paused
    && !(browserMode && !playbackEnabled));

  // Volume — server stores the perceptual *gain* (post-curve), so invert
  // the fader curve before writing it back to the slider.  Without this
  // inversion a 50 % slider sets gain ≈ 0.0316 and the echo would put
  // the slider at 3.  The server sends the gain unrounded: every setting
  // below 23 % is a gain under 0.005, which rounding to two places
  // turned into 0.  Skip the overwrite while the user
  // is actively dragging / arrow-keying so the in-flight POST round-trip
  // can't fight the input.
  // In stream mode the slider and Mute belong to this page's own
  // listening, so the station's volume and mute are not mirrored, except
  // once: a page with no level of its own yet starts from the server's
  // saved volume and mute, never from the slider's 100 % default.  With
  // --server-audio as well they drive the machine's speakers, and this
  // page's listening follows the server's volume and mute.
  const pageOnlyVolume = localOwner.owned || (inStream && !_lastStreamServerAudio);
  const takeServerLevel = !pageOnlyVolume || !_pageLevelSet;
  if (takeServerLevel && !volumeSaveHolds(s.volume)) {
    // After the link has dropped, a server volume above the page's own
    // level is held at that level until the listener sets the volume
    // here: a restarted server once pushed 100 % (D15).
    // A push without a usable volume counts as silence, never as full.
    const pushed = Number.isFinite(s.volume) ? Math.min(1, Math.max(0, s.volume)) : 0;
    const gain = _volumeCeiling === null ? pushed : Math.min(pushed, _volumeCeiling);
    const volInt = _gainToSlider(gain);
    volSlider.value = volInt;
    volPct.textContent = volInt + "%";
    setAttributeIfChanged(volSlider, "aria-valuetext", `${volInt}%`);
    // Every output takes the same volume the slider now shows, so the
    // page never plays louder than it says.
    _pageGain = gain;
    _pageLevelSet = true;
  }
  if (takeServerLevel) _pageMuted = Boolean(s.is_muted);
  applyPageLevel();

  // Mute is a toggle with a fixed name, so NVDA says "Mute, toggle
  // button, pressed" instead of the contradictory "Unmute, pressed".
  // Only the hidden glyph changes.
  renderMute(_pageMuted);

  // Up Next is not a live region: it changes in the same tick as the
  // title, and announcing both read two bare track names back to back.
  // Shift+N speaks it on demand.  Still written only on a real change.
  const nextKey = s.next_track ? s.next_track.path : "";
  if (nextKey !== lastNextKey) {
    lastNextKey = nextKey;
    if (s.next_track) nextText.textContent = fmtTrack(s.next_track);
    else setNoValue(nextText, "None");
  }
  const handoffStatus = document.getElementById("handoff-status");
  if (handoffStatus) {
    const playout = s.playout || {};
    let message = "";
    if (playout.error && s.current_track && s.next_track) {
      message = "The next handoff could not be prepared. The player will use its regular transition.";
    }
    if (handoffStatus.textContent !== message) handoffStatus.textContent = message;
  }
  // Beets' songs matching none of the library's (#386): static text under
  // Up Next, so a problem that lasts is found there and never announced.
  showStaticText(document.getElementById("library-problem"), s.library_problem || "", true);
  // Shown under the Stereo Tool preset in Settings; the preset still plays.
  const presetWarning = document.getElementById("stereo-preset-warning");
  if (presetWarning) {
    const warning = (s.playout && s.playout.preset_warning) || "";
    if (presetWarning.textContent !== warning) {
      presetWarning.textContent = warning;
      presetWarning.hidden = !warning;
    }
  }

  // Discovery button — show only when discovery is configured
  if (s.discovery_available) {
    if (btnDiscovery.style.display !== "") btnDiscovery.style.display = "";
    renderDiscovery(s.discovery_enabled);
  } else {
    if (btnDiscovery.style.display !== "none") btnDiscovery.style.display = "none";
  }

  // Lyrics \u2014 visible list highlight and aria-current; nothing is spoken
  // Under browser-driven playback the server's own clock never moves, so
  // hand the lyrics module the position the deck is actually at.
  // `elapsed` above is already the deck's currentTime in that mode, and
  // the delayed server clock in stream mode.
  applyLyricsState(s, _lyricEls, {
    elapsed,
    localClock: browserMode || inStream,
  });

  // Why this track? \u2014 refresh only on track change to avoid pointless WS churn
  applyWhyState(s);

  // Library job log + status
  libraryJobControls?.start();
  void libraryJobControls?.update(s);

  // Queue \u2014 render if changed
  applyQueueState(s.queue || [], _queueEls);

  // Browser-side audio (when server runs headless / no_playback)
  if (browserMode) applyBrowserPlaybackState(s);

  // OS media-keys / lock-screen integration
  updateMediaSession(s);

  // Mirror settings to the form.
  // discovery_enabled is runtime state, not a stored setting, so it rides
  // in alongside the settings block rather than being folded into it: the
  // Settings checkbox and the Now Playing Discovery button have to answer
  // for the same flag or they contradict each other.
  if (s.settings) {
    applySavedSettings({ ...s.settings, discovery_enabled: s.discovery_enabled });
  }
  if (Object.hasOwn(s, "active_profile")) profileControls?.updateActive(s.active_profile);

  // Last, so Play / Pause already has its enabled state for this push.
  if (losesFocus) (btnPause.disabled ? btnSkip : btnPause).focus();
}

function applySavedSettings(settings) {
  applySettingsDrafts(settings);
  if (!settings) return;
  if (Object.hasOwn(settings, "active_profile")) profileControls?.updateActive(settings.active_profile);
  if (stationOffAir) {
    streamSettings.apply({ settings });
    nowPlayingSettings.apply({ settings });
    recordingControls.apply({ running: false, available: false });
  }
  applySettingsState(settings, _settingsEls());
  applyMixSettings(settings, _mixEls);
  if (typeof settings.playback?.stereotool_preset === "string"
      && _mixEls.stereoPreset?.value === settings.playback.stereotool_preset) {
    _stereoToolPresets?.setActive(settings.playback.stereotool_preset);
  }
  applyRepeatSettings(settings, _repeatEls, {
    acceptDraft: !(settings.values && settings.revision),
  });
}

function renderMute(isMuted) {
  setAttributeIfChanged(btnMute, "aria-pressed", isMuted ? "true" : "false");
  setButtonContent(btnMute, isMuted
    ? '<span aria-hidden="true">\uD83D\uDD07</span> Mute'
    : '<span aria-hidden="true">\uD83D\uDD0A</span> Mute');
}

// ----------------------------------------------------------------
// Settings card — mirror of CLI flags
// ----------------------------------------------------------------

import { installPreviewOutput } from "./modules/preview-output.js";
import {
  applySettingsState,
  installSettingsControls,
  postSettings as _postSettingsModule,
  resetSettingsState,
} from "./modules/settings-panel.js";
const _musicSpeedNumber = document.getElementById("pb-music-speed-number");

const _settingsEls = () => ({
  presetSelect, transitionSelect, harmonicMode,
  djBeatmatch, djDropMix, djKeyShift, djPhraseAlign, djOutroIntro, djVocalGuard,
  pbEqDuck, pbPickMode, pbShowLyrics, pbAnchorSeed,
  pbHourFit: document.getElementById("pb-hour-fit"),
  pbSavedPointsNote: document.getElementById("pb-saved-points-note"),
  pbBeatSyncFx, pbKeySyncFx, pbBeatmatchSkip, pbSkipStyle, lnTalkUp,
  lnMatchedIntroOnlyWithoutLiner,
  pbTransitionMode, pbPostQueueSeed,
  keyNotation, keyPreferFlats,
  bpmLo, bpmHi,
  discEnabled, discEvery,
});

function postSettings(url, body, control, { onError } = {}) {
  return _postSettingsModule(url, body, { settingsStatus, control, onError });
}

const _settingsControlEls = _settingsEls();
delete _settingsControlEls.lnTalkUp;
delete _settingsControlEls.lnMatchedIntroOnlyWithoutLiner;
installSettingsControls(_settingsControlEls);

// Preview output device: Track info's cue point player on a device of its
// own (headphones), apart from the browser mix.  Installed before the
// main output's devicechange listener below.
installPreviewOutput({
  announce: (message, options) => announceStatus(settingsStatus, message, options),
  // A preview moved on or off a device of its own takes or drops the
  // page's volume and mute.
  onRoute: () => applyPageLevel(),
});

// ----------------------------------------------------------------
// Audio output device selector (browser-only — server-side device is
// configured separately via [playback] audio_device in config.toml).
// Uses navigator.mediaDevices.enumerateDevices() + audio.setSinkId().
// Selection persists across reloads in localStorage.
// ----------------------------------------------------------------
const audioDeviceSelect = document.getElementById("audio-device");
const audioDeviceRefresh = document.getElementById("audio-device-refresh");
const _SINK_KEY = "autodj.sinkId";
let audioDeviceDraft = null;

function showAudioDevice(value) {
  if (value && ![...audioDeviceSelect.options].some((option) => option.value === value)) {
    const option = document.createElement("option");
    option.textContent = "Saved output device (unavailable)";
    option.value = value;
    audioDeviceSelect.add(option);
  }
  audioDeviceSelect.value = value;
}

function _setSinkIdSupported() {
  // Two distinct setSinkId APIs:
  //   1. HTMLMediaElement.prototype.setSinkId — works on raw <audio>
  //      elements but is BYPASSED once a MediaElementAudioSourceNode taps
  //      the element (because Web Audio routes through AudioContext).
  //   2. AudioContext.prototype.setSinkId — Chromium / Edge 110+, the
  //      ONLY one that works when our crossfade graph is live.  Firefox
  //      hasn't shipped it (2026-05), Safari neither.
  // We treat the feature as "supported" when EITHER exists; runtime
  // routing in `_applySink` picks whichever actually applies.
  const hmeOk =
    typeof HTMLMediaElement !== "undefined"
      && typeof HTMLMediaElement.prototype.setSinkId === "function";
  const ctxOk =
    typeof AudioContext !== "undefined"
      && typeof AudioContext.prototype.setSinkId === "function";
  return hmeOk || ctxOk;
}

function _ctxSinkSupported() {
  return _ctx && typeof _ctx.setSinkId === "function";
}

async function _refreshAudioDevices() {
  if (!audioDeviceSelect) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) {
    audioDeviceSelect.disabled = true;
    audioDeviceSelect.title = "Browser does not support enumerateDevices.";
    return;
  }
  if (!_setSinkIdSupported()) {
    audioDeviceSelect.disabled = true;
    audioDeviceSelect.title =
      "Your browser does not support audio.setSinkId — output stays on the system default.";
    if (audioDeviceRefresh) audioDeviceRefresh.disabled = true;
    return;
  }
  try {
    const devs = await navigator.mediaDevices.enumerateDevices();
    const outs = devs.filter(d => d.kind === "audiooutput");
    const saved = localStorage.getItem(_SINK_KEY) || "";
    const draftDevice = settingsDraftHolds(audioDeviceSelect) ? audioDeviceSelect.value : null;
    audioDeviceSelect.innerHTML = '<option value="">System default</option>';
    let hasLabels = false;
    outs.forEach((d, i) => {
      const opt = document.createElement("option");
      opt.value = d.deviceId;
      // If the label is blank (no permission yet), use a generic but
      // still-uniquely-identifying fallback.
      if (d.label) {
        hasLabels = true;
        opt.textContent = d.label;
      } else {
        opt.textContent = `Output ${i + 1}`;
      }
      audioDeviceSelect.appendChild(opt);
    });
    showAudioDevice(draftDevice ?? saved);
    audioDeviceDraft?.accept({ device: saved });
    if (saved && outs.some((device) => device.deviceId === saved)) {
      // Background re-apply: page load, devicechange, post-permission.
      _applySink(saved);
    }
    if (audioDeviceRefresh) {
      audioDeviceRefresh.style.display = hasLabels ? "none" : "";
    }
  } catch (err) {
    console.warn("enumerateDevices failed:", err);
  }
}

// Explicit saves use the shared result region; background failures are deduplicated.
async function _applySink(sinkId, { reportError = true } = {}) {
  if (localOwner.owned) {
    if (reportError) announceStatus(settingsStatus, "Return to automation before changing the monitor device.");
    return false;
  }
  // Prefer AudioContext.setSinkId — it actually routes the live crossfade
  // graph.  Element-level setSinkId is a fallback for browsers that lack
  // ctx.setSinkId (Firefox 116+) AND only works when we're playing the
  // <audio> directly without Web Audio interception (rare path).
  let lastErr = null;
  if (_ctxSinkSupported()) {
    try {
      // Chromium accepts "" or string id; null = system default.
      await _ctx.setSinkId(sinkId || "");
      return true;
    } catch (err) {
      lastErr = err;
      console.warn("AudioContext.setSinkId failed:", err);
    }
  }
  // Element fallback (Firefox).  Will be a silent no-op once Web Audio
  // is in play, but useful before the user enables playback.
  for (const d of decks) {
    if (!d || !d.audio || typeof d.audio.setSinkId !== "function") continue;
    try {
      await d.audio.setSinkId(sinkId || "");
    } catch (err) {
      lastErr = err;
      try { await d.audio.setSinkId(undefined); } catch (_) {}
    }
  }
  if (lastErr) {
    if (reportError && settingsStatus) {
      announceStatus(settingsStatus, failureText("switch audio device", { message: lastErr.message || lastErr.name || "unknown" }),
        { dwellMs: 5000, tone: "error" });
    }
    return false;
  }
  return true;
}

async function _grantDeviceLabels() {
  // Briefly request the microphone, immediately stop it.  This is what
  // populates the .label field on subsequent enumerateDevices() calls
  // in every privacy-conscious browser (Chromium, Firefox).
  return withDisabled(audioDeviceRefresh, async () => {
  if (audioDeviceRefresh) {
    audioDeviceRefresh.textContent = "Requesting permission…";
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach(t => t.stop());
    await _refreshAudioDevices();
    if (audioDeviceRefresh) {
      audioDeviceRefresh.textContent = "Show device names";
    }
  } catch (err) {
    console.warn("microphone permission denied:", err);
    // Re-enable the button so the user can retry — denial is recoverable
    // by clicking the lock icon in the address bar and resetting the
    // microphone permission.  Without re-enabling, a single mis-click on
    // the prompt would lock the user out forever.
    if (audioDeviceRefresh) {
      audioDeviceRefresh.textContent = "Permission denied — click to retry";
    }
    if (settingsStatus) {
      // Clicking again after a denial must say so again, and the region
      // has to clear afterwards rather than parking the sentence forever.
      announceStatus(settingsStatus,
        "Microphone permission denied.  Reset it via the lock icon in the "
        + "address bar (or your browser's site settings) and click again.  "
        + "AutoDJ never records audio; the prompt is the only way browsers "
        + "expose audio-output device names.",
        { dwellMs: 15000, force: true, tone: "error" });
      // Long dwell: the user needs time to read it, and the next click
      // on the button overwrites it anyway.
    }
  }
  });
}

// React to permission changes pushed by the browser (e.g. user resets
// microphone permission via the address-bar lock icon).  Re-enables the
// label button and re-runs enumerateDevices once permission is granted.
if (navigator.permissions && navigator.permissions.query) {
  navigator.permissions.query({ name: "microphone" })
    .then((status) => {
      const refresh = () => {
        if (status.state === "granted" && audioDeviceRefresh) {
          audioDeviceRefresh.textContent = "Show device names";
          audioDeviceRefresh.disabled = false;
          _refreshAudioDevices();
        } else if (status.state === "denied" && audioDeviceRefresh) {
          audioDeviceRefresh.textContent = "Permission denied — click to retry";
          audioDeviceRefresh.disabled = false;
        }
      };
      status.addEventListener("change", refresh);
    })
    .catch(() => {});
}

if (audioDeviceSelect) {
  try { showAudioDevice(localStorage.getItem(_SINK_KEY) || ""); } catch (_) { /* Save reports unavailable storage. */ }
  audioDeviceDraft = registerSettingsGroup({ panel: audioDeviceSelect.closest('[id^="spanel-"]'), controls: [audioDeviceSelect],
    read: () => ({ device: audioDeviceSelect.value }),
    write(value) { showAudioDevice(value.device); },
    persisted: () => ({ device: localStorage.getItem(_SINK_KEY) || "" }),
    async commit(value) {
      if (!_ctx) ensureAudioGraph();
      const previous = localStorage.getItem(_SINK_KEY) || "";
      localStorage.setItem(_SINK_KEY, value.device);
      try {
        if (!await _applySink(value.device, { reportError: false })) {
          throw new Error("The audio device could not be selected.");
        }
      } catch (error) {
        const rollbackFailures = [];
        try {
          if (previous) localStorage.setItem(_SINK_KEY, previous);
          else localStorage.removeItem(_SINK_KEY);
        } catch (rollbackError) {
          rollbackFailures.push(`browser preference: ${rollbackError.message || rollbackError}`);
        }
        try {
          if (!await _applySink(previous, { reportError: false })) {
            rollbackFailures.push("audio route: the previous device could not be restored");
          }
        } catch (rollbackError) {
          rollbackFailures.push(`audio route: ${rollbackError.message || rollbackError}`);
        }
        if (rollbackFailures.length) {
          throw new Error(`${error.message || error} Rollback also failed for ${rollbackFailures.join(" and ")}.`, { cause: error });
        }
        throw error;
      }
    },
  });
  if (audioDeviceRefresh) {
    audioDeviceRefresh.addEventListener("click", _grantDeviceLabels);
  }
  // Refresh on load + when devices change (USB plug/unplug)
  _refreshAudioDevices();
  if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
    navigator.mediaDevices.addEventListener("devicechange", _refreshAudioDevices);
  }
}

import {
  applyBadges, formatPersistentMetadata, trackChangeDetails,
} from "./modules/badges.js";

// ----------------------------------------------------------------
// Cue strip — decorative markers on the progress bar.
// Sighted users see colored ticks; AT users get the summary above.
// ----------------------------------------------------------------

import {
  applyCueSummary,
  renderCueLegend,
  renderCueStrip as _renderCueStripModule,
} from "./modules/cues.js";

const _cueStrip = document.getElementById("cue-strip");
function renderCueStrip(track) {
  _renderCueStripModule(_cueStrip, track);
  renderCueLegend(document.getElementById("cue-legend"), track);
  applyCueSummary(track, cueSummary, cueDetails);
}

import { applyCamelotWheel as _applyCamelotWheelModule } from "./modules/camelot-wheel.js";

const _camelotSectors = document.getElementById("camelot-sectors");
const _camelotLabels  = document.getElementById("camelot-labels");

function applyCamelotWheel(currentCell, harmonicMode) {
  _applyCamelotWheelModule(currentCell, harmonicMode, {
    sectorsEl: _camelotSectors,
    labelsEl:  _camelotLabels,
  });
}

// Audio engine.  Named imports
// for the bindings (`_ctx`, `decks`, ...) keep ES module live-binding
// semantics so closures inside this file see updates without explicit
// accessors.
import {
  setVolume, setMuted, applyBrowserPlaybackState, startCrossfade, stopAllDecks,
  musicSpeedRate,
  applyEqState, loadCoverArt,
  resetTrackCaches, resetTransitionCaches,
  ensureAudioGraph, unlockAndPlay, duckMusic, isStaleAdvanceState, setLinkUp,
  _ctx, _master, decks, activeIdx, _lastBrowserPlayback, playbackEnabled,
  _outBpmCache, _inBpmCache,
  _crossfadeSecondsCache, _nextTrackPathCache,
  _beatmatchOnSkip, crossfading,
  setLastBrowserPlayback,
  setApplyState,
} from "./modules/audio-engine.js";

// Register applyState with the audio engine so /api/repick-next +
// unlockAndPlay can refresh the UI without the engine reaching back
// into app.js's scope.  Module-top so it lands before any user gesture
// can invoke unlockAndPlay.
setApplyState(applyState);

import { ProgrammeOwner } from "./modules/local-programme.js";
import { installLocalProgrammeControls } from "./modules/local-programme-controls.js";
const localOwner = new ProgrammeOwner({ stopListening: () => streamMode.stop() });
const localProgrammeControls = installLocalProgrammeControls({
  wrap: document.getElementById("local-programme-controls"),
  take: document.getElementById("take-local-control"),
  returnButton: document.getElementById("return-to-automation"),
  status: document.getElementById("local-programme-status"),
  announce: makeSay(document.getElementById("sr-status"), { dwellMs: 5000, mirror: false, force: false }),
  owner: localOwner,
});
window.addEventListener("pagehide", () => localOwner.stop());



import {
  loadLyrics, applyLyricsState, renderLyricsList,
  resetLyricState, currentLyricLine,
} from "./modules/lyrics.js";

const _lyricEls = { lyricsCard, lyricsList };

// ----------------------------------------------------------------
// Why this track? — plain-English explanation of the pick
// ----------------------------------------------------------------

let _lastWhyKey = "";

function applyWhyState(s) {
  const reasons = [...((s && s.why_this_track) || [])];
  const clockStep = s && s.clock_step;
  if (clockStep) {
    const generic = `Clockwheel step ${clockStep.number}.`;
    const at = reasons.indexOf(generic);
    if (at !== -1) reasons.splice(at, 1);
    reasons.unshift(`Clockwheel step ${clockStep.number}: ${describeStep(clockStep.step, clockStep.sources, clockStep.categories)}.`);
  }
  // Re-render only when the sentence list actually changes — keeps the
  // aria-live region from re-announcing on every per-second WS tick.
  const key = reasons.join("|") + "@" + (s.current_track ? s.current_track.path : "");
  if (key === _lastWhyKey) return;
  _lastWhyKey = key;
  if (!whyList) return;
  if (reasons.length === 0) {
    whyList.innerHTML = `<li class="no-results">
      No reasons yet — start playback to see why each track was picked.</li>`;
    return;
  }
  whyList.innerHTML = reasons
    .map((r) => `<li>${escHtml(r)}</li>`)
    .join("");
}




import {
  applyQueueState, installQueueButtons, resetQueueState, setQueueDisabledReason,
} from "./modules/queue.js";

const _queueEls = { queueList, queueCount, queueAnnounce };
installQueueButtons(_queueEls);

// Clear queue (asks first).
import { installQueueClear } from "./modules/queue.js";
installQueueClear({
  ..._queueEls,
  queueClear: document.getElementById("queue-clear"),
});

// ----------------------------------------------------------------
// Settings number fields and the filter sweep switch -- ./modules/mix-settings.js.
// ----------------------------------------------------------------
import {
  applyMixSettings, installMixSettings, resetMixSettings,
} from "./modules/mix-settings.js";
import {
  applyRepeatSettings, installRepeatSettings, resetRepeatSettings,
} from "./modules/repeat-settings.js";

const _mixEls = {
  pbLoudness:    pbReplayGain,
  pbPrefetch: document.getElementById("pb-prefetch"),
  pbSilenceTrigger: document.getElementById("pb-silence-trigger"),
  pbMusicSpeed: _musicSpeedNumber,
  stereoPreset: document.getElementById("stereo-preset"),
  pbCrossfade:    document.getElementById("pb-crossfade"),
  pbFadeIn:       document.getElementById("pb-fade-in"),
  djPhraseBars:   document.getElementById("dj-phrase-bars"),
  djFilterSweep:  document.getElementById("dj-filter-sweep"),
  txWetMix:       document.getElementById("tx-wet-mix"),
  pbRgTarget:     document.getElementById("pb-rg-target"),
  pbRgClip:       document.getElementById("pb-rg-clip"),
  pbBassCutoff:   document.getElementById("pb-bass-cutoff"),
  pbPickTopK:     document.getElementById("pb-pick-top-k"),
  pbPickTemperature: document.getElementById("pb-pick-temperature"),
  pbHourFitWindow: document.getElementById("pb-hour-fit-window"),
  djMaxStretch:   document.getElementById("dj-max-stretch"),
  djGlideBars:    document.getElementById("dj-glide-bars"),
  djSweepFloor:   document.getElementById("dj-sweep-floor"),
  pbQuietBoost:   document.getElementById("pb-quiet-boost"),
  pbIntroLift:    document.getElementById("pb-intro-lift"),
  pbStereoTrim:   document.getElementById("pb-stereo-trim"),
  pbStereoAgcDrive: document.getElementById("pb-stereo-agc-drive"),
};
import { installStereoToolPresets } from "./modules/stereo-tool-presets.js";
const _stereoToolPresets = installStereoToolPresets({ status: settingsStatus });
installMixSettings(_mixEls, { settingsStatus });

import { installStereoToolSetup } from "./modules/stereo-tool-setup.js";
installStereoToolSetup({ status: settingsStatus });

const _repeatEls = {
  artistTracks: document.getElementById("repeat-artist-tracks"),
  artistMinutes: document.getElementById("repeat-artist-minutes"),
  albumTracks: document.getElementById("repeat-album-tracks"),
  albumMinutes: document.getElementById("repeat-album-minutes"),
  trackTracks: document.getElementById("repeat-track-tracks"),
  trackMinutes: document.getElementById("repeat-track-minutes"),
  titleTracks: document.getElementById("repeat-title-tracks"),
  titleMinutes: document.getElementById("repeat-title-minutes"),
  relatedArtistTracks: document.getElementById("repeat-related-artist-tracks"),
  relatedArtistMinutes: document.getElementById("repeat-related-artist-minutes"),
  relatedTrackTracks: document.getElementById("repeat-related-track-tracks"),
  relatedTrackMinutes: document.getElementById("repeat-related-track-minutes"),
  useRelatedArtists: document.getElementById("repeat-use-related-artists"),
  useRelatedTracks: document.getElementById("repeat-use-related-tracks"),
  versionsAsOneSong: document.getElementById("repeat-versions-as-one-song"),
  daypartDays: document.getElementById("repeat-daypart-days"),
  daypartHours: document.getElementById("repeat-daypart-hours"),
  hourpartPlays: document.getElementById("repeat-hourpart-plays"),
  error: document.getElementById("repeat-error"),
  defaultFile: document.getElementById("repeat-related-default"),
  fileStatus: document.getElementById("repeat-related-status"),
  tracksDefaultFile: document.getElementById("repeat-related-tracks-default"),
  tracksFileStatus: document.getElementById("repeat-related-tracks-status"),
};
installRepeatSettings(_repeatEls, { settingsStatus });

// ----------------------------------------------------------------
// Settings: Profiles and Browser access -- ./modules/profiles.js and
// ./modules/devices.js.  Both load when their Settings subtab is shown.
// ----------------------------------------------------------------
import { installProfiles } from "./modules/profiles.js";
import { installAccess } from "./modules/devices.js";

const _profileEls = {
  card:       document.getElementById("spanel-access"),
  nameInput:  document.getElementById("profile-name"),
  saveButton: document.getElementById("profile-save"),
  list:       document.getElementById("profile-list"),
  status:     document.getElementById("profiles-status"),
  profileSelect: settingsProfile,
  applyDefaultsButton: document.getElementById("profile-apply-defaults"),
  clockSelect: document.getElementById("profile-clock"),
  cartSelect: document.getElementById("profile-cart"),
};
const profileControls = installProfiles(_profileEls);

const _accessEls = {
  card:     document.getElementById("spanel-server"),
  note:     document.getElementById("access-note"),
  controls: document.getElementById("access-controls"),
  signOut:  document.getElementById("access-sign-out"),
  refresh:  document.getElementById("access-refresh"),
  list:     document.getElementById("device-list"),
  status:   document.getElementById("access-status"),
  pairToggle:    document.getElementById("pair-toggle"),
  pairPanel:     document.getElementById("pair-panel"),
  pairCode:      document.getElementById("pair-code"),
  pairCountdown: document.getElementById("pair-countdown"),
  pairCopy:      document.getElementById("pair-copy"),
  pairRefresh:   document.getElementById("pair-refresh"),
};
const accessControls = installAccess(_accessEls, {
  // Stop protected activity before pairing again or leaving for SSO sign-out.
  onSignedOut: (reason, logoutUrl) => {
    expireAuthenticatedSession();
    if (logoutUrl) location.assign(logoutUrl);
    else auth.show(reason);
  },
});

// Settings > Analysis workers -- ./modules/analysis-workers.js loads when
// its subtab is shown.
import { installAnalysisWorkers } from "./modules/analysis-workers.js";
import { installUpdates } from "./modules/updates.js";
import { installStationCreator } from "./modules/station-create.js";
import { installTimeSettings } from "./modules/time-settings.js";
import { setTimeFormat } from "./modules/time-format.js";

installAnalysisWorkers();
// Settings > Updates -- ./modules/updates.js loads when its subtab is shown.
const updateControls = installUpdates();
const timeSettings = installTimeSettings({
  confirmLibraryChange: async () => (await libraryFoldersControls?.confirmStationChange?.()) !== false,
  onLibraryChanged: refreshLibraryViews,
});
librariesControls = installLibraries({
  onLibraryChange: () => {
    void libraryFoldersControls?.refreshForLibrary?.();
    void libraryJobControls?.refresh?.();
  },
});
librarySettingsControls = installLibrarySettings();

// ----------------------------------------------------------------
// WebSocket
// ----------------------------------------------------------------

// Module-scope WebSocket reference — must be declared BEFORE connectWS()
// runs, otherwise the assignment inside connectWS hits the TDZ and throws,
// leaving the page stuck on "Connecting…".
let _ws = null;
// A reload, or leaving the page, closes the socket as the page goes.  That
// is not a dropped link, so nothing is said or retried: NVDA said
// "Disconnected, retrying" on every reload.  Firefox closes the socket
// after beforeunload and before pagehide, so beforeunload already holds a
// close or error back, and pagehide drops it.  It is only provisional, as
// the unsaved-settings prompt can keep the page.  A held drop is reported,
// a little late, only when no pagehide has come 3 seconds after
// beforeunload, or after the page last took focus back, and the page has
// focus: the prompt takes focus and gives it back as it closes, whichever
// way it is answered, so focus alone says nothing.  After a minute it is
// reported whatever the focus.  A page brought back from the back-forward
// cache connects again.
const LEAVE_GRACE_MS = 3000;
const LEAVE_RECHECK_MS = 1000;
const LEAVE_LIMIT_MS = 60000;
let pageLeft = false;
let leaveGrace = null;
let leaveSince = 0;
let heldWhileLeaving = [];
function unlessLeaving(handler) {
  if (pageLeft) return;
  if (leaveGrace === null) handler();
  else heldWhileLeaving.push(handler);
}
function waitToLeave(ms) {
  clearTimeout(leaveGrace);
  leaveGrace = setTimeout(leftOrStayed, ms);
}
function leftOrStayed() {
  const focused = typeof document.hasFocus !== "function" || document.hasFocus();
  if (!focused && Date.now() - leaveSince < LEAVE_LIMIT_MS) {
    waitToLeave(LEAVE_RECHECK_MS);
    return;
  }
  leaveGrace = null;
  const held = heldWhileLeaving;
  heldWhileLeaving = [];
  for (const handler of held) handler();
}
window.addEventListener("beforeunload", () => {
  leaveSince = Date.now();
  waitToLeave(LEAVE_GRACE_MS);
});
window.addEventListener("focus", () => {
  if (leaveGrace !== null) waitToLeave(LEAVE_GRACE_MS);
});
window.addEventListener("pagehide", () => {
  pageLeft = true;
  clearTimeout(leaveGrace);
  leaveGrace = null;
  heldWhileLeaving = [];
});
window.addEventListener("pageshow", (event) => {
  if (!event.persisted || !pageLeft) return;
  pageLeft = false;
  if (!_ws || _ws.readyState >= 2) {  // CLOSING or CLOSED
    _ws = null;
    connectWS();
  }
});
let authenticatedActivityActive = false;

// #conn-status is a polite live region AND the visible header pill, so
// every word written here is spoken.  Transport state has to be reported
// as TRANSITIONS, not as a running commentary: one announcement when the
// link is lost and one when it comes back.  The retry cycle in between
// -- "Connecting...", "Error", "Disconnected", once per attempt, forever
// -- was three announcements every three seconds for the whole outage.
//
// quiet: the new words are shown but not said.  A station switch says
// "Now controlling ..." on its own, so its socket's "Live" must not follow
// it (#327).  A transition that is said in between turns the region back
// on first and its words go in a moment later (writeLive).
function setConnStatus(state, label, { quiet = false } = {}) {
  if (connStatus.className !== state) connStatus.className = state;
  if (shownText(connStatus) === label) return;
  if (quiet) writeQuietly(connStatus, label);
  else writeLive(connStatus, label);
}

// Progress within an outage: seen, never spoken.
function showConnProgress(state, label, tone = "info") {
  if (connStatus.className !== state) connStatus.className = state;
  showVisibleStatus(label, document, { tone });
}

// Reconnect pacing.  A fixed three-second retry hammered the server for
// as long as the outage lasted; the delay now doubles per failed attempt
// and resets on a successful open.
const RECONNECT_BASE_MS = 3000;
const RECONNECT_MAX_MS = 60000;
let reconnectDelayMs = RECONNECT_BASE_MS;
// True from the moment the link drops until it is back, so the pair of
// announcements fires exactly once each.
let transportDown = false;

// The Now Playing card keeps its last payload when the socket drops, so
// without this every field -- art, metadata, wheel, progress -- silently
// claims the track is still playing.  #conn-status stays the single
// announcement path; the banner and the flagged card are the sighted
// half of the same fact.  The transport controls stay enabled on purpose:
// clicking Play is the re-authentication recovery path.
function setPlaybackStale(stale) {
  const note = document.getElementById("playback-stale-note");
  if (note && note.hidden === stale) note.hidden = !stale;
  const card = document.getElementById("now-playing-card");
  if (card) card.classList.toggle("is-stale", stale);
}

function authenticatedInteractionEnabled() {
  return authenticatedActivityActive
    && !document.getElementById("auth-dialog")?.open;
}

// quiet: a station switch, which is announced on its own; the pill only
// changes colour until the new station's socket is live.  switching: the
// "Live" it then shows is not said either.
function connectWS({ quiet = false, switching = false } = {}) {
  if (!authenticatedActivityActive) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}${stationWsPath()}`);
  const socketEpoch = captureAuthenticatedRequestEpoch();
  const socketStation = currentStation();
  _ws = ws;

  if (transportDown) {
    showConnProgress("connecting", "Reconnecting\u2026");
  } else if (quiet) {
    if (connStatus.className !== "connecting") connStatus.className = "connecting";
  } else {
    setConnStatus("connecting", "Connecting\u2026");
  }

  ws.onopen  = () => {
    if (_ws === ws && isAuthenticatedRequestCurrent(socketEpoch)) {
      const recovered = transportDown;
      transportDown = false;
      reconnectDelayMs = RECONNECT_BASE_MS;
      setConnStatus("connected", "Live", { quiet: switching && !recovered });
      setOffAir(false);
      if (recovered) showVisibleStatus("Reconnected.");
      _unreachableProbes = 0;
      _outageNoticeSaid = false;
      applyPageLevel();
      setPlaybackStale(false);
      // An advance or a deck load that failed in the outage goes again,
      // and so does Listen here waiting for the stream.
      setLinkUp(true);
      streamMode.setLinkUp(true);
    }
  };

  ws.onmessage = (ev) => {
    if (_ws !== ws || !isAuthenticatedRequestCurrent(socketEpoch)) return;
    try {
      const message = JSON.parse(ev.data);
      if (Array.isArray(message.stations)) {
        setKnownStations(message.stations);
        renderStationContext();
      }
      if (message.type === "cart" || message.type === "cart_changed") {
        cartWallControls?.event(message);
      } else if (message.type === "schedule_changed" || message.type === "schedule_run") {
        void schedulerPanelControls?.refresh();
        // A schedule event may play a show: its list says which events do.
        void showsPanelControls?.refresh();
      } else if (message.type === "shows_changed") {
        void showsPanelControls?.refresh();
      } else applyState(message);
    } catch (_) {}
  };

  const socketClosed = (event) => {
    // A switch to another station closed it; the new station's socket is
    // already open or opening (#70).
    if (ws.closedForSwitch || socketStation !== currentStation()) return;
    _ws = null;
    if (!authenticatedActivityActive) return;
    // The station was stopped (4409) or is no longer configured (4404):
    // not a dropped link.  The page says so once and looks again quietly.
    if (event.code === 4409 || event.code === 4404) {
      stationWentOffAir();
      return;
    }
    if (handleWebSocketAuthenticationClose(event, {
      auth,
      onExpired: expireAuthenticatedSession,
    })) return;
    if (transportDown) {
      showConnProgress("error", "Still disconnected — retrying.", "error");
    } else {
      transportDown = true;
      setConnStatus("error", "Disconnected, retrying");
    }
    setPlaybackStale(true);
    // A dropped link is not a stop.  A tunnel in front of AutoDJ closes
    // the websocket every few minutes (codes 1005 and 1006), and stopping
    // here silently ended Listen here and the decks while the next "Live"
    // claimed all was well.  The music plays on: Listen here is its own
    // connection, and the decks have their buffered files and retry a
    // load or an advance once the link is back.  Playback stops only when
    // the session really ended: a 4401 close (handled above), any request
    // answered 401, or the auth recheck below, which all end in
    // expireAuthenticatedSession.  The level now playing becomes the
    // ceiling, so a restarted server cannot push the page louder (D15).
    holdVolumeCeiling();
    setLinkUp(false);
    streamMode.setLinkUp(false);
    authenticatedActivityActive = false;
    invalidateReconnectAttempt();
    const generation = reconnectGeneration;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      void reconnectWebSocketAfterClose({
        event,
        auth,
        onExpired: expireAuthenticatedSession,
        onUnreachable: noteUnreachableProbe,
        reconnect: () => {
          if (authExpiryHandled || generation !== reconnectGeneration) return;
          authenticatedActivityActive = true;
          void librarySearchControls?.refresh();
          libraryFoldersControls?.resume();
          clockwheelPanelControls?.resume();
          categoriesPanelControls?.resume();
          introRulesControls?.resume();
          showsPanelControls?.resume();
          void schedulerPanelControls?.refresh();
          void rotationTestControls?.refresh();
          hourPreviewControls?.resume();
          connectWS();
        },
      });
    }, reconnectDelayMs);
    reconnectDelayMs = Math.min(reconnectDelayMs * 2, RECONNECT_MAX_MS);
  };
  ws.onclose = (event) => unlessLeaving(() => socketClosed(event));

  const socketFailed = () => {
    if (ws.closedForSwitch || socketStation !== currentStation()) return;
    // #conn-status is the single announcement path for transport state.
    // Writing the same sentence into the track-title region as well made
    // NVDA speak the outage three or four times every three seconds and
    // showed the error where sighted users expect the song name.
    // The error is part of the retry cycle, so onclose owns the single
    // announcement and this stays visible-only.
    if (transportDown) {
      showConnProgress("error", "Connection error.", "error");
    } else {
      transportDown = true;
      setConnStatus("error", "Disconnected, retrying");
    }
    setPlaybackStale(true);
    setLinkUp(false);
    streamMode.setLinkUp(false);
  };
  ws.onerror = () => unlessLeaving(socketFailed);
}

// ----------------------------------------------------------------
// Stations (#70): the switcher, and what changes with the station
// ----------------------------------------------------------------

const pageHeading = document.getElementById("page-heading");
const sharedContext = document.getElementById("shared-context");
const offAirBox = document.getElementById("station-off-air");
const offAirText = document.getElementById("station-off-air-text");
const btnStationStart = document.getElementById("station-start");
// The panels that show one station; their names add the station's.
let offAirTimer = null;
let stationOffAir = false;
const OFF_AIR_QUEUE_REASON = "Start the station to change the queue.";

const stationSwitcher = installStationSwitcher({
  wrap: document.getElementById("station-switcher"),
  button: document.getElementById("station-button"),
  list: document.getElementById("station-list"),
  // The switcher keeps its list open until the switch renames it.
  onChoose: (slug) => switchStation(slug),
});

// Settings > Global > Stations (#797): the list and New station.  A created station
// joins the list at once; Switch to it puts focus on the Station button.
const stationCreator = installStationCreator({
  onCreated: () => refreshStationList(),
  onChanged: async (entry, action) => {
    await refreshStationList();
    if (action === "archive" && entry?.slug === currentStation()) {
      const fallback = availableStations()[0]?.slug;
      if (fallback && fallback !== currentStation()) await switchStation(fallback);
    }
  },
  onSwitch: async (slug) => {
    await switchStation(slug);
    if (currentStation() !== slug) return false;
    stationSwitcher?.focus();
    return true;
  },
});

// "Artist - Title - Night Owl Radio - AutoDJ": the station is named unless
// it is called AutoDJ.
function pageTitle(segments) {
  const parts = [...segments];
  const name = stationName();
  if (name !== "AutoDJ") parts.push(name);
  parts.push("AutoDJ");
  return parts.join(" - ");
}

// Written only when it changes: a station switch wrote the same title
// twice, a title change for a screen reader that changed nothing (#576).
function setPageTitle(text) {
  if (document.title !== text) document.title = text;
}

function setTextIfChanged(element, text) {
  if (element && element.textContent !== text) element.textContent = text;
}

// Everything that names the station this page controls.
function renderStationContext() {
  stationSwitcher?.render();
  stationCreator?.render();
  const several = severalStations();
  const name = stationName();
  setTextIfChanged(pageHeading, several && name !== "AutoDJ" ? `AutoDJ: ${name}` : "AutoDJ");
  setTextIfChanged(sharedContext, several ? "Shared by all stations" : "");
  setTextIfChanged(btnStationStart, `Start ${name}`);
  if (stationOffAir) setTextIfChanged(offAirText, `${name} is off air.`);
  if (_lastState) setPageTitle(pageTitle(titleSegments(_lastState.current_track)));
  renderListenContext();
}

function titleSegments(track) {
  return track ? [track.artist, track.title].filter(Boolean) : [];
}

// Listen here says which station it plays once the page controls another.
function renderListenContext() {
  const elsewhere = streamMode.isListening() && listenStation !== currentStation();
  const text = elsewhere ? `Playing ${stationName(listenStation)}` : "";
  const note = document.getElementById("listen-station");
  setTextIfChanged(note, text);
  if (note && note.hidden === Boolean(text)) note.hidden = !text;
}

function setOffAir(offAir) {
  stationOffAir = offAir;
  schedulerPanelControls?.setOffAir(offAir);
  setQueueDisabledReason(_queueEls, offAir ? OFF_AIR_QUEUE_REASON : "");
  librarySearchControls?.setQueueDisabledReason(offAir ? OFF_AIR_QUEUE_REASON : "");
  listenerRequestControls?.setQueueDisabledReason(offAir ? OFF_AIR_QUEUE_REASON : "");
  setStoppedPlaybackControls(offAir);
  if (offAir) stoppedActionsObserver.observe(document.body, { childList: true, subtree: true });
  else stoppedActionsObserver.disconnect();
  if (offAirBox && offAirBox.hidden === offAir) offAirBox.hidden = !offAir;
  if (offAir) setTextIfChanged(offAirText, `${stationName()} is off air.`);
  if (!offAir && offAirTimer !== null) {
    clearTimeout(offAirTimer);
    offAirTimer = null;
  }
}

// Saved settings remain usable when a station is stopped. Disable actions
// that start playback or mutate its live queue; leave editor inputs alone.
function setStoppedPlaybackControls(stopped) {
  const controls = [
    btnPause, btnSkip, btnShuffle, btnDiscovery,
    ...document.querySelectorAll("#queue-clear, #recording-toggle, #ln-test, #shows-play-now, #cart-wall [data-slot], #ads-breaks button[aria-label^='Run now, ad break']"),
  ].filter(Boolean);
  for (const control of controls) control.disabled = stopped;
}

document.addEventListener("click", (event) => {
  if (!stationOffAir) return;
  const action = event.target?.closest?.("#queue-clear, #recording-toggle, #ln-test, #shows-play-now, #cart-wall [data-slot], #ads-breaks button[aria-label^='Run now, ad break']");
  if (!action) return;
  event.preventDefault();
  event.stopImmediatePropagation();
}, true);

const stoppedActionsObserver = new document.defaultView.MutationObserver((records) => {
  if (!stationOffAir) return;
  for (const record of records) {
    for (const node of record.addedNodes) {
      if (node.nodeType !== 1) continue;
      const actions = [];
      if (node.matches?.("#cart-wall [data-slot], #ads-breaks button[aria-label^='Run now, ad break']")) actions.push(node);
      actions.push(...node.querySelectorAll?.("#cart-wall [data-slot], #ads-breaks button[aria-label^='Run now, ad break']") || []);
      for (const action of actions) action.disabled = true;
    }
  }
});

// Whether the list loaded; a failure keeps the list the page had.
async function refreshStationList() {
  let loaded = false;
  try {
    const body = await requestJson("/api/stations");
    setTimeFormat(body.time_format);
    setKnownStations(body.stations);
    loaded = true;
  } catch (errorValue) {
    if (errorValue?.status !== 404) reportBackgroundRequestError(errorValue);
  }
  renderStationContext();
  return loaded;
}

// The last station chosen in this browser, used when the address names
// none; the address wins.  Storage that is blocked just forgets.
const LAST_STATION_KEY = "autodj.station";
function rememberLastStation(slug) {
  try {
    if (slug === DEFAULT_STATION) globalThis.localStorage?.removeItem(LAST_STATION_KEY);
    else globalThis.localStorage?.setItem(LAST_STATION_KEY, slug);
  } catch (_) {
    // Not remembered; the address still keeps it for this tab.
  }
}
function lastStation() {
  try {
    return stationFromAddress(`?station=${encodeURIComponent(
      globalThis.localStorage?.getItem(LAST_STATION_KEY) || "")}`);
  } catch (_) {
    return null;
  }
}

// The station this page controls has stopped: the connection pill, the
// one transport announcement, says "Off air" once; Now Playing shows
// Start; the page looks every 10 seconds whether it is back.
function stationWentOffAir() {
  const station = currentStation();
  clearStationViews({ keepSettings: true });
  setOffAir(true);
  setConnStatus("error", "Off air");
  void requestJson("/api/settings").then((settings) => {
    if (station === currentStation() && stationOffAir) applySavedSettings(settings);
  }).catch(reportBackgroundRequestError);
  scheduleOffAirCheck();
}

function scheduleOffAirCheck() {
  if (offAirTimer !== null) clearTimeout(offAirTimer);
  const station = currentStation();
  offAirTimer = setTimeout(async () => {
    offAirTimer = null;
    if (station !== currentStation() || !authenticatedActivityActive) return;
    await refreshStationList();
    if (station !== currentStation()) return;
    if (isOnAir(stationEntry())) void loadStation({ announce: false });
    else {
      if (!document.getElementById("panel-settings").hidden) void profileControls?.refresh();
      scheduleOffAirCheck();
    }
  }, 10000);
}

// The station's state, or null while it is stopped.
async function requestStationState() {
  try {
    return await requestJson("/api/status");
  } catch (errorValue) {
    if (errorValue?.status === 409) return null;
    throw errorValue;
  }
}

// Every panel that shows the station asks it again.
function refreshStationPanels() {
  speechControls?.pause();
  void speechControls?.refresh();
  void timeSettings.load();
  streamSettings.retryIfMissing();
  void listenerControls.refresh();
  void nowPlayingSettings?.load();
  clockwheelPanelControls?.resume();
  void clockwheelPanelControls?.refresh();
  // Each station has its own categories, like its clockwheels.
  categoriesPanelControls?.resume();
  void categoriesPanelControls?.refresh();
  showsPanelControls?.resume();
  void schedulerPanelControls?.refresh();
  void rotationTestControls?.refresh();
  hourPreviewControls?.resume();
  void hourPreviewControls?.refresh();
  void programmeReviewControls?.refresh({ ifOpen: true });
  void cartWallControls?.refresh();
  void timeCheckControls?.refresh();
  void breakSettingsControls?.refresh();
  void publicSettings.refresh();
  void voiceTrackerControls?.refresh();
  void liveSettings?.refresh();
  void adsControls?.refresh();
  void linerControls?.refresh();
  void profileControls?.refresh();
  void fetchHistory(1);
  void libraryFoldersControls?.refreshIntros?.();
  introRulesControls?.refresh();
}

// Shows the station this page now controls: its state, its socket, its
// panels.  Returns its state, or null when it is off air.
async function loadStation({ announce = true } = {}) {
  const station = currentStation();
  let state = null;
  let failure = null;
  try {
    state = await requestStationState();
  } catch (errorValue) {
    if (station !== currentStation()) return null;
    failure = errorValue;
    // Said below with the station's name when the switch is announced.
    if (!announce) reportBackgroundRequestError(errorValue);
  }
  if (station !== currentStation()) return null;
  if (state) {
    setOffAir(false);
    // The switch's own line below names the song: it is not said twice.
    applyState(state, { announceTrack: !announce });
    if (!_ws) connectWS({ quiet: true, switching: announce });
  } else if (failure) {
    // Only a 409 says the station is stopped.  Any other failure is
    // not "Off air": the socket brings the state when it opens, and its
    // retries cover a server that cannot be reached.
    setOffAir(false);
    if (!_ws) connectWS({ quiet: true, switching: announce });
  } else {
    stationWentOffAir();
    try {
      const settings = await requestJson("/api/settings");
      if (station !== currentStation()) return null;
      applySavedSettings(settings);
    } catch (errorValue) {
      if (station === currentStation()) reportBackgroundRequestError(errorValue);
    }
  }
  refreshStationPanels();
  void loadSettingsDrafts();
  if (announce) {
    // Off air is said by the connection pill; this names the station.
    announceStatus(document.getElementById("sr-status"), state
      ? controllingText(stationEntry(), state.current_track ? fmtTrack(state.current_track) : null)
      : failure
        ? `Now controlling ${stationName()}. Its state could not be loaded: ${failure.message}`
        : `Now controlling ${stationName()}.`,
    { dwellMs: 6000, force: true, tone: failure ? "error" : "info" });
  }
  return state;
}

// The page's browser decks play the station they started on; the server
// would never tell them about another.  Leaving the station stops them,
// and drops clockwheel changes not saved and a voice track not booked,
// so the page asks first: once, naming everything that would go.
async function confirmLeavingStation(name) {
  const local = localOwner.owned || localOwner.acquiring;
  const decks = local || Boolean(_lastBrowserPlayback && playbackEnabled);
  const unsaved = [
    clockwheelPanelControls?.hasUnsavedWork() && "the clockwheel changes not saved yet",
    voiceTrackerControls?.hasUnsavedWork() && "the voice track not booked yet",
  ].filter(Boolean);
  if (!decks && !unsaved.length) return true;
  const lost = unsaved.length
    ? `${decks ? "It also discards" : "Switching discards"} ${unsaved.join(" and ")}.`
    : "";
  const ok = await confirmAction(document, {
    title: `Switch to ${name}?`,
    message: [
      local ? "Switching returns this station to automation."
        : decks && `This page is playing ${stationName()} itself. Switching stops that music on this page; the station goes on for everyone else.`,
      lost,
    ].filter(Boolean).join(" "),
    confirmLabel: unsaved.length ? "Switch and discard" : "Switch and stop",
  });
  if (!ok) return false;
  if (!decks) return true;
  if (local) {
    try { await localOwner.returnToAutomation(); }
    catch (error) {
      announceStatus(document.getElementById("sr-status"), error.message, { tone: "error" });
      return false;
    }
  }
  stopAllDecks();
  stopActiveLiners();
  resetTransitionCaches();
  _playOptedIn = false;
  return true;
}

async function switchStation(slug) {
  if (slug === currentStation()) return;
  if (!authenticatedActivityActive) {
    // While the link is down the page cannot load another station; it
    // says so, or choosing one would seem to do nothing.  A session that
    // ended has the pairing dialog open instead.
    if (transportDown && !authExpiryHandled) {
      announceStatus(document.getElementById("sr-status"),
        "AutoDJ is reconnecting. Choose the station again once it is back.",
        { dwellMs: 6000, force: true, tone: "error" });
    }
    return;
  }
  const entry = knownStations().find((item) => item.slug === slug);
  if (!entry || entry.archived) return;
  if (!await confirmSettingsNavigation()) return;
  if ((await libraryFoldersControls?.confirmStationChange?.()) === false) return;
  if (!await confirmLeavingStation(entry.name)) return;
  if (slug === currentStation()) return;
  resetSettingsDrafts();
  resetSettingsProfileTarget();
  selectStation(slug);
  rememberStationInAddress(slug);
  rememberLastStation(slug);
  const socket = _ws;
  _ws = null;
  if (socket) {
    socket.closedForSwitch = true;
    if (socket.readyState <= WebSocket.OPEN) socket.close(1000, "Station switched");
  }
  invalidateReconnectAttempt();
  transportDown = false;
  reconnectDelayMs = RECONNECT_BASE_MS;
  setOffAir(false);
  clearStationViews();
  streamMode.forgetEvents();
  renderStationContext();
  await loadStation();
}

btnStationStart?.addEventListener("click", () => void withDisabled(btnStationStart, async () => {
  const station = currentStation();
  const name = stationName();
  try {
    if ((await libraryFoldersControls?.confirmStationChange?.()) === false) return;
    const entry = await requestJson(`/api/stations/${encodeURIComponent(station)}/start`,
      { method: "POST" });
    if (station !== currentStation()) return;
    refreshLibraryViews();
    setKnownStations(knownStations().map((item) => (item.slug === station ? entry : item)));
    announceStatus(document.getElementById("sr-status"), `${name} started.`,
      { dwellMs: 4000, force: true });
    await loadStation({ announce: false });
    if (!stationOffAir) document.getElementById("btn-pause")?.focus();
  } catch (errorValue) {
    announceStatus(document.getElementById("sr-status"),
      failureText(`start ${name}.`, errorValue), { dwellMs: 6000, force: true, tone: "error" });
  }
}));

// Behind Cloudflare Access, a sign-in that has expired turns every
// request into a redirect to the sign-in page, which a page script
// cannot follow, so the reconnect failed quietly forever.  The auth probe
// reports each failure: a redirect is said at once, and a run of plain
// network failures is said after a few, in case they are the same thing.
// Said once per outage; retrying goes on quietly.
const SIGN_IN_EXPIRED_TEXT =
  "Your sign-in to this site has expired. Reload the page to sign in again.";
const STILL_UNREACHABLE_TEXT =
  "AutoDJ still cannot be reached. If this site asks you to sign in, "
  + "reload the page to sign in again.";
const UNREACHABLE_PROBES_BEFORE_SAYING = 3;
let _unreachableProbes = 0;
let _outageNoticeSaid = false;

function noteUnreachableProbe({ signInRedirect = false } = {}) {
  _unreachableProbes += 1;
  if (_outageNoticeSaid) return;
  if (!signInRedirect && _unreachableProbes < UNREACHABLE_PROBES_BEFORE_SAYING) return;
  _outageNoticeSaid = true;
  announceStatus(document.getElementById("sr-status"),
    signInRedirect ? SIGN_IN_EXPIRED_TEXT : STILL_UNREACHABLE_TEXT,
    { dwellMs: 10000, tone: "error" });
}

// ----------------------------------------------------------------
// Button handlers
// ----------------------------------------------------------------

// Unified Play / Pause button.  In browser-playback mode the FIRST click
// also unlocks the AudioContext (browsers require a user gesture).
// Subsequent clicks toggle pause via the server, which the state-applier
// mirrors to the active deck.
//
// The button's name stays "Play or Pause".  NVDA with Chrome did not speak
// a focused button's new label while Firefox did, on top of this status,
// and the hotkey path has no focus on the button at all, so the new
// state is said once, through the status region, in every browser.  Not
// mirrored: the glyph on the button is the visible copy.
function announcePlayState(paused) {
  announceStatus(document.getElementById("sr-status"), paused ? "Paused" : "Playing",
    { dwellMs: 3000, force: true, mirror: false });
}

btnPause.addEventListener("click", async () => {
  if (localOwner.owned) {
    try { announcePlayState(await localOwner.togglePause()); }
    catch (error) { localOwner.stop(error.message); }
    return;
  }
  const epoch = captureAuthenticatedRequestEpoch();
  // First-click unlock path \u2014 synchronous play() inside the click
  // handler is required for iOS autoplay grants.
  if (!playbackEnabled && _lastBrowserPlayback) {
    try {
      if (await withDisabled(btnPause, unlockAndPlay)) {
        _playOptedIn = true;
        announcePlayState(false);
      }
    } catch (_) { /* unlockAndPlay already announced the error */ }
    return;
  }
  // Standard transport: toggle on the server, browser deck mirrors via
  // applyBrowserPlaybackState on the next state push.
  try {
    const data = await withDisabled(
      btnPause,
      () => requestJson("/api/pause", { method: "POST" }),
    );
    if (!isAuthenticatedRequestCurrent(epoch)) return;
    const isPaused = data.paused;
    renderPlayPause(!isPaused);
    announcePlayState(isPaused);
  } catch (errorValue) {
    if (!isAuthenticatedRequestCurrent(epoch)) return;
    reportBackgroundRequestError(errorValue);
  }
});

// (`_lastBrowserPlayback` is declared up in the audio playback module so
// the click handler can safely reference it before the first WS push.)

// Beatmatch-on-skip stretches the incoming track's tempo to the outgoing
// one, as the server mix does: at most 8 % either way
// (beatmatch_max_stretch), and a wider gap is left alone.
const BEATMATCH_MAX_STRETCH = 0.08;
// After the transition the new track eases back to its own tempo over
// this long, as a DJ moves the pitch fader, instead of jumping.
const BEATMATCH_RETURN_MS = 4000;
const BEATMATCH_RETURN_STEP_MS = 100;

function beatmatchRate() {
  if (!_beatmatchOnSkip || !(_outBpmCache > 0) || !(_inBpmCache > 0)) return null;
  const ratio = _outBpmCache / _inBpmCache;
  return Math.abs(ratio - 1) <= BEATMATCH_MAX_STRETCH ? ratio : null;
}

// `finished` is startCrossfade's result: true once the transition has
// really ended (the engine's own timeline, the effect length included),
// false when it was cut short by a stop.
function returnToOwnTempo({ audio, deck, path, rate, prevPitch }, finished) {
  const restore = () => {
    if (path && deck.path !== path) return;
    deck.rateMultiplier = 1;
    deck.preservePitch = false;
    const isMusic = !deck.kind || deck.kind === "music";
    try { audio.defaultPlaybackRate = isMusic ? musicSpeedRate() : 1; } catch (_) {}
    try { audio.playbackRate = isMusic ? musicSpeedRate() : 1; } catch (_) {}
    try { audio.preservesPitch = isMusic ? prevPitch : true; } catch (_) {}
  };
  if (!finished) {
    restore();
    return;
  }
  const steps = Math.round(BEATMATCH_RETURN_MS / BEATMATCH_RETURN_STEP_MS);
  let step = 0;
  const timer = setInterval(() => {
    if ((path && deck.path !== path) || (deck.kind && deck.kind !== "music")) {
      clearInterval(timer);
      restore();
      return;
    }
    step += 1;
    // A stop or the next transition takes the deck over: hand it back now.
    if (step >= steps || !playbackEnabled || crossfading) {
      clearInterval(timer);
      restore();
      return;
    }
    const multiplier = rate + (1 - rate) * (step / steps);
    deck.rateMultiplier = multiplier;
    try { audio.defaultPlaybackRate = musicSpeedRate() * multiplier; } catch (_) {}
    try { audio.playbackRate = musicSpeedRate() * multiplier; } catch (_) {}
  }, BEATMATCH_RETURN_STEP_MS);
}

btnSkip.addEventListener("click", async () => {
  if (localOwner.owned) {
    try { await localOwner.transition(); }
    catch (error) { localOwner.stop(error.message); }
    return;
  }
  const epoch = captureAuthenticatedRequestEpoch();
  // In browser-playback mode, run a client-side crossfade with the
  // current transition effect.  Falls back to plain server skip if the
  // audio context isn't running yet (user hasn't clicked Play).
  await withDisabled(btnSkip, async () => {
  if (_lastBrowserPlayback && playbackEnabled && _ctx && _nextTrackPathCache && !crossfading) {
    // Beatmatch-on-skip: when the user opted in AND both BPMs are
    // known, stretch the standby deck's tempo so the new track joins the
    // existing groove instead of cold-cutting.  At native music speed the
    // stretch preserves pitch; with speed enabled the two rates share the
    // browser's playbackRate, so pitch follows their combined rate.  Held
    // for the whole transition, then eased back.
    const rate = beatmatchRate();
    let stretched = null;
    if (rate !== null) {
      const preservePitch = musicSpeedRate() === 1;
      const audio = decks[activeIdx ^ 1].audio;
      const deck = decks[activeIdx ^ 1];
      stretched = {
        audio, deck, path: _nextTrackPathCache, rate, prevPitch: audio.preservesPitch,
      };
      deck.rateMultiplier = rate;
      deck.preservePitch = preservePitch;
      try { audio.preservesPitch = preservePitch; } catch (_) {}
      try { audio.defaultPlaybackRate = musicSpeedRate() * rate; } catch (_) {}
      try { audio.playbackRate = musicSpeedRate() * rate; } catch (_) {}
      dbg("beatmatch-on-skip: ratio=", rate.toFixed(3),
        "(", _outBpmCache.toFixed(1), "/", _inBpmCache.toFixed(1), ")");
    }
    const finished = await startCrossfade(
      _nextTrackPathCache, _crossfadeSecondsCache, false, null, rate ?? 1,
      rate !== null && musicSpeedRate() === 1,
    );
    if (stretched) returnToOwnTempo(stretched, finished);
  } else {
    await requestJson("/api/skip", { method: "POST" });
  }
  }).catch((errorValue) => {
    if (isAuthenticatedRequestCurrent(epoch)) reportBackgroundRequestError(errorValue);
  });
});

// ----------------------------------------------------------------
// Seek slider — drag/click + keyboard.  Updates server position via
// /api/seek, and (in browser-playback mode) jumps the active deck's
// HTMLMediaElement currentTime so the audio actually skips.
// ----------------------------------------------------------------

const _seekTrack = document.getElementById("progress-track");
let _seekLastAriaUpdate = 0;
let _lastDuration = 0;
// The arrow keys need the real playback position.  aria-valuenow is the
// wrong source: it is frozen while the slider has focus (see
// flushProgressValue) and it is a rounded percentage, so every press
// restarted from wherever the slider stood when it was focused.
let _lastElapsed = 0;
let _keyboardSeek = null;
// The song on air has ended and a liner, ID or break plays before the
// next one (#428): the clock is past the song, so it has no position.
let _betweenTracks = false;

function _currentPositionSeconds() {
  if (_lastBrowserPlayback && playbackEnabled) {
    try {
      const t = decks[activeIdx].audio.currentTime;
      if (isFinite(t)) return t;
    } catch (_) {}
  }
  // Server audio: the pushed clock trails a seek by up to a tick, so a
  // press straight after another builds on the position just requested.
  if (_keyboardSeek && performance.now() - _keyboardSeek.at < 1500) {
    return _keyboardSeek.seconds;
  }
  return _lastElapsed;
}

function _seekTrackDuration() {
  // Active deck's duration when known (browser-playback mode); falls
  // back to the cached duration computed in renderState.  Both are
  // expressed in seconds.
  if (_lastBrowserPlayback) {
    try {
      const d = decks[activeIdx].audio.duration;
      if (isFinite(d) && d > 0) return d;
    } catch (_) {}
  }
  return _lastDuration;
}

function _seekByDelta(deltaSec) {
  // The server refuses too (409); saying so here is faster and clearer.
  if (_lastStreamMode) {
    srSpeak("Seeking is not available while streaming.");
    return;
  }
  const dur = _seekTrackDuration();
  // No song length (between tracks, or nothing playing): a seek would move
  // the audio without a position to say, so say so and leave it.
  if (!(dur > 0) && !_lastBrowserPlayback) {
    srSpeak("Position unknown");
    return;
  }
  const target = Math.max(0, Math.min(dur, _currentPositionSeconds() + deltaSec));
  if (_lastBrowserPlayback && dur > 0) {
    try {
      const deck = decks[activeIdx];
      deck.audio.currentTime = Math.max(
        0,
        Math.min(dur - 0.1, deck.audio.currentTime + deltaSec),
      );
    } catch (_) {}
  } else if (dur > 0) {
    // The pushed clock trails the seek, so remember where it went: the
    // next press builds on it and the slider arrows do too.
    _keyboardSeek = { seconds: target, at: performance.now() };
  }
  // Comma and period leave focus where it is, so the new position is
  // said in the seek slider's own words.
  if (dur > 0) srSpeak(`${fmtTime(target)} of ${fmtTime(dur)}`);
  hourPreviewControls?.noteSeek();
  void postJsonBestEffort("/api/seek", { delta: deltaSec }, reportBackgroundRequestError);
}

// A landmark key (#60) moved the song on air: once the server has taken
// the seek, this page follows, as a slider seek does (_seekToFrac moves the
// browser deck and tells the server too, so the server's clock and the
// hour preview stay in step).
function _applyLandmarkSeek(seconds) {
  const dur = _seekTrackDuration();
  const target = dur > 0 ? Math.max(0, Math.min(dur - 0.1, seconds)) : Math.max(0, seconds);
  if (_lastBrowserPlayback) {
    try {
      decks[activeIdx].audio.currentTime = target;
    } catch (_) {}
  } else {
    _keyboardSeek = { seconds: target, at: performance.now() };
  }
  hourPreviewControls?.noteSeek();
}

function _seekToFrac(frac, opts) {
  const dur = _seekTrackDuration();
  if (!(dur > 0)) return;
  dbg("seek ->", (frac * 100).toFixed(1) + "%", "of", dur.toFixed(1), "s");
  const f = Math.max(0, Math.min(1, frac));
  const seconds = f * dur;
  // Pointer previews update only the progress UI.  A committed pointer
  // seek (and every keyboard seek) moves local audio and informs the server.
  if (_lastBrowserPlayback && (!opts || opts.local !== false)) {
    try {
      decks[activeIdx].audio.currentTime = Math.max(0, Math.min(dur - 0.1, seconds));
    } catch (_) {}
  }
  // Throttle aria updates while dragging to avoid flooding NVDA.
  const now = performance.now();
  const force = !!(opts && opts.force);
  if (force || now - _seekLastAriaUpdate > 150) {
    _seekLastAriaUpdate = now;
    if (_seekTrack) {
      const pct = (f * 100).toFixed(0);
      _seekTrack.setAttribute("aria-valuenow", pct);
      _seekTrack.setAttribute("aria-valuetext",
        `${fmtTime(seconds)} of ${fmtTime(dur)}`);
    }
    if (progressFill) progressFill.style.width = (f * 100).toFixed(1) + "%";
    if (progressLbl) progressLbl.textContent = `${fmtTime(seconds)} / ${fmtTime(dur)}`;
  }
  if (!opts || opts.post !== false) {
    hourPreviewControls?.noteSeek();
    void postJsonBestEffort("/api/seek", { seconds }, reportBackgroundRequestError);
  }
}

if (_seekTrack) {
  // Catch the slider up with the broadcast position the moment it stops
  // being focused, so nothing is ever left stale.
  _seekTrack.addEventListener("blur", () => flushProgressValue(_seekTrack));

  function seekFromPointer(e, opts) {
    const rect = _seekTrack.getBoundingClientRect();
    _seekToFrac((e.clientX - rect.left) / rect.width, opts);
  }
  _seekController = installSeekController(_seekTrack, {
    preview: (event) => seekFromPointer(event, {
      force: event.type === "pointerdown",
      local: false,
      post: false,
    }),
    commit: (event) => seekFromPointer(event, { force: true }),
  });
  _seekTrack.addEventListener("keydown", (e) => {
    const dur = _seekTrackDuration();
    if (!(dur > 0)) return;
    const cur = _currentPositionSeconds();
    let next = cur;
    let handled = true;
    switch (e.key) {
      case "ArrowLeft":  next = cur - (e.shiftKey ? 15 : 5); break;
      case "ArrowRight": next = cur + (e.shiftKey ? 15 : 5); break;
      case "PageDown":   next = cur - 15; break;
      case "PageUp":     next = cur + 15; break;
      case "Home":       next = 0; break;
      case "End":        next = Math.max(0, dur - 1); break;
      default: handled = false;
    }
    if (handled) {
      e.preventDefault();
      const target = Math.max(0, Math.min(dur, next));
      _keyboardSeek = { seconds: target, at: performance.now() };
      // force: the focused slider's value text is rewritten at once, so
      // NVDA reads the new position exactly once per press.
      _seekToFrac(target / dur, { force: true });
    }
  });
}

const btnShuffle = document.getElementById("btn-shuffle");
if (btnShuffle) {
  btnShuffle.addEventListener("click", async () => {
    const epoch = captureAuthenticatedRequestEpoch();
    const stateGeneration = _stateApplicationGeneration;
    try {
      const state = await withDisabled(
        btnShuffle,
        () => requestJson("/api/random-track", { method: "POST" }),
      );
      if (!isAuthenticatedRequestCurrent(epoch)
          || stateGeneration !== _stateApplicationGeneration) return;
      applyState(state);
    } catch (errorValue) {
      if (!isAuthenticatedRequestCurrent(epoch)) return;
      reportBackgroundRequestError(errorValue);
    }
  });
}

// The M key leaves focus where it was, so the new state is said out loud;
// on the focused button NVDA already reads the pressed state change.
function sayMuteState(muted) {
  if (document.activeElement !== btnMute) srSpeak(muted ? "Muted" : "Unmuted");
}

btnMute.addEventListener("click", async () => {
  // Stream mode: mute this page's listening only, never the station.
  // With --server-audio as well, the server's mute covers both.
  if (localOwner.owned || (_lastStreamMode && !_lastStreamServerAudio)) {
    _pageMuted = !_pageMuted;
    applyPageLevel();
    renderMute(_pageMuted);
    sayMuteState(_pageMuted);
    return;
  }
  const epoch = captureAuthenticatedRequestEpoch();
  let data;
  try {
    data = await withDisabled(
      btnMute,
      () => requestJson("/api/mute", { method: "POST" }),
    );
  } catch (errorValue) {
    if (!isAuthenticatedRequestCurrent(epoch)) return;
    reportBackgroundRequestError(errorValue);
    return;
  }
  if (!isAuthenticatedRequestCurrent(epoch)) return;
  _pageMuted = Boolean(data.muted);
  applyPageLevel();
  renderMute(data.muted);
  sayMuteState(data.muted);
});

// Shortcuts modal: toolbar button + Close button inside the modal.
const btnShortcuts = document.getElementById("btn-shortcuts");
const btnShortcutsClose = document.getElementById("btn-shortcuts-close");
if (btnShortcuts) {
  btnShortcuts.addEventListener("click", () => toggleShortcutsModal());
}
if (btnShortcutsClose) {
  btnShortcutsClose.addEventListener("click", () => {
    const modal = document.getElementById("hotkey-help-modal");
    // Closing through the toggle puts focus back on what opened the list.
    if (modal && modal.open) toggleShortcutsModal();
  });
}

function renderDiscovery(isOn) {
  setAttributeIfChanged(btnDiscovery, "aria-pressed", isOn ? "true" : "false");
  setButtonContent(btnDiscovery, isOn
    ? '<span aria-hidden="true">\u25c8</span> Discovery <small aria-hidden="true">ON</small>'
    : '<span aria-hidden="true">\u25c8</span> Discovery');
}

// Discovery toggle.  The button keeps focus, so NVDA reads its new pressed
// state; nothing else is announced.
btnDiscovery.addEventListener("click", async () => {
  const epoch = captureAuthenticatedRequestEpoch();
  let data;
  try {
    data = await withDisabled(
      btnDiscovery,
      () => requestJson("/api/discovery/toggle", { method: "POST" }),
    );
  } catch (errorValue) {
    if (!isAuthenticatedRequestCurrent(epoch)) return;
    reportBackgroundRequestError(errorValue);
    return;
  }
  if (!isAuthenticatedRequestCurrent(epoch)) return;
  renderDiscovery(Boolean(data.discovery_enabled));
});

// Volume slider — debounced to avoid flooding server + announce only on
// user-initiated change (separate live region so the WS state echo
// doesn't re-announce every second).
let volTimer = null;
let volAnnounceTimer = null;

// Live-region helpers live in ./modules/live-region.js.
import { makeSay,
  announceStatus,
  clearLiveRegionLater,
  installVisibleStatusBehaviour,
  showVisibleStatus,
  shownText,
  writeLive,
  writeQuietly,
} from "./modules/live-region.js";

installVisibleStatusBehaviour();
// Logarithmic (perceptual) volume curve — humans hear loudness as
// log of amplitude, so a linear slider feels backwards: 0-50 % barely
// changes, 80-100 % feels too loud.  Map slider 0-100 → gain via
// `(10 ** (slider/50 - 2))` so −60 dB at 0, −20 dB at 50, 0 dB at 100.
function _sliderToGain(pct) {
  if (pct <= 0) return 0;
  // Standard "audio fader" curve — exponentially-spaced dB to linear
  const db = (pct / 50.0 - 2.0) * 30.0;   // 0%→−60 dB, 50%→−30 dB, 100%→0 dB
  return Math.pow(10, db / 20.0);
}

// Inverse of _sliderToGain — used when writing the server-broadcast
// gain back into the slider (so the WS echo doesn't snap the fader).
function _gainToSlider(gain) {
  if (!gain || gain <= 0) return 0;
  if (gain >= 1) return 100;
  const db = 20 * Math.log10(gain);
  const pct = (db / 30.0 + 2.0) * 50.0;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

// The volume change this page is still saving.  A state push that left
// the server before the save carries the old volume and threw the slider
// back under the listener's arrow keys.  A fixed 600 ms guard still lost
// to a slow round trip, so the guard is the save itself: from the slider's
// input, through the debounce and the request, until a push carries the
// saved volume.  A failed save ends it, so the next push puts the slider
// back where the server has it.  VOLUME_ECHO_WAIT_MS only backstops an
// echo that never comes.
let _volumeSave = null;   // { sent: gain | null, answeredAt }
const VOLUME_ECHO_WAIT_MS = 5000;

function volumeSaveHolds(pushed) {
  const save = _volumeSave;
  if (!save) return false;
  if (save.sent === null) return true;
  if ((Number.isFinite(pushed) && Math.abs(pushed - save.sent) < 1e-9)
      || Date.now() - save.answeredAt > VOLUME_ECHO_WAIT_MS) {
    _volumeSave = null;
    return false;
  }
  return true;
}

// The loudest gain the page may take from the server without a volume
// change made on this page; null when there is no limit.  Set when the
// link drops (or the session ends) to the level the page was playing
// at, kept at the lowest such level, and lifted by the next volume
// change here.  Before the first state the page has no level of its
// own, so the server's volume is taken as it is.
let _volumeCeiling = null;

function holdVolumeCeiling() {
  if (_lastState === null) return;
  _volumeCeiling = _volumeCeiling === null ? _pageGain : Math.min(_volumeCeiling, _pageGain);
}

// The page's volume as a linear gain (the fader curve already applied)
// and its mute.  The volume is 0 until the first state (or a slider
// move) sets it, so nothing plays at full before the page knows its
// level.  _pageLevelSet says whether the page has a level of its own.
let _pageGain = 0;
let _pageMuted = false;
let _pageLevelSet = false;

// The one place the page's volume and mute reach its audio outputs:
// the Web Audio master (both decks, every transition effect and voice
// liners play through it) and every <audio> or <video> in the page
// that plays straight to the speakers (the stream's Listen here).  The
// decks are left alone: their sound reaches the master through Web
// Audio, where their own volume would apply the level twice.  Both a
// GainNode's gain and a media element's volume scale the amplitude
// linearly, so the same fader gain gives the same loudness on each.
// A preview on a device of its own (Settings, Preview output device) is
// a cue for headphones, not part of what the page plays: it starts at
// full level, unmuted, and from then on only its own player's volume and
// mute change it.  On the system default it follows the page as before.
// Runs on every state push, slider move, mute change and reconnect,
// and before any element starts playing.
const _ownLevelPreviews = new WeakSet();
function applyPageLevel() {
  setVolume(_pageGain);
  setMuted(_pageMuted);
  const deckElements = new Set(decks.map((deck) => deck.audio));
  for (const element of document.querySelectorAll("audio, video")) {
    if (deckElements.has(element)) continue;
    if (element.hasAttribute("data-preview-output") && element.sinkId) {
      if (!_ownLevelPreviews.has(element)) {
        _ownLevelPreviews.add(element);
        element.volume = 1;
        element.muted = false;
      }
      continue;
    }
    _ownLevelPreviews.delete(element);
    if (element.volume !== _pageGain) element.volume = _pageGain;
    if (element.muted !== _pageMuted) element.muted = _pageMuted;
  }
}

volSlider.addEventListener("input", () => {
  const val = parseInt(volSlider.value, 10);
  _volumeCeiling = null;
  volPct.textContent = val + "%";
  // The focused slider speaks its own value ("95%"), so the live region
  // below is only for changes made while focus is elsewhere (the Up and
  // Down arrow shortcuts); otherwise NVDA said the volume twice.
  volSlider.setAttribute("aria-valuetext", `${val}%`);
  const spokenBySlider = document.activeElement === volSlider;
  // Stream mode drives this page's listening, and goes to the server only
  // when --server-audio plays the mix on the machine's speakers too.  The
  // station's listeners never hear the change.
  _pageGain = _sliderToGain(val);
  _pageLevelSet = true;
  applyPageLevel();
  if (!localOwner.owned && (!_lastStreamMode || _lastStreamServerAudio)) sendVolume(val);
  // Polite announce for shortcut presses, debounced so holding the key
  // does not read every intermediate step.
  // Cleared 3 s after the announcement so AT users running with a
  // Speech Viewer (or sighted users with a CSS override that reveals
  // visually-hidden regions) don't see a stale "Volume 90%" parked at
  // the bottom of the page after the announcer has already spoken it.
  clearTimeout(volAnnounceTimer);
  if (spokenBySlider) return;
  volAnnounceTimer = setTimeout(() => {
    if (volAnnounce) {
      volAnnounce.textContent = `Volume ${val}%.`;
      clearLiveRegionLater(volAnnounce);
    }
  }, 250);
});

function sendVolume(val) {
  const save = _volumeSave = { sent: null, answeredAt: 0 };
  clearTimeout(volTimer);
  volTimer = setTimeout(() => {
    // Send the perceptual gain (matches what we drive locally) so the
    // server-side player + WebSocket echo stay in sync with the slider.
    const gain = _sliderToGain(val);
    void requestJsonBestEffort("/api/volume", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ volume: gain }),
    }, reportBackgroundRequestError).then((reply) => {
      if (_volumeSave !== save) return;   // a newer change owns the slider
      if (reply === null) {
        _volumeSave = null;
        return;
      }
      save.sent = Number.isFinite(reply.volume) ? reply.volume : gain;
      save.answeredAt = Date.now();
    });
  }, 120);
}

// ----------------------------------------------------------------
// Keyboard shortcuts.  Wired here,
// after every DOM ref it needs has been declared above.
import {
  bracketSeekEnabled,
  installHotkeys,
  toggleShortcutsModal,
  updateShortcutHints,
} from "./modules/hotkeys.js";
import { installLandmarks } from "./modules/landmarks.js";

// Spoken track landmarks (#60): Track info's Song structure, the bracket
// keys and Shift+U.
const landmarkControls = installLandmarks({
  isCurrent: authenticatedInteractionEnabled,
  getPlaying: () => {
    const track = _lastState?.current_track;
    if (!track?.path) return null;
    return {
      path: track.path,
      position: _currentPositionSeconds(),
      duration: _seekTrackDuration(),
      bpm: track.bpm || 0,
    };
  },
  seekOnAir: bracketSeekEnabled,
  isStreamMode: () => _lastStreamMode,
  applyLocalSeek: _applyLandmarkSeek,
});

installHotkeys({
  btnSkip,
  btnShuffle,
  btnMute,
  btnTrackInfo: document.getElementById("edit-current-points"),
  volSlider,
  // The deck caches exist only in browser mode; elsewhere the server's
  // track carries the tempo and the (stream-delayed) clock.
  getBpm:      () => (_lastBrowserPlayback
    ? _outBpmCache
    : (_lastState && _lastState.current_track && _lastState.current_track.bpm) || 0),
  getTrack:    () => _lastState && _lastState.current_track,
  getNextTrack:() => _lastState && _lastState.next_track,
  getRemaining:() => {
    const dur = _seekTrackDuration();
    if (!dur) return null;
    if (!_lastBrowserPlayback) return Math.max(0, dur - _lastElapsed);
    try { return Math.max(0, dur - decks[activeIdx].audio.currentTime); } catch (_) { return null; }
  },
  getLyricLine: currentLyricLine,
  getPosition: () => {
    const duration = _seekTrackDuration();
    return duration > 0 ? { elapsed: _currentPositionSeconds(), duration } : null;
  },
  getQueue:    () => _lastState && _lastState.queue,
  getJobStatus: () => libraryJobControls?.readStatus() || "No library job has run.",
  speakHour: () => hourPreviewControls?.speakSummary(),
  jumpLandmark: (direction) => landmarkControls.jump(direction),
  getUpcomingLandmark: () => landmarkControls.upcoming(),
  isEnabled: authenticatedInteractionEnabled,
  bracketSeekToggle: document.getElementById("hotkeys-bracket-seek"),
  focusStationSwitcher: () => {
    if (!severalStations()) return false;
    stationSwitcher?.open();
    return true;
  },
  getStationText: () => (severalStations()
    ? controllingText(stationEntry(), _lastState?.current_track ? fmtTrack(_lastState.current_track) : null)
      .replace(/^Now controlling/, "Controlling")
    : `This server has one station, ${stationName()}.`),
  stepStation: (by) => {
    const all = availableStations();
    if (all.length < 2) return false;
    const at = all.findIndex((item) => item.slug === currentStation());
    void switchStation(all[(at + by + all.length) % all.length].slug);
    return true;
  },
  // In stream mode Play / Pause stops the station for every listener, so
  // k toggles Listen here (this page only) instead.
  togglePlay:  () => {
    if (localOwner.owned || !_lastStreamMode) {
      btnPause.click();
      return;
    }
    btnListen.click();
    // A focused Listen here speaks its own pressed state.
    if (document.activeElement !== btnListen) {
      srSpeak(streamMode.isListening() ? "Listening" : "Stopped listening");
    }
  },
});


import {
  updateMediaSession,
  installMediaActionHandlers,
} from "./modules/media-session.js";

// The OS media keys (and the system's media overlay) can reach any tab,
// including one where the listener never played, so they never start
// sound on a page that has not opted in with its own Play or Listen here.
// In stream mode they start and stop Listen here.  Pause only
// ever stops: a page that is not playing ignores it, where the server's
// pause toggle would have unpaused the station.  Each returns true when
// the key is dealt with here, ignored included; false lets the server's
// pause toggle run.
async function mediaKeyPlay() {
  if (_lastStreamMode) {
    if (_listenOptedIn && !streamMode.isListening()) await streamMode.toggleListen();
    return true;
  }
  if (_lastBrowserPlayback && !playbackEnabled) {
    if (!_playOptedIn) return true;
    try {
      await unlockAndPlay();
    } catch (_errorValue) {
      // unlockAndPlay owns the visible error announcement.
    }
    return true;
  }
  return _lastState?.is_paused !== true;
}

function mediaKeyPause() {
  if (_lastStreamMode) {
    streamMode.stop();
    return true;
  }
  if (_lastBrowserPlayback && !playbackEnabled) return true;
  return _lastState?.is_paused === true;
}

installMediaActionHandlers({
  isEnabled: authenticatedInteractionEnabled,
  onPause: mediaKeyPause,
  onPlay: mediaKeyPlay,
  onRequestError: reportBackgroundRequestError,
});

import { installSearch } from "./modules/search.js";

// Play now on a search result is pressing Play on this page: a browser-
// playback page that is not playing yet opts in and starts its deck in
// the same click, on the chosen track.  Resolves true once it plays (or,
// with nothing to start here, once the request is done); false when
// unlockAndPlay has already said why nothing plays.  A failed request is
// thrown for the caller to report.
async function playNowHere(request) {
  if (!_lastBrowserPlayback || playbackEnabled) {
    await request();
    return true;
  }
  let requested = false;
  try {
    const started = await unlockAndPlay(async () => {
      await request();
      requested = true;
    });
    if (started) _playOptedIn = true;
    return started;
  } catch (errorValue) {
    if (!requested) throw errorValue;
    return false;  // unlockAndPlay announced the error
  }
}

const libraryBrowseFolder = document.getElementById("library-folder");
const libraryKind = document.getElementById("library-kind");
let registeredLibraryFolders = [];
function updateLibraryFolderOptions() {
  if (!libraryBrowseFolder) return;
  const selected = libraryBrowseFolder.value;
  const option = (value, label) => {
    const element = document.createElement("option");
    element.value = value;
    element.textContent = label;
    return element;
  };
  const available = registeredLibraryFolders.filter((folder) => folder.kind === libraryKind.value);
  libraryBrowseFolder.replaceChildren(option("all", "All folders"), ...available.map((folder) => option(`folder:${folder.id}`, folder.path)));
  libraryBrowseFolder.value = [...libraryBrowseFolder.options].some((item) => item.value === selected) ? selected : "all";
  if (libraryBrowseFolder.value !== selected) libraryBrowseFolder.dispatchEvent(new Event("change"));
}
libraryKind.addEventListener("change", () => {
  libraryBrowseFolder.value = "all";
  updateLibraryFolderOptions();
});
librarySearchControls = installSearch({
  searchInput,
  btnSearch,
  searchResults,
  searchCount,
  queueAnnounce,
  searchStatus: document.getElementById("search-status"),
  queueDisabledReason: stationOffAir ? OFF_AIR_QUEUE_REASON : "",
  folderSelect: libraryBrowseFolder,
  kindSelect: libraryKind,
  sortSelect: document.getElementById("library-sort"),
  isEnabled: authenticatedInteractionEnabled,
  previousPage: document.getElementById("library-browse-previous"),
  nextPage: document.getElementById("library-browse-next"),
  playNow: playNowHere,
});

// ----------------------------------------------------------------
import {
  installLibraryJobs,
} from "./modules/library-jobs.js";

const _libEls = {
  runIndex:        document.getElementById("lib-run-index"),
  runEnrich:       document.getElementById("lib-run-enrich"),
  runPrune:        document.getElementById("lib-run-prune"),
  runStats:        document.getElementById("lib-run-stats"),
  runStop:         document.getElementById("lib-run-stop"),
  indexLimit:      document.getElementById("lib-index-limit"),
  statsRefresh:    document.getElementById("lib-stats-refresh"),
  libLog:          document.getElementById("library-log"),
  jobStatus:       document.getElementById("lib-job-status"),
  jobElapsed:      document.getElementById("lib-job-elapsed"),
  statCount:       document.getElementById("lib-stat-count"),
  statAvgBpm:      document.getElementById("lib-stat-avg-bpm"),
  statWithKey:     document.getElementById("lib-stat-with-key"),
  statWithGenre:   document.getElementById("lib-stat-with-genre"),
  statWithEnergy:  document.getElementById("lib-stat-with-energy"),
};

// ----------------------------------------------------------------
// History tab
// ----------------------------------------------------------------
import { formatPlayedAt, updateHistoryDateHeadings } from "./modules/history-format.js";
import { installHistoryExport } from "./modules/history-export.js";
import { historyDateRange, refreshHistoryRange, setHistoryRangePreset } from "./modules/history-range.js";
import { createSelectionAnnouncer } from "./modules/live-region.js";
import {
  applyHistoryFilterOnEnter, createHistoryFilterFeedback, historyFiltersKey, historyKindLabel,
  historyQuery, readShowLiners, setHistoryTypeColumn, showHistoryCustomDateRange, writeShowLiners,
} from "./modules/history-view.js";
import { defaultStorage } from "./modules/safe-storage.js";

let _histPage = 1;
const historyRowMenus = new WeakMap();
// Keep the prior preference key/value for browsers upgrading from #601.
let _histShowLiners = readShowLiners(defaultStorage());
const historyNavigation = installTableNavigation(document.getElementById("history-tbody"));
installRowActionMenus(document.getElementById("history-tbody"));
// The history request in flight: a newer one aborts it.
let historyRequest = null;
let historyFilterTimer = null;
const historySelection = createSelectionAnnouncer((message, token) => {
  historyFeedback.deliver(message, token);
});
const historyFeedback = createHistoryFilterFeedback(historySelection, (message) => {
  if (!historyViewShown() || document.visibilityState === "hidden") return;
  announceStatus(document.getElementById("sr-status"), message,
    { dwellMs: 3000, force: true, mirror: false });
});
// Page 1's newest played_at; null when
// page 1 is not on screen, so a track change rebuilds instead of adding.
let _histNewestAt = null;
// The playing track's path, to notice a track change on the 1 Hz push.
let _histPlayingPath = null;

// A live DJ session (#48) is a row too: kind "live", the DJ as the artist,
// no file and so no Track info, and "On the air" until it ends.  With
// nonmusic items shown a Type column says what each row is; a liner file
// opens in Track info, and other non-music items have none.
function historyRowHtml(it, withType = false, existing = null) {
  const historyId = it.event_id || `${it.played_at}:${it.path || ""}`;
  const kind = it.kind || "song";
  const live = kind === "live";
  const values = [
    formatPlayedAt(it.played_at, false), live ? it.title || "Live" : it.title ?? "", it.artist ?? "",
    live && !it.ended_at ? "On the air" : _fmtDuration(it.duration),
    ...(withType ? [historyKindLabel(kind)] : []),
  ];
  const row = existing && existing.cells.length === values.length + 1
    ? existing : tableRow(document, [...values, ""], { nameIndex: 1 });
  values.forEach((value, index) => {
    const cell = row.cells[index];
    const menu = cell.querySelector(":scope > .row-actions-menu");
    if (!menu) cell.textContent = value;
    else if (cell.firstChild?.nodeType === 3) cell.firstChild.data = value;
    else cell.prepend(value);
    if (menu && "menuLabel" in cell.dataset && cell.getAttribute("aria-label") !== value) {
      cell.setAttribute("aria-label", value);
    }
  });
  row.dataset.historyId = historyId;
  row.dataset.playedAt = it.played_at;
  row.dataset.kind = kind;
  const eligible = kind === "song" || kind === "liner";
  let menu = historyRowMenus.get(row);
  if (eligible) {
    const action = trackInfoAction(document, {
      path: it.path,
      kind: kind === "liner" ? "liner" : "music",
      disabledReason: it.path ? "" : "Track info is unavailable because this history entry has no saved recording path.",
    });
    const openTrackInfo = action.run;
    action.run = (button, origin) => {
      historyFeedback.cancel();
      openTrackInfo(button, origin);
    };
    if (!menu) {
      menu = createRowActionsMenu({ doc: document, name: "", actions: [action],
        status: document.getElementById("sr-status") });
      menu.update([it.artist, it.title].filter(Boolean).join(", ") || it.title || "History entry", [action]);
      row.cells[row.cells.length - 1].replaceWith(rowActionsCell(document, menu));
      historyRowMenus.set(row, menu);
    } else menu.update([it.artist, it.title].filter(Boolean).join(", ") || it.title || "History entry", [action]);
  } else if (menu) {
    if (menu.element.contains(document.activeElement)) row.cells[1]?.focus();
    menu.close();
    menu.element.remove();
    historyRowMenus.delete(row);
  }
  return row;
}

function historyFilters() {
  const range = historyDateRange(
    document.getElementById("hist-export-from")?.value || "",
    document.getElementById("hist-export-to")?.value || "",
  );
  return {
    ...range,
    q: document.getElementById("hist-filter-q")?.value || "",
    nonmusic: Boolean(document.getElementById("hist-show-liners")?.checked),
  };
}

function historyFeedbackKey(filters) {
  return historyFiltersKey({
    ...filters,
    preset: document.getElementById("hist-date-preset")?.value || "",
  });
}

function applyHistoryFilters({ announce = "filters", focusInvalid = false } = {}) {
  if (historyFilterTimer !== null) {
    clearTimeout(historyFilterTimer);
    historyFilterTimer = null;
  }
  _histPage = 1;
  const { from, to } = historyFilters();
  const fromInput = document.getElementById("hist-export-from");
  const toInput = document.getElementById("hist-export-to");
  let invalid = null;
  if (!from || !to) invalid = { input: from ? toInput : fromInput, message: "Choose both a From date and a To date." };
  else if (from > to) invalid = { input: fromInput, message: "The From date is after the To date." };
  if (invalid) {
    historyRequest?.abort();
    historyFeedback.cancel();
    announceStatus(document.getElementById("sr-status"), invalid.message,
      { dwellMs: 6000, force: true, tone: "error" });
    if (focusInvalid) {
      invalid.input.focus();
    }
    return;
  }
  void fetchHistory(1, { announce });
}

function scheduleHistoryTextFilter() {
  historyRequest?.abort();
  historyFeedback.cancel();
  if (historyFilterTimer !== null) clearTimeout(historyFilterTimer);
  historyFilterTimer = setTimeout(() => {
    historyFilterTimer = null;
    applyHistoryFilters();
  }, 300);
  _histPage = 1;
}

function showHistoryPaging(data) {
  const pageText = `Page ${data.page} of ${data.pages}`;
  document.getElementById("hist-page-info").textContent = pageText;
  const goto = document.getElementById("hist-goto");
  if (goto) goto.value = data.page;
  // aria-disabled, not disabled: Next is usually the focused control
  // when the last page arrives, and disabling it would drop focus to
  // the top of the page.  The click handlers honour the attribute.
  document.getElementById("hist-prev")
    .setAttribute("aria-disabled", String(data.page <= 1));
  document.getElementById("hist-next")
    .setAttribute("aria-disabled", String(data.page >= data.pages));
  return pageText;
}

function _fmtDuration(sec) {
  const s = Math.round(sec || 0);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function focusRemainingHistoryRow(tbody, index, message, column = null) {
  const rows = [...tbody.querySelectorAll("tr[data-played-at]")];
  const row = rows[Math.min(index, rows.length - 1)];
  const cells = row?.querySelectorAll("td[role=gridcell], td[role=rowheader]");
  // A live session's row has no Track info button: its title cell instead.
  const target = column === null ? cells?.[1]
    : cells?.[column];
  const fallback = target
    || document.querySelector("#panel-history > h2");
  if (fallback?.tagName !== "BUTTON") fallback?.setAttribute("tabindex", "-1");
  fallback?.focus();
  announceStatus(document.getElementById("sr-status"), message,
    { dwellMs: 6000, force: true, mirror: false });
}

// announce: "page" says where paging landed; "refresh" confirms a
// Refresh press; "filters" says the result count after a selection change.
async function fetchHistory(page, { announce = false, anchor = null } = {}) {
  if (historyFilterTimer !== null) {
    clearTimeout(historyFilterTimer);
    historyFilterTimer = null;
  }
  if (page === 1) refreshHistoryRange();
  const filters = historyFilters();
  if (!filters.from || !filters.to || filters.from > filters.to) {
    historyFeedback.cancel();
    if (announce) {
      const input = !filters.from ? document.getElementById("hist-export-from")
        : filters.from > filters.to ? document.getElementById("hist-export-from")
          : document.getElementById("hist-export-to");
      announceStatus(document.getElementById("sr-status"), !filters.from || !filters.to
        ? "Choose both a From date and a To date." : "The From date is after the To date.",
      { dwellMs: 6000, force: true, tone: "error" });
      input?.focus();
    }
    return;
  }
  _histPage = page;
  // Silent refreshes can supersede a filter request while its count is still
  // pending. Keep that feedback alive so the replacement response can finish
  // it; actions with their own announcement still cancel stale filter speech.
  if (announce && announce !== "filters") historyFeedback.cancel();
  if (announce === "filters") historyFeedback.start(historyFeedbackKey(filters));
  historyRequest?.abort();
  const request = historyRequest = new AbortController();
  const nonmusic = filters.nonmusic;
  try {
    const data = await requestJson(`/api/history?${historyQuery({ page, ...filters, anchor })}`, {
      signal: request.signal,
    });
    if (request.signal.aborted) return;
    // The server keeps a page past the last to the last page; Previous
    // and Next step from the page it sent.
    if (Number.isInteger(data.page) && data.page > 0) _histPage = data.page;
    const tbody = document.getElementById("history-tbody");
    const table = document.getElementById("history-table");
    const empty = document.getElementById("history-empty");
    const pag   = document.getElementById("history-pagination");
    _histNewestAt = null;
    const active = tbody.contains(document.activeElement) ? document.activeElement : null;
    const focusedCell = active?.matches("td[role=gridcell], td[role=rowheader]")
      ? active : active?.closest?.("td[role=gridcell], td[role=rowheader]") || null;
    const focusedRow = active?.closest?.("tr[data-history-id]") || focusedCell?.closest("tr") || null;
    const focusedIndex = focusedRow ? [...tbody.querySelectorAll("tr[data-played-at]")].indexOf(focusedRow) : -1;
    const focusedColumn = focusedCell
      ? [...focusedCell.parentElement.children].indexOf(focusedCell) : null;
    const focusedId = focusedRow?.dataset.historyId;
    let focusLost = false;
    setHistoryTypeColumn(table, nonmusic);
    if (!data.total) {
      for (const row of tbody.querySelectorAll("tr[data-history-id]")) historyRowMenus.get(row)?.close();
      if (focusedRow && tbody.contains(active)) document.querySelector("#panel-history > h2")?.focus();
      updateHistoryDateHeadings(tbody, undefined, []);
      historyNavigation.refresh();
      table.setAttribute("hidden", "");
      pag.setAttribute("hidden", "");
      empty.textContent = "No plays match these filters.";
      empty.removeAttribute("hidden");
      if (focusedIndex >= 0) {
        focusRemainingHistoryRow(tbody, focusedIndex,
          "That play is no longer on this History page.", focusedColumn);
        focusLost = true;
      }
      if (announce === "refresh" && !focusLost) {
        announceStatus(document.getElementById("sr-status"),
          "History refreshed.  No plays match these filters.",
          { dwellMs: 3000, force: true, mirror: false });
      }
      if (!focusLost) historyFeedback.complete(historyFeedbackKey(filters), data);
      return;
    }
    empty.setAttribute("hidden", "");
    table.removeAttribute("hidden");
    const existingRows = new Map([...tbody.querySelectorAll("tr[data-history-id]")]
      .map((row) => [row.dataset.historyId, row]));
    const nextRows = data.items.map((it) => {
      const id = it.event_id || `${it.played_at}:${it.path || ""}`;
      return historyRowHtml(it, nonmusic, existingRows.get(id));
    });
    const retained = new Set(nextRows);
    const focusDisplaced = Boolean(focusedRow && !retained.has(focusedRow) && tbody.contains(active));
    if (focusDisplaced) document.querySelector("#panel-history > h2")?.focus();
    for (const row of existingRows.values()) if (!retained.has(row)) historyRowMenus.get(row)?.close();
    updateHistoryDateHeadings(tbody, undefined, nextRows);
    historyNavigation.refresh();
    if (focusedId) {
      const replacement = [...tbody.querySelectorAll("tr")]
        .find((row) => row.dataset.historyId === focusedId);
      const cells = replacement?.querySelectorAll("td[role=gridcell], td[role=rowheader]");
      if (replacement) {
        if (focusDisplaced) cells[focusedColumn ?? 1]?.focus();
      }
      else {
        focusRemainingHistoryRow(tbody, focusedIndex,
          "That play is no longer on this History page.", focusedColumn);
        focusLost = true;
      }
    }
    if (data.page === 1) {
      _histNewestAt = data.items[0].played_at;
    }
    const pageText = showHistoryPaging(data);
    pag.removeAttribute("hidden");
    // Prev / Next / Go leave focus where it was, so say where they landed.
    // The page label is already on screen, hence no visible mirror.
    if (!focusLost) historyFeedback.complete(historyFeedbackKey(filters), data);
    if (announce && !focusLost && announce !== "filters") {
      const message = announce === "refresh" ? `History refreshed.  ${pageText}.` : pageText;
      announceStatus(document.getElementById("sr-status"), message,
        { dwellMs: 3000, force: true, mirror: false });
    }
  } catch (err) {
    if (request.signal.aborted) return;
    historyFeedback.cancel();
    _histNewestAt = null;
    const tbody = document.getElementById("history-tbody");
    const table = document.getElementById("history-table");
    const pag = document.getElementById("history-pagination");
    const empty = document.getElementById("history-empty");
    if (!announce && tbody?.contains(document.activeElement)) {
      announceStatus(document.getElementById("sr-status"),
        failureText("refresh history", err),
        { dwellMs: 6000, force: true, tone: "error" });
      return;
    }
    // Focus on a row or a pager button about to be hidden would fall to
    // the page body (WCAG 2.4.3); it goes to Refresh history, which tries
    // the same page again.
    const focusHidden = [tbody, pag].some((element) => element?.contains(document.activeElement));
    for (const row of tbody?.querySelectorAll("tr[data-history-id]") || []) historyRowMenus.get(row)?.close();
    if (tbody) tbody.replaceChildren();
    historyNavigation.refresh();
    if (table) table.setAttribute("hidden", "");
    if (pag) pag.setAttribute("hidden", "");
    if (focusHidden) document.getElementById("hist-refresh")?.focus();
    if (empty) {
      empty.textContent = failureText("load history", err);
      empty.removeAttribute("hidden");
    }
    // A button press that fails must say so; the note above is not live.
    if (announce) {
      announceStatus(document.getElementById("sr-status"),
        failureText("load history", err), { dwellMs: 6000, force: true, tone: "error" });
    }
  }
}

function historyViewShown() {
  return (location.hash || "").replace(/^#/, "") === "history";
}

// A new track while History shows page 1 adds its row on top.  The rows
// already there are left alone, so a screen reader reading the table
// keeps its place, and nothing is said: the table is not a live region.
async function addNewHistoryRows() {
  if (historyFilterTimer !== null) return;
  if (_histNewestAt === null) {
    await fetchHistory(1);
    return;
  }
  const rollingRange = refreshHistoryRange();
  const filters = historyFilters();
  if (!filters.from || !filters.to || filters.from > filters.to) return;
  const fromMs = Date.parse(filters.from);
  const tbody = document.getElementById("history-tbody");
  if (rollingRange && [...tbody.querySelectorAll("tr[data-played-at]")]
    .some((row) => Date.parse(row.dataset.playedAt) < fromMs)) {
    // A rolling preset can age visible plays out even when no new row fills
    // their place. Reload the page so expired rows and its count are removed;
    // fetchHistory restores focus to the same row when it is still present.
    await fetchHistory(1);
    return;
  }
  const newestShown = _histNewestAt;
  historyRequest?.abort();
  const request = historyRequest = new AbortController();
  const nonmusic = filters.nonmusic;
  let data;
  try {
    data = await requestJson(`/api/history?${historyQuery({ page: 1, ...filters })}`,
      { signal: request.signal });
  } catch (_) {
    if (!request.signal.aborted) historyFeedback.cancel();
    return;  // The next track change or Refresh tries again.
  }
  if (request.signal.aborted || _histPage !== 1 || _histNewestAt !== newestShown
    || JSON.stringify(filters) !== JSON.stringify(historyFilters())) return;
  historyFeedback.complete(historyFeedbackKey(filters), data);
  const newestShownTime = Date.parse(newestShown);
  const seenIds = new Set([...tbody.querySelectorAll("tr[data-played-at]")]
    .map((row) => row.dataset.historyId));
  const fresh = data.items.filter((it) => {
    const playedAt = Date.parse(it.played_at);
    if (!Number.isFinite(playedAt) || playedAt < newestShownTime) return false;
    const id = it.event_id || `${it.played_at}:${it.path || ""}`;
    if (seenIds.has(id)) return false;
    seenIds.add(id);
    return true;
  });
  if (!fresh.length) {
    showHistoryPaging(data);
    return;
  }
  const active = tbody.contains(document.activeElement) ? document.activeElement : null;
  const focusedCell = active?.matches("td[role=gridcell], td[role=rowheader]")
    ? active : active?.closest?.("td[role=gridcell], td[role=rowheader]") || null;
  const focusedRow = active?.closest?.("tr[data-history-id]") || focusedCell?.closest("tr") || null;
  const focusedIndex = focusedRow ? [...tbody.querySelectorAll("tr[data-played-at]")].indexOf(focusedRow) : -1;
  const focusedColumn = focusedCell
    ? [...focusedCell.parentElement.children].indexOf(focusedCell) : null;
  const focusedElement = active;
  tbody.prepend(...fresh.map((it) => historyRowHtml(it, nonmusic)));
  for (const row of [...tbody.querySelectorAll("tr[data-played-at]")].slice(50)) {
    historyRowMenus.get(row)?.close();
    row.remove();
  }
  updateHistoryDateHeadings(tbody);
  historyNavigation.refresh();
  if (focusedElement && !focusedElement.isConnected) focusRemainingHistoryRow(tbody, focusedIndex,
    "That play is no longer in the displayed History rows.", focusedColumn);
  _histNewestAt = data.items[0].played_at;
  showHistoryPaging(data);
}

// A live DJ going on or off the air changes History too: the session's
// row appears, then gets its length, so page 1 is asked for again.
function noteTrackForHistory(s) {
  const path = (s && s.current_track && s.current_track.path) || null;
  const liveSince = (s && s.live && s.live.since) || null;
  const key = path === null && liveSince === null ? null : `${path}\u0000${liveSince}`;
  if (key === _histPlayingPath) return;
  const was = _histPlayingPath;
  _histPlayingPath = key;
  if (was === null || key === null || !historyViewShown() || _histPage !== 1) return;
  if (historyFilterTimer !== null) return;
  const liveChanged = !was.endsWith(`\u0000${liveSince}`);
  if (liveChanged) void fetchHistory(1);
  else void addNewHistoryRows();
}

{
  // Show nonmusic items follows the existing browser preference and applies
  // to both the table and export.
  const showLiners = document.getElementById("hist-show-liners");
  if (showLiners) {
    showLiners.checked = _histShowLiners;
    showLiners.addEventListener("change", () => {
      _histShowLiners = showLiners.checked;
      writeShowLiners(defaultStorage(), _histShowLiners);
      applyHistoryFilters();
    });
  }
  const historyQ = document.getElementById("hist-filter-q");
  historyQ?.addEventListener("input", scheduleHistoryTextFilter);
  historyQ?.addEventListener("keydown", (event) => applyHistoryFilterOnEnter(event, applyHistoryFilters));
  const datePreset = document.getElementById("hist-date-preset");
  const customDateRange = document.getElementById("hist-custom-date-range");
  setHistoryRangePreset(datePreset?.value);
  showHistoryCustomDateRange(datePreset?.value, customDateRange);
  datePreset?.addEventListener("change", () => {
    setHistoryRangePreset(datePreset.value);
    showHistoryCustomDateRange(datePreset.value, customDateRange);
    applyHistoryFilters();
  });
  for (const input of [
    document.getElementById("hist-export-from"), document.getElementById("hist-export-to"),
  ]) {
    input?.addEventListener("change", () => {
      if (datePreset) datePreset.value = "custom";
      setHistoryRangePreset("custom");
      showHistoryCustomDateRange("custom", customDateRange);
      applyHistoryFilters();
    });
    input?.addEventListener("keydown", (event) => applyHistoryFilterOnEnter(
      event, () => applyHistoryFilters({ focusInvalid: true }),
    ));
  }
  const stepPage = (button, delta) => {
    if (button.getAttribute("aria-disabled") === "true") return;
    if (historyFilterTimer !== null) {
      applyHistoryFilters();
      return;
    }
    void fetchHistory(_histPage + delta, { announce: true });
  };
  const prev = document.getElementById("hist-prev");
  const next = document.getElementById("hist-next");
  prev.addEventListener("click", () => stepPage(prev, -1));
  next.addEventListener("click", () => stepPage(next, 1));
  document.getElementById("hist-refresh").addEventListener("click", () => {
    if (historyFilterTimer !== null) {
      applyHistoryFilters({ announce: "refresh" });
      return;
    }
    void fetchHistory(_histPage, { announce: "refresh" });
  });
  document.getElementById("hist-go").addEventListener("click", () => {
    if (historyFilterTimer !== null) {
      applyHistoryFilters();
      return;
    }
    const v = parseInt(document.getElementById("hist-goto").value, 10);
    if (v > 0) void fetchHistory(v, { announce: true });
  });
  document.getElementById("hist-goto").addEventListener("keydown", (e) => {
    // Leave IME candidate confirmation to the input method.
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") {
      if (historyFilterTimer !== null) {
        e.preventDefault();
        applyHistoryFilters();
        return;
      }
      const v = parseInt(e.target.value, 10);
      if (v > 0) void fetchHistory(v, { announce: true });
    }
  });
  const sayHistoryExport = makeSay(document.getElementById("sr-status"), { dwellMs: 3000, errorDwellMs: 6000 });
  installHistoryExport({ announce: (...args) => { historyFeedback.cancel(); sayHistoryExport(...args); } });
}

window.addEventListener("hashchange", (event) => {
  if (event.newURL && new URL(event.newURL).hash !== location.hash) return;
  if (!historyViewShown()) {
    historyFeedback.cancel();
    if (historyFilterTimer !== null) clearTimeout(historyFilterTimer);
    historyFilterTimer = null;
  }
  if (historyViewShown() && !isReturningToView("history")) void fetchHistory(1);
});

import { initViewRouter, isReturningToView } from "./modules/tabs.js";

initViewRouter();

libraryFoldersControls = installLibraryFolders({
  request: librariesControls?.request,
  getLibrary: librariesControls?.getSelectedLibrary,
  landmarks: landmarkControls,
  getStation: currentStation,
  onBackgroundError: reportBackgroundRequestError,
  getCurrentTrack: () => _lastState?.current_track || null,
  // Between tracks the clock is past the song, so "Set from current" says
  // the track is not playing rather than set a time past its end.
  getCurrentPosition: () => (_betweenTracks ? null : _lastElapsed),
  onFolders(folders) {
    registeredLibraryFolders = folders;
    updateLibraryFolderOptions();
  },
});
function refreshLibraryViews(refreshSearch = true) {
  libraryFoldersControls?.clearTrackInfo();
  registeredLibraryFolders = [];
  updateLibraryFolderOptions();
  librarySearchControls?.clear();
  void libraryFoldersControls?.refresh();
  if (refreshSearch) void librarySearchControls?.refresh();
}
onStationChange(() => refreshLibraryViews(false));

const createCategory = (options) => categoriesPanelControls?.create(options);
clockwheelPanelControls = installClockwheelPanel({ createCategory });
// A saved or deleted category reaches the clockwheel step form at once.
// A saved or deleted category reaches intro rules' condition choices too.
categoriesPanelControls = installCategoriesPanel({ onChange: () => {
  void clockwheelPanelControls?.refresh();
  introRulesControls?.refresh();
} });
introRulesControls = installIntroRulesPanel({ createCategory });
showsPanelControls = installShowsPanel();
schedulerPanelControls = installSchedulerPanel({ offAir: stationOffAir });
rotationTestControls = installRotationTest();
hourPreviewControls = installHourPreview();
programmeReviewControls = installProgrammeReview();

import { installLiners, bumpLinerTrackCount } from "./modules/liners.js";
import { installTimeChecks } from "./modules/time-checks.js";
import { installSpeechStudio } from "./modules/speech-studio.js";
import { installListenerRequests } from "./modules/listener-requests.js";
import { installBreakSettings } from "./modules/breaks-settings.js";

let timeCheckControls = null;
let linerControls = null;

const _linerEls = {
  lnEnabled:       document.getElementById("ln-enabled"),
  lnEveryN:        document.getElementById("ln-every-n"),
  lnEveryMin:      document.getElementById("ln-every-min"),
  lnRandMin:       document.getElementById("ln-rand-min"),
  lnRandMax:       document.getElementById("ln-rand-max"),
  lnPickMode:      document.getElementById("ln-pick-mode"),
  lnDuckDb:        document.getElementById("ln-duck-db"),
  lnTestBtn:       document.getElementById("ln-test"),
  lnFolderDisplay: document.getElementById("ln-folder-display"),
  lnFileList:      document.getElementById("ln-file-list"),
  lnUpload:        document.getElementById("ln-upload"),
  lnUploadSubmit:  document.getElementById("ln-upload-submit"),
  lnUploadReplace: document.getElementById("ln-upload-replace"),
  lnStatus:        document.getElementById("ln-status"),
  lnBrowseStatus:  document.getElementById("ln-browse-status"),
};

let authenticatedAppStarted = false;
const activeLinerSources = new Set();
const activeCartSources = new Set();

function stopSources(sources) {
  const playing = Array.from(sources);
  sources.clear();
  for (const source of playing) {
    try { source.stop(); } catch (_) {}
  }
  return playing.length > 0;
}

function stopActiveLiners() {
  stopSources(activeLinerSources);
  stopActiveCarts();
}

// A cart stopped early brings the music straight back up.
function stopActiveCarts() {
  if (stopSources(activeCartSources)) duckMusic(1, 0);
}

// Why browser playback cannot play a liner or cart (`what`) on this page,
// or null.  Runs inside the click or key press, so the audio graph can
// start here.
function prepareBrowserClip(what) {
  const Name = what[0].toUpperCase() + what.slice(1);
  if (!authenticatedInteractionEnabled() || !_lastBrowserPlayback) {
    return `${Name} not played: the page is not connected to AutoDJ.`;
  }
  if (_lastState?.is_muted) return `Muted, so the ${what} was not played.`;
  const audioContext = ensureAudioGraph();
  if (!audioContext) return `${Name} not played: this browser cannot play audio here.`;
  if (audioContext.state === "suspended") {
    void audioContext.resume().catch(() => {});
  }
  return null;
}

// The browser's liner path, shared by voice liners and carts: decode the
// clip, duck the music by duckDb (minus Infinity silences it, 0 leaves it)
// and play the clip through the master gain.
async function playBrowserClip(arrayBuf, duckDb, sources, epoch) {
  if (!authenticatedInteractionEnabled() || !_ctx
      || !isAuthenticatedRequestCurrent(epoch)) return false;
  const audioContext = _ctx;
  const audioBuf = await audioContext.decodeAudioData(arrayBuf);
  if (!authenticatedInteractionEnabled() || _ctx !== audioContext
      || !isAuthenticatedRequestCurrent(epoch)) return false;
  const src = audioContext.createBufferSource();
  src.buffer = audioBuf;
  // The clip goes through the master gain like the music it ducks,
  // so it follows the page volume and Mute, but not Pause.
  src.connect(_master);
  const dur = audioBuf.duration;
  const t0 = audioContext.currentTime;
  // Only music that is playing is ducked.  The duck has a gain of its
  // own after both decks, so a crossfade running under the clip (a
  // Test press, or a fade that starts mid-clip) keeps its ramps and
  // both of its decks are ducked.
  if (!localOwner.owned && duckDb < 0 && playbackEnabled && !_lastState?.is_paused) {
    duckMusic(Math.pow(10, duckDb / 20), dur);
  }
  sources.add(src);
  src.addEventListener("ended", () => sources.delete(src), { once: true });
  src.start(t0);
  return true;
}

function startAuthenticatedApp(initialState) {
  if (authenticatedAppStarted) return;
  authenticatedAppStarted = true;
  authExpiryHandled = false;
  authenticatedActivityActive = true;
  void librariesControls?.refresh();
  void librarySettingsControls?.load();
  void librarySearchControls?.refresh();
  libraryFoldersControls?.resume();
  clockwheelPanelControls?.resume();
  categoriesPanelControls?.resume();
  introRulesControls?.resume();
  showsPanelControls?.resume();
  void schedulerPanelControls?.refresh();
  void rotationTestControls?.refresh();
  hourPreviewControls?.resume();
  libraryJobControls = installLibraryJobs(_libEls, {
    request: librariesControls?.request,
    getLibrary: librariesControls?.getSelectedLibrary,
  });
  libraryJobControls?.start();
  // Audio dependencies are owned by the audio engine. Inject closures
  // that read its live bindings and stop liner playback after auth expiry.
  // Whenever the server mixes the audio (stream mode or --server-audio),
  // Test asks the server to play the liner or time check into that mix;
  // only browser playback plays it on this page.
  const testOnServer = () => !localOwner.owned && (_lastStreamMode || _lastState?.browser_playback === false);
  // Scheduled liners and the time check after the hour join music that is
  // playing: none plays while paused, or after a hard stop (the session
  // ended) until the listener has pressed Play again.  Nor during a
  // crossfade: "every N songs" counts the new track the moment the fade
  // starts, and a liner then talked over the transition.  It waits for the
  // fade to finish.
  const canPlayLiner = () => authenticatedActivityActive && !!_ctx && !!_lastBrowserPlayback
    && playbackEnabled && !_lastState?.is_paused && !crossfading;
  // Liners, time checks and carts all play through playBrowserClip.
  const linerAudio = {
    canPlay: canPlayLiner,
    testOnServer,
    // Test in browser playback is a preview: it plays at the page volume
    // whether or not music is playing, and only Mute keeps it silent.
    prepareTest: () => prepareBrowserClip("liner"),
    playLiner: (arrayBuf, duckDb, epoch = captureAuthenticatedRequestEpoch()) =>
      playBrowserClip(arrayBuf, duckDb, activeLinerSources, epoch),
  };
  timeCheckControls = installTimeChecks(linerAudio);
  speechControls = installSpeechStudio();
  listenerRequestControls = installListenerRequests({ isEnabled: authenticatedInteractionEnabled });
  listenerRequestControls.setQueueDisabledReason(stationOffAir ? OFF_AIR_QUEUE_REASON : "");
  breakSettingsControls = installBreakSettings();
  bedSettingsControls = installBedSettings();
  linerControls = installLiners(_linerEls, linerAudio);
  // When the server mixes, it plays the cart itself and the page only
  // shows and announces it.
  cartWallControls = installCartWall(undefined, {
    prepare: () => (testOnServer() ? null : prepareBrowserClip("cart")),
    playAudio: (arrayBuf, mode, duckDb) => playBrowserClip(
      arrayBuf,
      { over: 0, replace: -Infinity }[mode] ?? duckDb,
      activeCartSources,
      captureAuthenticatedRequestEpoch(),
    ),
    stopAudio: stopActiveCarts,
  });
  void cartWallControls?.refresh();
  voiceTrackerControls = installVoiceTracker();
  void voiceTrackerControls?.refresh();
  installSecureConnections({ updates: updateControls });
  adsControls = installAdsPanel();
  void adsControls?.refresh();
  void liveSettings?.refresh();
  if (initialState) {
    applyState(initialState);
    connectWS();
  } else {
    stationWentOffAir();
  }
  // Opening the page straight at #history fires no hashchange, so the
  // table would sit empty until the user left the tab and came back.
  if (historyViewShown()) void fetchHistory(1);
}

// The first state: the station list, then the station named by
// ?station= in the address (the default station without one).  A name
// that is not configured falls back to the default station and says so.
// The first state: the station list, then the station named by
// ?station= in the address, or else the last one chosen in this browser
// (the default station without either).  A name is called unknown only
// when the list loaded and lacks it; without the list the choice is kept
// and the list is asked for again.
async function initialStationState() {
  let loaded = await refreshStationList();
  const fromAddress = stationFromAddress(location.search);
  const asked = fromAddress || lastStation();
  if (asked && asked !== DEFAULT_STATION) {
    if (!loaded) loaded = await refreshStationList();
    const askedEntry = stationEntry(asked);
    if (!loaded || (askedEntry && !askedEntry.archived)) {
      selectStation(asked);
      if (!fromAddress) rememberStationInAddress(asked);
      if (!loaded) retryStationList();
    } else {
      const fallback = availableStations()[0]?.slug || DEFAULT_STATION;
      selectStation(fallback);
      rememberLastStation(fallback);
      if (fromAddress) {
        rememberStationInAddress(fallback);
        announceStatus(document.getElementById("sr-status"),
          `${askedEntry?.archived ? `${stationName(asked)} is archived.` : `No station is called ${asked}.`} Showing ${stationName(fallback)}.`,
          { dwellMs: 8000, force: true, tone: "error" });
      }
    }
  }
  if (stationEntry(currentStation())?.archived) {
    const fallback = availableStations()[0]?.slug;
    if (fallback) {
      selectStation(fallback);
      rememberLastStation(fallback);
      if (fromAddress) rememberStationInAddress(fallback);
    }
  }
  renderStationContext();
  return requestStationState();
}

// Asks for the station list every 10 seconds until it loads.
function retryStationList() {
  setTimeout(async () => {
    if (!await refreshStationList()) retryStationList();
  }, 10000);
}

void bootstrapAuthenticatedApp({
  document,
  auth,
  startAuthenticatedApp,
  onPairingExpired: expireAuthenticatedSession,
  isPlaybackActive: () => authenticatedActivityActive && playbackEnabled
    && _lastState?.is_paused !== true,
  requestState: initialStationState,
  // Startup failures are already plain sentences (api-client.js, auth.js).
  onError: errorValue => {
    setConnStatus("error", errorValue.message);
    showVisibleStatus(errorValue.message, document, { tone: "error" });
  },
});

// The server sends commit_url only for a commit it knows; anything that is
// not a GitHub commit address stays plain text.
const COMMIT_URL = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/commit\/[0-9a-f]{7,40}$/;

// Wrap "build <sha>" in a link to the commit, so the link's name starts with
// the words shown (2.5.3).  It opens in a new tab, as the status page link
// does, so the control page keeps playing; the hidden suffix says so.
function linkBuildStamp(build, url) {
  if (!build || typeof url !== "string" || !COMMIT_URL.test(url)) return;
  const link = document.createElement("a");
  link.id = "ver-commit-link";
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.append(...build.childNodes);
  link.setAttribute("aria-label", `${link.textContent} on GitHub (opens in a new tab)`);
  build.append(link);
}

// Footer build stamp.  Static populate-once -- no live region, no WS
// subscription; the stamp is reference data, not a status update.
// On failure the footer says Unavailable and the shared reporter exposes
// the transport error instead of leaving a misleading placeholder.
requestJson("/api/version", { cache: "no-cache" })
  .then((d) => {
    const setText = (id, value) => {
      const el = document.getElementById(id);
      if (el && value) el.textContent = value;
    };
    setText("ver-version", d.version);
    setText("ver-commit",  d.commit);
    linkBuildStamp(document.getElementById("ver-build"), d.commit_url);
    const t = document.getElementById("ver-built");
    if (t && d.built_at) {
      // <time datetime="…"> -- machine-readable per HTML spec.  Visible
      // text stays the ISO string so users can correlate with git log.
      t.setAttribute("datetime", d.built_at);
      t.textContent = d.built_at;
    }
  })
  .catch((errorValue) => {
    const version = document.getElementById("ver-version");
    if (version) version.textContent = "Unavailable";
    reportBackgroundRequestError(errorValue);
  });
