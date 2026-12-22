"""The notifier's own allow-list and transport (T117, D18 decision 3.3)."""

import logging

import pytest
import requests
from fake_cms import FakeCms

from giu_cms_mcp.cms.allow_list import CMS_HOST, BlockedRequestError
from giu_cms_mcp.cms.rate_budget import (
    BACKGROUND_TIMEOUT_SECONDS,
    Priority,
    RateBudgetBusy,
)
from giu_cms_mcp.notify.allow_list import (
    NOTIFIER_ALLOWED,
    NotifierBlockedRequestError,
    NotifierTransport,
    check_notifier_request,
)
from giu_cms_mcp.portal.allow_list import PORTAL_HOST

CMS = f"https://{CMS_HOST}"
PORTAL = f"https://{PORTAL_HOST}"


class Budget:
    def __init__(self, busy: bool = False) -> None:
        self.calls: list[tuple[Priority, float]] = []
        self.busy = busy

    def acquire(self, *, priority: Priority, timeout: float) -> None:
        self.calls.append((priority, timeout))
        if self.busy:
            raise RateBudgetBusy("busy")


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", f"{CMS}/"),
        ("GET", f"{CMS}/apps/student/AllNotification.aspx"),
        ("GET", f"{CMS}/apps/student/CourseViewStn.aspx?id=1&sid=2"),
        ("GET", f"{PORTAL}/GIUb/EXTStudent/ViewExamSeat_m.aspx"),
        ("POST", f"{PORTAL}/GIUb/EXTStudent/Transcript_m.aspx"),
        ("GET", f"{CMS}:443/apps/student/homepagestn.aspx"),
    ],
)
def test_the_pages_the_checks_read_pass(method: str, url: str) -> None:
    check_notifier_request(method, url)


@pytest.mark.parametrize(
    ("method", "url"),
    [
        # File and download paths, on any host (AC: refuses a file URL).
        ("GET", f"{CMS}/Uploads/course/slides.pdf"),
        ("GET", f"{CMS}/apps/student/download/123"),
        ("GET", f"{CMS}/files/syllabus.docx"),
        ("GET", f"{PORTAL}/GIUb/EXTStudent/Transcript_m.pdf"),
        # Pages web may read but the notifier doesn't.
        ("GET", f"{CMS}/apps/student/CourseFiles.aspx"),
        ("GET", f"{PORTAL}/GIUb/EXTStudent/Schedule_m.aspx"),
        ("POST", f"{CMS}/apps/student/AllNotification.aspx"),
        ("POST", f"{PORTAL}/GIUb/EXTStudent/ViewExamSeat_m.aspx"),
        # Not https, another port, user info, another host.
        ("GET", f"http://{CMS_HOST}/"),
        ("GET", f"{CMS}:8443/"),
        ("GET", f"https://user@{CMS_HOST}/"),
        ("GET", "https://example.com/"),
    ],
)
def test_everything_else_is_refused(method: str, url: str) -> None:
    with pytest.raises(NotifierBlockedRequestError) as raised:
        check_notifier_request(method, url)
    assert isinstance(raised.value, BlockedRequestError)


def test_no_rule_names_a_file() -> None:
    for rule in NOTIFIER_ALLOWED:
        check_notifier_request(min(rule.methods), f"https://{rule.host}{rule.path}")


def test_the_transport_takes_a_background_slot_then_sends(fake_cms: FakeCms) -> None:
    budget = Budget()
    session = requests.Session()
    session.mount("https://", NotifierTransport({CMS_HOST: budget}, inner=fake_cms))
    response = session.get(f"{CMS}/apps/student/HomePageStn.aspx")
    assert response.status_code == 401  # The fake's NTLM challenge: it was sent.
    assert budget.calls == [(Priority.BACKGROUND, BACKGROUND_TIMEOUT_SECONDS)]
    assert len(fake_cms.requests) == 1


def test_a_blocked_request_is_logged_and_never_sent(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    budget = Budget()
    transport = NotifierTransport({CMS_HOST: budget}, inner=fake_cms)
    session = requests.Session()
    session.mount("https://", transport)
    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(NotifierBlockedRequestError),
    ):
        session.get(f"{CMS}/Uploads/notes.pdf?secret=1")
    assert fake_cms.requests == [] and budget.calls == []
    [record] = [r for r in caplog.records if r.getMessage() == "notify_request_blocked"]
    assert record.__dict__["path"] == "/Uploads/notes.pdf"


def test_a_host_without_a_budget_and_a_busy_budget_send_nothing(
    fake_cms: FakeCms,
) -> None:
    session = requests.Session()
    session.mount("https://", NotifierTransport({}, inner=fake_cms))
    with pytest.raises(NotifierBlockedRequestError):
        session.get(f"{CMS}/")
    session.mount(
        "https://", NotifierTransport({CMS_HOST: Budget(True)}, inner=fake_cms)
    )
    with pytest.raises(RateBudgetBusy):
        session.get(f"{CMS}/")
    assert fake_cms.requests == []
