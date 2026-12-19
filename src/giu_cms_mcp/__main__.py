"""Entry point: `mcp-giu web` or `mcp-giu worker` selects the process to run."""

import argparse
import sys
from collections.abc import Sequence

PROCESSES = ("web", "worker")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcp-giu", description=__doc__)
    parser.add_argument("process", choices=PROCESSES, help="the process to run")
    args = parser.parse_args(argv)

    # Stubs: the web process arrives with T051 and the worker with T027.
    print(f"mcp-giu {args.process}: not implemented yet", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
