"""`mcp-giu kill-switch [--portal | --notifications | --images | --skills
| --loading] on | off | status`:
pause or resume all CMS traffic (T060), with `--portal` the student-portal traffic only
(T088), with `--notifications` every notifier check and message (D18, T124), with
`--images` the lecture images in `read_file` (T145), with `--skills` the study skills
(T148), or with `--loading` the loading of whole courses after a reply (T163).

It writes the `cms_paused` (or `portal_paused`, `notifications_paused`,
`lecture_images_paused`, `study_skills_paused`,
`course_loading_paused`) row of the `settings` table, so it needs
`DATABASE_URL` only. Run web processes see the change
within about a second, without a restart (docs/engineering/operations.md#kill-switch);
the notifier checks its switch before every round (T117).
"""

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC

from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.config import (
    NOTIFICATIONS_PAUSED_VARIABLE,
    ConfigError,
    load_notifications_paused,
    load_settings,
)
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.settings import (
    CMS_PAUSED,
    COURSE_LOADING_PAUSED,
    LECTURE_IMAGES_PAUSED,
    NOTIFICATIONS_PAUSED,
    PORTAL_PAUSED,
    STUDY_SKILLS_PAUSED,
    flag_changed_at,
    read_flag,
    write_flag,
)

PROG = "mcp-giu kill-switch"

logger = logging.getLogger(__name__)


def main(
    argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None
) -> int:
    parser = argparse.ArgumentParser(prog=PROG, description=__doc__)
    parser.add_argument(
        "action",
        choices=("on", "off", "status"),
        help="on: pause all CMS traffic; off: resume it; status: show the setting",
    )
    switch = parser.add_mutually_exclusive_group()
    switch.add_argument(
        "--portal",
        action="store_true",
        help="the student portal's own switch: portal traffic only (the CMS switch "
        "stops both)",
    )
    switch.add_argument(
        "--notifications",
        action="store_true",
        help="the notifier's switch: every notifications check and message, not "
        "tool calls",
    )
    switch.add_argument(
        "--images",
        action="store_true",
        help="the lecture images: read_file returns text only and the worker draws "
        "no pages in advance (view_page still works)",
    )
    switch.add_argument(
        "--skills",
        action="store_true",
        help="the study skills: outline ignores its task and the prompts have no "
        "skill text",
    )
    switch.add_argument(
        "--loading",
        action="store_true",
        help="course loading: no file is downloaded after a reply (read_file and sync "
        "still work)",
    )
    args = parser.parse_args(argv)
    if args.notifications:
        key, event, variable = (
            NOTIFICATIONS_PAUSED,
            "notifications_switch_set",
            NOTIFICATIONS_PAUSED_VARIABLE,
        )
    elif args.images:
        key, event, variable = LECTURE_IMAGES_PAUSED, "lecture_images_switch_set", ""
    elif args.skills:
        key, event, variable = STUDY_SKILLS_PAUSED, "study_skills_switch_set", ""
    elif args.loading:
        key, event, variable = COURSE_LOADING_PAUSED, "course_loading_switch_set", ""
    elif args.portal:
        key, event, variable = PORTAL_PAUSED, "portal_switch_set", "PORTAL_PAUSED"
    else:
        key, event, variable = CMS_PAUSED, "kill_switch_set", "CMS_PAUSED"
    try:
        settings = load_settings(environ)
        forced_notifications = load_notifications_paused(environ)
    except ConfigError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 1
    configure_logging("cli")
    engine = create_engine(settings)
    try:
        if args.action != "status":
            paused = args.action == "on"
            write_flag(engine, key, paused)
            logger.log(
                logging.WARNING if paused else logging.INFO,
                event,
                extra={"paused": paused},
            )
        paused = read_flag(engine, key)
        changed_at = flag_changed_at(engine, key)
    except SQLAlchemyError:
        logger.exception("kill_switch_command_failed")
        if not variable:
            print(
                f"{PROG}: the database can't be read or written (is it reachable and "
                "migrated?).",
                file=sys.stderr,
            )
            return 1
        what, process = (
            ("notifications", "notifier")
            if args.notifications
            else ("portal traffic" if args.portal else "CMS traffic", "web")
        )
        print(
            f"{PROG}: the database can't be read or written (is it reachable and "
            f"migrated?). To pause {what} without it, set {variable}=1 for the "
            f"{process} process and restart it.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()

    since = (
        f" since {changed_at.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC"
        if changed_at
        else ""
    )
    if args.notifications:
        _print_notifications_status(paused, since, forced_notifications)
        return 0
    if args.images:
        _print_images_status(paused, since)
        return 0
    if args.skills:
        _print_skills_status(paused, since)
        return 0
    if args.loading:
        _print_loading_status(paused, since)
        return 0
    if args.portal:
        _print_portal_status(paused, since, settings.portal_paused)
        return 0
    if paused:
        print(
            f"Kill switch: on{since}. CMS traffic is paused; running web processes "
            "stop sending CMS requests within about a second."
        )
    else:
        print(
            f"Kill switch: off{since}. CMS traffic is allowed, except in a process "
            "started with CMS_PAUSED set."
        )
    if settings.cms_paused:
        print(
            "CMS_PAUSED is set in this environment: a process started with it stays "
            "paused whatever the database says."
        )
    return 0


def _print_portal_status(paused: bool, since: str, forced: bool) -> None:
    if paused:
        print(
            f"Portal switch: on{since}. Portal traffic is paused; running web "
            "processes stop sending portal requests within about a second."
        )
    else:
        print(
            f"Portal switch: off{since}. Portal traffic is allowed, except while the "
            "CMS kill switch is on or in a process started with PORTAL_PAUSED set."
        )
    if forced:
        print(
            "PORTAL_PAUSED is set in this environment: a process started with it "
            "stays paused whatever the database says."
        )


def _print_images_status(paused: bool, since: str) -> None:
    if paused:
        print(
            f"Lecture images switch: on{since}. read_file returns text only and the "
            "worker draws no pages in advance; view_page still works."
        )
    else:
        print(
            f"Lecture images switch: off{since}. read_file attaches the images of "
            "important pages."
        )


def _print_skills_status(paused: bool, since: str) -> None:
    if paused:
        print(
            f"Study skills switch: on{since}. outline ignores its task and the "
            "prompts have no skill text; running web processes follow it from the "
            "next call."
        )
    else:
        print(
            f"Study skills switch: off{since}. outline gives the rules of the task "
            "it is asked for."
        )


def _print_loading_status(paused: bool, since: str) -> None:
    if paused:
        print(
            f"Course loading switch: on{since}. Running web processes download no more "
            "course files after a reply; read_file and sync still work."
        )
    else:
        print(
            f"Course loading switch: off{since}. The files of a course are loaded "
            "after a student opens it."
        )


def _print_notifications_status(paused: bool, since: str, forced: bool) -> None:
    if paused:
        print(
            f"Notifications switch: on{since}. The notifier stops checking and "
            "sending before its next round; tool calls are not affected."
        )
    else:
        print(
            f"Notifications switch: off{since}. The notifier runs, except while the "
            "CMS or portal kill switch is on or in a process started with "
            "NOTIFICATIONS_PAUSED set."
        )
    if forced:
        print(
            "NOTIFICATIONS_PAUSED is set in this environment: a process started with "
            "it stays paused whatever the database says."
        )
