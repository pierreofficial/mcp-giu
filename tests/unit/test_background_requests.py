"""Whose request uses a student's CMS connection (T163)."""

import asyncio
import contextlib
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from typing import cast

import pytest
import requests
from fake_cms import FakeCms, Page
from tool_harness import FakeCredentialSource

from giu_cms_mcp.cms import background
from giu_cms_mcp.cms.background import (
    MAX_BACKGROUND_REQUESTS,
    STOPPED_SECONDS,
    BackgroundTurn,
    NoTimeLeft,
    StudentWaiting,
)
from giu_cms_mcp.cms.client import CmsClient, CmsSessionEnded
from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FILE = "/Uploads/70/2617/9001/fake.pdf"


def make_pool(
    transport: Callable[[], FakeCms], *, per_second: float = 1000
) -> SessionPool:
    def client(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(
            credentials.username, credentials.nt_hash, transport=transport()
        )

    return SessionPool(
        FakeCredentialSource(),
        client_factory=client,
        global_limiter=GlobalRateLimiter(per_second=per_second),
    )


async def load(pool: SessionPool, user_id: str, *, seconds: float = 5.0) -> bytes:
    session = pool.background(user_id)
    session.seconds_left = lambda: seconds
    async with session.turn() as turn:
        response = await turn.get(FILE, stream=True)
        return await turn.run(lambda: response.content)


def test_a_student_without_a_session_gets_no_login(fake_cms: FakeCms) -> None:
    async def main() -> None:
        pool = make_pool(lambda: fake_cms)

        with pytest.raises(CmsSessionEnded):
            await load(pool, "student")

        assert fake_cms.requests == []

    asyncio.run(main())


def test_background_requests_never_take_the_slots_students_need(
    fake_cms: FakeCms,
) -> None:
    async def main() -> None:
        pool = make_pool(lambda: fake_cms, per_second=5)
        fake_cms.pages[FILE] = Page(body=b"fake")
        await pool.session("student")
        session = pool.background("student")
        ends = time.monotonic() + 0.05
        session.seconds_left = lambda: ends - time.monotonic()

        with pytest.raises(NoTimeLeft):
            for _ in range(6):
                async with session.turn() as turn:
                    (await turn.get(FILE)).close()

        # Loading took what it could, and a student's request still goes at once.
        async with asyncio.timeout(0.1):
            await pool.get("student", FILE)

    asyncio.run(main())


def test_few_background_requests_run_at_once(
    fake_cms: FakeCms, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def main() -> None:
        running = most = 0

        async def count[T](function: Callable[[], T]) -> T:
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01)
            running -= 1
            return function()

        monkeypatch.setattr(background, "in_daemon_thread", count)
        students = [f"student-{n}" for n in range(3 * MAX_BACKGROUND_REQUESTS)]

        def transport() -> FakeCms:
            cms = FakeCms(fake_cms._nt_hash)
            cms.pages[FILE] = Page(body=b"fake")
            return cms

        pool = make_pool(transport)
        for student in students:
            await pool.session(student)

        bodies = await asyncio.gather(*(load(pool, student) for student in students))

        assert bodies == [b"fake"] * len(students)
        assert most == MAX_BACKGROUND_REQUESTS

    asyncio.run(main())


@contextlib.contextmanager
def stalling_server() -> Iterator[str]:
    """An HTTP server that sends half of a file and then nothing."""
    done = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            connection, _ = listener.accept()
            with connection:
                connection.recv(65536)
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nhalf")
                done.wait(20)

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/"
        finally:
            done.set()
            thread.join()


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows doesn't end a read that already waits"
)
def test_stopping_a_stalled_download_doesnt_block_the_server() -> None:
    class Client:
        def get(self, url: str, **_: object) -> requests.Response:
            return requests.get(url, stream=True, timeout=30)

    async def main() -> None:
        turn = BackgroundTurn(cast(CmsClient, Client()), login=False)
        response = await turn.get(url, stream=True)
        reading = asyncio.create_task(turn.run(lambda: response.content))
        await asyncio.sleep(0.2)
        started = time.monotonic()

        turn.stop()

        assert time.monotonic() - started < 0.5
        with pytest.raises(StudentWaiting):
            await reading
        assert time.monotonic() - started < STOPPED_SECONDS

    with stalling_server() as url:
        asyncio.run(main())
