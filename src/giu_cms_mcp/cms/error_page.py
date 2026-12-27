"""Detect the CMS's generic error page, which it serves with HTTP 200.

A missing page ("The file '...' does not exist.") and a page that fails on the
server, such as a course page with an unknown course ID, both return the same
error page with status 200 (docs/engineering/cms-reference.md#error-page-detection).
The status code can't be trusted, so the client checks every HTML response for
the page's structure before any parser sees it, and raises `NotFound`.

The page shows the server's exception and stack trace. None of it is kept: the
error carries a fixed message.
"""

import re

import requests

_HEADING = re.compile(r"An error has occurred", re.IGNORECASE)
_DETAILS = re.compile(r"""(?<![\w-])id\s*=\s*["']?lasterror2\b""", re.IGNORECASE)


class NotFound(Exception):
    """The CMS answered with its error page: the page doesn't exist."""

    code = "not_found"

    def __init__(self) -> None:
        super().__init__("The CMS page does not exist.")


def is_error_page(html: str) -> bool:
    """True if `html` is the CMS's generic error page.

    Both parts must be present: the "An error has occurred" heading and the
    `#lasterror2` block that holds the exception. Text alone could appear in a
    course announcement.
    """
    # The heading first: it is the cheaper search, and almost no page has it.
    return bool(_HEADING.search(html)) and bool(_DETAILS.search(html))


def check_response(response: requests.Response) -> None:
    """Raise `NotFound` if `response` is a 200 HTML response with the error page.

    Other responses (redirects, errors, file downloads) are left alone.
    """
    if response.status_code != 200:
        return
    content_type = response.headers.get("Content-Type", "text/html")
    if "html" not in content_type.lower():
        return
    if is_error_page(response.text):
        raise NotFound()
