"""Alerts from log events (T062), sent on by the hosting platform's log alerts.

There is no metrics or error-tracking service: the structured logs (`logs.py`) are
the metrics and error reports (T062 Q1). `configure_logging` gives every process an
`AlertMonitor`, which watches the process's own log events and, when a rule fires,
writes one `alert` event:

    {"ts": "...", "level": "critical", "process": "web", "logger": "giu_cms_mcp.alerts",
     "event": "alert", "rule": "cms_layout_changed", "count": 1, "page": "home"}

The platform then needs one log alert rule, "a line whose `event` is `alert`", that
notifies the maintainers by email, Telegram, SMS or phone, and WhatsApp (T062 Q2;
docs/engineering/operations.md#alerts).

Rules (`rule`, and the fields it adds besides `count`):

- `cms_request_blocked`: the allow-list blocked a request, so the blocked-request
  count is above zero; always a bug (T008, T062 Q3). `method`, `path`,
  `blocked_total`.
- `portal_request_blocked`: the same for the student portal's allow-list and deny
  list (T089, D16). `method`, `path`, `blocked_total`.
- `cms_layout_changed`: a parser didn't find the elements it expects. `page`, one
  alert key per page type.
- `kill_switch_on`: the process saw the kill switch turn on. `source`.
- `portal_switch_on`: the same for the portal's own switch (T088). `source`.
- `cms_auth_rejected_spike`: `AUTH_REJECTED_SPIKE.threshold` or more CMS 401s
  (`cms_auth_rejected`) within its window. `threshold`, `window_seconds`.
- `cms_errors_spike`: as many CMS server errors (`cms_request` with a status of 500
  or more) or failed CMS requests (`cms_request_failed`) within its window.
  `threshold`, `window_seconds`.

The notifier's rules (T126, operations.md#notifier-alerts):

- `notify_webhook_set`: a webhook is set on the bot, which only someone holding the
  token can do (security-review-T111.md F4). No fields.
- `notify_poll_conflict`: `getUpdates` answered 409 Conflict: another process polls
  with the same token, or a webhook is set (F4). No fields.
- `notify_unwrap_failed`: a student's notifications copy didn't open. `reason`
  (`unavailable`, `refused` or `corrupt`), one alert key per reason.
- `notify_auth_stopped_spike`: `AUTH_STOPPED_SPIKE.threshold` or more
  `notify_auth_stopped` within its window. `threshold`, `window_seconds`.
- `notify_send_throttled_spike`: as many Telegram 429s (`notify_send_throttled`)
  within its window. `threshold`, `window_seconds`.

Each rule (and page) alerts at most once per cooldown. `count` is how many times
the rule matched since its last alert, or for a spike, the events in the window.
Counts are per process: with several web replicas, each one counts its own.

An alert copies only the fields named above from the event, never the rest of the
record, and is written by the same JSON formatter, so it follows the logging rules
(docs/engineering/security.md#logging-rules).
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

ALERT_EVENT = "alert"
DEFAULT_COOLDOWN_SECONDS = 15 * 60.0


@dataclass(frozen=True)
class Spike:
    """`threshold` matching events within `window_seconds` fire the rule."""

    threshold: int
    window_seconds: float


AUTH_REJECTED_SPIKE = Spike(threshold=10, window_seconds=5 * 60.0)
CMS_ERRORS_SPIKE = Spike(threshold=10, window_seconds=5 * 60.0)
AUTH_STOPPED_SPIKE = Spike(threshold=5, window_seconds=60 * 60.0)
SEND_THROTTLED_SPIKE = Spike(threshold=5, window_seconds=10 * 60.0)

# Events that alert every time (within the cooldown), and the fields the alert copies.
_IMMEDIATE: dict[str, tuple[str, ...]] = {
    "cms_request_blocked": ("method", "path", "blocked_total"),
    "portal_request_blocked": ("method", "path", "blocked_total"),
    "cms_layout_changed": ("page",),
    "kill_switch_on": ("source",),
    "portal_switch_on": ("source",),
    "notify_webhook_set": (),
    "notify_poll_conflict": (),
    "notify_unwrap_failed": ("reason",),
}
# The field whose value gets its own cooldown, so each broken page type alerts.
_KEY_FIELDS: dict[str, str] = {
    "cms_layout_changed": "page",
    "notify_unwrap_failed": "reason",
}

AUTH_REJECTED_RULE = "cms_auth_rejected_spike"
CMS_ERRORS_RULE = "cms_errors_spike"
AUTH_STOPPED_RULE = "notify_auth_stopped_spike"
SEND_THROTTLED_RULE = "notify_send_throttled_spike"


class AlertMonitor:
    """Writes an `alert` event when a rule above fires. See the module docstring.

    The log handler calls `observe` with every record after writing it.
    Thread-safe: the CMS client logs from worker threads.
    """

    def __init__(
        self,
        *,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        auth_rejected: Spike = AUTH_REJECTED_SPIKE,
        cms_errors: Spike = CMS_ERRORS_SPIKE,
        auth_stopped: Spike = AUTH_STOPPED_SPIKE,
        send_throttled: Spike = SEND_THROTTLED_SPIKE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cooldown = cooldown_seconds
        self._spikes = {
            AUTH_REJECTED_RULE: auth_rejected,
            CMS_ERRORS_RULE: cms_errors,
            AUTH_STOPPED_RULE: auth_stopped,
            SEND_THROTTLED_RULE: send_throttled,
        }
        self._clock = clock
        self._state = threading.Lock()
        self._last_alert: dict[tuple[str, str], float] = {}
        self._matches: dict[tuple[str, str], int] = {}
        self._windows: dict[str, deque[float]] = {
            rule: deque() for rule in self._spikes
        }

    def observe(self, record: logging.LogRecord) -> None:
        """Count `record` and log an `alert` if a rule fires. Never raises."""
        if record.name == logger.name:
            return
        try:
            alert = self._check(record)
        except Exception:  # noqa: BLE001 - alerting must never stop logging
            return
        if alert is not None:
            # Outside `_state`: this alert comes back through `observe`.
            logger.critical(ALERT_EVENT, extra=alert)

    def _check(self, record: logging.LogRecord) -> dict[str, Any] | None:
        event = record.msg if isinstance(record.msg, str) else None
        if event is None:
            return None
        fields = _IMMEDIATE.get(event)
        if fields is not None:
            values = {name: getattr(record, name, None) for name in fields}
            key_field = _KEY_FIELDS.get(event)
            key = "" if key_field is None else str(values[key_field])
            with self._state:
                return self._fire(event, key, values, None)
        rule = _spike_rule(event, record)
        if rule is None:
            return None
        spike = self._spikes[rule]
        now = self._clock()
        with self._state:
            window = self._windows[rule]
            window.append(now)
            while window and window[0] <= now - spike.window_seconds:
                window.popleft()
            if len(window) < spike.threshold:
                return None
            values = {
                "threshold": spike.threshold,
                "window_seconds": spike.window_seconds,
            }
            return self._fire(rule, "", values, len(window))

    def _fire(
        self, rule: str, key: str, values: dict[str, Any], count: int | None
    ) -> dict[str, Any] | None:
        now = self._clock()
        slot = (rule, key)
        self._matches[slot] = self._matches.get(slot, 0) + 1
        last = self._last_alert.get(slot)
        if last is not None and now - last < self._cooldown:
            return None
        self._last_alert[slot] = now
        matches = self._matches.pop(slot)
        return {"rule": rule, "count": matches if count is None else count} | values


_SPIKE_EVENTS: dict[str, str] = {
    "cms_auth_rejected": AUTH_REJECTED_RULE,
    "cms_request_failed": CMS_ERRORS_RULE,
    "notify_auth_stopped": AUTH_STOPPED_RULE,
    "notify_send_throttled": SEND_THROTTLED_RULE,
}


def _spike_rule(event: str, record: logging.LogRecord) -> str | None:
    rule = _SPIKE_EVENTS.get(event)
    if rule is not None:
        return rule
    if event == "cms_request":
        status = getattr(record, "status", None)
        if isinstance(status, int) and status >= 500:
            return CMS_ERRORS_RULE
    return None
