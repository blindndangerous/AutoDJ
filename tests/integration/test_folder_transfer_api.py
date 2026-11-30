"""Folder transfers go through the paired library API and update its live views."""

from dataclasses import replace

import pytest

from autodj.indexer import file_fingerprint
from autodj.shows import ShowSpec, ShowStore, with_songs
from autodj.stations import StationPaths
from tests.integration.test_library_duplication_api import client as client
from tests.unit.test_library import make_entry
from tests.unit.test_library_runtime import libraries as libraries


@pytest.fixture
def folder(libraries):
    source = libraries.get("main").library
    path = source.cfg.library.music_dir / "broadcast.flac"
    path.write_bytes(b"example recording")
    size, fingerprint = file_fingerprint(path)
    folder = source.catalog.add_source(path.parent)
    source.catalog.put_entry(replace(make_entry(path), size=size, fingerprint=fingerprint))
    source.refresh()
    return f"/api/libraries/main/folders/{folder['id']}/transfer", path


def test_folder_move_requires_its_own_preview_and_refreshes_both_libraries(
    client, libraries, folder
):
    """ADR-0023-10: the confirmed operation controls which catalog changes."""
    url, song = folder
    copy = {"destination_id": "other", "operation": "copy"}
    move = {**copy, "operation": "move"}
    source = libraries.get("main").library
    destination = libraries.get("other").library
    preview = client.post(url + "/preview", json=copy)
    assert preview.status_code == 200, preview.text
    token = preview.json()["preview_token"]
    assert preview.json()["new_count"] == 1
    assert destination.entry_for_path(song) is None
    assert client.post(url, json={**move, "preview_token": token}).status_code == 409
    assert source.entry_for_path(song) is not None
    preview = client.post(url + "/preview", json=move)
    assert preview.status_code == 200, preview.text
    store = ShowStore(StationPaths.default(libraries.root).shows)
    key, _ = store.add(ShowSpec(name="Evening", source="category", category="all"))
    store.update(key, lambda show: with_songs(show, [str(song)]))
    assert (
        client.post(
            url, json={**move, "preview_token": preview.json()["preview_token"]}
        ).status_code
        == 409
    )
    preview = client.post(url + "/preview", json=move)
    assert any("Evening" in warning for warning in preview.json()["station_warnings"])
    response = client.post(url, json={**move, "preview_token": preview.json()["preview_token"]})
    assert response.status_code == 200, response.text
    assert destination.entry_for_path(song) is not None
    assert source.entry_for_path(song) is None
    assert song.read_bytes() == b"example recording"


def test_folder_transfer_rejects_missing_selection_and_busy_destination(client, libraries, folder):
    url, song = folder
    copy = {"destination_id": "other", "operation": "copy"}
    assert client.post(url + "/preview", json={**copy, "destination_id": "main"}).status_code == 400
    assert (
        client.post(url + "/preview", json={**copy, "destination_id": "absent"}).status_code == 404
    )
    assert client.post(url, json=copy).status_code == 422
    destination = libraries.get("other").library
    token = client.post(url + "/preview", json=copy).json()["preview_token"]
    with destination.exclusive_catalog_change():
        assert client.post(url, json={**copy, "preview_token": token}).status_code == 409
    assert destination.entry_for_path(song) is None
