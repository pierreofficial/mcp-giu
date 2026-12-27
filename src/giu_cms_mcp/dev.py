"""Dev mode: `mcp-giu stdio` runs the MCP server over stdio for one account.

The account comes from `GIU_USERNAME` and `GIU_PASSWORD` (P07 R14); there is no
OAuth. The server talks to its client over stdin and stdout only and never
listens on a network port, so it is never exposed on a network. stdout carries
the MCP protocol: everything else, including errors, goes to stderr.

Credentials are never printed. A missing variable is reported by name only, and
when the CMS rejects the account (HTTP 401) the session pool stops sending
requests for it, so dev mode makes at most one failed login attempt per run.

The per-user cache (T041) and the announcement history (T045) work as in hosted
mode, for the one account: their rows are stored under `DEV_CACHE_USER_ID`, and
so are its file access records (T042) and its full-text index (T043).

Grade tools (T093) need `GIU_GRADE_ACCESS=1`: dev mode has no consent page, so
the variable is its grades box, off by default.
"""

import logging
import sys
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from mcp.server.mcpserver import Context

from giu_cms_mcp.ai_apps import ClientName
from giu_cms_mcp.cms.kill_switch import KillSwitch, configure_kill_switch
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import (
    ConfigError,
    Secret,
    Settings,
    load_grade_access,
    load_settings,
)
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.portal.kill_switch import (
    PortalKillSwitch,
    configure_portal_kill_switch,
)
from giu_cms_mcp.server import GiuServer, create_server
from giu_cms_mcp.store.access import FileAccess
from giu_cms_mcp.store.announcements import AnnouncementHistory
from giu_cms_mcp.store.archive_search import ArchiveSearch
from giu_cms_mcp.store.cache import UserCache
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.grade_access import LocalGradeAccess
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import SearchIndex
from giu_cms_mcp.store.sync import SyncStateStore, SyncStore
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.user_context import (
    AccessStore,
    AnnouncementHistoryStore,
    ArchiveSearchStore,
    CacheStore,
    GradeAccessStore,
    SearchStore,
)

logger = logging.getLogger(__name__)

DEV_USER_ID = "dev"
"""The user ID of the one dev-mode account. Not the CMS username, which is never logged."""

DEV_CACHE_USER_ID = UUID("00000000-0000-4000-8000-00000000de00")
"""The `users` row the dev-mode account's cache entries, file access records,
announcement versions and search documents belong to (added on first use)."""


class EnvCredentialSource:
    """The one dev-mode account, from `GIU_USERNAME` and `GIU_PASSWORD`.

    The NT hash is computed once; the password itself is not kept.
    """

    __slots__ = ("_credentials",)

    def __init__(self, username: Secret[str], password: Secret[str]) -> None:
        self._credentials = CmsCredentials(username, nt_hash_from_password(password))

    @classmethod
    def from_settings(cls, settings: Settings) -> "EnvCredentialSource":
        """Raises `ConfigError` naming the missing variables."""
        username, password = settings.dev_credentials()
        return cls(username, password)

    async def credentials(self, user_id: str) -> CmsCredentials:
        if user_id != DEV_USER_ID:
            raise LookupError("Dev mode has one account only.")
        return self._credentials

    async def mark_invalid(self, user_id: str) -> None:
        # Not `cms_auth_rejected`: the client logged that already (T062 counts it).
        logger.error(
            "dev_account_rejected",
            extra={
                "user_id": user_id,
                "detail": "The CMS rejected the account in GIU_USERNAME and "
                "GIU_PASSWORD (HTTP 401). It is not retried: fix the variables, "
                "then restart dev mode.",
            },
        )

    def __repr__(self) -> str:
        return "EnvCredentialSource()"


def _dev_user_id(_: Context[Any, Any]) -> str:
    return DEV_USER_ID


def create_dev_server(
    settings: Settings,
    *,
    pool_factory: Callable[[CredentialSource], SessionPool] = SessionPool,
    file_reader: FileReader | None = None,
    cache: CacheStore | None = None,
    file_access: AccessStore | None = None,
    history: AnnouncementHistoryStore | None = None,
    search_index: SearchStore | None = None,
    sync_state: SyncStore | None = None,
    archive_search: ArchiveSearchStore | None = None,
    grade_access: GradeAccessStore | None = None,
    client_name: ClientName | None = None,
    load_courses: bool = False,
) -> GiuServer:
    """The MCP server with every call running as the one dev-mode account.

    `file_reader` serves `read_file` (T039), `cache` is the per-user cache (T041),
    `file_access` keeps the file access rule (T042), `history` the announcement
    history (T045), `search_index` is the full-text index (T043) and `sync_state`
    keeps where a sync stopped (T049) and `archive_search` searches the student
    archive (T081); `main` passes all seven on the database, and
    `grade_access` from `GIU_GRADE_ACCESS` (T093, off by default). `client_name` is
    for tests of what one AI app gets (T149). `load_courses` loads the files of a course after
    the student opens it (T163).
    Raises `ConfigError` if `GIU_USERNAME` or `GIU_PASSWORD` is missing.
    """
    source = EnvCredentialSource.from_settings(settings)
    return create_server(
        source,
        _dev_user_id,
        pool_factory=pool_factory,
        file_reader=file_reader,
        cache=cache,
        file_access=file_access,
        history=history,
        search_index=search_index,
        sync_state=sync_state,
        archive_search=archive_search,
        grade_access=grade_access,
        client_name=client_name,
        load_courses=load_courses,
    )


def main(environ: Mapping[str, str] | None = None) -> int:
    """`mcp-giu stdio`: serves MCP on stdin and stdout until stdin closes."""
    try:
        settings = load_settings(environ)
        # The engine connects on first use: the first cached read or `read_file`.
        engine = create_engine(settings)
        file_reader = FileReader.create(
            engine, FileStore.from_environ(environ), settings.download_limits
        )
        cache = UserCache(engine, local_user=DEV_CACHE_USER_ID)
        file_access = FileAccess(engine, local_user=DEV_CACHE_USER_ID)
        history = AnnouncementHistory(engine, local_user=DEV_CACHE_USER_ID)
        search_index = SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
        sync_state = SyncStateStore(engine, local_user=DEV_CACHE_USER_ID)
        server = create_dev_server(
            settings,
            file_reader=file_reader,
            cache=cache,
            file_access=file_access,
            history=history,
            search_index=search_index,
            sync_state=sync_state,
            archive_search=ArchiveSearch(engine),
            grade_access=LocalGradeAccess(
                engine,
                local_user=DEV_CACHE_USER_ID,
                on=load_grade_access(environ),
            ),
            load_courses=True,
        )
        kill_switch = KillSwitch.from_settings(settings)
        portal_kill_switch = PortalKillSwitch.from_settings(settings)
    except ConfigError as exc:
        print(f"mcp-giu stdio: {exc}", file=sys.stderr)
        return 1
    # Replaces the handler the SDK installs when the server is created.
    configure_logging("stdio")
    configure_kill_switch(kill_switch)
    configure_portal_kill_switch(portal_kill_switch)
    print(
        "mcp-giu stdio: dev mode, one account from the environment, "
        "MCP on stdin and stdout, no network port.",
        file=sys.stderr,
    )
    server.run("stdio")
    return 0
