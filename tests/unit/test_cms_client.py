import asyncio
import logging
import threading
from typing import Any

import pytest
from fake_cms import (
    FAKE_PASSWORD,
    FAKE_USERNAME,
    HOME_HTML,
    HOME_PATH,
    FakeCms,
    Page,
    redirect,
)

from giu_cms_mcp.cms import client as client_module
from giu_cms_mcp.cms.allow_list import BlockedRequestError, check_request
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient, blocked_request_count
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.config import Secret

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

WRONG_PASSWORD = "Wrong-Passw0rd!"
FAKE_NT_HASH = nt_hash_from_password(Secret(FAKE_PASSWORD))


def make_client(fake_cms: FakeCms, password: str = FAKE_PASSWORD) -> CmsClient:
    return CmsClient.from_password(
        Secret(FAKE_USERNAME), Secret(password), transport=fake_cms
    )


def test_login_with_nt_hash(fake_cms: FakeCms) -> None:
    client = CmsClient(Secret(FAKE_USERNAME), FAKE_NT_HASH, transport=fake_cms)

    response = client.get("/")

    assert response.status_code == 200
    assert response.url.endswith(HOME_PATH)
    assert response.text == HOME_HTML
    assert fake_cms.authenticated
    assert len(fake_cms.authenticate_messages()) == 1
    assert [(r.method, r.ntlm_message_type) for r in fake_cms.requests] == [
        ("GET", None),
        ("GET", 1),
        ("GET", 3),
        ("GET", None),
    ]


def test_login_with_lowercase_nt_hash(fake_cms: FakeCms) -> None:
    nt_hash = Secret(FAKE_NT_HASH.get_secret_value().lower())
    client = CmsClient(Secret(FAKE_USERNAME), nt_hash, transport=fake_cms)

    client.login()

    assert fake_cms.authenticated


def test_login_from_password(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)

    client.login()

    assert fake_cms.authenticated


def test_wrong_password_sends_one_authentication_and_raises(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms, WRONG_PASSWORD)

    with pytest.raises(CmsAuthError, match="rejected the credentials"):
        client.login()

    # NTLM needs three exchanges; only the last one is a login attempt.
    assert len(fake_cms.authenticate_messages()) == 1
    assert fake_cms.requests[-1].ntlm_message_type == 3
    assert len(fake_cms.requests) == 3
    assert not fake_cms.authenticated
    assert client.invalid


def test_client_sends_nothing_after_401(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms, WRONG_PASSWORD)
    with pytest.raises(CmsAuthError):
        client.login()
    sent = len(fake_cms.requests)

    with pytest.raises(CmsAuthError):
        client.get(HOME_PATH)
    with pytest.raises(CmsAuthError):
        client.login()

    assert len(fake_cms.requests) == sent


def test_401_on_a_page_invalidates_the_client(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)
    client.login()
    fake_cms.pages[HOME_PATH] = Page(status=401)

    with pytest.raises(CmsAuthError):
        client.get(HOME_PATH)

    assert client.invalid


def test_expired_session_is_answered_by_one_handshake(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)
    client.login()
    fake_cms.authenticated = False  # the CMS dropped the idle connection

    response = client.get(HOME_PATH)

    assert response.status_code == 200
    assert [r.status_code for r in response.history] == [401, 401]
    assert len(fake_cms.authenticate_messages()) == 2
    assert not client.invalid


def test_password_changed_after_expiry_raises_without_retry(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)
    client.login()
    changed = nt_hash_from_password(Secret("Changed-Passw0rd!"))
    fake_cms._nt_hash = bytes.fromhex(changed.get_secret_value())
    fake_cms.authenticated = False

    with pytest.raises(CmsAuthError):
        client.get(HOME_PATH)

    assert len(fake_cms.authenticate_messages()) == 2
    assert fake_cms.requests[-1].ntlm_message_type == 3
    assert client.invalid


def test_every_request_and_handshake_leg_goes_through_the_allow_list(
    fake_cms: FakeCms, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[str] = []

    def counting_check(method: str, url: str, **kwargs: Any) -> None:
        checked.append(url)
        check_request(method, url, **kwargs)

    monkeypatch.setattr(client_module, "check_request", counting_check)
    client = make_client(fake_cms)

    client.login()
    client.get("/apps/student/HomePageStn.aspx")

    assert len(fake_cms.requests) == 5
    assert checked == [r.url for r in fake_cms.requests]


def blocked(record: logging.LogRecord) -> tuple[str, str]:
    assert record.getMessage() == "cms_request_blocked"
    return record.__dict__["method"], record.__dict__["path"]


def test_blocked_request_is_logged_counted_and_never_sent(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(fake_cms)
    before = blocked_request_count()

    with (
        caplog.at_level(logging.ERROR, logger=client_module.__name__),
        pytest.raises(BlockedRequestError),
    ):
        client.get("/signalr/negotiate?token=fake-query-secret")

    assert blocked_request_count() == before + 1
    assert fake_cms.requests == []
    assert [blocked(r) for r in caplog.records] == [("GET", "/signalr/negotiate")]
    assert "fake-query-secret" not in caplog.text


@pytest.mark.parametrize(
    ("location", "logged"),
    [
        ("https://evil.example/steal?session=fake-query-secret", "/steal"),
        (
            "/apps/student/Chat/Send.aspx?__EVENTTARGET=fake-query-secret",
            "/apps/student/Chat/Send.aspx",
        ),
    ],
)
def test_blocked_redirect_hop_is_logged_counted_and_never_sent(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture, location: str, logged: str
) -> None:
    client = make_client(fake_cms)
    client.login()
    fake_cms.pages["/apps/student/Moved.aspx"] = redirect(location)
    sent = len(fake_cms.requests)
    before = blocked_request_count()

    with (
        caplog.at_level(logging.ERROR, logger=client_module.__name__),
        pytest.raises(BlockedRequestError),
    ):
        client.get("/apps/student/Moved.aspx")

    assert blocked_request_count() == before + 1
    assert len(fake_cms.requests) == sent + 1
    assert fake_cms.requests[-1].url.endswith("/apps/student/Moved.aspx")
    assert [blocked(r) for r in caplog.records] == [("GET", logged)]
    assert "fake-query-secret" not in caplog.text


CHAT_POSTS_PATH = "/apps/student/Chat/StnGroupChat.aspx/GetallPosts"
JSON = {"Content-Type": "application/json; charset=utf-8"}


def test_post_sends_the_body_as_json_through_the_handshake(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)
    fake_cms.pages[CHAT_POSTS_PATH] = Page(body='{"d":"End"}', headers=JSON)

    response = client.post(CHAT_POSTS_PATH, {"courseid": "2617", "name": "طالب"})

    assert response.json() == {"d": "End"}
    assert [(r.method, r.ntlm_message_type) for r in fake_cms.requests] == [
        ("POST", None),
        ("POST", 1),
        ("POST", 3),
    ]
    final = fake_cms.requests[-1]
    assert final.headers["Content-Type"] == "application/json; charset=utf-8"
    assert final.body == '{"courseid": "2617", "name": "طالب"}'.encode()


def test_post_other_than_the_chat_reads_is_blocked_and_never_sent(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    client = make_client(fake_cms)
    before = blocked_request_count()

    with (
        caplog.at_level(logging.ERROR, logger=client_module.__name__),
        pytest.raises(BlockedRequestError),
    ):
        client.post("/apps/student/Chat/StnGroupChat.aspx/DeleteaPost", {"id": 1})

    assert blocked_request_count() == before + 1
    assert fake_cms.requests == []
    assert [blocked(r) for r in caplog.records] == [
        ("POST", "/apps/student/Chat/StnGroupChat.aspx/DeleteaPost")
    ]


def test_401_on_a_post_invalidates_the_client(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)
    client.login()
    fake_cms.pages[CHAT_POSTS_PATH] = Page(status=401)

    with pytest.raises(CmsAuthError):
        client.post(CHAT_POSTS_PATH, {})
    sent = len(fake_cms.requests)
    with pytest.raises(CmsAuthError):
        client.post(CHAT_POSTS_PATH, {})

    assert client.invalid
    assert len(fake_cms.requests) == sent


def test_async_calls_run_in_a_worker_thread(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)

    async def run() -> int:
        await client.alogin()
        response = await client.aget(HOME_PATH)
        await client.apost(CHAT_POSTS_PATH, {})
        return response.status_code

    assert asyncio.run(run()) == 200
    assert fake_cms.requests
    assert all(r.thread_id != threading.get_ident() for r in fake_cms.requests)


def test_no_secrets_in_logs_errors_or_repr(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    nt_hashes = [
        nt_hash_from_password(Secret(password)).get_secret_value()
        for password in (FAKE_PASSWORD, WRONG_PASSWORD)
    ]
    secrets = [FAKE_USERNAME, FAKE_PASSWORD, WRONG_PASSWORD]
    secrets += nt_hashes + [h.lower() for h in nt_hashes]

    client = make_client(fake_cms, WRONG_PASSWORD)
    with pytest.raises(CmsAuthError) as auth_error:
        client.login()
    blocked_client = make_client(fake_cms)
    with pytest.raises(BlockedRequestError) as blocked_error:
        blocked_client.get("/signalr/hubs")

    texts = [
        caplog.text,
        str(auth_error.value),
        repr(auth_error.value),
        str(blocked_error.value),
        repr(client),
        repr(blocked_client),
    ]
    for text in texts:
        for secret in secrets:
            assert secret not in text


def test_rejects_a_value_that_is_not_an_nt_hash() -> None:
    with pytest.raises(ValueError, match="32 hex digits") as error:
        CmsClient(Secret(FAKE_USERNAME), Secret(FAKE_PASSWORD))

    assert FAKE_PASSWORD not in str(error.value)
