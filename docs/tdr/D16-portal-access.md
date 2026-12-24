---
id: D16
title: Portal access
status: Accepted
date: 2026-12-21
deciders: pierreofficial
related_prds: [P11, P08, P07]
supersedes: null
superseded_by: null
---

# D16: Portal access

## Context

[P11](../prd/P11-student-portal.md) adds the student portal (`portal.giu-uni.de`) to the server. A read-only survey on 2026-12-20 (about 40 GET requests with the owner's account, no personal data kept) found:

- **Platform and login.** IIS 10 and ASP.NET 4.x WebForms behind NTLM/Negotiate, the same login as the CMS. `requests` with `HttpNtlmAuth` and the plain username works, as on the CMS ([D01](D01-http-scraping-with-ntlm.md)). Student pages are under `/GIUb/EXTStudent/`. Logging in with the **NT hash** instead of the password was not tested on the portal during the survey (it works: checked on 2026-12-20, open point 2).
- **Client quirks:**
  - The first request of a new ASP.NET session always redirects (`/GIUb/Default.aspx` to `/GIUb/EXTStudent/Home.aspx`), whatever page was asked for. A client must `GET /` once per session before reading a page.
  - Without a browser `User-Agent`, ASP.NET serves "downlevel" markup: no AutoPostBack and no `__EVENTTARGET`. The parsers are written against browser markup.
  - A closed seasonal service redirects (302) to `/WWW/SystemMessage.aspx?errt=SystemMessage&err=<reason>`.
  - Pages are 9–40 KB. Once the session is warm, each tool needs one or two requests.
- **GET pages** (enough for the first milestone): weekly schedule, attendance warning levels, midterm results, exam seats, failed courses (makeup), pending staff and course evaluations, and the open or closed state of the seasonal services.
- **Postback pages.** Per-course quiz and assignment grades, per-session attendance, the transcript and GPA, previous-semester grades and other groups' timetables are shown only after choosing from a dropdown. The page sends a `POST` to itself with `__EVENTTARGET` set to the dropdown and the `__VIEWSTATE`, `__VIEWSTATEGENERATOR` and `__EVENTVALIDATION` fields. These postbacks only select what to show, but [D08](D08-read-only-request-allow-list.md) blocks every postback on the CMS. The layouts of the pages they return were not checked.
- **Credentials shown in plain text.** `BusReservation.aspx` and `GermanPlacementReservation.aspx` show the student's credentials for another GIU system in plain text.
- **Assessment host.** `Integration/AssessmentIntegration.aspx` hands off to `assessment.giu-uni.de` with an `IntegrationTokenHash` token (user ID, client IP, time and a hash; probably bound to the IP).
- **Webmail** is Microsoft 365 (Exchange Online) in GIU's managed tenant. NTLM, the NT hash and IMAP don't work there. The only route is Microsoft Graph `Mail.Read`, which needs the university's admin consent.

A leaked NT hash is therefore worth more than [D04](D04-nt-hash-vault-per-connection-key.md) assumed: the portal is an NTLM service, so the hash would likely open it, grades included. The vault design doesn't change, but the risk statement does.

## Decision

We read the portal **as the student, with the credentials already in the vault**, through a separate portal client with its own deny-by-default allow-list. The first milestone (M11) sends **GET requests only**. M12 adds **read-only dropdown postbacks**, allowed one exact pair at a time (decision 10).

Accepted on 2026-12-20 for M11, when the owner started the student portal milestone: decisions 1–9. On 2026-12-21 the owner accepted option C for read-only postbacks (decision 10, [T096](../tasks/T096-portal-postback-rule.md) Q1). The other open points below stay open.

1. **Credentials and session.** There is no new login and no new stored secret. The portal client uses the same vault entry ([D04](D04-nt-hash-vault-per-connection-key.md)) and the same `UserContext` as the CMS. Each student has one reused portal session in the session pool, next to their CMS session. On a new session the client sends `GET /` once and follows the redirect to `Home.aspx` before reading any page.
2. **Client quirks are part of the client.** Every portal request sends a fixed, current browser `User-Agent`. A redirect to `/WWW/SystemMessage.aspx` is turned into a "service closed" result carrying the portal's reason, not an error page to parse. These rules live in the portal client, not in each tool.
3. **No retry on 401, and one invalidation rule.** A portal 401 is handled like a CMS 401 ([lockout protection](../engineering/security.md#lockout-protection)): never retried. Whether it also invalidates the vault entry is [T088](../tasks/T088-portal-client.md) Q2.
4. **Allow-list and deny list.** A portal allow-list, separate from the CMS one and with the same shape (`check_request`, raise, count, log method and path, alert), allows `GET` on the exact page paths the M11 tools need, `GET /`, and the login redirect. A **hard deny list** is checked first and wins over every allow rule:
   - `BusReservation.aspx` and `GermanPlacementReservation.aspx` (credentials for another system in plain text);
   - `AccountAccess.aspx` and everything under `/WWW/AdmissionApplication/`;
   - `Integration/AssessmentIntegration.aspx` (issues an assessment token);
   - any request carrying a button or submit field (`btnSubmit`, `Buttonremove`, `btnUpload`, `Commit`, `Register`, `Pay Now`, `Print`, or any `__EVENTTARGET` that names a button) and any multipart or file upload;
   - any host other than `portal.giu-uni.de`, including `assessment.giu-uni.de`.
5. **GET-only first milestone.** M11 ships only tools that need GET requests: `get_my_schedule`, `get_attendance_warnings`, `get_exam_seats`, `get_midterm_results`, `get_pending_evaluations` and `get_portal_service_status`. Every postback stays blocked, exactly as on the CMS.
6. **Caching and freshness.** Portal pages are cached in the **per-user** cache only (`cache_entries`, keyed by `user_id`), never in a shared cache, with short TTLs and `refresh: true`. The freshness line is the same as for CMS pages. Errors and "service closed" results are not cached. Grade pages are cached only for students with grade access, and turning grade access off deletes them.
7. **Privacy: grades are opt-in.** Grade data (midterm results, and in M12 per-course grades, transcript, GPA and previous-semester grades) is read only for a student who turned grade access on. It is off by default. Without it, grade tools return a message that explains how to turn it on, and no grade page is requested. Schedule, attendance, exam seats, evaluations and service status are on by default, and the privacy page lists them. **Amended 2026-12-21 (owner decision):** the consent page shows the "Let my assistant read my grades" box **ticked** when it opens, and the student can untick it (opt-out). Grade access is still off unless the sign-in sends the box ticked, and the stored setting is unchanged: students who signed in before keep their choice until they sign in again ([T109](../tasks/T109-tool-annotations-grades-default.md)).
8. **Shared limits and one kill switch.** A portal request counts against the same per-user rate limit (30 per minute, burst 10, [T010](../tasks/T010-per-user-rate-limiter.md)) and the same global cap (5 per second, [T059](../tasks/T059-global-cms-cap.md)) as CMS requests, since both are the same student on the same university network. The kill switch ([T060](../tasks/T060-kill-switch.md)) stops portal traffic too. Whether the portal also gets a switch of its own is [T088](../tasks/T088-portal-client.md) Q3.
9. **Logging.** The same [logging rules](../engineering/security.md#logging-rules) as the CMS: no page content, no `__VIEWSTATE` or other form fields, no query strings from the portal, and never an assessment token URL.
10. **Read-only postbacks: option C** (accepted 2026-12-21, built in [T096](../tasks/T096-portal-postback-rule.md)). Only the exact `(page path, __EVENTTARGET)` pairs below may be posted back, under every rule in [Read-only postbacks](#read-only-postbacks-accepted-option-c). If the portal rejected a body without the page's other fields, that pair would stay blocked; other fields are never added (T096 Q3; the live check found no such page). A postback counts as one request against the limits, so a postback tool costs at least two requests, the GET and the POST (T096 Q4).

### Read-only postbacks (accepted: option C)

Per-course grades, per-session attendance, the transcript and previous-semester grades need postbacks. The options:

| Option | Pros | Cons |
|---|---|---|
| A: Stay GET-only | No change to the read-only rule; simplest to test and explain | The most asked-for grade details (quizzes, assignments, GPA) are never available |
| B: Allow postbacks on the portal, blocking known buttons | Every dropdown works | Deny-by-default becomes allow-by-default for postbacks; a new or renamed button could submit something |
| C: **Strict per-page allow-list of exact postbacks** | Only the reviewed selections can be sent; anything else stays blocked; each new entry is reviewed like a CMS allow-list entry | Each new dropdown needs a reviewed entry and tests; viewstate handling adds parser work |
| D: Ask GIU for a read-only API | The cleanest access | Not realistic for a student project; no timeline |

**Accepted: C** (owner, 2026-12-21). A postback is allowed only when all of these hold:

- the `(page path, __EVENTTARGET)` pair is in an explicit list. After the supervised layout check of 2026-12-21 it is, all under `/GIUb/EXTStudent/`: `(CheckGrade_m.aspx, ctl00$ContentPlaceHolder1$smCrsLst)`, `(ClassAttendance_ViewStudentAttendance_b.aspx, DDL_Courses)`, `(Transcript_m.aspx, ctl00$ContentPlaceHolder1$stdYrLst)`, and on `CheckGradePreviousSemester_m.aspx` the season `ctl00$ContentPlaceHolder1$ddl_season`, then the course `ctl00$ContentPlaceHolder1$smCrsLst` only on the page the season postback returned;
- a disabled dropdown (`disabled` or `aspNetDisabled`, like the transcript's while staff evaluations are pending) is never posted, because a browser wouldn't;
- the body is built by the portal client only, from the hidden fields of the page it read with GET in the same session, just before or, on the course grade and attendance pages, at most a minute earlier ([T143](../tasks/T143-wait-instead-of-refusing.md)) (`__VIEWSTATE`, `__VIEWSTATEGENERATOR`, `__EVENTVALIDATION`, an empty `__EVENTARGUMENT`) and the one dropdown field;
- the dropdown value is one of the `<option>` values on that page;
- the body has **no other field**: no button, submit, text box or file field, whatever the page contains;
- the response is only parsed, never followed by another POST built from it, except the second step of an allowed chained pair.

Anything else, including a valid pair with an extra field, is blocked, counted and alerted like any blocked request. The deny list still wins. [D08](D08-read-only-request-allow-list.md)'s CMS rule doesn't change: the exception applies to the portal allow-list only. How it is checked is in [cms-reference](../engineering/cms-reference.md#student-portal-read-only-postbacks).

### Out of scope

- **Email.** Microsoft Graph with GIU admin consent is the only route. It is out of scope unless GIU IT approves it, and it would need its own PRD and decision.
- **Online assessments.** The assessment token is probably bound to the client IP, and following it would send the student's token to a second host. It is not part of this decision.
- **Any state change** on the portal: registration, reservation, requests, uploads, evaluation submissions, payments, printing.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| A: Reuse the CMS vault credentials and NTLM session code for the portal | No second login or secret; same lockout and limit rules; one place to revoke | A leaked hash opens more; portal failures and CMS failures need separate handling | Chosen |
| B: Ask the student for a separate portal consent and login | Clear separate consent | Same password, so no real security gain; a second login to protect against lockouts | Rejected: same credentials; grade access is the separate consent that matters |
| C: Extend the CMS allow-list and client to a second host | Less code | Mixes two sites' rules in one list; a CMS rule could match a portal path | Rejected: separate allow-list with the same shape |
| D: GET-only forever | Simplest | Loses the grade details students want most | Chosen for M11; read-only postbacks (option C) for M12 (see above) |
| E: Shared portal cache | Fewer requests | Portal pages are all personal; grades are sensitive | Rejected: per-user cache only |

## Consequences

- **Positive:** students get timetable, attendance, exam and result answers from the same connector with no extra login. The read-only design and allow-list carry over.
- **Negative / trade-offs:**
  - A stolen NT hash, or a compromised server, now exposes portal data, including grades for students who turned them on ([security](../engineering/security.md#threat-model) S16).
  - Portal and CMS requests share one rate-limit budget, so heavy portal use slows CMS answers for that student.
  - The portal's markup is a second set of parsers that can break.
- **Follow-up work:** M11 tasks [T088](../tasks/T088-portal-client.md) to [T095](../tasks/T095-get-portal-service-status.md); M12 tasks [T096](../tasks/T096-portal-postback-rule.md) (the postback rule) to [T100](../tasks/T100-get-previous-semester-grades.md). The privacy page ([T070](../tasks/T070-privacy-and-risk-page.md)) lists the portal data and the grade opt-in.
- **Revisit if:** the portal moves off NTLM (for example to Microsoft Entra sign-in), GIU objects, or the portal starts serving the data the tools need without postbacks.

## Evidence

Portal survey of 2026-12-20, read-only, about 40 GETs with the owner's account, no personal data kept in the repository: platform and NTLM login, the first-request redirect, downlevel markup without a browser `User-Agent`, `SystemMessage.aspx` redirects for closed services, the GET pages and their table IDs, the postback pages and their dropdowns, the plain-text credentials on the two reservation pages, the assessment token hand-off, and the webmail tenant. [T088](../tasks/T088-portal-client.md) records the page map in [cms-reference](../engineering/cms-reference.md).

Supervised layout check of 2026-12-21 ([T096](../tasks/T096-portal-postback-rule.md) Q2), with the owner's account and their authorization: 16 requests, each page read with one GET and posted back with only its state fields, an empty `__EVENTARGUMENT` and the one dropdown. The portal accepted every such body, and no page redirected to `SystemMessage.aspx`. Only the structure was recorded ([cms-reference](../engineering/cms-reference.md#student-portal-read-only-postbacks)); the saved HTML stayed outside the repository.

## Open points

1. **Read-only postbacks**: resolved on 2026-12-21. The owner accepted option C (decision 10, [T096](../tasks/T096-portal-postback-rule.md) Q1).
2. **NT-hash login on the portal**: resolved on 2026-12-20. It works: [T088](../tasks/T088-portal-client.md) logged in with the owner's NT hash (`GET /` `302`, `Default.aspx` `302`, `Home.aspx` `200`) before any tool was built (T088 Q5).
3. **Acceptable use.** Does GIU's acceptable-use policy cover the portal the way the server reads the CMS ([P11](../prd/P11-student-portal.md) Q1)?
4. **Reporting the plain-text credentials** on the reservation pages to GIU IT ([P11](../prd/P11-student-portal.md) Q3). The deny list applies either way.
5. **Detail page layouts**: resolved on 2026-12-21 by the supervised check ([T096](../tasks/T096-portal-postback-rule.md) Q2), with two gaps left to the tools: the transcript's result (its dropdown was locked until the staff evaluations are done; [T099](../tasks/T099-get-transcript.md) re-checks it live) and the previous-semester course step (the seasons tried had no courses; [T100](../tasks/T100-get-previous-semester-grades.md)).

## Related

- PRDs: [P11](../prd/P11-student-portal.md), [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D01](D01-http-scraping-with-ntlm.md) (NTLM), [D04](D04-nt-hash-vault-per-connection-key.md) (vault), [D08](D08-read-only-request-allow-list.md) (CMS allow-list), [D09](D09-web-owns-cms-worker-has-no-credentials.md) (only `web` holds credentials)
- Engineering: [security](../engineering/security.md#request-allow-list), [roadmap M11 and M12](../engineering/roadmap.md#m11-student-portal)
