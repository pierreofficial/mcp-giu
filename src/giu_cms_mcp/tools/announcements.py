"""`get_announcements` (P03 R1, R2): course announcements, as-is, as Markdown.

With no `course`, it reads the all-courses page once, then each course page
of the current season (or of `season`) one after another, so one call costs
one request per course plus one, within the per-user rate limit. Dropped
courses are left out, since the CMS doesn't open their pages. A course whose
page can't be read gets its error under its heading and the others are still
returned; only a rejected password, or every course failing, fails the call.

With a `course`, it resolves it like `get_course` and reads that page only.

Pages come from the per-user cache like `get_course`'s (T041): a result with any
cached page ends with the oldest cached page's age, and `refresh: true` reads
every page again.

Change tracking (T045, D10): each course's section starts with what changed in
its announcements since the student last looked, one dated diff per stored
version, from the history kept when the student's own requests fetched the page.
The first time, tracking starts now and there is nothing to compare with. Showing
the changes marks them as seen.
"""

from collections.abc import Sequence
from datetime import UTC, timedelta
from typing import Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.parsers.all_courses import Season
from giu_cms_mcp.parsers.announcements import announcements_markdown
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.announcements import SinceLastLooked
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import (
    SEE_COURSES,
    ResolvedCourse,
    read_all_courses,
    resolve_course,
    season_title,
)
from giu_cms_mcp.tools.courses import course_name, course_not_found, read_course_page
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_errors,
    cms_tool_error,
    compose,
    heading,
    inline_id,
    oldest,
    tool_error,
)
from giu_cms_mcp.user_context import UserContext


def register(server: GiuServer) -> None:
    """Add the announcements tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_announcements(
        ctx: Context[ServerState, Any],
        course: str | int | None = None,
        season: str | int | None = None,
        refresh: bool = False,
    ) -> str:
        """Read the announcements section of every current course, or of one course.

        Leave `course` out to get every course of the current season in one
        call, each under its own heading with its courseId; dropped courses
        are left out. With `course` left out, `season` is "current" (default)
        or a seasonId such as 70 for every course of that season.

        `course` is a course code ("CSEN 401"), part of its name
        ("programming") or its courseId (2617); then only that course is
        read. With a course, `season` is a seasonId or "current"; leave it out
        to use the latest season with that course. If several courses match,
        the reply lists them: ask the student which one, then call again with
        its courseId and seasonId.

        Each section is the course's announcements block as staff wrote it,
        converted to Markdown as-is (headings, lists, links and tables kept),
        or "No announcements." when it is empty. Read it for quiz dates,
        deadlines, office hours and links. If one course's page can't be
        read, its section holds the error and the other courses are still
        shown. Course pages are cached like get_course's; a cached result
        says how old it is, and refresh: true reads the CMS again.

        Each section first says what changed in the announcements since the
        student last looked (dated, one line per change, table changes per
        row), or that nothing changed. Tracking starts the first time the
        student reads a course, so there is nothing to compare with then.
        """
        user = user_context(ctx, refresh=refresh)
        if course is None:
            wanted = _season(season)
            seasons = await read_all_courses(user)
            try:
                picked = _pick(seasons.value, wanted)
            except ToolError:
                if seasons.age is None:
                    raise
                seasons = await read_all_courses(user.refreshing())
                picked = _pick(seasons.value, wanted)
            return await _all_announcements(user, picked)

        resolved = await resolve_course(user, course, season)
        with cms_errors(course_not_found(resolved.course, resolved.season)):
            page = await read_course_page(user, resolved.course, resolved.season)
        changes = await user.announcement_changes(
            resolved.course.course_id, resolved.season.season_id
        )
        return format_course_announcements(
            resolved,
            announcements_markdown(page.value.announcements_html, min_level=3),
            changes=changes,
            cached_age=page.age,
        )


def _season(value: str | int | None) -> int | Literal["current"]:
    """`"current"` or a seasonId, from `season` when no course is given."""
    if value is None:
        return "current"
    if isinstance(value, str):
        word = value.strip().casefold()
        if word == "current":
            return "current"
        if word.isascii() and word.isdigit():
            value = int(word)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    raise tool_error(
        "not_found",
        f'season must be "current" or a seasonId (a number such as 70). {SEE_COURSES}',
    )


def _pick(seasons: list[Season], wanted: int | Literal["current"]) -> Season:
    if wanted == "current":
        current = [s for s in seasons if s.current]
        if not current:
            raise tool_error(
                "not_found",
                "The CMS doesn't mark any of your seasons as current. Give a "
                f"seasonId as season. {SEE_COURSES}",
            )
        return max(current, key=lambda s: s.season_id)
    for found in seasons:
        if found.season_id == wanted:
            return found
    raise tool_error(
        "not_found", f"You have no courses in season {wanted}. {SEE_COURSES}"
    )


async def _all_announcements(user: UserContext, season: Season) -> str:
    """Each active course's section in `season`, read one course page at a time."""
    sections: list[tuple[Course, Markdown, SinceLastLooked | None]] = []
    errors: list[ToolError] = []
    ages: list[timedelta | None] = []
    for found in (c for c in season.courses if c.active):
        try:
            page = await read_course_page(user, found, season)
        except Exception as error:
            converted = cms_tool_error(error, course_not_found(found, season))
            if converted is None:
                raise
            if isinstance(error, CmsAuthError):
                # The password was rejected and won't be sent again: stop here.
                raise converted from None
            errors.append(converted)
            sections.append((found, Markdown(str(converted)), None))
        else:
            body = announcements_markdown(page.value.announcements_html, min_level=4)
            changes = await user.announcement_changes(found.course_id, season.season_id)
            sections.append((found, body, changes))
            ages.append(page.age)
    if errors and len(errors) == len(sections):
        # Nothing could be read: fail the call, like a single course would.
        raise errors[0]
    return format_all_announcements(season, sections, cached_age=oldest(ages))


def format_all_announcements(
    season: Season,
    sections: list[tuple[Course, Markdown, SinceLastLooked | None]],
    *,
    cached_age: timedelta | None = None,
) -> str:
    """A heading for the season and a summary of what changed since the student
    last looked, then each course's heading, its changes and its section."""
    blocks: list[str] = [heading(Markdown(f"Announcements in {season_title(season)}"))]
    if not sections:
        blocks.append("No active courses in this season.")
    blocks.append(changes_summary([(found, c) for found, _, c in sections]))
    for found, body, changes in sections:
        blocks += [heading(course_heading(found), level=3)]
        if changes is not None and changes.changes:
            blocks += [changes_since_last_looked(changes), _NOW, body]
        else:
            blocks.append(body)
    return compose(*blocks, cached_age=cached_age)


def changes_summary(
    courses: Sequence[tuple[Course, SinceLastLooked | None]],
) -> Markdown:
    """Which courses changed since the student last looked, or that none did, and
    the courses whose tracking starts now. Empty when no course is tracked."""
    tracked = [(found, c) for found, c in courses if c is not None]
    changed = [course_name(found) for found, c in tracked if c.changes]
    new = sum(1 for _, c in tracked if c.first_look and not c.changes)
    lines: list[str] = []
    if changed:
        lines.append(
            f"**Changed since you last looked:** {', '.join(changed)} (see below)."
        )
    elif len(tracked) > new:
        lines.append(_NO_CHANGES)
    if new:
        lines.append(
            _STARTS_NOW
            if new == len(tracked)
            else f"_Change tracking starts now for {new} more "
            f"{'course' if new == 1 else 'courses'}._"
        )
    return Markdown("\n\n".join(lines))


def format_course_announcements(
    resolved: ResolvedCourse,
    body: Markdown,
    *,
    changes: SinceLastLooked | None = None,
    cached_age: timedelta | None = None,
) -> str:
    """One course's section: its heading with the season, the season note, what
    changed since the student last looked, then the section."""
    title = Markdown(
        f"Announcements: {course_heading(resolved.course)} in "
        f"{season_title(resolved.season)}"
    )
    blocks: list[str] = [heading(title), resolved.note or ""]
    if changes is not None and changes.changes:
        blocks += [changes_since_last_looked(changes), _NOW]
    elif changes is not None:
        blocks.append(_STARTS_NOW if changes.first_look else _NO_CHANGES)
    return compose(*blocks, body, cached_age=cached_age)


_NO_CHANGES = Markdown("_No changes since you last looked._")
_STARTS_NOW = Markdown(
    "_Change tracking starts now: later edits to these announcements will show "
    "here as changes._"
)
_NOW = Markdown("**Current announcements:**")


def changes_since_last_looked(changes: SinceLastLooked) -> Markdown:
    """The stored changes, oldest first, each with when the student's request
    first fetched it: `**Changed since you last looked:**`, then per version
    `Seen YYYY-MM-DD HH:MM UTC:` and its diff list."""
    blocks = ["**Changed since you last looked:**"]
    for change in changes.changes:
        seen = change.seen_at.astimezone(UTC)
        blocks += [f"Seen {seen:%Y-%m-%d %H:%M} UTC:", change.diff]
    return Markdown("\n\n".join(blocks))


def course_heading(course: Course) -> Markdown:
    """`CSEN 401 – Example Programming Lab (`courseId: 2617`)`."""
    return Markdown(
        f"{course_name(course)} ({inline_id('courseId', course.course_id)})"
    )
