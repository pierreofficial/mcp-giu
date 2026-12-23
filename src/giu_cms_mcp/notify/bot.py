"""GIU Alerts' bot commands (T115, P13 R3-R7, T111 F3 and F4).

`BotCommands.handle` answers one Telegram message in one database transaction and
returns the messages to send; the caller (the notifier's update loop, T117) sends
them, as plain text, only after it returns. Nothing here talks to Telegram.

- `/start <code>` links the chat: the code is redeemed with `DELETE ... RETURNING`
  in the link transaction, so of two `/start`s with one code only one links; only
  private chats can link; a chat linked to another student is refused (the code is
  then kept, as the transaction rolls back); a relink tells the old chat once; a
  `pending` student is turned `on`, and the welcome message names the linked
  Telegram account.
- `/start` alone explains how to link; `/stop` turns notifications off and deletes
  the copy; `/unlink` also forgets the chat; `/status` and `/help` answer.
- `/grades on` shows new midterm and course grades in the messages, as spoilers;
  `/grades off` (the default) says only that a grade is out (T136). On needs
  grade access.
- `chat_blocked`: Telegram said the student blocked the bot (403); that counts as
  `/unlink`.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from uuid import UUID

from sqlalchemy import Connection, Engine, select
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.auth.notifier_vault import stop_notifications, unlink_notifications
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify import messages
from giu_cms_mcp.store.notifications import (
    GRADE_CATEGORIES,
    NotificationSettings,
    NotifyState,
    chat_owner,
    ensure_notification_settings,
    get_notification_settings,
    get_telegram_link,
    link_chat,
    link_code_hash,
    linked_chat,
    load_copy,
    redeem_link_code,
    save_notification_settings,
    set_notify_state,
    sync_schedule,
)
from giu_cms_mcp.store.vault import users

logger = logging.getLogger(__name__)

PRIVATE_CHAT = "private"

_COMMAND = re.compile(r"/([A-Za-z0-9_]+)(?:@[A-Za-z0-9_]+)?")
_CODE = re.compile(r"[A-Za-z0-9_-]{16,64}")
"""What a link code can look like (`secrets.token_urlsafe`); Telegram allows at
most 64 characters after `?start=`."""


@dataclass(frozen=True, slots=True)
class BotUpdate:
    """One text message to the bot, from Telegram's `message` object."""

    chat_id: int
    chat_type: str
    """`message.chat.type`: `private`, `group`, `supergroup` or `channel`."""
    text: str
    display_name: str | None = None
    """The sender's first and last name: untrusted, cleaned before it is stored."""


@dataclass(frozen=True, slots=True)
class Outgoing:
    """A message to send, as plain text (no `parse_mode`)."""

    chat_id: int
    text: str


class BotCommands:
    """Answers the bot's commands. `site_url` is the public website, for `/help`."""

    def __init__(self, engine: Engine, *, site_url: str | None = None) -> None:
        self._engine = engine
        self._site_url = site_url
        self._commands: dict[str, Callable[[Connection, BotUpdate], list[Outgoing]]] = {
            "stop": self._stop,
            "unlink": self._unlink,
            "status": self._status,
        }

    def __repr__(self) -> str:
        return "BotCommands()"

    def handle(self, update: BotUpdate, now: datetime) -> list[Outgoing]:
        """The replies to `update`, after its transaction committed."""
        command, argument = _parse(update.text)
        if command == "start" and argument:
            return self._start_with_code(update, argument, now)
        if update.chat_type != PRIVATE_CHAT:
            # Only a private chat can be linked; ignore everything else elsewhere.
            return []
        if command == "start":
            return self._reply(update, self._start_alone)
        if command == "help":
            return [Outgoing(update.chat_id, messages.help_text(self._site_url))]
        if command == "grades":
            return self._reply(update, partial(self._grades, choice=argument, now=now))
        handler = self._commands.get(command) if command else None
        if handler is None:
            return [Outgoing(update.chat_id, messages.UNKNOWN_COMMAND)]
        return self._reply(update, handler)

    def chat_blocked(self, chat_id: int) -> bool:
        """Telegram refused a send because the student blocked the bot: unlink the
        chat and delete the copy, as `/unlink` does. True if it was linked."""
        with self._engine.begin() as connection:
            user_id = chat_owner(connection, chat_id)
            if user_id is None:
                return False
            unlink_notifications(connection, user_id)
        logger.info("telegram_chat_blocked")
        return True

    def _reply(
        self,
        update: BotUpdate,
        handler: Callable[[Connection, BotUpdate], list[Outgoing]],
    ) -> list[Outgoing]:
        with self._engine.begin() as connection:
            return handler(connection, update)

    def _start_with_code(
        self, update: BotUpdate, code: str, now: datetime
    ) -> list[Outgoing]:
        chat_id = update.chat_id
        if update.chat_type != PRIVATE_CHAT:
            return [Outgoing(chat_id, messages.PRIVATE_ONLY)]
        if not _CODE.fullmatch(code):
            return [Outgoing(chat_id, messages.LINK_EXPIRED)]
        code_hash = link_code_hash(Secret(code))
        try:
            with self._engine.begin() as connection:
                return self._link(connection, update, code_hash, now)
        except _ChatTaken:
            # The transaction rolled back, so the code still works from the
            # student's own chat.
            logger.info("telegram_link_refused", extra={"reason": "chat_taken"})
            return [Outgoing(chat_id, messages.CHAT_TAKEN)]

    def _link(
        self, connection: Connection, update: BotUpdate, code_hash: bytes, now: datetime
    ) -> list[Outgoing]:
        chat_id = update.chat_id
        user_id = redeem_link_code(connection, code_hash, now)
        if user_id is None:
            return [Outgoing(chat_id, messages.LINK_EXPIRED)]
        owner = chat_owner(connection, chat_id)
        if owner is not None and owner != user_id:
            raise _ChatTaken()
        state, grade_access = _lock_user(connection, user_id)
        previous = linked_chat(connection, user_id)
        try:
            with connection.begin_nested():
                link_chat(
                    connection, user_id, chat_id, now, display_name=update.display_name
                )
        except IntegrityError:
            # Another student linked this chat at the same moment.
            raise _ChatTaken() from None
        if state is NotifyState.PENDING:
            has_copy = load_copy(connection, user_id) is not None
            state = NotifyState.ON if has_copy else NotifyState.OFF
            set_notify_state(connection, user_id, state)
        settings = ensure_notification_settings(
            connection, user_id, grade_access=grade_access, now=now
        )
        if state is NotifyState.ON:
            sync_schedule(
                connection, user_id, _usable(settings, grade_access=grade_access), now
            )
        link = get_telegram_link(connection, user_id)
        name = link.display_name if link is not None else None
        logger.info("telegram_linked", extra={"relinked": previous is not None})
        replies = [Outgoing(chat_id, messages.welcome(name, state, settings))]
        if previous is not None and previous != chat_id:
            replies.insert(0, Outgoing(previous, messages.RELINKED_ELSEWHERE))
        return replies

    def _start_alone(self, connection: Connection, update: BotUpdate) -> list[Outgoing]:
        if chat_owner(connection, update.chat_id) is None:
            return [Outgoing(update.chat_id, messages.HOW_TO_LINK)]
        return self._status(connection, update)

    def _status(self, connection: Connection, update: BotUpdate) -> list[Outgoing]:
        user_id = chat_owner(connection, update.chat_id)
        if user_id is None:
            return [Outgoing(update.chat_id, messages.NOT_LINKED)]
        state, grade_access = _lock_user(connection, user_id)
        link = get_telegram_link(connection, user_id)
        name = link.display_name if link is not None else None
        settings = get_notification_settings(connection, user_id)
        text = messages.status(name, state, settings, grade_access=grade_access)
        return [Outgoing(update.chat_id, text)]

    def _grades(
        self, connection: Connection, update: BotUpdate, *, choice: str, now: datetime
    ) -> list[Outgoing]:
        """`/grades on` or `/grades off` (T136). The log says only which."""
        chat_id = update.chat_id
        user_id = chat_owner(connection, chat_id)
        if user_id is None:
            return [Outgoing(chat_id, messages.NOT_LINKED)]
        choice = choice.lower()
        if choice not in ("on", "off"):
            return [Outgoing(chat_id, messages.GRADES_USAGE)]
        on = choice == "on"
        _, grade_access = _lock_user(connection, user_id)
        if on and not grade_access:
            return [Outgoing(chat_id, messages.GRADES_NEED_ACCESS)]
        settings = ensure_notification_settings(
            connection, user_id, grade_access=grade_access, now=now
        )
        if settings.show_grade_values != on:
            save_notification_settings(
                connection, user_id, replace(settings, show_grade_values=on), now
            )
        logger.info("telegram_grade_values_changed", extra={"on": on})
        return [Outgoing(chat_id, messages.GRADES_ON if on else messages.GRADES_OFF)]

    def _stop(self, connection: Connection, update: BotUpdate) -> list[Outgoing]:
        user_id = chat_owner(connection, update.chat_id)
        if user_id is None:
            return [Outgoing(update.chat_id, messages.NOT_LINKED)]
        stop_notifications(connection, user_id)
        logger.info("telegram_stopped")
        return [Outgoing(update.chat_id, messages.STOPPED)]

    def _unlink(self, connection: Connection, update: BotUpdate) -> list[Outgoing]:
        user_id = chat_owner(connection, update.chat_id)
        if user_id is None:
            return [Outgoing(update.chat_id, messages.NOT_LINKED)]
        unlink_notifications(connection, user_id)
        logger.info("telegram_unlinked")
        return [Outgoing(update.chat_id, messages.UNLINKED)]


class _ChatTaken(Exception):
    """The chat is linked to another student: roll the link back."""


def _parse(text: str) -> tuple[str | None, str]:
    """(the command without `/` and `@bot`, lower-cased; its argument), or
    (None, "") if `text` isn't a command."""
    head, _, rest = text.strip().partition(" ")
    match = _COMMAND.fullmatch(head)
    if match is None:
        return None, ""
    return match.group(1).lower(), rest.strip()


def _lock_user(
    connection: Connection, user_id: UUID
) -> tuple[NotifyState | None, bool]:
    """(the student's `notify_state`, whether they have grade access), with their
    `users` row locked for the rest of the transaction."""
    row = connection.execute(
        select(users.c.notify_state, users.c.grade_access_at)
        .where(users.c.id == user_id)
        .with_for_update()
    ).one()
    state = None if row.notify_state is None else NotifyState(row.notify_state)
    return state, row.grade_access_at is not None


def _usable(settings: NotificationSettings, *, grade_access: bool) -> tuple[str, ...]:
    """The categories to check: grade categories only with grade access (P13 R6)."""
    return tuple(
        c for c in settings.categories if grade_access or c not in GRADE_CATEGORIES
    )
