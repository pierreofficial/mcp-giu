import pytest

from giu_cms_mcp.__main__ import main


@pytest.mark.parametrize("process", ["web", "worker"])
def test_selects_process(process: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([process]) == 0
    assert f"mcp-giu {process}:" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], ["unknown"]])
def test_rejects_missing_or_unknown_process(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
