---
id: D03
title: Python 3.12, FastMCP and Streamable HTTP
status: Accepted
date: 2026-12-19
related_prds: [P01, P04, P07]
---

# D03: Python 3.12, FastMCP and Streamable HTTP

## Context

We need:

- an MCP server that speaks **Streamable HTTP** in production and **stdio** in dev mode, from the same code;
- an **OAuth 2.1** authorization server with PKCE and **dynamic client registration**, which Claude's custom connectors require;
- NTLM HTTP requests (verified with `requests-ntlm`, including NT-hash login, see [D01](D01-http-scraping-with-ntlm.md));
- strong file libraries for PDF, OCR, PPTX, DOCX, XLSX and ZIP ([D07](D07-hybrid-file-reading-libreoffice.md)).

## Decision

We use **Python 3.12** with the official **`mcp` Python SDK (`FastMCP`)**.

| Area | Choice |
|---|---|
| MCP | `mcp` SDK, `FastMCP`. Streamable HTTP transport at `/mcp` in production, stdio in dev mode |
| Web / OAuth | The SDK's auth support (OAuth 2.1, PKCE, dynamic client registration) on Starlette + Uvicorn. Endpoints `/authorize`, `/token`, `/register`, plus the login page and a health check |
| HTTP to CMS | `requests` + `requests-ntlm`, run in a thread pool (both libraries are synchronous) |
| HTML | `beautifulsoup4` + `lxml` |
| File text | `pymupdf`, `python-pptx`, `python-docx`, `openpyxl`, `zipfile` |
| OCR | `rapidocr-onnxruntime`, on PDF pages without a text layer and on large embedded images in PDF, PPTX and DOCX ([D07](D07-hybrid-file-reading-libreoffice.md)) |
| Database access | SQLAlchemy Core (not the ORM) on the psycopg 3 driver; Alembic for migrations (resolved in M1, see open points) |
| Packaging | `uv` project; one Docker image (app + LibreOffice) for both `web` and `worker`; `docker compose` for dev and a first deployment |
| Tests | `pytest` |

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Python 3.12 + official `mcp` SDK (FastMCP)** | Official SDK with Streamable HTTP and OAuth support; NTLM verified in Python; best file and OCR libraries; one language for web and worker | Synchronous NTLM library needs a thread pool; Python is slower than compiled languages (not a bottleneck: the CMS is) | **Chosen** |
| B: TypeScript + official TS SDK | Mature SDK, good async | NTLM and file extraction libraries are weaker; OCR and PDF rendering would need native tools anyway | Rejected |
| C: Python with a hand-written MCP/HTTP layer | Full control | Re-implements the protocol and OAuth; more security risk | Rejected |
| D: SSE transport (older remote MCP) | Older clients | Superseded by Streamable HTTP in the MCP spec | Rejected |

## Consequences

- **Positive:** The same tool functions serve stdio and HTTP. OAuth follows the SDK's tested implementation. File handling uses well-known libraries.
- **Negative / trade-offs:** We depend on the SDK's auth APIs, which are still evolving. Blocking NTLM calls must stay in the thread pool so they don't block the event loop. The Docker image is large because of LibreOffice.
- **Follow-up work:** Pin SDK versions and test the OAuth flow with the SDK's test client (M6).

## Evidence

- `requests` + `requests-ntlm` with NT-hash login verified against the CMS on 2026-12-19.

## Open points

- How the per-connection vault key is carried in the SDK's token model ([D04](D04-nt-hash-vault-per-connection-key.md#open-points)).

Resolved (2026-12-19):
- Postgres access: SQLAlchemy Core (not the ORM) with the psycopg 3 driver; Alembic for migrations ([T004](../tasks/T004-database-access-and-migrations.md)).
- Linting and type checking: ruff (lint and format) and mypy, both enforced in CI ([T005](../tasks/T005-ci-pipeline.md)).

## Related

- PRDs: [P01](../prd/P01-product-overview.md), [P04](../prd/P04-file-reading.md), [P07](../prd/P07-student-login-and-onboarding.md)
- TDRs: [D01](D01-http-scraping-with-ntlm.md), [D02](D02-hosted-remote-mcp-as-production.md), [D07](D07-hybrid-file-reading-libreoffice.md)
- Engineering: [architecture](../engineering/architecture.md), [dev-setup](../engineering/dev-setup.md)
