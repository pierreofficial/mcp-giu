"""Structured logs (one JSON object per line) that never contain secrets.

The rules are in docs/engineering/security.md#logging-rules. Every process calls
`configure_logging` once at start-up. Code logs with the
standard library: the message is a fixed event name and the data goes in `extra`:

    logger.error("cms_request_blocked", extra={"method": "GET", "path": "/x"})

which is written as

    {"ts": "...", "level": "error", "process": "web", "logger": "giu_cms_mcp.cms.client",
     "event": "cms_request_blocked", "method": "GET", "path": "/x"}

Never put a password, NT hash, key, token, cookie, username or CMS content (page HTML,
announcement, message or file text) in the event or a field; log counts and sizes instead.
As a safety net the formatter also:

- writes a `Secret` as `***` and bytes as their size only;
- writes an exception as its type and stack frames, never its message, which can quote
  a URL, a header or content;
- replaces anything shaped like an NT hash, an `Authorization` value or a CMS session
  cookie with `***`.
"""

import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime
from typing import IO, Any

from giu_cms_mcp.config import REDACTED, Secret

APP_LOGGER = "giu_cms_mcp"

# Attributes every `LogRecord` has; anything else on a record came from `extra`.
_RECORD_ATTRIBUTES = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__
) | {"message", "asctime"}

# Each pattern and its replacement, which keeps the scheme or cookie name so the line
# still says what was removed.
_SECRET_PATTERNS = (
    # NT hashes (and any other bare 32-hex-digit value).
    (re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{32}(?![0-9A-Fa-f])"), REDACTED),
    # Authorization header values: NTLM handshake messages, bearer tokens.
    (
        re.compile(r"(?i)\b(NTLM|Negotiate|Bearer|Basic)\s+[A-Za-z0-9+/=._~-]{8,}"),
        rf"\1 {REDACTED}",
    ),
    # CMS session and auth cookies.
    (
        re.compile(r"(?i)(ASP\.NET_SessionId|\.ASPXAUTH)=[^;,\s]+"),
        rf"\1={REDACTED}",
    ),
)


def scrub(text: str) -> str:
    """`text` with every secret-shaped part replaced by `***`."""
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _safe(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Secret):
        return REDACTED
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(value)} bytes>"
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list | tuple | set | frozenset):
        return [_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in value.items()}
    return scrub(str(value))


class JsonFormatter(logging.Formatter):
    """Formats a record as one line of JSON, following the logging rules."""

    def __init__(self, process: str) -> None:
        super().__init__()
        self._process = process

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "process": self._process,
            "logger": record.name,
            "event": _safe(_message(record)),
        }
        for key, value in record.__dict__.items():
            if key not in _RECORD_ATTRIBUTES and key not in entry:
                entry[key] = _safe(value)
        if record.exc_info and record.exc_info[1] is not None:
            error = record.exc_info[1]
            entry["error_type"] = type(error).__name__
            entry["error_frames"] = _frames(error)
        return json.dumps(entry, ensure_ascii=False)


def _message(record: logging.LogRecord) -> str:
    try:
        return record.getMessage()
    except Exception:  # noqa: BLE001
        # A bad format string must not stop logging, and its arguments may be secret.
        return str(record.msg)


def _frames(error: BaseException) -> list[str]:
    """Where `error` was raised, as `file:line in function`, without its message."""
    return [
        f"{frame.filename}:{frame.lineno} in {frame.name}"
        for frame in traceback.extract_tb(error.__traceback__)
    ]


class _AppHandler(logging.StreamHandler[IO[str]]):
    """The handler `configure_logging` installs, so a second call can replace it."""


def configure_logging(
    process: str, *, stream: IO[str] | None = None, level: int = logging.INFO
) -> logging.Handler:
    """Send all logs to `stream` (default: stderr) as JSON lines for `process`.

    The app's loggers (`giu_cms_mcp.*`) log from `level`; third-party libraries only
    from WARNING, because their debug and info lines can quote URLs, headers and
    content. Existing root handlers are removed, including the one the MCP SDK
    installs when a server is created, so call this after creating the server and
    before serving. Returns the installed handler.
    """
    handler = _AppHandler(sys.stderr if stream is None else stream)
    handler.setFormatter(JsonFormatter(process))
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger(APP_LOGGER).setLevel(level)
    logging.captureWarnings(True)
    return handler
