import asyncio
import base64
import contextlib
import io
import json
import logging
import warnings
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page, redirect
from mcp.client import Client

from giu_cms_mcp.auth.notifier_vault import NotifierPublicKey, seal_copy
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.logs import APP_LOGGER, JsonFormatter, configure_logging, scrub
from giu_cms_mcp.notify import copy_key
from giu_cms_mcp.notify.copy_key import LocalKeyUnwrapper, UnwrapUnavailable, open_round
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.server import GiuServer

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms" / "all_courses"
HTML = {"Content-Type": "text/html; charset=utf-8"}
WRONG_PASSWORD = "Wrong-Passw0rd!"
DB_PASSWORD = "fake-db-passw0rd"
SESSION_COOKIE = "fakesessioncookie0123456789"
NT_HASH = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()
# Course names from the fixture page: CMS content, which must never be logged.
COURSE_NAMES = ("Example Programming Lab", "Example Mathematics", "Example Physics")

logger = logging.getLogger(f"{APP_LOGGER}.test")


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    """Logging configured as in production, at DEBUG, into a buffer; restored after."""
    root = logging.getLogger()
    app = logging.getLogger(APP_LOGGER)
    saved = (list(root.handlers), root.level, app.level)
    stream = io.StringIO()
    configure_logging("web", stream=stream, level=logging.DEBUG)
    try:
        yield stream
    finally:
        logging.captureWarnings(False)
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in saved[0]:
            root.addHandler(handler)
        root.setLevel(saved[1])
        app.setLevel(saved[2])


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def leaked(text: str, secrets: list[str]) -> list[str]:
    return [secret for secret in secrets if secret and secret in text]


def test_a_line_is_json_with_the_event_and_its_fields(log_stream: io.StringIO) -> None:
    logger.warning("job_failed", extra={"job_id": 7, "kind": "sync"})

    [entry] = lines(log_stream)
    assert entry["level"] == "warning"
    assert entry["process"] == "web"
    assert entry["logger"] == f"{APP_LOGGER}.test"
    assert entry["event"] == "job_failed"
    assert entry["job_id"] == 7
    assert entry["kind"] == "sync"
    assert entry["ts"].endswith("+00:00")


def test_secrets_and_bytes_are_never_written(log_stream: io.StringIO) -> None:
    logger.info(
        "values",
        extra={
            "password": Secret(FAKE_PASSWORD),
            "body": b"Example Programming Lab",
            "nested": {"hash": NT_HASH.lower(), "items": [Secret("x")]},
        },
    )

    [entry] = lines(log_stream)
    assert entry["password"] == "***"
    assert entry["body"] == "<23 bytes>"
    assert entry["nested"] == {"hash": "***", "items": ["***"]}
    assert (
        leaked(log_stream.getvalue(), [FAKE_PASSWORD, "Example", NT_HASH.lower()]) == []
    )


def test_secret_shaped_text_is_scrubbed() -> None:
    text = (
        f"hash={NT_HASH} Authorization: NTLM TlRMTVNTUAADAAAAGAAYAEgAAAA= "
        f"Bearer abc.def-ghi_jkl Cookie: ASP.NET_SessionId={SESSION_COOKIE}; "
        ".ASPXAUTH=ABCDEF0123"
    )

    assert scrub(text) == (
        "hash=*** Authorization: NTLM *** Bearer *** "
        "Cookie: ASP.NET_SessionId=***; .ASPXAUTH=***"
    )
    assert scrub("job 12 took 340 ms") == "job 12 took 340 ms"


def test_an_exception_is_logged_as_type_and_frames_only(
    log_stream: io.StringIO,
) -> None:
    try:
        raise ValueError(f"bad page for {FAKE_USERNAME}")
    except ValueError:
        logger.exception("tool_failed")

    [entry] = lines(log_stream)
    assert entry["event"] == "tool_failed"
    assert entry["error_type"] == "ValueError"
    assert entry["error_frames"][0].endswith(
        "in test_an_exception_is_logged_as_type_and_frames_only"
    )
    assert FAKE_USERNAME not in log_stream.getvalue()


def test_a_bad_format_string_still_logs_without_its_arguments() -> None:
    record = logging.LogRecord(
        "x", logging.INFO, __file__, 1, "event %d", (FAKE_PASSWORD,), None
    )

    entry = json.loads(JsonFormatter("web").format(record))

    assert entry["event"] == "event %d"
    assert FAKE_PASSWORD not in json.dumps(entry)


def test_third_party_logs_only_from_warning(log_stream: io.StringIO) -> None:
    logging.getLogger("urllib3.connectionpool").debug("GET /?token=x")
    logging.getLogger("mcp.server").info("request content")
    logging.getLogger("urllib3").warning("retrying")
    logger.debug("app_debug")

    assert [(e["logger"], e["event"]) for e in lines(log_stream)] == [
        ("urllib3", "retrying"),
        (f"{APP_LOGGER}.test", "app_debug"),
    ]


def test_warnings_are_logged_as_json(log_stream: io.StringIO) -> None:
    warnings.warn("something old", DeprecationWarning, stacklevel=1)

    [entry] = lines(log_stream)
    assert entry["logger"] == "py.warnings"
    assert entry["level"] == "warning"


def test_configuring_twice_keeps_one_handler(log_stream: io.StringIO) -> None:
    second = io.StringIO()
    configure_logging("worker", stream=second, level=logging.DEBUG)
    logger.info("once")

    assert logging.getLogger().handlers == [logging.getLogger().handlers[0]]
    assert log_stream.getvalue() == ""
    assert lines(second)[0]["process"] == "worker"


def dev_server(fake_cms: FakeCms, password: str) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": f"postgresql+psycopg://giu:{DB_PASSWORD}@localhost:5432/giu",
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


def list_courses(server: GiuServer) -> None:
    async def run() -> None:
        async with Client(server) as client:
            await client.call_tool("list_courses", {})

    asyncio.run(run())


def page(name: str) -> Page:
    body = (FIXTURES / f"{name}.html").read_text(encoding="utf-8")
    cookie = f"ASP.NET_SessionId={SESSION_COOKIE}; path=/; HttpOnly"
    return Page(body=body, headers={**HTML, "Set-Cookie": cookie})


def test_a_full_fake_session_logs_no_secret_or_content(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    """testing.md: login, tools and a 401 with log capture; nothing secret appears."""
    cms = fake_cms
    server = dev_server(cms, FAKE_PASSWORD)
    cms.pages[ALL_COURSES_PATH] = page("normal")
    list_courses(server)
    cms.pages[ALL_COURSES_PATH] = page("layout_changed")
    list_courses(server)
    cms.pages[ALL_COURSES_PATH] = redirect(
        "/signalr/negotiate?access_token=fake-query-token"
    )
    list_courses(server)
    rejected = FakeCms(bytes.fromhex(NT_HASH))
    list_courses(dev_server(rejected, WRONG_PASSWORD))

    entries = lines(log_stream)
    events = {e["event"] for e in entries}
    assert {
        "cms_request",
        "cms_layout_changed",
        "cms_request_blocked",
        "cms_auth_rejected",
        "tool_call",
        "alert",
    } <= events
    authorization = [
        str(r.headers["Authorization"]).split(" ", 1)[1]
        for r in cms.requests + rejected.requests
        if "Authorization" in r.headers
    ]
    assert authorization
    secrets = [
        FAKE_USERNAME,
        FAKE_PASSWORD,
        WRONG_PASSWORD,
        NT_HASH,
        NT_HASH.lower(),
        nt_hash_from_password(Secret(WRONG_PASSWORD)).get_secret_value(),
        SESSION_COOKIE,
        DB_PASSWORD,
        "fake-query-token",
        *authorization,
        *COURSE_NAMES,
    ]
    assert leaked(log_stream.getvalue(), secrets) == []


def test_the_scan_catches_a_logged_secret(log_stream: io.StringIO) -> None:
    logger.info("login", extra={"password": FAKE_PASSWORD})

    assert leaked(log_stream.getvalue(), [FAKE_PASSWORD]) == [FAKE_PASSWORD]


def test_opening_notifications_copies_logs_no_credential_or_key(
    log_stream: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T114: unwrap failures, the student's message failing and a re-wrap log
    reasons and counts only, never the copy, its data key or the credentials."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = NotifierPublicKey("v1", key.public_key())
    user_id = uuid4()
    copy = seal_copy(
        CmsCredentials(Secret(FAKE_USERNAME), Secret(NT_HASH)),
        user_id,
        public,
        datetime.now(UTC),
    )
    data_keys: list[bytes] = []

    class Unwrapper(LocalKeyUnwrapper):
        def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
            buffer = super().unwrap(version, wrapped_key)
            data_keys.append(bytes(buffer))
            return buffer

    class Unavailable(LocalKeyUnwrapper):
        def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
            raise UnwrapUnavailable(f"Key Vault down ({NT_HASH})")

    class Engine:
        def connect(self) -> contextlib.nullcontext[None]:
            return contextlib.nullcontext()

    monkeypatch.setattr(copy_key, "load_copy", lambda connection, uid: copy)
    monkeypatch.setattr(copy_key, "_stop_unopenable", lambda engine, uid, cid: 42)

    async def send(chat_id: int, text: str) -> None:
        raise RuntimeError(f"Telegram refused {FAKE_USERNAME} {NT_HASH}")

    async def run() -> None:
        engine = cast(Any, Engine())
        ok = await open_round(engine, user_id, Unwrapper({"v1": key}), send)
        assert ok is not None
        assert await open_round(engine, user_id, Unavailable({}), send) is None
        assert await open_round(engine, uuid4(), Unwrapper({"v1": key}), send) is None
        assert await open_round(engine, user_id, Unwrapper({}), send) is None

    asyncio.run(run())

    entries = lines(log_stream)
    events = [e for e in entries if e["event"] != "alert"]
    assert [(e["event"], e.get("reason")) for e in events] == [
        ("notify_unwrap_failed", "unavailable"),
        ("notify_unwrap_failed", "corrupt"),
        ("notify_unwrap_message_failed", None),
        ("notify_unwrap_failed", "refused"),
        ("notify_unwrap_message_failed", None),
    ]
    assert events[2]["error"] == "RuntimeError"
    # T126: each reason raises its own alert, with the same fields only.
    assert [(e["rule"], e.get("reason")) for e in entries if e["event"] == "alert"] == [
        ("notify_unwrap_failed", "unavailable"),
        ("notify_unwrap_failed", "corrupt"),
        ("notify_unwrap_failed", "refused"),
    ]
    material = [copy.ciphertext, copy.wrapped_key, copy.nonce, *data_keys]
    secrets = [
        FAKE_USERNAME,
        NT_HASH,
        NT_HASH.lower(),
        str(user_id),
        *[m.hex() for m in material],
        *[base64.b64encode(m).decode() for m in material],
    ]
    assert len(data_keys) == 2
    assert leaked(log_stream.getvalue(), secrets) == []
