---
id: T130
title: Notifications pages match the real messages
status: In Review
milestone: M14
related_prds: [P13, P12, P08]
related_decisions: [D18, D17]
depends_on: [T125]
pr: 321
issue: 318
---

# T130: Notifications pages match the real messages

**Related:** [P13](../prd/P13-telegram-notifications.md), [P12](../prd/P12-public-website.md), [P08](../prd/P08-privacy-and-trust.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Depends on:** [T125](T125-notifications-privacy-and-website.md)

## What

The website's Telegram notifications pages say what GIU Alerts really sends. [T125](T125-notifications-privacy-and-website.md) wrote them before the messages were built in [T117](T117-notifier-service-and-scheduler.md) to [T123](T123-password-expiry-estimate.md). The `/notifications/` page also becomes a showcase in the site's "Sticker notebook" style: an animated GIU Alerts chat, and one icon card per kind of message. The landing page gets a short notifications teaser.

## Why

The owner asked to bring the messages we built to the website, with the same design direction, a demo, animation and icons. Students decide whether to turn notifications on from these pages, so the examples, the timing and what is or isn't in a message must be exact ([P13](../prd/P13-telegram-notifications.md) R2, R33; [P08](../prd/P08-privacy-and-trust.md) R2, R3).

The owner also decided that the **Notify me on Telegram** box on the sign-in page starts **ticked**. The server change is done in another task; the website must say the same.

## How

1. One list of the message kinds (`site/src/data/notifications.ts`): the icon, what triggers it, the real wording from `src/giu_cms_mcp/notify/messages.py` with made-up courses, how often it is checked, and whether it needs grade access.
2. `/notifications/`: an icon card grid built from that list, the animated GIU Alerts chat (each new message arrives after a "typing" bubble), and corrected text. This covers what a message never contains, quiet hours, the summary of many updates, the password and disconnect warnings, "back on" and the bot's commands.
3. The animated chat replays the real welcome message and one message of each main kind. It plays only while on screen, has a Pause button, and with reduced motion shows its last screen without moving (as the other guide illustrations).
4. Ticked by default: the sign-in guide, the notifications page and the FAQ say the box is ticked, that nothing is sent until you open GIU Alerts in Telegram and tap Start, and that you can untick it or send /stop. The privacy page adds that the copy is deleted if Start is never tapped within 30 minutes.
5. New icons in `site/src/components/guide/icons.ts`, in the same 24 px, 2 px stroke style.
6. A short teaser on the landing page links to `/notifications/`.
7. `NOTIFICATIONS_LIVE` stays `false`; [T133](T133-turn-notifications-pages-on.md) turns it on once the owner has checked the bot.

## Acceptance criteria

- [x] Every message kind in `notify/messages.py` that a student can get is on `/notifications/`, with wording that matches the code and made-up course names.
- [x] How often each kind is checked matches `notify/settings.py` and the task docs (T118 to T123).
- [x] The pages say the sign-in box is ticked by default, that nothing is sent before Start, and how to untick it or stop.
- [x] The privacy page still lists every stored item, and keeps "GIU Alerts never asks for your password or a code".
- [x] The animated chat respects reduced motion (last screen, no movement) and works on a phone and in Dark.
- [x] `npm run build`, `npm run check` and `npm run check:links` pass in `site/`.
- [x] Desktop and phone screenshots of the new page are attached to the PR.

## Notes

- Grades: a message says a grade is out and names the item ("new grade: Quiz 3"), never the grade, a percentage, the GPA or the rank ([T121](T121-grade-notifications.md)).
- Messages are plain text with no links; only the bot's `/help` reply links to `/notifications/`.

## Blockers

None.

## Open questions

None. The owner asked for the showcase (demo, animation, icons) and for the box to start ticked.
