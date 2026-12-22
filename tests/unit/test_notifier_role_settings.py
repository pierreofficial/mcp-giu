"""Settings for the notifier's database role (T113, T111 F11), checked before
anything runs."""

import pytest

from giu_cms_mcp.store.app_role import AppRoleError
from giu_cms_mcp.store.notifier_role import notifier_role_from_environment

PASSWORD = "N" * 24


@pytest.mark.parametrize(
    "environ",
    [
        {"NOTIFIER_DB_PASSWORD": "short"},
        {"NOTIFIER_DB_PASSWORD": "has a space in it, so it is refused!"},
        {"NOTIFIER_DB_PASSWORD": "x" * 30, "NOTIFIER_DB_ROLE": 'bad"name'},
        {"NOTIFIER_DB_PASSWORD": "x" * 30, "NOTIFIER_DB_ROLE": "unimcp_app"},
        {
            "NOTIFIER_DB_PASSWORD": "x" * 30,
            "NOTIFIER_DB_ROLE": "web",
            "APP_DB_ROLE": "web",
        },
    ],
)
def test_a_bad_setting_is_refused_without_quoting_the_password(
    environ: dict[str, str],
) -> None:
    with pytest.raises(AppRoleError, match="notifier role") as error:
        notifier_role_from_environment(environ)
    assert environ["NOTIFIER_DB_PASSWORD"] not in str(error.value)


def test_no_password_means_no_notifier_role() -> None:
    assert notifier_role_from_environment({"APP_DB_PASSWORD": PASSWORD}) is None


def test_the_role_defaults_to_unimcp_notifier() -> None:
    assert notifier_role_from_environment({"NOTIFIER_DB_PASSWORD": PASSWORD}) == (
        "unimcp_notifier",
        PASSWORD,
    )
