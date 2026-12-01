"""Transfer registered folders while preserving independent catalog ownership."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager

from autodj.catalog import _under
from autodj.indexer import FEATURE_DIM, file_fingerprint
from autodj.library import LibraryManager
from autodj.library_registry import LibraryConflict


@contextmanager
def _catalogs(source: LibraryManager, destination: LibraryManager) -> Iterator[None]:
    catalogs = sorted((source.catalog, destination.catalog), key=lambda item: str(item.path))
    if catalogs[0].path.resolve() == catalogs[1].path.resolve():
        raise ValueError("Choose a different destination library.")
    with ExitStack() as stack:
        for catalog in catalogs:
            stack.enter_context(catalog._source_lock)
        for catalog in catalogs:
            stack.enter_context(catalog._lock)
        try:
            for catalog in catalogs:
                catalog._db().execute("BEGIN IMMEDIATE")
            yield
        finally:
            for catalog in catalogs:
                catalog._db().rollback()


def _sources(database: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in database.execute("SELECT * FROM catalog_sources ORDER BY path")]


def _snapshot(
    origin: sqlite3.Connection,
    target: sqlite3.Connection,
    source_id: str,
    *,
    identities: dict[str, tuple[int, str]] | None = None,
) -> dict:
    sources = _sources(origin)
    folder = next((item for item in sources if item["id"] == source_id), None)
    if folder is None:
        raise KeyError(source_id)
    rows = [
        dict(row)
        for row in origin.execute("SELECT * FROM catalog_entries ORDER BY path")
        if row["kind"] == folder["kind"]
        and _under(row["path"], folder["path"], folder["recursive"])
    ]
    conflicts = []
    preserved = []
    destination_sources = _sources(target)
    matching = next(
        (
            item
            for item in destination_sources
            if item["path"] == folder["path"] and item["kind"] == folder["kind"]
        ),
        None,
    )
    if any(
        item["path"] == folder["path"] and item["kind"] != folder["kind"]
        for item in destination_sources
    ):
        conflicts.append("The destination registers this folder as a different media type.")
    if matching and any(matching[key] != folder[key] for key in ("recursive", "analysis")):
        conflicts.append("The destination folder has different scan settings.")
    records = []
    paths = []
    new_count = 0
    for row in rows:
        existing = target.execute(
            "SELECT * FROM catalog_entries WHERE path=?", (row["path"],)
        ).fetchone()
        if any(
            item["kind"] != row["kind"] and _under(row["path"], item["path"], item["recursive"])
            for item in destination_sources
        ):
            conflicts.append(
                f"{row['path']} is covered by a different media type in the destination."
            )
        if (
            existing
            and target.execute(
                "SELECT 1 FROM catalog_gone WHERE entry_id=?", (existing["id"],)
            ).fetchone()
        ):
            conflicts.append(
                f"{row['path']} is marked missing in the destination. Rescan it before transferring."
            )
        if existing is None:
            new_count += 1
        elif existing["kind"] != row["kind"]:
            conflicts.append(f"{row['path']} has a different media type in the destination.")
        elif any(
            existing[key] != row[key]
            for key in (
                "points",
                "point_sources",
                "user_tags",
                "title",
                "artist",
                "album",
                "genre",
                "year",
            )
        ):
            preserved.append(f"Existing destination edits for {row['path']} will be preserved.")
        identity = (
            file_fingerprint(row["path"])
            if identities is None
            else identities.get(row["path"], (0, ""))
        )
        valid = bool(identity[0] and identity == (row["size"], row["fingerprint"]))
        if not valid:
            conflicts.append(
                f"{row['path']} changed or is unavailable. Rescan the source before transferring."
            )
        if existing and identity != (existing["size"], existing["fingerprint"]):
            conflicts.append(f"{row['path']} needs a destination rescan before transferring.")
        vector = origin.execute(
            "SELECT vector FROM catalog_vectors WHERE entry_id=?", (row["id"],)
        ).fetchone()
        audio = origin.execute(
            "SELECT * FROM catalog_audio_analysis WHERE entry_id=?", (row["id"],)
        ).fetchone()
        destination_audio = None
        destination_vector = None
        if existing is not None:
            destination_audio = target.execute(
                "SELECT * FROM catalog_audio_analysis WHERE entry_id=?", (existing["id"],)
            ).fetchone()
            destination_vector = target.execute(
                "SELECT vector FROM catalog_vectors WHERE entry_id=?", (existing["id"],)
            ).fetchone()
        # Station playback can update this legacy field while a preview is open.
        row.pop("last_played")
        destination_entry = dict(existing) if existing else None
        if destination_entry is not None:
            destination_entry.pop("last_played")
        records.append(
            {
                "entry": row,
                "existing": destination_entry,
                "identity": identity,
                "vector": hashlib.sha256(vector[0]).hexdigest() if vector else None,
                "audio": dict(audio) if audio else None,
                "destination_audio": dict(destination_audio) if destination_audio else None,
                "destination_vector": hashlib.sha256(destination_vector[0]).hexdigest()
                if destination_vector
                else None,
            }
        )
        if not any(
            item["id"] != source_id
            and item["kind"] == row["kind"]
            and _under(row["path"], item["path"], item["recursive"])
            for item in sources
        ):
            paths.append(row["path"])
    state = {
        "source": folder,
        "records": records,
        "sources": sources,
        "destination_sources": destination_sources,
    }
    revision = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return {
        "source": folder,
        "new_count": new_count,
        "existing_count": len(rows) - new_count,
        "conflicts": conflicts,
        "can_apply": not conflicts,
        "revision": revision,
        "paths": paths,
        "records": records,
        "preserved": preserved,
    }


def _read_snapshot(source: LibraryManager, destination: LibraryManager, source_id: str) -> dict:
    """Read file identities without holding either live catalog's mutex."""
    if source.catalog.path.resolve() == destination.catalog.path.resolve():
        raise ValueError("Choose a different destination library.")
    # Dedicated read connections keep filesystem reads off the live catalog
    # mutexes. WAL snapshots can coexist with playout and analysis writers.
    with ExitStack() as stack:
        databases = []
        for manager in (source, destination):
            uri = manager.catalog.path.resolve().as_uri() + "?mode=ro"
            database = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=30)))
            database.row_factory = sqlite3.Row
            database.execute("BEGIN")
            databases.append(database)
        result = _snapshot(databases[0], databases[1], source_id)
    return result


def preview_folder(source: LibraryManager, destination: LibraryManager, source_id: str) -> dict:
    """Describe a consistent source/destination snapshot without changing either."""
    result = _read_snapshot(source, destination, source_id)
    result.pop("records")
    return result


def transfer_folder(
    source: LibraryManager,
    destination: LibraryManager,
    source_id: str,
    *,
    move: bool = False,
    expected_revision: str,
) -> dict:
    """Publish the destination before removing the source registration.

    Failure after destination commit leaves a complete copy and the source
    registration. A retry preserves those destination records.
    """
    checked = _read_snapshot(source, destination, source_id)
    identities = {item["entry"]["path"]: item["identity"] for item in checked["records"]}
    with _catalogs(source, destination):
        result = _snapshot(
            source.catalog._db(), destination.catalog._db(), source_id, identities=identities
        )
        if result["revision"] != expected_revision:
            raise LibraryConflict("The folders changed. Review a fresh preview.")
        if result["conflicts"]:
            raise LibraryConflict("Resolve the preview conflicts before transferring.")
        target = destination.catalog._db()
        folder = result["source"]
        target.execute(
            "INSERT OR IGNORE INTO catalog_sources(id,path,kind,recursive,advanced,analysis) VALUES (?,?,?,?,?,?)",
            (
                uuid.uuid4().hex,
                folder["path"],
                folder["kind"],
                int(folder["recursive"]),
                int(folder["advanced"]),
                folder["analysis"],
            ),
        )
        source_cache = source._dj_cache()
        destination_cache = destination._dj_cache()
        if source_cache is None and (source.cfg.index.library_dir / "dj_meta.db").exists():
            raise OSError("The source DJ analysis cache is unavailable.")
        for item in result["records"]:
            row = dict(item["entry"])
            source_entry_id = row["id"]
            if item["existing"]:
                row = dict(item["existing"])
            else:
                row["id"] = uuid.uuid4().hex
                target.execute(
                    """INSERT INTO catalog_entries (
                        id, path, kind, allow_outro, title, artist, album, genre, bpm, year,
                        length, energy, key, mode, tempo_confidence, embedded_at, size,
                        fingerprint, mtime_ns, added_at, points, point_sources, intro_lift_db,
                        loudness, user_tags
                    ) VALUES (
                        :id, :path, :kind, :allow_outro, :title, :artist, :album, :genre,
                        :bpm, :year, :length, :energy, :key, :mode, :tempo_confidence,
                        :embedded_at, :size, :fingerprint, :mtime_ns, :added_at, :points,
                        :point_sources, :intro_lift_db, :loudness, :user_tags
                    )""",
                    row,
                )
            if item["vector"]:
                vector = (
                    source.catalog._db()
                    .execute(
                        "SELECT vector FROM catalog_vectors WHERE entry_id=?", (source_entry_id,)
                    )
                    .fetchone()
                )
                if len(vector[0]) == FEATURE_DIM * 4:
                    target.execute(
                        "INSERT OR IGNORE INTO catalog_vectors(entry_id,vector) VALUES (?,?)",
                        (row["id"], vector[0]),
                    )
            audio = item["audio"]
            if source.catalog.valid_audio_cache(audio, item["identity"]) is not None:
                cached = target.execute(
                    "SELECT * FROM catalog_audio_analysis WHERE entry_id=?", (row["id"],)
                ).fetchone()
                if destination.catalog.valid_audio_cache(cached, item["identity"]) is not None:
                    continue
                target.execute(
                    "INSERT OR REPLACE INTO catalog_audio_analysis(entry_id,size,fingerprint,version,result) VALUES (?,?,?,?,?)",
                    (
                        row["id"],
                        audio["size"],
                        audio["fingerprint"],
                        audio["version"],
                        audio["result"],
                    ),
                )
        target.commit()
        # Keep other catalog writers from unregistering the published folder
        # between verification and removal of the source registration.
        target.execute("BEGIN IMMEDIATE")
        registered = target.execute(
            "SELECT recursive,analysis FROM catalog_sources WHERE path=? AND kind=?",
            (folder["path"], folder["kind"]),
        ).fetchone()
        if registered is None or tuple(registered) != (folder["recursive"], folder["analysis"]):
            raise LibraryConflict("The destination folder changed. Review a fresh preview.")
        for item in result["records"]:
            entry = destination.catalog.record_for_path(item["entry"]["path"])
            if not entry:
                raise OSError("Could not verify the destination copy.")
            if source.catalog.valid_audio_cache(item["audio"], item["identity"]) is not None:
                cached = target.execute(
                    "SELECT * FROM catalog_audio_analysis WHERE entry_id=?", (entry["id"],)
                ).fetchone()
                if destination.catalog.valid_audio_cache(cached, item["identity"]) is None:
                    raise OSError("Could not verify the destination audio analysis.")
            if source_cache:
                meta = source_cache.get(item["entry"]["path"])
                if meta.analysed:
                    if destination_cache is None:
                        raise OSError("The destination DJ analysis cache is unavailable.")
                    destination_cache.copy_if_absent(item["entry"]["path"], meta)
        copied_revision = _snapshot(source.catalog._db(), target, source_id, identities=identities)[
            "revision"
        ]
    # A network source can take seconds to fingerprint. Let ordinary cue reads
    # and catalog writers proceed while the final media identity check runs.
    for path, identity in identities.items():
        if file_fingerprint(path) != identity:
            raise LibraryConflict("An audio file changed during transfer. Review a fresh preview.")
    with _catalogs(source, destination):
        current = _snapshot(
            source.catalog._db(), destination.catalog._db(), source_id, identities=identities
        )
        if current["revision"] != copied_revision or current["conflicts"]:
            raise LibraryConflict("The folders changed during transfer. Review a fresh preview.")
        if move:
            source.catalog._db().execute("DELETE FROM catalog_sources WHERE id=?", (source_id,))
            source.catalog._db().commit()
        result.pop("records")
        result.update(copied_count=result["new_count"], source_removed=move)
        return result
