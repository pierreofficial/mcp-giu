import pytest

from giu_cms_mcp.__main__ import main


def test_selects_web(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["web"]) == 0
    assert "mcp-giu web:" in capsys.readouterr().err


def test_selects_worker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without DATABASE_URL the worker stops at its settings, before any database work.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["worker"]) == 1
    assert "mcp-giu worker:" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], ["unknown"]])
def test_rejects_missing_or_unknown_process(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
