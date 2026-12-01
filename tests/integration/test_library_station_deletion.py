"""Station deletion preserves music ownership across named libraries."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from autodj._bridge import PlayerBridge
from autodj.catalog import LibraryCatalog
from autodj.stations import StationPaths
from tests._server import create_app
from tests.integration._helpers import _make_player_mock
from tests.unit.test_library import make_entry
from tests.unit.test_library_runtime import libraries as libraries


@pytest.fixture(autouse=True)
def browser_origin(libraries):
    libraries.root.server.allowed_hosts = ["testserver"]
    libraries.root.server.allowed_origins = ["http://testserver"]


def _client(libraries):
    main = libraries.get("main")
    main.cfg.config_path.parent.mkdir(parents=True, exist_ok=True)
    main.cfg.config_path.write_text(
        "[index]\n"
        f"index_dir = {json.dumps(str(main.cfg.index.index_dir))}\n"
        "[library]\n"
        f"music_dir = {json.dumps(str(main.cfg.library.music_dir))}\n",
        encoding="utf-8",
    )
    player = _make_player_mock()
    player._cfg = main.cfg
    bridge = PlayerBridge(player=player, sim=main.sim, library=main.library)
    return TestClient(create_app(bridge, libraries=libraries))


def _create_archived_station(client, slug="nightowl"):
    created = client.post(
        "/api/stations", json={"slug": slug, "name": "Night Owl", "source": "default"}
    )
    assert created.status_code == 201, created.text
    archived = client.post(f"/api/stations/{slug}/archive")
    assert archived.status_code == 200, archived.text


def _delete(client, slug="nightowl"):
    return client.request("DELETE", f"/api/stations/{slug}", json={"confirmation": "DELETE"})


def test_archived_station_deletion_waits_for_shared_liner_release_and_preserves_music(libraries):
    client = _client(libraries)
    _create_archived_station(client)
    paths = StationPaths.for_station(libraries.root, "nightowl")
    paths.liners.mkdir(parents=True, exist_ok=True)

    song = libraries.root.library.music_dir / "shared-song.flac"
    song.parent.mkdir(parents=True, exist_ok=True)
    song.write_bytes(b"music remains owned by each catalog")
    for library_id in ("main", "other"):
        manager = libraries.get(library_id).library
        manager.catalog.add_source(song.parent)
        manager.catalog.put_entry(make_entry(song, title=f"{library_id} song"))
        manager.catalog.set_points(song, {"intro": 4.0})
    main = libraries.get("main").library.catalog
    other = libraries.get("other").library.catalog
    main.add_source(paths.liners, kind="liner", recursive=False)
    shared = other.add_source(paths.liners, kind="liner", recursive=False)

    refused = _delete(client)
    assert refused.status_code == 409, refused.text
    assert "Other" in refused.json()["detail"]
    assert shared["path"] in refused.json()["detail"]
    assert paths.liners.is_dir()
    assert other.remove_source(shared["id"])

    response = _delete(client)
    assert response.status_code == 200, response.text
    assert response.json()["cleanup_pending"] is False
    assert song.read_bytes() == b"music remains owned by each catalog"
    for library_id in ("main", "other"):
        catalog = libraries.get(library_id).library.catalog
        assert catalog.entry_for_path(song).title == f"{library_id} song"
        assert catalog.points(song)["intro"] == 4.0
        assert not any(source["path"] == shared["path"] for source in catalog.sources("liner"))


def test_music_source_in_secondary_library_blocks_overlapping_station_delete(libraries):
    client = _client(libraries)
    _create_archived_station(client)
    paths = StationPaths.for_station(libraries.root, "nightowl")
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    (paths.state_dir / "owned-state.txt").write_text("keep", encoding="utf-8")
    protected = libraries.get("other").library.catalog.add_source(paths.state_dir, kind="music")

    response = _delete(client)
    assert response.status_code == 409, response.text
    assert "Other" in response.json()["detail"]
    assert protected["path"] in response.json()["detail"]
    assert (paths.state_dir / "owned-state.txt").read_text(encoding="utf-8") == "keep"


def test_busy_secondary_scan_blocks_delete_and_releases_main_scan_lock(libraries):
    client = _client(libraries)
    _create_archived_station(client)
    main_lock = libraries.get("main").library._scan_lock
    secondary_lock = libraries.get("other").library._scan_lock
    assert secondary_lock.acquire(blocking=False)
    try:
        response = _delete(client)
        assert response.status_code == 409, response.text
        assert "scans must finish" in response.json()["detail"].lower()
        assert main_lock.acquire(blocking=False), "the earlier library scan lock leaked"
        main_lock.release()
    finally:
        secondary_lock.release()


@pytest.mark.parametrize("phase", ["inspection", "purge"])
@pytest.mark.parametrize("delete_voice", [False, True])
def test_station_deletion_keeps_cue_reads_available_while_source_edits_wait(
    libraries, monkeypatch, phase, delete_voice
):
    """ADR-0005-09: station filesystem work excludes source edits and allows cue reads."""
    from autodj import station_deletion

    client = _client(libraries)
    _create_archived_station(client)
    paths = StationPaths.for_station(libraries.root, "nightowl")
    paths.liners.mkdir(parents=True, exist_ok=True)
    (paths.liners / "drop.wav").write_bytes(b"station audio")
    music = libraries.root.library.music_dir / "live.flac"
    music.write_bytes(b"shared music")
    catalog = libraries.get("other").library.catalog
    catalog.put_entry(make_entry(music))
    catalog.set_points(music, {"intro": 4.0})
    entered, release, registering = Event(), Event(), Event()
    inspect_tree = station_deletion._plain_tree
    purge_tree = station_deletion.shutil.rmtree

    def hold():
        entered.set()
        assert release.wait(10), "deletion filesystem work was not released"

    def inspect(path):
        if phase == "inspection" and path == paths.state_dir:
            hold()
        return inspect_tree(path)

    def purge(path):
        if phase == "purge":
            hold()
        return purge_tree(path)

    def delete():
        return client.request(
            "DELETE",
            "/api/stations/nightowl",
            json={"confirmation": "DELETE", "delete_voice_recordings": delete_voice},
        )

    monkeypatch.setattr(station_deletion, "_plain_tree", inspect)
    monkeypatch.setattr(station_deletion.shutil, "rmtree", purge)
    # Another catalog instance represents a concurrent CLI/source registration.
    with LibraryCatalog(catalog.path) as writer, ThreadPoolExecutor(max_workers=3) as executor:

        def register():
            registering.set()
            return writer.add_source(paths.liners, kind="liner")

        deleting = executor.submit(delete)
        try:
            assert entered.wait(8), "deletion did not reach the filesystem check"
            adding = executor.submit(register)
            assert registering.wait(2)
            assert executor.submit(catalog.points, music).result(timeout=2)["intro"] == 4.0
            assert not adding.done(), "a new shared source was registered during deletion"
        finally:
            release.set()
        response = deleting.result(timeout=10)
        assert response.status_code == 200, response.text
        with pytest.raises(ValueError, match="source directory does not exist"):
            adding.result(timeout=2)
    assert not paths.state_dir.exists()
