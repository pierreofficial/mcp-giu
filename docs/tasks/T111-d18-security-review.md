---
id: T111
title: D18 security review
status: Done
milestone: M14
related_prds: [P13, P08]
related_decisions: [D18, D04, D09, D10]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/285"
issue: 267
---

# T111: D18 security review

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [security](../engineering/security.md#notifications-key-d18), [security review T066](../engineering/security-review-T066.md)  
**Depends on:** none  
**Report:** [security review T111](../engineering/security-review-T111.md)

## What

An AI security-review agent reviews the proposed design in [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) and [P13](../prd/P13-telegram-notifications.md) before any code is written. The owner then accepts, changes or rejects D18 from its report.

## Why

D18 lets a server process log in as a student without a live request, which D04 was built to prevent. The owner asked for a security review before going ahead (2026-12-22).

## How

1. Review D18 against the [threat model](../engineering/security.md#threat-model): a stolen database or backup, a compromised `web`, a compromised `notifier`, a stolen managed-identity token, a leaked bot token, a hijacked Telegram account, a forged or replayed `/start` code.
2. Check the lockout reasoning: one failed attempt per password change, the `web`/notifier race in D18 decision 2.4, and whether the shared flag closes it well enough.
3. Check the points decided on 2026-12-22 ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#7-points-decided-on-2026-12-22) decision 7): a Standard vault with an RSA 2048 key, and no cache of unwrapped data keys. Raise a finding if either should change.
4. Check that no grade value can reach Telegram or the logs, and that fingerprints can't be reversed without `notifier-hmac-key`.
5. Write the report to `docs/engineering/security-review-T111.md`, in the format of [T066](../engineering/security-review-T066.md): findings with severity, a fix for each, and owner decisions.
6. Update D18 with the decisions and set it to `Accepted` (or `Rejected`). Once accepted, unblock the M14 tasks that depend on it: set their status to `Ready` in the task files and move their issues from `Blocked` to `Ready` on [project 4](https://github.com/users/pierreofficial/projects/4).

## Acceptance criteria

- [x] The report exists and every finding has a fix in a named task or an owner decision ([report](../engineering/security-review-T111.md)).
- [x] The key size and the no-cache rule are confirmed or changed by a finding (confirmed: [F15, F16](../engineering/security-review-T111.md#f15-info-confirmed-rsa-2048-in-the-standard-vault)).
- [x] D18's status is `Accepted` or `Rejected`, and the M14 tasks reflect it. If accepted, the issues of the unblocked tasks are `Ready` on [project 4](https://github.com/users/pierreofficial/projects/4), and [tasks/README.md](README.md) shows the same status: D18 `Accepted` on 2026-12-22; T112, T113, T124 and T125 `Ready`; the rest stay `Blocked` on their dependencies.

## Blockers

None. The design is written (D18, P13); the review can start.

## Open questions

Answered by the owner on 2026-12-22, each as the [report](../engineering/security-review-T111.md#owner-decisions-2026-12-22) recommended. Recorded in [D18 decision 8](../tdr/D18-opt-in-notifications-key-and-background-checks.md#8-security-review-decisions-2026-12-22).

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | O1: accept D18's main risk (a compromised notifier can log in as every opted-in student), with F1's hardening? | Answered | Owner, 2026-12-22: yes (A), with F1's hardening: the compromise runbook ([T126](T126-notifications-monitoring-and-alerts.md)), a narrower allow-list ([T117](T117-notifier-service-and-scheduler.md)) and no other secrets in the notifier ([T124](T124-notifier-infrastructure.md)). |
| Q2 | O2: may a password change cost at most one failed login per system (CMS, portal), or at most one in total? Is GIU's lockout threshold known? | Answered | Owner, 2026-12-22: at most one per system (A). GIU's lockout threshold is **unknown**, so [T122](T122-password-stopped-alert.md) assumes a low one and stays conservative. |
| Q3 | O3: confirm a Telegram link with one tap (plus F3's safeguards), a 6-digit code typed back, or only from the sign-in page? | Answered | Owner, 2026-12-22: one tap on Start, with F3's safeguards (A, [T115](T115-telegram-link-flow.md)). |
| Q4 | O4: give the notifier its own database login limited to its tables? | Answered | Owner, 2026-12-22: yes (A): `unimcp_notifier` ([T113](T113-notifications-data-model.md)) and the secret `database-url-notifier` ([T124](T124-notifier-infrastructure.md)). |
| Q5 | O5: move `notifier-vault-key` to a vault reachable only from the app network, or keep it in the current vault? | Answered | Owner, 2026-12-22: keep the current vault for now (B); revisit if the notifier ever gets ingress. |
