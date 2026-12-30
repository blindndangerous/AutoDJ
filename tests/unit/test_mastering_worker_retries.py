"""Recovery of failed mastering processes and pipes before the first wet block."""

import io
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from autodj import mastering
from autodj.mastering import BLOCK_FRAMES, ContinuousMaster


def test_failed_starts_obey_backoff_even_when_woken(monkeypatch, caplog):
    now = 0.0
    attempts = []

    def fail(*args, **kwargs):
        attempts.append(now)
        if len(attempts) == 6:
            master._closed = True
        raise OSError("processor unavailable")

    class ClockEvent(threading.Event):
        def wait(self, timeout):
            nonlocal now
            # Simulate spurious wakeups during every long cooldown.
            now += min(timeout, 0.25)

    master = ContinuousMaster(mode=lambda: "off", popen_factory=fail)
    master.close()
    master._closed = master._refuse_spawns = False
    master._changed = ClockEvent()
    master._enabled = True
    master._mode = "smooth"
    monkeypatch.setattr(mastering, "time", SimpleNamespace(monotonic=lambda: now))
    master._lifecycle()
    assert attempts == [0.0, 0.5, 1.0, 31.0, 91.0, 211.0]
    assert "processor unavailable" in caplog.text
    assert "120" in caplog.text


@pytest.mark.parametrize("broken_pipe", ["reader", "writer"])
def test_broken_pipe_during_warmup_uses_dry_and_retries(broken_pipe, caplog):
    stopped = threading.Event()

    class Output(io.BytesIO):
        def read(self, size):
            if broken_pipe == "writer":
                stopped.wait(3)
            return b""

    class Input(io.BytesIO):
        def write(self, data):
            if broken_pipe == "writer":
                raise BrokenPipeError("processor input closed")
            return super().write(data)

    class Child:
        stdin = Input()
        stdout = Output()
        returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -1
            stopped.set()

        def wait(self, timeout):
            return self.returncode

    attempts = []

    def spawn(*args, **kwargs):
        attempts.append(None)
        if len(attempts) > 1:
            raise OSError("replacement unavailable")
        return Child()

    master = ContinuousMaster(popen_factory=spawn)
    programme = np.full((BLOCK_FRAMES, 2), 0.05, dtype=np.float32)
    try:
        master.process(programme)
        assert stopped.wait(2)
        deadline = time.monotonic() + 3
        while len(attempts) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(attempts) >= 2
        for _ in range(30):
            output = master.process(programme)
        assert np.all(output > 0)
        assert broken_pipe in caplog.text.lower()
        reason = "EOF" if broken_pipe == "reader" else "processor input closed"
        assert reason in caplog.text
    finally:
        master.close()
