# Security

How the server protects students' credentials, data and university accounts, and how it stays read-only toward the CMS. Decisions: [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md). Product view: [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md).

## Assets

| Asset | Why it matters |
|---|---|
| Students' university passwords | Unlock every university service (email, portal, CMS) |
| NT hashes | Log in to NTLM services as the student: the CMS and the student portal with its grades (same NTLM login; logging in to the portal with the hash itself was checked on 2026-12-20, [T088](../tasks/T088-portal-client.md) Q5) |
| Per-connection vault keys and OAuth tokens | Together with the database, unlock the NT hash |
| Live CMS sessions | Act as the student in the CMS |
| Notifications copies and `notifier-vault-key` ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)) | Together, give NTLM access for every student who opted in to Telegram notifications, without their token |
| The Telegram bot token ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)) | Send messages to every linked student as GIU Alerts, read the bot's updates (including link codes), or redirect them with a webhook |
| Per-user data (courses, announcements history, notifications, chat) | Personal data of the student and, in chats, of other students |
| Students' AD accounts' availability | Too many bad logins lock the account university-wide |
| The service's standing with the university | Write requests or heavy traffic could get it blocked |

## Threat model

| # | Threat | Mitigation |
|---|---|---|
| S1 | Database or backup is stolen | Only encrypted NT hashes; keys are not on the server ([password vault](#password-vault)); tokens and OAuth client secrets stored as hashes only |
| S2 | Server host is compromised while running | Live sessions and decrypted hashes in `web` memory are exposed. Limit: minimal host access, patched image, no plain secrets on disk, short in-memory lifetime. Accepted residual risk |
| S3 | A student's token is stolen from their AI client | Gives access to that one connection only. The student disconnects it, uses the "disconnect all devices" page, or changes their password |
| S4 | Password guessing against another student's username via our login page, to lock their account | [Login page protection](#login-page-protection): per-username and per-IP limits, increasing delay, at most one CMS request per attempt |
| S5 | A stale password causes repeated 401s and an AD lockout | [No retry on 401](#lockout-protection); the entry is invalidated on the first 401 |
| S6 | A bug sends a write request to the CMS (mark seen, rate, delete, post) | [Request allow-list](#request-allow-list), deny by default, tested |
| S7 | Student A sees student B's data | Every per-user query filters by `user_id`; shared file cache behind the access rule; isolation tests |
| S8 | Malicious file (crafted PDF/PPTX/ZIP) exploits a parser | Parsing runs in the `worker`, which has no credentials and no CMS client ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)); OCR stops after 5 minutes per file ([T031](../tasks/T031-pdf-ocr.md)). Choosing and drawing important pages runs in a child process with a time limit, and a file that keeps failing is given up ([T145](../tasks/T145-lecture-images-with-text.md)). ZIPs are never unpacked to disk: entries that could leave the archive (`..`, absolute paths, drive letters, also with `\`), symbolic links, encrypted entries, duplicate paths, ZIPs inside the ZIP and entries compressed more than 100 times are listed but not read; an archive with more than 2000 entries or more than 100 MB unpacked is refused, and no entry is read past its declared size ([T036](../tasks/T036-zip-inner-files.md)); a PDF page that draws more than 250,000 lines and shapes, or has a stream over 8 MB, isn't checked for drawings and only gets the `view_page` note, so a small crafted file can't fill the worker's memory ([T144](../tasks/T144-complete-file-reading.md)); proposed: per-job timeouts for the other extractors |
| S9 | Secrets leak through logs, errors or tool output | [Logging rules](#logging-rules); secret types that redact themselves; tests that grep logs |
| S10 | OAuth flaws (code interception, open redirect, client impersonation) | OAuth 2.1 via the SDK: PKCE required, exact redirect URI match, short-lived codes, single use. [Client secrets](#oauth-client-secrets) stored as hashes only. The consent page shows the redirect URI's host next to the client name, so a client registered under another app's name still shows where the code goes |
| S11 | Phishing: a fake page imitates our login page | Own domain with HTTPS; the student guide shows the real URL; the login page is only reached through the connector |
| S12 | Secrets or personal data committed to the repo (which will become public) | No real data in fixtures; [pre-PR security check](../../.github/skills/pre-pr-security-check/SKILL.md); secret scanning; a full history review before going public |
| S13 | Heavy traffic gets the service blocked | Per-user and global rate limits, shared file cache, session reuse, kill switch |
| S14 | Prompt injection in CMS content (an announcement or chat message tells the AI to do something) | Tools are read-only and only return the caller's own data, so an injected instruction can't make the server write or leak other students' data. Proposed: return content clearly delimited as data |
| S15 | Student archive (M9): imported files contain personal data (names, IDs, grades), or someone other than the owner adds content | Import is admin-only; students can't upload; the owner removes personal data before import and the importer doesn't scan contents ([T077](../tasks/T077-archive-import.md)); the privacy page lists the archive ([P08](../prd/P08-privacy-and-trust.md) D11) |
| S16 | Student portal (planned, M11): a stolen hash or a bug exposes grades, or the server opens a page that shows credentials for another system or changes state | Decided in [D16](../tdr/D16-portal-access.md): a separate deny-by-default portal allow-list with a hard deny list (the bus and German placement reservation pages, account access, admission pages, the assessment hand-off, every button and upload); GET only in M11, plus in M12 only the exact read-only dropdown postbacks of decision 10 (option C); grades opt-in and cached per user only |
| S17 | Telegram notifications (M14): the notifier runtime is compromised, a notifications copy is misused, the bot token leaks, or a message reveals grades | Accepted in [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the [T111 review](security-review-T111.md) (owner, 2026-12-22): opt-in only; the [notifications key](#notifications-key-d18) can be used only by the notifier identity; the first 401 stops everything; messages never contain credentials, nor grade values unless the student sends `/grades on` ([T136](../tasks/T136-grade-values-in-telegram.md), owner, 2026-12-23; the values are still never stored or logged); fingerprints are keyed hashes that include the user; at most one failed login per system per password change; the notifier has its own database role (`unimcp_notifier`) and a narrower allow-list. The bot token is not "messaging only": with it someone could read link codes, redirect updates and message students, so it is notifier-only, scrubbed from logs, and a webhook on the bot raises an alert. Residual risk (accepted, O1): a compromised notifier gives NTLM access for every opted-in student |

## Password vault

([D04](../tdr/D04-nt-hash-vault-per-connection-key.md))

- At login, the plain password is used once: compute the NT hash, make **one** NTLM check, then drop the password. It is never stored, logged or passed to another function that could log it.
- The NT hash is encrypted, with the username, under a **random 32-byte per-connection key**: AES-256-GCM, a random 12-byte nonce, and the connection and user IDs as associated data, so an entry moved to another row doesn't decrypt ([T054](../tasks/T054-nt-hash-vault.md), `giu_cms_mcp.auth.vault`). The key is placed inside the connection's access and refresh tokens and **not stored**. A token decrypts its own connection's entry and no other.
- Tokens are stored as hashes only.
- On each request: token → token record → connection → vault entry → decrypt with the key from the token → hash in memory.
- Access tokens last 1 hour and are renewed with the refresh token (90 days).
- Disconnect or logout deletes the entry and revokes tokens. Entries unused for 90 days are deleted.
- The "disconnect all devices" page (`/disconnect`) takes the username and password, goes through the [login limiter](#login-page-protection), and revokes all of the student's connections. Its form is bound to the browser that opened it (a random token in a `SameSite=Strict` cookie and a hidden field), and its confirmation is the same whether or not the student had a connection. When the last connection is removed, all the student's personal data is deleted; the shared file cache is kept.
- Every disconnect also drops the student's shared CMS session in the web process, so a session opened with a revoked connection's credentials isn't reused.
- The username is stored only as a keyed hash (HMAC-SHA256 with `GIU_HMAC_KEY`, a server secret of at least 32 characters; the web process refuses to start without it); the plain username is inside the encrypted vault entry. Changing `GIU_HMAC_KEY` makes every student a new user, so it is set once per database.
- Only `web` decrypts (exception, D18: the notifier unwraps notifications copies, [below](#notifications-key-d18)). The worker never sees keys or hashes: it reads `DATABASE_URL` only, refuses to start if any `GIU_*` variable is set, and imports none of the CMS, auth or web code ([T027](../tasks/T027-job-table-and-worker.md)).
- Wrap secrets in types whose `repr`/`str` print `***`, so they can't leak through f-strings, logs or tracebacks: `giu_cms_mcp.config.Secret` ([T006](../tasks/T006-config-and-secret-types.md)).

## Notifications key (D18)

Accepted in [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) on 2026-12-22, after the security review ([T111](../tasks/T111-d18-security-review.md), [report](security-review-T111.md)); built in M14. Only for students who turn on Telegram notifications ([P13](../prd/P13-telegram-notifications.md)).

- A second copy of the username and NT hash, the **notifications copy**, one per student: AES-256-GCM under a random data key, with the user ID and the copy's ID as associated data. The data key is wrapped with RSA-OAEP-256 under `notifier-vault-key`, a non-exportable RSA 2048 key, software-protected in the Standard vault.
- `web` wraps with the key's public part, deployed as a non-secret setting with its version, and has no Key Vault permission on it; a check in every Deploy and Infra run (`scripts/check_notifier_key_access.py`, [operations](operations.md#the-notifications-key-check)) fails if any other identity has a role on the key whose data actions include `unwrapKey` or `decrypt`. Only `id-unimcp-notifier-prod` can unwrap, through a role assignment scoped to that one key. A stolen database, backup or `web` can't open a copy.
- **The honest risk:** whoever controls the running notifier (its code, image or identity) can unwrap every copy, and so has NTLM access to the CMS and the student portal, grades included, for every opted-in student. That is what D04 avoids for everyone else. Students who don't opt in are unchanged.
- Off by default. Deleted at once on turning off, unlinking, `/stop`, disconnecting, "disconnect all devices", 90 days unused, or the first 401.
- The first 401 from the CMS or the portal deletes the copy and stops all checks for that student: at most one failed attempt per system. Both `web` and the notifier take a per-student advisory lock and check that system's 401 flag in Postgres before an NTLM login ([lockout protection](#lockout-protection)). GIU's lockout threshold is unknown, so nothing is retried.
- Never used for anything but the scheduled checks: not for `sync`, downloads or tool calls. `web` never unwraps.
- No cache of unwrapped data keys: one unwrap per check round, and the key is overwritten after use.
- Rotating the key re-wraps every copy under the new version; no student has to sign in again. Plan RSA 3072 before 2030 the same way ([runbook](operations.md#rotating-the-notifications-key)).
- **How it is built ([T114](../tasks/T114-notifications-key.md)):** `web` seals copies in `giu_cms_mcp.auth.notifier_vault` and never imports the unwrap side; only the notifier imports `giu_cms_mcp.notify.copy_key` and the Azure Key Vault libraries (a test checks both). `web` writes copies only when `NOTIFICATIONS_ENABLED` is on, and then refuses to start without a valid `NOTIFIER_PUBLIC_KEY` (RSA, at least 2048 bits) and `NOTIFIER_KEY_VERSION`. The notifier refuses to start unless that public key is the public part of that Key Vault key version (F8), so `web` can't write copies nobody can open. The data key is a `bytearray`, overwritten after sealing, opening or re-wrapping (Python can't overwrite the short-lived `bytes` copies the RSA and AES calls make, or the decrypted JSON); the opened username and hash are `Secret`s.
- A copy that can't be opened (Key Vault says the key version is gone or the request is invalid, or the data key doesn't decrypt the copy) is deleted, notifications are turned off, and the student gets one Telegram message asking to link again. A temporary failure (Key Vault unreachable, throttled, an error on its side, a login or permission error) keeps the copy and skips the round. Neither path logs the copy, the data key, the user ID or the error's text.
- If the notifier is suspected compromised: pause notifications, delete every copy, remove its unwrap role and tell every linked student to change their password ([T126](../tasks/T126-notifications-monitoring-and-alerts.md)).
- Key Vault logs every unwrap (`AuditEvent`); an alert fires when unwraps exceed the expected rate or fail ([T126](../tasks/T126-notifications-monitoring-and-alerts.md)).

## OAuth client secrets

- An AI app that registers at `/register` as a confidential client (`client_secret_post` or `client_secret_basic`, the SDK's default) gets a secret of 32 random bytes from the SDK. It is returned **once**, in the registration response, and only its SHA-256 is stored, in `oauth_clients.client_secret_hash` ([data-model](data-model.md#oauth_clients)); a check constraint keeps plain secrets out of the client metadata.
- `/token` and `/revoke` authenticate clients with `giu_cms_mcp.auth.client_auth.HashedSecretClientAuthenticator`, which follows the SDK's `ClientAuthenticator` rules but hashes the presented secret and compares it with the stored hash in constant time (`hmac.compare_digest`). A wrong or missing secret gets HTTP 401 `invalid_client` (`unauthorized_client` at `/revoke`). The SDK has no hook for its authenticator, so `create_web_app` rebuilds the two routes, wrapped like the SDK's, and fails at start-up if either route is missing.
- SHA-256 without a key: the secret is random and as long as a token, so its hash can't be reversed by guessing, as for tokens, and the migration that hashed the existing secrets (`0009`) runs in SQL without `GIU_HMAC_KEY`.
- A stolen database therefore doesn't let anyone authenticate as a registered client. The client secret is never logged.

## Login page protection

- At most **5 failed attempts per username per 15 minutes** and **20 attempts per source IP per hour**, with a delay of 1, 2, 4, then 8 seconds after failures ([T055](../tasks/T055-login-attempt-limiter.md), `giu_cms_mcp.auth.login_limiter`).
- The limiter runs **before** any CMS request. A blocked attempt never reaches the CMS; it gets HTTP 429, "Too many attempts. Try again in {n} seconds/minutes." and a `Retry-After` header. If the limiter itself fails (database down), the attempt is refused too.
- At most **one** CMS request per attempt.
- **Username limit.** A failure is a wrong username or password, or an attempt still waiting for the CMS. Failures count since the username's last successful sign-in (a success proves the password, as it resets the Active Directory bad-password count); "CMS unavailable" is not a failure. After the 5th failure in 15 minutes the username is blocked until the oldest of the last 5 leaves the window. Usernames are matched case-insensitively (`KeyedHasher.username_key`), after `canonical_username` puts them in one form: `GIUAS\jane` is `jane`, and a name of another domain, with a `\` or `/` left, or with a control character is refused without a CMS request ([T066](../tasks/T066-security-review.md)).
- **IP limit.** Every attempt counts, whatever its username and outcome, independently of the username limit. IPv6 clients count per /64; requests without a client address share one bucket.
- **The delay is returned, not slept.** After the 1st to 4th failure the page answers at once with the wait (1, 2, 4, 8 s); the server never holds a connection open to slow a client down.
- **Concurrency.** The check and the insert of the new attempt run in one transaction, under Postgres transaction-level advisory locks on the username key and the IP key (taken in a fixed order), and an allowed attempt is stored as `pending`, which counts as a failure until `record` sets its outcome. So concurrent attempts, even across replicas, can't all pass before one is counted. An attempt whose outcome is never recorded (the process stopped mid-login) counts as a failure until it expires.
- Usernames and IPs are stored as keyed hashes in `login_attempts` ([data-model](data-model.md#login_attempts)); rows older than an hour are deleted (at most once a minute, after an attempt).
- **Client IP behind a proxy** (`giu_cms_mcp.web.client_ip`). `X-Forwarded-For` is trusted only when the TCP peer is in `GIU_TRUSTED_PROXIES` (comma-separated addresses or CIDR networks; default none, so the peer is the client). Then the client is the rightmost entry that isn't a trusted proxy; entries left of it are client-supplied and ignored. uvicorn's own proxy-header handling is off. **Azure Container Apps:** the ingress appends the real client address as the rightmost `X-Forwarded-For` entry, and the app's peer is the ingress (an address in the environment's infrastructure subnet). Set `GIU_TRUSTED_PROXIES` to that subnet's CIDR (with a custom VNet, the infrastructure subnet you gave the environment, like `10.0.0.0/23`); with an empty value every student shares the ingress's IP limit.
- **Client registration** (`POST /register`, `giu_cms_mcp.web.rate_limit`) is limited to **10 per client IP per hour**, counted in memory per process; more get HTTP 429 with `Retry-After`. An AI app registers once per install, so this leaves room for retries while stopping one host from filling `oauth_clients`.
- Messages don't reveal whether a username exists: "wrong username or password" / "too many attempts, try again later".
- The login form ([T053](../tasks/T053-login-page.md), `giu_cms_mcp.web.login`) binds each sign-in request to the browser that opened it. The first visit sets a random token in an `HttpOnly`, `SameSite=Lax` cookie (`__Host-` prefixed and `Secure` over HTTPS) and puts the same token in a hidden form field; only its SHA-256 is kept, in memory, until the request ends. A post without the matching cookie and field (another browser, or a form posted from another site) gets 403 and never reaches the CMS, so nobody else can complete or cancel a student's sign-in.
- The login page sends `Cache-Control: no-store`, a `Content-Security-Policy` with only same-origin styles and scripts and `frame-ancestors 'none'`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. Its inputs set `autocomplete="username"` / `"current-password"`. It is served only over HTTPS in production (`PUBLIC_URL`).
- The CSP also allows `font-src 'self'` for the self-hosted Bricolage font ([design system](design-system.md#tokens), [T132](../tasks/T132-sign-in-page-redesign.md)) and `manifest-src 'self'` for the icons' web app manifest ([T131](../tasks/T131-connector-name-and-logo.md)); there is still no third-party request. `/assets/*` files (stylesheet, script, logo, font) are a fixed allow-list read at startup, served with `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'` and `Cache-Control: public, max-age=3600`; any other name is 404. The pages are English only since T132, so the former `giu_lang` language cookie is gone.
- The "Notify me on Telegram" box is ticked when the page opens (owner decision 2026-12-23, [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 1.3 amendment). So most sign-ins write a sealed **pending** notifications copy (unwrappable only by the notifier, never used while pending) and a link code. It is deleted with the code after 30 minutes unless the student presses Start; notifications are on only after Start.
- The password is wrapped in `Secret` as soon as it is read, turned into the NT hash for the one CMS login, and dropped: it is never logged, stored, or sent back in the page. Login log events (`login_*`) carry only the client ID, never the username.

## Lockout protection

- **Never retry a 401.** Not in the login check, not in re-authentication, not in background downloads.
- The first 401 for a stored credential marks the vault entry `invalid` and stops all CMS requests for it. The tool returns `auth_invalid`: update the password and reconnect.
- The first 401 invalidates **all** of that username's vault entries and connections at once, so a student with three clients causes one bad attempt instead of three ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)). The session pool takes a per-student lock for logins and refuses the student from the first 401, so concurrent requests from any of their connections send no second login; a restarted process reads `invalid` from the vault and sends nothing.
- One CMS session per student is shared by all their connections. Whichever connection makes a request while it is expired logs in again, with its own vault entry. Loading a course after a reply ([T163](../tasks/T163-load-course-on-open.md)) uses that open session and the NT hash it already holds, keeps no key, and doesn't make the session live longer: when the session ends, loading stops.
- **One login at a time per student, across `web` and the notifier** ([T122](../tasks/T122-password-stopped-alert.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 2.4). Every NTLM handshake, to the CMS or the portal, runs in one transaction holding `pg_advisory_xact_lock` on the student, from reading `cms_auth_failed_at` / `portal_auth_failed_at`, through the handshake, to recording the result (`auth/login_guard.py`). A system whose flag is set gets no credentials (`cms_login_blocked`, `portal_login_blocked`). A 401 sets the flags (a CMS 401 both, a portal 401 only the portal one), deletes the notifications copy and sets `notify_state` to `auth_stopped` in that transaction; a CMS 401 also applies the D04 rule. So a password change costs at most one failed attempt per system, even when both processes start at once. Only a new sign-in clears the flags.
- The student is told once per stop on Telegram, after quiet hours ("Your GIU password stopped working"), if they had notifications on.
- A successful sign-in on the login page resets the pool for that student, so the new connection logs in once. Until then, an invalid, revoked or deleted connection gets `auth_invalid` without a CMS request, and it doesn't block the student's other connections.
- An alert fires when 401s spike (possible CMS-side change or attack).

## Request allow-list

([D08](../tdr/D08-read-only-request-allow-list.md))

- One function in `cms/` builds and checks every outgoing request. No other module imports `requests` for the CMS. The check is `check_request` in `cms/allow_list.py`; matching rules in [cms-reference](cms-reference.md#allowed-and-blocked-requests).
- Deny by default. Allowed: `GET /apps/student/*.aspx`, `GET /Uploads/...`, the login check, and the group chat's exact paths ([T025](../tasks/T025-chat-allow-list-entries.md)): `GET /apps/student/Chat/StnGroupChat.aspx` and the only two POSTs, `POST /apps/student/Chat/StnGroupChat.aspx/GetallPosts` and `POST /apps/student/Chat/StnGroupChat.aspx/getolderposts`.
- Explicit blocks with tests: `Goajax2`, `senddata1`, `DeleteaPost`, SignalR, any postback, any other method or host. Any other POST, including `GetaPost` and any other path on the chat page, is blocked.
- A blocked request raises, increments a counter, logs the method and path (no query secrets, no body), and fires an alert. It is always a bug.
- External links in course content are returned, never fetched.
- **Student portal (M11):** its own deny-by-default allow-list with the same shape, decided in [D16](../tdr/D16-portal-access.md) and built in [T089](../tasks/T089-portal-allow-list.md): `check_request` in `portal/allow_list.py`; matching rules in [cms-reference](cms-reference.md#student-portal-allowed-and-blocked-requests).
  - A hard deny list is checked first and wins over every allow rule: `BusReservation.aspx`, `GermanPlacementReservation.aspx`, `AccountAccess.aspx`, `/WWW/AdmissionApplication/`, `Integration/AssessmentIntegration.aspx`; any query or body field that names a button or submit; any postback field (except in an allowed read-only postback, below); any multipart body; any host other than `portal.giu-uni.de` (including `assessment.giu-uni.de`).
  - Then GET only, on exact pages: the session bootstrap (`/`, `/GIUb/Default.aspx`, `/GIUb/EXTStudent/Home.aspx`) and the pages the M11 tools read. No patterns, because the student folder also holds the reservation, upload and payment pages. `/WWW/SystemMessage.aspx` is not allowed: its reason is read from the redirect's `Location`.
  - **Read-only postbacks (M12):** decided in [D16](../tdr/D16-portal-access.md) (decision 10, option C) and built in [T096](../tasks/T096-portal-postback-rule.md). A POST passes only for an exact `(page, __EVENTTARGET)` pair on the list (one dropdown on each of the course grade, attendance, transcript and previous-semester pages, the last one chained after its season step), with exactly the event and state fields plus that one dropdown, the state the client read on that page in the same session (just before, or at most a minute earlier on the course grade and attendance pages, [T143](../tasks/T143-wait-instead-of-refusing.md)), and a value from that dropdown's options. A disabled dropdown is never posted. The deny list still runs first and wins; any other field (button, text, file) means the request is blocked, never that the field is added. A blocked postback is counted, logged with method and path only, and alerts. Rules in [cms-reference](cms-reference.md#student-portal-read-only-postbacks).
  - A blocked portal request raises, is counted, logs `portal_request_blocked` with the method and path only, and fires its own alert. Portal requests share the per-user limit (one request per hop) and the kill switch with the CMS, and the portal has its own switch too ([T088](../tasks/T088-portal-client.md), [operations](operations.md#portal-kill-switch)).

## Isolation

- Tools receive a `UserContext` and can only reach the store through functions that require a `user_id`.
- Shared file content is returned only through `file_access` ([D06](../tdr/D06-shared-file-cache-access-rule.md)).
- No admin "view as user" feature.
- Isolation tests with two fake users cover cache, search, file access, announcement history and vault entries ([testing](testing.md#security-and-isolation-tests)).

## Student archive

M9 ([P09](../prd/P09-student-archive.md), [D13](../tdr/D13-student-archive-import.md)).

- Only the owner (admin) imports archive content, with a CLI command run inside the server container. There is no web admin page and no student upload, so there is no new endpoint to protect ([T077](../tasks/T077-archive-import.md)).
- Import and archive processing make no CMS request and use no student credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
- A student sees archive content only for courses they have on the CMS, in any season; thesis and internship material is visible to every connected student ([T081](../tasks/T081-search-archive-tool.md)). Isolation tests cover this ([T050](../tasks/T050-isolation-test-suite.md)).
- Archive content is returned as data with the label "student archive, may be outdated", like CMS content (S14).

## Logging rules

| Never log | Log instead |
|---|---|
| Passwords, NT hashes, vault keys, tokens, auth codes, PKCE verifiers | Nothing, or `***` |
| CMS cookies (`ASP.NET_SessionId`), `Authorization` headers | Nothing |
| Usernames | A short keyed hash (`user=ab12cd`) |
| Chat message contents, announcement text, file text | Counts and sizes |
| Full request bodies to the CMS | Method, path pattern, status, duration |
| Source IPs in application logs | A keyed hash, if needed |

- Logs are structured (JSON).
- Usage is logged as totals only (`usage_snapshot`, [T142](../tasks/T142-owner-dashboard.md)), and the [owner dashboard](operations.md#owner-dashboard) shows nothing that identifies a student.
- There is no access log. A refused request to `/mcp` is logged with only its method, status and duration (`mcp_request_refused`, [T138](../tasks/T138-log-refused-mcp-requests.md)): no IP, user, token, session ID, query string, header or body.
- Exceptions are logged with types and safe messages; any exception that may contain a secret is re-raised as a sanitised error.
- A test runs a full fake session and asserts that no known secret string appears in captured logs.

How the code does it ([T061](../tasks/T061-structured-logging.md)): every process calls `giu_cms_mcp.logs.configure_logging(process)` once at start-up (`web`, `worker`, `stdio`), after creating the MCP server, which installs its own handler, and before serving. Each line on stderr is one JSON object with `ts`, `level`, `process`, `logger`, `event` and the event's fields. Code logs a fixed snake_case event name with its data in `extra`, never secrets or content:

```python
logger.error(
    "cms_request_blocked", extra={"method": "GET", "path": "/signalr/negotiate"}
)
```

As a safety net the formatter writes a `Secret` as `***` and bytes as their size. It writes an exception as its type and stack frames without its message, and replaces NT-hash-shaped values, `Authorization` values and CMS session cookies with `***`. Third-party libraries log only from WARNING, because their debug lines can quote URLs, headers and content. Usernames are not logged yet; the keyed hash needs the HMAC key ([Secrets management](#secrets-management)). `tests/unit/test_logs.py` runs a fake login, tool calls, a layout change, a blocked request and a 401, then scans the output for the fake secrets and page content.

## Secrets management

- Server secrets (signing keys, HMAC key for username and IP hashes, database URL) come from Azure Key Vault in production ([D15](../tdr/D15-azure-container-apps-hosting.md#secrets)), and from a local `.env` (git-ignored) in dev.
- Never commit secrets. `.env` files are in `.gitignore` from M1.
- Rotate the HMAC key only with a migration plan (it keys `users.username_key`).
- The Telegram bot token is only in Key Vault (`telegram-bot-token`, stored by hand; Bicep only references it), read into a `Secret` (`TELEGRAM_BOT_TOKEN`). Rotation: [operations](operations.md#rotating-the-bot-token).

## Infrastructure

- HTTPS only, with automatic TLS: Azure Container Apps terminates TLS with a free managed certificate, first on the `*.azurecontainerapps.io` address, and on our own domain `connect.giu.unimcp.online` since 2026-12-22 ([T068](../tasks/T068-domain-and-https.md)). When `PUBLIC_URL` is `https`, every response has `Strict-Transport-Security: max-age=31536000`, without `includeSubDomains` (the `azurecontainerapps.io` hosts aren't ours), and no `server` header ([T066](../tasks/T066-security-review.md)).
- Postgres is not exposed publicly. `web` and `worker` connect as `unimcp_app`, a role that can only read and change rows; only the `migrate` job uses the admin login, and it creates or updates `unimcp_app` after each upgrade (`mcp-giu migrate`). For M14 it also creates `unimcp_notifier`, the notifier's role, which can reach only the notifications tables and the columns it needs ([T113](../tasks/T113-notifications-data-model.md), [F11](security-review-T111.md#f11-low-planned-o4-the-notifier-would-use-the-role-that-can-change-every-table); grants in [data model](data-model.md#notifications-d18)). Every connection verifies the server certificate (`sslmode=verify-full`) against the Azure roots the image bundles ([T066](security-review-T066.md#owner-decisions-2026-12-21) F3, F9).
- Each app has its own identity, and each identity can read only its own Key Vault secrets: `web` the app database URL and `hmac-key`, `worker` the app database URL, `migrate` the admin database URL and the app role's password (T066 F2). The notifier (M14, [T124](../tasks/T124-notifier-infrastructure.md)): its own database URL (`database-url-notifier`, role `unimcp_notifier`), `telegram-bot-token`, `notifier-hmac-key` and Key Vault Crypto User on `notifier-vault-key` only; its container gets those three secrets and no other secret or `GIU_*` variable. `migrate` also reads the notifier role's password, to create the role. The owner has Key Vault Secrets Officer on the vault, to set the secrets, and Key Vault Reader on `notifier-vault-key` only, to read its public part (no unwrap, no secret value). Key Vault access is logged to Log Analytics (`AuditEvent`, T066 F7).
- The worker keeps outbound internet access: the owner declined cutting it on 2026-12-21, because the worker needs to reach the CMS ([T066 Q3](../tasks/T066-security-review.md#open-questions)). It has no CMS credentials and no ingress, and the deck LibreOffice converts has its external links removed, so a PPTX can't make the worker fetch a URL or read a file. A read-only filesystem except the image volume is still proposed.
- Daily backups; vault entries in backups stay useless without tokens, and notifications copies without the notifier's Key Vault permission.
- Dependencies pinned with `uv`; base images pinned by digest; image rebuilt on each merge. GitHub: Dependabot alerts on, and weekly Dependabot version updates (`.github/dependabot.yml`: `uv`, `npm` for `site/`, `github-actions`, `docker`, `docker-compose`; minor and patch grouped; TypeScript 7 is skipped in `site/` until `@astrojs/check` supports it, [T146](../tasks/T146-website-deploys-and-previews.md)), actions must be pinned to a full commit SHA, and `main` accepts only commits whose CI checks passed (T066 F6, F10).

## Before the repository goes public

See the [launch checklist](operations.md#launch-checklist). At minimum: scan the full git history for secrets and personal data, confirm fixtures are synthetic, and review the allow-list and vault code. Done in [T066](../tasks/T066-security-review.md): see the [security review report](security-review-T066.md).
