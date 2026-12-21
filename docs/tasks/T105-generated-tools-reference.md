---
id: T105
title: Generated tools reference
status: In Review
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T103]
pr: "https://github.com/pierreofficial/mcp-giu/pull/255"
issue: 233
---

# T105: Generated tools reference

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#4-tools-reference-data)  
**Engineering:** [architecture](../engineering/architecture.md), [design-system: website](../engineering/design-system.md#website)  
**Depends on:** [T103](T103-website-scaffold-and-deploy.md)

## What

Publish a tools reference page on the website. It lists every MCP tool with what it reads, its parameters and whether it needs grade access. It is built from a JSON file that a script exports from the server, and a test fails when that file no longer matches the server's tools.

## Why

[P12](../prd/P12-public-website.md) story 7 and R5. A hand-written list drifts from the code; the README's "Planned MCP tools" table already has to be kept in sync by hand ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md) decision 4).

## How

1. Add `scripts/export_tools.py`. It builds the server with `create_server(...)` and fake credentials, as [`tests/integration/test_isolation.py`](../../tests/integration/test_isolation.py) does, and calls `list_tools()`. For each tool it writes the name, title, description, input schema and annotations to `site/src/data/tools.json`, sorted by name, with stable formatting.
2. Mark grade tools in the JSON from one list in the code, `GRADE_TOOLS` next to `grade_access_on` in `src/giu_cms_mcp/tools/grades.py`. A unit test checks that the list holds exactly the tools whose module calls `grade_access_on`.
3. Add `tests/unit/test_tools_export.py`. It runs the export in memory and compares the result with the committed file. On a difference it fails with the command to regenerate: `uv run python scripts/export_tools.py`.
4. Build `/tools/` in Starlight from the JSON:
   - group the tools by what they read: courses and announcements, files, search and sync, group chat, schedule and attendance, grades (needs grade access), service status;
   - the grouping lives in the site, and the build fails if a tool has no group;
   - each tool gets its own anchor, its description rendered as Markdown, a parameters table from the input schema, and a "needs grade access" badge where it applies.
5. Document the export command in [dev-setup](../engineering/dev-setup.md) and in the [add-mcp-tool](../../.github/skills/add-mcp-tool/SKILL.md) skill: changing a tool means regenerating the JSON.
6. Point the README's tools section to the website's tools page once it is live, and keep the README table short.

## Acceptance criteria

- [x] `uv run python scripts/export_tools.py` writes `site/src/data/tools.json` with every registered tool, and running it twice gives the same file. (All 23 tools; two runs give the same SHA-256; `test_export_is_stable_and_marks_the_grade_tools`.)
- [x] Changing a tool's description without regenerating makes `test_tools_export.py` fail with the regenerate command. (Checked by editing a docstring: `test_committed_tools_json_matches_the_server` fails with "Regenerate it with: uv run python scripts/export_tools.py".)
- [x] The test for `GRADE_TOOLS` fails if a grade tool is missing from the list. (`tests/unit/test_grade_tools.py`; checked by removing `get_transcript`.)
- [x] `/tools/` lists exactly the tools in the JSON, each in a group, with parameters and the grade-access badge; the site build fails on a tool without a group. (`src/pages/tools.astro` renders the `tools` collection loaded from the JSON; `groupTools` in `src/data/tool-groups.ts` throws on an ungrouped or unknown tool, and removing `sync` from its group fails `npm run build`.)
- [x] The add-mcp-tool skill and dev-setup mention the export.

## Blockers

None.

## Open questions

None.
