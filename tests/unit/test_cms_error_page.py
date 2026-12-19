import asyncio
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_HTML, HOME_PATH, FakeCms, Page

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms" / "error_page"
COURSE_PATH = "/apps/student/CourseViewStn.aspx"
HTML = {"Content-Type": "text/html; charset=utf-8"}


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


def make_client(fake_cms: FakeCms) -> CmsClient:
    return CmsClient.from_password(
        Secret(FAKE_USERNAME), Secret(FAKE_PASSWORD), transport=fake_cms
    )


@pytest.mark.parametrize("case", ["does_not_exist", "unhandled_exception"])
def test_error_page_raises_not_found(fake_cms: FakeCms, case: str) -> None:
    fake_cms.pages[COURSE_PATH] = Page(body=fixture(case), headers=HTML)
    client = make_client(fake_cms)

    with pytest.raises(NotFound) as raised:
        client.get(f"{COURSE_PATH}?id=1&sid=70")

    assert raised.value.code == "not_found"
    # The server's exception text never reaches the error.
    assert str(raised.value) == "The CMS page does not exist."
    assert not client.invalid


def test_normal_page_passes_through_unchanged(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)

    response = client.get(HOME_PATH)

    assert response.status_code == 200
    assert response.text == HOME_HTML


def test_error_text_in_a_normal_page_passes(fake_cms: FakeCms) -> None:
    body = "<html><body><p>Announcement: An error has occurred in quiz 1.</p></body></html>"
    fake_cms.pages[COURSE_PATH] = Page(body=body, headers=HTML)
    client = make_client(fake_cms)

    assert client.get(COURSE_PATH).text == body


def test_non_html_response_is_not_checked(fake_cms: FakeCms) -> None:
    path = "/Uploads/70/2617/1/GIU_2617_70_1_1.txt"
    body = fixture("does_not_exist")
    fake_cms.pages[path] = Page(body=body, headers={"Content-Type": "text/plain"})
    client = make_client(fake_cms)

    assert client.get(path).text == body


def test_is_error_page() -> None:
    assert is_error_page(fixture("does_not_exist"))
    assert is_error_page(fixture("unhandled_exception"))
    assert not is_error_page(HOME_HTML)
    assert not is_error_page(
        '<p>An error has occurred</p><div data-id="lasterror2"></div>'
    )


class _Source:
    def __init__(self) -> None:
        self.invalidated: list[str] = []

    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        self.invalidated.append(user_id)


def test_user_context_raises_not_found_and_keeps_the_session(
    fake_cms: FakeCms,
) -> None:
    fake_cms.pages[COURSE_PATH] = Page(body=fixture("does_not_exist"), headers=HTML)
    source = _Source()
    pool = SessionPool(
        source,
        client_factory=lambda c: CmsClient(c.username, c.nt_hash, transport=fake_cms),
    )
    context = UserContext("user-a", pool)

    async def run() -> str:
        with pytest.raises(NotFound):
            await context.cms_get(COURSE_PATH)
        return (await context.cms_get(HOME_PATH)).text

    assert asyncio.run(run()) == HOME_HTML
    assert source.invalidated == []
    pool.close()
