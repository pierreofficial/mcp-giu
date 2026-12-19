---
id: T054
title: NT-hash vault with per-connection key
status: Ready
milestone: M6
related_prds: [P07, P08]
related_decisions: [D04]
depends_on: [T052, T053]
pr: ""
issue: 55
---

# T054: NT-hash vault with per-connection key

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: password vault](../engineering/security.md#password-vault), [data-model: identity and vault](../engineering/data-model.md#identity-and-vault)  
**Depends on:** [T052](T052-oauth-authorization-server.md), [T053](T053-login-page.md)

## What

Store only the NT hash, encrypted with AES-256-GCM using a random per-connection key that is not stored on the server and travels inside the student's tokens.

## Why

A stolen database alone must not be decryptable ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)).

## How

1. Add migrations for `users` changes, `connections` and `vault_entries`.
2. On login: compute the NT hash, generate a key, encrypt, store the ciphertext, put the key in the tokens.
3. Store the username only as a keyed hash (`users.username_key`). The plain username, needed for NTLM, is encrypted inside the vault entry with the NT hash (Q1).
4. Never log the hash or the key.

## Acceptance criteria

- [ ] The database holds no plain password, hash or key (test).
- [ ] No table holds a plain username (test).
- [ ] A token decrypts its own entry and no other (test).
- [ ] Two connections for the same student have different keys (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Is the plain username stored in `users`, or only inside the encrypted vault entry with a keyed hash as the lookup key? ([data-model](../engineering/data-model.md#users), [P08](../prd/P08-privacy-and-trust.md#open-questions)) | Answered | Keyed hash only, never in plain text. (2026-12-19) |
