"""Continuous, non-blocking master processing for the mix bus."""

from __future__ import annotations

import atexit
import collections
import contextlib
import json
import logging
import math
import os
import subprocess  # nosec B404 -- processors use fixed argv pipelines, never a shell
import sys
import tempfile
import threading
import time
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np

from autodj.child_jobs import bind_to_autodj
from autodj.kernels import nan_to_num_in_place
from autodj.processing import MASTER_FILTER
from autodj.station_log import station_thread
from autodj.stereo import SAMPLE_RATE
from autodj.stereotool_host import REPORT_PREFIX, encode_header, zero
from autodj.stereotool_presets import INCLUDED_PATH, agc_drive_preset_data

# Every mastering child process (Stereo Tool and its limiter, or the FFmpeg
# master) started and not yet stopped, and every master, so none outlives
# the server: the server stops them all when it shuts down, and so does
# Python's exit.  On Windows each child is also in a job object that kills
# it when AutoDJ's process ends, even on a hard kill (autodj.child_jobs).
_LIVE_PROCESSES: set[subprocess.Popen[bytes]] = set()
_LIVE_LOCK = threading.Lock()
_MASTERS: weakref.WeakSet[ContinuousMaster] = weakref.WeakSet()


def _end_process(proc: subprocess.Popen[bytes]) -> bool:
    """Kill *proc* if it still runs and wait up to 2 s; return whether it is gone."""
    try:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        # Not with the exception, whose text repeats the whole command line.
        logger.warning("A mastering process did not stop within 2 seconds")
    except OSError:
        logger.warning("A mastering process could not be stopped", exc_info=True)
    return proc.poll() is not None


def kill_leftover_processes() -> int:
    """Stop every master from starting another process, then kill every one still running.

    A station whose player would not stop keeps its mastering process
    (closing it under a running player is unsafe), so at shutdown this
    makes sure no Stereo Tool outlives the server.  Each master refuses to
    start a process first, so its worker cannot start a new one after the
    kill.  Each is killed outright (on Windows, ``TerminateProcess``) and
    waited for up to 2 seconds, so this can block for that long per
    process left.

    Returns:
        How many processes were still running.
    """
    for master in list(_MASTERS):
        master.refuse_new_processes()
    with _LIVE_LOCK:
        leftovers = list(_LIVE_PROCESSES)
        _LIVE_PROCESSES.clear()
    killed = 0
    for proc in leftovers:
        if proc.poll() is None:
            killed += 1
            _end_process(proc)
    return killed


atexit.register(kill_leftover_processes)

logger = logging.getLogger(__name__)

BLOCK_FRAMES: Final = 882
BLOCK_SECONDS: Final = BLOCK_FRAMES / SAMPLE_RATE
STARTUP_BLOCKS: Final = 12
_STARTUP_TIMEOUT_SECONDS: Final = 5.0
# Keep six jitter blocks above the FFmpeg filter's measured 14-block delay.
# The extra cushion absorbs short Windows pipe/thread scheduling gaps, including
# the first blocks after a restarted FFmpeg process.
_OUTPUT_GUARD_BLOCKS: Final = STARTUP_BLOCKS + 6
# Stereo Tool buffers about two blocks more than FFmpeg, so it needs two fewer
# guard blocks for the same 24-block (480 ms) delay.  Its FFmpeg output limiter
# stage adds no sample delay (alimiter compensates its look-ahead; see the
# tests) and, fed in real time, its pipe added at most one block before the
# first output and none in steady state, so the total stays 480-500 ms.
_STEREOTOOL_GUARD_BLOCKS: Final = 16
_MEASURED_PIPELINE_BLOCKS: Final = _OUTPUT_GUARD_BLOCKS + 6
_QUEUE_BLOCKS: Final = _OUTPUT_GUARD_BLOCKS + 20
# Three seconds without output is beyond ordinary scheduling jitter. Covering
# shorter stalls avoids paying the much longer processor startup cost again.
_STALL_TIMEOUT_SECONDS: Final = 3.0
# A replacement gets the startup grace to answer at all, then the same patience
# as a running processor; otherwise one that holds its pipes open but never
# writes would leave the station on dry audio indefinitely.
_NO_OUTPUT_TIMEOUT_SECONDS: Final = _STARTUP_TIMEOUT_SECONDS + _STALL_TIMEOUT_SECONDS
_RESTART_WINDOW_SECONDS: Final = 60.0
_SILENT_OUTPUT: Final = "master output silent while input is audible; using delayed dry audio"
_STALL_LOG_SECONDS: Final = 10.0
# Keep a warmup queue's worth of margin beyond the stall limit once running.
# Warmup retains its smaller bound so its existing drop accounting still applies.
_RUNNING_INPUT_BLOCKS: Final = math.ceil(_STALL_TIMEOUT_SECONDS / BLOCK_SECONDS) + _QUEUE_BLOCKS
_LIMIT: Final = 0.87096359
_MAKEUP: Final = 10 ** (9.01 / 20)
# The limiter works at 176.4 kHz; the final 44.1 kHz resample adds up to about
# 0.55 dB of inter-sample overshoot on hot noise and square waves, so a -1.8 dBFS
# ceiling keeps the resampled true peak at or below -1.2 dBTP.
_STEREOTOOL_CEILING: Final = 10 ** (-1.8 / 20)
_STEREOTOOL_OUTPUT_FILTER: Final = (
    f"volume=5.8dB,aresample=176400,alimiter=limit={_STEREOTOOL_CEILING:.8f}:attack=5:"
    "release=100:level=0:latency=1,aresample=44100"
)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _command(
    mode: str = "smooth",
    stereotool_path: str = "",
    preset: Path | None = None,
    home: str | None = None,
) -> list[str]:
    if mode == "stereotool":
        # Thimeo's plugin library in a child process of our own
        # (autodj.stereotool_host); the licence key goes over its stdin.
        return [
            sys.executable,
            "-m",
            "autodj.stereotool_host",
            "--library",
            stereotool_path,
            "--preset",
            str(preset or INCLUDED_PATH),
            "--home",
            home or tempfile.gettempdir(),
        ]
    return _ffmpeg_command(MASTER_FILTER)


def _child_env() -> dict[str, str]:
    """The environment for the Stereo Tool host: AutoDJ's own secrets left out."""
    secret = {"HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"}
    return {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith("AUTODJ_") and name.upper() not in secret
    }


def _ffmpeg_command(audio_filter: str) -> list[str]:
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-nostdin",
        # The input format is given in full, so there is nothing to probe.
        # Left to probe, FFmpeg 6.1 reads about 1.2 s (58 blocks) of a live
        # pipe before it emits anything, far past the 24-block delay.
        "-probesize",
        "32",
        "-analyzeduration",
        "0",
        "-f",
        "f32le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "2",
        "-i",
        "pipe:0",
        "-af",
        audio_filter,
        "-f",
        "f32le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "2",
        "pipe:1",
    ]


STEREOTOOL_MISSING: Final = (
    "Stereo Tool is not installed. Download it in Settings, Global, Server, "
    "with the Download Stereo Tool button."
)


def _unavailable(
    mode: str,
    exc: Exception,
    *,
    missing: bool = False,
) -> str:
    """Why the processor did not start, in words for the page.

    *missing* says the error came from starting the processor itself, so a
    missing file there is Stereo Tool's library.
    """
    if mode == "stereotool" and missing and isinstance(exc, FileNotFoundError):
        return STEREOTOOL_MISSING
    if mode == "stereotool" and isinstance(exc, OSError) and exc.filename:
        # Never a path on the page: the file's name and the reason.
        return f"{Path(str(exc.filename)).name}: {exc.strerror or type(exc).__name__}"
    return str(exc)


@dataclass
class _StallLog:
    """Accumulate a separate window for stall warnings and recovery reports."""

    logged_at: float = -math.inf
    stalls: int = 0
    blocks: int = 0
    longest: float = 0.0

    def log(self, now: float, level: int, message: str) -> None:
        if now - self.logged_at < _STALL_LOG_SECONDS:
            return
        logger.log(
            level,
            "%s; stalls: %d; covered %d blocks; longest stall %.3f s since last report",
            message,
            self.stalls,
            self.blocks,
            self.longest,
        )
        self.logged_at = now
        self.stalls = self.blocks = 0
        self.longest = 0.0


@dataclass
class _RestartBackoff:
    """Station-local automatic restart budget, guarded by the master's lock."""

    last: float = -math.inf
    delay: float = 0.0

    def remaining(self, now: float) -> float:
        return max(0.0, self.last + self.delay - now)

    def record(self, now: float) -> None:
        if self.delay or now - self.last <= _RESTART_WINDOW_SECONDS:
            self.delay = min(120.0, max(30.0, self.delay * 2))
        self.last = now

    def reset(self) -> None:
        self.last = -math.inf
        self.delay = 0.0


class ContinuousMaster:
    """A persistent raw-PCM processor; ``process`` never waits on I/O.

    The input and output queues are bounded. A short output cushion absorbs
    scheduling jitter and establishes the advertised continuous delay.
    """

    def __init__(
        self,
        *,
        popen_factory: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
        mode: Callable[[], str] = lambda: "smooth",
        stereotool_path: str | Callable[[], str] = "",
        preset: Callable[[], Path] | None = None,
        input_trim_db: Callable[[], float] = lambda: 0.0,
        agc_drive_db: Callable[[], float] = lambda: 7.0,
        stereotool_license: Callable[[], str | None] = lambda: None,
        setup_generation: Callable[[], int] = lambda: 0,
        library_present: Callable[[str], bool] | None = None,
    ) -> None:
        self._popen = popen_factory
        # Taken around starting a process and around refusing new ones, so
        # once refused, no process starts.
        self._spawn_lock = threading.Lock()
        self._refuse_spawns = False
        # This master's processes not yet seen to have ended.
        self._children: set[subprocess.Popen[bytes]] = set()
        self._closing_waited = False
        _MASTERS.add(self)
        self._select_mode = mode
        self._mode = mode()
        # Looked up each time Stereo Tool starts, so a library downloaded
        # while the station runs is found without a restart.
        self._stereotool_path: Callable[[], str] = (
            stereotool_path if callable(stereotool_path) else lambda: stereotool_path
        )
        self._stereotool_license = stereotool_license
        # Changes when a licence is saved or cleared or the library replaced;
        # part of the Stereo Tool signature, so Stereo Tool restarts with it.
        self._setup_generation = setup_generation
        # What to say when the library is not there: download it, or the
        # configured path is wrong.
        # Checked before each start, so a missing library is said at once
        # without launching a host process to discover the missing file.
        self._library_present = library_present
        # What the Stereo Tool host last reported (autodj.stereotool_host):
        # version, latency, licence; never the key.
        self._stereotool_report: dict[str, object] = {}
        self._report_threads: dict[subprocess.Popen[bytes], threading.Thread] = {}
        self._select_preset = preset or (lambda: INCLUDED_PATH)
        self._select_agc_drive = agc_drive_db
        self._preset_temp = tempfile.TemporaryDirectory(prefix="autodj-stereo-tool-")
        self._preset = self._stereotool_signature() if self._mode == "stereotool" else None
        self._input_trim_db = input_trim_db
        self._output_guard_blocks = (
            _STEREOTOOL_GUARD_BLOCKS if self._mode == "stereotool" else _OUTPUT_GUARD_BLOCKS
        )
        self._lock = threading.RLock()
        self._changed = threading.Event()
        self._closed = False
        self._enabled = self._mode in {"smooth", "stereotool"}
        self._generation = 0
        self._input: collections.deque[tuple[int, bytes]] = collections.deque()
        self._output: collections.deque[tuple[int, np.ndarray]] = collections.deque()
        # Keep a fixed-latency copy of input so a failed/restarting
        # process can bypass without shifting or repeating the timeline.
        self._fallback_delay: collections.deque[np.ndarray] = collections.deque(
            maxlen=_MEASURED_PIPELINE_BLOCKS + 1
        )
        self._output_cond = threading.Condition(self._lock)
        # Wakes the pipe writer when the bus queues a block; polling instead
        # would take the GIL every few milliseconds even with nothing to do.
        self._input_cond = threading.Condition(self._lock)
        self._proc: subprocess.Popen[bytes] | None = None
        self._ready = False
        # Processed blocks owed for periods already covered by dry audio, and
        # the stall being covered now (see _reset_stall).
        self._owed_blocks = 0
        self._stall_started: float | None = None
        self._stall_progress_at = 0.0
        self._restart_backoff = _RestartBackoff()
        self._wet_blocks = 0
        self._stall_warning = _StallLog()
        self._stall_recovery = _StallLog()
        self._warmup_started = time.monotonic()
        self._warmup_inputs = 0
        self._warmup_silent_drops = 0
        self._warmup_audio_drops = 0
        self._first_input_elapsed: float | None = None
        self._failed = False
        self._recovering = False
        self._healthy_outputs = 0
        self._error: str | None = None
        # Not an error: the chosen preset plays, but without the AGC drive edit.
        self._preset_warning: str | None = None
        self._overflow_reported = False
        self._worker = station_thread(target=self._lifecycle, name="autodj-master", daemon=True)
        self._worker.start()

    @property
    def startup_pending(self) -> bool:
        """Warm on silence before consuming the first track; never hold recovery."""
        with self._lock:
            if self._closed or not self._enabled or self._ready or self._failed or self._recovering:
                return False
            if time.monotonic() - self._warmup_started < _STARTUP_TIMEOUT_SECONDS:
                return True
            self._recovering = True
            self._set_error("master startup exceeded 5 seconds; using bounded bypass while warming")
            return False

    @property
    def latency_seconds(self) -> float:
        # Measured pipeline delay, including processor buffering and output cushion.
        return _MEASURED_PIPELINE_BLOCKS * BLOCK_SECONDS

    @property
    def error(self) -> str | None:
        with self._lock:
            return self._error

    @property
    def stereotool_report(self) -> dict[str, object]:
        """What the running Stereo Tool said: version, latency and licence."""
        with self._lock:
            return dict(self._stereotool_report)

    @property
    def preset_warning(self) -> str | None:
        with self._lock:
            return self._preset_warning

    def process(self, block: np.ndarray, enabled: bool = True) -> np.ndarray:
        """Queue one bus block and return processed audio or safe warmup audio."""
        audio = np.asarray(block, dtype=np.float32)
        if audio.shape != (BLOCK_FRAMES, 2):
            raise ValueError(f"block must have shape ({BLOCK_FRAMES}, 2)")
        if not enabled:
            with self._lock:
                if self._enabled:
                    self._switch(False)
            return audio

        if not audio.flags.writeable:
            audio = audio.copy()
        nan_to_num_in_place(audio)  # NumPy's nan_to_num gives up the GIL
        mode = self._select_mode()
        preset = self._stereotool_signature() if mode == "stereotool" else None
        with self._lock:
            if self._closed:
                return self._fallback(audio)
            if not self._enabled or mode != self._mode or preset != self._preset:
                self._switch(True, mode)
            if mode == "stereotool":
                audio = audio * (10 ** (self._input_trim_db() / 20))
            # One bytes copy serves the pipe and the fallback delay line: a
            # NumPy copy would give up the GIL on the mix bus thread.
            data = np.ascontiguousarray(audio).tobytes()
            audio = np.frombuffer(data, dtype=np.float32).reshape(BLOCK_FRAMES, 2)
            self._fallback_delay.append(audio)
            if self._first_input_elapsed is None and np.any(audio):
                self._first_input_elapsed = time.monotonic() - self._warmup_started
                logger.info("First non-silent master input after %.3f s", self._first_input_elapsed)
            if self._failed:
                return self._delayed_fallback()
            generation = self._generation
            self._queue_input(data)
            if not self._ready:
                self._finish_warmup()
            if self._ready:
                if self._owed_blocks:
                    self._discard_covered_output(generation)
                if self._output and self._output[0][0] == generation:
                    output = self._output.popleft()[1]
                    self._output_cond.notify_all()
                    return self._play_processed(output)
                return self._cover_stall()
            if self._recovering:
                now = time.monotonic()
                if now - self._stall_progress_at >= _NO_OUTPUT_TIMEOUT_SECONDS and (
                    not self._restart_backoff.remaining(now)
                ):
                    self._restart_processor(
                        now,
                        f"master processor produced no output for {_NO_OUTPUT_TIMEOUT_SECONDS:.0f}"
                        " seconds; restarting processor",
                    )
            # Warmup discards processed copies whose playout slots have passed.
            # Play the due dry block even when first enabling the processor.
            return self._delayed_fallback()

    def _queue_input(self, data: bytes) -> None:
        input_limit = _RUNNING_INPUT_BLOCKS if self._ready else _QUEUE_BLOCKS
        if len(self._input) >= input_limit:
            dropped = self._input.popleft()[1]
            if self._ready:
                # The oldest queued input is already covered by dry audio.
                # Its output will never arrive, so it cannot repay debt.
                self._owed_blocks = max(0, self._owed_blocks - 1)
                self._set_error("master input queue overflow; dropped oldest block")
            elif np.any(np.frombuffer(dropped, dtype=np.float32)):
                self._warmup_audio_drops += 1
            else:
                self._warmup_silent_drops += 1
        elif not self._ready:
            self._warmup_inputs += 1
        self._input.append((self._generation, data))
        self._input_cond.notify()

    def _finish_warmup(self) -> None:
        # A replacement's first input comes due one pipeline delay after it
        # was queued. Older audio in the dry delay line still has to play.
        if self._warmup_inputs <= _MEASURED_PIPELINE_BLOCKS:
            return
        if len(self._output) <= self._output_guard_blocks:
            return
        # Each surviving input older than the due block has passed its slot.
        # The FIFO reader will deliver those blocks first, even after a stall.
        self._owed_blocks = self._warmup_inputs - _MEASURED_PIPELINE_BLOCKS - 1
        self._ready = True
        logger.info(
            "Master processing ready after %.3f s; discarded %d silent and %d non-silent warmup input blocks",
            time.monotonic() - self._warmup_started,
            self._warmup_silent_drops,
            self._warmup_audio_drops,
        )

    def _discard_covered_output(self, generation: int) -> None:
        discarded = 0
        # Debt counts processed blocks for periods already played dry.
        # Drain whatever has arrived even if it cannot repay all debt:
        # waiting for the whole debt would deadlock a full output queue.
        while self._owed_blocks and self._output and self._output[0][0] == generation:
            self._output.popleft()
            self._owed_blocks -= 1
            discarded += 1
        if discarded:
            self._stall_progress_at = time.monotonic()
            self._output_cond.notify_all()

    def _play_processed(self, output: np.ndarray) -> np.ndarray:
        if self._stall_started is not None:
            now = time.monotonic()
            for summary in (self._stall_warning, self._stall_recovery):
                summary.longest = max(summary.longest, now - self._stall_started)
            self._stall_recovery.log(now, logging.INFO, "Master output stall ended")
            self._reset_stall()
            self._error = None
            self._overflow_reported = False
            self._healthy_outputs = 0
        if self._recovering:
            if np.any(output):
                self._fallback_delay.popleft()
                self._recovering = False
            else:
                # Startup padding can outlast the output cushion. Only
                # count silence as healthy when the due input is quiet.
                output = self._delayed_fallback()
                if np.any(output):
                    self._wet_blocks = 0
                    return output
            self._error = None
            self._overflow_reported = False
        elif self._fallback_delay:
            dry = self._fallback_delay.popleft()
            if not np.any(output) and np.any(dry):
                return self._bypass_silent_output(dry)
        if self._error == _SILENT_OUTPUT:
            self._error = None
            self._overflow_reported = False
        if self._restart_backoff.last != -math.inf:
            self._wet_blocks += 1
            if self._wet_blocks >= round(_RESTART_WINDOW_SECONDS / BLOCK_SECONDS):
                self._restart_backoff.reset()
        if self._error and "overflow" in self._error:
            self._healthy_outputs += 1
            if self._healthy_outputs >= round(1.0 / BLOCK_SECONDS):
                self._error = None
                self._overflow_reported = False
                self._healthy_outputs = 0
        return output

    def _cover_stall(self) -> np.ndarray:
        now = time.monotonic()
        message = "master output stalled; using delayed dry audio"
        if self._stall_started is None:
            self._stall_started = self._stall_progress_at = now
            # A preceding input overflow must not hide this warning.
            self._healthy_outputs = 0
            self._stall_warning.stalls += 1
            self._stall_recovery.stalls += 1
        self._error = message
        self._owed_blocks += 1
        for summary in (self._stall_warning, self._stall_recovery):
            summary.blocks += 1
            summary.longest = max(summary.longest, now - self._stall_started)
        if (
            now - self._stall_progress_at >= _STALL_TIMEOUT_SECONDS
            and not self._restart_backoff.remaining(now)
        ):
            self._restart_processor(
                now, "master output stalled for 3 seconds; restarting processor"
            )
        else:
            self._stall_warning.log(now, logging.WARNING, self._error)
        return self._delayed_fallback()

    def _bypass_silent_output(self, dry: np.ndarray) -> np.ndarray:
        """Play the due dry block instead of processed silence, and say so.

        Silence is not progress while the programme is audible, so it must
        neither reach air nor count toward clearing the restart backoff.
        """
        self._set_error(_SILENT_OUTPUT)
        self._wet_blocks = 0
        return self._fallback(dry)

    def _restart_processor(self, now: float, message: str) -> None:
        """Replace the processor under the shared restart backoff."""
        self._restart_backoff.record(now)
        self._error = message
        logger.warning("%s; next restart eligible in %.0f s", message, self._restart_backoff.delay)
        self._switch(True)

    def _reset_stall(self) -> None:
        self._wet_blocks = 0
        self._owed_blocks = 0
        self._stall_started = None
        # Also the no-output watchdog's clock: reset at each switch and spawn,
        # so a replacement gets its full grace from when it starts.
        self._stall_progress_at = time.monotonic()

    def _switch(self, enabled: bool, mode: str | None = None) -> None:
        changing_processor = enabled and self._enabled
        if not changing_processor or mode is not None:
            self._restart_backoff.reset()
        self._enabled = enabled
        if mode is not None:
            self._mode = mode
            self._preset = self._stereotool_signature() if mode == "stereotool" else None
        self._output_guard_blocks = (
            _STEREOTOOL_GUARD_BLOCKS if self._mode == "stereotool" else _OUTPUT_GUARD_BLOCKS
        )
        self._generation += 1
        self._input.clear()
        self._output.clear()
        self._ready = False
        self._reset_stall()
        self._warmup_started = time.monotonic()
        self._warmup_inputs = 0
        self._warmup_silent_drops = 0
        self._warmup_audio_drops = 0
        self._first_input_elapsed = None
        self._failed = False
        self._recovering = changing_processor
        if not changing_processor:
            self._fallback_delay.clear()
        self._changed.set()
        self._output_cond.notify_all()
        self._input_cond.notify_all()

    def _stereotool_signature(self) -> tuple[Path, float, int]:
        source = self._select_preset()
        drive_db = float(self._select_agc_drive())
        if not math.isfinite(drive_db) or not 0 <= drive_db <= 12:
            raise ValueError("playback.stereotool_agc_drive_db must be between 0 and 12")
        return source, drive_db, self._setup_generation()

    def _runtime_stereotool_preset(self, signature: tuple[Path, float, int]) -> Path:
        source, drive_db, _setup = signature
        try:
            data = source.read_bytes()
        except OSError as exc:
            if source == INCLUDED_PATH:
                raise
            # A preset deleted or renamed outside AutoDJ must not leave
            # Stereo Tool on its unprocessed defaults.
            logger.warning(
                "Stereo Tool preset %s is unavailable (%s); using the included one", source, exc
            )
            source = INCLUDED_PATH
            data = source.read_bytes()
        if drive_db == 0:
            self._note_preset_warning(None)
            return source
        try:
            data = agc_drive_preset_data(data, drive_db)
        except ValueError as exc:
            if source == INCLUDED_PATH:
                raise
            # The station chose this preset: play it as written rather than
            # swapping in another one, and say the drive boost is not applied.
            self._note_preset_warning(
                f"Preset {source.name} has no pre-compressor Drive setting; AGC drive not applied",
                exc,
            )
            return source
        self._note_preset_warning(None)
        target = Path(self._preset_temp.name) / "runtime.sts"
        target.write_bytes(data)
        return target

    def _read_reports(self, stream: object) -> None:
        """Keep the Stereo Tool host's report lines; ignore everything else it prints."""
        readline = getattr(stream, "readline", None)
        if readline is None:
            return
        while True:
            try:
                raw = readline(8192)
            except (OSError, ValueError):
                return
            if not raw or not isinstance(raw, bytes | str):
                return
            line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
            # The library's own output may share the line.
            at = line.find(REPORT_PREFIX)
            if at < 0:
                continue
            try:
                values = json.loads(line[at + len(REPORT_PREFIX) :])
            except ValueError:
                continue
            if isinstance(values, dict):
                self._note_report(values)

    def _note_report(self, values: dict[str, object]) -> None:
        kept: dict[str, object] = {}
        for name, kind in (
            ("version", str),
            ("latency_ms", (int, float)),
            ("preset_load_type", int),
            ("licensed", bool),
            ("unlicensed", str),
            ("error", str),
            ("missing", bool),
        ):
            value = values.get(name)
            if isinstance(value, kind):
                kept[name] = value[:500] if isinstance(value, str) else value
        with self._lock:
            self._stereotool_report.update(kept)
        if "version" in kept or "latency_ms" in kept:
            logger.info(
                "Stereo Tool %s started; its preset adds %s ms, dropped to stay in time "
                "(preset load type %s)",
                kept.get("version", "(version unknown)"),
                kept.get("latency_ms", "?"),
                kept.get("preset_load_type", "?"),
            )
        if kept.get("licensed") is True:
            logger.info("Stereo Tool says its licence covers this preset")
        elif kept.get("licensed") is False:
            logger.warning(
                "Stereo Tool is not licensed for this preset: %s",
                kept.get("unlicensed") or "no valid licence key",
            )

    def _note_preset_warning(self, message: str | None, cause: Exception | None = None) -> None:
        with self._lock:
            changed = message != self._preset_warning
            self._preset_warning = message
        if message is not None and changed:
            logger.warning("%s (%s)", message, cause)

    def _set_error(self, message: str) -> None:
        self._error = message
        self._healthy_outputs = 0
        if not self._overflow_reported:
            logger.warning("%s", message)
            self._overflow_reported = True

    def _delayed_fallback(self) -> np.ndarray:
        """Return bounded makeup audio at the pipeline's established delay."""
        if len(self._fallback_delay) <= _MEASURED_PIPELINE_BLOCKS:
            return np.zeros((BLOCK_FRAMES, 2), dtype=np.float32)
        return self._fallback(self._fallback_delay.popleft())

    @staticmethod
    def _fallback(audio: np.ndarray) -> np.ndarray:
        # Keep the final makeup linear up to 75% of the sample ceiling. The
        # knee starts at the same slope, then approaches the ceiling smoothly.
        knee = 0.75 * _LIMIT / _MAKEUP
        headroom = 0.25 * _LIMIT
        magnitude = np.abs(audio)
        excess = np.maximum(magnitude - knee, 0)
        width = headroom / _MAKEUP
        shoulder = 1 - width / (excess + width)
        limited = np.minimum(magnitude, knee) * _MAKEUP + headroom * shoulder
        return np.copysign(limited, audio)

    def _lifecycle(self) -> None:
        active_generation = -1
        proc = post_proc = None
        writer = reader = None
        stop: threading.Event | None = None
        while True:
            with self._lock:
                closed = self._closed
                enabled = self._enabled
                generation = self._generation
                mode = self._mode
                preset = self._preset
            name = "Stereo Tool" if mode == "stereotool" else "FFmpeg"
            if closed:
                self._stop_pipeline(proc, writer, reader, stop, post_proc)
                self._preset_temp.cleanup()
                return
            if not enabled:
                if proc is not None:
                    self._stop_pipeline(proc, writer, reader, stop, post_proc)
                    proc = post_proc = writer = reader = None
                    stop = None
                    active_generation = -1
                self._changed.wait(0.1)
                self._changed.clear()
                continue
            if proc is None or generation != active_generation:
                if proc is not None:
                    self._stop_pipeline(proc, writer, reader, stop, post_proc)
                    proc = post_proc = None
                # Set only while the processor itself starts: a file missing
                # then is Stereo Tool's library, not a preset.
                starting_program = False
                try:
                    command_preset = None
                    library = ""
                    license_key = None
                    if mode == "stereotool":
                        library = self._stereotool_path()
                        license_key = self._stereotool_license()
                        with self._lock:
                            # Tagged with what it starts with, so a report from
                            # before a key change is not taken for the new key's.
                            self._stereotool_report = {"generation": self._setup_generation()}
                    if mode == "stereotool" and preset is not None:
                        # Build after stopping the old child so one temp file can be reused safely.
                        command_preset = self._runtime_stereotool_preset(preset)
                    starting_program = True
                    if (
                        mode == "stereotool"
                        and self._library_present is not None
                        and not self._library_present(library)
                    ):
                        raise FileNotFoundError(library)
                    stereotool = mode == "stereotool"
                    proc = self._factory(  # nosec B603 -- fixed argv (our own host or FFmpeg), no shell
                        _command(mode, library, command_preset, self._preset_temp.name),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE if stereotool else subprocess.DEVNULL,
                        bufsize=0,
                        creationflags=_creation_flags(),
                        **({"env": _child_env()} if stereotool else {}),
                    )
                    starting_program = False
                    if proc.stdin is None or proc.stdout is None:
                        raise OSError(f"{name} master pipes unavailable")
                    if stereotool:
                        self._start_reports(proc)
                        try:
                            self._send_header(proc, license_key)
                        except OSError:
                            # The helper may have said why it stopped reading.
                            said = self._helper_error(proc)
                            if said is None:
                                raise
                            raise OSError(said) from None
                        license_key = None
                    post_proc = None
                    if mode == "stereotool":
                        post_proc = self._factory(  # nosec B603 -- fixed FFmpeg argv, no shell
                            _ffmpeg_command(_STEREOTOOL_OUTPUT_FILTER),
                            stdin=proc.stdout,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            bufsize=0,
                            creationflags=_creation_flags(),
                        )
                        if post_proc.stdout is None:
                            raise OSError("Stereo Tool output limiter pipe unavailable")
                        proc.stdout.close()
                except Exception as exc:
                    self._stop_pipeline(proc, None, None, None, post_proc)
                    proc = post_proc = None
                    cause = _unavailable(mode, exc, missing=starting_program)
                    self._wait_for_retry(generation, f"{name} master unavailable: {cause}")
                    continue
                active_generation = generation
                stop = threading.Event()
                writer = station_thread(
                    target=self._run_pipe,
                    args=("writer", self._write_loop, proc, active_generation, stop),
                    name="autodj-master-writer",
                    daemon=True,
                )
                reader = station_thread(
                    target=self._run_pipe,
                    args=("reader", self._read_loop, post_proc or proc, active_generation, stop),
                    name="autodj-master-reader",
                    daemon=True,
                )
                stale = False
                with self._lock:
                    if active_generation == self._generation and self._enabled:
                        self._proc = proc
                        self._ready = False
                        self._reset_stall()
                        self._failed = False
                        self._overflow_reported = False
                        if not self._recovering:
                            self._error = None
                    else:
                        stale = True
                if stale:
                    self._stop_pipeline(proc, writer, reader, stop, post_proc)
                    proc = post_proc = writer = reader = None
                    stop = None
                    continue
                writer.start()
                reader.start()
            exited = next(
                (
                    stage
                    for stage in (proc, post_proc)
                    if stage is not None and stage.poll() is not None
                ),
                None,
            )
            if exited is not None or (stop is not None and stop.is_set()):
                if exited is not None:
                    stage_name = (
                        "Stereo Tool output limiter" if exited is post_proc else f"{name} master"
                    )
                    reason = f"{stage_name} exited ({exited.returncode}); using limited bypass"
                else:
                    reason = f"{name} master pipe stopped; using limited bypass"
                self._stop_pipeline(proc, writer, reader, stop, post_proc)
                if mode == "stereotool" and exited is not post_proc:
                    reported = self._helper_error(proc)
                    if reported is not None:
                        reason = f"{name} master unavailable: {reported}"
                proc = post_proc = writer = reader = None
                stop = None
                active_generation = -1
                self._wait_for_retry(generation, reason)
                continue
            self._changed.wait(0.02)
            self._changed.clear()

    def _wait_for_retry(self, generation: int, reason: str) -> None:
        with self._lock:
            if self._closed or generation != self._generation:
                return
            self._proc = None
            self._ready = False
            self._reset_stall()
            self._failed = self._recovering = True
            self._warmup_inputs = 0
            self._input.clear()
            self._output.clear()
            self._error = reason
            now = time.monotonic()
            delay = max(0.5, self._restart_backoff.remaining(now))
            deadline = now + delay
        logger.warning("%s; retrying in %g seconds", reason, delay)
        while True:
            with self._lock:
                if self._closed or generation != self._generation:
                    return
                now = time.monotonic()
                if now >= deadline:
                    self._restart_backoff.record(now)
                    return
                self._changed.clear()
            self._changed.wait(deadline - now)

    def _start_reports(self, proc: subprocess.Popen[bytes]) -> None:
        stream = getattr(proc, "stderr", None)
        if stream is None:
            return
        thread = station_thread(
            target=self._read_reports, args=(stream,), name="autodj-stereo-tool-report", daemon=True
        )
        self._report_threads[proc] = thread
        thread.start()

    def _helper_error(self, proc: subprocess.Popen[bytes]) -> str | None:
        """The error the Stereo Tool helper reported before it stopped, if any."""
        thread = getattr(self, "_report_threads", {}).get(proc)
        if thread is not None and thread.ident is not None:
            thread.join(timeout=1.0)
        with self._lock:
            said = self._stereotool_report.get("error")
            missing = self._stereotool_report.get("missing")
        if not isinstance(said, str):
            return None
        return STEREOTOOL_MISSING if missing else said

    @staticmethod
    def _send_header(proc: subprocess.Popen[bytes], license_key: str | None) -> None:
        """Hand the host its licence key over stdin, then forget the copy."""
        header = encode_header(license_key)
        try:
            view = memoryview(header)
            stdin = proc.stdin
            assert stdin is not None
            while view:
                written = stdin.write(view)
                if not isinstance(written, int):
                    break  # a buffered stream (or a test's stand-in) took it all
                if not written:
                    raise OSError("Stereo Tool did not take its settings")
                view = view[written:]
        finally:
            del view
            zero(header)

    def _run_pipe(
        self,
        name: str,
        loop: Callable[[subprocess.Popen[bytes], int, threading.Event], str | None],
        proc: subprocess.Popen[bytes],
        generation: int,
        stop: threading.Event,
    ) -> None:
        try:
            reason = loop(proc, generation, stop)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
        with self._lock:
            superseded = stop.is_set() or self._closed or generation != self._generation
            if not superseded:
                stop.set()
                self._changed.set()
        # Logged after the lock is released: a slow log handler must not keep
        # the mix bus from getting its next block.
        if superseded:
            logger.debug("Master pipe %s stopped with its pipeline", name)
        else:
            logger.warning("Master pipe %s stopped: %s", name, reason)

    def _write_loop(
        self, proc: subprocess.Popen[bytes], generation: int, stop: threading.Event
    ) -> str | None:
        stdin = proc.stdin
        if stdin is None:
            return "stdin unavailable"
        # The Stereo Tool host processes whole 1024-frame blocks.
        write_bytes = (1024 if self._mode == "stereotool" else BLOCK_FRAMES) * 2 * 4
        pending = bytearray()
        while not stop.is_set():
            with self._input_cond:
                while (
                    not self._input
                    and not stop.is_set()
                    and generation == self._generation
                    and self._enabled
                ):
                    self._input_cond.wait(timeout=0.1)
                if stop.is_set() or generation != self._generation or not self._enabled:
                    return None
                block = self._input.popleft() if self._input else None
            if block is None:
                continue
            if block[0] != generation:
                continue
            pending.extend(block[1])
            try:
                while len(pending) >= write_bytes:
                    payload = memoryview(bytes(pending[:write_bytes]))
                    del pending[:write_bytes]
                    while payload:
                        written = stdin.write(payload)
                        if not written:
                            return "stdin accepted no bytes"
                        payload = payload[written:]
            except (OSError, ValueError) as exc:
                return str(exc)
        return None

    def _read_loop(
        self, proc: subprocess.Popen[bytes], generation: int, stop: threading.Event
    ) -> str | None:
        stdout = proc.stdout
        if stdout is None:
            return "stdout unavailable"
        frame_bytes = BLOCK_FRAMES * 2 * 4
        pending = bytearray()
        while not stop.is_set():
            try:
                # Take whatever is ready, up to a few blocks: each read gives up
                # the GIL, so a backlog is drained in one call, not one per block.
                data = stdout.read(frame_bytes * 8)
            except (OSError, ValueError) as exc:
                return str(exc)
            if not data:
                return "stdout reached EOF"
            pending.extend(data)
            while len(pending) >= frame_bytes:
                # A writable bytearray copy: copying with NumPy gives up the GIL.
                raw = pending[:frame_bytes]
                del pending[:frame_bytes]
                audio = np.frombuffer(raw, dtype=np.float32).reshape(BLOCK_FRAMES, 2)
                nan_to_num_in_place(audio)
                with self._output_cond:
                    while (
                        len(self._output) >= _QUEUE_BLOCKS
                        and not stop.is_set()
                        and generation == self._generation
                        and self._enabled
                    ):
                        # Keep the queue bounded without discarding timeline
                        # blocks when the bus is briefly delayed. Backpressure
                        # propagates through the processor's pipe until consumption
                        # resumes.
                        self._output_cond.wait(timeout=0.1)
                    if stop.is_set() or generation != self._generation or not self._enabled:
                        return None
                    self._output.append((generation, audio))
                    # A processor still writing is not hung, whatever the
                    # warmup watchdog would otherwise conclude.
                    self._stall_progress_at = time.monotonic()
                    self._output_cond.notify_all()
        return None

    def _stop_pipeline(
        self,
        proc: subprocess.Popen[bytes] | None,
        writer: threading.Thread | None,
        reader: threading.Thread | None,
        stop: threading.Event | None,
        post_proc: subprocess.Popen[bytes] | None = None,
    ) -> None:
        if stop is not None:
            stop.set()
        processes = [stage for stage in (proc, post_proc) if stage is not None]
        # Killed, not terminated: nothing reads a stopped pipeline's output,
        # and on Linux an FFmpeg stage blocked writing to a full pipe ignores
        # SIGTERM, so terminating only added the wait below before the kill.
        for stage in processes:
            with contextlib.suppress(OSError, ProcessLookupError):
                stage.kill()
        for stage in processes:
            try:
                stage.wait(timeout=0.5)
            except (subprocess.TimeoutExpired, OSError):
                with contextlib.suppress(OSError, ProcessLookupError):
                    stage.kill()
                with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                    stage.wait(timeout=0.5)
            if stage.poll() is not None:
                with self._spawn_lock:
                    self._children.discard(stage)
                with _LIVE_LOCK:
                    _LIVE_PROCESSES.discard(stage)
            report = getattr(self, "_report_threads", {}).pop(stage, None)
            if report is not None and report.ident is not None:
                # It ends with the process; its last line may say why.
                report.join(timeout=0.5)
            for stream in (
                getattr(stage, "stdin", None),
                getattr(stage, "stdout", None),
                getattr(stage, "stderr", None),
            ):
                try:
                    if stream:
                        stream.close()
                except OSError:
                    pass
        for thread in (writer, reader):
            if thread is not None and thread.ident is not None:
                thread.join(timeout=0.25)

    def _factory(self, *args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        """Start one mastering process, unless this master refuses new ones."""
        with self._spawn_lock:
            if self._refuse_spawns:
                raise OSError("the mastering process is shutting down")
            proc = self._popen(*args, **kwargs)
            self._children.add(proc)
            with _LIVE_LOCK:
                _LIVE_PROCESSES.add(proc)
        bind_to_autodj(proc)
        return proc

    def refuse_new_processes(self) -> None:
        """Start no more processes; the worker stops at its next look."""
        with self._spawn_lock:
            self._refuse_spawns = True
        with self._lock:
            self._closed = True
            self._changed.set()

    def processes_gone(self) -> bool:
        """Whether every process this master started has ended."""
        with self._spawn_lock:
            self._children = {proc for proc in self._children if proc.poll() is None}
            return not self._children

    def close(self) -> bool:
        """Stop the worker and its processes; return whether every process has ended.

        A second call does not wait for the worker again; it kills any
        process of this master still running and says whether all ended,
        so a caller can try again until they have.
        """
        self.refuse_new_processes()
        if not self._closing_waited:
            self._closing_waited = True
            self._worker.join(timeout=2.0)
        if self.processes_gone():
            return True
        with self._spawn_lock:
            alive = list(self._children)
        for proc in alive:
            _end_process(proc)
        return self.processes_gone()
