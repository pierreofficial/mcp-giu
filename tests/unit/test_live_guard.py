"""The guards in tests/live/conftest.py, run on a fake live folder.

They skip live tests unless `GIU_LIVE=1`, never run them in CI, and keep everything a
test saw out of pytest's output.
"""

import shutil
from pathlib import Path

import pytest

LIVE_CONFTEST = Path(__file__).parents[1] / "live" / "conftest.py"
LEAK = "REAL-CMS-CONTENT"

FAKE_LIVE_TESTS = f'''
"""PYTEST_DONT_REWRITE"""
import logging


def test_passes_and_prints():
    print("{LEAK}")
    logging.getLogger("giu").error("{LEAK}")


def test_crash():
    page = "{LEAK}"
    raise ValueError(page)


def test_structure():
    page = "{LEAK}"
    print(page)
    assert page == "", "the course table has no rows"


def test_account(cms_account):
    assert cms_account[0].get_secret_value() == "fake.user"
'''


@pytest.fixture
def live_folder(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GIU_LIVE", "CI", "GIU_USERNAME", "GIU_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    pytester.makeini("[pytest]\nmarkers =\n    live: live CMS test\n")
    live = pytester.mkpydir("live")
    shutil.copy(LIVE_CONFTEST, live / "conftest.py")
    (live / "test_fake_live.py").write_text(FAKE_LIVE_TESTS, encoding="utf-8")
    pytester.makepyfile(
        test_other='def test_other():\n    print("VISIBLE")\n    assert False\n'
    )


def output(result: pytest.RunResult) -> str:
    return result.stdout.str() + result.stderr.str()


@pytest.mark.usefixtures("live_folder")
def test_live_tests_are_skipped_without_giu_live(pytester: pytest.Pytester) -> None:
    result = pytester.runpytest_subprocess("-rs", "-m", "live")

    result.assert_outcomes(skipped=4, deselected=1)
    assert "set GIU_LIVE=1 to run it" in output(result)


@pytest.mark.usefixtures("live_folder")
def test_live_tests_never_run_in_ci(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIU_LIVE", "1")
    monkeypatch.setenv("CI", "true")

    result = pytester.runpytest_subprocess("-rs", "live")

    result.assert_outcomes(skipped=4)
    assert "never run in CI" in output(result)


@pytest.mark.usefixtures("live_folder")
def test_nothing_a_live_test_saw_reaches_the_output(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIU_LIVE", "1")
    monkeypatch.setenv("GIU_USERNAME", "fake.user")
    monkeypatch.setenv("GIU_PASSWORD", "Fake-Passw0rd!")

    result = pytester.runpytest_subprocess("-rA", "-l", "--tb=long", "-vv")

    result.assert_outcomes(passed=2, failed=3)
    text = output(result)
    assert LEAK not in text
    assert "Fake-Passw0rd!" not in text
    assert "test_fake_live.py:13: ValueError: details withheld" in text
    assert "AssertionError: the course table has no rows" in text
    # Tests outside the live folder keep their normal output.
    assert "VISIBLE" in text


@pytest.mark.usefixtures("live_folder")
def test_live_tests_refuse_uncaptured_output(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIU_LIVE", "1")

    result = pytester.runpytest_subprocess("-s", "live")

    result.assert_outcomes(errors=4)
    assert LEAK not in output(result)
    assert "need captured output" in output(result)


@pytest.mark.usefixtures("live_folder")
def test_missing_credentials_are_named_without_values(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIU_LIVE", "1")
    monkeypatch.setenv("GIU_USERNAME", "fake.user")

    result = pytester.runpytest_subprocess("-k", "account", "live")

    result.assert_outcomes(errors=1, deselected=3)
    assert "GIU_LIVE=1 needs GIU_PASSWORD." in output(result)
    assert "fake.user" not in output(result)
