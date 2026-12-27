"""The worker's children that no student waits for: OCR and the images drawn in advance.

They are paused while a page is drawn that a student waits for (T149). A lower priority
alone doesn't help: the container has one CPU as a quota over the host's cores, so two
busy processes on different cores each get half of it. A paused child keeps its memory
and goes on where it stopped, so nothing is read twice.

Time spent paused doesn't count in the children's time limits (`running_time`).
"""

import contextlib
import os
import signal
import sys
import threading
import time
from collections.abc import Iterator
from multiprocessing.pool import Pool


def child_ids(pool: Pool) -> list[int]:
    return [process.pid for process in pool._pool]  # type: ignore[attr-defined]


def send_signal(process_id: int, name: str) -> None:
    # Windows, used only in development, can't pause a process.
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError):
            os.kill(process_id, getattr(signal, name))


class BackgroundChildren:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pools: list[Pool] = []
        self._pauses = 0
        self._paused_at = 0.0
        self._paused_seconds = 0.0

    def add(self, pool: Pool) -> None:
        with self._lock:
            self._pools.append(pool)
            if self._pauses:
                self._signal(pool, "SIGSTOP")

    def remove(self, pool: Pool) -> None:
        """Call it before stopping the child: a paused one would not stop."""
        with self._lock:
            if pool in self._pools:
                self._pools.remove(pool)
                self._signal(pool, "SIGCONT")

    @contextlib.contextmanager
    def paused(self) -> Iterator[None]:
        with self._lock:
            self._pauses += 1
            if self._pauses == 1:
                self._paused_at = time.monotonic()
                for pool in self._pools:
                    self._signal(pool, "SIGSTOP")
        try:
            yield
        finally:
            with self._lock:
                self._pauses -= 1
                if self._pauses == 0:
                    self._paused_seconds += time.monotonic() - self._paused_at
                    for pool in self._pools:
                        self._signal(pool, "SIGCONT")

    def running_time(self) -> float:
        """A clock like `time.monotonic` that stands still during a pause."""
        with self._lock:
            now = self._paused_at if self._pauses else time.monotonic()
            return now - self._paused_seconds

    def _signal(self, pool: Pool, name: str) -> None:
        for process_id in child_ids(pool):
            send_signal(process_id, name)


background = BackgroundChildren()
