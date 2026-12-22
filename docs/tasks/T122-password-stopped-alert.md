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

1. In the notifier: on a 401 from the CMS or the portal, in one transaction, delete the copy, set `users.notify_state` to `auth_stopped` and the system's flag (`cms_auth_failed_at` sets both, `portal_auth_failed_at` only the portal one), and for a CMS 401 apply the [D04](../tdr/D04-nt-hash-vault-per-connection-key.md) rule (all connections invalid).
2. In `web`: the existing 401 handlers also delete the copy and set the same state.
3. One login at a time per student ([F2](../engineering/security-review-T111.md#f2-medium-planned-one-failed-attempt-per-password-change-isnt-guaranteed), owner decision O2): both processes take `pg_advisory_xact_lock` on the student and hold it from reading the flags, through the NTLM handshake, to recording the result, for the CMS and the portal. Neither logs in to a system whose flag is set. The notifier logs in to the CMS first in a round and skips the portal if the CMS refuses. `web`'s in-memory portal pause and refused set move to these flags in Postgres. GIU's lockout threshold is unknown, so assume a low one: never retry after a 401.
4. Send once per stop; in quiet hours it waits, rebuilt from `notify_state` after they end ([F6](../engineering/security-review-T111.md#f6-low-planned-held-and-retried-messages-need-storage-that-the-data-model-forbids)) (P13 R5; the student can only act from a university PC anyway): "🔒 Your GIU password stopped working (it probably expired). Change it from a university PC, then reconnect GIU MCP in your AI app."
5. Record `users.last_auth_ok_at` on every successful NTLM login in both processes (used by [T123](T123-password-expiry-estimate.md)).

## Acceptance criteria

- [ ] A CMS 401 and a portal 401 in the notifier each cause at most one failed attempt per system, no second login from either process, and one message (tests against the fake CMS and portal).
- [ ] A 401 in `web` stops notifications the same way (test).
- [ ] With `web` and the notifier starting a login for the same student at the same moment after a password change, there is exactly one attempt per system, so at most two (concurrency test).

## Blockers

Waits for [T117](T117-notifier-service-and-scheduler.md).

## Open questions

None.
