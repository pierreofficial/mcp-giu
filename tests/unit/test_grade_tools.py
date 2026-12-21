"""`GRADE_TOOLS` lists exactly the grade tools (T105): the tools registered by a
module of `giu_cms_mcp.tools` that calls `grade_access_on`."""

import ast
import asyncio
import importlib
import inspect
import pkgutil
from types import ModuleType

from mcp.server.mcpserver import MCPServer

import giu_cms_mcp.tools
from giu_cms_mcp.server import ServerState
from giu_cms_mcp.tools.grades import GRADE_TOOLS


def _calls_grade_access_on(module: ModuleType) -> bool:
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "grade_access_on":
                return True
            if isinstance(func, ast.Attribute) and func.attr == "grade_access_on":
                return True
    return False


def _registered_tools(module: ModuleType) -> set[str]:
    server: MCPServer[ServerState] = MCPServer("grade-tools-test")
    module.register(server)
    return {tool.name for tool in asyncio.run(server.list_tools())}


def test_grade_tools_are_the_tools_of_modules_calling_grade_access_on() -> None:
    grade_tools: set[str] = set()
    for info in pkgutil.iter_modules(giu_cms_mcp.tools.__path__):
        module = importlib.import_module(f"giu_cms_mcp.tools.{info.name}")
        if hasattr(module, "register") and _calls_grade_access_on(module):
            grade_tools |= _registered_tools(module)

    assert grade_tools
    assert grade_tools == GRADE_TOOLS
