---
id: T096
title: Read-only portal postback rule
status: In Review
milestone: M12
related_prds: [P11, P08]
related_decisions: [D16, D08]
depends_on: [T088, T089]
pr: "https://github.com/pierreofficial/mcp-giu/pull/211"
issue: 194
---

# T096: Read-only portal postback rule

**Related:** [P11](../prd/P11-student-portal.md) (R14, user story 7), [D16](../tdr/D16-portal-access.md) (read-only postbacks, open points 1 and 5), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [security: request allow-list](../engineering/security.md#request-allow-list), [testing: security and isolation tests](../engineering/testing.md#security-and-isolation-tests)  
**Depends on:** [T088](T088-portal-client.md), [T089](T089-portal-allow-list.md)

## What

If [D16](../tdr/D16-portal-access.md) accepts read-only postbacks (recommended option C), the portal allow-list accepts a POST only when it is an exact, reviewed dropdown selection, built by the portal client from the page it just read.

## Why

Per-course grades, per-session attendance, the transcript and previous-semester grades are only shown after choosing from a dropdown. Every postback is blocked today ([D16](../tdr/D16-portal-access.md)).

## How

1. The owner decides the postback option (Q1) and D16 is updated. With option A, this task and M12 close as "won't do".
2. Supervised layout check (Q2): the owner opens each detail page once with their own account (one GET and one selection) and notes the fields and table IDs. The saved HTML stays outside the repository; the M12 tools' fixtures are synthetic copies of the structure with fake values. Record the layouts in the cms-reference portal section.
3. Add the allowed postbacks as exact `(page path, __EVENTTARGET)` pairs: `(CheckGrade_m.aspx, smCrsLst)`, `(ClassAttendance_ViewStudentAttendance_b.aspx, DDL_Courses)`, `(Transcript_m.aspx, stdYrLst)` and the two chained dropdowns on `CheckGradePreviousSemester_m.aspx` (names confirmed in step 2).
4. Add a `select(page, target, value)` call to the portal client that:
   - reads the page with GET first (in the same session);
   - takes `__VIEWSTATE`, `__VIEWSTATEGENERATOR` and `__EVENTVALIDATION` from that page, with an empty `__EVENTARGUMENT`;
   - checks that `value` is one of the dropdown's `<option>` values;
   - sends a body with exactly those fields and the dropdown field, nothing else.
5. Extend the portal `check_request` so a POST passes only with an allowed pair and exactly that field set. The deny list keeps winning.
6. Update [security](../engineering/security.md#request-allow-list), cms-reference and D16.

## Acceptance criteria

- [x] D16 records the decision, and the layouts are recorded in cms-reference. Evidence: [D16](../tdr/D16-portal-access.md) decision 10 and open points 1 and 5; [cms-reference: read-only postbacks](../engineering/cms-reference.md#student-portal-read-only-postbacks) and its detail pages (structure only).
- [x] Each allowed pair passes with the exact field set (test). Evidence: `test_each_allowed_pair_passes_with_exactly_its_fields`, `test_the_allowed_pairs_are_exactly_the_four_pages`, `test_select_sends_only_the_state_and_the_dropdown`, `test_chained_steps_post_the_course_from_the_season_page` in `tests/unit/test_portal_postback.py`.
- [x] Blocked (tests): an extra field of any kind, a button or submit field, an unknown `__EVENTTARGET`, an allowed target on another page, a value not in the page's options, a POST with no GET before it in the session, the second chained step without the first, and any deny-list page. Evidence: `test_any_extra_field_blocks_the_postback`, `test_a_body_that_is_not_exactly_the_postback_is_blocked`, `test_an_unknown_target_or_a_button_target_is_blocked`, `test_an_allowed_target_on_another_page_is_blocked`, `test_a_grant_for_another_page_is_blocked`, `test_a_value_not_offered_is_refused_before_any_post`, `test_a_post_without_a_grant_is_blocked`, `test_the_chained_step_needs_the_page_from_the_first_step`, `test_the_chained_step_alone_is_blocked_before_any_request`, `test_the_deny_list_wins_over_a_postback_rule`, `test_denied_names_in_the_body_win_over_a_grant`, `test_a_locked_transcript_raises_without_posting`.
- [x] A blocked postback is counted, logged with the method and path only, and alerts (test). Evidence: `test_a_blocked_postback_is_counted_and_logs_method_and_path_only`, `test_select_refuses_pairs_off_the_list_without_a_request`; the postback costs one per-user and one global slot: `test_a_postback_takes_one_rate_limit_and_one_global_portal_slot`.
- [x] The CMS allow-list is unchanged (its tests still pass). Evidence: `cms/allow_list.py` is not in the diff; `tests/unit/test_cms_allow_list.py` and the portal allow-list tests pass.

## Blockers

None. D16 open points 1 and 5 are resolved (owner, 2026-12-21); [T088](T088-portal-client.md) and [T089](T089-portal-allow-list.md) are done.

## Notes for T097–T100

- **Call:** `await ctx.portal_select(path, (target, value), ...)` returns the portal's answer to the last selection (a `requests.Response`). Pass one step, or two for the chained `CheckGradePreviousSemester_m.aspx` (season, then course) in one call: the course step needs the page the season step returned, in the same session. The allowed pairs are `ALLOWED_POSTBACKS` in `portal/allow_list.py`; `tests/fake_portal.py` has path, target and placeholder constants.
- **Choosing:** `value` is an option value, or a function that gets the dropdown's `Option(value, text)`s (the placeholder included: skip it) and returns one (or None), so a tool can match a course or season by its text. None, or a value not in the options, raises `PortalSelectionError` (its `.options` lists what is there; mapped to `not_found`).
- **Cost:** GET and POST are one request each (per-user limit and global portal cap): two per selection, three for the chained page, plus the session bootstrap on a cold session.
- **Errors:** a disabled dropdown raises `PortalSelectionLocked` before any POST (mapped to `service_closed`); a `SystemMessage.aspx` redirect is `PortalServiceClosed`; a changed page (no dropdown, no state fields) is `LayoutChanged`.
- **Fake portal:** `fake.serve_detail_pages(FakeDetailData(...))` serves the four pages with synthetic data (`FakeGradeCourse`/`FakeGradeRow`, `FakeAttendanceCourse`/`FakeSession`, `FakeStudyYear`, `FakeSeason`; `transcript_locked=True` by default). `accepted_postbacks` and `rejected_postbacks` record what reached it; a postback it would not accept gets a 500.
- **T097:** only the grade table header was seen live; rows are assumed to be four `td` cells.
- **T099:** the study-year dropdown was disabled live (staff evaluations pending), so the result layout is a placeholder (`ContentPlaceHolder1_transcriptGrid` in the fake). Check it live once the dropdown is enabled and update the fake and cms-reference. While locked, the tool must report the lock (the client raises `PortalSelectionLocked`) and never post.
- **T100:** the course step (step 2) was not verified live (the seasons tried had no courses); it is assumed to match `CheckGrade_m.aspx`. Check it live.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Are read-only postbacks allowed, and how ([D16](../tdr/D16-portal-access.md) options A–D)? Suggested: option C, the strict per-page allow-list of exact postbacks with no button or other fields. | Answered (owner, 2026-12-21) | Option C, as written in D16; D08's CMS rule is unchanged (the exception is portal-only). |
| Q2 | Who does the supervised layout check, and when? Suggested: the owner, once at the start of M12, with their own account, keeping the HTML outside the repository. | Answered (owner, 2026-12-21) | The owner authorized the agent to do it on 2026-12-21 with the owner's account: one GET and one minimal selection per page (16 requests in all), browser User-Agent, HTML kept outside the repository, only structure recorded ([cms-reference](../engineering/cms-reference.md#detail-pages-structure-only)). The transcript dropdown was disabled and the previous-semester course step had no courses; both are left for T099 and T100. |
| Q3 | What if the portal rejects a body without the page's other fields (event validation)? Suggested: that pair stays blocked; other fields are never added. | Answered (owner, 2026-12-21) | As suggested. The portal accepted the minimal body on every page checked. |
| Q4 | How does a postback count against the rate limit? Suggested: as one request, like any other; a postback tool costs at least two (GET and POST). | Answered (owner, 2026-12-21) | As suggested. |
