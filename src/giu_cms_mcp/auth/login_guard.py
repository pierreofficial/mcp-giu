"""One NTLM login at a time per student, never after a 401 (T122, D18 decision 2.4).

`web` and the notifier both log in to the CMS and the portal with the student's
NT hash. GIU's lockout threshold is unknown, so once a system has refused the
password (a 401 since the last sign-in), neither process may send it there again.

A `LoginGuard` is the `LoginGate` of one student's client. For every NTLM
handshake, in one transaction:

1. take the per-student login lock (`lock_student_login`, a transaction advisory
   lock shared by both processes and both systems);
2. read the auth flags; if the system refused the password (or the caller's
   policy says no), don't send anything;
3. run the handshake;
4. record the result: a 401 calls `on_refused` (`refuse_login`: the flags, the
   copy, `auth_stopped`, and D04 for the CMS); any other answer records
   `last_auth_ok_at`.

So when both processes start a login for the same student at the same moment,
the second waits for the first, then sees its 401 and sends nothing. A network
error rolls the transaction back: nothing is recorded.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import requests
from sqlalchemy import Connection, Engine

from giu_cms_mcp.auth.notifier_vault import refuse_login
from giu_cms_mcp.store.notifications import (
    AuthHealth,
    Upstream,
    get_auth_health,
    lock_student_login,
    record_auth_ok,
)

logger = logging.getLogger(__name__)

LoginPolicy = Callable[[AuthHealth, Upstream], bool]
OnRefused = Callable[[Connection, UUID, Upstream, datetime], object]


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def may_log_in(health: AuthHealth, upstream: Upstream) -> bool:
    """`web`'s policy: only the system's 401 flag."""
    return health.may_log_in(upstream)


class LoginGuard:
    """The `LoginGate` for one student's client of one system."""

    def __init__(
        self,
        engine: Engine,
        user_id: UUID,
        upstream: Upstream,
        *,
        policy: LoginPolicy = may_log_in,
        on_refused: OnRefused = refuse_login,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._engine = engine
        self._user_id = user_id
        self._upstream = upstream
        self._policy = policy
        self._on_refused = on_refused
        self._now = now
        self.attempts = 0
        """Handshakes that sent the credentials."""
        self.refused = False
        """True once a handshake got a 401 (and `on_refused` ran)."""
        self.blocked = False
        """True once a handshake wasn't sent because of the flags or the policy."""

    def run(
        self, handshake: Callable[[], requests.Response]
    ) -> requests.Response | None:
        with self._engine.begin() as connection:
            lock_student_login(connection, self._user_id)
            health = get_auth_health(connection, self._user_id)
            if health is None or not self._policy(health, self._upstream):
                self.blocked = True
                return None
            self.attempts += 1
            response = handshake()
            refused = response.status_code == 401
            if refused:
                self.refused = True
                self._on_refused(connection, self._user_id, self._upstream, self._now())
            elif response.status_code < 400:
                record_auth_ok(connection, self._user_id, self._now())
        if refused:
            # Logged once the refusal is committed.
            logger.warning(
                "student_login_refused", extra={"upstream": str(self._upstream)}
            )
        return response
