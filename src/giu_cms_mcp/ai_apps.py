"""What the student's AI app does with images in tool replies (T149, D14).

The app is known by the name it registered its OAuth client with. The names and what
each app shows come from the owner's tests in the real apps (2026-12). An app that isn't
listed gets the images in both `read_file` and `view_page`, as every app did before.
"""

from collections.abc import Awaitable, Callable
from typing import Literal

type ImageMode = Literal["attached", "on_request", "none"]
"""`attached`: `read_file` attaches the important pages. `on_request`: the AI only sees
the images of `view_page`, so `read_file` names the pages with one call that opens them.
`none`: the AI sees no image of a tool reply, so none is sent and the reply says so."""

type ClientName = Callable[[], Awaitable[str | None]]
"""The name of the app that sent the current request, if it is known."""

IMAGE_MODES: dict[str, ImageMode] = {
    "chatgpt": "on_request",
    # Gemini's app. Google's public pages don't say whether it shows images from MCP
    # servers; in the owner's test it didn't.
    "google": "none",
}


def image_mode(client_name: str | None) -> ImageMode:
    return IMAGE_MODES.get((client_name or "").strip().casefold(), "attached")
