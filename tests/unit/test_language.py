"""The language of the web pages (`giu_cms_mcp.web.language`) and its strings."""

import re
import string

import pytest

from giu_cms_mcp.web import language
from giu_cms_mcp.web.login import load_strings

EN = load_strings("en")
AR = load_strings("ar")


@pytest.mark.parametrize(
    ("header", "chosen"),
    [
        (None, "en"),
        ("", "en"),
        ("ar", "ar"),
        ("ar-EG,ar;q=0.9,en;q=0.8", "ar"),
        ("AR-eg", "ar"),
        ("en-US,en;q=0.9,ar;q=0.8", "en"),
        ("fr-FR,fr;q=0.9,ar;q=0.5,en;q=0.4", "ar"),
        ("en;q=0.5,ar;q=0.8", "ar"),
        ("en,ar", "en"),
        ("ar;q=0,en;q=0.1", "en"),
        ("ar;q=bogus,en;q=0.1", "en"),
        ("ar;q=2", "en"),
        ("*", "en"),
        ("fr, de", "en"),
        ("de," * 40 + "ar", "en"),
    ],
)
def test_the_browser_language_is_negotiated(header: str | None, chosen: str) -> None:
    assert language.negotiate(header) == chosen


def test_the_url_then_the_cookie_then_the_browser_choose() -> None:
    cookie = language.LANGUAGE_COOKIE
    assert language.choose({"lang": "ar"}, {cookie: "en"}, cookie, "en") == ("ar", True)
    assert language.choose({}, {cookie: "ar"}, cookie, "en") == ("ar", False)
    assert language.choose({}, {}, cookie, "ar-EG") == ("ar", False)
    # Values outside the supported languages are ignored, not saved.
    assert language.choose({"lang": "fr"}, {cookie: "x"}, cookie, "ar") == (
        "ar",
        False,
    )


@pytest.mark.parametrize(
    ("n", "category"),
    [
        (0, "zero"),
        (1, "one"),
        (2, "two"),
        (3, "few"),
        (10, "few"),
        (11, "many"),
        (59, "many"),
        (99, "many"),
        (100, "other"),
        (102, "other"),
        (103, "few"),
        (111, "many"),
    ],
)
def test_arabic_plural_categories(n: int, category: str) -> None:
    assert language.plural_category("ar", n) == category


def test_english_plural_categories() -> None:
    assert [language.plural_category("en", n) for n in (0, 1, 2, 59)] == [
        "other",
        "one",
        "other",
        "other",
    ]


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_every_english_string_is_translated_to_arabic() -> None:
    assert EN.keys() <= AR.keys()
    extra = AR.keys() - EN.keys()
    assert all(
        re.fullmatch(r"too_many_attempts(_seconds)?_(two|few|many)", k) for k in extra
    )
    for key, text in AR.items():
        assert text.strip(), key
        base = re.sub(r"_(two|few|many)$", "_other", key)
        assert _placeholders(text) <= _placeholders(EN[base]), key
    for key in EN:
        assert _placeholders(AR[key]) == _placeholders(EN[key]), key


def test_each_language_names_itself_and_its_direction() -> None:
    assert (EN["lang"], EN["dir"]) == ("en", "ltr")
    assert (AR["lang"], AR["dir"]) == ("ar", "rtl")
    assert EN["language_name"] == "EN" and AR["language_name"] == "عربي"
    assert set(language.LANGUAGES) == {"en", "ar"}
