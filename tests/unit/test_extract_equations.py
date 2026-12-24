"""Office equations as text (T144)."""

import pytest
from docx.oxml import parse_xml
from generated_files import QUADRATIC, QUADRATIC_TEXT, equation, math, math_text

from giu_cms_mcp.extract.equations import equation_text


def t(text: str) -> str:
    return math_text(text)


def row(*cells: str) -> str:
    return math("mr", *(math("e", t(cell)) for cell in cells))


@pytest.mark.parametrize(
    ("xml", "expected"),
    [
        (QUADRATIC, QUADRATIC_TEXT),
        (
            equation(
                math("sSub", math("e", t("x")), math("sub", t("i+1"))),
                t("="),
                math(
                    "sSubSup",
                    math("e", t("y")),
                    math("sub", t("i")),
                    math("sup", t("2")),
                ),
            ),
            "x_(i+1)=y_i^2",
        ),
        (
            equation(
                math(
                    "nary",
                    math("sub", t("i=1")),
                    math("sup", t("n")),
                    math("e", t("i")),
                    chr="\N{N-ARY SUMMATION}",
                )
            ),
            "\N{N-ARY SUMMATION}_(i=1)^n i",
        ),
        (
            equation(
                t("A="),
                math(
                    "d",
                    math("e", math("m", row("1", "2"), row("3", "4"))),
                    begChr="[",
                    endChr="]",
                ),
            ),
            "A=[1, 2; 3, 4]",
        ),
        (
            equation(
                math(
                    "f",
                    math("num", math("d", math("e", t("a+b")))),
                    math("den", t("(c)(d)")),
                )
            ),
            "(a+b)/((c)(d))",
        ),
        (
            equation(
                math("d", math("e", t("x")), begChr="{", endChr=""),
                math(
                    "func",
                    math(
                        "fName",
                        math("limLow", math("e", t("lim")), math("lim", t("n"))),
                    ),
                    math("e", t("n")),
                ),
            ),
            "{xlim_n n",
        ),
        (
            equation(t("\N{MATHEMATICAL ITALIC SMALL E}=\N{PLANCK CONSTANT}f")),
            "e=hf",
        ),
    ],
)
def test_an_equation_keeps_its_structure(xml: str, expected: str) -> None:
    assert equation_text(parse_xml(xml)) == expected
