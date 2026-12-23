# University MCP: brand guidelines (v1)

**Status: FINAL.** On 2026-12-21 the owner adopted **A · Arcade** as the official University MCP mark. Use only the `kit/a-arcade/` assets. Built with the logo-design skill (kaankiziltug/logo-design-skill @ `9e92d67`). The mark was first coloured **Ink & Lapis**. In T104 the owner picked the **Sticker notebook** website direction, and the brand colours and type moved to it (sections 4 and 5). The shape of the mark did not change.

> **In this repository.** This is a copy of the guidelines from the owner's logo kit, added in [T103](../tasks/T103-website-scaffold-and-deploy.md). The `kit/…` and `cobrand/…` paths below refer to that kit, which is not in the repository. The website's copies of the assets are in `site/public/` (favicons, PWA icons and `site.webmanifest`, from `kit/a-arcade/export/`) and `site/src/assets/brand/` (the horizontal co-brand lockups from `cobrand/svg/`). The palette and type are the tokens in `site/src/styles/tokens.css`. The kit's files are still in Ink & Lapis: the repository's lockups, favicon and icons were recoloured to the section 4 palette in [T104](../tasks/T104-landing-page-and-site-design.md), so take those from the repository, and recolour any other asset from the kit the same way before using it. Update this copy when the kit's guidelines change.

## 1. The idea
A lowercase **m** for MCP, drawn as a cloister arcade: one solid block with two doorways into the university. The doorways exist only as negative space. The top edge is flat, with a square stem spur at the top-left, so the mark reads as a letter and a building, never as rounded "arches".

**McDonald's-arches risk, and how it is handled**
- The top is flat, and the top-left corner is square: a typographic stem spur.
- There is a single shoulder radius, top-right only, which makes the shape asymmetric.
- The arches are the counters, not the strokes.
- It is never set in yellow or red.
- It is also distinct from Mastodon's outer humps.

## 2. Files: which to use where
All paths are relative to `kit/a-arcade/`.

| Need | File |
|---|---|
| Website header, light | `svg/a-arcade-horizontal-color.svg` |
| Website header, dark | `svg/a-arcade-horizontal-on-dark.svg` |
| One colour / print | `svg/a-arcade-horizontal-ink.svg`, `…-white.svg` |
| Centred use (README hero, slides, merch) | `svg/a-arcade-stacked-*.svg` |
| Symbol only | `svg/a-arcade-symbol-{color,ink,on-dark,white}.svg` |
| ChatGPT / Claude connector directory (square) | `connector/a-arcade-connector-icon-dark.png` (1024) or `-512.png`. Light and Lapis versions are also available. |
| Favicon set, PWA icons, manifest, `<head>` snippet | `export/` (paste `export/head-snippet.html`) |
| Hand-hinted 16 / 32 px drawings | `favicon-hinted/` |
| Master geometry | `source/` (master, small cut, reversed cut) |

**Three symbol cuts**
- **Master:** 48 px and above.
- **Small cut:** 17–47 px. It has heavier piers and is used inside the app and connector icons.
- **Reversed cut:** used on dark backgrounds. It is inset 1.5 units so light-on-dark does not look bolder.

**Favicons** are an Ink m on a Pink tile, so they read on both light and dark browser tabs. The kit's hand-hinted 16 and 32 px drawings (white m on a Lapis tile) keep their geometry; recolour them to match.

## 3. Clear space and minimum size
- **Clear space:** keep at least one pier width (≈ ⅕ of the symbol height) free on every side. Partner logos also stay outside this space.
- **Minimum sizes:**
  - symbol: 16 px, using the hinted favicon
  - horizontal lockup: 120 px wide
  - stacked lockup: 64 px wide
- **Lockup proportions are fixed:**
  - horizontal: symbol = 1.75 × cap height, gap = 2 piers
  - stacked: symbol = 2.5 × cap height
  - Do not rebuild the lockups by hand.

## 4. Colour (Sticker notebook)
The owner chose the **Sticker notebook** direction for the website in T104: squared paper, black ink outlines, vinyl stickers and handwriting in blue pen. It is meant to feel youthful and casual for every GIU student, never corporate or AI-made. The mark uses the same colours.

| Role | HEX | RGB | CMYK (naive, proof first) |
|---|---|---|---|
| Ink: wordmark, outlines, text, dark backgrounds | `#16151A` | 22 21 26 | 15 19 0 90 |
| Pen: the m on light, links, handwriting | `#2342C9` | 35 66 201 | 83 67 0 21 |
| Sky: the m on dark, accent on dark | `#4FA8FF` | 79 168 255 | 69 34 0 0 |
| Pink: the main action, favicon and app tile | `#FF6FB5` | 255 111 181 | 0 56 29 0 |
| Paper: light backgrounds | `#FBFBF8` | 251 251 248 | 0 0 1 2 |
| Ink-soft: secondary text | `#4A4950` | 74 73 80 | 7 9 0 69 |
| Sticker colours: Apricot, Post-it | `#FFB27A`, `#FFF27A` | 255 178 122, 255 242 122 | 0 30 52 0, 0 5 52 0 |

Pantone matches are still open (section 9).

**How the mark changed from Ink & Lapis.** Only the colours changed, not the shapes:
- The m went from Lapis `#2F42D8` to Pen `#2342C9`, the same ultramarine family, a little deeper.
- The wordmark went from Ink `#0E1630` to the new Ink `#16151A`, a neutral near-black.
- On dark backgrounds the m went from Lapis-light `#97A3FF` to Sky `#4FA8FF`.
- The favicon and app tiles went from a white m on Lapis to an Ink m on Pink.

In section 8, read "Lapis" as Pen and "Lapis-light" as Sky.

**Why these colours**
- Ink and Pen look like a pen on a notebook page: friendly and hand-made, not like a SaaS template.
- Pink is the one loud colour. It sits only on the main button, the favicon and the app tile, so the next step is always obvious.
- Pink is far from GIU's red `#D6212A` and gold `#D79A27`. So next to GIU's letters, our side never reads as GIU's own colours (section 8).
- None of the colours is a flat green, which would read as OpenAI.
- Every text pair passes WCAG AA. The full list is in the [design system](../engineering/design-system.md#website-tokens). For example: Ink on Paper 17.5:1, Pen on Paper 7.5:1, Ink on Pink 7.1:1, Sky on Ink 7.3:1.

**Approved backgrounds**
- White or Paper: use the colour version (Pen m, Ink wordmark) or the Ink version.
- Ink, or any dark colour below about 20% luminance: use on-dark (Sky m, white wordmark) or white.
- Pink: use the Ink m only.
- Photography: use white on a darkened area only.

## 5. Typography
- **Wordmark:** Inter Display SemiBold, outlined in the SVGs, with the tracking built in. Do not retype it. It stays as drawn; the site's fonts do not replace it.
- **Website and UI:**
  - headings and body: **Bricolage Grotesque** (variable)
  - handwritten notes, margin notes, post-its and example prompts: **Shantell Sans** (variable), in Pen blue or Ink. Use it for short notes only, never for body text or buttons.
  - fallback: `system-ui, -apple-system, "Segoe UI", sans-serif`, with metric-matched local fallback faces so text doesn't jump when the fonts load
  - code: the system monospace stack
- Both fonts are under the SIL OFL and self-hosted (`@fontsource-variable`).

## 6. Don'ts
- Don't colour the m yellow, red or gold, or place it on red.
- Don't round the top-left corner, add a second shoulder curve, or make the top edge curved.
- Don't stretch, outline, add a gradient, add a drop shadow, or rotate the mark. The website's sticker shadows and tilts are for stickers and cards, never for the logo.
- Don't use the master cut below 48 px; use the small cut or the favicon instead.
- Don't place the colour version on Pen, Pink or busy photos.
- Don't recolour the wordmark Pen or Pink. Pen is for the symbol only.
- Don't use Pink for text on Paper. Pink is a fill colour, with Ink on it.
- Don't put the logo in handwriting, or set the wordmark in Bricolage Grotesque or Shantell Sans.
- Don't lock the mark up with AI-vendor logos as if it were their product. AI apps' logos appear only as "works with", unmodified, in their own containers.

## 7. Connector and app icons
- **Default:** the Pink tile with an Ink m. It works as a full-bleed square, and the directories apply their own corner radius. The symbol is at 60% of the tile, nudged up 1% for optical centring.
- The site's `favicon.svg`, `favicon.ico`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png` and `maskable-512.png` (m inside the safe zone) use it; the server also has `icon-128.png`, inlined in its MCP `initialize` answer.
- **Alternatives:** the Ink tile with a Sky m, where the directory background is light and pink would clash; the Paper tile with a Pen m, where the directory background is dark.
- **Don't** add the wordmark inside the icon; the directory already shows the name.

## 8. Co-brand: University MCP × GIU (v2, GIU letters only): FINAL
**Status: FINAL.** The owner approved v2 (GIU letters only) as the official co-brand on 2026-12-21. GIU MCP is an unofficial, independent student project: it is not affiliated with or endorsed by German International University, and the university wasn't asked ([P08](../prd/P08-privacy-and-trust.md) R4, [terms](../../site/src/content/docs/terms.mdx)). The co-brand names the university the product works with; it must never suggest a partnership or approval, and always appears with the "not affiliated with or endorsed by GIU" line. Board: `cobrand/board/cobrand-board.png`. Co-brand paths are relative to `files/logo/`, which is next to `kit/`.

**What represents GIU.** At the owner's direction, GIU appears only as its big **GIU** letters: the dark G, the red I and the gold U. GIU's "GERMAN INTERNATIONAL UNIVERSITY" block, its Arabic line, its tricolour bar and the white plate are all left out. The letters were traced to vector from GIU's official logo (`cobrand/giu-source/giu-letters.svg`, built by `giu_vector.py`), and their shapes and colours are kept exactly: G #231F20, I #D6212A, U #D79A27. The G's slightly flat left edge comes from the source file and is faithful to it.

**Order.** University MCP, the product, always comes first: on the left in a row, on top in a stack. GIU, the university it works with, always follows. Never swap them.

**Which lockup:**

| Lockup | Use it for | Files (`cobrand/svg`, PNG in `cobrand/png`) |
|---|---|---|
| **Horizontal: primary** | website header, slide footers | `umcp-x-giu-horizontal-light.svg` / `-on-dark.svg` |
| Stacked | square or centred spaces: slide titles, posters, social cards | `umcp-x-giu-stacked-light.svg` / `-on-dark.svg` |
| GIU MCP · built for | GIU landing page, store or listing banners | `giu-mcp-product-light.svg` / `-on-dark.svg` |
| GIU MCP · compact | README title, short product name, tight headers | `giu-mcp-compact-light.svg` / `-on-dark.svg` |
| Co-brand connector icon | GIU connector listing, app tiles, **48 px and above** | `giu-mcp-connector-icon-ink.svg` (primary) / `-paper.svg` |

**Construction (horizontal).** Let **h** be the Arcade symbol height.
- GIU's letters are **0.8 h** tall, centred vertically on the symbol. At 0.65 h GIU read as a footnote; at 1.0 h it outweighed the product name.
- The divider is a 2-unit hairline exactly **h** tall: Mist at 70% on light, white at 32% on dark.
- Leave **½ h** on each side of the divider.
- Outer clear space is the standard 1 pier (≈ ⅕ h) all round.
- Minimum width: 200 px on screen, 50 mm in print.

**Stacked.** The Arcade symbol sits over "University MCP". Below that comes a short centred hairline (1 cap wide), then GIU's letters at **0.48 ×** the wordmark width.

**GIU MCP · built for.** "GIU MCP" is set in our Inter Display SemiBold wordmark, in Ink or white. Underneath sits a full-width hairline, then "BUILT FOR" in Mist and GIU's letters at **0.5 h**.

**GIU MCP · compact.** The Arcade, then GIU's own letters at cap height, then "MCP" in our wordmark. This is the only lockup where GIU's letters stand in for part of the product name. Keep the 0.3-cap space between "GIU" and "MCP".

**Dark backgrounds.** There is **no plate**. Only the G reverses, to Paper #F6F5F1. The red I and the gold U stay exactly as they are, because both read on Ink. Our side switches to the reversed Arcade cut in Lapis-light, with a white wordmark. Use the *on-dark* files.

**App / connector icon.** Without the wordmark block, GIU's letters are compact enough to share a tile. The icon has the small-cut m at 36% of the tile, set above GIU's letters at 60% of the tile width.
- The **Ink tile** (white m, Paper G) is primary.
- The Paper tile (Lapis m) is for light listings.
- The icon reads at 64 and 48 px. At 32 px and below, including favicons and browser tabs, GIU's letters blur. There, use the standard Arcade icon from section 7.

**Co-brand don'ts:**
- Don't add back GIU's wordmark block, its Arabic line or the tricolour bar, and don't put the letters on a white plate.
- Don't recolour the red I or the gold U. Don't reverse anything but the G on dark.
- Don't redraw, stretch, outline or re-space GIU's letters, and don't lift the gold U or red I out on their own or merge them into the Arcade.
- Don't swap the order, scale GIU above 0.8 h in the horizontal lockup, or tighten the ½ h gaps.
- Don't colour the divider Lapis, and don't replace it with a ×, a +, a plug or an ampersand.
- Don't use the co-brand icon below 48 px.
- Don't use the co-brand without GIU's current permission. Don't imply GIU built or operates the service: it is *built for* GIU.

**Source and history.** The letters are a careful trace of GIU's published 600 × 144 px raster: under 2% of pixels differ, and the trace scales cleanly. For large print, swap in GIU's official vector letters if their marketing office can supply them. Re-run `giu_vector.py` → `build_cobrand.py`, or replace `cobrand/giu-source/giu-letters.json`. The v1 co-brand used the full GIU logo on a white plate. It is superseded, archived in `cobrand/archive-v1-full-logo/`, and not for use.
## 9. Open items
- A professional trademark search, covering class 9 / 42 and the "University MCP" name.
- Match Ink, Pen, Sky and Pink to a physical Pantone guide, and build proper print CMYK values.
- Show GIU's marketing office the v2 letters-only lockups and confirm them before public launch. Ask for their official vector letters for large print.

## Appendix: B · Cursor Column (archived alternative)
**Archived, not for use.** This was the runner-up and was not adopted. Its files are kept for reference only and must not appear in any product, site or co-brand material.

A classical column that is also a text-cursor I-beam, with three flutes.

The kit has the same structure:
- `kit/b-column/` contains the symbol cuts, horizontal and stacked lockups, connector icons, the `export/` web-icon set, and `favicon-hinted/`.
- The small cut drops the flutes because they blur at 16 px.
- In the B lockup, the column sits *after* the wordmark, like a text cursor.

Side-by-side comparison: `kit/comparison/compare-a-vs-b.png`.
