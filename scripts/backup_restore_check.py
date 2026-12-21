"""Restore check run inside the migrate image (T065, scripts/backup-restore-check.sh).

Reads DATABASE_URL (the production database, from Key Vault) and RESTORE_HOST (the
restored server's address). Runs `alembic current` and `alembic heads` against the
restored server, then counts the rows of every table in `public` on both servers.
Prints host names only, never the URL or the password.
"""

import os
import subprocess
import sys
from urllib.parse import unquote, urlsplit, urlunsplit

import psycopg
from psycopg import sql


def with_host(url: str, host: str) -> str:
    parts = urlsplit(url)
    userinfo = parts.netloc.rpartition("@")[0]
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{userinfo}@{host}{port}" if userinfo else f"{host}{port}"
    return urlunsplit(parts._replace(netloc=netloc))


def libpq_url(url: str) -> str:
    scheme, sep, rest = url.partition("://")
    return f"{scheme.split('+', 1)[0]}{sep}{rest}"


def row_counts(url: str) -> dict[str, int]:
    with psycopg.connect(libpq_url(url), connect_timeout=30) as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
            )
        ]
        counts: dict[str, int] = {}
        for table in tables:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            result = conn.execute(query).fetchone()
            counts[table] = result[0] if result else 0
        return counts


def alembic(command: str, url: str) -> str:
    env = dict(os.environ, DATABASE_URL=url)
    done = subprocess.run(
        ["alembic", command], env=env, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        error = done.stderr.strip()[-500:]
        password = urlsplit(url).password
        if password:
            for form in {password, unquote(password)}:
                error = error.replace(form, "***")
        print(f"restore-check: alembic {command} failed: {error}")
        return ""
    return done.stdout.strip()


def main() -> int:
    source = os.environ["DATABASE_URL"]
    restored = with_host(source, os.environ["RESTORE_HOST"])
    print(f"restore-check: source {urlsplit(source).hostname}")
    print(f"restore-check: restored {urlsplit(restored).hostname}")

    current = alembic("current", restored)
    heads = alembic("heads", restored)
    print(f"restore-check: alembic current: {current}")
    print(f"restore-check: alembic heads: {heads}")
    head_ids = {line.split()[0] for line in heads.splitlines() if line.strip()}
    current_ids = {line.split()[0] for line in current.splitlines() if line.strip()}
    at_head = bool(head_ids) and current_ids == head_ids
    print(f"restore-check: at head: {at_head}")

    source_counts = row_counts(source)
    restored_counts = row_counts(restored)
    for table in sorted(source_counts.keys() | restored_counts.keys()):
        print(
            f"restore-check: rows {table}: source {source_counts.get(table)} "
            f"restored {restored_counts.get(table)}"
        )
    print(f"restore-check: done, at head {at_head}")
    return 0 if at_head else 1


if __name__ == "__main__":
    sys.exit(main())
