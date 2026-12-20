"""Entry point: `mcp-giu web | worker | stdio` selects the process to run.

`mcp-giu kill-switch on | off | status` pauses or resumes all CMS traffic.
"""

import argparse
import sys
from collections.abc import Sequence

PROCESSES = ("web", "worker", "stdio")


def main(argv: Sequence[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["kill-switch"]:
        from giu_cms_mcp.kill_switch_cli import main as kill_switch_main

        return kill_switch_main(argv[1:])
    parser = argparse.ArgumentParser(prog="mcp-giu", description=__doc__)
    parser.add_argument(
        "process",
        choices=PROCESSES,
        help=(
            "the process to run (web: hosted mode, MCP over Streamable HTTP; "
            "stdio: dev mode, one account from the environment)"
        ),
    )
    args = parser.parse_args(argv)

    if args.process == "worker":
        # Imported here so `mcp-giu worker` loads only the worker's modules (D09).
        from giu_cms_mcp.worker.loop import main as worker_main

        return worker_main()

    if args.process == "stdio":
        from giu_cms_mcp.dev import main as dev_main

        return dev_main()

    from giu_cms_mcp.web.app import main as web_main

    return web_main()


if __name__ == "__main__":
    sys.exit(main())
