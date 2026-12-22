"""MCP tools. `register_tools` adds them all to a server."""

from giu_cms_mcp.server import GiuServer


def register_tools(server: GiuServer) -> None:
    """Add every tool to `server`."""
    # Imported here, not at the top: parsers import `tools.output`, which loads
    # this package first, and the tool modules import those parsers.
    from giu_cms_mcp.tools import (
        announcements,
        attendance_detail,
        attendance_warnings,
        chat,
        course_grades,
        courses,
        evaluations,
        exam_seats,
        files,
        grades,
        notifications,
        outline,
        overview,
        portal_service_status,
        previous_semester,
        schedule,
        search,
        search_archive,
        sync,
        telegram,
        transcript,
    )

    courses.register(server)
    announcements.register(server)
    notifications.register(server)
    overview.register(server)
    chat.register(server)
    files.register(server)
    outline.register(server)
    search.register(server)
    sync.register(server)
    search_archive.register(server)
    exam_seats.register(server)
    attendance_warnings.register(server)
    portal_service_status.register(server)
    schedule.register(server)
    grades.register(server)
    evaluations.register(server)
    course_grades.register(server)
    transcript.register(server)
    attendance_detail.register(server)
    previous_semester.register(server)
    telegram.register(server)
