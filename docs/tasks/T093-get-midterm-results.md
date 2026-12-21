---
id: T093
title: Grade access opt-in and get_midterm_results tool
status: Done
milestone: M11
related_prds: [P11, P08, P07]
related_decisions: [D16]
depends_on: [T088]
pr: "https://github.com/pierreofficial/mcp-giu/pull/208"
issue: 191
---

# T093: Grade access opt-in and get_midterm_results tool

**Related:** [P11](../prd/P11-student-portal.md) (R8, R9, R13, user stories 4 and 8, Q2), [P08](../prd/P08-privacy-and-trust.md), [P07](../prd/P07-student-login-and-onboarding.md), [D16](../tdr/D16-portal-access.md) (decisions 6, 7)  
**Engineering:** [design-system: login and consent page](../engineering/design-system.md#login-and-consent-page), [design-system: privacy page](../engineering/design-system.md#privacy-page), [data-model](../engineering/data-model.md)  
**Depends on:** [T088](T088-portal-client.md)

## What

- A per-student **grade access** setting, off by default, that every grade tool checks before any request. Since [T109](T109-tool-annotations-grades-default.md) the consent page shows the grades box ticked (opt-out); the stored setting is still off unless a sign-in sends the box ticked.
- `get_midterm_results`, which returns the midterm percentage per course when grade access is on.

## Why

Grades are the most sensitive data the server would read. Students should choose to share them with their AI assistant ([D16](../tdr/D16-portal-access.md) decision 7). The M12 grade tools reuse the same setting.

## How

1. Store grade access as decided in Q1 (a migration), and add the "Let my assistant read my grades" box to the consent page (unchecked at first; ticked by default with opt-out since [T109](T109-tool-annotations-grades-default.md)) ([T053](T053-login-page.md)), with one plain sentence on what it means.
2. Add one guard, used by every grade tool, that runs before any portal request. Without grade access, the tool returns the message from Q3 and sends nothing.
3. Turning grade access off, as decided in Q2, deletes the student's cached grade pages.
4. Read `/GIUb/EXTStudent/CheckGrade_m.aspx` with a plain GET (no course selection) and parse `ContentPlaceHolder1_midDg` (Course, Percentage). A missing table when the page isn't empty raises `layout_changed`.
5. Return one line per course with its percentage. With no rows, say that no midterm results are published yet.
6. Cache per user with the TTL from Q4, only while grade access is on; `refresh: true`.
7. Update the privacy page and P08's stored-data table: the portal data the server reads and caches, and the grades box ([T070](T070-privacy-and-risk-page.md)).
8. Synthetic fixtures; isolation suite; tool lists.

## Acceptance criteria

- [x] A new connection has grade access off; checking the box turns it on (`test_grade_access_is_off_when_the_student_unticks_the_box`, renamed in [T109](T109-tool-annotations-grades-default.md), `test_ticking_the_grades_box_turns_grade_access_on`, `test_each_sign_in_sets_grade_access_and_turning_it_off_deletes_cached_grades`). Stored as `users.grade_access_at`, migration `0016`.
- [x] With grade access off, `get_midterm_results` sends no portal request and returns the Q3 message (`test_with_grade_access_off_nothing_is_read`, `test_a_cached_result_is_not_shown_once_access_is_off`).
- [x] With grade access on, the fixture returns every course and percentage (`test_lists_every_course_with_its_percentage`, `test_parses_every_course_in_the_portals_order`); cached 30 minutes per user, `refresh: true` reads again (`test_results_are_cached_for_thirty_minutes_and_refresh_reads_again`).
- [x] Turning grade access off deletes the cached grade pages (`test_each_sign_in_sets_grade_access_and_turning_it_off_deletes_cached_grades`, and in dev mode `test_dev_mode_grade_access_off_deletes_the_local_users_cached_grades`).
- [x] A changed layout returns `layout_changed` (`test_a_changed_page_is_a_layout_change`, `test_a_changed_page_is_layout_changed_and_not_cached`); the isolation suite covers the tool (`test_midterm_results_and_grade_access_are_per_student`).
- [x] The consent page shows the box (unticked in T093; ticked by default with opt-out since [T109](T109-tool-annotations-grades-default.md)), and the privacy page and P08 list the portal data and the opt-in ([design-system](../engineering/design-system.md#privacy-page) item 7, [P08](../prd/P08-privacy-and-trust.md) D12; the privacy page itself is built in [T070](T070-privacy-and-risk-page.md)).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Is grade access per student or per connection? Suggested: per student (a timestamp on the user, set from the latest login), so every AI client of that student behaves the same. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Per student: a timestamp on the user, set or cleared by the latest login, so every AI client of that student behaves the same. |
| Q2 | How does a student turn grade access off later? Suggested: reconnect with the box unchecked (since [T109](T109-tool-annotations-grades-default.md), untick the pre-ticked box); disconnecting the last connection deletes all personal data anyway ([P07](../prd/P07-student-login-and-onboarding.md) R16). No MCP tool may change it, so the assistant can't turn it on by itself. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Reconnect with the box unchecked; disconnecting the last connection deletes all personal data anyway. No MCP tool can change it. |
| Q3 | What does a grade tool return with grade access off? Suggested: a normal message, not an error: "Grade access is off. To let your assistant read your grades, reconnect the connector and tick the grades box." | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. A normal message, not an error: "Grade access is off. To let your assistant read your grades, reconnect the connector and tick the grades box." |
| Q4 | Cache TTL for grades? Suggested: 30 minutes, per user only, never shared. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. 30 minutes, per user only, never shared. |
| Q5 | Does P08 treat grades as a separate category on the privacy page ([P11](../prd/P11-student-portal.md) Q2)? Suggested: yes, listed on their own line with the opt-in; the owner confirms the wording. | Answered | Suggested answer accepted, owner started M11 on 2026-12-20. Yes: grades have their own line on the privacy page and in P08, with the opt-in. |
