"""The worker's isolation from credentials and the CMS client (D09), without a database."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

import giu_cms_mcp.config
import giu_cms_mcp.store.db
import giu_cms_mcp.worker
from giu_cms_mcp.config import ConfigError
from giu_cms_mcp.worker.loop import main
from giu_cms_mcp.worker.settings import load_worker_settings

DATABASE_URL = "postgresql://giu:fake-db-password@localhost/giu"
FAKE_SECRET = "fake-cms-password"

# Modules that hold or reach credentials, CMS sessions or the CMS itself.
FORBIDDEN_MODULES = (
    "giu_cms_mcp.cms",
    "giu_cms_mcp.auth",
    "giu_cms_mcp.web",
    "giu_cms_mcp.tools",
    "giu_cms_mcp.user_context",
    "requests",
    "requests_ntlm",
)
# Settings functions that read the CMS credentials.
FORBIDDEN_NAMES = ("load_settings", "dev_credentials")


def is_forbidden(module: str) -> bool:
    return any(module == m or module.startswith(f"{m}.") for m in FORBIDDEN_MODULES)


@pytest.mark.parametrize("name", ["GIU_USERNAME", "GIU_PASSWORD", "GIU_LIVE"])
def test_settings_refuse_any_giu_variable(name: str) -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_worker_settings({"DATABASE_URL": DATABASE_URL, name: FAKE_SECRET})
    assert name in str(excinfo.value)
    assert FAKE_SECRET not in str(excinfo.value)


def test_settings_refuse_an_empty_giu_variable() -> None:
    with pytest.raises(ConfigError, match="GIU_PASSWORD"):
        load_worker_settings({"DATABASE_URL": DATABASE_URL, "GIU_PASSWORD": ""})


def test_settings_hold_the_database_url_only() -> None:
    settings = load_worker_settings({"DATABASE_URL": DATABASE_URL})
    assert settings.database_url.get_secret_value() == DATABASE_URL
    assert settings.giu_username is None
    assert settings.giu_password is None


def test_settings_require_the_database_url() -> None:
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_worker_settings({})


def test_worker_refuses_credentials_without_reading_them(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("the worker read the credential settings")

    monkeypatch.setattr(giu_cms_mcp.config, "load_settings", fail)
    monkeypatch.setattr(giu_cms_mcp.store.db, "load_settings", fail)
    environ = {"DATABASE_URL": DATABASE_URL, "GIU_PASSWORD": FAKE_SECRET}
    assert main(environ) == 1
    err = capsys.readouterr().err
    assert "GIU_PASSWORD" in err
    assert FAKE_SECRET not in err


def test_worker_refuses_an_invalid_job_lease(
    capsys: pytest.CaptureFixture[str],
) -> None:
    environ = {"DATABASE_URL": DATABASE_URL, "JOB_LEASE_SECONDS": "soon"}
    assert main(environ) == 1
    assert "JOB_LEASE_SECONDS must be a positive number." in capsys.readouterr().err


def test_worker_process_does_not_load_the_cms_client() -> None:
    # A fresh interpreter, so modules other tests imported don't count.
    script = (
        "import json, sys\n"
        "import giu_cms_mcp.__main__, giu_cms_mcp.worker.loop\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    loaded = json.loads(result.stdout)
    assert "giu_cms_mcp.worker.loop" in loaded
    assert [module for module in loaded if is_forbidden(module)] == []


def test_worker_source_has_no_path_to_the_cms_client_or_credentials() -> None:
    # Also catches imports inside functions, which the import check above can't see.
    package = Path(giu_cms_mcp.worker.__file__).parent
    found = []
    for path in sorted(package.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found += [a.name for a in node.names if is_forbidden(a.name)]
            elif isinstance(node, ast.ImportFrom) and node.module:
                if is_forbidden(node.module):
                    found.append(node.module)
                found += [a.name for a in node.names if a.name in FORBIDDEN_NAMES]
            elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
                found.append(node.attr)
    assert found == []
