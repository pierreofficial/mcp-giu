---
id: T007
title: CMS request allow-list
status: In Progress
milestone: M1
related_prds: [P01, P08]
related_decisions: [D08]
depends_on: [T001]
pr: ""
issue: 8
---

# T007: CMS request allow-list

**Related:** [P01](../prd/P01-product-overview.md), [P08](../prd/P08-privacy-and-trust.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [cms-reference: allowed and blocked requests](../engineering/cms-reference.md#allowed-and-blocked-requests), [security: request allow list](../engineering/security.md#request-allow-list)  
**Depends on:** [T001](T001-project-skeleton.md)

## What

Implement the single function that checks every outgoing CMS request against the allow-list, deny by default, with tests for every allowed and blocked case.

## Why

The server must never write to the CMS: no marking seen, rating, posting or deleting ([D08](../tdr/D08-read-only-request-allow-list.md)).

## How

1. Implement the check in the `cms` module: method, host and path pattern.
2. Allow: `GET /apps/student/*.aspx`, `GET /Uploads/...`, and the login check. The two chat POSTs are added in [T025](T025-chat-allow-list-entries.md) once their URLs are confirmed.
3. Block explicitly with tests: `Goajax2`, `senddata1`, `DeleteaPost`, SignalR, any postback, any other method or host.
4. A blocked request raises an error that names the method and path only (no query values, no body).

## Acceptance criteria

- [ ] Every allowed case passes and every blocked case raises (tests).
- [ ] Requests to any other host raise.
- [ ] The error message contains no query string or body.

## Blockers

None.

## Open questions

None.
