---
id: T070
title: Privacy, terms and risk pages on the website
status: Done
milestone: M13
related_prds: [P08, P12]
related_decisions: [D04, D17]
depends_on: [T103]
pr: "https://github.com/pierreofficial/mcp-giu/pull/250"
issue: 71
---

# T070: Privacy, terms and risk pages on the website

**Related:** [P08](../prd/P08-privacy-and-trust.md), [P12](../prd/P12-public-website.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [design-system: privacy page](../engineering/design-system.md#privacy-page), [design-system: website](../engineering/design-system.md#website), [data-model: retention summary](../engineering/data-model.md#retention-summary)  
**Depends on:** [T103](T103-website-scaffold-and-deploy.md)

## What

Publish the privacy page and the terms and risk page on the public website ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md)), not on the MCP server:

- `/privacy/`: what is stored and for how long, the stored-hash risk, that content goes to the student's AI provider, the shared file cache and student archive, grades, how to disconnect and delete, the student's rights and a contact;
- `/terms/`: that this is an independent student project not affiliated with or endorsed by GIU, that the university could block it at any time, read-only use, no warranty.

The site's support contact (used by the FAQ, [T106](T106-example-prompts-and-faq.md), and the footer) is decided here (Q2).

Moved to M13 on 2026-12-21: the owner decided that the privacy page and the student guide live on the website ([P12](../prd/P12-public-website.md)).

## Why

- Required before launch ([P08](../prd/P08-privacy-and-trust.md) R3, R4, R9).
- AI app directories (Claude, ChatGPT) ask for a public privacy policy URL and a support contact ([P12](../prd/P12-public-website.md) R10).

## How

1. Write `/privacy/` from [P08](../prd/P08-privacy-and-trust.md) with the headings in [design-system: privacy page](../engineering/design-system.md#privacy-page), in that order. The stored-data table mirrors [data-model](../engineering/data-model.md#retention-summary) and covers every item D1–D12, including the student portal and grades (D12). For grades, say plainly that the "Let my assistant read my grades" box is ticked when the sign-in page opens, that the student can untick it, and that signing in again without it turns access off and deletes cached grades ([T109](T109-tool-annotations-grades-default.md)). Keep a stable anchor on each heading; the login page links `#password` for the encrypted password form ([T107](T107-server-links-to-website.md)).
2. Write `/terms/` from P08 R4 and R6: not affiliated with GIU, the university wasn't asked and could block the service, read-only, provided as is, the student is responsible for their AI provider's terms.
3. Add the operator and contact details decided in Q1 and Q2 to both pages and to the site's configuration, so the footer and the FAQ use the same contact.
4. Show "Last updated" with a date on both pages, from the page's front-matter.
5. Run the legal review decided in Q3 (none for now).
6. Use the website's tokens and components ([design-system: website](../engineering/design-system.md#website)); no animation on these two pages, and no analytics or third-party scripts ([P08](../prd/P08-privacy-and-trust.md) R10).

## Acceptance criteria

- [x] `/privacy/` covers every item in P08 R3 and every stored data item D1–D12, with anchors on each heading, including `#password`.
- [x] `/terms/` covers P08 R4 and the read-only guarantee.
- [x] Both pages name the operator and the contact, and show a last-updated date.
- [ ] The server's pages link to them ([T107](T107-server-links-to-website.md)). Out of scope here: done in T107.
- [x] Both pages work on a phone-sized screen and pass the site's accessibility checks.

## Blockers

- Q1 and Q2 need the owner's answer before the pages can be published.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Who is named as the operator on the privacy page? | Answered (2026-12-21) | Pierre. The service is an unofficial, independent student project, not affiliated with or endorsed by GIU (as the footer says). |
| Q2 | What is the contact channel for privacy, deletion and support requests ([P08](../prd/P08-privacy-and-trust.md#open-questions))? Suggested: a mailbox on the project's domain ([T068](T068-domain-and-https.md)) for privacy and deletion, and GitHub Issues for bugs; the mailbox is also the support contact for app directories. | Answered (2026-12-21) | E-mail pierre.remon.raafat@gmail.com for privacy, data deletion and support (also the app-directory support contact); GitHub Issues on the repository for bugs. Both live in `site/src/config.ts` (`SUPPORT_EMAIL`, `ISSUES_URL`). |
| Q3 | Is a legal review of the privacy page needed, and by whom? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Answered (2026-12-21) | None for now. The pages are published without a legal review, and this is revisited later if needed. |