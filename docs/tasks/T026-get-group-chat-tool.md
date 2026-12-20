---
id: T026
title: get_group_chat tool
status: In Progress
milestone: M3
related_prds: [P06, P08]
related_decisions: [D08]
depends_on: [T025, T015, T019]
pr: ""
issue: 27
---

# T026: get_group_chat tool

**Related:** [P06](../prd/P06-group-chat.md), [P08](../prd/P08-privacy-and-trust.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [cms-reference: group chat chatstngroupchataspx](../engineering/cms-reference.md#group-chat-chatstngroupchataspx), [design-system: chunking](../engineering/design-system.md#chunking)  
**Depends on:** [T025](T025-chat-allow-list-entries.md), [T015](T015-tool-output-helpers.md), [T019](T019-course-argument-resolution.md)

## What

Parse chat messages (sender, time, text) and add `get_group_chat(course, season?, limit?)`, using `getolderposts` to reach older messages.

## Why

Course group chats hold questions and answers students need ([P06](../prd/P06-group-chat.md)). The M3 milestone: recent messages returned and no blocked request ever sent.

## How

1. Write the parser on the synthetic fixtures with the [add-cms-parser skill](../../.github/skills/add-cms-parser/SKILL.md). The sender and time markup in the chat fixtures is assumed, because every chat seen in [T024](T024-chat-protocol-discovery.md) was empty ([cms-reference open items](../engineering/cms-reference.md#open-items)). Check it live on a chat with posts and update the fixtures and docs if it differs.
2. Add the tool with the [add-mcp-tool skill](../../.github/skills/add-mcp-tool/SKILL.md): newest messages first, `limit` default 50 (Q1), older messages through `getolderposts`.
3. Show sender names exactly as they appear in the CMS (Q2). Add no first-time notice; the privacy page covers group chat (Q3).
4. Test that a full tool call sends only allow-listed requests.

## Acceptance criteria

- [ ] Recent messages are returned from the fixtures and live (live-cms-testing).
- [ ] A test proves no blocked request is ever sent during a call.
- [ ] Without `limit`, 50 messages are returned (test).
- [ ] Sender names match the CMS text (fixture test).
- [ ] `limit` and older messages work (tests).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the default `limit` (messages per call) for `get_group_chat`? | Answered | 50 messages. (2026-12-19) |
| Q2 | How are sender names shown? [P06](../prd/P06-group-chat.md#open-questions) proposes "as in the CMS", but it is not decided. | Answered | As they appear in the CMS. (2026-12-19) |
| Q3 | Should the AI client be told to show a short notice the first time group-chat content is returned? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Answered | No. The privacy page covers it. (2026-12-19) |
