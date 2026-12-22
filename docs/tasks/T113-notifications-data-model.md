---
id: T113
title: Notifications data model and migrations
status: In Review
milestone: M14
related_prds: [P13, P08]
related_decisions: [D18, D04]
depends_on: [T111]
pr: "https://github.com/pierreofficial/mcp-giu/pull/290"
issue: 269
---

# T113: Notifications data model and migrations

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [data-model: notifications](../engineering/data-model.md#notifications-d18), [data-model: principles](../engineering/data-model.md#principles)  
**Depends on:** [T111](T111-d18-security-review.md)

## What

One Alembic migration adds the notifications tables and the new `users` columns in [data-model](../engineering/data-model.md#notifications-d18), with store functions and tests.

## Why

Every other M14 task reads or writes these tables ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [P13](../prd/P13-telegram-notifications.md)).

## How

1. Add `telegram_links`, `telegram_link_codes`, `notification_settings`, `notifier_vault`, `notify_schedule`, `notify_fingerprints`, `notify_seen_feed`, `notify_sent_log` and `rate_budget` as in data-model.
2. Add `users.last_auth_ok_at`, `users.cms_auth_failed_at`, `users.portal_auth_failed_at`, `users.password_changed_at` and `users.notify_state`. A CMS 401 sets both flags, a portal 401 only the portal one ([F2](../engineering/security-review-T111.md#f2-medium-planned-one-failed-attempt-per-password-change-isnt-guaranteed), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 2.4).
3. Every per-user table references `users.id` with `ON DELETE CASCADE`; make sure `tests/integration/test_disconnect.py` covers the new tables.
4. Store functions in `store/notifications.py`, each keyed by the caller's user ID. Add the deletion of `notify_sent_log` rows older than 90 days and of expired link codes to the worker's hourly sweep.
5. Grant `unimcp_app` the usual row rights. Add a role `unimcp_notifier`, created or updated by `mcp-giu migrate` like `unimcp_app` (its password in a new Key Vault secret, [T124](T124-notifier-infrastructure.md)), with rights only on: the notifications tables, the `users` columns above plus `id`, `connections` and `vault_entries` (to invalidate them on a CMS 401), `announcement_versions`, `settings` and `rate_budget` ([F11](../engineering/security-review-T111.md#f11-low-planned-o4-the-notifier-would-use-the-role-that-can-change-every-table), owner decision O4). Update [data-model](../engineering/data-model.md) from "planned" to the real schema.
6. A helper for every keyed hash (`item_key`, `fingerprint`, `event_key`): HMAC-SHA256 with `notifier-hmac-key` of length-prefixed fields, starting with a purpose tag and version (for example `fp:v1`), then the user ID and the category, then the item and what was seen ([F5](../engineering/security-review-T111.md#f5-medium-planned-fingerprints-are-equal-across-students)).

## Acceptance criteria

- [x] The migration upgrades and downgrades cleanly (test): `test_the_notifications_migration_downgrades_and_upgrades_cleanly`.
- [x] Deleting a user deletes every new per-user row (`test_disconnect.py`): `test_the_last_disconnect_deletes_the_students_notifications_data`, `test_every_per_user_table_is_deleted_with_its_user`.
- [x] No table has a column for a grade value or a plain username (review): reviewed, and `test_no_column_holds_a_grade_or_a_plain_username`.
- [x] `unimcp_notifier` can't read or change any other table, for example `tokens`, `jobs` or `audit_log` (test): `tests/integration/test_notifier_role.py`.
- [x] Two students with the same grade get different fingerprints, and an `item_key` never equals a `fingerprint` of the same input (test): `tests/unit/test_notify_keys.py`.

## Blockers

None.

## Open questions

None.
