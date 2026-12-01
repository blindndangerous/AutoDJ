"""Slow folder-transfer file checks leave live cue reads available."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from autodj import library_transfer
from autodj.library_registry import LibraryConflict
from tests.unit.test_library_duplicate import _close, _pool
from tests.unit.test_library_transfer import add_song


@pytest.fixture
def libraries(tmp_path):
    pool = _pool(tmp_path)
    pool.registry.create("target", "Target")
    try:
        yield pool.get("main").library, pool.get("target").library
    finally:
        _close(pool)


@pytest.mark.parametrize("blocked_check", [1, 2])
def test_confirmation_file_checks_leave_cue_reads_available(libraries, monkeypatch, blocked_check):
    """ADR-0023-11."""
    source, destination = libraries
    folder, song = add_song(source)
    preview = library_transfer.preview_folder(source, destination, folder["id"])
    fingerprint = library_transfer.file_fingerprint
    started = threading.Event()
    release = threading.Event()
    calls = 0

    def slow_fingerprint(path):
        nonlocal calls
        calls += 1
        if calls == blocked_check:
            started.set()
            assert release.wait(10), "test did not release the filesystem check"
        return fingerprint(path)

    monkeypatch.setattr(library_transfer, "file_fingerprint", slow_fingerprint)
    with ThreadPoolExecutor(max_workers=2) as executor:
        transfer = executor.submit(
            library_transfer.transfer_folder,
            source,
            destination,
            folder["id"],
            move=True,
            expected_revision=preview["revision"],
        )
        try:
            assert started.wait(10), "confirmation did not reach the filesystem check"
            cues = executor.submit(source.catalog.points, song)
            assert cues.result(timeout=2)["intro"] == 3
            executor.submit(destination.catalog.points, song).result(timeout=2)
        finally:
            release.set()
        assert transfer.result(timeout=10)["source_removed"]


@pytest.mark.parametrize("changed_library", ["source", "destination"])
def test_changes_during_final_file_check_keep_source_registered(
    libraries, monkeypatch, changed_library
):
    """ADR-0023-11."""
    source, destination = libraries
    folder, song = add_song(source)
    preview = library_transfer.preview_folder(source, destination, folder["id"])
    fingerprint = library_transfer.file_fingerprint
    started = threading.Event()
    release = threading.Event()
    calls = 0

    def slow_final_fingerprint(path):
        nonlocal calls
        calls += 1
        if calls == 2:
            started.set()
            assert release.wait(10), "test did not release the final filesystem check"
        return fingerprint(path)

    monkeypatch.setattr(library_transfer, "file_fingerprint", slow_final_fingerprint)
    with ThreadPoolExecutor(max_workers=2) as executor:
        transfer = executor.submit(
            library_transfer.transfer_folder,
            source,
            destination,
            folder["id"],
            move=True,
            expected_revision=preview["revision"],
        )
        try:
            assert started.wait(10)
            owner = source if changed_library == "source" else destination
            edit = executor.submit(owner.catalog.set_points, song, {"intro": 9}, source="user")
            edit.result(timeout=2)
        finally:
            release.set()
        with pytest.raises(LibraryConflict, match="changed during transfer"):
            transfer.result(timeout=10)
    assert folder["id"] in {item["id"] for item in source.catalog.sources()}
    assert owner.catalog.points(song)["intro"] == 9
