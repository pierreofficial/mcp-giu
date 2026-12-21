"""Settings for the app's database role (T066 F3), checked before anything runs."""

import pytest

from giu_cms_mcp.store.app_role import (
    DEFAULT_APP_ROLE,
    AppRoleError,
    app_role_from_environment,
)


@pytest.mark.parametrize(
    "environ",
    [
        {"APP_DB_PASSWORD": "short"},
        {"APP_DB_PASSWORD": "has a space in it, so it is refused!"},
        {"APP_DB_PASSWORD": "pässwörd-with-non-ascii-letters"},
        {"APP_DB_PASSWORD": "x" * 30, "APP_DB_ROLE": 'bad"name'},
        {"APP_DB_PASSWORD": "x" * 30, "APP_DB_ROLE": "Upper"},
    ],
)
def test_a_bad_setting_is_refused_without_quoting_the_password(
    environ: dict[str, str],
) -> None:
    with pytest.raises(AppRoleError) as error:
        app_role_from_environment(environ)
    assert environ["APP_DB_PASSWORD"] not in str(error.value)


def test_no_password_means_no_role_change() -> None:
    assert app_role_from_environment({"APP_DB_ROLE": "unimcp_app"}) is None


def test_the_role_defaults_to_unimcp_app() -> None:
    password = "A" * 24
    assert app_role_from_environment({"APP_DB_PASSWORD": password}) == (
        DEFAULT_APP_ROLE,
        password,
    )
