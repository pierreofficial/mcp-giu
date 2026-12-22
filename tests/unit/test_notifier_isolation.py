"""`web` can't unwrap notifications copies (T114, T111 F8): only the notifier
reaches the private part of the notifications key."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import giu_cms_mcp

UNWRAP_MODULES = ("giu_cms_mcp.notify.copy_key", "azure.keyvault", "azure.identity")


def is_unwrap_module(module: str) -> bool:
    return any(module == m or module.startswith(f"{m}.") for m in UNWRAP_MODULES)


def test_the_web_process_does_not_load_the_unwrap_code() -> None:
    # A fresh interpreter, so modules other tests imported don't count.
    script = (
        "import json, sys\n"
        "import giu_cms_mcp.__main__, giu_cms_mcp.web.app\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    loaded = json.loads(result.stdout)
    assert "giu_cms_mcp.auth.notifier_vault" in loaded
    assert [module for module in loaded if is_unwrap_module(module)] == []


def test_the_notifier_process_does_not_load_web_or_mcp() -> None:
    # T117, T111 F1: the notifier runs the cms/ and portal/ clients, never the
    # MCP server, its tools or web's OAuth.
    script = (
        "import json, sys\n"
        "import giu_cms_mcp.__main__, giu_cms_mcp.notify.service\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    loaded = json.loads(result.stdout)
    assert "giu_cms_mcp.notify.copy_key" in loaded
    assert "giu_cms_mcp.cms.client" in loaded
    forbidden = ("giu_cms_mcp.web", "giu_cms_mcp.tools", "mcp", "starlette")
    assert [
        module
        for module in loaded
        if any(module == f or module.startswith(f"{f}.") for f in forbidden)
    ] == []


def test_only_the_notifier_imports_the_unwrap_code() -> None:
    # Also catches imports inside functions, which the check above can't see.
    package = Path(giu_cms_mcp.__file__).parent
    found = []
    for path in sorted(package.rglob("*.py")):
        if path.parent.name == "notify" and path.parent.parent == package:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [
                    f"{node.module}.{alias.name}" for alias in node.names
                ]
            found += [
                f"{path.relative_to(package)}: {name}"
                for name in names
                if is_unwrap_module(name)
            ]
    assert found == []
