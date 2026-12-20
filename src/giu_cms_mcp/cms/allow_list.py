"""Deny-by-default allow-list for every outgoing request to the CMS.

The authoritative list is D08 (docs/tdr/D08-read-only-request-allow-list.md).
Every request the CMS client sends must pass `check_request` first. Anything that
is not explicitly allowed raises `BlockedRequestError`; a blocked request is
always a bug.

Changing `ALLOWED` changes what the server may send as the student: it needs a
TDR, the docs in cms-reference and security, and tests.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, unquote_plus, urlsplit

CMS_HOST = "cms.giu-uni.de"

_CHAT_PAGE = "/apps/student/Chat/StnGroupChat.aspx"

# Names of CMS PageMethods that change state. Blocked wherever they appear in the
# path or query, before any allow rule is looked at (D08: "tested to be blocked,
# even if a future pattern would match them").
_BLOCKED_NAMES = ("goajax2", "senddata1", "deleteapost")

# Any path segment with this name is the SignalR hub (live chat, can post).
_SIGNALR_SEGMENT = "signalr"

# ASP.NET WebForms treats a request carrying any of these fields as a postback
# (form submit, event or callback). In a query string, every `__` key is blocked,
# which also covers `__VIEWSTATEFIELDCOUNT` and valueless `__VIEWSTATE...` keys.
_POSTBACK_FIELDS = (
    "__viewstate",
    "__eventtarget",
    "__eventargument",
    "__eventvalidation",
    "__callbackid",
    "__callbackparam",
)

_METHOD_OVERRIDE_HEADERS = (
    "x-http-method-override",
    "x-http-method",
    "x-method-override",
)

_MAX_PATH_IN_ERROR = 200


class BlockedRequestError(Exception):
    """A request that is not on the CMS allow-list.

    The message names only the method and the URL path: never the host's user
    info, the query string or the body, which can carry IDs or secrets.
    """

    def __init__(self, method: str, path: str) -> None:
        self.method = method
        self.path = path
        super().__init__(f"Blocked CMS request: {method} {path}")


@dataclass(frozen=True)
class AllowRule:
    """One allowed request: an HTTP method and a full-match path pattern."""

    method: str
    path: re.Pattern[str]
    query_allowed: bool


ALLOWED: tuple[AllowRule, ...] = (
    # Login check: GET / redirects to /apps/student/HomePageStn.aspx, covered below.
    AllowRule("GET", re.compile(r"/"), query_allowed=False),
    # Student pages. `*` is one path segment: subfolders such as Chat/ are not
    # covered and need their own exact entry.
    AllowRule(
        "GET",
        re.compile(r"/apps/student/[a-z0-9_]+\.aspx", re.IGNORECASE),
        query_allowed=True,
    ),
    # File downloads.
    AllowRule(
        "GET", re.compile(r"/uploads(?:/[^/]+)+", re.IGNORECASE), query_allowed=False
    ),
    # Group chat (T025): the page and its two read-only PageMethods, exact paths.
    # These are the only POSTs allowed.
    AllowRule(
        "GET",
        re.compile(re.escape(_CHAT_PAGE), re.IGNORECASE),
        query_allowed=True,
    ),
    AllowRule(
        "POST",
        re.compile(re.escape(f"{_CHAT_PAGE}/GetallPosts"), re.IGNORECASE),
        query_allowed=False,
    ),
    AllowRule(
        "POST",
        re.compile(re.escape(f"{_CHAT_PAGE}/getolderposts"), re.IGNORECASE),
        query_allowed=False,
    ),
)


def check_request(
    method: str,
    url: str,
    *,
    body: object = None,
    headers: Mapping[str, str | bytes] | None = None,
) -> None:
    """Raise `BlockedRequestError` unless the request is on the allow-list.

    `body` and `headers` are what the HTTP client will send (for `requests`, the
    prepared request's `body` and `headers`). A body that is not `str` or `bytes`
    (a stream, a generator) is blocked because it can't be inspected.
    """
    normalized_method = method.upper()
    safe_method = (
        normalized_method if re.fullmatch(r"[A-Z]{1,16}", normalized_method) else "?"
    )

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise BlockedRequestError(safe_method, "?") from None

    path = parts.path or "/"
    blocked = BlockedRequestError(safe_method, _safe_for_message(path))

    if safe_method == "?":
        raise blocked
    if parts.scheme.lower() != "https" or parts.hostname != CMS_HOST:
        raise blocked
    if (
        parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise blocked

    if body is None or isinstance(body, str | bytes):
        inspected_body = body
    else:
        raise blocked
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    if _is_explicitly_blocked(
        path, parts.query, query_pairs, inspected_body, headers or {}
    ):
        raise blocked
    if not _is_clean_path(path):
        raise blocked
    if normalized_method == "GET" and body:
        raise blocked

    for rule in ALLOWED:
        if (
            rule.method == normalized_method
            and rule.path.fullmatch(path)
            and (rule.query_allowed or not parts.query)
        ):
            return
    raise blocked


def _is_explicitly_blocked(
    path: str,
    query: str,
    query_pairs: list[tuple[str, str]],
    body: bytes | str | None,
    headers: Mapping[str, str | bytes],
) -> bool:
    target = (unquote(path) + "?" + unquote_plus(query)).lower()
    if any(name in target for name in _BLOCKED_NAMES):
        return True
    if any(unquote(s).lower() == _SIGNALR_SEGMENT for s in path.split("/")):
        return True

    if any(key.startswith("__") for key, _ in query_pairs):
        return True

    if body:
        text = body.decode("latin-1") if isinstance(body, bytes) else body
        decoded = unquote_plus(text).lower()
        if any(field in decoded for field in _POSTBACK_FIELDS):
            return True

    for name, value in headers.items():
        lowered = _text(name).lower()
        if lowered == "upgrade" or lowered in _METHOD_OVERRIDE_HEADERS:
            return True
        if lowered == "connection" and "upgrade" in _text(value).lower():
            return True
    return False


def _text(value: object) -> str:
    return value.decode("latin-1") if isinstance(value, bytes) else str(value)


def _is_clean_path(path: str) -> bool:
    """Reject paths that could reach another resource once the server decodes them."""
    if not path.startswith("/") or "\\" in path:
        return False
    if path == "/":
        return True
    for segment in path[1:].split("/"):
        decoded = unquote(segment)
        if decoded in ("", ".", "..") or "/" in decoded or "\\" in decoded:
            return False
        if any(ord(char) < 32 or ord(char) == 127 for char in decoded):
            return False
    return True


def _safe_for_message(path: str) -> str:
    cleaned = "".join(char if 32 <= ord(char) < 127 else "?" for char in path)
    if len(cleaned) > _MAX_PATH_IN_ERROR:
        return cleaned[:_MAX_PATH_IN_ERROR] + "..."
    return cleaned
