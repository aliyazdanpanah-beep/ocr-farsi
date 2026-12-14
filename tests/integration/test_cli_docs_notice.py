import pytest

from parsextract.cli.commands import main
from parsextract.cli.docs_notice import DOCS_URL

SUBCOMMANDS = [[], ["init"], ["process"], ["doctor"], ["bina"], ["bina", "download"], ["bina", "check"], ["ai"], ["ai", "setup"], ["report"]]


@pytest.mark.parametrize("cmd", SUBCOMMANDS)
def test_every_help_page_shows_docs_link(cmd, capsys, monkeypatch):
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    with pytest.raises(SystemExit) as exc:
        main([*cmd, "-h"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert DOCS_URL in out and "\033[" not in out  # captured stdout is not a terminal: plain text


def test_command_output_has_no_docs_link(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["init"]) == 0
    assert DOCS_URL not in capsys.readouterr().err


def test_notice_is_blue_when_colour_is_forced(monkeypatch, capsys):
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)
    with pytest.raises(SystemExit):
        main(["-h"])
    assert "\033[94m" in capsys.readouterr().out


def test_no_color_disables_blue(monkeypatch, capsys):
    monkeypatch.setenv("NO_COLOR", "1")
    with pytest.raises(SystemExit):
        main(["-h"])
    assert "\033[" not in capsys.readouterr().out
