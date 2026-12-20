"""A readable diff between two versions of a course's announcements block (T045).

Both versions are the Markdown of `parsers.announcements.announcements_markdown`
(empty when the block shows nothing). The diff is a Markdown list, one line per
change, for the student to read:

- a paragraph or list line: `Added: …`, `Removed: …` or `Changed: old → new`;
- a table, per row, keyed by its first cell: `Dr. Ahmed row: Sun 10 → Tue 12`
  (only the cells that changed), `Added row: …`, `Removed row: …`.

Lines are compared as whole lines, so an edit inside a long paragraph shows the
paragraph before and after.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

ONLY_FORMATTING = "- Only the formatting changed."
"""The diff of two versions whose text is the same line for line."""

_EMPTY_CELL = "(empty)"
_TABLE_ROW = re.compile(r"^\|.*\|$")
_SEPARATOR_ROW = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+$")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_HEADING_MARK = re.compile(r"^#{1,6}\s+")
_BULLET = re.compile(r"^[-+*]\s+")
_QUOTE = re.compile(r"^(?:>\s?)+")


@dataclass(frozen=True)
class _Table:
    rows: tuple[tuple[str, ...], ...]
    """The header row first, then the body rows; separator rows are left out."""


type _Unit = str | _Table


def diff_announcements(old: str, new: str) -> str | None:
    """The changes from `old` to `new` as a Markdown list, or `None` if they are equal.

    Versions that differ only in formatting (spacing, line breaks between the same
    lines) give `ONLY_FORMATTING`.
    """
    if old == new:
        return None
    lines = _diff_units(_units(old), _units(new))
    return "\n".join(f"- {line}" for line in lines) if lines else ONLY_FORMATTING


def _units(markdown: str) -> list[_Unit]:
    """Each non-empty text line, and each table as one unit, in order."""
    units: list[_Unit] = []
    table: list[tuple[str, ...]] = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if _TABLE_ROW.match(line):
            if not _SEPARATOR_ROW.match(line):
                table.append(_cells(line))
            continue
        if table:
            units.append(_Table(tuple(table)))
            table = []
        text = _text(line)
        if text:
            units.append(text)
    if table:
        units.append(_Table(tuple(table)))
    return units


def _text(line: str) -> str:
    """A line without its Markdown block markers and trailing hard break."""
    line = _QUOTE.sub("", line)
    line = _HEADING_MARK.sub("", line)
    line = _BULLET.sub("", line)
    if line.endswith("\\") and not line.endswith("\\\\"):
        line = line[:-1]
    return line.strip()


def _cells(line: str) -> tuple[str, ...]:
    return tuple(cell.strip() for cell in _UNESCAPED_PIPE.split(line[1:-1]))


def _diff_units(old: Sequence[_Unit], new: Sequence[_Unit]) -> list[str]:
    lines: list[str] = []
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        lines += _replace(old[i1:i2], new[j1:j2])
    return lines


def _replace(old: Sequence[_Unit], new: Sequence[_Unit]) -> list[str]:
    """The lines for a run of old units replaced by new ones (either may be empty).

    Tables are paired in order and compared row by row; text lines are paired
    one to one when both sides have as many, otherwise listed as removed and added.
    """
    old_tables = [u for u in old if isinstance(u, _Table)]
    new_tables = [u for u in new if isinstance(u, _Table)]
    old_text = [u for u in old if isinstance(u, str)]
    new_text = [u for u in new if isinstance(u, str)]
    lines: list[str] = []
    if len(old_text) == len(new_text):
        lines += [
            f"Changed: {a} → {b}" for a, b in zip(old_text, new_text, strict=True)
        ]
    else:
        lines += [f"Removed: {text}" for text in old_text]
        lines += [f"Added: {text}" for text in new_text]
    for index in range(max(len(old_tables), len(new_tables))):
        if index >= len(new_tables):
            lines.append(f"Removed table: {_row(old_tables[index].rows[0])}")
        elif index >= len(old_tables):
            lines += _added_table(new_tables[index])
        else:
            lines += _table_diff(old_tables[index], new_tables[index])
    return lines


def _added_table(table: _Table) -> list[str]:
    header, *body = table.rows
    return [f"Added table: {_row(header)}"] + [f"Added row: {_row(r)}" for r in body]


def _table_diff(old: _Table, new: _Table) -> list[str]:
    """Row by row: the header first, then body rows matched by their first cell."""
    old_header, *old_body = old.rows
    new_header, *new_body = new.rows
    lines: list[str] = []
    if old_header != new_header:
        lines.append(f"Header row: {_row(old_header)} → {_row(new_header)}")
    matcher = SequenceMatcher(
        None, [_key(r) for r in old_body], [_key(r) for r in new_body], autojunk=False
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        before, after = old_body[i1:i2], new_body[j1:j2]
        if tag == "equal" or (tag == "replace" and len(before) == len(after)):
            lines += [
                _row_change(a, b) for a, b in zip(before, after, strict=True) if a != b
            ]
        else:
            lines += [f"Removed row: {_row(r)}" for r in before]
            lines += [f"Added row: {_row(r)}" for r in after]
    return lines


def _row_change(old: tuple[str, ...], new: tuple[str, ...]) -> str:
    """`<first cell> row: <old cells> → <new cells>`, with only the cells that changed."""
    if _key(old) != _key(new):
        return f"Row: {_row(old)} → {_row(new)}"
    width = max(len(old), len(new))
    padded_old = old + ("",) * (width - len(old))
    padded_new = new + ("",) * (width - len(new))
    changed = [i for i in range(width) if padded_old[i] != padded_new[i]]
    before = _row(tuple(padded_old[i] for i in changed))
    after = _row(tuple(padded_new[i] for i in changed))
    return f"{_cell(_key(old))} row: {before} → {after}"


def _key(row: tuple[str, ...]) -> str:
    return row[0] if row else ""


def _row(cells: tuple[str, ...]) -> str:
    return " \\| ".join(_cell(cell) for cell in cells) if cells else _EMPTY_CELL


def _cell(cell: str) -> str:
    return cell if cell else _EMPTY_CELL
