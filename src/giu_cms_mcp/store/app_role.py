"""The DML-only Postgres role that web and worker connect as (T066 F3).

Only the migrate job uses the admin login: it applies the migrations and then makes
this role match what the app needs. The role can log in, read and change rows, and
use the sequences. It can't create, alter, drop or truncate anything, and it can't
see `alembic_version`. Default privileges give it the same rights on tables that
later migrations create (they run as the admin).

`ensure_app_role` is idempotent: the migrate job runs it after every upgrade, so a
new password in `APP_DB_PASSWORD` takes effect on the next run. The password reaches
Postgres only as a SCRAM-SHA-256 verifier, never in plain text, so it can't end up
in the server's statement log.

Only the standard library and SQLAlchemy are imported here.
"""

import base64
import hashlib
import hmac
import os
import re
from collections.abc import Mapping

from sqlalchemy import Connection, text

DEFAULT_APP_ROLE = "unimcp_app"
PASSWORD_ENV = "APP_DB_PASSWORD"
ROLE_ENV = "APP_DB_ROLE"
MIN_PASSWORD_LENGTH = 24
SCRAM_ITERATIONS = 4096

_ROLE_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_PASSWORD = re.compile(r"[\x21-\x7e]+")
_TABLE_PRIVILEGES = "SELECT, INSERT, UPDATE, DELETE"
_SEQUENCE_PRIVILEGES = "USAGE, SELECT"
# The table Alembic keeps the schema revision in; the app never reads it.
_MIGRATIONS_TABLE = "alembic_version"


class AppRoleError(Exception):
    """The app role can't be set up as asked. The message holds no password."""


def scram_sha256_verifier(
    password: str, *, salt: bytes | None = None, iterations: int = SCRAM_ITERATIONS
) -> str:
    """The `SCRAM-SHA-256$...` string Postgres stores for `password` (RFC 7677).

    Postgres accepts it in `PASSWORD '...'` as the already-hashed form. SASLprep is
    skipped, so `check_password` allows printable ASCII only, which it leaves as is.
    """
    salt = os.urandom(16) if salt is None else salt
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", "sha256").digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", "sha256").digest()

    def b64(raw: bytes) -> str:
        return base64.b64encode(raw).decode("ascii")

    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def check_role_name(role: str, what: str = "app role") -> str:
    if not _ROLE_NAME.fullmatch(role):
        raise AppRoleError(
            f"The {what} name must be lowercase letters, digits and underscores."
        )
    return role


def check_password(password: str, what: str = "app role") -> str:
    if len(password) < MIN_PASSWORD_LENGTH or not _PASSWORD.fullmatch(password):
        raise AppRoleError(
            f"The {what} password must be at least {MIN_PASSWORD_LENGTH} printable "
            "ASCII characters without spaces."
        )
    return password


def ensure_login_role(
    connection: Connection, role: str, password: str, what: str = "app role"
) -> str:
    """Create or update `role` as a plain login with `password`, then give it
    `CONNECT` on the database and `USAGE` on `public`. Returns the quoted name.

    Shared by the app role and the notifier role (`store/notifier_role.py`). Refuses
    to run as `role` itself and a role with admin attributes.
    """
    check_role_name(role, what)
    check_password(password, what)
    preparer = connection.dialect.identifier_preparer
    quoted = preparer.quote(role)
    current_user = connection.execute(text("SELECT current_user")).scalar_one()
    if current_user == role:
        raise AppRoleError(f"Run this as the admin login, not as the {what}.")
    # The verifier is base64, digits, `$` and `:` only, so it needs no escaping.
    verifier = scram_sha256_verifier(password)
    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
    ).first()
    verb = "ALTER ROLE" if exists else "CREATE ROLE"
    connection.exec_driver_sql(f"{verb} {quoted} WITH LOGIN PASSWORD '{verifier}'")

    flags = connection.execute(
        text(
            "SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication"
            " OR rolbypassrls FROM pg_roles WHERE rolname = :role"
        ),
        {"role": role},
    ).scalar_one()
    if flags:
        raise AppRoleError(
            f"The role {role} has admin attributes; remove them by hand first."
        )

    database = connection.execute(text("SELECT current_database()")).scalar_one()
    connection.exec_driver_sql(
        f"GRANT CONNECT ON DATABASE {preparer.quote(database)} TO {quoted}"
    )
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {quoted}")
    return quoted


def revoke_migrations_table(connection: Connection, quoted: str) -> None:
    """Take every right on `alembic_version` from the quoted role, if it exists."""
    if connection.execute(
        text("SELECT to_regclass(:name) IS NOT NULL"),
        {"name": f"public.{_MIGRATIONS_TABLE}"},
    ).scalar_one():
        connection.exec_driver_sql(
            f"REVOKE ALL ON TABLE public.{_MIGRATIONS_TABLE} FROM {quoted}"
        )


def ensure_app_role(connection: Connection, role: str, password: str) -> None:
    """Create or update `role` as the DML-only app login, in the current transaction.

    Run it as the admin that owns the tables (the migrate job's login).
    """
    quoted = ensure_login_role(connection, role, password)
    statements = [
        f"GRANT {_TABLE_PRIVILEGES} ON ALL TABLES IN SCHEMA public TO {quoted}",
        f"GRANT {_SEQUENCE_PRIVILEGES} ON ALL SEQUENCES IN SCHEMA public TO {quoted}",
        (
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public"
            f" GRANT {_TABLE_PRIVILEGES} ON TABLES TO {quoted}"
        ),
        (
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public"
            f" GRANT {_SEQUENCE_PRIVILEGES} ON SEQUENCES TO {quoted}"
        ),
    ]
    for statement in statements:
        connection.exec_driver_sql(statement)
    revoke_migrations_table(connection, quoted)


def app_role_from_environment(
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str] | None:
    """(role, password) from `APP_DB_ROLE` and `APP_DB_PASSWORD`, or None without a
    password."""
    environ = os.environ if environ is None else environ
    password = environ.get(PASSWORD_ENV, "")
    if not password:
        return None
    role = environ.get(ROLE_ENV, "") or DEFAULT_APP_ROLE
    return check_role_name(role), check_password(password)
