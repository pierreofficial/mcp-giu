# Dev setup

> The commands below work now. Commands for new features are added here when their tasks land.

## Prerequisites

| Tool | Why |
|---|---|
| Docker Desktop (Windows, with WSL 2) or Docker Engine | Builds and runs the app image (LibreOffice lives in the image) and, from [T003](../tasks/T003-docker-compose-dev.md), Postgres |
| `uv` | Python 3.12 and dependency management. `uv sync` installs Python 3.12 if it is missing. The app talks to Postgres through SQLAlchemy Core (not the ORM) with the psycopg 3 driver, and Alembic manages the schema ([T004](../tasks/T004-database-access-and-migrations.md)). The dev group includes ruff and mypy for checks |
| Git and GitHub CLI (`gh`) | Branches and PRs |
| An MCP client for manual testing | Claude Desktop or VS Code (stdio dev mode); later, Claude web against the deployed server |

## Workflow

```powershell
# Clone and enter the repo
gh repo clone pierreofficial/mcp-giu
cd mcp-giu

# Install Python 3.12 (if needed) and the locked dependencies into .venv
uv sync

# Run the tests
uv run pytest

# Opt-in live smoke test against the real CMS with your account from .env (testing.md#live-smoke-test)
$env:GIU_LIVE = "1"; uv run --env-file .env pytest tests/live; Remove-Item env:GIU_LIVE

# Lint, format check and type check: the same checks CI enforces (settings in pyproject.toml)
uv run ruff check .
uv run ruff format --check .
uv run mypy

# After adding or changing an MCP tool: regenerate the website's tools reference data,
# site/src/data/tools.json (tests/unit/test_tools_export.py fails while it is stale).
# A new tool also needs a group in site/src/data/tool-groups.ts, or the site build fails.
uv run python scripts/export_tools.py

# Add a dependency (updates pyproject.toml and uv.lock; commit both)
uv add <package>
uv add --dev <package>
```

### stdio dev mode

`mcp-giu stdio` runs the MCP server over stdin and stdout for one account: yours, from `GIU_USERNAME` and `GIU_PASSWORD` ([P07](../prd/P07-student-login-and-onboarding.md) R14, [T011](../tasks/T011-stdio-dev-mode.md)). There is no OAuth. The MCP client starts the server as a subprocess; nothing listens on a network port. It needs `DATABASE_URL` set too (see [Environment variables](#environment-variables)): it reads the [kill switch](operations.md#kill-switch) there before each CMS request. If the database can't be reached, the switch counts as off and a `kill_switch_read_failed` warning is logged. The tools so far: `list_courses` (current season, [T012](../tasks/T012-list-courses-current.md)). `read_file` ([T039](../tasks/T039-read-file-tool.md)) downloads into the file store at `FILE_STORE_DIR` and waits for the worker to extract the text, so run a worker (`mcp-giu worker`, with the same `DATABASE_URL` and `FILE_STORE_DIR` and no `GIU_*` variables) or `docker compose up`; without one it returns `still_processing` after 20 seconds. `view_page` ([T040](../tasks/T040-view-page-tool.md)) also needs the worker, to draw PDF pages and slides.

Put the three variables in your git-ignored `.env` (see `.env.example`) and let `uv` load it, so they never appear on a command line or in a client's config file:

```powershell
# Start it by hand: it waits for an MCP client on stdin (Ctrl+C to stop)
uv run --env-file .env mcp-giu stdio

# MCP Inspector, web UI (run from the repo root; the Inspector opens its own UI on localhost, dev mode does not)
npx @modelcontextprotocol/inspector uv run --env-file .env mcp-giu stdio

# MCP Inspector, CLI: connect over stdio and list the tools
npx @modelcontextprotocol/inspector --cli uv run --env-file .env mcp-giu stdio --method tools/list

# MCP Inspector, CLI: list the current courses (logs in to the CMS once)
npx @modelcontextprotocol/inspector --cli uv run --env-file .env mcp-giu stdio --method tools/call --tool-name list_courses
```

For **Claude Desktop**, add the server to `claude_desktop_config.json` (Settings → Developer → Edit Config; on Windows it is `%APPDATA%\Claude\claude_desktop_config.json`), then restart Claude Desktop. Use absolute paths with forward slashes: `uv` drops backslashes from the `--env-file` path. If Claude Desktop can't find `uv`, give the full path to `uv.exe` as `command`.

```json
{
  "mcpServers": {
    "giu-cms": {
      "command": "uv",
      "args": [
        "run", "--directory", "C:/path/to/mcp-giu",
        "--env-file", "C:/path/to/mcp-giu/.env",
        "mcp-giu", "stdio"
      ]
    }
  }
}
```

- stdout carries the MCP protocol. Messages go to stderr, logs as one JSON object per line ([logging rules](security.md#logging-rules)): Claude Desktop keeps them in its MCP logs (`mcp-server-giu-cms.log`), the Inspector shows them in its UI.
- Credentials are never printed. A missing variable is reported by name only, and the process exits with code 1.
- The server logs in to the CMS on the first tool call, not at startup. If the CMS rejects the account (HTTP 401), it logs that once (event `dev_account_rejected`, after the client's `cms_auth_rejected`) and sends no more requests with it: fix `.env` and restart. A wrong password counts toward the university's account lockout, so don't restart in a loop.
- Don't rely on your shell environment: the Inspector passes the server only a few default variables (such as `PATH`) plus the ones it is given. `--env-file` gives the server the three variables.

### Hosted mode (web)

`mcp-giu web` serves the same MCP server, with the same tools, over Streamable HTTP at `/mcp` ([D02](../tdr/D02-hosted-remote-mcp-as-production.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [T051](../tasks/T051-streamable-http-server.md)), and is the OAuth 2.1 authorization server for it ([T052](../tasks/T052-oauth-authorization-server.md)). It listens on `WEB_HOST`:`WEB_PORT` (default `127.0.0.1:8000`) and needs `DATABASE_URL`, migrated (`oauth_clients`, `oauth_tokens`, `users`, `connections`, `vault_entries`, `login_attempts`), and `GIU_HMAC_KEY`. Behind a reverse proxy, set `GIU_TRUSTED_PROXIES` so the login limiter sees the client IP.

- Every request to `/mcp` needs a bearer token (`Authorization: Bearer <token>`). Without a valid one the server answers HTTP 401 before reading any MCP message, with a `WWW-Authenticate` header pointing at the protected-resource metadata (`/.well-known/oauth-protected-resource/mcp`, RFC 9728). The caller's user ID is the token's subject.
- `/mcp` is stateless ([T137](../tasks/T137-stateless-mcp.md)): each POST stands on its own, without `initialize` before it. The server issues no `Mcp-Session-Id` and ignores one it is sent, so a chat keeps working after a restart. GET and DELETE answer 405. A tool call is stopped when its client disconnects before the reply.
- The OAuth endpoints come from the `mcp` SDK: `/.well-known/oauth-authorization-server` (metadata), `/register` (dynamic client registration), `/authorize` (authorization code with PKCE S256), `/token` and `/revoke`. The only scope is `cms:read`. Access tokens last 1 hour, refresh tokens 90 days; each refresh rotates both. Revoking any token disconnects: every token of that connection stops working.
- `/authorize` sends the browser to the login page, `/login?request=<id>` ([T053](../tasks/T053-login-page.md)). It checks the username and password with one CMS login (a 401 is never retried), stores the username and NT hash in the vault, encrypted with the new connection's key ([T054](../tasks/T054-nt-hash-vault.md)), and then sends the browser back to the client with the code. Tool calls then run as that connection: each request opens its vault entry, and all of a student's connections share one CMS session ([T056](../tasks/T056-hosted-user-context.md)). Tests sign in through the page with the fake CMS (`tests/unit/test_login_page.py`, `tests/integration/test_oauth.py`) or use a test token verifier (`tests/unit/test_web.py`).
- Tokens must be issued for this server's resource, `PUBLIC_URL/mcp` (RFC 8707); a token for another resource gets 401.
- Requests must name the public host in `Host` (and, from a browser, the public origin in `Origin`), or they get HTTP 421 or 403 (DNS-rebinding protection). With a loopback `PUBLIC_URL` any loopback host and port is accepted.
- There is no access log: it would hold client IPs ([security](security.md#logging-rules)). Only an error response on `/mcp` is logged, as `mcp_request_refused` with its method, status and duration ([T138](../tasks/T138-log-refused-mcp-requests.md)).

```powershell
# Start it by hand (Ctrl+C to stop)
uv run --env-file .env mcp-giu web

# A request without a token gets 401 and the metadata URL
curl.exe -i -X POST http://localhost:8000/mcp

# The protected-resource and authorization server metadata
curl.exe http://localhost:8000/.well-known/oauth-protected-resource/mcp
curl.exe http://localhost:8000/.well-known/oauth-authorization-server

# MCP Inspector, CLI, with a token from the OAuth flow
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http --header "Authorization: Bearer <token>" --method tools/list
```

### Docker image

One image runs both processes; the command selects which. The web process serves MCP on port 8000 ([hosted mode](#hosted-mode-web)); the image sets `WEB_HOST=0.0.0.0` so it is reachable from outside the container. The worker ([T027](../tasks/T027-job-table-and-worker.md)) needs `DATABASE_URL` and refuses to start if any `GIU_*` variable is set ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)). The image includes the tests, so tests that need LibreOffice run inside it.

```powershell
# Build the image
docker build -t mcp-giu .

# Run a process: web (the default command, published on this machine only) or worker
docker run --rm -p 127.0.0.1:8000:8000 -e DATABASE_URL=postgresql://<user>:<password>@<host>:5432/<db> mcp-giu
docker run --rm -e DATABASE_URL=postgresql://<user>:<password>@<host>:5432/<db> mcp-giu mcp-giu worker

# Run the tests inside the image (LibreOffice present)
docker run --rm mcp-giu uv run pytest

# Check LibreOffice
docker run --rm mcp-giu soffice --headless --version
```

`.dockerignore` is an allow-list: only `pyproject.toml`, `uv.lock`, `.python-version`, `src/` and `tests/` go into the build, and `.env` files never do. Credentials are never passed at build time; they are runtime environment variables.

### docker compose

`docker-compose.yml` starts Postgres and the app image (web and worker) for development, with the shared file store on a named volume. Values come from a local `.env` file, which is git-ignored; the compose file holds no credentials.

```powershell
# Once: create .env from the template, then set POSTGRES_PASSWORD (letters and digits)
Copy-Item .env.example .env

# Start Postgres and the app (builds the image the first time; add --build after code changes)
docker compose up -d
docker compose ps -a

# Logs of the app and the worker
docker compose logs app
docker compose logs worker

# Stop and remove the containers; the database and the stored files stay in their volumes
docker compose down

# Also delete the volumes (start from an empty database and file store)
docker compose down -v
```

- `postgres` is Postgres 18 with its data in the named volume `pgdata`. It is published on `127.0.0.1:5432` only (change it with `POSTGRES_PORT`) for tools run outside the containers.
- `migrate` runs `alembic upgrade head` in the app image once Postgres is healthy, then exits with code 0. It gets `DATABASE_URL` only. Applying the migrations again (every `docker compose up`) changes nothing.
- `app` starts once `migrate` has finished and gets `DATABASE_URL=postgresql://<user>:<password>@postgres:5432/<db>`, built from the `POSTGRES_*` values, plus `GIU_USERNAME`, `GIU_PASSWORD` and `GIU_HMAC_KEY` from `.env` (it exits at start without `GIU_HMAC_KEY`). It runs the web process ([hosted mode](#hosted-mode-web)), published on `127.0.0.1:8000` only, so the MCP endpoint is `http://localhost:8000/mcp`. It keeps running until `docker compose down` stops it.
- `worker` runs `mcp-giu worker` once `migrate` has finished. It gets `DATABASE_URL` only and keeps running, claiming queued jobs, until `docker compose down` stops it. The worker must have no CMS credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)): it refuses to start, with exit code 1, if any `GIU_*` variable is set. Don't start it from the `app` service (for example with `docker compose run app mcp-giu worker`), which has `GIU_USERNAME` and `GIU_PASSWORD`.
- `app` and `worker` both mount the named volume `filestore` at `/data/files`, the shared file store for original downloads and rendered page images ([D12](../tdr/D12-keep-originals-render-on-demand.md), [T028](../tasks/T028-file-store-tables.md)). The image creates `/data/files` owned by its `app` user (uid 10001), and a new volume copies that owner, so both containers can write to it. A volume created before that keeps its old owner: remove it with `docker compose down -v`.
- `docker compose config` prints the values from `.env`, including passwords: don't paste its output anywhere.

### Database migrations

The schema is managed with Alembic ([T004](../tasks/T004-database-access-and-migrations.md)). Revisions live in `src/giu_cms_mcp/store/migrations/versions/` so the image ships them; `[tool.alembic]` in `pyproject.toml` points the `alembic` command there. Code reaches Postgres through `giu_cms_mcp.store.db.create_engine()` (SQLAlchemy Core with psycopg 3), which reads `DATABASE_URL` from the [settings](#environment-variables).

```powershell
# Apply the migrations to the database in DATABASE_URL (docker compose's migrate service does this for you)
$env:DATABASE_URL = "postgresql://giu:<password>@localhost:5432/giu"
uv run alembic upgrade head

# Show the applied revision, or print the SQL without connecting
uv run alembic current
uv run alembic upgrade head --sql

# Add a revision: number it after the current head, then write upgrade() and downgrade()
uv run alembic revision -m "Add the jobs table" --rev-id 0002
```

- Applying the migrations is idempotent: at head it does nothing.
- Use SQLAlchemy Core (`sqlalchemy.Table`, `op.create_table`), not ORM models.
- Integration tests use the `migrated_engine` fixture (`tests/integration/conftest.py`), which applies the migrations first. They are skipped when `DATABASE_URL` is not set.

### Notifications key in dev

Production keeps the notifications key's private part in Key Vault ([security](security.md#notifications-key-d18)). In dev, make a local RSA key once and point both processes at it ([T114](../tasks/T114-notifications-key.md)). The `.notifier-dev-key.pem` file is git-ignored: never commit it, and never use it outside your machine.

```powershell
# The private key (for the notifier) and its public part on one line (for web and the notifier)
uv run python -c "from cryptography.hazmat.primitives.asymmetric import rsa; from cryptography.hazmat.primitives import serialization as s; k = rsa.generate_private_key(public_exponent=65537, key_size=2048); open('.notifier-dev-key.pem', 'wb').write(k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()))"
uv run python -c "import base64; from cryptography.hazmat.primitives import serialization as s; k = s.load_pem_private_key(open('.notifier-dev-key.pem', 'rb').read(), None); print(base64.b64encode(k.public_key().public_bytes(s.Encoding.DER, s.PublicFormat.SubjectPublicKeyInfo)).decode())"
```

Then set in `.env`: `NOTIFICATIONS_ENABLED=1`, `NOTIFIER_PUBLIC_KEY=<the printed line>` and `NOTIFIER_KEY_VERSION=dev1` for `web`, and the same two plus `NOTIFIER_DEV_KEY_FILE=.notifier-dev-key.pem` for the notifier. The notifier refuses to start if the file isn't the private part of `NOTIFIER_PUBLIC_KEY`.

### Notifier

`mcp-giu notifier` runs the notification checks and the Telegram bot ([T117](../tasks/T117-notifier-service-and-scheduler.md), [operations](operations.md#what-it-runs)). docker compose doesn't start it. To run it by hand you need a test bot of your own from BotFather (never the production bot), the dev key above, and the `unimcp_notifier` role, which `uv run mcp-giu migrate` creates when `NOTIFIER_DB_PASSWORD` is set ([T113](../tasks/T113-notifications-data-model.md)). Run it in a shell without `GIU_USERNAME`, `GIU_PASSWORD` or `GIU_HMAC_KEY`: it refuses every `GIU_*` variable except the two global rate caps.

```powershell
$env:DATABASE_URL = "postgresql://unimcp_notifier:<NOTIFIER_DB_PASSWORD>@localhost:5432/giu"
$env:TELEGRAM_BOT_TOKEN = "<your test bot's token>"
$env:NOTIFIER_HMAC_KEY = uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
# plus NOTIFIER_PUBLIC_KEY, NOTIFIER_KEY_VERSION and NOTIFIER_DEV_KEY_FILE from above
uv run mcp-giu notifier   # Ctrl+C to stop
```

## Environment variables

Names are confirmed ([T006](../tasks/T006-config-and-secret-types.md)); more may be added in M1. `giu_cms_mcp.config.load_settings()` reads them and wraps each value in a `Secret`, whose `str`/`repr` print `***`. A missing required variable raises `ConfigError`, which names the variable and prints no value. An empty variable counts as unset. The developer's CMS credentials are read from the environment in dev mode only ([P07](../prd/P07-student-login-and-onboarding.md) R14).

| Variable | Used by | Notes |
|---|---|---|
| `GIU_USERNAME` | Dev mode, live smoke test | Your CMS username. Required in dev mode. Never commit, never print |
| `GIU_PASSWORD` | Dev mode, live smoke test | Your CMS password. Required in dev mode. Never commit, never print |
| `GIU_HMAC_KEY` | Web | Server secret for the keyed hashes of usernames (`users.username_key`, `login_attempts.username_key`) and login-attempt IPs (`login_attempts.ip_key`). Required in hosted mode, at least 32 characters: `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Keep it for the life of the database: a new key makes every student a new user. Never commit, never print |
| `GIU_LIVE` | Tests | `1` enables the opt-in live smoke test ([testing](testing.md#live-smoke-test)). Set it for one command only, not in `.env` |
| `DATABASE_URL` | All | Points at the compose Postgres in dev; docker compose sets it for the app from `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB`. Commands run on the host ([stdio dev mode](#stdio-dev-mode), `alembic`) read it from your shell or `.env`. Dev mode and the web process require it; dev mode reads the kill switch from it |
| `CMS_PAUSED` | Web, dev mode | `1` (or `true`, `yes`, `on`) forces the [kill switch](operations.md#kill-switch) on for the process's lifetime, even if the database is unhealthy. Unset, empty or `0` leaves it to the database. Read at start-up only. Not a secret |
| `PORTAL_PAUSED` | Web, dev mode | The same for the student portal's own [kill switch](operations.md#portal-kill-switch): forces it on, pausing portal requests only. Not a secret |
| `PORTAL_USER_AGENT` | Web, dev mode | The browser `User-Agent` sent to the student portal ([cms-reference](cms-reference.md#student-portal-client-and-session)). Default: a current desktop Chrome string (`DEFAULT_PORTAL_USER_AGENT` in `config.py`). Change it only if the portal starts serving downlevel markup. Not a secret |
| `GIU_GRADE_ACCESS` | Dev mode | `1` (or `true`, `yes`, `on`) turns grade access on for your account, so the grade tools read the student portal ([T093](../tasks/T093-get-midterm-results.md)). Unset, empty or `0` keeps it off (the default); the first grade tool call then deletes grades cached by an earlier run. Hosted mode uses the consent page's grades box instead. Not a secret |
| `FILE_STORE_DIR` | Web, stdio dev mode, worker, archive import | Root of the shared file store, read by `giu_cms_mcp.store.volume.FileStore.from_environ()`. Default `/data/files`, where docker compose mounts the `filestore` volume. Not a secret |
| `GIU_ARCHIVE_MAX_GB` | Archive import | Largest archive folder `mcp-giu archive import` accepts, in decimal GB (10⁹ bytes). Default `10`. Set it on the `app` container only: the worker refuses any `GIU_*` variable ([operations](operations.md#student-archive-import), [T077](../tasks/T077-archive-import.md)) |
| `GIU_ARCHIVE_MAX_DELETE_PERCENT`, `GIU_ARCHIVE_MAX_DELETE_FILES` | Archive import | A re-import that would delete more than this share of the archive entries (0 to 100, default `20`) or more than this many entries (whole number, default `50`) asks for confirmation, or is refused without a terminal unless `--yes` is given. The `--max-delete-percent` and `--max-delete-files` flags win over them. Set them on the `app` container only, like `GIU_ARCHIVE_MAX_GB` ([operations](operations.md#student-archive-import)) |
| `MAX_DOWNLOAD_BYTES`, `DOWNLOAD_TIMEOUT_SECONDS` | Web | Limits for downloading one CMS file ([T029](../tasks/T029-file-download-in-web.md)): size in bytes (default `104857600`, 100 MB: `giu_cms_mcp.limits.MAX_FILE_BYTES`, which also caps a ZIP's unpacked size, [T036](../tasks/T036-zip-inner-files.md), and isn't changed by this variable) and time in seconds (default `120`). `MAX_DOWNLOAD_BYTES` is also the per-file limit of the student archive import, run in a one-off `app` container ([T077](../tasks/T077-archive-import.md) Q6). A value that isn't a positive number raises `ConfigError`. Not secrets |
| `JOB_LEASE_SECONDS`, `JOB_MAX_ATTEMPTS` | Worker | How a job left `running` by a worker that died is found ([T110](../tasks/T110-worker-crash-reclaim.md)): a running job's lease in seconds (default `180`, renewed every sixth of it while the job runs), and how many claims a job gets before it fails instead of being queued again (default `3`). Every worker should use the same values. A value that isn't a positive whole number makes the worker exit with code 1. Not secrets |
| `WEB_HOST` | Web | Address the web process listens on. Default `127.0.0.1`; the image sets `0.0.0.0`. Not a secret |
| `WEB_PORT` | Web | Port the web process listens on, 1 to 65535. Default `8000`. Not a secret |
| `GIU_TRUSTED_PROXIES` | Web | Reverse proxies whose `X-Forwarded-For` gives the client IP for the login and registration limits: comma-separated IP addresses or CIDR networks, like `10.0.0.0/23`. Default empty: no proxy is trusted and the TCP peer is the client. On Azure Container Apps set it to the environment's infrastructure subnet, where the ingress connects from ([security](security.md#login-page-protection)). Not a secret |
| `GIU_CMS_GLOBAL_RPS` | Web, notifier | The global cap on requests toward the CMS, in requests per second for the whole server, across all students ([T059](../tasks/T059-global-cms-cap.md), [operations](operations.md#rate-limits)). Default `5`. A positive number; a fraction like `0.5` allows one request every 2 seconds. Anything else raises `ConfigError`. The cap is shared through Postgres by `web` and the notifier ([T116](../tasks/T116-shared-rate-budget.md)), so both must use the same value; the worker never talks to the CMS. Not a secret |
| `GIU_PORTAL_GLOBAL_RPS` | Web, notifier | The same cap for the student portal, a separate budget because the portal is another server. Default `5`. Not a secret |
| `NOTIFY_CMS_RPS`, `NOTIFY_PORTAL_RPS` | Notifier | The most background requests a second toward the CMS and the portal, within the global cap and only while live requests used less than half of it in the last second ([T116](../tasks/T116-shared-rate-budget.md), [operations](operations.md#rate-limits)). Default `2.5`, which allows 2 in any one second. A positive number, or `ConfigError`. Not secrets |
| `PUBLIC_URL` | Web | The URL clients reach the server at: scheme, host and optional port only, like `https://mcp.example.com`. The MCP endpoint is `PUBLIC_URL/mcp`; it is also the OAuth issuer and resource, and the only `Host` accepted besides loopback. Default `http://localhost:8000`. Not a secret |
| `SITE_URL` | Web, notifier | The public website's address: scheme, host and optional port only, like `https://giu-mcp.example.com`. The login, consent and disconnect pages link to its privacy and home pages, and `/privacy` and `/` redirect there ([T107](../tasks/T107-server-links-to-website.md)). Unset: no website links and no redirects (both paths 404). The notifier links its `/help` to `<SITE_URL>/notifications/` ([T115](../tasks/T115-telegram-link-flow.md)). Production sets it in `infra/production.bicepparam`. Not a secret |
| `TELEGRAM_BOT_USERNAME` | Web | The notifications bot's username, with or without the `@`, like `mcpuni_bot` ([T112](../tasks/T112-telegram-bot-setup.md)); 5 to 32 letters, digits or `_`, starting with a letter, or `ConfigError`. Unset: no bot. Production sets it in `infra/production.bicepparam`. Not a secret |
| `TELEGRAM_BOT_TOKEN` | Notifier | The bot's token from BotFather, read into a `Secret` (`load_telegram_bot_token()`); a value not shaped like `<digits>:<at least 30 characters>` raises `ConfigError` without the value. Production reads it from the Key Vault secret `telegram-bot-token`. Never in `.env.example`, never commit, never print |
| `NOTIFICATIONS_PAUSED` | Notifier, `mcp-giu kill-switch --notifications` | The same as `CMS_PAUSED` for the [notifications switch](operations.md#notifications-switch): forces it on for the process's lifetime. Not a secret |
| `NOTIFICATIONS_ENABLED` | Web | `1` (or `true`, `yes`, `on`) lets `web` write notifications copies ([T114](../tasks/T114-notifications-key.md)); it then requires `NOTIFIER_PUBLIC_KEY` and `NOTIFIER_KEY_VERSION` and exits with code 1 if either is missing or invalid. Unset, empty or `0` (the default): no copy is ever written. Not a secret |
| `NOTIFIER_PUBLIC_KEY`, `NOTIFIER_KEY_VERSION` | Web, notifier | The public part of the notifications key, as a PEM (literal `\n` sequences count as line breaks) or the base64 of its DER on one line, and its version. RSA, at least 2048 bits, exponent 65537, or `ConfigError` without the value. Production: [the notifications key](operations.md#the-notifications-key). In dev, any short name works as the version, like `dev1`. Not secrets |
| `NOTIFIER_DEV_KEY_FILE` | Notifier (dev) | A PEM file with the private key matching `NOTIFIER_PUBLIC_KEY`, instead of Key Vault ([notifications key in dev](#notifications-key-in-dev)). Set it or `NOTIFIER_VAULT_KEY_ID`, never both. Never commit the file |
| `NOTIFIER_HMAC_KEY` | Notifier | 32 random bytes in URL-safe base64 (`secrets.token_urlsafe(32)`), the key of the notifier's fingerprints ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)); anything else raises `ConfigError` without the value. Production reads it from the Key Vault secret `notifier-hmac-key`. A secret: never commit |
| `NOTIFY_<CATEGORY>_MINUTES`, `NOTIFY_<CATEGORY>_FAST_MINUTES` | Notifier | How often each category is checked, in minutes, like `NOTIFY_CMS_CONTENT_MINUTES` or `NOTIFY_EXAM_SEATS_FAST_MINUTES`; the faster cadence exists only for `EXAM_SEATS` and `TRANSCRIPT`. Defaults (P13 R9–R15) in [operations](operations.md#what-it-runs). A positive whole number, or `ConfigError`. Not secrets |
| `PASSWORD_CYCLE_DAYS`, `PASSWORD_NOTE_DAYS` | Web, notifier | How long a GIU password lasts (default `30`), so the estimated expiry is the observed change plus this, and in how many last days AI tool replies carry the expiry note (default `3`, fewer than the cycle) ([T123](../tasks/T123-password-expiry-estimate.md), P13 R24, R27). A positive whole number, or `ConfigError`. Both processes should use the same values. Not secrets |
| `NOTIFY_FAST_QUIET_DAYS` | Notifier | Days without a new item after which exam seats and the transcript go back to their normal cadence ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4.1). Default `3`. Not a secret |
| `NOTIFIER_VAULT_KEY_ID`, `AZURE_CLIENT_ID` | Notifier (production) | The Key Vault key's URI without a version, like `https://kv-unimcp-prod-kdjza.vault.azure.net/keys/notifier-vault-key`, and the notifier identity's client ID for the managed-identity login. Set by the Bicep. Not secrets |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` | docker compose | The dev database account and name, and the host port (default `5432`). The password goes into `DATABASE_URL` as is, so use letters and digits |

- Keep them in a local `.env` file that is git-ignored (start from `.env.example`), or in your shell session. Never in the repository.
- Server secrets for hosted mode (`GIU_HMAC_KEY`) come from Azure Key Vault in production ([D15](../tdr/D15-azure-container-apps-hosting.md#secrets)).

## Rules while developing

- Dev mode is stdio only and is never exposed on a network.
- Never paste real CMS HTML, names or messages into fixtures, issues, PRs or logs ([testing](testing.md#fixtures)).
- Live CMS calls follow the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md).
- Before every PR, run the [pre-PR security check](../../.github/skills/pre-pr-security-check/SKILL.md).
