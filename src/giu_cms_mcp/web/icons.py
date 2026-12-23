"""The brand icons at the root of the server's address (T131).

AI apps and browsers look for a connector's icon on its own domain: the icons in
the MCP `initialize` answer (`serverInfo.icons`, `giu_cms_mcp.server.ICON_FILES`)
point here, browsers ask for `/favicon.ico`, and the login and disconnect pages
link `HEAD_LINKS`, including the web app manifest. The files are copies of the
website's icons and manifest (`site/public/`, plus `icon-128.png`, the inline
`serverInfo` icon, docs/brand/brand-guidelines.md#7-connector-and-app-icons),
packaged under `assets/icons/` so the image holds them.

The routes need no authentication and read nothing per user. Responses are
cached for a day and carry `X-Content-Type-Options: nosniff` and a CSP that
allows nothing, so the SVG can't load or run anything when opened directly.
"""

from importlib import resources

from starlette.requests import Request
from starlette.responses import Response

from giu_cms_mcp.server import GiuServer

ICONS = {
    "favicon.ico": "image/x-icon",
    "favicon.svg": "image/svg+xml",
    "apple-touch-icon.png": "image/png",
    "icon-128.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "maskable-512.png": "image/png",
    "site.webmanifest": "application/manifest+json",
}
"""Each icon (and the web app manifest that lists them) served at `/<name>`,
with its media type."""

HEAD_LINKS = (
    '<link rel="icon" href="/favicon.ico" sizes="48x48">'
    '<link rel="icon" href="/favicon.svg" type="image/svg+xml">'
    '<link rel="apple-touch-icon" href="/apple-touch-icon.png">'
    '<link rel="manifest" href="/site.webmanifest">'
)
"""The `<head>` links of the server's pages, as on the website."""

_HEADERS = {
    "cache-control": "public, max-age=86400",
    "content-security-policy": "default-src 'none'",
    "x-content-type-options": "nosniff",
}


def _icon(name: str) -> bytes:
    return (
        resources.files("giu_cms_mcp.web")
        .joinpath("assets", "icons", name)
        .read_bytes()
    )


def add_icons(server: GiuServer) -> None:
    """Serve every icon in `ICONS` at `/<name>`."""
    for name, media_type in ICONS.items():
        _add_icon(server, name, _icon(name), media_type)


def _add_icon(server: GiuServer, name: str, body: bytes, media_type: str) -> None:
    # The SDK's `custom_route` has no return annotation.
    @server.custom_route(  # type: ignore[untyped-decorator]
        f"/{name}", methods=["GET"], include_in_schema=False
    )
    async def icon(_: Request) -> Response:
        return Response(body, media_type=media_type, headers=_HEADERS)
