"""Public metadata and webhook isolation."""

from __future__ import annotations

import io
import socket
import ssl
import threading
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from autodj.config import (
    DmcaConfig,
    NowPlayingConfig,
    WebhookConfig,
    load_config,
    move_station_tables,
)
from autodj.nowplaying import NowPlaying
from autodj.webhooks import (
    MAX_RETRY_AFTER_S,
    WebhookWorker,
    _post,
    _retry_after,
    webhook_body,
)


def test_snapshot_exposes_metadata_without_paths() -> None:
    current = SimpleNamespace(
        artist="Artist", title="Song", album="Album", length=180, path="secret"
    )
    next_track = SimpleNamespace(
        artist="Next", title="Later", album="Other", length=200, path="private"
    )
    cfg = SimpleNamespace(
        stream=SimpleNamespace(station_name="Station"),
        nowplaying=NowPlayingConfig(show_next=False, history_limit=1),
    )
    history_snapshot = Mock(
        return_value=[
            {
                "artist": "Old",
                "title": "Earlier",
                "duration": 90,
                "played_at": "2026-01-01T00:00:00+00:00",
                "path": "C:/Music/private.flac",
                "event_id": "private-event-1",
            },
            {
                "artist": "Artist",
                "title": "Song",
                "duration": 180,
                "played_at": "2026-01-01T01:00:00+00:00",
                "path": "C:/Music/current.flac",
                "event_id": "private-event-2",
            },
        ]
    )
    bridge = SimpleNamespace(
        _open_play=(current, {"played_at": "2026-01-01T01:00:00+00:00"}),
        player=SimpleNamespace(
            _cfg=cfg,
            _state=SimpleNamespace(current_track=current, next_track=next_track),
            _playback_pos=[220500],
            _current_sr=44100,
        ),
        stream=SimpleNamespace(listener_count=3),
        history_snapshot=history_snapshot,
    )
    feed = NowPlaying(bridge, timezone="UTC")
    payload = feed.snapshot()
    assert payload["schema"] == 2
    assert payload["next_track"] is None
    assert payload["listener_count"] == 3
    assert payload["history"][0]["title"] == "Earlier"
    assert payload["history"] == [
        {
            "artist": "Old",
            "title": "Earlier",
            "duration": 90,
            "played_at": "2026-01-01T00:00:00+00:00",
        }
    ]
    assert payload["current_track"]["album"] == "Album"
    assert feed.snapshot()["current_track"]["elapsed"] == 5
    assert "secret" not in str(payload) and "private" not in str(payload)
    generic_webhook = webhook_body(WebhookConfig("https://example.com/token"), payload)
    assert generic_webhook["history"] == payload["history"]
    assert "private-event-1" not in str(generic_webhook)
    feed.snapshot()
    history_snapshot.assert_called_once()


def test_webhook_urls_are_local_only_and_redacted(tmp_path) -> None:
    shared = tmp_path / "config.toml"
    index_dir = (tmp_path / "index").as_posix()
    shared.write_text(
        f'[index]\nindex_dir = "{index_dir}"\n[[webhooks]]\nurl = "https://example.com/token"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"config\.local\.toml"):
        load_config(shared, environ={})
    shared.write_text(f'[index]\nindex_dir = "{index_dir}"\n', encoding="utf-8")
    (tmp_path / "config.local.toml").write_text(
        '[[webhooks]]\nurl = "https://example.com/token"\nformat = "discord"\n', encoding="utf-8"
    )
    legacy = load_config(shared, environ={})
    assert move_station_tables(legacy)
    cfg = load_config(shared, environ={})
    assert cfg.default_station is not None
    config = cfg.default_station.cfg.webhooks[0]
    assert "token" not in repr(config)
    assert WebhookWorker((config,)).status()[0] == {
        "index": 0,
        "host": "example.com",
        "format": "discord",
        "result": "Not sent",
    }


def test_webhook_payload_formats_and_retry() -> None:
    assert _retry_after("2") == 2
    assert _retry_after("invalid") is None
    config = WebhookConfig("https://example.com/token")
    payload = {"station_name": "Station", "current_track": {"artist": "A", "title": "T"}}
    assert webhook_body(config, payload)["event"] == "track_change"
    discord = webhook_body(WebhookConfig("https://example.com", "discord"), payload)
    assert discord["embeds"][0]["description"] == "A — T"
    worker = WebhookWorker((config,))
    with patch("autodj.webhooks._post", side_effect=[(False, 0), (True, None)]) as send:
        worker.start()
        assert worker.submit(payload) is None
        deadline = time.monotonic() + 2
        while worker.status()[0]["result"] != "Delivered" and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.close()
    assert send.call_count == 2
    assert worker.status()[0]["result"] == "Delivered"


def test_show_next_is_off_by_default() -> None:
    assert NowPlayingConfig().show_next is False


@pytest.mark.parametrize(("dmca", "shown"), [(False, True), (True, False)])
def test_dmca_mode_never_shows_the_next_song(dmca: bool, shown: bool) -> None:
    song = SimpleNamespace(artist="Next", title="Later", album="Other", length=200, path="p")
    cfg = SimpleNamespace(
        stream=SimpleNamespace(station_name="Station"),
        nowplaying=NowPlayingConfig(show_next=True),
        dmca=DmcaConfig(enabled=dmca),
    )
    bridge = SimpleNamespace(
        player=SimpleNamespace(
            _cfg=cfg, _state=SimpleNamespace(current_track=None, next_track=song)
        ),
        stream=None,
        history_snapshot=lambda: [],
    )
    payload = NowPlaying(bridge, timezone="UTC").refresh()
    assert (payload["next_track"] is not None) is shown


def test_a_test_send_is_tried_once_and_reports_failure() -> None:
    worker = WebhookWorker((WebhookConfig("https://example.com/token"),))
    with patch("autodj.webhooks._post", return_value=(False, None)) as send:
        worker.start()
        result = worker.submit({"station_name": "S"}, 0)
        assert result is not None and result.result(timeout=2) is False
        worker.close()
    assert send.call_count == 1
    assert worker.status()[0]["result"] == "Delivery failed"


def test_retry_after_is_capped(monkeypatch) -> None:
    worker = WebhookWorker((WebhookConfig("https://example.com/token"),))
    waits: list[float] = []

    def wait_for(_predicate, timeout):
        waits.append(timeout)
        return False

    monkeypatch.setattr(worker._condition, "wait_for", wait_for)
    with patch("autodj.webhooks._post", side_effect=[(False, 3600.0), (False, None), (True, None)]):
        assert worker._deliver(0, {"station_name": "S"}) is True
    assert MAX_RETRY_AFTER_S <= waits[0] < MAX_RETRY_AFTER_S + 1
    assert 4 <= waits[1] < 5


def test_slow_destination_does_not_hold_up_another() -> None:
    slow, fast = WebhookConfig("https://slow.example/a"), WebhookConfig("https://fast.example/b")
    release = threading.Event()

    def send(config, _payload):
        if config is slow:
            assert release.wait(2)
        return True, None

    worker = WebhookWorker((slow, fast))
    with patch("autodj.webhooks._post", side_effect=send):
        worker.start()
        worker.submit({"station_name": "S"})
        result = worker.submit({"station_name": "S"}, 1)
        assert result is not None and result.result(timeout=1) is True
        release.set()
        worker.close()


def test_track_change_answers_a_waiting_test_and_close_answers_the_rest() -> None:
    worker = WebhookWorker((WebhookConfig("https://example.com/token"),))
    waiting = worker.submit({"station_name": "test"}, 0)
    worker.submit({"station_name": "track"})
    assert waiting is not None and not waiting.done()
    cancelled = worker.submit({"station_name": "again"}, 0)
    assert waiting.result(timeout=0) is False
    assert cancelled is not None and cancelled.cancel()
    worker.submit({"station_name": "replaces a cancelled test"}, 0)
    later = worker.submit({"station_name": "last"}, 0)
    worker.close()
    assert later is not None and later.result(timeout=0) is False
    closed = worker.submit({"station_name": "after close"}, 0)
    assert closed is not None and closed.result(timeout=0) is False


def test_rate_limit_retry_after_and_latest_pending_payload() -> None:
    config = WebhookConfig("http://example.com/token")
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(
        b"HTTP/1.1 429 Too Many Requests\r\nRetry-After: 3\r\n\r\n"
    )
    with patch("autodj.webhooks.connect_safe_socket", return_value=sock):
        assert _post(config, {"current_track": None}) == (False, 3)

    entered = threading.Event()
    release = threading.Event()
    sent: list[str] = []

    def send(_config, payload):
        sent.append(payload["station_name"])
        if len(sent) == 1:
            entered.set()
            assert release.wait(2)
            return False, None
        return True, None

    worker = WebhookWorker((config,))
    with patch("autodj.webhooks._post", side_effect=send):
        worker.start()
        first = worker.submit({"station_name": "old"}, 0)
        assert entered.wait(2)
        second = worker.submit({"station_name": "new"}, 0)
        release.set()
        assert first is not None and first.result(timeout=2) is False
        assert second is not None and second.result(timeout=2) is True
        worker.close()
    assert sent == ["old", "new"]


@pytest.mark.parametrize("host", ["169.254.169.254", "0.0.0.0", "224.0.0.1", "[fd00:ec2::254]"])
def test_a_webhook_never_posts_to_a_restricted_address(host: str) -> None:
    config = WebhookConfig(f"http://{host}/hook")
    with patch("socket.socket") as sock, pytest.raises(ValueError, match="restricted"):
        _post(config, {"current_track": None})
    sock.assert_not_called()


@pytest.mark.parametrize(("reply", "success"), [(b"200 OK", True), (b"302 Found", False)])
def test_webhook_posts_to_a_lan_address_without_following_redirects(reply, success) -> None:
    config = WebhookConfig("http://192.168.1.20:8123/hook")
    with patch("socket.socket") as socket_factory:
        sock = socket_factory.return_value
        sock.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 " + reply + b"\r\nLocation: http://example.com/other\r\n\r\n"
        )
        assert _post(config, {"current_track": None}) == (success, None)
        sock.connect.assert_called_once_with(("192.168.1.20", 8123))


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_webhook_connects_to_the_vetted_address(scheme, monkeypatch) -> None:
    ips = iter(["93.184.216.34", "127.0.0.1"])

    def resolve(host, port, *args, **kwargs):
        assert host == "example.com"
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", port, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(ips), port)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv(f"{scheme}_proxy", "http://proxy.invalid:3128")
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(b"HTTP/1.1 204 No Content\r\n\r\n")
    monkeypatch.setattr(socket, "socket", Mock(side_effect=[OSError("IPv6 unavailable"), sock]))
    alpn = Mock()
    monkeypatch.setattr(ssl.SSLContext, "set_alpn_protocols", alpn)
    tls_names = []

    def wrap(context, raw, *, server_hostname):
        alpn.assert_called_once_with(["http/1.1"])
        assert context.check_hostname
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert raw is sock
        tls_names.append(server_hostname)
        return raw

    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", wrap)
    config = WebhookConfig(f"{scheme}://example.com:8443/hook?key=value#fragment")
    assert _post(config, {}) == (True, None)
    sock.connect.assert_called_once_with(("93.184.216.34", 8443))
    assert tls_names == (["example.com"] if scheme == "https" else [])
    headers = sock.sendall.call_args_list[0].args[0]
    assert b"POST /hook?key=value HTTP/1.1\r\n" in headers
    assert b"Host: example.com:8443\r\n" in headers


@pytest.mark.parametrize(
    ("authority", "host", "port", "header"),
    [
        ("bücher.example", "xn--bcher-kva.example", 443, "xn--bcher-kva.example"),
        (":pass@faß.example:443", "xn--fa-hia.example", 443, "xn--fa-hia.example:443"),
        ("[2001:db8::1]:8443", "2001:db8::1", 8443, "[2001:db8::1]:8443"),
    ],
)
def test_webhook_ascii_authority(authority, host, port, header) -> None:
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(b"HTTP/1.1 204 No Content\r\n\r\n")
    with (
        patch("autodj.webhooks.connect_safe_socket", return_value=sock) as connect,
        patch.object(ssl.SSLContext, "wrap_socket", return_value=sock) as wrap,
    ):
        assert _post(WebhookConfig(f"https://{authority}/hook"), {}) == (True, None)
    connect.assert_called_once_with(host, port, timeout=5)
    wrap.assert_called_once_with(sock, server_hostname=host)
    assert f"\r\nHost: {header}\r\n".encode("ascii") in sock.sendall.call_args_list[0].args[0]


def test_webhook_invalid_idna_label() -> None:
    with patch("autodj.webhooks.connect_safe_socket") as connect, pytest.raises(ValueError):
        _post(WebhookConfig("https://bad..example/hook"), {})
    connect.assert_not_called()


def test_webhook_logs_one_dns_warning_per_outage(monkeypatch, caplog) -> None:
    worker = WebhookWorker((WebhookConfig("https://example.com/private-token"),))
    lookup = Mock(side_effect=socket.gaierror("DNS lookup failed"))
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(worker._condition, "wait_for", Mock())
    for _ in range(2):
        assert not worker._deliver(0, {})
    assert lookup.call_count == 6
    assert len(caplog.messages) == 1
    assert "destination 1" in caplog.messages[0]
    assert "name" in caplog.messages[0].lower()
    assert "private-token" not in caplog.text


def _feed_bridge(listeners: list[int]) -> SimpleNamespace:
    cfg = SimpleNamespace(
        stream=SimpleNamespace(station_name="Station"),
        nowplaying=NowPlayingConfig(),
    )

    class _Stream:
        @property
        def listener_count(self) -> int:
            return listeners[0]

    stream = _Stream()
    return SimpleNamespace(
        player=SimpleNamespace(
            _cfg=cfg, _state=SimpleNamespace(current_track=None, next_track=None)
        ),
        stream=stream,
        history_snapshot=Mock(return_value=[]),
    )


def test_peak_listeners_today_resets_at_station_midnight_and_uptime_counts_up() -> None:
    listeners = [2]
    # 23:00 on 10 October in Denver, after midnight UTC.
    now = [datetime(2026, 10, 11, 5, 0, tzinfo=UTC)]
    clock = [100.0]
    feed = NowPlaying(
        _feed_bridge(listeners),
        timezone="America/Denver",
        clock=lambda: now[0],
        monotonic=lambda: clock[0],
    )
    assert feed.refresh()["peak_listeners_today"] == 2
    listeners[0] = 5
    feed.refresh()
    listeners[0] = 1
    clock[0] = 190.9
    payload = feed.refresh()
    assert payload["listener_count"] == 1
    assert payload["peak_listeners_today"] == 5
    assert payload["uptime_seconds"] == 90
    # Midnight in Denver (06:00 UTC) starts a new day from whoever is
    # listening, even before anyone connects or a song changes.
    now[0] = datetime(2026, 10, 11, 6, 0, tzinfo=UTC)
    assert feed.snapshot()["peak_listeners_today"] == 1
    listeners[0] = 3
    assert feed.refresh()["peak_listeners_today"] == 3


def test_a_playing_speech_segment_leaves_the_last_song_in_the_history() -> None:
    """A show's speech segment is not listed (#601), so the song before it stays."""
    current = SimpleNamespace(artist="", title="Weather", album="", length=30, path="segment")
    cfg = SimpleNamespace(
        stream=SimpleNamespace(station_name="Station"),
        nowplaying=NowPlayingConfig(show_next=False, history_limit=5),
    )
    song = {"artist": "Old", "title": "Earlier", "duration": 90, "event_id": "song-1"}
    song["played_at"] = "2026-01-01T00:00:00+00:00"
    bridge = SimpleNamespace(
        _open_play=(current, {"played_at": "2026-01-01T00:01:30+00:00", "event_id": "speech-1"}),
        player=SimpleNamespace(
            _cfg=cfg,
            _state=SimpleNamespace(current_track=current, next_track=None),
            _playback_pos=[0],
            _current_sr=44100,
        ),
        stream=SimpleNamespace(listener_count=0),
        history_snapshot=Mock(return_value=[song]),
    )
    payload = NowPlaying(bridge, timezone="UTC").snapshot()
    assert [row["title"] for row in payload["history"]] == ["Earlier"]
