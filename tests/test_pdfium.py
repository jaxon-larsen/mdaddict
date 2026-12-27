"""Permissive PDF behavior must execute without importing the legacy stack."""
import builtins
import io

import pytest

pytest.importorskip("pypdfium2")
pypdf = pytest.importorskip("pypdf")

from mdaddict import ExtractOptions, MissingDependencyError, extract


@pytest.fixture(autouse=True)
def no_legacy_imports(monkeypatch):
    original = builtins.__import__

    def checked(name, *args, **kwargs):
        if name.split(".")[0] in {"pymupdf", "pymupdf4llm"}:
            pytest.fail("PDFium attempted to import the optional PyMuPDF stack")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", checked)


@pytest.fixture
def pdf_source(tmp_path):
    def write(content):
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        writer = pypdf.PdfWriter()
        page = writer.add_blank_page(width=400, height=240)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                NameObject("/Subtype"): NameObject("/Type1"),
                                NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(content.encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        path = tmp_path / "source.pdf"
        writer.write(path)
        writer.close()
        return path
    return write


PROSE = "BT /F1 12 Tf 40 200 Td (Preserve the original measurements and conditions.) Tj ET\n"


def convert(source, **options):
    return extract(source, options=ExtractOptions(pdf_backend="pdfium", ocr="off", **options))


def test_plain_text_and_cache_spans_without_legacy_imports(pdf_source, tmp_path):
    path = pdf_source(PROSE)
    result = extract(path, options=ExtractOptions(pdf_backend="pdfium", ocr="off"), out_dir=tmp_path / "out")
    assert "original measurements" in result.markdown and result.status == "success"
    result.validate_contract()
    cached = extract(path, options=ExtractOptions(pdf_backend="pdfium", ocr="off"), out_dir=tmp_path / "out")
    assert cached.cache_hit and cached.blocks == result.blocks


@pytest.mark.parametrize("content", [
    "BT /F1 12 Tf 40 120 Td (x =) Tj 40 9 Td (1) Tj 0 -24 Td (2) Tj ET 79 123 m 96 123 l S",
    "40 80 m 300 80 l 300 150 l 40 150 l h S 150 80 m 150 150 l S",
    "BT /F1 12 Tf 40 120 Td (E = mc) Tj /F1 8 Tf 2 6 Td (2) Tj ET",
])
def test_uninterpreted_math_or_vector_structure_keeps_a_hold(pdf_source, content):
    result = convert(pdf_source(PROSE + content))
    assert result.status == "partial" and result.review_status == "needs_review"
    issues = [issue for issue in result.issues if issue.severity == "unresolved"]
    assert issues and all(issue.block_ids == ["page:1"] for issue in issues)
    result.validate_contract()


def test_failed_object_inspection_keeps_a_hold(pdf_source, monkeypatch):
    import pypdfium2
    def broken(*args, **kwargs):
        raise pypdfium2.PdfiumError("object enumeration failed")
    monkeypatch.setattr(pypdfium2.PdfPage, "get_objects", broken)
    result = convert(pdf_source(PROSE))
    assert result.status == "partial"
    assert any(issue.code == "pdf_layout_unresolved" for issue in result.issues)


def test_pdfium_ai_repair_runs_without_pymupdf(pdf_source):
    import json
    from mdaddict import AIResponse

    path = pdf_source(PROSE + "BT /F1 12 Tf 40 120 Td (x = 2) Tj ET")

    # Budget 0 makes zero provider calls and leaves the page held.
    class ZeroProvider:
        name, model_id = "test-double", "no-model"
        settings, cache_identity = {}, {"revision": "no-calls"}

        def call(self, request):
            pytest.fail("No AI requests authorized")

    held = extract(path, ai_provider=ZeroProvider(),
                   options=ExtractOptions(pdf_backend="pdfium", ocr="off", max_ai_requests=0))
    assert held.status == "partial" and held.usage["requests"] == 0
    assert any(issue.code == "vision_region_unresolved" for issue in held.issues)

    # Explicit provider double repairs and verifies on PDFium without importing PyMuPDF.
    class RepairProvider:
        name, model_id = "test-double", "repair-v1"
        settings, cache_identity = {}, {"revision": "1"}

        def __init__(self):
            self.tasks = []

        def call(self, request):
            self.tasks.append(request.task)
            assert request.images and request.images[0].startswith(b"\x89PNG")
            if request.task == "verify":
                return AIResponse(json.dumps({"decisions": [{"id": "p1-page", "status": "pass"}]}))
            return AIResponse(json.dumps({"patches": [{
                "id": "p1-page",
                "markdown": "Preserve the original measurements and conditions.\n\n$x = 2$",
            }]}))

    provider = RepairProvider()
    repaired = extract(path, ai_provider=provider,
                       options=ExtractOptions(pdf_backend="pdfium", ocr="off", max_ai_requests=4))
    assert provider.tasks == ["transcribe", "verify"]
    assert "$x = 2$" in repaired.markdown
    assert repaired.blocks[0].method == "ai"
    assert any(issue.code == "ai_transcription_review" for issue in repaired.issues)
    assert repaired.review_status == "needs_review"
    repaired.validate_contract()


def test_pdfium_recovers_ruled_and_merged_header_tables_without_false_tables():
    from pathlib import Path
    fixture = Path(__file__).parent / "fixtures" / "table-controls.pdf"
    result = convert(fixture)
    p1 = result.markdown[result.blocks[0].start:result.blocks[0].end]
    p2 = result.markdown[result.blocks[1].start:result.blocks[1].end]
    p3 = result.markdown[result.blocks[2].start:result.blocks[2].end]
    p4 = result.markdown[result.blocks[3].start:result.blocks[3].end]
    p5 = result.markdown[result.blocks[4].start:result.blocks[4].end]
    assert "| Case | Value | Count |" in p1
    assert "| B |  | 0 |" in p1
    assert p1.count("| C | ready | 1 |") == 2
    assert "Borderless Empty Repetition" in p2 and "ready" in p2
    assert "|" not in p2.replace("Invented evaluation control | page 2", "")
    assert '<th colspan="2">Readings</th><th rowspan="2">Status</th>' in p3
    assert "<tr><td>Trial A</td><td>Trial B</td></tr>" in p3
    assert "<tr><td></td><td>5</td><td>Hold</td></tr>" in p3
    assert "|" not in p4.replace("Invented evaluation control | page 4", "")
    assert "|" not in p5.replace("Invented evaluation control | page 5", "")
    assert not any(i.code == "pdf_layout_unresolved" for i in result.issues)
    result.validate_contract()


def test_pdfium_thin_filled_rules_form_table(pdf_source):
    # 2x2 table built entirely from thin filled rectangles (re f).
    rules = (
        "40 160 200 1 re f 40 130 200 1 re f 40 100 200 1 re f "
        "40 100 1 61 re f 140 100 1 61 re f 239 100 1 61 re f "
        "BT /F1 11 Tf 50 142 Td (Key) Tj ET "
        "BT /F1 11 Tf 150 142 Td (Val) Tj ET "
        "BT /F1 11 Tf 50 112 Td (A) Tj ET "
        "BT /F1 11 Tf 150 112 Td (7) Tj ET "
    )
    result = convert(pdf_source(PROSE + rules))
    assert "| Key | Val |" in result.markdown
    assert "| A | 7 |" in result.markdown
    assert result.status == "success"
    result.validate_contract()


@pytest.mark.parametrize("decorative", [
    "20 180 m 380 180 l S",                    # wide horizontal rule (>= 60% width)
    "0.95 g 0 0 400 240 re f",                 # full-page solid background fill
    "20 20 360 200 re S",                      # outer page border frame (>= 80% W & H)
])
def test_pdfium_decorative_vectors_do_not_trigger_layout_hold(pdf_source, decorative):
    result = convert(pdf_source(decorative + "\n" + PROSE))
    assert result.status == "success"
    assert not any(issue.code == "pdf_layout_unresolved" for issue in result.issues)
    result.validate_contract()


def test_pdfium_ambiguous_table_and_curved_paths_keep_holds(pdf_source):
    # Partial vertical stubs inside a 2-row grid create non-rectangular cells.
    non_rect = (
        "40 160 m 340 160 l S 40 130 m 240 130 l S 40 100 m 340 100 l S "
        "40 100 m 40 160 l S 340 100 m 340 160 l S "
        "140 100 m 140 130 l S 240 130 m 240 160 l S "
        "BT /F1 11 Tf 50 142 Td (A) Tj ET BT /F1 11 Tf 250 112 Td (B) Tj ET "
    )
    res_ambig = convert(pdf_source(PROSE + non_rect))
    assert res_ambig.status == "partial"
    assert any(i.code == "pdf_table_structure_unresolved" for i in res_ambig.issues)

    # Curved Bezier path remains unresolved.
    curve = "40 100 m 100 180 180 20 240 100 c S"
    res_curve = convert(pdf_source(PROSE + curve))
    assert res_curve.status == "partial"
    assert any(i.code == "pdf_layout_unresolved" for i in res_curve.issues)


def test_pdfium_ambiguous_border_char_and_stroke_fill_box_keep_holds(pdf_source):
    # Visible character centered right on the internal vertical border (x=140) is ambiguous.
    border_char = (
        "40 160 m 240 160 l S 40 130 m 240 130 l S 40 100 m 240 100 l S "
        "40 100 m 40 160 l S 140 100 m 140 160 l S 240 100 m 240 160 l S "
        "BT /F1 11 Tf 136.5 142 Td (X) Tj ET "
        "BT /F1 11 Tf 50 112 Td (A) Tj ET BT /F1 11 Tf 150 112 Td (B) Tj ET "
    )
    res_border = convert(pdf_source(PROSE + border_char))
    assert res_border.status == "partial"
    assert any(i.code == "pdf_table_structure_unresolved" for i in res_border.issues)

    # Non-decorative filled+stroked box (re B) cannot masquerade as bare rules.
    stroke_fill = "0.9 g 100 100 80 50 re B"
    res_box = convert(pdf_source(PROSE + stroke_fill))
    assert res_box.status == "partial"
    assert any(i.code == "pdf_layout_unresolved" for i in res_box.issues)


def test_pdfium_ocr_math_keeps_math_unresolved_hold(pdf_source, monkeypatch):
    from mdaddict.extract_offline import OfflineExtractor
    monkeypatch.setattr(OfflineExtractor, "ocr_image", lambda self, data, loc: "E = mc^2")
    # Force OCR on a prose page with empty text-layer math.
    result = extract(pdf_source(PROSE), options=ExtractOptions(pdf_backend="pdfium", ocr="force"))
    assert result.status == "partial"
    assert any(i.code == "pdf_math_unresolved" and i.severity == "unresolved" for i in result.issues)


def test_pdfium_reconstruct_lines_linear_and_unicode_spaces():
    from mdaddict.pdfium_tables import _reconstruct_lines
    # Two words joined tightly with an explicit NBSP on a 400-line synthetic page.
    chars = []
    for row in range(400):
        y = row * 14.0
        for idx, ch in enumerate("Alpha"):
            chars.append((ch, (idx * 6.0, y, idx * 6.0 + 5.8, y + 10.0)))
        chars.append(("\u00a0", (30.0, y, 30.8, y + 10.0)))
        for idx, ch in enumerate("Beta"):
            chars.append((ch, (30.8 + idx * 6.0, y, 30.8 + idx * 6.0 + 5.8, y + 10.0)))
    lines = _reconstruct_lines(chars)
    assert len(lines) == 400
    assert all(text == "Alpha Beta" for _, text in lines)


def test_pdfium_rendering_caps_longest_side():
    from PIL import Image
    from mdaddict.pdf_pdfium import _render_png
    scales = []
    class Bitmap:
        def to_pil(self):
            return Image.new("RGB", (2, 2))
        def close(self):
            pass
    class Page:
        def get_size(self):
            return 10_000, 20_000
        def render(self, scale):
            scales.append(scale)
            return Bitmap()
    with Image.open(io.BytesIO(_render_png(Page(), 300))) as image:
        assert image.format == "PNG"
    assert max(Page().get_size()) * scales[0] <= 2400


def test_math_hold_survives_cache_and_severity_downgrade(pdf_source, tmp_path):
    from dataclasses import asdict
    from mdaddict import ExtractResult
    path = pdf_source(PROSE + "BT /F1 12 Tf 40 120 Td (x = 2) Tj ET")
    options = ExtractOptions(pdf_backend="pdfium", ocr="off")
    first = extract(path, options=options, out_dir=tmp_path / "out")
    cached = extract(path, options=options, out_dir=tmp_path / "out")
    assert first.status == cached.status == "partial" and cached.cache_hit
    record = asdict(cached)
    for issue in record["issues"]:
        issue["severity"] = "informational"
    restored = ExtractResult(**record)
    restored.refresh_status()
    assert restored.status == "partial" and restored.review_status == "needs_review"


def test_auto_pdf_backend_prefers_pdfium_and_falls_back_when_absent(monkeypatch):
    import importlib.util
    from mdaddict.extract_offline import OfflineExtractor

    real_find_spec = importlib.util.find_spec
    # When both stacks appear installed, auto must select permissive pdfium.
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name in {"pypdfium2", "pymupdf", "pymupdf4llm"} else real_find_spec(name))
    assert OfflineExtractor(ExtractOptions(pdf_backend="auto"))._resolve_pdf_backend() == "pdfium"
    assert OfflineExtractor(ExtractOptions(pdf_backend="pymupdf"))._resolve_pdf_backend() == "pymupdf"
    # When pdfium is absent and pymupdf is present, auto falls back to pymupdf.
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None if name == "pypdfium2" else (object() if name in {"pymupdf", "pymupdf4llm"} else real_find_spec(name)))
    assert OfflineExtractor(ExtractOptions(pdf_backend="auto"))._resolve_pdf_backend() == "pymupdf"


def test_pdfium_shifted_mediabox_rotated_decor_and_twocol_table(tmp_path):
    from pathlib import Path
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

    def write_pdf(name, *, mediabox, rotate, content):
        writer = pypdf.PdfWriter()
        page = writer.add_blank_page(width=mediabox[2] - mediabox[0], height=mediabox[3] - mediabox[1])
        page[NameObject("/MediaBox")] = ArrayObject([FloatObject(v) for v in mediabox])
        if rotate:
            page[NameObject("/Rotate")] = NumberObject(rotate)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
        })
        stream = DecodedStreamObject()
        stream.set_data(content.encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        path = tmp_path / name
        writer.write(path)
        writer.close()
        return path

    # Shifted MediaBox + Rotate 90 with top header bar, wide rule, and ruled table.
    rotated_decor = write_pdf(
        "rot90_shifted.pdf",
        mediabox=(100, 50, 500, 350),
        rotate=90,
        content=(
            "120 250 m 480 250 l S 0.9 g 110 325 380 20 re f "
            "BT /F1 12 Tf 140 290 Td (Rotated shifted) Tj ET "
            "140 210 m 340 210 l S 140 180 m 340 180 l S 140 150 m 340 150 l S "
            "140 150 m 140 210 l S 240 150 m 240 210 l S 340 150 m 340 210 l S "
            "BT /F1 10 Tf 150 192 Td (Key) Tj ET BT /F1 10 Tf 250 192 Td (Val) Tj ET "
            "BT /F1 10 Tf 150 162 Td (X) Tj ET BT /F1 10 Tf 250 162 Td (1) Tj ET"
        ),
    )
    rot_res = convert(rotated_decor)
    assert rot_res.status == "success"
    assert not any(i.code == "pdf_layout_unresolved" for i in rot_res.issues)
    assert "| Key | Val |" in rot_res.markdown and "| X | 1 |" in rot_res.markdown
    rot_res.validate_contract()

    # Two-column page with a ruled table in column 1 keeps column lines separated.
    twocol = write_pdf(
        "twocol_table.pdf",
        mediabox=(0, 0, 400, 300),
        rotate=0,
        content=(
            "BT /F1 10 Tf 36 250 Td (Left col 1) Tj 0 -14 Td (Left col 2) Tj 0 -14 Td (Left col 3) Tj ET "
            "BT /F1 10 Tf 220 250 Td (Right col 1) Tj 0 -14 Td (Right col 2) Tj 0 -14 Td (Right col 3) Tj ET "
            "36 192 m 176 192 l S 36 168 m 176 168 l S 36 144 m 176 144 l S "
            "36 144 m 36 192 l S 106 144 m 106 192 l S 176 144 m 176 192 l S "
            "BT /F1 10 Tf 42 175 Td (A) Tj ET BT /F1 10 Tf 112 175 Td (B) Tj ET "
            "BT /F1 10 Tf 42 151 Td (1) Tj ET BT /F1 10 Tf 112 151 Td (2) Tj ET"
        ),
    )
    col_res = convert(twocol)
    assert col_res.status == "success"
    assert "Left col 1 Right col 1" not in col_res.markdown
    assert col_res.markdown.index("Left col 3") < col_res.markdown.index("| A | B |") < col_res.markdown.index("Right col 1")
    col_res.validate_contract()

    # Ordinary multi-column fixture via default pdf_backend="auto" uses PDFium.
    auto_multi = extract(Path(__file__).parent / "fixtures" / "ordinary-multi-column.pdf", options=ExtractOptions(ocr="off"))
    assert auto_multi.extractor == "offline:pypdfium2"
    assert auto_multi.status == "success"
    assert auto_multi.markdown.index("6. Subtract the baseline") < auto_multi.markdown.index("Keep the original units")

    # Aligned single-token key-value rows below a narrow table stay row-paired.
    kv_pdf = write_pdf(
        "kv_below_table.pdf",
        mediabox=(0, 0, 400, 300),
        rotate=0,
        content=(
            "36 220 m 136 220 l S 36 196 m 136 196 l S 36 172 m 136 172 l S "
            "36 172 m 36 220 l S 86 172 m 86 220 l S 136 172 m 136 220 l S "
            "BT /F1 10 Tf 42 203 Td (K) Tj ET BT /F1 10 Tf 92 203 Td (V) Tj ET "
            "BT /F1 10 Tf 42 179 Td (A) Tj ET BT /F1 10 Tf 92 179 Td (1) Tj ET "
            "BT /F1 10 Tf 36 130 Td (Subtotal) Tj ET BT /F1 10 Tf 180 130 Td (10.00) Tj ET "
            "BT /F1 10 Tf 36 116 Td (Tax) Tj ET BT /F1 10 Tf 180 116 Td (0.80) Tj ET "
            "BT /F1 10 Tf 36 102 Td (Total) Tj ET BT /F1 10 Tf 180 102 Td (10.80) Tj ET"
        ),
    )
    kv_res = convert(kv_pdf)
    assert "Subtotal 10.00" in kv_res.markdown
    assert "Tax 0.80" in kv_res.markdown
    assert "Total 10.80" in kv_res.markdown
    kv_res.validate_contract()


def test_render_page_png_public_api_and_unified_math_recovery(pdf_source):
    from PIL import Image
    from mdaddict import render_page_png
    from mdaddict.pdfium_tables import _reconstruct_lines

    path = pdf_source(PROSE)
    png = render_page_png(path, 1, dpi=96)
    with Image.open(io.BytesIO(png)) as img:
        assert img.format == "PNG"
    assert render_page_png(path.read_bytes(), 1, dpi=72).startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        render_page_png(path, 0)
    with pytest.raises(ValueError):
        render_page_png(path, True)
    with pytest.raises(ValueError):
        render_page_png(path, 2)

    # Stacked fraction is recovered deterministically as LaTeX while keeping an unresolved hold.
    frac_path = pdf_source(
        PROSE + "BT /F1 12 Tf 40 120 Td (x =) Tj 40 9 Td (1) Tj 0 -20 Td (2) Tj ET 79 123 m 96 123 l S"
    )
    res = convert(frac_path)
    assert r"\frac{1}{2}" in res.markdown
    assert res.status == "partial"
    assert any(i.code == "pdf_math_unresolved" and i.severity == "unresolved" for i in res.issues)
    res.validate_contract()

    # Synthetic zero-width space falling inside a tight kerning pair does not split the word.
    chars = [
        ("f", (10.0, 0.0, 13.5, 12.0)),
        ("o", (13.0, 0.0, 18.0, 12.0)),
        ("r", (18.06, 0.0, 22.0, 12.0)),
        (" ", (18.4, 0.0, 18.4, 0.0)),
        ("Y", (25.2, 0.0, 32.8, 12.0)),
    ]
    assert [text for _, text in _reconstruct_lines(chars)] == ["for Y"]


def test_pdfium_open_grid_table_header_alignment_and_vision_region_crops(tmp_path):
    import json
    from mdaddict import AIResponse

    # Open-grid numeric table with header rule + internal vertical divider.
    # Header clusters align cleanly with the 4 numeric body columns without string-matching raw text.
    content = (
        "90 160 m 160 160 l S 110 100 m 110 174 l S "
        "BT /F1 9 Tf 96 164 Td (x) Tj 8 0 Td (y) Tj 8 0 Td (x) Tj 8 0 Td (y+f) Tj ET "
        "BT /F1 9 Tf 96 146 Td (0) Tj 8 0 Td (0) Tj 8 0 Td (0) Tj 12 0 Td (1) Tj ET "
        "BT /F1 9 Tf 96 134 Td (0) Tj 8 0 Td (1) Tj 8 0 Td (0) Tj 12 0 Td (0) Tj ET "
        "BT /F1 9 Tf 96 122 Td (1) Tj 8 0 Td (0) Tj 8 0 Td (1) Tj 12 0 Td (0) Tj ET "
        "BT /F1 9 Tf 96 110 Td (1) Tj 8 0 Td (1) Tj 8 0 Td (1) Tj 12 0 Td (1) Tj ET"
    )
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=400, height=240)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    stream = DecodedStreamObject()
    stream.set_data((PROSE + content).encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    path = tmp_path / "open_grid.pdf"
    writer.write(path)
    writer.close()

    res = convert(path)
    assert "| x | y | x | y+f |" in res.markdown
    assert "| 0 | 0 | 0 | 1 |" in res.markdown
    assert "| 1 | 1 | 1 | 1 |" in res.markdown
    res.validate_contract()

    # Check VisionExtractor._pdf_pdfium succeeds on the same page with a deterministic provider.
    class Provider:
        name, model_id = "test-double", "v1"
        settings, cache_identity = {}, {"rev": "1"}

        def call(self, request):
            assert request.images and request.images[0].startswith(b"\x89PNG")
            if request.task == "verify":
                return AIResponse(json.dumps({"decisions": [{"id": "p1-page", "status": "pass"}]}))
            return AIResponse(json.dumps({"patches": [{"id": "p1-page", "markdown": res.markdown}]}))

    v_res = extract(path, ai_provider=Provider(), options=ExtractOptions(pdf_backend="pdfium", ocr="off", max_ai_requests=2))
    assert "| x | y | x | y+f |" in v_res.markdown
    v_res.validate_contract()


def test_type1_fontfile_encoding_and_single_pdf_reader_parse(tmp_path, monkeypatch):
    import pypdf as pypdf_mod
    from mdaddict.pdf_geometry import _type1_fontfile_encoding

    class Stream:
        def get_data(self):
            return b"%!FontType1\n/Encoding 256 array\ndup 105 /angbracketright put\ndup 99 /unknown put\ncurrentfile eexec\ndup 100 /angbracketleft put\n"

    font_obj = {
        "/Subtype": "/Type1",
        "/FontDescriptor": {"/FontFile": Stream()},
    }
    assert _type1_fontfile_encoding(font_obj, {"angbracketright": "⟩", "angbracketleft": "⟨"}) == {105: "⟩"}
    assert _type1_fontfile_encoding({**font_obj, "/ToUnicode": Stream()}, {"angbracketright": "⟩"}) == {}

    # Confirm PDFium conversion parses the PDF with pypdf.PdfReader only once (forms + font maps).
    calls = []
    real_reader = pypdf_mod.PdfReader
    def counted(*args, **kwargs):
        calls.append(args[0])
        return real_reader(*args, **kwargs)
    monkeypatch.setattr(pypdf_mod, "PdfReader", counted)
    from pathlib import Path
    convert(Path(__file__).parent / "fixtures" / "table-controls.pdf")
    assert len(calls) == 1


def test_review_fixes_rotated_crop_open_grid_issues_and_error_holds(tmp_path, monkeypatch):
    import json
    import pypdfium2
    from PIL import Image
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject
    from mdaddict import AIResponse
    from mdaddict.pdf_geometry import _tile_pil_crop, render_region_pdfium
    import mdaddict.pdf_pdfium as pdf_pdfium_mod
    from mdaddict.fidelity_geometry import _fraction_segments

    # 1. render_region_pdfium maps unrotated top-left bbox through /Rotate 90 on shifted MediaBox.
    # MediaBox (100, 50, 500, 350): page_w=400, page_h=300; unrotated top-left (20..80, 20..60)
    # sits at PDF user coords (120..180, 290..330).
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=400, height=300)
    page[NameObject("/MediaBox")] = ArrayObject([FloatObject(v) for v in (100, 50, 500, 350)])
    page[NameObject("/Rotate")] = NumberObject(90)
    stream = DecodedStreamObject()
    stream.set_data(b"0 0 0 rg 120 290 60 40 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    rot_path = tmp_path / "rot_crop.pdf"
    writer.write(rot_path)
    writer.close()

    with pypdfium2.PdfDocument(str(rot_path)) as doc:
        pg = doc[0]
        try:
            crops = render_region_pdfium(pg, (20, 20, 80, 60), dpi=72)
            assert len(crops) == 1
            with Image.open(io.BytesIO(crops[0])) as im:
                assert im.convert("L").getextrema()[1] < 16  # Entire crop lands inside black box.
        finally:
            pg.close()

    # Tiling slices an existing PIL image instead of re-rendering.
    noisy = Image.effect_noise((1800, 1800), 100).convert("RGB")
    tiles = _tile_pil_crop(noisy, 1800.0, 1800.0)
    noisy.close()
    assert len(tiles) >= 2 and all(len(t) <= 3_500_000 for t in tiles)

    # 2. Open-grid numeric table without math does not emit pdf_math_unresolved.
    grid_writer = pypdf.PdfWriter()
    gpage = grid_writer.add_blank_page(width=400, height=300)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    gpage[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): grid_writer._add_object(font)})
    })
    gops = ["40 210 m 150 210 l S 88 148 m 88 230 l S"]
    for y_top, row in ((85, ("x", "y")), (105, ("0", "1")), (125, ("1", "0")), (145, ("1", "1"))):
        for x, val in zip((50, 110), row):
            gops.append(f"BT /F1 10 Tf {x} {300 - y_top} Td ({val}) Tj ET")
    gstream = DecodedStreamObject()
    gstream.set_data("\n".join(gops).encode("ascii"))
    gpage[NameObject("/Contents")] = grid_writer._add_object(gstream)
    grid_path = tmp_path / "open_grid_no_math.pdf"
    grid_writer.write(grid_path)
    grid_writer.close()

    grid_res = convert(grid_path)
    assert "| x | y |" in grid_res.markdown and "| 1 | 1 |" in grid_res.markdown
    assert not any(i.code == "pdf_math_unresolved" for i in grid_res.issues)
    assert any(i.code == "pdf_layout_unresolved" and i.severity == "unresolved" for i in grid_res.issues)

    # 3. Grayscale (mode="L") and 1-bit PNG stencil masks decode without PyMuPDF;
    # empty and malformed masks stay False.
    buf_1bit = io.BytesIO()
    Image.new("1", (1, 1), 1).save(buf_1bit, format="PNG")
    buf_l_white = io.BytesIO()
    Image.new("L", (1, 1), 255).save(buf_l_white, format="PNG")
    buf_l_empty = io.BytesIO()
    Image.new("L", (1, 1), 0).save(buf_l_empty, format="PNG")

    def mask_raw(payload):
        return {
            "width": 200, "height": 200,
            "blocks": [{"type": 1, "bbox": (50, 100, 70, 100.5), "transform": (20, 0, 0, 0.5, 50, 100),
                        "width": 1, "height": 1, "colorspace": 0, "bpc": 1, "image": payload}],
        }

    assert _fraction_segments([], mask_raw(buf_1bit.getvalue()), (0, 0, 200, 200)) == [(50, 100.25, 70)]
    assert _fraction_segments([], mask_raw(buf_l_white.getvalue()), (0, 0, 200, 200)) == [(50, 100.25, 70)]
    assert _fraction_segments([], mask_raw(buf_l_empty.getvalue()), (0, 0, 200, 200)) == []
    assert _fraction_segments([], mask_raw(b"not-a-png"), (0, 0, 200, 200)) == []

    # 4. _recover_pdfium_math failures emit holds in both offline and vision PDFium paths.
    real_recover = pdf_pdfium_mod._recover_pdfium_math
    def boom(*args, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(pdf_pdfium_mod, "_recover_pdfium_math", boom)
    err_res = convert(grid_path)
    assert any("geometry/math inspection failed" in i.message and i.code == "pdf_layout_unresolved" for i in err_res.issues)

    class Provider:
        name, model_id = "test-double", "v1"
        settings, cache_identity = {}, {"rev": "1"}

        def call(self, request):
            if request.task == "verify":
                return AIResponse(json.dumps({"decisions": [{"id": "p1-page", "status": "pass"}]}))
            return AIResponse(json.dumps({"patches": [{"id": "p1-page", "markdown": "ok"}]}))

    v_err = extract(grid_path, ai_provider=Provider(), options=ExtractOptions(pdf_backend="pdfium", ocr="off", max_ai_requests=2))
    assert any("geometry/math inspection failed" in r["reason"] for r in v_err.metadata["fidelity"][0]["regions"])

    # 5. VisionExtractor._pdf_pdfium keeps full-page review for ocr='force' even when local regions exist.
    monkeypatch.setattr(pdf_pdfium_mod, "_recover_pdfium_math", real_recover)
    from mdaddict.fidelity_geometry import PageAnalysis, Region
    def with_local_region(ad_page, text, geom, pdf_math_present, raw):
        local = Region("region-1", "math", (40, 80, 90, 110), 0, min(len(text), 5), text[:5], reason="local math")
        return PageAnalysis(text, [local], 0), [], False
    monkeypatch.setattr(pdf_pdfium_mod, "_recover_pdfium_math", with_local_region)
    v_force = extract(grid_path, ai_provider=Provider(), options=ExtractOptions(pdf_backend="pdfium", ocr="force", max_ai_requests=2))
    regs = v_force.metadata["fidelity"][0]["regions"]
    assert len(regs) == 1 and regs[0]["id"] == "p1-page" and "forced OCR/vision inspection" in regs[0]["reason"]


def test_shared_pdfium_modules_have_no_pymupdf_imports():
    import ast
    from pathlib import Path
    import mdaddict

    pkg_dir = Path(mdaddict.__file__).resolve().parent
    forbidden = {"pymupdf", "pymupdf4llm", "fitz"}
    modules = (
        "pdf_geometry.py",
        "pdf_pdfium.py",
        "pdfium_tables.py",
        "fidelity_geometry.py",
        "native_math.py",
        "pdf_forms.py",
    )
    for name in modules:
        tree = ast.parse((pkg_dir / name).read_text(encoding="utf-8"), filename=name)
        allowed_scopes = set()
        if name == "native_math.py":
            # Only the optional PyMuPDF temp-PDF redaction helper may import pymupdf.
            for fn in ast.walk(tree):
                if isinstance(fn, ast.FunctionDef) and fn.name == "prepare_math_page":
                    allowed_scopes.update(ast.walk(fn))
        for node in ast.walk(tree):
            if node in allowed_scopes:
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{name} imports from {node.module}"
