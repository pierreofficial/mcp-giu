"""Fail if a lockfile downloads a package from anywhere but the public registries (T152).

Run by CI before anything is installed, from the repo root:

    python3 scripts/check_lockfile_registries.py

A PC whose uv or npm uses a private feed writes that feed's URLs into every new
lockfile entry, and nobody outside the feed can install them. Needs only the standard
library.
"""

import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).parents[1]

# Each lockfile: where its download URLs are, and the hosts they may use. In
# package-lock.json only `resolved` is a download; other URLs are funding pages.
LOCKFILES = {
    "uv.lock": (
        re.compile(r'"([a-z][a-z0-9+.-]*://[^"]*)"', re.IGNORECASE),
        {"pypi.org", "files.pythonhosted.org"},
    ),
    "site/package-lock.json": (
        re.compile(r'"resolved":\s*"([^"]*)"'),
        {"registry.npmjs.org"},
    ),
}


def problems(name: str, text: str) -> list[str]:
    pattern, hosts = LOCKFILES[name]
    found = 0
    bad = []
    for number, line in enumerate(text.splitlines(), start=1):
        for url in pattern.findall(line):
            found += 1
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname not in hosts:
                bad.append(f"{name}:{number}: {parts.hostname or url}")
    if not found:
        bad.append(f"{name}: no download URL found; has the file format changed?")
    return bad


def main() -> int:
    bad = [
        problem
        for name in LOCKFILES
        for problem in problems(name, (ROOT / name).read_text(encoding="utf-8"))
    ]
    if bad:
        print("\n".join(bad))
        print("Use the public registry's URL for the same version and hash.")
        return 1
    print("Every lockfile URL is on a public registry.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
