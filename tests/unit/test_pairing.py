from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from contextlib import closing

import pytest

from autodj.config import ServerConfig
from autodj.pairing import DeviceRegistry, VerifiedPairingCode
from autodj.security import SecurityPolicy
from tests._legacy_cookie import legacy_session_cookie

_SECRET = "pairing-secret-that-is-at-least-32-bytes"


_NONCE = "n" * 32


def _open(_expires_at: int, _codes_for_nonce) -> str:
    """Stand in for DeviceRegistry.open_pairing with a fixed request nonce."""
    return _NONCE


def _policy(registry: DeviceRegistry, *, now: float = 1_000.0) -> SecurityPolicy:
    return SecurityPolicy(
        ServerConfig(access_token=_SECRET, session_ttl_seconds=300),
        now=lambda: now,
        device_is_active=registry.is_active,
    )


def test_pairing_code_rotates_with_five_minute_boundary_grace(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    current = _policy(registry, now=1_000)
    later = _policy(registry, now=1_301)
    expired = _policy(registry, now=1_601)

    code = current.pairing_code_now(_open)[0]

    assert len(code) == 8
    assert code.isdecimal()
    assert current.verify_pairing_code(code, nonce=_NONCE)
    assert later.verify_pairing_code(code, nonce=_NONCE)
    assert not expired.verify_pairing_code(code, nonce=_NONCE)


def test_pairing_code_comparison_is_constant_time(tmp_path, monkeypatch) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3")
    policy = _policy(registry)
    expected = policy.pairing_code_now(_open)[0].encode("ascii")
    seen: list[tuple[bytes, bytes]] = []

    def compare(left: bytes, right: bytes) -> bool:
        seen.append((left, right))
        return left == right

    monkeypatch.setattr(secrets, "compare_digest", compare)

    assert policy.verify_pairing_code(expected.decode("ascii"), nonce=_NONCE)
    assert seen[0] == (expected, expected)
    assert len(seen) == 2


def test_registry_persists_distinct_devices_and_revocation(tmp_path) -> None:
    path = tmp_path / "devices.sqlite3"
    registry = DeviceRegistry(path, now=lambda: 1_000)

    kitchen = registry.pair("Kitchen tablet")
    phone = registry.pair("Sam's phone")
    reopened = DeviceRegistry(path, now=lambda: 2_000)

    assert kitchen.device_id != phone.device_id
    assert [device.name for device in reopened.list_devices()] == [
        "Kitchen tablet",
        "Sam's phone",
    ]
    assert reopened.is_active(kitchen.device_id)
    assert reopened.revoke(kitchen.device_id)
    assert not reopened.is_active(kitchen.device_id)
    assert reopened.is_active(phone.device_id)


def test_refresh_pairing_updates_active_device_and_rejects_unknown_ids(tmp_path) -> None:
    now = [1_000.0]
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: now[0])
    device = registry.pair("Kitchen tablet", idle_timeout_seconds=0)
    now[0] = 2_000.0

    refreshed = registry.refresh_pairing(device.device_id)
    assert refreshed is not None
    assert refreshed.last_seen_at == 2_000
    assert registry.list_devices()[0].last_seen_at == 2_000
    assert registry.refresh_pairing("f" * 32) is None
    assert not registry.is_active("invalid")
    assert not registry.revoke("invalid")


def test_idle_pairing_expires_and_refresh_renews_monotonically(tmp_path) -> None:
    now = [1_000.0]
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: now[0])
    device = registry.pair("Timed", idle_timeout_seconds=60)
    assert device.pairing_expires_at == 1_060
    now[0] = 1_050
    assert registry.refresh_pairing(device.device_id) is not None
    assert registry.list_devices()[0].last_seen_at == 1_050
    now[0] = 1_049  # wall clock moved backward
    assert registry.refresh_pairing(device.device_id) is not None
    assert registry.list_devices()[0].last_seen_at == 1_050
    now[0] = 1_110
    assert not registry.is_active(device.device_id)
    assert registry.refresh_pairing(device.device_id) is None
    assert not registry.has_active_devices()


def test_idle_pairing_cache_cannot_outlive_wall_deadline(tmp_path) -> None:
    now = [1_000.0]
    monotonic = [100.0]
    registry = DeviceRegistry(
        tmp_path / "devices.sqlite3", now=lambda: now[0], monotonic=lambda: monotonic[0]
    )
    device = registry.pair("Timed", idle_timeout_seconds=10)
    assert registry.is_active(device.device_id)
    now[0] = 1_010
    assert not registry.is_active(device.device_id)


def test_refresh_pairing_initializes_legacy_and_respects_revocation(tmp_path) -> None:
    now = [1_000.0]
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: now[0])
    device = registry.pair("Legacy")
    refreshed = registry.refresh_pairing(device.device_id, legacy_expiry=1_060)
    assert refreshed is not None
    assert refreshed.idle_timeout_seconds == 60
    assert refreshed.pairing_expires_at == 1_060
    now[0] = 1_060
    assert registry.refresh_pairing(device.device_id) is None
    now[0] = 1_070
    assert registry.refresh_pairing(device.device_id, legacy_expiry=1_060) is None

    indefinite = registry.pair("Indefinite", idle_timeout_seconds=0)
    assert registry.refresh_pairing(indefinite.device_id) is not None
    assert registry.revoke(indefinite.device_id)
    assert registry.refresh_pairing(indefinite.device_id) is None


def test_renewal_extends_only_the_new_timed_cookie(tmp_path) -> None:
    now = [1_000.0]
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: now[0])
    device = registry.pair("Phone", idle_timeout_seconds=60)
    now[0] += 40
    assert registry.refresh_pairing(device.device_id) is not None
    now[0] += 20
    assert registry.is_active(device.device_id, issued_at=1_040)
    assert not registry.is_active(device.device_id, issued_at=1_000)


def test_old_registry_schema_migrates_and_legacy_rows_remain_inspectable(tmp_path) -> None:
    import sqlite3

    path = tmp_path / "old.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE paired_devices (device_id TEXT PRIMARY KEY, name TEXT NOT NULL, "
        "paired_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL, revoked_at INTEGER)"
    )
    connection.execute(
        "INSERT INTO paired_devices VALUES (?, ?, ?, ?, NULL)", ("a" * 32, "Old", 10, 20)
    )
    connection.commit()
    connection.close()

    registry = DeviceRegistry(path, now=lambda: 30)
    legacy = registry.list_devices()[0]
    assert legacy.idle_timeout_seconds is None
    assert legacy.pairing_expires_at is None
    assert registry.is_active(legacy.device_id)


def test_registry_reset_revokes_only_active_devices(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    first = registry.pair("First browser")
    registry.pair("Second browser")
    assert registry.revoke(first.device_id)

    assert registry.reset() == 1
    assert registry.reset() == 0
    assert all(device.revoked_at == 1_000 for device in registry.list_devices())


def test_device_session_identifies_device_and_honors_revocation(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    device = registry.pair("Living room")
    policy = _policy(registry)

    cookie = legacy_session_cookie(_SECRET, device.device_id, 1_300)

    assert policy.session_device_id(cookie) == device.device_id
    assert policy.verify_session(cookie)
    assert registry.revoke(device.device_id)
    assert policy.session_device_id(cookie) is None
    assert not policy.verify_session(cookie)


def test_legacy_unbound_session_is_rejected(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    policy = _policy(registry)
    payload = "1300." + "a" * 32
    signature = hmac.new(_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()

    assert not policy.verify_session(f"{payload}.{signature}")


def test_registry_rejects_invalid_device_names(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3")

    for name in (None, "", "   ", "x" * 65, "control\nname", "hidden\u202ename"):
        try:
            registry.pair(name)
        except ValueError as exc:
            assert "device name" in str(exc)
        else:
            raise AssertionError(f"invalid device name accepted: {name!r}")


def test_pairing_policy_rejects_missing_token_and_device(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    no_token = SecurityPolicy(ServerConfig(), device_is_active=registry.is_active)
    with pytest.raises(RuntimeError, match="access token"):
        no_token.pairing_code_now(_open)
    assert not no_token.verify_pairing_code("12345678", nonce=_NONCE)


class _Clock:
    def __init__(self, value: float) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def _wrong_codes(code: str, count: int) -> list[str]:
    wrong = [f"{n:08d}" for n in range(count + 2)]
    return [candidate for candidate in wrong if candidate != code][:count]


def test_one_client_is_locked_out_without_burning_codes_for_others(caplog) -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_CLIENT

    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=lambda: 1_000)
    code = policy.pairing_code_now(_open)[0]

    for candidate in _wrong_codes(code, PAIRING_MAX_FAILURES_PER_CLIENT - 1):
        assert not policy.verify_pairing_code(candidate, "10.0.0.9", nonce=_NONCE)
    assert policy.pairing_block("10.0.0.9") is None
    with caplog.at_level("WARNING", logger="autodj.security"):
        assert not policy.verify_pairing_code("99999999", "10.0.0.9", nonce=_NONCE)

    block = policy.pairing_block("10.0.0.9")
    assert block is not None
    assert block.retry_after == 200  # to the end of the 900..1200 window
    assert "200 seconds" in block.detail
    assert "10.0.0.9" in caplog.text
    # Everyone else still pairs with the same code.
    assert policy.pairing_block("10.0.0.10") is None
    assert policy.verify_pairing_code(code, "10.0.0.10", nonce=_NONCE)


def test_server_wide_limit_pauses_pairing_and_burns_live_codes(caplog) -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_WINDOW, PairingBlock

    clock = _Clock(1_000.0)
    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=clock)
    code = policy.pairing_code_now(_open)[0]
    wrong = _wrong_codes(code, 1)[0]

    with caplog.at_level("WARNING", logger="autodj.security"):
        for attempt in range(PAIRING_MAX_FAILURES_PER_WINDOW):
            assert not policy.verify_pairing_code(wrong, f"10.0.1.{attempt}", nonce=_NONCE)

    block = policy.pairing_block("10.0.2.1")
    assert block is not None
    assert block.retry_after == 200
    assert "paused" in block.detail
    assert "new code" in block.detail
    with pytest.raises(PairingBlock, match="paused"):
        policy.verify_pairing_code(code, "10.0.2.1", nonce=_NONCE)
    assert "autodj devices pairing-code" in caplog.text
    assert code not in caplog.text

    # Next window: the new code works, the burned one stays dead even though
    # it would normally still be inside its grace window.
    clock.value = 1_200.0
    assert policy.pairing_block("10.0.2.1") is None
    fresh = policy.pairing_code_now(_open)[0]
    assert fresh != code
    assert policy.verify_pairing_code(fresh, "10.0.2.1", nonce=_NONCE)
    assert not policy.verify_pairing_code(code, "10.0.2.1", nonce=_NONCE)


def test_wrong_code_counts_reset_each_window() -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_CLIENT

    clock = _Clock(1_000.0)
    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=clock)
    code = policy.pairing_code_now(_open)[0]
    for candidate in _wrong_codes(code, PAIRING_MAX_FAILURES_PER_CLIENT):
        assert not policy.verify_pairing_code(candidate, "10.0.0.9", nonce=_NONCE)
    assert policy.pairing_block("10.0.0.9") is not None

    clock.value = 1_200.0  # next window; code is still in its grace period
    assert policy.pairing_block("10.0.0.9") is None
    assert policy.verify_pairing_code(code, "10.0.0.9", nonce=_NONCE)


def test_malformed_codes_do_not_count_toward_any_limit() -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_WINDOW

    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=lambda: 1_000)
    for _ in range(PAIRING_MAX_FAILURES_PER_WINDOW * 2):
        assert not policy.verify_pairing_code("not-a-code", "10.0.0.9", nonce=_NONCE)
    assert policy.pairing_block("10.0.0.9") is None
    assert policy.verify_pairing_code(policy.pairing_code_now(_open)[0], "10.0.0.9", nonce=_NONCE)


def test_pairing_code_now_covers_the_grace_window() -> None:
    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=lambda: 1_000)
    # Window 900..1200 plus the following grace window to 1500.
    code, valid_for, next_code_in = policy.pairing_code_now(_open)
    assert len(code) == 8
    assert (valid_for, next_code_in) == (500, 200)


def _issue(registry: DeviceRegistry, now: float = 1_000) -> VerifiedPairingCode:
    policy = _policy(registry, now=now)
    code = policy.pairing_code_now(registry.open_pairing)[0]
    verified = policy.verify_pairing_code(code, nonce=registry.pairing_nonce())
    assert verified is not None
    return verified


def test_pairing_needs_an_open_request_and_closes_it(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)

    assert registry.pairing_nonce() is None
    unasked = VerifiedPairingCode(_NONCE, "12345678", 1_500)
    assert registry.pair_on_request("Unasked", unasked) is None
    verified = _issue(registry)
    assert registry.pairing_nonce() == verified.nonce
    first = registry.pair_on_request("Kitchen tablet", verified)
    second = registry.pair_on_request("Second phone", verified)

    assert first is not None and first.name == "Kitchen tablet"
    assert second is None
    assert registry.pairing_nonce() is None
    assert [device.name for device in registry.list_devices()] == ["Kitchen tablet"]


def test_pairing_request_expires(tmp_path) -> None:
    clock = [1_000.0]
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: clock[0])
    verified = _issue(registry)

    clock[0] = 1_501.0

    assert registry.pairing_nonce() is None
    assert registry.pair_on_request("Too late", verified) is None
    assert registry.list_devices() == []


def test_bad_device_name_keeps_the_pairing_request_open(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    verified = _issue(registry)

    with pytest.raises(ValueError, match="1 to 64 printable"):
        registry.pair_on_request("   ", verified)

    assert registry.pair_on_request("Den", verified) is not None


def test_asking_again_keeps_the_open_request_and_its_codes(tmp_path) -> None:
    """ADR-0007-19: rotating to the next window's code must not void the one just shown."""
    clock = _Clock(1_199)
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=clock)
    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=clock)

    first, _, next_code_in = policy.pairing_code_now(registry.open_pairing)
    assert next_code_in == 1
    assert policy.pairing_code_now(registry.open_pairing)[0] == first
    clock.value = 1_200
    refreshed, _, next_code_in = policy.pairing_code_now(registry.open_pairing)
    assert next_code_in == 300

    nonce = registry.pairing_nonce()
    assert policy.verify_pairing_code(refreshed, nonce=nonce)
    assert policy.verify_pairing_code(first, nonce=nonce)


def test_delayed_pairing_request_preserves_the_later_deadline(tmp_path) -> None:
    clock = _Clock(1_200)
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=clock)
    verified = _issue(registry, now=1_200)
    # A request from one second before rotation reaches SQLite after the newer request.
    assert _issue(registry, now=1_199).nonce == verified.nonce

    clock.value = 1_799
    assert registry.pair_on_request("Kitchen tablet", verified) is not None


def test_delayed_pairing_request_closes_at_the_issued_code_expiry(tmp_path) -> None:
    clock = _Clock(1_200)
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=clock)
    verified = _issue(registry, now=1_199)

    clock.value = 1_499
    assert registry.pairing_nonce() == verified.nonce
    clock.value = 1_500
    assert registry.pairing_nonce() is None


@pytest.mark.parametrize(
    ("reopen_at", "collision_window"),
    [(1_250, 4), (1_250, 3), (1_000, 4)],
    ids=["current", "previous", "next"],
)
def test_used_code_does_not_match_a_request_reopened_in_its_window(
    tmp_path, monkeypatch, reopen_at, collision_window
) -> None:
    """ADR-0007-19: a used code must not pair again when a new request opens before it expires."""
    nonces = iter(("first", "collision", "retry"))
    monkeypatch.setattr(secrets, "token_hex", lambda _size: next(nonces))

    def derive(_token: str, window: int, nonce: str) -> str:
        if (nonce, window) in {("first", 3), ("collision", collision_window)}:
            return "00000000"
        return f"{window:07d}{('first', 'collision', 'retry').index(nonce)}"

    monkeypatch.setattr(SecurityPolicy, "_pairing_code", staticmethod(derive))
    path = tmp_path / "devices.sqlite3"
    registry = DeviceRegistry(path, now=lambda: 1_000)
    policy = _policy(registry)
    used = policy.pairing_code_now(registry.open_pairing)[0]
    nonce = registry.pairing_nonce()
    verified = policy.verify_pairing_code(used, nonce=nonce)
    assert verified is not None
    assert registry.pair_on_request("Kitchen tablet", verified) is not None

    clock = _Clock(reopen_at)
    registry = DeviceRegistry(path, now=clock)
    later = SecurityPolicy(ServerConfig(access_token=_SECRET), now=clock)
    fresh = later.pairing_code_now(registry.open_pairing)[0]
    reopened = registry.pairing_nonce()

    assert reopened != nonce
    assert fresh != used
    assert not later.verify_pairing_code(used, nonce=reopened)
    # Refreshing in the grace window must keep this nonce and its first code.
    clock.value = 1_250
    assert later.pairing_code_now(registry.open_pairing)[0] != used
    assert registry.pairing_nonce() == reopened
    assert not later.verify_pairing_code(used, nonce=reopened)
    # The old nonce cannot take the new request either.
    assert registry.pair_on_request("Replay", verified) is None
    verified_fresh = later.verify_pairing_code(fresh, nonce=reopened)
    assert verified_fresh is not None
    assert registry.pair_on_request("Den", verified_fresh) is not None


def test_redeemed_codes_are_reserved_until_their_own_expiry(tmp_path, monkeypatch) -> None:
    """ADR-0007-19: keep every reservation through its original validity window."""
    nonces = iter("123456")
    monkeypatch.setattr(secrets, "token_hex", lambda _size: next(nonces))
    first_code, second_code = "00000031", "00000042"

    def derive(_token: str, window: int, nonce: str) -> str:
        collisions = {("3", 4): first_code, ("4", 4): second_code, ("6", 5): first_code}
        return collisions.get((nonce, window), f"{window:07d}{nonce}")

    monkeypatch.setattr(SecurityPolicy, "_pairing_code", staticmethod(derive))
    clock = _Clock(1_000)
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=clock)
    policy = SecurityPolicy(ServerConfig(access_token=_SECRET), now=clock)
    assert policy.pairing_code_now(registry.open_pairing)[0] == first_code

    clock.value = 1_250
    # The pending request is extended. Its older code still expires at 1500.
    policy.pairing_code_now(registry.open_pairing)
    first = policy.verify_pairing_code(first_code, nonce=registry.pairing_nonce())
    assert first is not None and first.expires_at == 1_500
    assert registry.pair_on_request("First browser", first) is not None
    second = _issue(registry, clock.value)
    assert second.code == second_code and second.expires_at == 1_800
    assert registry.pair_on_request("Second browser", second) is not None

    clock.value = 1_499
    third = _issue(registry, clock.value)
    assert third.nonce == "5"  # both reserved codes were skipped
    assert registry.pair_on_request("Third browser", third) is not None

    clock.value = 1_500
    assert policy.pairing_code_now(registry.open_pairing)[0] == first_code
    with closing(sqlite3.connect(registry.path)) as db:
        assert dict(db.execute("SELECT code, expires_at FROM redeemed_pairing_codes")) == {
            second.code: second.expires_at,
            third.code: third.expires_at,
        }


def test_request_from_before_the_nonce_column_matches_no_code(tmp_path) -> None:
    """An upgraded registry's open request has no nonce; the next request gets one."""
    path = tmp_path / "devices.sqlite3"
    with closing(sqlite3.connect(path)) as old, old:
        old.execute(
            "CREATE TABLE pairing_request (id INTEGER PRIMARY KEY CHECK (id = 1), "
            "open_until INTEGER NOT NULL)"
        )
        old.execute("INSERT INTO pairing_request (id, open_until) VALUES (1, 2000)")
    registry = DeviceRegistry(path, now=lambda: 1_000)

    assert registry.pairing_nonce() is None
    verified = _issue(registry)
    assert verified.nonce
    assert registry.pairing_nonce() == verified.nonce


def test_has_active_devices_ignores_revoked_ones(tmp_path) -> None:
    registry = DeviceRegistry(tmp_path / "devices.sqlite3", now=lambda: 1_000)
    assert registry.has_active_devices() is False

    device = registry.pair("Old phone")
    assert registry.has_active_devices() is True

    registry.revoke(device.device_id)
    assert registry.has_active_devices() is False


def test_device_checks_reuse_the_answer_until_revoked_or_stale(tmp_path, monkeypatch) -> None:
    import autodj.pairing as pairing

    clock = [100.0]
    path = tmp_path / "devices.sqlite3"
    registry = DeviceRegistry(path, monotonic=lambda: clock[0])
    device = registry.pair("Phone")
    other = registry.pair("Tablet")
    opened = []
    connect = pairing.sqlite3.connect

    def counting_connect(*args, **kwargs):
        opened.append(args[0])
        return connect(*args, **kwargs)

    monkeypatch.setattr(pairing.sqlite3, "connect", counting_connect)
    policy = _policy(registry)
    session = legacy_session_cookie(_SECRET, device.device_id, 1_300)
    for _ in range(20):
        assert policy.verify_session(session)
    assert len(opened) == 1  # The first check read it; later checks reused that.

    # A revoke in this process takes effect at once.
    assert registry.revoke(device.device_id)
    assert not policy.verify_session(session)

    # One from another process (the CLI) changes the file, or else the
    # answer ages out after ACTIVE_CACHE_SECONDS.
    assert registry.is_active(other.device_id)
    assert DeviceRegistry(path).revoke(other.device_id)
    clock[0] += pairing.ACTIVE_CACHE_SECONDS + 1
    assert not registry.is_active(other.device_id)


def test_external_revoke_visible_while_wal_reader_holds_snapshot(tmp_path) -> None:
    """ADR-0007-01: a separate writer can revoke before WAL checkpoint."""
    path = tmp_path / "devices.sqlite3"
    registry = DeviceRegistry(path)
    device = registry.pair("Tablet")
    other = DeviceRegistry(path)
    with closing(sqlite3.connect(path)) as reader:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM paired_devices").fetchall()
        assert registry.is_active(device.device_id)
        assert other.revoke(device.device_id)
        assert not registry.is_active(device.device_id)
