import asyncio
from pathlib import Path
from typing import Any

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms, Page
from mcp.client import Client
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.home import Course
from giu_cms_mcp.server import GiuServer, create_server
from giu_cms_mcp.tools.courses import format_courses

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms"
HTML = {"Content-Type": "text/html; charset=utf-8"}


def fixture(name: str, page: str = "home") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def dev_server(fake_cms: FakeCms, password: str = FAKE_PASSWORD) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": password,
        }
    )

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        return SessionPool(source, client_factory=client)

    return create_dev_server(settings, pool_factory=pool_factory)


def call(server: GiuServer, **arguments: Any) -> CallToolResult:
    async def run() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool("list_courses", arguments)

    return asyncio.run(run())


def text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def test_lists_the_current_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[HOME_PATH] = Page(body=fixture("normal"), headers=HTML)

    result = call(dev_server(fake_cms))

    assert not result.is_error
    assert text(result) == (
        "## Current courses (seasonId: 70)\n"
        "\n"
        "| Code | Name | courseId | seasonId | Active |\n"
        "|---|---|---|---|---|\n"
        "| CSEN 401 | Example Programming Lab | 2617 | 70 | yes |\n"
        "| MATH 000 | Example Mathematics | 2618 | 70 | yes |\n"
        "| ENGL 000 | Example Writing | 2619 | 70 | yes |"
    )
    pages = [r.url for r in fake_cms.requests if r.ntlm_message_type is None]
    assert pages == [f"https://cms.giu-uni.de{HOME_PATH}"]


def test_season_defaults_to_current_and_accepts_only_current(fake_cms: FakeCms) -> None:
    fake_cms.pages[HOME_PATH] = Page(body=fixture("normal"), headers=HTML)
    server = dev_server(fake_cms)

    current = call(server, season="current")
    other = call(server, season="all")

    assert not current.is_error
    assert other.is_error


def test_no_courses(fake_cms: FakeCms) -> None:
    fake_cms.pages[HOME_PATH] = Page(body=fixture("empty"), headers=HTML)

    result = call(dev_server(fake_cms))

    assert not result.is_error
    assert text(result) == "## Current courses\n\nNo courses in the current season."


def test_dropped_course_and_pipes_in_names() -> None:
    courses = [
        Course("DMET000", "Example Media (Lab | Tutorial)", 3001, 71, "Active"),
        Course("CSEN 000", "Example Course", 3003, 71, "Canceled"),
    ]

    assert format_courses(courses).splitlines()[4:] == [
        "| DMET000 | Example Media (Lab \\| Tutorial) | 3001 | 71 | yes |",
        "| CSEN 000 | Example Course | 3003 | 71 | no (Canceled) |",
    ]


@pytest.mark.parametrize(
    ("page", "code"),
    [
        (Page(body=fixture("layout_changed"), headers=HTML), "layout_changed"),
        (
            Page(body=fixture("does_not_exist", page="error_page"), headers=HTML),
            "not_found",
        ),
        (Page(status=503, body="Service Unavailable"), "cms_unavailable"),
    ],
)
def test_cms_failures_are_tool_errors_with_a_code(
    fake_cms: FakeCms, page: Page, code: str
) -> None:
    fake_cms.pages[HOME_PATH] = page

    result = call(dev_server(fake_cms))

    assert result.is_error
    assert f"**Error `{code}`:**" in text(result)
    assert "<" not in text(result)


def test_wrong_password_is_one_401_and_a_clear_message(fake_cms: FakeCms) -> None:
    wrong_password = "Wrong-Passw0rd!"

    server = dev_server(fake_cms, wrong_password)
    sent: list[int] = []

    async def run() -> list[CallToolResult]:
        results = []
        async with Client(server) as client:
            for _ in range(2):
                results.append(await client.call_tool("list_courses", {}))
                sent.append(len(fake_cms.requests))
        return results

    first, second = asyncio.run(run())

    # One login attempt; the second call sends nothing.
    assert len(fake_cms.authenticate_messages()) == 1
    assert sent[0] == sent[1]
    for result in (first, second):
        assert result.is_error
        message = text(result)
        assert "**Error `auth_invalid`:**" in message
        assert "username or password" in message
        assert FAKE_USERNAME not in message
        assert wrong_password not in message


class TwoAccounts:
    """Two students, each with an account on their own fake CMS."""

    def __init__(self) -> None:
        self.accounts = {
            "user-a": (FAKE_USERNAME, FAKE_PASSWORD),
            "user-b": ("other.student", "Other-Passw0rd!"),
        }

    async def credentials(self, user_id: str) -> CmsCredentials:
        username, password = self.accounts[user_id]
        return CmsCredentials(Secret(username), nt_hash_from_password(Secret(password)))

    async def mark_invalid(self, user_id: str) -> None:
        pass


def test_each_user_sees_only_their_own_courses(fake_cms: FakeCms) -> None:
    other_hash = nt_hash_from_password(Secret("Other-Passw0rd!")).get_secret_value()
    other_cms = FakeCms(bytes.fromhex(other_hash), username="other.student")
    fake_cms.pages[HOME_PATH] = Page(body=fixture("normal"), headers=HTML)
    other_cms.pages[HOME_PATH] = Page(body=fixture("edge"), headers=HTML)
    transports = {FAKE_USERNAME: fake_cms, "other.student": other_cms}
    caller: list[str] = []

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            transport = transports[credentials.username.get_secret_value()]
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=transport
            )

        return SessionPool(source, client_factory=client)

    def resolve_user_id(_: Context[Any, Any]) -> str:
        return caller[-1]

    server = create_server(TwoAccounts(), resolve_user_id, pool_factory=pool_factory)

    async def run() -> list[str]:
        results = []
        async with Client(server) as client:
            for user_id in ("user-a", "user-b", "user-a"):
                caller.append(user_id)
                results.append(text(await client.call_tool("list_courses", {})))
        return results

    a_first, b, a_again = asyncio.run(run())

    assert "2617" in a_first and "3001" not in a_first
    assert "3001" in b and "2617" not in b
    assert a_again == a_first
    assert len(fake_cms.authenticate_messages()) == 1
    assert len(other_cms.authenticate_messages()) == 1
