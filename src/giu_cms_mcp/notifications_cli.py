"""`mcp-giu notifications`: owner commands from the notifier runbooks (T126,
docs/engineering/operations.md#notifier-runbooks).

- `delete-all-copies --yes`: the second step of the "suspected notifier compromise"
  runbook (security review T111 F1). Deletes every notifications copy
  (`notifier_vault`) in one statement and turns those students' notifications off,
  so nothing the notifier could open is left. Telegram links stay, so every linked
  student can still be told.
- `rebaseline --yes`: the step that makes rotating `notifier-hmac-key` safe (T111
  F5). Deletes every fingerprint and sent-log entry, so each check's next run is a
  silent baseline under the new key instead of a message about every item.

Both refuse unless notifications are paused (`mcp-giu kill-switch --notifications
on`). They need `DATABASE_URL` only; on Azure run them in `web`.
"""

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence

from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.config import ConfigError, load_settings
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.notifications import delete_all_copies, forget_everything_seen
from giu_cms_mcp.store.settings import NOTIFICATIONS_PAUSED, read_flag

PROG = "mcp-giu notifications"

DONE = {
    "delete-all-copies": "Deleted {count} notifications copies; those notifications "
    "are off.",
    "rebaseline": "Deleted {count} fingerprints; every check starts again with a "
    "silent baseline.",
}
EVENTS = {
    "delete-all-copies": ("notify_copies_deleted", "notify_copies_delete_failed"),
    "rebaseline": ("notify_rebaselined", "notify_rebaseline_failed"),
}

logger = logging.getLogger(__name__)


def main(
    argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None
) -> int:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "action",
        choices=tuple(DONE),
        help="delete-all-copies: delete every notifications copy and turn those "
        "notifications off; rebaseline: forget everything the checks have seen",
    )
    parser.add_argument(
        "--yes", action="store_true", help="confirm; it can't be undone"
    )
    args = parser.parse_args(argv)
    if not args.yes:
        print(f"{PROG}: add --yes to {args.action}.", file=sys.stderr)
        return 2
    try:
        settings = load_settings(environ)
    except ConfigError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 1
    configure_logging("cli")
    done_event, failed_event = EVENTS[args.action]
    engine = create_engine(settings)
    try:
        if not read_flag(engine, NOTIFICATIONS_PAUSED):
            print(
                f"{PROG}: pause notifications first: "
                "mcp-giu kill-switch --notifications on",
                file=sys.stderr,
            )
            return 1
        with engine.begin() as connection:
            if args.action == "delete-all-copies":
                count = delete_all_copies(connection)
            else:
                count = forget_everything_seen(connection)
    except SQLAlchemyError:
        logger.exception(failed_event)
        print(f"{PROG}: the database can't be written.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    logger.warning(done_event, extra={"count": count})
    print(DONE[args.action].format(count=count))
    return 0
