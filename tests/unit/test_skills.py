"""The study skills' text (T148)."""

import pytest

from giu_cms_mcp.ai_apps import ImageMode
from giu_cms_mcp.skills import MAX_SKILL_TOKENS, SHARED, SKILLS, rules
from giu_cms_mcp.tools.compact import estimate_tokens


@pytest.mark.parametrize("name", SKILLS)
def test_a_skill_is_short_and_repeats_no_shared_rule(name: str) -> None:
    text = SKILLS[name].text

    assert estimate_tokens(text) <= MAX_SKILL_TOKENS
    assert not set(SHARED.splitlines()) & set(text.splitlines())
    assert "view_page" not in text


@pytest.mark.parametrize("name", [n for n, skill in SKILLS.items() if skill.reading])
@pytest.mark.parametrize(
    ("mode", "present", "absent"),
    [
        ("attached", "look at the attached images", "copy the view_page call"),
        ("on_request", "copy the view_page call", "attached images"),
        ("none", "don't call view_page", "attached images"),
    ],
)
def test_the_rule_on_drawings_fits_what_the_app_shows(
    name: str, mode: ImageMode, present: str, absent: str
) -> None:
    text = rules(name, mode)

    assert present in text
    assert absent not in text
    assert "{" not in text


def test_the_grades_rules_leave_out_the_ones_for_reading_lectures() -> None:
    """`SHARED` lets the AI add general knowledge, which must not reach a grade."""
    text = rules("grades")

    assert text == f"**Rules for this task (grades)**\n\n{SKILLS['grades'].text}"
    assert "never another university's rules or general knowledge" in text
