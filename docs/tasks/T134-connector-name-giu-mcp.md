---
id: T134
title: Connector name GIU MCP in the guides
status: In Review
milestone: M13
related_prds: [P12, P01]
related_decisions: [D17]
depends_on: [T071, T129]
pr: 327
issue: 326
---

# T134: Connector name GIU MCP in the guides

**Related:** [P12](../prd/P12-public-website.md), [P01](../prd/P01-product-overview.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Depends on:** [T071](T071-student-guide.md), [T129](T129-phone-settings-links.md)

## What

The connector's name that students type or see becomes **GIU MCP** instead of **GIU**, and the server's key in config files and commands becomes `giu-mcp` instead of `giu`.

## Why

The owner decided on 2026-12-23 that students should see "GIU MCP", the product's name, when they add and pick the connector. The server already names itself `giu-mcp` with the title "GIU MCP" ([T131](https://github.com/pierreofficial/mcp-giu/issues/319)), so the name a student types matches the name the server gives.

## How

1. `site/src/config.ts`: a new `CONNECTOR_NAME = 'GIU MCP'` for the chat apps (Claude, ChatGPT, Gemini), and `SERVER_NAME` becomes `giu-mcp` for config keys and commands. Claude's settings link fills in `GIU%20MCP`.
2. **Keys and commands use `giu-mcp`, not "GIU MCP".** Not every documented client takes a name with a space:
   - The ChatGPT desktop app (Codex) allows only letters, digits, `-` and `_` in server names ([openai/codex#19179](https://github.com/openai/codex/issues/19179)).
   - `claude mcp add`, `gemini mcp add`, `/mcp auth` and the commands to remove a server take the name as one word; with a space, students would have to quote it.
   - The Claude Code permission rule is `mcp__giu-mcp__*`, built from the key.
3. The guides (Claude, ChatGPT, Gemini, VS Code, Cursor, Claude Code), the FAQ, the guide demos (`demos.ts`) and the landing page's form say **GIU MCP** where the student types, sees or picks the connector in a chat app, and `giu-mcp` where they type or pick it in a code app. The headings ("Add GIU", "Remove GIU") and "the GIU link" stay, so links to `#add-giu` keep working.
4. [P01](../prd/P01-product-overview.md)'s client table uses the same names.

## Acceptance criteria

- [x] Every step that tells a student to type a name says `GIU MCP` (chat apps) or `giu-mcp` (code apps and the ChatGPT desktop app), and the demos show the same.
- [x] Claude's settings link fills in "GIU MCP".
- [x] The VS Code and Cursor install links and the `mcp.json` example use `giu-mcp`.
- [x] `npm run build`, `npm run check` and `npm run check:links` pass in `site/`.

## Notes

- Students who added the connector as "GIU" or `giu` keep working; only new connections use the new name.
- The Gemini app shows the name the server gives, so it shows "GIU MCP" once T131 is deployed.

## Blockers

None.

## Open questions

None.
