"""Shared PDFium + pypdf page-geometry adapter (zero PyMuPDF imports).

Normalizes unrotated PDF user-space coordinates into a top-left-origin frame
and exposes the lightweight geometry surface consumed by fidelity_geometry,
native_math, pdf_order, and VisionExtractor.

Invariants:
- `page.get_bbox()` is unrotated user space; `page.get_size()` and
  `page.render()` apply `/Rotate` — route crop boxes through
  `_rotate_bbox_to_display()`.
- `FPDFText_GetFontSize()` ignores the text matrix CTM — scale by
  `math.hypot(mat.a, mat.b)`.
- `get_text_bounded()` emits `\\r\\n` and can drop inter-column spaces — use
  `rawdict` / `_group_text_blocks()` for geometry mapping.
- Recurse into Form XObjects for fonts/paths, retain mapped CMEX glyphs at
  `0x0a`/`0x0c`/`0x0d`, and parse Type1 `/FontFile` encodings only before
  `currentfile eexec`.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import io
import math
import re
import statistics


@dataclass(frozen=True)
class PdfPoint:
    x: float
    y: float


@dataclass(frozen=True)
class PdfRect:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def __iter__(self):
        yield self.x0
        yield self.y0
        yield self.x1
        yield self.y1


def page_bbox_user(page) -> tuple[float, float, float, float]:
    """Return unrotated visible page bounds in PDF user space."""
    try:
        x0, y0, x1, y1 = page.get_bbox()
        bx0, bx1 = (x0, x1) if x0 <= x1 else (x1, x0)
        by0, by1 = (y0, y1) if y0 <= y1 else (y1, y0)
        if bx1 > bx0 and by1 > by0:
            return float(bx0), float(by0), float(bx1), float(by1)
    except Exception:
        pass
    width, height = page.get_size()
    return 0.0, 0.0, float(width), float(height)


def _resolve(obj):
    return obj.get_object() if hasattr(obj, "get_object") else obj


def _type1_fontfile_encoding(font_obj, glyph_to_latex: dict[str, str]) -> dict[int, str]:
    """Read authoritative `dup <code> /<glyph> put` entries from an embedded Type1 FontFile."""
    if font_obj.get("/Subtype") != "/Type1" or font_obj.get("/ToUnicode") is not None:
        return {}
    fd = _resolve(font_obj.get("/FontDescriptor"))
    if not isinstance(fd, dict):
        return {}
    ff = _resolve(fd.get("/FontFile"))
    if not hasattr(ff, "get_data"):
        return {}
    try:
        data = ff.get_data()[:65536]
    except Exception:
        return {}
    eexec_at = data.find(b"currentfile eexec")
    header = data[:eexec_at] if eexec_at >= 0 else data
    mapping: dict[int, str] = {}
    for code_raw, glyph_raw in re.findall(rb"dup\s+(\d{1,3})\s+/([A-Za-z0-9_.-]+)\s+put", header):
        code = int(code_raw)
        glyph = glyph_raw.decode("ascii", errors="ignore")
        if 0 <= code <= 255 and glyph in glyph_to_latex:
            mapping[code] = glyph_to_latex[glyph]
    return mapping


def pypdf_font_glyph_maps(pypdf_page, glyph_to_latex: dict[str, str]) -> dict[str, dict[int, str]]:
    """Build per-font /Differences and Type1 FontFile -> LaTeX maps via pypdf, recursing into Form XObjects."""
    if pypdf_page is None:
        return {}
    font_maps: dict[str, dict[int, str]] = {}
    seen_res: set[int] = set()

    def visit_resources(resources) -> None:
        resources = _resolve(resources)
        if not isinstance(resources, dict):
            return
        marker = id(resources)
        if marker in seen_res or len(seen_res) > 200:
            return
        seen_res.add(marker)
        try:
            fonts = _resolve(resources.get("/Font"))
            if isinstance(fonts, dict):
                for ref in fonts.values():
                    try:
                        font_obj = _resolve(ref)
                        if not isinstance(font_obj, dict):
                            continue
                        font_name = str(font_obj.get("/BaseFont", "")).lstrip("/")
                        mapping: dict[int, str] = {}
                        enc_obj = _resolve(font_obj.get("/Encoding"))
                        if isinstance(enc_obj, dict):
                            differences = _resolve(enc_obj.get("/Differences"))
                            if isinstance(differences, list):
                                current_code = 0
                                for item in differences:
                                    if isinstance(item, int):
                                        current_code = item
                                    else:
                                        glyph = str(item).lstrip("/")
                                        if glyph in glyph_to_latex:
                                            mapping[current_code] = glyph_to_latex[glyph]
                                        current_code += 1
                        if not mapping:
                            mapping = _type1_fontfile_encoding(font_obj, glyph_to_latex)
                        if mapping and font_name:
                            font_maps[font_name] = mapping
                            if "+" in font_name:
                                font_maps[font_name.split("+", 1)[1]] = mapping
                    except Exception:
                        continue
            xobjects = _resolve(resources.get("/XObject"))
            if isinstance(xobjects, dict):
                for ref in xobjects.values():
                    xobj = _resolve(ref)
                    if isinstance(xobj, dict) and xobj.get("/Subtype") == "/Form":
                        visit_resources(xobj.get("/Resources"))
        except Exception:
            return

    visit_resources(pypdf_page.get("/Resources"))
    return font_maps


def _stencil_is_painted(obj, pdfium_raw, pdfium_doc, page) -> bool:
    """Return True if a 1x1 stencil/mask image paints ink (non-empty alpha)."""
    bitmap = None
    if pdfium_doc is not None:
        try:
            bitmap = pdfium_raw.FPDFImageObj_GetRenderedBitmap(pdfium_doc.raw, page.raw, obj.raw)
        except Exception:
            bitmap = None
    if not bitmap:
        try:
            bitmap = pdfium_raw.FPDFImageObj_GetBitmap(obj.raw)
        except Exception:
            bitmap = None
    if not bitmap:
        return False
    try:
        buf = pdfium_raw.FPDFBitmap_GetBuffer(bitmap)
        stride = pdfium_raw.FPDFBitmap_GetStride(bitmap)
        fmt = pdfium_raw.FPDFBitmap_GetFormat(bitmap)
        if not buf or stride <= 0:
            return False
        raw_bytes = ctypes.string_at(buf, min(stride, 4))
        # FPDFBitmap_BGRA = 4, BGRx = 3, BGR = 2, Gray = 1
        if fmt == 4 and len(raw_bytes) >= 4:
            return raw_bytes[3] > 0
        if fmt == 1 and len(raw_bytes) >= 1:
            return raw_bytes[0] > 0
        return any(raw_bytes[:3])
    finally:
        try:
            pdfium_raw.FPDFBitmap_Destroy(bitmap)
        except Exception:
            pass


def _group_text_blocks(chars: list[dict], page_width: float, page_height: float) -> list[dict]:
    """Group normalized character records into line and paragraph blocks."""
    if not chars:
        return []
    visible = [c for c in chars if c["c"].strip()]
    heights = [c["bbox"][3] - c["bbox"][1] for c in visible if c["bbox"][3] > c["bbox"][1]]
    med_h = statistics.median(heights) if heights else 10.0
    line_tol = max(2.0, med_h * 0.35)

    # Keep horizontal vs rotated glyphs separated; group by baseline origin y.
    ordered = sorted(chars, key=lambda c: (c["dir"] != (1.0, 0.0), round(c["origin"][1] / 0.5), c["bbox"][0]))
    raw_lines: list[list[dict]] = []
    for ch in ordered:
        if not raw_lines:
            raw_lines.append([ch])
            continue
        prev = raw_lines[-1]
        prev_y = sum(c["origin"][1] for c in prev if c["c"].strip()) / max(1, sum(1 for c in prev if c["c"].strip()))
        if ch["dir"] == prev[0]["dir"] and abs(ch["origin"][1] - prev_y) <= line_tol:
            raw_lines[-1].append(ch)
        else:
            raw_lines.append([ch])

    # Split each baseline into disjoint horizontal segments at wide gaps (columns / labels).
    lines: list[dict] = []
    for group in raw_lines:
        group.sort(key=lambda c: c["bbox"][0])
        segments: list[list[dict]] = [[group[0]]]
        for ch in group[1:]:
            prev_ch = segments[-1][-1]
            size = max(ch["size"], prev_ch["size"], med_h)
            is_ext_delim = "\uf8eb" <= ch["c"] <= "\uf8fa"
            prev_is_ext_delim = "\uf8eb" <= prev_ch["c"] <= "\uf8fa"
            if (is_ext_delim != prev_is_ext_delim
                    or ch["bbox"][0] - prev_ch["bbox"][2] > max(size * 2.0, 14.0)):
                segments.append([ch])
            else:
                segments[-1].append(ch)
        for seg in segments:
            # Drop leading/trailing ordinary spaces while keeping mapped math glyphs (e.g. CMEX 0x0a..0x0d).
            while seg and seg[0]["c"] in (" ", "\t"):
                seg.pop(0)
            while seg and seg[-1]["c"] in (" ", "\t"):
                seg.pop()
            if not seg:
                continue
            spans: list[dict] = []
            for ch in seg:
                if (not spans or spans[-1]["font"] != ch["font"]
                        or abs(spans[-1]["size"] - ch["size"]) > 0.1):
                    spans.append({
                        "font": ch["font"],
                        "size": ch["size"],
                        "flags": 0,
                        "chars": [],
                    })
                spans[-1]["chars"].append({
                    "c": ch["c"],
                    "origin": ch["origin"],
                    "bbox": ch["bbox"],
                    "display": ch["display"],
                    "map_error": ch["map_error"],
                })
            for sp in spans:
                sp["text"] = "".join(c["c"] for c in sp["chars"])
                sp["bbox"] = (
                    min(c["bbox"][0] for c in sp["chars"]),
                    min(c["bbox"][1] for c in sp["chars"]),
                    max(c["bbox"][2] for c in sp["chars"]),
                    max(c["bbox"][3] for c in sp["chars"]),
                )
            lines.append({
                "dir": seg[0]["dir"],
                "bbox": (
                    min(c["bbox"][0] for c in seg),
                    min(c["bbox"][1] for c in seg),
                    max(c["bbox"][2] for c in seg),
                    max(c["bbox"][3] for c in seg),
                ),
                "spans": spans,
            })

    # Cluster nearby lines in the same horizontal column into paragraph blocks.
    lines.sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
    blocks: list[dict] = []
    for line in lines:
        lx0, ly0, lx1, ly1 = line["bbox"]
        placed = False
        for blk in reversed(blocks):
            bx0, by0, bx1, by1 = blk["bbox"]
            h_overlap = min(bx1, lx1) - max(bx0, lx0)
            v_gap = ly0 - by1
            lh = max(ly1 - ly0, 8.0)
            if h_overlap > -2.0 and -2.0 <= v_gap <= lh * 1.1:
                # Require column compatibility (left edges close or overlapping body).
                if abs(lx0 - bx0) <= max(lh * 2.0, 24.0) or h_overlap > 0.25 * min(bx1 - bx0, lx1 - lx0):
                    blk["lines"].append(line)
                    blk["bbox"] = (min(bx0, lx0), min(by0, ly0), max(bx1, lx1), max(by1, ly1))
                    placed = True
                    break
        if not placed:
            blocks.append({"type": 0, "bbox": line["bbox"], "lines": [line]})
    return blocks


def _text_dict_from_rawdict(raw: dict) -> dict:
    blocks = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines = []
        for line in block.get("lines", []):
            spans = [
                {
                    "font": sp["font"],
                    "size": sp["size"],
                    "flags": sp.get("flags", 0),
                    "bbox": sp["bbox"],
                    "text": sp["text"],
                }
                for sp in line.get("spans", [])
            ]
            lines.append({"dir": line["dir"], "bbox": line["bbox"], "spans": spans})
        blocks.append({"type": 0, "bbox": block["bbox"], "lines": lines})
    return {"width": raw["width"], "height": raw["height"], "blocks": blocks}


class PdfiumPageAdapter:
    """Lazy, PyMuPDF-free geometry view over one PDFium page (+ optional pypdf page)."""

    def __init__(self, pdfium_page, pdfium_raw, *, pdfium_doc=None, pypdf_page=None, page_number: int = 0):
        self._page = pdfium_page
        self._raw = pdfium_raw
        self._doc = pdfium_doc
        self._pypdf_page = pypdf_page
        self.number = page_number
        self._user_bbox = page_bbox_user(pdfium_page)
        bx0, by0, bx1, by1 = self._user_bbox
        self.rect = PdfRect(0.0, 0.0, bx1 - bx0, by1 - by0)
        self._rawdict_cache: dict | None = None
        self._drawings_cache: list[dict] | None = None
        self._images_cache: list[dict] | None = None
        self._links_cache: list[dict] | None = None
        self._font_maps_cache: dict[str, dict[int, str]] | None = None
        self._text_objects_scanned = False
        self._has_images = False
        self._has_opaque_objects = False

    @property
    def first_annot(self):
        try:
            count = self._raw.FPDFPage_GetAnnotCount(self._page.raw)
            return True if count > 0 else None
        except Exception:
            return None

    @property
    def first_widget(self):
        if self._pypdf_page is None:
            return None
        try:
            annots = _resolve(self._pypdf_page.get("/Annots", [])) or []
            for ref in annots:
                node = _resolve(ref)
                if isinstance(node, dict) and node.get("/Subtype") == "/Widget":
                    return True
        except Exception:
            pass
        return None

    def font_glyph_maps(self) -> dict[str, dict[int, str]]:
        if self._font_maps_cache is None:
            from .fidelity_geometry import GLYPH_TO_LATEX
            # PDFium leaves Type1 /Differences names unmapped as raw bytes; expand
            # only on the PDFium adapter so legacy PyMuPDF mappings stay unchanged.
            merged = {
                **GLYPH_TO_LATEX,
                "angbracketleft": "⟨",
                "angbracketright": "⟩",
                "equivalence": "≡",
                "element": "∈",
                "lessequal": "≤",
                "greaterequal": "≥",
                "minus": "−",
                "multiply": "×",
                "periodcentered": "·",
                "asteriskmath": "∗",
                "radical": "√",
                "radicalbig": "√",
                "dagger": "†",
                "squaresolid": "■",
                "infinity": "∞",
                "arrowright": "→",
                "arrowleft": "←",
                "approxequal": "≈",
                "notequal": "≠",
                "bracketlefttp": "⎡",
                "bracketleftbt": "⎣",
                "bracketrighttp": "⎤",
                "bracketrightbt": "⎦",
                "bracketleftex": "⎢",
                "bracketrightex": "⎥",
                "bar": "|",
            }
            self._font_maps_cache = pypdf_font_glyph_maps(self._pypdf_page, merged)
        return self._font_maps_cache

    def _transform_point(self, mat: tuple[float, float, float, float, float, float], px: float, py: float) -> tuple[float, float]:
        bx0, _, _, by1 = self._user_bbox
        a, b, c, d, e, f = mat
        tx = a * px + c * py + e
        ty = b * px + d * py + f
        return tx - bx0, by1 - ty

    @staticmethod
    def _compose_matrix(
        parent: tuple[float, float, float, float, float, float],
        child: tuple[float, float, float, float, float, float],
    ) -> tuple[float, float, float, float, float, float]:
        # Row-vector multiplication matching PDF CTM: child applied first, then parent.
        pa, pb, pc, pd, pe, pf = parent
        ca, cb, cc, cd, ce, cf = child
        return (
            ca * pa + cb * pc,
            ca * pb + cb * pd,
            cc * pa + cd * pc,
            cc * pb + cd * pd,
            ce * pa + cf * pc + pe,
            ce * pb + cf * pd + pf,
        )

    def _scan_objects(self) -> None:
        if self._drawings_cache is not None and self._images_cache is not None:
            return
        bx0, _, _, by1 = self._user_bbox
        drawings: list[dict] = []
        images: list[dict] = []
        raw_image_blocks: list[dict] = []
        pdfium_raw = self._raw
        identity = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

        def visit_raw(obj_raw, obj_type: int, parent_mat, depth: int = 0) -> None:
            if obj_type == pdfium_raw.FPDF_PAGEOBJ_TEXT:
                return
            if obj_type == pdfium_raw.FPDF_PAGEOBJ_FORM:
                if depth >= 8:
                    self._has_opaque_objects = True
                    return
                fmat = pdfium_raw.FS_MATRIX()
                if not pdfium_raw.FPDFPageObj_GetMatrix(obj_raw, ctypes.byref(fmat)):
                    self._has_opaque_objects = True
                    return
                composed = self._compose_matrix(parent_mat, (fmat.a, fmat.b, fmat.c, fmat.d, fmat.e, fmat.f))
                child_count = pdfium_raw.FPDFFormObj_CountObjects(obj_raw)
                for ci in range(max(0, child_count)):
                    child = pdfium_raw.FPDFFormObj_GetObject(obj_raw, ci)
                    if child:
                        visit_raw(child, pdfium_raw.FPDFPageObj_GetType(child), composed, depth + 1)
                return
            if obj_type == pdfium_raw.FPDF_PAGEOBJ_IMAGE:
                self._has_images = True
                l, b, r, t = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
                if not pdfium_raw.FPDFPageObj_GetBounds(obj_raw, ctypes.byref(l), ctypes.byref(b), ctypes.byref(r), ctypes.byref(t)):
                    return
                if depth == 0:
                    bbox = (l.value - bx0, by1 - t.value, r.value - bx0, by1 - b.value)
                else:
                    corners = [
                        self._transform_point(parent_mat, cx, cy)
                        for cx, cy in ((l.value, b.value), (r.value, b.value), (l.value, t.value), (r.value, t.value))
                    ]
                    bbox = (min(p[0] for p in corners), min(p[1] for p in corners),
                            max(p[0] for p in corners), max(p[1] for p in corners))
                pw, ph = ctypes.c_uint(), ctypes.c_uint()
                if not pdfium_raw.FPDFImageObj_GetImagePixelSize(obj_raw, ctypes.byref(pw), ctypes.byref(ph)):
                    pw.value = ph.value = 0
                mat = pdfium_raw.FS_MATRIX()
                has_mat = bool(pdfium_raw.FPDFPageObj_GetMatrix(obj_raw, ctypes.byref(mat)))
                transform = (mat.a, mat.b, mat.c, mat.d, mat.e, mat.f) if has_mat else identity
                if depth > 0:
                    transform = self._compose_matrix(parent_mat, transform)
                meta = pdfium_raw.FPDF_IMAGEOBJ_METADATA()
                bpc = colorspace = 0
                if pdfium_raw.FPDFImageObj_GetImageMetadata(obj_raw, self._page.raw, ctypes.byref(meta)):
                    bpc = int(meta.bits_per_pixel)
                    colorspace = int(meta.colorspace)
                images.append({"bbox": bbox, "width": int(pw.value), "height": int(ph.value)})
                block: dict = {
                    "type": 1,
                    "bbox": bbox,
                    "transform": transform,
                    "width": int(pw.value),
                    "height": int(ph.value),
                    "bpc": bpc,
                    "colorspace": colorspace,
                }
                if pw.value == 1 and ph.value == 1 and bbox[2] - bbox[0] >= 2 and 0 < bbox[3] - bbox[1] <= 1.5:
                    class _Ref:
                        raw = obj_raw
                    block["painted"] = _stencil_is_painted(_Ref(), pdfium_raw, self._doc, self._page)
                    block["bpc"] = 1
                    block["colorspace"] = 0
                raw_image_blocks.append(block)
                return
            if obj_type != pdfium_raw.FPDF_PAGEOBJ_PATH:
                self._has_opaque_objects = True
                return

            mat = pdfium_raw.FS_MATRIX()
            if not pdfium_raw.FPDFPageObj_GetMatrix(obj_raw, ctypes.byref(mat)):
                return
            full_mat = self._compose_matrix(parent_mat, (mat.a, mat.b, mat.c, mat.d, mat.e, mat.f))
            l, b, r, t = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
            if not pdfium_raw.FPDFPageObj_GetBounds(obj_raw, ctypes.byref(l), ctypes.byref(b), ctypes.byref(r), ctypes.byref(t)):
                return
            if depth == 0:
                rect = PdfRect(l.value - bx0, by1 - t.value, r.value - bx0, by1 - b.value)
            else:
                corners = [
                    self._transform_point(parent_mat, cx, cy)
                    for cx, cy in ((l.value, b.value), (r.value, b.value), (l.value, t.value), (r.value, t.value))
                ]
                rect = PdfRect(min(p[0] for p in corners), min(p[1] for p in corners),
                               max(p[0] for p in corners), max(p[1] for p in corners))

            fill_mode, stroke_flag = ctypes.c_int(), ctypes.c_int()
            pdfium_raw.FPDFPath_GetDrawMode(obj_raw, ctypes.byref(fill_mode), ctypes.byref(stroke_flag))
            stroke_w = ctypes.c_float(0.0)
            if stroke_flag.value:
                pdfium_raw.FPDFPageObj_GetStrokeWidth(obj_raw, ctypes.byref(stroke_w))
            scale = math.hypot(full_mat[0], full_mat[1]) or 1.0
            sr, sg, sb, sa = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
            stroke_opacity = 0.0
            if stroke_flag.value:
                if pdfium_raw.FPDFPageObj_GetStrokeColor(obj_raw, ctypes.byref(sr), ctypes.byref(sg), ctypes.byref(sb), ctypes.byref(sa)):
                    stroke_opacity = sa.value / 255.0
                else:
                    stroke_opacity = 1.0
            fr, fg, fb, fa = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
            fill = None
            fill_opacity = 0.0
            if fill_mode.value:
                if pdfium_raw.FPDFPageObj_GetFillColor(obj_raw, ctypes.byref(fr), ctypes.byref(fg), ctypes.byref(fb), ctypes.byref(fa)):
                    fill = (fr.value / 255.0, fg.value / 255.0, fb.value / 255.0)
                    fill_opacity = fa.value / 255.0
                else:
                    fill = (0.0, 0.0, 0.0)
                    fill_opacity = 1.0

            seg_count = pdfium_raw.FPDFPath_CountSegments(obj_raw)
            items = []
            sub_start: tuple[float, float] | None = None
            current: tuple[float, float] | None = None
            local_edges: list[tuple[tuple[float, float], tuple[float, float]]] = []
            has_curve = False
            for si in range(seg_count):
                seg = pdfium_raw.FPDFPath_GetPathSegment(obj_raw, si)
                if not seg:
                    continue
                seg_type = pdfium_raw.FPDFPathSegment_GetType(seg)
                x, y = ctypes.c_float(), ctypes.c_float()
                if not pdfium_raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(x), ctypes.byref(y)):
                    continue
                pt = self._transform_point(full_mat, x.value, y.value)
                if seg_type == pdfium_raw.FPDF_SEGMENT_MOVETO:
                    if local_edges:
                        items.extend(self._edges_to_items(local_edges))
                        local_edges = []
                    sub_start = pt
                    current = pt
                elif seg_type == pdfium_raw.FPDF_SEGMENT_LINETO and current is not None:
                    local_edges.append((current, pt))
                    current = pt
                elif seg_type == pdfium_raw.FPDF_SEGMENT_BEZIERTO and current is not None:
                    has_curve = True
                    items.append(("c", PdfPoint(*current), PdfPoint(*pt)))
                    current = pt
                if pdfium_raw.FPDFPathSegment_GetClose(seg) and sub_start is not None and current is not None:
                    local_edges.append((current, sub_start))
                    current = sub_start
            if local_edges:
                items.extend(self._edges_to_items(local_edges))
            if has_curve and not items:
                items.append(("c", PdfPoint(rect.x0, rect.y0), PdfPoint(rect.x1, rect.y1)))
            drawings.append({
                "rect": rect,
                "items": items,
                "width": float(stroke_w.value * scale) if stroke_flag.value else 0.0,
                "stroke_opacity": stroke_opacity,
                "fill": fill,
                "fill_opacity": fill_opacity,
            })

        for obj in self._page.get_objects():
            visit_raw(obj.raw, obj.type, identity, 0)

        self._drawings_cache = drawings
        self._images_cache = images
        self._raw_image_blocks = raw_image_blocks

    @staticmethod
    def _edges_to_items(edges: list[tuple[tuple[float, float], tuple[float, float]]]) -> list:
        clean = [(a, b) for a, b in edges if abs(a[0] - b[0]) >= 0.01 or abs(a[1] - b[1]) >= 0.01]
        if len(clean) == 4:
            horiz = [e for e in clean if abs(e[0][1] - e[1][1]) <= 0.35]
            vert = [e for e in clean if abs(e[0][0] - e[1][0]) <= 0.35]
            if len(horiz) == 2 and len(vert) == 2:
                xs = [p[0] for e in clean for p in e]
                ys = [p[1] for e in clean for p in e]
                return [("re", PdfRect(min(xs), min(ys), max(xs), max(ys)))]
        return [("l", PdfPoint(*a), PdfPoint(*b)) for a, b in clean]

    def _build_rawdict(self) -> dict:
        self._scan_objects()
        bx0, _, _, by1 = self._user_bbox
        pdfium_raw = self._raw
        font_maps = self.font_glyph_maps()
        textpage = self._page.get_textpage()
        chars: list[dict] = []
        try:
            count = textpage.count_chars()
            font_buf = ctypes.create_string_buffer(256)
            font_flags = ctypes.c_int()
            ox, oy = ctypes.c_double(), ctypes.c_double()
            text_mat = pdfium_raw.FS_MATRIX()
            for index in range(max(0, count)):
                code = pdfium_raw.FPDFText_GetUnicode(textpage.raw, index)
                if code in (0, 0xFFFE):
                    continue
                nlen = pdfium_raw.FPDFText_GetFontInfo(textpage.raw, index, font_buf, len(font_buf), ctypes.byref(font_flags))
                font_name = font_buf.value[:max(0, nlen)].rstrip(b"\x00").decode("utf-8", errors="replace") if nlen > 0 else ""
                fmap = font_maps.get(font_name) or font_maps.get(font_name.split("+")[-1])
                # Skip real line breaks, but keep CMEX/math glyphs encoded at 0x0a/0x0d.
                if code in (10, 13) and not (fmap and code in fmap):
                    continue
                ch = chr(code)
                try:
                    left, bottom, right, top = textpage.get_charbox(index, loose=True)
                except TypeError:
                    left, bottom, right, top = textpage.get_charbox(index)
                except Exception:
                    continue
                if not pdfium_raw.FPDFText_GetCharOrigin(textpage.raw, index, ctypes.byref(ox), ctypes.byref(oy)):
                    ox.value, oy.value = left, bottom
                raw_size = float(pdfium_raw.FPDFText_GetFontSize(textpage.raw, index) or 0.0)
                if pdfium_raw.FPDFText_GetMatrix(textpage.raw, index, ctypes.byref(text_mat)):
                    mat_scale = math.hypot(text_mat.a, text_mat.b)
                    size = raw_size * mat_scale if mat_scale > 0 else raw_size
                else:
                    size = raw_size
                angle = float(pdfium_raw.FPDFText_GetCharAngle(textpage.raw, index) or 0.0)
                if abs(angle) < 0.01:
                    direction = (1.0, 0.0)
                else:
                    direction = (round(math.cos(angle), 4), round(-math.sin(angle), 4))
                map_err = bool(pdfium_raw.FPDFText_HasUnicodeMapError(textpage.raw, index))
                chars.append({
                    "c": ch,
                    "origin": (ox.value - bx0, by1 - oy.value),
                    "bbox": (left - bx0, by1 - top, right - bx0, by1 - bottom),
                    "size": size,
                    "font": font_name,
                    "dir": direction,
                    "display": "\ufffd" if map_err else ch,
                    "map_error": map_err,
                })
        finally:
            textpage.close()
        text_blocks = _group_text_blocks(chars, self.rect.width, self.rect.height)
        return {
            "width": self.rect.width,
            "height": self.rect.height,
            "blocks": text_blocks + list(getattr(self, "_raw_image_blocks", ())),
        }

    def get_text(self, mode: str = "text"):
        if mode == "text":
            textpage = self._page.get_textpage()
            try:
                return textpage.get_text_bounded() or ""
            finally:
                textpage.close()
        if self._rawdict_cache is None:
            self._rawdict_cache = self._build_rawdict()
        if mode == "rawdict":
            return self._rawdict_cache
        if mode == "dict":
            return _text_dict_from_rawdict(self._rawdict_cache)
        raise ValueError(f"Unsupported get_text mode: {mode!r}")

    def get_drawings(self) -> list[dict]:
        self._scan_objects()
        return list(self._drawings_cache or ())

    def get_image_info(self) -> list[dict]:
        self._scan_objects()
        return list(self._images_cache or ())

    def get_links(self) -> list[dict]:
        if self._links_cache is None:
            links: list[dict] = []
            start = ctypes.c_int(0)
            link_handle = self._raw.FPDF_LINK()
            try:
                while self._raw.FPDFLink_Enumerate(self._page.raw, ctypes.byref(start), ctypes.byref(link_handle)):
                    links.append({"index": len(links)})
            except Exception:
                pass
            self._links_cache = links
        return list(self._links_cache)


def _rotate_bbox_to_display(
    bbox: tuple[float, float, float, float],
    page_w: float,
    page_h: float,
    rotation: int,
) -> tuple[tuple[float, float, float, float], float, float]:
    """Map an unrotated top-left-origin bbox into clockwise-rotated display space."""
    x0, y0, x1, y1 = bbox
    rot = rotation % 360
    if rot == 90:
        return (page_h - y1, x0, page_h - y0, x1), page_h, page_w
    if rot == 180:
        return (page_w - x1, page_h - y1, page_w - x0, page_h - y0), page_w, page_h
    if rot == 270:
        return (y0, page_w - x1, y1, page_w - x0), page_h, page_w
    return (x0, y0, x1, y1), page_w, page_h


def _tile_pil_crop(pil_crop, rw: float, rh: float, depth: int = 0) -> list[bytes]:
    stream = io.BytesIO()
    pil_crop.save(stream, format="PNG")
    data = stream.getvalue()
    if len(data) <= 3_500_000:
        return [data]
    if min(rw, rh) < 24 or depth >= 5:
        raise ValueError("Region cannot fit image budget without losing detail")
    iw, ih = pil_crop.size
    if ih >= iw and ih > 1:
        mid_px = ih // 2
        halves = [((0, 0, iw, mid_px), rw, rh * (mid_px / ih)),
                  ((0, mid_px, iw, ih), rw, rh * ((ih - mid_px) / ih))]
    elif iw > 1:
        mid_px = iw // 2
        halves = [((0, 0, mid_px, ih), rw * (mid_px / iw), rh),
                  ((mid_px, 0, iw, ih), rw * ((iw - mid_px) / iw), rh)]
    else:
        raise ValueError("Region cannot fit image budget without losing detail")
    images: list[bytes] = []
    for box, hw, hh in halves:
        sub = pil_crop.crop(box)
        try:
            images.extend(_tile_pil_crop(sub, hw, hh, depth + 1))
        finally:
            sub.close()
    if len(images) > 20:
        raise ValueError("Region exceeds 20 image tiles")
    return images


def render_region_pdfium(page, bbox: tuple[float, float, float, float], dpi: int) -> list[bytes]:
    """Render a normalized unrotated top-left-origin region crop via PDFium, tiling under 3.5 MB."""
    bx0, by0, bx1, by1 = page_bbox_user(page)
    page_w, page_h = bx1 - bx0, by1 - by0
    x0 = max(0.0, min(page_w, bbox[0]))
    y0 = max(0.0, min(page_h, bbox[1]))
    x1 = max(0.0, min(page_w, bbox[2]))
    y1 = max(0.0, min(page_h, bbox[3]))
    rw, rh = x1 - x0, y1 - y0
    if rw <= 0 or rh <= 0:
        raise ValueError("Empty source region")

    try:
        rotation = int(page.get_rotation() or 0)
    except Exception:
        rotation = 0
    (dx0, dy0, dx1, dy1), disp_w, disp_h = _rotate_bbox_to_display((x0, y0, x1, y1), page_w, page_h, rotation)

    scale = max(dpi, 72) / 72.0
    if max(disp_w, disp_h) * scale > 4800:
        scale = 4800.0 / max(disp_w, disp_h)
    bitmap = page.render(scale=scale)
    try:
        with bitmap.to_pil() as pil:
            iw, ih = pil.size
            px0 = max(0, min(iw, int(math.floor(dx0 / disp_w * iw))))
            py0 = max(0, min(ih, int(math.floor(dy0 / disp_h * ih))))
            px1 = max(px0 + 1, min(iw, int(math.ceil(dx1 / disp_w * iw))))
            py1 = max(py0 + 1, min(ih, int(math.ceil(dy1 / disp_h * ih))))
            crop = pil.crop((px0, py0, px1, py1))
            try:
                return _tile_pil_crop(crop, dx1 - dx0, dy1 - dy0)
            finally:
                crop.close()
    finally:
        bitmap.close()
