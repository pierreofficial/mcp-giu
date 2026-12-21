---
id: T066
title: Security review before production
status: Ready
milestone: M8
related_prds: [P08]
related_decisions: [D04, D08, D09, D15]
depends_on: [T064]
pr: ""
issue: 67
---

# T066: Security review before production

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [security](../engineering/security.md), [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public), [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** [T064](T064-staging-deployment.md)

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

- [ ] The AI review covered the code, the full git history and the production infrastructure, and its report is in the repository or the PR.
- [ ] No secret or personal data is in the history, or any found was rotated and recorded.
- [ ] Every finding is fixed or recorded as accepted with a reason, before [T069](T069-production-deployment.md).
- [ ] Every item of [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public) is done and recorded.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Who performs the security review? | Answered | An AI security-review agent, before production. (owner, 2026-12-20) |