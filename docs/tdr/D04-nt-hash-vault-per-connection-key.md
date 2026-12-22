---
id: D04
title: NT-hash vault with a per-connection key
status: Accepted
date: 2026-12-19
related_prds: [P07, P08]
---

# D04: NT-hash vault with a per-connection key

## Context

The hosted server ([D02](D02-hosted-remote-mcp-as-production.md)) must log in to the CMS as each student, again and again, without asking them to type their password each time. CMS sessions expire after inactivity, and a fresh NTLM login takes about 2.3 s. So the server must keep *something* that lets it log in.

Facts that shape the decision:

- **NTLM can log in with the NT hash alone** (verified on 2026-12-19). The NT hash is MD4 of the UTF-16LE password. It can't be typed into ordinary login pages (webmail, the university portal), but it **can** log in to NTLM services, so it is still a secret.

  > **Correction (2026-12-20, [D16](D16-portal-access.md)):** the student portal (`portal.giu-uni.de`) is an NTLM service with the same login as the CMS, so a leaked NT hash would likely open it too, grades included. Logging in to the portal with the hash itself is not tested yet ([T088](../tasks/T088-portal-client.md)). Webmail is Microsoft 365 and doesn't accept NTLM. The decision below doesn't change; the risk is larger than stated here ([security](../engineering/security.md#assets)).
- A student may connect several AI clients (Claude, VS Code, ...). Each OAuth connection gets its own tokens.
- The server's database, backups or host could be compromised. A stolen database alone must not reveal usable credentials.
- A 401 for a stale password must not be retried, or the university's Active Directory may lock the account.

## Decision

1. **Only the NT hash is stored, never the plain password.** The plain password lives in memory only for the duration of the login request, long enough to compute the hash and make one NTLM check.
2. **Each connection has its own vault entry,** encrypted with a **random per-connection key that is not stored on the server.**
3. **The key travels inside the student's OAuth tokens** (access and refresh), which only their AI client holds. On each request, the server takes the key from the token, decrypts the hash in memory, and uses or refreshes the student's CMS session.
4. **One login per connection.** Each connection has its own entry and key. Disconnecting one leaves the others working.
5. **Deletion:** disconnect or logout deletes the entry and revokes its tokens. Entries unused for 90 days are deleted. Refresh tokens last 90 days to match.
6. **Password change:** the first 401 marks **all** of that username's entries and connections invalid at once (resolved 2026-12-19, see Open points), stops all retries, and tells the AI "your university password changed, reconnect the connector".
7. **Secrets never appear in logs, errors, tool output or backups in plain form.** Backups only contain encrypted entries, useless without the tokens.
8. **Only the web process ever decrypts the vault.** The worker never sees credentials or keys ([D09](D09-web-owns-cms-worker-has-no-credentials.md)).

   > **Note (2026-12-22, [D18](D18-opt-in-notifications-key-and-background-checks.md), proposed):** D18 would add an opt-in exception. For students who turn on Telegram notifications, and only for them, a second copy of the NT hash would be kept under a Key Vault key that only a new `notifier` process can use, so the server could log in for them without a live request. This is a variant of option C below. Students who don't opt in are unchanged.

### Proposed mechanism (to be confirmed in M6)

- Encryption: an authenticated cipher (AES-256-GCM) with a 256-bit random key per connection and the connection ID as associated data.
- Tokens: opaque random strings that embed the token ID and the vault key. The server stores only a hash of each token, never the token or the key.
- On refresh, the new tokens carry the same key.
- In memory, the decrypted hash lives in the student's live NTLM session object in the web process and is dropped when the session is evicted.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: NT hash encrypted with a per-connection key held only in the token** | Stolen DB or backup alone is useless; no plain password stored; disconnect = deletion; one compromised client doesn't affect others | Server can't log in without a live request carrying the token (no background work), see [D10](D10-on-demand-announcement-tracking.md); key handling is custom work | **Chosen** |
| B: Plain password encrypted with a server-wide key | Simple; allows background polling | A stolen DB + server key reveals every password, usable on every university service | Rejected |
| C: NT hash encrypted with a server-wide key | Hash not usable on web logins | A stolen DB + server key still gives NTLM access to every account | Rejected |
| D: Per-**user** key (shared by all of a student's connections) | One entry per student | Disconnecting one client means re-keying the others; a leaked token from one client unlocks all | Rejected in favour of per-connection |
| E: Store nothing; ask for the password at every session expiry | Nothing stored | Breaks the "log in once" experience, especially on mobile | Rejected |
| F: Keep only the CMS session cookie | No credential stored | Sessions expire after inactivity; NTLM is connection-bound | Rejected |

## Consequences

- **Positive:** A database or backup leak alone doesn't expose credentials. Students can revoke access per client. The plain password never touches disk.
- **Negative / trade-offs:**
  - The server can't contact the CMS for a student unless that student's request is in progress, or their live session is still in memory. No background polling, no push notifications ([D10](D10-on-demand-announcement-tracking.md)).
  - A stolen **token plus** database gives NTLM access to that student's account until disconnect or a password change. Tokens must be protected as secrets on our side too (never logged).
  - Server restarts drop the live sessions; the next request re-authenticates from the vault (about 2.3 s).
  - Students must be told plainly what is stored ([P08](../prd/P08-privacy-and-trust.md)).
- **Follow-up work:** M6 implements the vault, token format, disconnect and expiry; tests in [testing](../engineering/testing.md#security-and-isolation-tests).

## Evidence

- NTLM login with the NT hash alone verified against the CMS on 2026-12-19.
- A fresh login takes about 2.3 s, so a live session per student is reused.

## Open points

- **Token format inside the SDK.** How the key is embedded in tokens issued through the `mcp` SDK's OAuth provider ([D03](D03-python-fastmcp-streamable-http.md)).

Resolved (2026-12-19):
- **Several connections and a password change:** the first 401 for a username invalidates all entries and connections for that username at once, so the CMS sees only one bad attempt.
- **One live CMS session per student:** the session is shared across all of the student's connections. Whichever connection makes a request while it is expired logs in again with its own entry.
- **Access-token lifetime:** 1 hour, renewed with the refresh token (90 days).
- **Lost client:** a "disconnect all devices" page (username and password) revokes all connections; removing the last connection deletes all personal data ([P07](../prd/P07-student-login-and-onboarding.md) R15–R16).

## Related

- PRDs: [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D02](D02-hosted-remote-mcp-as-production.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md), [D10](D10-on-demand-announcement-tracking.md), [D16](D16-portal-access.md) (the portal reuses this vault)
- Engineering: [security](../engineering/security.md#password-vault), [data-model](../engineering/data-model.md#identity-and-vault)
