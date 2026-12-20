"""The portal's own kill switch (T088 Q3): pauses portal traffic only.

It works like the CMS kill switch (`giu_cms_mcp.cms.kill_switch`), from
`PORTAL_PAUSED` at start-up or the `portal_paused` row of the `settings` table,
read again at most every second. The CMS kill switch keeps stopping both: the
portal client checks both switches before it sends anything.

Each process logs `portal_switch_on` and `portal_switch_off` when it sees the
switch change, and `portal_request_paused` for every request it refuses. Tools
return the `cms_paused` error either way (T088 Q4).
"""

import threading

from giu_cms_mcp.cms.kill_switch import (
    CONNECT_TIMEOUT_SECONDS,
    CmsPausedError,
    KillSwitch,
)
from giu_cms_mcp.config import Settings
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.settings import read_portal_paused


class PortalPausedError(CmsPausedError):
    """The portal switch is on: nothing was sent to the portal."""

    message = "Portal traffic is paused by the portal switch; nothing was sent."


class PortalKillSwitch(KillSwitch):
    """Whether portal traffic is paused, from `PORTAL_PAUSED` and the database."""

    on_event = "portal_switch_on"
    off_event = "portal_switch_off"
    request_paused_event = "portal_request_paused"
    error = PortalPausedError

    @classmethod
    def from_settings(cls, settings: Settings) -> "PortalKillSwitch":
        """The switch for a web or dev-mode process: `PORTAL_PAUSED`, then the database."""
        engine = create_engine(settings, connect_timeout=CONNECT_TIMEOUT_SECONDS)
        return cls(lambda: read_portal_paused(engine), forced=settings.portal_paused)


_current = PortalKillSwitch()
_current_lock = threading.Lock()


def current_portal_kill_switch() -> PortalKillSwitch:
    """The process's portal switch; off until `configure_portal_kill_switch`."""
    with _current_lock:
        return _current


def configure_portal_kill_switch(switch: PortalKillSwitch) -> PortalKillSwitch:
    """Make `switch` the process's portal switch. Returns the previous one.

    Called next to `configure_kill_switch`. A switch forced on by
    `PORTAL_PAUSED` is logged here as `portal_switch_on`.
    """
    global _current
    with _current_lock:
        previous, _current = _current, switch
    if switch.forced:
        switch.announce_forced()
    return previous
