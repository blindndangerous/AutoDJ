"""Folder transfers preserve library edits and survive partial failures."""

from dataclasses import replace

import numpy as np
import pytest

from autodj.audio_analysis import ANALYSIS_VERSION, AudioAnalysis
from autodj.dj_meta import DjMeta
from autodj.indexer import FEATURE_DIM, file_fingerprint
from autodj.library_registry import LibraryConflict
from autodj.library_transfer import preview_folder, transfer_folder
from tests.unit._catalog_vectors import set_vector
from tests.unit.test_library import make_entry
from tests.unit.test_library_duplicate import _close, _pool


@pytest.fixture
def libraries(tmp_path):
    pool = _pool(tmp_path)
    pool.registry.create("target", "Target")
    try:
        yield pool.get("main").library, pool.get("target").library
    finally:
        _close(pool)


def add_song(source, *, kind="music"):
    song = source.cfg.library.music_dir / "song.flac"
    song.write_bytes(b"audio bytes")
    size, fingerprint = file_fingerprint(song)
    folder = source.catalog.add_source(song.parent, kind=kind)
    source.catalog.put_entry(
        replace(make_entry(song, title="Custom title"), size=size, fingerprint=fingerprint),
        kind=kind,
        points={"intro": 3},
        point_source="user",
    )
    return folder, song


def test_transfer_copies_valid_analysis_and_keeps_catalogs_independent(libraries):
    source, destination = libraries
    folder, song = add_song(source)
    set_vector(source.catalog, song, np.full(FEATURE_DIM, 0.25, dtype=np.float32))
    size, fingerprint = file_fingerprint(song)
    analysis = AudioAnalysis(
        version=ANALYSIS_VERSION,
        features=[0.1] * 16,
        energy=0.1,
        key=1,
        mode=1,
        bpm=120,
        tempo_confidence=0.8,
    )
    assert source.catalog.store_audio_analysis(song, size, fingerprint, analysis)
    source._dj_cache().set(str(song), DjMeta(analysed=True, beats=[0.5, 1.0]))
    preview = preview_folder(source, destination, folder["id"])
    assert preview["new_count"] == 1
    assert preview["can_apply"]
    result = transfer_folder(
        source, destination, folder["id"], expected_revision=preview["revision"]
    )
    assert result["copied_count"] == 1
    assert not result["source_removed"]
    assert destination.catalog.has_vector(song)
    assert destination.catalog.get_audio_analysis(song) == analysis.model_dump(mode="json")
    assert destination._dj_cache().get(str(song)).beats == [0.5, 1.0]
    destination.catalog.set_points(song, {"intro": 9}, source="user")
    assert source.catalog.points(song)["intro"] == 3
    assert destination.catalog.points(song)["intro"] == 9
    assert song.read_bytes() == b"audio bytes"


@pytest.mark.parametrize("obsolete", [False, True])
def test_move_keeps_valid_destination_analysis_and_repairs_obsolete_cache(libraries, obsolete):
    """ADR-0023-12."""
    source, destination = libraries
    folder, song = add_song(source)
    analysis = AudioAnalysis(
        version=ANALYSIS_VERSION,
        features=[0.1] * 16,
        energy=0.1,
        key=1,
        mode=1,
        bpm=120,
        tempo_confidence=0.8,
    )
    identity = file_fingerprint(song)
    assert source.catalog.store_audio_analysis(song, *identity, analysis)
    preview = preview_folder(source, destination, folder["id"])
    transfer_folder(source, destination, folder["id"], expected_revision=preview["revision"])
    alternate = analysis.model_copy(update={"bpm": 90})
    assert destination.catalog.store_audio_analysis(song, *identity, alternate)
    if obsolete:
        db = destination.catalog._db()
        db.execute("UPDATE catalog_audio_analysis SET version='obsolete'")
        db.commit()
    destination.catalog.set_points(song, {"intro": 9}, source="user")
    preview = preview_folder(source, destination, folder["id"])
    transfer_folder(
        source, destination, folder["id"], move=True, expected_revision=preview["revision"]
    )
    expected = analysis if obsolete else alternate
    assert destination.catalog.get_audio_analysis(song) == expected.model_dump(mode="json")
    assert destination.catalog.points(song)["intro"] == 9


def test_move_preserves_existing_destination_edits_and_overlapping_sources(libraries):
    source, destination = libraries
    folder, song = add_song(source, kind="liner")
    overlap = source.catalog.add_source(song.parent.parent, kind="liner")
    preview = preview_folder(source, destination, folder["id"])
    assert preview["paths"] == []
    transfer_folder(source, destination, folder["id"], expected_revision=preview["revision"])
    destination.catalog.set_points(song, {"start": 2}, source="user")
    preview = preview_folder(source, destination, folder["id"])
    assert preview["existing_count"] == 1
    transfer_folder(
        source, destination, folder["id"], move=True, expected_revision=preview["revision"]
    )
    assert destination.catalog.points(song)["start"] == 2
    assert destination.catalog.sources()[0]["kind"] == "liner"
    source_ids = {item["id"] for item in source.catalog.sources()}
    assert folder["id"] not in source_ids
    assert overlap["id"] in source_ids


def test_existing_tracks_gain_missing_analysis_without_replacing_edits(libraries):
    source, destination = libraries
    folder, song = add_song(source)
    entry = source.catalog.entry_for_path(song)
    assert entry is not None
    destination.catalog.put_entry(entry, points={"intro": 10}, point_source="user")
    set_vector(source.catalog, song, np.full(FEATURE_DIM, 0.5, dtype=np.float32))
    preview = preview_folder(source, destination, folder["id"])
    assert preview["existing_count"] == 1
    assert preview["preserved"]
    transfer_folder(source, destination, folder["id"], expected_revision=preview["revision"])
    assert destination.catalog.has_vector(song)
    assert destination.catalog.points(song)["intro"] == 10


def test_changed_preview_and_file_identity_keep_source(libraries):
    source, destination = libraries
    folder, song = add_song(source)
    preview = preview_folder(source, destination, folder["id"])
    source.catalog.set_points(song, {"intro": 4}, source="user")
    with pytest.raises(LibraryConflict, match="changed"):
        transfer_folder(
            source, destination, folder["id"], move=True, expected_revision=preview["revision"]
        )
    song.write_bytes(b"different audio bytes")
    preview = preview_folder(source, destination, folder["id"])
    assert not preview["can_apply"]
    with pytest.raises(LibraryConflict, match="conflicts"):
        transfer_folder(
            source, destination, folder["id"], move=True, expected_revision=preview["revision"]
        )
    assert source.catalog.sources()
    assert destination.catalog.sources() == []


def test_preview_blocks_destination_type_policy_and_missing_conflicts(libraries):
    source, destination = libraries
    folder, song = add_song(source)
    destination.catalog.add_source(song.parent, kind="music", recursive=False)
    assert any(
        "scan settings" in item
        for item in preview_folder(source, destination, folder["id"])["conflicts"]
    )
    destination.catalog.update_source(destination.catalog.sources()[0]["id"], recursive=True)
    entry = source.catalog.entry_for_path(song)
    assert entry is not None
    entry_id = destination.catalog.put_entry(entry)
    destination.catalog._db().execute("INSERT INTO catalog_gone VALUES (?)", (entry_id,))
    destination.catalog._db().commit()
    assert any(
        "marked missing" in item
        for item in preview_folder(source, destination, folder["id"])["conflicts"]
    )


def test_failed_destination_verification_keeps_source_and_retry_preserves_edits(
    libraries, monkeypatch
):
    source, destination = libraries
    folder, song = add_song(source)
    preview = preview_folder(source, destination, folder["id"])
    with monkeypatch.context() as patch:
        patch.setattr(destination.catalog, "record_for_path", lambda _path: None)
        with pytest.raises(OSError, match="verify"):
            transfer_folder(
                source, destination, folder["id"], move=True, expected_revision=preview["revision"]
            )
    assert source.catalog.sources()
    assert destination.catalog.record_for_path(song)
    destination.catalog.set_points(song, {"intro": 8}, source="user")
    preview = preview_folder(source, destination, folder["id"])
    transfer_folder(
        source, destination, folder["id"], move=True, expected_revision=preview["revision"]
    )
    assert folder["id"] not in {item["id"] for item in source.catalog.sources()}
    assert destination.catalog.points(song)["intro"] == 8


def test_move_requires_durable_destination_dj_analysis(libraries, monkeypatch):
    source, destination = libraries
    folder, song = add_song(source)
    source._dj_cache().set(str(song), DjMeta(analysed=True, beats=[0.5, 1]))
    preview = preview_folder(source, destination, folder["id"])

    def fail_copy(*_args):
        raise OSError("DJ disk failure")

    with monkeypatch.context() as patch:
        patch.setattr(destination._dj_cache(), "copy_if_absent", fail_copy)
        with pytest.raises(OSError, match="DJ disk failure"):
            transfer_folder(
                source, destination, folder["id"], move=True, expected_revision=preview["revision"]
            )
    assert folder["id"] in {item["id"] for item in source.catalog.sources()}
    assert destination.catalog.record_for_path(song)
    preview = preview_folder(source, destination, folder["id"])
    transfer_folder(
        source, destination, folder["id"], move=True, expected_revision=preview["revision"]
    )
    assert folder["id"] not in {item["id"] for item in source.catalog.sources()}
    cache = destination._dj_cache()
    with cache._lock:
        row = cache._conn.execute(
            "SELECT beats FROM dj_meta WHERE path=?", (cache._key(str(song)),)
        ).fetchone()
    assert row[0] == "[0.5, 1.0]"


def test_imported_dj_analysis_preserves_and_persists_queued_destination_edit(libraries):
    source, destination = libraries
    _, song = add_song(source)
    cache = destination._dj_cache()
    local = DjMeta(analysed=True, intro_end_s=8, beats=[1, 2])
    cache.set(str(song), local)
    assert not cache.copy_if_absent(str(song), DjMeta(analysed=True, beats=[0.5, 1]))
    assert cache.get(str(song)) == local
    with cache._lock:
        row = cache._conn.execute(
            "SELECT intro_end_s FROM dj_meta WHERE path=?", (cache._key(str(song)),)
        ).fetchone()
    assert row[0] == 8
