"""The CI check that lockfiles use only the public registries (T152).

`scripts/` isn't in the Docker image, so there these tests skip; the CI tests job
runs them on the checkout.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "check_lockfile_registries.py"

pytestmark = pytest.mark.skipif(
    not SCRIPT.exists(), reason="scripts/ is not in the Docker image"
)

UV_OK = 'url = "https://files.pythonhosted.org/packages/a.whl"'
NPM_OK = '"resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz",'


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_lockfile_registries", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("name", "good", "bad"),
    [
        ("uv.lock", UV_OK, 'source = { registry = "https://feed.example/simple/" }'),
        ("uv.lock", UV_OK, 'source = { git = "ssh://git@feed.example/a" }'),
        ("uv.lock", UV_OK, 'url = "https://pypi.org.feed.example/a.whl"'),
        ("site/package-lock.json", NPM_OK, '"resolved": "https://feed.example/a.tgz"'),
        (
            "site/package-lock.json",
            NPM_OK,
            '"resolved": "https://registry.npmjs.org@feed.example/a.tgz"',
        ),
    ],
)
def test_a_url_outside_the_public_registries_is_reported(
    name: str, good: str, bad: str
) -> None:
    [problem] = _module().problems(name, f"{good}\n{bad}\n")

    assert problem.startswith(f"{name}:2: ")
    assert problem.endswith("feed.example")


def test_npm_funding_links_are_not_downloads() -> None:
    text = NPM_OK + '\n"url": "https://opencollective.com/a"\n'

    assert _module().problems("site/package-lock.json", text) == []


def test_a_lockfile_without_urls_fails() -> None:
    assert len(_module().problems("uv.lock", "version = 2\n")) == 1
