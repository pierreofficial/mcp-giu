import logging
import traceback

import pytest

from giu_cms_mcp.config import (
    DEFAULT_PORTAL_USER_AGENT,
    ConfigError,
    DownloadLimits,
    JobLease,
    Secret,
    load_download_limits,
    load_job_lease,
    load_portal_user_agent,
    load_settings,
    load_telegram_bot_token,
    load_telegram_bot_username,
)

FAKE_USERNAME = "fake.student"
FAKE_PASSWORD = "fake-password"
FAKE_DATABASE_URL = "postgresql://fake-user:fake-db-password@localhost:5432/giu"
FAKE_HMAC_KEY = "fake-hmac-key-" * 3
FAKE_VALUES = (
    FAKE_USERNAME,
    FAKE_PASSWORD,
    FAKE_DATABASE_URL,
    "fake-db-password",
    FAKE_HMAC_KEY,
)

FULL_ENV = {
    "GIU_USERNAME": FAKE_USERNAME,
    "GIU_PASSWORD": FAKE_PASSWORD,
    "DATABASE_URL": FAKE_DATABASE_URL,
    "GIU_HMAC_KEY": FAKE_HMAC_KEY,
}


def assert_no_fake_value(text: str) -> None:
    for value in FAKE_VALUES:
        assert value not in text


def test_load_settings_reads_environment() -> None:
    settings = load_settings(FULL_ENV)

    assert settings.database_url.get_secret_value() == FAKE_DATABASE_URL
    assert settings.dev_credentials()[0].get_secret_value() == FAKE_USERNAME
    assert settings.dev_credentials()[1].get_secret_value() == FAKE_PASSWORD


def test_load_settings_defaults_to_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in FULL_ENV.items():
        monkeypatch.setenv(name, value)

    assert load_settings().database_url.get_secret_value() == FAKE_DATABASE_URL


def test_secrets_are_wrapped_from_the_first_read() -> None:
    settings = load_settings(FULL_ENV)

    assert isinstance(settings.database_url, Secret)
    assert isinstance(settings.giu_username, Secret)
    assert isinstance(settings.giu_password, Secret)
    assert isinstance(settings.giu_hmac_key, Secret)
    assert repr(settings) == (
        "Settings(database_url=***, giu_username=***, giu_password=***, "
        "download_limits=DownloadLimits(max_bytes=104857600, timeout_seconds=120.0), "
        "giu_hmac_key=***, cms_paused=False, portal_paused=False)"
    )


@pytest.mark.parametrize(
    ("value", "paused"),
    [
        ("", False),
        ("0", False),
        ("off", False),
        ("False", False),
        ("1", True),
        ("on", True),
        (" YES ", True),
        ("true", True),
    ],
)
def test_cms_paused_reads_the_kill_switch_override(value: str, paused: bool) -> None:
    settings = load_settings({**FULL_ENV, "CMS_PAUSED": value})

    assert settings.cms_paused is paused


def test_cms_paused_is_off_when_unset() -> None:
    assert load_settings(FULL_ENV).cms_paused is False


def test_portal_paused_is_its_own_override() -> None:
    assert load_settings(FULL_ENV).portal_paused is False
    settings = load_settings({**FULL_ENV, "PORTAL_PAUSED": "1"})
    assert settings.portal_paused is True
    assert settings.cms_paused is False


@pytest.mark.parametrize(
    ("environ", "user_agent"),
    [
        ({}, DEFAULT_PORTAL_USER_AGENT),
        ({"PORTAL_USER_AGENT": "  "}, DEFAULT_PORTAL_USER_AGENT),
        ({"PORTAL_USER_AGENT": " Fake Agent/1.0 "}, "Fake Agent/1.0"),
    ],
)
def test_portal_user_agent_defaults_to_desktop_chrome(
    environ: dict[str, str], user_agent: str
) -> None:
    assert load_portal_user_agent(environ) == user_agent
    assert "Chrome/" in DEFAULT_PORTAL_USER_AGENT


def test_invalid_cms_paused_names_it_and_prints_no_value() -> None:
    with pytest.raises(ConfigError) as exc:
        load_settings({**FULL_ENV, "CMS_PAUSED": "paws"})

    assert "CMS_PAUSED" in str(exc.value)
    assert "paws" not in str(exc.value)


def test_secret_str_repr_and_format_show_stars() -> None:
    secret = Secret(FAKE_PASSWORD)
    rendered = [
        str(secret),
        repr(secret),
        f"{secret}",
        f"{secret!r}",
        f"{secret!s}",
        "%s %r" % (secret, secret),  # noqa: UP031
        "{}".format(secret),  # noqa: UP032
        str([secret]),
        str({"password": secret}),
    ]

    assert rendered == [
        "***",
        "***",
        "***",
        "***",
        "***",
        "*** ***",
        "***",
        "[***]",
        "{'password': ***}",
    ]
    assert f"{secret:>5}" == "  ***"


def test_secret_logging_shows_stars(caplog: pytest.LogCaptureFixture) -> None:
    secret = Secret(FAKE_PASSWORD)
    logger = logging.getLogger("test_config")

    with caplog.at_level(logging.DEBUG, logger="test_config"):
        logger.info("password %s %r", secret, secret)
        logger.info(secret)
        logger.info("args %s", {"password": secret})
        try:
            raise ValueError(f"login failed for {secret}")
        except ValueError:
            logger.exception("error")

    assert "password *** ***" in caplog.text
    assert "login failed for ***" in caplog.text
    assert_no_fake_value(caplog.text)


def test_secret_traceback_locals_show_stars() -> None:
    def fail(password: Secret[str]) -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError) as exc:
        fail(Secret(FAKE_PASSWORD))
    text = "".join(
        traceback.TracebackException.from_exception(
            exc.value, capture_locals=True
        ).format()
    )

    assert "password = ***" in text
    assert_no_fake_value(text)


@pytest.mark.parametrize(
    "env",
    [
        {"GIU_USERNAME": FAKE_USERNAME, "GIU_PASSWORD": FAKE_PASSWORD},
        {
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": FAKE_PASSWORD,
            "DATABASE_URL": "",
        },
    ],
)
def test_missing_database_url_names_it_and_prints_no_value(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError) as exc:
        load_settings(env)

    message = str(exc.value)
    assert "DATABASE_URL" in message
    assert "GIU_PASSWORD" not in message
    assert_no_fake_value(message)
    assert_no_fake_value(repr(exc.value))
    assert exc.value.__context__ is None


def test_dev_credentials_are_optional_until_needed() -> None:
    settings = load_settings({"DATABASE_URL": FAKE_DATABASE_URL, "GIU_PASSWORD": ""})

    assert settings.giu_username is None
    assert settings.giu_password is None
    with pytest.raises(ConfigError, match="GIU_USERNAME, GIU_PASSWORD"):
        settings.dev_credentials()


def test_missing_dev_password_names_only_it_and_prints_no_value() -> None:
    settings = load_settings(
        {"DATABASE_URL": FAKE_DATABASE_URL, "GIU_USERNAME": FAKE_USERNAME}
    )

    with pytest.raises(ConfigError) as exc:
        settings.dev_credentials()

    message = str(exc.value)
    assert "GIU_PASSWORD" in message
    assert "GIU_USERNAME" not in message
    assert_no_fake_value(message)


def test_download_limits_default_to_100_mb_and_2_minutes() -> None:
    limits = load_settings(FULL_ENV).download_limits

    assert limits == DownloadLimits(max_bytes=104_857_600, timeout_seconds=120.0)


def test_download_limits_come_from_the_environment() -> None:
    env = {**FULL_ENV, "MAX_DOWNLOAD_BYTES": "1000", "DOWNLOAD_TIMEOUT_SECONDS": "2.5"}

    assert load_settings(env).download_limits == DownloadLimits(1000, 2.5)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MAX_DOWNLOAD_BYTES", "0"),
        ("MAX_DOWNLOAD_BYTES", "1.5"),
        ("MAX_DOWNLOAD_BYTES", "lots"),
        ("DOWNLOAD_TIMEOUT_SECONDS", "-1"),
        ("DOWNLOAD_TIMEOUT_SECONDS", "inf"),
        ("DOWNLOAD_TIMEOUT_SECONDS", "nan"),
    ],
)
def test_an_invalid_download_limit_names_its_variable(name: str, value: str) -> None:
    with pytest.raises(ConfigError, match=f"^{name} must be a positive number.$"):
        load_download_limits({name: value})


def test_the_job_lease_defaults_to_3_minutes_and_3_claims() -> None:
    lease = load_job_lease({})

    assert lease == JobLease(lease_seconds=180, max_attempts=3)
    assert lease.heartbeat_seconds == 30.0


def test_the_job_lease_comes_from_the_environment() -> None:
    env = {"JOB_LEASE_SECONDS": "600", "JOB_MAX_ATTEMPTS": "5"}

    assert load_job_lease(env) == JobLease(lease_seconds=600, max_attempts=5)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("JOB_LEASE_SECONDS", "0"),
        ("JOB_LEASE_SECONDS", "1.5"),
        ("JOB_MAX_ATTEMPTS", "lots"),
        ("JOB_MAX_ATTEMPTS", "-1"),
    ],
)
def test_an_invalid_job_lease_names_its_variable(name: str, value: str) -> None:
    with pytest.raises(ConfigError, match=f"^{name} must be a positive number.$"):
        load_job_lease({name: value})


def test_the_hmac_key_is_required_only_when_used() -> None:
    settings = load_settings({"DATABASE_URL": FAKE_DATABASE_URL})

    with pytest.raises(ConfigError, match="GIU_HMAC_KEY"):
        settings.hmac_key()


def test_a_short_hmac_key_is_refused_without_printing_it() -> None:
    settings = load_settings(
        {"DATABASE_URL": FAKE_DATABASE_URL, "GIU_HMAC_KEY": "short-fake-key"}
    )

    with pytest.raises(ConfigError, match="at least 32 characters") as exc:
        settings.hmac_key()
    assert "short-fake-key" not in str(exc.value)
    assert "short-fake-key" not in repr(settings)


def test_the_hmac_key_is_read_as_bytes() -> None:
    settings = load_settings(FULL_ENV)

    assert settings.hmac_key().get_secret_value() == FAKE_HMAC_KEY.encode()


FAKE_BOT_TOKEN = "42:fake-bot-token-for-the-tests-only-0000"


@pytest.mark.parametrize("value", ["mcpuni_bot", "@mcpuni_bot", " mcpuni_bot "])
def test_the_bot_username_is_read_without_the_at_sign(value: str) -> None:
    assert load_telegram_bot_username({"TELEGRAM_BOT_USERNAME": value}) == "mcpuni_bot"


def test_no_bot_username_means_no_bot() -> None:
    assert load_telegram_bot_username({}) is None
    assert load_telegram_bot_username({"TELEGRAM_BOT_USERNAME": " "}) is None


@pytest.mark.parametrize("value", ["bot", "1mcpuni_bot", "mcpuni-bot", "x" * 33])
def test_an_invalid_bot_username_names_its_variable(value: str) -> None:
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_USERNAME"):
        load_telegram_bot_username({"TELEGRAM_BOT_USERNAME": value})


def test_the_bot_token_is_a_secret() -> None:
    token = load_telegram_bot_token({"TELEGRAM_BOT_TOKEN": f"{FAKE_BOT_TOKEN}\n"})

    assert isinstance(token, Secret)
    assert token.get_secret_value() == FAKE_BOT_TOKEN
    assert FAKE_BOT_TOKEN not in f"{token} {token!r}"
    assert load_telegram_bot_token({}) is None


def test_an_invalid_bot_token_is_refused_without_printing_it() -> None:
    value = "fake-bot-token-without-the-bot-id-part"
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN") as error:
        load_telegram_bot_token({"TELEGRAM_BOT_TOKEN": value})

    assert value not in "".join(traceback.format_exception(error.value))
