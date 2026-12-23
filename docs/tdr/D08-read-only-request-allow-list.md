---
id: D08
title: Read-only request allow-list
status: Accepted
date: 2026-12-19
related_prds: [P01, P02, P03, P04, P06, P08]
---

# D08: Read-only request allow-list

## Context

The CMS has several endpoints that change state, and some of them are on the same pages we read:

- `CourseViewStn.aspx/Goajax2`: rates content.
- `senddata1`: marks content as "seen".
- `DeleteaPost` and a SignalR hub on the group chat page: delete and post messages.
- ASP.NET WebForms postbacks (`__doPostBack`, form submits), "Report an Issue", complaints, chat posts.

The server acts **as the student**. A bug that sends any of these would change the student's CMS state (mark everything seen, rate content, delete a chat message) without their knowledge. It would also make the server far more visible and objectionable to the university. We promise students that the server is read-only ([P08](../prd/P08-privacy-and-trust.md)).

## Decision

Every outgoing request to the CMS goes through **one function that checks it against an allow-list** before it is sent. Anything not on the list is blocked, logged (without secrets) and counted, and the tool returns an internal error.

**Allowed:**

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` and the NTLM login redirect to `/apps/student/HomePageStn.aspx` | Login check |
| `GET` | `/apps/student/*.aspx` (with query string) | Read pages |
| `GET` | `/Uploads/...` | Download files |
| `POST` | Group chat `GetallPosts` | Read recent chat messages |
| `POST` | Group chat `getolderposts` | Read older chat messages |

These two chat PageMethods are the **only** POSTs allowed.

**Explicitly blocked** (tested to be blocked, even if a future pattern would match them):

| Request | Why |
|---|---|
| `Goajax2` | Rates content |
| `senddata1` | Marks content "seen" |
| `DeleteaPost` | Deletes a chat post |
| SignalR hub (any `/signalr` path, WebSocket upgrade) | Live chat, can post |
| Any POST with `__VIEWSTATE` / `__EVENTTARGET` (form postback) | Form submit |
| Any other method (`PUT`, `DELETE`, `PATCH`, ...) | Not needed |
| Any host other than `cms.giu-uni.de` | The CMS client only talks to the CMS |

Other rules in the same layer:

- **No retry on 401** ([D04](D04-nt-hash-vault-per-connection-key.md)).
- **Per-user rate limit** and a **global cap** on requests per second toward the CMS.
- **Kill switch:** one setting pauses all CMS traffic ([operations](../engineering/operations.md#kill-switch)).
- External links in course content (GitHub, Google Forms, Calendly) are returned as links, never fetched.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Central allow-list, deny by default** | Writes are impossible unless someone edits one list, visible in review; easy to test | Every new page needs an explicit entry | **Chosen** |
| B: Block-list of known write endpoints | Less friction | Unknown write endpoints get through | Rejected |
| C: Code review only | No code | One mistake changes students' CMS state | Rejected |

## Consequences

- **Positive:** The read-only promise is enforced in code and tests, not by convention. Reviewers check one file for any change in what we send.
- **Negative / trade-offs:** Adding a new page means updating the list and its tests. A blocked request in production is a bug and fires an alert.
- **Follow-up work:** Allow-list and its tests in M1; chat entries in M3 after the chat's URLs are confirmed.

## Evidence

- CMS investigation 2026-12-19: plain GETs of `/Uploads/...` trigger neither `senddata1` nor `Goajax2`. The only JSON PageMethod on course pages is `Goajax2` (a write).

## Open points

None.

Note (2026-12-20): the student portal (`portal.giu-uni.de`) gets its own allow-list with the same deny-by-default shape, proposed in [D16](D16-portal-access.md). This CMS allow-list doesn't change. D16 also asks whether a few exact, read-only portal postbacks may be allowed; if so, the exception applies to the portal allow-list only.

Resolved (2026-12-20, [T059](../tasks/T059-global-cms-cap.md)):
- Global limit: at most **5 CMS requests per second for the whole server**, across all users, on top of the per-user limit. It is a setting so it can be tuned after the beta.

Resolved (2026-12-19):
- Per-user limit: 30 CMS requests per minute, burst of 10 ([T010](../tasks/T010-per-user-rate-limiter.md)). Since [T143](../tasks/T143-wait-instead-of-refusing.md) a tool call waits up to about 15 seconds for it instead of being refused at once; the limit is unchanged.

Resolved (2026-12-20, [T024](../tasks/T024-chat-protocol-discovery.md)):
- The chat page is `/apps/student/Chat/StnGroupChat.aspx` (a subfolder, so `GET /apps/student/*.aspx` doesn't cover it and it needs its own entry). Its read PageMethods are `POST /apps/student/Chat/StnGroupChat.aspx/GetallPosts` and `/getolderposts` ([cms-reference](../engineering/cms-reference.md#group-chat-chatstngroupchataspx)). The entries are added in [T025](../tasks/T025-chat-allow-list-entries.md).

## Related

- PRDs: [P01](../prd/P01-product-overview.md), [P02](../prd/P02-courses-and-content.md), [P03](../prd/P03-announcements-notifications.md), [P04](../prd/P04-file-reading.md), [P06](../prd/P06-group-chat.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D01](D01-http-scraping-with-ntlm.md), [D04](D04-nt-hash-vault-per-connection-key.md), [D16](D16-portal-access.md) (portal allow-list)
- Engineering: [cms-reference](../engineering/cms-reference.md#allowed-and-blocked-requests), [security](../engineering/security.md#request-allow-list)
