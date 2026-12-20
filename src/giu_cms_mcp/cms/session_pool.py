"""One reused CMS session per user, built from a credential source.

A login costs about 2.3 s, so the pool keeps one `CmsClient` per user and reuses
it, for every connection of that user (one shared session per student, T056).
Session expiry needs no separate login step: the CMS answers an expired session
with an NTLM challenge, and the client answers it once from the NT hash it holds
(docs/engineering/cms-reference.md#authentication).

The credential source is asked on every request. In hosted mode that opens the
caller's own vault entry (T056): it checks the connection is still valid,
records that it was used, and returns that connection's credentials, which the
shared client then logs in with if the session has expired.

A 401 left after the handshake means the credentials were rejected. The first
one refuses the user: the pool reports it to the credential source once (hosted
mode marks every connection of the student invalid), raises `CmsAuthError`, and
sends nothing more for that user, from any connection, so a changed password
can't lock the student's account. `reset` lifts the refusal after the student
reconnects with new credentials.

Every request first passes the per-user rate limiter (`rate_limiter.py`).
"""

import asyncio
import hmac
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

import requests

from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.config import Secret

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CmsCredentials:
    """A user's CMS username and NT hash."""

    username: Secret[str]
    nt_hash: Secret[str]

    def same_as(self, other: "CmsCredentials") -> bool:
        """True if both hold the same username and NT hash (constant time)."""
        same_user = hmac.compare_digest(
            self.username.get_secret_value().encode(),
            other.username.get_secret_value().encode(),
        )
        same_hash = hmac.compare_digest(
            self.nt_hash.get_secret_value().lower().encode(),
            other.nt_hash.get_secret_value().lower().encode(),
        )
        return same_user and same_hash


class ReconnectRequired(Exception):
    """The caller's connection has no usable credentials: the student must reconnect.

    Raised by a credential source before anything is sent to the CMS, for example
    when the connection was revoked or its vault entry is gone (T056).
    """

    def __init__(self) -> None:
        super().__init__("The connection has no usable credentials; reconnect.")


class CredentialSource(Protocol):
    """Where the pool gets a user's CMS credentials.

    Dev mode reads environment variables (T011); hosted mode opens the vault
    entry of the calling connection (T056).
    """

    async def credentials(self, user_id: str) -> CmsCredentials:
        """The CMS credentials of `user_id`, asked for on every request.

        Raises `CmsAuthError` if they are known to be rejected and
        `ReconnectRequired` if there are none; the pool sends nothing then.
        """
        ...

    async def mark_invalid(self, user_id: str) -> None:
        """The CMS rejected the credentials of `user_id` (HTTP 401)."""
        ...


def _default_client(credentials: CmsCredentials) -> CmsClient:
    return CmsClient(credentials.username, credentials.nt_hash)


@dataclass
class _Session:
    client: CmsClient
    credentials: CmsCredentials


class SessionPool:
    """Keeps one `CmsClient` per user and sends each user's requests through it."""

    def __init__(
        self,
        source: CredentialSource,
        *,
        client_factory: Callable[[CmsCredentials], CmsClient] = _default_client,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._source = source
        self._client_factory = client_factory
        self._rate_limiter = rate_limiter or RateLimiter()
        self._sessions: dict[str, _Session] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._refused: set[str] = set()

    async def session(self, user_id: str) -> CmsClient:
        """The user's CMS session, logged in with the caller's credentials when needed.

        Asks the credential source for the caller's credentials, creates the
        user's client on first use, and otherwise points the shared client at
        those credentials, so the next login after an expiry uses them.

        Raises `CmsAuthError` once the CMS has rejected the user's credentials,
        and whatever the credential source raises; nothing is sent then.
        """
        if user_id in self._refused:
            raise CmsAuthError()
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            if user_id in self._refused:
                raise CmsAuthError()
            credentials = await self._source.credentials(user_id)
            if user_id in self._refused:
                raise CmsAuthError()
            session = self._sessions.get(user_id)
            if session is None:
                session = _Session(self._client_factory(credentials), credentials)
                self._sessions[user_id] = session
            elif not session.credentials.same_as(credentials):
                await asyncio.to_thread(
                    session.client.use_credentials,
                    credentials.username,
                    credentials.nt_hash,
                )
                session.credentials = credentials
            return session.client

    async def get(
        self,
        user_id: str,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
    ) -> requests.Response:
        """GET `path` on the CMS with the user's session.

        Raises `CmsAuthError` on a 401, and for every later call of the user
        without sending anything until `reset`. Raises `RateLimitedError`
        without sending anything when the user is over the per-user rate limit,
        and `NotFound` when the CMS answers with its error page. With `stream`, the caller reads the body
        and closes the response (`CmsClient.get`).
        """
        client = await self.session(user_id)
        self._rate_limiter.acquire(user_id)
        try:
            return await client.aget(
                path, allow_redirects=allow_redirects, stream=stream
            )
        except CmsAuthError:
            await self._refuse(user_id, client)
            raise

    async def post(
        self, user_id: str, path: str, json_body: Mapping[str, object]
    ) -> requests.Response:
        """POST `json_body` as JSON to `path` with the user's session.

        Only the group chat's read PageMethods pass the allow-list (D08). The
        rate limit, 401 handling and errors are those of `get`.
        """
        client = await self.session(user_id)
        self._rate_limiter.acquire(user_id)
        try:
            return await client.apost(path, json_body)
        except CmsAuthError:
            await self._refuse(user_id, client)
            raise

    def available_requests(self, user_id: str) -> int:
        """How many CMS requests the user's rate limit allows now (none used up)."""
        return self._rate_limiter.available(user_id)

    async def _refuse(self, user_id: str, client: CmsClient) -> None:
        # Check and set with no await in between: concurrent 401s of one user
        # report it once. A client dropped by `reset` meanwhile belongs to the
        # old credentials: its 401 must not refuse the reconnected user.
        session = self._sessions.get(user_id)
        if user_id in self._refused or session is None or session.client is not client:
            return
        self._refused.add(user_id)
        del self._sessions[user_id]
        try:
            await self._source.mark_invalid(user_id)
        except Exception as exc:  # noqa: BLE001 - the caller still gets CmsAuthError
            # The user stays refused in this process either way.
            logger.error("mark_invalid_failed", extra={"error": type(exc).__name__})
        await asyncio.to_thread(client.close)

    async def reset(self, user_id: str) -> None:
        """Forget the user's session and refusal: they reconnected with new credentials.

        The next request logs in again with the caller's credentials.
        """
        self._refused.discard(user_id)
        session = self._sessions.pop(user_id, None)
        if session is not None:
            await asyncio.to_thread(session.client.close)

    def close(self) -> None:
        """Close every session. Refused users stay refused."""
        for session in self._sessions.values():
            session.client.close()
        self._sessions.clear()
        self._locks.clear()

    def __repr__(self) -> str:
        return f"SessionPool(sessions={len(self._sessions)})"
