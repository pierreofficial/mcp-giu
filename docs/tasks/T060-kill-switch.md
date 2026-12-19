---
id: T060
title: Kill switch
status: In Review
milestone: M7
related_prds: [P01]
related_decisions: [D08]
depends_on: [T004, T008]
pr: "https://github.com/pierreofficial/mcp-giu/pull/111"
issue: 61
---

# T060: Kill switch

**Related:** [P01](../prd/P01-product-overview.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [operations: kill switch](../engineering/operations.md#kill-switch), [data-model: settings](../engineering/data-model.md#settings)  
**Depends on:** [T004](T004-database-access-and-migrations.md), [T008](T008-cms-ntlm-client.md)

## What

One setting that pauses all CMS traffic; tools return `cms_paused`.

## Why

If the university asks, all traffic must stop at once (plan section 4c).

## How

1. Add the `settings` table and a `cms_paused` flag.
2. The CMS client checks the flag before every request.
3. Document how to switch it in [operations](../engineering/operations.md#kill-switch).

## Acceptance criteria

- [x] With the switch on, no CMS request is sent and tools return `cms_paused` (test). Evidence: `tests/unit/test_kill_switch.py::test_tool_returns_cms_paused_then_works_once_resumed` calls `list_courses` through the MCP client with the switch on: the result is `**Error `cms_paused`:**` and the fake CMS records no request at all, not even the login. `test_paused_client_sends_nothing_not_even_a_login` and `test_pausing_stops_a_logged_in_client` show the same at the client: the check sits in `AllowListAdapter.send`, which every request, NTLM handshake leg and redirect hop goes through. `test_environment_override_holds_it_on_without_reading_the_database` covers `CMS_PAUSED`; `tests/integration/test_settings.py` covers the `settings` table, its seeded `false` row and `mcp-giu kill-switch on | off | status` against Postgres.
- [x] Switching it off restores traffic without a restart (test). Evidence: in the same tool test, setting the flag back to off makes the next `list_courses` call on the same server log in and list the courses. `test_turning_it_off_resumes_the_same_client_without_a_restart` does the same for one client, and `test_a_running_switch_follows_the_database` (integration) flips the database row under a running switch. Running processes read the row at most once a second ([operations](../engineering/operations.md#flipping-it)).

## Blockers

None.

## Open questions

None.
