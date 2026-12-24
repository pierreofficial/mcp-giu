"""Jupyter notebooks: generated ones with the outputs course notebooks hold (T144)."""

import base64
import json
import tracemalloc

import pytest
from generated_files import (
    code_cell,
    display_output,
    make_ipynb,
    make_zip,
    markdown_cell,
    printed_output,
)

from giu_cms_mcp.extract import ExtractError, Page, extract_file
from giu_cms_mcp.extract.base import PAGE_CHARS
from giu_cms_mcp.extract.notebook import MAX_OUTPUT_CHARS, extract_notebook

PNG = base64.b64encode(b"fake image " * 400).decode()


def notebook_text(*cells: dict[str, object]) -> str:
    return "\n".join(page.text for page in extract_notebook(make_ipynb(cells)))


def test_cells_and_outputs_come_in_order() -> None:
    data = make_ipynb(
        [
            markdown_cell("# Fake lab\nTrain a model."),
            code_cell("for x in range(2):\n    print(x)", printed_output("0\n1\n")),
            {"cell_type": "raw", "metadata": {}, "source": "Fake raw text"},
        ]
    )
    assert extract_file("ipynb", data) == [
        Page(
            1,
            "[Cell 1, markdown]\n# Fake lab\nTrain a model.\n\n"
            "[Cell 2, code]\nfor x in range(2):\n    print(x)\n\n"
            "[Output of cell 2]\n0\n1\n\n"
            "[Cell 3, text]\nFake raw text",
        )
    ]


def test_image_data_never_reaches_the_text() -> None:
    text = notebook_text(
        markdown_cell(f"Before ![plot](data:image/png;base64,{PNG}) after"),
        code_cell(
            "plt.show()",
            display_output(
                image_png=PNG, text_plain="<Figure size 640x480 with 1 Axes>"
            ),
        ),
        code_cell(
            "show()", display_output(text_html=f'<img src="data:;base64,{PNG}">')
        ),
        code_cell("print(encoded)", printed_output(PNG)),
    )
    assert PNG[:40] not in text
    assert "Before ![plot]([embedded data, not shown]) after" in text
    assert "[Output of cell 2]\n[Image output, not shown]" in text
    assert "[Output of cell 4]\n[encoded data, not shown]" in text


def test_a_large_embedded_picture_takes_little_memory() -> None:
    data = make_ipynb([markdown_cell(f"![p](data:image/png;base64,{'A' * 2**20})")])
    tracemalloc.start()
    try:
        (page,) = extract_notebook(data)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert "embedded data, not shown" in page.text
    assert peak < 20 * 2**20


def test_half_characters_do_not_reach_the_text() -> None:
    text = notebook_text(markdown_cell("one \ud83d half, whole \ud83d\ude00"))
    assert text.endswith("one \ufffd half, whole \U0001f600")


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (display_output(text_plain="   a\n0  1", text_html="<table>"), "   a\n0  1"),
        (display_output(text_plain="x**2", text_latex="$x^2$"), "$x^2$"),
        (
            display_output(
                text_plain="<IPython.core.display.HTML object>",
                text_html="<style>p {}</style><tr><td>Fake</td><td>7</td></tr>",
            ),
            "Fake | 7 |",
        ),
        (printed_output("1/3\r2/3\r3/3\n\x1b[32mdone\x1b[0m\n"), "3/3\ndone"),
        (
            {
                "output_type": "error",
                "ename": "ValueError",
                "evalue": "fake",
                "traceback": ["\x1b[31mline 1\x1b[0m", "ValueError: fake"],
            },
            "line 1\nValueError: fake",
        ),
    ],
)
def test_each_kind_of_output_is_readable(
    output: dict[str, object], expected: str
) -> None:
    assert notebook_text(code_cell("run()", output)).endswith(
        f"[Output of cell 1]\n{expected}"
    )


def test_a_very_long_output_is_cut_with_a_note_and_code_is_not() -> None:
    log = "\n".join(f"epoch {number} fake" for number in range(2000))
    code = "\n".join(f"line_{number} = 1" for number in range(1000))
    text = notebook_text(code_cell(code, printed_output(log)))
    assert all(f"line_{number} = 1" in text for number in range(1000))
    shown = text.split("[Output of cell 1]\n")[1]
    assert shown.startswith("epoch 0 fake")
    assert shown.endswith("epoch 1999 fake")
    assert f"[... {len(log) - MAX_OUTPUT_CHARS:,} characters of this output" in shown
    assert len(shown) < MAX_OUTPUT_CHARS + 200


def test_pages_split_between_cells_and_long_cells_between_lines() -> None:
    cells = [markdown_cell(f"Fake note {number} " + "x" * 900) for number in range(6)]
    cells.append(markdown_cell("\n".join(["Fake long cell"] * 400)))
    pages = extract_notebook(make_ipynb(cells))
    assert [page.page_no for page in pages] == list(range(1, len(pages) + 1))
    assert all(len(page.text) <= PAGE_CHARS for page in pages)
    assert [page.text.count("Fake note") for page in pages[:2]] == [3, 3]
    assert sum(page.text.count("Fake long cell") for page in pages) == 400


def test_an_old_notebook_format_is_read() -> None:
    cell = {
        "cell_type": "code",
        "input": ["1 + 1"],
        "outputs": [{"output_type": "pyout", "text": ["2"], "png": PNG}],
    }
    data = json.dumps({"worksheets": [{"cells": [cell]}], "nbformat": 3}).encode()
    (page,) = extract_notebook(data)
    assert page.text == (
        "[Cell 1, code]\n1 + 1\n\n[Output of cell 1]\n2\n[Image output, not shown]"
    )


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        b"{}",
        b'{"cells": 3}',
        b'{"cells": ["x"]}',
        b'{"cells": [{"outputs": [3]}]}',
        b"[" * 200_000,
    ],
)
def test_unreadable_notebooks_raise_a_safe_error(data: bytes) -> None:
    with pytest.raises(
        ExtractError, match=r"^The file is not a readable Jupyter notebook\.$"
    ):
        extract_notebook(data)


def test_notebooks_inside_a_zip_are_read() -> None:
    notebook = make_ipynb([code_cell("fake_model.fit()")])
    listing, inner = extract_file(
        "zip", make_zip([("lab/PA1.ipynb", notebook), ("notes.text", b"Fake note")])
    )[:2]
    assert "| lab/PA1.ipynb |" in listing.text
    assert "unsupported" not in listing.text
    assert (inner.inner_path, inner.text) == (
        "lab/PA1.ipynb",
        "[Cell 1, code]\nfake_model.fit()",
    )
