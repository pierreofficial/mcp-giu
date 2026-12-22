---
id: T122
title: Password stopped working alert (level 1)
status: In Review
milestone: M14
related_prds: [P13, P07]
related_decisions: [D18, D04]
depends_on: [T117]
pr: "https://github.com/pierreofficial/mcp-giu/pull/300"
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

- [x] A CMS 401 and a portal 401 in the notifier each cause at most one failed attempt per system, no second login from either process, and one message (tests against the fake CMS and portal): `tests/integration/test_notifier_rounds.py` (`test_a_cms_401_stops_the_student_before_any_portal_login`, `test_a_portal_401_stops_the_student_and_web_does_not_try_it_again`), `tests/integration/test_password_alerts.py` (`test_a_401_is_alerted_once_per_stop`, `test_a_portal_401_alone_is_alerted`, `test_the_alert_waits_for_the_end_of_quiet_hours`, `test_the_service_queues_the_alert_and_records_it_only_when_sent`).
- [x] A 401 in `web` stops notifications the same way (test): `tests/integration/test_notifier_rounds.py` (`test_a_401_in_web_stops_the_notifications_the_same_way`).
- [x] With `web` and the notifier starting a login for the same student at the same moment after a password change, there is exactly one attempt per system, so at most two (concurrency test): `tests/integration/test_notifier_rounds.py` (`test_web_and_the_notifier_at_once_make_one_cms_attempt`, `test_web_and_the_notifier_at_once_make_one_portal_attempt`).

### How it was built

- **Login guard** ([`auth/login_guard.py`](../../src/giu_cms_mcp/auth/login_guard.py)): `LoginGuard` is the `LoginGate` of one student's CMS or portal client. Each NTLM handshake runs in one transaction that takes `lock_student_login` (`pg_advisory_xact_lock`), reads the flags, runs the handshake only if the policy allows it, and records the result: a 401 calls `refuse_login`, any other answer `record_auth_ok` (`last_auth_ok_at`). A blocked handshake sends only the anonymous request, never the credentials, and the client raises its auth error (`cms_login_blocked`, `portal_login_blocked`).
  - Policies: `web` checks only the system's flag; the notifier also needs `notify_state` `on`.
  - The CMS client ([`cms/client.py`](../../src/giu_cms_mcp/cms/client.py), `GuardedNtlmAuth`) and the portal client ([`portal/client.py`](../../src/giu_cms_mcp/portal/client.py)) take the gate through `guard_logins`.
- **`refuse_login`** ([`auth/notifier_vault.py`](../../src/giu_cms_mcp/auth/notifier_vault.py)): in the guard's transaction, a CMS 401 applies D04 (`invalidate_connections`) and sets both flags; a portal 401 sets only the portal one. Both delete the copy and move `pending`/`on` to `auth_stopped` (`stop_after_auth_failure`). The vault's `invalidate_user` and `portal_refused` use it too.
- **Notifier** ([`notify/round.py`](../../src/giu_cms_mcp/notify/round.py)): each round's clients get a guard, and `on_auth_refused` now defaults to `refuse_login`. A CMS refusal skips the portal.
- **`web`** ([`cms/session_pool.py`](../../src/giu_cms_mcp/cms/session_pool.py), [`web/app.py`](../../src/giu_cms_mcp/web/app.py)): `SessionPool(login_guard=...)` guards every client. T088's one-hour in-memory portal pause is gone: a portal 401 refuses the student's portal until `reset`, and other processes read `portal_auth_failed_at` (`portal_user_refused`). The tool text now says "until you reconnect GIU MCP".
- **Level 1 message** ([`notify/auth_alert.py`](../../src/giu_cms_mcp/notify/auth_alert.py), [`notify/service.py`](../../src/giu_cms_mcp/notify/service.py)): `due_password_alerts` rebuilds the alerts from `notify_state = auth_stopped` with a linked chat, keyed per stop by `portal_auth_failed_at` in `notify_sent_log`, so it works whichever process saw the 401 and is sent once per stop. It waits for the end of the student's quiet hours (default 00:00–07:00 Cairo) and ignores stops older than 30 days. `PasswordAlerts` runs every minute (skipped while notifications are paused) and records the alert only after the send succeeds (`notify_password_alerts_queued`). Text: `messages.PASSWORD_STOPPED`.
- A student who had notifications off gets no message: `stop_after_auth_failure` leaves `off` alone. Re-arming after a new sign-in is [T123](T123-password-expiry-estimate.md).
- No migration: `users.last_auth_ok_at` and the flags exist since [T113](T113-notifications-data-model.md).

## Blockers

None. [T117](T117-notifier-service-and-scheduler.md) is merged.

## Open questions

None.
