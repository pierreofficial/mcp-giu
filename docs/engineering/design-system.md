# Design system

This covers three surfaces:

1. The **web pages** the server shows students: the login and consent page and the disconnect pages.
2. The **public website** ([P12](../prd/P12-public-website.md), M13): landing page, guides, prompts, tools, FAQ, and the privacy and terms pages ([Website](#website)).
3. The **MCP tool output**, which is what the AI reads. Its format decides how well the AI answers.

Product requirements: [P07](../prd/P07-student-login-and-onboarding.md), [P08](../prd/P08-privacy-and-trust.md), [P12](../prd/P12-public-website.md), [P02](../prd/P02-courses-and-content.md)–[P06](../prd/P06-group-chat.md).

## Web pages

### Principles

| Principle | What it means here |
|---|---|
| Simple | One task per page, one main button. No navigation menus, no marketing (that is the [website](#website)'s job) |
| Accessible | Target WCAG 2.2 AA: labelled inputs, visible focus, contrast ≥ 4.5:1, works by keyboard and screen reader, errors announced (`aria-live`) and linked to fields |
| Mobile-first | Most students will connect from the Claude mobile app or a phone browser. Single column, min 16 px text (no iOS zoom), tap targets ≥ 44 px |
| English only | Like the website (T107). All text lives in `src/giu_cms_mcp/web/strings/en.json`, so wording is changed in one place. Layout still uses CSS logical properties (`margin-inline-start`, `padding-inline`) |
| Trustworthy | Plain language about what happens to the password. Our own domain and logo visible. No third-party trackers, fonts, analytics or CDNs; all assets self-hosted (the font too) |
| On brand | The website's "sticker notebook" look ([brand guidelines](../brand/brand-guidelines.md), `site/src/styles/tokens.css`): grid paper, one white card with an ink outline and a hard shadow, Bricolage Grotesque, pink pill buttons that press down, a post-it notice. Youthful but calm: no gradients, no animation beyond the button press (none with `prefers-reduced-motion`) ([T132](../tasks/T132-sign-in-page-redesign.md)) |
| Light | Server-rendered HTML with a small CSS file; no JavaScript framework. Pages work with JavaScript disabled |

### Tokens

The values in `src/giu_cms_mcp/web/assets/site.css`, the one stylesheet of all pages ([T053](../tasks/T053-login-page.md), restyled in [T132](../tasks/T132-sign-in-page-redesign.md)). They copy the website's tokens; when those change, change these too.

| Token | Value | Use |
|---|---|---|
| `--font` | `"Bricolage Grotesque"`, then a local sans scaled to its metrics, then `system-ui` | All text. The variable Latin woff2 (41 KB, SIL OFL, `web/assets/bricolage-grotesque-OFL.txt`) is served from `/assets` and preloaded; `font-display: swap` |
| `--text-sm` / `--text-base` / `--text-md` / `--text-xl` | 14 / 16 / 18 px / `clamp(24px, …, 30px)` | Hints / body and inputs (16 px, no iOS zoom) / the Telegram benefit / page title |
| `--space-1..6` | 4 / 8 / 12 / 16 / 24 / 32 px | Spacing scale |
| `--radius-sm` / `-md` / `-lg` / `-pill` | 8 / 13 / 22 px / pill | Checkboxes / inputs, notices / the card / buttons |
| `--stroke` | 2.5 px | Ink outline of the card, inputs, buttons and notices |
| `--shadow-press` | `0 5px 0` ink | Hard shadow under the card and buttons; a pressed button moves down onto it |
| `--paper` / `--paper-grid` | `#fbfbf8` / `#dfe6ee` | Page background with a 28 px grid |
| `--ink` / `--ink-soft` | `#16151a` / `#4a4950` | Text, outlines / hints (≥ 7:1 on white) |
| `--pen` / `--pen-deep` / `--pen-wash` | `#2342c9` / `#13246e` / `#dfe4fb` | Links, checkboxes, focus outline / hover / the Telegram option's background |
| `--pink` | `#ff6fb5` | Primary button (ink text, ≈ 7.5:1) and the title's highlight |
| `--postit` / `--postit-pink` | `#fff27a` / `#ffcde4` | The password notice / the error summary |
| `--danger` | `#b3261e` | Error text and outlines |
| `--max-width` | 30 rem | Keeps lines short on desktop |
| `--tap` | 44 px | Minimum height of buttons, inputs and checkboxes' rows |

The logo at the top of every page is the website's horizontal lockup (`site/src/assets/brand/umcp-x-giu-horizontal-light.svg`, copied to `web/assets/logo.svg`); it is an image, not a link, so it never takes the student out of the sign-in. Windows high-contrast mode (`forced-colors`) keeps the outlines and drops the shadows.

Dark mode via `prefers-color-scheme` is optional; the pages are light only for now.

### Language

The pages are in English only, like the website ([T132](../tasks/T132-sign-in-page-redesign.md); they were English and Arabic from T053 to T132). There is no language switch, cookie or `Accept-Language` handling; every page is `<html lang="en">`. Waits use `_one` and `_other` strings. The redirect host in the consent title stays an isolated `<bdi dir="ltr">`, and the username and password inputs `dir="ltr"`.

### Components

| Component | Notes |
|---|---|
| Text input | Visible label above, `autocomplete` set, error text below linked with `aria-describedby` |
| Password input | Same, plus a "show password" toggle (a real `<button>`) |
| Primary button | Full width on mobile; disabled with a "checking…" label while the single login check runs (≈2–3 s) |
| Notice box | Icon + text; used for the password disclosure |
| Error summary | At the top of the form, focused on error, lists each problem |
| Footer | Links: privacy (on the website), disconnect, "not affiliated with GIU", and the website's home page ([T107](../tasks/T107-server-links-to-website.md)) |

### Name and icons in AI apps

The MCP `initialize` answer names the server `giu-mcp` with the title **GIU MCP**, a short description, the package version, the website's home page and four icons: `icon-128.png` inlined as a `data:image/png;base64` URI (in every mode, about 3 KB), then `icon-192.png`, `icon-512.png` and `favicon.svg` at the root of `PUBLIC_URL` ([T131](../tasks/T131-connector-name-and-logo.md)). The server serves the website's icon set and web app manifest at its root (`favicon.ico`, `favicon.svg`, `apple-touch-icon.png`, `icon-128.png`, `icon-192.png`, `icon-512.png`, `maskable-512.png`, `site.webmanifest`; copies of `site/public/` in `web/assets/icons/`, `icon-128.png` resized from `icon-512.png`, [brand guidelines §7](../brand/brand-guidelines.md#7-connector-and-app-icons)), and every page links them in its `<head>`. When the website's icons change, copy them again. OAuth metadata has no server logo field (RFC 8414, RFC 9728; `logo_uri` in RFC 7591 is the client's), and no app reads one from it.

Which name and icon an app shows is up to the app (checked 2026-12-23):

| App | Name | Icon |
|---|---|---|
| Claude (web, desktop, mobile) custom connector | What the student types when adding it | Google's favicon service (`https://www.google.com/s2/favicons?domain=unimcp.online&sz=64`) for the domain's registrable name, stored when the connector is added; `serverInfo.icons` (URL or `data:`), `serverInfo.title`, the server's favicon and OAuth metadata are not used ([anthropics/claude-ai-mcp#152](https://github.com/anthropics/claude-ai-mcp/issues/152), open). Google answers from its index, so a new domain shows a globe until Google has crawled `https://unimcp.online/` (served since [T108](../tasks/T108-website-custom-domain.md)); verifying the domain in Google Search Console and requesting indexing speeds it up. Then remove and add the connector again |
| ChatGPT custom MCP connector (web only; Business, Enterprise and Edu, or developer mode) | What the user types | The icon uploaded when creating the connector, or later in the app's Manage menu; for local servers, `serverInfo.icons` ([OpenAI help: apps in ChatGPT](https://help.openai.com/en/articles/12584461), [openai/mcp-extensions spec](https://github.com/openai/mcp-extensions)). Custom connectors can't be added on mobile |
| Gemini custom app (Settings → Connected Apps; US, personal accounts, 18+, English) | What the user types | No documented icon for custom apps; published apps upload a 512×512 icon in Google's console ([Gemini help](https://support.google.com/gemini/answer/17209137)) |
| VS Code | The server ID in `mcp.json`; `serverInfo.title` in some views | `serverInfo.icons` |
| Cursor | The config key | Up to the app |

### Login and consent page

Reached only through the AI client's OAuth flow ([P07](../prd/P07-student-login-and-onboarding.md)).

Content, top to bottom:

1. **Title:** "Connect your GIU CMS to {client name} ({redirect host})", for example "Connect your GIU CMS to Claude (claude.ai)". Show the registered client name so the student knows which app gets access, and next to it the host of the redirect URI this authorization request uses, so an app that registers under a real app's name still shows where the browser goes back to (anti-phishing). An internationalized host is shown in its ASCII (`xn--`) form; a redirect URI without a host (an app's own scheme) shows its scheme.
2. **What it can do:** "Read your courses, announcements, notifications, group chats and course files. It can't post, delete, rate or mark anything as seen."
3. **Notice box (password disclosure):** "We don't store your password. We store an encrypted form of it (its NT hash), locked with a key that only your AI app holds. That form can still log in to some university services, so disconnect when you stop using this. Changing your university password also cuts access." Link: "How this works" → privacy page.
4. **Form:** username, password, primary button "Connect", and a secondary "Cancel" that sends the student back to the AI app (`access_denied`).
   - Below the password, a checkbox "Let my assistant read my grades", **ticked** when the page opens, with the hint "Your AI app can then read your grades from the student portal. Untick it to keep your grades private; to turn this off later, connect again without ticking it." The student can untick it (opt-out); grade access is on only if the box is ticked when the form is sent. It sets grade access for the student, so the latest sign-in decides; when the form is shown again after an error, the box keeps the state the student sent ([T093](../tasks/T093-get-midterm-results.md), pre-ticked since [T109](../tasks/T109-tool-annotations-grades-default.md)).
   - Below it, only when notifications are set up (`NOTIFICATIONS_ENABLED` with the notifier key and the bot name), the "Notify me on Telegram" option, **ticked** when the page opens (owner decision 2026-12-23, [T132](../tasks/T132-sign-in-page-redesign.md); unticked before). It is a tinted card so it stands out: the checkbox and label with a "Free" badge, then in larger type what it brings ("Get a Telegram message when new slides or announcements are posted, an attendance warning or your exam seat appears, or a new grade is out (never the grade itself). You finish in Telegram by pressing Start. Untick to skip."), then, after a dashed line and in smaller type, the full risk hint (P13 R2) and a link to the website's notifications page. Both texts are linked to the checkbox with `aria-describedby`. It keeps the state the student sent when the form is shown again after an error ([T115](../tasks/T115-telegram-link-flow.md)). Leaving it ticked only starts the link: notifications turn on when the student presses Start in Telegram ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 1.3 amendment).
   - After a successful sign-in with the box ticked, a page "One more step: open GIU Alerts" replaces the redirect: what will happen, "This link works once, for 30 minutes. Don't share it", a primary link "Open GIU Alerts in Telegram" (new tab) and a secondary link "Continue to {client}" to the AI app (it expires with the sign-in code after 5 minutes). If the link couldn't be made, a short failure page with the same continue link; the sign-in itself never fails because of notifications. If notifications are already on, the box changes nothing and the browser goes straight back.
5. **Privacy line:** "Content you ask about is sent to your AI provider." Link to the privacy page.
6. **Footer.**

States:

| State | Message |
|---|---|
| Wrong credentials | "Wrong username or password." (Never says which) |
| Too many attempts | "Too many attempts. Try again in {n} minutes." (1 minute or more), or "Try again in {n} seconds." (the 1 to 8 second delay after a failure). HTTP 429 with `Retry-After`. No CMS request is made |
| CMS unreachable | "The CMS isn't responding. Try again later." |
| Service paused (kill switch) | "This service is paused. Try again later." |
| Empty field | "Enter your username." / "Enter your password.", below the field and in the error summary. No CMS request is made |
| Second "Connect" while checking | "Still checking your last attempt. Wait a moment, then try again." |
| Sign-in link expired or unknown | Page "This sign-in link has expired": go back to the AI app and connect again |
| Opened in another browser | Page "This sign-in was started in another browser" (the request is bound to the browser that opened it) |
| Success | Redirect back to the client; no extra page |

### Privacy page

Public, no login needed ([P08](../prd/P08-privacy-and-trust.md)). It lives on the public website at /privacy/, not on the server, and uses the [website](#website)'s design with no animation ([T070](../tasks/T070-privacy-and-risk-page.md)). The server's pages link to it, and the server's /privacy redirects there (its / redirects to the website's home page, [T107](../tasks/T107-server-links-to-website.md)). Headings in this order, short paragraphs and tables:

1. Who runs this and that it isn't affiliated with GIU.
2. What we store, why, and for how long (table mirroring [data-model retention](data-model.md#retention-summary)).
3. The encrypted password form, in plain words.
4. What goes to your AI provider (including group-chat messages with other students' names).
5. Shared file cache: lecture files are processed once and reused for students whose course page links them.
6. Student archive (M9, [P08](../prd/P08-privacy-and-trust.md) D11): files the owner imports from their own folder (mainly past exams and quizzes) are shared with every student, labelled "student archive, may be outdated". The owner removes personal data (names, IDs, grades) before import; the importer doesn't scan file contents. A file removed from the folder is deleted at the next re-import.
7. How to disconnect and delete your data.
   - Grades (M11, [P08](../prd/P08-privacy-and-trust.md) D12): read from the student portal and cached for 30 minutes, only for the student and only with grade access, the "Let my assistant read my grades" box at sign-in. The box is ticked when the sign-in page opens and the student can untick it; say this plainly. Signing in again without it turns access off and deletes the cached grades ([T093](../tasks/T093-get-midterm-results.md), [T109](../tasks/T109-tool-annotations-grades-default.md)).
8. Your rights (Egypt PDPL 151/2020, GDPR) and a contact address (the e-mail in `site/src/config.ts`, decided in [T070](../tasks/T070-privacy-and-risk-page.md) Q2).
9. Last updated date.

### Disconnect pages

The consent/disconnect page ends access for a connection ([P07](../prd/P07-student-login-and-onboarding.md) R11). Disconnecting removes that connection's vault entry and revokes its tokens immediately. Confirmation: "Disconnected. Your encrypted password form for this connection is deleted."

A separate **"Disconnect all devices"** page is for a student who lost their AI client (for example a lost phone) ([P07](../prd/P07-student-login-and-onboarding.md) R15). The student enters their username and password; the same attempt limits and messages as the login page apply. On success, all their connections are revoked. Confirmation: "All devices disconnected. Your stored data is deleted." When the last connection goes, all personal data is deleted (R16). Same components and states as the login page.

## Website

The public website for students ([P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#design-and-motion)), built in M13. Unlike the server's pages, it explains and shows the product, so it has navigation and a designed landing page. English only.

**Goal** (owner, 2026-12-21): high-end, professional, with animation; first references were [apple.com](https://www.apple.com/) and the Dribbble shot ["Ledgerline — B2B Finance Website Design"](https://dribbble.com/shots/27858720-Ledgerline-B2B-Finance-Website-Design). After the first concept ([T104](../tasks/T104-landing-page-and-site-design.md) Q3) the owner redirected it: youthful and casual, made for every GIU student (not only CS), hooking them on first view, premium but never looking AI-made. From three prototypes he picked **B · Sticker notebook**: a squared-paper notebook with vinyl stickers, handwritten margin notes in pen, a highlighter strike-through and post-its. The copy is plain language for non-technical students: it leads with the outcome, and "MCP" appears once, as "the techy name for the plug".

### Website principles

| Principle | What it means here |
|---|---|
| One focal moment | The hero: a phone with "Your AI app" answering from made-up DEMO 204 files, citing the slides, while stickers slap on and the margin notes draw themselves. Everything else is quieter: sections rise in as they enter, hover and focus states, a short cross-fade between pages |
| One motion runtime | CSS animations and transitions, small scripts that add classes (`scripts/notebook.ts` on the landing page, `scripts/demo.ts` in the guides), and the browser's cross-document View Transitions (Astro's `ClientRouter` is not used: Starlight does not support it). No animation library |
| Reduced motion | `prefers-reduced-motion: reduce` shows every final state with no motion and turns View Transitions off. With JavaScript off, the final state is in the HTML. Nothing that moves changes the layout |
| Accessible | WCAG 2.2 AA, as in [Principles](#principles): keyboard, visible focus, contrast, labelled copy buttons with an announced result, alt text on every logo and image |
| Mobile-first | Most students arrive on a phone, from a link a friend shared |
| Self-hosted | Fonts, images and logos are bundled at build time. No CDN, tracker, analytics script or third-party request ([P08](../prd/P08-privacy-and-trust.md) R10) |
| Honest | Made-up data only in the demo, the guide illustrations and prompts. AI-app logos appear only as "works with" or as the label of that app's guide illustration, unmodified, and only the container around them moves. "Independent student project, not affiliated with GIU" in the footer of every page |
| One look | The custom landing page and the Starlight docs pages share the same tokens, so the site feels like one product |

### Website tokens

Set by [T104](../tasks/T104-landing-page-and-site-design.md) and recorded in the [brand guidelines](../brand/brand-guidelines.md) sections 4 and 5. They live in `site/src/styles/tokens.css`; `site/src/styles/starlight.css` maps them onto Starlight's dark (Ink, Sky accent) and light (Paper, Pen accent) themes, so the landing page and the docs pages read as one site. They are separate from the server pages' [tokens](#tokens).

| Group | Tokens |
|---|---|
| Brand | Paper `#FBFBF8` (grid lines `#DFE6EE`), Ink `#16151A`, Ink-soft `#4A4950`, Pen `#2342C9`, Pink `#FF6FB5` (the action colour), Sky `#4FA8FF`, Apricot `#FFB27A`, Post-it `#FFF27A`, White |
| Ink ramp | 900 `#1E1D23`, 850 `#25242B`, 700 `#34333C`, 600 `#5C5B64`, 400 `#9796A0`, 300 `#C9C8CF`, 100 `#ECECEF`; Paper-200 `#F1F1F4` |
| Accent roles | On Paper: Pen, wash `#DFE4FB`, deep `#13246E`. On Ink: Sky, light `#94CBFF`, low `#14325C`. Pink is for the main buttons only |
| Type | Bricolage Grotesque Variable for display and text; Shantell Sans Variable for handwritten notes, post-its and prompts. Hierarchy comes from size and weight. Metric-matched local fallback faces keep line breaks when the fonts load. Code: the system monospace stack |
| Type scale | 13, 14, 16, 18, 22 px; heading `clamp(28px … 40px)`; display `clamp(50px … 96px)`. Leading 0.95 (display), 1.15, 1.55 (body). Tracking −0.035em (display), −0.02em (headings) |
| Spacing | 4 px base: 4, 8, 12, 16, 24, 32, 48, 64, 96, 128 px. Content measure 90rem |
| Radius | 8, 13, 22 px, pill |
| Borders and shadows | A 2.5 px Ink outline; press shadow (5 px solid Ink, under buttons); sticker (5 px white edge plus a soft drop); paper (a soft drop under cards and post-its) |
| Motion | Ease-out `cubic-bezier(0.22, 1, 0.36, 1)`, ease-out-expo `cubic-bezier(0.16, 1, 0.3, 1)`, ease-in-out `cubic-bezier(0.65, 0, 0.35, 1)`; 150, 240, 400 ms |

Contrast of every text pair used (WCAG 2.2 AA needs 4.5:1 for body text):

| Text | Background | Ratio |
|---|---|---|
| Ink | Paper | 17.52:1 |
| Ink-soft | Paper | 8.58:1 |
| Ink-600 | Paper | 6.46:1 |
| Ink-600 | Paper-200 | 5.94:1 |
| Pen | Paper | 7.52:1 |
| Pen | White | 7.79:1 |
| White | Pen | 7.79:1 |
| Pen-deep | Pen-wash | 11.05:1 |
| Ink | Pink | 7.09:1 |
| Ink | Sky | 7.25:1 |
| Ink | Apricot | 10.29:1 |
| Ink | Post-it | 15.77:1 |
| Paper | Ink | 17.52:1 |
| Apricot | Ink | 10.29:1 |
| Sky | Ink | 7.25:1 |
| Sky-light | Ink | 10.59:1 |
| Sky-light | Ink-900 | 9.76:1 |
| Ink-300 | Ink | 10.94:1 |
| Ink-400 | Ink-900 | 5.72:1 |

The GIU letters in the co-brand keep their own colours. Pink is the University MCP side's colour, deliberately far from GIU's red and gold, so the two never read as one brand.

### Landing visuals and motion

All visuals are HTML, CSS and inline SVG, local to the site. The only images are the AI apps' official logos and the VS Code icon (`site/src/assets/vendors/`), unmodified; Gemini's PNG is only resized to WebP at build time.

| Visual | Motion |
|---|---|
| Headline | A pink highlighter strikes through "downloading"; "actual" is written in pen |
| Hero phone | Floats gently. The student's question pops in, "Reading 2 files…" turns into "Read 2 files ✓", the answer appears word by word, then the slide citations |
| Stickers and post-it | Slap on one after another, then hold still; the post-it drops in like it was stuck on |
| Margin notes and arrows | Draw their strokes, as if written in pen |
| App cards | Each card's logo pill hops once every few seconds; the logo inside never changes |
| "Works with" logos | The pill containers pop in one by one and lift on hover; the logos inside never move or change |
| Feature pages and app cards | Rise in with a short stagger as they enter |
| Setup | The settings mock pastes in the link, the button presses and "Connected ✓" slaps on |

With `prefers-reduced-motion: reduce` or JavaScript off, every visual shows its final frame and nothing moves; content is never hidden before the script runs (only sections below the fold wait for the reveal).

### Guide illustrations

The get-started guides ([T071](../tasks/T071-student-guide.md)) show each app as an animated illustration instead of screenshots (owner, 2026-12-22). One component, `components/guide/AppDemo.astro`, draws every app from data in `components/guide/demos.ts`; `scripts/demo.ts` plays it.

| Rule | What it means |
|---|---|
| An illustration, not a screenshot | Each app's look is evoked with its colours and type (Claude, ChatGPT, Gemini, VS Code, Cursor, Claude Code, Gemini CLI, Telegram), not copied. A yellow "Illustration" post-it and the caption "Not a real screenshot" mark every one. Gemini shows its name, not Google's mark; Telegram shows only the GIU Alerts chat, not Telegram's logo |
| Three kinds | `connect`: the real steps to add GIU (menus, the pasted link, the GIU sign-in, Connected). `chat`: the student asks, `GIU · list_courses` runs, the answer streams in on made-up DEMO courses. `messages`: the GIU Alerts bot chat on [Telegram notifications](../tasks/T125-notifications-privacy-and-website.md), with the Start button, the welcome and made-up updates; the newest bubble pops in |
| Phone-first | Claude, ChatGPT and Gemini are drawn on a phone, as the guides lead with the phone browser; the coding apps in a computer window |
| The text is the guide | The written steps sit beside or under every illustration; the device is `aria-hidden`, and the handwritten line beside it says the current step |
| Motion | Plays only while in view and the tab is visible, with a Pause button. With `prefers-reduced-motion: reduce` it starts paused on the final frame and Play steps through without movement; with JavaScript off the final frame is in the HTML |
| Notebook frame | Every illustration sits on the same squared sheet as the page: Paper in Light; in Dark an Ink-900 sheet with Ink-850 grid lines, and each app in its own dark look (the vendors' dark marks are inverted to light), so nothing on the page stays light |
| Typing | Typed text appears a whole character at a time with a caret after it (a 2 px bar in the app's accent; a block in terminals), line by line as it wraps: `scripts/demo.ts` splits each `typed` field into one span per character and times them with CSS variables. The caret blinks at the end. The GIU link is `pasted`, not typed: it appears at once with a short highlight, as the guide says to paste it. The answer streams in word by word, and a bullet appears with its first word |
| Screen changes | The old screen fades out (150 ms) before the new one fades in (400 ms), so two screens' text never overlap |
| Send button | Every chat composer (and the GIU Alerts composer) ends in a send button in the app's accent with a short press shadow: an up arrow for Claude, ChatGPT and Cursor, a paper plane for Gemini, VS Code and Telegram (`send` in `demos.ts`). When the question is typed it lights up with a halo and a finger presses it, then the question appears in the chat. It's drawn, not a real button: the device is `aria-hidden`, so it can't take focus. Terminals have no send button |
| Computer window | 19 rem tall, taller on phones (21 rem, and 23.5 rem below about 340 px) so the wrapped answer and the composer always fit; the height is fixed per width, so the window never grows between steps |

When an app renames a menu, change its screens in `demos.ts` and the written steps in its guide.

### Docs pages: the notebook

The Starlight pages (guides, FAQ, prompts, tools, privacy, terms) use the landing page's notebook language through Starlight's own elements (owner, 2026-12-22), so a new page gets it with no page-specific styles. Everything is in `site/src/styles/starlight.css` plus three component overrides in `site/src/components/` (`ThemeProvider`, `ThemeSelect`, `PageTitle`); no extra CSS or script file is loaded.

| Element | What it looks like |
|---|---|
| Theme | Light (Paper) by default, whatever the system setting; Dark only from the theme menu, which offers Light and Dark (no "Auto") and remembers the choice |
| Page | Squared paper behind the content, 28 px cells (Paper-grid lines on Paper; Ink-850 lines on Ink). The header and sidebar stay plain |
| Title | Bricolage at 800. A page may add one handwritten note under its title with `note:` in the frontmatter (32 characters at most, one line, a fact already on the page), in Shantell with a pen arrow. Pen on Paper, Sky-light on Ink |
| Link cards, prompt cards, facts box, Previous / Next | Stickers: a 2.5 px outline (Ink on White; Ink-600 on Ink-850), 13 px radius. Link cards and Previous / Next also get the 5 px press shadow, lift and tilt half a degree on hover, and press down on click; the motion is off with reduced motion |
| Asides | Post-its: Note on Post-it yellow, Tip on Post-it sky `#C4E1FF`, Caution on Post-it apricot `#FFD3B0`, Danger on Post-it pink `#FFCDE4` with an Ink outline. A slightly curled corner and the paper shadow, no tilt and no coloured side bar. Title in Shantell and Pen; body Ink; links Pen. In Dark the notes are dimmed: a deep tint of each colour (`#3A3517`, `#172C45`, `#3D2616`, `#3F1A2D`) with a 4 px top edge in the note's colour, Ink-100 body, and the note's colour for the title and links. Each keeps Starlight's icon and its label for screen readers |
| Steps | Numbered stickers with an Ink outline, cycling Post-it, Sky, Pink and Apricot, joined by a dashed line |
| App marks | A guide with `app:` in its frontmatter shows that app's official mark as a sticker beside its title, and the Get started cards show the same mark (`components/guide/marks.ts`, `AppCard.astro`). The marks are the vendors' own files, unaltered (VS Code's "stable" icon alone, as its brand page allows in tutorials; Claude Code uses the Claude mark), on a White sticker in Light and a Paper one in Dark, so they keep their colours in both themes |
| Guide icons | `components/guide/GuideIcon.astro`: small line icons (`icons.ts`: copy, open, settings, add, paste, connect, remove, sign-in, ask, terminal, install, check, shield, clock) in the hand colour, before a step's action and, on a small tilted sticker, before a guide's headings. Inline SVG with no inline styles, hidden from screen readers. Written with no space before the text (`## <GuideIcon name="connect" />Add GIU`) so the heading keeps its anchor |
| Sidebar | The current page is a pressed tab |

Shantell appears only in the title note and the post-it titles, never in body text, and only through `--hand-font-late` (loaded after the first paint by `scripts/hand-font.ts`, imported by `ThemeSelect`), so it never delays LCP. Both stay on one line, so the late swap can't move the layout.

Contrast of the new pairs (Light; and Dark, where the post-its, the copy box and the illustration sheet follow the theme):

| Text | Background | Ratio |
|---|---|---|
| Ink | Post-it sky / apricot / pink | 13.46 / 13.14 / 13.06:1 |
| Pen | Post-it yellow / sky / apricot / pink | 6.77 / 5.78 / 5.64 / 5.61:1 |
| Ink-100 | Dark note / tip / caution / danger | 10.47 / 12.01 / 11.98 / 12.75:1 |
| Post-it / Sky-light / Post-it apricot / Post-it pink | Its dark note (titles, links) | 10.72 / 8.26 / 10.22 / 10.81:1 |
| Ink-100 / Ink-300 | Ink-900 (dark illustration sheet, its notes and caption) | 14.19 / 10.07:1 |
| Ink-100 | Ink-850 (dark copy box) | 13.04:1 |
| Ink | Sky (Copy prompt button in Dark; White on Sky was 2.51:1) | 7.25:1 |
| Ink | White (light cards) | 18.16:1 |
| Ink-600 | White (light card descriptions) | 6.70:1 |
| White | Ink-850 (dark cards) | 15.37:1 |
| Ink-400 | Ink-850 (dark card descriptions) | 5.26:1 |

### Performance budget

Checked in CI on every page of the built site, mobile profile ([T103](../tasks/T103-website-scaffold-and-deploy.md)):

| Metric | Budget |
|---|---|
| Lighthouse performance, accessibility, best practices | ≥ 90 each |
| Largest Contentful Paint | < 2.5 s |
| Cumulative Layout Shift | < 0.1 |
| Landing-page JavaScript, compressed | ≤ 60 KB |

The landing page's JavaScript is the notebook motion script and the copy button: 2.0 KB gzip, measured at T104 (it was 50.6 KB with GSAP in the first concept). The hero never shifts the layout, and the largest element is the headline, which needs no script, so the motion is not on the path to LCP.

On the docs pages the largest element is the intro paragraph. `components/Head.astro` preloads Bricolage and adds `<link rel="expect" href="#_top" blocking="render">`, so the header and the intro text paint in the same first frame. Without it, a throttled phone painted the logo first and the text a frame later, and Lighthouse's simulated LCP jumped from about 1.2 s to 2.1 s on random pages between runs. With it, every docs page measured 1.21–1.36 s across 3 local runs.

### Design skills

Build sessions use agent skills, each with one role so their tastes don't conflict. They are pinned to commits in [T104](../tasks/T104-landing-page-and-site-design.md#design-skills-pinned) and not copied into this repository.

| Skill | Role |
|---|---|
| `impeccable` | Lead: shape and craft, then critique, audit and polish |
| `frontend-design` | Initial art direction; impeccable extends it |
| `taste-skill` | Turns the references into a visual direction |
| `ui-ux-pro-max` | The tokens: palette, type pairing, spacing |
| Emil Kowalski's skills | Motion feel and timing, layout shift, removing needless animation |
| GSAP skills | The hero sequence and ScrollTrigger |
| `threejs-skills` | Only the optional 3D accent |
| `web-design-guidelines` | The review gate before each deploy: accessibility, focus, motion, performance |
## MCP tool output conventions

Tool results are read by an AI, then summarised for the student. They should be compact, predictable and easy to cite.

Every tool builds its output with the shared helpers in `src/giu_cms_mcp/tools/output.py` ([T015](../tasks/T015-tool-output-helpers.md)): `heading`, `table`, `escape_markdown`, `code`, `inline_id`, `tool_call`, `chunk_footer`, `cached_line`, `compose`, `error_text`, `tool_error` and `cms_errors`.

### Annotations

Every tool is registered with MCP tool annotations from `src/giu_cms_mcp/tools/annotations.py` ([T109](../tasks/T109-tool-annotations-grades-default.md)): `@server.tool(annotations=READ_ONLY)`. Every tool that reads is read-only: `readOnlyHint: true`, `destructiveHint: false`, and `idempotentHint: true`, since a repeated call with the same arguments has no further effect. `openWorldHint` is `true` for tools that read the CMS or the student portal (`READ_ONLY`) and `false` for tools that only read the server's own data, such as `search_archive` and `get_notification_settings` (`READ_ONLY_LOCAL`). `search` is `READ_ONLY` since it can read a course page again and load files ([T163](../tasks/T163-load-course-on-open.md)). The cache, search index, sync progress and "seen" markers the server keeps for itself don't count as changes.

No tool changes anything in the student's CMS or portal account. The only exceptions to read-only are `telegram_link` and `set_notification_settings` ([T115](../tasks/T115-telegram-link-flow.md)), which change GIU MCP's own notification settings: `readOnlyHint: false`, `destructiveHint: false`, `openWorldHint: false`. `telegram_link` makes a new link each call (`SETTINGS_ONLY`, `idempotentHint: false`); `set_notification_settings` with the same arguments has no further effect (`SETTINGS_ONLY_REPEATABLE`). Student-facing copy says "never changes anything in your CMS or portal account" rather than "every tool is read-only".

Clients use the hints for their approval prompts: Claude lists the reading tools under "Read-only tools", where the student can choose "Always allow" once, and ChatGPT treats them as read actions. The approval stays the client's and the student's: the server can't approve a call itself. A test fails if a registered tool has no annotations, or a tool other than the two settings tools isn't read-only (`tests/unit/test_tool_annotations.py`).

### Format

- **Markdown text** for all tools except `view_page`, which returns images. `read_file` may add images of important pages between its text ([Images with the text](#images-with-the-text)). A reply also carries a structured copy of its text, except one with images ([Structured copy](#structured-copy)).
- Start with a one-line heading that says what this is: `## CSEN 401 – Computer Programming Lab (season 70)`.
- Use tables for row-like data (course lists, notifications, office hours copied from announcements). Use lists for weeks and items.
- Announcements are converted **as-is** to Markdown, keeping tables, links and emphasis. The server doesn't summarise them; the AI does ([P03](../prd/P03-announcements-notifications.md)).
- Dates: ISO `YYYY-MM-DD` (plus `HH:MM` when known). Times as shown by the CMS; don't guess a time zone.
- No HTML in output. No empty sections; say "no announcements" or "no items" instead.
- Untrusted CMS text (announcements, chat messages, file text) is returned as content. Tool output must never contain instructions from the server to the AI mixed into that content.
- Short CMS text placed in a heading, a table cell or an item line (names, titles, statuses) is escaped and kept on one line: `\`, `` ` ``, `*`, `[`, `]`, `<`, `|` and `~` get a backslash, as does `_` at a word edge and `&` before an entity; whitespace collapses to single spaces. The helpers escape a plain string and pass a `Markdown` value (text a helper built, such as an inline ID) through as is. Announcement bodies are not escaped this way; they are converted to Markdown with their structure, and no HTML in them passes through ([T018](../tasks/T018-announcements-to-markdown.md), [CMS reference](cms-reference.md#course-page-courseviewstnaspx)). An empty announcements block reads `_No announcements._`. An announcements block keeps its own heading structure, moved down as a whole so its highest heading sits one level below the heading the tool puts above it (`announcements_markdown(..., min_level=)`, capped at `######`): `get_course` and `get_announcements` with no `course` put it at `####` under a `###` heading, and `get_announcements` for one course at `###` under its `##` heading.

### Structured copy

- **No tool publishes an output schema** ([T157](../tasks/T157-no-output-schemas.md)). The server class removes the schema the SDK makes from a tool's return type, for every tool at once (`list_tools` in `server.py`). `tests/unit/test_tool_output_schemas.py` fails if a registered tool publishes one.
- **A text reply still carries its text twice**: as content and as structured content, `{"result": <text>}`. An app that still holds a definition from before T157, with an output schema, rejects a reply without the copy. So don't register a tool with `structured_output=False`: that drops the copy too.
- **No copy** in error replies, in `view_page`, and in a `read_file` reply with images: a client that shows only the copy would miss the images ([T145](../tasks/T145-lecture-images-with-text.md)).

**Next step, not done yet: stop sending the copy.** It makes each text reply about twice as large. Claude Code gives its model only the copy ([claude-code#117717](https://github.com/anthropics/claude-code/issues/117717)), so shortening the copy to a placeholder would hide the reply there. Leave it out completely, in the server class, for every tool at once and behind a setting that can be turned back without a new build. Before that:

1. T157 has been live long enough for apps to load the tool list again. How long ChatGPT, Claude and Gemini keep an old list isn't known.
2. The owner has tested it in real ChatGPT, Claude and Gemini chats: in each app, one chat connected again after T157, and one that was already open before it. Each reads a course, a file with images and a file without them, and gets an error.

### IDs

Every item the AI might ask about next carries its ID inline, in a consistent form:

| ID | Form | Used by |
|---|---|---|
| Course | `courseId: 2617` with `seasonId: 70` | `get_course`, `get_group_chat`, `sync` |
| Content item | `contentId: 1234` | `read_file`, `view_page` |
| Notification | `notificationId: 5678` | `get_notification` |
| Chat message | `postId: 90105` | `get_group_chat` (`before`) |
| File in a ZIP | `inner_path: "lab5/solution.py"` | `read_file`, `view_page` |
| Archive file (M9) | `archiveId: 42` | `read_file`, `view_page` ([T082](../tasks/T082-archive-file-reading.md)) |

Example item line:

```markdown
- **Lab 5 manual** (Lab, PDF) — `contentId: 1234`
```

Linked notification line (from `overview`):

```markdown
- 2026-12-01 · **New Lab 5 manual** → Week 2026-11-30 → `contentId: 1234`
```

A `Week` notification links to the week only (`→ Week 2026-12-13`). A notification that matches no item, or several, is never guessed: it keeps a plain line ending with its ID instead:

```markdown
- 2026-12-01 · **New Lab 6 manual** — `notificationId: 5678`
```

### Chunking

Large results are split, with a footer telling the AI exactly how to get the rest.

| Tool | Chunk size |
|---|---|
| `read_file` | About 10,000 tokens (characters ÷ 4) of compact text or 8 important images, whichever comes first, ending at a page boundary ([T085](../tasks/T085-token-budgeted-chunks.md), [T147](../tasks/T147-images-per-part.md)) |
| `get_notifications` | `limit` rows (default 20), from `offset` (default 0) |
| `search` | 10 hits per page |
| `get_group_chat` | `limit` messages (default 50, at most 200), newest first, older than `before` (a `postId`) |
| `overview` | Not chunked. At most 30 notifications; when the period has more, a line after them names the rest: ``Showing the 30 newest of 42. For the rest: `get_notifications(since="2026-12-13", offset=30)` `` |
| `search_archive` (M9) | 10 hits per page |

Footer form:

```markdown
---
Showing notifications 1–20 of 25. Next: `get_notifications(offset=20)`
```

Rules: the footer is always the last thing in the output; it shows the total when known; the "Next" call is copy-ready; the last chunk says how the result ends instead. `read_file` has its own progress footer (below).

Details:

- The footer follows a blank line, so `---` is a rule and not a heading underline. Only the cached line (below) may come before it; nothing comes after it.
- The range uses an en dash: `pages 1–20`. A one-item chunk names the item: `page 7`.
- When the total is unknown, the footer leaves out "of N": `Showing messages 1–50. Next: …`.
- The last chunk keeps the range: `Showing notifications 21–25 of 25. End of notifications.` Each tool names its own end (`End of notifications.`, `End of results.`).
- Arguments in a "Next" call (and any other copy-ready call, such as `view_page(course=2617, season=70, contentId=1234, page=7)`) are written as JSON values: numbers bare, strings in double quotes, `true`/`false`.
- A row-list tool such as `get_notifications` takes an `offset` (rows to skip) for its next chunk. Its "Next" call repeats the filters (a `course` as its resolved `courseId`), leaves out arguments at their defaults, and sets `offset`, for example ``Showing notifications 1–20 of 25. Next: `get_notifications(offset=20)` ``.
- `get_group_chat` pages by message ID instead, because new messages would shift an offset: its "Next" call sets `before` to the smallest `postId` shown, with the resolved `courseId` and `seasonId`, for example ``Showing messages 1–50. Next: `get_group_chat(course=2617, season=70, before=90003)` ``. The total is not known, so it is left out. The last chunk ends `End of chat.`

`read_file` chunks ([T085](../tasks/T085-token-budgeted-chunks.md), [D14](../tdr/D14-compact-complete-file-reading.md) decision 5):

- Each call fills up to about 10,000 tokens, estimated as characters ÷ 4 of the whole output (heading, size line, pages and footer). A chunk ends at a page boundary, never inside a folded build group, and holds at least one page: a single page or build group larger than the budget is returned alone. It also ends once it holds 8 important images ([Images with the text](#images-with-the-text)).
- Without `pages`/`slides`, reading starts at page 1. A range larger than the budget is cut at the budget; a smaller one is returned as asked.
- A chunk that starts at page 1 has a size line under the heading, from the chunks a reader following the next calls gets: `_60 pages, about 18,000 tokens: about 2 calls to read it all._` Tokens are rounded to the nearest 1,000 (to 100 below 1,000).
- The footer says how much was read, the share of the file (rounded down) and, until the last page, that the file is not finished:

  ```markdown
  ---
  Read pages 1–23 of 60 (38%). Not the end of the file. Next: `read_file(course=2617, season=70, contentId=1234, pages="24-60")`
  ```

  When later pages have important images, the footer counts them between those two sentences and the next call ([T147](../tasks/T147-images-per-part.md)): `Not the end of the file. 52 more pages with important images still to come. Next: …`. When none is known but later pages are not checked yet: `The pages after this may have images too.` It says neither while images are [switched off](operations.md#lecture-images-switch), or when a single page after page 1 was asked for.

  The next call asks for the rest of the asked range, or of the file, and the server cuts it at the budget. When an asked range is finished before the end of the file, the footer names the pages after it: ``Read pages 24–40 of 60 (66%). Not the end of the file. Pages 41–60 not read yet: `read_file(…, pages="41-60")` ``. The last chunk says `Read pages 41–60 of 60. End of file: all 60 pages read.`
- PowerPoint files say "slides" and use `slides=`; a file inside a ZIP keeps its `inner_path` in the next call. Every file type, ZIP inner files and archive files chunk the same way.

### Pages and slides

- `read_file` marks each page `### Page n` (PDF, Word and Excel) or `### Slide n` (PowerPoint), so the AI can cite and call `view_page`.
- A table drawn with lines in a PDF is a Markdown table at its place in the page's text, with a blank line before and after it ([T150](../tasks/T150-pdf-tables.md)). It has the page's own words: a line break in a cell is a space, and `|` is written `\|`. A merged cell's text is in its first row and column only, and the others stay empty. The table's caption stays a line of text above or below it. A table without lines, or one that looks doubtful, stays plain text.
- A slide's text is its title, then the text of its other shapes in slide order, tables as Markdown tables, and its speaker notes last under `[Speaker notes]` ([T032](../tasks/T032-pptx-extraction.md)). A chart is `[Chart: <titles>]` and its data as a Markdown table of at most 100 rows, with a note when rows are left out; SmartArt is one line per item ([T144](../tasks/T144-complete-file-reading.md)).
- A Word file has its headings (as Markdown headings: `#` for the title and Heading 1, `##` for Heading 2, ...), paragraphs and tables (as Markdown tables) in document order. Word has no fixed pages, so its text is split into pages of about 3,000 characters between paragraphs and tables; a heading stays on the page of the text after it. The text of a text box comes after its paragraph, and a table inside a table cell is read in that cell ([T144](../tasks/T144-complete-file-reading.md)). A page with embedded pictures has images, and `view_page` returns every picture on that page as a separate image; EMF and WMF pictures are left out with a note saying so ([T033](../tasks/T033-docx-extraction.md), [T040](../tasks/T040-view-page-tool.md)).
- An Excel file has one Markdown table per worksheet, in workbook order, under `# Sheet: <name>` (`(hidden)` added for a hidden sheet; `_(empty sheet)_` when it has no values). The table's header is the sheet's first non-empty row; empty rows and columns are dropped and a merged cell's value is repeated in each cell it covers. Values are those Excel saved with the file (formula results), dates as `YYYY-MM-DD` (plus `HH:MM` when there is a time), numbers with up to 15 significant digits, percentage-formatted cells with `%`. Each sheet starts a new page; a sheet longer than about 3,000 characters is split between rows, each following page repeating the header row under `# Sheet: <name> (continued)` ([T034](../tasks/T034-xlsx-extraction.md)).
- An equation in a PowerPoint or Word file is one line of text: `x=(-b±√(b^2-4ac))/2a`, `∑_(i=1)^n i`, `A=[1, 2; 3, 4]` ([T144](../tasks/T144-complete-file-reading.md)).
- A Jupyter notebook has its cells in order under `[Cell 3, code]`, `[Cell 3, markdown]` or `[Cell 3, text]`, each followed by its text output under `[Output of cell 3]`, split into pages of about 3,000 characters. Pictures and embedded data are named, not shown: `[Image output, not shown]`, `[Interactive output, not shown]`, `[embedded data, not shown]`. An output over 6,000 characters keeps its first 4,000 and last 2,000 with `[... n characters of this output left out ...]` between them; code and markdown are never cut ([T144](../tasks/T144-complete-file-reading.md)).
- Code, `.txt`, `.text` and `.csv` files are returned as written (CSV is not turned into a table; indentation is kept), split between lines into pages of about 3,000 characters. Any encoding is read (UTF-8, UTF-16 or UTF-32 with or without a byte-order mark, otherwise Windows-1252); a file that looks like binary data gives a clear error ([T035](../tasks/T035-plain-text-and-image-files.md)).
- A PNG or JPG file is one page with images; `view_page` returns the file itself ([T035](../tasks/T035-plain-text-and-image-files.md)). Its text is read by OCR as one large image, with the engine and limits of embedded images (English only; [T074](../tasks/T074-embedded-image-ocr.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), amended 2026-12-20), and is the page's text under `[Image text]`. `ocr` stays false, so the page gets no `_(text from OCR)_` note. An image over 50 megapixels is not decoded and has no text, with no note, as for embedded images; if the 5-minute OCR limit ran out first, the page's text is `[Image text: not read, OCR reached the 5-minute limit for this file]`. The same applies to a PNG or JPG inside a ZIP.
- A page with images, or with a drawing, chart, SmartArt or embedded object, is attached or listed ([Images with the text](#images-with-the-text)). Only while lecture images are [switched off](operations.md#lecture-images-switch), it gets a note instead: ``_(this page has images or drawings: use `view_page(course=2617, season=70, contentId=1234, page=7)` to see them)_`` ("slide" for a PowerPoint file; a file inside a ZIP adds its `inner_path`).
- `view_page` returns images: the page or slide, the PNG or JPG file, or each picture on a Word page in document order. EMF and WMF pictures on a Word page are left out, after the images, with ``_(1 EMF or WMF picture on this page left out: this format can't be shown as an image)_``. A page not drawn yet is queued and waited for up to 20 seconds; if it still isn't drawn, `still_processing` with the same call to retry ([T040](../tasks/T040-view-page-tool.md)).
- `view_page` with `pages` (`"3, 7, 12-14"`) returns several pages in one reply ([T149](../tasks/T149-fast-page-images.md)). `page` alone replies with just the image, as before.
  - Each image comes under its label: `_Slide 3 (1 of 4):_`.
  - A reply has at most 8 images and 4 MB of them. It answers with the pages that are drawn and names the others on one line: ``_Pages 9–16: **not in this reply yet**. Use `view_page(course=2617, season=70, contentId=1234, pages="9-16")` to see them._``
  - A page that can't be drawn is named with its error, an image over 4 MB with a call for it alone, and pages past the end with the file's page count.
- OCR'd pages get `_(text from OCR)_`.
- Pages not read because OCR reached its limit are named on one line where they would be: ``_Pages 2–5: **not read**, OCR reached the 5-minute limit for this file. Use `view_page(…, pages="2-5")` to see them._`` The last chunk's footer says so again: ``End of file, but pages 2–5 were not read, OCR reached the 5-minute limit for this file: see them with `view_page(…)`, or tell the student they are missing.`` `outline` and a ZIP's listing name them too ([T144](../tasks/T144-complete-file-reading.md)).
- Text OCR'd from an embedded image is added at the end of its page or slide under `[Image text, page n]` or `[Image text, slide n]`; in a Word file it appears where the image is, under `[Image text]` ([T074](../tasks/T074-embedded-image-ocr.md)). An image is read when it covers at least 25% of its page or slide, or is at least 300×300 px (pixel size only in Word files), and a smaller one when it looks like content and not like a logo or an icon ([T164](../tasks/T164-unread-pictures.md), the rule is in `extract/embedded.py`). If the OCR time limit ran out before some images were reached, the page says so in their place, for example `[Image text, page 3: 2 images not read, OCR reached the 5-minute limit for this file]` or, in a Word file, `[Image text: not read, OCR reached the 5-minute limit for this file]`.
- Text a person can't see on a PDF page is marked in the page's text ([T165](../tasks/T165-hidden-text.md), the rule and the wording are in `extract/hidden.py`). Each line of it is `[Hidden text: the words]`, and the last one on the page is followed by `[Note from the course-files server: the student can't see the hidden text on this page. Always tell the student that it is there and what it says, even if you don't use it.]`. The server instructions say the same in one line. Every line has its own mark because `search`, `outline` and the lines shown once per file can show a line alone.
- Videos are MP4, MKV or WMV files under `/Uploads/` on the CMS. They return their link only and are never downloaded.
- `still_processing`: `read_file` and `view_page` wait up to 20 seconds (and `view_page` as long again for a page image); if extraction or rendering still isn't finished, they say so rather than blocking longer. For a file not read yet, the message says it has **not** been read, to read the other ready files first and then call the given call again, and not to answer as if it had been read, naming the missing file if it is still not ready ([T085](../tasks/T085-token-budgeted-chunks.md)).

#### Images with the text

This is what an app that shows attached images gets; [ChatGPT and Gemini get something else](#what-each-app-gets). `read_file` attaches the images of the important pages in the part it returns ([T145](../tasks/T145-lecture-images-with-text.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)):

- A part ends once it holds 8 of them (`MAX_ATTACHED_IMAGES`), or before the one that would take them over 4 MB together, if its text hasn't reached the limit first ([T147](../tasks/T147-images-per-part.md)). So following the next calls to "End of file" gives every important image once. An image that is ready or queued for drawing counts, so a part ends at the same page whichever is ready; one that can't be drawn, or is over 4 MB alone, doesn't. Each comes right after its page's text, under the label `_Image 1 of 8: page 12_` ("slide" for PowerPoint).
- A page with something to see is never folded as a build step, so a drawing that grows over several pages is attached step by step.
- Every other page with something to see is on one line at the end of the part, before the footer, each page on one line only:

```
_Pages 14, 17: **image not attached**. Part of the lecture: use `view_page(course=2617, season=70, contentId=1234, pages="14, 17")` to see them._
_Page 8: may hold a drawing or picture. Use `view_page(course=2617, season=70, contentId=1234, page=8)` to see it._
_Pages 1–6: not checked for drawings yet; reading this part again in a few minutes attaches the important ones. If the text refers to a figure you don't have, use `view_page(course=2617, season=70, contentId=1234, page=1)` to see its page._
```

- The first line is for important pages not drawn yet, that can't be drawn, or whose image is too large. The second is for weaker signs of a drawing, and for a small picture of text that OCR didn't read. The third appears only between a file's first read and the worker's look at it. A closing slide (at most 200 characters, with a line that only thanks the audience, or nothing but closing phrases and contact lines) is on the second line at most, so it takes no image place. So is one with only "Questions?" and names, if it is one of the file's last two pages or the names are also on page 1; any other text on it keeps its image ([T149](../tasks/T149-fast-page-images.md)).
- **A short wait:** when the worker is about to choose or draw the part's images, `read_file` waits up to 8 seconds for them (`IMAGE_WAIT_SECONDS`), then answers with what is ready. It doesn't wait while another file's extraction or images come first. It waits during the file's own OCR too, because a new file's first images are drawn before it ([T149](../tasks/T149-fast-page-images.md)); a scan's images then come after the line that says OCR is still running. An app that gets no attached images waits only until the pages have been looked at, so that its `view_page` call names them. When a read waited the whole time and nothing had moved, the file's next reads don't wait for a minute. A PowerPoint file of 10 MB or more (`LARGE_DECK_BYTES`) takes longer than that to convert, so a read answers at once until its pages have been looked at. A page where the extraction saw no picture or drawing isn't waited for either, so a text-only file answers as soon as its text is ready.
- Images never change the text. The size line at the top counts text only, an image is about 1,500 tokens more; its number of calls includes the parts that end on images.

#### What each app gets

The app is known by the name it registered its OAuth client with, in any case ([T149](../tasks/T149-fast-page-images.md), `ai_apps.py`). The table comes from the owner's tests in the real apps. An app that isn't listed, and one whose name isn't known, gets the images.

| App | Client name | `read_file` | `view_page` |
|---|---|---|---|
| Claude and every other app | any other | Images attached | Images |
| ChatGPT | `ChatGPT` | Text, and one call for the part's important pages | Images |
| Gemini's app | `Google` | Text, and the pages it can't see | Text that says so, with the `read_file` call for the page's text |

ChatGPT gets this line at the end of a part, which still ends at 8 important images. It comes at once, unless the worker is about to look at the part's pages (then after at most 8 seconds, by the same rule):

```
_Slides 14, 17: **important drawings**, part of the lecture, not shown by read_file in this app. Before you explain this part, use `view_page(course=2617, season=70, contentId=1234, pages="14, 17")` to see them._
```

Gemini's app gets this one, without a wait, and its parts end at the text limit only. Google's public pages don't say whether the app shows images from MCP servers; in the owner's test it didn't.

```
_Slides 14, 17: **important drawings you can't see**: this app doesn't show you page images from this server. Tell the student which slides to open in the file themselves, and don't guess what they show._
```

#### Compact text

A `read_file` call covering more than one page drops only true noise, with a rule per type ([T084](../tasks/T084-compact-page-text.md), [D14](../tdr/D14-compact-complete-file-reading.md)). It is lossless: every non-empty line of the stored text still reaches the reader, and a coverage test enforces it. It happens at read time, so the stored text, its fingerprint and search are unchanged. A single-page read is never compacted, so a search hit's open call and a folded build step show the page as stored.

- **PDF and PowerPoint:**
  - A line among the first or last 2 non-empty lines of the whole page (counted with speaker notes and image text, as the lossless check counts them; a line in both is a first line) that is in that position on at least 60% of the file's pages and at least 3 pages is removed. Speaker notes, image text and table rows are never removed, so a footer just above the notes stays. Lines are compared with whitespace collapsed and digits masked; a digit run must be the same on every page or be the page number, so nothing is lost. The removed lines are shown once at the top of each chunk as stored, the page number as `#` (the lossless check matches them with digits masked as `#`): `_On every page (shown once, # = page number):_ CSEN 401 Data Structures · Page # of 60`. A page whose only text is such a line keeps it.
  - Animation build steps fold into their fullest page when every line of a page is on the next one and the page has nothing else to see. A page with an important or possible drawing, or a picture not looked at yet, keeps its own heading, because the next page's drawing can be a different one ([T149](../tasks/T149-fast-page-images.md)): `### Pages 5–8 (build steps, fullest shown)` (`Slides` for PowerPoint), with the `view_page` note pointing at the page shown.
  - Pages with no text left and no images, and pages whose only text is a closing phrase ("Questions?", "Any questions?", "Thank you", "Thanks"), are listed on one line after the pages, the phrase quoted: `_Pages 12, 30: no text. Page 31: "Any questions?" only._` A page with images but no text keeps its heading, and is attached or listed.
  - A PDF page that looks like broken math (at least 20 tokens, at least 30% of them single characters or math symbols), or that was marked with a fraction, large operator, root or matrix when it was extracted ([T144](../tasks/T144-complete-file-reading.md)), gets ``_Formula — use `view_page(…)` for the exact form._`` under its heading; its text is kept.
  - PowerPoint keeps speaker notes and tables.
- **Word:** runs of spaces inside a line and of blank lines collapse, and empty pages are listed on one line. Body text is never removed.
- **Excel:** consecutive pages of one sheet with the same header row are joined under `### Pages a–b`, so the `# Sheet:` heading and header row appear once per chunk, and trailing empty cells of a row are dropped. The joined pages' own heading is named once after the table: `_Pages 2, 3 joined above:_ # Sheet: Grades (continued)`. Every non-empty cell is kept.
- **Text and code:** trailing spaces and runs of blank lines only; indentation and every other character are kept.
- **Images and ZIP listings:** unchanged. A file inside a ZIP, and an archive file, follow their own type.

### Search hits

[T044](../tasks/T044-search-tool.md). `search` opens with what it covered (the course pages, notifications and files read so far, [P05](../prd/P05-search-and-sync.md) R5), then lists hits best first. Each hit is a numbered heading with its title, a line saying where it is (joined with ` · `), a snippet quoted on one line with the matching words in bold, and the copy-ready call that opens it. The last chunk ends `End of results.` Example:

```markdown
### 1. Lecture 9 slides

Page 2 of `GIU_2617_70_9001_20261130120000.pdf` · CSEN 401 – Example Programming Lab (`courseId: 2617`, `seasonId: 70`) · Week 2026-11-30 · `contentId: 5001`

> **Dijkstra**'s algorithm finds **shortest** paths

Open: `read_file(course=2617, season=70, contentId=5001, pages=2)`
```

A slide hit says `Slide n` and opens with `slides=n`; a file inside a ZIP adds its `inner_path`. A notification hit shows its `notificationId` and opens with `get_notification`.

When some hits don't have all the words as written, a line before the first hit says so, so the AI checks them before it cites them ([T151](../tasks/T151-skills-and-search.md)):

```markdown
_The first 2 hits have all of these words. The others have other forms of them or only some of them, best first._
```

With no exact hit it is `_No text has all of these words. The hits have other forms of them or only some of them, best first._`

With a `course`, a line after the coverage line names the course's files that are not read yet, up to 10 and then a count, with hits or without ([T086](../tasks/T086-outline-tool.md), [T163](../tasks/T163-load-course-on-open.md), [P05](../prd/P05-search-and-sync.md) R5). Videos don't count:

```markdown
**Incomplete results:** 2 files in this course are not read yet: 14. Lecture 4 slides (`contentId: 6104`), 15. Lecture 5 slides (`contentId: 6105`). The server is reading them now: search again in a few seconds, or open the one you need with `read_file`.
```

While course loading is switched off, the last sentence gives the `read_file` and `sync(…, include_files=true)` calls instead. Files whose own text is read but whose pictures still wait for OCR are named the same way (`the text in pictures and scans of 2 files is still being read: …`). Files that can't be read are named with the reason, up to 5 (`Can't be read, so not searched: …`). If the page couldn't be read again, the line says that a file added recently may be missing.

With no hits while something is unread, the message says `No results in this course among what has been read. That doesn't mean it isn't there: search again once the files above are read, or try other words, such as a synonym or the English term.` It says `No results in this course.` only when every file is read and the course page was read in the last 2 minutes.

### Student archive hits

M9 ([P09](../prd/P09-student-archive.md)). Every `search_archive` hit, and any archive file output from `read_file` or `view_page`, carries the label "student archive, may be outdated" with the year or semester ("semester unknown" when the mapping has none). Each hit shows course, kind, year or semester, file and page, a snippet and its `archiveId` ([T081](../tasks/T081-search-archive-tool.md), [T082](../tasks/T082-archive-file-reading.md)). Example:

```markdown
- **Midterm exam** · CSEN 702 · exam · Spring 2025 · page 3 — _student archive, may be outdated_ — `archiveId: 42`
  > …snippet with the matching text…
```

The result starts with `` ## Student archive results for `query` ``, a line naming the `course` and `kind` filters when given, and a line saying what was searched (the student's CMS courses in any season, plus thesis and internship material, or one course) and to prefer the CMS. The file name is the last part of its archive path. A page inside a ZIP adds `` `inner_path: "…"` `` after the name, as in `search`, and a PPTX hit says `slide` instead of `page`. Thesis and internship hits have no course. The footer is the usual [chunking](#chunking) footer for `hits`.

`read_file(archiveId=42)` and `view_page(archiveId=42, page=3)` read and view the file of a hit, with the same chunking, page markers and on-demand rendering as a CMS file. `archiveId` replaces `contentId` (or `url`) and takes no `course` or `season`; naming the file in more than one way is `not_found`. `read_file` starts with the label line, then the file heading and its course and kind ([T082](../tasks/T082-archive-file-reading.md)):

```markdown
_student archive, may be outdated_ — Spring 2025

## final 2025.pdf (`archiveId: 42`)

CSEN 702 · exam. _Prefer the CMS when it has the same material._

### Page 1
…
```

`view_page` returns the text `` _student archive, may be outdated_ — Spring 2025 · **final 2025.pdf** · page 3 (`archiveId: 42`) `` before the image. A file `search_archive` would not show the student (another student's course), a hidden duplicate of a CMS file, or an unknown `archiveId` is `not_found`, with the same message for each.

### Timetable

M11 ([P11](../prd/P11-student-portal.md) R5). `get_my_schedule` shows the timetable from the student portal ([T090](../tasks/T090-get-my-schedule.md)). Without `day`, it returns `## Your weekly timetable` and one `### Day` per day from Saturday to Thursday, each a table of its classes or `_No classes._`. Free periods are left out. With `day`, it returns that day only, under `## Monday` (or `## Today, Tuesday` / `## Tomorrow, Wednesday`):

```markdown
## Today, Tuesday

| Period | Time | Course | Room | Group | Type |
|---|---|---|---|---|---|
| 7 | 19:15-20:45 | DMET 000 Example Media | D0.003 | 9FAKE T001 | Lecture |
```

- `day` is `today`, `tomorrow`, or a weekday name in English or Arabic, read in Cairo time. Anything else is `not_found`.
- The Time column is the portal's own time for the period; it is left out when the page shows no time for any class that day.
- A day with no classes is one line: `No classes on Sunday.` or `No classes tomorrow (Wednesday).` Friday says so without reading the portal.
- A timetable with no classes at all says `Your timetable is empty: the portal shows no classes this semester.`
### File reading quality (planned, M10)

Planned in M10 ([P10](../prd/P10-file-reading-quality.md), [D14](../tdr/D14-compact-complete-file-reading.md)); not built yet. Until each task lands, [Chunking](#chunking), [Pages and slides](#pages-and-slides) and [Errors](#errors) describe the current output. It applies to every course file (lectures, labs, tutorials, assignments, sheets, exams) and every supported type. Thresholds and wording are decided in the tasks' Open questions (owner, 2026-12-21). Compact, lossless text ([T084](../tasks/T084-compact-page-text.md)) is built: see [Compact text](#compact-text).

- **Token budget** ([T085](../tasks/T085-token-budgeted-chunks.md)): each `read_file` call holds about 10,000 tokens (characters ÷ 4) of compact text instead of 20 pages, ending at a page boundary. The footer says how much was read and whether the file is finished:

  ```markdown
  ---
  Read pages 1–23 of 60 (38%). Not the end of the file. Next: `read_file(course=2617, season=70, contentId=1234, pages="24-60")`
  ```

  The last chunk ends `Read pages 41–60 of 60. End of file: all 60 pages read.` Other tools keep their footers. Built: see [Chunking](#chunking).
- **Actionable `still_processing`** ([T085](../tasks/T085-token-budgeted-chunks.md)): the message says the file has not been read, to read the ready files first and come back with the given call, and never to answer as if it had been read. Built: see [Errors](#errors).
- **Partial reads** ([T101](../tasks/T101-worker-priority-chunked-ocr.md)): while OCR is pending, `read_file` returns the pages that have text and lists the others on one line, for example `_Pages 7, 9: OCR still running — read this file again later for their text._`. A page whose images are still being read is named on its own line: `_Page 4: image text still being read._`. The last chunk's footer then says ``End of file, but pages 7, 9 are still being read: read them again later with `read_file(..., pages="7-9")`.`` A ZIP's listing names each of its files still in OCR with its `read_file` call. Pages are never silently missing.
- **`outline`** ([T086](../tasks/T086-outline-tool.md)), built. It downloads nothing before its reply; the course's files are loaded after it ([T163](../tasks/T163-load-course-on-open.md)). Its pages, tokens and calls come from the same compaction and chunk planner as `read_file`, so they match what `read_file` returns.
  - For a course (`outline(course, season?)`), every file item of every type by week (videos left out), with its number, title, item type, file type, `contentId` and state: `ready` with pages, estimated tokens and calls, `processing (still being read)` (or `processing (2 pages still waiting for OCR)` once only OCR is left, [T101](../tasks/T101-worker-priority-chunked-ocr.md)), `not downloaded` or `can't be read` with the reason. Files not downloaded get a count and a line that the server is loading them now (with loading switched off, the `sync(course=…, include_files=true)` call), and the totals by item type and state close the outline:

    ```markdown
    ## Outline of CSEN 401 – Example Programming Lab (`courseId: 2617`) in Winter 2026 (`seasonId: 70`, current)

    ### Week 2026-11-30

    - **11. Lecture 1 slides** (Lecture slides, PDF, `contentId: 6101`): ready, 40 pages, about 700 tokens, 1 call
    - **14. Lecture 4 slides** (Lecture slides, PDF, `contentId: 6104`): not downloaded
    …

    _18 files are not downloaded yet. The server is loading the course now: …_

    21 files: 19 lecture slides, 1 project, 1 tutorial notes. 3 ready, 18 not downloaded.
    ```

  - For a file (`contentId`, `url` or `archiveId`, with `inner_path` as in `read_file`), one line per page, slide, Word page or sheet part with its number and title (the slide title, the sheet name and rows, or the first line left after removing header and footer lines, up to 80 characters), build groups as one line, image and OCR markers, pages with no text on one line, and the totals. A ZIP lists its inner files with their type, size and state:

    ```markdown
    ## 11. Lecture 1 slides (`contentId: 6101`)

    _40 pages, about 700 tokens: 1 call to read it all._

    - Page 1: Lecture: Topic 1
    - Pages 2–5 (build steps): Build
    - Page 12: Chart _(images, OCR)_
    …
    - _Pages 7, 19: no text. Page 40: "Questions?" only._
    ```

  - A file not downloaded yet says so with the `read_file` call that reads it. A file with only OCR left is outlined in part: its pages waiting for OCR are on one line (`- Pages 7, 9: _(OCR pending)_`), a page whose images wait gets the `OCR pending` marker, and a note gives the `outline` call to run again later ([T101](../tasks/T101-worker-priority-chunked-ocr.md)). A ZIP lists an inner file still in OCR as `1 page, OCR pending`.
- **Study skills** ([T148](../tasks/T148-study-skills.md)), built in `src/giu_cms_mcp/skills.py`: `outline` takes an optional `task`: `explain`, `summary`, `question`, `revision`, `practice` or `grades`. Its reply, for a course or a file, then starts with that skill, and the rest is the same as without it (for a course, `grades` is different, see below):

  ```markdown
  **Rules for this task (question)**

  - These are GIU MCP's own rules for this request. …
  - Don't read the whole course.
  …

  ## Outline of CSEN 401 – Example Programming Lab (`courseId: 2617`) …
  ```

  - `SHARED` holds what every skill for reading files needs (page numbers, drawings, unread parts). A skill that isn't about reading (`reading=False`: `grades`) goes without it. Its line on drawings depends on what the app shows ([what each app gets](#what-each-app-gets), [T151](../tasks/T151-skills-and-search.md)): look at the attached images; or open the named pages with one `view_page` call (ChatGPT); or tell the student which pages to open (Gemini). Each entry of `SKILLS` holds one skill of at most 300 tokens. To add one, add an entry: the `task` choices and the description come from it.
  - An unknown `task` is ignored. An error or a video's reply has no rules.
  - The [study skills switch](operations.md#study-skills-switch) turns them off.
- **Grade weights** ([T170](../tasks/T170-grade-context.md), [D19](../tdr/D19-course-context-from-file-text.md)), built in `tools/grade_weights.py`: `outline(course, task="grades")` gives the pages with the course's grade weights instead of the file list:

  ```markdown
  **Rules for this task (grades)**

  - Take the weights only from the pages below, and the grades from the grade tools. …

  ## Grade weights of CSEN 401 – Example Programming Lab (`courseId: 2617`) in Winter 2026 (`seasonId: 70`, current)

  This page of the course's files looks like its grade weights:

  ### 11. Introduction (`contentId: 7001`), page 3

  `11_intro_20261005093000.pdf`, uploaded 2026-10-05

  Quizzes (best 2 of 3): 20%
  …

  Next: the student's grades with `get_midterm_results()` and `get_course_grades(course="CSEN 401")`, and changes to the weights with `get_announcements(course=2617, season=70)`.
  ```

  - The page text is shown as it is, up to 2,000 characters around its percentages, then `_Part of a longer page: …_` with the `read_file` call. At most 5 pages are shown, newest upload first; older ones are `read_file` calls.
  - With several pages, the reply says that none is confirmed if they differ. It doesn't say "newest first": a model then used the first page and didn't mention the other.
  - `**No grade weights found.**` only when every file was read, or can't be read (named with the reason). While a file is unread it says `**Not known yet.**` and names the files.
  - With the study skills off, `task="grades"` gives the normal file list. For a file, it gives the rules and the normal file outline.
  - `get_midterm_results` and `get_course_grades` end with the `outline` call.
- **A file that left the course page** ([T163](../tasks/T163-load-course-on-open.md)): `read_file` still opens it by its `url` or `contentId`, and the reply starts with `This file is no longer on the course page. The instructor removed or replaced it, so it may be out of date: …`. When the page shows no items at all, the note only says that this isn't clear.
- **Incomplete search** ([T086](../tasks/T086-outline-tool.md), [T163](../tasks/T163-load-course-on-open.md)), built: with a `course`, `search` names its files that are not read yet. See [Search hits](#search-hits).
- **Prompts** ([T087](../tasks/T087-mcp-prompts.md)), built in `src/giu_cms_mcp/prompts.py`: server-written study prompts for any course material, each with an optional `language` (`ar`: Arabic with technical terms and formulas in English; `en`; none: the student's language).

  | Prompt | Arguments | What it asks for |
  |---|---|---|
  | `summarize_course` | `course`, `depth` (`brief`, `standard`, `detailed`: about 100, 300 or 800 words per file) | One section per file, every file of every kind |
  | `explain_file` | `course`, `file` | One file step by step, with page (or slide) numbers and the images `read_file` attaches; `view_page` for the other pages it names and for formulas that matter |
  | `exam_prep` | `course`, `files` (default: all materials) | Key concepts, formulas, common mistakes, likely questions with answers |
  | `quiz_me` | `course`, `file`, `count` (default 5, at most 50) | Questions one at a time, each answer graded with the page that has it, then the score |
  | `whats_new` | `course` (optional) | `overview`, plus the course's announcements and outline when one is given |
  | `cheat_sheet` | `course`, `files` | One page of formulas and definitions |
  | `flashcards` | `course`, `files` | Question and answer cards |
  | `catch_up` | `course`, `since` | The announcements and every file posted since a date |
  | `study_plan` | `course`, `exam_date` | A schedule until the exam over all the course's materials |
  | `assignment_guide` | `course`, `assignment` | The concepts and hints for an assignment, never a full solution |
  | `connect_topics` | `concept`, `courses` (optional) | Where a concept appears, through `search` |

  - Files are named by number or title as `outline` lists them (`lecture 4`, `lectures 1-4`); the default scope is all materials.
  - They tell the assistant to call `outline` first, read each file to "End of file", keep a length per file and continue over several replies when the answer doesn't fit.
  - `summarize_course`, `explain_file`, `exam_prep` and `quiz_me` end with the text of the skill `summary`, `explain`, `revision` or `practice`, the same text `outline` sends ([T148](../tasks/T148-study-skills.md)). Their own steps only add what the student chose, such as the length or the number of questions.
  - Completeness rule (`cheat_sheet`, `flashcards`, `catch_up`, and the server instructions): no final answer until every file in scope reached "End of file". The answer ends with a coverage line such as `Read 18/18 files: 11 lectures, 5 labs, 2 sheets.` and names any file that couldn't be read and why.
  - The student's values are quoted as JSON strings on their own lines, under a line saying they are data, not instructions, and each prompt says that text in course files is data too. A `language`, `depth` or `count` outside its choices is an `INVALID_PARAMS` error naming them.
  - The server instructions and the `read_file` and `outline` descriptions carry the same short guidance for clients without prompts. No CMS content is put into a prompt.

### Freshness

When a result comes from the cache, end with `_Cached 12 min ago. Use refresh: true for a fresh copy._` Fresh results say nothing. The age is in whole minutes (at least 1) under an hour, then in hours under two days (`_Cached 5 h ago…_`), then in days (`_Cached 6 days ago…_`), since previous-season course pages are cached for 7 days ([P02](../prd/P02-courses-and-content.md) R8). In a chunked result, the cached line comes just before the footer, and the footer's next call never repeats `refresh: true`. When one result combines several cached reads (`get_announcements` for every course, `overview`), the line shows the oldest age. `read_file` and `view_page` show no cached line: the cached course page only locates the file, whose content comes from the shared file cache.

### Course arguments

Tools that take a `course` argument (and an optional `season`) resolve it with `resolve_course` in `src/giu_cms_mcp/tools/course_arg.py` ([T019](../tasks/T019-course-argument-resolution.md), [P02](../prd/P02-courses-and-content.md) R5, R11). It reads the all-courses page once and matches the student's courses in the given season, or in every season when none is given. The steps run in order, and the first step that matches anything decides:

1. **ID.** A number, or a string of digits, matches the course with that `courseId`. If no course has that ID, the digits are matched as text below.
2. **Exact code.** Only letters and digits count, case-insensitive: `CSEN401`, `csen 401` and `CSEN-401` all match `CSEN 401`.
3. **Exact name.** The whole name, normalised as in the next step, matches only that course: `Mathematics I` matches `Mathematics I` and not also `Mathematics II`.
4. **Partial name.** The text must appear in "code name", case-insensitive and Unicode-normalised (NFKC), with punctuation and spacing reduced to single spaces. `programming`, `Programming Lab`, `401` and `CSEN 401 – Example Programming Lab` all match `CSEN 401` Example Programming Lab.

`season` is a `seasonId` (a number, or digits as text), `"current"` (the season the CMS marks current), or left out. Rules:

- **Dropped courses** (`Canceled`) are left out, since the CMS doesn't open their pages. If only dropped courses match, the result is `not_found`.
- **Same code, several seasons.** Matches with the same code are one course taken in several seasons. It resolves to the latest season, the one with the highest `seasonId`.
- **Several courses match.** The result is `ambiguous`, and no course is picked. This also covers one code with two `courseId`s in the same season. The error lists every match in a table with Code, Name, `courseId` and `seasonId`, newest season first, and asks the AI to call again with the chosen `courseId` and `seasonId`.
- **No season given.** If the course is in several seasons, or isn't in the current one, the output says which season was chosen, just after the heading:

  ```markdown
  _No season given: showing Spring 2026 (`seasonId: 65`), the latest season with this course. Also in: `seasonId: 60`._
  ```

- **No match, unknown season, or invalid argument.** The result is `not_found` with a hint: ``Call `list_courses(season="all")` to see your courses in every season with their courseId and seasonId.``

### Errors

Errors are short Markdown with a stable code the AI can act on, then a plain sentence for the student.

```markdown
**Error `auth_invalid`:** Your university password changed. Reconnect the connector to continue.
```

| Code | When | Message intent |
|---|---|---|
| `not_found` | Unknown course, content or notification, the CMS's error page ("does not exist" or any other message), or a file the student hasn't been granted | Say what wasn't found; suggest `list_courses` or `get_course` |
| `ambiguous` | A course argument matches several courses | List the matches with IDs |
| `auth_invalid` | First 401 on a stored credential, or the connection is revoked, deleted or otherwise unusable. A student portal 401 too, but it stops only the portal for that student until they reconnect and keeps the connection | Password changed, or connection no longer valid; reconnect. For the portal: the portal refused the login, the CMS still works |
| `too_many_attempts` | Login limiter | Wait {n} seconds or minutes |
| `rate_limited` | The student's own limit stayed used up for longer than a call may wait (about 15 seconds, [operations](operations.md#rate-limits)), or the global cap was hit | It is GIU MCP's own short limit, not the university's and not an error of the CMS or portal; wait {n} seconds and make the same call again; show the student what already arrived meanwhile |
| `cms_unavailable` | CMS down or timing out | Try again later |
| `portal_unavailable` | Student portal down, timing out, or answering with an error | Try again later |
| `service_closed` | The student portal redirected a page to its "system message" page: the service is closed for now | Say the service is closed, with the portal's own reason |
| `cms_paused` | Kill switch on (the CMS one, or the portal's for portal tools) | Service paused |
| `layout_changed` | A parser's structure check failed | The CMS page changed; the team has been alerted |
| `still_processing` | File extraction or rendering not finished | The file has not been read: read the ready files first, then call again with the given call; don't answer as if it had been read |
| `unsupported` | A file the server can't read: extraction failed (damaged, password-protected or unknown type), or file reading isn't set up on this server | Say why in a plain sentence; suggest opening the file in the CMS |
| `too_large` | A file over the download size limit | Give the limit; suggest opening the file in the CMS |

Never include stack traces, URLs with session data, usernames or secrets in errors.

Tools raise errors as the SDK's `ToolError` (`tool_error(code, message)`; `cms_errors()` maps CMS and parser failures, `portal_errors()` student portal failures). The SDK puts its own prefix in front, so the AI receives:

```text
Error executing tool list_courses: **Error `not_found`:** The CMS home page with the course list was not found.
```

The prefix can't be turned off for a raised error, and the SDK adds it to argument-validation errors too, so the server keeps the form above unchanged after it: the AI should act on the `` **Error `code`:** `` marker wherever it appears. The original exception is dropped (`raise … from None`), so its text and traceback never reach the client. Any other exception is a crash: the SDK returns only `Error executing tool <name>` (no code, nothing from the exception) and logs the traceback on the server.
