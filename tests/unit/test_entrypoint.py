import pytest

from giu_cms_mcp.__main__ import main


def test_selects_web(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without DATABASE_URL the web process stops at its settings, before listening.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["web"]) == 1
    err = capsys.readouterr().err
    assert "mcp-giu web:" in err
    assert "DATABASE_URL" in err


def test_selects_worker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without DATABASE_URL the worker stops at its settings, before any database work.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["worker"]) == 1
    assert "mcp-giu worker:" in capsys.readouterr().err


def test_selects_migrate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A bad app role password stops the migrate job before it connects.
    monkeypatch.setenv("DATABASE_URL", "postgresql://giu:x@localhost:1/giu")
    monkeypatch.setenv("APP_DB_PASSWORD", "too-short-secret")
    assert main(["migrate"]) == 1
    err = capsys.readouterr().err
    assert "mcp-giu migrate:" in err
    assert "too-short-secret" not in err


@pytest.mark.parametrize("argv", [[], ["unknown"]])
def test_rejects_missing_or_unknown_process(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
