"""The notifier's own, narrower allow-list, and its transport (T117, D18 decision 3.3).

The notifier uses the same `cms/` and `portal/` clients as `web`, with their
allow-lists, kill switches and no-retry-on-401 rules. Its transport sits under
them and checks a second, narrower list first: only the pages the notification
checks read (D18 decision 3.3, T111 F1), and never a file or download path. A
request the notifier list doesn't name raises `NotifierBlockedRequestError`, a
`BlockedRequestError`, before anything is sent.

Then every request, NTLM legs included, takes a background slot of the shared
rate budget (T116), so the notifier only ever uses what `web` leaves free.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

import requests
from requests.adapters import BaseAdapter, HTTPAdapter

from giu_cms_mcp.cms.allow_list import CMS_HOST, BlockedRequestError
from giu_cms_mcp.cms.rate_budget import BACKGROUND_TIMEOUT_SECONDS, Priority
from giu_cms_mcp.portal.allow_list import PORTAL_HOST

logger = logging.getLogger(__name__)

_EXT = "/GIUb/EXTStudent/"


@dataclass(frozen=True)
class NotifierRule:
    """One page the notifier may request: a host, its methods and an exact path."""

    host: str
    methods: frozenset[str]
    path: str


def _rules(host: str, methods: str, *paths: str) -> tuple[NotifierRule, ...]:
    allowed = frozenset(methods.split())
    return tuple(NotifierRule(host, allowed, path) for path in paths)


NOTIFIER_ALLOWED: tuple[NotifierRule, ...] = (
    # CMS: the login check and home page, the notification feed, a course page.
    *_rules(
        CMS_HOST,
        "GET",
        "/",
        "/apps/student/HomePageStn.aspx",
        "/apps/student/AllNotification.aspx",
        "/apps/student/CourseViewStn.aspx",
    ),
    # Portal: the bootstrap, the home page and the "service closed" page.
    *_rules(
        PORTAL_HOST,
        "GET",
        "/",
        "/GIUb/Default.aspx",
        _EXT + "Home.aspx",
        "/WWW/SystemMessage.aspx",
    ),
    # Portal pages with a postback the checks need (T096 selections).
    *_rules(
        PORTAL_HOST,
        "GET POST",
        _EXT + "ClassAttendance_ViewStudentAttendance_b.aspx",
        _EXT + "CheckGrade_m.aspx",
        _EXT + "Transcript_m.aspx",
    ),
    # Exam seats, and the service pages whose open or closed state is a check.
    *_rules(
        PORTAL_HOST,
        "GET",
        _EXT + "ViewExamSeat_m.aspx",
        _EXT + "ChangeGroupRequest_m.aspx",
        _EXT + "SummerLanguageCoursesRegistration_m.aspx",
        _EXT + "Electives/StudentElevtivesSelection.aspx",
        _EXT + "MajorDeclarationV2.aspx",
        _EXT + "UploadThesisTopicFile_m.aspx",
        _EXT + "Summer/Registration_m.aspx",
        _EXT + "ExamExcuseFinal.aspx",
        _EXT + "ExamExcuse_m.aspx",
        _EXT + "StudentRemarkingRequest.aspx",
    ),
)
"""Every request the notifier may send. Adding one needs the D18 list changed first."""

_ALLOWED = {
    (rule.host, method, rule.path.lower())
    for rule in NOTIFIER_ALLOWED
    for method in rule.methods
}

# Defence in depth: these never pass, even if a rule above is widened by mistake.
_FILE_PATH = re.compile(
    r"(?i)(/uploads?/|/download|/files?/|\.(pdf|docx?|pptx?|xlsx?|zip|rar|png|jpe?g)$)"
)


class NotifierBlockedRequestError(BlockedRequestError):
    """A request the notifier's own list doesn't name; nothing was sent."""

    def __init__(self, method: str, path: str) -> None:
        super().__init__(method, path)
        self.args = (f"Blocked notifier request: {method} {path}",)


def check_notifier_request(method: str, url: str) -> None:
    """Raise `NotifierBlockedRequestError` unless the notifier may send this request.

    Only the method, host and path count; the clients' own allow-lists check the
    query string, body and headers after this.
    """
    parts = urlsplit(url)
    path = parts.path or "/"
    method = method.upper()
    host = (parts.hostname or "").lower()
    if (
        parts.scheme.lower() != "https"
        or parts.port not in (None, 443)
        or parts.username is not None
        or _FILE_PATH.search(path)
        or (host, method, path.lower()) not in _ALLOWED
    ):
        raise NotifierBlockedRequestError(method, path[:200])


class Budget(Protocol):
    """`SharedRateBudget`, as the transport uses it."""

    def acquire(self, *, priority: Priority, timeout: float) -> None: ...


class NotifierTransport(BaseAdapter):
    """The notifier's transport: its allow-list, then a background budget slot.

    Pass it as `transport=` to `CmsClient` and `PortalClient`; their own adapters
    run first. `budgets` maps a host to its upstream's budget; a host without one
    is refused. `RateBudgetBusy` and `RateBudgetUnavailable` pass through: the
    request was not sent.
    """

    def __init__(
        self,
        budgets: Mapping[str, Budget],
        *,
        inner: BaseAdapter | None = None,
        timeout: float = BACKGROUND_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__()
        self._budgets = dict(budgets)
        self._inner = inner or HTTPAdapter()
        self._timeout = timeout

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: None | float | tuple[float, float] | tuple[float, None] = None,
        verify: bool | str = True,
        cert: None | bytes | str | tuple[bytes | str, bytes | str] = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        method = request.method or ""
        url = request.url or ""
        try:
            check_notifier_request(method, url)
        except NotifierBlockedRequestError as error:
            logger.error(
                "notify_request_blocked",
                extra={"method": error.method, "path": error.path},
            )
            raise
        host = (urlsplit(url).hostname or "").lower()
        budget = self._budgets.get(host)
        if budget is None:
            raise NotifierBlockedRequestError(method, urlsplit(url).path[:200])
        budget.acquire(priority=Priority.BACKGROUND, timeout=self._timeout)
        return self._inner.send(
            request,
            stream=stream,
            timeout=timeout,
            verify=verify,
            cert=cert,
            proxies=proxies,
        )

    def close(self) -> None:
        self._inner.close()
