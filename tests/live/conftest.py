"""Opt-in live smoke tests against the real CMS (docs/engineering/testing.md).

Every test in this folder is marked `live` and skipped unless `GIU_LIVE=1`. They never
run in CI: they are skipped whenever `CI` is set, even with `GIU_LIVE=1`.

Responses hold real personal data, so nothing from them may reach pytest's output:

- Captured stdout, stderr and logs are dropped from live test reports.
- A failure shows only its location, the exception type and, for an assertion or
  `pytest.fail`, its hand-written message. Tracebacks and locals (`-l`) are never shown.
- Live tests refuse to run with uncaptured output (`-s`) or live logging (`--log-cli-level`).

Live test modules turn off assertion rewriting (`PYTEST_DONT_REWRITE` in the module
docstring), so an assertion shows its message and never the values it compared.
"""

import os
from collections.abc import Generator
from pathlib import Path

import pytest

from giu_cms_mcp.config import DEV_CREDENTIAL_VARIABLES, Secret

LIVE_DIR = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if LIVE_DIR in item.path.parents:
            item.add_marker(pytest.mark.live)


def pytest_runtest_setup(item: pytest.Item) -> None:
    if os.environ.get("CI"):
        pytest.skip("live CMS tests never run in CI")
    if os.environ.get("GIU_LIVE") != "1":
        pytest.skip("live CMS test: set GIU_LIVE=1 to run it")
    config = item.config
    if (
        config.getoption("capture") == "no"
        or config.getoption("log_cli_level") is not None
        or config.getini("log_cli")
    ):
        pytest.fail(
            "Live CMS tests need captured output: run them without -s, "
            "--capture=no and live logging.",
            pytrace=False,
        )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    report.sections = []
    if report.failed and call.excinfo is not None:
        report.longrepr = _withheld(call.excinfo)
    return report


def _withheld(excinfo: pytest.ExceptionInfo[BaseException]) -> str:
    location = "live test"
    for entry in reversed(excinfo.traceback):
        if LIVE_DIR in Path(entry.path).parents:
            location = f"{Path(entry.path).name}:{entry.lineno + 1}"
            break
    if isinstance(excinfo.value, AssertionError | pytest.fail.Exception):
        message = str(excinfo.value)
    else:
        message = "details withheld, the live CMS response may hold personal data"
    return f"{location}: {excinfo.type.__name__}: {message}"


@pytest.fixture
def cms_account() -> tuple[Secret[str], Secret[str]]:
    """The developer's CMS account from `GIU_USERNAME` and `GIU_PASSWORD`."""
    missing = [name for name in DEV_CREDENTIAL_VARIABLES if not os.environ.get(name)]
    if missing:
        pytest.fail(f"GIU_LIVE=1 needs {' and '.join(missing)}.", pytrace=False)
    username, password = (os.environ[name] for name in DEV_CREDENTIAL_VARIABLES)
    return Secret(username), Secret(password)
