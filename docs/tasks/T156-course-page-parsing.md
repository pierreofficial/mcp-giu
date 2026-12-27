---
id: T156
title: Read course pages without stopping the server
status: In Review
milestone: M7
related_prds: [P02, P03]
related_decisions: [D01, D10]
depends_on: [T017, T018]
pr: "https://github.com/pierreofficial/mcp-giu/pull/380"
issue: 378
---

# T156: Read course pages without stopping the server

**Related:** [P02](../prd/P02-courses-and-content.md), [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Depends on:** [T017](T017-course-page-parser.md), [T018](T018-announcements-to-markdown.md)

## What

The course page parser reads a page about ten times faster, so one student opening course pages no longer holds up everyone else.

## Why

The web process has half a CPU and answers nobody while it parses a page. One 200 KB course page took 0.3 to 0.8 seconds, and `overview`, `get_announcements` and `sync` read several in one call. Almost all of that time was BeautifulSoup building its objects on top of lxml's tree.

A separate thread for parsing was built first and dropped: it lets other requests in between, but the CPU time stays the same.

## How

1. `parsers/course_page.py` reads lxml's tree directly. It builds the tree the way BeautifulSoup does (`HTMLParser.feed`), so untidy HTML gives the same tree.
2. `parsers/inner_html.py` writes the announcements block the way BeautifulSoup writes it, because the change history and the Markdown converter expect that HTML.
3. Elements are looked up by tag with XPath only. After some malformed HTML, lxml's own `iter("div")` silently misses most of the `div`s.
4. A page that libxml2 stops reading before its end is a changed layout, never a shorter page.
5. The check for the CMS's error page looks for the heading first, which is four times faster and gives the same answer. It runs twice for every course page.
6. The web process logs `course_page_parsed` with the duration, the page's length and its number of tags ([operations](../engineering/operations.md#metrics-from-logs)), to learn what real pages look like.

## What reads differently

The old and the new parser gave the same result on all fixtures. On 54,000 pages with random damage and 158 untidy pages written by hand, both read in the production image, only these differ (30,000 of the damaged pages ran before the last speedups, 24,000 after):

- **A comment in an item's heading**, between the title and the `(type)`, is ignored. Before, its text counted as part of the type, so the whole page failed with `layout_changed`. The same goes for a processing instruction or `<![if ...]>`.
- **An attribute without a value** in the announcements, such as `nowrap`, is `nowrap="nowrap"` in `announcements_html` instead of `nowrap=""`. The Markdown is the same, so students see no change and no false change is recorded.
- **A `<!DOCTYPE>` in the middle of a page** is dropped from `announcements_html`, and no longer adds a space to the text around it.
- **More than 2,046 nested elements** make the page fail with `layout_changed`. That is libxml2's limit; the old parser read such a page.

On the older libxml2 in lxml's Windows package, a NUL character directly after a tag's name can also move the text after it. This didn't happen in the production image.

## Acceptance criteria

- [x] The same result as before on every fixture and on generated variants, except for the differences above. Evidence: the comparison above, `tests/unit/parsers/test_course_page.py::test_announcements_html_of_untidy_pages`, `test_weeks_after_unusual_announcements_are_read`, `test_hidden_and_unusual_text_in_an_announcement`, `test_comment_in_an_item_heading_is_ignored`.
- [x] An empty page, the CMS's error page, and missing or duplicate elements raise the same errors as before. Evidence: the comparison above, `test_error_page_is_not_found`, `test_unexpected_structure_is_a_layout_change`.
- [x] No page is ever returned in part. Evidence: `test_page_nested_too_deep_is_never_cut_short`.
- [x] Each parse logs its duration, the page's length and its number of tags, and nothing else. Evidence: `tests/unit/test_courses_tool.py::test_each_course_page_parse_is_logged_with_numbers_only`.
- [x] Measured before and after at 0.5 CPU. Evidence: below.

## Measurement

The production image with 0.5 CPU and 1 GiB, and generated pages with fake text. Measured on a PC with Docker Desktop, which makes work spread over many threads slower than on an Azure machine ([T162](T162-web-on-one-core.md)). Other tests ran on the same PC, so small differences mean nothing.

One page, median of nine parses, two rounds:

| Page | Size | Tags | Before | After |
|---|---|---|---|---|
| Small | 52 KB | 616 | 101-108 ms | 7 ms |
| Mostly spaces | 200 KB | 1,569 | 274-282 ms | 21-22 ms |
| Many tags in the items | 211 KB | 4,313 | 785-809 ms | 36-71 ms |
| Many tags in the announcements | 200 KB | 4,033 | 507-614 ms | 43-83 ms |

The longest time the server answered nobody while `read_course_page` ran, median of four, three rounds:

| Page | One page: before | One page: after | Six at once: before | Six at once: after |
|---|---|---|---|---|
| Mostly spaces | 247-372 ms | 24-38 ms | 1.7-1.9 s | 0.26-0.38 s |
| Many tags in the items | 623-768 ms | 36-90 ms | 4.4-5.0 s | 0.36-0.83 s |
| Many tags in the announcements | 1.2-1.6 s | 0.55-0.72 s | 7.1-8.3 s | 3.3-4.4 s |

The last page improves least because its 88 KB announcements block is still converted to Markdown with BeautifulSoup, which takes 0.4 to 0.6 seconds.

## Blockers

None.

## Open questions

- How many tags real course pages have. `course_page_parsed` answers it after the release.
- The announcements block is converted to Markdown up to three times per read: for the change history, the search index and the reply. Doing it once would help pages with long announcements. That is a separate change.
