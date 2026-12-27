---
name: add-mcp-tool
description: Use when adding a new MCP tool or changing an existing tool's inputs, output or behaviour (list_courses, get_course, get_announcements, get_notifications, get_notification, get_group_chat, read_file, view_page, search, overview, sync, search_archive, get_my_schedule, get_attendance_warnings, get_exam_seats, get_midterm_results, get_pending_evaluations, get_portal_service_status, get_course_grades, get_transcript, get_attendance_detail, get_previous_semester_grades). Covers UserContext, caching and refresh, output conventions, chunking, errors, isolation tests and PRD updates.
---

# Add or change an MCP tool

Tools are the product. Every tool runs as the calling student, returns Markdown the AI can act on, and never changes anything in the student's CMS or portal account. Every tool is read-only, except the Telegram notification tools (`telegram_link`, `set_notification_settings`, [T115](../../../docs/tasks/T115-telegram-link-flow.md)), which change only GIU MCP's own notification settings and use the `SETTINGS_ONLY` annotations. Read these first:

- The PRD that owns the tool ([docs/prd/](../../../docs/prd/)). If no PRD covers it, write or update one first ([write-prd-tdr skill](../write-prd-tdr/SKILL.md)).
- [docs/engineering/design-system.md](../../../docs/engineering/design-system.md#mcp-tool-output-conventions): output format, IDs, chunking, errors.
- [docs/engineering/architecture.md](../../../docs/engineering/architecture.md): request flow and modules.
- [docs/engineering/data-model.md](../../../docs/engineering/data-model.md): cache and storage tables.

## Steps

1. **Confirm scope with the PRD.** Inputs, outputs and acceptance criteria must match it. Don't add features the PRD doesn't list.
2. **Define the tool** in `tools/<group>.py` with FastMCP:
   - A clear docstring: what it returns and when the AI should use it (the AI reads this to choose tools).
   - Typed inputs with defaults. Course arguments accept a code (`CSEN 401`), a partial name or an ID; ambiguous matches return the candidates.
   - Accept `refresh: bool = False` to bypass the cache.
   - Register it read-only: `@server.tool(annotations=READ_ONLY)` from `tools/annotations.py`, or `READ_ONLY_LOCAL` if it reads only the server's own data (no CMS or portal request). `tests/unit/test_tool_annotations.py` fails for a tool without them ([design-system: annotations](../../../docs/engineering/design-system.md#annotations)).
   - Return `str` and leave `structured_output` alone. The server removes the output schema and the reply keeps its structured copy ([design-system: structured copy](../../../docs/engineering/design-system.md#structured-copy)).
3. **Run as the caller.** The tool receives a `UserContext` (user ID, CMS session). Never accept a user ID as an argument. Every store call passes `ctx.user_id`.
4. **Fetch through `cms/` only.** Never call `requests`/`httpx` directly. The CMS client applies the allow-list, rate limits, the kill switch and the no-retry-on-401 rule. Parsing goes through a parser ([add-cms-parser skill](../add-cms-parser/SKILL.md)).
   - **Student portal tools** (M11) fetch through `portal/` instead (`PortalClient` via `user.portal_get`, wrapped in `portal_errors()`). Every portal path must pass `portal/allow_list.py` (deny-by-default, GET only); a new page means a new allow-list entry. Data shown only after choosing from a dropdown (M12) is read with `user.portal_select`, which sends only the exact dropdown postbacks listed in `ALLOWED_POSTBACKS` ([D16](../../../docs/tdr/D16-portal-access.md), [T096](../../../docs/tasks/T096-portal-postback-rule.md)); a new dropdown means a new `PostbackRule`. Grade tools call `grade_access_on` (`tools/grades.py`) first and return `GRADE_ACCESS_OFF` without any portal or cache read when the student hasn't got grade access; their cache keys start with `GRADES_KEY_PREFIX` (`store/grade_access.py`).
5. **Cache** with the TTL for that data ([D05](../../../docs/tdr/D05-postgres-storage-and-search.md#cache-ttls)). Per-user data goes in per-user tables. Shared file content is returned only through the access rule ([D06](../../../docs/tdr/D06-shared-file-cache-access-rule.md)).
6. **Format the output** per the [design system](../../../docs/engineering/design-system.md#mcp-tool-output-conventions):
   - Markdown, a heading first, tables for rows, inline IDs (`contentId: 1234`).
   - [Chunk](../../../docs/engineering/design-system.md#chunking) large results with a copy-ready "Next:" footer.
   - Cached results end with the "Cached N min ago" line.
   - Errors use the stable codes (`not_found`, `auth_invalid`, `cms_paused`, `layout_changed`, …). No stack traces, usernames or secrets.
   - Heavy work (extraction, OCR, rendering) is queued for the worker; return `still_processing` rather than blocking.
7. **Tests** (see [testing](../../../docs/engineering/testing.md)):
   - Tool test against the fake CMS with synthetic fixtures and real Postgres.
   - `refresh: true` bypasses the cache; TTL expiry refetches.
   - Chunking: the footer points at the right next range; the last chunk says so.
   - Errors: not found, layout changed, 401 (one request, then nothing).
   - **Isolation:** with two fake users, user B never sees user A's results ([security and isolation tests](../../../docs/engineering/testing.md#security-and-isolation-tests)).
   - All recorded requests pass the allow-list.
8. **Update docs:** the PRD (requirements and acceptance criteria ticked), the tool list in [README.md](../../../README.md#mcp-tools) if the tool is new, and engineering docs if the design changed. Regenerate the website's tools reference with `uv run python scripts/export_tools.py` whenever a tool's name, description, parameters or annotations change, and commit `site/src/data/tools.json`; `tests/unit/test_tools_export.py` fails while it is stale. Put a new tool in a group in `site/src/data/tool-groups.ts` (the site build fails otherwise), and a tool that calls `grade_access_on` in `GRADE_TOOLS` in `tools/grades.py`.
9. Run the [pre-PR security check](../pre-pr-security-check/SKILL.md) and open a PR.

## Checklist

- [ ] Matches its PRD; no extra features
- [ ] Read-only and registered with `READ_ONLY` (or `READ_ONLY_LOCAL`) annotations; all CMS access through `cms/`, all portal access through `portal/` (allow-listed)
- [ ] Uses `UserContext`; no user ID argument; every query filtered by user
- [ ] Cache TTL and `refresh: true` implemented
- [ ] Markdown output with inline IDs; chunked with a "Next:" footer where large
- [ ] Stable error codes; no secrets or personal data in errors or logs
- [ ] Tool, chunking, error and isolation tests pass
- [ ] PRD and README updated
- [ ] `site/src/data/tools.json` regenerated; a new tool has a group in `site/src/data/tool-groups.ts`
