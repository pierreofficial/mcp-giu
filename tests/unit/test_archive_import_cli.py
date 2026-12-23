"""The archive import (T077) without a database: scan, settings, limit, CLI, isolation."""

import ast
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine

import giu_cms_mcp
import giu_cms_mcp.config
import giu_cms_mcp.store.db
from giu_cms_mcp.__main__ import main as cli
from giu_cms_mcp.archive import importer
from giu_cms_mcp.archive.importer import (
    ACCEPTED_TYPES,
    MAX_DELETE_FILES_VARIABLE,
    MAX_DELETE_PERCENT_VARIABLE,
    MAX_SIZE_VARIABLE,
    SYMLINK,
    UNSUPPORTED_TYPE,
    DeletionLimits,
    SkippedFile,
    deletion_limits,
    load_import_settings,
    scan_folder,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import ConfigError, Settings
from giu_cms_mcp.server import create_server

DATABASE_URL = "postgresql://giu:fake-db-password@localhost/giu"
FAKE_SECRET = "fake-cms-password"
MAP = "Exams:\n  course: CSEN 401\n  kind: exam\n  semester: Spring 2025\n"

# Modules that hold or reach credentials, CMS sessions or the CMS itself (D09).
FORBIDDEN_MODULES = (
    "giu_cms_mcp.cms",
    "giu_cms_mcp.auth",
    "giu_cms_mcp.web",
    "giu_cms_mcp.tools",
    "giu_cms_mcp.user_context",
    "giu_cms_mcp.server",
    "requests",
    "requests_ntlm",
)
FORBIDDEN_NAMES = ("load_settings", "dev_credentials")
IMPORTER_MODULE = "giu_cms_mcp.archive.importer"


def is_forbidden(module: str) -> bool:
    return any(module == m or module.startswith(f"{m}.") for m in FORBIDDEN_MODULES)


def make_folder(root: Path, files: dict[str, bytes], archive_map: str = MAP) -> Path:
    folder = root / "archive"
    folder.mkdir()
    (folder / "archive-map.yaml").write_text(archive_map, encoding="utf-8")
    for rel_path, data in files.items():
        path = folder / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return folder


def unused_engine(settings: Settings) -> Engine:
    # A real engine that would fail on first use: no server listens on port 1.
    return create_engine("postgresql+psycopg://giu@127.0.0.1:1/giu")


# Q2: accepted and skipped file types.


@pytest.mark.parametrize(
    "name",
    ["a.pdf", "b.pptx", "c.docx", "d.xlsx", "e.txt", "f.csv", "g.py", "h.java",
     "i.c", "j.png", "k.JPG", "l.jpeg", "m.zip", "n.md",
     "o.ipynb", "p.text"],
)  # fmt: skip
def test_scan_accepts_the_p04_types(tmp_path: Path, name: str) -> None:
    folder = make_folder(tmp_path, {f"Exams/{name}": b"synthetic"})
    scan = scan_folder(folder)
    assert [item.rel_path for item in scan.accepted] == [f"Exams/{name}"]
    assert scan.accepted[0].ext == name.rsplit(".", 1)[1].lower()
    assert scan.skipped == ()


@pytest.mark.parametrize(
    "name", ["video.mp4", "setup.exe", "old.doc", "slides.ppt", "music.mp3",
             "archive.rar", "Makefile", ".DS_Store", "photo.heic"],
)  # fmt: skip
def test_scan_skips_other_types_with_the_reason(tmp_path: Path, name: str) -> None:
    folder = make_folder(tmp_path, {f"Exams/{name}": b"synthetic"})
    scan = scan_folder(folder)
    assert scan.accepted == ()
    assert scan.skipped == (SkippedFile(f"Exams/{name}", UNSUPPORTED_TYPE),)


def test_accepted_types_are_the_p04_types() -> None:
    assert {"pdf", "pptx", "docx", "xlsx", "txt", "csv", "png", "jpg", "zip"} <= (
        ACCEPTED_TYPES
    )
    assert not {"doc", "ppt", "xls", "exe", "mp4", "rar", "7z"} & ACCEPTED_TYPES


def test_scan_counts_every_file_walks_in_order_and_leaves_out_the_map(
    tmp_path: Path,
) -> None:
    folder = make_folder(
        tmp_path,
        {"Exams/b.pdf": b"12345", "Exams/a.pdf": b"123", "Exams/sub/c.txt": b"1"},
    )
    scan = scan_folder(folder)
    assert [item.rel_path for item in scan.accepted] == [
        "Exams/a.pdf",
        "Exams/b.pdf",
        "Exams/sub/c.txt",
    ]
    map_size = (folder / "archive-map.yaml").stat().st_size
    assert scan.total_bytes == 9 + map_size
    assert scan.file_count == 4


def test_scan_does_not_follow_links(tmp_path: Path) -> None:
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"not part of the archive")
    folder = make_folder(tmp_path, {"Exams/a.pdf": b"exam"})
    try:
        os.symlink(outside, folder / "Exams" / "link.pdf")
    except OSError:
        pytest.skip("this system can't create symbolic links")
    scan = scan_folder(folder)
    assert [item.rel_path for item in scan.accepted] == ["Exams/a.pdf"]
    assert scan.skipped == (SkippedFile("Exams/link.pdf", SYMLINK),)


# Q3: the size limit setting.


def test_settings_default_to_a_10_gb_limit() -> None:
    settings = load_import_settings({"DATABASE_URL": DATABASE_URL})
    assert settings.max_bytes == 10 * 10**9
    assert settings.database_url.get_secret_value() == DATABASE_URL


def test_settings_read_the_limit_in_gb() -> None:
    environ = {"DATABASE_URL": DATABASE_URL, MAX_SIZE_VARIABLE: "2.5"}
    assert load_import_settings(environ).max_bytes == 2_500_000_000


@pytest.mark.parametrize("value", ["0", "-1", "ten", "nan", "inf"])
def test_settings_refuse_a_bad_limit(value: str) -> None:
    with pytest.raises(ConfigError, match=MAX_SIZE_VARIABLE):
        load_import_settings({"DATABASE_URL": DATABASE_URL, MAX_SIZE_VARIABLE: value})


def test_settings_require_the_database_url() -> None:
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_import_settings({})


def test_the_per_file_limit_is_max_download_bytes_like_cms_downloads() -> None:
    # Owner decision, 2026-12-20: the same 100 MB per-file limit as P04 R13.
    settings = load_import_settings({"DATABASE_URL": DATABASE_URL})
    assert settings.max_file_bytes == 100 * 1024 * 1024
    environ = {"DATABASE_URL": DATABASE_URL, "MAX_DOWNLOAD_BYTES": "5000"}
    assert load_import_settings(environ).max_file_bytes == 5000
    with pytest.raises(ConfigError, match="MAX_DOWNLOAD_BYTES"):
        load_import_settings({"DATABASE_URL": DATABASE_URL, "MAX_DOWNLOAD_BYTES": "0"})


def test_folder_over_the_limit_is_refused_before_anything_is_stored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_folder(tmp_path, {"Exams/a.pdf": b"x" * 600, "Exams/b.pdf": b"y"})
    store_dir = tmp_path / "files"
    environ = {
        "DATABASE_URL": DATABASE_URL,
        MAX_SIZE_VARIABLE: "0.0000005",  # 500 bytes
        "FILE_STORE_DIR": str(store_dir),
    }
    # The engine is never used: the refusal comes before any database work.
    assert importer.main(str(folder), environ, engine_factory=unused_engine) == 1
    err = capsys.readouterr().err
    total = 601 + (folder / "archive-map.yaml").stat().st_size
    assert f"({total} bytes) in 3 files" in err
    assert "over the import limit of 0.00 GB (500 bytes)" in err
    assert "Nothing was imported" in err
    assert not store_dir.exists()


def test_missing_or_invalid_map_aborts_with_its_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_folder(tmp_path, {"Exams/a.pdf": b"exam"}, archive_map="Exams: 3\n")
    environ = {"DATABASE_URL": DATABASE_URL, "FILE_STORE_DIR": str(tmp_path / "f")}
    assert importer.main(str(folder), environ, engine_factory=unused_engine) == 1
    assert "archive-map.yaml is not valid" in capsys.readouterr().err


def test_a_path_that_is_not_a_folder_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = {"DATABASE_URL": DATABASE_URL, "FILE_STORE_DIR": str(tmp_path / "f")}
    missing = tmp_path / "missing"
    assert importer.main(str(missing), environ, engine_factory=unused_engine) == 1
    assert "is not a folder" in capsys.readouterr().err


# Q1: admin only, through the CLI in the server container.


def test_cli_runs_the_import(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    def fake_import(folder: str, **options: object) -> int:
        calls.append((folder, options))
        return 0

    monkeypatch.setattr(importer, "main", fake_import)
    assert cli(["archive", "import", str(tmp_path)]) == 0
    argv = ["archive", "import", "--dry-run", "--yes", str(tmp_path)]
    argv += ["--max-delete-percent", "5", "--max-delete-files", "7"]
    assert cli(argv) == 0
    assert calls == [
        (
            str(tmp_path),
            {
                "dry_run": False,
                "yes": False,
                "max_delete_percent": None,
                "max_delete_files": None,
            },
        ),
        (
            str(tmp_path),
            {
                "dry_run": True,
                "yes": True,
                "max_delete_percent": "5",
                "max_delete_files": "7",
            },
        ),
    ]


# Q22: the deletion limits.


def test_deletion_limits_default_to_20_percent_or_50_files() -> None:
    limits = load_import_settings({"DATABASE_URL": DATABASE_URL}).deletion_limits
    assert limits == DeletionLimits(max_percent=20.0, max_files=50)


def test_deletion_limits_are_read_from_the_environment_and_flags_win() -> None:
    environ = {
        "DATABASE_URL": DATABASE_URL,
        MAX_DELETE_PERCENT_VARIABLE: "12.5",
        MAX_DELETE_FILES_VARIABLE: "0",
    }
    settings = load_import_settings(environ).deletion_limits
    assert settings == DeletionLimits(max_percent=12.5, max_files=0)
    assert deletion_limits("40", None, defaults=settings) == DeletionLimits(40.0, 0)
    assert deletion_limits(None, "9", defaults=settings) == DeletionLimits(12.5, 9)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        (MAX_DELETE_PERCENT_VARIABLE, "-1"),
        (MAX_DELETE_PERCENT_VARIABLE, "101"),
        (MAX_DELETE_PERCENT_VARIABLE, "nan"),
        (MAX_DELETE_PERCENT_VARIABLE, "some"),
        (MAX_DELETE_FILES_VARIABLE, "-1"),
        (MAX_DELETE_FILES_VARIABLE, "2.5"),
        (MAX_DELETE_FILES_VARIABLE, "many"),
    ],
)
def test_settings_refuse_a_bad_deletion_limit(variable: str, value: str) -> None:
    with pytest.raises(ConfigError, match=variable):
        load_import_settings({"DATABASE_URL": DATABASE_URL, variable: value})


def test_a_bad_deletion_limit_flag_is_refused_before_any_database_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_folder(tmp_path, {"Exams/a.pdf": b"exam"})
    environ = {"DATABASE_URL": DATABASE_URL, "FILE_STORE_DIR": str(tmp_path / "f")}
    code = importer.main(
        str(folder), environ, max_delete_files="-3", engine_factory=unused_engine
    )
    assert code == 1
    assert "--max-delete-files must be a whole number" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv", [["archive"], ["archive", "export"], ["archive", "import"]]
)
def test_cli_rejects_an_incomplete_archive_command(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli(argv)
    assert exc.value.code == 2


class NoCredentials:
    async def credentials(self, user_id: str) -> CmsCredentials:
        raise AssertionError("listing tools needs no credentials")

    async def mark_invalid(self, user_id: str) -> None:
        raise AssertionError("listing tools needs no credentials")


def test_no_mcp_tool_reaches_the_import() -> None:
    server = create_server(NoCredentials(), lambda ctx: "student")
    tools = asyncio.run(server.list_tools())
    names = [tool.name for tool in tools]
    assert names
    # Students may search the archive (T081) but no tool imports into it.
    read_only = {"search_archive"}
    assert not [
        name
        for name in names
        if ("archive" in name or "import" in name) and name not in read_only
    ]


def test_only_the_cli_entry_point_imports_the_importer() -> None:
    # The web process, tools and auth can't call it, so no student connection can.
    package = Path(giu_cms_mcp.__file__).parent
    importers = []
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            if IMPORTER_MODULE in names:
                importers.append(path.relative_to(package).as_posix())
    assert importers == ["__main__.py"]


# No CMS request and no CMS credentials (D09).


def test_import_settings_do_not_read_the_cms_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("the import read the credential settings")

    monkeypatch.setattr(giu_cms_mcp.config, "load_settings", fail)
    monkeypatch.setattr(giu_cms_mcp.store.db, "load_settings", fail)
    environ = {"DATABASE_URL": DATABASE_URL, "GIU_PASSWORD": FAKE_SECRET}
    settings = load_import_settings(environ)
    assert FAKE_SECRET not in repr(settings)


def test_import_source_has_no_path_to_the_cms_client_or_credentials() -> None:
    # Imports inside functions count too.
    package = Path(importer.__file__).parent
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


def test_import_command_does_not_load_the_cms_client() -> None:
    # A fresh interpreter, so modules other tests imported don't count.
    script = (
        "import json, sys\n"
        "import giu_cms_mcp.__main__, giu_cms_mcp.archive.importer\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    loaded = json.loads(result.stdout)
    assert IMPORTER_MODULE in loaded
    assert [module for module in loaded if is_forbidden(module)] == []
