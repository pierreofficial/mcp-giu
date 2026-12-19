"""The worker's settings: `DATABASE_URL` only (D09).

The worker never reads the CMS credentials. It refuses to start if any `GIU_*`
variable is set, so a misconfigured container fails loudly instead of holding them.
"""

import os
from collections.abc import Mapping

from giu_cms_mcp.config import ConfigError, Secret, Settings

FORBIDDEN_PREFIX = "GIU_"


def load_worker_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Settings with `DATABASE_URL` and no credentials.

    Raises `ConfigError` naming (never printing) any `GIU_*` variable that is set, or
    a missing `DATABASE_URL`.
    """
    env = os.environ if environ is None else environ
    forbidden = sorted(
        name for name in env if name.upper().startswith(FORBIDDEN_PREFIX)
    )
    if forbidden:
        raise ConfigError(
            "The worker must not get CMS credentials (D09). "
            f"Remove these environment variables: {', '.join(forbidden)}."
        )
    if not env.get("DATABASE_URL"):
        raise ConfigError(
            "Missing required environment variables: DATABASE_URL. "
            "See docs/engineering/dev-setup.md#environment-variables."
        )
    return Settings(database_url=Secret(env["DATABASE_URL"]))
