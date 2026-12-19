import logging
import traceback

import pytest

from giu_cms_mcp.config import ConfigError, Secret, load_settings

FAKE_USERNAME = "fake.student"
FAKE_PASSWORD = "fake-password"
FAKE_DATABASE_URL = "postgresql://fake-user:fake-db-password@localhost:5432/giu"
FAKE_VALUES = (FAKE_USERNAME, FAKE_PASSWORD, FAKE_DATABASE_URL, "fake-db-password")

FULL_ENV = {
    "GIU_USERNAME": FAKE_USERNAME,
    "GIU_PASSWORD": FAKE_PASSWORD,
    "DATABASE_URL": FAKE_DATABASE_URL,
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
    assert (
        repr(settings)
        == "Settings(database_url=***, giu_username=***, giu_password=***)"
    )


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
