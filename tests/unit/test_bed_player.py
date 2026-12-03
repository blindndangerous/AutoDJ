from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from autodj.player import Player
from tests.unit._fakes import make_cfg_mock, make_sim_index


def _attach_library(player, beds=(), *, ledger=None):
    beds = tuple(beds)
    player._library = SimpleNamespace(
        kind_for_path=lambda path: "bed" if any(entry.path == path for entry in beds) else "music",
        entries_snapshot=lambda kind="music": (
            beds if kind == "bed" else () if kind == "liner" else player._sim.entries
        ),
        ledger=ledger,
    )


def _rendered(entry, next_entry=None, *, frames=100, overlap_frames=0):
    from autodj.mixbus import RenderedTrack

    return RenderedTrack(
        entry,
        np.zeros((frames, 2), dtype=np.float32),
        next_entry,
        0,
        "none",
        overlap_frames=overlap_frames,
    )


def _bed_entry(player, name="bed"):
    return replace(player._sim.entries[0], path=f"C:\\beds\\{name}.flac", title=name)


def test_standalone_bed_does_not_advance_music_repeat_or_rotation_state():
    cfg = make_cfg_mock()
    cfg.playback.music_speed_percent = 10
    player = Player(cfg, make_sim_index(3))
    bed = _bed_entry(player)
    _attach_library(player, [bed])
    player.load_lyrics_in_background = MagicMock()
    player._remember_upcoming = MagicMock()

    assert player._is_bed(bed)
    assert not player._is_liner(bed)
    assert player.music_playback_rate(bed) == 1.1
    player._on_track_start(_rendered(bed))

    assert list(player._state.recently_played) == []
    assert list(player._state.play_history) == []
    assert player._state.track_number == 0
    assert bed not in player.playable_entries()


@pytest.mark.parametrize("play_next", [False, True])
def test_bed_only_player_starts_from_an_explicitly_queued_bed(play_next):
    player = Player(make_cfg_mock(), make_sim_index(3), dry_run=True)
    bed = _bed_entry(player)
    following = _bed_entry(player, "following")
    _attach_library(player, [bed, following])
    player._sim.entries = ()
    player._ensure_dj_cache = MagicMock()
    player._run_headless = MagicMock()
    assert player._random_start_entry() is None
    assert player._queued_bed_seed() is None

    state = player._state
    if play_next:
        state.queued_next = bed
        state.queue.append(following)
    else:
        state.queue.extend((bed, following))
    state.next_track = bed  # The browser has already prefetched the queue head.
    assert player._queued_bed_seed(peek=True) is bed
    player.run(None)

    player._run_headless.assert_called_once_with(bed)
    assert state.current_track is bed
    assert state.next_track is None
    assert state.queued_next is None
    assert list(state.queue) == [following]
    assert not state.play_history


def test_queued_bed_does_not_override_a_music_seed():
    player = Player(make_cfg_mock(), make_sim_index(3), dry_run=True)
    bed = _bed_entry(player)
    _attach_library(player, [bed])
    player._ensure_dj_cache = MagicMock()
    player._run_headless = MagicMock()
    player._state.queued_next = bed

    player.run(None)

    assert player._state.current_track in player._sim.entries
    assert player._state.queued_next is bed


def test_music_overlap_does_not_credit_a_queued_bed_as_music_history():
    player = Player(make_cfg_mock(), make_sim_index(3))
    music = player._sim.entries[0]
    bed = _bed_entry(player, "queued")
    ledger = MagicMock()
    _attach_library(player, [bed], ledger=ledger)
    player.load_lyrics_in_background = MagicMock()
    player._remember_upcoming = MagicMock()

    player._on_track_start(_rendered(music, bed, overlap_frames=20))
    player._on_position(81)

    ledger.remember_play.assert_not_called()
    assert list(player._state.recently_played) == [music.path]
    assert player._state.track_number == 1


def test_bed_audio_cache_and_gain_use_bed_processing(tmp_path, monkeypatch):
    from pathlib import Path

    player = Player(make_cfg_mock(), make_sim_index(2))
    audio_path = tmp_path / "bed.flac"
    audio_path.write_bytes(b"audio")
    bed = replace(_bed_entry(player), path=str(audio_path))
    measurement = {"kind": "bed", "gain_db": -3.0}
    record = {"kind": "bed", "loudness": measurement, "intro_lift_db": 2.0}
    catalog = SimpleNamespace(record_for_path=lambda _path: record)
    _attach_library(player)
    player._library.catalog = catalog
    player._cfg.playback.loudness_processing = "smooth"
    processed = MagicMock(return_value=np.zeros((4, 2)))
    monkeypatch.setattr("autodj.processing.loudness_matches", lambda *_args: True)
    monkeypatch.setattr("autodj.processing.load_processed_audio", processed)

    assert player._load_playout_audio(bed).shape == (4, 2)
    processed.assert_called_once_with(Path(audio_path), measurement, "bed")
    assert player._playout_key(bed)[3] == ("bed", 2.0)
