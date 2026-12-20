---
id: T024
title: Group chat protocol discovery
status: In Review
milestone: M3
related_prds: [P06]
related_decisions: [D01, D08]
depends_on: [T013]
pr: "https://github.com/pierreofficial/mcp-giu/pull/154"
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

- [x] cms-reference documents the path, both URLs and both formats; the M3 open items are closed. Evidence: [cms-reference: group chat](../engineering/cms-reference.md#group-chat-chatstngroupchataspx) gives the page path `/apps/student/Chat/StnGroupChat.aspx?id=&sid=`, the hidden inputs, `POST …/StnGroupChat.aspx/GetallPosts` and `…/getolderposts` with their JSON bodies, and the `{"d": …}` response: the empty-chat HTML, the `End` marker, paging by the smallest `data-id`, and the post markup the page's script relies on. Both M3 open items (path and protocol; whether `/apps/student/*.aspx` covers the page) are removed; P06 and D08 record the answers. Checked live on 2026-12-20, read-only, structure only: 6 current-course chat pages and 5 previous-season ones, `GetallPosts` on all 11, `getolderposts` once. **All 11 chats were empty**, so the markup of a post (sender, time, replies) was not seen. It is a new, narrower open item in cms-reference for [T026](T026-get-group-chat-tool.md).
- [x] Synthetic fixtures exist and contain no real names or messages. Evidence: `tests/fixtures/cms/chat/`: `page.html`, `get_all_posts_normal.json`, `get_all_posts_empty.json`, `get_all_posts_edge.json`, `get_older_posts_normal.json` and `get_older_posts_end.json`. All are written by hand (fake names such as `Student One`, fake tokens `00-11-…-ff`, course 2617, season 70). The empty and `End` responses have the same content as the live ones (74 and 11 bytes, plus a final newline); nothing from a live response was saved.
- [x] No blocked endpoint was called during discovery. Evidence: the discovery scripts (local only, not committed) went through `CmsClient` and its allow-list adapter. For the run, they added in memory only the exact chat page GET, the chat list GET and the two exact POST paths. The explicit blocks (`DeleteaPost`, `signalr`, `Goajax2`, `senddata1`, postback fields, upgrade headers) still ran first. Requests sent: home page, course page, chat list page, chat page GETs, `GetallPosts` and `getolderposts`. No `GetaPost`, `DeleteaPost`, SignalR or form submit; no 401.

## Blockers

None.

## Open questions

None.
