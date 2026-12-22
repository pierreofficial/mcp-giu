"""The notifier's own Postgres role, `unimcp_notifier` (T113, T111 F11, owner O4).

`mcp-giu notifier` connects with `database-url-notifier` as this role, never as
`unimcp_app`, so a compromised notifier can't read or change the rest of the
database (OAuth tokens, the connections' vault entries, jobs, the file cache, other
features' per-user tables). `mcp-giu migrate` creates or updates it after every
upgrade, like the app role (`store/app_role.py`), when `NOTIFIER_DB_PASSWORD` is
set; `NOTIFIER_DB_ROLE` overrides the name.

Every run first revokes all its rights on every table and sequence in `public`, then
grants exactly `NOTIFIER_GRANTS`, in the migrate transaction. Nothing is granted by
default privileges, so a table added by a later migration stays out of its reach
until it is added here. It can't create, alter, drop or truncate anything, can't see
`alembic_version`, and must not be a member of another role (whose rights it would
inherit).

Only the standard library and SQLAlchemy are imported here.
"""

import os
from collections.abc import Mapping

from sqlalchemy import Connection, text

from giu_cms_mcp.store.app_role import (
    DEFAULT_APP_ROLE,
    AppRoleError,
    check_password,
    check_role_name,
    ensure_login_role,
    revoke_migrations_table,
)
from giu_cms_mcp.store.app_role import ROLE_ENV as APP_ROLE_ENV

DEFAULT_NOTIFIER_ROLE = "unimcp_notifier"
PASSWORD_ENV = "NOTIFIER_DB_PASSWORD"
ROLE_ENV = "NOTIFIER_DB_ROLE"
WHAT = "notifier role"

_DML = "SELECT, INSERT, UPDATE, DELETE"

NOTIFICATION_TABLES = (
    "telegram_links",
    "telegram_link_codes",
    "notification_settings",
    "notifier_vault",
    "notify_schedule",
    "notify_fingerprints",
    "notify_seen_feed",
    "notify_sent_log",
    "rate_budget",
)

_USERS_COLUMNS = (
    "last_auth_ok_at",
    "cms_auth_failed_at",
    "portal_auth_failed_at",
    "password_changed_at",
    "notify_state",
)

NOTIFIER_GRANTS: tuple[tuple[str, str], ...] = (
    *((_DML, table) for table in NOTIFICATION_TABLES),
    # Its own columns; `id` to find the student, `grade_access_at` because grade
    # categories need grade access (P13 R6), and `rearmed_at` (read only) for
    # "back on" and the catch-up summary (T123). Never `username_key`.
    (
        (
            f"SELECT (id, grade_access_at, rearmed_at, {', '.join(_USERS_COLUMNS)}),"
            f" UPDATE ({', '.join(_USERS_COLUMNS)})"
        ),
        "users",
    ),
    # A CMS 401 ends every connection of the student (D04): `status` becomes
    # `invalid` and the vault entries are deleted. `last_used_at` is read for the
    # connection-expiry warnings (T115) and never written: a background check must
    # not keep a connection alive.
    ("SELECT (id, user_id, status, last_used_at), UPDATE (status)", "connections"),
    # Only which entries exist, to delete them; never the ciphertext.
    ("SELECT (connection_id), DELETE", "vault_entries"),
    # The announcements check records versions as the tools do (P13).
    ("SELECT, INSERT, UPDATE", "announcement_versions"),
    # `notifications_paused`, `cms_paused`, `portal_paused` and `notify_fast`.
    ("SELECT, INSERT, UPDATE", "settings"),
)
"""(privileges, table) for every `GRANT ... ON TABLE` the role gets."""


def ensure_notifier_role(connection: Connection, role: str, password: str) -> None:
    """Create or update `role` as the notifier's login with exactly
    `NOTIFIER_GRANTS`, in the current transaction.

    Run it as the admin that owns the tables (the migrate job's login), after the
    upgrade, so every table in the grants exists.
    """
    quoted = ensure_login_role(connection, role, password, WHAT)
    memberships = connection.execute(
        text(
            "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r"
            " ON r.oid = m.member WHERE r.rolname = :role"
        ),
        {"role": role},
    ).scalar_one()
    if memberships:
        raise AppRoleError(
            f"The role {role} is a member of other roles; revoke them by hand first."
        )
    preparer = connection.dialect.identifier_preparer
    # Revoking a table's rights also revokes its column rights.
    connection.exec_driver_sql(
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {quoted}"
    )
    connection.exec_driver_sql(
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {quoted}"
    )
    for privileges, table in NOTIFIER_GRANTS:
        connection.exec_driver_sql(
            f"GRANT {privileges} ON TABLE public.{preparer.quote(table)} TO {quoted}"
        )
    revoke_migrations_table(connection, quoted)


def notifier_role_from_environment(
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str] | None:
    """(role, password) from `NOTIFIER_DB_ROLE` and `NOTIFIER_DB_PASSWORD`, or None
    without a password. The role must not be the app role (`APP_DB_ROLE`)."""
    environ = os.environ if environ is None else environ
    password = environ.get(PASSWORD_ENV, "")
    if not password:
        return None
    role = environ.get(ROLE_ENV, "") or DEFAULT_NOTIFIER_ROLE
    app_role = environ.get(APP_ROLE_ENV, "") or DEFAULT_APP_ROLE
    if role == app_role:
        raise AppRoleError(f"The {WHAT} must not be the app role.")
    return check_role_name(role, WHAT), check_password(password, WHAT)
