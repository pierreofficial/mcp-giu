---
id: D09
title: Web owns the CMS, worker has no credentials
status: Accepted
date: 2026-12-19
related_prds: [P04, P05, P08]
---

# D09: Web owns the CMS, worker has no credentials

## Context

The server runs two kinds of work:

- **Fast, per-request work:** MCP tool calls, OAuth, fetching and parsing CMS pages. This needs the student's CMS session, which needs the decrypted NT hash, which needs the key from the student's token ([D04](D04-nt-hash-vault-per-connection-key.md)).
- **Slow, CPU-heavy work:** text extraction, OCR and page/slide rendering (LibreOffice). It must not slow down tool calls.

The slow work could run in a separate process. If that process could also talk to the CMS, it would need credentials, which would widen the attack surface: a bug or a compromised dependency in a file parser (PDFs and Office files are classic attack vectors) could reach every student's session.

## Decision

- **Only the `web` process talks to the CMS.** It holds the students' live CMS sessions (in memory) and **downloads the files**.
- The **`worker` process** (same Docker image, separate process) only processes bytes that were already downloaded: extraction, OCR and rendering. It **never** sees passwords, NT hashes, vault keys, tokens or CMS cookies, and has no code path to the CMS client.
- Work is handed over through a **job table in Postgres** ([D05](D05-postgres-storage-and-search.md)). The web process writes the downloaded bytes to the shared volume and queues a job. The worker writes the results back to Postgres and the volume.
- OCR and rendering run **only in the worker**, so they never block a tool call.
- Start with one `web` and one `worker` container.

> **Note (2026-12-22, [D18](D18-opt-in-notifications-key-and-background-checks.md), proposed):** D18 would add a third process, `notifier`, that also talks to the CMS and the student portal through the same clients, for students who opt in to Telegram notifications. The worker would still have no credentials, no CMS client and no keys.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Web downloads; worker processes bytes only, no credentials** | File parsers can't reach credentials or the CMS; tool calls stay fast; clear boundary | The web process does the downloads; long `sync` jobs depend on the web process holding the session | **Chosen** |
| B: Worker downloads and processes | Web is lighter | Worker needs credentials and keys; keys are only in tokens during a request, so the worker can't get them anyway without storing them | Rejected |
| C: Everything in the web process | Simplest | OCR and LibreOffice block tool calls; parsers run next to credentials | Rejected |

## Consequences

- **Positive:** The most exposed code (parsers of untrusted files) runs in a process with no secrets. The worker can be restricted further (no outbound network, read-only filesystem except the volume).
- **Negative / trade-offs:** Downloads use web-process resources. For `sync` with files, the web process downloads in the background using the student's **live** CMS session; if that session expires mid-sync, downloads pause until the student's next request ([P05](../prd/P05-search-and-sync.md#open-questions)).
- **Follow-up work:** Job table and worker in M4. Container hardening for the worker in M7.

## Evidence

None; this is a security design choice.

## Open points

- The roadmap lists "download" in the worker milestone (M4). Under this decision, M4 builds the download step in the web process and the processing steps in the worker.
- Whether the worker container gets no outbound network at all (M7).

Resolved (2026-12-19):
- Download limits in the web process: 100 MB per file, 2-minute timeout ([T029](../tasks/T029-file-download-in-web.md)).


## Related

- PRDs: [P04](../prd/P04-file-reading.md), [P05](../prd/P05-search-and-sync.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D04](D04-nt-hash-vault-per-connection-key.md), [D05](D05-postgres-storage-and-search.md), [D07](D07-hybrid-file-reading-libreoffice.md)
- Engineering: [architecture](../engineering/architecture.md), [security](../engineering/security.md)
