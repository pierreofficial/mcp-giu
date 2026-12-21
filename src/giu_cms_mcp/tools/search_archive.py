"""`search_archive` (P09 R6-R9, T081).

Searches the student archive (M9, D13): past exams, quizzes and other files the
owner imported, shared by every student. Page text is matched with full-text
search (`simple` configuration, as `search`), leaving out archive files that
duplicate a CMS file (T080). `search` stays CMS-only (T081 Q3): archive hits are
never mixed with CMS hits.

A student only finds archive files of courses on their CMS course list, in any
season (dropped courses left out, as in `resolve_course`), and the thesis and
internship material every connected student may see (T081 Q1,
`visible_archive_scope`). With a `course`, it is resolved like `get_course`
(T019); an ambiguous name lists the candidates. The archive entries kept are
those whose mapped course code (T076 Q1) is that course's code (T081 Q4).

Hits are ranked best first and come 10 per page (`HITS_PER_PAGE`), from `offset`;
the footer gives the copy-ready call for the next page (T081 Q2). Each hit shows
the file, course, kind, year or semester, page, a snippet, its `archiveId` (the
`archive_entries` id the reading tools take, T082 Q1) and the label "student
archive, may be outdated" (docs/engineering/design-system.md#student-archive-hits).
"""

import asyncio
from typing import Any

from mcp.server.mcpserver import Context

from giu_cms_mcp.archive.mapping import SEMESTER_UNKNOWN
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.archive import ARCHIVE_KINDS, COURSELESS_KINDS, ArchiveKind
from giu_cms_mcp.store.archive_search import ArchiveHit, ArchiveResults, ArchiveScope
from giu_cms_mcp.tools.annotations import READ_ONLY_LOCAL
from giu_cms_mcp.tools.course_arg import (
    ResolvedCourse,
    read_all_courses,
    resolve_course,
)
from giu_cms_mcp.tools.courses import course_name
from giu_cms_mcp.tools.output import (
    Argument,
    Markdown,
    chunk_footer,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    tool_call,
    tool_error,
)
from giu_cms_mcp.tools.search import check_offset, query_text, snippet_markdown
from giu_cms_mcp.user_context import UserContext

ARCHIVE_LABEL = "student archive, may be outdated"
_DOT = " \N{MIDDLE DOT} "
_DASH = " \N{EM DASH} "


def register(server: GiuServer) -> None:
    """Add the search_archive tool to `server`."""

    @server.tool(annotations=READ_ONLY_LOCAL)
    async def search_archive(
        ctx: Context[ServerState, Any],
        query: str,
        course: str | int | None = None,
        kind: str | None = None,
        offset: int = 0,
    ) -> str:
        """Search the student archive: past exams, quizzes, notes, course
        material, theses and internship reports that students shared, best
        matches first. The archive may be outdated: prefer the CMS (search,
        get_course, read_file) and use the archive mainly for past exams and
        quizzes, or when the CMS has nothing on the topic. Archive hits are
        never in search results, only here.

        `query` is words to find, in any letter case; "quoted words" must
        appear together, `or` between words finds either, and -word leaves
        out hits with that word. Words are matched exactly (no stemming).
        `course` (optional) keeps one course's archive files, from any year:
        a course code ("CSEN 401"), part of its name or its courseId (if
        several courses match, the reply lists them: ask the student which
        one, then call again with its courseId). `kind` (optional) keeps one
        kind: exam, quiz, notes, course_material, thesis or internship.

        Only the archive files of the student's own CMS courses (any season)
        are searched, plus thesis and internship material. Each hit shows the
        file, course, kind, year or semester, page or slide, a snippet with
        the matching words in bold, its archiveId, and the label "student
        archive, may be outdated": tell the student it may be outdated. To
        read more of a hit's file, call read_file or view_page with its
        archiveId.

        10 hits are shown, skipping the first `offset`. When more match, the
        last line gives the exact call for the next ones; copy it as is.
        """
        text = query_text(query)
        wanted = _kind(kind)
        check_offset(offset)
        if course is not None and wanted in COURSELESS_KINDS:
            raise tool_error(
                "not_found",
                f"{wanted} material belongs to no course: call again without course.",
            )
        store = ctx.request_context.lifespan_context.archive_search
        if store is None:
            raise tool_error(
                "unsupported",
                "The student archive is not available: this server has no database.",
            )
        user = user_context(ctx)
        resolved = None
        if course is None:
            scope = await visible_archive_scope(user)
        else:
            resolved = await resolve_course(user, course)
            scope = ArchiveScope(
                course_codes=frozenset({resolved.course.code}), courseless=False
            )
        results = await asyncio.to_thread(
            store.search, text, scope, kind=wanted, offset=offset
        )
        return format_archive_results(
            text, results, course=resolved, kind=wanted, offset=offset
        )


async def visible_archive_scope(user: UserContext) -> ArchiveScope:
    """What `user` may find in the archive (T081 Q1): the archive files of every
    course on their CMS course list, in any season, except dropped ones, and the
    thesis and internship material. Reads the all-courses page (cached)."""
    seasons = await read_all_courses(user)
    codes = frozenset(
        found.code
        for season in seasons.value
        for found in season.courses
        if found.active
    )
    return ArchiveScope(course_codes=codes, courseless=True)


def _kind(value: str | None) -> ArchiveKind | None:
    if value is None:
        return None
    if isinstance(value, str):
        key = "_".join(value.replace("-", " ").split()).casefold()
        for kind in ARCHIVE_KINDS:
            if kind == key:
                return kind
    shown = ", ".join(ARCHIVE_KINDS)
    raise tool_error("not_found", f"kind must be one of: {shown}.")


def format_archive_results(
    query: str,
    results: ArchiveResults,
    *,
    course: ResolvedCourse | None = None,
    kind: ArchiveKind | None = None,
    offset: int = 0,
) -> str:
    """One page of archive `results` with the scope line and footer; see
    `search_archive`."""
    title = heading(Markdown(f"Student archive results for {code(query)}"))
    filters: list[str] = []
    if course is not None:
        found = course.course
        filters.append(
            f"Only course {course_name(found)} "
            f"({inline_id('courseId', found.course_id)}), any year"
        )
    if kind is not None:
        filters.append(f"only {_kind_name(kind)} files")
    joined = "; ".join(filters)
    filter_line = f"_{joined[:1].upper()}{joined[1:]}._" if filters else ""
    scope = _scope_line(course)
    total = results.total
    if total == 0:
        return compose(title, filter_line, scope, _no_hits(course, kind))
    if not results.hits:
        raise tool_error(
            "not_found",
            f"offset {offset} is past the end: {total} "
            f"hit{'' if total == 1 else 's'} match. Call "
            f"{code(tool_call('search_archive', **_arguments(query, course, kind, 0)))}"
            " to start from the best.",
        )
    last = offset + len(results.hits)
    next_call = None
    if last < total:
        next_call = tool_call("search_archive", **_arguments(query, course, kind, last))
    footer = chunk_footer(
        unit="hits",
        first=offset + 1,
        last=last,
        total=total,
        next_call=next_call,
        end="End of results.",
    )
    hits = "\n".join(_hit(hit) for hit in results.hits)
    return compose(title, filter_line, scope, hits, footer=footer)


def _hit(hit: ArchiveHit) -> str:
    """One hit as a list item: design-system.md#student-archive-hits."""
    name = hit.rel_path.rsplit("/", 1)[-1]
    parts: list[str] = [f"**{escape_markdown(name)}**"]
    if hit.inner_path:
        parts.append(inline_id("inner_path", hit.inner_path))
    if hit.course_code is not None:
        parts.append(escape_markdown(hit.course_code))
    parts.append(_kind_name(hit.kind))
    parts.append(escape_markdown(hit.semester or SEMESTER_UNKNOWN))
    unit = "slide" if _is_slides(hit.inner_path or name) else "page"
    parts.append(f"{unit} {hit.page_no}")
    line = (
        f"- {_DOT.join(parts)}{_DASH}_{ARCHIVE_LABEL}_{_DASH}"
        f"{inline_id('archiveId', hit.entry_id)}"
    )
    snippet = snippet_markdown(hit.snippet)
    return f"{line}\n  > {snippet}" if snippet else line


def _kind_name(kind: ArchiveKind) -> str:
    return kind.replace("_", " ")


def _is_slides(name: str) -> bool:
    return name.lower().endswith(".pptx")


def _scope_line(course: ResolvedCourse | None) -> str:
    label = f'Every hit is labelled "{ARCHIVE_LABEL}": prefer the CMS.'
    if course is not None:
        return f"_Searched the student archive for this course. {label}_"
    return (
        "_Searched the student archive for your CMS courses (any season) and "
        f"thesis and internship material. {label}_"
    )


def _no_hits(course: ResolvedCourse | None, kind: ArchiveKind | None) -> str:
    where = " for this course" if course is not None else ""
    what = f" {_kind_name(kind)}" if kind is not None else ""
    return (
        f"No{what} results in the student archive{where}. Try other words or other "
        "forms of a word (matching is exact), or search the CMS with "
        f"{code('search')}."
    )


def _arguments(
    query: str, course: ResolvedCourse | None, kind: ArchiveKind | None, offset: int
) -> dict[str, Argument]:
    arguments: dict[str, Argument] = {"query": query}
    if course is not None:
        arguments["course"] = course.course.course_id
    if kind is not None:
        arguments["kind"] = kind
    if offset:
        arguments["offset"] = offset
    return arguments
