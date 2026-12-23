"""Telegram for the notifier (T117): the Bot API wrapper, the send queue at P13
R32 rates, long polling, the webhook check and the token scrub (T111 F4, F6)."""

import asyncio
import functools
import json
import logging
from collections.abc import Callable, Coroutine, Mapping
from typing import Any

import pytest
import requests
from requests.adapters import BaseAdapter

from giu_cms_mcp.config import Secret
from giu_cms_mcp.logs import JsonFormatter, scrub
from giu_cms_mcp.notify.telegram import (
    Entities,
    OutgoingMessage,
    SendQueue,
    TelegramApi,
    TelegramBlocked,
    TelegramRejected,
    TelegramRetryAfter,
    TelegramUnavailable,
    TelegramUpdate,
    TextEntity,
    check_webhook,
    parse_update,
    poll_updates,
    utf16_len,
)

TOKEN = "987654321:AAH-fake_token_for_tests_only_0123456789"
SECRET_PART = TOKEN.split(":")[1]


def run_async[**P](
    test: Callable[P, Coroutine[Any, Any, None]],
) -> Callable[P, None]:
    """Run an async test in its own event loop (no pytest plugin needed)."""

    @functools.wraps(test)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> None:
        asyncio.run(test(*args, **kwargs))

    return wrapper


class FakeBotApi(BaseAdapter):
    """Answers Bot API calls from a list of (status, body) or an exception."""

    def __init__(self, *answers: tuple[int, Any] | Exception) -> None:
        super().__init__()
        self.answers = list(answers)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.on_empty: Callable[[], object] | None = None

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: None | float | tuple[float, float] | tuple[float, None] = None,
        verify: bool | str = True,
        cert: None | bytes | str | tuple[bytes | str, bytes | str] = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        body = request.body or b"{}"
        assert isinstance(body, bytes)
        self.calls.append((request.url or "", json.loads(body)))
        answer = self.answers.pop(0)
        if not self.answers and self.on_empty is not None:
            self.on_empty()
        if isinstance(answer, Exception):
            raise answer
        status, payload = answer
        response = requests.Response()
        response.status_code = status
        response._content = (
            payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        )
        response.url = request.url or ""
        return response

    def close(self) -> None:
        pass


def api(*answers: tuple[int, Any] | Exception) -> tuple[TelegramApi, FakeBotApi]:
    fake = FakeBotApi(*answers)
    session = requests.Session()
    session.mount("https://", fake)
    return TelegramApi(Secret(TOKEN), session=session), fake


# The Bot API wrapper


def test_a_call_returns_the_result() -> None:
    bot, fake = api((200, {"ok": True, "result": {"message_id": 1}}))
    assert bot.call("sendMessage", {"chat_id": 5}) == {"message_id": 1}
    [(url, payload)] = fake.calls
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert payload == {"chat_id": 5}


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ((429, {"ok": False, "parameters": {"retry_after": 7}}), TelegramRetryAfter),
        ((403, {"ok": False, "description": "blocked"}), TelegramBlocked),
        ((400, {"ok": False, "description": "chat not found"}), TelegramRejected),
        ((408, {"ok": False}), TelegramUnavailable),
        ((502, b"<html>bad gateway</html>"), TelegramUnavailable),
        ((200, {"ok": False}), TelegramUnavailable),
        (
            requests.ConnectionError(f"https://api.telegram.org/bot{TOKEN}/x"),
            TelegramUnavailable,
        ),
    ],
)
def test_errors_map_to_types_without_the_token(
    answer: tuple[int, Any] | Exception, error: type[Exception]
) -> None:
    bot, _ = api(answer)
    with pytest.raises(error) as raised:
        bot.call("sendMessage", {"chat_id": 5, "text": "hi"})
    assert SECRET_PART not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None or raised.value.__suppress_context__
    if isinstance(raised.value, TelegramRetryAfter):
        assert raised.value.retry_after == 7


def test_send_message_adds_entities_only_when_given() -> None:
    bot, fake = api(
        (200, {"ok": True, "result": {}}), (200, {"ok": True, "result": {}})
    )
    bot.send_message(5, "hi")
    bot.send_message(5, "📝 Quiz: 8/10", (TextEntity("spoiler", 9, 4),))
    [(_, plain), (_, hidden)] = fake.calls
    assert "entities" not in plain and "parse_mode" not in plain
    assert hidden["entities"] == [{"type": "spoiler", "offset": 9, "length": 4}]
    assert "parse_mode" not in hidden


def test_utf16_len_counts_an_emoji_as_two() -> None:
    assert utf16_len("📝 ") == 3
    assert utf16_len("8/10") == 4
    assert utf16_len("é…") == 2


def test_a_text_entity_hides_from_repr() -> None:
    sent = OutgoingMessage(
        1, "📝 Quiz: 8/10", "course_grades", (), entities=(TextEntity("spoiler", 9, 4),)
    )
    assert "8/10" not in repr(sent) and "spoiler" not in repr(sent)


def test_the_token_is_scrubbed_from_log_lines() -> None:
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert SECRET_PART not in scrub(f"POST {url} failed")
    assert SECRET_PART not in scrub(f"token={TOKEN}")
    record = logging.LogRecord(
        "giu_cms_mcp.notify", logging.ERROR, __file__, 1, "call failed %s", (url,), None
    )
    record.detail = TOKEN
    assert SECRET_PART not in JsonFormatter("notifier").format(record)


def test_a_set_webhook_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    bot, _ = api(
        (200, {"ok": True, "result": {"url": "https://evil.example/hook"}}),
        (200, {"ok": True, "result": {"url": ""}}),
        (502, {}),
    )
    with caplog.at_level(logging.INFO):
        assert check_webhook(bot) is True
        assert check_webhook(bot) is False
        assert check_webhook(bot) is None
    events = [record.getMessage() for record in caplog.records]
    assert events == ["notify_webhook_set", "notify_webhook_check_failed"]
    [error] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert (
        "evil.example" not in caplog.text and error.getMessage() == "notify_webhook_set"
    )


def test_parse_update() -> None:
    raw = {
        "update_id": 10,
        "message": {
            "chat": {"id": 42, "type": "private"},
            "from": {"first_name": "Mona"},
            "text": "/start abc",
        },
    }
    assert parse_update(raw) == TelegramUpdate(10, 42, "private", "/start abc", "Mona")
    assert parse_update({"update_id": 11, "edited_message": {}}) is None
    assert parse_update({"update_id": 12, "message": {"chat": {"id": 1}}}) is None


@run_async
async def test_polling_confirms_each_batch_and_survives_a_bad_handler() -> None:
    def message(update_id: int, text: str) -> dict[str, Any]:
        return {
            "update_id": update_id,
            "message": {"chat": {"id": 1, "type": "private"}, "text": text},
        }

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    bot, fake = api(
        (200, {"ok": True, "result": [message(5, "boom"), message(6, "/help")]}),
        (502, {}),
        (200, {"ok": True, "result": [{"update_id": 7}]}),
        (200, {"ok": True, "result": []}),
    )
    # The last answer stops the loop (`get_updates` runs in a thread).
    fake.on_empty = lambda: loop.call_soon_threadsafe(stop.set)
    handled: list[str] = []
    slept: list[float] = []

    async def handle(update: TelegramUpdate) -> None:
        handled.append(update.text)
        if update.text == "boom":
            raise RuntimeError("bad handler")

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    await asyncio.wait_for(poll_updates(bot, handle, stop, timeout=0, sleep=sleep), 5)
    assert handled == ["boom", "/help"]
    assert slept == [1.0]
    offsets = [payload.get("offset") for _, payload in fake.calls]
    assert offsets == [None, 7, 7, 8]


@run_async
async def test_a_409_on_get_updates_is_logged_as_a_conflict(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    bot, fake = api(
        (409, {"ok": False, "description": "Conflict: terminated by other getUpdates"}),
        (502, {}),
        (200, {"ok": True, "result": []}),
    )
    fake.on_empty = lambda: loop.call_soon_threadsafe(stop.set)

    async def handle(update: TelegramUpdate) -> None:
        pass

    async def sleep(seconds: float) -> None:
        pass

    with caplog.at_level(logging.INFO):
        await asyncio.wait_for(
            poll_updates(bot, handle, stop, timeout=0, sleep=sleep), 5
        )
    events = [(r.getMessage(), r.levelno) for r in caplog.records]
    assert events == [
        ("notify_poll_conflict", logging.ERROR),
        ("notify_poll_failed", logging.WARNING),
    ]
    assert "Conflict" not in caplog.text


# The send queue


class Clock:
    """A fake monotonic clock; `sleep` moves it forward."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


class Telegram:
    """Records sends at the fake clock's time; `failures` is a list of
    exceptions to raise, in order, before sends succeed."""

    def __init__(self, clock: Clock, *failures: Exception) -> None:
        self.clock = clock
        self.failures = list(failures)
        self.sent: list[tuple[float, int, str]] = []
        self.entities: list[Entities] = []
        self.attempts = 0

    async def send(self, chat_id: int, text: str, entities: Entities) -> None:
        self.attempts += 1
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append((self.clock.now, chat_id, text))
        self.entities.append(entities)


def queue_for(telegram: Telegram, **kwargs: Any) -> SendQueue:
    return SendQueue(
        telegram.send, clock=telegram.clock, sleep=telegram.clock.sleep, **kwargs
    )


def message(chat_id: int, text: str, *keys: bytes) -> OutgoingMessage:
    return OutgoingMessage(chat_id, text, "cms_feed", keys)


@run_async
async def test_one_message_a_second_per_chat_in_order() -> None:
    clock = Clock()
    telegram = Telegram(clock)
    queue = queue_for(telegram)
    for n in range(3):
        queue.put(message(1, f"a{n}"))
    queue.put(message(2, "b0"))
    await queue.drain()
    to_chat_1 = [(at, text) for at, chat, text in telegram.sent if chat == 1]
    assert to_chat_1 == [(0.0, "a0"), (1.0, "a1"), (2.0, "a2")]
    assert (0.0, 2, "b0") in telegram.sent
    assert queue.sent == 4 and len(queue) == 0


@run_async
async def test_the_queue_sends_a_message_with_its_entities() -> None:
    clock = Clock()
    telegram = Telegram(clock)
    queue = queue_for(telegram)
    spoiler = (TextEntity("spoiler", 9, 4),)
    queue.put(OutgoingMessage(1, "📝 Quiz: 8/10", "course_grades", entities=spoiler))
    queue.put(message(1, "plain"))
    await queue.drain()
    assert telegram.entities == [spoiler, ()]


@run_async
async def test_at_most_25_a_second_overall() -> None:
    clock = Clock()
    telegram = Telegram(clock)
    queue = queue_for(telegram)
    for chat in range(60):
        queue.put(message(chat, "hi"))
    await queue.drain()
    times = [at for at, _, _ in telegram.sent]
    assert len(times) == 60
    for at in times:
        assert sum(1 for other in times if at <= other < at + 1.0) <= 25
    assert max(times) >= 2.0


@run_async
async def test_an_event_already_queued_is_not_queued_again() -> None:
    clock = Clock()
    telegram = Telegram(clock)
    queue = queue_for(telegram)
    assert queue.put(message(1, "x", b"k1"))
    assert queue.is_pending(b"k1")
    assert not queue.put(message(1, "x again", b"k1", b"k2"))
    await queue.drain()
    assert [text for _, _, text in telegram.sent] == ["x"]
    assert not queue.is_pending(b"k1")
    assert queue.put(message(1, "later", b"k1"))


@run_async
async def test_429_waits_retry_after_then_sends(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = Clock()
    telegram = Telegram(clock, TelegramRetryAfter(12))
    queue = queue_for(telegram)
    recorded: list[float] = []

    async def on_sent() -> None:
        recorded.append(clock.now)

    queue.put(OutgoingMessage(1, "x", "exam_seats", (b"k",), on_sent))
    with caplog.at_level(logging.INFO):
        await queue.drain()
    assert telegram.sent == [(12.0, 1, "x")]
    assert recorded == [12.0]
    [throttled] = [
        r for r in caplog.records if r.getMessage() == "notify_send_throttled"
    ]
    assert throttled.__dict__["retry_after"] == 12


@run_async
async def test_errors_back_off_and_are_dropped_after_an_hour(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = Clock()
    telegram = Telegram(clock, *[TelegramUnavailable("HTTP 502")] * 100)
    queue = queue_for(telegram)
    recorded: list[float] = []

    async def on_sent() -> None:
        recorded.append(clock.now)

    queue.put(OutgoingMessage(1, "secret text", "transcript", (b"k",), on_sent))
    with caplog.at_level(logging.INFO):
        await queue.drain()
    # 2, 4, 8, ... 256, then 300 a time: the last try is within the hour.
    assert telegram.sent == [] and recorded == []
    assert queue.dropped == 1 and not queue.is_pending(b"k")
    assert 3000 < clock.now <= 3600
    assert 15 <= telegram.attempts <= 25
    [record] = [r for r in caplog.records if r.getMessage() == "notify_send_dropped"]
    assert record.__dict__["category"] == "transcript"
    assert record.__dict__["reason"] == "retries_exhausted"
    assert "secret text" not in caplog.text


@run_async
async def test_a_retried_send_goes_through() -> None:
    clock = Clock()
    telegram = Telegram(clock, TelegramUnavailable("x"), RuntimeError("bug"))
    queue = queue_for(telegram)
    queue.put(message(1, "x"))
    await queue.drain()
    assert telegram.sent == [(6.0, 1, "x")]  # Back-off 2, then 4.


@run_async
async def test_403_drops_the_chat_and_calls_the_blocked_hook() -> None:
    clock = Clock()
    telegram = Telegram(clock, TelegramBlocked("403"))
    blocked: list[int] = []

    async def chat_blocked(chat_id: int) -> None:
        blocked.append(chat_id)

    queue = queue_for(telegram, chat_blocked=chat_blocked)
    queue.put(message(1, "a", b"a"))
    queue.put(message(1, "b", b"b"))
    queue.put(message(2, "c"))
    await queue.drain()
    assert blocked == [1]
    assert [chat for _, chat, _ in telegram.sent] == [2]
    assert queue.dropped == 2
    assert not queue.is_pending(b"a") and not queue.is_pending(b"b")


@run_async
async def test_another_4xx_drops_the_message_only() -> None:
    clock = Clock()
    telegram = Telegram(clock, TelegramRejected(400))
    queue = queue_for(telegram)
    queue.put(message(1, "a"))
    queue.put(message(1, "b"))
    await queue.drain()
    assert [text for _, _, text in telegram.sent] == ["b"]
    assert queue.dropped == 1


@run_async
async def test_nothing_is_sent_while_paused() -> None:
    clock = Clock()
    telegram = Telegram(clock)
    paused = True
    queue = queue_for(telegram, paused=lambda: paused)
    queue.put(message(1, "a"))
    stop = asyncio.Event()
    runner = asyncio.create_task(queue.run(stop))
    for _ in range(20):
        await asyncio.sleep(0)
    assert telegram.sent == []
    paused = False
    while not telegram.sent:
        await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(runner, 5)
    assert len(telegram.sent) == 1
