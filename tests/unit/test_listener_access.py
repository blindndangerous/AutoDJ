"""Listener admission, uvicorn proxy resolution and durable bans."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from autodj.listener_access import (
    AddressLimitError,
    BannedAddressError,
    ListenerAccess,
    ListenerAuthLimiter,
    StationFullError,
    normalize_address,
    player_name,
    proxy_allowlist,
)


class FakeListener:
    closed = False

    def abort(self) -> None:
        self.closed = True


class FakeStream:
    def __init__(self) -> None:
        self.open: list[FakeListener] = []

    def add_listener(self, *, icy: bool) -> FakeListener:
        listener = FakeListener()
        self.open.append(listener)
        return listener

    def remove_listener(self, listener: FakeListener) -> None:
        listener.closed = True
        self.open.remove(listener)


def test_dropped_response_holds_address_slot_until_released(tmp_path: Path) -> None:
    access = ListenerAccess(tmp_path / "bans.json", max_per_address=1, max_total=1)
    stream = FakeStream()
    ident, listener = access.add(stream, "192.0.2.4", "player", icy=False)
    listener.abort()
    with pytest.raises(AddressLimitError):
        access.add(stream, "192.0.2.4", "player", icy=False)
    with pytest.raises(StationFullError):
        access.add(stream, "192.0.2.5", "player", icy=False)
    assert len(access.listeners()) == 1
    access.remove(ident)
    access.add(stream, "192.0.2.4", "player", icy=False)


@pytest.mark.parametrize("has_close_time", [True, False])
def test_closed_listener_without_response_release_is_reclaimed_after_grace(
    tmp_path: Path, has_close_time: bool
) -> None:
    now = [0.0]
    access = ListenerAccess(
        tmp_path / "bans.json", max_per_address=1, max_total=1, clock=lambda: now[0]
    )
    stream = FakeStream()
    ident, listener = access.add(stream, "192.0.2.4", "player", icy=False)
    listener.abort()
    if has_close_time:
        listener.closed_at = now[0]
    assert [item["id"] for item in access.listeners()] == [ident]
    now[0] = 29.0
    with pytest.raises(AddressLimitError):
        access.add(stream, "192.0.2.4", "player", icy=False)
    now[0] = 30.0
    assert access.listeners() == []
    assert listener not in stream.open
    replacement, _ = access.add(stream, "192.0.2.4", "player", icy=False)
    assert [item["id"] for item in access.listeners()] == [replacement]
    access.remove(ident)  # a late response release has no effect
    assert [item["id"] for item in access.listeners()] == [replacement]


def test_closed_listener_is_reclaimed_during_admission_without_a_listing(tmp_path: Path) -> None:
    now = [0.0]
    access = ListenerAccess(
        tmp_path / "bans.json", max_per_address=1, max_total=1, clock=lambda: now[0]
    )
    stream = FakeStream()
    _, listener = access.add(stream, "192.0.2.4", "player", icy=False)
    listener.abort()
    listener.closed_at = now[0]
    now[0] = 30.0
    access.add(stream, "192.0.2.4", "player", icy=False)
    assert listener not in stream.open
    assert len(access.listeners()) == 1


@pytest.mark.parametrize(
    ("peer", "headers", "trusted", "expected"),
    [
        ("198.51.100.5", [(b"x-forwarded-for", b"192.0.2.4")], ["198.51.100.0/24"], "192.0.2.4"),
        ("198.51.100.5", [(b"x-forwarded-for", b"192.0.2.4")], [], "198.51.100.5"),
        (
            "203.0.113.5",
            [(b"x-forwarded-for", b"192.0.2.4")],
            ["198.51.100.0/24"],
            "203.0.113.5",
        ),
        (
            "198.51.100.5",
            [(b"x-forwarded-for", b"garbage, 203.0.113.8, 198.51.100.6")],
            ["198.51.100.0/24"],
            "203.0.113.8",
        ),
        (
            "198.51.100.5",
            [(b"x-forwarded-for", b"garbage"), (b"x-forwarded-for", b"203.0.113.8, 198.51.100.6")],
            ["198.51.100.0/24"],
            "203.0.113.8",
        ),
        (
            "198.51.100.5",
            [(b"x-forwarded-for", b"203.0.113.8:4567")],
            ["198.51.100.0/24"],
            "203.0.113.8",
        ),
        (
            "::ffff:198.51.100.5",
            [(b"x-forwarded-for", b"::ffff:192.0.2.4")],
            ["198.51.100.0/24"],
            "192.0.2.4",
        ),
        ("198.51.100.5", [(b"forwarded", b"for=192.0.2.4")], ["198.51.100.0/24"], "198.51.100.5"),
        ("198.51.100.5", [(b"forwarded", b"by=x")], ["198.51.100.0/24"], "198.51.100.5"),
        ("198.51.100.5", [(b"forwarded", b"for=unknown")], ["198.51.100.0/24"], "198.51.100.5"),
        ("198.51.100.5", [(b"forwarded", b"for=_hidden")], ["198.51.100.0/24"], "198.51.100.5"),
    ],
)
def test_uvicorn_client_address(
    peer: str, headers: list[tuple[bytes, bytes]], trusted: list[str], expected: str
) -> None:
    observed = []

    async def app(scope, _receive, _send):
        observed.append(scope["client"][0])

    async def receive():
        return {"type": "http.disconnect"}

    async def send(_message):
        return None

    scope = {"type": "http", "client": (peer, 1234), "headers": headers, "scheme": "http"}
    middleware = ProxyHeadersMiddleware(app, trusted_hosts=proxy_allowlist(trusted))
    asyncio.run(middleware(scope, receive, send))
    assert normalize_address(observed[0]) == expected


def test_player_name_is_short_and_printable() -> None:
    assert player_name("VLC\r\nSecret") == "VLC Secret"
    assert len(player_name("x" * 200)) == 80
    assert player_name("") == "Unknown player"


def test_address_limit_kick_and_ban_survive_restart(tmp_path: Path) -> None:
    now = [1000.0]
    path = tmp_path / "listener_bans.json"
    access = ListenerAccess(path, 2, clock=lambda: now[0])
    stream = FakeStream()
    first, listener = access.add(stream, "192.0.2.4", "VLC", icy=False)
    second, _ = access.add(stream, "192.0.2.4", "Winamp", icy=True)
    with pytest.raises(AddressLimitError):
        access.add(stream, "192.0.2.4", "Third", icy=False)
    assert access.kick(first) == "192.0.2.4"
    assert listener.closed
    assert access.kick(first) is None
    assert [item["id"] for item in access.listeners()] == [second]

    access.ban("192.0.2.0/24", 60, "temporary")
    assert not stream.open
    with pytest.raises(BannedAddressError):
        access.add(stream, "192.0.2.4", "VLC", icy=False)
    reloaded = ListenerAccess(path, 2, clock=lambda: now[0])
    assert reloaded.banned("192.0.2.5")
    assert reloaded.bans()[0]["note"] == "temporary"
    now[0] += 3601
    assert not reloaded.banned("192.0.2.5")
    previous_revision = reloaded.revision
    reloaded.prune_expired()
    assert reloaded.revision == previous_revision + 1
    assert json.loads(path.read_text(encoding="utf-8")) == {"bans": []}


def test_a_bad_ban_row_is_skipped_and_the_valid_bans_stay(tmp_path: Path, caplog) -> None:
    path = tmp_path / "listener_bans.json"
    path.write_text(
        json.dumps(
            {
                "bans": [
                    {"address": "bad", "expires_at": None, "note": ""},
                    {"address": "192.0.2.0/24", "expires_at": None, "note": "keep"},
                ]
            }
        )
    )
    access = ListenerAccess(path, 3)
    assert [ban["note"] for ban in access.bans()] == ["keep"]
    assert access.banned("192.0.2.9")
    assert "Skipping listener ban 0" in caplog.text
    # The original is kept for repair; the live file holds only the valid rows.
    assert len(list(tmp_path.glob("listener_bans.json.*.bad"))) == 1
    assert [b["address"] for b in json.loads(path.read_text())["bans"]] == ["192.0.2.0/24"]


def test_an_unreadable_bans_file_is_set_aside_and_listeners_still_join(
    tmp_path: Path, caplog
) -> None:
    path = tmp_path / "listener_bans.json"
    path.write_text("broken")
    access = ListenerAccess(path, 3)
    access.add(FakeStream(), "192.0.2.4", "VLC", icy=False)
    assert "starting with no bans" in caplog.text
    assert len(list(tmp_path.glob("listener_bans.json.*.bad"))) == 1


def test_a_failed_copy_leaves_the_bans_file_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    path = tmp_path / "listener_bans.json"
    # One bad row, one active ban and one expired ban: both a repair rewrite
    # and the startup expiry prune would change the file.
    path.write_text(
        json.dumps(
            {
                "bans": [
                    {"address": "bad", "expires_at": None, "note": ""},
                    {"address": "192.0.2.0/24", "expires_at": None, "note": "active"},
                    {"address": "198.51.100.7", "expires_at": 10, "note": "expired"},
                ]
            }
        )
    )
    original = path.read_bytes()

    def no_copy(self: Path, data: bytes) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", no_copy)
    access = ListenerAccess(path, 3, clock=lambda: 1000.0)
    assert path.read_bytes() == original
    assert access.banned("192.0.2.9")
    assert not access.banned("198.51.100.7")
    assert "no copy was kept" in caplog.text


def test_a_huge_expiry_skips_only_its_row(tmp_path: Path) -> None:
    path = tmp_path / "listener_bans.json"
    path.write_text(
        '{"bans": [{"address": "198.51.100.7", "expires_at": 1' + "0" * 400 + ', "note": "big"},'
        ' {"address": "192.0.2.0/24", "expires_at": null, "note": "keep"}]}'
    )
    access = ListenerAccess(path, 3)
    assert [ban["note"] for ban in access.bans()] == ["keep"]


def test_deeply_nested_json_is_an_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / "listener_bans.json"
    path.write_text("[" * 100_000 + "]" * 100_000)
    access = ListenerAccess(path, 3)
    access.add(FakeStream(), "192.0.2.4", "VLC", icy=False)
    assert access.bans() == []
    assert len(list(tmp_path.glob("listener_bans.json.*.bad"))) == 1


def test_a_non_string_address_is_a_bad_row(tmp_path: Path) -> None:
    path = tmp_path / "listener_bans.json"
    path.write_text('{"bans": [{"address": true, "expires_at": null, "note": ""}]}')
    access = ListenerAccess(path, 3)
    assert access.bans() == []
    assert not access.banned("0.0.0.1")


def test_auth_limiter_resets_after_one_minute() -> None:
    now = [0.0]
    limiter = ListenerAuthLimiter(clock=lambda: now[0])
    for _ in range(5):
        limiter.failed("192.0.2.4")
    assert limiter.blocked("192.0.2.4")
    assert not limiter.blocked("192.0.2.5")
    now[0] = 60.0
    assert not limiter.blocked("192.0.2.4")


def test_auth_limiter_counts_an_ipv6_64_as_one_address() -> None:
    limiter = ListenerAuthLimiter(clock=lambda: 0.0)
    for i in range(5):
        limiter.failed(f"2001:db8:1:2::{i + 1:x}")
    assert limiter.blocked("2001:db8:1:2::ffff")
    assert limiter.blocked("2001:db8:1:2::/64")  # a caller's own /64 key
    assert not limiter.blocked("2001:db8:1:3::1")
    for _ in range(5):
        limiter.failed("::ffff:192.0.2.4")
    assert limiter.blocked("192.0.2.4")


def _kept(limiter: ListenerAuthLimiter) -> int:
    return len(limiter._counting) + len(limiter._locked)


def test_auth_limiter_keeps_a_bounded_number_of_addresses() -> None:
    """A flood from many addresses in one minute neither grows nor slows it."""
    limiter = ListenerAuthLimiter(clock=lambda: 0.0, max_keys=100)
    for _ in range(4):
        limiter.failed("192.0.2.5")  # one failure short of locked
    for i in range(1000):
        limiter.failed(f"2001:db8:{i:x}::1")
        assert _kept(limiter) <= 100
    # An address below the limit that failed least recently is the one forgotten.
    limiter.failed("192.0.2.5")
    assert not limiter.blocked("192.0.2.5")
    for _ in range(4):
        limiter.failed(f"2001:db8:{999:x}::2")
    assert limiter.blocked(f"2001:db8:{999:x}::3")


def test_a_flood_of_one_off_failures_never_unlocks_an_address() -> None:
    """Locked addresses stay locked for the minute, however many others fail once."""
    now = [0.0]
    limiter = ListenerAuthLimiter(clock=lambda: now[0], max_keys=100)
    for _ in range(5):
        limiter.failed("192.0.2.4")
    for i in range(5000):
        limiter.failed(f"2001:db8:{i:x}::1")
    assert _kept(limiter) <= 100
    assert limiter.blocked("192.0.2.4")
    now[0] = 60.0
    assert not limiter.blocked("192.0.2.4")


def test_auth_limiter_fails_closed_when_every_place_is_locked() -> None:
    now = [0.0]
    limiter = ListenerAuthLimiter(clock=lambda: now[0], max_keys=3)
    for n in range(3):
        for _ in range(5):
            limiter.failed(f"192.0.2.{n}")
    assert all(limiter.blocked(f"192.0.2.{n}") for n in range(3))
    # A new address cannot be counted, so it is refused rather than let in uncounted.
    assert limiter.blocked("198.51.100.7")
    for _ in range(10):
        limiter.failed("198.51.100.7")
    assert _kept(limiter) == 3
    assert limiter.blocked("198.51.100.7")
    now[0] = 60.0
    assert not limiter.blocked("198.51.100.7")


def test_mapped_ipv6_shares_ipv4_limit_and_ban(tmp_path: Path) -> None:
    assert proxy_allowlist(["::ffff:198.51.100.0/120"]) == proxy_allowlist(["198.51.100.0/24"])
    access = ListenerAccess(tmp_path / "bans.json", 1)
    stream = FakeStream()
    access.add(stream, "::ffff:192.0.2.4", "VLC", icy=False)
    assert access.listeners()[0]["address"] == "192.0.2.4"
    with pytest.raises(AddressLimitError):
        access.add(stream, "192.0.2.4", "VLC", icy=False)
    access.ban("::ffff:192.0.2.0/120", None)
    assert access.banned("192.0.2.4")
    assert access.bans()[0]["address"] == "192.0.2.0/24"


def test_pending_reservation_does_not_hold_registry_lock(tmp_path: Path) -> None:
    access = ListenerAccess(tmp_path / "bans.json", 1)
    started = threading.Event()
    release = threading.Event()

    class SlowStream(FakeStream):
        def add_listener(self, *, icy: bool) -> FakeListener:
            started.set()
            assert release.wait(5)
            return super().add_listener(icy=icy)

    stream = SlowStream()
    worker = threading.Thread(target=lambda: access.add(stream, "192.0.2.4", "VLC", icy=False))
    worker.start()
    assert started.wait(2)
    try:
        before = time.monotonic()
        assert not access.banned("192.0.2.4")
        assert time.monotonic() - before < 1
        with pytest.raises(AddressLimitError):
            access.add(stream, "192.0.2.4", "VLC", icy=False)
    finally:
        release.set()
        worker.join(timeout=2)
    assert not worker.is_alive()


def _through_proxy_headers(trusted: list[str], peer: str, headers: list) -> dict:
    from autodj.listener_access import forwarded_allow_ips

    seen: dict = {}

    async def app(scope, _receive, _send):
        seen.update(scope)

    async def receive():
        return {"type": "http.disconnect"}

    async def send(_message):
        return None

    scope = {"type": "http", "client": (peer, 1234), "headers": headers, "scheme": "http"}
    middleware = ProxyHeadersMiddleware(app, trusted_hosts=forwarded_allow_ips(trusted))
    asyncio.run(middleware(scope, receive, send))
    return seen


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1"])
def test_with_no_trusted_proxies_a_tls_proxy_on_this_machine_still_works(peer):
    from autodj.security import machine_transport_allowed

    proxied = [(b"x-forwarded-proto", b"https"), (b"x-forwarded-for", b"192.0.2.7")]
    scope = _through_proxy_headers([], peer, proxied)
    assert scope["scheme"] == "https"
    assert machine_transport_allowed(scope)
    # Plain HTTP through that proxy is still refused for machine tokens ...
    plain = _through_proxy_headers([], peer, [(b"x-forwarded-for", b"192.0.2.7")])
    assert not machine_transport_allowed(plain)
    # ... and a program on this machine with no proxy works as before.
    direct = _through_proxy_headers([], peer, [])
    assert machine_transport_allowed(direct)


def test_an_explicit_proxy_list_is_kept_as_configured():
    from autodj.listener_access import forwarded_allow_ips

    assert "127.0.0.1/32" not in forwarded_allow_ips(["10.0.0.0/8"])
    scope = _through_proxy_headers(["10.0.0.0/8"], "127.0.0.1", [(b"x-forwarded-proto", b"https")])
    assert scope["scheme"] == "http"
    # A LAN worker over HTTPS needs no proxy at all and is unaffected.
    from autodj.security import machine_transport_allowed

    lan = {"type": "http", "scheme": "https", "client": ("192.168.1.9", 5), "headers": []}
    assert machine_transport_allowed(lan)


def test_trusted_proxies_come_from_config_then_the_environment_with_warnings() -> None:
    from autodj.listener_access import trusted_proxy_setting

    allow, warnings = trusted_proxy_setting([], {})
    assert "127.0.0.1/32" in allow and warnings == []
    allow, warnings = trusted_proxy_setting([], {"FORWARDED_ALLOW_IPS": "10.0.0.5, ::1"})
    assert allow == "10.0.0.5, ::1"
    assert len(warnings) == 1 and "from 10.0.0.5" in warnings[0]
    assert "terminate TLS" in warnings[0] and "X-Forwarded-For" in warnings[0]
    allow, warnings = trusted_proxy_setting(["192.168.1.10"], {"FORWARDED_ALLOW_IPS": "*"})
    assert "192.168.1.10/32" in allow
    assert warnings[0].startswith("Ignoring FORWARDED_ALLOW_IPS")
    assert "from 192.168.1.10" in warnings[1]
    assert trusted_proxy_setting(["127.0.0.1"], {})[1] == []
    _allow, warnings = trusted_proxy_setting([], {"FORWARDED_ALLOW_IPS": "*"})
    assert "from *" in warnings[0]


def test_max_listeners_counts_every_format_together(tmp_path: Path) -> None:
    """``max_listeners`` holds across MP3, AAC and Opus, not per format (#50)."""
    access = ListenerAccess(tmp_path / "bans.json", 0, max_total=3)
    mp3, aac, opus = FakeStream(), FakeStream(), FakeStream()
    first, _ = access.add(mp3, "192.0.2.4", "VLC", icy=False)
    second, _ = access.add(aac, "192.0.2.5", "Phone", icy=False, fmt="aac")
    access.add(opus, "192.0.2.6", "Browser", icy=False, fmt="opus")
    with pytest.raises(StationFullError):
        access.add(mp3, "192.0.2.7", "VLC", icy=False)
    with pytest.raises(StationFullError):
        access.add(opus, "192.0.2.7", "VLC", icy=False, fmt="opus")
    assert [item["format"] for item in access.listeners()] == ["mp3", "aac", "opus"]
    # A listener that leaves frees a place on any format.
    access.remove(first)
    access.add(opus, "192.0.2.7", "VLC", icy=False, fmt="opus")
    # A closed listener still owns its slot until its response releases it.
    aac.open[0].closed = True
    with pytest.raises(StationFullError):
        access.add(mp3, "192.0.2.8", "VLC", icy=False)
    access.remove(second)
    access.add(mp3, "192.0.2.8", "VLC", icy=False)
