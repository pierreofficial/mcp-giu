"""Markdown helpers with no tool or server imports, so parsers and the notifier
can build the same Markdown as the tools. `tools.output` re-exports them."""

import re


class Markdown(str):
    """Text that is already Markdown. Helpers don't escape it again."""

    __slots__ = ()


# Markdown --------------------------------------------------------------------

_SPECIAL = re.compile(
    r"[\\`*\[\]<|~]"  # always special inline (`<` would start HTML)
    r"|&(?=#?\w+;)"  # `&` only where it would start an entity
    r"|(?<![^\W_])_|_(?![^\W_])"  # `_` except inside a word, where it is literal
)


def escape_markdown(text: str) -> Markdown:
    """`text` as one line of plain Markdown: nothing in it is formatting or HTML.

    Whitespace, including line breaks, collapses to single spaces.
    """
    return Markdown(_SPECIAL.sub(lambda m: "\\" + m.group(), " ".join(text.split())))


def _inline(text: str) -> Markdown:
    return text if isinstance(text, Markdown) else escape_markdown(text)


def code(text: str) -> Markdown:
    """`text` as an inline code span, whatever backticks it contains."""
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    pad = (
        text.startswith("`")
        or text.endswith("`")
        or (text.startswith(" ") and text.endswith(" ") and text.strip() != "")
    )
    space = " " if pad else ""
    return Markdown(f"{fence}{space}{text}{space}{fence}")


def heading(text: str, level: int = 2) -> Markdown:
    """A one-line heading. Plain `text` is escaped."""
    if not 1 <= level <= 6:
        raise ValueError(f"heading level must be 1 to 6, not {level}")
    # A trailing run of `#` would be read as the heading's closing sequence.
    content = re.sub(r"#+$", lambda m: "\\" + m.group(), _inline(text))
    if "\n" in content or not content.strip():
        raise ValueError("a heading is one non-empty line")
    return Markdown(f"{'#' * level} {content}")
