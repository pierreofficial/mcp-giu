---
id: T072
title: Client compatibility check
status: Ready
milestone: M8
related_prds: [P01, P12]
related_decisions: [D02]
depends_on: [T069]
pr: ""
issue: 73
---

# T072: Client compatibility check

**Related:** [P01](../prd/P01-product-overview.md), [D02](../tdr/D02-hosted-remote-mcp-as-production.md)  
**Engineering:** [operations: launch checklist](../engineering/operations.md#launch-checklist)  
**Depends on:** [T069](T069-production-deployment.md)

## What

Check the full flow from the Claude mobile app, and check which other apps work: Claude web and desktop, ChatGPT, VS Code, Cursor and Claude Code. The results decide which apps get a guide on the website ([T071](T071-student-guide.md)).

## Why

M8 is done when it works end-to-end from the Claude mobile app; VS Code and Cursor are to be checked ([D02](../tdr/D02-hosted-remote-mcp-as-production.md#open-points)).

## How

1. Add the connector, log in and call each tool from Claude mobile.
2. Repeat in Claude web and desktop, ChatGPT (which plans can add a custom connector or use developer mode), VS Code, Cursor and Claude Code. For each app, note the exact menu names, whether it can remember an approval for a tool ("Always allow"), and any problem with the sign-in flow.
3. Record the results in P01 and D02, in the form the guides need: works or not, plan needed, steps.

## Acceptance criteria

- [ ] Claude mobile works end-to-end (M8 milestone check).
- [ ] Results for Claude web and desktop, ChatGPT, VS Code, Cursor and Claude Code are recorded, with the steps and plan needed for each app that works.

## Blockers

None.

## Open questions

None.
