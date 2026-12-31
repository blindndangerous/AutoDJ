"""Persistent identities for browsers paired with one AutoDJ server."""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path

from autodj.config import MAX_SESSION_TTL_SECONDS, MIN_SESSION_TTL_SECONDS
from autodj.sqlite_utils import connect_rw

DEVICE_ID = re.compile(r"[0-9a-f]{32}\Z")
_MAX_DEVICE_NAME = 64
# How long a session check may reuse the answer for a device.  Every page
# checks its session once a second, and each check opened the database.  A
# revoke in this process forgets the answers at once; one from another
# process (``autodj devices revoke``) changes the file, which does too.
ACTIVE_CACHE_SECONDS = 10.0
_ACTIVE_CACHE_LIMIT = 256


PairingCodeCandidates = Callable[[str, int], tuple[str, ...]]


@dataclass(frozen=True)
class VerifiedPairingCode:
    """The request and window matched by a successful code comparison."""

    nonce: str
    code: str
    expires_at: int


@dataclass(frozen=True)
class PairedDevice:
    """One browser authorized to control an AutoDJ instance."""

    device_id: str
    name: str
    paired_at: int
    last_seen_at: int
    revoked_at: int | None
    idle_timeout_seconds: int | None = None

    @property
    def pairing_expires_at(self) -> int | None:
        """Absolute deadline for a timed native pairing, if it has one."""
        if self.idle_timeout_seconds is not None and self.idle_timeout_seconds > 0:
            return self.last_seen_at + self.idle_timeout_seconds
        return None

    def is_active_at(self, now: int, *, issued_at: int | None = None) -> bool:
        """Apply revocation, device inactivity, and a timed cookie's own lifetime."""
        if self.revoked_at is not None:
            return False
        timeout = self.idle_timeout_seconds
        if timeout is None:
            return issued_at is None
        if timeout == 0:
            return True
        last_use = min(self.last_seen_at, issued_at) if issued_at is not None else self.last_seen_at
        return now < last_use + timeout


@dataclass(frozen=True)
class SSOBrowser:
    """One user's browser inventory record; it grants no native authorization."""

    device_id: str
    user_id: str
    name: str
    paired_at: int
    last_seen_at: int


class DeviceRegistry:
    """Store paired browser identities in a small transactional SQLite file."""

    def __init__(
        self,
        path: Path,
        *,
        now: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.path = Path(path)
        self._now = now
        self._monotonic = monotonic
        # device_id -> (device snapshot, cache deadline on the monotonic clock, file signature)
        self._active: dict[str, tuple[PairedDevice | None, float, tuple[int, int] | None]] = {}
        self._active_generation = 0
        self._active_lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _signature(self) -> tuple[int, int] | None:
        """Identify a checkpointed registry. An open WAL may contain newer revocations."""
        try:
            if os.path.exists(f"{self.path}-wal"):
                return None
            stat = os.stat(self.path)
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _forget_active(self) -> None:
        """Drop every cached answer; call after any change to who is active."""
        with self._active_lock:
            self._active.clear()
            self._active_generation += 1

    def _connect(self) -> AbstractContextManager[sqlite3.Connection]:
        return connect_rw(self.path)

    def _initialize(self) -> None:
        """Create registry schema when this instance has no registry yet."""
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS paired_devices (
                    device_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    paired_at INTEGER NOT NULL,
                    last_seen_at INTEGER NOT NULL,
                    revoked_at INTEGER
                )
                """
            )
            # SQLite serializes schema writers. BEGIN IMMEDIATE ensures two
            # processes cannot both inspect the old schema and race the ALTER.
            connection.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(paired_devices)")}
            if "idle_timeout_seconds" not in columns:
                connection.execute(
                    "ALTER TABLE paired_devices ADD COLUMN idle_timeout_seconds INTEGER"
                )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sso_browsers (
                    device_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    paired_at INTEGER NOT NULL,
                    last_seen_at INTEGER NOT NULL
                )
                """
            )
            # At most one open pairing request: the time its code stops working
            # and the nonce its codes are derived from.
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS pairing_request (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    open_until INTEGER NOT NULL
                )
                """
            )
            request_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(pairing_request)")
            }
            if "nonce" not in request_columns:
                # A request opened before this column existed has no nonce and
                # so no code matches it; the next request replaces it.
                connection.execute("ALTER TABLE pairing_request ADD COLUMN nonce TEXT")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS redeemed_pairing_codes "
                "(code TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)"
            )

    @staticmethod
    def _name(value: str) -> str:
        """Validate and normalize an operator-visible device name."""
        if not isinstance(value, str):
            raise ValueError("device name must be text")
        name = value.strip()
        if (
            not name
            or len(name) > _MAX_DEVICE_NAME
            or any(
                not character.isprintable() or unicodedata.category(character) in {"Zl", "Zp"}
                for character in name
            )
        ):
            raise ValueError("device name must contain 1 to 64 printable characters")
        return name

    @staticmethod
    def _idle_timeout(value: int | None) -> int | None:
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("idle timeout must be a non-negative number of seconds or None")
        return value

    def register_sso(
        self, user_id: str, user_name: str, browser_id: str | None = None
    ) -> SSOBrowser:
        """Remember a browser for its owner, preserving an existing custom label."""
        if (
            not isinstance(user_id, str)
            or not user_id.strip()
            or len(user_id) > 256
            or not user_id.isascii()
            or not user_id.isprintable()
        ):
            raise ValueError("SSO user ID must contain 1 to 256 printable ASCII characters")
        name = self._name((user_name or user_id)[:_MAX_DEVICE_NAME])
        timestamp = int(self._now())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT device_id, user_id, name, paired_at, last_seen_at FROM sso_browsers "
                "WHERE device_id = ? AND user_id = ?",
                (browser_id, user_id),
            ).fetchone()
            if row is not None:
                connection.execute(
                    "UPDATE sso_browsers SET last_seen_at = ? WHERE device_id = ? AND user_id = ?",
                    (timestamp, browser_id, user_id),
                )
                return SSOBrowser(row[0], row[1], row[2], row[3], timestamp)
            device_id = uuid.uuid4().hex
            # Keep inventory bounded per owner, in the same transaction as insertion.
            connection.execute(
                "DELETE FROM sso_browsers WHERE device_id IN ("
                "SELECT device_id FROM sso_browsers WHERE user_id = ? "
                "ORDER BY last_seen_at DESC, rowid DESC LIMIT -1 OFFSET 19)",
                (user_id,),
            )
            connection.execute(
                "INSERT INTO sso_browsers VALUES (?, ?, ?, ?, ?)",
                (device_id, user_id, name, timestamp, timestamp),
            )
        return SSOBrowser(device_id, user_id, name, timestamp, timestamp)

    def sso_devices(self, user_id: str) -> list[SSOBrowser]:
        """List only this user's SSO browser inventory in creation order."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT device_id, user_id, name, paired_at, last_seen_at FROM sso_browsers "
                "WHERE user_id = ? ORDER BY paired_at, rowid",
                (user_id,),
            ).fetchall()
        return [SSOBrowser(*row) for row in rows]

    def rename_sso(self, user_id: str, device_id: str, name: str) -> str | None:
        """Rename this owner's browser without touching native authorization."""
        name = self._name(name)
        with self._connect() as connection:
            changed = connection.execute(
                "UPDATE sso_browsers SET name = ? WHERE device_id = ? AND user_id = ?",
                (name, device_id, user_id),
            ).rowcount
        return name if changed == 1 else None

    def forget_sso(self, user_id: str, device_id: str) -> bool:
        """Forget only this owner's SSO browser record."""
        with self._connect() as connection:
            changed = connection.execute(
                "DELETE FROM sso_browsers WHERE device_id = ? AND user_id = ?",
                (device_id, user_id),
            ).rowcount
        return changed == 1

    def pair(self, name: str, *, idle_timeout_seconds: int | None = None) -> PairedDevice:
        """Create and persist a distinct authorized browser identity."""
        normalized = self._name(name)
        idle_timeout_seconds = self._idle_timeout(idle_timeout_seconds)
        timestamp = int(self._now())
        device_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO paired_devices (device_id, name, paired_at, last_seen_at, revoked_at, idle_timeout_seconds) "
                "VALUES (?, ?, ?, ?, NULL, ?)",
                (device_id, normalized, timestamp, timestamp, idle_timeout_seconds),
            )
        self._forget_active()
        return PairedDevice(device_id, normalized, timestamp, timestamp, None, idle_timeout_seconds)

    def open_pairing(self, expires_at: int, codes_for_nonce: PairingCodeCandidates) -> str:
        """Let one device pair before *expires_at* and return the request's nonce.

        Pairing codes are derived from the server secret, the clock and this
        nonce; opening a request is what makes a code usable.  The server and
        ``autodj devices pairing-code`` share this file, so a code requested
        from either one works on the running server.

        A request still open keeps its nonce, so asking again (or the page
        showing the next window's code) does not void a code just shown.
        Once a device pairs, the request is gone and the next one gets a
        fresh nonce, even within the same window.
        """
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            timestamp = int(self._now())
            connection.execute(
                "DELETE FROM redeemed_pairing_codes WHERE expires_at <= ?", (timestamp,)
            )
            row = connection.execute(
                "SELECT nonce, open_until FROM pairing_request "
                "WHERE id = 1 AND open_until > ? AND nonce IS NOT NULL",
                (timestamp,),
            ).fetchone()
            open_until = expires_at
            if row is None:
                reserved = {
                    code
                    for (code,) in connection.execute("SELECT code FROM redeemed_pairing_codes")
                }
                nonce = secrets.token_hex(16)
                while reserved and not reserved.isdisjoint(codes_for_nonce(nonce, timestamp)):
                    nonce = secrets.token_hex(16)
            else:
                nonce, previous_deadline = row
                # Requests can reach SQLite in a different order than their codes were requested.
                open_until = max(open_until, previous_deadline)
            connection.execute(
                "INSERT OR REPLACE INTO pairing_request (id, open_until, nonce) VALUES (1, ?, ?)",
                (open_until, nonce),
            )
        return nonce

    def pairing_nonce(self) -> str | None:
        """Return the open request's nonce, or ``None`` when none is open."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT nonce FROM pairing_request WHERE id = 1 AND open_until > ?",
                (int(self._now()),),
            ).fetchone()
        return row[0] if row is not None else None

    def pair_on_request(
        self, name: str, verified: VerifiedPairingCode, *, idle_timeout_seconds: int | None = None
    ) -> PairedDevice | None:
        """Consume the verified request, reserve its code, and record the device atomically.

        Returns ``None`` if the code has expired, a different request is open,
        or another browser has already taken this one.

        Raises:
            ValueError: *name* is not 1 to 64 printable characters.  The
                request stays open.
        """
        normalized = self._name(name)
        idle_timeout_seconds = self._idle_timeout(idle_timeout_seconds)
        device_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            timestamp = int(self._now())
            if timestamp >= verified.expires_at:
                return None
            taken = connection.execute(
                "DELETE FROM pairing_request WHERE id = 1 AND open_until > ? AND nonce = ? "
                "AND NOT EXISTS (SELECT 1 FROM redeemed_pairing_codes WHERE code = ? AND expires_at > ?)",
                (timestamp, verified.nonce, verified.code, timestamp),
            ).rowcount
            if taken != 1:
                return None
            connection.execute(
                "INSERT OR REPLACE INTO redeemed_pairing_codes (code, expires_at) VALUES (?, ?)",
                (verified.code, verified.expires_at),
            )
            connection.execute(
                "INSERT INTO paired_devices (device_id, name, paired_at, last_seen_at, revoked_at, idle_timeout_seconds) "
                "VALUES (?, ?, ?, ?, NULL, ?)",
                (device_id, normalized, timestamp, timestamp, idle_timeout_seconds),
            )
        self._forget_active()
        return PairedDevice(device_id, normalized, timestamp, timestamp, None, idle_timeout_seconds)

    def has_active_devices(self) -> bool:
        """Return whether any device is paired and not revoked."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM paired_devices WHERE revoked_at IS NULL AND "
                "(idle_timeout_seconds IS NULL OR idle_timeout_seconds = 0 OR "
                "last_seen_at + idle_timeout_seconds > ?) LIMIT 1",
                (int(self._now()),),
            ).fetchone()
        return row is not None

    def is_active(self, device_id: str, *, issued_at: int | None = None) -> bool:
        """Check revocation and the idle deadline, including on cached reads."""
        if not isinstance(device_id, str) or DEVICE_ID.fullmatch(device_id) is None:
            return False
        signature = self._signature()
        now = self._monotonic()
        with self._active_lock:
            cached = self._active.get(device_id)
            if (
                signature is not None
                and cached is not None
                and cached[1] > now
                and cached[2] == signature
            ):
                device = cached[0]
                return device is not None and device.is_active_at(
                    int(self._now()), issued_at=issued_at
                )
            generation = self._active_generation
        with self._connect() as connection:
            row = connection.execute(
                "SELECT device_id, name, paired_at, last_seen_at, revoked_at, idle_timeout_seconds "
                "FROM paired_devices WHERE device_id = ?",
                (device_id,),
            ).fetchone()
        device = PairedDevice(*row) if row is not None else None
        with self._active_lock:
            # A revoke while this read ran makes its answer unsafe to keep.
            if signature is not None and generation == self._active_generation:
                if len(self._active) >= _ACTIVE_CACHE_LIMIT:
                    self._active.clear()
                self._active[device_id] = (device, now + ACTIVE_CACHE_SECONDS, signature)
        return device is not None and device.is_active_at(int(self._now()), issued_at=issued_at)

    def refresh_pairing(
        self, device_id: str, *, legacy_expiry: int | None = None, idle_limit: int | None = None
    ) -> PairedDevice | None:
        """Atomically renew a valid pairing; initialize legacy NULL when requested.

        A NULL timeout remains legacy absolute-cookie behavior unless the caller
        supplies the verified original deadline. Expired rows are never revived.
        """
        if not isinstance(device_id, str) or DEVICE_ID.fullmatch(device_id) is None:
            return None
        now = int(self._now())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT device_id, name, paired_at, last_seen_at, revoked_at, idle_timeout_seconds "
                "FROM paired_devices WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if row is None:
                return None
            device = PairedDevice(*row)
            if device.revoked_at is not None:
                return None
            timeout = device.idle_timeout_seconds
            if timeout is None:
                if legacy_expiry is None or legacy_expiry < now:
                    return None
                original_lifetime = max(MIN_SESSION_TTL_SECONDS, legacy_expiry - device.paired_at)
                timeout = min(original_lifetime, idle_limit or MAX_SESSION_TTL_SECONDS)
            elif device.pairing_expires_at is not None and device.pairing_expires_at <= now:
                return None
            last_seen = max(device.last_seen_at, now)
            connection.execute(
                "UPDATE paired_devices SET idle_timeout_seconds = ?, last_seen_at = ? "
                "WHERE device_id = ? AND revoked_at IS NULL",
                (timeout, last_seen, device_id),
            )
            result = replace(device, last_seen_at=last_seen, idle_timeout_seconds=timeout)
        self._forget_active()
        return result

    def list_devices(self) -> list[PairedDevice]:
        """Return all paired devices in stable creation order."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT device_id, name, paired_at, last_seen_at, revoked_at, idle_timeout_seconds "
                "FROM paired_devices ORDER BY paired_at, rowid"
            ).fetchall()
        return [PairedDevice(*row) for row in rows]

    def rename(self, device_id: str, name: str) -> str | None:
        """Rename one active device and return its stored name, or ``None`` if not paired.

        Raises:
            ValueError: *name* is not 1 to 64 printable characters.
        """
        normalized = self._name(name)
        if not isinstance(device_id, str) or DEVICE_ID.fullmatch(device_id) is None:
            return None
        with self._connect() as connection:
            changed = connection.execute(
                "UPDATE paired_devices SET name = ? WHERE device_id = ? AND revoked_at IS NULL",
                (normalized, device_id),
            ).rowcount
        return normalized if changed == 1 else None

    def revoke(self, device_id: str) -> bool:
        """Revoke one device and report whether active state changed."""
        if not isinstance(device_id, str) or DEVICE_ID.fullmatch(device_id) is None:
            return False
        try:
            with self._connect() as connection:
                changed = connection.execute(
                    "UPDATE paired_devices SET revoked_at = ? "
                    "WHERE device_id = ? AND revoked_at IS NULL",
                    (int(self._now()), device_id),
                ).rowcount
        finally:
            self._forget_active()
        return changed == 1

    def reset(self) -> int:
        """Revoke every active device and return number changed."""
        try:
            with self._connect() as connection:
                changed = connection.execute(
                    "UPDATE paired_devices SET revoked_at = ? WHERE revoked_at IS NULL",
                    (int(self._now()),),
                ).rowcount
        finally:
            self._forget_active()
        return changed
