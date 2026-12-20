"""`UserContext`: who is calling, and their CMS session.

Every tool call runs as the calling student. A tool receives a `UserContext`
and never takes a user ID as an argument (docs/engineering/security.md#isolation).
Dev mode (T011) and hosted mode (T056) build it the same way; only the
credential source behind the session pool differs.

`cached` reads through the caller's per-user cache (T041): every entry is keyed by
this user's ID, and `refresh` (a tool's `refresh: true`) skips every cached read
in the call and stores the fresh results.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

import requests
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.cms.session_pool import SessionPool
from giu_cms_mcp.store.cache import CacheEntry, Json

logger = logging.getLogger(__name__)


class CacheStore(Protocol):
    """Where `UserContext.cached` keeps entries: `store.cache.UserCache` on Postgres,
    or a fake in tests. Synchronous; called in a worker thread."""

    def get(self, user_id: str, key: str) -> CacheEntry | None: ...

    def put(self, user_id: str, key: str, payload: Json, ttl: timedelta) -> None: ...


@dataclass(frozen=True)
class Cached[T]:
    """A value from `UserContext.cached`."""

    value: T
    age: timedelta | None
    """How long ago the cached copy was fetched, or `None` if it was read from the
    CMS in this call. For `tools.output.compose(cached_age=...)`."""


class UserContext:
    """The calling user, access to their CMS session and their per-user cache."""

    __slots__ = ("_cache", "_pool", "_refresh", "_user_id")

    def __init__(
        self,
        user_id: str,
        pool: SessionPool,
        *,
        cache: CacheStore | None = None,
        refresh: bool = False,
    ) -> None:
        self._user_id = user_id
        self._pool = pool
        self._cache = cache
        self._refresh = refresh

    @property
    def user_id(self) -> str:
        return self._user_id

    def refreshing(self) -> "UserContext":
        """This user with `refresh` on: for a lookup that missed on cached data
        and is worth one fresh read."""
        return UserContext(self._user_id, self._pool, cache=self._cache, refresh=True)

    async def cached[T](
        self,
        key: str,
        ttl: timedelta,
        adapter: TypeAdapter[T],
        read: Callable[[], Awaitable[T]],
    ) -> Cached[T]:
        """This user's cached value for `key`, or `read()` stored for `ttl`.

        `adapter` turns the parsed value into JSON and back. Without a cache, or with
        `refresh`, `read()` always runs (and, with a cache, its result is stored). A
        cache that can't be reached, or an entry that no longer fits `adapter`, counts
        as a miss: the tool still answers from the CMS. Errors from `read()` pass
        through and nothing is stored.
        """
        cache = self._cache
        if cache is not None and not self._refresh:
            entry = await self._cache_get(cache, key)
            if entry is not None:
                try:
                    return Cached(adapter.validate_python(entry.payload), entry.age)
                except ValidationError:
                    logger.warning(
                        "cache_entry_unreadable", extra={"key_kind": _kind(key)}
                    )
        value = await read()
        if cache is not None:
            payload: Json = adapter.dump_python(value, mode="json")
            try:
                await asyncio.to_thread(cache.put, self._user_id, key, payload, ttl)
            except SQLAlchemyError as error:
                logger.warning(
                    "cache_unavailable", extra={"error_type": type(error).__name__}
                )
        return Cached(value, None)

    async def _cache_get(self, cache: CacheStore, key: str) -> CacheEntry | None:
        try:
            return await asyncio.to_thread(cache.get, self._user_id, key)
        except SQLAlchemyError as error:
            logger.warning(
                "cache_unavailable", extra={"error_type": type(error).__name__}
            )
            return None

    async def cms_get(
        self, path: str, *, allow_redirects: bool = True, stream: bool = False
    ) -> requests.Response:
        """GET `path` on the CMS with this user's session.

        Raises `CmsAuthError` when the CMS rejects the user's credentials,
        `RateLimitedError` when the user is over the per-user rate limit,
        `CmsPausedError` while the kill switch is on, and `NotFound` when the
        page doesn't exist (the CMS's error page). With
        `stream` (file downloads), the caller reads the body and closes the response.
        """
        return await self._pool.get(
            self._user_id, path, allow_redirects=allow_redirects, stream=stream
        )

    async def cms_post(
        self, path: str, json_body: Mapping[str, object]
    ) -> requests.Response:
        """POST `json_body` as JSON to `path` with this user's session.

        Only the group chat's read PageMethods pass the allow-list (D08). Raises
        like `cms_get`.
        """
        return await self._pool.post(self._user_id, path, json_body)

    def __repr__(self) -> str:
        return f"UserContext(user_id={self._user_id!r})"


def _kind(key: str) -> str:
    """The key without its IDs (`course:2617:70` -> `course`), safe to log."""
    return key.partition(":")[0]
