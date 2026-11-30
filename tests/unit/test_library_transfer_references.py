"""Moving folders previews station references without changing station data."""

import json
from types import SimpleNamespace

import pytest

from autodj.library_transfer_references import folder_transfer_warnings
from autodj.shows import ShowSpec, ShowStore, with_songs


def registry(tmp_path, *, saved="main", active="main", stopped=False, queue=(), play_next=None):
    paths = SimpleNamespace(slug="default", shows=tmp_path / "shows.json")
    cfg = SimpleNamespace(index=SimpleNamespace(library_id=active))
    view = SimpleNamespace(queue=queue, queued_next=play_next)
    current = SimpleNamespace(
        stopped=stopped,
        state="stopped",
        cfg=cfg,
        bridge=SimpleNamespace(_queue_view=lambda: view),
    )
    return (
        SimpleNamespace(
            paths=lambda: (paths,),
            configuration=lambda _slug: SimpleNamespace(station=SimpleNamespace(library_id=saved)),
            get=lambda _slug: current,
        ),
        paths,
        current,
    )


def save_show(path, songs):
    store = ShowStore(path)
    key, _show = store.add(ShowSpec(name="Evening", source="category", category="all"))
    store.update(key, lambda show: with_songs(show, [str(song) for song in songs]))


def test_preview_identifies_queued_next_and_saved_show_items_without_writes(tmp_path):
    song, unrelated = tmp_path / "song.flac", tmp_path / "other.flac"
    stations, paths, _current = registry(
        tmp_path,
        queue=[SimpleNamespace(path=unrelated), SimpleNamespace(path=song)],
        play_next=SimpleNamespace(path=song),
    )
    save_show(paths.shows, [song, unrelated])
    before = paths.shows.read_bytes()
    warnings = folder_transfer_warnings(stations, "main", [song])
    assert warnings == [
        f"Station default, queued item: {song}",
        f"Station default, queued item: {song}",
        f"Station default, saved show Evening: {song}",
    ]
    assert paths.shows.read_bytes() == before


@pytest.mark.parametrize("stopped", [False, True])
def test_saved_binding_includes_shows_but_does_not_borrow_another_live_queue(tmp_path, stopped):
    song = tmp_path / "song.flac"
    stations, paths, current = registry(
        tmp_path,
        saved="main",
        active="other",
        stopped=stopped,
        queue=[SimpleNamespace(path=song)],
    )
    save_show(paths.shows, [song])
    current.bridge._queue_view = lambda: pytest.fail("The source does not own this queue")
    assert folder_transfer_warnings(stations, "main", [song]) == [
        f"Station default, saved show Evening: {song}"
    ]


def test_running_source_still_warns_after_saved_binding_changes(tmp_path):
    song = tmp_path / "song.flac"
    stations, paths, _current = registry(
        tmp_path,
        saved="other",
        active="main",
        queue=[SimpleNamespace(path=song)],
    )
    save_show(paths.shows, [song])
    assert len(folder_transfer_warnings(stations, "main", [song])) == 2


def test_unrelated_station_and_retained_paths_do_not_produce_warnings(tmp_path):
    song = tmp_path / "song.flac"
    stations, paths, _current = registry(tmp_path, saved="other", active="other")
    paths.shows.write_bytes(b"invalid JSON")
    assert folder_transfer_warnings(stations, "main", [song]) == []
    assert folder_transfer_warnings(stations, "other", []) == []


@pytest.mark.parametrize(
    "raw",
    [b"invalid JSON", json.dumps({"schema_version": 1, "shows": {"bad": {}}}).encode()],
)
def test_invalid_relevant_saved_shows_block_preview_without_repair(tmp_path, raw):
    stations, paths, _current = registry(tmp_path, stopped=True)
    paths.shows.write_bytes(raw)
    with pytest.raises(ValueError, match="saved shows"):
        folder_transfer_warnings(stations, "main", [tmp_path / "song.flac"])
    assert paths.shows.read_bytes() == raw
    assert list(tmp_path.iterdir()) == [paths.shows]


def test_stopping_source_station_blocks_incomplete_queue_check(tmp_path):
    stations, _paths, current = registry(tmp_path, stopped=True)
    current.state = "stopping"
    with pytest.raises(ValueError, match="is stopping"):
        folder_transfer_warnings(stations, "main", [tmp_path / "song.flac"])
