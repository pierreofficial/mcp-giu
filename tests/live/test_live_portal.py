"""Live smoke test: the portal client logs in with the NT hash and reads Home (T088).

Runs only with `GIU_LIVE=1` (see `conftest.py`). Four GET requests (`/`, its two
redirects to the student home page, then that page again) and nothing else: no
tool page, no form. The
response stays in memory and nothing of it is asserted on or printed. Assertion
messages are written by hand: PYTEST_DONT_REWRITE.
"""

from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.config import Secret
from giu_cms_mcp.portal.client import HOME_PATH, PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch


def test_the_portal_accepts_the_nt_hash_login(
    cms_account: tuple[Secret[str], Secret[str]],
) -> None:
    username, password = cms_account
    client = PortalClient(
        username,
        nt_hash_from_password(password),
        kill_switch=KillSwitch(),
        portal_kill_switch=PortalKillSwitch(),
    )
    try:
        client.login()
        assert client.warm, "the portal session did not start"
        response = client.get(HOME_PATH)
        status = response.status_code
        response.close()
    finally:
        client.close()

    assert status == 200, "the student home page did not load"
