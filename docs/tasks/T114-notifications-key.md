---
id: T114
title: Notifications key: wrap and unwrap
status: Blocked
milestone: M14
related_prds: [P13, P08]
related_decisions: [D18, D04]
depends_on: [T113]
pr: ""
issue: 270
---

# T114: Notifications key: wrap and unwrap

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: notifications key](../engineering/security.md#notifications-key-proposed-d18), [security: password vault](../engineering/security.md#password-vault)  
**Depends on:** [T113](T113-notifications-data-model.md)

## What

`web` can write a student's notifications copy with the public key, and only the notifier can open it through Key Vault (`auth/notifier_vault.py`).

## Why

[D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 1.

## How

1. Encrypt the username and NT hash with AES-256-GCM under a fresh 32-byte data key; the user ID and the copy's ID are the associated data.
2. Wrap the data key with RSA-OAEP-256 using the public part of `notifier-vault-key`, which `web` reads once at start-up. Pin the key version and refuse to start on a mismatch.
3. In the notifier, unwrap through Key Vault's `unwrapKey` with the notifier identity, once per check round and with **no cache** (D18 decision 1.6): keep the data key in a `bytearray`, overwrite it as soon as the copy is decrypted, and drop the NT hash when the round ends.
4. Write the copy (pending) when the student links ([T115](T115-telegram-link-flow.md)), and when a student whose notifications are `auth_stopped` signs in again with Telegram still linked (re-arm, [T123](T123-password-expiry-estimate.md)).
5. Delete it on every path in D18 decision 1.4, and on any 401 (D18 decision 2), in the same transaction as the state change.
6. Keep every plain value in `Secret` types; add the module to the log-redaction tests. Dev mode uses a local RSA key file.

## Acceptance criteria

- [ ] A copy written by `web` can be opened by the notifier; `web` has no unwrap path (test and review).
- [ ] A copy moved to another user's row doesn't decrypt (test).
- [ ] Every deletion path in D18 decision 1.4 leaves no row (tests).
- [ ] The log tests find no hash, data key or username.
- [ ] After a round, the data key buffer is zeroed and no unwrapped key is kept between rounds (test).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
