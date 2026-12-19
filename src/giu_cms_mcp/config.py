"""Settings from environment variables, and the `Secret` type for secret values.

Variables are listed in docs/engineering/dev-setup.md#environment-variables.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass

REDACTED = "***"

REQUIRED_VARIABLES = ("DATABASE_URL",)
DEV_CREDENTIAL_VARIABLES = ("GIU_USERNAME", "GIU_PASSWORD")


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
    """A required setting is missing. The message names the variables, not values."""


@dataclass(frozen=True)
class Settings:
    database_url: Secret[str]
    giu_username: Secret[str] | None = None
    giu_password: Secret[str] | None = None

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
    required variable.
    """
    env = os.environ if environ is None else environ
    missing = [name for name in REQUIRED_VARIABLES if not env.get(name)]
    if missing:
        raise ConfigError(_missing_message(missing))
    return Settings(
        database_url=Secret(env["DATABASE_URL"]),
        giu_username=_read_secret(env, "GIU_USERNAME"),
        giu_password=_read_secret(env, "GIU_PASSWORD"),
    )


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
