"""Tests for autodj.runtime_state — settings persistence across restarts."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from autodj._bridge import PlayerBridge
from autodj.config import DmcaConfig, NowPlayingConfig
from autodj.player import Player, PlayerState
from autodj.repeat_settings import RepeatRule, RepeatSettings
from autodj.runtime_state import (
    STATE_VERSION,
    load_into_bridge,
    migrate_state_file,
    save_from_player,
    state_file_for,
)
from autodj.station_settings import StationSettings
from tests._layout import layout_index, point_index


class SettingsPlayer(SimpleNamespace):
    """Use the real settings aliases instead of maintaining a second fixture state."""

    _preset = Player._preset
    _bpm_range = Player._bpm_range
    _anchor_to_seed = Player._anchor_to_seed
    _eq_low = Player._eq_low
    _eq_mid = Player._eq_mid
    _eq_high = Player._eq_high
    _discovery_every = Player._discovery_every

    def __init__(self, **values):
        self._cfg = values["_cfg"]
        self._settings = StationSettings(self._cfg)
        super().__init__(**values)


def _make_player() -> SimpleNamespace:
    playback = SimpleNamespace(
        crossfade_seconds=3.0,
        fade_in_seconds=3.0,
        music_speed_percent=0.0,
        crossfade_eq_duck=False,
        transition_mode="full_intro_outro",
        pick_mode="similarity",
        loudness_processing=None,
        intro_lift_max_db=4.0,
        stereotool_input_trim_db=0.0,
        stereotool_agc_drive_db=7.0,
        stereotool_preset="included",
        post_queue_seed="last_queued",
        key_notation="camelot",
        key_prefer_flats=False,
        show_lyrics=True,
        beat_sync_fx=True,
        key_sync_fx=True,
        beatmatch_on_skip=False,
        skip_style="fade",
        prefetch_next_track=True,
        silence_trigger_crossfade=True,
        liners_enabled=False,
        liners_every_n_songs=None,
        liners_every_minutes=None,
        liners_random_min_minutes=None,
        liners_random_max_minutes=None,
        liners_pick_mode="random",
        liners_duck_db=-12.0,
        bed_level_db=-12.0,
        bed_min_seconds=5.0,
        bed_source="all",
        liners_talk_up=False,
        repeat_rules=RepeatSettings(track=RepeatRule(tracks=20)),
        crossfade_bass_cutoff_hz=180.0,
        pick_top_k=1,
        pick_temperature=0.3,
        hour_fit=False,
        hour_fit_window_minutes=10,
    )
    cfg = SimpleNamespace(
        index=layout_index(None),
        transitions=SimpleNamespace(effect="none", wet_mix=1.0),
        djmix=SimpleNamespace(
            harmonic_mode="off",
            beatmatch=False,
            drop_mix=False,
            key_shift=False,
            phrase_align=False,
            outro_intro_align=False,
            filter_sweep=False,
            vocal_guard=True,
            phrase_bars=8,
            beatmatch_max_stretch=0.08,
            beatmatch_glide_bars=8,
            filter_sweep_floor_hz=250.0,
        ),
        playback=playback,
        replaygain=SimpleNamespace(enabled=False, target_db=-14.0, max_clip_safe_gain=1.0),
        stream=SimpleNamespace(
            bitrate=320,
            continuous=False,
            station_name="AutoDJ",
            max_listeners_per_address=0,
            aac_bitrate=0,
            opus_bitrate=0,
            stats_days=90,
        ),
        nowplaying=NowPlayingConfig(),
        dmca=DmcaConfig(),
        presets={},
    )
    return SettingsPlayer(
        _cfg=cfg,
        _anchor_to_seed=False,
        _bpm_range=None,
        _preset=None,
        _discovery_every=None,
        _eq_low=1.0,
        _eq_mid=1.0,
        _eq_high=1.0,
        _state=PlayerState(no_repeat_window=20),
        _sim=SimpleNamespace(entries_snapshot=lambda: (), ntotal=0),
    )


def _write_state(index_dir: Path, payload: object) -> None:
    if isinstance(payload, dict):
        payload = {"schema_version": STATE_VERSION, **payload}
    (index_dir / "web_state.json").write_text(json.dumps(payload), encoding="utf-8")


def _load(player: SimpleNamespace, index_dir: Path) -> None:
    load_into_bridge(PlayerBridge(player, player._sim), index_dir)


def _warnings(caplog: pytest.LogCaptureFixture, field: str) -> int:
    return len(
        [
            r
            for r in caplog.records
            if any(f"{kind} {field} " in r.message for kind in ("invalid", "unknown"))
        ]
    )


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"preset": 12}, "preset"),
        ({"preset": "nosuchpreset_xyz"}, "preset"),
        ({"transition": 12}, "transition"),
        ({"transition": "no_such_effect"}, "transition"),
        ({"djmix": {"harmonic_mode": "same_key"}}, "harmonic_mode"),
        ({"djmix": {"harmonic_mode": True}}, "harmonic_mode"),
        ({"djmix": {"phrase_bars": 0}}, "phrase_bars"),
        ({"djmix": {"beatmatch": "true"}}, "beatmatch"),
        ({"playback": {"transition_mode": 12}}, "transition_mode"),
        ({"playback": {"transition_mode": "garbage-mode"}}, "transition_mode"),
        ({"playback": {"pick_mode": "bad"}}, "pick_mode"),
        ({"playback": {"loudness_processing": "bad"}}, "loudness_processing"),
        ({"playback": {"pick_mode": "bad"}}, "pick_mode"),
        ({"playback": {"loudness_processing": "bad"}}, "loudness_processing"),
        ({"playback": {"key_notation": "alien"}}, "key_notation"),
        ({"playback": {"liners_pick_mode": "invalid"}}, "liners_pick_mode"),
        ({"playback": {"liners_duck_db": 1.0}}, "liners_duck_db"),
        ({"playback": {"bed_level_db": 1.0}}, "bed_level_db"),
        ({"playback": {"bed_min_seconds": -1.0}}, "bed_min_seconds"),
        ({"playback": {"bed_source": "../music"}}, "bed_source"),
        ({"playback": {"liners_duck_db": -45.0}}, "liners_duck_db"),
        ({"playback": {"liners_every_minutes": float("inf")}}, "liners_every_minutes"),
        ({"playback": {"crossfade_seconds": float("inf")}}, "crossfade_seconds"),
        ({"playback": {"crossfade_seconds": None}}, "crossfade_seconds"),
        ({"playback": {"crossfade_eq_duck": "false"}}, "crossfade_eq_duck"),
        # A 0.18 file still holds the removed mood-arc switch.
        ({"playback": {"enable_mood_arc": True}}, "enable_mood_arc"),
        # And the removed Entropy walk.
        ({"playback": {"smart_shuffle": False}}, "smart_shuffle"),
        ({"playback": {"stream_bitrate": 100}}, "stream_bitrate"),
        ({"playback": {"stream_bitrate": "320"}}, "stream_bitrate"),
        ({"playback": {"stream_bitrate": True}}, "stream_bitrate"),
        ({"playback": {"stream_aac_bitrate": 320}}, "stream_aac_bitrate"),
        ({"playback": {"stream_opus_bitrate": "64"}}, "stream_opus_bitrate"),
        ({"playback": {"stream_stats_days": -1}}, "stream_stats_days"),
        ({"playback": {"transition_wet_mix": 2.0}}, "transition_wet_mix"),
        ({"playback": {"replaygain_target_db": "loud"}}, "replaygain_target_db"),
        ({"playback": {"volume": True}}, "volume"),
        ({"playback": {"volume": "0.5"}}, "volume"),
        ({"playback": {"is_muted": "true"}}, "is_muted"),
        ({"playback": {"prefetch_next_track": "false"}}, "prefetch_next_track"),
        ({"playback": {"pick_top_k": 0}}, "pick_top_k"),
        ({"playback": {"hour_fit": "true"}}, "hour_fit"),
        ({"playback": {"hour_fit_window_minutes": 31}}, "hour_fit_window_minutes"),
        ({"playback": {"stream_station_name": ""}}, "stream_station_name"),
        ({"djmix": {"filter_sweep_floor_hz": 1.0}}, "filter_sweep_floor_hz"),
        ({"playback": "invalid"}, "playback"),
        ({"bpm_range": "invalid"}, "bpm_range"),
        ({"bpm_range": None}, "bpm_range"),
        ({"bpm_range": {"lo": 90.0, "hi": float("inf")}}, "bpm_range"),
        ({"discovery_every": "invalid"}, "discovery_every"),
        ({"discovery_enabled": "false"}, "discovery_enabled"),
        ({"quantum_crossfade": True}, "quantum_crossfade"),
    ],
)
def test_one_invalid_field_is_warned_and_the_rest_still_apply(
    tmp_path: Path, caplog, payload, field
) -> None:
    player = _make_player()
    before = PlayerBridge(player, player._sim).get_settings()
    playback = payload.get("playback", {})
    rest = {"crossfade_seconds": 7.0} if isinstance(playback, dict) else {}
    _write_state(
        tmp_path,
        {
            "discovery_every": 11,
            **payload,
            "playback": {**rest, **playback} if isinstance(playback, dict) else playback,
        },
    )

    with caplog.at_level("WARNING"):
        _load(player, tmp_path)

    after = PlayerBridge(player, player._sim).get_settings()
    assert _warnings(caplog, field) == 1
    if field != "discovery_every":
        assert after["discovery_every"] == 11
    if rest and field != "crossfade_seconds":
        assert after["playback"]["crossfade_seconds"] == 7.0
    for key in ("preset", "transition", "djmix", "bpm_range"):
        assert after[key] == before[key]
    unchanged = {k for k in before["playback"] if k != "crossfade_seconds"}
    assert {k: after["playback"][k] for k in unchanged} == {
        k: before["playback"][k] for k in unchanged
    }


def test_retired_quiet_boost_in_saved_state_warns_and_is_ignored(tmp_path: Path, caplog) -> None:
    player = _make_player()
    _write_state(tmp_path, {"playback": {"quiet_boost_db": 11, "stereotool_agc_drive_db": 6}})

    _load(player, tmp_path)

    assert player._cfg.playback.stereotool_agc_drive_db == 6
    assert "quiet_boost_db" in caplog.text


@pytest.mark.parametrize("version", [None, 0, 3, "2", True])
def test_state_with_another_schema_version_is_ignored(tmp_path: Path, caplog, version) -> None:
    """Unsupported versions do not apply saved settings."""
    state: dict = {"transition": "echo_out", "djmix": {"harmonic_mode": "compatible"}}
    if version is not None:
        state["schema_version"] = version
    (tmp_path / "web_state.json").write_text(json.dumps(state), encoding="utf-8")
    player = _make_player()

    _load(player, tmp_path)

    assert player._cfg.transitions.effect == "none"
    assert player._cfg.djmix.harmonic_mode == "off"
    assert "ignoring web_state.json: schema_version" in caplog.text


def test_v1_migration_preserves_supported_settings_and_honors_disabled_harmonic_toggle(
    tmp_path: Path,
) -> None:
    state = {
        "schema_version": 1,
        "transition": "echo_out",
        "djmix": {"harmonic_mode": "compatible", "harmonic_mixing": False, "beatmatch": True},
        "playback": {"crossfade_seconds": 7.0},
    }
    (tmp_path / "web_state.json").write_text(json.dumps(state), encoding="utf-8")
    player = _make_player()

    from autodj.runtime_state import migrate_state_file

    migrate_state_file(tmp_path / "web_state.json", apply=True)
    _load(player, tmp_path)

    assert player._cfg.transitions.effect == "echo_out"
    assert player._cfg.djmix.harmonic_mode == "off"
    assert player._cfg.djmix.beatmatch is True
    assert player._cfg.playback.crossfade_seconds == 7.0


@pytest.mark.parametrize(
    ("toggle", "mode", "expected", "warned"),
    [
        (True, "compatible", "compatible", False),
        (True, None, "off", False),
        ("false", "compatible", "off", True),
        (1, "compatible", "off", True),
    ],
)
def test_v1_migration_safely_handles_legacy_harmonic_toggle(
    tmp_path: Path, caplog, toggle, mode, expected, warned
) -> None:
    djmix = {"harmonic_mixing": toggle}
    if mode is not None:
        djmix["harmonic_mode"] = mode
    state = {"schema_version": 1, "djmix": djmix, "playback": {"crossfade_seconds": 8.0}}
    (tmp_path / "web_state.json").write_text(json.dumps(state), encoding="utf-8")
    player = _make_player()

    from autodj.runtime_state import migrate_state_file

    migrate_state_file(tmp_path / "web_state.json", apply=True)
    _load(player, tmp_path)

    assert player._cfg.djmix.harmonic_mode == expected
    assert player._cfg.playback.crossfade_seconds == 8.0
    if warned:
        assert "invalid djmix.harmonic_mixing" in caplog.text


def test_state_migration_rejects_non_integer_current_version(tmp_path: Path) -> None:
    original = b'{"schema_version":2.0}'
    path = tmp_path / "web_state.json"
    path.write_bytes(original)

    with pytest.raises(ValueError, match=r"unsupported schema_version 2\.0"):
        migrate_state_file(path, apply=False)

    assert path.read_bytes() == original
    assert not path.with_name("web_state.json.v1.bak").exists()


def test_runtime_refuses_v1_and_save_leaves_it_untouched(tmp_path: Path, caplog) -> None:
    original = b'{"schema_version":1,"djmix":{"harmonic_mixing":false}}'
    path = tmp_path / "web_state.json"
    path.write_bytes(original)
    with pytest.raises(ValueError, match="migrate-index"):
        _load(_make_player(), tmp_path)
    save_from_player({"preset": "new"}, tmp_path)
    assert path.read_bytes() == original
    assert "migrate-index" in caplog.text
    assert not (tmp_path / "web_state.json.v1.bak").exists()


def test_non_object_state_root_is_warned_and_ignored(tmp_path: Path, caplog) -> None:
    _write_state(tmp_path, ["not", "an", "object"])

    _load(_make_player(), tmp_path)

    assert "root is not an object" in caplog.text


def test_null_discovery_clears_existing_cadence(tmp_path: Path) -> None:
    player = _make_player()
    player._discovery_every = 4
    _write_state(tmp_path, {"discovery_every": None})

    _load(player, tmp_path)

    assert player._discovery_every is None


def test_null_clears_every_nullable_liner_cadence(tmp_path) -> None:
    """The saved settings store a switched-off liner trigger as null."""
    player = _make_player()
    player._cfg.playback.liners_every_n_songs = 2
    player._cfg.playback.liners_every_minutes = 5.0
    player._cfg.playback.liners_random_min_minutes = 7.0
    player._cfg.playback.liners_random_max_minutes = 12.0
    _write_state(
        tmp_path,
        {
            "playback": {
                "liners_every_n_songs": None,
                "liners_every_minutes": None,
                "liners_random_min_minutes": None,
                "liners_random_max_minutes": None,
            },
        },
    )

    _load(player, tmp_path)

    assert player._cfg.playback.liners_every_n_songs is None
    assert player._cfg.playback.liners_every_minutes is None
    assert player._cfg.playback.liners_random_min_minutes is None
    assert player._cfg.playback.liners_random_max_minutes is None


class TestStateFile:
    def test_returns_path_when_index_dir_set(self, tmp_path) -> None:
        path = state_file_for(tmp_path)
        assert path == tmp_path / "web_state.json"

    def test_returns_none_for_none_input(self) -> None:
        assert state_file_for(None) is None


class TestLoadInto:
    def test_no_file_is_no_op(self, tmp_path) -> None:
        p = _make_player()
        _load(p, tmp_path)  # no state file present
        assert p._cfg.transitions.effect == "none"

    def test_unreadable_file_is_no_op(self, tmp_path) -> None:
        (tmp_path / "web_state.json").write_text("not json {{{", encoding="utf-8")
        p = _make_player()
        _load(p, tmp_path)
        assert p._cfg.transitions.effect == "none"

    def test_invalid_utf8_is_warned_and_ignored(self, tmp_path, caplog) -> None:
        (tmp_path / "web_state.json").write_bytes(b"\xff\xfe\xfa")
        p = _make_player()

        with caplog.at_level("WARNING"):
            _load(p, tmp_path)

        assert p._cfg.transitions.effect == "none"
        assert len([record for record in caplog.records if "unreadable" in record.message]) == 1

    def test_loads_bpm_range(self, tmp_path) -> None:
        _write_state(tmp_path, {"bpm_range": {"lo": 90, "hi": 140}})
        p = _make_player()
        _load(p, tmp_path)
        assert p._bpm_range == (90.0, 140.0)

    def test_clears_bpm_range_on_null_bounds(self, tmp_path) -> None:
        _write_state(tmp_path, {"bpm_range": {"lo": None, "hi": None}})
        p = _make_player()
        p._bpm_range = (90.0, 140.0)
        _load(p, tmp_path)
        assert p._bpm_range is None

    def test_clears_discovery_on_zero(self, tmp_path) -> None:
        _write_state(tmp_path, {"discovery_every": 0})
        p = _make_player()
        p._discovery_every = 20
        p._state.discovery_enabled = True
        _load(p, tmp_path)
        assert p._discovery_every is None
        assert p._state.discovery_enabled is False

    def test_saved_discovery_rate_turns_discovery_on(self, tmp_path) -> None:
        _write_state(tmp_path, {"discovery_every": 7})
        p = _make_player()
        _load(p, tmp_path)
        assert p._discovery_every == 7
        assert p._state.discovery_enabled is True

    def test_restore_does_not_refresh_render_ahead(self, tmp_path) -> None:
        _write_state(tmp_path, {"playback": {"crossfade_seconds": 5.0}, "discovery_every": 7})
        p = _make_player()
        p.refresh_playout = MagicMock()
        _load(p, tmp_path)
        p.refresh_playout.assert_not_called()

    @pytest.mark.parametrize("enabled", [False, True])
    def test_discovery_button_state_survives_a_restart(self, tmp_path, enabled) -> None:
        p1 = _make_player()
        bridge = PlayerBridge(p1, p1._sim)
        bridge.set_discovery_every(7)
        if not enabled:
            bridge.toggle_discovery()
        save_from_player(bridge.get_settings(), tmp_path)
        p2 = _make_player()
        _load(p2, tmp_path)
        assert p2._discovery_every == 7
        assert p2._state.discovery_enabled is enabled

    def test_load_restores_a_saved_preset(self, tmp_path) -> None:
        from autodj.presets import BUILTIN_PRESETS

        _write_state(tmp_path, {"preset": "wakeup"})
        p = _make_player()
        _load(p, tmp_path)
        assert p._preset is BUILTIN_PRESETS["wakeup"]

    def test_stream_bitrate_is_restored_into_the_stream_config(self, tmp_path) -> None:
        player = _make_player()
        _write_state(tmp_path, {"playback": {"stream_bitrate": 128}})
        _load(player, tmp_path)
        assert player._cfg.stream.bitrate == 128

    def test_stream_formats_and_statistics_days_are_restored(self, tmp_path) -> None:
        player = _make_player()
        _write_state(
            tmp_path,
            {
                "playback": {
                    "stream_aac_bitrate": 96,
                    "stream_opus_bitrate": 64,
                    "stream_stats_days": 30,
                }
            },
        )
        _load(player, tmp_path)
        stream = player._cfg.stream
        assert (stream.aac_bitrate, stream.opus_bitrate, stream.stats_days) == (96, 64, 30)

    def test_stream_continuous_restores_and_rejects_non_boolean(self, tmp_path) -> None:
        player = _make_player()
        _write_state(tmp_path, {"playback": {"stream_continuous": True}})
        _load(player, tmp_path)
        assert player._cfg.stream.continuous is True
        _write_state(tmp_path, {"playback": {"stream_continuous": "true"}})
        player._cfg.stream.continuous = False
        _load(player, tmp_path)
        assert player._cfg.stream.continuous is False

    def test_stream_station_name_restores_and_rejects_blank(self, tmp_path) -> None:
        player = _make_player()
        _write_state(tmp_path, {"playback": {"stream_station_name": "  Kitchen Radio "}})
        _load(player, tmp_path)
        assert player._cfg.stream.station_name == "Kitchen Radio"
        _write_state(tmp_path, {"playback": {"stream_station_name": "   "}})
        _load(player, tmp_path)
        assert player._cfg.stream.station_name == "Kitchen Radio"

    def test_nowplaying_visibility_restores_and_rejects_non_boolean(self, tmp_path) -> None:
        player = _make_player()
        _write_state(tmp_path, {"playback": {"nowplaying_show_next": False}})
        _load(player, tmp_path)
        assert player._cfg.nowplaying.show_next is False
        _write_state(tmp_path, {"playback": {"nowplaying_show_next": "false"}})
        player._cfg.nowplaying.show_next = True
        _load(player, tmp_path)
        assert player._cfg.nowplaying.show_next is True

    def test_new_mix_numbers_out_of_range_are_skipped(self, tmp_path, caplog) -> None:
        player = _make_player()
        _write_state(
            tmp_path,
            {
                "djmix": {"beatmatch_max_stretch": 2.0, "beatmatch_glide_bars": 16},
                "playback": {"pick_top_k": 0, "pick_temperature": 2.5},
            },
        )
        _load(player, tmp_path)
        assert player._cfg.djmix.beatmatch_max_stretch == 0.08
        assert player._cfg.djmix.beatmatch_glide_bars == 16
        assert player._cfg.playback.pick_top_k == 1
        assert player._cfg.playback.pick_temperature == 2.5
        assert _warnings(caplog, "beatmatch_max_stretch") == 1
        assert _warnings(caplog, "pick_top_k") == 1

    def test_legacy_playback_flags_restore_and_new_fields_win(self, tmp_path) -> None:
        player = _make_player()
        _write_state(
            tmp_path,
            {
                "playback": {
                    "pure_shuffle": True,
                    "replaygain_enabled": True,
                    "pick_mode": "least_recent",
                    "loudness_processing": "smooth",
                }
            },
        )

        _load(player, tmp_path)

        settings = PlayerBridge(player, player._sim).get_settings()["playback"]
        assert STATE_VERSION == 2
        assert player._cfg.playback.pick_mode != "random"
        assert settings["pick_mode"] == "least_recent"
        assert settings["loudness_processing"] == "smooth"
        assert player._cfg.replaygain.enabled is False

    def test_legacy_only_playback_flags_still_restore(self, tmp_path) -> None:
        player = _make_player()
        _write_state(tmp_path, {"playback": {"pure_shuffle": True, "replaygain_enabled": True}})

        _load(player, tmp_path)

        settings = PlayerBridge(player, player._sim).get_settings()["playback"]
        assert player._cfg.playback.pick_mode == "random"
        assert player._cfg.replaygain.enabled is True
        assert settings["pick_mode"] == "random"
        assert settings["loudness_processing"] == "replaygain"


class TestSaveFrom:
    def test_writes_file(self, tmp_path) -> None:
        settings = {
            "preset": "wakeup",
            "available_presets": ["wakeup", "chill"],  # should be stripped
            "transition": "rotate",
            "djmix": {"beatmatch": True},
        }
        save_from_player(settings, tmp_path)
        path = tmp_path / "web_state.json"
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["preset"] == "wakeup"
        assert data["transition"] == "rotate"
        assert data["djmix"]["beatmatch"] is True
        assert "available_presets" not in data  # stripped

    def test_file_fsync_failure_preserves_old_state_and_cleans_temp(
        self,
        tmp_path,
        monkeypatch,
        caplog,
    ) -> None:
        path = tmp_path / "web_state.json"
        path.write_text('{"preset": "old"}', encoding="utf-8")

        def fail_fsync(_fd: int) -> None:
            raise OSError("storage flush failed")

        monkeypatch.setattr(os, "fsync", fail_fsync)

        with caplog.at_level("WARNING"):
            save_from_player({"preset": "new"}, tmp_path)

        assert json.loads(path.read_text(encoding="utf-8"))["preset"] == "old"
        assert not list(tmp_path.glob("*.tmp"))
        assert len([record for record in caplog.records if "Failed to save" in record.message]) == 1

    def test_no_index_dir_is_no_op(self) -> None:
        save_from_player({"preset": "chill"}, None)


class TestRoundTrip:
    def test_save_bridge_snapshot_then_load_preserves_every_persisted_field(
        self,
        tmp_path,
    ) -> None:
        p1 = _make_player()
        p1._eq_low, p1._eq_mid, p1._eq_high = 1.4, 0.75, 1.2
        p1._cfg.djmix.harmonic_mode = "strict"
        p1._cfg.playback.music_speed_percent = 1.23
        p1._cfg.djmix.beatmatch = True
        p1._cfg.djmix.phrase_align = True
        p1._cfg.djmix.outro_intro_align = True
        p1._cfg.djmix.filter_sweep = True
        p1._cfg.djmix.phrase_bars = 16
        p1._cfg.transitions.effect = "echo_out"
        p1._cfg.transitions.wet_mix = 0.6
        p1._cfg.replaygain.target_db = -18.0
        p1._cfg.playback.stereotool_agc_drive_db = 6.5
        p1._cfg.playback.repeat_rules.track.tracks = 50
        p1._cfg.playback.repeat_rules.artist.tracks = 5
        p1._cfg.playback.crossfade_seconds = 6.0
        p1._cfg.playback.fade_in_seconds = 1.5
        p1._cfg.playback.crossfade_eq_duck = True
        p1._cfg.playback.pick_mode = "random"
        p1._anchor_to_seed = True
        p1._cfg.replaygain.enabled = True
        p1._cfg.playback.transition_mode = "fixed"
        p1._cfg.playback.post_queue_seed = "pre_queue"
        p1._cfg.playback.key_notation = "musical"
        p1._cfg.playback.key_prefer_flats = True
        p1._cfg.playback.show_lyrics = False
        p1._cfg.playback.beat_sync_fx = False
        p1._cfg.playback.key_sync_fx = False
        p1._cfg.playback.beatmatch_on_skip = True
        p1._cfg.playback.skip_style = "backspin"
        p1._cfg.playback.liners_talk_up = True
        p1._cfg.djmix.vocal_guard = False
        p1._cfg.playback.prefetch_next_track = False
        p1._cfg.playback.silence_trigger_crossfade = False
        p1._cfg.playback.liners_enabled = True
        p1._cfg.playback.liners_folder = "Z:/Station/Private/Liners"
        p1._cfg.playback.liners_every_n_songs = 3
        p1._cfg.playback.liners_every_minutes = None
        p1._cfg.playback.liners_random_min_minutes = 8.0
        p1._cfg.playback.liners_random_max_minutes = 14.0
        p1._cfg.playback.liners_pick_mode = "sequential"
        p1._cfg.playback.liners_duck_db = -9.0
        p1._cfg.playback.bed_level_db = -15.0
        p1._cfg.playback.bed_min_seconds = 0.0
        p1._cfg.playback.bed_source = "a" * 32
        p1._cfg.stream.bitrate = 192
        p1._cfg.stream.station_name = "Kitchen Radio"
        p1._cfg.stream.genre = "Jazz"
        p1._cfg.stream.description = "Late night radio"
        p1._cfg.stream.url = "https://radio.example/"
        p1._cfg.djmix.beatmatch_max_stretch = 0.12
        p1._cfg.djmix.beatmatch_glide_bars = 4
        p1._cfg.djmix.filter_sweep_floor_hz = 400.0
        p1._cfg.playback.crossfade_bass_cutoff_hz = 120.0
        p1._cfg.playback.pick_top_k = 5
        p1._cfg.playback.pick_temperature = 0.8
        p1._cfg.playback.hour_fit = True
        p1._cfg.playback.hour_fit_window_minutes = 15
        p1._cfg.replaygain.max_clip_safe_gain = 0.9
        p1._bpm_range = (100.0, 132.0)
        p1._discovery_every = 9
        p1._state.volume = 0.0014
        p1._state.is_muted = True

        bridge1 = PlayerBridge(p1, p1._sim)
        saved = bridge1.get_settings()
        assert set(saved) == {
            "preset",
            "available_presets",
            "transition",
            "djmix",
            "playback",
            "bpm_range",
            "discovery_every",
            "discovery_enabled",
            "eq",
        }
        assert saved["eq"] == {"low": 1.4, "mid": 0.75, "high": 1.2}
        assert set(saved["djmix"]) == {
            "harmonic_mode",
            "beatmatch",
            "drop_mix",
            "key_shift",
            "phrase_align",
            "outro_intro_align",
            "filter_sweep",
            "vocal_guard",
            "phrase_bars",
            "beatmatch_max_stretch",
            "beatmatch_glide_bars",
            "filter_sweep_floor_hz",
        }
        assert set(saved["playback"]) == {
            "crossfade_seconds",
            "fade_in_seconds",
            "music_speed_percent",
            "crossfade_eq_duck",
            "pure_shuffle",
            "anchor_to_seed",
            "replaygain_enabled",
            "pick_mode",
            "loudness_processing",
            "transition_mode",
            "post_queue_seed",
            "key_notation",
            "key_prefer_flats",
            "show_lyrics",
            "beat_sync_fx",
            "key_sync_fx",
            "beatmatch_on_skip",
            "skip_style",
            "prefetch_next_track",
            "silence_trigger_crossfade",
            "liners_enabled",
            "liners_every_n_songs",
            "liners_every_minutes",
            "liners_random_min_minutes",
            "liners_random_max_minutes",
            "liners_pick_mode",
            "liners_duck_db",
            "bed_level_db",
            "bed_min_seconds",
            "bed_source",
            "liners_talk_up",
            "matched_intro_only_without_liner",
            "stream_bitrate",
            "stream_continuous",
            "stream_station_name",
            "stream_genre",
            "stream_description",
            "stream_url",
            "nowplaying_show_next",
            "dmca_enabled",
            "stream_max_listeners_per_address",
            "stream_aac_bitrate",
            "stream_opus_bitrate",
            "stream_stats_days",
            "crossfade_bass_cutoff_hz",
            "pick_top_k",
            "hour_fit",
            "hour_fit_window_minutes",
            "pick_temperature",
            "replaygain_max_clip_safe_gain",
            "repeat_rules",
            "transition_wet_mix",
            "replaygain_target_db",
            "intro_lift_max_db",
            "stereotool_input_trim_db",
            "stereotool_agc_drive_db",
            "stereotool_preset",
            "volume",
            "is_muted",
            # Bridge-visible derived session values are never persisted.
            "library_size",
            "related_artists_default_file",
            "related_artists_problem",
            "related_tracks_default_file",
            "related_tracks_problem",
        }
        # Config-only absolute path is neither browser-visible nor persisted.
        assert "liners_folder" not in saved["playback"]
        saved["playback"]["liners_folder"] = p1._cfg.playback.liners_folder
        save_from_player(saved, tmp_path)
        stored = json.loads((tmp_path / "web_state.json").read_text(encoding="utf-8"))
        assert stored["schema_version"] == STATE_VERSION
        assert "available_presets" not in stored
        assert "library_size" not in stored["playback"]
        assert "related_artists_problem" not in stored["playback"]
        assert "related_tracks_problem" not in stored["playback"]
        assert "liners_folder" not in stored["playback"]
        # The gapless switches are web settings now, saved like the rest.
        assert stored["playback"]["prefetch_next_track"] is False
        assert stored["playback"]["silence_trigger_crossfade"] is False
        assert stored["playback"]["stream_station_name"] == "Kitchen Radio"
        assert stored["playback"]["stream_genre"] == "Jazz"
        assert stored["playback"]["stream_description"] == "Late night radio"
        assert stored["playback"]["stream_url"] == "https://radio.example/"

        p2 = _make_player()
        _load(p2, tmp_path)
        restored = PlayerBridge(p2, p2._sim).get_settings()
        expected_playback = {
            key: value
            for key, value in saved["playback"].items()
            if key
            not in {
                "library_size",
                "related_artists_default_file",
                "related_tracks_default_file",
                "liners_folder",
            }
        }
        assert restored["transition"] == saved["transition"]
        assert restored["djmix"] == saved["djmix"]
        assert {key: restored["playback"][key] for key in expected_playback} == expected_playback
        assert restored["bpm_range"] == saved["bpm_range"]
        assert restored["discovery_every"] == saved["discovery_every"]
        # The running player's history windows follow the restored values.
        assert p2._state.recently_played.maxlen == 50
        assert p2._state.rules.artist_window == 5

    def test_eq_defaults_to_unity_for_old_state_and_round_trips(self, tmp_path) -> None:
        _write_state(tmp_path, {})
        old_player = _make_player()
        _load(old_player, tmp_path)
        assert PlayerBridge(old_player, old_player._sim).get_eq() == {
            "low": 1.0,
            "mid": 1.0,
            "high": 1.0,
        }

        player = _make_player()
        bridge = PlayerBridge(player, player._sim)
        bridge.set_eq(low=1.3, mid=0.8, high=1.7)
        save_from_player(bridge.get_settings(), tmp_path)
        restored = _make_player()
        _load(restored, tmp_path)
        assert PlayerBridge(restored, restored._sim).get_eq() == {
            "low": 1.3,
            "mid": 0.8,
            "high": 1.7,
        }

    def test_eq_restore_skips_nonfinite_and_out_of_range_bands(self, tmp_path, caplog) -> None:
        _write_state(tmp_path, {"eq": {"low": 2.1, "mid": float("nan"), "high": 0.5}})
        player = _make_player()
        _load(player, tmp_path)
        assert PlayerBridge(player, player._sim).get_eq() == {
            "low": 1.0,
            "mid": 1.0,
            "high": 0.5,
        }
        assert "invalid eq.low" in caplog.text
        assert "invalid eq.mid" in caplog.text


@pytest.mark.parametrize(
    "key",
    [
        "no_repeat_window",
        "no_repeat_minutes",
        "artist_repeat_window",
        "artist_repeat_minutes",
        "title_repeat_window",
        "title_repeat_minutes",
        "related_artists_file",
        "related_artists_starter",
    ],
)
def test_removed_repeat_state_key_warns_and_preserves_settings(tmp_path, key, caplog):
    _write_state(tmp_path, {"playback": {key: "private-value", "volume": 0.6}})
    player = _make_player()
    _load(player, tmp_path)
    assert key in caplog.text
    assert "private-value" not in caplog.text
    assert player._state.volume == 0.6


def test_repeat_state_ignores_unknown_keys_without_losing_rules(tmp_path, caplog):
    _write_state(
        tmp_path,
        {
            "playback": {
                "repeat_rules": {
                    "related_artists_file": "private-path",
                    "future_option": True,
                    "artist": {"tracks": 0, "minutes": 40, "future_limit": 1},
                    "title": {"tracks": 0, "minutes": 460},
                }
            }
        },
    )
    player = _make_player()
    _load(player, tmp_path)
    rules = player._cfg.playback.repeat_rules
    assert rules.artist.minutes == 40 and rules.artist.tracks == 0
    assert rules.title.minutes == 460 and rules.title.tracks == 0
    assert "related_artists_file" in caplog.text
    assert "future_limit" in caplog.text
    assert "private-path" not in caplog.text


def test_saved_daypart_and_quarter_hour_rules_are_restored(tmp_path, caplog):
    _write_state(
        tmp_path,
        {
            "playback": {
                "repeat_rules": {
                    "daypart": {"days": 2, "start_hours": [0, 12], "future_limit": 1},
                    "hourpart": {"plays": 3},
                }
            }
        },
    )
    player = _make_player()
    _load(player, tmp_path)
    rules = player._cfg.playback.repeat_rules
    assert (rules.daypart.days, rules.daypart.start_hours, rules.hourpart.plays) == (2, [0, 12], 3)
    assert (player._state.rules.daypart_days, player._state.rules.hourpart_plays) == (2, 3)
    assert "future_limit" in caplog.text


def test_removed_repeat_keys_are_shared_and_grouped():
    from autodj.repeat_settings import removed_saved_repeat_keys

    assert removed_saved_repeat_keys(
        {"playback": {"no_repeat_minutes": 40, "repeat_rules": {"related_artists_file": ""}}}
    ) == {
        "playback": ("no_repeat_minutes",),
        "playback.repeat_rules": ("related_artists_file",),
    }


def test_missing_related_file_does_not_discard_restored_repeat_rules(tmp_path, caplog):
    rules = RepeatSettings(
        artist=RepeatRule(tracks=12, minutes=80),
        use_related_artists=True,
    )
    _write_state(tmp_path, {"playback": {"repeat_rules": rules.model_dump()}})
    player = _make_player()
    point_index(player._cfg.index, tmp_path)
    (tmp_path / "related-artists.toml").write_text("[related\n", encoding="utf-8")
    _load(player, tmp_path)
    assert player._cfg.playback.repeat_rules == rules
    assert player._state.rules.artist_window == 12
    assert "Related artists file was not used" in caplog.text


def _with_switches(player: SimpleNamespace) -> SimpleNamespace:
    """Give *player* real ``[requests]`` and ``[breaks]`` sections, both off in config."""
    from autodj.config import BreaksConfig, RequestsConfig

    player._cfg.requests = RequestsConfig()
    player._cfg.breaks = BreaksConfig()
    return player


def test_saved_request_and_break_settings_win_over_config(tmp_path) -> None:
    _write_state(
        tmp_path,
        {
            "playback": {
                "requests_enabled": True,
                "requests_approval": "auto",
                "breaks_enabled": True,
                "breaks_dj_placement": "standalone",
                "breaks_min_intro_seconds": 4,
                "breaks_duck_db": -9.5,
            }
        },
    )
    player = _with_switches(_make_player())
    _load(player, tmp_path)
    requests, breaks = player._cfg.requests, player._cfg.breaks
    assert (requests.enabled, requests.approval) == (True, "auto")
    assert (breaks.enabled, breaks.dj_placement) == (True, "standalone")
    assert (breaks.min_intro_seconds, breaks.duck_db) == (4.0, -9.5)


def test_a_saved_null_break_duck_follows_the_liners(tmp_path) -> None:
    from autodj.config import BreaksConfig

    _write_state(tmp_path, {"playback": {"breaks_duck_db": None}})
    player = _with_switches(_make_player())
    player._cfg.breaks = BreaksConfig(duck_db=-6.0)
    _load(player, tmp_path)
    assert player._cfg.breaks.duck_db is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("requests_enabled", "true"),
        ("requests_enabled", 1),
        ("requests_approval", "sometimes"),
        ("breaks_enabled", "yes"),
        ("breaks_dj_placement", "middle"),
        ("breaks_min_intro_seconds", 61),
        ("breaks_min_intro_seconds", True),
        ("breaks_duck_db", 3),
    ],
)
def test_bad_saved_switches_are_warned_and_config_kept(tmp_path, caplog, key, value) -> None:
    _write_state(tmp_path, {"playback": {key: value, "requests_max_bridges": 2}})
    player = _with_switches(_make_player())
    _load(player, tmp_path)
    assert _warnings(caplog, key) == 1
    assert (player._cfg.requests.enabled, player._cfg.requests.approval) == (False, "manual")
    breaks = player._cfg.breaks
    assert (breaks.enabled, breaks.dj_placement, breaks.min_intro_seconds) == (False, "auto", 2.0)
    assert breaks.duck_db is None
    # The other saved settings still apply.
    assert player._cfg.requests.max_bridges == 2


def _saved_playback(tmp_path) -> dict:
    return json.loads((tmp_path / "web_state.json").read_text(encoding="utf-8"))["playback"]


def test_request_and_break_settings_round_trip(tmp_path) -> None:
    player = _with_switches(_make_player())
    player._cfg.requests.enabled = True
    player._cfg.requests.approval = "auto"
    player._cfg.breaks.enabled = True
    player._cfg.breaks.dj_placement = "talk_up"
    player._cfg.breaks.duck_db = -4.0
    bridge = PlayerBridge(player, player._sim)
    bridge.page_saved |= {"requests", "breaks"}  # as their own routes mark them
    save_from_player(bridge.get_settings(), tmp_path)
    saved = _saved_playback(tmp_path)
    assert saved["requests_enabled"] is True and saved["breaks_duck_db"] == -4.0
    again = _with_switches(_make_player())
    _load(again, tmp_path)
    assert (again._cfg.requests.enabled, again._cfg.requests.approval) == (True, "auto")
    assert (again._cfg.breaks.enabled, again._cfg.breaks.dj_placement) == (True, "talk_up")
    assert again._cfg.breaks.duck_db == -4.0


def test_an_unrelated_save_leaves_the_switches_to_config(tmp_path) -> None:
    """A volume or EQ save must not freeze [requests] and [breaks] from config.toml."""
    player = _with_switches(_make_player())
    player._cfg.requests.enabled = True
    player._cfg.breaks.enabled = True
    bridge = PlayerBridge(player, player._sim)
    bridge.set_volume(0.5)
    save_from_player(bridge.get_settings(), tmp_path)
    saved = _saved_playback(tmp_path)
    assert saved["volume"] == 0.5
    for key in (
        "requests_enabled",
        "requests_approval",
        "breaks_enabled",
        "breaks_dj_placement",
        "breaks_min_intro_seconds",
        "breaks_duck_db",
    ):
        assert key not in saved, key
    # config.toml changed later is still followed at the next start.
    again = _with_switches(_make_player())
    _load(again, tmp_path)
    assert (again._cfg.requests.enabled, again._cfg.breaks.enabled) == (False, False)


def test_saved_switches_are_kept_by_later_unrelated_saves(tmp_path) -> None:
    _write_state(tmp_path, {"playback": {"requests_enabled": True, "breaks_enabled": True}})
    player = _with_switches(_make_player())
    bridge = PlayerBridge(player, player._sim)
    load_into_bridge(bridge, tmp_path)
    assert bridge.page_saved == {"requests", "breaks"}
    bridge.set_volume(0.25)
    save_from_player(bridge.get_settings(), tmp_path)
    saved = _saved_playback(tmp_path)
    assert (saved["requests_enabled"], saved["breaks_enabled"]) == (True, True)
    assert saved["requests_approval"] == "manual" and saved["breaks_dj_placement"] == "auto"


def test_a_saved_switch_that_differs_from_config_is_logged_once(tmp_path, caplog) -> None:
    _write_state(
        tmp_path,
        {
            "playback": {
                "requests_enabled": True,
                "requests_approval": "manual",
                "breaks_enabled": True,
            }
        },
    )
    player = _with_switches(_make_player())
    bridge = PlayerBridge(player, player._sim)
    bridge.paths = SimpleNamespace(slug="nightowl", state_dir=tmp_path)
    caplog.set_level("INFO", logger="autodj.runtime_state")
    load_into_bridge(bridge, tmp_path)
    lines = [r.getMessage() for r in caplog.records if "saved in Settings" in r.getMessage()]
    assert lines == [
        "Listener requests on for nightowl (saved in Settings; config.toml says off)",
        "Breaks on for nightowl (saved in Settings; config.toml says off)",
    ]
