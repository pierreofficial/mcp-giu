"""Export the MCP tools to site/src/data/tools.json for the website (T105, D17 decision 4).

Run from the repository root after adding or changing a tool:

    uv run python scripts/export_tools.py

It builds the server with `create_server` and fake credentials, as the tests do,
and lists its tools; nothing contacts the CMS. Each tool's name, title,
description, input schema and annotations are written exactly as the server
sends them to MCP clients, sorted by name, plus `needsGradeAccess` from
`GRADE_TOOLS`. The website's /tools/ page is built from this file, and
`tests/unit/test_tools_export.py` fails when it no longer matches the server.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.server import create_server
from giu_cms_mcp.tools.grades import GRADE_TOOLS

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "site" / "src" / "data" / "tools.json"
REGENERATE = "uv run python scripts/export_tools.py"


class _FakeCredentials:
    """Credentials for a server that only lists its tools; it never logs in."""

    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret("export"), nt_hash_from_password(Secret("not-a-password"))
        )

    async def mark_invalid(self, user_id: str) -> None:
        pass


def export_tools() -> str:
    """The contents of `OUTPUT` for the server's current tools."""
    server = create_server(_FakeCredentials(), lambda _: "export")
    tools = asyncio.run(server.list_tools())
    entries: list[dict[str, Any]] = []
    for tool in sorted(tools, key=lambda tool: tool.name):
        annotations = tool.annotations
        entries.append(
            {
                "name": tool.name,
                "title": tool.title,
                "description": tool.description,
                "inputSchema": tool.input_schema,
                "annotations": (
                    annotations.model_dump(
                        mode="json", by_alias=True, exclude_none=True
                    )
                    if annotations is not None
                    else None
                ),
                "needsGradeAccess": tool.name in GRADE_TOOLS,
            }
        )
    return json.dumps({"tools": entries}, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    content = export_tools()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(content, encoding="utf-8", newline="\n")
    count = len(json.loads(content)["tools"])
    print(f"Wrote {count} tools to {OUTPUT.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
