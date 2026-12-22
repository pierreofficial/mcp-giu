"""Telegram notifications, `web`'s side (T115, P13 R1-R7, D18 decision 1).

`TelegramNotifications` is what the three Telegram tools and the sign-in page use:

- `start_link` seals the student's username and NT hash into the notifications
  copy (only the notifier can open it; `auth.notifier_vault`), marks notifications
  `pending`, and returns a single-use `t.me/<bot>?start=<code>` link that works for
  30 minutes. Only the code's hash is stored. If notifications are already `on`,
  only a new link is made (to link another Telegram account), and no copy.
- `view`, `update_settings` and `turn_off` read and change the student's settings.
- `rearm_offer` and `rearm` turn notifications stopped by a 401 back on when the
  student signs in again and keeps the box ticked (T123, P13 R25, F12).

Telegram itself is never called from `web`: the bot (`notify.bot`, run by the
notifier) answers `/start <code>`. Nothing here imports the notifier's unwrap code.
"""

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, time
from enum import StrEnum
from typing import Literal
from uuid import UUID

from sqlalchemy import Connection, Engine, select

from giu_cms_mcp.auth.notifier_vault import (
    NotifierPublicKey,
    rearm_copy,
    seal_copy,
    stop_notifications,
    write_pending_copy,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.cache import utc_now
from giu_cms_mcp.store.notifications import (
    GRADE_CATEGORIES,
    Category,
    NotificationSettings,
    NotifierCopy,
    NotifyState,
    TelegramLink,
    add_link_code,
    default_categories,
    ensure_notification_settings,
    get_notification_settings,
    get_telegram_link,
    link_code_hash,
    save_notification_settings,
    sync_schedule,
)
from giu_cms_mcp.store.vault import users

logger = logging.getLogger(__name__)

LINK_CODE_BYTES = 24
"""Random bytes in a link code: 32 URL-safe characters, within Telegram's 64."""

QuietHours = tuple[time, time] | Literal["off"]


class LinkRefusal(StrEnum):
    AUTH_STOPPED = "auth_stopped"
    """The university refused the saved password: sign in again first (T123)."""
    UNKNOWN_USER = "unknown_user"
    TRY_AGAIN = "try_again"
    """Notifications were turned off while the link was being made."""


class NotificationsError(Exception):
    """A settings change that can't be made. The message is for the student."""


@dataclass(frozen=True, slots=True)
class LinkOffer:
    url: str
    """`https://t.me/<bot>?start=<code>`: single use, a secret until used."""
    expires_at: datetime
    relink: bool
    """Notifications were already on: the link only moves them to another chat."""

    def __repr__(self) -> str:
        return f"LinkOffer(expires_at={self.expires_at!r}, relink={self.relink!r})"


@dataclass(frozen=True, slots=True)
class NotificationsView:
    state: NotifyState | None
    link: TelegramLink | None
    settings: NotificationSettings
    """Saved settings, or the defaults a link would save."""
    grade_access: bool


CredentialsGetter = Callable[[], Awaitable[CmsCredentials]]


class TelegramNotifications:
    """Telegram notifications for `web`: only built when `NOTIFICATIONS_ENABLED` is
    on, with the notifier's public key and the bot's username."""

    def __init__(
        self,
        engine: Engine,
        public_key: NotifierPublicKey,
        bot_username: str,
        *,
        site_url: str | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._engine = engine
        self._public_key = public_key
        self.bot_username = bot_username.removeprefix("@")
        self.site_url = site_url
        self._clock = clock

    def __repr__(self) -> str:
        return f"TelegramNotifications(bot={self.bot_username!r})"

    async def start_link(
        self,
        user_id: UUID,
        credentials: CredentialsGetter,
        *,
        fresh_sign_in: bool = False,
    ) -> LinkOffer | LinkRefusal:
        """Turn notifications on (`pending` until Start in Telegram) and return a
        link, or why not. `credentials` is awaited only when a copy is needed.

        `fresh_sign_in`: called right after the password was checked on the
        sign-in page, so `auth_stopped` doesn't block a new link.
        """
        result = await self._try_link(user_id, credentials, fresh_sign_in)
        if result is LinkRefusal.TRY_AGAIN:
            # Turned off between the two reads: once more, now sealing a copy.
            result = await self._try_link(user_id, credentials, fresh_sign_in)
        return result

    async def _try_link(
        self, user_id: UUID, credentials: CredentialsGetter, fresh_sign_in: bool
    ) -> LinkOffer | LinkRefusal:
        state = await asyncio.to_thread(self._state, user_id)
        if state is LinkRefusal.UNKNOWN_USER:
            return state
        if state is NotifyState.AUTH_STOPPED and not fresh_sign_in:
            return LinkRefusal.AUTH_STOPPED
        copy = None
        if state is not NotifyState.ON:
            copy = seal_copy(
                await credentials(), user_id, self._public_key, self._clock()
            )
        code = secrets.token_urlsafe(LINK_CODE_BYTES)
        result = await asyncio.to_thread(
            self._write_link, user_id, copy, link_code_hash(Secret(code)), fresh_sign_in
        )
        if isinstance(result, LinkRefusal):
            return result
        expires_at, relink = result
        logger.info("telegram_link_created", extra={"relink": relink})
        return LinkOffer(
            f"https://t.me/{self.bot_username}?start={code}", expires_at, relink
        )

    async def rearm_offer(
        self, user_id: UUID, credentials: CredentialsGetter
    ) -> NotifierCopy | None:
        """A new copy, sealed now, if signing in would turn notifications back on:
        they are `auth_stopped` and Telegram is still linked (T123, P13 R25). None
        otherwise; `off` and `pending` are never turned back on.

        Nothing is written: `rearm` stores the copy once the student confirms.
        """
        if not await asyncio.to_thread(self._can_rearm, user_id):
            return None
        return seal_copy(await credentials(), user_id, self._public_key, self._clock())

    async def rearm(self, user_id: UUID, copy: NotifierCopy) -> bool:
        """Store `copy` and turn notifications back on, if they are still
        `auth_stopped` with Telegram linked. True if they were turned on."""
        rearmed = await asyncio.to_thread(self._rearm, user_id, copy)
        logger.info("telegram_notifications_rearmed", extra={"rearmed": rearmed})
        return rearmed

    def _can_rearm(self, user_id: UUID) -> bool:
        with self._engine.connect() as connection:
            row = _user_row(connection, user_id, lock=False)
            if row is None or row[0] is not NotifyState.AUTH_STOPPED:
                return False
            return get_telegram_link(connection, user_id) is not None

    def _rearm(self, user_id: UUID, copy: NotifierCopy) -> bool:
        now = self._clock()
        with self._engine.begin() as connection:
            if not rearm_copy(connection, user_id, copy, now):
                return False
            row = _user_row(connection, user_id, lock=False)
            grade_access = row is not None and row[1]
            settings = ensure_notification_settings(
                connection, user_id, grade_access=grade_access, now=now
            )
            # Grade access may have changed with this sign-in (P13 R6).
            sync_schedule(
                connection,
                user_id,
                [
                    c
                    for c in settings.categories
                    if grade_access or c not in GRADE_CATEGORIES
                ],
                now,
            )
        return True

    async def view(self, user_id: UUID) -> NotificationsView | None:
        return await asyncio.to_thread(self._view, user_id)

    async def update_settings(
        self,
        user_id: UUID,
        *,
        categories: Mapping[Category, bool] | None = None,
        quiet_hours: QuietHours | None = None,
    ) -> NotificationsView:
        """Turn categories on or off and change quiet hours. Raises
        `NotificationsError` for a grade category without grade access (P13 R6)."""
        return await asyncio.to_thread(
            self._update, user_id, categories or {}, quiet_hours
        )

    async def turn_off(self, user_id: UUID) -> bool:
        """Delete the copy and turn notifications off; Telegram stays linked. True
        if they were on or waiting for Start."""

        def run() -> bool:
            with self._engine.begin() as connection:
                return stop_notifications(connection, user_id)

        stopped = await asyncio.to_thread(run)
        logger.info("telegram_notifications_off", extra={"had_copy": stopped})
        return stopped

    def _state(self, user_id: UUID) -> NotifyState | None | LinkRefusal:
        with self._engine.connect() as connection:
            locked = _user_row(connection, user_id, lock=False)
        return LinkRefusal.UNKNOWN_USER if locked is None else locked[0]

    def _write_link(
        self,
        user_id: UUID,
        copy: NotifierCopy | None,
        code_hash: bytes,
        fresh_sign_in: bool,
    ) -> tuple[datetime, bool] | LinkRefusal:
        now = self._clock()
        with self._engine.begin() as connection:
            row = _user_row(connection, user_id, lock=True)
            if row is None:
                return LinkRefusal.UNKNOWN_USER
            state = row[0]
            if state is NotifyState.AUTH_STOPPED and not fresh_sign_in:
                return LinkRefusal.AUTH_STOPPED
            relink = state is NotifyState.ON
            if not relink:
                if copy is None:
                    # Turned off since the first read, so no copy was sealed.
                    return LinkRefusal.TRY_AGAIN
                write_pending_copy(connection, user_id, copy)
            expires_at = add_link_code(connection, user_id, code_hash, now)
        return expires_at, relink

    def _view(self, user_id: UUID) -> NotificationsView | None:
        with self._engine.connect() as connection:
            row = _user_row(connection, user_id, lock=False)
            if row is None:
                return None
            state, grade_access = row
            settings = get_notification_settings(connection, user_id)
            link = get_telegram_link(connection, user_id)
        if settings is None:
            settings = NotificationSettings(
                default_categories(grade_access=grade_access)
            )
        return NotificationsView(state, link, settings, grade_access)

    def _update(
        self,
        user_id: UUID,
        categories: Mapping[Category, bool],
        quiet_hours: QuietHours | None,
    ) -> NotificationsView:
        now = self._clock()
        with self._engine.begin() as connection:
            row = _user_row(connection, user_id, lock=True)
            if row is None:
                raise NotificationsError("Your GIU MCP account wasn't found.")
            state, grade_access = row
            wanted_grades = [
                c for c, on in categories.items() if on and c in GRADE_CATEGORIES
            ]
            if wanted_grades and not grade_access:
                raise NotificationsError(
                    "Grade notifications need grade access. Sign in to GIU MCP again "
                    'and tick "Let my assistant read my grades" first.'
                )
            settings = ensure_notification_settings(
                connection, user_id, grade_access=grade_access, now=now
            )
            on = set(settings.categories)
            on |= {c.value for c, wanted in categories.items() if wanted}
            on -= {c.value for c, wanted in categories.items() if not wanted}
            ordered = tuple(c.value for c in Category if c.value in on)
            settings = replace(settings, categories=ordered)
            if quiet_hours == "off":
                settings = replace(settings, quiet_start=None, quiet_end=None)
            elif quiet_hours is not None:
                settings = replace(
                    settings, quiet_start=quiet_hours[0], quiet_end=quiet_hours[1]
                )
            save_notification_settings(connection, user_id, settings, now)
            if state is NotifyState.ON:
                sync_schedule(
                    connection,
                    user_id,
                    [c for c in ordered if grade_access or c not in GRADE_CATEGORIES],
                    now,
                )
            link = get_telegram_link(connection, user_id)
        logger.info("telegram_settings_changed")
        return NotificationsView(state, link, settings, grade_access)


def _user_row(
    connection: Connection, user_id: UUID, *, lock: bool
) -> tuple[NotifyState | None, bool] | None:
    """(`notify_state`, whether the student has grade access), or `None` if the user
    doesn't exist. `lock` locks the row for the transaction."""
    query = select(users.c.notify_state, users.c.grade_access_at).where(
        users.c.id == user_id
    )
    row = connection.execute(query.with_for_update() if lock else query).first()
    if row is None:
        return None
    state = None if row.notify_state is None else NotifyState(row.notify_state)
    return state, row.grade_access_at is not None
