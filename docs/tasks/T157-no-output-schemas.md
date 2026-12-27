---
id: T157
title: Tools stop publishing an output schema
status: In Review
milestone: M7
related_prds: [P01]
related_decisions: [D03]
depends_on: [T145]
pr: "https://github.com/pierreofficial/mcp-giu/pull/376"
issue: 375
---

# T157: Tools stop publishing an output schema

**Related:** [P01](../prd/P01-product-overview.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Depends on:** [T145](T145-lecture-images-with-text.md)

## What

No tool publishes an output schema any more. Replies stay exactly as they were. This is step 1 of 2; step 2 stops sending each reply's text twice.

## Why

Most tools return text, so the SDK publishes an output schema for them and sends the text twice: as content and as structured content (`{"result": <text>}`). A separate performance session measured one reply at 4,426 tokens, plus 4,575 for the copy.

The copy can't stop first. An app that still holds a definition with an output schema rejects a reply without it ([T145](T145-lecture-images-with-text.md)). So the schemas go first, and the copy once apps have loaded the new definitions.

Owner request (2026-12-27): fix all the known problems and make the server as fast and efficient as possible.

## How

1. The server class overrides `list_tools()` and removes the output schema from every definition. The SDK answers a client's tool list from that method, but builds a reply's structured copy from the tool's own registration, so the copy stays.
2. `structured_output=False` on each tool wasn't used: it drops the copy too.
3. The website's `tools.json` has no output schemas, so it doesn't change.

### Step 2, for a later task

What must be true first, and how to do it, is in the [design system](../engineering/design-system.md#structured-copy). In short: leave the copy out completely, behind a setting, after the owner has tested it in real ChatGPT, Claude and Gemini chats.

- A short placeholder in `result` would satisfy apps that hold an old definition, but Claude Code gives its model only the structured copy, also when the tool has no output schema ([claude-code#117717](https://github.com/anthropics/claude-code/issues/117717)). Its model would see only the placeholder.
- Choosing per app is hard: `/mcp` keeps no session ([T137](T137-stateless-mcp.md)), so with older protocol versions a tool call doesn't say which app sent it.
- Until then, OpenAI's advice to declare an output schema for a tool that returns structured content isn't followed.
- Step 2 also fixes an existing gap: the note about an expiring password is added to the content only, so Claude Code's model doesn't get it.

## Acceptance criteria

- [x] No tool publishes an output schema, and a test covers every registered tool. Evidence: `tests/unit/test_tool_output_schemas.py::test_no_registered_tool_publishes_an_output_schema`, which fails without the change.
- [x] Every reply keeps what it has now, including its structured copy. Error replies don't change. Evidence: the two tests below. All 24 tools that return text were also checked by hand to still produce the text and its copy.
- [x] A client that still holds a definition with an output schema can read replies and errors. Evidence: `test_a_client_with_the_old_definition_reads_a_reply` and `test_a_client_with_the_old_definition_reads_an_error`. The first fails if the tool is registered with `structured_output=False` instead.
- [x] `site/src/data/tools.json` doesn't change. Evidence: `tests/unit/test_tools_export.py`.
- [x] The design system says how to do step 2 and what must be true first.

## Measurement

The full tool list as compact JSON, with the SDK version from the lockfile (2.4.0), counted with `o200k_base`:

| | Before | After |
|---|---|---|
| Tools with an output schema | 24 of 26 | 0 of 26 |
| Tokens | 9,486 | 8,958 |
| Bytes | 40,649 | 38,321 |

The lists are otherwise identical. An app may count tokens differently, and may not give its model the output schemas at all.

## Blockers

None.

## Open questions

None. How long apps keep an old tool list matters only for step 2.
