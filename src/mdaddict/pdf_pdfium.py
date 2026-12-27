"""Permissive PDF → Markdown path using pypdfium2 + pypdf forms and font maps.

Does not import PyMuPDF. Reuses pdfium_tables, pdf_geometry, fidelity_geometry,
native_math, and pdf_order over one normalized unrotated page frame while
retaining honest unresolved holds for unverified math and structure.
"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

from mdaddict.strategy import ExtractionIssue, SourceBlock, SourceLocator, figure, normalize


def _page_text(page) -> str:
    textpage = page.get_textpage()
    try:
        return textpage.get_text_bounded() or ""
    finally:
        textpage.close()


def _render_png(page, dpi: int) -> bytes:
    scale = min(max(dpi, 72) / 72, 2400 / max(page.get_size()))
    bitmap = page.render(scale=scale)
    try:
        with bitmap.to_pil() as pil:
            import io
            stream = io.BytesIO()
            pil.save(stream, format="PNG")
            return stream.getvalue()
    finally:
        bitmap.close()


def render_page_png(source: bytes | str | os.PathLike[str], page_index: int, *, dpi: int = 120) -> bytes:
    """Render one 1-indexed PDF page to PNG bytes using PDFium (no PyMuPDF import)."""
    if not isinstance(page_index, int) or isinstance(page_index, bool) or page_index < 1:
        raise ValueError("page_index must be a positive integer")
    import pypdfium2
    input_arg = source if isinstance(source, (bytes, bytearray)) else str(source)
    with pypdfium2.PdfDocument(input_arg) as doc:
        if page_index > len(doc):
            raise ValueError("Passage page is outside the source")
        page = doc[page_index - 1]
        try:
            return _render_png(page, dpi)
        finally:
            page.close()


def _load_forms_and_pages(adapter, path: Path):
    """Parse path once with pypdf for both AcroForm inspection and font glyph maps."""
    from pypdf import PdfReader
    from mdaddict.pdf_forms import load_forms
    reader = PdfReader(str(path), strict=False)
    forms = load_forms(adapter, path, reader=reader)
    return forms, reader.pages


def _compose_pdfium_page(ad_raw, ad_lines, tables, expressions):
    """Assemble prose, ruled tables, and disjoint recovered math directly from glyph ownership."""
    from collections import Counter
    from mdaddict.native_math import glyph_key
    from mdaddict.pdfium_tables import PDFiumTable, _interleave_markdown

    counts = Counter(
        cid for expr in expressions for cid in {id(c) for c in expr["chars"]}
    )
    safe_exprs = [expr for expr in expressions if all(counts[id(c)] == 1 for c in expr["chars"])]
    if not safe_exprs:
        return None, []
    # Bail if the page contains rotated text lines that _lines() skipped.
    for block in ad_raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            if tuple(line.get("dir", (1, 0))) != (1, 0):
                return None, []
    owned_keys = {glyph_key(c) for expr in safe_exprs for c in expr["chars"]}
    # Only actual ruled tables filter outside chars by bbox; expressions/matrices
    # filter strictly by owned glyph keys so padded bounds can never drop nearby prose.
    outside_chars = [
        (c["c"], c["bbox"])
        for line in ad_lines
        for c in line["chars"]
        if glyph_key(c) not in owned_keys
        and not any(
            t.bbox[0] - 1.5 <= (c["bbox"][0] + c["bbox"][2]) / 2 <= t.bbox[2] + 1.5
            and t.bbox[1] - 1.5 <= (c["bbox"][1] + c["bbox"][3]) / 2 <= t.bbox[3] + 1.5
            for t in tables
        )
    ]

    def _tight_bbox(expr):
        cs = expr["chars"]
        if not cs:
            return expr["bbox"]
        return (
            min(c["bbox"][0] for c in cs),
            min(c["bbox"][1] for c in cs),
            max(c["bbox"][2] for c in cs),
            max(c["bbox"][3] for c in cs),
        )

    blocks = list(tables) + [
        PDFiumTable(_tight_bbox(expr), expr["text"], 0, frozenset())
        for expr in safe_exprs
    ]
    return _interleave_markdown(outside_chars, blocks), safe_exprs


def _recover_pdfium_math(adapter_page, text: str, geom, pdf_math_present, raw: str):
    """Apply bounded native_math + fidelity_geometry recovery without temp PDFs."""
    from mdaddict.fidelity_geometry import _fraction_segments, _lines, _matrices, _ruled_tables, analyze_page
    from mdaddict.native_math import display_expressions, recover_display_math

    ad_raw = adapter_page.get_text("rawdict")
    ad_drawings = adapter_page.get_drawings()
    ad_lines = _lines(adapter_page, ad_raw)
    has_unmapped = any(not c["proven"] for line in ad_lines for c in line["chars"])
    table_boxes = [t.bbox for t in geom.tables]
    ad_bars = [
        bar for bar in _fraction_segments(ad_drawings, ad_raw, tuple(adapter_page.rect))
        if not any(
            tb[0] - 1 <= bar[0] and bar[2] <= tb[2] + 1 and tb[1] - 1 <= bar[1] <= tb[3] + 1
            for tb in table_boxes
        )
    ]
    recovered_math = []
    collected_tables = []
    collected_math = []
    if ad_drawings and not geom.tables:
        _ruled_tables(ad_lines, ad_drawings, text, collected=collected_tables)
    _matrices(ad_lines, text, collected=collected_math)
    if ad_bars or pdf_math_present(raw) or "=" in raw or "≡" in raw or "√" in raw:
        expressions, _pending = display_expressions(ad_lines, ad_bars)
        collected_math.extend(expressions)
    owned_blocks = collected_tables + collected_math
    math_ids = {id(item) for item in collected_math}
    safe_all = []
    if owned_blocks:
        composed, safe_exprs = _compose_pdfium_page(ad_raw, ad_lines, geom.tables, owned_blocks)
        if composed is not None and safe_exprs:
            text = composed
            safe_all = safe_exprs
            recovered_math = [expr for expr in safe_exprs if id(expr) in math_ids]
        elif ad_bars or pdf_math_present(raw) or "=" in raw or "≡" in raw or "√" in raw:
            text, _math_pending, recovered_math = recover_display_math(ad_lines, ad_bars, text)
            safe_all = recovered_math
    found_stub = (lambda: SimpleNamespace(tables=geom.tables)) if geom.tables else (lambda: None)
    analysis = analyze_page(adapter_page, text, found_stub, recovered_math=safe_all)
    return analysis, recovered_math, has_unmapped


def convert_pdf(adapter, path: Path) -> str:
    import pypdfium2
    from pypdfium2 import raw as pdfium
    from mdaddict.extract_offline import pdf_math_present
    from mdaddict.pdf_forms import form_markdown
    from mdaddict.pdf_geometry import PdfiumPageAdapter
    from mdaddict.pdfium_tables import analyze_pdfium_page

    forms, pypdf_pages = _load_forms_and_pages(adapter, path)
    blocks = []
    offset = 0
    try:
        doc = pypdfium2.PdfDocument(str(path))
    except pypdfium2.PdfiumError as error:
        message = str(error).lower()
        if "password" in message or "encrypt" in message:
            raise ValueError("Encrypted PDF: provide an unlocked copy") from error
        raise
    with doc:
        page_count = len(doc)
        adapter.check_pages(page_count)
        for idx in range(page_count):
            page = doc[idx]
            try:
                source = SourceLocator("page", idx + 1)
                block_id = f"page:{idx + 1}"
                method = "native"

                def issue(code, message, severity="review", element=""):
                    message = f"page {idx + 1}: {message}"
                    adapter.warn(message)
                    adapter.issues.append(ExtractionIssue(
                        code, message, SourceLocator("page", idx + 1, element), [block_id], severity))

                raw = _page_text(page)
                geom = analyze_pdfium_page(page, pdfium, pypdfium2.PdfiumError)
                images, structure = geom.images, geom.unresolved_structure
                if geom.inspection_failed:
                    issue("pdf_layout_unresolved", "page-object inspection failed; structure remains unverified", "unresolved")
                else:
                    if geom.ambiguous_table:
                        issue("pdf_table_structure_unresolved", "ruled-table geometry or ownership is ambiguous; layout remains unverified", "unresolved")
                    if structure:
                        # Non-decorative vectors or Form XObjects/shadings may encode
                        # math/table relationships absent from plain text.
                        issue("pdf_layout_unresolved", "vector or nested content may encode math/table relationships absent from plain text", "unresolved")

                recovered_math = []
                if adapter.options.ocr == "force" or (len(raw.strip()) < 20 and images):
                    if adapter.options.ocr == "off":
                        text = figure(f"page {idx + 1}: scan requires OCR")
                        issue("pdf_scan_unresolved", "scan unresolved (--ocr off)", "unresolved")
                    else:
                        method = "ocr"
                        text = adapter.ocr_image(_render_png(page, max(adapter.options.dpi, 200)),
                                                 f"page {idx + 1}")
                        issue("pdf_ocr_review", "OCR transcription requires source review")
                elif geom.tables and geom.markdown is not None:
                    for table in geom.tables:
                        adapter.check_cells(table.cell_count)
                    text = geom.markdown
                    if images:
                        text += "\n\n" + figure(f"page {idx + 1}: embedded visual content not transcribed")
                        issue("pdf_figure_unresolved",
                              "embedded images may contain additional information", "unresolved")
                    if "\ufffd" in text:
                        issue("pdf_glyph_unresolved", "unreadable glyphs; use OCR or AI", "unresolved")
                else:
                    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
                    if not text and images:
                        text = figure(f"page {idx + 1}: embedded visual content not transcribed")
                        issue("pdf_figure_unresolved", "embedded images may contain additional information",
                              "unresolved")
                    elif not text:
                        text = "<!-- blank page or unresolved vector-only content -->"
                        issue("pdf_vector_unresolved", "vector-only content needs vision review", "unresolved")
                    else:
                        # Preserve intentional blank lines; collapse only pure form-feed noise.
                        text = text.replace("\x0c", "\n")
                        if images:
                            text += "\n\n" + figure(f"page {idx + 1}: embedded visual content not transcribed")
                            issue("pdf_figure_unresolved",
                                  "embedded images may contain additional information", "unresolved")
                    if "\ufffd" in text:
                        issue("pdf_glyph_unresolved", "unreadable glyphs; use OCR or AI", "unresolved")

                if method == "native" and not geom.inspection_failed and raw.strip():
                    pypdf_page = pypdf_pages[idx] if idx < len(pypdf_pages) else None
                    try:
                        ad_page = PdfiumPageAdapter(page, pdfium, pdfium_doc=doc, pypdf_page=pypdf_page, page_number=idx)
                        analysis, recovered_math, has_unmapped = _recover_pdfium_math(ad_page, text, geom, pdf_math_present, raw)
                        text = analysis.markdown
                        if has_unmapped and "\ufffd" not in text:
                            issue("pdf_glyph_unresolved", "unmapped glyphs require source verification or OCR", "unresolved")
                    except (pypdfium2.PdfiumError, ValueError, RuntimeError):
                        issue("pdf_layout_unresolved", "geometry/math inspection failed; structure remains unverified", "unresolved")

                math_source = text if method == "ocr" else raw
                if pdf_math_present(math_source) or "^" in math_source or "_" in math_source or recovered_math:
                    issue("pdf_math_unresolved", "mathematical notation requires verification of formula relationships on the PDFium text path", "unresolved")

                if images or structure or any(i.source.index == idx + 1 and i.severity == "unresolved" for i in adapter.issues):
                    asset = adapter.image_evidence.register(_render_png(page, 120), source, block_id, f"Page {idx + 1} visual context")
                    text += f"\n\n![{asset.description}](asset:{asset.asset_id})"
                text += form_markdown(forms, idx + 1)
                chunk = normalize(f"<!-- page: {idx + 1} -->\n\n{text.strip()}")
                adapter.source_blocks.append(
                    SourceBlock(block_id, "page", source, offset, offset + len(chunk), method))
                offset += len(chunk) + 2
                blocks.append(chunk)
            finally:
                page.close()
    return "\n\n".join(blocks)
