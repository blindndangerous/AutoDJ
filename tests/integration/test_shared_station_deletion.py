"""Deleting a station cannot remove audio transferred into another catalog."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from autodj._bridge import PlayerBridge
from autodj.config import _build_station
from autodj.indexer import file_fingerprint
from autodj.stations import ExtraStation, StationPaths
from tests._server import create_app
from tests.integration._helpers import _make_player_mock
from tests.unit.test_library import make_entry
from tests.unit.test_library_runtime import libraries as libraries


@pytest.fixture
def shared_station(libraries):
    source = libraries.get("main")
    source.cfg.server.allowed_hosts = ["testserver"]
    source.cfg.server.allowed_origins = ["http://testserver"]
    spec = replace(_build_station("nightowl", {}, source.cfg), defined_in="web")
    source.cfg.stations = (spec,)
    paths = StationPaths.for_station(spec.cfg, "nightowl")
    paths.liners.mkdir(parents=True)
    song = paths.liners / "drops" / "drop.flac"
    song.parent.mkdir()
    song.write_bytes(b"shared liner recording")
    folder = source.library.catalog.add_source(paths.liners, kind="liner", analysis="basic")
    size, fingerprint = file_fingerprint(song)
    source.library.catalog.put_entry(
        replace(make_entry(song), size=size, fingerprint=fingerprint), kind="liner"
    )
    player = _make_player_mock()
    player._cfg = source.cfg
    bridge = PlayerBridge(player=player, sim=source.sim, library=source.library)
    extra = ExtraStation(
        slug="nightowl",
        name="Night Owl",
        autostart=False,
        archived=True,
        paths=paths,
        preset="included",
        build=lambda _registry: None,
    )
    client = TestClient(create_app(bridge, libraries=libraries, extra_stations=(extra,)))
    return client, folder, song


@pytest.mark.parametrize("operation", ["copy", "move"])
@pytest.mark.parametrize("delete_voice", [False, True])
@pytest.mark.parametrize("nested", [False, True])
def test_transferred_station_audio_blocks_preview_and_both_delete_choices(
    libraries, shared_station, operation, delete_voice, nested
):
    """ADR-0005-08: shared catalog sources block either station deletion choice."""
    client, folder, song = shared_station
    body = {"destination_id": "other", "operation": operation}
    endpoint = f"/api/libraries/main/folders/{folder['id']}/transfer"
    preview = client.post(endpoint + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    response = client.post(
        endpoint, json={**body, "preview_token": preview.json()["preview_token"]}
    )
    assert response.status_code == 200, response.text
    target = libraries.get("other").library.catalog
    if nested:
        registration = next(item for item in target.sources() if item["path"] == folder["path"])
        target.remove_source(registration["id"])
        target.add_source(song.parent, kind="liner", analysis="basic")
    preview = client.get("/api/stations/nightowl/delete-preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["can_delete"] is False
    assert "Other" in preview.json()["conflicts"][0]
    assert (
        str(song.parent if nested else song.parent.parent).lower()
        in preview.json()["conflicts"][0].lower()
    )
    before = target.sources()
    response = client.request(
        "DELETE",
        "/api/stations/nightowl",
        json={
            "confirmation": "DELETE",
            "delete_voice_recordings": delete_voice,
        },
    )
    assert response.status_code == 409, response.text
    assert "Other" in response.json()["detail"]
    assert song.read_bytes() == b"shared liner recording"
    assert target.sources() == before
    assert "nightowl" in client.app.state.stations.slugs()


def test_confirmation_rechecks_library_sources_after_preview(libraries, shared_station):
    client, _folder, song = shared_station
    preview = client.get("/api/stations/nightowl/delete-preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["can_delete"] is True
    libraries.get("other").library.catalog.add_source(song.parent, kind="liner")
    response = client.request(
        "DELETE",
        "/api/stations/nightowl",
        json={
            "confirmation": "DELETE",
            "delete_voice_recordings": True,
        },
    )
    assert response.status_code == 409, response.text
    assert song.exists()


def test_deletion_checks_a_library_duplicated_after_the_initial_owner_snapshot(
    libraries, shared_station, monkeypatch
):
    """ADR-0005-08: quarantine rechecks the durable library inventory."""
    client, _folder, song = shared_station
    source = libraries.get("main").library
    original = source.drop_station_ledger

    def duplicate_then_drop(slug):
        libraries.duplicate("main", "new-copy", "New copy")
        original(slug)

    monkeypatch.setattr(source, "drop_station_ledger", duplicate_then_drop)
    response = client.request(
        "DELETE",
        "/api/stations/nightowl",
        json={
            "confirmation": "DELETE",
            "delete_voice_recordings": True,
        },
    )
    assert response.status_code == 409, response.text
    assert "New copy" in response.json()["detail"]
    assert song.read_bytes() == b"shared liner recording"


def test_default_delete_preview_refuses_before_inspecting_catalogs(
    libraries, shared_station, monkeypatch
):
    client, _folder, _song = shared_station

    def unexpected_catalog_read(*_args):
        raise AssertionError("The default station is protected before inspecting sources")

    monkeypatch.setattr(libraries.get("main").library.catalog, "sources", unexpected_catalog_read)
    response = client.get("/api/stations/default/delete-preview")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "can_delete": False,
        "conflicts": ["The default station cannot be deleted."],
    }


def test_preview_checks_a_published_library_before_its_runtime_was_opened(
    libraries, shared_station
):
    client, _folder, _song = shared_station
    libraries.duplicate("main", "unopened", "Unopened copy")
    assert "unopened" not in {item.cfg.index.library_id for item in libraries.all()}
    response = client.get("/api/stations/nightowl/delete-preview")
    assert response.status_code == 200, response.text
    assert response.json()["can_delete"] is False
    assert any("Unopened copy" in item for item in response.json()["conflicts"])


def test_preview_returns_not_found_if_station_disappears_during_inspection(
    libraries, shared_station, monkeypatch
):
    client, _folder, _song = shared_station
    catalog = libraries.get("main").library.catalog
    original_sources = catalog.sources

    def remove_station_then_read(*args):
        client.app.state.stations._extras.pop("nightowl", None)
        return original_sources(*args)

    monkeypatch.setattr(catalog, "sources", remove_station_then_read)
    response = client.get("/api/stations/nightowl/delete-preview")
    assert response.status_code == 404, response.text
