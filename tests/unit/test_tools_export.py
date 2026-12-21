"""The website's tools data matches the server's tools (T105).

`site/src/data/tools.json` is what `scripts/export_tools.py` writes; the /tools/
page is built from it. Neither folder is in the Docker image, so there these
tests skip; the CI tests job runs them on the checkout.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from giu_cms_mcp.tools.grades import GRADE_TOOLS

SCRIPT = Path(__file__).parents[2] / "scripts" / "export_tools.py"

pytestmark = pytest.mark.skipif(
    not SCRIPT.exists(), reason="scripts/ and site/ are not in the Docker image"
)


def _export_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_tools", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_tools_json_matches_the_server() -> None:
    export = _export_module()
    output: Path = export.OUTPUT
    committed = output.read_text(encoding="utf-8") if output.exists() else ""

    if committed != export.export_tools():
        pytest.fail(
            "site/src/data/tools.json does not match the server's tools. "
            f"Regenerate it with: {export.REGENERATE}",
            pytrace=False,
        )


def test_export_is_stable_and_marks_the_grade_tools() -> None:
    export = _export_module()
    first = export.export_tools()

    assert export.export_tools() == first
    tools = json.loads(first)["tools"]
    names = [tool["name"] for tool in tools]
    assert names == sorted(names)
    assert {tool["name"] for tool in tools if tool["needsGradeAccess"]} == GRADE_TOOLS
