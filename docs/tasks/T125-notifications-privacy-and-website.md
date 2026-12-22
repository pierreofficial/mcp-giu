---
id: T125
title: Notifications privacy page and website
status: Blocked
milestone: M14
related_prds: [P13, P08, P12]
related_decisions: [D18, D17]
depends_on: [T111]
pr: ""
issue: 281
---

# T125: Notifications privacy page and website

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [P12](../prd/P12-public-website.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [security: notifications key](../engineering/security.md#notifications-key-proposed-d18)  
**Depends on:** [T111](T111-d18-security-review.md)

## What

The privacy page, the website and the sign-in page explain Telegram notifications, what is stored, the risk, and how to turn them off, before the feature is offered ([P13](../prd/P13-telegram-notifications.md) R2, R33).

## Why

Students must understand the risk of the notifications copy before opting in ([P08](../prd/P08-privacy-and-trust.md) R2, R3).

## How

1. Privacy page: add P08 rows D13 to D18 and the risk in plain words.
2. Website: a "Telegram notifications" page with what is checked, message examples, how to link and unlink, and the password-expiry warnings; an FAQ entry.
3. Sign-in page: the risk text next to the "Notify me on Telegram" box ([T115](T115-telegram-link-flow.md)).
4. The bot's `/help` links to the website page.

## Acceptance criteria

- [ ] The privacy page lists every new stored item (review against data-model).
- [ ] The website page and the sign-in text are live before the feature is announced.

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
