---
id: T026
title: get_group_chat tool
status: Done
milestone: M3
related_prds: [P06, P08]
related_decisions: [D08]
depends_on: [T025, T015, T019]
pr: "https://github.com/pierreofficial/mcp-giu/pull/157"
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

- [ ] Recent messages are returned from the fixtures and live (live-cms-testing). Fixtures: done (`tests/unit/test_group_chat_tool.py`, `tests/unit/parsers/test_chat.py`). Live (2026-12-20, read-only, counts only): `tests/live/test_live_group_chat.py` passes, and `get_group_chat` answered without error on all 6 current-season chats, but **all 6 were empty**, so no live message was returned and the assumed post markup is still unchecked. Until it is, posts in any other markup return `layout_changed` and alert (`test_posts_in_an_unknown_markup_are_layout_changed_and_alert`) instead of an empty chat. Tick this once a chat with posts has been read live. **Still open after merge (#157):** the real post markup is unverified because every chat observed so far is empty; it will be verified later, once a chat has posts.
- [x] A test proves no blocked request is ever sent during a call. Evidence: `test_every_request_of_a_call_is_allowed` reads 200 messages of a 300-message chat (page GET, `GetallPosts`, then `getolderposts` calls) and passes every request it sent, NTLM legs included, through `check_request`; the requests are exactly the all-courses page, the chat page and the two read PageMethods. `test_newest_50_messages_by_default_newest_first` checks the exact requests and JSON bodies in order, and `test_bad_limit_or_before_sends_no_request` and `test_an_unknown_course_reads_no_chat` check that bad arguments send no chat request.
- [x] Without `limit`, 50 messages are returned (test). Evidence: `test_newest_50_messages_by_default_newest_first` (130 messages: postIds 130 to 81, then ``Next: `get_group_chat(course=2617, season=70, before=81)` ``).
- [x] Sender names match the CMS text (fixture test). Evidence: `test_normal_fixture_senders` and `test_sender_time_and_text_are_shown_as_in_the_cms` (Arabic sender and text, multi-line text, a link); `test_markdown_in_a_message_stays_text` checks that a message can't add Markdown structure, and a deleted message reads `_This message was deleted._`.
- [x] `limit` and older messages work (tests). Evidence: `test_limit_and_a_whole_short_chat`, `test_the_next_call_reads_older_messages_to_the_end` (`before` reads older messages through `getolderposts` only, down to `End of chat.`), `test_a_full_chunk_points_on_until_the_cms_says_end`, `test_nothing_older_than_the_cursor` and `test_bad_limit_or_before_sends_no_request` (`limit` 1 to 200).

## Notes

- `before` (a `postId`) was added to the signature: it is the "next" pointer ([design-system](../engineering/design-system.md#chunking)). An offset would shift as new messages arrive.
- One call makes at most 7 PageMethod calls (40 posts each, inferred from the page's "View Old (40 Messages)" button), so with the all-courses and chat page GETs it stays within the per-user burst of 10. If 7 calls fall short of `limit`, the chunk is shorter and still gives the next call.
- The total is not known, so the footer leaves it out. A full chunk always gives a next call, because only another `getolderposts` call can tell whether older messages exist.
- `read_group_chat` (CMS reads) and `format_group_chat` (Markdown) are separate, so [T041](T041-per-user-cache.md) can cache the posts (P06 R5, 5 minutes).
- Live check: the post markup is unchecked, see the first criterion and [cms-reference](../engineering/cms-reference.md#open-items).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | What is the default `limit` (messages per call) for `get_group_chat`? | Answered | 50 messages. (2026-12-19) |
| Q2 | How are sender names shown? [P06](../prd/P06-group-chat.md#open-questions) proposes "as in the CMS", but it is not decided. | Answered | As they appear in the CMS. (2026-12-19) |
| Q3 | Should the AI client be told to show a short notice the first time group-chat content is returned? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Answered | No. The privacy page covers it. (2026-12-19) |
