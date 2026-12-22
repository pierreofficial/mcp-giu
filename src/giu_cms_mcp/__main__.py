"""Entry point: `mcp-giu web | worker | notifier | stdio` selects the process to run.

`mcp-giu kill-switch on | off | status` pauses or resumes all CMS traffic;
with `--portal` it flips the student portal's own switch (T088).

`mcp-giu notifications delete-all-copies --yes` deletes every notifications copy
(the "suspected notifier compromise" runbook) and `mcp-giu notifications rebaseline
--yes` forgets what every check has seen (rotating `notifier-hmac-key`), both T126.

`mcp-giu archive import [--dry-run] [--yes] <folder>` is the admin's student archive
import (T077). It is run by the operator inside the server container; no tool or page
reaches it.

`mcp-giu migrate` applies the migrations and sets up the app's DML-only database role
(the production migrate job, T066 F3) and the notifier's narrower role (T113).
"""

import argparse
import sys
from collections.abc import Sequence

PROCESSES = ("web", "worker", "notifier", "stdio")


def main(argv: Sequence[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["kill-switch"]:
        from giu_cms_mcp.kill_switch_cli import main as kill_switch_main

        return kill_switch_main(argv[1:])
    if argv[:1] == ["notifications"]:
        from giu_cms_mcp.notifications_cli import main as notifications_main

        return notifications_main(argv[1:])
    parser = argparse.ArgumentParser(prog="mcp-giu", description=__doc__)
    commands = parser.add_subparsers(dest="process", required=True, metavar="process")
    commands.add_parser("web", help="hosted mode, MCP over Streamable HTTP")
    commands.add_parser("worker", help="the background worker")
    commands.add_parser(
        "notifier", help="the notifications service: Telegram and the checks (D18)"
    )
    commands.add_parser("stdio", help="dev mode, one account from the environment")
    commands.add_parser(
        "migrate",
        help="admin: apply the migrations, then the app role if APP_DB_PASSWORD is set"
        " and the notifier role if NOTIFIER_DB_PASSWORD is set",
    )
    archive = commands.add_parser("archive", help="admin: the student archive")
    archive_commands = archive.add_subparsers(dest="action", required=True)
    archive_import = archive_commands.add_parser(
        "import",
        help="import the owner's archive folder (docs/engineering/operations.md)",
    )
    archive_import.add_argument(
        "folder", help="the archive folder, with archive-map.yaml"
    )
    archive_import.add_argument(
        "--dry-run",
        action="store_true",
        help="print what the import would do, and change nothing",
    )
    archive_import.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="import even if it deletes more entries than the limits, without asking",
    )
    archive_import.add_argument(
        "--max-delete-percent",
        metavar="PERCENT",
        help="ask before deleting more than this share of the entries "
        "(default GIU_ARCHIVE_MAX_DELETE_PERCENT, else 20)",
    )
    archive_import.add_argument(
        "--max-delete-files",
        metavar="COUNT",
        help="ask before deleting more than this many entries "
        "(default GIU_ARCHIVE_MAX_DELETE_FILES, else 50)",
    )
    args = parser.parse_args(argv)

    if args.process == "worker":
        # Imported here so `mcp-giu worker` loads only the worker's modules (D09).
        from giu_cms_mcp.worker.loop import main as worker_main

        return worker_main()

    if args.process == "notifier":
        # Loads only the notifier's modules: no web, MCP or vault code (D18, T111 F1).
        from giu_cms_mcp.notify.service import main as notifier_main

        return notifier_main()

    if args.process == "stdio":
        from giu_cms_mcp.dev import main as dev_main

        return dev_main()

    if args.process == "migrate":
        from giu_cms_mcp.store.migrate import main as migrate_main

        return migrate_main()

    if args.process == "archive":
        from giu_cms_mcp.archive.importer import main as import_main

        return import_main(
            args.folder,
            dry_run=args.dry_run,
            yes=args.yes,
            max_delete_percent=args.max_delete_percent,
            max_delete_files=args.max_delete_files,
        )

    from giu_cms_mcp.web.app import main as web_main

    return web_main()


if __name__ == "__main__":
    sys.exit(main())
