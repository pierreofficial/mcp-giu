"""`mcp-giu stdio` as a real subprocess: the MCP handshake over stdin and stdout."""

import asyncio
import os
import sys
from pathlib import Path
from typing import TextIO

import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from giu_cms_mcp.server import SERVER_NAME

USERNAME = "dev.student.do-not-print"
PASSWORD = "Dev-Passw0rd!do-not-print"


def child_pids() -> list[int]:
    pids = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if int(fields[1]) == os.getpid():
            pids.append(int(stat.parent.name))
    return pids


def socket_inodes(pid: int) -> set[str]:
    inodes = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            target = os.readlink(fd)
        except OSError:
            continue
        if target.startswith("socket:["):
            inodes.add(target[len("socket:[") : -1])
    return inodes


def inet_socket_inodes() -> set[str]:
    """Every TCP and UDP socket on this host's network namespace, by inode."""
    inodes = set()
    for table in ("tcp", "tcp6", "udp", "udp6"):
        path = Path("/proc/net") / table
        if not path.exists():
            continue
        for line in path.read_text().splitlines()[1:]:
            inodes.add(line.split()[9])
    return inodes


def test_stdio_handshake_lists_tools_and_opens_no_network_socket(
    tmp_path: Path,
) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "giu_cms_mcp", "stdio"],
        env={
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": USERNAME,
            "GIU_PASSWORD": PASSWORD,
        },
    )

    async def run(errlog: TextIO) -> tuple[str, list[str]]:
        # Earlier tests may leave children behind, such as multiprocessing's
        # resource tracker started by the OCR job's child process.
        earlier = set(child_pids()) if sys.platform == "linux" else set()
        async with Client(stdio_client(params, errlog=errlog)) as client:
            tools = await client.list_tools()
            if sys.platform == "linux":
                (pid,) = set(child_pids()) - earlier
                assert socket_inodes(pid) & inet_socket_inodes() == set()
            info = client.server_info
            assert info is not None
        return info.name, [tool.name for tool in tools.tools]

    errlog_path = tmp_path / "stderr.txt"
    with errlog_path.open("w", encoding="utf-8") as errlog:
        name, tools = asyncio.run(run(errlog))
    stderr = errlog_path.read_text(encoding="utf-8")

    assert name == SERVER_NAME
    assert tools == [
        "list_courses",
        "get_course",
        "get_announcements",
        "get_notifications",
        "get_notification",
        "overview",
        "get_group_chat",
        "read_file",
        "view_page",
        "outline",
        "search",
        "sync",
        "search_archive",
        "get_exam_seats",
        "get_attendance_warnings",
        "get_portal_service_status",
        "get_my_schedule",
        "get_midterm_results",
        "get_pending_evaluations",
        "get_course_grades",
        "get_transcript",
        "get_attendance_detail",
        "get_previous_semester_grades",
        "telegram_link",
        "get_notification_settings",
        "set_notification_settings",
    ]
    assert "no network port" in stderr
    for secret in (USERNAME, PASSWORD):
        assert secret not in stderr


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_socket_check_sees_a_listening_socket() -> None:
    import socket

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        assert socket_inodes(os.getpid()) & inet_socket_inodes()
