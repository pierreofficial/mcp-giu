"""MCP tool annotations (docs/engineering/design-system.md#mcp-tool-output-conventions).

Every tool is read-only: it reads the CMS, the student portal or the server's
own index, and never submits or changes anything there. Clients use these hints
to group the tools as read-only, so a student can approve them once; the server
can't approve a call for the client. Caches, search indexes and "seen" markers
the server keeps for itself are not changes to the student's data.

A repeated call with the same arguments has no further effect, so every tool is
idempotent. `READ_ONLY` tools read the CMS or the portal, which the server
doesn't control (open world); `READ_ONLY_LOCAL` tools only read what the server
already stored.
"""

from mcp.types import ToolAnnotations

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)

READ_ONLY_LOCAL = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
