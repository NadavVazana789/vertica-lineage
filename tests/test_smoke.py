from vcl.cli import main

def test_cli_help_returns_zero(capsys):
    rc = main(["--help"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "vcl" in out
