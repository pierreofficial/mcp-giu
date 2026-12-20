import io
import logging
import re

import pytest

from giu_cms_mcp.cms.allow_list import BlockedRequestError
from giu_cms_mcp.portal import allow_list
from giu_cms_mcp.portal.allow_list import (
    AllowRule,
    BlockedPortalRequestError,
    blocked_request_count,
    check_request,
    normalize_path,
)

PORTAL = "https://portal.giu-uni.de"
STUDENT = f"{PORTAL}/GIUb/EXTStudent"

ALLOWED_URLS = [
    f"{PORTAL}/",
    f"{PORTAL}/GIUb/Default.aspx",
    f"{STUDENT}/Home.aspx",
    f"{STUDENT}/GroupSchedule_m.aspx",
    f"{STUDENT}/ClassAttendance_ViewStudentAttendance_b.aspx",
    f"{STUDENT}/CheckGrade_m.aspx",
    f"{STUDENT}/ViewExamSeat_m.aspx",
    f"{STUDENT}/EvaluateStaff_m.aspx",
    f"{STUDENT}/EvaluateCourse_m.aspx",
    f"{STUDENT}/ChangeGroupRequest_m.aspx",
    f"{STUDENT}/SummerLanguageCoursesRegistration_m.aspx",
    f"{STUDENT}/Electives/StudentElevtivesSelection.aspx",
    f"{STUDENT}/MajorDeclarationV2.aspx",
    f"{STUDENT}/UploadThesisTopicFile_m.aspx",
    f"{STUDENT}/Summer/Registration_m.aspx",
    f"{STUDENT}/ExamExcuseFinal.aspx",
    f"{STUDENT}/ExamExcuse_m.aspx",
    f"{STUDENT}/StudentRemarkingRequest.aspx",
]

DENIED_PATHS = [
    "/GIUb/EXTStudent/BusReservation.aspx",
    "/GIUb/EXTStudent/GermanPlacementReservation.aspx",
    "/GIUb/EXTStudent/AccountAccess.aspx",
    "/WWW/AdmissionApplication/",
    "/WWW/AdmissionApplication/Default.aspx",
    "/GIUb/EXTStudent/Integration/AssessmentIntegration.aspx",
    "/Integration/AssessmentIntegration.aspx",
]


def _variants(path: str) -> list[str]:
    """The same denied page with a case change, encodings and path tricks."""
    head, _, last = path.rstrip("/").rpartition("/")
    encoded_char = "%" + format(ord(last[0]), "02X")
    double_encoded = "%25" + format(ord(last[0]), "02X")
    return [
        path,
        path.upper(),
        path.lower(),
        f"{head}/{encoded_char}{last[1:]}",
        f"{head}/{double_encoded}{last[1:]}",
        path.rstrip("/") + "/",
        f"/GIUb/EXTStudent/CheckGrade_m.aspx/..{path}",
        f"{head}/x/../{last}",
        f"{path.rstrip('/')};jsessionid=fake",
        f"/GIUb/EXTStudent/CheckGrade_m.aspx?next={path}",
    ]


@pytest.fixture
def allow_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    """An allow-list that lets any path through, to prove the deny list wins."""
    monkeypatch.setattr(
        allow_list,
        "ALLOWED",
        tuple(
            AllowRule(method, re.compile(r".*"), query_allowed=True)
            for method in ("GET", "POST", "PUT")
        ),
    )


def test_allow_everything_fixture_allows_an_unlisted_page(
    allow_everything: None,
) -> None:
    check_request("GET", f"{STUDENT}/NotOnTheList.aspx?x=1")
    check_request("POST", f"{STUDENT}/NotOnTheList.aspx", body="a=1")


@pytest.mark.parametrize("url", ALLOWED_URLS)
def test_allowed_gets_pass(url: str) -> None:
    check_request("GET", url)


@pytest.mark.parametrize(
    "url",
    [
        PORTAL,
        f"{PORTAL}:443/",
        f"{PORTAL}/giub/default.aspx",
        f"{PORTAL}/GIUb/EXTStudent/Home.aspx/",
        f"{STUDENT}/GroupSchedule_m.aspx",
        f"{STUDENT}/CHECKGRADE_M.ASPX",
        f"{STUDENT}/CheckGrade%5Fm.aspx",
        f"{STUDENT}/ViewExamSeat_m.aspx?semester=fake",
        f"{STUDENT}/Summer/Registration_m.aspx",
        f"{STUDENT}/SummerLanguageCoursesRegistration_m.aspx",
        f"{STUDENT}/Electives/StudentElevtivesSelection.aspx",
    ],
)
def test_allowed_pages_pass_after_normalisation(url: str) -> None:
    check_request(
        "get", url, body=b"", headers={"Accept": "text/html", "Connection": "close"}
    )


@pytest.mark.parametrize("url", ALLOWED_URLS)
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "HEAD"])
def test_allowed_paths_with_another_method_are_blocked(url: str, method: str) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request(method, url)


@pytest.mark.parametrize("url", ALLOWED_URLS)
@pytest.mark.parametrize(
    "header",
    ["X-HTTP-Method-Override", "X-HTTP-Method", "X-Method-Override"],
)
def test_allowed_paths_with_a_method_override_are_blocked(
    url: str, header: str
) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("GET", url, headers={header: "POST"})


@pytest.mark.parametrize("path", DENIED_PATHS)
def test_denied_pages_are_blocked_in_every_form(
    path: str, allow_everything: None
) -> None:
    for variant in _variants(path):
        for method in ("GET", "POST"):
            with pytest.raises(BlockedPortalRequestError):
                check_request(method, f"{PORTAL}{variant}")


@pytest.mark.parametrize("path", DENIED_PATHS)
def test_denied_pages_are_blocked_with_the_real_allow_list(path: str) -> None:
    for variant in _variants(path):
        with pytest.raises(BlockedPortalRequestError):
            check_request("GET", f"{PORTAL}{variant}")


@pytest.mark.parametrize(
    "url",
    [
        "https://assessment.giu-uni.de/",
        "https://assessment.giu-uni.de/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://cms.giu-uni.de/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://portal.giu-uni.de.evil.example/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://evil.example/portal.giu-uni.de/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://portal.giu-uni.de@evil.example/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://user:pass@portal.giu-uni.de/GIUb/EXTStudent/CheckGrade_m.aspx",
        "http://portal.giu-uni.de/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://portal.giu-uni.de:8443/GIUb/EXTStudent/CheckGrade_m.aspx",
        "https://portal.giu-uni.de:bad/",
        "//portal.giu-uni.de/GIUb/EXTStudent/CheckGrade_m.aspx",
        "/GIUb/EXTStudent/CheckGrade_m.aspx",
    ],
)
def test_other_hosts_and_schemes_are_blocked(url: str, allow_everything: None) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("GET", url)


BUTTON_FIELDS = [
    "btnSubmit=1",
    "ctl00%24ContentPlaceHolder1%24btnSubmit=Submit",
    "Buttonremove=x",
    "btnUpload=Upload",
    "action=Commit",
    "Register=1",
    "x=Pay%20Now",
    "x=Pay+Now",
    "PayNow=1",
    "x=Print",
    "x=%2550rint",
]

POSTBACK_FIELDS = [
    "__VIEWSTATE=fake",
    "__EVENTTARGET=ctl00",
    "__EVENTARGUMENT=",
    "__EVENTVALIDATION=fake",
    "__CALLBACKID=x",
    "__CALLBACKPARAM=x",
    "__VIEWSTATEGENERATOR=x",
    "%5F%5FVIEWSTATE=fake",
    "ctl00%24ContentPlaceHolder1%24ddl=2",
]


@pytest.mark.parametrize("field", BUTTON_FIELDS + POSTBACK_FIELDS)
def test_query_with_a_button_or_postback_field_is_blocked(
    field: str, allow_everything: None
) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("GET", f"{STUDENT}/CheckGrade_m.aspx?{field}")


@pytest.mark.parametrize("field", BUTTON_FIELDS + POSTBACK_FIELDS)
@pytest.mark.parametrize("encode", [False, True])
def test_body_with_a_button_or_postback_field_is_blocked(
    field: str, encode: bool, allow_everything: None
) -> None:
    text = f"a=1&{field}"
    body: str | bytes = text.encode() if encode else text
    for method in ("GET", "POST"):
        with pytest.raises(BlockedPortalRequestError):
            check_request(
                method,
                f"{STUDENT}/CheckGrade_m.aspx",
                body=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )


def test_multipart_bodies_are_blocked(allow_everything: None) -> None:
    url = f"{STUDENT}/UploadThesisTopicFile_m.aspx"
    multipart = (
        "--boundary\r\n"
        'Content-Disposition: form-data; name="file"; filename="fake.pdf"\r\n\r\n'
        "fake\r\n--boundary--\r\n"
    )
    with pytest.raises(BlockedPortalRequestError):
        check_request(
            "POST",
            url,
            body=multipart,
            headers={"Content-Type": "application/octet-stream"},
        )
    with pytest.raises(BlockedPortalRequestError):
        check_request(
            "POST",
            url,
            body="a=1",
            headers={"Content-Type": "multipart/form-data; boundary=boundary"},
        )


@pytest.mark.parametrize(
    "headers",
    [
        {"Upgrade": "websocket"},
        {"Connection": "keep-alive, Upgrade"},
        {"x-http-method-override": b"POST"},
    ],
)
def test_upgrade_and_override_headers_are_blocked(
    headers: dict[str, str | bytes], allow_everything: None
) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("GET", f"{STUDENT}/CheckGrade_m.aspx", headers=headers)


def test_get_with_a_body_is_blocked() -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("GET", f"{STUDENT}/CheckGrade_m.aspx", body="a=1")


def test_a_streamed_body_is_blocked(allow_everything: None) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("POST", f"{STUDENT}/CheckGrade_m.aspx", body=io.BytesIO(b""))


@pytest.mark.parametrize(
    "path",
    [
        "/WWW/SystemMessage.aspx",
        "/GIUb/EXTStudent/",
        "/GIUb/EXTStudent/NotOnTheList.aspx",
        "/GIUb/EXTStudent/Summer/Other.aspx",
        "/GIUb/EXTStudent/CheckGrade_m.aspx.bak",
        "/GIUb/EXTStudent/CheckGrade_m.aspx/extra",
        "/GIUb/EXTStudent//CheckGrade_m.aspx",
        "/GIUb/EXTStudent/./CheckGrade_m.aspx",
        "/GIUb/EXTStudent/x/../CheckGrade_m.aspx",
        "/GIUb/EXTStudent/CheckGrade_m.aspx;x",
        "/GIUb/EXTStudent\\CheckGrade_m.aspx",
        "/GIUb/EXTStudent%5CCheckGrade_m.aspx",
        "/GIUb/EXTStudent/CheckGrade%255Fm.aspx",
        "/GIUb/EXTStudent/CheckGrade_m.aspx%00",
        "/?x=1",
        "/GIUb/EXTStudent/Home.aspx?x=1",
    ],
)
def test_unlisted_or_unclean_paths_are_blocked(path: str) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_request("GET", f"{PORTAL}{path}")


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", "/"),
        ("/GIUb/Default.aspx/", "/giub/default.aspx"),
        ("/GIUb/Check%47rade.aspx", "/giub/checkgrade.aspx"),
        ("/a/../b", None),
        ("/a;b", None),
        ("/a\\b", None),
        ("/a%255Fb", None),
        ("/a%0Ab", None),
        ("/a//b", None),
        ("a/b", None),
    ],
)
def test_normalize_path(path: str, expected: str | None) -> None:
    assert normalize_path(path) == expected


def test_a_blocked_request_raises_is_counted_and_logs_method_and_path_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    before = blocked_request_count()
    url = f"{STUDENT}/BusReservation.aspx?token=fake-query-token"
    with (
        caplog.at_level(logging.ERROR, logger=allow_list.logger.name),
        pytest.raises(BlockedPortalRequestError) as raised,
    ):
        check_request(
            "POST", url, body="secret=fake-body-secret", headers={"Cookie": "fake"}
        )

    assert isinstance(raised.value, BlockedRequestError)
    assert str(raised.value) == (
        "Blocked portal request: POST /GIUb/EXTStudent/BusReservation.aspx"
    )
    assert blocked_request_count() == before + 1
    [record] = caplog.records
    assert record.getMessage() == "portal_request_blocked"
    assert (record.method, record.path) == (  # type: ignore[attr-defined]
        "POST",
        "/GIUb/EXTStudent/BusReservation.aspx",
    )
    assert record.blocked_total == before + 1  # type: ignore[attr-defined]
    for secret in ("fake-query-token", "fake-body-secret", "Cookie"):
        assert secret not in caplog.text
        assert secret not in str(record.__dict__)


def test_an_allowed_request_is_not_counted() -> None:
    before = blocked_request_count()
    check_request("GET", f"{STUDENT}/CheckGrade_m.aspx")
    assert blocked_request_count() == before


def test_the_error_path_hides_control_characters_and_is_truncated() -> None:
    with pytest.raises(BlockedPortalRequestError) as raised:
        check_request("GET", f"{PORTAL}/\x01" + "a" * 300)
    assert raised.value.path == "/?" + "a" * 198 + "..."
