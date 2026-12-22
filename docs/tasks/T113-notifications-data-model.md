---
id: T113
title: Notifications data model and migrations
status: Blocked
milestone: M14
related_prds: [P13, P08]
related_decisions: [D18, D04]
depends_on: [T111]
pr: ""
issue: 269
---

# T113: Notifications data model and migrations

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [data-model: notifications](../engineering/data-model.md#notifications-proposed-d18), [data-model: principles](../engineering/data-model.md#principles)  
**Depends on:** [T111](T111-d18-security-review.md)

## What

One Alembic migration adds the notifications tables and the new `users` columns in [data-model](../engineering/data-model.md#notifications-proposed-d18), with store functions and tests.

## Why

Every other M14 task reads or writes these tables ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [P13](../prd/P13-telegram-notifications.md)).

## How

1. Add `telegram_links`, `telegram_link_codes`, `notification_settings`, `notifier_vault`, `notify_schedule`, `notify_fingerprints`, `notify_seen_feed`, `notify_sent_log` and `rate_budget` as in data-model.
2. Add `users.last_auth_ok_at`, `users.auth_failed_at`, `users.password_changed_at` and `users.notify_state`.
3. Every per-user table references `users.id` with `ON DELETE CASCADE`; make sure `tests/integration/test_disconnect.py` covers the new tables.
4. Store functions in `store/notifications.py`, each keyed by the caller's user ID. Add the deletion of `notify_sent_log` rows older than 90 days and of expired link codes to the worker's hourly sweep.
5. Grant `unimcp_app` the usual row rights; update [data-model](../engineering/data-model.md) from "proposed" to the real schema.

## Acceptance criteria

- [ ] The migration upgrades and downgrades cleanly (test).
- [ ] Deleting a user deletes every new per-user row (`test_disconnect.py`).
- [ ] No table has a column for a grade value or a plain username (review).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
