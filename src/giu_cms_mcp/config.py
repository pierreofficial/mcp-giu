"""Settings from environment variables, and the `Secret` type for secret values.

Variables are listed in docs/engineering/dev-setup.md#environment-variables.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from giu_cms_mcp.limits import MAX_FILE_BYTES

REDACTED = "***"

REQUIRED_VARIABLES = ("DATABASE_URL",)
DEV_CREDENTIAL_VARIABLES = ("GIU_USERNAME", "GIU_PASSWORD")
HMAC_KEY_VARIABLE = "GIU_HMAC_KEY"
# `secrets.token_urlsafe(32)` gives 43 characters, 256 bits.
MIN_HMAC_KEY_LENGTH = 32

# File downloads (T029). Not `GIU_*`: the worker refuses to start with any `GIU_*`
# variable set (D09), and these are not credentials.
MAX_DOWNLOAD_BYTES_VARIABLE = "MAX_DOWNLOAD_BYTES"
DOWNLOAD_TIMEOUT_VARIABLE = "DOWNLOAD_TIMEOUT_SECONDS"
DEFAULT_MAX_DOWNLOAD_BYTES = MAX_FILE_BYTES
DEFAULT_DOWNLOAD_TIMEOUT_SECONDS = 120.0

# Crash reclaim of worker jobs (T110 Q2): a running job's lease, renewed every
# lease / 6, and the most claims of one job before it fails.
JOB_LEASE_VARIABLE = "JOB_LEASE_SECONDS"
JOB_MAX_ATTEMPTS_VARIABLE = "JOB_MAX_ATTEMPTS"
DEFAULT_JOB_LEASE_SECONDS = 180
DEFAULT_JOB_MAX_ATTEMPTS = 3

# The notifications bot (T112, D18). Not `GIU_*`: they aren't CMS credentials, and
# the notifier gets no `GIU_*` variable (T124). web gets only the username; only the
# notifier gets the token.
TELEGRAM_BOT_USERNAME_VARIABLE = "TELEGRAM_BOT_USERNAME"
TELEGRAM_BOT_TOKEN_VARIABLE = "TELEGRAM_BOT_TOKEN"
_TELEGRAM_USERNAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{4,31}")
_TELEGRAM_TOKEN = re.compile(r"[0-9]+:[A-Za-z0-9_-]{30,}")
# The notifier's pause override, on whatever the `notifications_paused` row says (D18
# decision 5).
NOTIFICATIONS_PAUSED_VARIABLE = "NOTIFICATIONS_PAUSED"
# The notifications key (T114, D18). web gets only the public key and its version
# (non-secret) and turns notifications on with the switch; the notifier also gets
# the Key Vault key's URI and its identity, or a local private key file in dev mode.
NOTIFICATIONS_ENABLED_VARIABLE = "NOTIFICATIONS_ENABLED"
NOTIFIER_PUBLIC_KEY_VARIABLE = "NOTIFIER_PUBLIC_KEY"
NOTIFIER_KEY_VERSION_VARIABLE = "NOTIFIER_KEY_VERSION"
NOTIFIER_VAULT_KEY_ID_VARIABLE = "NOTIFIER_VAULT_KEY_ID"
NOTIFIER_DEV_KEY_FILE_VARIABLE = "NOTIFIER_DEV_KEY_FILE"
AZURE_CLIENT_ID_VARIABLE = "AZURE_CLIENT_ID"
# The password expiry estimate (T123, P13 R24-R28): web and the notifier both read
# them. Not `GIU_*` for the same reason as the bot's.
PASSWORD_CYCLE_DAYS_VARIABLE = "PASSWORD_CYCLE_DAYS"
PASSWORD_NOTE_DAYS_VARIABLE = "PASSWORD_NOTE_DAYS"
DEFAULT_PASSWORD_CYCLE_DAYS = 30
DEFAULT_PASSWORD_NOTE_DAYS = 3

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


class Secret[T]:
    """A secret value (password, NT hash, key, token) that prints as `***`.

    `str`, `repr` and format all return `***`, and logging, f-strings, exceptions and
    tracebacks go through them, so the value can't leak by accident. Call
    `get_secret_value()` only where the real value is needed.
    """

    __slots__ = ("_value",)

    def __init__(self, value: T) -> None:
        self._value = value

    def get_secret_value(self) -> T:
        return self._value

    def __repr__(self) -> str:
        return REDACTED

    def __str__(self) -> str:
        return REDACTED

    def __format__(self, format_spec: str) -> str:
        return format(REDACTED, format_spec)


class ConfigError(Exception):
    """A setting is missing or invalid. The message names the variables, not values."""


# The portal serves downlevel markup to browsers it doesn't know (D16), so the
# portal client sends a current desktop Chrome string, the same for every student.
DEFAULT_PORTAL_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class DownloadLimits:
    """Limits for one CMS file download (T029, Q1): size and total time."""

    max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES
    timeout_seconds: float = DEFAULT_DOWNLOAD_TIMEOUT_SECONDS


@dataclass(frozen=True)
class JobLease:
    """How the worker finds jobs left `running` by a worker that died (T110)."""

    lease_seconds: int = DEFAULT_JOB_LEASE_SECONDS
    max_attempts: int = DEFAULT_JOB_MAX_ATTEMPTS

    @property
    def heartbeat_seconds(self) -> float:
        """How often a running job's lease is renewed: six times per lease."""
        return self.lease_seconds / 6


@dataclass(frozen=True)
class PasswordCycle:
    """How long a GIU password lasts, and when AI replies start noting its expiry
    (T123, P13 R24, R27)."""

    cycle_days: int = DEFAULT_PASSWORD_CYCLE_DAYS
    note_days: int = DEFAULT_PASSWORD_NOTE_DAYS


@dataclass(frozen=True)
class Settings:
    database_url: Secret[str]
    giu_username: Secret[str] | None = None
    giu_password: Secret[str] | None = None
    download_limits: DownloadLimits = DownloadLimits()
    giu_hmac_key: Secret[str] | None = None
    cms_paused: bool = False
    """`CMS_PAUSED`: the kill switch's override, on whatever the database says."""
    portal_paused: bool = False
    """`PORTAL_PAUSED`: the portal switch's override (T088 Q3)."""

    def hmac_key(self) -> Secret[bytes]:
        """The server's key for keyed hashes of usernames, required in hosted mode.

        `users` stores HMAC-SHA256(key, username), never the username, so the key
        must stay the same for the life of the database: changing it makes every
        student a new user.
        """
        if self.giu_hmac_key is None:
            raise ConfigError(_missing_message([HMAC_KEY_VARIABLE]))
        if len(self.giu_hmac_key.get_secret_value()) < MIN_HMAC_KEY_LENGTH:
            raise ConfigError(
                f"{HMAC_KEY_VARIABLE} must be at least {MIN_HMAC_KEY_LENGTH} "
                "characters; generate one with "
                '`python -c "import secrets; print(secrets.token_urlsafe(32))"`.'
            )
        return Secret(self.giu_hmac_key.get_secret_value().encode())

    def dev_credentials(self) -> tuple[Secret[str], Secret[str]]:
        """The developer's CMS username and password, required in dev mode only."""
        if self.giu_username is None or self.giu_password is None:
            missing = [
                name
                for name, value in zip(
                    DEV_CREDENTIAL_VARIABLES,
                    (self.giu_username, self.giu_password),
                    strict=True,
                )
                if value is None
            ]
            raise ConfigError(_missing_message(missing))
        return self.giu_username, self.giu_password


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read the settings from `environ` (default: the process environment).

    An empty variable counts as unset. Raises `ConfigError` naming every missing
    required variable, or the variable with an invalid value.
    """
    env = os.environ if environ is None else environ
    missing = [name for name in REQUIRED_VARIABLES if not env.get(name)]
    if missing:
        raise ConfigError(_missing_message(missing))
    return Settings(
        database_url=Secret(env["DATABASE_URL"]),
        giu_username=_read_secret(env, "GIU_USERNAME"),
        giu_password=_read_secret(env, "GIU_PASSWORD"),
        download_limits=load_download_limits(env),
        giu_hmac_key=_read_secret(env, HMAC_KEY_VARIABLE),
        cms_paused=_read_flag(env, "CMS_PAUSED"),
        portal_paused=_read_flag(env, "PORTAL_PAUSED"),
    )


def load_download_limits(environ: Mapping[str, str] | None = None) -> DownloadLimits:
    """The download limits from `MAX_DOWNLOAD_BYTES` and `DOWNLOAD_TIMEOUT_SECONDS`.

    Unset or empty variables keep the defaults (100 MB, 120 s). Raises `ConfigError`
    naming a variable that is not a positive number.
    """
    env = os.environ if environ is None else environ
    max_bytes = load_max_download_bytes(env)
    timeout = _read_positive(env, DOWNLOAD_TIMEOUT_VARIABLE, float)
    return DownloadLimits(
        max_bytes=max_bytes,
        timeout_seconds=(
            DEFAULT_DOWNLOAD_TIMEOUT_SECONDS if timeout is None else timeout
        ),
    )


def load_max_download_bytes(environ: Mapping[str, str] | None = None) -> int:
    """The per-file size limit from `MAX_DOWNLOAD_BYTES` (default 100 MB).

    Shared by CMS downloads and the archive import (P04 R13, T077). Raises
    `ConfigError` naming the variable if it is not a positive whole number.
    """
    env = os.environ if environ is None else environ
    max_bytes = _read_positive(env, MAX_DOWNLOAD_BYTES_VARIABLE, int)
    return DEFAULT_MAX_DOWNLOAD_BYTES if max_bytes is None else max_bytes


def load_job_lease(environ: Mapping[str, str] | None = None) -> JobLease:
    """The job lease from `JOB_LEASE_SECONDS` and `JOB_MAX_ATTEMPTS` (T110).

    Unset or empty variables keep the defaults (180 s, 3 claims). Raises
    `ConfigError` naming a variable that is not a positive whole number.
    """
    env = os.environ if environ is None else environ
    lease = _read_positive(env, JOB_LEASE_VARIABLE, int)
    max_attempts = _read_positive(env, JOB_MAX_ATTEMPTS_VARIABLE, int)
    return JobLease(
        lease_seconds=DEFAULT_JOB_LEASE_SECONDS if lease is None else lease,
        max_attempts=(
            DEFAULT_JOB_MAX_ATTEMPTS if max_attempts is None else max_attempts
        ),
    )


def load_password_cycle(environ: Mapping[str, str] | None = None) -> PasswordCycle:
    """`PASSWORD_CYCLE_DAYS` (default 30) and `PASSWORD_NOTE_DAYS` (default 3).

    Raises `ConfigError` naming a variable that is not a positive whole number, or
    the note days if they aren't fewer than the cycle.
    """
    env = os.environ if environ is None else environ
    cycle = _read_positive(env, PASSWORD_CYCLE_DAYS_VARIABLE, int)
    note = _read_positive(env, PASSWORD_NOTE_DAYS_VARIABLE, int)
    result = PasswordCycle(
        cycle_days=DEFAULT_PASSWORD_CYCLE_DAYS if cycle is None else cycle,
        note_days=DEFAULT_PASSWORD_NOTE_DAYS if note is None else note,
    )
    if result.note_days >= result.cycle_days:
        raise ConfigError(
            f"{PASSWORD_NOTE_DAYS_VARIABLE} must be fewer than "
            f"{PASSWORD_CYCLE_DAYS_VARIABLE}."
        )
    return result


def load_portal_user_agent(environ: Mapping[str, str] | None = None) -> str:
    """The browser `User-Agent` sent to the portal, from `PORTAL_USER_AGENT`.

    One desktop Chrome string for every student (T088 Q6); empty means the
    default.
    """
    env = os.environ if environ is None else environ
    return env.get("PORTAL_USER_AGENT", "").strip() or DEFAULT_PORTAL_USER_AGENT


def load_grade_access(environ: Mapping[str, str] | None = None) -> bool:
    """Dev mode's grades box, `GIU_GRADE_ACCESS` (T093): off unless set to 1,
    true, yes or on. Hosted mode reads it from each student's sign-in instead.

    Raises `ConfigError` for any other value.
    """
    env = os.environ if environ is None else environ
    return _read_flag(env, "GIU_GRADE_ACCESS")


def load_notifications_paused(environ: Mapping[str, str] | None = None) -> bool:
    """`NOTIFICATIONS_PAUSED`: the notifier stays paused whatever the database says.

    Off unless set to 1, true, yes or on; raises `ConfigError` for any other value.
    """
    env = os.environ if environ is None else environ
    return _read_flag(env, NOTIFICATIONS_PAUSED_VARIABLE)


def load_notifications_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """`NOTIFICATIONS_ENABLED`: web offers notifications and writes copies (T114).

    Off unless set to 1, true, yes or on; raises `ConfigError` for any other value.
    When on, web needs `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION` to start
    (`giu_cms_mcp.auth.notifier_vault.load_notifier_public_key`).
    """
    env = os.environ if environ is None else environ
    return _read_flag(env, NOTIFICATIONS_ENABLED_VARIABLE)


def load_telegram_bot_username(environ: Mapping[str, str] | None = None) -> str | None:
    """The notifications bot's username, `TELEGRAM_BOT_USERNAME` (T112), or None.

    Not a secret: web shows it and links to `https://t.me/<username>`. A leading
    `@` is dropped. Raises `ConfigError` unless it is a valid Telegram username.
    """
    env = os.environ if environ is None else environ
    value = env.get(TELEGRAM_BOT_USERNAME_VARIABLE, "").strip().removeprefix("@")
    if not value:
        return None
    if not _TELEGRAM_USERNAME.fullmatch(value):
        raise ConfigError(
            f"{TELEGRAM_BOT_USERNAME_VARIABLE} must be a Telegram username: 5 to 32 "
            "letters, digits or underscores, starting with a letter."
        )
    return value


def load_telegram_bot_token(
    environ: Mapping[str, str] | None = None,
) -> Secret[str] | None:
    """The bot token from BotFather, `TELEGRAM_BOT_TOKEN` (T112), or None.

    Only the notifier has it (Key Vault secret `telegram-bot-token`). Raises
    `ConfigError`, without the value, unless it looks like `<bot id>:<secret>`.
    """
    env = os.environ if environ is None else environ
    if not env.get(TELEGRAM_BOT_TOKEN_VARIABLE, "").strip():
        return None
    token = Secret(env[TELEGRAM_BOT_TOKEN_VARIABLE].strip())
    if not _TELEGRAM_TOKEN.fullmatch(token.get_secret_value()):
        raise ConfigError(
            f"{TELEGRAM_BOT_TOKEN_VARIABLE} must be the token from BotFather: "
            "the bot's ID, a colon, then the secret part."
        )
    return token


def _read_positive[N: (int, float)](
    env: Mapping[str, str], name: str, kind: type[N]
) -> N | None:
    raw = env.get(name)
    if not raw:
        return None
    try:
        value = kind(raw.strip())
    except ValueError:
        raise ConfigError(f"{name} must be a positive number.") from None
    if not value > 0 or value == float("inf"):
        raise ConfigError(f"{name} must be a positive number.")
    return value


def _read_flag(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "").strip().lower()
    if not value or value in _FALSE_VALUES:
        return False
    if value in _TRUE_VALUES:
        return True
    raise ConfigError(f"{name} must be 1, true, yes or on, or 0, false, no or off.")


def _read_secret(env: Mapping[str, str], name: str) -> Secret[str] | None:
    # Wrap on the first read, without binding the plain value to a local name.
    if not env.get(name):
        return None
    return Secret(env[name])


def _missing_message(names: list[str]) -> str:
    return (
        f"Missing required environment variables: {', '.join(names)}. "
        "See docs/engineering/dev-setup.md#environment-variables."
    )
