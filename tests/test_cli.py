import json

from mdaddict.cli import main


def test_cli_plain_markdown_and_json(tmp_path, capsys):
    source = tmp_path / "source.txt"
    source.write_text("Original content\n", encoding="utf-8")
    assert main([str(source)]) == 0
    assert capsys.readouterr().out == "Original content\n"
    assert main([str(source), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["markdown"] == "Original content\n"


def test_cli_unicode_is_preserved(tmp_path, capsys):
    source = tmp_path / "source.txt"
    source.write_text("λ, ﬁ, and x²\n", encoding="utf-8")
    assert main([str(source), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["markdown"] == "λ, ﬁ, and x²\n"


def test_cli_refuses_input_overwrite_and_has_useful_errors(tmp_path, capsys):
    source = tmp_path / "source.md"
    source.write_text("Keep\n", encoding="utf-8")
    assert main([str(source), "--output", str(source)]) == 1
    assert "must not overwrite" in capsys.readouterr().err
    assert source.read_text(encoding="utf-8") == "Keep\n"
    assert main([str(tmp_path / "absent.pdf")]) == 1
    assert "FileNotFoundError" in capsys.readouterr().err


def test_cli_version_help_groups_and_capabilities_text(capsys):
    import pytest
    from mdaddict import __version__

    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    for heading in ("input and output:", "capabilities:", "extraction options:", "limits:"):
        assert heading in help_text

    assert main(["--capabilities-text"]) == 0
    text_out = capsys.readouterr().out
    assert "capabilities (catalog:" in text_out
    assert "READY" in text_out
    assert "text" in text_out
    assert any(line.startswith("OFFLINE ") and " url " in line for line in text_out.splitlines())
    assert any(line.startswith("PROVIDER") and " audio " in line for line in text_out.splitlines())
    assert not any(line.startswith("MISSING") and " url " in line for line in text_out.splitlines())

    assert main(["--capabilities"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert isinstance(rows, list) and any(row["id"] == "text" for row in rows)
