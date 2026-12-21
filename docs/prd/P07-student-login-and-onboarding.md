---
id: P07
title: Student login and onboarding
status: Approved
last_updated: 2026-12-21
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
9. I lose my phone. On the "disconnect all devices" page I enter my username and password, and all my connections are revoked.

## Requirements

### Adding the connector and logging in

| # | Requirement |
|---|---|
| R1 | The server is a remote MCP server (Streamable HTTP at `/mcp`) with OAuth 2.1: authorization code with PKCE and dynamic client registration (`/authorize`, `/token`, `/register`), as Claude's custom connectors require ([D03](../tdr/D03-python-fastmcp-streamable-http.md)) |
| R2 | The login page asks for the CMS username and password, explains the stored-hash risk in plain words, and links the privacy page. Design: [design-system](../engineering/design-system.md#login-and-consent-page) |
| R3 | The server checks the credentials with **one** NTLM request to the CMS. A 401 shows "wrong username or password" and is never retried |
| R4 | On success, the server stores only the NT hash, encrypted with a new random per-connection key, and gives the client an access token and a refresh token that carry that key ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)) |
| R5 | Refresh tokens last 90 days, matching the vault expiry. Access tokens last 1 hour and are renewed with the refresh token |

### Staying logged in

| # | Requirement |
|---|---|
| R6 | When the CMS session expires, the server re-authenticates from the vault without involving the student |
| R7 | Each student keeps one live, reused CMS session (a fresh login costs about 2.3 s), shared by all their connections. Whichever connection makes a request while it is expired logs in again with its own vault entry |
| R8 | **One login per connection.** Each AI client connection has its own vault entry and key. Disconnecting one leaves the others working |

### Password change and lockout safety

| # | Requirement |
|---|---|
| R9 | The first 401 from the CMS for a stored credential marks **all** of that username's vault entries and connections invalid at once, stops all retries, and returns "your university password changed, reconnect the connector" |
| R10 | Attempts on the login page are limited: at most 5 failed attempts per username per 15 minutes, and 20 attempts per source IP per hour, with a delay of 1, 2, 4, then 8 seconds after failures. The server sends at most one CMS request per attempt. Blocked attempts never reach the CMS |

### Disconnect and deletion

| # | Requirement |
|---|---|
| R11 | Disconnecting or logging out deletes that connection's vault entry and revokes its tokens |
| R12 | Vault entries unused for 90 days are deleted |
| R13 | The privacy page (on the public website, [P12](P12-public-website.md)) explains how to disconnect and how to get all of a student's data deleted ([P08](P08-privacy-and-trust.md)) |
| R15 | A "disconnect all devices" page lets a student who lost their AI client (for example a lost phone) enter their username and password to revoke all their connections. It goes through the same attempt limits as the login page (R10) |
| R16 | When a student's last connection is removed (disconnect, "disconnect all devices", or 90 days unused), all their personal data is deleted. The shared file cache is kept ([P08](P08-privacy-and-trust.md)) |

### Dev mode

| # | Requirement |
|---|---|
| R14 | Dev mode runs over stdio, skips OAuth and reads one account from environment variables. It is for the developer only and is never exposed on a network |

## Non-goals

- Single sign-on with the university (there is none for third parties, and IT is not contacted).
- Storing the plain password.
- Accounts or passwords separate from the CMS account.
- A student dashboard. The only pages are login and consent, disconnect (including "disconnect all devices") and privacy.

## Acceptance criteria

- [ ] A wrong password gives exactly one 401 from the CMS and a clear message (M1, dev mode; M6, login page).
- [ ] Two test accounts work side by side and can't see each other's data (M6).
- [ ] After a simulated password change, the first 401 invalidates all of that student's entries, no further CMS request is sent for any of them, and reconnecting works (M6).
- [ ] Repeated wrong passwords for one username are blocked before reaching the CMS (M6).
- [ ] Disconnecting one of two connections leaves the other working (M6).
- [ ] The "disconnect all devices" page revokes all of a student's connections, and removing the last connection deletes their personal data (M6).
- [ ] The full flow works from Claude web on production with the owner's account (M7) and from the Claude mobile app in production (M8).

## Open questions

None.

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| Exact login attempt limits and delay curve | 5 failed attempts per username per 15 minutes; 20 attempts per IP per hour; delay of 1, 2, 4, then 8 seconds (R10) |
| Access-token lifetime | 1 hour, renewed with the refresh token (R5) |
| Should one 401 invalidate all entries for the same username? | Yes, all at once, to avoid repeated attempts that could lock the university account (R9) |
| Is the CMS session shared across connections, and which entry re-authenticates it? | One shared session per student; whichever connection makes a request while it is expired logs in again (R7) |
| How a student who lost their AI client deletes their data | A "disconnect all devices" page: re-enter username and password to revoke all connections (R15). Removing the last connection deletes all personal data (R16) |

## Related

- TDRs: [D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)
- Engineering: [security](../engineering/security.md), [design-system](../engineering/design-system.md#login-and-consent-page), [architecture](../engineering/architecture.md#login-flow)
- Milestones: M1 (dev mode, no-retry-on-401), M6 (hosted login), M13 (get-started guides on the website, [P12](P12-public-website.md))
