---
id: D18
title: Opt-in notifications key and background checks
status: Accepted
date: 2026-12-22
deciders: pierreofficial
related_prds: [P13, P03, P05, P07, P08, P11]
supersedes: null           # supersedes parts only: D04 decision 8, D09 "only web talks to the CMS", D10 "no background polling", P05 R11 (see "What this changes")
superseded_by: null
---

# D18: Opt-in notifications key and background checks

## Context

The owner wants Telegram notifications when something new appears for a student: CMS content and announcements, attendance warnings, exam seats, midterm results, the transcript and per-course grades, and a warning when the university password stops working or is about to expire ([P13](../prd/P13-telegram-notifications.md)). The student is not using their AI app when this happens, so the server has to check the CMS and the portal **on its own**.

Today that is impossible by design:

- **[D04](D04-nt-hash-vault-per-connection-key.md):** the NT hash is encrypted with a random per-connection key that lives only inside the student's OAuth tokens. The server can decrypt it only while a request with that token is in flight. D04 rejected option C (an NT hash under a server-held key) because a server compromise would then expose every student.
- **[D09](D09-web-owns-cms-worker-has-no-credentials.md):** only `web` talks to the CMS; the worker has no credentials.
- **[D10](D10-on-demand-announcement-tracking.md):** no background polling. "The CMS is contacted only while serving a student's request."
- **[P05](../prd/P05-search-and-sync.md) R11:** `sync` never keeps a vault key to continue in the background.

Facts that shape the decision:

- **The NT hash opens the CMS and the student portal, grades included** ([security: assets](../engineering/security.md#assets), [D16](D16-portal-access.md)). It doesn't open Microsoft 365 webmail.
- **GIU passwords expire about every 30 days**, with no warning anywhere, and students can only change them from a university PC. An expired password and a changed password look the same to us: a plain 401 (owner, 2026-12-22).
- **A 401 must never be retried** (AGENTS.md rule 2, [lockout protection](../engineering/security.md#lockout-protection)).
- **The CMS notification feed** (`AllNotification.aspx`) lists about 30 rows covering about three weeks, newest first, each with a numeric notificationId. An edited announcement appears only as "Update: Announcement" ([cms-reference](../engineering/cms-reference.md#notification-feed-allnotificationaspx)).
- **Rate limits today:** per user 30 requests a minute (burst 10); global 5 requests a second toward the CMS and a separate 5 toward the portal, counted per hop, the portal bootstrap included ([operations: rate limits](../engineering/operations.md#rate-limits)). The global caps are **in-process**, so they are global only while `web` runs one replica ([D15](D15-azure-container-apps-hosting.md#scale-and-sizing)).
- **Outbound IP:** all traffic leaves from the Container Apps environment's IP, which is not static; a NAT gateway would cost about 37 USD a month more ([D15](D15-azure-container-apps-hosting.md#networking-and-outbound-ip)).
- **Telegram Bot API:** free; about 30 messages a second per bot and about 1 message a second per chat. Updates can be received by long polling (`getUpdates`), so the bot needs no public endpoint.

## Decision

**We add an opt-in "notifications key": for students who turn on Telegram notifications, and only for them, a second copy of the NT hash is kept, encrypted under a Key Vault key that only a new `notifier` process can use. The notifier checks the CMS and the portal on a schedule, within half of the global rate caps, and sends Telegram messages that never contain grade values.** Students who don't opt in are unchanged: their hash stays under the per-connection key only, and the server still can't log in for them without a request.

### 1. The notifications copy

1. **Off by default.** It exists only after the student links Telegram and turns notifications on ([P13](../prd/P13-telegram-notifications.md)). There is **one copy per student**, not per connection.
2. **Envelope encryption with an asymmetric Key Vault key.** The copy is the username and NT hash, encrypted with AES-256-GCM under a fresh random data key, with the user ID and the copy's ID as associated data. The data key is wrapped with **RSA-OAEP-256** under a Key Vault key, `notifier-vault-key`: RSA 2048, software-protected, non-exportable, in the existing **Standard** vault (decided 2026-12-22, decision 7).
   - `web` **wraps** locally with the key's **public** part. It needs no Key Vault permission to do it, and nothing it holds can unwrap.
   - Only the `notifier` identity has the **unwrap** permission, on that one key (a role assignment scoped to the key).
   - So a stolen database, a stolen backup or a compromised `web` can't open the stored copies. Only code running as the notifier can.
3. **When it is written.** Only `web` ever has the plain hash: during a tool call (decrypted with the token's key, [D04](D04-nt-hash-vault-per-connection-key.md)) or during a sign-in. So `web` writes the copy:
   - when the student turns notifications on: inside the `telegram_link` tool call, or during sign-in when the student ticks "Notify me on Telegram" on the sign-in page ([P13](../prd/P13-telegram-notifications.md)). The copy stays **pending** until the student presses Start in Telegram, and is deleted if the link code expires unused;

     > **Amended 2026-12-23 (owner decision, [T132](../tasks/T132-sign-in-page-redesign.md)):** the "Notify me on Telegram" box is now **ticked when the sign-in page opens**, and the student can untick it. Next to it the page says what notifications bring, then the risk text (P13 R2) and a link to the website's notifications page. Nothing turns on until the student presses Start in Telegram: notifications stay off by default in that sense (decision 1.1, P13 R1). The cost: every student who signs in without unticking gets a sealed **pending** copy for up to 30 minutes (the link code's lifetime), deleted with the code if Start isn't pressed. That copy can only be unwrapped by the notifier, which never uses a pending copy.
   - when a student whose notifications are stopped signs in again (after a password change), if Telegram is still linked. This **re-arms** notifications without relinking.
4. **Deleted immediately** when the student turns notifications off (AI tool, website or `/stop` in the bot), unlinks Telegram, disconnects their last connection, uses "disconnect all devices", or reaches 90 days unused ([P07](../prd/P07-student-login-and-onboarding.md) R16; the user row cascades). The notifier's checks **do not** count as use: they never update `connections.last_used_at`. Instead, a student with Telegram linked is warned 7 days and 1 day before their last connection expires ([P13](../prd/P13-telegram-notifications.md) R34).
5. **Never used for anything else.** Not for `sync`, not for downloads, not for any tool call. `web` never unwraps.
6. **No cache of unwrapped keys.** The notifier unwraps the data key once per check round (one student's due categories), holds it in a mutable buffer, and overwrites it as soon as the copy is decrypted. The NT hash is dropped when the round ends. Python can't promise that no copy is left in memory, so the guarantee is "not kept between rounds".

### 2. The first 401 stops everything

1. The notifier keeps **one check at a time per student** (a per-student lock in Postgres), and logs in with that student's copy at most once per check.
2. On the **first 401** from the CMS or the portal, in one transaction, before any other request for that student:
   - the notifications copy is deleted and the student's notifications are marked `auth_stopped` with the time;
   - for a CMS 401, the [D04](D04-nt-hash-vault-per-connection-key.md) rule also applies: all of the student's connections are marked `invalid` and their vault entries deleted, exactly as if `web` had seen it. (A portal 401 leaves the connections alone, as in [T088](../tasks/T088-portal-client.md), but still stops notifications.)
   - one Telegram message tells the student their password stopped working ([P13](../prd/P13-telegram-notifications.md), level 1).
3. **The reverse:** when `web` sees a 401 for a student, it also deletes the notifications copy and marks the notifications `auth_stopped`.
4. **One login at a time per student, across both processes** (changed by the security review, [decision 8](#8-security-review-decisions-2026-12-22)). Before an NTLM login, `web` and the notifier take a per-student Postgres advisory lock (`pg_advisory_xact_lock`) and hold it from reading the student's flags, through the NTLM handshake, to recording the result. The flags are per system, `cms_auth_failed_at` and `portal_auth_failed_at`: a CMS 401 sets both (an expired password fails everywhere), a portal 401 only the portal one, so the student keeps the CMS tools ([T088](../tasks/T088-portal-client.md)). Neither process logs in to a system whose flag is set, and the notifier logs in to the CMS first in a round. So a password change costs **at most one failed attempt per system** (at most two), even when both processes start at once. GIU's lockout threshold is unknown, so nothing is ever retried after a 401.

### 3. The `notifier` process

1. **A new process, same image:** `mcp-giu notifier`, run as its own Container App (`unimcp-notifier`, min 1, max 1 replica, no ingress) with its own managed identity (`id-unimcp-notifier-prod`).
2. **What it holds:** its own database URL (`database-url-notifier`, the role `unimcp_notifier`, which can reach only the tables the notifier needs, [decision 8](#8-security-review-decisions-2026-12-22)), the Telegram bot token (Key Vault secret `telegram-bot-token`, readable by the notifier only), the fingerprint key (`notifier-hmac-key`, below), and unwrap permission on `notifier-vault-key`. `web` holds only the bot's **username** (not secret) to build links. The worker gets nothing new and still has no credentials.
3. **What it runs:** the same `cms/` and `portal/` clients as `web`, with the same kill switches, error-page detection, no-retry-on-401 and logging rules, but a **narrower allow-list**: only the pages listed here, no file or download path ([decision 8](#8-security-review-decisions-2026-12-22)). It adds no new CMS or portal request type: it reads only pages the existing tools read (notification feed, course page, attendance warnings, exam seats, midterm results, course grades postback, transcript postback, service status).
4. **Telegram by long polling.** The notifier calls `getUpdates` and `sendMessage`. It has no ingress, so it can't be reached from the internet. `web` never talks to Telegram.
5. **Its own pause switch.** A `notifications_paused` setting (and `NOTIFICATIONS_PAUSED` override) stops all checks and messages. The CMS and portal kill switches also stop it, as they stop `web`.

### 4. Schedule and diffing

1. **Cadences are settings**, per category ([P13](../prd/P13-telegram-notifications.md) has the table): the CMS feed every 15 minutes; attendance warnings, exam seats and midterm results hourly; the transcript daily; per-course grades every 6 hours. **No calendar guessing:** exam seats switch to every 15 minutes and the transcript to every 2 hours only after the notifier finds the first new item in that category for any opted-in student (seats and results come out for everyone in the same days). They go back to the normal cadence after a quiet window with no new item for anyone (setting, default 3 days). The rate budget still wins: when it is full, checks run later, never more often. A due list in Postgres says when each student's category is next due; the notifier claims due rows with `FOR UPDATE SKIP LOCKED`.
2. **Closed services are skipped.** A portal page that redirects to `SystemMessage.aspx` is "closed"; the category waits for its next turn with no message. A transcript locked by pending evaluations is not an error: the student gets one message saying so (once per lock).
3. **Only fingerprints are stored.** For each item the notifier stores a keyed fingerprint (HMAC-SHA256 with `notifier-hmac-key`, a secret only the notifier holds) of what it saw: for a grade, of the course, element and value. Every HMAC input is length-prefixed and starts with a purpose tag, the user ID and the category, so equal grades give different fingerprints for different students ([decision 8](#8-security-review-decisions-2026-12-22)). A plain hash of a grade could be reversed by guessing the few possible values; a keyed one can't without the key. **No grade value is stored by the notifier**, and none is ever sent to Telegram.

   > **Amended 2026-12-23 (owner decision, [T136](../tasks/T136-grade-values-in-telegram.md)):** still none is stored or logged, and by default none is sent. A student with grade access who sends `/grades on` in the bot gets their new midterm and course grades in the message, as a Telegram spoiler (`notification_settings.show_grade_values`, a yes or no; off by default and when grade access is turned off). The value is read in the round, put in the message and dropped; the transcript still says only that it was updated.
4. **Silent baseline.** The first check of a category after a student turns notifications on records fingerprints and sends nothing. After a re-arm, the next check compares with the old fingerprints and sends **one summary message** if anything changed while notifications were stopped.
5. **No floods.** If one check finds more than 5 new items for a student, they go as one summary message.
6. **Sent once.** A sent-message log, keyed by a fingerprint of the event, means the same event is never sent twice, even after a crash or a re-arm.
7. **CMS feed and announcements.** New rows in the feed are found by notificationId (above the highest one seen). For an "Update: Announcement" row, the notifier fetches **that course page only**, compares its announcements with the last stored version ([D10](D10-on-demand-announcement-tracking.md) versions table) and sends a short excerpt of what changed, at most about 300 characters (decided 2026-12-22). It stores the new version there, so `get_announcements` shows the same diff later.

### 5. Shared rate budget, live first

1. **One budget per upstream, shared by `web` and the notifier, in Postgres.** The global caps stay at 5 requests a second toward the CMS and 5 toward the portal, counted per hop as today. Both processes take their slots from the same Postgres-backed limiter, so the caps are global across processes (and across `web` replicas, if `web` ever scales out).
2. **Half for notifications, live first.** Background requests may use at most **2.5 requests a second** per upstream (settings `NOTIFY_CMS_RPS`, `NOTIFY_PORTAL_RPS`), and only while live requests used less than their half in the last second. So live requests always have at least 2.5 a second, and as soon as they need more, the notifier stops sending until they calm down. Live requests behave as today: wait up to 2 seconds for a slot, then `rate_limited`. (Since [T158](../tasks/T158-wait-for-the-cms-cap.md) the CMS requests of a tool call wait until 40 seconds after the call started.)
3. **Failure mode.** If the shared limiter can't be reached, `web` falls back to its in-process cap (as today) and the notifier sends nothing.
4. **Per student.** A check sends at most about 10 requests per student per round, far below the per-user limit; the notifier doesn't use `web`'s per-user limiter.

### 6. Password expiry

1. **Level 1** is the 401 message above.
2. **Level 2 (estimate).** The server records, for every student (Telegram or not):
   - the time of the last **successful NTLM login** for that student (not every request: an open NTLM connection can stay authenticated after a password change);
   - the time of the first 401.
   When the student signs in again after a 401, the estimated password change time is the **last successful login before the 401**: the earliest moment the password can have changed, so warnings are never late. The next expiry is that plus the cycle (config setting `password_cycle_days`, default 30). Decided 2026-12-22. With no observed change there is no estimate (the first cycle).
3. Telegram warnings at 7, 3 and 1 days before the estimate (for students with Telegram linked); a short note in AI tool replies in the last 3 days (for every student), at most once an hour per connection. Wording in [P13](../prd/P13-telegram-notifications.md).

### 7. Points decided on 2026-12-22

Settled by the owner and the coordinator after the first draft; they were open points or P13 open questions.

| # | Point | Decision | By |
|---|---|---|---|
| 1 | Basis of the password-expiry estimate | The last successful login before the 401, so warnings are never late (decision 6.2) | Coordinator |
| 2 | Password cycle | A config setting, `password_cycle_days`, default 30 | Coordinator |
| 3 | How often the AI reply note appears | At most once an hour per connection (decision 6.3) | Coordinator |
| 4 | Edited announcements in Telegram | A short, bounded excerpt of what changed, not only "changed" (decision 4.7) | Owner |
| 5 | Detail in attendance and seat messages | The warning level, and the exam's date, time, hall and seat. Still no grade values | Owner |
| 6 | Warning before the 90-day connection expiry | Yes, on Telegram, 7 days and 1 day before (decision 1.4) | Owner |
| 7 | Results season and seat publishing | Fixed cadences; faster only after the first new item is seen, back after a quiet window. No calendar guessing (decision 4.1) | Coordinator |
| 8 | Default quiet hours | 00:00–07:00 Africa/Cairo; the student can change or turn them off. What changed is sent when quiet hours end (checks wait, [decision 8](#8-security-review-decisions-2026-12-22)) | Owner |
| 9 | The bot | Display name "GIU Alerts", username `@mcpuni_bot` (generic, so the same bot can serve other universities later); created by the owner in BotFather on 2026-12-22 | Owner |
| 10 | Key Vault tier | **Standard** (software-protected key), not Premium or HSM. The key is RSA 2048: RSA 3072 and larger are "advanced" keys at 5 times the price per operation (0.15 instead of 0.03 USD per 10,000), which matters with no cache, and RSA 2048 with OAEP is fine for wrapping a data key. The T111 review confirmed it (F15) | Coordinator |
| 11 | Caching unwrapped data keys | No cache. Unwrap once per check round and overwrite the key after use (decision 1.6) | Coordinator |
| 12 | GitHub issues for T111–T127 | Created on 2026-12-22 (#267–#283); T112–T127 were `Blocked` until this record was accepted | Coordinator |

### 8. Security review decisions (2026-12-22)

The [T111 security review](../engineering/security-review-T111.md) found 16 points (1 high, 4 medium, 7 low, 4 informational). The owner accepted this record on 2026-12-22 and answered its five questions, each as the review recommended. Every fix is a How step and an acceptance criterion in the named task.

| # | Question | Answer | Where |
|---|---|---|---|
| O1 | The main risk: a compromised notifier can log in as every opted-in student | Accepted, with hardening: a compromise runbook (pause, delete every copy, remove the unwrap role, tell students to change their password), a narrower allow-list in the notifier, and no other secret in its container | [T126](../tasks/T126-notifications-monitoring-and-alerts.md), [T117](../tasks/T117-notifier-service-and-scheduler.md), [T124](../tasks/T124-notifier-infrastructure.md); decision 3.3 |
| O2 | Failed logins a password change may cost | At most one per system (CMS, portal), so at most two. GIU's lockout threshold is **unknown**, so the design assumes a low one | [T122](../tasks/T122-password-stopped-alert.md), [T113](../tasks/T113-notifications-data-model.md); decision 2.4 |
| O3 | Confirming a Telegram link | One tap on Start, with safeguards: the old chat is warned, the linked Telegram name is shown, a new code cancels older ones, the code is redeemed atomically, private chats only, a chat linked to another student is refused | [T115](../tasks/T115-telegram-link-flow.md), [T112](../tasks/T112-telegram-bot-setup.md) |
| O4 | The notifier's database login | Its own role, `unimcp_notifier`, limited to the tables it needs, through the secret `database-url-notifier` | [T113](../tasks/T113-notifications-data-model.md), [T124](../tasks/T124-notifier-infrastructure.md); decision 3.2 |
| O5 | The unwrap key's vault | Stays in the current vault, which accepts public networks ([T066 F8](../engineering/security-review-T066.md#f8-low-owner-key-vault-accepts-public-networks)); revisit if the notifier ever gets ingress | No change |

Other changes from the review:

- **Fingerprints** and sent-log keys include a purpose tag, the user ID and the category (decision 4.3, F5).
- **Quiet hours:** no check runs for a student during their quiet hours; the first check after them finds what changed. Fingerprints and the sent log are written only after a send succeeds, and retries stay in memory, so no message text is ever stored (F6). This is how messages are "held" (decision 7.8, P13 R5).
- **`web` has no Key Vault permission** on `notifier-vault-key`: its public part and version are deployed as settings, and a check fails the deploy if any identity but the notifier can unwrap (F8).
- **Key rotation re-wraps** every copy with the new version instead of dropping them (F9).
- **The bot token is a full secret,** not "messaging only": with it someone could read link codes, redirect the bot's updates and message students as the bot. The log scrubber recognises it, the notifier checks every hour that no webhook is set, and the runbook covers revoking it (F4).
- **Re-arming at sign-in** is shown on the consent page with a box to opt out, and happens only from `auth_stopped` (F12).
- **RSA 2048 and no cache are confirmed** (F15, F16). Plan a move to RSA 3072 before 2030, with the re-wrap above.

## What this changes in earlier decisions

These are **partial** supersessions. Each earlier record gets a short pointer note; its text stays as history.

| Record | What D18 changes | What stays |
|---|---|---|
| [D04](D04-nt-hash-vault-per-connection-key.md) | Decision 8 ("only `web` ever decrypts the vault") and the property that the server can't log in without a live request, **for opted-in students only**. A variant of rejected option C is accepted as an opt-in | Everything else: per-connection entries and keys, the first-401 rule, deletion, 90-day expiry. Students who don't opt in are unchanged |
| [D09](D09-web-owns-cms-worker-has-no-credentials.md) | "Only `web` talks to the CMS": the notifier also does, through the same clients | The worker still has no credentials, no CMS client and no keys |
| [D10](D10-on-demand-announcement-tracking.md) | "No background polling" and "the CMS is contacted only while serving a student's request": the notifier checks on a schedule for opted-in students | On-demand tracking for every student; the versions table and diff are reused |
| [P05](../prd/P05-search-and-sync.md) R11 | Nothing. `sync` still never keeps a key for background work; the notifications copy is never used for `sync` | All of R11 |
| AGENTS.md rules 6 and 7 | Gain an exception for the notifier under D18 | Both rules for every other process and for students who don't opt in |

## Options considered

### How the notifier gets credentials

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Opt-in copy, data key wrapped by a Key Vault RSA key only the notifier can unwrap | Students who don't opt in are unchanged; a stolen database or backup, or a compromised `web`, can't open copies; one place (one identity, one key) to audit; Key Vault logs every unwrap | A compromise of the notifier's running code gives NTLM access for every opted-in student; new identity, key and process to run | **Chosen** by the owner (2026-12-22) |
| B: Opt-in copy under a symmetric key held as a secret by the notifier | Simpler, no Key Vault call per unwrap | Whoever reads the secret (or `web`, if it must encrypt) can decrypt every copy; no per-use audit | Rejected: `web` would need the same secret to write copies |
| C: Keep D04 as is; notify only what is learned during the student's own requests | No new risk | Doesn't notify when the student isn't using the AI app, which is the whole point | Rejected: doesn't meet the need |
| D: Store the plain password (or a reversible form) so the server can log in anywhere | None beyond A | Opens webmail and every other university service; against D04 decision 1 | Rejected |
| E: Ask the student to forward the CMS e-mails or install something on their side | No credentials on the server | The CMS doesn't e-mail these events; portal grades have no feed; poor experience | Rejected |

### How the rate budget is shared

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Postgres-backed shared limiter, notifier at most half and only from capacity live requests leave | Caps stay truly global (also with more `web` replicas); live always first | One small database write per request; a new failure mode (handled: fall back, notifier stops) | **Chosen** |
| B: Fixed split: `web` 2.5 and notifier 2.5, each in-process | Simple | Live requests lose half their capacity even when the notifier is idle | Rejected |
| C: Notifier 2.5 in-process on top of `web`'s 5 | Simplest | Total can reach 7.5 a second: the cap is no longer what the owner decided | Rejected |

### Where the checks run

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: New `notifier` Container App with its own identity | Only it can unwrap; `web` and worker unchanged; can be paused or scaled to zero on its own | About 10–20 USD a month; one more deploy step | **Chosen** |
| B: Inside `web` | No new app | `web` would hold unwrap permission, so a `web` compromise opens every copy; background work competes with tool calls | Rejected |
| C: Inside the worker | No new app | Breaks D09: the worker parses untrusted files and must stay without credentials | Rejected |

## Consequences

- **Positive:**
  - Students can be told about new content, announcements, attendance warnings, exam seats and grades without asking, and warned before their password expires.
  - The rate caps become global across processes, which also unblocks scaling `web` beyond one replica later.
  - Students who don't opt in keep exactly today's protection.
- **Negative / trade-offs:**
  - **The honest risk:** if the notifier's running code is compromised (a bad dependency, a container escape, a stolen identity token), the attacker can unwrap every opted-in student's hash and log in to the CMS **and the portal, grades included**, as them, until each student's password next changes. A database or backup theft alone is not enough, and neither is a `web` compromise. This must be said plainly on the opt-in screen and the privacy page ([P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md)).
  - More traffic toward the university, all from one non-static IP: up to about 2.5 requests a second per upstream around the clock at full capacity. A block would stop live use too; the kill switches and `notifications_paused` are the response.
  - Telegram (a third party) learns that a chat ID receives GIU MCP messages, and sees the message text: course codes, content titles and announcement excerpts. Never credentials, and grade values only for a student who sent `/grades on` ([T136](../tasks/T136-grade-values-in-telegram.md)).
  - A second NTLM session per opted-in student (the notifier's), so a few more logins a day toward the university.
  - A password change can cost one failed attempt per system (CMS, portal), so at most two (decision 2.4). GIU's lockout threshold is unknown.
  - One more app, identity, key and secret to run and to review.
- **Follow-up work:** tasks [T111](../tasks/T111-d18-security-review.md) to [T127](../tasks/T127-per-session-attendance-notifications.md) (milestone M14, [roadmap](../engineering/roadmap.md#m14-telegram-notifications)). **No code is written before the security review ([T111](../tasks/T111-d18-security-review.md)) is done and the owner accepts this record.** The review is done ([report](../engineering/security-review-T111.md)) and the owner accepted this record on 2026-12-22 ([decision 8](#8-security-review-decisions-2026-12-22)).
- **Revisit if:** the university objects to background traffic; Key Vault unwrap latency or cost becomes a problem (a short in-memory cache of data keys was rejected on 2026-12-22; it would need a new review); more than about 1,800 students opt in ([P13 capacity](../prd/P13-telegram-notifications.md#capacity-and-cost)); or Telegram changes its terms.

## Evidence

- Facts above from [D04](D04-nt-hash-vault-per-connection-key.md), [D15](D15-azure-container-apps-hosting.md), [D16](D16-portal-access.md), [cms-reference](../engineering/cms-reference.md) and [operations](../engineering/operations.md#rate-limits).
- Password expiry behaviour: the owner, 2026-12-22 (about 30 days, no warning, change only from a university PC, a plain 401 when expired).
- Telegram Bot API limits and long polling: [Bot API](https://core.telegram.org/bots/api), [Bots FAQ: broadcasting limits](https://core.telegram.org/bots/faq#my-bot-is-hitting-limits-how-do-i-avoid-this).
- Key Vault RSA wrap and unwrap, and key-scoped role assignments: [Key Vault keys](https://learn.microsoft.com/en-us/azure/key-vault/keys/about-keys), [Key Vault RBAC](https://learn.microsoft.com/en-us/azure/key-vault/general/rbac-guide).

## Open points

The first draft's other open points are decided ([decision 7](#7-points-decided-on-2026-12-22)).

| # | Point | Decide in |
|---|---|---|
| 1 | The exact Postgres limiter design (one row per upstream and second, or a token bucket row with `SELECT ... FOR UPDATE`), and its latency cost per live request. **Decided in T116:** a token-bucket row per upstream with `SELECT ... FOR UPDATE`; the cost is measured in [operations](../engineering/operations.md#rate-limits) | [T116](../tasks/T116-shared-rate-budget.md) |
| 2 | Whether the notifier keeps NTLM sessions warm between checks or logs in each time (fewer logins versus more memory). **Decided in T117:** log in each round and keep nothing between rounds (decision 1.6; a warm session would also hide the 401 of decision 2). Checks due soon on a system the round logs in to ride along, which roughly halves CMS logins and cuts portal logins by two thirds ([T117](../tasks/T117-notifier-service-and-scheduler.md#how-it-was-built)) | [T117](../tasks/T117-notifier-service-and-scheduler.md) |

## Related

- PRDs: [P13](../prd/P13-telegram-notifications.md) (the product), [P03](../prd/P03-announcements-notifications.md), [P05](../prd/P05-search-and-sync.md), [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [P11](../prd/P11-student-portal.md)
- TDRs: [D04](D04-nt-hash-vault-per-connection-key.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md), [D10](D10-on-demand-announcement-tracking.md), [D15](D15-azure-container-apps-hosting.md), [D16](D16-portal-access.md)
- Engineering docs: [security](../engineering/security.md#notifications-key-d18), [data-model](../engineering/data-model.md#notifications-d18), [architecture](../engineering/architecture.md), [operations](../engineering/operations.md#rate-limits)
