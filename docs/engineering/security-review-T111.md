# Security review of D18 (T111)

The report of the AI security review of [T111](../tasks/T111-d18-security-review.md), run on 2026-12-22 on `main` at `bd510f3`. It reviews a **design**, not code: [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) (proposed), [P13](../prd/P13-telegram-notifications.md), the proposed tables in [data-model](data-model.md#notifications-d18) and the M14 tasks [T112](../tasks/T112-telegram-bot-setup.md) to [T127](../tasks/T127-per-session-attendance-notifications.md). Nothing of M14 is built yet. Where the design reuses existing code (the CMS session pool, the log formatter, the Key Vault setup), that code was read too.

**Result:** D18 can be accepted, with the fixes below. The owner accepted it on 2026-12-22, deciding O1 to O5 as recommended ([Owner decisions](#owner-decisions-2026-12-22)). One high finding is the risk D18 already names (a compromised notifier can log in as every opted-in student); it can't be removed, only narrowed and made recoverable, and the owner must accept it knowingly (O1). Four medium findings: the "one failed attempt per password change" promise doesn't hold as written, a Telegram link can be redeemed by whoever gets it first, a leaked bot token is worse than "allows only messaging", and fingerprints are equal across students. Each has a fix in a named M14 task. The RSA 2048 key and the no-cache rule are **confirmed** (F15, F16). Every fix is now a How step and an acceptance criterion in its task.

## Scope and method

| Area | What was done |
|---|---|
| Design | D18 decisions 1–7, P13 R1–R34 and its link flow, the proposed tables in data-model, and the How sections of T112–T127, read against each threat of T111 step 1: a stolen database or backup, a compromised `web`, a compromised notifier, a stolen managed-identity token, a leaked bot token, a hijacked Telegram account, a forged or replayed `/start` code. |
| Lockout | D18 decision 2 and T122 compared with how `web` logs in today: `src/giu_cms_mcp/cms/session_pool.py` (per-user locks, the refused set and the portal pause) and `src/giu_cms_mcp/cms/client.py`. |
| Keys | Decision 1 and 7 (Standard vault, RSA 2048, OAEP-256, no cache), T114, T124, T126, `infra/modules/keyvault.bicep`, and the Key Vault and Telegram Bot API documentation cited in D18. |
| Grades and logs | P13 R16, T117 step 6, T121, the fingerprint columns in data-model, and `src/giu_cms_mcp/logs.py` (the formatter that every process, the notifier included, will use). |
| Not done | No code, Azure resource, Telegram bot or university system was touched. No live test: there is nothing to test yet. |

## Findings

Ranked by severity. **Planned** means the fix is written below and is now a How step and an acceptance criterion in the named task (T111 step 6). **Accepted** means the owner accepted the risk ([Owner decisions](#owner-decisions-2026-12-22)).

| # | Severity | Finding | Status |
|---|---|---|---|
| F1 | High | A compromised notifier can log in as every opted-in student, and there is no response plan for it | Accepted (O1); hardening planned, T117, T124, T126 |
| F2 | Medium | "One failed attempt per password change" isn't guaranteed: the flag check isn't a lock, and portal and CMS logins are separate | Planned, T122 and T117; O2 |
| F3 | Medium | Whoever opens a link first gets the student's notifications; relinking is silent; a prompt-injected AI can start it | Planned, T112 and T115; O3 |
| F4 | Medium | A leaked bot token can steal link codes, divert all updates and phish every linked student; the log scrubber doesn't know its format | Planned, T112, T117, T125, T126 |
| F5 | Medium | Fingerprints and event keys don't include the student, so equal grades give equal fingerprints across students | Planned, T113 and T121 |
| F6 | Low | Messages held for quiet hours or retried need storage, but no table may store message text | Planned, T117 and T122 |
| F7 | Low | No test proves grade values stay out of messages and logs end to end; portal item names are copied as they are | Planned, T117 and T121 |
| F8 | Low | `web`'s Key Vault role for reading the public key isn't named; the obvious crypto roles also allow unwrap | Planned, T114 and T124 |
| F9 | Low | Rotating `notifier-vault-key` as planned silently stops everyone's notifications | Planned, T114 and T126 |
| F10 | Low | The unwrap key's vault accepts calls from the internet, so a stolen notifier token works from anywhere | Accepted (O5); revisit if the notifier gets ingress |
| F11 | Low | The notifier would use `unimcp_app`, which can change every table | Planned (O4), T113 and T124 |
| F12 | Low | Re-arming at sign-in is silent | Fixed, T123 (T115's `BACK_ON`) |
| F13 | Info | Telegram sees announcement excerpts and exam seats, which can name other people | Recorded; privacy page, T125 |
| F14 | Info | A hijacked Telegram account sees future messages and can only turn things off | Recorded, no change |
| F15 | Info | RSA 2048 with OAEP-256 in the Standard vault | Confirmed, no change |
| F16 | Info | No cache of unwrapped data keys | Confirmed, no change |

### F1 (High, accepted O1): a compromised notifier can log in as every opted-in student

**Evidence.** D18 says it plainly ([Consequences](../tdr/D18-opt-in-notifications-key-and-background-checks.md#consequences)): whoever runs code as the notifier can unwrap every copy and log in to the CMS and the portal, grades included, until each student's next password change. Key Vault's limits (thousands of operations per 10 seconds for a software RSA 2048 key) mean all copies at 1,800 students can be unwrapped in well under a minute, so the unwrap-rate alert of T126 detects a theft but can't stop it. Three things make it worse than it has to be:

- **No response plan.** T126's runbook has "rotate `notifier-vault-key`" and "delete all copies at once", but nothing says what to do when a compromise is suspected. Rotating the key doesn't help (the hashes may already be out); only a password change does.
- **More input than needed.** The notifier would run the full `cms/` and `portal/` clients, whose allow-lists also permit file downloads and every page the tools read. It needs only the pages in D18 decision 3.3.
- **Same image as `web` and the worker,** so it carries LibreOffice and the file parsers it never uses. They are not reachable from the notifier's code paths, so this is only noted.

**Fix.**
- **T126:** a "suspected notifier compromise" runbook: set `notifications_paused`; delete every notifications copy (one statement); remove the notifier identity's role on `notifier-vault-key`; send every linked student one message ("change your GIU password from a university PC as a precaution"), from a fresh bot token; keep the Key Vault audit log for the investigation. Rehearse the delete statement in a test.
- **T117:** the notifier builds its CMS and portal clients with a **narrower allow-list**: the pages of D18 decision 3.3 only, no file or download paths. A test proves a file URL is refused in the notifier.
- **T124:** the notifier's identity reads only its three secrets and unwraps only with the one key (as planned), and its container gets no other secret or environment variable.
- **Owner (O1), 2026-12-22:** accepted, with this hardening. The risk is stated as in P13 R2 on the opt-in screen and the privacy page.

### F2 (Medium, planned): one failed attempt per password change isn't guaranteed

**Evidence.** D18 decision 2.4 and T122 step 3 have both processes **read** the student's flag before an NTLM login. That narrows the race but doesn't close it, and the count is higher than the "two in a rare race" D18 gives:

- `web` already has two independent login locks per student, one for the CMS and one for the portal (`session_pool.py:157-158`), and an AI app can call a CMS tool and a portal tool at the same time. So `web` alone can send two failed logins in the same second after a password change.
- The notifier's round can log in to both upstreams (T117 step 2: one round, one unwrap, both clients).
- The read-then-login gap lets `web` and the notifier both pass the check. Worst case: web CMS, web portal, notifier CMS and notifier portal, four failed attempts within a second or two.
- `web`'s "refused" set and its one-hour portal pause live in memory (`session_pool.py:159-160`, `319-350`). A restart or deploy forgets them, and the notifier can't see them.
- After a **portal-only** 401, D18 decision 2.2 stops notifications but leaves the connections, following T088 Q2 (a student whose portal account refuses the hash while the CMS accepts it). The data model's `users.auth_failed_at` ("both read it and don't log in while it is set") doesn't say whether a portal 401 sets it. If it does, such a student loses the CMS tools too. If it doesn't, `web` keeps trying the portal every hour.

GIU's Active Directory lockout threshold isn't known (D18 says "below any threshold we know of"), and a student's own typing mistakes count towards it too.

**Fix (T122, with T117).**
- One **per-student advisory lock in Postgres** (`pg_advisory_xact_lock` on a hash of the user ID, which `unimcp_app` can already take, T066 F3) held from "read the flag" through the NTLM handshake to "record the result", for **both** upstreams and **both** processes. Logins are rare (not every request), so the cost is one short transaction per login.
- Split the flag per upstream: `cms_auth_failed_at` and `portal_auth_failed_at` (T113). A CMS 401 sets both (an expired password fails everywhere) and invalidates connections as today. A portal 401 sets only the portal one. That keeps T088 Q2, moves `web`'s portal pause from memory to Postgres so it survives restarts and the notifier sees it, and bounds the damage at **one failed attempt per upstream per password change** (at most two).
- The notifier logs in to the CMS first in a round and doesn't touch the portal if the CMS refuses.
- A test runs `web` and notifier logins concurrently against a fake that returns 401 and counts exactly one attempt per upstream.
- **Owner (O2), 2026-12-22:** at most one per upstream. GIU's lockout threshold is unknown, so T122 assumes a low one: no login retries of any kind, and the advisory lock and split flags are required, not optional.

### F3 (Medium, planned): whoever opens a link first gets the notifications

**Evidence.** The link `t.me/<bot>?start=<code>` is a bearer token for 30 minutes (P13 R3). Its 128 bits make it impossible to guess or forge, and single use stops a replay, but anyone who **sees** it first can press Start: a shared screen, an AI app conversation shared or synced elsewhere, or a prompt injection in CMS content that makes the AI call `telegram_link` and put the link somewhere the attacker can read (threat S14). Then:

- the attacker's chat receives the student's messages (course codes, content titles, announcement excerpts, exam date, hall and seat);
- a notifications copy of the student's hash now exists and is used, though the student may never have seen the R2 risk text on a GIU MCP page (on the tool path, only the AI app shows it);
- if the student had linked before, R4 replaces their chat **silently**, so they don't notice.

Also: nothing says what happens to codes issued earlier for the same student, whether `/start` works in a group chat (a code redeemed in a group would send one student's messages to every member), or what happens when a chat already linked to student A redeems student B's code.

**Fix.**
- **T115:**
  - When a chat replaces another, send the old chat: "GIU Alerts was just linked to another Telegram account for your GIU MCP login. If this wasn't you, ask your AI app to unlink Telegram."
  - The welcome message and `get_notification_settings` show the linked account's Telegram display name.
  - A new code deletes the student's earlier unused codes.
  - `/start <code>` finds the code by its hash and deletes it with `DELETE ... RETURNING` in the same transaction that links the chat.
  - Accept `/start` only in private chats.
  - A chat already linked to another student is refused with "this chat is already linked; /unlink first".
  - `telegram_link` is not annotated read-only, so clients that confirm writes ask the student first.
- **T112:** group joining off (`/setjoingroups`, already step 2), and privacy mode left on.
- **Owner (O3), 2026-12-22:** one tap on Start, with these safeguards; no extra confirmation step.

### F4 (Medium, planned): a leaked bot token is worse than "allows only messaging"

**Evidence.** security.md S17 says the bot token "allows only messaging". With the token, anyone can also:

- call `getUpdates` and read incoming updates, which carry `/start <code>`: they could press Start with that code first (F3);
- call `setWebhook`, which sends every update to them and stops the notifier's long polling, so `/stop` in the bot stops working without anyone noticing;
- message every student who has started the bot, as "GIU Alerts": the perfect channel to phish university passwords ("your password expired, send it here to keep notifications on").

The Bot API puts the token in every request URL (`https://api.telegram.org/bot<token>/getUpdates`). The log formatter's safety net (`logs.py:45-59`) recognises NT hashes, `Authorization` values and CMS cookies, but not this. A library warning or an `extra` field that quotes the URL would write the token to the logs. Exception messages are already dropped (`logs.py`, `_frames`), which helps.

**Fix.**
- **T117:** add the token's shape (`bot<digits>:<35 or more of [A-Za-z0-9_-]>`) to `_SECRET_PATTERNS`, with a test, and keep the token in a `Secret`.
- **T117:** at start-up and every hour, call `getWebhookInfo` and log an error if a webhook is set.
- **T126:** alert on that error and on `getUpdates` answering 409 Conflict (another poller is using the token).
- **T126:** a runbook to revoke the token in BotFather and store the new one in Key Vault.
- **T115, T125:** the welcome message, `/help` and the privacy page say "GIU Alerts never asks for your password or a code. If a message does, it isn't us."
- **security.md S17:** "allows only messaging" corrected (T111 step 6).

### F5 (Medium, planned): fingerprints are equal across students

**Evidence.** In [data-model](data-model.md#notify_fingerprints), `item_key` is an HMAC "of the item's identity (for example course and grade element)" and `fingerprint` an HMAC "of what was seen (for a grade, the value too)". Neither includes the student. The HMAC key makes a fingerprint impossible to reverse without `notifier-hmac-key` (confirmed: HMAC-SHA256 with a 32-byte secret), but **equal inputs give equal outputs**. Someone with a database or backup copy who knows one student's grade, for example their own, learns which other students got the same grade on the same element, and who takes which course. The same goes for `notify_sent_log.event_key`.

**Fix (T113 defines, T121 and T117 use).**
- Every HMAC input is length-prefixed and starts with a purpose tag, the user ID and the category, for example `"fp:v1" | user_id | category | item | value`, so no two students and no two purposes share a value.
- A test proves two students with the same grade get different fingerprints.
- **T126:** a runbook note: changing `notifier-hmac-key` makes every item look new, so re-baseline silently (R18) instead of sending.

### F6 (Low, planned): held and retried messages need storage that the data model forbids

**Evidence.** P13 R5 holds messages during quiet hours, R32 retries a send for up to an hour, and T122 step 4 holds the "password stopped" message, but data-model says "no table stores ... a message text". A quick fix would be a queue table with texts, and so with exam halls, seats and announcement excerpts, which the privacy page doesn't list.

**Fix (T117, T122).**
- Don't keep texts. During a student's quiet hours, don't run their checks at all. The first check after quiet hours end finds what changed (the CMS feed keeps about three weeks, portal pages show the current state), which also saves budget.
- Write the fingerprints and the sent-log row only **after** the send succeeds, so a crash or a dropped send is found again by the next check. Retries stay in memory.
- The "password stopped" message is rebuilt from `notify_state` when quiet hours end.

### F7 (Low, planned): no end-to-end test that grade values stay out

**Evidence.** T117 step 6 checks that no template has a grade slot, and the formatter drops exception messages. But course and element names are copied from the portal: an element named, for example, "Quiz 3 (8/10)" would carry a value into a message. Nothing yet checks the summary path or the notifier's log lines.

**Fix (T121).**
- A test feeds fixtures with distinctive values (for example `17.25`, `93%`, GPA `1.37`) through every grade check, the summary and the re-arm summary. It asserts none of them appears in a sent text or a log line.
- Element names that look like a score (`\d+(\.\d+)?\s*(/|%)`) are cut before they are used in a message.

### F8 (Low, planned): `web`'s permission to read the public key isn't pinned down

**Evidence.** T124 step 3: "`web` can only read its public part (key `get`, no crypto operations)", without naming the role. The built-in roles that read keys and are easy to pick, *Key Vault Crypto User* and *Key Vault Crypto Service Encryption User*, also allow `unwrapKey`. One wrong role and a compromised `web` opens every copy, which is exactly what D18 says can't happen.

**Fix (T114, T124).** `web` gets **no** Key Vault permission on the key. The public key (PEM) and its version are non-secret settings deployed with `web`, checked at start-up against the pinned version (T114 step 2). A deploy or CI check lists the key's role assignments and fails if any identity other than the notifier has a data action that includes `unwrapKey` or `decrypt`.

### F9 (Low, planned): key rotation silently stops everyone's notifications

**Evidence.** T126's runbook: "rotate `notifier-vault-key` (each student re-arms at their next sign-in)". Once the old version is disabled, every copy fails to unwrap, and students who don't sign in soon get nothing and aren't told. Re-arm happens only after a 401 (D18 decision 1.3), not after an unwrap failure.

**Fix (T114, T126).** Planned rotation re-wraps instead. The notifier unwraps each copy's data key with the old version and wraps it with the new public key, then the old version is disabled once no `key_version` uses it. A suspected compromise follows F1's runbook instead. An unwrap failure is logged and alerted, and the student gets one message.

### F10 (Low, accepted O5): the unwrap key's vault accepts public networks

**Evidence.** `infra/modules/keyvault.bicep:71` keeps public network access on, accepted in [T066 F8](security-review-T066.md#f8-low-owner-key-vault-accepts-public-networks) because Container Apps resolves secret references over the public endpoint. For `notifier-vault-key`, it means a notifier token stolen without full code execution, together with a database or backup copy, can unwrap from anywhere. The notifier has no ingress, so stealing its token without running code in it is unlikely.

**Owner (O5), 2026-12-22:** accepted for now; the key stays in the current vault. Revisit if the notifier ever gets ingress. The alternative was a second small vault (no monthly fee) for `notifier-vault-key` that accepts calls only from the app environment's subnet (a service endpoint).

### F11 (Low, planned O4): the notifier would use the role that can change every table

**Evidence.** D18 decision 3.2 gives the notifier `database-url-app`, the `unimcp_app` role of T066 F3, with read and write on every table. The notifier needs only its own tables, a few `users` columns, the connections and vault entries (to invalidate on a CMS 401), the announcement versions, `settings` and `rate_budget`. A compromised notifier already has F1's access, but with this role it could also read or rewrite data of students who never opted in (the content cache, OAuth records).

**Fix (O4, owner 2026-12-22).** `unimcp_notifier`, created by `mcp-giu migrate` like `unimcp_app`, with grants on those tables only (T113), and a `database-url-notifier` secret for the notifier identity (T124).

### F12 (Low, planned): re-arming at sign-in is silent

**Evidence.** D18 decision 1.3 writes a new copy when a student whose notifications are `auth_stopped` signs in again with Telegram still linked. The sign-in may be weeks later, from another AI app, and nothing on the page says a copy of their hash will be kept again.

**Fix (T123, T115).**
- The sign-in consent page shows "Telegram notifications will turn back on", with a box the student can untick, whenever a re-arm would happen.
- Re-arm only from `auth_stopped`, never from `off`.
- The "✅ Notifications are back on" message goes to the linked chat (P13 R25), so a stranger's chat would show up there too.

**Done ([T123](../tasks/T123-password-expiry-estimate.md)).** After the authorization succeeds, a student whose notifications are `auth_stopped` with Telegram still linked gets a page with the box ticked; leaving it ticked writes the copy, turns notifications `on` and sets `users.rearmed_at`, unticking it (or leaving the page) keeps them stopped. `off`, `pending` and unlinked students never see it. The notifier sends `BACK_ON` to the linked chat once per re-arm, even in quiet hours.

### F13 (Info): Telegram sees what the messages say

Announcement excerpts (up to about 300 characters, D18 decision 7.4) can name other students or staff, and seat messages carry the exam's date, time, hall and seat. This is the owner's choice and P13 R2 tells the student. **T125:** the privacy page says that excerpts can contain other people's names. No grade value or credential is sent (R16, F7).

### F14 (Info): a hijacked Telegram account

Someone who takes over a student's Telegram account sees future messages and can send `/status`, `/stop` and `/unlink`. That only turns things off and never reaches a credential or a grade value. The student relinks from their AI app (R4), and F3's old-chat message helps them notice. `/status` lists categories and quiet hours only (T115). No change.

### F15 (Info, confirmed): RSA 2048 in the Standard vault

RSA 2048 with OAEP and SHA-256 gives about 112-bit security, enough to wrap a 256-bit data key, and NIST SP 800-57 allows it through 2030. A software-protected, non-exportable key in the Standard vault is right for a key that never leaves Key Vault: an HSM would protect the key material, but the risk here is misuse of the identity (F1), which an HSM doesn't change. RSA 3072 would cost about five times as much per unwrap (D18 decision 7.10), for no gain before 2030. **Confirmed, no change.** T126's runbook should plan a move to RSA 3072 before 2030, using F9's re-wrap.

### F16 (Info, confirmed): no cache of unwrapped data keys

A cache would keep plain data keys (so NT hashes in reach) in the notifier's memory between rounds and add a code path to review, to save about 16 USD a month at 1,800 students (P13 capacity). It changes nothing against F1, because a compromised notifier can unwrap at will anyway, but it shortens what a memory dump shows. **Confirmed, no change.** T114 step 3's "overwrite the key after use" is best effort in Python (the `cryptography` library copies the key), as D18 decision 1.6 already says.

## Owner decisions (2026-12-22)

Written for a non-specialist: what each choice means, and the recommendation. The owner answered all five on 2026-12-22, each as recommended. T111 step 6 then marked D18 `Accepted` (its [decision 8](../tdr/D18-opt-in-notifications-key-and-background-checks.md#8-security-review-decisions-2026-12-22)) and put each fix in its task.

| # | Decision | Options | Recommendation | Answer |
|---|---|---|---|---|
| O1 | **Accept D18's main risk.** If someone takes over the notifier, they can log in to the CMS and the portal (grades included) as every student who turned on notifications, until each changes their password. | **A:** accept, with F1's hardening and response plan. **B:** accept only with O4 and O5 as well. **C:** reject D18 (no Telegram notifications). | **A.** The risk is real but limited to students who opt in and are told plainly. The plan makes a theft visible within minutes and lets us cut access at once. | **A** (owner): accepted, with F1's hardening |
| O2 | **How many failed logins a password change may cost.** Each failed login counts towards a university account lockout, whose threshold we don't know. | **A:** at most one per system (CMS, portal), so at most two (F2's fix). Students whose portal account refuses the password keep their CMS tools. **B:** at most one in total: any 401 stops both systems until the next sign-in. Simpler promise, but a student whose portal account refuses the password also loses the CMS tools. | **A.** Also: if you know GIU's lockout threshold, tell us. If it is lower than 5, we would revisit. | **A** (owner): at most one per system. GIU's threshold is **unknown**, so T122 assumes a low one |
| O3 | **How a Telegram link is confirmed.** Today whoever presses Start with the link first is linked. | **A:** keep one tap, add F3's safeguards (old chat warned, linked name shown, groups refused). **B:** also make the student type a 6-digit code from Telegram back into their AI app. That stops a forwarded or stolen link, but adds a step. **C:** allow linking only from the GIU MCP sign-in page, not from an AI tool, so the risk text is always shown on our own page. Less convenient. | **A.** A stolen link exposes notification texts, not the password or grades, and F3's safeguards make it visible. Move to B if misuse is ever seen. | **A** (owner): one tap, with F3's safeguards |
| O4 | **A separate database login for the notifier.** | **A:** the notifier gets its own login that can touch only the tables it needs (F11). A little more setup in T113 and T124. **B:** it shares `web`'s login. | **A.** Small cost, and a compromised notifier can't touch other students' data. | **A** (owner): `unimcp_notifier` (T113, T124) |
| O5 | **Lock the unwrap key's vault to our own network.** | **A:** a second, free vault for `notifier-vault-key` that only our app network can reach (F10). **B:** keep it in the current vault, reachable from the internet with the right login (as accepted in T066 F8). | **B** for now. The gain is small, because stealing the notifier's login without running code in it is unlikely. Revisit if the notifier ever gets ingress. | **B** (owner): keep the current vault; revisit later |

## Verified as expected

- **Stolen database or backup:** copies are AES-256-GCM under a fresh data key per copy, wrapped by a non-exportable RSA key. Without the notifier identity they can't be opened. The associated data (user ID and copy ID) stops a copy moved to another row from decrypting. A fresh key per copy means a random nonce can't repeat under one key.
- **Compromised `web`:** it has no unwrap permission (if F8 is followed) and can only write copies, which it could do anyway because it sees the hash during requests. It could rewrite `telegram_links` to send a student's messages to another chat: content only, no credential, and covered by F3's old-chat message.
- **`/start` code:** at least 128 bits (22 base64url characters, within Telegram's 64-character limit for start parameters), stored as SHA-256 only, looked up by that hash, bound to one student, single use, deleted after 30 minutes with any pending copy. It can't be forged or guessed. Replay is stopped once F3's atomic delete is used.
- **Pending copies** are never used: the notifier checks only students whose `notify_state` is `on` (T117 must filter on it).
- **Grade values:** none is stored by the notifier, and none is in any proposed template (P13 R16, T117 step 6). Midterm and transcript messages say only that something is out. With F5's change, fingerprints can't be reversed without `notifier-hmac-key` and can't be compared across students.
- **Logs:** the notifier uses the same formatter as `web`: exception messages dropped, third-party loggers from WARNING only, `Secret` values printed as `***`. F4 adds the bot token's shape.
- **Fail closed:** the notifier sends nothing if the shared rate budget can't be reached (D18 decision 5.3) and stops on `notifications_paused`, `cms_paused` and `portal_paused`.
- **Deletion:** every off path in D18 decision 1.4 deletes the copy, and the user row cascades. Notifier checks don't keep a connection alive (R34).
- **The worker** still has no credentials and gets nothing new.
