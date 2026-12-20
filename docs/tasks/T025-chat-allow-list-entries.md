---
id: T025
title: Chat entries in the allow-list
status: In Review
milestone: M3
related_prds: [P06, P08]
related_decisions: [D08]
depends_on: [T024, T007]
pr: "https://github.com/pierreofficial/mcp-giu/pull/156"
issue: 26
---

# T025: Chat entries in the allow-list

**Related:** [P06](../prd/P06-group-chat.md), [P08](../prd/P08-privacy-and-trust.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [cms-reference: allowed and blocked requests](../engineering/cms-reference.md#allowed-and-blocked-requests), [security: request allow list](../engineering/security.md#request-allow-list)  
**Depends on:** [T024](T024-chat-protocol-discovery.md), [T007](T007-cms-request-allow-list.md)

## What

Add exactly two POST entries to the allow-list, `GetallPosts` and `getolderposts`, at the URLs found in discovery, and make sure the chat page GET is allowed if it lives in a subfolder.

## Why

The plan allows exactly these two POSTs and nothing else for the chat ([D08](../tdr/D08-read-only-request-allow-list.md)).

## How

1. Add the two exact URLs (no wildcards) to the allow-list.
2. If the chat page is in a subfolder, add that path explicitly, as [D08](../tdr/D08-read-only-request-allow-list.md#open-points) requires.
3. Add tests: the two POSTs pass; `DeleteaPost`, SignalR and any other POST on the chat page are blocked.
4. Update the allowed-requests tables in cms-reference and security.

## Acceptance criteria

- [x] The two chat POSTs pass the allow-list (test).
- [x] Every other POST, including `DeleteaPost`, is blocked (test).
- [x] cms-reference and security list the final entries.

## Blockers

None.

## Open questions

None.
