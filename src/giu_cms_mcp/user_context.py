"""`UserContext`: who is calling, and their CMS session.

Every tool call runs as the calling student. A tool receives a `UserContext`
and never takes a user ID as an argument (docs/engineering/security.md#isolation).
Dev mode (T011) and hosted mode (T056) build it the same way; only the
credential source behind the session pool differs.
"""

from collections.abc import Mapping

import requests

from giu_cms_mcp.cms.session_pool import SessionPool


class UserContext:
    """The calling user and access to their CMS session."""

    __slots__ = ("_pool", "_user_id")

    def __init__(self, user_id: str, pool: SessionPool) -> None:
        self._user_id = user_id
        self._pool = pool

    @property
    def user_id(self) -> str:
        return self._user_id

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
