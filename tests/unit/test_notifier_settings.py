"""The notifier's settings (T117): its own environment, no CMS credentials."""

import secrets
from datetime import timedelta

import pytest

from giu_cms_mcp.config import ConfigError
from giu_cms_mcp.notify.settings import (
    DEFAULT_CADENCES,
    load_notifier_settings,
)
from giu_cms_mcp.store.notifications import Category

TOKEN = "123456789:AAH-fake_token_for_tests_only_0123456789"

EXAM_SEATS = Category.EXAM_SEATS
TRANSCRIPT = Category.TRANSCRIPT


def environ(**extra: str) -> dict[str, str]:
    return {
        "DATABASE_URL": "postgresql+psycopg://unimcp_notifier:x@localhost/giu",
        "TELEGRAM_BOT_TOKEN": TOKEN,
        "NOTIFIER_HMAC_KEY": secrets.token_urlsafe(32),
        **extra,
    }


def test_defaults() -> None:
    settings = load_notifier_settings(environ())
    assert settings.bot_token.get_secret_value() == TOKEN
    assert len(settings.hmac_key.get_secret_value()) == 32
    assert settings.cadences == DEFAULT_CADENCES
    assert settings.fast_quiet == timedelta(days=3)
    assert not settings.notifications_paused
    assert not settings.database.cms_paused and not settings.database.portal_paused
    assert settings.site_url is None


def test_cadences_rates_and_switches_come_from_the_environment() -> None:
    settings = load_notifier_settings(
        environ(
            NOTIFY_EXAM_SEATS_MINUTES="30",
            NOTIFY_EXAM_SEATS_FAST_MINUTES="5",
            NOTIFY_TRANSCRIPT_MINUTES="720",
            NOTIFY_FAST_QUIET_DAYS="2",
            NOTIFICATIONS_PAUSED="true",
            CMS_PAUSED="1",
            GIU_CMS_GLOBAL_RPS="3",
            GIU_PORTAL_GLOBAL_RPS="4",
            NOTIFY_CMS_RPS="1",
            NOTIFY_PORTAL_RPS="0.5",
        )
    )
    assert settings.cadences[EXAM_SEATS].normal == timedelta(minutes=30)
    assert settings.cadences[EXAM_SEATS].fast == timedelta(minutes=5)
    assert settings.cadences[TRANSCRIPT].normal == timedelta(hours=12)
    assert (
        settings.cadences[Category.CMS_CONTENT]
        == (DEFAULT_CADENCES[Category.ANNOUNCEMENT_CHANGES])
    )
    assert settings.cadences[TRANSCRIPT].fast == DEFAULT_CADENCES[TRANSCRIPT].fast
    assert settings.fast_quiet == timedelta(days=2)
    assert settings.notifications_paused and settings.database.cms_paused
    rates = settings.rate_budget
    assert (rates.cms_rps, rates.portal_rps) == (3, 4)
    assert (rates.notify_cms_rps, rates.notify_portal_rps) == (1, 0.5)


@pytest.mark.parametrize(
    "name", ["GIU_USERNAME", "GIU_PASSWORD", "GIU_HMAC_KEY", "giu_password"]
)
def test_giu_variables_but_the_rate_caps_are_refused(name: str) -> None:
    with pytest.raises(ConfigError, match=name) as raised:
        load_notifier_settings(environ(**{name: "secret-value"}))
    assert "secret-value" not in str(raised.value)


@pytest.mark.parametrize(
    "missing", ["DATABASE_URL", "TELEGRAM_BOT_TOKEN", "NOTIFIER_HMAC_KEY"]
)
def test_required_variables(missing: str) -> None:
    env = environ()
    del env[missing]
    with pytest.raises(ConfigError, match=missing):
        load_notifier_settings(env)


@pytest.mark.parametrize(
    "extra",
    [
        {"NOTIFIER_HMAC_KEY": secrets.token_urlsafe(16)},
        {"NOTIFIER_HMAC_KEY": "not base64 !"},
        {"TELEGRAM_BOT_TOKEN": "not-a-token"},
        {"NOTIFY_CMS_CONTENT_MINUTES": "0"},
        {"NOTIFY_FAST_QUIET_DAYS": "soon"},
    ],
)
def test_bad_values_are_refused_without_the_value(extra: dict[str, str]) -> None:
    with pytest.raises(ConfigError) as raised:
        load_notifier_settings(environ(**extra))
    for value in extra.values():
        if len(value) > 3:
            assert value not in str(raised.value)


@pytest.mark.parametrize(
    ("raw", "origin"),
    [
        ("https://unimcp.example", "https://unimcp.example"),
        (" https://unimcp.example:8443/ ", "https://unimcp.example:8443"),
        ("http://localhost:8000", "http://localhost:8000"),
    ],
)
def test_site_url_is_the_website_origin(raw: str, origin: str) -> None:
    assert load_notifier_settings(environ(SITE_URL=raw)).site_url == origin


@pytest.mark.parametrize(
    "raw",
    [
        "unimcp.example",
        "ftp://unimcp.example",
        "https://unimcp.example/app",
        "https://unimcp.example?x=1",
        "https://user@unimcp.example",
        "https://unimcp.example:99999",
    ],
)
def test_a_site_url_that_is_not_an_origin_is_refused(raw: str) -> None:
    with pytest.raises(ConfigError, match="SITE_URL"):
        load_notifier_settings(environ(SITE_URL=raw))
