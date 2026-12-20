"""Parse a course's group chat: its page and its two read PageMethods.

The chat page (`Chat/StnGroupChat.aspx?id=&sid=`) holds, in hidden inputs found
by plain `id`, the values both PageMethods take as their JSON body
(docs/engineering/cms-reference.md#group-chat-chatstngroupchataspx). Three of
them identify the student, so `ChatPage` keeps them out of its `repr`.

`GetallPosts` and `getolderposts` answer `{"d": <string>}`. `d` is `End` when
there are no older posts, or HTML: one `div.chat-box-wrapper` holding one
`.maincardchat[data-id]` per post. An empty chat is the wrapper alone. In a
post, `#C{postId}` holds the text; the sender is the `small` just before it and
the time (`M/D/YYYY h:mm:ss AM`) the `small` just after it.

The post markup is **assumed**: every chat seen live was empty (T024). So the
parser is strict. HTML with anything in it but no post that parses, a post
without its text, sender or time, or a time in another format raises
`LayoutChanged`, which alerts, rather than showing an empty or partial chat.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.cms.error_page import NotFound, is_error_page
from giu_cms_mcp.parsers.course_table import integer
from giu_cms_mcp.parsers.errors import LayoutChanged

PAGE = "group_chat"
CHAT_PATH = "/apps/student/Chat/StnGroupChat.aspx"
GET_ALL_POSTS_PATH = f"{CHAT_PATH}/GetallPosts"
GET_OLDER_POSTS_PATH = f"{CHAT_PATH}/getolderposts"

_END = "End"
_DELETED = "This message has been deleted"
_DATE_FORMAT = "%m/%d/%Y %I:%M:%S %p"


@dataclass(frozen=True)
class ChatPage:
    """The values the chat's PageMethods take, from the chat page.

    `group`, `user_encrypted` and `user_id` identify the student: never log them.
    """

    course_id: int
    season_id: int
    group: str = field(repr=False)
    user_encrypted: str = field(repr=False)
    user_id: str = field(repr=False)

    def posts_body(self) -> dict[str, object]:
        """The JSON body of `GetallPosts`."""
        return {
            "courseid": str(self.course_id),
            "seasonid": str(self.season_id),
            "group": self.group,
            "userencrypted": self.user_encrypted,
            "userid": self.user_id,
        }

    def older_posts_body(self, before: int) -> dict[str, object]:
        """The JSON body of `getolderposts`: the posts older than post `before`."""
        return {"id": before, **self.posts_body()}


@dataclass(frozen=True)
class ChatPost:
    """One chat post, as the CMS shows it."""

    post_id: int
    sender: str
    """As the CMS shows it."""
    posted_at: datetime
    """As the CMS shows it; the time zone is not known."""
    text: str
    """Plain text, one line per line of the post; empty when `deleted`."""
    deleted: bool = False


@dataclass(frozen=True)
class ChatPosts:
    """One PageMethod answer: some posts, or the end of the chat."""

    posts: tuple[ChatPost, ...]
    end: bool = False
    """True when `getolderposts` answered `End`: nothing older."""


def chat_page_path(course_id: int, season_id: int) -> str:
    """The chat page's path for a course in a season, with its query string."""
    return f"{CHAT_PATH}?id={course_id}&sid={season_id}"


def parse_chat_page(html: str) -> ChatPage:
    """Read the PageMethods' values from the chat page's hidden inputs."""
    if is_error_page(html):
        raise NotFound()
    soup = BeautifulSoup(html, "lxml")
    return ChatPage(
        course_id=integer(_hidden(soup, "HiddenFieldcourseid"), PAGE),
        season_id=integer(_hidden(soup, "HiddenFieldseasonid"), PAGE),
        group=_hidden(soup, "HiddenFieldgroupID"),
        user_encrypted=_hidden(soup, "HiddenFieldstaffIdEncrypted"),
        user_id=str(integer(_hidden(soup, "HiddenFieldstaffid"), PAGE)),
    )


def _hidden(soup: BeautifulSoup, element_id: str) -> str:
    found = soup.find("input", id=element_id)
    if not isinstance(found, Tag):
        raise LayoutChanged(PAGE)
    value = found.get("value")
    if not isinstance(value, str) or not value.strip():
        raise LayoutChanged(PAGE)
    return value.strip()


def parse_posts(body: str) -> ChatPosts:
    """Parse a `GetallPosts` or `getolderposts` response body (JSON).

    Posts come back in the order the CMS sent them.
    """
    try:
        data = json.loads(body)
    except ValueError:
        raise LayoutChanged(PAGE) from None
    if not isinstance(data, dict) or not isinstance(data.get("d"), str):
        raise LayoutChanged(PAGE)
    html: str = data["d"]
    if html.strip() == _END:
        return ChatPosts(posts=(), end=True)
    soup = BeautifulSoup(html, "lxml")
    cards = [c for c in soup.find_all(class_="maincardchat") if isinstance(c, Tag)]
    if cards:
        return ChatPosts(posts=tuple(_post(card) for card in cards))
    if not _is_empty_chat(soup):
        # Something is there, but no post in the expected markup.
        raise LayoutChanged(PAGE)
    return ChatPosts(posts=())


def _is_empty_chat(soup: BeautifulSoup) -> bool:
    """True for nothing, or empty `div.chat-box-wrapper` elements only."""
    if soup.get_text().strip():
        return False
    elements = [t for t in soup.find_all(True) if t.name not in ("html", "body")]
    return all(
        t.name == "div" and "chat-box-wrapper" in (t.get("class") or [])
        for t in elements
    )


def _post(card: Tag) -> ChatPost:
    data_id = card.get("data-id")
    if not isinstance(data_id, str):
        raise LayoutChanged(PAGE)
    post_id = integer(data_id.strip(), PAGE)
    box = card.find(id=f"C{post_id}")
    if not isinstance(box, Tag):
        raise LayoutChanged(PAGE)
    sender_tag = box.find_previous_sibling("small")
    time_tag = box.find_next_sibling("small")
    if not isinstance(sender_tag, Tag) or not isinstance(time_tag, Tag):
        raise LayoutChanged(PAGE)
    sender = " ".join(sender_tag.get_text(" ").split())
    if not sender:
        raise LayoutChanged(PAGE)
    try:
        posted_at = datetime.strptime(
            " ".join(time_tag.get_text(" ").split()), _DATE_FORMAT
        )
    except ValueError:
        raise LayoutChanged(PAGE) from None
    text = _text(box)
    deleted = text == _DELETED
    return ChatPost(
        post_id=post_id,
        sender=sender,
        posted_at=posted_at,
        text="" if deleted else text,
        deleted=deleted,
    )


def _text(box: Tag) -> str:
    """The post's text: `<br>` and blocks become line breaks, spaces collapse."""
    for br in box.find_all("br"):
        br.replace_with("\n")
    lines = [" ".join(line.split()) for line in box.get_text(" ").split("\n")]
    return "\n".join(line for line in lines if line)
