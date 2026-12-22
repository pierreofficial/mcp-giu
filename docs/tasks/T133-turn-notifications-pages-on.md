---
id: T133
title: Turn the notifications pages on
status: In Progress
milestone: M14
related_prds: [P13, P12]
related_decisions: [D18]
depends_on: [T130]
pr: null
issue: 322
---

# T133: Turn the notifications pages on

**Related:** [P13](../prd/P13-telegram-notifications.md), [P12](../prd/P12-public-website.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Depends on:** [T130](T130-notifications-pages-match-the-bot.md)

## What

Set `NOTIFICATIONS_LIVE` in `site/src/config.ts` to `true`, so the website says Telegram notifications are available instead of "coming soon".

## Why

GIU Alerts (@mcpuni_bot) is live in production. Once the owner has checked that the bot works for him, students should see the feature as available. [T125](T125-notifications-privacy-and-website.md) kept the pages in "coming soon" mode behind this one switch.

## How

1. `NOTIFICATIONS_LIVE = true` in `site/src/config.ts`. The pages already have their live wording ([T125](T125-notifications-privacy-and-website.md), [T130](T130-notifications-pages-match-the-bot.md)):
   - `/notifications/`: no "Coming soon" box; "How to turn it on" uses the present tense.
   - `/faq/`: "Yes, on Telegram."
   - `/get-started/sign-in/`: the box is "ticked when the page opens".
   - `/privacy/`: no "Not switched on yet" note; the notifications data is described as stored now.
   - `/tools/`: the Telegram tools lose their "Coming soon" badge.
   - The landing page: the notifications teaser loses its "coming soon" sticker.
2. Merge only after the owner confirms the bot works for him.

## Acceptance criteria

- [ ] `NOTIFICATIONS_LIVE` is `true`, and no page says notifications are coming soon.
- [ ] `npm run build`, `npm run check` and `npm run check:links` pass in `site/`.

## Notes

- Nothing else changes; turning it back off is the same one-line change.

## Blockers

The owner must confirm that GIU Alerts works for him before this is merged.

## Open questions

None.
