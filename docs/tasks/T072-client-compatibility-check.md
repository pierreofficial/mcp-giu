---
id: T072
title: Client compatibility check
status: Done
milestone: M8
related_prds: [P01, P12]
related_decisions: [D02]
depends_on: [T069]
pr: "https://github.com/pierreofficial/mcp-giu/pull/246"
issue: 73
---

# T072: Client compatibility check

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md)  
**Engineering:** [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** [T069](T069-production-deployment.md)

## What

Check the full flow from the Claude mobile app, and check which other apps work: Claude web and desktop, ChatGPT, VS Code, Cursor, Claude Code and Gemini (app and CLI). The results decide which apps get a guide on the website ([T071](T071-student-guide.md)).

## Why

M8 is done when it works end-to-end from the Claude mobile app; VS Code and Cursor are to be checked ([D02](../tdr/D02-hosted-remote-mcp-as-production.md#open-points)).

## How

1. Add the connector, log in and call each tool from Claude mobile.
2. Repeat in Claude web and desktop, ChatGPT (which plans can add a custom connector or use developer mode), VS Code, Cursor, Claude Code and Gemini (app and CLI). For each app, note the exact menu names, whether it can remember an approval for a tool ("Always allow"), and any problem with the sign-in flow.
3. Record the results in P01 and D02, in the form the guides need: works or not, plan needed, steps.

## Acceptance criteria

- [x] Claude mobile works end-to-end (M8 milestone check). Owner-confirmed (Q2).
- [x] Results for Claude web and desktop, ChatGPT, VS Code, Cursor and Claude Code are recorded, with the steps and plan needed for each app that works. Also Gemini (Q1). Recorded in [P01 supported apps](../prd/P01-product-overview.md#supported-apps) and [D02 evidence](../tdr/D02-hosted-remote-mcp-as-production.md#evidence).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Should Gemini be checked too? | Answered | Yes, the Gemini app (web and mobile) and Gemini CLI. Gemini Code Assist in VS Code reads the Gemini CLI settings, so it is noted with the CLI. (Owner, 2026-12-21) |
| Q2 | Does the owner need a new test round on every app? | Answered | No. The owner had already tested the apps and confirmed that all of them work. "Works" in P01 is that confirmation; plans, menu names and approval options come from each app's official docs and are marked as such. The approval rows are re-checked after T109 ([#243](https://github.com/pierreofficial/mcp-giu/pull/243)) is deployed. (Owner, 2026-12-21) |
| Q3 | Can Free ChatGPT users connect? | Answered | Yes. The owner added the server from the ChatGPT desktop app on a Free account; it worked there and then also appeared and worked in ChatGPT web and mobile. Recorded in [P01](../prd/P01-product-overview.md#supported-apps) and [D02](../tdr/D02-hosted-remote-mcp-as-production.md#evidence); the guides recommend this route ([T071](T071-student-guide.md)). (Owner, 2026-12-21) |
| Q4 | Does the Gemini app work for students in Egypt? | Answered | Yes. The owner added the server once on gemini.google.com from Egypt; it worked there and in the Gemini mobile app. Google's documented US-only limit did not apply; the personal-account and 18+ limits are kept from Google's docs. As with Claude and ChatGPT, adding it once on the web or desktop makes it available on mobile. (Owner, 2026-12-21) |
| Q5 | Can a student with only a phone connect? | Answered | Yes. The owner added the server in Chrome on a phone on claude.ai (**Settings** → **Connectors**) and on chatgpt.com (Free account). Both worked and then appeared in the native apps, so no computer is needed. The official docs call adding from the native mobile apps beta (Claude) or web only (ChatGPT), so the guides use the phone's browser. The phone-only flow is a [T071](T071-student-guide.md) acceptance criterion. Gemini in the phone's browser was not tested. (Owner, 2026-12-21) |
