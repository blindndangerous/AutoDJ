"""Station-owned choices and the same sample timing for preview and air."""

from dataclasses import replace

import numpy as np
import pytest

from autodj.beds import bed_choices, bed_interval, mix_bed, resolve_bed
from autodj.breaks import VOICE_TRACK, new_id
from autodj.live_audio import read_audio
from autodj.playout import plan_handoff
from autodj.stereo import SAMPLE_RATE as SR
from tests.unit._break_station import make_break, make_station


def _with_bed(tmp_path):
    player, entries, points, desk = make_station(tmp_path)
    folder = tmp_path / "beds"
    bed = replace(entries[2], path=str(folder / "short.wav"), length=2.0)
    points[bed.path] = {"start": 0.25, "end": 1.75}
    source = {"path": str(folder), "id": "a" * 32, "recursive": False}
    library = player._library
    library.catalog.sources = lambda kind: [source] if kind == "bed" else []
    library.entries_snapshot = lambda kind="music": (bed,) if kind == "bed" else ()
    library.kind_for_path = lambda path: "bed" if path == bed.path else "music"
    library.recording_for_path = lambda path: bed if path == bed.path else None
    original = player._load_playout_audio
    music = np.zeros((2 * SR, 2), np.float32)
    music[SR // 4 : 7 * SR // 4, 0] = 0.5
    player._load_playout_audio = lambda entry: music if entry is bed else original(entry)
    return player, entries, desk, bed


def test_station_folder_selection_excludes_other_files_and_rejects_raw_paths(tmp_path):
    player, entries, _, bed = _with_bed(tmp_path)
    player._cfg.playback.bed_source = "a" * 32
    choices = bed_choices(player._library, player._cfg.playback.bed_source)
    [choice] = choices["beds"]
    assert choice["folders"] == ["a" * 32]
    assert resolve_bed(player, None) == bed.path
    assert resolve_bed(player, "") is None
    player._cfg.playback.bed_source = "b" * 32
    assert resolve_bed(player, None) is None
    assert resolve_bed(player, choice["id"]) == bed.path
    player._cfg.playback.bed_source = "off"
    assert resolve_bed(player, None) is None
    for path in (entries[0].path, bed.path):
        with pytest.raises(ValueError, match="no longer available"):
            resolve_bed(player, path)


def test_exact_gap_qualifies_before_fades_without_borrowing_adjacent_speech():
    plan = plan_handoff(
        10 * SR,
        {"outro": 0, "segue": 10, "end": 10},
        {"intro": 15},
        liner_frames=30 * SR,
        overlap_start=0,
        outro_lead_limit=None,
    )
    assert plan.liner_start == 0
    assert plan.incoming_frame == 15 * SR
    assert bed_interval(plan, 0, 30 * SR, 5, standalone=False) == (9 * SR, 16 * SR)
    assert bed_interval(plan, 0, 15 * SR - 1, 5, standalone=False) is None
    assert bed_interval(plan, 0, 9 * SR, 0, standalone=False) is None
    assert bed_interval(plan, 0, 5 * SR, 5, standalone=True) == (0, 5 * SR)
    assert bed_interval(plan, 0, 5 * SR, 600, standalone=True) is None


def test_loop_stays_between_saved_cues_and_scales_only_the_music(tmp_path, caplog):
    player, _, _, bed = _with_bed(tmp_path)
    audio = np.zeros((20 * SR, 2), np.float32)
    audio[:, 1] = 0.5
    mix_bed(player, audio, bed.path, 0, len(audio))
    assert np.all(audio[:, 1] == 0.5)
    gain = 0.5 * 10 ** (-12 / 20)
    np.testing.assert_allclose(audio[SR:-SR, 0], gain, rtol=1e-6)
    assert audio[SR // 2, 0] == pytest.approx(gain / 2)
    assert audio[0, 0] == audio[-1, 0] == 0
    before = audio.copy()
    mix_bed(player, audio, "missing.wav", 0, len(audio))
    np.testing.assert_array_equal(audio, before)
    assert "without bed" in caplog.text


@pytest.mark.parametrize("placement", ["auto", "standalone"])
def test_live_and_offline_beds_keep_speech_and_music_timing(tmp_path, placement):
    """ADR-0004-31."""
    player, (a, b, _, _), desk, bed = _with_bed(tmp_path)
    take = replace(make_break(desk, new_id(), seconds=12, placement=placement), source=VOICE_TRACK)
    desk.add(take)
    (booked,) = desk.take(take.slot_id, 0)
    player.live_mixing = False
    dry = player._render_saved_track(a, b, 0, breaks=(booked,))
    voiced = replace(booked, bed_path=bed.path)
    preview = player._render_saved_track(a, b, 0, breaks=(voiced,))
    assert preview.break_events == dry.break_events
    assert preview.next_start_offset == dry.next_start_offset
    assert len(preview.audio) == len(dry.audio)
    np.testing.assert_array_equal(preview.audio[:, 1], dry.audio[:, 1])
    assert np.max(preview.audio[:, 0] - dry.audio[:, 0]) == pytest.approx(0.5 * 10**-0.6)
    player.live_mixing = True
    player._render_live_file = lambda entry, **kw: player._load_playout_audio(entry)
    live = player._render_saved_track(a, b, 0, breaks=(voiced,))
    actual = read_audio(live.audio, 0, len(live.audio))
    np.testing.assert_allclose(actual, preview.audio, atol=1e-6)
    assert live.break_events == preview.break_events


@pytest.mark.parametrize("live", [False, True])
def test_prepared_opening_uses_station_level_and_leaves_short_speech_dry(tmp_path, live):
    from autodj.player import Player
    from tests.unit._break_station import write_voice

    player, (a, *_), _, bed = _with_bed(tmp_path)
    player.live_mixing = live
    opening = replace(a, path=str(write_voice(tmp_path / "opening.wav", 7, silence=0)), length=7)
    opening._prepared_clip = True
    opening._prepared_bed_path = bed.path
    opening._prepared_points = {"start": 0, "end": 7, "segue": 7}
    original = player._load_playout_audio
    player._load_playout_audio = lambda entry: (
        Player._load_playout_audio(player, entry) if entry is opening else original(entry)
    )
    for minimum, level in [(7, 0.5 * 10**-0.6), (8, 0)]:
        player._cfg.playback.bed_min_seconds = minimum
        result = player._render_saved_track(opening, None, 0)
        audio = read_audio(result.audio, 0, len(result.audio))
        assert len(audio) == 7 * SR
        assert audio[3 * SR, 0] == pytest.approx(level)
        assert audio[3 * SR, 1] == pytest.approx(0.5)
