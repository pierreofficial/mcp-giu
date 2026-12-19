---
id: D01
title: HTTP scraping with NTLM
status: Accepted
date: 2026-12-19
related_prds: [P01, P02, P03, P04, P06]
---

# D01: HTTP scraping with NTLM

## Context

The server must read a student's courses, announcements, notifications, files and group chat from `https://cms.giu-uni.de`. On 2026-12-19 we investigated the CMS with an authenticated, read-only session:

- It is a server-rendered **ASP.NET WebForms** application on IIS 10, behind **NTLM/Negotiate** authentication (domain `GIUAS`).
- **There is no usable API.** `/api`, `/api/*`, `/swagger*`, `/odata`, `/help`, `/cmis`, `/_vti_bin/cmis/rest`, `/mobile` and `/Services/` return 404. `*.asmx` and `?WSDL` return HTTP 200 with the site's generic "does not exist" error page. The JavaScript bundle contains only library code. CMIS is not supported.
- The only JSON PageMethods on the student pages are write or tracking actions: `CourseViewStn.aspx/Goajax2` (rates content) and a "seen" tracker (`senddata1`). The group chat page has read-only PageMethods `GetallPosts` and `getolderposts`.
- Every page a student needs is **plain server-rendered HTML**. No JavaScript is needed to see the data. Files are direct GETs under `/Uploads/...` with the same NTLM session.
- Plain GETs of `/Uploads/...` don't trigger the "seen" or rating calls, which only the browser's click handlers fire.

Details: [cms-reference](../engineering/cms-reference.md).

## Decision

We read the CMS with **plain HTTPS requests authenticated with NTLM**, using `requests` + `requests-ntlm`, and parse the HTML with `beautifulsoup4` + `lxml`. No browser.

- One `requests.Session` per student, reused (cookie `ASP.NET_SessionId`), run in a thread pool from the async server.
- Authentication uses the student's username and **NT hash** (not the plain password), see [D04](D04-nt-hash-vault-per-connection-key.md).
- Missing pages are detected by the error-page text, because the CMS returns HTTP 200 for them.
- A 401 is never retried ([security](../engineering/security.md#lockout-protection)).
- Each CMS page has its own small parser module that checks the elements it expects and fails loudly when the HTML changes.
- Every request passes the read-only allow-list ([D08](D08-read-only-request-allow-list.md)).

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: HTTP + NTLM + HTML parsing** | Fast (no browser), light on memory, easy to run many sessions on one small server, full control over which requests are sent, works from cloud IPs | Breaks when the HTML changes; must reproduce NTLM | **Chosen** |
| B: Official CMS API | Stable contract | Doesn't exist | Not possible |
| C: Browser automation (Playwright/Selenium) | Survives JavaScript-heavy pages; looks like a real user | Hundreds of MB per browser, slow, hard to run per student at scale; the browser fires "seen" and rating calls on click, which we must not send; no data needs JavaScript | Rejected. Kept only as a fallback if a future page needs JavaScript |
| D: Asking university IT for an export or API | Clean and sanctioned | Decision: IT is not contacted (accepted risk) | Rejected |
| E: The student uploads files to the AI | No server needed | The problem we're solving | Rejected |

## Consequences

- **Positive:** One small container can serve many students. Each student's session is cheap. We can prove that no write request is ever sent, because we build every request ourselves.
- **Negative / trade-offs:** Any HTML change in the CMS can break a parser. Mitigation: per-parser structure checks, a clear "CMS layout changed" error, an alert, and synthetic fixtures for fast fixes ([operations](../engineering/operations.md#parser-breakage)). The CMS could also start blocking automated traffic.
- **Follow-up work:** Inspect the group chat PageMethods' request and response formats (M3). Document the home page's unseen-content markup (M2/M5).

## Evidence

- Feasibility checks on 2026-12-19: authenticated `requests.Session()` + `HttpNtlmAuth` works; `/` → `302` → `/apps/student/HomePageStn.aspx` (200). A course page is about 200 KB of HTML. A file under `/Uploads/...` downloads as `application/pdf` with the same session.
- NTLM login with the **NT hash** alone works (no plain password needed).
- A fresh login takes about **2.3 s**, so sessions are reused.
- 10 repeated logins from one IP were not throttled.
- Cloud IPs from AWS, Google, Azure, Hetzner and DigitalOcean reach the CMS ([D11](D11-hosting-region-and-provider.md)).

## Open points

- Exact markup of the home page's unseen list and of the group chat (see [cms-reference](../engineering/cms-reference.md#open-items)).

## Related

- PRDs: [P01](../prd/P01-product-overview.md), [P02](../prd/P02-courses-and-content.md), [P03](../prd/P03-announcements-notifications.md), [P04](../prd/P04-file-reading.md), [P06](../prd/P06-group-chat.md)
- TDRs: [D04](D04-nt-hash-vault-per-connection-key.md), [D08](D08-read-only-request-allow-list.md)
- Engineering: [cms-reference](../engineering/cms-reference.md), skill [`add-cms-parser`](../../.github/skills/add-cms-parser/SKILL.md)
