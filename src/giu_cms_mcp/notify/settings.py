"""The notifier's settings, from its own environment only (T117, T124).

`mcp-giu notifier` gets `DATABASE_URL` (the role `unimcp_notifier`),
`TELEGRAM_BOT_TOKEN`, `NOTIFIER_HMAC_KEY`, the notifications key settings (T114) and
the shared rate caps (T116). It refuses every `GIU_*` variable except the two
global rate caps, `GIU_CMS_GLOBAL_RPS` and `GIU_PORTAL_GLOBAL_RPS`, which `web`
must see the same: no CMS credential or `hmac-key` ever reaches it (T111 F1).

`SITE_URL` (optional) is linked from the bot's `/help`. Cadences are minutes,
per category (P13 R9-R15); `NOTIFY_FAST_QUIET_DAYS` is how
long exam seats and the transcript keep their faster cadence after the last new
item (D18 decision 4.1). `PASSWORD_CYCLE_DAYS` is the password expiry estimate's
cycle (T123).
"""

import base64
import binascii
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlsplit

from giu_cms_mcp.cms.rate_budget import (
    CMS_GLOBAL_RPS_VARIABLE,
    PORTAL_GLOBAL_RPS_VARIABLE,
    RateBudgetSettings,
    load_rate_budget_settings,
)
from giu_cms_mcp.config import (
    TELEGRAM_BOT_TOKEN_VARIABLE,
    ConfigError,
    PasswordCycle,
    Secret,
    Settings,
    _missing_message,
    _read_flag,
    _read_positive,
    load_notifications_paused,
    load_password_cycle,
    load_portal_user_agent,
    load_telegram_bot_token,
)
from giu_cms_mcp.notify.keys import NOTIFY_HMAC_KEY_BYTES
from giu_cms_mcp.store.notifications import Category

NOTIFIER_HMAC_KEY_VARIABLE = "NOTIFIER_HMAC_KEY"
FORBIDDEN_PREFIX = "GIU_"
ALLOWED_GIU_VARIABLES = frozenset({CMS_GLOBAL_RPS_VARIABLE, PORTAL_GLOBAL_RPS_VARIABLE})
"""The only `GIU_*` variables the notifier accepts: rate caps, not credentials."""

SITE_URL_VARIABLE = "SITE_URL"
FAST_QUIET_DAYS_VARIABLE = "NOTIFY_FAST_QUIET_DAYS"
DEFAULT_FAST_QUIET_DAYS = 3


@dataclass(frozen=True)
class Cadence:
    """How often one category is checked, and its faster cadence if it has one."""

    normal: timedelta
    fast: timedelta | None = None


DEFAULT_CADENCES: Mapping[str, Cadence] = {
    Category.CMS_CONTENT: Cadence(timedelta(minutes=15)),
    Category.ANNOUNCEMENT_CHANGES: Cadence(timedelta(minutes=15)),
    Category.ATTENDANCE_WARNINGS: Cadence(timedelta(hours=1)),
    Category.EXAM_SEATS: Cadence(timedelta(hours=1), fast=timedelta(minutes=15)),
    Category.MIDTERMS: Cadence(timedelta(hours=1)),
    Category.TRANSCRIPT: Cadence(timedelta(hours=24), fast=timedelta(hours=2)),
    Category.COURSE_GRADES: Cadence(timedelta(hours=6)),
}
"""P13 R9-R15. Edited announcements (R10) are checked "with the feed": the same
cadence, so a round runs both (`notify.scheduler` rides one along with the other)."""


def cadence_variable(category: str, fast: bool = False) -> str:
    """`NOTIFY_<CATEGORY>_MINUTES`, or `NOTIFY_<CATEGORY>_FAST_MINUTES`."""
    return f"NOTIFY_{category.upper()}{'_FAST' if fast else ''}_MINUTES"


@dataclass(frozen=True)
class NotifierSettings:
    database: Settings
    """`DATABASE_URL`, and the `CMS_PAUSED` and `PORTAL_PAUSED` overrides."""
    bot_token: Secret[str]
    hmac_key: Secret[bytes]
    notifications_paused: bool = False
    """`NOTIFICATIONS_PAUSED`: the notifier's switch, forced on."""
    rate_budget: RateBudgetSettings = field(default_factory=RateBudgetSettings)
    portal_user_agent: str = ""
    cadences: Mapping[str, Cadence] = field(
        default_factory=lambda: dict(DEFAULT_CADENCES)
    )
    fast_quiet: timedelta = timedelta(days=DEFAULT_FAST_QUIET_DAYS)
    site_url: str | None = None
    """`SITE_URL`: the public website, linked from the bot's `/help` (T115)."""
    password_cycle: PasswordCycle = field(default_factory=PasswordCycle)
    """`PASSWORD_CYCLE_DAYS`: the expiry estimate's cycle (T123)."""


def load_notifier_settings(
    environ: Mapping[str, str] | None = None,
) -> NotifierSettings:
    """Read the notifier's settings. Raises `ConfigError` naming variables only."""
    env = os.environ if environ is None else environ
    forbidden = sorted(
        name
        for name in env
        if name.upper().startswith(FORBIDDEN_PREFIX)
        and name.upper() not in ALLOWED_GIU_VARIABLES
    )
    if forbidden:
        raise ConfigError(
            "The notifier must not get CMS credentials or the server's keys (T111 "
            f"F1). Remove these environment variables: {', '.join(forbidden)}."
        )
    if not env.get("DATABASE_URL"):
        raise ConfigError(_missing_message(["DATABASE_URL"]))
    token = load_telegram_bot_token(env)
    if token is None:
        raise ConfigError(_missing_message([TELEGRAM_BOT_TOKEN_VARIABLE]))
    quiet_days = _read_positive(env, FAST_QUIET_DAYS_VARIABLE, int)
    return NotifierSettings(
        database=Settings(
            database_url=Secret(env["DATABASE_URL"]),
            cms_paused=_read_flag(env, "CMS_PAUSED"),
            portal_paused=_read_flag(env, "PORTAL_PAUSED"),
        ),
        bot_token=token,
        hmac_key=load_notifier_hmac_key(env),
        notifications_paused=load_notifications_paused(env),
        rate_budget=load_rate_budget_settings(env),
        portal_user_agent=load_portal_user_agent(env),
        cadences=load_cadences(env),
        fast_quiet=timedelta(
            days=DEFAULT_FAST_QUIET_DAYS if quiet_days is None else quiet_days
        ),
        site_url=load_site_url(env),
        password_cycle=load_password_cycle(env),
    )


def load_site_url(environ: Mapping[str, str]) -> str | None:
    """`SITE_URL` as `scheme://host[:port]`, as `web` reads it; None if unset."""
    raw = environ.get(SITE_URL_VARIABLE, "").strip()
    if not raw:
        return None
    try:
        url = urlsplit(raw)
        url.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        url = None
    if (
        url is None
        or url.scheme not in ("http", "https")
        or not url.hostname
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.username is not None
    ):
        raise ConfigError(
            f"{SITE_URL_VARIABLE} must be the website's address with scheme, host and "
            "optional port only, like https://example.com."
        )
    return f"{url.scheme}://{url.netloc}"


def load_notifier_hmac_key(environ: Mapping[str, str]) -> Secret[bytes]:
    """`NOTIFIER_HMAC_KEY`: 32 random bytes in URL-safe base64, as
    `secrets.token_urlsafe(32)` makes it (`scripts/azure-bootstrap.sh`)."""
    raw = environ.get(NOTIFIER_HMAC_KEY_VARIABLE, "").strip()
    if not raw:
        raise ConfigError(_missing_message([NOTIFIER_HMAC_KEY_VARIABLE]))
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != NOTIFY_HMAC_KEY_BYTES:
        raise ConfigError(
            f"{NOTIFIER_HMAC_KEY_VARIABLE} must be {NOTIFY_HMAC_KEY_BYTES} bytes in "
            "URL-safe base64; generate one with "
            '`python -c "import secrets; print(secrets.token_urlsafe(32))"`.'
        )
    return Secret(key)


def load_cadences(environ: Mapping[str, str]) -> dict[str, Cadence]:
    """Each category's cadence; unset variables keep `DEFAULT_CADENCES`."""
    cadences = {}
    for category, default in DEFAULT_CADENCES.items():
        normal = _read_positive(environ, cadence_variable(category), int)
        fast = default.fast
        if fast is not None:
            minutes = _read_positive(environ, cadence_variable(category, True), int)
            fast = fast if minutes is None else timedelta(minutes=minutes)
        cadences[category] = Cadence(
            default.normal if normal is None else timedelta(minutes=normal), fast
        )
    return cadences
