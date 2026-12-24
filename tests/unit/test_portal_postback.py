"""Read-only portal postbacks (T096, D16 option C): the allow-list rule and `select`."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from urllib.parse import urlencode

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, Page
from fake_cms import redirect as redirect_to
from fake_portal import (
    ATTENDANCE_DETAIL_PATH,
    ATTENDANCE_TARGET,
    COURSE_GRADES_PATH,
    COURSE_TARGET,
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    PREVIOUS_SEMESTER_PATH,
    SEASON_TARGET,
    STUDY_YEAR_TARGET,
    TRANSCRIPT_PATH,
    FakePortal,
)

from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter, RateLimiter
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal import allow_list
from giu_cms_mcp.portal.allow_list import (
    ALLOWED_POSTBACKS,
    BlockedPortalRequestError,
    PostbackGrant,
    PostbackRule,
    blocked_request_count,
    check_request,
    normalize_path,
)
from giu_cms_mcp.portal.client import (
    PortalClient,
    PortalSelectionError,
    PortalSelectionLocked,
    PortalServiceClosed,
    PortalUnavailableError,
)
from giu_cms_mcp.portal.forms import Option, read_postback_form
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.tools.output import portal_tool_error
from giu_cms_mcp.user_context import UserContext

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

PORTAL = "https://portal.giu-uni.de"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
# Real state values are random base64; this one contains "btn" on purpose.
STATE = {
    "__VIEWSTATE": "/wEPDwUKbtnSubmit0Q2Fake+State/==",
    "__VIEWSTATEGENERATOR": "FA4E0001",
    "__EVENTVALIDATION": "/wEdAAfakeValidation==",
}
VALUE = "9001"
USER = "user-a"
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]

Handler = Callable[[requests.PreparedRequest], Page]

PAIRS = [(rule.page, rule.target, rule.after) for rule in ALLOWED_POSTBACKS]


def grant(
    page: str, target: str, after: str | None = None, value: str = VALUE
) -> PostbackGrant:
    return PostbackGrant(
        page=normalize_path(page) or "",
        after=after,
        state=STATE,
        options={target: frozenset({"", value})},
    )


def body(
    target: str, value: str = VALUE, *, omit: str | None = None, **changes: str | None
) -> str:
    fields: dict[str, str | None] = {
        "__EVENTTARGET": target,
        "__EVENTARGUMENT": "",
        **STATE,
        target: value,
    }
    fields.update(changes)
    if omit is not None:
        fields[omit] = None
    return urlencode({k: v for k, v in fields.items() if v is not None})


def post(
    page: str,
    data: str,
    postback: PostbackGrant | None,
    *,
    headers: dict[str, str] | None = None,
    query: str = "",
    method: str = "POST",
) -> None:
    check_request(
        method,
        PORTAL + page + query,
        body=data,
        headers=FORM if headers is None else headers,
        postback=postback,
    )


# -- the allow-list rule ------------------------------------------------------


def test_the_allowed_pairs_are_exactly_the_four_pages() -> None:
    student = "/GIUb/EXTStudent/"
    assert set(PAIRS) == {
        (student + "CheckGrade_m.aspx", COURSE_TARGET, None),
        (student + "ClassAttendance_ViewStudentAttendance_b.aspx", "DDL_Courses", None),
        (student + "Transcript_m.aspx", STUDY_YEAR_TARGET, None),
        (student + "CheckGradePreviousSemester_m.aspx", SEASON_TARGET, None),
        (student + "CheckGradePreviousSemester_m.aspx", COURSE_TARGET, SEASON_TARGET),
    }


@pytest.mark.parametrize(("page", "target", "after"), PAIRS)
def test_each_allowed_pair_passes_with_exactly_its_fields(
    page: str, target: str, after: str | None
) -> None:
    before = blocked_request_count()
    post(page, body(target), grant(page, target, after))
    # The page path matches like any other page (case, one trailing slash).
    post(page.upper(), body(target), grant(page, target, after))
    post(
        page,
        body(target),
        grant(page, target, after),
        headers={"content-type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    assert blocked_request_count() == before


EXTRA_FIELDS = {
    "last focus": {"__LASTFOCUS": ""},
    "previous page": {"__PREVIOUSPAGE": "fake"},
    "hidden field": {"H_AlertText": ""},
    "text field": {"ctl00$ContentPlaceHolder1$txtNote": "hello"},
    "button": {"ctl00$ContentPlaceHolder1$btnSave": "Save"},
    "submit": {"submit": "Submit"},
    "image button x": {"ctl00$ContentPlaceHolder1$imgBtn.x": "4"},
    "plain field": {"a": "1"},
    "another allowed dropdown": {SEASON_TARGET: "61"},
}


@pytest.mark.parametrize("extra", EXTRA_FIELDS.values(), ids=EXTRA_FIELDS.keys())
@pytest.mark.parametrize(("page", "target", "after"), PAIRS)
def test_any_extra_field_blocks_the_postback(
    page: str, target: str, after: str | None, extra: dict[str, str]
) -> None:
    if target in extra:
        pytest.skip("the target itself")
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(target, **extra), grant(page, target, after))


MALFORMED = {
    "no event argument": lambda t: body(t, __EVENTARGUMENT=None),
    "event argument set": lambda t: body(t, __EVENTARGUMENT="Select$0"),
    "no view state": lambda t: body(t, __VIEWSTATE=None),
    "no event validation": lambda t: body(t, __EVENTVALIDATION=None),
    "no dropdown value": lambda t: body(t, omit=t),
    "changed view state": lambda t: body(t, __VIEWSTATE="/wEPotherState=="),
    "changed generator": lambda t: body(t, __VIEWSTATEGENERATOR="00000000"),
    "changed validation": lambda t: body(t, __EVENTVALIDATION="/wEdother=="),
    "value not in options": lambda t: body(t, "9999"),
    "field sent twice": lambda t: body(t) + "&" + urlencode({t: VALUE}),
    "target sent twice": lambda t: body(t) + "&" + urlencode({"__EVENTTARGET": t}),
    "empty body": lambda t: "",
    "not a form": lambda t: '{"__EVENTTARGET": "x"}',
}


@pytest.mark.parametrize("make", MALFORMED.values(), ids=MALFORMED.keys())
@pytest.mark.parametrize(("page", "target", "after"), PAIRS)
def test_a_body_that_is_not_exactly_the_postback_is_blocked(
    page: str, target: str, after: str | None, make: object
) -> None:
    assert callable(make)
    with pytest.raises(BlockedPortalRequestError):
        post(page, make(target), grant(page, target, after))


@pytest.mark.parametrize(
    "target",
    [
        "ctl00$ContentPlaceHolder1$btnShow",
        "ctl00$ContentPlaceHolder1$midDg",
        "ctl00$ContentPlaceHolder1$smCrsLst2",
        "DDL_Courses",
        "",
    ],
)
def test_an_unknown_target_or_a_button_target_is_blocked(target: str) -> None:
    page = COURSE_GRADES_PATH
    data = body(COURSE_TARGET, __EVENTTARGET=target)
    with pytest.raises(BlockedPortalRequestError):
        post(page, data, grant(page, COURSE_TARGET))
    if target:
        with pytest.raises(BlockedPortalRequestError):
            post(page, body(target), grant(page, target))


def test_an_allowed_target_on_another_page_is_blocked() -> None:
    for page in (
        COURSE_GRADES_PATH,
        TRANSCRIPT_PATH,
        "/GIUb/EXTStudent/GroupSchedule_m.aspx",
    ):
        with pytest.raises(BlockedPortalRequestError):
            post(page, body(ATTENDANCE_TARGET), grant(page, ATTENDANCE_TARGET))
    with pytest.raises(BlockedPortalRequestError):
        post(
            "/GIUb/EXTStudent/EvaluateStaff_m.aspx",
            body(COURSE_TARGET),
            grant("/GIUb/EXTStudent/EvaluateStaff_m.aspx", COURSE_TARGET),
        )


def test_a_grant_for_another_page_is_blocked() -> None:
    with pytest.raises(BlockedPortalRequestError):
        post(
            PREVIOUS_SEMESTER_PATH,
            body(COURSE_TARGET),
            grant(COURSE_GRADES_PATH, COURSE_TARGET, after=SEASON_TARGET),
        )


def test_a_post_without_a_grant_is_blocked() -> None:
    """A postback needs the page from a GET in the same session first."""
    for page, target, _ in PAIRS:
        with pytest.raises(BlockedPortalRequestError):
            post(page, body(target), None)


def test_the_chained_step_needs_the_page_from_the_first_step() -> None:
    page = PREVIOUS_SEMESTER_PATH
    # The course after a plain GET: no season was chosen.
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(COURSE_TARGET), grant(page, COURSE_TARGET, after=None))
    # Choosing the season again from a page that came from a postback.
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(SEASON_TARGET), grant(page, SEASON_TARGET, after=SEASON_TARGET))
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(COURSE_TARGET), grant(page, COURSE_TARGET, after=COURSE_TARGET))


def test_a_disabled_dropdown_has_no_options_in_the_grant() -> None:
    page = TRANSCRIPT_PATH
    locked = PostbackGrant(page=normalize_path(page) or "", after=None, state=STATE)
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(STUDY_YEAR_TARGET), locked)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Content-Type": "multipart/form-data; boundary=x"},
        {"Content-Type": "application/json"},
        {**FORM, "content-type": "application/x-www-form-urlencoded"},
        {**FORM, "X-HTTP-Method-Override": "PUT"},
    ],
)
def test_the_postback_must_be_a_plain_form_post(headers: dict[str, str]) -> None:
    page = COURSE_GRADES_PATH
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(COURSE_TARGET), grant(page, COURSE_TARGET), headers=headers)


def test_a_query_string_or_another_method_blocks_the_postback() -> None:
    page = COURSE_GRADES_PATH
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(COURSE_TARGET), grant(page, COURSE_TARGET), query="?a=1")
    for method in ("GET", "PUT", "PATCH"):
        with pytest.raises(BlockedPortalRequestError):
            post(page, body(COURSE_TARGET), grant(page, COURSE_TARGET), method=method)
    with pytest.raises(BlockedPortalRequestError):
        post(page, "", grant(page, COURSE_TARGET), method="GET")


@pytest.mark.parametrize(
    "page",
    [
        "/GIUb/EXTStudent/BusReservation.aspx",
        "/GIUb/EXTStudent/AccountAccess.aspx",
        "/WWW/AdmissionApplication/Default.aspx",
    ],
)
def test_the_deny_list_wins_over_a_postback_rule(
    page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        allow_list, "ALLOWED_POSTBACKS", (PostbackRule(page, COURSE_TARGET),)
    )
    with pytest.raises(BlockedPortalRequestError):
        post(page, body(COURSE_TARGET), grant(page, COURSE_TARGET))


def test_denied_names_in_the_body_win_over_a_grant() -> None:
    page = COURSE_GRADES_PATH
    with pytest.raises(BlockedPortalRequestError):
        post(
            page,
            body(COURSE_TARGET, "BusReservation"),
            grant(page, COURSE_TARGET, value="BusReservation"),
        )
    with pytest.raises(BlockedPortalRequestError):
        post(
            page,
            body(COURSE_TARGET, "btnSave"),
            grant(page, COURSE_TARGET, value="btnSave"),
        )


def test_a_blocked_postback_is_counted_and_logs_method_and_path_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    page = COURSE_GRADES_PATH
    before = blocked_request_count()
    with (
        caplog.at_level(logging.ERROR, logger=allow_list.logger.name),
        pytest.raises(BlockedPortalRequestError) as raised,
    ):
        post(
            page, body(COURSE_TARGET, "fake-secret-choice"), grant(page, COURSE_TARGET)
        )

    assert str(raised.value) == f"Blocked portal request: POST {page}"
    assert blocked_request_count() == before + 1
    [record] = caplog.records
    assert record.getMessage() == "portal_request_blocked"
    assert (record.method, record.path) == ("POST", page)  # type: ignore[attr-defined]
    for secret in ("fake-secret-choice", STATE["__VIEWSTATE"], "Content-Type"):
        assert secret not in caplog.text
        assert secret not in str(record.__dict__)


# -- the form reader ----------------------------------------------------------


def test_the_form_reader_takes_state_and_allowed_dropdowns_only() -> None:
    html = (
        "<form>"
        "<input type='hidden' name='__VIEWSTATE' value='vs' />"
        "<input type='hidden' name='__VIEWSTATEGENERATOR' value='gen' />"
        "<input type='hidden' name='__EVENTVALIDATION' value='ev' />"
        "<input type='hidden' name='__LASTFOCUS' value='' />"
        f"<select name='{COURSE_TARGET}'><option value=''>Choose</option>"
        "<option value='9001'> Fake  One </option><option>No value</option></select>"
        "<select name='ctl00$ContentPlaceHolder1$other'><option value='1'>x</option></select>"
        "</form>"
    )
    form = read_postback_form(COURSE_GRADES_PATH, html, after=None)

    assert form.grant.state == {
        "__VIEWSTATE": "vs",
        "__VIEWSTATEGENERATOR": "gen",
        "__EVENTVALIDATION": "ev",
    }
    assert list(form.dropdowns) == [COURSE_TARGET]
    assert [(o.value, o.text) for o in form.dropdowns[COURSE_TARGET]] == [
        ("", "Choose"),
        ("9001", "Fake One"),
        ("No value", "No value"),
    ]
    assert form.grant.options == {COURSE_TARGET: frozenset({"", "9001", "No value"})}
    assert form.locked == frozenset()


@pytest.mark.parametrize(
    "attributes",
    ["disabled='disabled'", "class='aspNetDisabled'", "class='x aspNetDisabled'"],
)
def test_a_disabled_dropdown_is_locked(attributes: str) -> None:
    html = (
        "<input name='__VIEWSTATE' value='vs' /><input name='__VIEWSTATEGENERATOR' value='g' />"
        "<input name='__EVENTVALIDATION' value='ev' />"
        f"<select name='{STUDY_YEAR_TARGET}' {attributes}><option value='11'>2024-2025</option></select>"
    )
    form = read_postback_form(TRANSCRIPT_PATH, html, after=None)
    assert form.locked == {STUDY_YEAR_TARGET}
    assert form.grant.options == {}


def test_a_page_without_its_state_fields_is_a_layout_change() -> None:
    html = f"<select name='{COURSE_TARGET}'><option value='1'>x</option></select>"
    with pytest.raises(LayoutChanged):
        read_postback_form(COURSE_GRADES_PATH, html, after=None)


# -- the client ---------------------------------------------------------------


def client(transport: FakePortal) -> PortalClient:
    return PortalClient(
        Secret(FAKE_USERNAME),
        nt_hash_from_password(Secret(FAKE_PASSWORD)),
        transport=transport,
        kill_switch=KillSwitch(),
        portal_kill_switch=PortalKillSwitch(),
    )


class Counter:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> None:
        self.count += 1


@pytest.mark.parametrize(
    ("path", "target", "value", "shown"),
    [
        (COURSE_GRADES_PATH, COURSE_TARGET, "9001", "ContentPlaceHolder1_nttTr"),
        (
            ATTENDANCE_DETAIL_PATH,
            ATTENDANCE_TARGET,
            "900001",
            "DG_StudentCourseAttendance",
        ),
    ],
)
def test_select_gets_the_page_then_posts_one_dropdown(
    fake_portal: FakePortal, path: str, target: str, value: str, shown: str
) -> None:
    fake_portal.serve_detail_pages()
    portal = client(fake_portal)
    counter = Counter()

    response = portal.select(path, target, value, on_request=counter)

    assert response.status_code == 200
    assert shown in response.text
    assert fake_portal.methods() == [
        *(("GET", p) for p in BOOTSTRAP),
        ("GET", path),
        ("POST", path),
    ]
    # A postback is one request like any other; with its GET, a selection costs two.
    assert counter.count == len(BOOTSTRAP) + 2
    assert fake_portal.rejected_postbacks == []
    [accepted] = fake_portal.accepted_postbacks
    assert (accepted.target, accepted.value) == (target, value)

    counter.count = 0
    portal.select(path, target, value, on_request=counter)
    assert counter.count == 2


def test_select_sends_only_the_state_and_the_dropdown(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages()
    # Opaque state that looks like a button name still goes through.
    fake_portal.viewstate_prefix = "/wEPbtnSubmit"

    client(fake_portal).select(COURSE_GRADES_PATH, COURSE_TARGET, "9001")

    [recorded] = [r for r in fake_portal.requests if r.method == "POST"]
    sent = recorded.body.decode() if isinstance(recorded.body, bytes) else recorded.body
    assert sent is not None
    names = [pair.split("=", 1)[0] for pair in sent.split("&")]
    assert sorted(names) == sorted(
        [
            "__EVENTTARGET",
            "__EVENTARGUMENT",
            *allow_list.STATE_FIELDS,
            "ctl00%24ContentPlaceHolder1%24smCrsLst",
        ]
    )
    assert "fakeBtn" not in sent and "__LASTFOCUS" not in sent
    assert "__PREVIOUSPAGE" not in sent


def test_select_takes_a_chooser(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages()
    seen: list[list[str]] = []

    def last(options: Sequence[Option]) -> str:
        values = [option.value for option in options]
        seen.append(values)
        return values[-1]

    client(fake_portal).select(COURSE_GRADES_PATH, COURSE_TARGET, last)

    assert seen == [["", "9001", "9002"]]
    assert fake_portal.accepted_postbacks[-1].value == "9002"


def test_a_value_not_offered_is_refused_before_any_post(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    portal = client(fake_portal)

    with pytest.raises(PortalSelectionError) as raised:
        portal.select(COURSE_GRADES_PATH, COURSE_TARGET, "1234")
    with pytest.raises(PortalSelectionError):
        portal.select(COURSE_GRADES_PATH, COURSE_TARGET, lambda options: None)

    assert [o.value for o in raised.value.options] == ["", "9001", "9002"]
    assert all(method == "GET" for method, _ in fake_portal.methods())
    tool_error = portal_tool_error(raised.value)
    assert tool_error is not None and "not_found" in str(tool_error)


def test_a_locked_transcript_raises_without_posting(fake_portal: FakePortal) -> None:
    data = fake_portal.serve_detail_pages()
    assert data.transcript_locked
    portal = client(fake_portal)

    with pytest.raises(PortalSelectionLocked) as raised:
        portal.select(TRANSCRIPT_PATH, STUDY_YEAR_TARGET, "11")

    assert "pending staff evaluations" in str(raised.value)
    assert ("POST", TRANSCRIPT_PATH) not in fake_portal.methods()
    tool_error = portal_tool_error(raised.value)
    assert tool_error is not None and "service_closed" in str(tool_error)

    data.transcript_locked = False
    response = portal.select(TRANSCRIPT_PATH, STUDY_YEAR_TARGET, "11")
    assert "ContentPlaceHolder1_transcriptGrid" in response.text


def test_chained_steps_post_the_course_from_the_season_page(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    counter = Counter()

    response = client(fake_portal).select_steps(
        PREVIOUS_SEMESTER_PATH,
        [(SEASON_TARGET, "61"), (COURSE_TARGET, "8001")],
        on_request=counter,
    )

    assert "ContentPlaceHolder1_nttTr" in response.text
    assert "Fake History" in response.text
    assert fake_portal.methods()[-3:] == [
        ("GET", PREVIOUS_SEMESTER_PATH),
        ("POST", PREVIOUS_SEMESTER_PATH),
        ("POST", PREVIOUS_SEMESTER_PATH),
    ]
    assert counter.count == len(BOOTSTRAP) + 3
    assert [(p.target, p.value) for p in fake_portal.accepted_postbacks] == [
        (SEASON_TARGET, "61"),
        (COURSE_TARGET, "8001"),
    ]


def test_the_chained_step_alone_is_blocked_before_any_request(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    portal = client(fake_portal)
    before = blocked_request_count()

    with pytest.raises(BlockedPortalRequestError):
        portal.select(PREVIOUS_SEMESTER_PATH, COURSE_TARGET, "8001")
    assert fake_portal.requests == []

    # Nor after a GET or another page's postback in between.
    portal.select(PREVIOUS_SEMESTER_PATH, SEASON_TARGET, "61")
    portal.get(PREVIOUS_SEMESTER_PATH).close()
    with pytest.raises(BlockedPortalRequestError):
        portal.select(PREVIOUS_SEMESTER_PATH, COURSE_TARGET, "8001")
    portal.select(PREVIOUS_SEMESTER_PATH, SEASON_TARGET, "61")
    portal.select(COURSE_GRADES_PATH, COURSE_TARGET, "9001")
    with pytest.raises(BlockedPortalRequestError):
        portal.select(PREVIOUS_SEMESTER_PATH, COURSE_TARGET, "8001")
    assert blocked_request_count() == before + 3
    assert fake_portal.rejected_postbacks == []


def test_select_refuses_pairs_off_the_list_without_a_request(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    portal = client(fake_portal)
    for path, target in [
        (COURSE_GRADES_PATH, ATTENDANCE_TARGET),
        ("/GIUb/EXTStudent/EvaluateStaff_m.aspx", COURSE_TARGET),
        (COURSE_GRADES_PATH, "ctl00$ContentPlaceHolder1$btnShow"),
        (COURSE_GRADES_PATH + "?a=1", COURSE_TARGET),
    ]:
        with pytest.raises(BlockedPortalRequestError):
            portal.select(path, target, "9001")
    assert fake_portal.requests == []


def redirect_after_postback(fake: FakePortal, location: str) -> Handler:
    """The detail page checks the postback as usual, then the portal redirects.

    Returns the page's own handler.
    """
    page = fake.handlers[COURSE_GRADES_PATH]

    def handle(request: requests.PreparedRequest) -> Page:
        answer = page(request)
        if request.method == "GET":
            return answer
        assert answer.status == 200
        return redirect_to(location)

    fake.handlers[COURSE_GRADES_PATH] = handle
    return page


def test_a_closed_service_after_the_postback_raises(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages()
    redirect_after_postback(
        fake_portal, "/WWW/SystemMessage.aspx?err=Grades+are+closed."
    )

    with pytest.raises(PortalServiceClosed) as raised:
        client(fake_portal).select(COURSE_GRADES_PATH, COURSE_TARGET, "9001")

    assert raised.value.reason == "Grades are closed."
    assert fake_portal.methods()[-1] == ("POST", COURSE_GRADES_PATH)


def test_a_postback_answer_other_than_200_is_unavailable(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    page = redirect_after_postback(fake_portal, PORTAL_DEFAULT_PATH)
    portal = client(fake_portal)

    with pytest.raises(PortalUnavailableError):
        portal.select(COURSE_GRADES_PATH, COURSE_TARGET, "9001")
    # The redirect is never followed; the expired session restarts next time.
    assert fake_portal.methods()[-1] == ("POST", COURSE_GRADES_PATH)
    fake_portal.handlers[COURSE_GRADES_PATH] = page
    portal.select(COURSE_GRADES_PATH, COURSE_TARGET, "9001")
    assert fake_portal.paths()[-5:-2] == BOOTSTRAP


def test_a_page_without_the_dropdown_is_a_layout_change(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    fake_portal.handlers.pop(COURSE_GRADES_PATH)
    fake_portal.pages[COURSE_GRADES_PATH] = fake_portal.pages[PORTAL_HOME_PATH]

    with pytest.raises(LayoutChanged):
        client(fake_portal).select(COURSE_GRADES_PATH, COURSE_TARGET, "9001")
    assert ("POST", COURSE_GRADES_PATH) not in fake_portal.methods()


def test_the_fake_portal_refuses_a_postback_a_browser_would_not_send() -> None:
    """The fake checks bodies too, so T097-T100 tests can trust its answers."""
    fake = FakePortal(bytes(16))
    fake.serve_detail_pages()
    page = fake.handlers[COURSE_GRADES_PATH]

    class Request:
        headers = FORM
        body: str | None = None

        def __init__(self, method: str, data: str | None = None) -> None:
            self.method = method
            self.body = data

    assert page(Request("POST", body(COURSE_TARGET))).status == 500  # type: ignore[arg-type]
    assert page(Request("GET")).status == 200  # type: ignore[arg-type]
    assert page(Request("POST", body(COURSE_TARGET))).status == 500  # type: ignore[arg-type]

    assert fake.rejected_postbacks == [
        "no page served before the POST",
        "state fields not as served",
    ]
    assert fake.accepted_postbacks == []


# -- the session pool ---------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Source:
    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        pass


def test_a_postback_takes_one_rate_limit_and_one_global_portal_slot(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    clock = Clock()
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock.now += seconds

    portal_cap = GlobalRateLimiter(clock=clock, sleep=sleep)
    sessions = SessionPool(
        Source(),
        client_factory=lambda credentials: None,  # type: ignore[arg-type,return-value]
        portal_client_factory=lambda credentials: client(fake_portal),
        rate_limiter=RateLimiter(clock=clock),
        global_limiter=GlobalRateLimiter(clock=clock),
        portal_global_limiter=portal_cap,
    )
    ctx = UserContext(USER, sessions)

    async def run() -> None:
        # Bootstrap (3) and the GET take 4 slots of this second, the POST the 5th.
        (await ctx.portal_select(COURSE_GRADES_PATH, (COURSE_TARGET, "9001"))).close()
        assert waits == []
        assert sessions.available_requests(USER) == 10 - 5
        # The next selection's POST waits for the next second: the first used a slot.
        # It reuses the page (T143), so it is one request.
        (await ctx.portal_select(COURSE_GRADES_PATH, (COURSE_TARGET, "9002"))).close()
        assert waits == [1.0]
        assert sessions.available_requests(USER) == 10 - 6

    asyncio.run(run())

    assert fake_portal.methods().count(("POST", COURSE_GRADES_PATH)) == 2


def test_select_through_the_user_context_runs_both_steps(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages()
    sessions = SessionPool(
        Source(),
        client_factory=lambda credentials: None,  # type: ignore[arg-type,return-value]
        portal_client_factory=lambda credentials: client(fake_portal),
    )
    ctx = UserContext(USER, sessions)

    async def run() -> str:
        response = await ctx.portal_select(
            PREVIOUS_SEMESTER_PATH, (SEASON_TARGET, "61"), (COURSE_TARGET, "8001")
        )
        return response.text

    assert "Fake History" in asyncio.run(run())
