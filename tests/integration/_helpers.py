"""Shared mock-builders for the integration test suite.

Pulled out so both ``test_server.py`` (legacy route + bridge tests)
and ``test_server_recent.py`` (today's adds: version stamp, advance
banner, key notation, etc.) can build identical Player / SimilarityIndex
mocks without each duplicating the ~100-line setup.

Helpers are plain functions, not pytest fixtures, so they can be
called from inside test bodies that need to *override* attributes.
The ``client`` and ``bridge`` fixtures live in ``conftest.py`` and
delegate to these.
"""

from __future__ import annotations

import io
import tempfile
import threading
import wave
from pathlib import Path
from types import MethodType
from unittest.mock import MagicMock, PropertyMock

from autodj.config import (
    BreaksConfig,
    DjMixConfig,
    DmcaConfig,
    NowPlayingConfig,
    PlaybackConfig,
    PlayerPageConfig,
    RecordingConfig,
    ReplayGainConfig,
    RequestsConfig,
    ServerConfig,
    StationConfig,
    StreamConfig,
    TimeChecksConfig,
)
from autodj.indexer import IndexEntry
from autodj.repeat_settings import RepeatRule, RepeatSettings
from tests._layout import point_index


def observe_settings_contention(settings, monkeypatch) -> threading.Event:
    """Signal when a second thread actually blocks on the settings lock."""
    contended = threading.Event()
    lock = settings._lock

    class ObservedLock:
        def acquire(self, blocking=True, timeout=-1):
            if lock.acquire(blocking=False):
                return True
            contended.set()
            return lock.acquire(blocking, timeout)

        release = lock.release

        def __enter__(self):
            self.acquire()

        def __exit__(self, *exc):
            lock.release()

    monkeypatch.setattr(settings, "_lock", ObservedLock())
    return contended


# Anything deriving a real filesystem path from a mocked config must point here.
# Left as a MagicMock, ``index_dir`` stringifies into a literal "MagicMock/..."
# tree of real directories and SQLite files inside the checkout.
_NO_INDEX_ROOT = tempfile.TemporaryDirectory(prefix="autodj-no-index-")
NO_INDEX_DIR = Path(_NO_INDEX_ROOT.name)


def wav_bytes(seconds: float = 0.1) -> bytes:
    """A short silent mono WAV, for uploads that must be real audio."""
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(44100)
        writer.writeframes(b"\0\0" * round(44100 * seconds))
    return output.getvalue()


def patch_station_settings(client, changes, *, base="/api", headers=None):
    """Submit settings through the revision-checked station endpoint."""
    url = f"{base.rstrip('/')}/settings"
    current = client.get(url, headers=headers)
    return client.patch(
        url,
        json={"revision": current.json()["revision"], "changes": changes},
        headers=headers,
    )


def _make_entry(i: int = 0) -> IndexEntry:
    """Build a deterministic test ``IndexEntry`` keyed by ``i``."""
    return IndexEntry(
        path=f"Z:/Music/song_{i}.flac",
        title=f"Song {i}",
        artist="Artist",
        album="Album",
        genre="Rock",
        bpm=120.0,
        year=2000,
        length=180.0,
        energy=0.05,
        key=0,
        mode=1,
        tempo_confidence=0.8,
    )


def _make_player_mock(entry: IndexEntry | None = None) -> MagicMock:
    """Build a mock Player carrying every attribute PlayerBridge touches."""
    from autodj.player import Player, PlayerState

    player = MagicMock()
    state = PlayerState()
    state.current_track = entry or _make_entry(0)
    state.next_track = _make_entry(1)
    state.is_paused = False
    state.volume = 1.0
    state.is_muted = False
    state.queue = []
    player._state = state
    # The real queue pop, so advancing through the bridge consumes the queue.
    player._pop_user_queue = MethodType(Player._pop_user_queue, player)
    player._playback_pos = [44100 * 30]  # 30 s into the track
    player._current_sr = 44100
    player._skip_event = MagicMock()
    player.bus = None  # browser / legacy mode: no server mix bus
    player._continuous_master = None
    player._library = None
    player._active_processing_mode = None
    player._playing_render = None
    player._last_clock_step = None
    # Fields exposed via get_state / get_settings on the bridge API.
    player._eq_low = 1.0
    player._eq_mid = 1.0
    player._eq_high = 1.0
    player._beatmatch_ratio = 1.0
    player._last_transition_fx = "none"
    player.planned_transition.return_value = "none"
    player._next_pick = None
    player._dry_run = False
    player._server_audio_too = False
    player._anchor_to_seed = False
    player._seed_path = None
    player._previous_track = None
    player._last_pick_mode = "seed"
    player._bpm_range = None
    player._preset = None
    player._discovery_every = None
    player._current_lyrics = []
    player._current_lyrics_plain = ""
    # Concrete config so get_settings does not traverse MagicMock chains
    # and trip JSONResponse on un-serialisable mocks.
    cfg = MagicMock()
    cfg.station = StationConfig(timezone="UTC")
    cfg.server = ServerConfig(
        allowed_hosts=["testserver"],
        allowed_origins=["http://testserver"],
    )
    cfg.stream = StreamConfig()
    cfg.nowplaying = NowPlayingConfig()
    cfg.requests = RequestsConfig()
    cfg.breaks = BreaksConfig()
    cfg.player_page = PlayerPageConfig()
    cfg.time_checks = TimeChecksConfig()
    cfg.dmca = DmcaConfig()
    cfg.recording = RecordingConfig(NO_INDEX_DIR / "recordings")
    cfg.webhooks = ()
    cfg.transitions.effect = "none"
    cfg.transitions.wet_mix = 1.0
    # Resolved profiles validate every field; unset MagicMock numbers are invalid.
    cfg.djmix = DjMixConfig()
    cfg.playback = PlaybackConfig()
    cfg.playback.crossfade_seconds = 3.0
    cfg.playback.pick_mode = "similarity"
    cfg.playback.loudness_processing = None
    cfg.playback.intro_lift_max_db = 4.0
    cfg.playback.stereotool_input_trim_db = 0.0
    cfg.playback.stereotool_preset = "included"
    cfg.playback.fade_in_seconds = 3.0
    cfg.playback.crossfade_eq_duck = False
    cfg.playback.transition_mode = "full_intro_outro"
    cfg.playback.post_queue_seed = "last_queued"
    cfg.playback.key_notation = "camelot"
    cfg.playback.key_prefer_flats = False
    cfg.playback.show_lyrics = True
    cfg.playback.prefetch_next_track = True
    cfg.playback.silence_trigger_crossfade = True
    cfg.playback.beat_sync_fx = True
    cfg.playback.key_sync_fx = True
    cfg.playback.beatmatch_on_skip = False
    cfg.playback.skip_style = "fade"
    cfg.playback.liners_talk_up = False
    cfg.playback.liners_enabled = False
    cfg.playback.liners_every_n_songs = None
    cfg.playback.liners_every_minutes = None
    cfg.playback.liners_random_min_minutes = None
    cfg.playback.liners_random_max_minutes = None
    cfg.playback.liners_pick_mode = "random"
    cfg.playback.liners_duck_db = -12.0
    cfg.playback.repeat_rules = RepeatSettings(
        track=RepeatRule(tracks=500), artist=RepeatRule(tracks=3)
    )
    point_index(cfg.index, NO_INDEX_DIR)
    # create_app derives the paired-device registry from index_dir. Tests that
    # assert on pairing state inject their own DeviceRegistry instead.
    cfg.index.index_dir = NO_INDEX_DIR
    cfg.replaygain = ReplayGainConfig()
    cfg.presets = {}
    player._cfg = cfg
    from autodj.station_settings import StationSettings

    settings = StationSettings(cfg)
    player._settings = settings
    for name in (
        "_preset",
        "_bpm_range",
        "_anchor_to_seed",
        "_eq_low",
        "_eq_mid",
        "_eq_high",
        "_discovery_every",
    ):
        value = getattr(player, name)
        setattr(type(player), name, getattr(Player, name))
        setattr(player, name, value)
    return player


def _make_sim_mock(entries: list[IndexEntry] | None = None) -> MagicMock:
    """Build a mock SimilarityIndex carrying a default 5-track list."""
    sim = MagicMock()
    sim.entries = entries if entries is not None else [_make_entry(i) for i in range(5)]
    sim.entries_snapshot.side_effect = lambda: tuple(sim.entries)
    sim.entry_for_path.side_effect = lambda path: next(
        (entry for entry in sim.entries if entry.path == path),
        None,
    )
    sim.random_entry.side_effect = lambda: next(
        (entry for entry in sim.entries if not entry.is_silent), None
    )
    type(sim).ntotal = PropertyMock(side_effect=lambda: len(sim.entries))
    return sim
