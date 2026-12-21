---
id: T106
title: Example prompts and FAQ
status: In Review
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T103]
pr: "https://github.com/pierreofficial/mcp-giu/pull/251"
issue: 234
---

# T106: Example prompts and FAQ

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [design-system: login and consent page](../engineering/design-system.md#login-and-consent-page), [design-system: MCP tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions), [security: login page protection](../engineering/security.md#login-page-protection)  
**Depends on:** [T103](T103-website-scaffold-and-deploy.md)

## What

Write two website pages:

- `/prompts/`: example prompts with copy buttons;
- `/faq/`: answers to the questions students will actually hit.

## Why

[P12](../prd/P12-public-website.md) stories 6 and 9, and R4 and R8. Students get more out of the server when they see what to ask. Most support questions will be about approving tool calls, files that are still being read, and sign-in.

## How

1. **Prompts page.** Group the prompts by task:
   - revision: a revision sheet from all lecture slides, practice questions from a lab manual;
   - deadlines: what's due this week across all courses, what changed in an announcement;
   - summaries: summarise a lecture, the latest group-chat messages;
   - schedule and attendance: today's classes, attendance warnings, exam seats;
   - grades: midterm results and the transcript, each marked "needs grade access".
   Each prompt has a copy button (labelled, with an announced "Copied" result) and names the tools it will likely use, linked to the tools page ([T105](T105-generated-tools-reference.md)). Use made-up course codes and names only. Where the server has MCP prompts ([T087](T087-mcp-prompts.md)), list them too, with how to pick them in a client.
2. **FAQ page.** Write each answer from how the server behaves when the page is written, with links to the guides ([T071](T071-student-guide.md)):
   - **"My assistant asks me to approve every tool call."** Every tool is read-only. Explain each client's "Always allow" (or equivalent) option. The server marks every tool read-only with MCP tool annotations (`readOnlyHint`, [T109](T109-tool-annotations-grades-default.md)), so Claude lists them under "Read-only tools", where "Always allow" can be chosen once, and ChatGPT treats them as read actions. Don't say the server approves calls itself: the choice stays with the student in their client.
   - **"It says a file is still processing."** The server reads files in the background. Say what the message means and what to do: wait and ask again, or read the pages already available. Match the wording of `read_file` at the time ([P10](../prd/P10-file-reading-quality.md), [T085](T085-token-budgeted-chunks.md)).
   - **"Sign-in failed" or "Too many attempts."** Use the login page messages and limits from [design-system](../engineering/design-system.md#login-and-consent-page) and [security](../engineering/security.md#login-page-protection). Explain that the server never retries a wrong password, so it can't lock the university account.
   - **"I changed my university password."** The connection stops working; connect again.
   - **"How do I disconnect?"** Remove the connector in the client, or use "Disconnect all devices" on the server for a lost device. Say what is deleted ([P07](../prd/P07-student-login-and-onboarding.md) R11, R15, R16).
   - **"How do I turn grade access on or off?"** Sign in again with or without the "Let my assistant read my grades" box; the latest sign-in decides ([T093](T093-get-midterm-results.md)).
   - **"Is this an official GIU service?"** No. Link the privacy and terms pages.
   - **"Which apps work?"** Link the guides and the results of [T072](T072-client-compatibility-check.md).
   - **"Who do I contact?"** The site's support contact: one value in the site's configuration, filled in by [T070](T070-privacy-and-risk-page.md) (its Q2), so this page doesn't wait for it.
3. Each FAQ answer gets a stable anchor, so the guides and the server can link to it.

## Acceptance criteria

- [x] `/prompts/` has at least three prompts for each group in step 1, each with a working, labelled copy button and links to its tools.
- [x] `/faq/` answers every question in step 2, each with an anchor.
- [x] No real student data, real names or real CMS content on either page.
- [x] The grade prompts are marked "needs grade access" and link to the FAQ answer about it.

## Blockers

None.

## Open questions

None.
