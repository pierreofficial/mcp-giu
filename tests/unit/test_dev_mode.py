import asyncio
import logging
from typing import Any

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from mcp.client import Client
from mcp.server.mcpserver import Context

from giu_cms_mcp.__main__ import main
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import ConfigError, Settings, load_settings
from giu_cms_mcp.dev import DEV_USER_ID, EnvCredentialSource, create_dev_server
from giu_cms_mcp.server import SERVER_NAME, ServerState, user_context
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

DATABASE_URL = "postgresql+psycopg://giu:giu@localhost:5432/giu"


def dev_settings(password: str = FAKE_PASSWORD) -> Settings:
    return load_settings(
        {
            "DATABASE_URL": DATABASE_URL,
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": password,
        }
    )


def fake_pool_factory(fake_cms: FakeCms) -> Any:
    def factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        return SessionPool(source, client_factory=client)

    return factory


def test_env_source_logs_in_with_the_environment_account(fake_cms: FakeCms) -> None:
    source = EnvCredentialSource.from_settings(dev_settings())
    pool = fake_pool_factory(fake_cms)(source)

    response = asyncio.run(UserContext(DEV_USER_ID, pool).cms_get("/"))

    assert response.status_code == 200
    assert fake_cms.authenticated


def test_env_source_serves_only_the_dev_user() -> None:
    source = EnvCredentialSource.from_settings(dev_settings())

    with pytest.raises(LookupError):
        asyncio.run(source.credentials("someone-else"))


def test_env_source_needs_both_variables() -> None:
    settings = load_settings({"DATABASE_URL": DATABASE_URL, "GIU_USERNAME": "x"})

    with pytest.raises(ConfigError, match="GIU_PASSWORD"):
        EnvCredentialSource.from_settings(settings)


def test_rejected_account_is_reported_once_and_never_retried(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    wrong_password = "Wrong-Passw0rd!"
    source = EnvCredentialSource.from_settings(dev_settings(wrong_password))
    ctx = UserContext(DEV_USER_ID, fake_pool_factory(fake_cms)(source))

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(CmsAuthError):
            asyncio.run(ctx.cms_get("/"))
        sent = len(fake_cms.requests)
        with pytest.raises(CmsAuthError):
            asyncio.run(ctx.cms_get("/"))

    assert len(fake_cms.requests) == sent
    events = [r.getMessage() for r in caplog.records]
    assert events.count("cms_auth_rejected") == 1
    reports = [r for r in caplog.records if r.getMessage() == "dev_account_rejected"]
    assert len(reports) == 1
    assert "GIU_USERNAME" in reports[0].__dict__["detail"]
    for secret in (FAKE_USERNAME, wrong_password):
        assert secret not in caplog.text
        assert secret not in repr(source)


def test_every_call_gets_its_own_user_context(fake_cms: FakeCms) -> None:
    server = create_dev_server(dev_settings(), pool_factory=fake_pool_factory(fake_cms))
    contexts: list[UserContext] = []

    # A test-only tool that returns the HTTP status, to look at the user context.
    @server.tool()
    async def home_status(ctx: Context[ServerState, Any]) -> int:
        user = user_context(ctx)
        contexts.append(user)
        response = await user.cms_get("/")
        return response.status_code

    async def run() -> list[str]:
        async with Client(server) as client:
            results = [await client.call_tool("home_status", {}) for _ in range(2)]
        return [str(result.content) for result in results]

    results = asyncio.run(run())

    assert all("200" in result for result in results)
    assert [user.user_id for user in contexts] == [DEV_USER_ID, DEV_USER_ID]
    assert contexts[0] is not contexts[1]


def test_dev_server_starts_without_contacting_the_cms(fake_cms: FakeCms) -> None:
    server = create_dev_server(dev_settings(), pool_factory=fake_pool_factory(fake_cms))

    async def run() -> tuple[str | None, list[str]]:
        async with Client(server) as client:
            info = client.server_info
            tools = await client.list_tools()
        return info.name if info else None, [tool.name for tool in tools.tools]

    name, tools = asyncio.run(run())

    assert name == SERVER_NAME
    assert tools == [
        "list_courses",
        "get_course",
        "get_announcements",
        "get_notifications",
        "get_notification",
        "overview",
        "get_group_chat",
        "read_file",
        "view_page",
        "outline",
        "search",
        "sync",
        "search_archive",
        "get_exam_seats",
        "get_attendance_warnings",
        "get_portal_service_status",
        "get_my_schedule",
        "get_midterm_results",
        "get_pending_evaluations",
        "get_course_grades",
        "get_transcript",
        "get_attendance_detail",
        "get_previous_semester_grades",
        "telegram_link",
        "get_notification_settings",
        "set_notification_settings",
    ]
    assert fake_cms.requests == []


def test_entrypoint_stdio_names_missing_variables_without_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("GIU_USERNAME", FAKE_USERNAME)
    monkeypatch.delenv("GIU_PASSWORD", raising=False)

    assert main(["stdio"]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "mcp-giu stdio:" in captured.err
    assert "GIU_PASSWORD" in captured.err
    assert FAKE_USERNAME not in captured.err
