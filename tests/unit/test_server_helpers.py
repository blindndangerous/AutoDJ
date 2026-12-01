"""Server helpers: WebSocket close, index reload, ALAC transcoder cleanup."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from autodj.server import (
    _close_alac_stream,
    _close_and_cancel_websocket,
    _close_websocket_client,
    _is_alac,
    _kill_and_wait,
    _prefetch_alac_output,
    _transcode_alac_to_mp3,
    _websocket_session_is_valid,
    _WebSocketClient,
)


@pytest.mark.asyncio
async def test_websocket_close_is_idempotent() -> None:
    websocket = MagicMock()
    websocket.close = AsyncMock()
    client = _WebSocketClient(websocket=websocket, close_started=True)

    assert await _close_websocket_client(
        client,
        code=1000,
        timeout_seconds=1,
        failure_action="close",
    )
    websocket.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_websocket_close_cancels_receiver_and_records_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import autodj.server as server

    handler = MagicMock()
    handler.done.return_value = False
    client = _WebSocketClient(websocket=MagicMock(), receive_task=handler)
    monkeypatch.setattr(server, "_close_websocket_client", AsyncMock(return_value=False))

    await _close_and_cancel_websocket(client, 1, 1013, "broadcast")

    handler.cancel.assert_called_once()
    assert client.failure_code == 1013


@pytest.mark.asyncio
async def test_websocket_send_lock_timeout_still_records_server_close() -> None:
    receiver = MagicMock()
    receiver.done.return_value = False
    socket = MagicMock(close=AsyncMock())
    client = _WebSocketClient(websocket=socket, receive_task=receiver)
    await client.send_lock.acquire()
    try:
        await _close_and_cancel_websocket(client, 0.01, 4401, "websocket_session")
    finally:
        client.send_lock.release()

    socket.close.assert_not_awaited()
    receiver.cancel.assert_called_once()
    assert client.failure_code == 4401


def test_websocket_session_validation_defaults_true_and_contains_callback_failure() -> None:
    assert _websocket_session_is_valid(_WebSocketClient(websocket=MagicMock()))
    client = _WebSocketClient(
        websocket=MagicMock(),
        session_is_valid=MagicMock(side_effect=RuntimeError("session backend")),
    )
    assert not _websocket_session_is_valid(client)


def _mutagen_modules(mp4_factory: object) -> dict[str, ModuleType]:
    class FakeMutagenError(Exception):
        pass

    mutagen = ModuleType("mutagen")
    mutagen.MutagenError = FakeMutagenError
    mp4 = ModuleType("mutagen.mp4")
    mp4.MP4 = mp4_factory
    return {"mutagen": mutagen, "mutagen.mp4": mp4}


def test_alac_detection_contains_parser_error() -> None:
    factory = MagicMock(side_effect=ValueError("bad mp4"))

    with patch.dict(sys.modules, _mutagen_modules(factory)):
        assert not _is_alac(Path("song.mp4"))


@pytest.mark.asyncio
async def test_transcoder_yields_prefetch_and_stream_chunks() -> None:
    process = MagicMock()
    process._autodj_cleanup_task = None
    process.stdout.read = AsyncMock(side_effect=[b"second", b""])
    process.kill = MagicMock()
    process.wait = AsyncMock(return_value=0)

    chunks = [chunk async for chunk in _transcode_alac_to_mp3(process, b"first")]

    assert chunks == [b"first", b"second"]
    process.wait.assert_awaited_once()


@pytest.mark.asyncio
async def test_kill_and_wait_ignores_already_exited_process() -> None:
    process = MagicMock()
    process.kill.side_effect = ProcessLookupError
    process.wait = AsyncMock(return_value=0)

    await _kill_and_wait(process)

    process.wait.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["missing", "timeout", "error", "empty", "success"])
async def test_prefetch_alac_output_handles_startup_outcomes(
    outcome: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import autodj.server as server

    process = MagicMock()
    terminate = AsyncMock()
    monkeypatch.setattr(server, "_terminate_alac_process", terminate)
    if outcome == "missing":
        process.stdout = None
    elif outcome == "timeout":
        process.stdout.read = AsyncMock(side_effect=TimeoutError)
    elif outcome == "error":
        process.stdout.read = AsyncMock(side_effect=OSError("read"))
    elif outcome == "empty":
        process.stdout.read = AsyncMock(return_value=b"")
    else:
        process.stdout.read = AsyncMock(return_value=b"mp3")

    result = await _prefetch_alac_output(process)

    assert result == (b"mp3" if outcome == "success" else None)
    if outcome == "success":
        terminate.assert_not_awaited()
    else:
        terminate.assert_awaited_once_with(process)


@pytest.mark.asyncio
async def test_prefetch_alac_output_reaps_before_propagating_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import autodj.server as server

    process = MagicMock()
    process.stdout.read = AsyncMock(side_effect=asyncio.CancelledError)
    terminate = AsyncMock()
    monkeypatch.setattr(server, "_terminate_alac_process", terminate)

    with pytest.raises(asyncio.CancelledError):
        await _prefetch_alac_output(process)

    terminate.assert_awaited_once_with(process)


@pytest.mark.asyncio
async def test_close_alac_stream_reaps_after_close_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import autodj.server as server

    stream = MagicMock()
    stream.aclose = AsyncMock(side_effect=OSError("close"))
    process = MagicMock()
    terminate = AsyncMock()
    monkeypatch.setattr(server, "_terminate_alac_process", terminate)

    with pytest.raises(OSError, match="close"):
        await _close_alac_stream(stream, process)

    terminate.assert_awaited_once_with(process)
