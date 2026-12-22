---
id: T125
title: Notifications privacy page and website
status: Done
milestone: M14
related_prds: [P13, P08, P12]
related_decisions: [D18, D17]
depends_on: [T111]
pr: "https://github.com/pierreofficial/mcp-giu/pull/289"
issue: 281
---

# T125: Notifications privacy page and website

**Related:** [P13](../prd/P13-telegram-notifications.md), [P08](../prd/P08-privacy-and-trust.md), [P12](../prd/P12-public-website.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Engineering:** [security: notifications key](../engineering/security.md#notifications-key-d18)  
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
5. The privacy page, the website page and `/help` say "GIU Alerts never asks for your password or a code" ([F4](../engineering/security-review-T111.md#f4-medium-planned-a-leaked-bot-token-is-worse-than-allows-only-messaging)).
6. The privacy page says Telegram can read the messages, and that an announcement excerpt can contain other people's names ([F13](../engineering/security-review-T111.md#f13-info-telegram-sees-what-the-messages-say)).

## Acceptance criteria

- [x] The privacy page lists every new stored item (review against data-model).
- [x] The website page and the sign-in text are live before the feature is announced.
- [x] The "never asks for your password or a code" line and the Telegram note are on the privacy and website pages (review).

## Notes

- Privacy page: a "When you use Telegram notifications" table (`#notifications-data`) with P08 D13 to D18, and a `## Telegram notifications` section with the risk, what Telegram sees (announcement excerpts that can name other people, exam seats, password warnings), "GIU Alerts never asks for your password or a code", and how to turn it off.
- Website: `/notifications/` (sidebar "Telegram notifications"), an FAQ entry (`/faq/#telegram`) and a line on the Signing in guide (`site/src/content/docs/get-started/sign-in.mdx`). The page has a `messages` illustration of the GIU Alerts chat ([design system](../engineering/design-system.md#guide-illustrations)).
- Not live yet: `NOTIFICATIONS_LIVE` in `site/src/config.ts` is `false`, so the pages say "coming soon", describe the turn-on steps in the future tense and never link to the bot. Set it to `true` at launch; the bot name is `TELEGRAM_BOT` there too.
- Sign-in text: the box's label, risk hint and the re-arm note are the `telegram_*` strings in `web/strings/en.json` and `ar.json`; [T115](T115-telegram-link-flow.md) adds the box and shows them.
- `/help` linking to `/notifications/` is built with the bot commands in [T115](T115-telegram-link-flow.md) and [T117](T117-notifier-service-and-scheduler.md).

## Blockers

None.

## Open questions

None.
