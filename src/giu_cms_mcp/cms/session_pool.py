"""One reused CMS session per user, built from a credential source.

A login costs about 2.3 s, so the pool keeps each user's `CmsClient` and reuses
it. Session expiry needs no separate login step: the CMS answers an expired
session with an NTLM challenge, and the client answers it once from the NT hash
it was built with (docs/engineering/cms-reference.md#authentication). A 401
left after that handshake means the credentials were rejected: the pool reports
it to the credential source once, raises `CmsAuthError`, and never logs in
again for that user, so a changed password can't lock the student's account.
Letting a user back in after they reconnect with new credentials is part of
hosted mode (T056).

Every request first passes the per-user rate limiter (`rate_limiter.py`).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import requests

from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.config import Secret


@dataclass(frozen=True)
class CmsCredentials:
    """A user's CMS username and NT hash."""

    username: Secret[str]
    nt_hash: Secret[str]


class CredentialSource(Protocol):
    """Where the pool gets a user's CMS credentials.

    Dev mode reads environment variables (T011); hosted mode reads the vault
    (T056).
    """

    async def credentials(self, user_id: str) -> CmsCredentials:
        """The CMS credentials of `user_id`."""
        ...

    async def mark_invalid(self, user_id: str) -> None:
        """The CMS rejected the credentials of `user_id` (HTTP 401)."""
        ...


def _default_client(credentials: CmsCredentials) -> CmsClient:
    return CmsClient(credentials.username, credentials.nt_hash)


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
        self._clients: dict[str, CmsClient] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._reported: set[str] = set()

    async def session(self, user_id: str) -> CmsClient:
        """The user's CMS session, created from the credential source on first use.

        Raises `CmsAuthError` once the CMS has rejected the user's credentials.
        """
        if user_id in self._reported:
            raise CmsAuthError()
        client = self._clients.get(user_id)
        if client is not None:
            return client
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            client = self._clients.get(user_id)
            if client is None:
                credentials = await self._source.credentials(user_id)
                client = self._client_factory(credentials)
                self._clients[user_id] = client
            return client

    async def get(
        self,
        user_id: str,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
    ) -> requests.Response:
        """GET `path` on the CMS with the user's session.

        Raises `CmsAuthError` on a 401, and for every later call without
        sending anything. Raises `RateLimitedError` without sending anything
        when the user is over the per-user rate limit, and `NotFound` when the
        CMS answers with its error page. With `stream`, the caller reads the body
        and closes the response (`CmsClient.get`).
        """
        client = await self.session(user_id)
        self._rate_limiter.acquire(user_id)
        try:
            return await client.aget(
                path, allow_redirects=allow_redirects, stream=stream
            )
        except CmsAuthError:
            if user_id not in self._reported:
                self._reported.add(user_id)
                await self._source.mark_invalid(user_id)
            raise

    def close(self) -> None:
        """Close every session."""
        for client in self._clients.values():
            client.close()
        self._clients.clear()
        self._locks.clear()

    def __repr__(self) -> str:
        return f"SessionPool(sessions={len(self._clients)})"
