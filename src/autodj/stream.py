"""Radio stream output: one encoder, many HTTP listeners.

:class:`StreamOutput` implements the mix bus's ``Output`` protocol: its
``write`` is called on the bus's pacing thread and must never block, even
if the encoder stalls or a listener stops reading.  PCM handed to
``write`` is queued and fed to the encoder by a dedicated writer thread;
a second reader thread pulls encoded MP3 bytes off the encoder and fans
them out to every listener's own bounded queue.  A listener that falls
behind is dropped rather than allowed to slow down the others.  Sinks
(the relays to other servers, :mod:`autodj.relay`) get the same bytes;
they are not listeners, so they never count against the listener limit
and "Make new link" does not disconnect them.

Each output encodes one format (:mod:`autodj.stream_formats`): the
station's MP3 stream, or an extra AAC or Opus mount, which is a second
:class:`StreamOutput` on the same mix bus with its own encoder, queues and
listeners (:mod:`autodj.stream_mounts`).
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import io
import logging
import os
import subprocess  # nosec B404 -- ffmpeg MP3 encoder with fixed argv, no shell
import threading
import time
from collections.abc import AsyncIterator, Callable
from typing import Protocol, cast

import numpy as np

from autodj.icy import IcyInterleaver, format_stream_title
from autodj.station_log import CURRENT_STATION, station_thread, track_station_thread
from autodj.stereo import SAMPLE_RATE
from autodj.stream_formats import MP3, StreamFormat, ogg_header_end, ogg_starts_stream

logger = logging.getLogger(__name__)

_BURST_SECONDS = 2.0
_QUEUE_SECONDS = 5.0
_FAILURE_LIMIT = 5
_FAILURE_WINDOW = 60.0
_COOLDOWN = 60.0
_BLOCK_SECONDS = 882 / SAMPLE_RATE
_PCM_QUEUE_SECONDS = 2.0
_THREAD_JOIN_TIMEOUT = 5.0
# An Ogg stream's header pages are a few kilobytes; past this the stream
# is not one, and new listeners get the recent pages without them.
_MAX_OGG_HEADER = 64 * 1024


class StreamSink(Protocol):
    """Receives every chunk of encoded MP3 next to the HTTP listeners.

    Both methods run on the stream's reader thread and must not block.
    """

    def feed(self, data: bytes, title: str) -> None:
        """Take *data*, which carries the stream title *title*."""

    def encoder_changed(self) -> None:
        """Note that a new encoder (maybe at a new bitrate) starts a new MP3 stream."""


class ListenerLimitError(Exception):
    """The listener limit has been reached."""


class EncoderUnavailableError(Exception):
    """The encoder failed repeatedly and is cooling down."""


#: The encoder's last stderr lines kept for the log and the Stream settings.
_STDERR_LINES = 8
#: How long a probe encode (:func:`probe_encoder`) may take.
_PROBE_TIMEOUT = 15.0


def _encoder_argv(bitrate: int, fmt: StreamFormat) -> list[str]:
    """ffmpeg's argument list: f32le stereo PCM on stdin, *fmt* at *bitrate* on stdout."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "f32le",
        "-ac",
        "2",
        "-ar",
        str(SAMPLE_RATE),
        "-i",
        "pipe:0",
        *fmt.encoder,
        "-b:a",
        f"{bitrate}k",
        *fmt.container,
        "pipe:1",
    ]


def probe_encoder(fmt: StreamFormat, bitrate: int) -> None:
    """Encode a tenth of a second of silence in *fmt* at *bitrate*, as a stream would.

    Run once when a format is turned on, so an ffmpeg built without that
    encoder (libopus, say) fails the setting with ffmpeg's own words
    instead of a stream that restarts forever.

    Raises:
        EncoderUnavailableError: ffmpeg is missing, failed or took too long;
            the message says why.
    """
    silence = bytes(SAMPLE_RATE // 10 * 2 * 4)
    try:
        result = subprocess.run(  # nosec B603 B607 -- fixed argv, ffmpeg from PATH
            _encoder_argv(bitrate, fmt),
            input=silence,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=_PROBE_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EncoderUnavailableError(f"ffmpeg could not encode {fmt.label}: {exc}") from exc
    if result.returncode != 0:
        lines = [line.strip() for line in result.stderr.decode("utf-8", "replace").splitlines()]
        reason = next((line for line in reversed(lines) if line), f"exit {result.returncode}")
        raise EncoderUnavailableError(f"ffmpeg could not encode {fmt.label}: {reason}")


class FfmpegEncoder:  # pragma: no cover -- exercised by tests/integration/test_stream_ffmpeg.py
    """ffmpeg subprocess encoder: f32le stereo PCM in, MP3 (or *fmt*) out.

    Its last few stderr lines are kept (:attr:`errors`) for the log and
    the Stream settings, read by a thread of their own so a chatty ffmpeg
    never blocks on a full pipe.
    """

    def __init__(self, bitrate: int, fmt: StreamFormat = MP3) -> None:
        """Start an ffmpeg subprocess that encodes f32le stereo PCM to *fmt*.

        Args:
            bitrate: The bitrate in kbps.
            fmt: The format to encode; MP3 unless given.
        """
        self.errors: collections.deque[str] = collections.deque(maxlen=_STDERR_LINES)
        self._proc = subprocess.Popen(  # nosec B603 B607 -- fixed argv, ffmpeg from PATH
            _encoder_argv(bitrate, fmt),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=os.name != "nt",
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        thread = threading.Thread(
            target=self._read_errors, name="autodj-encoder-stderr", daemon=True
        )
        track_station_thread(thread, CURRENT_STATION.get())
        thread.start()

    def _read_errors(self) -> None:
        """Keep ffmpeg's last stderr lines until it closes the pipe."""
        stderr = self._proc.stderr
        if stderr is None:
            return
        with contextlib.suppress(OSError, ValueError):
            for raw in stderr:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self.errors.append(line)

    @property
    def alive(self) -> bool:
        """Whether the ffmpeg process is still running."""
        return self._proc.poll() is None

    def write(self, pcm: bytes) -> None:
        """Write raw PCM to ffmpeg's stdin."""
        assert self._proc.stdin is not None
        self._proc.stdin.write(pcm)
        self._proc.stdin.flush()

    def read(self, n: int) -> bytes:
        """Read up to *n* encoded bytes from ffmpeg's stdout."""
        assert self._proc.stdout is not None
        stdout = cast(io.BufferedReader, self._proc.stdout)
        return stdout.read1(n)

    def close(self) -> None:
        """Kill ffmpeg, then release its pipes once it is dead.

        Closing stdin *before* the process is dead can hang: a writer
        thread blocked inside ``stdin.write()`` on a stalled pipe holds
        the ``BufferedWriter``'s internal lock, and ``stdin.close()``
        waits on that same lock. Killing the process first unblocks any
        such write with a broken pipe, so the pipes can be closed safely
        afterwards.  It is killed rather than terminated: ffmpeg ignores
        SIGTERM while it waits for input, so terminating only added five
        seconds before the kill, and a closing stream needs none of its last frames.
        """
        with contextlib.suppress(Exception):
            self._proc.kill()
        with contextlib.suppress(Exception):
            self._proc.wait(timeout=5)
        for pipe in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
            if pipe is not None:
                with contextlib.suppress(Exception):
                    pipe.close()


class Listener:
    """One HTTP listener's bounded byte queue.

    ``push`` runs on the stream's reader thread; ``chunks`` runs on the
    asyncio event loop. A lock guards the deque and its size so the two
    threads never race, and ``call_soon_threadsafe`` is used for anything
    that touches the asyncio ``Event``.
    """

    def __init__(self, icy: bool, max_bytes: int, loop: asyncio.AbstractEventLoop) -> None:
        """Create a listener; *icy* adds ICY metadata to its bytes.

        Args:
            icy: Whether to interleave ICY metadata blocks into this
                listener's bytes.
            max_bytes: The queue size, in bytes, above which the listener
                is considered too far behind.
            loop: The asyncio event loop ``chunks`` will run on.
        """
        self._icy = IcyInterleaver() if icy else None
        self._max_bytes = max_bytes
        self._loop = loop
        self._lock = threading.Lock()
        self._queue: collections.deque[bytes] = collections.deque()
        self._size = 0
        self._event = asyncio.Event()
        self.closed = False
        self.closed_at: float | None = None
        self._aborted = False

    def push(self, data: bytes, title: str) -> bool:
        """Queue *data*; returns ``False`` when the listener is too far behind.

        Args:
            data: The next chunk of encoded MP3 bytes.
            title: The current ICY stream title.

        Returns:
            ``True`` if the listener's queue is still within its bound,
            ``False`` if it should be dropped. Always ``False`` once the
            listener is closed (the data is discarded, not queued).
        """
        if self.closed:
            return False
        if self._icy is not None:
            data = self._icy.feed(data, title)
        with self._lock:
            self._queue.append(data)
            self._size += len(data)
            size = self._size
        self._loop.call_soon_threadsafe(self._event.set)
        return size <= self._max_bytes

    async def chunks(self) -> AsyncIterator[bytes]:
        """Yield queued bytes until the listener is closed and drained."""
        while True:
            while True:
                with self._lock:
                    if not self._queue:
                        break
                    data = self._queue.popleft()
                    self._size -= len(data)
                if self._aborted:
                    return
                yield data
            if self.closed:
                return
            self._event.clear()
            await self._event.wait()

    def close(self) -> None:
        """Stop the listener after it drains what it has."""
        if not self.closed:
            self.closed_at = time.time()
        self.closed = True
        self._loop.call_soon_threadsafe(self._event.set)

    def abort(self) -> None:
        """Stop now and discard queued audio after an operator disconnect."""
        with self._lock:
            if not self.closed:
                self.closed_at = time.time()
            self.closed = True
            self._aborted = True
            self._queue.clear()
            self._size = 0
        self._loop.call_soon_threadsafe(self._event.set)


class StreamOutput:
    """Encode mix-bus blocks once and fan the encoded stream out to listeners."""

    def __init__(
        self,
        bitrate: int,
        max_listeners: int,
        encoder_factory: Callable[[int], FfmpegEncoder],
        loop: asyncio.AbstractEventLoop,
        clock: Callable[[], float] = time.monotonic,
        fmt: StreamFormat = MP3,
    ) -> None:
        """Start the encoder and its writer and reader threads.

        Args:
            bitrate: The initial bitrate in kbps.
            max_listeners: The maximum number of concurrent listeners.
            encoder_factory: Builds a fresh encoder for a given bitrate
                (:class:`FfmpegEncoder` in production), in *fmt*.
            loop: The asyncio event loop listeners run on.
            clock: Monotonic time source, overridable for tests.
            fmt: What the encoder makes: how a new listener's first bytes
                are lined up, and whether an Ogg header is kept for them.
        """
        self._format = fmt
        # An Ogg stream's header pages, sent to every new listener first,
        # and the bytes collected while they are still being found.
        self._ogg_header = b""
        self._ogg_pending: bytearray | None = bytearray() if fmt.paged else None
        self._loop = loop
        self._bitrate = bitrate
        self._max_listeners = max_listeners
        self._factory = encoder_factory
        self._clock = clock
        self._last_encoded_at = clock()
        self._lock = threading.Lock()
        self._listeners: list[Listener] = []
        # Ogg listeners who joined before the stream's header was complete:
        # they get the stream from its first page once it is (lock held).
        self._waiting: list[Listener] = []
        self._sinks: list[StreamSink] = []
        self._burst: collections.deque[bytes] = collections.deque()
        # When each burst chunk arrived: AAC and Opus spend far fewer bytes
        # on quiet audio than their bitrate, so their burst is also cut to
        # the last few seconds, or a new listener would start far behind.
        self._burst_times: collections.deque[float] = collections.deque()
        self._burst_size = 0
        self._failures: collections.deque[float] = collections.deque()
        self._cooldown_until = 0.0
        self._retry_at = 0.0
        self._needs_retry = False
        self._retry_in_progress = False
        self._stop_recovery = False
        self._retry_delay = 1.0
        self._factory_failure_logged = False
        self._failure_recorded_for_retry = False
        self._pcm_in = 0
        self._mp3_out = 0
        self._encoder_generation = 0
        self._title = ""
        self._pending_titles: collections.deque[tuple[int, int, str]] = collections.deque()
        self._closed = False

        self._pcm_queue_max = max(1, int(_PCM_QUEUE_SECONDS / _BLOCK_SECONDS))
        self._pcm_queue: collections.deque[bytes] = collections.deque()
        self._pcm_cond = threading.Condition()
        self._pcm_stall_logged = False
        self._pcm_write_problem_logged = False

        # The MP3 stream's threads keep their old names; a mount's say its format.
        self._thread_tag = "stream" if fmt is MP3 else f"stream-{fmt.name}"
        self._encoder: FfmpegEncoder = self._factory(bitrate)
        self._reader = self._start_reader(self._encoder)
        self._writer = station_thread(
            target=self._write_loop, name=f"autodj-{self._thread_tag}-writer", daemon=True
        )
        self._writer.start()

    # -- encoder lifecycle -------------------------------------------------

    def _start_reader(self, encoder: FfmpegEncoder) -> threading.Thread:
        """Start the daemon thread that drains *encoder*'s output."""
        thread = station_thread(
            target=self._read_loop,
            args=(encoder,),
            name=f"autodj-{self._thread_tag}-reader",
            daemon=True,
        )
        thread.start()
        return thread

    def stop_recovery(self) -> None:
        """Prevent this station output from restarting or installing encoders."""
        with self._lock:
            self._stop_recovery = True

    def _record_failure(self) -> None:
        """Note an encoder failure and start a cooldown after too many."""
        now = self._clock()
        self._failures.append(now)
        while self._failures and now - self._failures[0] > _FAILURE_WINDOW:
            self._failures.popleft()
        if len(self._failures) >= _FAILURE_LIMIT:
            self._cooldown_until = now + _COOLDOWN
            self._failures.clear()
            logger.error(
                "Stream encoder failed %d times in a minute; pausing it for 60 s", _FAILURE_LIMIT
            )

    def _flush_pending_titles(self) -> None:  # lock held
        """Apply the latest pending title and drop the rest.

        Pending title marks are positions in the *old* encoder's byte
        stream. Once that encoder is replaced, ``_pcm_in``/``_mp3_out``
        reset to 0, so a stale mark (usually far larger than anything the
        fresh encoder will ever produce) would sit at the front of the
        queue and block every later title from ever taking effect. The
        most recently requested title is the one that should be showing
        once the new encoder starts producing output, so apply it now.
        """
        # Taken one at a time: set_title appends without the lock.
        last = None
        while self._pending_titles:
            last = self._pending_titles.popleft()
        if last is not None:
            self._title = last[2]

    def _install_encoder(self, encoder: FfmpegEncoder) -> None:
        """Make *encoder* current and start draining it (lock held).

        Byte positions restart at 0 for the new encoder, so pending title
        marks from the old one are flushed first.
        """
        self._encoder = encoder
        self._needs_retry = False
        self._retry_at = 0.0
        self._retry_delay = 1.0
        self._factory_failure_logged = False
        self._failure_recorded_for_retry = False
        self._flush_pending_titles()
        self._pcm_in = self._mp3_out = 0
        self._encoder_generation += 1
        if self._format.paged:
            # A new encoder starts a new Ogg stream with its own header;
            # the old stream's pages would not follow on from it.
            self._ogg_header = b""
            self._ogg_pending = bytearray()
            self._burst.clear()
            self._burst_times.clear()
            self._burst_size = 0
        self._reader = self._start_reader(encoder)
        for sink in self._sinks:
            sink.encoder_changed()

    def _retry_encoder(self) -> None:
        """Build a replacement outside the lock and install it if still needed."""
        with self._lock:
            now = self._clock()
            if (
                self._closed
                or self._stop_recovery
                or not self._needs_retry
                or self._retry_in_progress
                or now < max(self._cooldown_until, self._retry_at)
            ):
                return
            self._retry_in_progress = True
            bitrate = self._bitrate
        try:
            new_encoder = self._factory(bitrate)
        except Exception as exc:
            with self._lock:
                active = (
                    self._needs_retry
                    and not self._closed
                    and not self._stop_recovery
                    and self._bitrate == bitrate
                )
                if active:
                    if not self._failure_recorded_for_retry:
                        self._record_failure()
                    self._failure_recorded_for_retry = False
                    delay = self._retry_delay
                    self._retry_at = self._clock() + delay
                    self._retry_delay = min(delay * 2, 30.0)
                    first = not self._factory_failure_logged
                    self._factory_failure_logged = True
                self._retry_in_progress = False
            if active:
                if first:
                    logger.error("Stream encoder factory failed; will retry", exc_info=True)
                else:
                    logger.warning(
                        "Stream encoder factory still failing; retry in %.0f s: %s", delay, exc
                    )
            return
        with self._lock:
            stale = (
                self._closed
                or self._stop_recovery
                or not self._needs_retry
                or self._bitrate != bitrate
            )
            if not stale:
                self._install_encoder(new_encoder)
            self._retry_in_progress = False
        if stale:
            new_encoder.close()

    def _restart_encoder(self, dead: FfmpegEncoder | None = None) -> None:
        """Replace *dead* with a fresh encoder, counting the failure.

        Args:
            dead: The encoder that exited or is being retired. Defaults to
                whatever is currently active. If it is no longer the
                current encoder (another restart already replaced it),
                this is a no-op: acting on a stale reference here would
                double-count the failure and could stomp a newer encoder.
        """
        with self._lock:
            current = self._encoder
            if dead is None:
                dead = current
            if dead is not current:
                return
            if self._needs_retry:
                return
            self._record_failure()
            self._disconnect_all_locked()
            self._needs_retry = True
            self._failure_recorded_for_retry = True
        try:
            dead.close()
        except Exception:
            logger.debug("Closing the failed encoder raised", exc_info=True)
        self._retry_encoder()

    def _read_loop(self, encoder: FfmpegEncoder) -> None:
        """Drain *encoder*'s MP3 output and restart it if it exits.

        A read that fails because the encoder's pipe is already closed is
        that encoder's end, like end of file: :meth:`set_bitrate`, a
        restart and :meth:`close` close the old encoder's pipes while this
        thread may still be between two reads.  Its output was no longer
        going to anyone by then.
        """
        while True:
            try:
                data = encoder.read(4096)
            except (OSError, ValueError):
                logger.debug("Stream encoder output closed while reading", exc_info=True)
                data = b""
            if not data:
                break
            self._on_encoded(encoder, data)
        if not self._closed and not self._stop_recovery and encoder is self._encoder:
            said = list(getattr(encoder, "errors", ()))
            logger.warning(
                "%s stream encoder exited; restarting%s",
                self._format.label,
                f". ffmpeg said: {' | '.join(said)}" if said else "",
            )
            self._restart_encoder(encoder)

    def _log_write_problem_once(self, message: str) -> None:
        """Log *message* once per stall episode, then stay quiet.

        Args:
            message: The warning to log the first time in an episode.
        """
        if not self._stop_recovery and not self._pcm_write_problem_logged:
            logger.warning(message)
            self._pcm_write_problem_logged = True

    def _write_loop(self) -> None:
        """Feed queued PCM to the current encoder, one block at a time."""
        while True:
            with self._pcm_cond:
                if not self._pcm_queue and not self._closed:
                    self._pcm_cond.wait(0.5)
                if self._closed and not self._pcm_queue:
                    return
                pcm = self._pcm_queue.popleft() if self._pcm_queue else None
            self._retry_encoder()
            with self._lock:
                encoder = self._encoder
            if pcm is None:
                continue
            if not encoder.alive:
                self._log_write_problem_once("Stream encoder is not alive; dropping queued audio")
                continue
            try:
                encoder.write(pcm)
            except (BrokenPipeError, OSError, ValueError):
                self._log_write_problem_once("Stream encoder rejected a write; it may have exited")
                continue
            self._pcm_write_problem_logged = False
            with self._lock:
                self._pcm_in += len(pcm)

    # -- data path ---------------------------------------------------------

    def write(self, block: np.ndarray) -> None:
        """Queue one mix-bus block for the encoder without blocking.

        A no-op once the stream is closed.

        Args:
            block: A ``(882, 2)`` float32 PCM block from the mix bus.
        """
        if self._closed:
            return
        pcm = np.ascontiguousarray(block, dtype=np.float32).tobytes()
        with self._pcm_cond:
            if len(self._pcm_queue) >= self._pcm_queue_max:
                self._pcm_queue.popleft()
                if not self._pcm_stall_logged:
                    logger.warning(
                        "Stream encoder is falling behind; dropping the oldest queued audio block"
                    )
                    self._pcm_stall_logged = True
            else:
                self._pcm_stall_logged = False
            self._pcm_queue.append(pcm)
            self._pcm_cond.notify()

    def set_title(self, artist: str, title: str) -> None:
        """Switch the ICY title once audio written from now reaches listeners.

        Runs on the mix-bus thread, so it takes no lock: an encoder being
        restarted under the output's lock must not hold up the mix.  A
        deque append is atomic, and a byte position read a block early or
        late moves the title by that block.

        Args:
            artist: The track artist.
            title: The track title.
        """
        formatted = format_stream_title(artist, title)
        self._pending_titles.append((self._encoder_generation, self._pcm_in, formatted))

    def _on_encoded(self, encoder: FfmpegEncoder, data: bytes) -> None:
        """Advance the title cursor and burst buffer, then fan *data* out.

        Args:
            encoder: The encoder *data* came from. Dropped without effect
                if it is no longer the current encoder: a superseded
                encoder's reader thread can still be draining trailing
                output after :meth:`set_bitrate` or a restart swapped in a
                new one, and that stale data must not corrupt the new
                encoder's byte-position bookkeeping.
            data: The newly encoded MP3 bytes.
        """
        with self._lock:
            if encoder is not self._encoder:
                return
            self._mp3_out += len(data)
            if self._ogg_pending is not None:
                self._collect_ogg_header(data)
            if self._format is MP3:
                # Constant bitrate: output bytes map to input audio.
                ratio = (self._bitrate * 1000 / 8) / (SAMPLE_RATE * 2 * 4)
                reached = self._mp3_out / ratio
            else:
                # AAC and Opus vary their bytes with the audio; the encoder
                # keeps up in real time, so the audio written so far is
                # what is coming out, give or take a frame.
                reached = self._pcm_in
            while self._pending_titles and (
                self._pending_titles[0][0] != self._encoder_generation
                or reached >= self._pending_titles[0][1]
            ):
                self._title = self._pending_titles.popleft()[2]
            if self._waiting and self._ogg_pending is None:
                self._admit_waiting()
            burst_limit = int(self._bitrate * 1000 / 8 * _BURST_SECONDS)
            now = self._clock()
            self._last_encoded_at = now
            self._burst.append(data)
            self._burst_times.append(now)
            self._burst_size += len(data)
            while self._burst and (
                self._burst_size - len(self._burst[0]) >= burst_limit
                or now - self._burst_times[0] > _BURST_SECONDS
            ):
                self._burst_size -= len(self._burst.popleft())
                self._burst_times.popleft()
            listeners = list(self._listeners)
            sinks = list(self._sinks)
            title = self._title
        for listener in listeners:
            if not listener.push(data, title):
                logger.info("Dropping a stream listener that fell behind")
                listener.abort()
                self.remove_listener(listener)
        for sink in sinks:
            try:
                sink.feed(data, title)
            except Exception:
                logger.exception("A stream sink failed to take audio")

    def _collect_ogg_header(self, data: bytes) -> None:
        """Keep the new Ogg stream's header pages once they are complete (lock held)."""
        pending = self._ogg_pending
        assert pending is not None
        pending += data
        end = ogg_header_end(bytes(pending))
        if end > 0:
            self._ogg_header = bytes(pending[:end])
            self._ogg_pending = None
        elif len(pending) > _MAX_OGG_HEADER:
            logger.warning(
                "The %s stream did not start with Ogg header pages; new listeners may not play it",
                self._format.label,
            )
            self._ogg_pending = None

    def _admit_waiting(self) -> None:
        """Give the Ogg listeners who waited for the header the stream so far (lock held).

        The burst still starts at the new stream's first page: it is
        cleared for each new Ogg encoder and holds 2 s, far more than the
        header pages take.
        """
        first = self._join_bytes()
        for listener in self._waiting:
            if first:
                listener.push(first, self._title)
            self._listeners.append(listener)
        self._waiting.clear()

    def _join_bytes(self) -> bytes:
        """What a new listener hears first: the recent audio from a whole frame or page.

        An Ogg stream's header goes first unless the recent audio still
        holds the stream's own first page.  Nothing is returned while no
        whole frame or page is buffered.  Lock held.
        """
        burst = b"".join(self._burst)
        start = self._format.sync(burst)
        if start < 0:
            return b""
        if self._format.paged and not ogg_starts_stream(burst, start):
            return self._ogg_header + burst[start:]
        return burst[start:]

    # -- listeners and sinks -------------------------------------------------

    @property
    def last_encoded_at(self) -> float:
        """Monotonic time of the last encoded bytes, or startup until the first bytes.

        Health checks read without the lock so a stuck encoder cannot block them.
        """
        return self._last_encoded_at

    @property
    def bitrate(self) -> int:
        """The current bitrate in kbps."""
        return self._bitrate

    @property
    def format(self) -> StreamFormat:
        """What this output encodes."""
        return self._format

    def add_sink(self, sink: StreamSink) -> None:
        """Hand *sink* every chunk of encoded MP3 from now on.

        Args:
            sink: The sink, such as a :class:`~autodj.relay.Relay`.
        """
        with self._lock:
            self._sinks.append(sink)

    def remove_sink(self, sink: StreamSink) -> None:
        """Detach *sink* while the output remains live."""
        with self._lock:
            if sink in self._sinks:
                self._sinks.remove(sink)

    @property
    def listener_count(self) -> int:
        """Current number of listeners, those waiting for an Ogg header too.

        Read without the lock (``len`` of a list is atomic), so the station
        tick and the event loop never wait on an encoder restart.
        """
        return len(self._listeners) + len(self._waiting)

    @property
    def last_error(self) -> str | None:
        """The encoder's last stderr line, if it said anything."""
        errors = getattr(self._encoder, "errors", None)
        return errors[-1] if errors else None

    def add_listener(self, icy: bool) -> Listener:
        """Register a listener and give it the recent burst.

        Args:
            icy: Whether the listener wants ICY metadata interleaved.

        Returns:
            The new :class:`Listener`.

        Raises:
            ListenerLimitError: At the listener limit.
            EncoderUnavailableError: The stream is closed, the encoder is
                cooling down, or a dead encoder could not be replaced.
        """
        with self._lock:
            if self._closed:
                raise EncoderUnavailableError("stream output is closed")
            dead = self._encoder if not self._encoder.alive else None
        if dead is not None:
            self._restart_encoder(dead)
        self._retry_encoder()
        with self._lock:
            if self._closed:
                raise EncoderUnavailableError("stream output is closed")
            if self._clock() < self._cooldown_until or self._needs_retry or not self._encoder.alive:
                raise EncoderUnavailableError("stream encoder failed")
            if len(self._listeners) + len(self._waiting) >= self._max_listeners:
                raise ListenerLimitError("listener limit reached")
            max_bytes = int(self._bitrate * 1000 / 8 * _QUEUE_SECONDS)
            listener = Listener(icy and self._format.icy, max_bytes, self._loop)
            if self._ogg_pending is not None:
                # No Ogg header yet: nothing is sent until there is one, so
                # the player never starts mid-page or without the header.
                self._waiting.append(listener)
                return listener
            first = self._join_bytes()
            if first:
                listener.push(first, self._title)
            self._listeners.append(listener)
        return listener

    def remove_listener(self, listener: Listener) -> None:
        """Unregister and close *listener*; a no-op if already removed.

        Args:
            listener: The listener to remove.
        """
        with self._lock:
            if listener in self._waiting:
                self._waiting.remove(listener)
            elif listener in self._listeners:
                self._listeners.remove(listener)
            else:
                return
            listener.close()

    def _disconnect_all_locked(self) -> None:
        """Close every listener (lock held)."""
        for listener in (*self._listeners, *self._waiting):
            listener.close()
        self._listeners.clear()
        self._waiting.clear()

    def set_bitrate(self, bitrate: int) -> None:
        """Restart the encoder at *bitrate*; listeners reconnect on their own.

        The replacement encoder is built first: if the factory raises,
        the current bitrate, encoder and listeners are all left exactly
        as they were and the failure is surfaced to the caller instead of
        silently disconnecting everyone and then failing.

        Args:
            bitrate: The new bitrate in kbps.

        Raises:
            EncoderUnavailableError: The replacement encoder could not be
                built.
        """
        with self._lock:
            try:
                new_encoder = self._factory(bitrate)
            except Exception as exc:
                raise EncoderUnavailableError("stream encoder failed") from exc
            self._bitrate = bitrate
            self._disconnect_all_locked()
            old = self._encoder
            self._burst.clear()
            self._burst_times.clear()
            self._burst_size = 0
            self._install_encoder(new_encoder)
        old.close()

    def close(self) -> None:
        """Disconnect listeners and stop the encoder and its threads; a second call does nothing."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._disconnect_all_locked()
            encoder = self._encoder
            reader = self._reader
        with self._pcm_cond:
            self._pcm_cond.notify_all()
        try:
            encoder.close()
        except Exception:
            logger.debug("Closing the stream encoder raised", exc_info=True)
        self._writer.join(timeout=_THREAD_JOIN_TIMEOUT)
        if self._writer.is_alive():
            logger.debug("Stream writer thread did not stop within the close timeout")
        reader.join(timeout=_THREAD_JOIN_TIMEOUT)
        if reader.is_alive():
            logger.debug("Stream reader thread did not stop within the close timeout")
