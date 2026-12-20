from giu_cms_mcp.announcement_diff import ONLY_FORMATTING, diff_announcements

OFFICE_HOURS = (
    "TA office hours:\n"
    "\n"
    "| TA | Day | Room |\n"
    "|---|---|---|\n"
    "| Dr. Ahmed | Sun 10 | C0.001 |\n"
    "| Eng. Sara | Mon 12 | C0.002 |"
)


def test_equal_versions_have_no_diff() -> None:
    assert diff_announcements(OFFICE_HOURS, OFFICE_HOURS) is None


def test_a_changed_table_cell_is_one_line_for_its_row() -> None:
    new = OFFICE_HOURS.replace("Sun 10", "Tue 12")

    assert diff_announcements(OFFICE_HOURS, new) == "- Dr. Ahmed row: Sun 10 → Tue 12"


def test_a_row_with_several_changed_cells_lists_only_those_cells() -> None:
    new = OFFICE_HOURS.replace("Sun 10 | C0.001", "Tue 12 | C0.003")

    assert diff_announcements(OFFICE_HOURS, new) == (
        "- Dr. Ahmed row: Sun 10 \\| C0.001 → Tue 12 \\| C0.003"
    )


def test_added_and_removed_rows_and_a_changed_header() -> None:
    new = (
        "TA office hours:\n"
        "\n"
        "| TA | Day | Hall |\n"
        "|---|---|---|\n"
        "| Dr. Ahmed | Sun 10 | C0.001 |\n"
        "| Eng. Omar | Wed 8 |  |"
    )

    assert diff_announcements(OFFICE_HOURS, new) == (
        "- Header row: TA \\| Day \\| Room → TA \\| Day \\| Hall\n"
        "- Removed row: Eng. Sara \\| Mon 12 \\| C0.002\n"
        "- Added row: Eng. Omar \\| Wed 8 \\| (empty)"
    )


def test_text_lines_are_added_removed_and_changed() -> None:
    old = (
        "# Quiz 1\n"
        "\n"
        "Quiz 1 is on Sunday.\\\n"
        "Bring a calculator.\n"
        "\n"
        "- Lab 3 is cancelled."
    )
    new = (
        "# Quiz 1\n"
        "\n"
        "Quiz 1 is on Tuesday.\\\n"
        "Bring a calculator.\n"
        "\n"
        "- Lab 4 moved to room C7.\n"
        "- Office hours are online."
    )

    assert diff_announcements(old, new) == (
        "- Changed: Quiz 1 is on Sunday. → Quiz 1 is on Tuesday.\n"
        "- Removed: Lab 3 is cancelled.\n"
        "- Added: Lab 4 moved to room C7.\n"
        "- Added: Office hours are online."
    )


def test_a_new_table_and_an_emptied_block() -> None:
    assert diff_announcements("", OFFICE_HOURS) == (
        "- Added: TA office hours:\n"
        "- Added table: TA \\| Day \\| Room\n"
        "- Added row: Dr. Ahmed \\| Sun 10 \\| C0.001\n"
        "- Added row: Eng. Sara \\| Mon 12 \\| C0.002"
    )
    assert diff_announcements(OFFICE_HOURS, "") == (
        "- Removed: TA office hours:\n- Removed table: TA \\| Day \\| Room"
    )


def test_only_formatting_changes_say_so() -> None:
    assert diff_announcements("A\n\nB", "A\nB") == ONLY_FORMATTING


def test_escaped_pipes_stay_inside_their_cell() -> None:
    old = "| Key | Value |\n|---|---|\n| a \\| b | 1 |"
    new = "| Key | Value |\n|---|---|\n| a \\| b | 2 |"

    assert diff_announcements(old, new) == "- a \\| b row: 1 → 2"
