---
id: P12
title: Public website
status: Draft
last_updated: 2026-12-21
owner: pierreofficial
related_tdrs: [D02, D15, D17]
supersedes: null
superseded_by: null
---

# P12: Public website

## Problem

Today a GIU student who hears about GIU MCP has nowhere to go. There is no page that explains what it does, no copyable server address, and no instructions for adding a custom connector in Claude, ChatGPT, VS Code or Cursor. The login page links a privacy page at `/privacy` that doesn't exist yet ([T070](../tasks/T070-privacy-and-risk-page.md)). The student guide has no home ([T071](../tasks/T071-student-guide.md) Q1).

Other MCP servers have a public website: a landing page with a one-line pitch, a "connect" button, setup steps for each client, example prompts and a tools reference. The Claude and ChatGPT app directories also ask for a website, a privacy policy URL and a support contact before they list a server. GIU MCP needs the same before the student launch.

## Users

- **GIU students**, most of them on a phone, deciding whether to connect and then connecting for the first time.
- **Students who already use it**, looking for prompts, the tools list, or help when something fails.
- **Reviewers:** the AI app directories, the university, or anyone checking the project before trusting it.

## User stories

1. As a student who got a link from a friend, I open the website on my phone and understand in one sentence what GIU MCP does. I see it working in a short demo: my assistant reads a lecture file from the CMS and answers.
2. As a student, I copy the server address with one tap and see which apps it works with.
3. As a Claude user, I follow the steps for my app (web, desktop or mobile), with screenshots, and reach a working "list my courses" answer.
4. As a VS Code or Cursor user, I press a one-click install button and the server is added to my editor. As a Claude Code user, I copy one command.
5. As a ChatGPT user, I read whether and how my plan can add the server.
6. As a student before an exam, I copy a ready-made prompt, for example "Make me a revision sheet for CSEN 401 from all lecture slides", and paste it into my assistant.
7. As a student, I look up which tools exist, what each one reads, and which ones need grade access.
8. As a student, before typing my password, I read the privacy page: what is stored, for how long, what goes to my AI provider, and how to delete my data.
9. As a student whose sign-in failed, or whose assistant says a file is "still processing", I find the answer in the FAQ.
10. As a student, I see clearly that this is an independent student project, not a GIU service.
11. As the owner, I submit the server to an AI app directory and give its website, privacy policy URL and support contact.

## Requirements

| # | Requirement |
|---|---|
| R1 | A public static website, in English, separate from the MCP server, on the root of the product domain. The MCP server moves to the `mcp.` subdomain ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md)) |
| R2 | **Landing page:** a one-sentence pitch; one animated demo of a real tool flow (the student asks, `list_files` and `read_file` run, the answer appears); the server address with a copy button; the supported apps, each linking to its guide; the "not affiliated with GIU" line |
| R3 | **Get started:** one guide per client: Claude (web, desktop, mobile), ChatGPT, VS Code, Cursor and Claude Code. Each guide covers adding the server, signing in, the grade-access box, a first prompt, and disconnecting. VS Code and Cursor have one-click install links; Claude Code has a copyable command. Claude, ChatGPT and Gemini also have a phone-only flow through the phone's browser ([T071](../tasks/T071-student-guide.md)) |
| R4 | **Example prompts:** a gallery grouped by task (revision, deadlines, summaries, schedule and attendance, grades), each with a copy button ([T106](../tasks/T106-example-prompts-and-faq.md)) |
| R5 | **Tools reference:** every MCP tool with its name, what it reads, its parameters and whether it needs grade access. It is generated from the server's own tool list at build time, so it can't drift from the code ([T105](../tasks/T105-generated-tools-reference.md)) |
| R6 | **Privacy page:** everything [P08](P08-privacy-and-trust.md) R3, R4 and R9 require, at a stable URL that the login page links ([T070](../tasks/T070-privacy-and-risk-page.md)). It keeps the anchors the server links to (for example `#password`) |
| R7 | **Terms of use:** a short page: independent student project, provided as is, never changes anything in the student's CMS or portal account (read-only towards GIU), can stop at any time, and the student follows GIU's rules ([T070](../tasks/T070-privacy-and-risk-page.md)) |
| R8 | **FAQ and troubleshooting:** approving tool calls ("Always allow"), "still processing", sign-in failures and the attempt limits, disconnecting and "disconnect all devices", turning grade access on or off ([T106](../tasks/T106-example-prompts-and-faq.md)) |
| R9 | **Support contact:** one contact channel shown in the footer, the privacy page and the FAQ ([T070](../tasks/T070-privacy-and-risk-page.md) Q2) |
| R10 | The site meets what the Claude and ChatGPT app directories ask of a listed server: a public website, a privacy policy URL, a support contact and the operator's name |
| R11 | No trackers, third-party scripts, fonts or CDNs. Every asset is self-hosted ([P08](P08-privacy-and-trust.md) R10, [design-system](../engineering/design-system.md#website)) |
| R12 | WCAG 2.2 AA, mobile-first, usable with JavaScript off (the demo then shows its final frame), and every animation respects `prefers-reduced-motion` |
| R13 | A performance budget on mobile: Lighthouse performance and accessibility at least 90, LCP under 2.5 s, CLS under 0.1, and a JavaScript budget on the landing page ([design-system](../engineering/design-system.md#website)) |
| R14 | The server's own pages link to the website: the footer and the privacy links on the login and disconnect pages, and the server's `/privacy` redirects to the website's privacy page ([T107](../tasks/T107-server-links-to-website.md)) |
| R15 | The server address appears in one place in the site's source, so moving to the custom domain changes one value ([T108](../tasks/T108-website-custom-domain.md)) |

## Non-goals

- Arabic pages. The website is English only (owner, 2026-12-21). The server's login, consent and disconnect pages are English only too since [T132](../tasks/T132-sign-in-page-redesign.md) ([design-system](../engineering/design-system.md#language)).
- Accounts, sign-in or any backend on the website. Students sign in only on the server's consent page.
- Browsing CMS content on the website. The AI client stays the interface ([P01](P01-product-overview.md#non-goals)).
- Analytics or tracking scripts.
- A status page. Possibly later.
- Submitting to the app directories. The site only makes it possible.

## Acceptance criteria

- [ ] The landing, get-started, prompts, tools, privacy, terms and FAQ pages are live on the website (stories 1–10).
- [ ] A student who has never used connectors follows one guide to a working `list_courses` call (story 3).
- [ ] The tools reference lists exactly the tools the server registers, and a test fails when they differ (R5).
- [ ] The login page's privacy link and the server's `/privacy` lead to the website's privacy page (R6, R14).
- [ ] The privacy page covers every stored item in [P08](P08-privacy-and-trust.md) and every [data-model](../engineering/data-model.md) table (R6).
- [ ] No request to a third-party host when loading any page (R11).
- [ ] The landing page meets the performance budget and passes an accessibility check, with and without reduced motion (R12, R13).
- [ ] The website is on `giu.unimcp.online` (the bare `unimcp.online` redirecting to it) and the server on `connect.giu.unimcp.online` before the beta launch (R1; owner, 2026-12-22).

## Open questions

| Question | Owner / when to decide |
|---|---|
| Operator name, contact channel and legal review of the privacy page | Owner, before M13 ([T070](../tasks/T070-privacy-and-risk-page.md) Q1–Q3) |
| Domain name | Owner, before M13 ends ([T068](../tasks/T068-domain-and-https.md) Q1) |

### Decided (2026-12-21)

| Question | Decision |
|---|---|
| Where the student guide and the privacy page live | On the public website ([T071](../tasks/T071-student-guide.md) Q1) |
| Hosting | A separate static site on Azure Static Web Apps (Free), on `giu.unimcp.online`; the server on `connect.giu.unimcp.online` ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md)) |
| Framework | Astro with Starlight for the docs pages and a custom Astro landing page ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md)) |
| Language | English only |
| Visual goal | High-end, professional, with animation; references apple.com and the Dribbble shot "Ledgerline — B2B Finance Website Design" ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#design-and-motion)) |
| Order | Plan first, deploy after |
| Code location | `site/` in this repository ([T103](../tasks/T103-website-scaffold-and-deploy.md) Q1) |
| Deploy | Automatically on merge to `main`, with no approval step; pull requests get previews ([T103](../tasks/T103-website-scaffold-and-deploy.md) Q2), except Dependabot's ([T146](../tasks/T146-website-deploys-and-previews.md)) |
| Analytics | None for now ([T104](../tasks/T104-landing-page-and-site-design.md) Q1) |
| Demo content | Made up and scripted in code, no real student data ([T104](../tasks/T104-landing-page-and-site-design.md) Q2) |
| Visual direction | The owner confirms it from a first concept on a preview URL, before the full build ([T104](../tasks/T104-landing-page-and-site-design.md) Q3) |
| Guide screenshots | The owner's account, with course data made up or blurred ([T071](../tasks/T071-student-guide.md) Q2) |

## Related

- TDRs: [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) (hosting, framework, domains, design and motion), [D15](../tdr/D15-azure-container-apps-hosting.md) (server hosting), [D02](../tdr/D02-hosted-remote-mcp-as-production.md) (hosted server)
- PRDs: [P07](P07-student-login-and-onboarding.md) (onboarding), [P08](P08-privacy-and-trust.md) (privacy page content)
- Engineering: [design-system: website](../engineering/design-system.md#website), [operations: website](../engineering/operations.md#website)
- Milestone: M13 (public website), before M8's beta launch
