---
id: T104
title: Landing page and site design
status: In Review
milestone: M13
related_prds: [P12]
related_decisions: [D17]
depends_on: [T103]
pr: "https://github.com/pierreofficial/mcp-giu/pull/253"
issue: 232
---

# T104: Landing page and site design

**Related:** [P12](../prd/P12-public-website.md), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#design-and-motion)  
**Engineering:** [design-system: website](../engineering/design-system.md#website)  
**Depends on:** [T103](T103-website-scaffold-and-deploy.md)

## What

Design and build the landing page and the site's look:

- the design tokens;
- the custom landing page with its one animated demo;
- the header, footer and navigation;
- the Starlight theme that matches the landing page.

The result is high-end, professional and animated, and still fast and accessible on a phone.

## Why

[P12](../prd/P12-public-website.md) stories 1, 2 and 10 and R2, R11–R13. The visual goal, the references, the skills and the motion rules are the owner's decisions in [D17](../tdr/D17-static-website-on-azure-static-web-apps.md#design-and-motion).

## How

### Design skills (pinned)

Fetch each skill at its pinned commit into the build session's own workspace. Don't copy them into the repository. Use each one only for its role ([D17](../tdr/D17-static-website-on-azure-static-web-apps.md#design-and-motion)):

| Skill | Repository and path | Pinned commit (2026-12-21) | Licence | Role |
|---|---|---|---|---|
| `impeccable` | [pbakaus/impeccable](https://github.com/pbakaus/impeccable) | `cd6468b3fa292d0c1625ebf275e0221d14858b77` | Apache-2.0 | Lead: shape, craft, then critique, audit, polish (also built into the app) |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills) `skills/frontend-design` | `c82f95bc9d46711013adb11f692bcd915f559ce0` | Apache-2.0 (the skill's `LICENSE.txt`) | Initial art direction |
| `taste-skill` | [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill) `skills/taste-skill` | `bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb` | MIT | References → visual direction |
| `ui-ux-pro-max` | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) `.claude/skills/ui-ux-pro-max` | `52f80ca2a9afda6bd8496ef2dfc51185c6f89034` | MIT | Tokens: palette, type pairing, spacing |
| Emil Kowalski's skills | [emilkowalski/skills](https://github.com/emilkowalski/skills) `skills/choreograph`, `review-animations`, `animation-performance`, `fix-layout-shift`, `remove-animations` | `82d613b20ae1ef6e8c1951232d8f8edabf784f95` | MIT | Motion feel and timing |
| GSAP skills | [greensock/gsap-skills](https://github.com/greensock/gsap-skills) `skills/gsap-core`, `gsap-timeline`, `gsap-scrolltrigger`, `gsap-performance` | `aed9cfd3277740755f6bfc1155c7aa645403b760` | MIT | Hero sequence and ScrollTrigger |
| `threejs-skills` | [CloudAI-X/threejs-skills](https://github.com/CloudAI-X/threejs-skills) `skills/threejs-fundamentals`, `threejs-performance` | `0e181866f095b5f06d005133876e926515390d95` | MIT | Only the optional 3D hero accent |
| `web-design-guidelines` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) `skills/web-design-guidelines` | `18e8440f8e9eebe072fe1617bf19af957e942a97` | MIT (README) | Review gate before each deploy |

The skills' licences cover the skill text only. Every runtime library is checked separately (T103 step 7).

### Steps

1. **Concept first (Q3).** Work from the references (apple.com and the Dribbble shot "Ledgerline — B2B Finance Website Design"). Use `taste-skill` for the visual direction, `frontend-design` for art direction, and `impeccable` to shape it. Build a first concept: the landing hero with the demo and one docs page. Deploy it to a preview environment and send it to the owner. Don't build the rest until the owner confirms the direction.
   - **Owner decision (2026-12-21):** after the first concept, the owner changed the direction: youthful and casual, for every GIU student (not only CS), in plain non-technical language. From three prototypes he picked **B · Sticker notebook**, with its own palette and fonts ([brand guidelines](../brand/brand-guidelines.md) sections 4 and 5). Its motion is CSS plus one small script, so steps 4 and 5 below are met without GSAP or Three.js. The "works with" row shows the official Claude, ChatGPT, Gemini and Cursor logos, unmodified, with only their containers animated. Details: [design-system: website](../engineering/design-system.md#website).
2. **Tokens.** With `ui-ux-pro-max`, define colour, type, spacing, radius and motion tokens in one CSS file. Use self-hosted fonts with a licence that allows it (for example SIL OFL). Check the contrast of every text pair (WCAG 2.2 AA). Map the tokens to Starlight's CSS custom properties, so the docs pages match. Record the tokens in [design-system: website](../engineering/design-system.md#website).
3. **Landing page** (custom Astro page, [P12](../prd/P12-public-website.md) R2), top to bottom:
   - the one-sentence pitch;
   - the demo;
   - the server address (`SERVER_URL`) with a copy button and the supported apps, each linking to its guide;
   - three short points: read-only, private by design, works with your AI app;
   - a link to the example prompts;
   - the footer.
4. **The demo, the page's one animated moment.** A chat where a student asks for a revision sheet. Then `list_files` and `read_file` run ("Read pages 1–23 of 60…"), the CMS files flow to the AI, and the answer streams in.
   - Made-up content, scripted in code (Q2): a plausible course, invented file names and answer, no real student data and no video file.
   - Built with GSAP and ScrollTrigger, timed and reviewed with Emil Kowalski's `choreograph` and `review-animations`.
   - With reduced motion or with JavaScript off, the final frame shows without motion. No layout shift while it plays (`fix-layout-shift`).
   - An optional Three.js accent only if it adds something: lazy-loaded, desktop with WebGL only, with a static fallback, and never on the LCP path (`threejs-skills`).
5. **Everything else stays quiet:** hover and focus states, and Astro View Transitions between pages (off with reduced motion). No second animation library.
6. **Header, footer and navigation.**
   - The footer has the privacy and terms links, the support contact ([T070](T070-privacy-and-risk-page.md) Q2) and "Independent student project, not affiliated with or endorsed by GIU."
   - The header links Get started, Prompts, Tools and FAQ.
7. **No analytics** (Q1): no counting script, cookie or third-party request.
8. **Review gate before merging:**
   - run `impeccable`'s critique, audit and polish, `animation-performance`, and `web-design-guidelines` on the landing page and one docs page, and fix what they find;
   - set the landing-page JavaScript budget from the concept (D17 suggests at most 120 KB compressed before Three.js) and record it in design-system;
   - the T103 budget checks must pass.

## Acceptance criteria

- [ ] The owner confirmed the direction from the first concept before the full build (Q3).
- [ ] The landing page has every item in step 3, and the copy button copies `SERVER_URL`.
- [ ] The demo plays once in view, shows its final frame with `prefers-reduced-motion: reduce` and with JavaScript off, and causes no layout shift.
- [ ] Lighthouse mobile: performance, accessibility and best practices at least 90; LCP under 2.5 s; CLS under 0.1; landing JavaScript within the recorded budget (CI).
- [ ] No request to a third-party host from any page (CI); fonts and libraries are self-hosted.
- [ ] Keyboard-only and screen-reader checks pass on the landing page and one docs page (visible focus, labelled copy button, announced copy result).
- [ ] The docs pages use the same tokens, in light and dark mode.
- [ ] The tokens and the budget are recorded in design-system.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Does the site count visitors? Suggested: no analytics at all, which matches [P08](../prd/P08-privacy-and-trust.md) R10 and needs no cookie notice. Alternative: cookie-free counting from a self-hosted tool, which adds a service to run. | Answered | No analytics for now. (owner, 2026-12-21) |
| Q2 | Is the demo's content made up or taken from a real session? Suggested: made up and scripted in code (a plausible course such as "CSEN 401", invented file names and answer). No real student data, no video file to load, and the text stays sharp and accessible. | Answered | Made up and scripted in code, with no real student data. (owner, 2026-12-21) |
| Q3 | Which final references and visual direction does the owner confirm? Suggested: the agent builds a first concept (the landing hero with the demo, and one docs page) from apple.com and "Ledgerline — B2B Finance Website Design", on a preview URL. The owner confirms or adjusts it, and adds any other references, before the full build. | Answered | As suggested: a first concept on a preview URL; the owner confirms or adjusts the visual direction before the full build. (owner, 2026-12-21) |
