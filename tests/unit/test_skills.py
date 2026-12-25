"""The study skills' text (T148)."""

import pytest

from giu_cms_mcp.skills import MAX_SKILL_TOKENS, SHARED, SKILLS
from giu_cms_mcp.tools.compact import estimate_tokens


@pytest.mark.parametrize("name", SKILLS)
def test_a_skill_is_short_and_repeats_no_shared_rule(name: str) -> None:
    text = SKILLS[name].text

    assert estimate_tokens(text) <= MAX_SKILL_TOKENS
    assert not set(SHARED.splitlines()) & set(text.splitlines())
