"""Reading a seasonal student-portal service page that loaded (T095).

A closed service never gets here: the portal redirects it to
`SystemMessage.aspx` and the client raises `PortalServiceClosed`. A page that
loads means the service is open, with two exceptions found in the live check
of 2026-12-21:

- Summer registration always loads. Its per-round labels say whether each round
  is open ("Registration for Round 2 is not currently avaliable, deadline
  reached"). When every round says "not currently", the service is closed with
  those labels as the reason; otherwise it is open and they are its notes.
- The remarking page carries a "Session expired" banner
  (`div#divSessionExpired`). It is a hidden template its script shows when a
  submit fails, not a service state (T095 Q2, revised). Hidden, the page is
  open; rendered visible, the state is unknown.

The exam-excuse pages say "No Courses Found" when the student has no exam to
excuse; that label becomes a note.

Nothing in a page is followed or submitted. Only fixed labels are read; the
student's own details on the page are not.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.errors import LayoutChanged

type ServiceState = Literal["open", "closed", "unknown"]

MAX_NOTE_LENGTH = 200
"""Like the client's `MAX_REASON_LENGTH`: portal text is shortened to this."""

REMARKING_BANNER_ID = "divSessionExpired"
UNKNOWN_NOTE = (
    "The page shows a warning banner, so whether requests are accepted can't be "
    "read. Check the portal."
)

_ROUND_SELECT = re.compile(r"DropDownListround$")
_ROUND_LABEL = re.compile(r"LabelRoundelagiable_[0-9]+$")
_NO_EXAMS_LABEL = re.compile(r"lbl_err_allowed_exams$")
_HIDDEN = re.compile(r"display\s*:\s*none", re.IGNORECASE)
_NOT_AVAILABLE = "not currently"


@dataclass(frozen=True)
class PageState:
    """What a service page that loaded says about the service."""

    state: ServiceState
    reason: str = ""
    """For "closed": the portal's own words."""
    notes: list[str] = field(default_factory=list)
    """Labels worth passing on for an open or unknown service."""


def open_page_state(kind: str, html: str) -> PageState:
    """The state of a service page of `kind` that loaded with `html`.

    `kind` is "summer_registration", "remarking", "exam_excuse" or "plain".
    Raises `LayoutChanged` when a page lacks the element its reading relies on.
    """
    soup = BeautifulSoup(html, "lxml")
    if kind == "summer_registration":
        return _summer_registration(soup)
    if kind == "remarking":
        return _remarking(soup)
    if kind == "exam_excuse":
        label = soup.find(id=_NO_EXAMS_LABEL)
        note = _text(label) if isinstance(label, Tag) else ""
        return PageState("open", notes=[note] if note else [])
    return PageState("open")


def _summer_registration(soup: BeautifulSoup) -> PageState:
    if soup.find("select", id=_ROUND_SELECT) is None:
        raise LayoutChanged("portal summer registration")
    labels = [
        text
        for label in soup.find_all(id=_ROUND_LABEL)
        if isinstance(label, Tag) and (text := _text(label))
    ]
    if labels and all(_NOT_AVAILABLE in label.casefold() for label in labels):
        return PageState("closed", reason=_short(" ".join(labels)))
    return PageState("open", notes=labels)


def _remarking(soup: BeautifulSoup) -> PageState:
    banner = soup.find(id=REMARKING_BANNER_ID)
    if not isinstance(banner, Tag):
        raise LayoutChanged("portal remarking request")
    style = banner.get("style")
    if isinstance(style, str) and _HIDDEN.search(style):
        return PageState("open")
    return PageState("unknown", notes=[UNKNOWN_NOTE])


def _text(tag: Tag) -> str:
    return _short(tag.get_text(" "))


def _short(text: str) -> str:
    return " ".join(text.split())[:MAX_NOTE_LENGTH]
