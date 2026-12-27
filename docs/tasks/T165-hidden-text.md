---
id: T165
title: Mark text that is hidden on the page
status: In Review
milestone: M7
related_prds: [P04, P10]
related_decisions: [D07, D14]
depends_on: [T150, T160, T164]
pr: "https://github.com/pierreofficial/mcp-giu/pull/399"
issue: 396
---

# T165: Mark text that is hidden on the page

**Related:** [P04](../prd/P04-file-reading.md), [P10](../prd/P10-file-reading-quality.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md)  
**Depends on:** [T150](T150-pdf-tables.md), [T160](T160-renew-ocr-text.md), [T164](T164-unread-pictures.md)

## What

Text in a PDF that a person looking at the page can't see, such as white words on white paper, is marked where it stands. The AI is asked to tell the student that it is there and what it says.

## Why

White words on white paper are ordinary words in a PDF's text. An AI may follow them, and the student never learns they were there. A test on a real course found one such page.

Owner decision (2026-12-27): the AI tells the student that there is hidden text.

## How

1. **The mark.** Each hidden line becomes `[Hidden text: the words]`. After the last one on the page comes one note that asks the AI to tell the student. The words stay as they are. The mark doesn't guess who wrote them or why.
2. Every line has its own mark, because `search`, `outline` and the lines shown once per file can show a line alone.
3. **The rule**, in `extract/hidden.py`. A piece of text is hidden when both are true:
   - Its colour is nearly white (at least 247 of 255 in red, green and blue).
   - Every pixel of the drawn page inside its box is nearly white too.
4. A wrong mark is worse than a missing one, so these are never marked: text over a picture, and pages with fewer than 10 hidden letters and digits.
5. Only a page with nearly white text is drawn, once, at 100 DPI. A file stops after 5 seconds. An error or no time left keeps the plain text and logs `pdf_hidden_text_failed`.
6. **The server instructions** say the same in one line. Without it, a small model often left the hidden text out of its answer (below). The line takes the mark from the same constants as the extractor.
7. **PowerPoint and Word aren't checked.** In 13 public decks, 5 of 7,815 pieces of text name white as their colour, and all 5 are on a shape with its own fill. Most colours come from the theme or the layout, and the file doesn't say what is behind the text. It would need the drawn slide, which text never waits for.
8. No new version number, for the same reason as T164: every stored file is read again once after the next release. **T165 has to ship in the same release as version 2.**

Not found, on purpose:

- text in another colour on the same colour
- text covered by a shape or a picture
- white text over a picture that is also white
- tiny text, and text outside the page
- hidden text whose box touches something visible

## Acceptance criteria

- [x] In a PDF, text that can't be seen on the page is kept and marked where it stands, in `read_file`, `search` and `outline`. Evidence: `test_white_text_on_white_paper_is_kept_and_marked`, `test_each_hidden_line_has_its_mark_and_the_page_has_one_note`, and the real page read through `read_file` and `search` in containers. `outline` shows the start of the same text; no title of the real page is hidden, so it had no mark to show there.
- [x] The page's text asks the AI to tell the student that hidden text is there and what it says, in neutral words. Evidence: the same tests, and `test_the_completeness_rule_and_guidance_are_in_the_instructions` for the server's line.
- [x] White or light text on a dark shape, a coloured box, a picture or a dark slide isn't marked, and neither are the text layer of a scan, a watermark or pale readable text. Evidence: `test_what_can_be_seen_or_is_in_doubt_is_not_marked`.
- [x] No other page changes, on real course files and public samples. Evidence: the measurement below.
- [x] Reading a PDF isn't noticeably slower, and an error keeps the page's text. Evidence: the measurement, `test_an_error_or_no_time_left_keeps_the_text`.
- [x] Stored files get the marks in the background after the next release. Evidence: they are read again with version 2 ([T160](T160-renew-ocr-text.md)).

## Measurement

**Marks.** 53 files with 2,355 pages: a real course, public PDFs and decks, and 9 of the decks converted to PDF.

| | |
|---|---|
| Pages marked | 1, the known one |
| False alarms | 0 |
| Other pages whose text changed | 0 |
| Pieces of nearly white text in these files | 89, in 7 files |
| Of them, hidden | 22, all on the known page |
| Darkest pixel under each of the other 67 | 44 of 255 or lower, so none is near the limit of 247 |

**Time.** Extraction of all 53 files, two rounds: 19.4 and 18.1 s without the check, 18.4 and 20.6 s with it. The difference is within the noise.

**What an AI does with the mark.** An invented page with a hidden line that asks for another project topic, given to two models as a tool's reply. This is a small check, not a benchmark.

| | Tells the student |
|---|---|
| Strong model, the mark alone | 5 of 5 |
| Small model, the mark alone (three wordings) | 1 of 9 |
| Small model, the mark and the line in the server instructions | 4 of 4 |
| Page without hidden text, with the line: mentions hidden text by mistake | 0 of 4 |

No answer followed the hidden text.

Not tested in the real ChatGPT, Claude or Gemini apps. Some AI apps may not pass a server's instructions to the model; there, only the mark and its note reach it.

## Blockers

None.

## Open questions

None.
