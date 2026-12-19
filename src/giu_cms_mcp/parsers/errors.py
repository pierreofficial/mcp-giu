"""Errors raised by parsers."""


class LayoutChanged(Exception):
    """A CMS page no longer has the structure its parser expects.

    The message names the page type only: never the HTML or anything from it
    (docs/engineering/operations.md#parser-breakage).
    """

    code = "layout_changed"

    def __init__(self, page: str) -> None:
        super().__init__(f"The CMS layout of the {page} page changed.")
        self.page = page
