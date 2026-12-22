"""Links to the public website (T107, P12 R6 and R14, D17).

The privacy page and the home page live on the website at `SITE_URL`, not on this
server. The login, consent and disconnect pages link there, and `GET /privacy` and
`GET /` redirect there, so a student who opens the server's address in a browser
lands on the website. The redirects are `302`, not `301`, so browsers don't keep
them when `SITE_URL` changes (T108).
"""

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from giu_cms_mcp.server import GiuServer

PRIVACY_PATH = "/privacy"
"""The server path that redirects to the website's privacy page."""
HOME_PATH = "/"


def privacy_url(site_url: str) -> str:
    """The website's privacy page. Its headings set anchors like `#password`."""
    return f"{site_url}/privacy/"


def home_url(site_url: str) -> str:
    return f"{site_url}/"


def notifications_url(site_url: str) -> str:
    """The website's Telegram notifications page: what is sent, and the risk (T125)."""
    return f"{site_url}/notifications/"


def add_website_redirects(server: GiuServer, site_url: str) -> None:
    """Redirect `GET /privacy` and `GET /` to the website at `site_url`."""

    # The SDK's `custom_route` has no return annotation.
    @server.custom_route(  # type: ignore[untyped-decorator]
        PRIVACY_PATH, methods=["GET"], include_in_schema=False
    )
    async def privacy(_: Request) -> Response:
        return RedirectResponse(privacy_url(site_url), status_code=302)

    @server.custom_route(  # type: ignore[untyped-decorator]
        HOME_PATH, methods=["GET"], include_in_schema=False
    )
    async def home(_: Request) -> Response:
        return RedirectResponse(home_url(site_url), status_code=302)
