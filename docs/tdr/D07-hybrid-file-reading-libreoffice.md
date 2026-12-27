---
id: D07
title: Hybrid file reading with LibreOffice
status: Accepted
date: 2026-12-19
related_prds: [P04]
---

# D07: Hybrid file reading with LibreOffice

## Context

The AI needs the content of course files: PDFs (most files, some scanned), PowerPoint, Word, Excel, ZIP archives, code and text. Two ways to give it to the AI:

- **As text:** about 300–500 tokens a page, searchable, exact, cheap. Loses diagrams, charts and equations drawn as images.
- **As images:** about 1,500 tokens a page. Shows diagrams, but costs three to five times more, isn't searchable, and the AI may misread small text.

Rendering PowerPoint slides to images needs a renderer. Microsoft PowerPoint isn't available on a Linux server and must not be used. LibreOffice can convert PPTX to PDF headless.

## Decision

**Hybrid: text first, images on demand.** Since 2026-12-24 the images of the important pages come with the text (amended below).

- `read_file` returns text with `Page n` / `Slide n` markers and notes which pages contain images.
- `view_page` returns one PDF page or one PPTX slide as an image, only when the AI asks for it (a diagram, chart or equation).

| File type | Text | Images |
|---|---|---|
| PDF | `pymupdf` text per page, with tables drawn with lines as Markdown tables (amended 2026-12-27, below); `rapidocr-onnxruntime` OCR on pages with no text layer, and on embedded images on pages that have text (which ones: amended 2026-12-27, below) | Page rendered by PyMuPDF |
| PowerPoint | `python-pptx` per slide: title, text boxes, tables, equations, chart data, SmartArt text, speaker notes; OCR of embedded images | **LibreOffice headless** converts PPTX → PDF once, then PyMuPDF renders the slide. Fallback: the slide's embedded images |
| Word | `python-docx`: headings, paragraphs, text boxes, equations and tables in order; OCR of embedded images | Embedded images: every picture on the page as a separate image; EMF and WMF are left out with a note |
| Excel | `openpyxl`: each sheet as a Markdown table | None |
| ZIP | `zipfile`: listing; each inner file read by its own type through `inner_path` | Through `inner_path` |
| Code, txt, csv | As-is | None |
| Jupyter notebook | Code, markdown and text outputs in cell order; pictures and embedded data are named, not shown (amended 2026-12-23, below) | None |
| PNG/JPG | OCR of the whole image, with the same limits as embedded images (amended 2026-12-20, below) | Returned as an image |
| Video | None: MP4, MKV or WMV files under `/Uploads/`, returned as links only and never downloaded | None |

- Slide **text** never depends on LibreOffice.
- LibreOffice is installed in the single Docker image used by `web` and `worker`. It only runs in the worker.
- No Microsoft PowerPoint anywhere.
- **Amended 2026-12-19 (owner decision):** OCR also runs on **large embedded images** (for example screenshots of code or tables) in PDF pages that have a text layer, in PPTX slides and in DOCX files, so their text is readable in `read_file` and searchable. It shares the 5-minute per-file OCR budget and is English only ([T074](../tasks/T074-embedded-image-ocr.md)).
- **Amended 2026-12-20 (owner decision): standalone images.** Standalone PNG and JPG files are OCR'd too, so their text is readable in `read_file` and searchable. The same limits as embedded-image OCR ([T074](../tasks/T074-embedded-image-ocr.md)) apply: an image over 50 megapixels is not decoded or read (no text and no note, as for embedded images), OCR shares the 5-minute per-file budget, and it is English only. The text is stored as the page's text under `[Image text]`, and `ocr` stays false; if the budget runs out first, the page says the image was not read. `view_page` still returns the file itself.
- **Amended 2026-12-20 (owner decision): videos.** CMS videos are not Dacast links. They are MP4, MKV or WMV files under `/Uploads/` ([cms-reference](../engineering/cms-reference.md)). They are returned as links only and never downloaded, extracted or transcribed.
- **Amended 2026-12-20 (owner decision): Word pictures in `view_page`.** A Word page returns every picture on it as a separate image. EMF and WMF pictures, which PyMuPDF can't decode, are left out with a note saying so ([T040](../tasks/T040-view-page-tool.md)).
- **Amended 2026-12-23: what text extraction covers, and what it points to `view_page` for** ([T144](../tasks/T144-complete-file-reading.md)).
  - Jupyter notebooks (`.ipynb`) and `.text` files are read, alone and inside a ZIP.
  - PowerPoint and Word equations are read as one line of text, for example `x=(-b±√(b^2-4ac))/2a`, and text in the boxes PowerPoint wraps around them (`mc:AlternateContent`) is read once, from one branch.
  - `has_images` now also means a drawing worth looking at: in a PDF, a vector drawing with arrows, a plotted curve, scattered points, bars or a circuit (not boxes, table cells, backgrounds or shapes repeated on most pages); on a slide, a chart, SmartArt, an embedded object, a picture fill or a diagram made of arrows and connectors. A PDF page that draws too much to check (over 250,000 lines and shapes) is marked too.
  - PDF equations: superscripts and subscripts keep their order but lose their position (`E = mc2`). Fractions, sums, integrals and matrices are split over several lines with the fraction bar lost, in PDFs from LaTeX and from Word alike. There is no maths OCR; such pages are marked when they are extracted (`has_formula`) and `read_file` points to `view_page`.
  - When OCR reaches the 5-minute limit, the file is readable and names the pages not read, instead of failing as a whole.
- **Amended 2026-12-24 (owner decision): important pages come with the text** ([T145](../tasks/T145-lecture-images-with-text.md)). Whether a drawing was seen depended on the assistant opening it: in 14 days production answered 130 `read_file` calls and 2 `view_page` calls.
  - `read_file` attaches the images of up to 3 important pages of the part it returns, each after its page's text with a label that names the page. The number is one constant, `MAX_ATTACHED_IMAGES`; the images of one reply also stay under 4 MB.
  - It never waits for an image. Every other important page, and every page that may hold a drawing or wasn't checked yet, is listed at the end of the reply with its `view_page` call.
  - One rule decides, `extract/pdf_visuals.py`, for PDF pages and for slides (on the PDF LibreOffice makes of the deck): `important` (attached), `maybe` (listed) or `none`. The drawing signs of [T144](../tasks/T144-complete-file-reading.md) (`extract/drawings.py`) are part of it and give at most `maybe`, so no second rule can disagree. A slide with a chart, SmartArt or an embedded object is always important, and so is a PNG or JPG file. A picture of text under 25% of the page and under 300 px on a side, on a page that has text, makes its page at least `maybe`, so what may not be in the text is always named. Many of these are read since [T164](../tasks/T164-unread-pictures.md), and their pages are still named.
  - A Word page has no fixed look, so the rule judges its pictures, and the image attached is those pictures on one page.
  - The images are chosen and drawn in the background ([D12](D12-keep-originals-render-on-demand.md), amended the same day).
  - The cost is about 1,500 tokens an image, so at most about 4,500 on top of a part's 10,000 tokens of text. A switch turns it off without a new build ([operations](../engineering/operations.md#lecture-images-switch)).
- **Amended 2026-12-25 (owner decision): reading to the end gives every important image** ([T147](../tasks/T147-images-per-part.md)). With 3 images a reply, a full read of real course files attached 117 of 483 important pages; the rest depended on `view_page` again.
  - A part of `read_file` ends at the text limit or once it holds 8 important images (`MAX_ATTACHED_IMAGES`) or 4 MB of them, and the next call continues. The footer says how many are still to come. This replaces "up to 3" above.
  - It may wait up to 8 seconds for images the worker is about to make. This replaces "never waits" above.
  - A closing slide ("Thank you") is `maybe` at most.
  - A part costs at most about 12,000 tokens of images on top of its text. The whole file costs what its important images cost, about 1,500 tokens each.
- **Amended 2026-12-27 (owner request): tables drawn with lines in a PDF are Markdown tables** ([T150](../tasks/T150-pdf-tables.md)). A PDF only draws lines and puts words between them, so a table's text arrived as loose cells and the assistant had to guess their rows and columns.
  - `extract/tables.py` reads the lines the page draws and puts the page's own words in the cells between them. It reads tables with level and upright lines (or filled cells), and tables with level lines only, whose columns are the gaps between their texts.
  - The page's text stays PyMuPDF's; only a table's words are replaced, in their place. A table is used only when it holds exactly the words it replaces. An area that looks doubtful keeps its text as it was.
  - Tables without lines, in images or on turned pages are not read as tables.
  - The page's drawings, which were already read for the hints above, decide first whether its words are looked at. The number of lines, cells and words is limited per page, and a file stops looking for tables after 10 seconds.
  - Rejected: PyMuPDF's `find_tables` (it took boxes on slides for tables, dropped letters and changed text inside cells, and was slower), `pymupdf4llm` and MarkItDown (slower, glued words, worse equations, no page numbers).
- **Amended 2026-12-27: the OCR models are in the repository** ([T155](../tasks/T155-ocr-models.md)). OCR runs PP-OCRv6 instead of the PP-OCRv4 models bundled in the `rapidocr-onnxruntime` wheel, which glue words together and lose numbers.
  - Scanned pages use the "small" models, because OCR is the only text the AI gets there. Pictures use the faster "tiny" ones, and so does a scanned page on which "small" finds fewer than 3 lines, because "small" can miss a line that is almost alone.
  - The files (37.5 MB) are in `extract/models/`, so local development, CI and the Docker image use the same ones and nothing is downloaded, at build time or at runtime.
  - Their SHA-256 are checked in the image build and when a process that uses OCR starts. A missing or changed model stops it. The bundled models are never used instead.
  - RapidOCR's model for upside-down lines is off, because it also turned some upright lines over and lost them. A line read with low confidence is read again upside down, and the surer reading is kept.
  - They are made by PaddlePaddle, converted by RapidAI, and licensed under Apache-2.0. The licence and attribution are next to them.
- **Amended 2026-12-27 (owner request): each app gets what it can see** ([T149](../tasks/T149-fast-page-images.md)). The owner's tests in the real apps: Claude and ChatGPT see a page opened with `view_page`; ChatGPT doesn't see the images `read_file` attaches; Gemini's app sees neither.
  - The app is known from the name it registered with ([design-system](../engineering/design-system.md#what-each-app-gets)). ChatGPT gets text from `read_file`, with one `view_page` call for the part's important pages. Gemini's app gets no images: it is told which pages hold drawings, and to say so to the student instead of guessing. Every other app, Claude included, gets the images attached as before.
  - Google's public documentation doesn't say whether the Gemini app passes images in tool results to the model. This rests on the owner's test, so it is one line to change (`ai_apps.py`) if the app changes.
  - `view_page` opens several pages in one call, at most 8 images and 4 MB a reply.
  - While a file is in OCR, text that is ready doesn't wait for images. A part with only scanned pages does, and gets the images of its important pages before their text.
  - A first read of a PowerPoint file of 10 MB or more doesn't wait for images: converting it takes longer than the 8 seconds. A part where the extraction saw no picture or drawing doesn't wait either.
  - A closing slide with only "Questions?" and the presenters' names is `maybe` at most, like "Thank you".
- **Amended 2026-12-27 (owner decision): smaller pictures are read too** ([T164](../tasks/T164-unread-pictures.md)). Only pictures over 25% of the page or 300 px on both sides were read, so small diagrams, short pieces of code and small tables never reached the text or `search`.
  - `extract/embedded.py` holds one rule for PDF, PowerPoint and Word. Everything that was read still is. A smaller picture is read when it covers at least 1.25% of its page, is on at most 2 pages of the file, and its page has at most 20 pictures. On the first and last page it has to cover at least 5%, because that is where a logo is shown larger.
  - The size and the number of pages leave out logos, icons and bullets without looking at the picture, so they cost no OCR time. A few icons still get through and add nothing or a stray word.
  - Which pages are important, and so which images come with the text, still depends on large pictures only.
  - Rejected: a lower size limit alone (it read the logo of every title page), and dropping text that looks meaningless (too few cases to be worth a rule).
- **Amended 2026-12-27 (owner decision): text that can't be seen on a PDF page is marked** ([T165](../tasks/T165-hidden-text.md)). White words on white paper came as ordinary text, so an AI could follow words the student never saw.
  - `extract/hidden.py` marks text that is nearly white (247 of 255 or more in each colour) where every pixel of the drawn page under it is nearly white too. The text stays, and the page and one line in the server instructions ask the AI to tell the student about it.
  - A wrong mark is worse than a missing one. Text over a picture is never marked, because it can be the picture's text layer, and neither are fewer than 10 letters and digits on a page.
  - Only a page with nearly white text is drawn, once, and a file stops after 5 seconds.
  - Not found: text in another colour on the same colour, text covered by a shape or picture, tiny text and text outside the page.
  - PowerPoint and Word aren't checked. Their files don't say what is behind a text, and its colour usually comes from the theme or a table style, so it would need the drawn slide, which text never waits for.
  - Rejected: comparing colours in the file alone (most white text is on a dark shape), and removing the text (the student wouldn't learn it was there).
- **Licence (owner decision, 2026-12-20).** PyMuPDF, used here for PDF text, rendering and image decoding, is licensed under the GNU AGPL-3.0. The owner keeps PyMuPDF, so the project is licensed under the **GNU AGPL-3.0** ([`LICENSE`](../../LICENSE)). The service is hosted for students over the network and the repository will be public, so the AGPL's terms (source available to the users of the hosted service) are met by publishing this repository.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Text first, images on demand; LibreOffice for slides** | Cheap and searchable by default; diagrams still reachable; open-source renderer in the image | Large image (LibreOffice); conversion can be slow or imperfect for some decks | **Chosen** |
| B: Images only | Sees everything | 3–5× tokens; not searchable; poor on phones with limited context | Rejected |
| C: Text only | Cheapest | Diagrams and equations lost | Rejected |
| D: Microsoft PowerPoint / Office for rendering | Best fidelity | Windows-only, licensing, can't run in a Linux container | Rejected |
| E: Embedded slide images only (no LibreOffice) | No extra dependency | Misses shapes, SmartArt, layout and text drawn on slides | Kept as fallback only |
| F: OCR every PDF page | Uniform | Slow and noisy on pages that already have text | Rejected; OCR on pages without text, plus large embedded images and standalone PNG/JPG files only |

## Consequences

- **Positive:** Most questions are answered from text at low token cost; the AI looks at a diagram only when it matters. Text from all files feeds full-text search ([P05](../prd/P05-search-and-sync.md)).
- **Negative / trade-offs:** The Docker image grows by several hundred MB. LibreOffice conversion and OCR are CPU-heavy, so they run only in the worker, never in a tool call's request path ([D09](D09-web-owns-cms-worker-has-no-credentials.md)). Rendering fidelity for unusual decks may be imperfect. Because of PyMuPDF, the whole project is AGPL-3.0: anyone running a modified copy as a network service must offer its source to its users.
- **Follow-up work:** Extractor and renderer tests with small generated files inside the Docker image (M4).

## Evidence

- Token estimates (300–500 per text page vs about 1,500 per image) are from the plan; to be confirmed in M4.

## Open points

None.

Resolved (2026-12-19):
- Rendering is on demand, and in advance for important pages since 2026-12-24; originals are kept ([D12](D12-keep-originals-render-on-demand.md)).
- Timeouts: LibreOffice conversion 2 minutes per file; OCR 5 minutes per file. A conversion that timed out or was killed (out of memory) is tried again when a slide is asked for some minutes later, and counts as the deck's own failure after the third time ([T149](../tasks/T149-fast-page-images.md)).
- OCR language: English only for now (Arabic may be added later).
- `read_file` waits 20 seconds before returning `still_processing`.
- `view_page` images: PNG at about 150 DPI, with the long side about 1600 px; PPTX slides are scaled to the same long side. ([T037](../tasks/T037-pdf-page-rendering.md) Q2)
- Embedded-image OCR ([T074](../tasks/T074-embedded-image-ocr.md) Q1–Q3): an image is large if it covers at least about 25% of the page or slide area, or is at least 300×300 px (pixel size only for DOCX). Smaller ones are read too since [T164](../tasks/T164-unread-pictures.md). Its text is appended to the page or slide under `[Image text, page n]` / `[Image text, slide n]`, or placed where the image appears in DOCX under `[Image text]`, and stored in `file_pages.text` (no schema change; `ocr` still means the whole page came from OCR). Within the 5-minute budget, pages with no text layer come first, then images in page order; images not reached are skipped and `read_file` says so.

## Related

- PRDs: [P04](../prd/P04-file-reading.md)
- TDRs: [D06](D06-shared-file-cache-access-rule.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md)
- Engineering: [architecture](../engineering/architecture.md#file-reading-flow), [testing](../engineering/testing.md)
