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
