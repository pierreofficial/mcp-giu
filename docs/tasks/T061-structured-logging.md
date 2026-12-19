---
id: T061
title: Structured logs without secrets
status: In Review
milestone: M7
related_prds: [P08]
related_decisions: [D04]
depends_on: [T006]
pr: "https://github.com/pierreofficial/mcp-giu/pull/106"
issue: 62
---

# T061: Structured logs without secrets

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: logging rules](../engineering/security.md#logging-rules)  
**Depends on:** [T006](T006-config-and-secret-types.md)

## What

Structured logging for web and worker that never contains passwords, hashes, keys, tokens, cookies or CMS content, with a test that fails if a secret appears.

## Why

Secrets never appear in logs in plain form ([security](../engineering/security.md#logging-rules)).

## How

1. Configure structured logs following the logging rules.
2. Add a test that runs a full login and tool call with known fake secrets and scans all log output for them.

## Acceptance criteria

- [x] The scrub test passes and fails if a secret is logged deliberately. Evidence: `tests/unit/test_logs.py::test_a_full_fake_session_logs_no_secret_or_content` runs a fake login, `list_courses` calls (normal page with a session cookie, a layout change, a redirect to a blocked page) and a wrong-password 401 through the MCP client with logging configured as in production at DEBUG. It checks that the events `cms_request`, `cms_layout_changed`, `cms_request_blocked` and `cms_auth_rejected` were written, then scans every line for the username, both passwords, their NT hashes, every `Authorization` token sent, the session cookie, the database password and a query token. `test_the_scan_catches_a_logged_secret` logs the password deliberately and the same scan finds it. The formatter tests cover `Secret` and bytes fields, exceptions without messages, and scrubbing of hash, `Authorization` and cookie values.
- [x] Logs contain no CMS page content. Evidence: the same scan includes the three course names from the fixture page, and `test_third_party_logs_only_from_warning` shows third-party debug and info lines, which can quote URLs and content, are dropped. CMS requests are logged as method, path without query, status and duration only.

## Blockers

None.

## Open questions

None.
