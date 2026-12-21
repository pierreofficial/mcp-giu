"""The benchmark's Markdown tables, and the `--write` section of the results file.

Only numbers, fixture names and file types are written: never file text.
"""

import platform
import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from benchmark.fixture_mode import COURSE_C, FileResult
from benchmark.lossless import Coverage
from benchmark.measure import FileRead, Tokenizer

RESULTS = Path(__file__).resolve().parents[2] / "docs/engineering/reading-benchmark.md"
BEGIN = "<!-- T083:begin -->"
END = "<!-- T083:end -->"
NOT_COUNTED = "n/a"


def number(value: int | None) -> str:
    return NOT_COUNTED if value is None else f"{value:,}"


def tokens(estimate: int, real: int | None) -> str:
    """Both token counts: characters ÷ 4, then the tokenizer's."""
    return f"{estimate:,} / {number(real)}"


def share(found: int, total: int) -> str:
    if total == 0:
        return "-"
    return f"{100 * found / total:.1f}%" if found != total else "100%"


def seconds(value: float) -> str:
    return f"{value:.2f}"


def milliseconds(values: Sequence[float]) -> str:
    return "-" if not values else f"{1000 * sum(values) / len(values):.0f}"


def table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" for _ in header) + "|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _later_seconds(read: FileRead) -> list[float]:
    return [call.seconds for call in read.calls[1:]]


def covered(result: Coverage) -> str:
    """Line coverage / marker coverage."""
    lines = share(result.lines_found, result.lines)
    return f"{lines} / {share(result.markers_found, result.markers)}"


@dataclass
class Totals:
    """Sums over a set of full reads."""

    files: int = 0
    pages: int = 0
    calls: int = 0
    tokens: int = 0
    real_tokens: int | None = 0
    lines: int = 0
    lines_found: int = 0
    markers: int = 0
    markers_found: int = 0
    seconds: float = 0.0

    def add(self, result: FileResult) -> None:
        read = result.read
        self.files += 1
        self.pages += read.pages_total
        self.calls += len(read.calls)
        self.tokens += read.tokens
        real = read.real_tokens
        self.real_tokens = (
            None
            if real is None or self.real_tokens is None
            else self.real_tokens + real
        )
        self.lines += result.final.lines
        self.lines_found += result.final.lines_found
        self.markers += result.final.markers
        self.markers_found += result.final.markers_found
        self.seconds += read.seconds


def file_rows(results: Sequence[FileResult]) -> list[list[str]]:
    rows = []
    for result in results:
        read = result.read
        first = read.calls[0] if read.calls else None
        rows.append(
            [
                f"`{result.fixture.name}`",
                result.fixture.kind,
                str(read.pages_total),
                str(len(read.calls)),
                " + ".join(f"{call.tokens:,}" for call in read.calls),
                tokens(first.tokens, first.real_tokens) if first else "-",
                tokens(read.tokens, read.real_tokens),
                covered(result.first),
                covered(result.final),
                seconds(first.seconds) if first else "-",
                milliseconds(_later_seconds(read)),
                read.error or "",
            ]
        )
    return rows


FILE_HEADER = (
    "File",
    "Type",
    "Pages",
    "Calls",
    "Tokens per call (chars ÷ 4)",
    "First call tokens",
    "Total tokens",
    "First-call coverage (lines / markers)",
    "Final coverage (lines / markers)",
    "First call (s)",
    "Later calls (ms, mean)",
    "Error",
)


def totals_row(name: str, totals: Totals) -> list[str]:
    per_page = "-" if totals.pages == 0 else f"{totals.tokens / totals.pages:.0f}"
    return [
        name,
        str(totals.files),
        str(totals.pages),
        str(totals.calls),
        tokens(totals.tokens, totals.real_tokens),
        per_page,
        share(totals.lines_found, totals.lines),
        share(totals.markers_found, totals.markers),
        seconds(totals.seconds),
    ]


TOTALS_HEADER = (
    "",
    "Files",
    "Pages",
    "Calls",
    "Total tokens",
    "Tokens per page (chars ÷ 4)",
    "Line coverage",
    "Marker coverage",
    "Time (s)",
)


def by_type(results: Sequence[FileResult], kinds: Sequence[str]) -> list[list[str]]:
    rows = []
    for kind in kinds:
        totals = Totals()
        for result in results:
            if result.fixture.kind == kind:
                totals.add(result)
        if totals.files:
            rows.append(totals_row(kind, totals))
    return rows


def course_row(results: Sequence[FileResult]) -> list[str]:
    totals = Totals()
    for result in results:
        if result.group == COURSE_C:
            totals.add(result)
    return totals_row(COURSE_C, totals)


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            check=True,
            cwd=RESULTS.parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run_context(tokenizer: Tokenizer) -> str:
    """The code commit, date, machine and tokenizer of a run."""
    code = _git("log", "-1", "--format=%h", "--", ":/src")
    head = _git("rev-parse", "--short", "HEAD")
    machine = (
        f"{platform.system()} {platform.release()}, {platform.machine()}, "
        f"{platform.processor() or 'unknown CPU'}, Python {platform.python_version()}"
    )
    real = tokenizer.name if tokenizer.count("") is not None else "not counted"
    return "\n".join(
        [
            f"- **Code:** `src/` at `{code}` (run from `{head}`)",
            f"- **Date:** {datetime.now(UTC):%Y-%m-%d}",
            f"- **Machine:** {machine}",
            f"- **Tokens:** characters ÷ 4 / {real}",
        ]
    )


def fixture_report(
    results: Sequence[FileResult], kinds: Sequence[str], tokenizer: Tokenizer
) -> str:
    parts = [
        run_context(tokenizer),
        "### Per file",
        table(FILE_HEADER, file_rows(results)),
        "### Per type (F1–F7 and course C together)",
        table(TOTALS_HEADER, by_type(results, kinds)),
    ]
    if any(result.group == COURSE_C for result in results):
        parts += [
            "### Course C (18 files, each read fully)",
            table(TOTALS_HEADER, [course_row(results)]),
        ]
    return "\n\n".join(parts)


SECTION_INTRO = """\
## Reading benchmark (T083)

Fixture mode on the synthetic fixtures (F1–F7 and course C's 18 files), each read from
page 1 to "End of file" by following the footers. Regenerated by
`uv run python tests/benchmark/reading.py --write`; see
[testing: reading benchmark](testing.md#reading-benchmark).

- *Tokens* are characters ÷ 4 (the server's estimate) / `tiktoken` `o200k_base`.
- *Coverage* is the lossless check: the share of the stored text's lines found in the
  output (100% is required), and of the marker words.
- A ZIP counts its listing and each file in it. Its first call is the listing only.
- *First call* includes the download and extraction (the worker runs inside the call);
  *later calls* read stored pages. Times depend on the machine."""

TITLE = (
    "# Benchmark results\n\nMeasured results, regenerated by the benchmark scripts.\n"
)


def write_section(report: str, path: Path = RESULTS) -> None:
    """Put `report` in the T083 section of the results file, keeping the rest."""
    section = f"{BEGIN}\n{SECTION_INTRO}\n\n{report}\n{END}"
    current = path.read_text(encoding="utf-8") if path.exists() else TITLE
    pattern = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.DOTALL)
    if pattern.search(current):
        updated = pattern.sub(lambda _: section, current)
    else:
        updated = current.rstrip("\n") + "\n\n" + section + "\n"
    path.write_text(updated, encoding="utf-8", newline="\n")
