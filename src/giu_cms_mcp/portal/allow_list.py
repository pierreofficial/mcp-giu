"""Deny-by-default allow-list for every outgoing request to the student portal.

The rules are D16 decisions 4 and 5 (docs/tdr/D16-portal-access.md) and T089.
Every request the portal client sends must pass `check_request` first. The deny
list is checked before any allow rule and wins over it; anything not explicitly
allowed is blocked too. A blocked request raises `BlockedPortalRequestError`, is
counted, logged as `portal_request_blocked` (method and path only) and alerts
(`alerts.py`). A blocked request is always a bug.

The only POSTs are the read-only dropdown postbacks of D16 option C (T096): an
exact `(page, __EVENTTARGET)` pair from `ALLOWED_POSTBACKS`, with exactly the
page's state fields and the one dropdown field, checked against a
`PostbackGrant` that the portal client built from the page it just read.

Changing `ALLOWED`, `ALLOWED_POSTBACKS` or the deny list changes what the server
may send as the student: it needs D16, the docs in cms-reference and security,
and tests.
"""

import logging
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, unquote, unquote_plus, urlsplit

from giu_cms_mcp.cms.allow_list import BlockedRequestError

logger = logging.getLogger(__name__)

PORTAL_HOST = "portal.giu-uni.de"

_STUDENT = "/GIUb/EXTStudent/"

# Pages the server must never open, matched anywhere in the decoded, lowercased
# path or query. The reservation pages change state on open; AccountAccess shows
# another system's credentials in plain text; AdmissionApplication and
# AssessmentIntegration lead to other systems (D16 decision 5).
_DENIED_NAMES = (
    "busreservation",
    "germanplacementreservation",
    "accountaccess",
    "admissionapplication",
    "assessmentintegration",
)

# Query or body fields (names or values) that name a button or a submit. Matched
# after decoding, lowercased and without spaces, so `Pay Now` is `paynow`. Not
# matched in the path: allowed service pages are named `...Registration_m.aspx`.
_BUTTON_TOKENS = (
    "btnsubmit",
    "buttonremove",
    "btnupload",
    "commit",
    "register",
    "paynow",
    "print",
    "submit",
    "button",
    "btn",
)

# ASP.NET WebForms postback fields, as on the CMS (D08). Only an allowed
# postback (`ALLOWED_POSTBACKS`) may carry them, and only in its body.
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
_MAX_DECODE_ROUNDS = 4


class BlockedPortalRequestError(BlockedRequestError):
    """A request that is not on the portal allow-list.

    The message names only the method and the URL path: never the query string
    or the body, which can carry IDs or secrets.
    """

    def __init__(self, method: str, path: str) -> None:  # noqa: PLW0231 - own message
        self.method = method
        self.path = path
        Exception.__init__(self, f"Blocked portal request: {method} {path}")


@dataclass(frozen=True)
class AllowRule:
    """One allowed request: a method and a full-match pattern on the normalised path."""

    method: str
    path: re.Pattern[str]
    query_allowed: bool


def _exact(path: str, *, query_allowed: bool) -> AllowRule:
    return AllowRule(
        "GET", re.compile(re.escape(path), re.IGNORECASE), query_allowed=query_allowed
    )


def _page(name: str) -> AllowRule:
    return _exact(_STUDENT + name, query_allowed=True)


ALLOWED: tuple[AllowRule, ...] = (
    # Session bootstrap: a new ASP.NET session redirects to Default.aspx, then Home.
    _exact("/", query_allowed=False),
    _exact("/GIUb/Default.aspx", query_allowed=False),
    _exact(_STUDENT + "Home.aspx", query_allowed=False),
    # Pages the M11 tools read (T090-T094).
    _page("GroupSchedule_m.aspx"),
    _page("ClassAttendance_ViewStudentAttendance_b.aspx"),
    _page("CheckGrade_m.aspx"),
    _page("ViewExamSeat_m.aspx"),
    _page("EvaluateStaff_m.aspx"),
    _page("EvaluateCourse_m.aspx"),
    # Service pages, read for their open or closed status only (T095).
    _page("ChangeGroupRequest_m.aspx"),
    _page("SummerLanguageCoursesRegistration_m.aspx"),
    _page("Electives/StudentElevtivesSelection.aspx"),
    _page("MajorDeclarationV2.aspx"),
    _page("UploadThesisTopicFile_m.aspx"),
    _page("Summer/Registration_m.aspx"),
    _page("ExamExcuseFinal.aspx"),
    _page("ExamExcuse_m.aspx"),
    _page("StudentRemarkingRequest.aspx"),
    # Detail pages read before a dropdown postback (T096).
    _page("Transcript_m.aspx"),
    _page("CheckGradePreviousSemester_m.aspx"),
)

# The page state a postback sends back unchanged, from the page just read.
STATE_FIELDS = ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION")
_EVENT_FIELDS = ("__EVENTTARGET", "__EVENTARGUMENT")


@dataclass(frozen=True)
class PostbackRule:
    """One allowed dropdown postback (D16 option C, T096).

    `page` is the full path and `target` the dropdown's `name`, sent as
    `__EVENTTARGET`. `after` is the target of the postback that must have
    produced the page being posted back (a chained dropdown); None means the
    page must come from a GET.
    """

    page: str
    target: str
    after: str | None = None


_PREVIOUS_SEMESTER = _STUDENT + "CheckGradePreviousSemester_m.aspx"
_SEASON = "ctl00$ContentPlaceHolder1$ddl_season"

ALLOWED_POSTBACKS: tuple[PostbackRule, ...] = (
    PostbackRule(_STUDENT + "CheckGrade_m.aspx", "ctl00$ContentPlaceHolder1$smCrsLst"),
    PostbackRule(
        _STUDENT + "ClassAttendance_ViewStudentAttendance_b.aspx", "DDL_Courses"
    ),
    PostbackRule(_STUDENT + "Transcript_m.aspx", "ctl00$ContentPlaceHolder1$stdYrLst"),
    PostbackRule(_PREVIOUS_SEMESTER, _SEASON),
    PostbackRule(
        _PREVIOUS_SEMESTER, "ctl00$ContentPlaceHolder1$smCrsLst", after=_SEASON
    ),
)


@dataclass(frozen=True)
class PostbackGrant:
    """What the page the client just read allows it to post back.

    Built by the portal client from that page (`portal.forms.read_postback_form`)
    and handed to `check_request` for the POST and its NTLM legs. `page` is the
    normalised path of the page read; `after` the target of the postback that
    produced it (None for a GET); `state` its `STATE_FIELDS` values; `options`
    the option values of each enabled dropdown that has an allowed postback on
    this page. A disabled dropdown has no entry, so nothing can be posted for it.
    """

    page: str
    after: str | None
    state: Mapping[str, str]
    options: Mapping[str, frozenset[str]] = field(default_factory=dict)


def postback_rule(path: str, target: str) -> PostbackRule | None:
    """The allowed postback for `target` on the page at `path`, or None."""
    normalized = normalize_path(path)
    for rule in ALLOWED_POSTBACKS:
        if rule.page.lower() == normalized and rule.target == target:
            return rule
    return None


def postback_targets(path: str) -> frozenset[str]:
    """The dropdown names with an allowed postback on the page at `path`."""
    normalized = normalize_path(path)
    return frozenset(
        rule.target for rule in ALLOWED_POSTBACKS if rule.page.lower() == normalized
    )


_blocked_lock = threading.Lock()
_blocked_count = 0


def blocked_request_count() -> int:
    """How many portal requests were blocked in this process (T062 alerts on it)."""
    with _blocked_lock:
        return _blocked_count


def check_request(
    method: str,
    url: str,
    *,
    body: object = None,
    headers: Mapping[str, str | bytes] | None = None,
    postback: PostbackGrant | None = None,
) -> None:
    """Raise `BlockedPortalRequestError` unless the request is on the allow-list.

    `body` and `headers` are what the HTTP client will send (for `requests`, the
    prepared request's `body` and `headers`). A body that is not `str` or `bytes`
    (a stream, a generator) is blocked because it can't be inspected. A blocked
    request is counted and logged here, so callers must not record it again.

    `postback` is the grant for a dropdown postback, built from the page the
    client just read. With it, only that postback passes: a POST of an allowed
    pair whose body has exactly the state fields, the event fields and the
    dropdown field, with the page's own state and one of its option values.
    """
    try:
        _check(method, url, body, headers or {}, postback)
    except BlockedPortalRequestError as error:
        _record_blocked(error)
        raise


def refuse(method: str, path: str) -> BlockedPortalRequestError:
    """Count, log and return a block the client decided before building the request.

    For a postback the client can't even build (an unknown pair, a chained
    step without the step before it). Like any block, it is a bug.
    """
    error = BlockedPortalRequestError(method, _safe_for_message(urlsplit(path).path))
    _record_blocked(error)
    return error


def normalize_path(path: str) -> str | None:
    """The path as matched against the rules, or None if it must be rejected.

    Percent-decodes once, lowercases (IIS ignores case) and drops one trailing `/`.
    Rejects `..`, `;` path parameters, backslashes, control characters, empty or
    `.` segments, and a `%` left after decoding (a double-encoded character).
    """
    if not path.startswith("/"):
        return None
    decoded = unquote(path)
    if "%" in decoded or "\\" in decoded or ";" in decoded or ".." in decoded:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in decoded):
        return None
    if decoded == "/":
        return "/"
    decoded = decoded.removesuffix("/")
    if any(segment in ("", ".") for segment in decoded[1:].split("/")):
        return None
    return decoded.lower()


def _check(
    method: str,
    url: str,
    body: object,
    headers: Mapping[str, str | bytes],
    postback: PostbackGrant | None,
) -> None:
    normalized_method = method.upper()
    safe_method = (
        normalized_method if re.fullmatch(r"[A-Z]{1,16}", normalized_method) else "?"
    )

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise BlockedPortalRequestError(safe_method, "?") from None

    path = parts.path or "/"
    blocked = BlockedPortalRequestError(safe_method, _safe_for_message(path))

    if safe_method == "?":
        raise blocked
    if parts.scheme.lower() != "https" or parts.hostname != PORTAL_HOST:
        raise blocked
    if (
        parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise blocked
    if body is not None and not isinstance(body, str | bytes):
        raise blocked
    body_text = body.decode("latin-1") if isinstance(body, bytes) else body

    if _is_denied(path, parts.query, body_text, headers, postback=postback is not None):
        raise blocked

    normalized_path = normalize_path(path)
    if normalized_path is None:
        raise blocked
    if normalized_method == "GET" and body_text:
        raise blocked

    if postback is not None:
        # A grant is only ever handed over for the postback itself.
        if normalized_method == "POST" and _is_allowed_postback(
            normalized_path, parts.query, body_text, headers, postback
        ):
            return
        raise blocked

    for rule in ALLOWED:
        if (
            rule.method == normalized_method
            and rule.path.fullmatch(normalized_path)
            and (rule.query_allowed or not parts.query)
        ):
            return
    raise blocked


def _is_allowed_postback(
    normalized_path: str,
    query: str,
    body: str | None,
    headers: Mapping[str, str | bytes],
    grant: PostbackGrant,
) -> bool:
    """An allowed pair, with exactly its fields, from the page in `grant`."""
    if query or not body:
        return False
    content_types = [
        _text(value).split(";", 1)[0].strip().lower()
        for name, value in headers.items()
        if _text(name).lower() == "content-type"
    ]
    if content_types != ["application/x-www-form-urlencoded"]:
        return False
    try:
        fields = parse_qsl(body, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return False
    values = dict(fields)
    if len(values) != len(fields):
        return False
    target = values.get("__EVENTTARGET", "")
    rule = next(
        (
            rule
            for rule in ALLOWED_POSTBACKS
            if rule.page.lower() == normalized_path and rule.target == target
        ),
        None,
    )
    if rule is None:
        return False
    if set(values) != {*STATE_FIELDS, *_EVENT_FIELDS, target}:
        return False
    if values["__EVENTARGUMENT"] != "":
        return False
    if grant.page != normalized_path or grant.after != rule.after:
        return False
    if any(values[name] != grant.state.get(name) for name in STATE_FIELDS):
        return False
    return values[target] in grant.options.get(target, frozenset())


def _is_denied(
    path: str,
    query: str,
    body: str | None,
    headers: Mapping[str, str | bytes],
    *,
    postback: bool = False,
) -> bool:
    """The deny list: checked before, and winning over, every allow rule.

    With `postback` (the request carries a grant), the body may hold postback
    fields, and the opaque state values are not searched for button names (their
    random base64 often contains `btn`); `_is_allowed_postback` then checks the
    exact field set. A query never carries postback fields.
    """
    target = _fully_decoded(path + "?" + query).lower()
    if any(name in target for name in _DENIED_NAMES):
        return True

    for key, value in parse_qsl(query, keep_blank_values=True):
        if key.startswith("__") or "$" in key:
            return True
        if _names_a_button(key) or _names_a_button(value):
            return True
    if body:
        lowered_body = _fully_decoded(body).lower()
        if "content-disposition" in lowered_body:
            return True
        if not postback and any(field in lowered_body for field in _POSTBACK_FIELDS):
            return True
        if any(name in lowered_body for name in _DENIED_NAMES):
            return True
        for key, value in parse_qsl(body, keep_blank_values=True):
            if not postback and (key.startswith("__") or "$" in key):
                return True
            if _names_a_button(key):
                return True
            if not (postback and key in STATE_FIELDS) and _names_a_button(value):
                return True

    for name, header_value in headers.items():
        lowered = _text(name).lower()
        lowered_value = _text(header_value).lower()
        if lowered == "upgrade" or lowered in _METHOD_OVERRIDE_HEADERS:
            return True
        if lowered == "connection" and "upgrade" in lowered_value:
            return True
        if lowered == "content-type" and "multipart" in lowered_value:
            return True
    return False


def _names_a_button(text: str) -> bool:
    squashed = re.sub(r"\s+", "", _fully_decoded(text)).lower()
    return any(token in squashed for token in _BUTTON_TOKENS)


def _fully_decoded(text: str) -> str:
    """Decode until stable, so a deny-list name can't hide behind double encoding."""
    for _ in range(_MAX_DECODE_ROUNDS):
        decoded = unquote_plus(text)
        if decoded == text:
            break
        text = decoded
    return text


def _record_blocked(error: BlockedRequestError) -> None:
    global _blocked_count
    with _blocked_lock:
        _blocked_count += 1
        total = _blocked_count
    # Method and path only: the error never holds the query string or the body.
    logger.error(
        "portal_request_blocked",
        extra={"method": error.method, "path": error.path, "blocked_total": total},
    )


def _text(value: object) -> str:
    return value.decode("latin-1") if isinstance(value, bytes) else str(value)


def _safe_for_message(path: str) -> str:
    cleaned = "".join(char if 32 <= ord(char) < 127 else "?" for char in path)
    if len(cleaned) > _MAX_PATH_IN_ERROR:
        return cleaned[:_MAX_PATH_IN_ERROR] + "..."
    return cleaned
