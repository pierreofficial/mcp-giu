"""The file access rule on Postgres (T042, D06): course page fetches record their
file links per student, and `read_file` reads a shared file only for a student
with a record."""

import secrets
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fake_cms import FakeCms
from file_reading import COURSE, PDF_URL, PPTX_URL, ZIP_URL, FakeClock, reader, serve
from generated_files import FakePage, make_pdf
from sqlalchemy import Engine, delete, insert, select, text
from tool_harness import CMS, MemoryCache, call, dev_server, page_requests
from tool_harness import text as result_text

from giu_cms_mcp.dev import DEV_CACHE_USER_ID
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH
from giu_cms_mcp.store.access import FileAccess, FileLink, file_access
from giu_cms_mcp.store.cache import DEV_USERNAME_KEY, delete_expired_entries
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.vault import users
from giu_cms_mcp.store.volume import FileStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
LINK = FileLink(
    url=PDF_URL, content_id=5001, course_id=2617, season_id=70, week_label="2026-11-30"
)


class Now:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class NeverRecords(FileAccess):
    """A student whose course page fetches were never recorded."""

    def record(self, user_id: str, links: Sequence[FileLink]) -> None:
        pass


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def add_user(engine: Engine) -> str:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
    return str(user_id)


def access_rows(engine: Engine, user_id: UUID) -> list[dict[str, object]]:
    with engine.connect() as connection:
        rows = connection.execute(
            select(file_access)
            .where(file_access.c.user_id == user_id)
            .order_by(file_access.c.file_url)
        )
        return [dict(row._mapping) for row in rows]


def test_a_recorded_link_is_readable_by_that_student_only(engine: Engine) -> None:
    access = FileAccess(engine, clock=Now(T0))
    a, b = add_user(engine), add_user(engine)

    access.record(a, [LINK])

    assert access.has_access(a, PDF_URL)
    assert not access.has_access(b, PDF_URL)
    assert not access.has_access(a, ZIP_URL)


def test_seeing_a_link_again_keeps_first_seen_and_updates_the_rest(
    engine: Engine,
) -> None:
    clock = Now(T0)
    access = FileAccess(engine, clock=clock)
    user = add_user(engine)
    access.record(user, [LINK])

    clock.now = T0 + timedelta(days=40)
    moved = FileLink(PDF_URL, 6001, 2701, 71, "2027-02-01")
    access.record(user, [moved])

    assert access_rows(engine, UUID(user)) == [
        {
            "user_id": UUID(user),
            "file_url": PDF_URL,
            "content_id": 6001,
            "course_id": 2701,
            "season_id": 71,
            "week_label": "2027-02-01",
            "first_seen_at": T0,
            "last_seen_at": T0 + timedelta(days=40),
        }
    ]


def test_records_never_expire_and_go_with_the_student(engine: Engine) -> None:
    access = FileAccess(engine, clock=Now(T0))
    user = add_user(engine)
    access.record(user, [LINK])

    delete_expired_entries(engine, T0 + timedelta(days=3650))
    kept = access.has_access(user, PDF_URL)
    with engine.begin() as connection:
        connection.execute(delete(users).where(users.c.id == UUID(user)))

    assert kept
    assert access_rows(engine, UUID(user)) == []


def test_dev_mode_records_under_its_local_user_and_adds_its_row(
    engine: Engine,
) -> None:
    dev_user = uuid4()
    access = FileAccess(engine, clock=Now(T0), local_user=dev_user)

    access.record("dev", [LINK])

    with engine.connect() as connection:
        key = connection.execute(
            select(users.c.username_key).where(users.c.id == dev_user)
        ).scalar_one()
    assert key == DEV_USERNAME_KEY
    assert access.has_access("dev", PDF_URL)
    assert [row["file_url"] for row in access_rows(engine, dev_user)] == [PDF_URL]


def test_readable_by_keeps_only_the_files_the_student_may_read(
    engine: Engine,
) -> None:
    access = FileAccess(engine, clock=Now(T0))
    a, b = add_user(engine), add_user(engine)
    with engine.begin() as connection:
        for url in (PDF_URL, ZIP_URL):
            connection.execute(
                insert(files).values(
                    url=url,
                    ext=url.rsplit(".", 1)[-1],
                    size_bytes=9,
                    sha256=secrets.token_hex(32),
                    status="ready",
                    original_path=f"originals/{secrets.token_hex(4)}",
                    source="cms",
                )
            )
    access.record(a, [LINK])

    def readable(user_id: str) -> list[str]:
        with engine.connect() as connection:
            return list(
                connection.execute(
                    select(files.c.url).where(access.readable_by(user_id))
                ).scalars()
            )

    assert readable(a) == [PDF_URL]
    assert readable(b) == []


def test_get_course_records_every_file_link_on_the_page(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})
    clock = FakeClock(engine, store)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))

    result = call(server, "get_course", **COURSE)

    assert not result.is_error, result_text(result)
    rows = access_rows(engine, DEV_CACHE_USER_ID)
    assert [
        (
            r["file_url"],
            r["content_id"],
            r["course_id"],
            r["season_id"],
            r["week_label"],
        )
        for r in rows
    ] == [
        (PPTX_URL, 4990, 2617, 70, "2026-11-23"),
        (PDF_URL, 5001, 2617, 70, "2026-11-30"),
        (ZIP_URL, 5002, 2617, 70, "2026-11-30"),
    ]


def test_a_stored_file_is_not_found_for_a_student_without_a_record(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake private lecture")])})
    clock = FakeClock(engine, store)
    first = call(
        dev_server(fake_cms, file_reader=reader(engine, store, clock)),
        "read_file",
        contentId=5001,
        **COURSE,
    )
    assert "Fake private lecture" in result_text(first)
    other = NeverRecords(engine, local_user=uuid4())
    downloads = page_requests(fake_cms).count(f"{CMS}{PDF_URL}")

    server = dev_server(
        fake_cms, file_reader=reader(engine, store, clock), file_access=other
    )
    by_id = call(server, "read_file", contentId=5001, **COURSE)
    by_link = call(server, "view_page", url=PDF_URL, page=1)

    assert by_id.is_error and by_link.is_error
    assert "**Error `not_found`:** Content 5001 is not on the course page" in (
        result_text(by_id)
    )
    assert "**Error `not_found`:** That file link is not on" in result_text(by_link)
    assert "Fake private lecture" not in result_text(by_id)
    assert page_requests(fake_cms).count(f"{CMS}{PDF_URL}") == downloads


def test_a_course_page_cached_before_its_record_is_read_again_once(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    """A page cached before T042 has no records: one fresh read records them."""
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake lecture one")])})
    clock = FakeClock(engine, store)
    cache = MemoryCache()
    before = NeverRecords(engine, local_user=DEV_CACHE_USER_ID)
    call(
        dev_server(
            fake_cms,
            file_reader=reader(engine, store, clock),
            cache=cache,
            file_access=before,
        ),
        "get_course",
        **COURSE,
    )
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock), cache=cache)

    first = call(server, "read_file", contentId=5001, **COURSE)
    second = call(server, "read_file", contentId=5001, **COURSE)

    assert "Fake lecture one" in result_text(first)
    assert "Fake lecture one" in result_text(second)
    course_reads = [u for u in page_requests(fake_cms) if COURSE_PAGE_PATH in u]
    assert len(course_reads) == 2
