---
id: T133
title: Turn the notifications pages on
status: In Review
milestone: M14
related_prds: [P13, P12]
related_decisions: [D18]
depends_on: [T130]
pr: 323
issue: 322
---

# T133: Turn the notifications pages on

**Related:** [P13](../prd/P13-telegram-notifications.md), [P12](../prd/P12-public-website.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)  
**Depends on:** [T130](T130-notifications-pages-match-the-bot.md)

## What

Set `NOTIFICATIONS_LIVE` in `site/src/config.ts` to `true`, so the website says Telegram notifications are available instead of "coming soon", and give notifications their own place on the landing page.

## Why

GIU Alerts (@mcpuni_bot) is live in production. Once the owner has checked that the bot works for him, students should see the feature as available. The owner also asked for it to be described on the main page, not only on `/notifications/`. [T125](T125-notifications-privacy-and-website.md) kept the pages in "coming soon" mode behind this one switch.

## How

1. `NOTIFICATIONS_LIVE = true` in `site/src/config.ts`. The pages already have their live wording ([T125](T125-notifications-privacy-and-website.md), [T130](T130-notifications-pages-match-the-bot.md)):
   - `/notifications/`: no "Coming soon" box; "How to turn it on" uses the present tense.
   - `/faq/`: "Yes, on Telegram."
   - `/get-started/sign-in/`: the box is "ticked when the page opens".
   - `/privacy/`: no "Not switched on yet" note; the notifications data is described as stored now.
   - `/tools/`: the Telegram tools lose their "Coming soon" badge.
   - The landing page: the notifications teaser's "coming soon" sticker becomes "new · free".
2. The landing page (`site/src/pages/index.astro`):
   - "Things it does" gets a 7th card, "Texts you when something changes": a full-width post-it with a paper-plane doodle, one real GIU Alerts message stuck on it, and a link down to the Telegram section.
   - The Telegram section's phone now plays the whole story: the student sends `/start`, the bot replies with the first lines of its real welcome (`MESSAGES.linked`), then new slides, an attendance warning, an exam seat and a new grade arrive one by one; the typing dots go after the last one. The chips add "Password stopped working".
   - Under the chips: three numbered steps (sign in, the box is already ticked; open GIU Alerts and tap Start, nothing is sent before; send /stop any time), a "Turn on notifications" button to `/notifications/#how-to-turn-it-on`, and the "Every message, and the risk" link.
   - With reduced motion or no JavaScript, everything shows at once with no animation.
3. Merge only after the owner confirms the bot works for him.

## Acceptance criteria

- [x] `NOTIFICATIONS_LIVE` is `true`, and no page says notifications are coming soon.
- [x] The landing page has a notifications card in "Things it does" and a Telegram section with the steps to turn it on and a link to `/notifications/`, using the real bot wording and made-up courses.
- [x] The section's animation is off with `prefers-reduced-motion`, and it fits a phone screen.
- [x] `npm run build`, `npm run check` and `npm run check:links` pass in `site/`.

## Notes

- Turning it back off is the same one-line change; the landing card and steps stay, and the sticker goes back to "coming soon".

## Blockers

The owner must confirm that GIU Alerts works for him before this is merged.

## Open questions

None.
