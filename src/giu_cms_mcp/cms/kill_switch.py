"""The kill switch: one setting that pauses all CMS traffic (T060).

While it is on, no request leaves for the CMS, logins included: the CMS client
calls `KillSwitch.check` before it sends anything, and every tool returns the
`cms_paused` error (docs/engineering/operations.md#kill-switch).

The switch is on if either

- `CMS_PAUSED` is set to a true value when the process starts (works even when
  the database is unhealthy; changing it needs a restart), or
- the `cms_paused` row of the `settings` table is `true`. It is read again at
  most every `max_age` seconds, so turning it on or off takes effect within
  about a second, without a restart.

If the database can't be read, the last value read stays in force (off if none
was ever read), and the database is tried again after `retry_after_failure`
seconds; the `CMS_PAUSED` override is the way to pause traffic in that case.

Each process logs `kill_switch_on` and `kill_switch_off` when it sees the switch
change, and `cms_request_paused` for every request it refuses.
"""

import logging
import math
import threading
import time
from collections.abc import Callable

from giu_cms_mcp.config import Settings
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.settings import read_cms_paused

logger = logging.getLogger(__name__)

DEFAULT_MAX_AGE_SECONDS = 1.0
DEFAULT_RETRY_AFTER_FAILURE_SECONDS = 10.0
CONNECT_TIMEOUT_SECONDS = 2


class CmsPausedError(Exception):
    """The kill switch is on: nothing was sent to the CMS."""

    code = "cms_paused"

    def __init__(self) -> None:
        super().__init__("CMS traffic is paused by the kill switch; nothing was sent.")


class KillSwitch:
    """Whether CMS traffic is paused, from `CMS_PAUSED` and the database.

    `read_flag` reads the database setting; without it only `forced` (the
    environment override) counts. Safe to use from several threads.
    """

    def __init__(
        self,
        read_flag: Callable[[], bool] | None = None,
        *,
        forced: bool = False,
        max_age: float = DEFAULT_MAX_AGE_SECONDS,
        retry_after_failure: float = DEFAULT_RETRY_AFTER_FAILURE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._read_flag = read_flag
        self._forced = forced
        self._max_age = max_age
        self._retry_after_failure = retry_after_failure
        self._clock = clock
        self._lock = threading.Lock()
        self._flag = False
        self._next_read = -math.inf
        self._read_failing = False
        # A forced switch is announced by `configure_kill_switch`, after logging is set up.
        self._paused: bool | None = True if forced else None

    @classmethod
    def from_settings(cls, settings: Settings) -> "KillSwitch":
        """The switch for a web or dev-mode process: `CMS_PAUSED`, then the database.

        It reads the database through its own engine, with a short connect
        timeout, so an unreachable database delays CMS requests by seconds only.
        """
        engine = create_engine(settings, connect_timeout=CONNECT_TIMEOUT_SECONDS)
        return cls(lambda: read_cms_paused(engine), forced=settings.cms_paused)

    def paused(self) -> bool:
        """True while CMS traffic is paused."""
        with self._lock:
            paused = self._forced or self._database_flag()
            if paused != self._paused:
                if paused:
                    logger.warning("kill_switch_on", extra={"source": "database"})
                elif self._paused is not None:
                    logger.info("kill_switch_off", extra={"source": "database"})
                self._paused = paused
            return paused

    def check(self, method: str, path: str) -> None:
        """Raise `CmsPausedError` if a request to the CMS must not be sent now.

        `path` must not contain the query string.
        """
        if self.paused():
            logger.info("cms_request_paused", extra={"method": method, "path": path})
            raise CmsPausedError()

    def _database_flag(self) -> bool:
        if self._read_flag is None or self._forced:
            return self._flag
        now = self._clock()
        if now < self._next_read:
            return self._flag
        try:
            self._flag = self._read_flag()
        except Exception:
            if not self._read_failing:
                # The formatter writes the error's type and frames, not its message.
                logger.warning("kill_switch_read_failed", exc_info=True)
            self._read_failing = True
            self._next_read = now + self._retry_after_failure
            return self._flag
        if self._read_failing:
            logger.info("kill_switch_read_recovered")
            self._read_failing = False
        self._next_read = now + self._max_age
        return self._flag

    def __repr__(self) -> str:
        return f"KillSwitch(forced={self._forced}, paused={self._paused})"

    @property
    def forced(self) -> bool:
        """True if `CMS_PAUSED` holds the switch on for this process's lifetime."""
        return self._forced


_current = KillSwitch()
_current_lock = threading.Lock()


def current_kill_switch() -> KillSwitch:
    """The process's kill switch; off, from no source, until `configure_kill_switch`."""
    with _current_lock:
        return _current


def configure_kill_switch(switch: KillSwitch) -> KillSwitch:
    """Make `switch` the process's kill switch. Returns the previous one.

    The web process and dev mode call it once at start-up, after
    `configure_logging`. CMS clients look it up before every request, so clients
    created earlier use it too. A switch forced on by `CMS_PAUSED` is logged
    here as `kill_switch_on`.
    """
    global _current
    with _current_lock:
        previous, _current = _current, switch
    if switch.forced:
        logger.warning("kill_switch_on", extra={"source": "environment"})
    return previous
