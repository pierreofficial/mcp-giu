---
id: T024
title: Group chat protocol discovery
status: In Progress
milestone: M3
related_prds: [P06]
related_decisions: [D01, D08]
depends_on: [T013]
pr: ""
issue: 25
---

# T024: Group chat protocol discovery

**Related:** [P06](../prd/P06-group-chat.md), [D01](../tdr/D01-http-scraping-with-ntlm.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [cms-reference: group chat chatstngroupchataspx](../engineering/cms-reference.md#group-chat-chatstngroupchataspx), [cms-reference: open items](../engineering/cms-reference.md#open-items)  
**Depends on:** [T013](T013-live-smoke-test.md)

## What

Find and document how the course group chat loads messages: the page path, the exact URLs of `GetallPosts` and `getolderposts`, and their request and response formats. Build synthetic fixtures from that format.

## Why

The chat was not explored in the CMS investigation, and the parser and the allow-list entries need the exact protocol ([P06](../prd/P06-group-chat.md#open-questions), [cms-reference](../engineering/cms-reference.md#open-items)).

## How

1. Follow the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md) with your own account.
2. Load the chat page with a GET and read its scripts to find the PageMethod URLs and their parameters, before calling anything.
3. Call only `GetallPosts` and `getolderposts`. Never call `DeleteaPost`, the SignalR hub, `Goajax2`, `senddata1` or any form submit.
4. Record the path, URLs, request body and response shape in [cms-reference](../engineering/cms-reference.md#group-chat-chatstngroupchataspx) and close the M3 open items.
5. Write synthetic fixtures with invented names and messages. Never save real responses.

## Acceptance criteria

- [ ] cms-reference documents the path, both URLs and both formats; the M3 open items are closed.
- [ ] Synthetic fixtures exist and contain no real names or messages.
- [ ] No blocked endpoint was called during discovery.

## Blockers

None.

## Open questions

None.
