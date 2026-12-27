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
from multiprocessing.process import BaseProcess

type Child = Pool | BaseProcess


def child_ids(child: Child) -> list[int]:
    if isinstance(child, BaseProcess):
        # Once a child has ended, its ID may be another process's.
        return [child.pid] if child.pid is not None and child.is_alive() else []
    return [process.pid for process in child._pool]  # type: ignore[attr-defined]


def send_signal(process_id: int, name: str) -> None:
    # Windows, used only in development, can't pause a process.
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError):
            os.kill(process_id, getattr(signal, name))


class BackgroundChildren:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._children: list[Child] = []
        self._pauses = 0
        self._paused_at = 0.0
        self._paused_seconds = 0.0

    def add(self, child: Child) -> None:
        with self._lock:
            self._children.append(child)
            if self._pauses:
                self._signal(child, "SIGSTOP")

    def remove(self, child: Child) -> None:
        """Call it before stopping the child: a paused one would not stop."""
        with self._lock:
            if child in self._children:
                self._children.remove(child)
                self._signal(child, "SIGCONT")

    @contextlib.contextmanager
    def paused(self) -> Iterator[None]:
        with self._lock:
            self._pauses += 1
            if self._pauses == 1:
                self._paused_at = time.monotonic()
                for child in self._children:
                    self._signal(child, "SIGSTOP")
        try:
            yield
        finally:
            with self._lock:
                self._pauses -= 1
                if self._pauses == 0:
                    self._paused_seconds += time.monotonic() - self._paused_at
                    for child in self._children:
                        self._signal(child, "SIGCONT")

    def running_time(self) -> float:
        """A clock like `time.monotonic` that stands still during a pause."""
        with self._lock:
            now = self._paused_at if self._pauses else time.monotonic()
            return now - self._paused_seconds

    def _signal(self, child: Child, name: str) -> None:
        for process_id in child_ids(child):
            send_signal(process_id, name)


background = BackgroundChildren()
