---
id: T111
title: D18 security review
status: Ready
milestone: M14
related_prds: [P13, P08]
related_decisions: [D18, D04, D09, D10]
depends_on: []
pr: ""
issue: 267
---

# T111: D18 security review

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [security](../engineering/security.md#notifications-key-proposed-d18), [security review T066](../engineering/security-review-T066.md)  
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
- [ ] D18's status is `Accepted` or `Rejected`, and the M14 tasks reflect it. If accepted, the issues of the unblocked tasks are `Ready` on [project 4](https://github.com/users/pierreofficial/projects/4), and [tasks/README.md](README.md) shows the same status.

## Blockers

None. The design is written (D18, P13); the review can start.

## Open questions

Steps 1–5 are done ([report](../engineering/security-review-T111.md), 2026-12-22). Step 6 waits for the owner's answers. The options and recommendations are in the [report](../engineering/security-review-T111.md#owner-decisions-needed).

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | O1: accept D18's main risk (a compromised notifier can log in as every opted-in student), with F1's hardening? | Open | |
| Q2 | O2: may a password change cost at most one failed login per system (CMS, portal), or at most one in total? Is GIU's lockout threshold known? | Open | |
| Q3 | O3: confirm a Telegram link with one tap (plus F3's safeguards), a 6-digit code typed back, or only from the sign-in page? | Open | |
| Q4 | O4: give the notifier its own database login limited to its tables? | Open | |
| Q5 | O5: move `notifier-vault-key` to a vault reachable only from the app network, or keep it in the current vault? | Open | |
