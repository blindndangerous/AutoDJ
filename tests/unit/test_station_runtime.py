"""Another station's paths, logs, registry and bridge (#70, PR 5)."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from autodj._bridge import PlayerBridge
from autodj.config import load_config, move_station_tables, station_config
from autodj.settings_bodies import PlaybackSettingsBody
from autodj.station_log import (
    CURRENT_STATION,
    CURRENT_STATION_SCOPE,
    enter_station,
    install_log_prefix,
    log_label,
    new_station_scope,
    set_log_label,
    set_log_labels,
    station_thread,
    thread_name,
    wait_for_station_threads,
)
from autodj.stations import (
    ExtraStation,
    StationControlError,
    StationPaths,
    StationRegistry,
    StoppedStation,
)
from autodj.stereotool_presets import PresetInUseError, delete_preset, preset_folder
from tests._layout import point_index

CONFIG = """
[index]
index_dir = "{root}/index"

[stations.nightowl.recording]
folder = "{root}/recordings/nightowl"

[stations.daybreak.recording]
folder = "{root}/recordings/daybreak"

[stations.daybreak.playback]
stereotool_preset = "Day.sts"
"""


@pytest.fixture
def cfg(tmp_path: Path) -> Any:
    path = tmp_path / "config.toml"
    path.write_text(CONFIG.format(root=tmp_path.as_posix()), encoding="utf-8")
    initial = load_config(path, environ={})
    move_station_tables(initial)
    return load_config(path, environ={})


def _spec(cfg: Any, slug: str) -> Any:
    return next(spec for spec in cfg.stations if spec.slug == slug)


# -- paths -------------------------------------------------------------------


def test_another_stations_state_is_under_its_own_folder(cfg: Any, tmp_path: Path) -> None:
    index = tmp_path / "index"
    own = index / "stations" / "nightowl"
    paths = StationPaths.for_station(_spec(cfg, "nightowl").cfg, "nightowl")
    assert paths.slug == "nightowl"
    assert not paths.is_default
    assert paths.state_dir == own
    for name, expected in (
        ("web_state", own / "web_state.json"),
        ("schedule", own / "schedule.json"),
        ("carts", own / "carts.json"),
        ("cart_uploads", own / "carts"),
        ("time_checks", own / "time_checks.json"),
        ("time_checks_cache", own / "time_checks_cache"),
        ("time_check_clips", own / "time_checks"),
        ("listener_bans", own / "listener_bans.json"),
        ("recording", own / "recording.json"),
        ("relay_status", own / "relay-status.json"),
        ("clockwheels", own / "clockwheels"),
        ("liners", own / "liners"),
        ("profiles", own / "profiles"),
    ):
        assert getattr(paths, name) == expected, name
    # The default station's are in a folder of the same kind.
    default = StationPaths.default(cfg)
    assert default.state_dir == index / "stations" / "default"
    assert default.relay_status == index / "stations" / "default" / "relay-status.json"
    assert default.profiles == index / "stations" / "default" / "profiles"
    daybreak = StationPaths.for_station(_spec(cfg, "daybreak").cfg, "daybreak")
    assert daybreak.liners == daybreak.state_dir / "liners"


@pytest.mark.parametrize("slug", ["../x", "Owl", "", "a/b"])
def test_only_another_stations_name_makes_extra_paths(cfg: Any, slug: str) -> None:
    with pytest.raises(ValueError, match="not another station"):
        StationPaths.for_station(cfg, slug)


def test_default_paths_use_the_same_station_factory_path(cfg: Any) -> None:
    """ADR-0005-01."""
    paths = StationPaths.for_station(cfg, "default")
    assert paths.is_default
    assert paths.state_dir == StationPaths.default(cfg).state_dir


def test_each_run_gets_a_fresh_copy_of_the_station_config(cfg: Any) -> None:
    """ADR-0005-01."""
    spec = _spec(cfg, "nightowl")
    first = station_config(spec.cfg, cfg)
    first.playback.crossfade_seconds = 9.0
    second = station_config(spec.cfg, cfg)
    assert second.playback.crossfade_seconds == 3.0
    assert spec.cfg.playback.crossfade_seconds == 3.0
    # Shared sections follow the root, even one replaced after loading.
    cfg.server = type(cfg.server)(port=9000)
    assert station_config(spec.cfg, cfg).server is cfg.server
    assert second.index is cfg.index


# -- logs and threads ----------------------------------------------------------


def test_threads_and_log_lines_carry_the_station_name(caplog: pytest.LogCaptureFixture) -> None:
    install_log_prefix()
    install_log_prefix()  # once per process, however often asked
    log = logging.getLogger("autodj.test_station_runtime")
    seen: dict[str, Any] = {}

    def work() -> None:
        seen["name"] = threading.current_thread().name
        seen["inner"] = thread_name("autodj-inner")
        log.warning("tick failed")

    def as_station(slug: str | None) -> None:
        CURRENT_STATION.set(slug)
        thread = station_thread(target=work, name="autodj-worker")
        assert thread.daemon
        thread.start()
        thread.join(5)

    with caplog.at_level(logging.WARNING, logger="autodj.test_station_runtime"):
        runner = threading.Thread(target=as_station, args=("nightowl",))
        runner.start()
        runner.join(5)
        assert seen == {"name": "autodj-worker-nightowl", "inner": "autodj-inner-nightowl"}
        assert caplog.records[-1].getMessage() == "[nightowl] tick failed"
        assert caplog.records[-1].station == "nightowl"
        for slug, expected in (("default", "[default] tick failed"), (None, "tick failed")):
            caplog.clear()
            runner = threading.Thread(target=as_station, args=(slug,))
            runner.start()
            runner.join(5)
            assert seen["name"] == "autodj-worker"
            assert caplog.records[-1].getMessage() == expected
    assert thread_name("autodj-player") == "autodj-player"


@pytest.fixture
def no_log_labels() -> Any:
    set_log_labels({})
    yield
    set_log_labels({})


def _log_as(slug: str, log: logging.Logger) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    def work() -> None:
        seen["name"] = threading.current_thread().name
        log.warning("tick failed")

    def as_station() -> None:
        CURRENT_STATION.set(slug)
        thread = station_thread(target=work, name="autodj-worker")
        thread.start()
        thread.join(5)

    runner = threading.Thread(target=as_station)
    runner.start()
    runner.join(5)
    return seen


def test_a_log_label_replaces_the_slug_only_in_the_prefix(
    caplog: pytest.LogCaptureFixture, no_log_labels: None
) -> None:
    install_log_prefix()
    log = logging.getLogger("autodj.test_station_runtime")
    with caplog.at_level(logging.WARNING, logger="autodj.test_station_runtime"):
        set_log_label("nightowl", "nor")
        seen = _log_as("nightowl", log)
        record = caplog.records[-1]
        assert record.getMessage() == "[nor] tick failed"
        # Machine-readable fields and thread names keep the slug.
        assert record.station == "nightowl"
        assert seen["name"] == "autodj-worker-nightowl"
        assert log_label("nightowl") == "nor"

        set_log_label("default", "main")
        _log_as("default", log)
        assert caplog.records[-1].getMessage() == "[main] tick failed"
        assert caplog.records[-1].station == "default"

        # Cleared, the slug is used exactly as before.
        set_log_label("nightowl", "")
        _log_as("nightowl", log)
        assert caplog.records[-1].getMessage() == "[nightowl] tick failed"
        set_log_labels({"nightowl": "nor"})
        _log_as("default", log)
        assert caplog.records[-1].getMessage() == "[default] tick failed"
        assert log_label("other") == "other"


# -- the registry ---------------------------------------------------------------


class _Runtime:
    """A station runtime that records being started and stopped."""

    def __init__(self, slug: str, log: list[str], *, stereo: bool = False, fail: bool = False):
        self.slug = slug
        self.name = slug.title()
        self.stopped = False
        self._log = log
        self._stereo = stereo
        self._fail = fail
        self.recovery_stopped = False
        self.silent = 0.0
        self.paths = SimpleNamespace(liners=Path("liners") / slug)
        self.cfg = SimpleNamespace(playback=SimpleNamespace(stereotool_preset=f"{slug}.sts"))

    def player_running(self) -> bool:
        return False

    def silent_seconds(self) -> float:
        return self.silent

    def needs_holding(self) -> bool:
        return self.player_running()

    def summary(self) -> dict[str, Any]:
        return {"slug": self.slug, "state": "idle"}

    async def start(self) -> None:
        self._log.append(f"{self.slug} started")
        if self._fail:
            raise RuntimeError("the encoder would not start")

    async def stop(self, _timeout: float) -> bool:
        self.stopped = True
        self._log.append(f"{self.slug} stopped")
        return True

    async def close(self) -> None:
        self._log.append(f"{self.slug} closed")

    def stop_stream_recovery(self) -> None:
        self.recovery_stopped = True


def _extra(slug: str, build: Any, tmp_path: Path, autostart: bool = True) -> ExtraStation:
    paths = SimpleNamespace(
        liners=tmp_path / slug / "liners",
        web_state=tmp_path / slug / "web_state.json",
        _cfg=SimpleNamespace(station=SimpleNamespace(output="stream")),
    )
    return ExtraStation(
        slug=slug,
        name=slug.title(),
        autostart=autostart,
        paths=paths,  # type: ignore[arg-type]
        preset="included",
        build=build,
    )


def test_a_stopped_station_has_a_stand_in(tmp_path: Path) -> None:
    log: list[str] = []
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Runtime("nightowl", log), tmp_path)],
    )
    assert registry.slugs() == {"default", "nightowl"}
    stand_in = registry.get("nightowl")
    assert isinstance(stand_in, StoppedStation)
    assert stand_in.stopped
    assert registry.all() == ()
    assert registry.summaries()[1] == {
        "slug": "nightowl",
        "defined_in": "config",
        "name": "Nightowl",
        "state": "stopped",
        "listeners": 0,
        "title": None,
        "status_path": "/stations/nightowl/status",
        "nowplaying_path": "/api/stations/nightowl/nowplaying",
        "stream_path": "/nightowl.mp3",
        "m3u_path": "/nightowl.m3u",
        "player_path": None,
        "embed_path": None,
        "autostart": True,
        "autostart_locked": True,
        "archived": False,
    }
    with pytest.raises(KeyError):
        registry.get("daybreak")


def test_a_stopped_station_shows_the_name_saved_in_settings(tmp_path: Path) -> None:
    """Settings, Stream saves a new name in web_state.json, not in the configuration."""
    log: list[str] = []
    saved = tmp_path / "nightowl" / "web_state.json"
    saved.parent.mkdir()
    saved.write_text(
        json.dumps({"schema_version": 2, "playback": {"stream_station_name": "Night Owl Radio"}}),
        encoding="utf-8",
    )
    blank = tmp_path / "daybreak" / "web_state.json"
    blank.parent.mkdir()
    blank.write_text(json.dumps({"playback": {"stream_station_name": "  "}}), encoding="utf-8")
    built: list[_Runtime] = []

    def build(_registry: StationRegistry) -> _Runtime:
        built.append(_Runtime("nightowl", log))
        return built[-1]

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [
            _extra("nightowl", build, tmp_path, autostart=False),
            _extra("daybreak", build, tmp_path, autostart=False),
        ],
    )
    registry.prepare = lambda station: None
    assert registry.get("nightowl").name == "Night Owl Radio"
    assert registry.summaries()[1]["name"] == "Night Owl Radio"
    assert registry.get("daybreak").name == "Daybreak"  # a name not valid is not shown

    async def scenario() -> None:
        await registry.start("nightowl")
        built[-1].name = "Owl After Dark"  # renamed while it ran
        await registry.stop("nightowl")

    asyncio.run(scenario())
    assert registry.get("nightowl").name == "Owl After Dark"


def test_a_stopped_stations_request_page_follows_its_saved_switch(tmp_path: Path) -> None:
    """The Listener requests card saves on or off in web_state.json; config is the start."""
    log: list[str] = []
    saved = tmp_path / "nightowl" / "web_state.json"
    saved.parent.mkdir()
    saved.write_text(
        json.dumps({"schema_version": 2, "playback": {"requests_enabled": True}}),
        encoding="utf-8",
    )
    built: list[_Runtime] = []

    def build(_registry: StationRegistry) -> _Runtime:
        built.append(_Runtime("nightowl", log))
        built[-1].cfg.requests = SimpleNamespace(enabled=False)
        return built[-1]

    nightowl = _extra("nightowl", build, tmp_path, autostart=False)
    daybreak = replace(_extra("daybreak", build, tmp_path, autostart=False), requests_enabled=True)
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path), [nightowl, daybreak]
    )  # type: ignore[arg-type]
    registry.prepare = lambda station: None
    assert registry.get("nightowl").requests_enabled is True  # saved on; config off
    assert registry.get("daybreak").requests_enabled is True  # nothing saved: config

    async def scenario() -> None:
        await registry.start("nightowl")
        await registry.stop("nightowl")  # turned off while it ran

    asyncio.run(scenario())
    assert registry.get("nightowl").requests_enabled is False


def test_start_and_stop_build_and_tear_down_a_station(tmp_path: Path) -> None:
    log: list[str] = []
    built: list[_Runtime] = []
    prepared: list[str] = []
    disconnected: list[str] = []

    def build(_registry: StationRegistry) -> _Runtime:
        built.append(_Runtime("nightowl", log))
        return built[-1]

    async def disconnect(station: Any) -> None:
        disconnected.append(station.slug)

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", build, tmp_path, autostart=False)],
    )
    registry.prepare = lambda station: prepared.append(station.slug)
    registry.disconnect = disconnect

    async def scenario() -> None:
        await registry.start_all()
        assert log == ["default started"]
        first = await registry.start("nightowl")
        assert await registry.start("nightowl") is first  # already running
        assert registry.get("nightowl") is first
        await registry.stop("nightowl")
        await registry.stop("nightowl")  # already stopped
        assert registry.get("nightowl").stopped
        assert await registry.start("nightowl") is not first
        with pytest.raises(KeyError):
            await registry.start("daybreak")

    asyncio.run(scenario())
    assert log == [
        "default started",
        "nightowl started",
        "nightowl stopped",
        "nightowl closed",
        "nightowl started",
    ]
    assert prepared == ["default", "nightowl", "nightowl"]
    # Once as the stop is asked for, and again after the teardown in case
    # a page connected in between.
    assert disconnected == ["nightowl", "nightowl"]


def test_a_factory_default_rebuilds_and_other_stations_stay_registered(tmp_path: Path) -> None:
    log: list[str] = []
    defaults: list[_Runtime] = []
    extras: list[_Runtime] = []

    def build_default(_registry: StationRegistry) -> _Runtime:
        defaults.append(_Runtime("default", log))
        return defaults[-1]

    def build_extra(_registry: StationRegistry) -> _Runtime:
        extras.append(_Runtime("nightowl", log))
        return extras[-1]

    factory = _extra("default", build_default, tmp_path)
    registry = StationRegistry(factory, [_extra("nightowl", build_extra, tmp_path, False)])
    registry.prepare = lambda _station: None

    async def scenario() -> None:
        assert isinstance(registry.default, StoppedStation)
        assert registry.all() == ()
        assert registry.slugs() == {"default", "nightowl"}
        assert len(registry.paths()) == 2
        await registry.start_all()
        first = registry.default
        assert first is defaults[0]
        assert isinstance(registry.get("nightowl"), StoppedStation)
        await registry.stop("default")
        assert isinstance(registry.default, StoppedStation)
        assert isinstance(registry.get("nightowl"), StoppedStation)
        second = await registry.start("default")
        assert second is defaults[1]

    asyncio.run(scenario())
    assert log == ["default started", "default stopped", "default closed", "default started"]
    assert extras == []


def test_only_a_running_autostart_station_silent_past_the_limit_is_reported(
    tmp_path: Path,
) -> None:
    """ADR-0004-32: stopped and hand-started stations are quiet by choice."""
    runtimes: dict[str, _Runtime] = {}

    def build(slug: str) -> Any:
        def make(_registry: StationRegistry) -> _Runtime:
            runtimes[slug] = _Runtime(slug, [])
            return runtimes[slug]

        return make

    registry = StationRegistry(
        _extra("default", build("default"), tmp_path),
        [_extra("nightowl", build("nightowl"), tmp_path, autostart=False)],
    )
    registry.prepare = lambda _station: None
    assert registry.silent_station() is None  # nothing running yet

    async def scenario() -> None:
        await registry.start_all()
        await registry.start("nightowl")

    asyncio.run(scenario())
    runtimes["nightowl"].silent = 10_000.0  # started by hand: not checked
    runtimes["default"].silent = 299.0
    assert registry.silent_station(limit_s=300.0) is None
    runtimes["default"].silent = 300.0
    assert registry.silent_station(limit_s=300.0) == "default"
    runtimes["default"].stopped = True  # stopping: quiet by choice
    assert registry.silent_station(limit_s=300.0) is None


def test_a_failed_factory_default_start_is_torn_down_and_remains_stopped(
    tmp_path: Path,
) -> None:
    log: list[str] = []
    factory = _extra("default", lambda _registry: _Runtime("default", log, fail=True), tmp_path)
    registry = StationRegistry(factory)
    registry.prepare = lambda _station: None

    asyncio.run(registry.start_all())
    assert isinstance(registry.default, StoppedStation)
    assert registry.all() == ()
    assert log == ["default started", "default stopped", "default closed"]


def test_a_station_that_fails_to_start_is_torn_down_and_left_stopped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    log: list[str] = []

    def refuse(_registry: StationRegistry) -> _Runtime:
        raise StationControlError("Daybreak's processor could not start")

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [
            _extra("nightowl", lambda _r: _Runtime("nightowl", log, fail=True), tmp_path),
            _extra("daybreak", refuse, tmp_path),
        ],
    )
    with caplog.at_level(logging.ERROR, logger="autodj.stations"):
        asyncio.run(registry.start_all())
    # The default station runs on; each failure is logged, by station.
    assert [station.slug for station in registry.all()] == ["default"]
    assert log == ["default started", "nightowl started", "nightowl stopped", "nightowl closed"]
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "Station nightowl did not start: Nightowl could not start: the encoder would not start"
        in message
        for message in messages
    )
    assert "Station daybreak did not start: Daybreak's processor could not start" in messages


def test_every_stations_stereo_tool_preset(tmp_path: Path) -> None:
    log: list[str] = []
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log, stereo=True), tmp_path),  # type: ignore[arg-type]
        [
            _extra("nightowl", lambda _r: _Runtime("nightowl", log), tmp_path),
            _extra("daybreak", lambda _r: _Runtime("daybreak", log), tmp_path),
        ],
    )
    saved = tmp_path / "nightowl" / "web_state.json"
    saved.parent.mkdir(parents=True)
    saved.write_text(json.dumps({"playback": {"stereotool_preset": "Owl.sts"}}), "utf-8")
    asyncio.run(registry.start("default"))
    # Running: the live setting.  Stopped: the saved one, else the configured one.
    assert registry.stereo_tool_presets() == [
        ("Default", "default.sts"),
        ("Nightowl", "Owl.sts"),
        ("Daybreak", "included"),
    ]


def test_a_preset_any_station_names_cannot_be_deleted(tmp_path: Path) -> None:
    folder = preset_folder(tmp_path)
    folder.mkdir(parents=True)
    (folder / "Owl.sts").write_text("[Processing]\nGain=0\n", encoding="utf-8")
    with pytest.raises(PresetInUseError) as refused:
        delete_preset(tmp_path, "Owl.sts", active=["included", "bad/name.sts", "Owl.sts"])
    assert refused.value.args == ("Owl.sts",)
    delete_preset(tmp_path, "Owl.sts", active=["included", "Other.sts"])
    assert not (folder / "Owl.sts").exists()


# -- the bridge --------------------------------------------------------------------


def _bridge(tmp_path: Path, **kwargs: Any) -> PlayerBridge:
    from tests.integration._helpers import _make_player_mock, _make_sim_mock

    player = _make_player_mock()
    point_index(player._cfg.index, tmp_path / "main")
    return PlayerBridge(player=player, sim=_make_sim_mock(), **kwargs)


def test_another_stations_settings_are_saved_in_its_folder(tmp_path: Path, cfg: Any) -> None:
    paths = StationPaths.for_station(_spec(cfg, "nightowl").cfg, "nightowl")
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    bridge = _bridge(tmp_path, paths=paths, stream_path="/nightowl.mp3")
    bridge.save_persistent_state()
    assert paths.web_state.is_file()
    assert not (tmp_path / "main" / "web_state.json").exists()
    assert bridge.m3u_path == "/nightowl.m3u"
    assert _bridge(tmp_path).m3u_path == "/stream.m3u"


def test_switching_to_stereo_tool_is_not_blocked_by_another_station(tmp_path: Path) -> None:
    bridge = _bridge(tmp_path)
    bridge.player._cfg.playback.loudness_processing = "smooth"
    body = PlaybackSettingsBody(loudness_processing="stereotool", crossfade_seconds=5.0)
    bridge.set_playback_settings(body)
    assert bridge.player._cfg.playback.loudness_processing == "stereotool"


def test_two_stations_switching_to_stereo_tool_at_once_are_independent(
    tmp_path: Path,
) -> None:
    first = _bridge(tmp_path)
    second = _bridge(tmp_path)
    for bridge in (first, second):
        bridge.player._cfg.playback.loudness_processing = "smooth"

    entered, go = threading.Event(), threading.Event()
    apply = first._set_playback_settings

    def slow_apply(body: Any, *, restoring: bool) -> None:
        entered.set()
        go.wait(5)
        apply(body, restoring=restoring)

    first._set_playback_settings = slow_apply  # type: ignore[method-assign]
    body = PlaybackSettingsBody(loudness_processing="stereotool")
    errors: list[Exception] = []

    def switch(bridge: PlayerBridge) -> None:
        try:
            bridge.set_playback_settings(body)
        except Exception as exc:  # pragma: no cover - a failure is reported below
            errors.append(exc)

    one = threading.Thread(target=switch, args=(first,))
    one.start()
    assert entered.wait(5)
    two = threading.Thread(target=switch, args=(second,))
    two.start()
    two.join(0.2)
    go.set()
    one.join(5)
    two.join(5)
    assert first.player._cfg.playback.loudness_processing == "stereotool"
    assert second.player._cfg.playback.loudness_processing == "stereotool"
    assert errors == []


def _playback(processing: str, name: str) -> Any:
    return SimpleNamespace(
        playback=SimpleNamespace(loudness_processing=processing),
        stream=SimpleNamespace(station_name=name),
    )


class _Library:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    async def close(
        self, _quiesced: bool, *, timeout_s: float, readers_stopped: bool = True
    ) -> bool:
        self._log.append("library closed")
        return True


def test_a_start_cut_off_at_shutdown_still_ends_stopped(tmp_path: Path) -> None:
    """ADR-0004-17. A station finishing startup during shutdown stops encoder recovery."""
    log: list[str] = []
    release = threading.Event()
    built: list[_Runtime] = []

    def build(_registry: StationRegistry) -> _Runtime:
        release.wait(5)
        runtime = _Runtime("nightowl", log)
        built.append(runtime)
        return runtime

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [
            _extra("nightowl", build, tmp_path, autostart=False),
            _extra("daybreak", lambda _r: _Runtime("daybreak", log), tmp_path, autostart=False),
        ],
    )

    async def scenario() -> None:
        # Uvicorn cancels a request still running when shutdown begins.
        request = asyncio.create_task(registry.start("nightowl"))
        await asyncio.sleep(0.05)
        request.cancel()
        shutdown = asyncio.create_task(registry.shutdown(_Library(log), 1.0))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        assert not shutdown.done()  # it waits for the start under way
        release.set()
        assert await shutdown == (True, True)
        with pytest.raises(StationControlError, match="shutting down"):
            await registry.start("daybreak")  # nothing starts once shutdown began

    asyncio.run(scenario())
    assert built[0].recovery_stopped
    # The station the cut-off request built was started, then stopped
    # before the library closed, and closed with the others.
    assert log == [
        "nightowl started",
        "nightowl stopped",
        "library closed",
        "nightowl closed",
    ]


def test_a_stop_cut_off_half_way_still_finishes(tmp_path: Path) -> None:
    log: list[str] = []
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Runtime("nightowl", log), tmp_path, autostart=False)],
    )

    async def scenario() -> None:
        owl = await registry.start("nightowl")
        gate = asyncio.Event()
        stop = owl.stop

        async def slow_stop(timeout: float) -> bool:
            await gate.wait()
            return await stop(timeout)

        owl.stop = slow_stop  # type: ignore[method-assign]
        request = asyncio.create_task(registry.stop("nightowl"))
        await asyncio.sleep(0.05)
        request.cancel()
        await asyncio.sleep(0.05)
        gate.set()
        await registry.shutdown(_Library(log), 1.0)  # type: ignore[arg-type]

    asyncio.run(scenario())
    assert log == [
        "nightowl started",
        "nightowl stopped",
        "nightowl closed",
        "library closed",
    ]


def test_a_stopping_station_answers_at_once(tmp_path: Path) -> None:
    log: list[str] = []
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Runtime("nightowl", log), tmp_path, autostart=False)],
    )

    async def scenario() -> None:
        owl = await registry.start("nightowl")
        gate = asyncio.Event()
        stop = owl.stop

        async def slow_stop(timeout: float) -> bool:
            # The player taking its time to finish (up to stop_timeout_s).
            await gate.wait()
            return await stop(timeout)

        owl.stop = slow_stop  # type: ignore[method-assign]
        stopping = asyncio.create_task(registry.stop("nightowl"))
        await asyncio.sleep(0.05)
        # Its routes see a stopped station, its listing says "stopping", and
        # neither a start nor a second stop waits for the player.
        stand_in = registry.get("nightowl")
        assert stand_in.stopped
        assert stand_in.summary()["state"] == "stopping"
        with pytest.raises(StationControlError, match="Nightowl is still stopping"):
            await asyncio.wait_for(registry.start("nightowl"), 0.5)
        await asyncio.wait_for(registry.stop("nightowl"), 0.5)
        assert not stopping.done()
        gate.set()
        await stopping
        assert registry.get("nightowl").summary()["state"] == "stopped"
        assert (await registry.start("nightowl")).slug == "nightowl"

    asyncio.run(scenario())
    assert log == ["nightowl started", "nightowl stopped", "nightowl closed", "nightowl started"]


def test_a_stopping_stations_pages_are_closed_before_its_player_finishes(tmp_path: Path) -> None:
    log: list[str] = []
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [
            _extra("nightowl", lambda _r: _Runtime("nightowl", log), tmp_path, autostart=False),
            _extra("daybreak", lambda _r: _Runtime("daybreak", log), tmp_path, autostart=False),
        ],
    )

    async def disconnect(station: Any) -> None:
        log.append(f"{station.slug} pages closed")

    registry.disconnect = disconnect

    async def scenario() -> None:
        owl = await registry.start("nightowl")
        gate = asyncio.Event()
        stop = owl.stop

        async def slow_stop(timeout: float) -> bool:
            await gate.wait()
            return await stop(timeout)

        owl.stop = slow_stop  # type: ignore[method-assign]
        stopping = asyncio.create_task(registry.stop("nightowl"))
        await asyncio.sleep(0.05)
        # Its pages are told at once, and it refuses new ones.
        assert log[-1] == "nightowl pages closed"
        assert owl.stopped
        # Another station starts and stops meanwhile: each station has its own lock.
        day = await asyncio.wait_for(registry.start("daybreak"), 0.5)
        assert day.slug == "daybreak"
        await asyncio.wait_for(registry.stop("daybreak"), 0.5)
        assert not stopping.done()
        gate.set()
        await stopping

    asyncio.run(scenario())
    assert log == [
        "nightowl started",
        "nightowl pages closed",
        "daybreak started",
        "daybreak pages closed",
        "daybreak stopped",
        "daybreak closed",
        "daybreak pages closed",
        "nightowl stopped",
        "nightowl closed",
        "nightowl pages closed",
    ]


def test_a_runtime_stops_and_closes_once(tmp_path: Path) -> None:
    from autodj.stations import StationRuntime

    calls: list[str] = []
    runtime = StationRuntime.__new__(StationRuntime)
    runtime._stop_task = None
    runtime._close_task = None

    async def stop(_timeout: float) -> bool:
        calls.append("stop")
        await asyncio.sleep(0.01)
        return True

    async def close() -> None:
        calls.append("close")

    runtime._stop = stop  # type: ignore[method-assign]
    runtime._close = close  # type: ignore[method-assign]

    async def scenario() -> None:
        # Shutdown and a queued stop at once, then again: one stop, one close.
        assert await asyncio.gather(runtime.stop(1.0), runtime.stop(1.0)) == [True, True]
        assert await runtime.stop(1.0)
        await asyncio.gather(runtime.close(), runtime.close())

    asyncio.run(scenario())
    assert calls == ["stop", "close"]


def test_a_shutdown_then_a_queued_stop_tears_down_once(tmp_path: Path) -> None:
    log: list[str] = []

    class _Once(_Runtime):
        """Stops and closes once, as StationRuntime does."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._done: set[str] = set()

        async def stop(self, timeout: float) -> bool:
            if "stop" not in self._done:
                self._done.add("stop")
                await super().stop(timeout)
            return True

        async def close(self) -> None:
            if "close" not in self._done:
                self._done.add("close")
                await super().close()

    registry = StationRegistry(
        _extra("default", lambda _r: _Once("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Once("nightowl", log), tmp_path, autostart=False)],
    )

    async def scenario() -> None:
        await registry.start("nightowl")
        shutdown = asyncio.create_task(registry.shutdown(_Library(log), 1.0))  # type: ignore[arg-type]
        await asyncio.sleep(0)
        await registry.stop("nightowl")  # queued behind the shutdown
        await shutdown

    asyncio.run(scenario())
    assert log.count("nightowl stopped") == 1
    assert log.count("nightowl closed") == 1


def test_a_failed_build_leaves_a_player_that_will_not_stop_and_its_master(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from autodj.server import _abandon_player

    release = threading.Event()
    closed: list[str] = []
    player = SimpleNamespace(
        _state=SimpleNamespace(should_stop=False),
        _skip_event=threading.Event(),
        _continuous_master=SimpleNamespace(close=lambda: closed.append("master")),
    )
    stuck = threading.Thread(target=release.wait, args=(5,), daemon=True)
    stuck.start()
    try:
        with caplog.at_level(logging.WARNING, logger="autodj.server"):
            _abandon_player(player, stuck, 0.05)
        # Still running: it may still write to the master, so both are left.
        assert closed == []
        assert "left running" in caplog.records[-1].getMessage()
    finally:
        release.set()
        stuck.join(5)
    _abandon_player(player, stuck, 0.05)  # finished: the master is closed
    assert closed == ["master"]
    assert player._state.should_stop and player._skip_event.is_set()


def test_a_station_whose_player_will_not_stop_keeps_its_master_and_licence(
    tmp_path: Path,
) -> None:
    """ADR-0005-05."""
    log: list[str] = []
    release = threading.Event()
    closed: list[str] = []

    class _Stuck(_Runtime):
        """A station whose player thread outlives the stop."""

        def __init__(self) -> None:
            super().__init__("nightowl", log, stereo=True)
            self.player_thread = threading.Thread(target=release.wait, args=(10,), daemon=True)
            self.player_thread.start()

        async def stop(self, _timeout: float) -> bool:
            log.append("nightowl stopped")
            return False  # the player did not finish in time

        def player_running(self) -> bool:
            return self.player_thread.is_alive()

        async def close(self) -> None:
            # As StationRuntime.close: the master stays while the player runs.
            log.append("nightowl closed")

        def close_master(self) -> bool:
            closed.append("master")
            return True

    stuck = _Stuck()
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: stuck, tmp_path, autostart=False)],
    )

    async def scenario() -> None:
        await registry.start("nightowl")
        await registry.stop("nightowl")
        # Its player runs on: listed as stuck, refusing a start, and its
        # mastering process (and Stereo Tool licence) left open.
        assert registry.get("nightowl").summary()["state"] == "stuck stopping"
        with pytest.raises(StationControlError, match="has not finished stopping"):
            await registry.start("nightowl")
        assert closed == []
        # The player ends: the master closes and the station is free (a worker thread).
        release.set()
        for _ in range(200):
            if registry.get("nightowl").summary()["state"] == "stopped":
                break
            await asyncio.sleep(0.01)
        assert closed == ["master"]
        assert "nightowl" not in registry._stuck

    asyncio.run(scenario())


def test_a_failed_build_with_a_stuck_player_is_held_too(tmp_path: Path) -> None:
    from autodj.server import _abandon_player
    from autodj.stations import AbandonedPlayer

    log: list[str] = []
    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Runtime("nightowl", log), tmp_path, autostart=False)],
    )
    release = threading.Event()
    closed: list[str] = []
    player = SimpleNamespace(
        _state=SimpleNamespace(should_stop=False),
        _skip_event=threading.Event(),
        _active_processing_mode="stereotool",
        _continuous_master=SimpleNamespace(close=lambda: closed.append("master")),
    )
    thread = threading.Thread(target=release.wait, args=(10,), daemon=True)
    thread.start()
    held = AbandonedPlayer(
        "nightowl", "Night Owl Radio", player, thread, _playback("smooth", "Night Owl Radio")
    )
    _abandon_player(player, thread, 0.05, on_stuck=lambda: registry.hold_until_player_ends(held))
    assert closed == []
    assert registry.get("nightowl").summary()["state"] == "stuck stopping"
    assert registry._stuck["nightowl"] is held
    release.set()
    thread.join(5)
    deadline = time.monotonic() + 5
    while registry.get("nightowl").summary()["state"] != "stopped":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert closed == ["master"]


def test_a_start_queued_behind_another_refuses_once_a_stop_begins(tmp_path: Path) -> None:
    log: list[str] = []
    release = threading.Event()

    def build(_registry: StationRegistry) -> _Runtime:
        release.wait(5)
        return _Runtime("nightowl", log)

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", build, tmp_path, autostart=False)],
    )

    async def scenario() -> None:
        first = asyncio.create_task(registry.start("nightowl"))
        await asyncio.sleep(0.05)
        second = asyncio.create_task(registry.start("nightowl"))  # waits for the first
        await asyncio.sleep(0.05)
        stopping = asyncio.create_task(registry.stop("nightowl"))
        await asyncio.sleep(0.05)
        release.set()
        await first
        with pytest.raises(StationControlError, match="still stopping"):
            await second
        await stopping
        # Shutdown closes and unregisters every runtime.
        await registry.start("nightowl")
        await registry.shutdown(_Library(log), 1.0)  # type: ignore[arg-type]
        assert registry.all() == ()

    asyncio.run(scenario())


def test_every_stop_step_is_tried_and_a_failed_stop_is_not_remembered() -> None:
    from autodj.stations import StationRuntime

    def broken() -> None:
        raise OSError("this step failed")

    async def broken_async() -> None:
        raise OSError("this step failed")

    stopped_liners: list[str] = []
    player = SimpleNamespace(
        _state=SimpleNamespace(should_stop=False), _skip_event=threading.Event()
    )
    runtime = StationRuntime.__new__(StationRuntime)
    runtime.slug = "nightowl"
    runtime.stopped = False
    runtime.bridge = SimpleNamespace(  # type: ignore[assignment]
        scheduler_track_changed=None,
        player=player,
        shutdown_liner_worker=lambda: stopped_liners.append("liners"),
    )
    runtime._schedule_ticker = None
    runtime._stream_ticker = None
    runtime.carts = SimpleNamespace(close=broken_async)  # type: ignore[assignment]
    runtime.webhooks = SimpleNamespace(close=broken)  # type: ignore[assignment]
    runtime.stream_out = None
    runtime.live = SimpleNamespace(source=None)  # type: ignore[assignment]
    runtime.recorder = SimpleNamespace(close=broken)  # type: ignore[assignment]
    runtime.server_audio = True
    runtime.player_thread = None
    runtime._stop_task = None
    runtime.stop_problems = []
    assert asyncio.run(runtime.stop(1.0)) is True
    # Every later step still ran: the liner worker stopped and the player was told.
    assert stopped_liners == ["liners"]
    # What failed is said in plain words, for the stop's reply.
    assert runtime.stop_problems == [
        "Closing its carts failed; the server log has the details.",
        "Closing its webhooks failed; the server log has the details.",
        "Closing its recorder failed; the server log has the details.",
    ]
    assert player._state.should_stop and player._skip_event.is_set()

    calls: list[int] = []

    async def fails_once(_timeout: float) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("unexpected")
        return True

    again = StationRuntime.__new__(StationRuntime)
    again._stop_task = None
    again._stop = fails_once  # type: ignore[method-assign]

    async def twice() -> bool:
        with pytest.raises(RuntimeError):
            await again.stop(1.0)
        return await again.stop(1.0)

    assert asyncio.run(twice()) is True
    assert calls == [1, 1]


@pytest.mark.parametrize("close_fails,recover_fails", [(True, False), (False, True), (True, True)])
def test_local_programme_failures_do_not_interrupt_station_shutdown(
    close_fails: bool, recover_fails: bool
) -> None:
    from autodj.stations import StationRuntime

    calls: list[str] = []

    def close_local() -> None:
        calls.append("local close")
        if close_fails:
            raise OSError("local close failed")

    def recover() -> None:
        calls.append("receipts")
        if recover_fails:
            raise OSError("receipt recovery failed")

    player = SimpleNamespace(
        _state=SimpleNamespace(should_stop=False), _skip_event=threading.Event()
    )
    runtime = StationRuntime.__new__(StationRuntime)
    runtime.stopped = False
    runtime.local_programme = SimpleNamespace(  # type: ignore[assignment]
        close=close_local, performance=SimpleNamespace(recover=recover)
    )
    runtime.live = SimpleNamespace(source=None)  # type: ignore[assignment]
    runtime.bridge = SimpleNamespace(  # type: ignore[assignment]
        scheduler_track_changed=None,
        player=player,
        shutdown_liner_worker=lambda: calls.append("liners"),
    )
    runtime._schedule_ticker = None
    runtime._stream_ticker = None
    runtime.webhooks = SimpleNamespace(close=lambda: calls.append("webhooks"))  # type: ignore[assignment]
    runtime.stream_out = None
    runtime.recorder = SimpleNamespace(close=lambda: calls.append("recorder"))  # type: ignore[assignment]
    runtime.server_audio = True
    runtime.player_thread = None
    runtime._stop_task = None
    runtime.stop_problems = []

    assert asyncio.run(runtime.stop(1.0)) is True
    assert calls == ["local close", "receipts", "webhooks", "recorder", "liners"]
    assert runtime.stopped
    assert player._state.should_stop and player._skip_event.is_set()
    assert len(runtime.stop_problems) == int(close_fails) + int(recover_fails)
    assert any("Closing its local programme" in problem for problem in runtime.stop_problems) == (
        close_fails
    )
    assert (
        any("Draining local programme receipts" in problem for problem in runtime.stop_problems)
        == recover_fails
    )


def test_new_station_runtime_ignores_thread_from_previous_run(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from autodj import stations
    from autodj.stations import StationRuntime

    release = threading.Event()
    started = threading.Event()
    previous_scope = new_station_scope("nightowl")

    def work() -> None:
        started.set()
        release.wait()

    station_token = CURRENT_STATION.set("nightowl")
    scope_token = CURRENT_STATION_SCOPE.set(previous_scope)
    try:
        previous_thread = station_thread(target=work, name="autodj-previous-worker")
    finally:
        CURRENT_STATION_SCOPE.reset(scope_token)
        CURRENT_STATION.reset(station_token)
    previous_thread.start()
    assert started.wait(1)

    runtime = StationRuntime.__new__(StationRuntime)
    runtime.slug = "nightowl"
    runtime.thread_scope = new_station_scope("nightowl")
    runtime.player_thread = None
    runtime.bridge = SimpleNamespace(player=SimpleNamespace(_continuous_master=None))  # type: ignore[assignment]
    runtime._broadcast_task = None
    runtime._close_task = None
    runtime.stop_problems = []

    try:
        monkeypatch.setattr(stations, "_THREAD_JOIN_TIMEOUT_S", 0.05)
        with caplog.at_level(logging.WARNING):
            asyncio.run(runtime.close())
        assert previous_thread.is_alive()
        assert "autodj-previous-worker-nightowl" not in caplog.text
    finally:
        release.set()
        previous_thread.join(1)
    new_station_scope("nightowl")
    assert not previous_scope.threads


def test_station_close_warns_when_background_thread_outlives_deadline(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from autodj import stations
    from autodj.stations import StationRuntime

    release = threading.Event()
    entered = threading.Event()

    def work() -> None:
        entered.set()
        release.wait(5)

    scope = new_station_scope("nightowl")
    token = CURRENT_STATION.set("nightowl")
    scope_token = CURRENT_STATION_SCOPE.set(scope)
    try:
        worker = station_thread(target=work, name="autodj-test-worker")
    finally:
        CURRENT_STATION_SCOPE.reset(scope_token)
        CURRENT_STATION.reset(token)
    worker.start()
    assert entered.wait(1)

    runtime = StationRuntime.__new__(StationRuntime)
    runtime.slug = "nightowl"
    runtime.thread_scope = scope
    runtime.stopped = False
    runtime.live = SimpleNamespace(source=None)  # type: ignore[assignment]
    runtime.bridge = SimpleNamespace(  # type: ignore[assignment]
        scheduler_track_changed=None,
        player=SimpleNamespace(
            _state=SimpleNamespace(should_stop=False), _skip_event=threading.Event()
        ),
    )
    runtime._schedule_ticker = None
    runtime._stream_ticker = None
    runtime.webhooks = SimpleNamespace(close=lambda: None)  # type: ignore[assignment]
    runtime.stream_out = None
    runtime.recorder = None
    runtime.server_audio = False
    runtime.player_thread = None
    runtime._stop_task = None
    runtime._close_task = None
    runtime._broadcast_task = None
    runtime.stop_problems = []

    try:
        monkeypatch.setattr(stations, "_THREAD_JOIN_TIMEOUT_S", 0.05)
        assert asyncio.run(runtime.stop(0.05)) is True
        with caplog.at_level(logging.WARNING):
            asyncio.run(runtime.close())
        assert worker.is_alive()
        assert "autodj-test-worker-nightowl" in caplog.text
        release.set()
        worker.join(1)
        assert not worker.is_alive()
    finally:
        release.set()
        worker.join(1)


def test_station_thread_wait_joins_liner_pool_worker_within_one_deadline() -> None:
    release = threading.Event()
    entered = threading.Event()
    scope = new_station_scope("nightowl")
    token = CURRENT_STATION.set("nightowl")
    try:
        worker = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=thread_name("autodj-liner"),
            initializer=enter_station,
            initargs=(CURRENT_STATION.get(), scope),
        )
    finally:
        CURRENT_STATION.reset(token)

    def work() -> None:
        entered.set()
        release.wait(5)

    future = worker.submit(work)
    assert entered.wait(1)
    worker.shutdown(wait=False, cancel_futures=True)
    timer = threading.Timer(0.05, release.set)
    timer.start()
    try:
        assert wait_for_station_threads(scope, 1.0) == []
        future.result(timeout=1)
    finally:
        release.set()
        timer.join(1)


def test_leftover_mastering_processes_are_killed_and_none_start_after(tmp_path: Path) -> None:
    from autodj import mastering

    class _Proc:
        def __init__(self) -> None:
            self.running = True
            self.stdin = self.stdout = None

        def poll(self) -> int | None:
            return None if self.running else 0

        def kill(self) -> None:
            self.running = False

        def terminate(self) -> None:
            self.running = False

        def wait(self, timeout: float) -> int:
            return 0

    started: list[_Proc] = []

    def popen(*_args: Any, **_kwargs: Any) -> _Proc:
        started.append(_Proc())
        return started[-1]

    master = mastering.ContinuousMaster(popen_factory=popen)  # type: ignore[arg-type]
    try:
        deadline = time.monotonic() + 5
        while not started:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        # As at shutdown with a stuck station: its master is not closed.
        mastering.kill_leftover_processes()
        assert not any(proc.running for proc in started)
        count = len(started)
        time.sleep(0.7)  # past the worker's restart wait
        assert len(started) == count  # the worker started nothing after the kill
        with pytest.raises(OSError, match="shutting down"):
            master._factory(["anything"])
    finally:
        master.close()


def test_a_master_says_whether_its_processes_have_ended() -> None:
    from autodj import mastering

    class _Stubborn:
        """A process that ignores terminate and needs a kill."""

        def __init__(self) -> None:
            self.running = True
            self.stdin = self.stdout = None

        def poll(self) -> int | None:
            return None if self.running else 0

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            self.running = False

        def wait(self, timeout: float) -> int:
            if self.running:
                raise __import__("subprocess").TimeoutExpired("x", timeout)
            return 0

    procs: list[_Stubborn] = []

    def popen(*_args: Any, **_kwargs: Any) -> _Stubborn:
        procs.append(_Stubborn())
        return procs[-1]

    master = mastering.ContinuousMaster(popen_factory=popen)  # type: ignore[arg-type]
    deadline = time.monotonic() + 5
    while not procs:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert master.close() is True  # a stopped pipeline is killed, never only terminated
    assert all(not proc.running for proc in procs)
    assert master.close() is True  # again: nothing left


def test_pipeline_cleanup_releases_finished_children_and_keeps_live_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    from autodj import mastering

    class _Finished:
        stdin = stdout = None

        def poll(self) -> int | None:
            return None if self.running else 0

        def __init__(self) -> None:
            self.running = True

        def kill(self) -> None:
            self.running = False

        def wait(self, timeout: float) -> int:
            return 0

    class _Stubborn:
        stdin = stdout = None

        def poll(self) -> int | None:
            return None

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

        def wait(self, timeout: float) -> int:
            raise subprocess.TimeoutExpired("stubborn", timeout)

    finished, stubborn = _Finished(), _Stubborn()
    master = mastering.ContinuousMaster.__new__(mastering.ContinuousMaster)
    master._spawn_lock = threading.Lock()
    master._children = {finished, stubborn}
    monkeypatch.setattr(mastering, "_LIVE_PROCESSES", {finished, stubborn})

    for _ in range(2):
        master._stop_pipeline(finished, None, None, None, stubborn)
        assert master._children == {stubborn}
        assert {stubborn} == mastering._LIVE_PROCESSES


def test_a_mastering_process_that_outlives_the_close_keeps_the_licence(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    log: list[str] = []
    release = threading.Event()
    tries: list[int] = []

    class _Lingering(_Runtime):
        """A player that ends late, and a master whose process needs three closes."""

        def __init__(self) -> None:
            super().__init__("nightowl", log, stereo=True)
            self.player_thread = threading.Thread(target=release.wait, args=(10,), daemon=True)
            self.player_thread.start()

        async def stop(self, _timeout: float) -> bool:
            return False

        def player_running(self) -> bool:
            return self.player_thread.is_alive()

        async def close(self) -> None:
            pass

        def close_master(self) -> bool:
            tries.append(1)
            return len(tries) >= 3

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Lingering(), tmp_path, autostart=False)],
    )
    registry.stuck_warning_s = 0.05
    registry.stuck_retry_s = 0.05

    async def scenario() -> None:
        await registry.start("nightowl")
        warnings = await registry.stop("nightowl")
        assert any("listed as stuck stopping" in warning for warning in warnings)
        await asyncio.sleep(0.2)
        # Still stuck, and the log keeps saying so.
        assert registry.get("nightowl").summary()["state"] == "stuck stopping"
        release.set()
        for _ in range(200):
            if registry.get("nightowl").summary()["state"] == "stopped":
                break
            # Held while its mastering process has not ended, licence and all.
            assert "nightowl" in registry._stuck
            await asyncio.sleep(0.02)
        assert registry.get("nightowl").summary()["state"] == "stopped"

    with caplog.at_level(logging.WARNING, logger="autodj.stations"):
        asyncio.run(scenario())
    assert len(tries) == 3
    assert any(
        "still stuck stopping: its player has not ended" in record.getMessage()
        for record in caplog.records
    )


def test_a_hold_that_fails_still_closes_the_pages(tmp_path: Path) -> None:
    log: list[str] = []

    class _Stuck(_Runtime):
        def needs_holding(self) -> bool:
            return True

    registry = StationRegistry(
        _extra("default", lambda _r: _Runtime("default", log), tmp_path),  # type: ignore[arg-type]
        [_extra("nightowl", lambda _r: _Stuck("nightowl", log), tmp_path, autostart=False)],
    )

    def broken_hold(_runtime: Any) -> None:
        raise RuntimeError("no thread")

    registry.hold_until_player_ends = broken_hold  # type: ignore[method-assign]

    async def disconnect(station: Any) -> None:
        log.append(f"{station.slug} pages closed")

    registry.disconnect = disconnect

    async def scenario() -> list[str]:
        await registry.start("nightowl")
        return await registry.stop("nightowl")

    warnings = asyncio.run(scenario())
    assert log[-1] == "nightowl pages closed"
    assert "Keeping it until its player ends failed; restart AutoDJ." in warnings


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects")
def test_mastering_children_die_with_autodj_on_windows(monkeypatch) -> None:
    """ADR-0008-05."""
    import ctypes
    import subprocess

    from autodj import child_jobs
    from autodj.child_jobs import bind_to_autodj

    # Start from a fresh job: an earlier test whose stand-in process Windows
    # refused leaves the module marked unavailable for the rest of the run.
    monkeypatch.setattr(child_jobs, "_job", None)
    monkeypatch.setattr(child_jobs, "_unavailable", False)

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert bind_to_autodj(child)
        in_job = ctypes.c_int(0)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        assert kernel32.IsProcessInJob(
            ctypes.c_void_p(int(child._handle)), None, ctypes.byref(in_job)
        )
        assert in_job.value
        # A stand-in without a Windows handle is left alone, and does not
        # stop later processes from being bound.
        assert not bind_to_autodj(SimpleNamespace())  # type: ignore[arg-type]
    finally:
        child.kill()
        child.wait(5)
