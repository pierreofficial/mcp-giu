"""Read a portal page's WebForms form for a dropdown postback (T096, D16 option C).

The portal client calls `read_postback_form` on the page it just read (the GET,
or the previous step of a chained dropdown). It takes the page's state fields
(`__VIEWSTATE`, `__VIEWSTATEGENERATOR`, `__EVENTVALIDATION`) and the options of
each dropdown that has an allowed postback on that page, and returns them with
the `PostbackGrant` that `check_request` needs to let the POST through. Nothing
else on the page is read: other fields are never sent.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.allow_list import (
    STATE_FIELDS,
    PostbackGrant,
    normalize_path,
    postback_targets,
)

POSTBACK_PAGE = "portal postback"


@dataclass(frozen=True)
class Option:
    """One `<option>` of a dropdown: the value posted and its text (whitespace folded)."""

    value: str
    text: str


@dataclass(frozen=True)
class PostbackForm:
    """A page's postback form: what may be posted back, and every allowed dropdown.

    `dropdowns` holds the options of each dropdown with an allowed postback on
    the page, in page order, including disabled ones; `locked` names the
    disabled ones (`disabled`, or ASP.NET's `aspNetDisabled` class). A browser
    doesn't submit a disabled dropdown, so the grant has no options for them.
    """

    grant: PostbackGrant
    dropdowns: Mapping[str, tuple[Option, ...]]
    locked: frozenset[str]


def read_postback_form(path: str, html: str, *, after: str | None) -> PostbackForm:
    """The postback form of the page at `path`, read from its `html`.

    `after` is the target of the postback that produced `html` (None for a GET).
    Raises `LayoutChanged` when a state field is missing.
    """
    page = normalize_path(path)
    if page is None:
        raise ValueError("not a portal page path")
    soup = BeautifulSoup(html, "lxml")
    state: dict[str, str] = {}
    for state_field in STATE_FIELDS:
        field = soup.find("input", attrs={"name": state_field})
        if not isinstance(field, Tag):
            raise LayoutChanged(POSTBACK_PAGE)
        state[state_field] = _attribute(field, "value") or ""

    targets = postback_targets(path)
    dropdowns: dict[str, tuple[Option, ...]] = {}
    options: dict[str, frozenset[str]] = {}
    locked: set[str] = set()
    for select in soup.find_all("select"):
        name = _attribute(select, "name")
        if name is None or name not in targets or name in dropdowns:
            continue
        dropdown = tuple(_option(option) for option in select.find_all("option"))
        dropdowns[name] = dropdown
        if _is_disabled(select):
            locked.add(name)
        else:
            options[name] = frozenset(option.value for option in dropdown)
    grant = PostbackGrant(page=page, after=after, state=state, options=options)
    return PostbackForm(grant=grant, dropdowns=dropdowns, locked=frozenset(locked))


def shows_choice(html: str, target: str, value: str) -> bool:
    """Whether the page marks `value`, and nothing else, as chosen in `target`."""
    select = BeautifulSoup(html, "lxml").find("select", attrs={"name": target})
    if not isinstance(select, Tag):
        return False
    return [
        _option(option).value
        for option in select.find_all("option")
        if option.has_attr("selected")
    ] == [value]


def _option(option: Tag) -> Option:
    text = " ".join(option.get_text().split())
    # Without a value attribute a browser posts the option's text.
    value = _attribute(option, "value")
    return Option(value=text if value is None else value, text=text)


def _is_disabled(select: Tag) -> bool:
    raw = select.get("class")
    classes = raw.split() if isinstance(raw, str) else list(raw or ())
    return select.has_attr("disabled") or "aspNetDisabled" in classes


def _attribute(tag: Tag, name: str) -> str | None:
    value = tag.get(name)
    return value if isinstance(value, str) else None
