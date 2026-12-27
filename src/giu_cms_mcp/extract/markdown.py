"""Text helpers shared by the extractors that write tables (PPTX, DOCX, PDF)."""

from collections.abc import Sequence


def text_lines(text: str) -> str:
    """One line per paragraph or line break, without empty lines."""
    lines = (line.strip() for line in text.replace("\v", "\n").splitlines())
    return "\n".join(line for line in lines if line)


def markdown_table(rows: Sequence[Sequence[str]]) -> str:
    """A Markdown table of the cells' text. The first row is the header row, as in
    most slide and document tables. Each cell stays on one line with `|` escaped, and
    shorter rows are padded so every row has the same number of cells."""
    width = max((len(row) for row in rows), default=0)
    if width == 0:
        return ""
    cells = [[cell_text(text) for text in row] for row in rows]
    cells = [row + [""] * (width - len(row)) for row in cells]
    lines = [markdown_row(cells[0]), markdown_row(["---"] * width)]
    lines += [markdown_row(row) for row in cells[1:]]
    return "\n".join(lines)


def markdown_row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def cell_text(text: str) -> str:
    return " ".join(text_lines(text).splitlines()).replace("|", "\\|")
