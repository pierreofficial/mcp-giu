---
id: T135
title: Website launch QA fixes
status: In Progress
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T133]
pr: null
issue: 333
---

# T135: Website launch QA fixes

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md)  
**Depends on:** [T133](T133-turn-notifications-pages-on.md)

## What

A QA pass of the public website (https://giu.unimcp.online and main) before the public launch, and fixes for what it found. No new features.

## Why

The owner launches the site publicly tomorrow. Students will open it on cheap phones and share it in group chats, where a link without a preview card looks like spam.

## How

1. Checked on the live site and a local build of main:
   - Every internal link and every external link, including the connector address (answers 401 with its OAuth metadata, as it should) and `t.me/mcpuni_bot` (shows "GIU Alerts").
   - Every page at 1280, 768, 412, 375 and 320px wide, light and dark: sideways scrolling, text running out of its box, tap targets.
   - Meta and Open Graph tags, favicon, 404 page, sitemap, `robots.txt`.
   - Lighthouse (the repo's `lighthouserc.cjs`: mobile profile, every page, 3 runs).
   - Leftover "coming soon", TODO or placeholder text, and the "GIU MCP" name.
2. Fixes:
   - Phones: the handwritten note under a guide's title (`.hand-note`) no longer stays on one line, which pushed the sign-in, notifications and VS Code pages wider than a 320–375px screen and the menu button off it. The landing page clips sideways overflow on `main` instead of `body` (a `body` clip moves to the viewport and doesn't stop the page from scrolling, 32px on a computer), its headline shrinks to fit on a 320px phone, and its header logo shrinks so **Get started** stays on screen. "Announcements" in the landing's second card gets a soft hyphen so it doesn't run under the megaphone on a 320px phone.
   - Link previews: a 1200×630 card (`site/public/og.png`) in the sticker-notebook style, with `og:image` and `twitter:image` on every page, and the full Open Graph and Twitter tags on the landing page, which has its own `<head>`.
   - `site/public/robots.txt`, allowing everything and pointing to the sitemap.
   - The Claude Code docs link points to its new address (`code.claude.com/docs/en/overview`) instead of the old one, which redirects.

## Acceptance criteria

- [x] No page scrolls sideways or is wider than the screen at 1280, 768, 412, 375 or 320px, light or dark (Playwright check of every page).
- [x] Every page has `og:image` and `twitter:image`; the landing page has the full Open Graph and Twitter tags (build output).
- [x] `/robots.txt` exists and names the sitemap.
- [x] `npm run build`, `npm run check` and `npm run check:links` pass, and Lighthouse CI's budgets pass on every page.

## Notes

- Not changed on purpose: the "Add GIU" and "Remove GIU" headings and "the GIU link" stay, as [T134](T134-connector-name-giu-mcp.md) decided (the `#add-giu` and `#remove-giu` anchors are linked from other pages). The connector name students type is "GIU MCP" everywhere.
- Small links (the footer, "+ more apps", links inside sentences) pass Lighthouse's tap-target check, so they stay as they are.
- Not tested on a real phone; widths were checked in a desktop browser with phone sizes and touch turned on.

## Blockers

None.

## Open questions

None.
