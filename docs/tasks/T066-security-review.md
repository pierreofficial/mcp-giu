---
id: T066
title: Security review before production
status: Done
milestone: M8
related_prds: [P08]
related_decisions: [D04, D08, D09, D15]
depends_on: []
pr: "https://github.com/pierreofficial/mcp-giu/pull/247"
issue: 67
---

# T066: Security review before production

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [security](../engineering/security.md), [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public), [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** none. [T064](T064-staging-deployment.md) was dropped: it was closed as won't do (production directly, no separate staging, owner 2026-12-21), and the production infrastructure it planned is in place. There is no staging environment (owner decision, [D15 open points](../tdr/D15-azure-container-apps-hosting.md#open-points)): production in `rg-unimcp-prod` is the only environment, so the review ran against it and doesn't wait for a staging stack.  
**Report:** [security review T066](../engineering/security-review-T066.md)

## What

An AI security-review agent reviews, before production ([T069](T069-production-deployment.md)):

- the code;
- the git history;
- the Azure infrastructure of production (there is no staging; the review runs before the student launch).

Every finding is fixed or recorded.

## Why

- The plan requires a security review before launch (plan section 10).
- The repository is already public ([T067](T067-make-repo-public.md) note), so the history scan is now about what is already visible.
- Production will hold students' encrypted NT hashes. Its infrastructure ([D15](../tdr/D15-azure-container-apps-hosting.md)) must be checked as well as the code.

## How

1. Run an AI security-review agent on `main` once production works, before the student launch. The agent reviews; it doesn't change Azure resources. Give it [security](../engineering/security.md), the TDRs and `infra/`.
2. **Code:**
   - the vault and key handling ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md));
   - OAuth and the login page (CSRF, rate limits, `GIU_TRUSTED_PROXIES`);
   - the request allow-list ([D08](../tdr/D08-read-only-request-allow-list.md));
   - per-user isolation and the file access rule;
   - path handling in the file store;
   - logging rules (no secrets or content in logs);
   - the archive importer;
   - dependency versions (known vulnerabilities).
3. **Git history:** scan the full history for secrets and personal data (for example with `gitleaks` or `trufflehog`). Confirm fixtures are synthetic.
4. **Infrastructure** (Bicep and the deployed production stack):
   - Postgres has no public endpoint and requires TLS;
   - the storage account accepts only the ACA subnet;
   - Key Vault has purge protection and RBAC, and only the apps' identity can read secrets;
   - the `worker` app has no `GIU_*` variable and no reference to the `hmac-key` secret ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md));
   - the deploy identity's role is limited to its resource group, and the federated credential is limited to the GitHub environment;
   - ingress is HTTPS only;
   - the image runs as a non-root user and contains no secret;
   - GitHub Actions use pinned actions and least-privilege `permissions`.
5. **Decide the open infrastructure points [D15](../tdr/D15-azure-container-apps-hosting.md#open-points) assigns to this review:** separate Postgres roles for migrations and the app. Also decide whether the worker can run without outbound internet access ([security: infrastructure](../engineering/security.md#infrastructure)).
6. Record the findings in a short report under `docs/engineering/` or in the PR, each fixed or accepted with a reason. Open tasks for larger fixes.

**Owner steps:**
- start the review agent and read the report;
- accept or reject each finding that isn't fixed;
- grant the agent read access (Reader role) to the production resource group `rg-unimcp-prod`, if it reviews the deployed resources and not only `infra/`.

## Acceptance criteria

- [x] The AI review covered the code, the full git history and the production infrastructure, and its report is in the repository or the PR: [security review T066](../engineering/security-review-T066.md).
- [x] No secret or personal data is in the history, or any found was rotated and recorded: gitleaks and trufflehog found only public Azure role IDs and fake test values; the owner's own e-mail in early commit authors is recorded as accepted (report F12).
- [x] Every finding is fixed or recorded as accepted with a reason, before [T069](T069-production-deployment.md): F1, F4 and F5 are fixed; the owner answered Q2 to Q5 on 2026-12-21, and F2, F3, F6 (in part), F7 (Key Vault), F9 and F10 are fixed, F8 and the rest of F7 accepted ([report: owner decisions](../engineering/security-review-T066.md#owner-decisions-2026-12-21)). The apps switch to the new identities and role when the owner runs Infra after the merge.
- [x] The apps run on their own identities and the app role, and the old shared access is removed: on 2026-12-23 each app had only its own identity. At 01:08 UTC the coordinator deleted the vault-wide *Key Vault Secrets User* assignment of `id-unimcp-apps-prod`, then the identity, and soft-deleted the secret `database-url` (recoverable until 2027-03-23), after checking that nothing on `main` and no app or job used them. Afterwards `web`, `worker` and `notifier` were running and `/healthz` answered 200 ([operations](../engineering/operations.md#switching-to-per-app-identities-and-the-app-role-t066), step 5).
- [x] Every item of [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public) is done and recorded: history scanned, fixtures confirmed synthetic, allow-list and vault code reviewed (report, "Verified as expected").

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Who performs the security review? | Answered | An AI security-review agent, before production. (owner, 2026-12-20) |
| Q2 | Postgres roles (step 5, report F3): split into an admin role for `migrate` and a DML-only role for `web` and the worker, in a follow-up task? | Answered | Yes, with `verify-full` TLS (F9) and no downtime; done in the follow-up PR (owner, 2026-12-21). |
| Q3 | Worker outbound access (step 5, report F5): keep outbound internet now that LibreOffice gets no external links, or add a NAT gateway or firewall to deny it? | Answered | Keep it: the worker needs to reach the CMS (owner, 2026-12-21). |
| Q4 | Map the UPN form (`jane@giu-uni.de`) to `jane` like `GIUAS\jane` (report F1)? | Answered | Yes, for `giu-uni.de` only; done (owner, 2026-12-21). |
| Q5 | Accept or schedule the owner-only findings F2 (separate identities), F6 (GitHub settings), F7 (diagnostic logs), F8 (Key Vault public network), F10 (digest-pinned images)? | Answered | Fix F2, F6 (required CI, Dependabot alerts, SHA pinning), F7 (Key Vault audit logs only) and F10; accept F8 (owner, 2026-12-21). Done, see the [report](../engineering/security-review-T066.md#owner-decisions-2026-12-21). |