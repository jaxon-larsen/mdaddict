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


def test_cli_clean_rejects_json_and_batch_directory_conversion(tmp_path, capsys):
    src_dir = tmp_path / "inputs"
    (src_dir / "nested").mkdir(parents=True)
    (src_dir / "a.txt").write_text("Alpha\n", encoding="utf-8")
    (src_dir / "nested" / "b.md").write_text("<!-- page: 1 -->\n\nBeta\n\n<!-- user note -->\n", encoding="utf-8")
    (src_dir / "skip.bin").write_bytes(b"\x00\x01")
    out_dir = tmp_path / "out"

    # Single-file --clean strips mdaddict provenance comment but preserves user HTML comments.
    assert main([str(src_dir / "nested" / "b.md"), "--clean"]) == 0
    cleaned = capsys.readouterr().out
    assert "<!-- page: 1 -->" not in cleaned
    assert "Beta" in cleaned and "<!-- user note -->" in cleaned

    # --clean cannot be combined with --json.
    assert main([str(src_dir / "a.txt"), "--clean", "--json"]) == 1
    assert "--clean" in capsys.readouterr().err

    # Directory mode requires --output-dir.
    assert main([str(src_dir)]) == 1
    assert "--output-dir" in capsys.readouterr().err

    # Directory conversion writes relative .md outputs, skips unsupported files, prints summary.
    assert main([str(src_dir), "--output-dir", str(out_dir), "--clean", "--quiet", "--summary"]) == 0
    err = capsys.readouterr().err
    assert "converted=2 failed=0 skipped=1" in err
    assert (out_dir / "a.md").read_text(encoding="utf-8") == "Alpha\n"
    b_out = (out_dir / "nested" / "b.md").read_text(encoding="utf-8")
    assert "<!-- page: 1 -->" not in b_out and "<!-- user note -->" in b_out

    # Stem collision (a.txt + a.md) disambiguates deterministically.
    (src_dir / "a.md").write_text("Markdown A\n", encoding="utf-8")
    out_collide = tmp_path / "out2"
    assert main([str(src_dir / "a.txt"), str(src_dir / "a.md"), "--output-dir", str(out_collide), "--summary"]) == 0
    assert (out_collide / "a.md").is_file()
    assert (out_collide / "a.txt.md").is_file() or (out_collide / "a.md.md").is_file()

    # 3+ identical basenames from distinct directories never overwrite each other.
    triple = []
    for name, body in (("d1", "one\n"), ("d2", "two\n"), ("d3", "three\n")):
        folder = tmp_path / name
        folder.mkdir()
        item = folder / "notes.txt"
        item.write_text(body, encoding="utf-8")
        triple.append(str(item))
    out_triple = tmp_path / "out3"
    assert main([*triple, "--output-dir", str(out_triple), "--summary"]) == 0
    assert sorted(p.read_text(encoding="utf-8") for p in out_triple.iterdir()) == ["one\n", "three\n", "two\n"]

    # Single-file --output-dir writes into the directory; incompatible batch flags fail loudly.
    out_single = tmp_path / "out_single"
    assert main([triple[0], "--output-dir", str(out_single)]) == 0
    assert (out_single / "notes.md").read_text(encoding="utf-8") == "one\n"
    assert main([*triple[:2], "--output-dir", str(out_triple), "--json"]) == 1
    assert "--json" in capsys.readouterr().err
    assert main([*triple[:2], "--output-dir", str(out_triple), "--output", str(tmp_path / "x.md")]) == 1
    assert "--output" in capsys.readouterr().err
    assert main(["-", "--output-dir", str(out_triple)]) == 1
    assert "stdin" in capsys.readouterr().err
    assert main(["https://example.com", "--kind", "url", "--export-assets", str(out_single)]) == 1
    assert "--export-assets" in capsys.readouterr().err
    assert main(["dQw4w9WgXcQ", "--kind", "youtube", "--export-assets", str(out_single)]) == 1
    assert "--export-assets" in capsys.readouterr().err
