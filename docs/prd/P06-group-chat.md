---
id: P06
title: Group chat
status: Approved
last_updated: 2026-12-19
related_tdrs: [D08]
---

# P06: Group chat

## Problem

Each GIU course has a group chat in the CMS (`Chat/StnGroupChat.aspx`). Students and staff discuss deadlines, clarifications and problems there. Catching up means scrolling through it on the CMS page. Students want to ask "What did people say about the project deadline?" without reading the whole chat.

## Users

All students in a course.

## User stories

1. As a student, I ask "Catch me up on the CSEN 401 group chat" and the assistant summarises the recent messages.
2. As a student, I ask "Did a TA answer the question about the Lab 5 submission format?" and the assistant reads the recent messages and looks for the answer.
3. As a student, I ask for older messages and the assistant loads the next older batch.

## Requirements

| # | Requirement |
|---|---|
| R1 | `get_group_chat(course, season?, limit?, before?)` returns recent messages, newest first: sender, time, `postId` and text. The default `limit` is 50 messages, at most 200. Sender names are shown as they appear in the CMS |
| R2 | Messages are read only through the chat page's own read-only PageMethods, `GetallPosts` and `getolderposts` (POST). These are the **only** POST requests the server may send to the CMS ([D08](../tdr/D08-read-only-request-allow-list.md)) |
| R3 | The server never posts, edits, deletes (`DeleteaPost`) or connects to the chat's SignalR hub |
| R4 | Older messages are reached with a "next" pointer, following the chunking convention ([design-system](../engineering/design-system.md#chunking)): `before`, the smallest `postId` shown |
| R5 | The chat is cached per user for 5 minutes |
| R6 | Chat message contents are never written to logs ([security](../engineering/security.md#logging-rules)) |
| R7 | The privacy page tells students that chat messages, including other students' names, are sent to their own AI provider when they ask about the chat ([P08](P08-privacy-and-trust.md)) |

## Non-goals

- Sending, editing, reacting to or deleting messages.
- Live updates (no SignalR).
- Searching the chat. Chat messages are not indexed, for privacy ([P05](P05-search-and-sync.md) R3).

## Acceptance criteria

- [ ] The `GetallPosts` response is inspected and documented in [cms-reference](../engineering/cms-reference.md#group-chat-chatstngroupchataspx) with a synthetic fixture (M3).
- [ ] `get_group_chat` returns recent messages from the developer's own course in dev mode (M3).
- [ ] An allow-list test proves that `DeleteaPost`, the SignalR hub, and any other chat POST are blocked before leaving the process (M3).
- [x] Older messages load through `getolderposts`. Evidence: `tests/unit/test_group_chat_tool.py` (`test_the_next_call_reads_older_messages_to_the_end`, `test_newest_50_messages_by_default_newest_first`) ([T026](../tasks/T026-get-group-chat-tool.md)).

## Open questions

| Question | Owner / when to decide |
|---|---|
| The markup of a chat post (sender, time, replies, deleted posts) has not been seen: every chat checked in [T024](../tasks/T024-chat-protocol-discovery.md) was empty. The synthetic fixtures and [T026](../tasks/T026-get-group-chat-tool.md)'s parser assume it; any other markup is reported as `layout_changed` and alerts rather than read as an empty chat ([cms-reference](../engineering/cms-reference.md#open-items)) | M3: check on a chat with posts |

### Answered by T024 (2026-12-20)

| Question | Answer |
|---|---|
| The request and response format of `GetallPosts` and `getolderposts`, and their exact URL | `POST /apps/student/Chat/StnGroupChat.aspx/GetallPosts` and `…/getolderposts`, JSON body built from the page's hidden inputs, response `{"d": "<html>"}`; `getolderposts` takes the smallest post ID shown and returns `End` when there is nothing older ([cms-reference](../engineering/cms-reference.md#group-chat-chatstngroupchataspx)) |
| Whether the chat page lives under `/apps/student/Chat/` | Yes: `/apps/student/Chat/StnGroupChat.aspx?id={courseId}&sid={seasonId}`. The `.aspx` GET pattern doesn't cover it, so it needs its own allow-list entry ([T025](../tasks/T025-chat-allow-list-entries.md)) |

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| How sender names are shown | As they appear in the CMS (R1) |
| Default `limit` for `get_group_chat` | 50 messages (R1) |
| Whether the AI client is told to show a notice the first time chat content is returned | No. The privacy page covers it (R7, [P08](P08-privacy-and-trust.md)) |

## Related

- TDRs: [D08](../tdr/D08-read-only-request-allow-list.md)
- Engineering: [cms-reference](../engineering/cms-reference.md#group-chat-chatstngroupchataspx), [security](../engineering/security.md)
- Milestone: M3
