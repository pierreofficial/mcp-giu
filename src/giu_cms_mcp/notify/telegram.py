"""Telegram for the notifier: the Bot API, the send queue and long polling (T117).

- `TelegramApi` calls the Bot API with `requests`. The token is only ever in the
  request URL, built in one place; errors carry the exception type, never the URL
  or Telegram's description (T111 F4). `logs.scrub` also removes token-shaped text.
- `SendQueue` keeps P13 R32: at most 1 message a second per chat and 25 overall; a
  failed send is retried with back-off for up to an hour, in memory only, then
  dropped and logged with its category alone (T111 F6). A chat that blocked the bot
  goes to the `chat_blocked` hook (T115 treats it as `/unlink`).
- `poll_updates` long-polls `getUpdates` and hands each message to a handler.
- `check_webhook` logs `notify_webhook_set` if a webhook is set: long polling then
  gets nothing, and someone else may be reading the bot's messages.
"""

import asyncio
import heapq
import itertools
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import requests

from giu_cms_mcp.config import Secret

logger = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
REQUEST_TIMEOUT_SECONDS = 15.0
POLL_TIMEOUT_SECONDS = 30
"""How long one `getUpdates` call waits for a message."""
POLL_BACKOFF_MAX_SECONDS = 60.0

PER_CHAT_INTERVAL_SECONDS = 1.0
GLOBAL_PER_SECOND = 25
MAX_IN_FLIGHT = 8
MAX_RETRY_SECONDS = 3600.0
"""P13 R32: a failed send is retried for up to an hour."""
FIRST_BACKOFF_SECONDS = 2.0
MAX_BACKOFF_SECONDS = 300.0


class TelegramError(Exception):
    """A Bot API call failed. The message never holds the token, URL or text."""


class TelegramUnavailable(TelegramError):
    """Network error, timeout, 5xx or an unreadable answer: worth retrying."""


class TelegramRetryAfter(TelegramError):
    """429: wait `retry_after` seconds."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"Telegram asked to wait {retry_after} seconds.")
        self.retry_after = retry_after


class TelegramBlocked(TelegramError):
    """403: the student blocked the bot or deleted the chat."""


class TelegramRejected(TelegramError):
    """Any other 4xx (bad request, chat not found): retrying won't help."""

    def __init__(self, status: int) -> None:
        super().__init__(f"Telegram refused the call (HTTP {status}).")
        self.status = status


def utf16_len(text: str) -> int:
    """`text`'s length as Telegram counts entity offsets: UTF-16 code units, so an
    emoji outside the Basic Multilingual Plane counts 2."""
    return len(text.encode("utf-16-le")) // 2


@dataclass(frozen=True, slots=True)
class TextEntity:
    """A `MessageEntity` (formatting) on part of a message, sent without
    `parse_mode`. `offset` and `length` are in UTF-16 code units."""

    type: str
    offset: int
    length: int

    def to_json(self) -> dict[str, Any]:
        return {"type": self.type, "offset": self.offset, "length": self.length}


Entities = tuple[TextEntity, ...]


@dataclass(frozen=True)
class TelegramUpdate:
    """One incoming message, reduced to what the command handlers need."""

    update_id: int
    chat_id: int
    chat_type: str
    text: str
    from_name: str = ""


class TelegramApi:
    """The few Bot API methods the notifier uses. Blocking; call from a thread."""

    def __init__(
        self,
        token: Secret[str],
        *,
        session: requests.Session | None = None,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._token = token
        self._session = session or requests.Session()
        # No proxy, `.netrc` or CA bundle from the environment.
        self._session.trust_env = False
        self._timeout = timeout

    def _url(self, method: str) -> str:
        return f"{API_BASE}/bot{self._token.get_secret_value()}/{method}"

    def call(
        self, method: str, payload: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        """Call `method` and return its `result`. Raises a `TelegramError`."""
        try:
            response = self._session.post(
                self._url(method),
                json=payload,
                timeout=self._timeout if timeout is None else timeout,
            )
        except requests.RequestException as exc:
            raise TelegramUnavailable(type(exc).__name__) from None
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None
        if status == 200 and isinstance(body, dict) and body.get("ok") is True:
            return body.get("result")
        if status == 429:
            retry = None
            if isinstance(body, dict):
                retry = (body.get("parameters") or {}).get("retry_after")
            raise TelegramRetryAfter(float(retry) if retry else 1.0)
        if status == 403:
            raise TelegramBlocked("Telegram refused the chat (HTTP 403).")
        if 400 <= status < 500 and status != 408:
            raise TelegramRejected(status)
        raise TelegramUnavailable(f"HTTP {status}")

    def send_message(self, chat_id: int, text: str, entities: Entities = ()) -> None:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if entities:
            payload["entities"] = [entity.to_json() for entity in entities]
        self.call("sendMessage", payload)

    def get_updates(
        self, offset: int | None, timeout: int = POLL_TIMEOUT_SECONDS
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        result = self.call("getUpdates", payload, timeout=timeout + self._timeout)
        return result if isinstance(result, list) else []

    def webhook_set(self) -> bool:
        """True if the bot has a webhook URL (then `getUpdates` gets nothing)."""
        info = self.call("getWebhookInfo", {})
        return isinstance(info, dict) and bool(info.get("url"))

    def close(self) -> None:
        self._session.close()


def check_webhook(api: TelegramApi) -> bool | None:
    """Log `notify_webhook_set` (an error) if a webhook is set; None if Telegram
    couldn't be asked. The URL is never logged."""
    try:
        is_set = api.webhook_set()
    except TelegramError as exc:
        logger.warning(
            "notify_webhook_check_failed", extra={"error": type(exc).__name__}
        )
        return None
    if is_set:
        logger.error("notify_webhook_set")
    return is_set


def parse_update(raw: dict[str, Any]) -> TelegramUpdate | None:
    """The message in an update, or None if it isn't a text message."""
    message = raw.get("message")
    update_id = raw.get("update_id")
    if not isinstance(message, dict) or not isinstance(update_id, int):
        return None
    chat = message.get("chat")
    text = message.get("text")
    if not isinstance(chat, dict) or not isinstance(chat.get("id"), int):
        return None
    if not isinstance(text, str):
        return None
    sender = message.get("from")
    if not isinstance(sender, dict):
        sender = {}
    return TelegramUpdate(
        update_id=update_id,
        chat_id=chat["id"],
        chat_type=str(chat.get("type", "")),
        text=text,
        from_name=str(sender.get("first_name", "")),
    )


SendText = Callable[[int, str, Entities], Awaitable[object]]
UpdateHandler = Callable[[TelegramUpdate], Awaitable[None]]


async def poll_updates(
    api: TelegramApi,
    handle: UpdateHandler,
    stop: asyncio.Event,
    *,
    timeout: int = POLL_TIMEOUT_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Long-poll Telegram until `stop` is set, handing each message to `handle`.

    Each batch is confirmed by the next call's `offset`. A failing handler is
    logged (error type only) and doesn't stop the loop; Telegram errors back off up
    to `POLL_BACKOFF_MAX_SECONDS`.
    """
    offset: int | None = None
    backoff = 1.0
    while not stop.is_set():
        try:
            updates = await asyncio.to_thread(api.get_updates, offset, timeout)
        except TelegramError as exc:
            if isinstance(exc, TelegramRejected) and exc.status == 409:
                # Another getUpdates or a webhook on this token (F4).
                logger.error("notify_poll_conflict")
            else:
                logger.warning(
                    "notify_poll_failed", extra={"error": type(exc).__name__}
                )
            await sleep(backoff)
            backoff = min(backoff * 2, POLL_BACKOFF_MAX_SECONDS)
            continue
        backoff = 1.0
        for raw in updates:
            update_id = raw.get("update_id")
            if isinstance(update_id, int):
                offset = max(offset or 0, update_id + 1)
            update = parse_update(raw)
            if update is None:
                continue
            try:
                await handle(update)
            except Exception as exc:  # noqa: BLE001 - one bad update must not stop polling
                logger.error(
                    "notify_command_failed", extra={"error": type(exc).__name__}
                )


# The send queue


@dataclass
class OutgoingMessage:
    """One message to send. `event_keys` are the sent-log keys it covers (more than
    one for a summary); `on_sent` records them once Telegram accepted it.
    `entities` format parts of `text` (a grade shown as a spoiler, T136). The text
    is left out of the repr: it may hold a grade the student asked to see."""

    chat_id: int
    text: str = field(repr=False)
    category: str
    event_keys: tuple[bytes, ...] = ()
    on_sent: Callable[[], Awaitable[None]] | None = None
    first_try: float | None = None
    attempts: int = 0
    entities: Entities = field(default=(), repr=False)


@dataclass(order=True)
class _Ready:
    at: float
    order: int
    chat_id: int = field(compare=False)


class SendQueue:
    """Telegram sends at P13 R32 rates, retried in memory for up to an hour.

    Messages to one chat go in order, at most one a second; all chats together at
    most `per_second` a second, with up to `max_in_flight` calls at once. Retries:
    a 429 waits Telegram's `retry_after`; a 5xx or network error backs off from 2
    seconds, doubling to 5 minutes; after `max_retry` seconds since the first try
    the message is dropped and `notify_send_dropped` logged with its category only.
    A 403 calls `chat_blocked` and drops the chat's messages; another 4xx drops the
    message. Nothing is ever stored (T111 F6): a dropped or lost message is found
    again by the next check, as its fingerprint was never saved.
    """

    def __init__(
        self,
        send: SendText,
        *,
        chat_blocked: Callable[[int], Awaitable[None]] | None = None,
        per_chat_interval: float = PER_CHAT_INTERVAL_SECONDS,
        per_second: int = GLOBAL_PER_SECOND,
        max_in_flight: int = MAX_IN_FLIGHT,
        max_retry: float = MAX_RETRY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        paused: Callable[[], bool] = lambda: False,
    ) -> None:
        self._send = send
        self._chat_blocked = chat_blocked
        self._per_chat_interval = per_chat_interval
        self._per_second = per_second
        self._max_in_flight = max_in_flight
        self._max_retry = max_retry
        self._clock = clock
        self._sleep = sleep
        self._paused = paused
        self._chats: dict[int, deque[OutgoingMessage]] = {}
        self._chat_ready: dict[int, float] = {}
        self._ready: list[_Ready] = []
        self._order = itertools.count()
        self._sent_times: deque[float] = deque()
        self._in_flight: set[asyncio.Task[None]] = set()
        self._busy_chats: set[int] = set()
        self._pending_keys: set[bytes] = set()
        self._wake = asyncio.Event()
        self.sent = 0
        self.dropped = 0

    def __len__(self) -> int:
        return sum(len(queue) for queue in self._chats.values())

    def is_pending(self, event_key: bytes) -> bool:
        return event_key in self._pending_keys

    def put(self, message: OutgoingMessage) -> bool:
        """Queue `message`; False if one of its events is already queued."""
        if any(key in self._pending_keys for key in message.event_keys):
            return False
        self._pending_keys.update(message.event_keys)
        queue = self._chats.setdefault(message.chat_id, deque())
        queue.append(message)
        if len(queue) == 1 and message.chat_id not in self._busy_chats:
            self._schedule(message.chat_id)
        self._wake.set()
        return True

    def _schedule(self, chat_id: int) -> None:
        at = self._chat_ready.get(chat_id, 0.0)
        heapq.heappush(self._ready, _Ready(at, next(self._order), chat_id))

    def _global_ready(self, now: float) -> float:
        while self._sent_times and self._sent_times[0] <= now - 1.0:
            self._sent_times.popleft()
        if len(self._sent_times) < self._per_second:
            return now
        return self._sent_times[0] + 1.0

    async def run(self, stop: asyncio.Event) -> None:
        """Send until `stop` is set; messages still queued then are lost (and found
        again by the next check after a restart)."""
        await self._loop(stop, until_idle=False)

    async def drain(self) -> None:
        """Send until nothing is queued or in flight (tests and shutdown)."""
        await self._loop(asyncio.Event(), until_idle=True)

    async def _loop(self, stop: asyncio.Event, *, until_idle: bool) -> None:
        try:
            while not stop.is_set():
                if until_idle and not self._ready and not self._in_flight:
                    return
                now = self._clock()
                if (
                    not self._ready
                    or len(self._in_flight) >= self._max_in_flight
                    or self._paused()
                ):
                    await self._wait(None if not self._paused() else 1.0, stop)
                    continue
                head = self._ready[0]
                at = max(head.at, self._global_ready(now))
                if at > now:
                    await self._wait(at - now, stop)
                    continue
                heapq.heappop(self._ready)
                queue = self._chats.get(head.chat_id)
                if not queue:
                    continue
                self._busy_chats.add(head.chat_id)
                self._sent_times.append(now)
                self._chat_ready[head.chat_id] = now + self._per_chat_interval
                task = asyncio.create_task(self._attempt(queue[0]))
                self._in_flight.add(task)
                task.add_done_callback(self._done)
        finally:
            if not until_idle and self._in_flight:
                await asyncio.gather(*self._in_flight, return_exceptions=True)

    def _done(self, task: asyncio.Task[None]) -> None:
        self._in_flight.discard(task)
        self._wake.set()

    async def _wait(self, seconds: float | None, stop: asyncio.Event) -> None:
        self._wake.clear()
        waiters: list[asyncio.Task[Any]] = [asyncio.create_task(self._wake.wait())]
        waiters.append(asyncio.create_task(stop.wait()))
        if seconds is not None:
            waiters.append(asyncio.ensure_future(self._sleep(seconds)))
        try:
            await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in waiters:
                waiter.cancel()

    async def _attempt(self, message: OutgoingMessage) -> None:
        chat_id = message.chat_id
        now = self._clock()
        if message.first_try is None:
            message.first_try = now
        message.attempts += 1
        retry_at: float | None = None
        try:
            await self._send(chat_id, message.text, message.entities)
        except TelegramRetryAfter as exc:
            logger.warning(
                "notify_send_throttled", extra={"retry_after": exc.retry_after}
            )
            retry_at = now + max(exc.retry_after, self._per_chat_interval)
        except TelegramBlocked:
            await self._blocked(chat_id)
            return
        except TelegramRejected:
            self._drop(message, "rejected")
        except Exception as exc:  # noqa: BLE001 - network, 5xx or a bug: retry
            if not isinstance(exc, TelegramUnavailable):
                logger.warning(
                    "notify_send_failed", extra={"error": type(exc).__name__}
                )
            backoff = min(
                FIRST_BACKOFF_SECONDS * 2 ** (message.attempts - 1), MAX_BACKOFF_SECONDS
            )
            retry_at = now + backoff
        else:
            self.sent += 1
            # Recorded before the events stop counting as pending, so a round
            # running meanwhile doesn't queue them again.
            if message.on_sent is not None:
                try:
                    await message.on_sent()
                except Exception as exc:  # noqa: BLE001 - sent; the next check repeats
                    logger.error(
                        "notify_record_failed",
                        extra={
                            "category": message.category,
                            "error": type(exc).__name__,
                        },
                    )
            self._finish(message)
            logger.info("notify_sent", extra={"category": message.category})
        if retry_at is not None:
            if retry_at - message.first_try > self._max_retry:
                self._drop(message, "retries_exhausted")
            else:
                self._chat_ready[chat_id] = retry_at
        self._release(chat_id)

    def _finish(self, message: OutgoingMessage) -> None:
        queue = self._chats.get(message.chat_id)
        if queue and queue[0] is message:
            queue.popleft()
        self._pending_keys.difference_update(message.event_keys)

    def _drop(self, message: OutgoingMessage, reason: str) -> None:
        self._finish(message)
        self.dropped += 1
        logger.warning(
            "notify_send_dropped",
            extra={"category": message.category, "reason": reason},
        )

    def _release(self, chat_id: int) -> None:
        self._busy_chats.discard(chat_id)
        queue = self._chats.get(chat_id)
        if queue:
            self._schedule(chat_id)
        else:
            self._chats.pop(chat_id, None)
            if self._chat_ready.get(chat_id, 0.0) <= self._clock():
                self._chat_ready.pop(chat_id, None)

    async def _blocked(self, chat_id: int) -> None:
        for message in list(self._chats.get(chat_id, ())):
            self._drop(message, "blocked")
        self._release(chat_id)
        if self._chat_blocked is not None:
            try:
                await self._chat_blocked(chat_id)
            except Exception as exc:  # noqa: BLE001 - logged; the next send repeats it
                logger.error(
                    "notify_chat_blocked_failed", extra={"error": type(exc).__name__}
                )
