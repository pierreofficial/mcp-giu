---
id: T122
title: Password stopped working alert (level 1)
status: Blocked
milestone: M14
related_prds: [P13, P07]
related_decisions: [D18, D04]
depends_on: [T117]
pr: ""
issue: 278
---

# T122: Password stopped working alert (level 1)

**Related:** [P13](../prd/P13-telegram-notifications.md), [P07](../prd/P07-student-login-and-onboarding.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: lockout protection](../engineering/security.md#lockout-protection)  
**Depends on:** [T117](T117-notifier-service-and-scheduler.md)

## What

The first 401 seen by the notifier or by `web` stops the student's notifications, deletes the copy, and sends the level 1 message once ([P13](../prd/P13-telegram-notifications.md) R22, R23).

## Why

Passwords expire about every 30 days with no warning, and a 401 must never be retried ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 2).

## How

1. In the notifier: on a 401 from the CMS or the portal, in one transaction, delete the copy, set `users.notify_state` to `auth_stopped` and `users.auth_failed_at`, and for a CMS 401 apply the [D04](../tdr/D04-nt-hash-vault-per-connection-key.md) rule (all connections invalid).
2. In `web`: the existing 401 handlers also delete the copy and set the same state.
3. Both processes check the state before any NTLM login.
4. Send once per stop, held during quiet hours like every message (P13 R5; the student can only act from a university PC anyway): "🔒 Your GIU password stopped working (it probably expired). Change it from a university PC, then reconnect GIU MCP in your AI app."
5. Record `users.last_auth_ok_at` on every successful NTLM login in both processes (used by [T123](T123-password-expiry-estimate.md)).

## Acceptance criteria

- [ ] A CMS 401 and a portal 401 in the notifier each cause one failed attempt in total, no second login from either process, and one message (tests against the fake CMS and portal).
- [ ] A 401 in `web` stops notifications the same way (test).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
