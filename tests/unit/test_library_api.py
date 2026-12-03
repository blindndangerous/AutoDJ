"""Folder and point operations through the web route boundary."""

import asyncio
import dataclasses
import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from unittest.mock import call as mock_call
from urllib.parse import urlsplit

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from autodj.indexer import FEATURE_DIM
from autodj.library import LibraryManager
from autodj.processing import PREPARATION_VERSION, TARGET_LUFS
from autodj.server import (
    LibraryAutoRescanBody,
    LibraryFolderBody,
    LibraryFolderUpdateBody,
    LibraryMusicFadeBody,
    LibraryRescanBody,
    SongPointsBody,
    _apply_time_settings,
)
from tests._server import create_app
from tests.unit._catalog_vectors import set_vector
from tests.unit.test_library import Similarity, make_config, make_entry


@pytest.fixture
def library_api(tmp_path):
    cfg = make_config(tmp_path)
    manager = LibraryManager(cfg, Similarity())
    manager.catalog.add_source(cfg.library.music_dir)
    manager.start_scan = Mock()
    bridge = SimpleNamespace(player=SimpleNamespace(_cfg=cfg), library=manager)
    app = create_app(bridge)
    routes = {
        (method, route.path): route.endpoint
        for route in app.routes
        if "/api/library/" in route.path
        for method in (route.methods or set())
    }

    def call(method, path, *args, **kwargs):
        endpoint = routes[(method, path)]
        request = Request(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "query_string": b"",
                "headers": [],
                "client": ("testclient", 50000),
                "server": ("testserver", 80),
                "root_path": "",
                "app": app,
            }
        )
        return asyncio.run(endpoint(request, *args, **kwargs))

    yield manager, call, app
    manager.close()


def test_folder_choices_persist_and_removing_a_source_keeps_files(library_api, tmp_path):
    manager, call, _app = library_api
    folder = tmp_path / "extra"
    folder.mkdir()
    call("POST", "/api/library/folders", LibraryFolderBody(path=str(folder)))
    source = next(
        s for s in manager.catalog.sources() if s["path"] == os.path.normcase(str(folder))
    )
    assert source["recursive"] and source["advanced"]
    call(
        "PATCH",
        "/api/library/folders/{source_id}",
        source["id"],
        LibraryFolderUpdateBody(recursive=False, advanced=False),
    )
    changed = next(s for s in manager.catalog.sources() if s["id"] == source["id"])
    assert not changed["recursive"] and not changed["advanced"]
    recording = folder / "song.flac"
    recording.touch()
    entry = make_entry(recording)
    manager.catalog.put_entry(entry, points={"start": 0, "end": 180})
    manager.refresh()
    call("DELETE", "/api/library/folders/{source_id}", source["id"])
    assert recording.exists()
    assert manager.catalog.record_for_path(recording) is not None
    assert manager.entry_for_path(recording) is None
    with pytest.raises(HTTPException) as missing:
        call("GET", "/api/library/points", str(recording))
    assert missing.value.status_code == 404
    call("POST", "/api/library/rescan")
    assert manager.start_scan.call_args_list == [
        mock_call({source["id"]}),
        mock_call({source["id"]}),
        mock_call(override_tags=False),
    ]


@pytest.mark.parametrize("operation", ["remove", "narrow"])
@pytest.mark.parametrize("kind", ["bed", "liner"])
def test_folder_edit_reclassifies_overlapping_sources(library_api, monkeypatch, operation, kind):
    manager, call, _app = library_api
    catalog = manager.catalog
    parent = catalog.sources("music")[0]
    shallow_parent = manager.cfg.library.music_dir / "shallow"
    folder = shallow_parent / "source"
    nested = folder / "nested"
    nested.mkdir(parents=True)
    catalog.add_source(shallow_parent, "music", recursive=False)
    changing = catalog.add_source(folder, kind, analysis="basic")
    fallback = "bed" if kind == "liner" else "music"
    equal = catalog.add_source(folder, fallback, recursive=kind == "liner", analysis="basic")
    child = catalog.add_source(nested, fallback, recursive=False, analysis="basic")

    direct_path, nested_path = folder / "direct.flac", nested / "nested.flac"
    record_ids = {}
    for path in (direct_path, nested_path):
        path.write_bytes(path.name.encode())
        record_ids[path] = catalog.put_entry(make_entry(path), kind, {"start": 0, "end": 180})
        catalog.set_points(path, {"intro": 3.0})
    monkeypatch.setattr(
        "autodj.library.analyze_basic",
        lambda path, **_: (make_entry(path), {"start": 0, "end": 180}),
    )
    monkeypatch.setattr("autodj.intro_lift.measure_source_intro", lambda *_: 0.0)

    url = "/api/library/folders/{source_id}"
    scans = {parent["id"], child["id"]}
    if operation == "remove":
        call("DELETE", url, changing["id"])
        scans.add(equal["id"])
    else:
        call("PATCH", url, changing["id"], LibraryFolderUpdateBody(recursive=False))
        scans.add(changing["id"])
        if equal["recursive"]:
            scans.add(equal["id"])
    manager.start_scan.assert_called_once_with(scans)

    manager.scan(scans)
    for path, expected in (
        (direct_path, fallback if operation == "remove" else kind),
        (nested_path, fallback),
    ):
        record = catalog.record_for_path(path)
        assert (record["id"], record["kind"], record["points"]["intro"]) == (
            record_ids[path],
            expected,
            3.0,
        )


def test_folder_routes_check_beets_paths_off_event_loop(library_api, tmp_path, monkeypatch):
    import autodj.beets_paths as beets_paths

    _manager, call, _app = library_api
    checked = []

    def check_library(_cfg, _entries):
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        checked.append(True)
        return None

    monkeypatch.setattr(beets_paths, "check_library", check_library)
    folder = tmp_path / "off-loop"
    folder.mkdir()
    call("GET", "/api/library/folders")
    created = call("POST", "/api/library/folders", LibraryFolderBody(path=str(folder)))
    source = next(
        item for item in created["folders"] if item["path"] == os.path.normcase(str(folder))
    )
    call(
        "PATCH",
        "/api/library/folders/{source_id}",
        source["id"],
        LibraryFolderUpdateBody(recursive=False),
    )
    assert len(checked) == 3


def test_folder_update_reports_source_deleted_during_catalog_update(library_api, monkeypatch):
    manager, call, _app = library_api
    source = manager.catalog.sources("music")[0]
    monkeypatch.setattr(manager.catalog, "update_source", lambda *_args, **_kwargs: False)
    manager.start_scan.reset_mock()
    with pytest.raises(HTTPException) as missing:
        call(
            "PATCH",
            "/api/library/folders/{source_id}",
            source["id"],
            LibraryFolderUpdateBody(recursive=False),
        )
    assert missing.value.status_code == 404
    manager.start_scan.assert_not_called()


def test_rescan_passes_explicit_tag_override_option(library_api):
    manager, call, _app = library_api

    call("POST", "/api/library/rescan")
    call("POST", "/api/library/rescan", LibraryRescanBody(override_tags=True))

    assert manager.start_scan.call_args_list == [
        mock_call(override_tags=False),
        mock_call(override_tags=True),
    ]


def test_auto_rescan_routes_store_shared_interval(library_api):
    manager, call, _app = library_api
    assert call("GET", "/api/library/auto-rescan") == {"hours": 0, "minutes": 0}
    assert call("PUT", "/api/library/auto-rescan", LibraryAutoRescanBody(hours=1, minutes=30)) == {
        "hours": 1,
        "minutes": 30,
    }
    assert manager.catalog.get_setting("auto_rescan_minutes") == 90
    assert call("GET", "/api/library/auto-rescan") == {"hours": 1, "minutes": 30}
    assert call("PUT", "/api/library/auto-rescan", LibraryAutoRescanBody(hours=0, minutes=0)) == {
        "hours": 0,
        "minutes": 0,
    }
    assert manager.auto_rescan_minutes() == 0


@pytest.mark.parametrize("mode", ["basic", "audio", "similarity"])
def test_folder_analysis_policy_is_saved_and_recursive_edits_keep_it(library_api, mode):
    manager, call, _app = library_api
    source = manager.catalog.sources("music")[0]
    response = call(
        "PATCH",
        "/api/library/folders/{source_id}",
        source["id"],
        LibraryFolderUpdateBody(analysis=mode),
    )
    saved = next(s for s in response["folders"] if s["id"] == source["id"])
    assert saved["analysis"] == mode
    assert saved["advanced"] is (mode == "similarity")
    call(
        "PATCH",
        "/api/library/folders/{source_id}",
        source["id"],
        LibraryFolderUpdateBody(recursive=False),
    )
    assert manager.catalog.sources("music")[0]["analysis"] == mode
    assert isinstance(response["similarity_available"], bool)


def test_music_fade_route_persists_shared_threshold_and_rejects_invalid_json(library_api):
    manager, call, app = library_api
    assert call("GET", "/api/library/music-fade") == {"drop_db": 10}
    assert call("PUT", "/api/library/music-fade", LibraryMusicFadeBody(drop_db=17)) == {
        "drop_db": 17
    }
    assert manager.music_fade_drop_db() == 17
    assert manager.catalog.get_setting("music_fade_drop_db") == 17
    assert call("GET", "/api/library/music-fade") == {"drop_db": 17}
    origin = app.state.security_policy.effective_allowed_origins()[0]
    headers = {"host": urlsplit(origin).netloc, "origin": origin}
    for bad in (True, 0, 31, 1.5, "17"):
        response = TestClient(app).put(
            "/api/library/music-fade", json={"drop_db": bad}, headers=headers
        )
        assert response.status_code == 422, bad
    assert manager.music_fade_drop_db() == 17


def test_advanced_length_route_saves_the_cutoff(library_api):
    """#391: the page sets how long a song the advanced analysis takes; 0 takes all."""
    from autodj.server import LibraryAdvancedLengthBody

    manager, call, app = library_api
    assert call("GET", "/api/library/advanced-length") == {"minutes": 15}
    body = LibraryAdvancedLengthBody(minutes=0)
    assert call("PUT", "/api/library/advanced-length", body) == {"minutes": 0}
    assert manager.advanced_max_minutes() == 0
    assert call("GET", "/api/library/advanced-length") == {"minutes": 0}
    origin = app.state.security_policy.effective_allowed_origins()[0]
    headers = {"host": urlsplit(origin).netloc, "origin": origin}
    for bad in (-1, 601, 1.5, "15", True):
        response = TestClient(app).put(
            "/api/library/advanced-length", json={"minutes": bad}, headers=headers
        )
        assert response.status_code == 422, bad
    assert manager.advanced_max_minutes() == 0


def test_shared_time_format_does_not_override_station_timezone(library_api, monkeypatch):
    from autodj import timefmt

    manager, _call, _app = library_api
    monkeypatch.setattr(timefmt, "time_format", "24")
    manager.cfg.station.timezone = "UTC"
    manager.catalog.set_setting("station_timezone", "Pacific/Auckland")
    manager.catalog.set_setting("time_format", "12")
    _apply_time_settings(manager.cfg, manager)
    assert manager.cfg.station.timezone == "UTC"
    assert timefmt.time_format == "12"


def test_auto_rescan_rejects_interval_below_five_minutes(library_api):
    _manager, call, _app = library_api
    with pytest.raises(HTTPException) as invalid:
        call("PUT", "/api/library/auto-rescan", LibraryAutoRescanBody(hours=0, minutes=4))
    assert invalid.value.status_code == 400
    assert invalid.value.detail == "Use at least 5 minutes, or 0 to turn it off."


@pytest.mark.parametrize(
    "values",
    [
        {"hours": 169, "minutes": 0},
        {"hours": 0, "minutes": 60},
        {"hours": -1, "minutes": 0},
        {"hours": 0, "minutes": -1},
        {"hours": 0, "minutes": 5, "extra": True},
        {"hours": "5", "minutes": 0},
    ],
)
def test_auto_rescan_body_rejects_invalid_values(values):
    with pytest.raises(ValidationError):
        LibraryAutoRescanBody.model_validate(values)


def test_auto_rescan_http_validation(library_api):
    _manager, _call, app = library_api
    origin = app.state.security_policy.effective_allowed_origins()[0]
    response = TestClient(app).put(
        "/api/library/auto-rescan",
        json={"hours": "1", "minutes": 0},
        headers={"host": urlsplit(origin).netloc, "origin": origin},
    )
    assert response.status_code == 422


def test_points_validate_and_keep_manual_values_without_analysis(library_api, tmp_path):
    manager, call, _app = library_api
    music = manager.cfg.library.music_dir / "song.flac"
    music.touch()
    manager.catalog.put_entry(make_entry(music), points={"start": 0, "end": 180})
    manager.refresh()
    changed = call(
        "POST",
        "/api/library/points",
        SongPointsBody(path=str(music), points={"intro": 9, "outro": 170, "segue": 169.5}),
    )
    assert changed["point_sources"]["intro"] == "user"
    assert changed["points"]["segue"] == 169.5
    with pytest.raises(HTTPException) as invalid:
        call("POST", "/api/library/points", SongPointsBody(path=str(music), points={"end": 999}))
    assert invalid.value.status_code == 400

    assert manager.catalog.points(music)["end"] == 180
    manager.start_scan.assert_not_called()

    liners = tmp_path / "ids"
    liners.mkdir()
    call("POST", "/api/library/folders", LibraryFolderBody(path=str(liners), kind="liner"))
    assert not next(
        s for s in manager.catalog.sources("liner") if s["path"] == os.path.normcase(str(liners))
    )["advanced"]
    liner = liners / "jingle.flac"
    liner.touch()
    manager.catalog.put_entry(make_entry(liner), "liner", {"start": 0, "end": 8.8})
    manager.refresh()
    saved = call(
        "POST",
        "/api/library/points",
        SongPointsBody(path=str(liner), points={"overlap_start": 5.3, "segue": 5.5}),
    )
    assert saved["points"]["overlap_start"] == 5.3
    assert saved["points"]["segue"] == 5.5
    saved = call(
        "POST",
        "/api/library/points",
        SongPointsBody(path=str(liner), points={"overlap_start": -3}),
    )
    assert saved["points"]["overlap_start"] == -3
    assert manager.catalog.points(liner)["overlap_start"] == -3
    with pytest.raises(HTTPException) as invalid:
        call(
            "POST",
            "/api/library/points",
            SongPointsBody(path=str(liner), points={"overlap_start": -16}),
        )
    assert invalid.value.status_code == 400
    with pytest.raises(HTTPException) as invalid:
        call("POST", "/api/library/points", SongPointsBody(path=str(liner), points={"intro": 1}))
    assert invalid.value.status_code == 400


def test_unchanged_track_info_cues_save_after_display_rounding(library_api):
    """#237: Track info shows cues to 0.01 s, so a saved End can read past the length."""
    manager, call, _app = library_api
    music = manager.cfg.library.music_dir / "song.flac"
    music.touch()
    length = 213.4567
    stored = {"start": 1.2351, "intro": 12.3456, "outro": 200.0049, "segue": 205.555}
    manager.catalog.put_entry(
        dataclasses.replace(make_entry(music), length=length), points={**stored, "end": length}
    )
    manager.refresh()
    loaded = call("GET", "/api/library/points", str(music))["points"]
    # What the editor sends back after formatPointTime/parsePointTime.
    shown = {name: round(value, 2) for name, value in loaded.items() if value is not None}
    assert shown["end"] > length

    saved = call("POST", "/api/library/points", SongPointsBody(path=str(music), points=shown))

    assert saved["points"]["end"] == length
    for name, value in stored.items():
        assert abs(saved["points"][name] - value) <= 0.005
    with pytest.raises(HTTPException) as invalid:
        call(
            "POST",
            "/api/library/points",
            SongPointsBody(path=str(music), points={"end": round(length + 0.02, 2)}),
        )
    assert invalid.value.status_code == 400
    assert manager.catalog.points(music)["end"] == length


def test_track_points_reports_playback_and_analysis_state(library_api):
    manager, call, _app = library_api
    music = manager.cfg.library.music_dir / "song.flac"
    music.touch()
    manager.catalog.put_entry(make_entry(music))
    stat = music.stat()
    lufs = TARGET_LUFS["music"] - 2
    manager.catalog.set_loudness(
        music,
        {
            "version": PREPARATION_VERSION,
            "kind": "music",
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "lufs": lufs,
            "gain_db": 2,
        },
    )
    manager.refresh()

    record = call("GET", "/api/library/points", str(music))
    assert record["playable"]
    assert record["loudness_ready"]
    assert record["analysis"] == "pending"
    assert record["key_label"] == "--"

    set_vector(manager.catalog, music, np.zeros(FEATURE_DIM, dtype=np.float32))
    assert call("GET", "/api/library/points", str(music))["analysis"] == "ready"

    source = manager.catalog.sources("music")[0]
    manager.catalog.update_source(source["id"], recursive=True, advanced=False)
    assert call("GET", "/api/library/points", str(music))["analysis"] == "ready"

    other = manager.cfg.library.music_dir / "unindexed.flac"
    other.touch()
    manager.catalog.put_entry(make_entry(other))
    manager.refresh()
    assert call("GET", "/api/library/points", str(other))["analysis"] == "disabled"


def test_track_browse_empty_query_paginates_stably(library_api):
    manager, call, _app = library_api
    for name in ("Zebra", "Alpha", "Mango"):
        path = manager.cfg.library.music_dir / f"{name}.flac"
        path.touch()
        manager.catalog.put_entry(make_entry(path))
    manager.refresh()  # as the server's library tick does

    page = call("GET", "/api/library/tracks", offset=1, limit=1)
    assert page["total"] == 3
    assert page["offset"] == 1 and page["limit"] == 1
    assert [track["title"] for track in page["results"]] == ["Mango"]
    assert page["results"][0]["display_name"] == "Artist — Mango"


def test_track_browse_sorts_globally_and_most_played_uses_station_history(library_api):
    manager, call, _app = library_api
    paths = {}
    for title, artist in (("Zulu", "Beta"), ("Alpha", "Zeta"), ("Mango", "Alpha")):
        path = manager.cfg.library.music_dir / f"{title}.flac"
        path.touch()
        manager.catalog.put_entry(dataclasses.replace(make_entry(path, title=title), artist=artist))
        paths[title] = os.path.normcase(str(path))
    manager.catalog._db().execute(
        "UPDATE catalog_entries SET added_at=CASE title WHEN 'Zulu' THEN 10 "
        "WHEN 'Alpha' THEN 30 ELSE 20 END"
    )
    manager.catalog._db().commit()
    manager.refresh()

    assert [
        row["title"] for row in call("GET", "/api/library/tracks", sort="title", limit=2)["results"]
    ] == ["Alpha", "Mango"]
    assert [
        row["title"] for row in call("GET", "/api/library/tracks", sort="artist")["results"]
    ] == ["Mango", "Zulu", "Alpha"]
    assert [
        row["title"] for row in call("GET", "/api/library/tracks", sort="recently_added")["results"]
    ] == ["Alpha", "Mango", "Zulu"]

    ledger = manager.station_ledger("default")
    now = datetime.now(UTC).isoformat()
    ledger.store.write_history(
        [
            {
                "event_id": f"play-{n}",
                "path": paths[title],
                "title": title,
                "artist": "Artist",
                "duration": 180,
                "played_at": now,
                "kind": "song",
            }
            for n, title in enumerate(("Zulu", "Zulu", "Mango"))
        ],
        [],
    )
    assert [
        row["title"] for row in call("GET", "/api/library/tracks", sort="most_played")["results"]
    ] == ["Zulu", "Mango", "Alpha"]


def test_track_browse_source_respects_recursive_and_kind(library_api, tmp_path):
    manager, call, _app = library_api
    folder = tmp_path / "browse"
    nested = folder / "nested"
    nested.mkdir(parents=True)
    call("POST", "/api/library/folders", LibraryFolderBody(path=str(folder), recursive=False))
    source = next(
        s for s in manager.catalog.sources("music") if s["path"] == os.path.normcase(str(folder))
    )
    direct = folder / "direct.flac"
    child = nested / "child.flac"
    direct.touch()
    child.touch()
    manager.catalog.put_entry(make_entry(direct))
    manager.catalog.put_entry(make_entry(child))
    manager.refresh()

    listed = call("GET", "/api/library/tracks", source_id=source["id"])
    assert [track["path"] for track in listed["results"]] == [os.path.normcase(str(direct))]


def test_track_browse_finds_filename_and_lists_liners(library_api, tmp_path):
    manager, call, _app = library_api
    root = manager.cfg.library.music_dir / "liners"
    root.mkdir()
    call("POST", "/api/library/folders", LibraryFolderBody(path=str(root), kind="liner"))
    source = next(
        s for s in manager.catalog.sources("liner") if s["path"] == os.path.normcase(str(root))
    )
    liner = root / "PromoCode.flac"
    liner.touch()
    manager.catalog.put_entry(make_entry(liner, title="Promo"), kind="liner")
    manager.refresh()

    assert call("GET", "/api/library/tracks", q="code", kind="music")["total"] == 0
    results = call("GET", "/api/library/tracks", q="code", kind="liner", source_id=source["id"])
    assert [track["path"] for track in results["results"]] == [os.path.normcase(str(liner))]


def test_track_browse_rejects_unknown_source_and_invalid_kind(library_api):
    manager, call, app = library_api
    with pytest.raises(HTTPException) as missing:
        call("GET", "/api/library/tracks", source_id="missing")
    assert missing.value.status_code == 404
    music_source = manager.catalog.sources("music")[0]
    with pytest.raises(HTTPException) as mismatch:
        call("GET", "/api/library/tracks", kind="liner", source_id=music_source["id"])
    assert mismatch.value.status_code == 400

    origin = app.state.security_policy.effective_allowed_origins()[0]
    response = TestClient(app).get(
        "/api/library/tracks",
        params={"kind": "other"},
        headers={"host": urlsplit(origin).netloc, "origin": origin},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("kind", ["music", "liner", "bed"])
def test_cue_rescan_compares_then_applies_only_selected_points(library_api, monkeypatch, kind):
    from autodj import cue_rescan
    from autodj.server import CueRescanApplyBody, CueRescanBody

    manager, call, _app = library_api
    if kind == "liner":
        folder = manager.cfg.index.stations_dir / "default" / "liners" / "cue-rescan"
        folder.mkdir(parents=True)
        manager.catalog.add_source(folder, kind="liner")
    elif kind == "bed":
        folder = manager.cfg.library.music_dir / "beds"
        folder.mkdir()
        manager.catalog.add_source(folder, kind="bed")
    else:
        folder = manager.cfg.library.music_dir
    path = folder / "cue-test.flac"
    path.write_bytes(b"test audio")
    entry = make_entry(path)
    manager.catalog.put_entry(
        entry, kind=kind, points={"start": 0, "segue": 150, "end": 180}, point_source="user"
    )
    manager.refresh()
    before = manager.catalog.record_for_path(path)

    def analyze(*args, **kwargs):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        assert kwargs["kind"] == kind
        return entry, {"start": 0.1, "intro": 5, "outro": 179, "segue": 175, "end": 180}

    monkeypatch.setattr(cue_rescan, "analyze_basic", analyze)
    result = call("POST", "/api/library/points/rescan", CueRescanBody(path=str(path)))
    assert manager.catalog.record_for_path(path) == before
    assert ("intro" in result["points"]) == (kind != "liner")
    body = CueRescanApplyBody(path=str(path), token=result["token"], fields=["segue"])
    applied = call("POST", "/api/library/points/rescan/apply", body)
    assert applied["points"]["segue"] == 175
    assert applied["points"]["start"] == 0
    assert applied["point_sources"]["segue"] == "analysis"
    assert applied["point_sources"]["start"] == "user"
    assert applied["title"] == before["title"]
    with pytest.raises(HTTPException) as expired:
        call("POST", "/api/library/points/rescan/apply", body)
    assert expired.value.status_code == 409
    with pytest.raises(HTTPException) as station:
        call("POST", "/api/library/points/rescan", CueRescanBody(path=str(path), station="missing"))
    assert station.value.status_code == 404
    path.unlink()
    with pytest.raises(HTTPException) as missing:
        call("POST", "/api/library/points/rescan", CueRescanBody(path=str(path)))
    assert missing.value.status_code == 409
    assert manager.catalog.points(path)["segue"] == 175
