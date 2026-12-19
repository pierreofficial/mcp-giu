---
id: P07
title: Student login and onboarding
status: Approved
last_updated: 2026-12-19
related_tdrs: [D02, D03, D04]
---

# P07: Student login and onboarding

## Problem

To read a student's CMS, the server needs to log in as that student. The CMS only supports NTLM with the university username and password. The student must be able to connect from a phone in a minute, without installing anything, without logging in again every day, and without their account getting locked. They must also be able to disconnect and have everything deleted.

## Users

All students, once per AI client they connect (for example Claude, plus VS Code later).

## User stories

1. As a student, I open Claude on my phone, add a custom connector with the server URL, and Claude opens the server's login page.
2. On the login page, I see plainly what the server stores (an encrypted form of my password), what that means, and a link to the privacy page. I enter my CMS username and password and press "Connect".
3. If I mistype my password, I see "wrong username or password" right away. The server tried once and didn't retry, so my university account isn't at risk of being locked.
4. After connecting, I don't log in again unless I change my university password or disconnect, even though CMS sessions expire.
5. I also use VS Code. I add the connector there and log in once more. Disconnecting VS Code later leaves Claude working.
6. After I change my university password, the assistant tells me "your university password changed, reconnect the connector" instead of failing repeatedly.
7. I disconnect the connector, and the server deletes my stored password hash for that connection.
8. Someone who knows my username tries passwords on the login page. After a few failures they are slowed down and then blocked, before my university account locks.

## Requirements

### Adding the connector and logging in

| # | Requirement |
|---|---|
| R1 | The server is a remote MCP server (Streamable HTTP at `/mcp`) with OAuth 2.1: authorization code with PKCE and dynamic client registration (`/authorize`, `/token`, `/register`), as Claude's custom connectors require ([D03](../tdr/D03-python-fastmcp-streamable-http.md)) |
| R2 | The login page asks for the CMS username and password, explains the stored-hash risk in plain words, and links the privacy page. Design: [design-system](../engineering/design-system.md#login-and-consent-page) |
| R3 | The server checks the credentials with **one** NTLM request to the CMS. A 401 shows "wrong username or password" and is never retried |
| R4 | On success, the server stores only the NT hash, encrypted with a new random per-connection key, and gives the client an access token and a refresh token that carry that key ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)) |
| R5 | Refresh tokens last 90 days, matching the vault expiry |

### Staying logged in

| # | Requirement |
|---|---|
| R6 | When the CMS session expires, the server re-authenticates from the vault without involving the student |
| R7 | Each student keeps one live, reused CMS session (a fresh login costs about 2.3 s) |
| R8 | **One login per connection.** Each AI client connection has its own vault entry and key. Disconnecting one leaves the others working |

### Password change and lockout safety

| # | Requirement |
|---|---|
| R9 | The first 401 from the CMS for a stored credential marks the vault entry invalid, stops all retries, and returns "your university password changed, reconnect the connector" |
| R10 | Failed attempts on the login page are limited per username per hour and per source IP, with an increasing delay after each failure. The server sends at most one CMS request per attempt. Blocked attempts never reach the CMS |

### Disconnect and deletion

| # | Requirement |
|---|---|
| R11 | Disconnecting or logging out deletes that connection's vault entry and revokes its tokens |
| R12 | Vault entries unused for 90 days are deleted |
| R13 | The privacy page explains how to disconnect and how to get all of a student's data deleted ([P08](P08-privacy-and-trust.md)) |

### Dev mode

| # | Requirement |
|---|---|
| R14 | Dev mode runs over stdio, skips OAuth and reads one account from environment variables. It is for the developer only and is never exposed on a network |

## Non-goals

- Single sign-on with the university (there is none for third parties, and IT is not contacted).
- Storing the plain password.
- Accounts or passwords separate from the CMS account.
- A student dashboard. The only pages are login, consent/disconnect and privacy.

## Acceptance criteria

- [ ] A wrong password gives exactly one 401 from the CMS and a clear message (M1, dev mode; M6, login page).
- [ ] Two test accounts work side by side and can't see each other's data (M6).
- [ ] After a simulated password change, the first 401 marks the entry invalid, no further CMS request is sent for it, and reconnecting works (M6).
- [ ] Repeated wrong passwords for one username are blocked before reaching the CMS (M6).
- [ ] Disconnecting one of two connections leaves the other working (M6).
- [ ] The full flow works from Claude web on staging (M7) and from the Claude mobile app in production (M8).

## Open questions

| Question | Owner / when to decide |
|---|---|
| Exact attempt limits (the plan says "a few" failures per username per hour and per IP) and the delay curve | M6 |
| Access-token lifetime (only the refresh-token lifetime, 90 days, is set) | M6 |
| With several connections, a password change makes each connection's entry hit its own first 401. Should one 401 invalidate all entries for the same username, to keep the number of bad attempts toward the CMS at one? | M6, see [D04](../tdr/D04-nt-hash-vault-per-connection-key.md#open-points) |
| The plan keeps one live CMS session per student but one vault entry per connection. Which connection's entry re-authenticates the shared session, and is the session shared across connections? | M6 |
| How a student who lost access to their AI client (lost phone) deletes their data | M6, with [P08](P08-privacy-and-trust.md) |

## Related

- TDRs: [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)
- Engineering: [security](../engineering/security.md), [design-system](../engineering/design-system.md#login-and-consent-page), [architecture](../engineering/architecture.md#login-flow)
- Milestones: M1 (dev mode, no-retry-on-401), M6 (hosted login), M8 (student guide)
