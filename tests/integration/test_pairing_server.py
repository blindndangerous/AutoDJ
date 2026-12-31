from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from autodj.pairing import DeviceRegistry
from autodj.server import _version_info
from tests._layout import point_index
from tests._server import create_app

_SECRET = "pairing-secret-that-is-at-least-32-bytes"


def _paired_client(bridge, tmp_path) -> tuple[TestClient, DeviceRegistry]:
    bridge.player._cfg.server.access_token = _SECRET
    point_index(bridge.player._cfg.index, tmp_path)
    bridge.player._cfg.index.index_dir = tmp_path
    app = create_app(bridge)
    app.state.security_policy.now = lambda: 1_000
    app.state.device_registry._now = lambda: 1_000
    return TestClient(app), app.state.device_registry


def test_browser_pairs_once_and_reuses_device_session(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]

    response = client.post(
        "/api/pair",
        json={"code": code, "device_name": "Kitchen tablet"},
    )

    assert response.status_code == 200
    device_id = response.json()["device_id"]
    assert registry.is_active(device_id)
    assert client.get("/api/status").status_code == 200
    status = client.get("/api/auth/status").json()
    assert {key: status[key] for key in ("required", "authenticated", "pairing", "device_id")} == {
        "required": True,
        "authenticated": True,
        "pairing": True,
        "device_id": device_id,
    }
    assert isinstance(status["pairing_refresh_seconds"], int)
    assert status["pairing_refresh_seconds"] > 0


def test_pairing_duration_is_strict_and_sets_device_deadline(bridge, tmp_path) -> None:
    """ADR-0007-16: finite pairings use the selected idle duration."""
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    response = client.post(
        "/api/pair",
        json={"code": code, "device_name": "Kitchen tablet", "pair_for_days": 7},
    )

    assert response.status_code == 200
    device = registry.list_devices()[0]
    assert device.idle_timeout_seconds == 7 * 24 * 60 * 60
    assert device.pairing_expires_at == 1_000 + 7 * 24 * 60 * 60
    assert "Max-Age=604800" in response.headers["set-cookie"]

    for days in (1, 30, 90):
        code = client.app.state.request_pairing_code()[0]
        selected = client.post(
            "/api/pair",
            json={"code": code, "device_name": f"Browser {days}", "pair_for_days": days},
        )
        assert selected.status_code == 200
        assert registry.list_devices()[-1].idle_timeout_seconds == days * 86_400


def test_pairing_defaults_to_until_revoked_cookie_and_device_expiry(bridge, tmp_path) -> None:
    """ADR-0007-16: an unconfigured pairing lasts until revoked."""
    client, _registry = _paired_client(bridge, tmp_path)
    response = client.post(
        "/api/pair",
        json={"code": client.app.state.request_pairing_code()[0], "device_name": "Browser"},
    )

    assert response.status_code == 200
    assert "Max-Age=34560000" in response.headers["set-cookie"]
    devices = client.get("/api/devices").json()["devices"]
    assert devices[0]["pairing_expires_at"] is None


def test_default_pairing_survives_91_days_and_restart_until_revoked(bridge, tmp_path) -> None:
    """ADR-0007-16: an untimed pairing survives restart until explicitly revoked."""
    client, registry = _paired_client(bridge, tmp_path)
    clock = [1_000.0]
    registry._now = lambda: clock[0]
    client.app.state.security_policy.now = lambda: clock[0]
    paired = client.post(
        "/api/pair",
        json={
            "code": client.app.state.request_pairing_code()[0],
            "device_name": "Browser",
        },
    )
    assert paired.status_code == 200
    device_id = paired.json()["device_id"]
    cookie = client.cookies["autodj_session"]
    client.close()

    clock[0] += 91 * 24 * 60 * 60
    # Keep the production-style signing key stable while recreating the app
    # against its existing paired-device database.
    bridge.player._cfg.server.access_token = _SECRET
    restarted = create_app(bridge)
    restarted.state.security_policy.now = lambda: clock[0]
    restarted.state.device_registry._now = lambda: clock[0]
    resumed = TestClient(restarted)
    resumed.cookies.set("autodj_session", cookie, domain="testserver.local", path="/")

    assert resumed.get("/api/status").status_code == 200
    current = resumed.get("/api/devices").json()["devices"]
    assert current[0]["device_id"] == device_id
    assert current[0]["pairing_expires_at"] is None
    clock[0] += 310 * 24 * 60 * 60
    assert not restarted.state.security_policy.verify_session(cookie)
    assert resumed.get("/api/status").status_code == 200
    assert resumed.delete(f"/api/devices/{device_id}").json()["signed_out"] is True
    assert resumed.get("/api/status").status_code == 401


def test_pairing_rejects_invalid_duration_without_using_code(bridge, tmp_path) -> None:
    """ADR-0007-16: duration accepts only the documented choices or null."""
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]

    for invalid in (0, 2, "7", False, []):
        response = client.post(
            "/api/pair",
            json={"code": code, "device_name": "Browser", "pair_for_days": invalid},
        )
        assert response.status_code == 422
        assert registry.list_devices() == []

    assert (
        client.post(
            "/api/pair",
            json={"code": code, "device_name": "Browser", "pair_for_days": None},
        ).status_code
        == 200
    )


def test_finite_pairing_expiry_slides_with_authenticated_use(bridge, tmp_path) -> None:
    """ADR-0007-16: valid finite browser sessions renew their idle window."""
    client, registry = _paired_client(bridge, tmp_path)
    clock = [1_000.0]
    registry._now = lambda: clock[0]
    client.app.state.security_policy.now = lambda: clock[0]
    response = client.post(
        "/api/pair",
        json={
            "code": client.app.state.request_pairing_code()[0],
            "device_name": "Browser",
            "pair_for_days": 1,
        },
    )
    assert response.status_code == 200
    original_cookie = client.cookies["autodj_session"]

    clock[0] += 12 * 60 * 60
    assert client.get("/api/status").status_code == 200
    assert client.cookies["autodj_session"] != original_cookie
    assert registry.list_devices()[0].pairing_expires_at == int(clock[0]) + 86_400


def test_finite_pairing_expires_after_inactivity(bridge, tmp_path) -> None:
    """ADR-0007-16: a timed device cannot revive after its idle deadline."""
    client, registry = _paired_client(bridge, tmp_path)
    clock = [1_000.0]
    registry._now = lambda: clock[0]
    client.app.state.security_policy.now = lambda: clock[0]
    paired = client.post(
        "/api/pair",
        json={
            "code": client.app.state.request_pairing_code()[0],
            "device_name": "Browser",
            "pair_for_days": 1,
        },
    ).json()
    clock[0] += 86_401

    assert client.get("/api/status").status_code == 401
    assert not registry.is_active(paired["device_id"])


def test_invalid_pairing_code_cannot_create_device(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)

    response = client.post(
        "/api/pair",
        json={"code": "00000000", "device_name": "Unknown browser"},
    )

    assert response.status_code == 401
    assert registry.list_devices() == []


def test_malformed_pairing_code_skips_nonce_lookup(bridge, tmp_path, monkeypatch) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    lookup = MagicMock(wraps=registry.pairing_nonce)
    monkeypatch.setattr(registry, "pairing_nonce", lookup)

    for code in ("1234567", "1234567x", "１２３４５６７８"):
        response = client.post("/api/pair", json={"code": code, "device_name": "Tablet"})
        assert response.status_code == 401
    lookup.assert_not_called()


def test_client_locked_during_nonce_lookup_gets_429(bridge, tmp_path, monkeypatch) -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_CLIENT

    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    nonce = registry.pairing_nonce()
    policy = client.app.state.security_policy

    def lookup():
        # Other submissions reach the limit while this request waits for its nonce.
        for _ in range(PAIRING_MAX_FAILURES_PER_CLIENT):
            policy.verify_pairing_code("00000000", "testclient", nonce=None)
        return nonce

    monkeypatch.setattr(registry, "pairing_nonce", lookup)
    response = client.post("/api/pair", json={"code": code, "device_name": "Tablet"})
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "200"
    assert registry.list_devices() == []


def test_revoked_device_loses_api_access_without_server_restart(bridge, tmp_path) -> None:
    """ADR-0007-01."""
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    paired = client.post(
        "/api/pair",
        json={"code": code, "device_name": "Old phone"},
    ).json()

    assert registry.revoke(paired["device_id"])
    assert client.get("/api/status").status_code == 401
    status = client.get("/api/auth/status").json()
    assert status["authenticated"] is False
    assert status["device_id"] is None


def test_pairing_rejects_oversized_body_before_json_parsing(bridge, tmp_path) -> None:
    """ADR-0007-03."""
    client, registry = _paired_client(bridge, tmp_path)

    response = client.post(
        "/api/pair",
        content=b"x" * 5_000,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert registry.list_devices() == []


def test_pairing_rejects_untrusted_browser_origin(bridge, tmp_path) -> None:
    """ADR-0007-03."""
    client, registry = _paired_client(bridge, tmp_path)

    response = client.post(
        "/api/pair",
        json={
            "code": client.app.state.request_pairing_code()[0],
            "device_name": "Unknown browser",
        },
        headers={"Origin": "http://evil.example"},
    )

    assert response.status_code == 403
    assert registry.list_devices() == []


def test_pairing_is_disabled_for_anonymous_loopback_server(bridge) -> None:
    client = TestClient(create_app(bridge))

    response = client.post(
        "/api/pair",
        json={"code": "12345678", "device_name": "Unused browser"},
    )

    assert response.status_code == 409


def test_mock_secret_does_not_create_registry_paths(bridge, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    bridge.player._cfg.server.access_token = MagicMock()
    bridge.player._cfg.index.index_dir = MagicMock()

    app = create_app(bridge)

    assert app.state.device_registry is None
    assert list(tmp_path.iterdir()) == []


def test_pairing_rejects_unsafe_device_name_without_creating_identity(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)

    response = client.post(
        "/api/pair",
        json={
            "code": client.app.state.request_pairing_code()[0],
            "device_name": "hidden\u202ename",
        },
    )

    assert response.status_code == 422
    assert registry.list_devices() == []


def test_legacy_login_endpoint_is_removed(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    paired = client.post(
        "/api/pair",
        json={"code": code, "device_name": "Current browser"},
    )

    response = client.post("/api/login", json={"token": _SECRET})

    assert paired.status_code == 200
    assert response.status_code == 404
    assert [device.name for device in registry.list_devices()] == ["Current browser"]


def test_pairing_and_auth_status_keep_sqlite_off_the_event_loop(
    bridge, tmp_path, monkeypatch
) -> None:
    import asyncio

    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    connect = registry._connect
    connections = 0

    def checked_connect():
        nonlocal connections
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            connections += 1
            return connect()
        raise AssertionError("SQLite opened on the event loop")

    monkeypatch.setattr(registry, "_connect", checked_connect)
    assert client.post("/api/pair", json={"code": code, "device_name": "Den"}).status_code == 200
    assert connections > 0
    connections = 0
    assert client.get("/api/auth/status").json()["authenticated"] is True
    assert connections > 0


def test_locked_out_client_gets_429_with_retry_after_even_for_the_right_code(
    bridge, tmp_path
) -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_CLIENT

    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    wrong = "00000000" if code != "00000000" else "11111111"

    for _ in range(PAIRING_MAX_FAILURES_PER_CLIENT):
        assert client.post("/api/pair", json={"code": wrong, "device_name": "x"}).status_code == 401
    response = client.post("/api/pair", json={"code": code, "device_name": "Real"})

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "200"
    assert "Try again in 200 seconds" in response.json()["detail"]
    assert registry.list_devices() == []


def test_paused_pairing_tells_the_user_to_wait_for_a_new_code(bridge, tmp_path) -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_WINDOW

    client, _registry = _paired_client(bridge, tmp_path)
    policy = client.app.state.security_policy
    for attempt in range(PAIRING_MAX_FAILURES_PER_WINDOW):
        policy.verify_pairing_code("00000000", f"10.9.0.{attempt}", nonce=None)

    response = client.post(
        "/api/pair",
        json={"code": client.app.state.request_pairing_code()[0], "device_name": "Real"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "200"
    assert response.json()["detail"] == (
        "Pairing is paused after too many wrong codes. Try again in 200 seconds with a new code."
    )


def test_healthz_and_version_hide_details_until_paired(bridge, tmp_path, monkeypatch) -> None:
    """Under pairing, the track count, commit, its link and build time need a session."""
    _version_info.cache_clear()
    monkeypatch.setattr("autodj.server._git_commit", lambda: None)
    monkeypatch.setenv("AUTODJ_COMMIT", "1a2b3c4")
    client, _registry = _paired_client(bridge, tmp_path)

    try:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert set(client.get("/api/version").json()) == {"version"}

        code = client.app.state.request_pairing_code()[0]
        paired = client.post("/api/pair", json={"code": code, "device_name": "Kitchen tablet"})
        assert paired.status_code == 200

        assert set(client.get("/healthz").json()) == {"status", "tracks"}
        info = client.get("/api/version").json()
        assert set(info) == {"version", "commit", "built_at", "commit_url"}
        assert info["commit"] == "1a2b3c4"
        assert info["commit_url"] == "https://github.com/blindndangerous/AutoDJ/commit/1a2b3c4"
    finally:
        _version_info.cache_clear()


def test_healthz_answers_503_for_a_silent_station_and_names_it_only_once_paired(
    bridge, tmp_path, monkeypatch
) -> None:
    """ADR-0004-32: the container health check sees dead air; a stranger learns no more."""
    client, _registry = _paired_client(bridge, tmp_path)
    monkeypatch.setattr(type(client.app.state.stations), "silent_station", lambda _self: "default")
    try:
        answer = client.get("/healthz")
        assert answer.status_code == 503
        assert answer.json() == {"status": "silent"}

        code = client.app.state.request_pairing_code()[0]
        paired = client.post("/api/pair", json={"code": code, "device_name": "Kitchen tablet"})
        assert paired.status_code == 200

        answer = client.get("/healthz")
        assert answer.status_code == 503
        assert answer.json()["silent_station"] == "default"
    finally:
        client.close()


def _pair(client: TestClient, name: str) -> str:
    code = client.app.state.request_pairing_code()[0]
    response = client.post("/api/pair", json={"code": code, "device_name": name})
    assert response.status_code == 200
    return response.json()["device_id"]


def test_devices_list_marks_this_browser_and_needs_a_session(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    other = registry.pair("Old phone")
    assert client.get("/api/devices").status_code == 401

    this = _pair(client, "Kitchen tablet")
    body = client.get("/api/devices").json()

    assert body["pairing"] is True
    assert [(d["name"], d["current"]) for d in body["devices"]] == [
        ("Old phone", False),
        ("Kitchen tablet", True),
    ]
    assert {d["device_id"] for d in body["devices"]} == {other.device_id, this}
    current = next(device for device in body["devices"] if device["current"])
    assert current["pairing_expires_at"] is None
    assert "pairing_expires_at" not in body["devices"][0]


def test_revoking_another_device_keeps_this_session(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    other = registry.pair("Old phone")
    _pair(client, "Kitchen tablet")

    response = client.delete(f"/api/devices/{other.device_id}")

    assert response.json() == {"revoked": other.device_id, "signed_out": False}
    assert not registry.is_active(other.device_id)
    assert client.get("/api/status").status_code == 200
    assert [d["name"] for d in client.get("/api/devices").json()["devices"]] == ["Kitchen tablet"]
    assert client.delete(f"/api/devices/{other.device_id}").status_code == 404


def test_revoking_this_device_signs_this_browser_out(bridge, tmp_path) -> None:
    client, _registry = _paired_client(bridge, tmp_path)
    this = _pair(client, "Kitchen tablet")

    response = client.delete(f"/api/devices/{this}")

    assert response.json()["signed_out"] is True
    assert "autodj_session" not in client.cookies
    assert client.get("/api/status").status_code == 401


def test_sign_out_revokes_this_device(bridge, tmp_path) -> None:
    """Deleting only the cookie left the device paired for 90 more days."""
    client, registry = _paired_client(bridge, tmp_path)
    this = _pair(client, "Kitchen tablet")

    assert client.post("/api/logout").status_code == 200

    assert not registry.is_active(this)
    assert client.get("/api/status").status_code == 401


def test_device_routes_without_pairing_say_so(client) -> None:
    assert client.get("/api/devices").json() == {"pairing": False, "devices": []}
    assert client.delete(f"/api/devices/{'a' * 32}").status_code == 409
    assert client.patch(f"/api/devices/{'a' * 32}", json={"name": "Phone"}).status_code == 409
    assert client.post("/api/pairing-code").status_code == 409


def test_rename_device_needs_a_session_and_validates_the_name(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    other = registry.pair("Old phone")
    url = f"/api/devices/{other.device_id}"
    assert client.patch(url, json={"name": "Hall speaker"}).status_code == 401

    _pair(client, "Kitchen tablet")
    renamed = client.patch(url, json={"name": "  Hall speaker "})

    assert renamed.json() == {"device_id": other.device_id, "name": "Hall speaker"}
    assert [d["name"] for d in client.get("/api/devices").json()["devices"]] == [
        "Hall speaker",
        "Kitchen tablet",
    ]
    for bad in ("", "   ", "x" * 65, "two\nlines"):
        assert client.patch(url, json={"name": bad}).status_code == 422
    registry.revoke(other.device_id)
    assert client.patch(url, json={"name": "Back again"}).status_code == 404
    assert client.patch(f"/api/devices/{'f' * 32}", json={"name": "Nobody"}).status_code == 404
    assert client.patch("/api/devices/not-a-device", json={"name": "Nobody"}).status_code == 404


def test_paired_browser_can_show_the_pairing_code(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    policy = client.app.state.security_policy
    assert client.post("/api/pairing-code").status_code == 401

    _pair(client, "Kitchen tablet")
    response = client.post("/api/pairing-code")

    assert response.headers["cache-control"] == "no-store"
    nonce = registry.pairing_nonce()
    assert nonce is not None
    # now() is 1000: window 900..1200, then the grace window to 1500.
    assert response.json() == {
        "code": policy.pairing_code_now(lambda _expires_at, _codes: nonce)[0],
        "valid_seconds": 500,
        "next_code_seconds": 200,
    }


def test_showing_the_pairing_code_needs_post_from_a_trusted_origin(bridge, tmp_path) -> None:
    """ADR-0007-18: a page on another origin cannot open a pairing request."""
    client, registry = _paired_client(bridge, tmp_path)
    _pair(client, "Kitchen tablet")

    # A GET skips the Origin check, so the route must not answer one.
    assert client.get("/api/pairing-code").status_code == 405
    foreign = client.post("/api/pairing-code", headers={"Origin": "http://evil.example"})

    assert foreign.status_code == 403
    assert "code" not in foreign.text
    assert registry.pairing_nonce() is None


def test_pairing_code_while_paused_says_to_wait(bridge, tmp_path) -> None:
    from autodj.security import PAIRING_MAX_FAILURES_PER_WINDOW

    client, _registry = _paired_client(bridge, tmp_path)
    _pair(client, "Kitchen tablet")
    policy = client.app.state.security_policy
    for index in range(PAIRING_MAX_FAILURES_PER_WINDOW):
        policy.verify_pairing_code("00000000", f"10.0.0.{index}", nonce=None)

    response = client.post("/api/pairing-code")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "200"
    assert "paused" in response.json()["detail"]


def test_right_code_does_not_pair_until_someone_asks_for_one(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    policy = client.app.state.security_policy
    code = policy.pairing_code_now(lambda _expires_at, _codes: "n" * 32)[0]

    response = client.post("/api/pair", json={"code": code, "device_name": "Unasked"})

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or expired pairing code"
    assert registry.list_devices() == []


def test_each_requested_code_pairs_one_device(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]
    other = TestClient(client.app)

    first = client.post("/api/pair", json={"code": code, "device_name": "Kitchen tablet"})
    second = other.post("/api/pair", json={"code": code, "device_name": "Second phone"})

    assert first.status_code == 200
    assert second.status_code == 401
    assert [device.name for device in registry.list_devices()] == ["Kitchen tablet"]


def test_a_paired_browser_showing_the_code_lets_one_more_device_pair(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    _pair(client, "Kitchen tablet")
    code = client.post("/api/pairing-code").json()["code"]

    new = TestClient(client.app).post("/api/pair", json={"code": code, "device_name": "Den"})
    again = TestClient(client.app).post("/api/pair", json={"code": code, "device_name": "Hall"})

    assert new.status_code == 200
    assert again.status_code == 401
    assert [device.name for device in registry.list_devices()] == ["Kitchen tablet", "Den"]


def test_used_code_does_not_pair_again_when_a_new_code_is_asked_for(bridge, tmp_path) -> None:
    """ADR-0007-19: a used code stays used while it is still in its window."""
    client, registry = _paired_client(bridge, tmp_path)
    _pair(client, "Kitchen tablet")
    used = client.post("/api/pairing-code").json()["code"]
    assert (
        TestClient(client.app)
        .post("/api/pair", json={"code": used, "device_name": "Den"})
        .status_code
        == 200
    )

    fresh = client.post("/api/pairing-code").json()["code"]
    replay = TestClient(client.app).post("/api/pair", json={"code": used, "device_name": "Hall"})

    assert fresh != used
    assert replay.status_code == 401
    assert [device.name for device in registry.list_devices()] == ["Kitchen tablet", "Den"]


def test_bad_device_name_does_not_use_up_the_code(bridge, tmp_path) -> None:
    client, registry = _paired_client(bridge, tmp_path)
    code = client.app.state.request_pairing_code()[0]

    bad = client.post("/api/pair", json={"code": code, "device_name": "   "})
    good = client.post("/api/pair", json={"code": code, "device_name": "Den"})

    assert bad.status_code == 422
    assert good.status_code == 200
    assert [device.name for device in registry.list_devices()] == ["Den"]
