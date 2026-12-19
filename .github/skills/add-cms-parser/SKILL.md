---
name: add-cms-parser
description: Use when adding or changing a parser for a GIU CMS page or PageMethod response (home, courses list, course page, notifications, notification detail, group chat), or when fixing a parser after the CMS changed its HTML. Covers synthetic fixtures, structure checks, LayoutChanged, the "does not exist" page and the request allow-list.
---

# Add or change a CMS parser

Parsers turn CMS HTML (or a PageMethod JSON response) into typed Python objects. They never make requests themselves. Read these first:

- [docs/engineering/cms-reference.md](../../../docs/engineering/cms-reference.md): pages, URLs, selectors, PageMethods, error-page detection, allow-list.
- [docs/engineering/testing.md](../../../docs/engineering/testing.md#fixtures): fixture rules.
- [docs/engineering/security.md](../../../docs/engineering/security.md#request-allow-list): allow-list rules.

## Steps

1. **Find the page in `cms-reference.md`.** Note the URL pattern, the elements the parser relies on (IDs, classes, nesting) and any open items. If the page or request is not documented, document it there first (structure only, no real content).
2. **Check the allow-list.** The request that fetches the page must already be allowed ([T08](../../../docs/tdr/T08-read-only-request-allow-list.md)). If it isn't:
   - GETs outside `/apps/student/*.aspx` or `/Uploads/...` and any new POST need a TDR or a TDR update first. Do not widen the allow-list in the same PR without that.
   - Never add `Goajax2`, `senddata1`, `DeleteaPost`, SignalR or any postback.
3. **Write synthetic fixtures** in `tests/fixtures/cms/<page>/` (see [testing](../../../docs/engineering/testing.md#fixtures)):
   - `normal`, `empty`, `edge` (tables, Arabic text, long text), `does_not_exist`, `layout_changed`.
   - Hand-written from the documented structure. Fake names (`Student One`, `Dr. Example`), fake text. Course and season IDs and URL patterns are fine.
   - **Never** paste HTML saved from the live CMS, even "cleaned".
4. **Write the parser** in `parsers/<page>.py`:
   - Input: HTML string (or JSON). Output: typed objects (dataclasses or Pydantic models). No I/O, no logging of content.
   - First, run error-page detection: the CMS returns HTTP 200 with "does not exist" for missing pages ([cms-reference](../../../docs/engineering/cms-reference.md#error-page-detection)). Raise `NotFound`.
   - **Structure check:** assert every element the parser needs exists. If one is missing, raise `LayoutChanged(page="<page>")` with no HTML and no user data in the message. Never return empty results silently.
   - Extract IDs (`courseId`, `seasonId`, `contentId`, `notificationId`) as integers.
   - Announcements: convert to Markdown **as-is**, keeping tables as tables, links and emphasis ([P03](../../../docs/prd/P03-announcements-notifications.md)). Don't summarise or interpret.
   - Normalise whitespace; keep Arabic text intact.
5. **Write tests** in `tests/unit/parsers/test_<page>.py`: one per fixture; the `layout_changed` fixture raises `LayoutChanged`; the `does_not_exist` fixture raises `NotFound`.
6. **Run the tests**, then optionally check against the live CMS following the [live-cms-testing skill](../live-cms-testing/SKILL.md). If live differs from your fixtures, update the docs and write a new synthetic fixture. Do not save the live page.
7. **Update docs:** `cms-reference.md` (selectors, open items closed), and the PRD if behaviour changed.
8. Run the [pre-PR security check](../pre-pr-security-check/SKILL.md) and open a PR.

## Checklist

- [ ] Page and selectors documented in `cms-reference.md`
- [ ] The fetch request is on the allow-list (no new write-like requests)
- [ ] Fixtures are synthetic and cover normal, empty, edge, does-not-exist and layout-changed
- [ ] Parser does no I/O and logs no content
- [ ] Missing elements raise `LayoutChanged`, never empty results
- [ ] "Does not exist" pages raise `NotFound`
- [ ] Announcement tables stay Markdown tables
- [ ] Tests pass; docs updated
