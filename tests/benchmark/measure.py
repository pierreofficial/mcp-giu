"""How the reading benchmark reads a file and measures it (T083).

A simulated reader calls `read_file` and follows each footer's copy-ready next call
until "End of file", as an assistant should. A ZIP's listing is read first, then each
file in it that the listing marks `read`. A `still_processing` error is retried with
the call it gives. A last chunk that ends "End of file, but … still being read" (OCR
batches still running, T101) is followed by its call to read the pending pages again,
retried while they are still pending. Each call's size is counted in tokens two ways:
characters ÷ 4 (the server's estimate, D14 Q3) and a real tokenizer (`tiktoken`
`o200k_base`) when it is installed and its encoding is available.
"""

import json
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from mcp.types import CallToolResult, TextContent

# A `still_processing` file is retried at most this many times, `RETRY_SECONDS`
# apart, before the read counts as failed.
MAX_RETRIES = 60
RETRY_SECONDS = 5.0
ENCODING = "o200k_base"

# The `read_file` footer: `Showing pages 1–20 of 60. Next: …` before T085, `Read pages
# 1–23 of 60 (38%). Not the end of the file. Next: …` and `… End of file: all 60
# pages read.` since, or `… End of file, but pages 2, 4 are still being read: read
# them again later with `…`.` while OCR batches run (T101). Before `Next` there may be
# a sentence on the images still to come (T147).
_FOOTER = re.compile(
    r"^(?:Showing|Read) (?:pages|slides|page|slide) (\d+)(?:\N{EN DASH}(\d+))? "
    r"of (\d+)(?: \(\d+%\))?\. "
    r"(?:(?:Not the end of the file\. (?:[^`\n]+ (?:still to come|images too)\. )?)?"
    r"(?:Next|(?:Pages?|Slides?) [^:`]+ not read yet): (`+)(.+?)\4"
    r"|End of file(?:\.|: all \d+ (?:pages|slides|page|slide) read\."
    r"|, but [^`\n]+ not read, .+)"
    r"|End of file, but (.+ still being read: .+))$",
    re.MULTILINE,
)
# A chunk's line naming its pages still in OCR (T101).
_PENDING = re.compile(
    r"^_(?:Page|Slide)s? [\d, ]+: (?:OCR still running|image text still being read)",
    re.MULTILINE,
)
_ERROR = re.compile(r"\*\*Error `([a-z_]+)`:\*\*")
_CALL = re.compile(r"`+(read_file\(.*?\))`+")
_ARGUMENT = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|-?\d+|true|false)')
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_ZIP_LISTING = re.compile(r"^# ZIP listing: \d+ files?$", re.MULTILINE)

ToolCall = Callable[[str, dict[str, Any]], Awaitable[CallToolResult]]


def result_text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def estimate_tokens(text: str) -> int:
    """Characters ÷ 4, rounded up: the server's estimate."""
    return math.ceil(len(text) / 4)


class Encoder(Protocol):
    def encode(self, text: str, *, disallowed_special: Any = ...) -> list[int]: ...


class Tokenizer:
    """Counts tokens with `tiktoken` `o200k_base`, loaded on first use. `count`
    returns None when it is turned off, not installed or its encoding can't be
    loaded (it is downloaded once, then cached by tiktoken)."""

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled
        self._encoder: Encoder | None = None
        self._tried = False

    @property
    def name(self) -> str:
        return f"tiktoken {ENCODING}"

    def _load(self) -> Encoder | None:
        if not self._tried:
            self._tried = True
            if self._enabled:
                try:
                    import tiktoken

                    self._encoder = tiktoken.get_encoding(ENCODING)
                except (ImportError, OSError, ValueError):
                    # Not installed, or the encoding could not be downloaded.
                    self._encoder = None
        return self._encoder

    def count(self, text: str) -> int | None:
        encoder = self._load()
        if encoder is None:
            return None
        return len(encoder.encode(text, disallowed_special=()))


@dataclass(frozen=True)
class Call:
    """One `read_file` call: the size of what it returned, how long it took, and
    the pages it showed (`first`-`last` of `total`), or its error code."""

    chars: int
    tokens: int
    real_tokens: int | None
    seconds: float
    first: int | None = None
    last: int | None = None
    total: int | None = None
    error: str | None = None
    # A call reading pages again once their OCR is done (T101).
    again: bool = False


@dataclass
class FileRead:
    """A full read of one file: every call, the text each returned (kept in
    memory for the lossless check, never printed), the ZIP inner paths read and
    each document's page count (the file, or a ZIP's listing and each file in it).
    `error` is the error code that stopped it, if one did."""

    calls: list[Call] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    inner_paths: list[str] = field(default_factory=list)
    document_pages: list[int] = field(default_factory=list)
    error: str | None = None
    # Wall time of the whole read, waits between retries included.
    elapsed: float = 0.0

    @property
    def tokens(self) -> int:
        return sum(call.tokens for call in self.calls)

    @property
    def real_tokens(self) -> int | None:
        counts = [call.real_tokens for call in self.calls]
        return None if None in counts else sum(c for c in counts if c is not None)

    @property
    def seconds(self) -> float:
        return sum(call.seconds for call in self.calls)

    @property
    def pages_read(self) -> int:
        return sum(
            call.last - call.first + 1
            for call in self.calls
            if call.first is not None and call.last is not None and not call.again
        )

    @property
    def pages_total(self) -> int:
        """The pages of every document read: the file, or a ZIP's listing and each
        file in it."""
        return sum(self.document_pages)


def parse_call(text: str) -> dict[str, Any] | None:
    """The arguments of the first copy-ready `read_file(...)` call in `text`."""
    found = _CALL.search(text)
    if found is None:
        return None
    return {
        name: json.loads(value) for name, value in _ARGUMENT.findall(found.group(1))
    }


def error_code(text: str) -> str | None:
    found = _ERROR.search(text)
    return found.group(1) if found else None


def zip_listing_paths(listing: str) -> list[str]:
    """The paths a ZIP listing (Markdown table rows) marks `read`."""
    paths = []
    for line in listing.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in _CELL_SPLIT.split(line)[1:-1]]
        if len(cells) == 4 and cells[3] == "read":
            paths.append(cells[0].replace("\\|", "|"))
    return paths


async def read_fully(
    call_tool: ToolCall,
    arguments: dict[str, Any],
    tokenizer: Tokenizer,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> FileRead:
    """Read the file `arguments` names from page 1 to "End of file", and every
    readable file in it if it is a ZIP. `sleep` waits before a `still_processing`
    retry or reading pages still in OCR again (in fixture mode it runs the next
    worker job)."""
    read = FileRead()
    started = time.perf_counter()
    documents = [dict(arguments)]
    while documents and read.error is None:
        start = documents.pop(0)
        shown = await _read_document(call_tool, start, tokenizer, read, sleep)
        if "inner_path" not in start and _ZIP_LISTING.search(shown):
            for path in zip_listing_paths(shown):
                read.inner_paths.append(path)
                documents.append({**arguments, "inner_path": path})
    read.elapsed = time.perf_counter() - started
    return read


async def _read_document(
    call_tool: ToolCall,
    arguments: dict[str, Any],
    tokenizer: Tokenizer,
    read: FileRead,
    sleep: Callable[[float], Awaitable[None]] | None,
) -> str:
    """Read one document (a file, a ZIP's listing or a file in a ZIP) into `read`;
    returns the text its calls returned, joined."""
    current: dict[str, Any] | None = arguments
    retries = 0
    again = False
    shown: list[str] = []
    while current is not None:
        started = time.perf_counter()
        result = await call_tool("read_file", current)
        seconds = time.perf_counter() - started
        text = result_text(result)
        tokens, real = estimate_tokens(text), tokenizer.count(text)
        code = error_code(text) if result.is_error else None
        if result.is_error:
            read.calls.append(
                Call(len(text), tokens, real, seconds, error=code or "error")
            )
            retry = parse_call(text)
            if code == "still_processing" and retry and retries < MAX_RETRIES:
                retries += 1
                if sleep is not None:
                    await sleep(RETRY_SECONDS)
                current = retry
                continue
            read.error = code or "error"
            return "\n".join(shown)
        read.outputs.append(text)
        shown.append(text)
        footer = _FOOTER.search(text)
        if footer is None:
            # A file with no text: one call, no footer.
            read.calls.append(Call(len(text), tokens, real, seconds))
            read.document_pages.append(0)
            return "\n".join(shown)
        first, last, total = (
            int(footer.group(1)),
            int(footer.group(2) or footer.group(1)),
            int(footer.group(3)),
        )
        if len(shown) == 1:
            read.document_pages.append(total)
        read.calls.append(
            Call(len(text), tokens, real, seconds, first, last, total, again=again)
        )
        later = parse_call(footer.group(6)) if footer.group(6) else None
        if later is not None and later.get("inner_path") != arguments.get("inner_path"):
            # A ZIP listing naming its files still in OCR: each is read in turn.
            later = None
        if later is None and again and _PENDING.search(text):
            later = current
        if later is not None:
            if retries >= MAX_RETRIES:
                read.error = "not_complete"
                return "\n".join(shown)
            retries += 1
            if sleep is not None:
                await sleep(RETRY_SECONDS)
            current, again = later, True
            continue
        current = parse_call(footer.group(0)) if footer.group(5) and not again else None
    return "\n".join(shown)
