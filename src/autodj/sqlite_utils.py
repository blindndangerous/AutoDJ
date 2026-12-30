"""SQLite transaction and URI helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from urllib.parse import quote


@contextmanager
def connect_rw(path: Path, *, check_same_thread: bool = True) -> Iterator[sqlite3.Connection]:
    """Open an auth registry transaction and close it after commit or rollback."""
    with closing(sqlite3.connect(path, timeout=5, check_same_thread=check_same_thread)) as db:
        db.execute("PRAGMA journal_mode = WAL")
        # FULL, not NORMAL: an acknowledged revocation must survive power loss
        # rather than let a revoked credential come back after a WAL rollback.
        db.execute("PRAGMA synchronous = FULL")
        with db:
            yield db


def is_lock_contention(exc: sqlite3.OperationalError) -> bool:
    """Recognize busy and locked results, including extended SQLite result codes."""
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and (code & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def readonly_uri(path: Path | str, *, immutable: bool = False) -> str:
    """Build a read-only SQLite URI for *path*.

    The path is percent-encoded because SQLite parses ``?`` and ``#`` in a
    URI as query and fragment separators: a library living under a directory
    with either character (or a Windows UNC share) otherwise opens as "unable
    to open database file".

    Args:
        path: Filesystem path to the database.
        immutable: Add ``immutable=1`` for a snapshot that cannot change.

    Returns:
        A ``file:`` URI suitable for ``sqlite3.connect(..., uri=True)``.
    """
    encoded = quote(str(Path(path).resolve()), safe="/:\\")
    suffix = "&immutable=1" if immutable else ""
    return f"file:{encoded}?mode=ro{suffix}"


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Run a multi-statement mutation as one explicit SQLite transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        with suppress(BaseException):
            conn.rollback()
        raise
