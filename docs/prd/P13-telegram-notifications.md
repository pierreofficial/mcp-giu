---
id: P13
title: Telegram notifications and password-expiry alerts
status: Draft
last_updated: 2026-12-23
owner: pierreofficial
related_tdrs: [D18, D04, D10, D16, D15]
supersedes: null
superseded_by: null
---

# P13: Telegram notifications and password-expiry alerts

## Problem

Today the student has to ask. GIU MCP answers "is there anything new in CSEN 401?" or "are my midterm grades out?" well, but only when the student thinks of asking. A moved quiz in an edited announcement, a new attendance warning or freshly published exam seats are easy to miss for days. The CMS shows new content in its notification feed, and the portal shows warnings, seats and grades, but neither tells the student.

The password is a second, quieter problem. GIU passwords expire about every 30 days. Nothing warns the student, and the password can only be changed from a university PC. When it expires, GIU MCP simply stops working with `auth_invalid` ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)), often at the worst moment, for example the night before an exam when the student wants their seat.

This PRD adds **opt-in Telegram notifications** and **password-expiry warnings**. The security decision behind it, a second, opt-in copy of the NT hash that a new `notifier` process can use, is [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md).

## Users

- Students who want to be told when something new appears, without asking. Most of all in exam periods and around results.
- All students, for the password-expiry note in AI replies, whether or not they use Telegram.

## User stories

1. As a student, I ask my assistant "Notify me on Telegram", get a link, press **Start** in Telegram, and from then on I'm notified.
2. As a student, I'm told on Telegram "📢 New content" with the course, "📚 Machine Learning (ICS504)", and the item, "📄 Lecture 7 slides", within about 15 minutes of the CMS showing it.
3. As a student, when a course announcement is edited, I'm told what changed ("Quiz 2 moved to Tuesday 12:00"), not only that something changed.
4. As a student, I get "⚠️ Attendance warning: level 2" with the course's name as soon as the portal shows it, so I don't miss more sessions.
5. As a student in the exam period, I'm told when my exam seats are published, with each exam's date, time, hall and seat.
6. As a student who turned on grade access, I'm told "📝 Midterm grade is out", "📝 New grade" or "🎓 Your transcript was updated", with the course and the quiz or assignment, and I open my AI app to see the grade. The grade itself is never in Telegram.
7. As a student, when my password expires, I get one Telegram message saying so and what to do, instead of finding out from an error the next time I need GIU MCP.
8. As a student who has changed my password at least once while using GIU MCP, I'm warned 7, 3 and 1 days before it probably expires again.
9. As a student without Telegram, in the last days before my password probably expires, my AI app's answers end with a short note telling me to change it.
10. As a student, I turn off one kind of notification ("stop telling me about new content in ENGL 101" is too fine; "stop new-content messages" is enough), set quiet hours, or turn everything off with `/stop` in the bot or by asking my assistant. Turning off deletes the stored copy at once.
11. As a student whose password expired, after I change it and sign in to GIU MCP again, notifications start again by themselves; I don't link Telegram again.

## How it works for the student

### Turning it on

```mermaid
sequenceDiagram
    participant S as Student
    participant AI as AI app
    participant W as GIU MCP (web)
    participant T as Telegram bot
    participant N as notifier
    S->>AI: "Notify me on Telegram"
    AI->>W: telegram_link tool
    W->>W: save notifications copy (pending), one-time code
    W-->>AI: risk note + link t.me/bot?start=code
    S->>T: presses Start
    T->>N: /start code
    N->>N: check code, link chat, activate
    N-->>S: "✅ Linked. You'll be notified about ..."
```

1. The student asks their assistant, or leaves **"Notify me on Telegram"** ticked on the sign-in page (ticked when the page opens since [T132](../tasks/T132-sign-in-page-redesign.md), owner decision 2026-12-23; the student can untick it). Either way, `web` has the student's NT hash in memory at that moment, so it can write the notifications copy ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 1.3).
2. The reply (or the page after sign-in) shows **the risk in plain words** and a link `https://t.me/<bot>?start=<code>`. The code is random, single-use and valid for 30 minutes; only its hash is stored.
3. The student presses **Start** in the GIU Alerts bot (`@mcpuni_bot`). The notifier checks the code, links the chat, and sends a welcome message listing what is on and the quiet hours.
4. If the code expires unused, the pending copy is deleted.

### Turning it off

- `/stop` in the bot, the assistant ("stop Telegram notifications"), or unticking on the sign-in page: the copy is deleted at once, and no more checks run. The bot confirms.
- `/unlink` (or "unlink Telegram"): also forgets the chat ID.
- Blocking the bot in Telegram: the next send fails with "blocked by the user", and the notifier treats it as `/unlink`.
- Disconnecting the last connection, "disconnect all devices" or 90 days unused deletes everything, as for every other per-user item.

## Requirements

### Linking and settings

| # | Requirement |
|---|---|
| R1 | Notifications are **off by default**. They start only after the student asks (tool or sign-in page) **and** presses Start in Telegram with a valid code. The sign-in page's box is ticked when it opens (owner decision 2026-12-23, [T132](../tasks/T132-sign-in-page-redesign.md)); leaving it ticked only starts the link, and the pending copy is deleted if Start isn't pressed within 30 minutes |
| R2 | Before linking, the student is shown, in plain words: what will be checked, that a second encrypted copy of their university password hash is kept for this, that it can log in to the CMS and the portal (grades included) if the notifier itself were compromised, that Telegram sees message texts (never grades or passwords), and how to turn it off |
| R3 | The link code is random (at least 128 bits), single-use, valid for 30 minutes, stored only as a hash, and bound to the student who asked |
| R4 | One Telegram chat per student. Linking a new chat replaces the old one. A chat can be linked to only one student |
| R5 | The student can turn each category below on or off, and change or turn off quiet hours. Nothing is sent during quiet hours: the student's checks wait, and what changed is sent when they end, with the summary rule of R19 (no message text is stored, [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#8-security-review-decisions-2026-12-22) decision 8). Defaults: every category on that the student has access to; quiet hours 00:00–07:00 Africa/Cairo |
| R6 | Grade categories (midterms, transcript, course grades) are offered only to students with grade access on ([T109](../tasks/T109-tool-annotations-grades-default.md)). Turning grade access off turns them off |
| R7 | `/stop`, the assistant or the sign-in page turn notifications off and **delete the notifications copy at once**. `/unlink` also deletes the chat ID. `/status` in the bot says what is on. `/start` without a code explains how to link |
| R8 | Tools: `telegram_link` (link or relink, returns the link), `get_notification_settings`, `set_notification_settings` (categories, quiet hours, off). They change only GIU MCP settings, never anything at the university, and are annotated as such |

### What is checked (phase 1)

| # | Category | Source | Default cadence (setting) | Message example (each `/` is a new line, [T141](../tasks/T141-clearer-telegram-messages.md)) |
|---|---|---|---|---|
| R9 | New CMS content and new announcements | CMS notification feed, new notificationIds ([cms-reference](../engineering/cms-reference.md#notification-feed-allnotificationaspx)) | 15 min | 📢 New content / 📚 Machine Learning (ICS504) / 📄 Lecture 7 slides. The first line is "New announcement" or "New week" for those; a week reads 📅 Week of 20 Dec 2026 |
| R10 | Edited announcement: what changed | That course page, fetched only when the feed shows "Update: Announcement" for it; diff as in [D10](../tdr/D10-on-demand-announcement-tracking.md) | With the feed | ✏️ Announcement changed / 📚 Machine Learning (ICS504) / the excerpt. The excerpt comes from the stored diff and is cut at about 300 characters, then "Ask your AI app for the full announcement." |
| R11 | New attendance warning or a higher level | Portal attendance warnings ([T091](../tasks/T091-get-attendance-warnings.md)) | 1 h | ⚠️ Attendance warning: level 2 / 📚 Machine Learning (ICS504) / At level 3 the course is dropped. Check with your faculty. Level 3 starts with ⛔ and says the course is dropped |
| R12 | Exam seats published or changed | Portal exam seats ([T092](../tasks/T092-get-exam-seats.md)) | 1 h; 15 min after the first new seat is seen for anyone, back to 1 h after 3 days with none | 🪑 Exam seat / 📚 Machine Learning / 📝 Final / 📅 Wed 23 Dec, 12:30 / 📍 Hall B1, seat 17 (several exams are one message with a block each; changed ones say "changed"). The page gives no course code |
| R13 | Midterm result published | Portal midterm results ([T093](../tasks/T093-get-midterm-results.md)); grade access | 1 h | 📝 Midterm grade is out / 📚 Machine Learning (ICS504) |
| R14 | Transcript updated (finals), or locked by evaluations | Portal transcript ([T099](../tasks/T099-get-transcript.md)); grade access | 24 h; 2 h after the first transcript change is seen for anyone, back to 24 h after 3 days with none | 🎓 Your transcript was updated. / 🔒 Your transcript is locked until you finish 2 evaluations |
| R15 | New or changed quiz or assignment grade in a course | Portal course grades ([T097](../tasks/T097-get-course-grades.md)); grade access | 6 h | 📝 New grade / 📚 Machine Learning (ICS504) / ✏️ Quiz 3. A row that isn't graded yet (`/ 40`, the maximum alone) is not a grade; `0 / 20` is |

### Message rules

| # | Requirement |
|---|---|
| R16 | **No grade value, percentage, GPA or rank ever appears in a Telegram message**, nor any password, hash, token or username. Messages name the course, as "Name (CODE)", and the item only. **Amended 2026-12-23 (owner decision, [T136](../tasks/T136-grade-values-in-telegram.md)):** this stays the default. A student with grade access can send `/grades on` in the bot to see their new midterm and course grades in the message, hidden as a Telegram spoiler until tapped (`/grades off` goes back). The transcript still says only that it was updated. With it off, grade messages end with a short line suggesting `/grades on`. Values are still never stored or logged (only keyed fingerprints), there is no "from X to Y", and grades that came out before turning it on are not sent |
| R17 | Messages are in English, short, and end with what to do when there is something to do. They link to nothing but GIU MCP's own pages and the CMS or portal home page |
| R18 | The first check of each category after turning on is a **silent baseline**: nothing that already existed is sent |
| R19 | The same event is never sent twice. More than 5 new items from one check go as one summary message: "📢 6 new items", then the items under each course ("• New content: Lab 6"); what doesn't fit ends with "…and N more. Ask your AI app for the rest." ([T141](../tasks/T141-clearer-telegram-messages.md)) |
| R20 | When notifications start again after being stopped (R25), changes that happened meanwhile are sent as one summary message: "📢 While notifications were stopped: 6 updates", then the same list, never with a grade value |
| R21 | A closed portal service (redirect to the system-message page) is skipped without a message. An unexpected page or an upstream error is skipped and logged; the student gets nothing |

### Password expiry

| # | Requirement |
|---|---|
| R22 | **Level 1.** On the notifier's first 401 (CMS or portal) for a student, it stops: no second attempt, the copy is deleted, every category is stopped, and one message is sent: "🔒 Your GIU password stopped working (it probably expired). Change it from a university PC, then reconnect GIU MCP in your AI app." A CMS 401 also invalidates the student's connections, as today ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 2) |
| R23 | When `web` sees the 401 first, the notifications stop the same way and the same message is sent |
| R24 | **Level 2.** For every student, the server records the last successful university login and the first 401. When the student signs in again after a 401, the server records an estimated password change time: the last successful login before the 401, the earliest moment the password can have changed, so warnings are never late. The estimated next expiry is that time plus the cycle (config setting `password_cycle_days`, default 30). Before the first observed change there is no estimate |
| R25 | Signing in again after a 401, with Telegram still linked, writes a new copy and starts notifications again, without relinking. The bot says "✅ Notifications are back on." |
| R26 | With an estimate, students with Telegram get: "⏳ Your GIU password probably expires in about 7 days (around 21 Jan). Change it from a university PC before then.", and the same at 3 and 1 days |
| R27 | For **every** student with an estimate, in the last 3 days (setting), AI tool replies end with: "Note: your university password probably expires within about N days. Change it from a university PC." At most once an hour per connection, so it doesn't clutter every answer |
| R28 | Warnings and the note stop as soon as a new change is observed (R24), and are never shown when the estimate is already in the past by more than the cycle |

### Connection expiry

| # | Requirement |
|---|---|
| R34 | Notifier checks don't count as use, so a student's connections still expire after 90 days unused ([P07](P07-student-login-and-onboarding.md) R16), and that deletes everything, notifications included. A student with Telegram linked is warned 7 days and 1 day before their last connection expires: "⌛ GIU MCP will disconnect in about 7 days because you haven't used it. Ask your AI app anything about GIU before then to stay connected; Telegram notifications stop too if it disconnects." |

### Limits, safety and operations

| # | Requirement |
|---|---|
| R29 | Notifications use **at most half** of each global cap: 2.5 requests a second toward the CMS and 2.5 toward the portal, counted per hop, bootstrap included, and only from capacity live requests leave unused. Live requests always come first ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 5) |
| R30 | The CMS and portal kill switches stop the notifier's requests too. A separate `notifications_paused` switch stops all checks and messages without affecting tool calls |
| R31 | The notifier makes only requests that the existing tools already make, through the same allow-lists |
| R32 | Telegram sends stay under 1 message a second per chat and 25 a second overall. A send that fails is retried with back-off for up to 1 hour, then dropped and logged (no content in the log) |
| R33 | The privacy page lists every new stored item ([P08](P08-privacy-and-trust.md) D13–D18) and the risk in R2 |

## Capacity and cost

Per opted-in student per hour, phase 1, with about 6 courses, not counting logins. The notifier logs in once per round and keeps no session between rounds ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) open point 2); checks due soon ride along, so a student needs about 4 CMS and 1 portal logins an hour ([T117](../tasks/T117-notifier-service-and-scheduler.md#how-it-was-built)):

| Upstream | Requests per student per hour | Where from |
|---|---|---|
| CMS | about 4 | Feed every 15 min (1 page); plus a course page only for an edited announcement |
| Portal | about 5 | Attendance warnings, exam seats, midterms (1 each an hour); course grades every 6 h (1 GET + 6 postbacks ≈ 1.2 an hour); transcript daily (≈ 0.1 an hour); bootstrap hops |

At half the caps (2.5 requests a second = **9,000 an hour** per upstream), the portal is the limit at about **1,800 students** (the CMS at about 2,250). Past that, the notifier slows per-course grades to 12 h (about 1.4 portal requests an hour less, about 2,500 students), and then the owner revisits the caps. The scheduler spreads students evenly over each period, so load is flat, not a burst on the hour. In a fast window (R12, R14) the portal needs about 3.5 more requests per student per hour, so above about 1,000 students the faster cadence is stretched to fit the budget: checks run later, never over the cap.

| Item | Cost |
|---|---|
| `notifier` Container App, 0.25 vCPU, 0.5 GiB, always on | about 10–20 USD a month |
| Key Vault key operations (RSA 2048 in the Standard vault, 0.03 USD per 10,000; one unwrap per student round, no cache; rounds at most every 15 min) | about 1 USD a month per 100 students (about 16 USD at 1,800) |
| Postgres (a few small tables, one limiter write per request) | No change to the current tier expected |
| Telegram | Free |
| NAT gateway for a static outbound IP | Not needed now; about 37 USD a month if the university ever asks to allow-list our IP |

Telegram's limits are not a bottleneck: if a result is published for 1,800 students at once, the messages go out in about 72 seconds at 25 a second.

## Privacy

New stored items, all per user and deleted with the user ([P08](P08-privacy-and-trust.md), [data-model](../engineering/data-model.md#notifications-d18)):

- Telegram chat ID and link time; pending link codes (hash only, 30 minutes).
- Notification settings (categories, quiet hours; default 00:00–07:00 Africa/Cairo).
- The notifications copy (encrypted username and NT hash; only the notifier can open it).
- Fingerprints of what was last seen (keyed hashes, no grade values) and seen CMS notificationIds.
- A log of sent messages (event fingerprints and times, no message text), kept 90 days.
- For every student: last successful university login, first 401, estimated password change time.

Telegram receives the message texts and learns the chat's link to GIU MCP. Messages never contain credentials, nor grades unless the student sent `/grades on` (R16, [T136](../tasks/T136-grade-values-in-telegram.md)).

## Non-goals

- **Per-session attendance** ("you were marked absent in CSEN 401 lab on Monday"): phase 2, [T127](../tasks/T127-per-session-attendance-notifications.md).
- Other channels (e-mail, WhatsApp, web push, the AI app itself). Telegram only.
- Sending grade values, even on request. _Changed 2026-12-23 ([T136](../tasks/T136-grade-values-in-telegram.md)): a student can turn them on with `/grades on`, for midterms and course grades (R16)._
- Notifications from the student archive or group chats.
- Changing the password for the student, or warning before the first observed change.
- Any write to the CMS or the portal (marking notifications as seen included).

## Acceptance criteria

- [ ] With notifications off (the default), no notifications copy exists and the notifier makes no request for the student (story 1). _Evidence:_
- [ ] Linking from the assistant and from the sign-in page both work end to end with a test bot against production, using the owner's account; an expired or reused code is refused (stories 1, R3). _Evidence:_
- [ ] `/stop`, unlinking, blocking the bot and disconnecting each delete the copy; a test checks the row is gone (story 10, R7). _Evidence:_
- [ ] A change made at 02:00 Cairo time with the default quiet hours is sent at the first check after 07:00; with quiet hours off it is sent at the next check (R5). _Evidence:_
- [ ] A student with Telegram linked and an unused connection gets the 7-day and 1-day expiry warnings, once each (R34). _Evidence:_
- [ ] A new CMS item, an edited announcement, a new attendance warning, published seats, a midterm, a transcript change and a course grade each send exactly one message, after a silent baseline (stories 2–6, R9–R15, R18–R19). _Evidence:_
- [ ] A test scans every message template and every message sent in the test suite for grade values and credentials and finds none (R16). _Evidence:_
- [x] A 401 from the CMS and a 401 from the portal each cause exactly one failed attempt, delete the copy and send the level 1 message once (story 7, R22, R23). _Evidence:_ [T122](../tasks/T122-password-stopped-alert.md): `tests/integration/test_notifier_rounds.py` (`test_a_cms_401_stops_the_student_before_any_portal_login`, `test_a_portal_401_stops_the_student_and_web_does_not_try_it_again`, `test_a_401_in_web_stops_the_notifications_the_same_way`, `test_web_and_the_notifier_at_once_make_one_cms_attempt`, `test_web_and_the_notifier_at_once_make_one_portal_attempt`), `tests/integration/test_password_alerts.py`.
- [x] Signing in again after a 401 records the estimate, sends the warnings at 7, 3 and 1 days, re-arms notifications, and the AI reply note appears in the last 3 days at most once an hour (stories 8, 9, 11, R24–R28). _Evidence:_ [T123](../tasks/T123-password-expiry-estimate.md): `tests/integration/test_telegram_link_service.py` (`test_a_sign_in_after_a_401_turns_notifications_back_on_when_confirmed`), `tests/unit/test_login_page.py` (the re-arm page tests), `tests/integration/test_password_expiry_warnings.py`, `tests/unit/test_password_expiry.py` (`test_the_note_is_added_once_an_hour_per_connection`, `test_tool_replies_carry_the_note_and_a_failure_changes_nothing`).
- [ ] Under a load test, live tool calls keep at least 2.5 requests a second per upstream while the notifier runs at its cap, and the total never exceeds 5 (R29). _Evidence:_
- [ ] `notifications_paused`, `cms_paused` and `portal_paused` each stop the notifier within one check (R30). _Evidence:_
- [ ] The privacy page lists the new items and the risk before notifications are offered to students (R33). _Evidence:_

## Decisions (2026-12-22)

The first draft's open questions, decided by the owner and the coordinator. Also recorded in [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#7-points-decided-on-2026-12-22).

| Question | Decision | By |
|---|---|---|
| Basis of the expiry estimate | The last successful login before the 401, so warnings are never late (R24) | Coordinator |
| Password cycle | A config setting, `password_cycle_days`, default 30 (R24) | Coordinator |
| AI reply note frequency | At most once an hour per connection (R27) | Coordinator |
| Edited announcement in Telegram | A short excerpt of what changed, at most about 300 characters, not only "changed" (R10) | Owner |
| Detail in attendance and seat messages | The warning level (R11), and each exam's date, time, hall and seat (R12). Still no grade values | Owner |
| Warning before the 90-day connection expiry | Yes, 7 days and 1 day before (R34) | Owner |
| Results season and seat publishing | Fixed cadences; faster only after the first new item is seen, back after a quiet window (R12, R14) | Coordinator |
| Default quiet hours | 00:00–07:00 Africa/Cairo; the student can change or turn them off; what changed is sent when they end (R5) | Owner |
| The bot | Display name "GIU Alerts", username `@mcpuni_bot` (generic, so the same bot can serve other universities later); created by the owner in BotFather on 2026-12-22. Description: "Notifications for your GIU grades, attendance, exam seats, and new course content." | Owner |
| Key Vault tier and data-key cache | Standard (software-protected RSA 2048 key); no cache of unwrapped data keys | Coordinator |
| GitHub issues for T111–T127 | Created after D18 is accepted | Coordinator |
| Grades in Telegram (2026-12-23) | Off by default; `/grades on` in the bot shows new midterm and course grades as spoilers, for students with grade access. No warning when turning it on; grade messages suggest it while it is off (R16, [T136](../tasks/T136-grade-values-in-telegram.md)) | Owner |

## Open questions

None open. The first draft's questions are decided [above](#decisions-2026-12-22). The two design details left in [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md#open-points) are decided: the limiter design in T116, and logging in each round in T117.

## Related

- TDRs: [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) (the security decision), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D10](../tdr/D10-on-demand-announcement-tracking.md), [D15](../tdr/D15-azure-container-apps-hosting.md), [D16](../tdr/D16-portal-access.md)
- PRDs: [P03](P03-announcements-notifications.md), [P07](P07-student-login-and-onboarding.md), [P08](P08-privacy-and-trust.md), [P11](P11-student-portal.md), [P12](P12-public-website.md)
- Engineering docs: [security](../engineering/security.md#notifications-key-d18), [data-model](../engineering/data-model.md#notifications-d18), [operations](../engineering/operations.md#rate-limits)
- Milestone: [M14](../engineering/roadmap.md#m14-telegram-notifications), tasks [T111](../tasks/T111-d18-security-review.md)–[T127](../tasks/T127-per-session-attendance-notifications.md)
