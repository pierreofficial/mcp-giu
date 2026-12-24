"""Office equations (OMML) as one line of text, for PowerPoint and Word (T144).

Office stores an equation as a tree, so unlike in a PDF its layout can be written out:
`(a+b)/c`, `x_i^2`, `√(b^2-4ac)`, `∑_(i=1)^n x_i`, `[1, 2; 3, 4]` (`;` between the rows
of a matrix). Brackets are added only around parts longer than one number or word.
"""

import re
import unicodedata
from collections.abc import Iterable, Iterator
from typing import Any

MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
# One number or word (`2x`, `sin`), with its primes.
ATOM = re.compile(r"[\w.\N{PRIME}']*|[^\w\s]")
# PowerPoint writes maths italics as letters of their own, which search can't match.
STYLED_LETTER = re.compile("[\U0001d400-\U0001d7ff\N{PLANCK CONSTANT}]")
CLOSING = {"(": ")", "[": "]", "{": "}"}


def is_equation(element: Any) -> bool:
    return element.tag in (MATH + "oMath", MATH + "oMathPara")


def equation_text(element: Any) -> str:
    """The text of an `m:oMath` or `m:oMathPara`; the equations of the latter are on
    lines of their own."""
    if element.tag == MATH + "oMathPara":
        equations = element.iterchildren(MATH + "oMath")
        return "\n".join(filter(None, map(equation_text, equations)))
    text = STYLED_LETTER.sub(
        lambda letter: unicodedata.normalize("NFKC", letter[0]), inside(element)
    )
    return " ".join(text.split())


def written(element: Any) -> str:
    match element.tag.removeprefix(MATH):
        case "t":
            return element.text or ""
        case "f":
            top, bottom = part(element, "num"), part(element, "den")
            if setting(element, "type", "bar") == "noBar":
                return f"({top} choose {bottom})"
            return f"{grouped(top)}/{grouped(bottom)}"
        case "sSup" | "sSub" | "sSubSup":
            return grouped(part(element, "e")) + scripts(element)
        case "sPre":
            return scripts(element) + grouped(part(element, "e"))
        case "rad":
            degree = part(element, "deg")
            root = f"\N{SQUARE ROOT}[{degree}]" if degree else "\N{SQUARE ROOT}"
            return f"{root}({part(element, 'e')})"
        case "nary":
            sign = setting(element, "chr", "\N{INTEGRAL}")
            return f"{sign}{scripts(element)} {part(element, 'e')}"
        case "d":
            start = setting(element, "begChr", "(")
            end = setting(element, "endChr", ")")
            items = parts(element, "e")
            return start + setting(element, "sepChr", "|").join(items) + end
        case "m":
            rows = element.iterchildren(MATH + "mr")
            return "; ".join(", ".join(parts(row, "e")) for row in rows)
        case "eqArr":
            return "; ".join(parts(element, "e"))
        case "func":
            return f"{part(element, 'fName')} {part(element, 'e')}"
        case "limLow":
            return f"{part(element, 'e')}_{grouped(part(element, 'lim'))}"
        case "limUpp":
            return f"{part(element, 'e')}^{grouped(part(element, 'lim'))}"
        case "acc":
            accent = setting(element, "chr", "\N{COMBINING CIRCUMFLEX ACCENT}")
            return grouped(part(element, "e")) + accent
        case "bar":
            return f"bar({part(element, 'e')})"
        case _:
            return inside(element)


def inside(element: Any) -> str:
    """The children in order, without the formatting properties (`m:rPr`, `m:fPr`)."""
    return "".join(
        written(child)
        for child in element.iterchildren("{*}*")
        if not child.tag.endswith("Pr")
    )


def parts(element: Any, name: str) -> Iterator[str]:
    return (inside(child).strip() for child in element.iterchildren(MATH + name))


def part(element: Any, name: str) -> str:
    return next(parts(element, name), "")


def scripts(element: Any) -> str:
    below, above = part(element, "sub"), part(element, "sup")
    return (f"_{grouped(below)}" if below else "") + (
        f"^{grouped(above)}" if above else ""
    )


def setting(element: Any, name: str, default: str) -> str:
    """A property such as `m:dPr/m:begChr`; Office leaves out those with the default
    value, and writes an empty one for "none"."""
    for child in element.iterchildren("{*}*"):
        if child.tag.endswith("Pr"):
            for found in child.iterchildren(MATH + name):
                return str(found.get(MATH + "val", ""))
    return default


def grouped(text: str) -> str:
    return text if ATOM.fullmatch(text) or is_bracketed(text) else f"({text})"


def is_bracketed(text: str) -> bool:
    """Whether the text's first bracket closes at its end: `(a+b)`, not `(a)(b)`."""
    if len(text) < 2 or text[-1] != CLOSING.get(text[0]):
        return False
    return all(depth > 0 for depth in depths(text[:-1]))


def depths(text: Iterable[str]) -> Iterator[int]:
    depth = 0
    for char in text:
        depth += (char in "([{") - (char in ")]}")
        yield depth
