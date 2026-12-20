"""`mcp-giu kill-switch [--portal] on | off | status`: pause or resume all CMS
traffic (T060), or with `--portal` the student-portal traffic only (T088).

It writes the `cms_paused` (or `portal_paused`) row of the `settings` table, so it
needs `DATABASE_URL` only. Run web processes see the change within about a
second, without a restart (docs/engineering/operations.md#kill-switch).
"""

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC

from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.config import ConfigError, load_settings
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.settings import (
    CMS_PAUSED,
    PORTAL_PAUSED,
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
    parser.add_argument(
        "--portal",
        action="store_true",
        help="the student portal's own switch: portal traffic only (the CMS switch "
        "stops both)",
    )
    args = parser.parse_args(argv)
    key = PORTAL_PAUSED if args.portal else CMS_PAUSED
    try:
        settings = load_settings(environ)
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
                "portal_switch_set" if args.portal else "kill_switch_set",
                extra={"paused": paused},
            )
        paused = read_flag(engine, key)
        changed_at = flag_changed_at(engine, key)
    except SQLAlchemyError:
        logger.exception("kill_switch_command_failed")
        print(
            f"{PROG}: the database can't be read or written (is it reachable and "
            f"migrated?). To pause {'portal' if args.portal else 'CMS'} traffic "
            f"without it, set {'PORTAL_PAUSED' if args.portal else 'CMS_PAUSED'}=1 "
            "for the web process and restart it.",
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
