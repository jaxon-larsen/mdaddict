"""Conservative ruled-table discovery and decorative-vector checks using PDFium.

Zero extra dependencies beyond pypdfium2. Reuses pdf_tables.render_grid_markdown()
for verified complete grids; ambiguous, borderless, curved, or empty vector
structures remain unresolved rather than guessing relationships.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import deque
import ctypes
from dataclasses import dataclass
import statistics

from .pdf_geometry import page_bbox_user as _page_bbox
from .pdf_tables import AmbiguousTable, render_grid_markdown

_TOL = 1.5
_THIN_RULE_PT = 3.0
_MIN_RULE_LEN_PT = 8.0


@dataclass(frozen=True)
class PDFiumTable:
    bbox: tuple[float, float, float, float]
    markdown: str
    cell_count: int
    object_indices: frozenset[int]


@dataclass(frozen=True)
class PDFiumPageGeometry:
    images: bool
    inspection_failed: bool
    tables: tuple[PDFiumTable, ...]
    ambiguous_table: bool
    unresolved_structure: bool
    markdown: str | None


def _cluster(values: list[float], tol: float = _TOL) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    clusters = [[ordered[0]]]
    for val in ordered[1:]:
        if val - clusters[-1][-1] <= tol:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return [sum(group) / len(group) for group in clusters]


def _snap(value: float, coords: list[float], tol: float = _TOL) -> float:
    for coord in coords:
        if abs(value - coord) <= tol:
            return coord
    return value


def _merge_intervals(items: list[tuple[float, float, int]], tol: float = _TOL) -> list[tuple[float, float, frozenset[int]]]:
    if not items:
        return []
    ordered = sorted(items, key=lambda item: (item[0], item[1]))
    start, end, objs = ordered[0][0], ordered[0][1], {ordered[0][2]}
    merged = []
    for a, b, oid in ordered[1:]:
        if a <= end + tol:
            if b > end:
                end = b
            objs.add(oid)
        else:
            merged.append((start, end, frozenset(objs)))
            start, end, objs = a, b, {oid}
    merged.append((start, end, frozenset(objs)))
    return merged


def _covers(intervals: list[tuple[float, float, frozenset[int]]], start: float, end: float, tol: float = _TOL) -> bool:
    return any(a <= start + tol and b >= end - tol for a, b, _ in intervals)


def _overlaps_bbox(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return a[0] < b[2] + pad and a[2] > b[0] - pad and a[1] < b[3] + pad and a[3] > b[1] - pad


def _extract_chars(page, bbox: tuple[float, float, float, float]) -> list[tuple[str, tuple[float, float, float, float]]]:
    bx0, _, _, by1 = bbox
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        if count <= 0:
            return []
        text = textpage.get_text_range(0, count)
        chars: list[tuple[str, tuple[float, float, float, float]]] = []
        limit = min(count, len(text))
        for index in range(limit):
            ch = text[index]
            if ch in ("\r", "\n", "\ufffe", "\x00"):
                continue
            try:
                left, bottom, right, top = textpage.get_charbox(index, loose=True)
            except TypeError:
                try:
                    left, bottom, right, top = textpage.get_charbox(index)
                except Exception:
                    continue
            except Exception:
                continue
            rect = (left - bx0, by1 - top, right - bx0, by1 - bottom)
            chars.append((ch, rect))
        return chars
    finally:
        textpage.close()


def _reconstruct_lines(chars: list[tuple[str, tuple[float, float, float, float]]]) -> list[tuple[tuple[float, float, float, float], str]]:
    visible = [(ch, box) for ch, box in chars if not ch.isspace()]
    if not visible:
        return []
    heights = [box[3] - box[1] for _, box in visible if box[3] > box[1]]
    med_h = statistics.median(heights) if heights else 10.0
    line_tol = max(2.0, med_h * 0.45)

    # Sort by vertical center then left edge; cluster into baseline lines.
    ordered = sorted(chars, key=lambda item: ((item[1][1] + item[1][3]) / 2.0, item[1][0]))
    line_groups: list[list[tuple[str, tuple[float, float, float, float]]]] = []
    for ch, box in ordered:
        cy = (box[1] + box[3]) / 2.0
        if ch.isspace():
            # Keep spaces attached later via x-gaps if needed; skip loose zero-height space boxes.
            continue
        if not line_groups:
            line_groups.append([(ch, box)])
            continue
        prev_cy = sum((b[1] + b[3]) / 2.0 for _, b in line_groups[-1]) / len(line_groups[-1])
        if abs(cy - prev_cy) <= line_tol:
            line_groups[-1].append((ch, box))
        else:
            line_groups.append([(ch, box)])

    # Collect space midpoints and match each to its nearest baseline line in O(S log L).
    line_groups.sort(key=lambda g: sum((b[1] + b[3]) / 2.0 for _, b in g) / len(g))
    line_cys = [sum((b[1] + b[3]) / 2.0 for _, b in g) / len(g) for g in line_groups]
    spaces_by_line: dict[int, list[float]] = {}
    for ch, box in chars:
        if not ch.isspace():
            continue
        sp_cy = (box[1] + box[3]) / 2.0
        sp_cx = (box[0] + box[2]) / 2.0
        pos = bisect_left(line_cys, sp_cy)
        best_idx, best_dist = None, None
        for cand in (pos - 1, pos):
            if 0 <= cand < len(line_cys):
                dist = abs(line_cys[cand] - sp_cy)
                if dist <= line_tol and (best_dist is None or dist < best_dist):
                    best_idx, best_dist = cand, dist
        if best_idx is not None:
            spaces_by_line.setdefault(best_idx, []).append(sp_cx)

    lines: list[tuple[tuple[float, float, float, float], str]] = []
    for line_idx, group in enumerate(line_groups):
        group.sort(key=lambda item: item[1][0])
        sp_cxs = sorted(spaces_by_line.get(line_idx, ()))
        sp_idx = 0
        buf = [group[0][0]]
        prev_box = group[0][1]
        for ch, box in group[1:]:
            gap = box[0] - prev_box[2]
            char_h = max(box[3] - box[1], prev_box[3] - prev_box[1], med_h)
            while sp_idx < len(sp_cxs) and sp_cxs[sp_idx] < prev_box[2] - 1.0:
                sp_idx += 1
            has_explicit_space = (
                gap >= 0.25 and sp_idx < len(sp_cxs) and sp_cxs[sp_idx] <= box[0] + 1.0
            )
            if gap > char_h * 0.20 or has_explicit_space:
                buf.append(" ")
            buf.append(ch)
            prev_box = box
        line_text = "".join(buf).strip()
        if line_text:
            bbox = (
                min(b[0] for _, b in group),
                min(b[1] for _, b in group),
                max(b[2] for _, b in group),
                max(b[3] for _, b in group),
            )
            lines.append((bbox, line_text))
    lines.sort(key=lambda item: (item[0][1], item[0][0]))
    return lines


def _extract_paths(page, pdfium_raw, page_bbox: tuple[float, float, float, float]):
    bx0, by0, bx1, by1 = page_bbox
    page_width = bx1 - bx0
    page_height = by1 - by0
    images = False
    opaque_objects = False
    h_segs: list[tuple[float, float, float, int]] = []  # (y, x0, x1, obj_idx)
    v_segs: list[tuple[float, float, float, int]] = []  # (x, y0, y1, obj_idx)
    filled_rects: list[tuple[tuple[float, float, float, float], int]] = []
    all_path_indices: set[int] = set()
    opaque_path_indices: set[int] = set()
    opaque_bboxes: list[tuple[float, float, float, float]] = []

    def mark_opaque(obj_idx: int, obj) -> None:
        opaque_path_indices.add(obj_idx)
        try:
            left, bottom, right, top = obj.get_bounds()
            opaque_bboxes.append((left - bx0, by1 - top, right - bx0, by1 - bottom))
        except Exception:
            opaque_bboxes.append((0.0, 0.0, page_width, page_height))

    for obj_idx, obj in enumerate(page.get_objects()):
        obj_type = obj.type
        if obj_type == pdfium_raw.FPDF_PAGEOBJ_TEXT:
            continue
        if obj_type == pdfium_raw.FPDF_PAGEOBJ_IMAGE:
            images = True
            continue
        if obj_type != pdfium_raw.FPDF_PAGEOBJ_PATH:
            # FORM XObjects, shadings, or unknown objects always remain unresolved.
            opaque_objects = True
            continue

        all_path_indices.add(obj_idx)
        mat = pdfium_raw.FS_MATRIX()
        if not pdfium_raw.FPDFPageObj_GetMatrix(obj.raw, ctypes.byref(mat)):
            mark_opaque(obj_idx, obj)
            continue

        def transform(px: float, py: float) -> tuple[float, float]:
            tx = mat.a * px + mat.c * py + mat.e
            ty = mat.b * px + mat.d * py + mat.f
            return tx - bx0, by1 - ty

        fill_mode, stroke_flag = ctypes.c_int(), ctypes.c_int()
        pdfium_raw.FPDFPath_GetDrawMode(obj.raw, ctypes.byref(fill_mode), ctypes.byref(stroke_flag))
        seg_count = pdfium_raw.FPDFPath_CountSegments(obj.raw)
        if seg_count <= 0:
            mark_opaque(obj_idx, obj)
            continue

        edges: list[tuple[tuple[float, float], tuple[float, float]]] = []
        sub_start: tuple[float, float] | None = None
        current: tuple[float, float] | None = None
        invalid = False

        for si in range(seg_count):
            seg = pdfium_raw.FPDFPath_GetPathSegment(obj.raw, si)
            if not seg:
                invalid = True
                break
            seg_type = pdfium_raw.FPDFPathSegment_GetType(seg)
            if seg_type == pdfium_raw.FPDF_SEGMENT_BEZIERTO:
                invalid = True
                break
            x, y = ctypes.c_float(), ctypes.c_float()
            if not pdfium_raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(x), ctypes.byref(y)):
                invalid = True
                break
            pt = transform(x.value, y.value)
            if seg_type == pdfium_raw.FPDF_SEGMENT_MOVETO:
                sub_start = pt
                current = pt
            elif seg_type == pdfium_raw.FPDF_SEGMENT_LINETO and current is not None:
                edges.append((current, pt))
                current = pt
            else:
                invalid = True
                break
            if pdfium_raw.FPDFPathSegment_GetClose(seg) and sub_start is not None and current is not None:
                edges.append((current, sub_start))
                current = sub_start

        if invalid or not edges:
            mark_opaque(obj_idx, obj)
            continue

        has_diagonal = False
        local_h: list[tuple[float, float, float]] = []
        local_v: list[tuple[float, float, float]] = []
        for (x0, y0), (x1, y1) in edges:
            dx, dy = abs(x1 - x0), abs(y1 - y0)
            if dx < 0.5 and dy < 0.5:
                continue
            if dy <= _TOL and dx >= 0.5:
                local_h.append(((y0 + y1) / 2.0, min(x0, x1), max(x0, x1)))
            elif dx <= _TOL and dy >= 0.5:
                local_v.append(((x0 + x1) / 2.0, min(y0, y1), max(y0, y1)))
            else:
                has_diagonal = True
                break

        if has_diagonal:
            mark_opaque(obj_idx, obj)
            continue

        all_x = [v for _, x0, x1 in local_h for v in (x0, x1)] + [x for x, _, _ in local_v]
        all_y = [y for y, _, _ in local_h] + [v for _, y0, y1 in local_v for v in (y0, y1)]
        if fill_mode.value and all_x and all_y:
            bbox = (min(all_x), min(all_y), max(all_x), max(all_y))
            bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if bh <= _THIN_RULE_PT and bw >= _MIN_RULE_LEN_PT:
                h_segs.append(((bbox[1] + bbox[3]) / 2.0, bbox[0], bbox[2], obj_idx))
            elif bw <= _THIN_RULE_PT and bh >= _MIN_RULE_LEN_PT:
                v_segs.append(((bbox[0] + bbox[2]) / 2.0, bbox[1], bbox[3], obj_idx))
            elif bw > _THIN_RULE_PT and bh > _THIN_RULE_PT and len(local_h) == 2 and len(local_v) == 2:
                # Both pure fills and stroked+filled boxes (re B/b) keep fill semantics
                # so non-decorative diagram/callout boxes cannot masquerade as bare rules.
                filled_rects.append((bbox, obj_idx))
            else:
                mark_opaque(obj_idx, obj)
        elif stroke_flag.value:
            for y, x0, x1 in local_h:
                h_segs.append((y, x0, x1, obj_idx))
            for x, y0, y1 in local_v:
                v_segs.append((x, y0, y1, obj_idx))
        else:
            # Invisible clip/no-op path or empty filled path: keep conservative hold.
            mark_opaque(obj_idx, obj)

    return images, opaque_objects, h_segs, v_segs, filled_rects, all_path_indices, opaque_path_indices, opaque_bboxes


def _discover_tables(h_segs, v_segs, chars, page_width: float, page_height: float, opaque_path_indices, opaque_bboxes):
    if not h_segs or not v_segs:
        return [], False

    ys = _cluster([y for y, _, _, _ in h_segs])
    xs = _cluster([x for x, _, _, _ in v_segs])
    h_by_y: dict[float, list[tuple[float, float, int]]] = {}
    for y, x0, x1, oid in h_segs:
        h_by_y.setdefault(_snap(y, ys), []).append((x0, x1, oid))
    v_by_x: dict[float, list[tuple[float, float, int]]] = {}
    for x, y0, y1, oid in v_segs:
        v_by_x.setdefault(_snap(x, xs), []).append((y0, y1, oid))

    merged_h = {y: _merge_intervals(items) for y, items in h_by_y.items()}
    merged_v = {x: _merge_intervals(items) for x, items in v_by_x.items()}

    # Build intersection graph over horizontal and vertical merged segments.
    h_nodes = [(y, x0, x1, objs) for y, segs in merged_h.items() for x0, x1, objs in segs]
    v_nodes = [(x, y0, y1, objs) for x, segs in merged_v.items() for y0, y1, objs in segs]
    adj: dict[tuple[str, int], list[tuple[str, int]]] = {}
    for hi, (hy, hx0, hx1, _) in enumerate(h_nodes):
        for vi, (vx, vy0, vy1, _) in enumerate(v_nodes):
            if hx0 - _TOL <= vx <= hx1 + _TOL and vy0 - _TOL <= hy <= vy1 + _TOL:
                adj.setdefault(("h", hi), []).append(("v", vi))
                adj.setdefault(("v", vi), []).append(("h", hi))

    seen: set[tuple[str, int]] = set()
    tables: list[PDFiumTable] = []
    ambiguous = False

    for start in adj:
        if start in seen:
            continue
        comp_h, comp_v = [], []
        queue = deque([start])
        seen.add(start)
        while queue:
            kind, idx = queue.popleft()
            if kind == "h":
                comp_h.append(h_nodes[idx])
            else:
                comp_v.append(v_nodes[idx])
            for nxt in adj.get((kind, idx), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)

        gx = sorted({v[0] for v in comp_v})
        gy = sorted({h[0] for h in comp_h})
        if len(gx) < 3 or len(gy) < 3:
            continue
        # Reject full-page border frames pretending to be tables.
        nx, ny = len(gx) - 1, len(gy) - 1
        comp_h_map: dict[float, list[tuple[float, float, frozenset[int]]]] = {}
        comp_v_map: dict[float, list[tuple[float, float, frozenset[int]]]] = {}
        obj_ids: set[int] = set()
        for hy, hx0, hx1, objs in comp_h:
            comp_h_map.setdefault(hy, []).append((hx0, hx1, objs))
            obj_ids.update(objs)
        for vx, vy0, vy1, objs in comp_v:
            comp_v_map.setdefault(vx, []).append((vy0, vy1, objs))
            obj_ids.update(objs)

        table_bbox = (gx[0], gy[0], gx[-1], gy[-1])
        # Verify complete enclosing outer rectangle.
        outer_ok = (
            _covers(comp_h_map.get(gy[0], []), gx[0], gx[-1])
            and _covers(comp_h_map.get(gy[-1], []), gx[0], gx[-1])
            and _covers(comp_v_map.get(gx[0], []), gy[0], gy[-1])
            and _covers(comp_v_map.get(gx[-1], []), gy[0], gy[-1])
        )
        if not outer_ok:
            continue

        # Any opaque (curved/diagonal) path intersecting the table bbox invalidates proof.
        if any(_overlaps_bbox(ob, table_bbox) for ob in opaque_bboxes):
            ambiguous = True
            continue

        def has_h_wall(row_idx: int, col_idx: int) -> bool:
            return _covers(comp_h_map.get(gy[row_idx], []), gx[col_idx], gx[col_idx + 1])

        def has_v_wall(row_idx: int, col_idx: int) -> bool:
            return _covers(comp_v_map.get(gx[col_idx], []), gy[row_idx], gy[row_idx + 1])

        visited = set()
        regions = []
        valid_regions = True
        for r in range(ny):
            for c in range(nx):
                if (r, c) in visited:
                    continue
                region = set()
                q = deque([(r, c)])
                visited.add((r, c))
                while q:
                    rr, cc = q.popleft()
                    region.add((rr, cc))
                    if cc + 1 < nx and not has_v_wall(rr, cc + 1) and (rr, cc + 1) not in visited:
                        visited.add((rr, cc + 1))
                        q.append((rr, cc + 1))
                    if cc > 0 and not has_v_wall(rr, cc) and (rr, cc - 1) not in visited:
                        visited.add((rr, cc - 1))
                        q.append((rr, cc - 1))
                    if rr + 1 < ny and not has_h_wall(rr + 1, cc) and (rr + 1, cc) not in visited:
                        visited.add((rr + 1, cc))
                        q.append((rr + 1, cc))
                    if rr > 0 and not has_h_wall(rr, cc) and (rr - 1, cc) not in visited:
                        visited.add((rr - 1, cc))
                        q.append((rr - 1, cc))
                r1 = min(rr for rr, _ in region)
                r2 = max(rr for rr, _ in region) + 1
                c1 = min(cc for _, cc in region)
                c2 = max(cc for _, cc in region) + 1
                if len(region) != (r2 - r1) * (c2 - c1):
                    valid_regions = False
                    break
                regions.append((r1, c1, r2, c2))
            if not valid_regions:
                break

        if not valid_regions or len(regions) < 2:
            ambiguous = True
            continue

        # Assign characters strictly inside table_bbox to unique owning cells.
        region_by_key = {(r1, c1): (r1, c1, r2, c2) for r1, c1, r2, c2 in regions}
        cell_chars: dict[tuple[int, int], list[tuple[str, tuple[float, float, float, float]]]] = {
            key: [] for key in region_by_key
        }
        ownership_ok = True
        any_text = False
        for ch, box in chars:
            cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
            if not (table_bbox[0] - _TOL <= cx <= table_bbox[2] + _TOL and table_bbox[1] - _TOL <= cy <= table_bbox[3] + _TOL):
                continue
            owners = [
                (r1, c1)
                for r1, c1, r2, c2 in regions
                if gx[c1] <= cx <= gx[c2] and gy[r1] <= cy <= gy[r2]
            ]
            if len(owners) != 1:
                if not ch.isspace():
                    ownership_ok = False
                    break
                continue
            owner = owners[0]
            if not ch.isspace():
                or1, oc1, or2, oc2 = region_by_key[owner]
                if (box[0] < gx[oc1] - _TOL or box[2] > gx[oc2] + _TOL
                        or box[1] < gy[or1] - _TOL or box[3] > gy[or2] + _TOL):
                    ownership_ok = False
                    break
            cell_chars[owner].append((ch, box))
            if not ch.isspace():
                any_text = True

        if not ownership_ok:
            ambiguous = True
            continue
        if not any_text:
            # Empty wireframe grid (e.g. blank diagram box) must stay held.
            continue

        rows: list[list[str | None]] = [[None] * nx for _ in range(ny)]
        spans: dict[tuple[int, int], tuple[int, int]] = {}
        for r1, c1, r2, c2 in regions:
            cell_lines = _reconstruct_lines(cell_chars[(r1, c1)])
            rows[r1][c1] = "\n".join(text for _, text in cell_lines)
            spans[(r1, c1)] = (r2 - r1, c2 - c1)

        try:
            rendered = render_grid_markdown(rows, spans)
        except AmbiguousTable:
            ambiguous = True
            continue

        tables.append(PDFiumTable(table_bbox, rendered, len(regions), frozenset(obj_ids)))

    tables.sort(key=lambda t: (t.bbox[1], t.bbox[0]))
    return tables, ambiguous


def _is_decorative_path(obj_idx, h_segs, v_segs, filled_rects, tables, page_width: float, page_height: float) -> bool:
    page_area = page_width * page_height
    table_bboxes = [t.bbox for t in tables]
    for rect, oid in filled_rects:
        if oid != obj_idx:
            continue
        rw, rh = rect[2] - rect[0], rect[3] - rect[1]
        if page_area > 0 and (rw * rh) >= 0.50 * page_area:
            return True
        if rw >= 0.70 * page_width and (rect[3] <= 0.10 * page_height or rect[1] >= 0.90 * page_height):
            return True
        if any(rect[0] >= tb[0] - _TOL and rect[2] <= tb[2] + _TOL and rect[1] >= tb[1] - _TOL and rect[3] <= tb[3] + _TOL for tb in table_bboxes):
            return True

    obj_h = [(y, x0, x1) for y, x0, x1, oid in h_segs if oid == obj_idx]
    obj_v = [(x, y0, y1) for x, y0, y1, oid in v_segs if oid == obj_idx]
    # Single wide horizontal section rule (>= 60% of page width).
    if len(obj_h) == 1 and not obj_v:
        _, x0, x1 = obj_h[0]
        if (x1 - x0) >= 0.60 * page_width:
            return True
    # Outer page border frame (4 segments, no internal dividers, >= 80% of page).
    if len(obj_h) == 2 and len(obj_v) == 2:
        hw = max(x1 - x0 for _, x0, x1 in obj_h)
        vh = max(y1 - y0 for _, y0, y1 in obj_v)
        if hw >= 0.80 * page_width and vh >= 0.80 * page_height:
            return True
    return False


def _split_column_bands(
    outside: list[tuple[str, tuple[float, float, float, float]]],
    tables: list[PDFiumTable],
) -> list[tuple[list[tuple[str, tuple[float, float, float, float]]], list[PDFiumTable]]] | None:
    """Split disjoint multi-column prose/table bands left-to-right when a clean vertical gutter exists."""
    visible = [(ch, box) for ch, box in outside if not ch.isspace()]
    if len(visible) < 4:
        return None
    heights = [box[3] - box[1] for _, box in visible if box[3] > box[1]]
    med_h = statistics.median(heights) if heights else 10.0
    line_tol = max(2.0, med_h * 0.45)
    gutter_min = max(med_h * 2.5, 18.0)

    ordered = sorted(visible, key=lambda item: ((item[1][1] + item[1][3]) / 2.0, item[1][0]))
    line_groups: list[list[tuple[str, tuple[float, float, float, float]]]] = []
    for item in ordered:
        cy = (item[1][1] + item[1][3]) / 2.0
        if not line_groups:
            line_groups.append([item])
            continue
        prev_cy = sum((b[1] + b[3]) / 2.0 for _, b in line_groups[-1]) / len(line_groups[-1])
        if abs(cy - prev_cy) <= line_tol:
            line_groups[-1].append(item)
        else:
            line_groups.append([item])

    seg_spans: list[tuple[float, float, int]] = []
    for group in line_groups:
        group.sort(key=lambda item: item[1][0])
        seg_x0, seg_x1 = group[0][1][0], group[0][1][2]
        words = 1
        for _, box in group[1:]:
            char_h = max(box[3] - box[1], med_h)
            gap = box[0] - seg_x1
            if gap > max(char_h * 2.5, 18.0):
                seg_spans.append((seg_x0, seg_x1, words))
                seg_x0, seg_x1 = box[0], box[2]
                words = 1
            else:
                if gap > char_h * 0.20:
                    words += 1
                seg_x1 = max(seg_x1, box[2])
        seg_spans.append((seg_x0, seg_x1, words))

    # Merge text segments together with tables so no table can straddle a split gutter.
    all_spans = [(x0, x1, 0) for x0, x1, _ in seg_spans] + [(t.bbox[0], t.bbox[2], 1) for t in tables]
    merged = _merge_intervals(all_spans, tol=gutter_min)
    if len(merged) < 2:
        return None
    # Require at least two bands of multi-line prose (multi-word lines) so aligned
    # key-value rows or margin notes are not transposed into separate columns.
    prose_counts = [
        sum(1 for x0, x1, words in seg_spans if a <= x0 and x1 <= b and words >= 2)
        for a, b, _ in merged
    ]
    if sum(1 for count in prose_counts if count >= 2) < 2:
        return None

    bands: list[tuple[list[tuple[str, tuple[float, float, float, float]]], list[PDFiumTable]]] = []
    for a, b, _ in merged:
        band_chars = [item for item in outside if a - _TOL <= (item[1][0] + item[1][2]) / 2.0 <= b + _TOL]
        band_tables = [t for t in tables if a - _TOL <= (t.bbox[0] + t.bbox[2]) / 2.0 <= b + _TOL]
        bands.append((band_chars, band_tables))
    return bands


def _interleave_single_column(outside, tables: list[PDFiumTable]) -> str:
    lines = _reconstruct_lines(outside)
    items: list[tuple[float, float, str]] = [(t.bbox[1], t.bbox[0], t.markdown) for t in tables]

    # Group consecutive outside lines into paragraphs without crossing any table top/bottom.
    if lines:
        gaps = [lines[i][0][1] - lines[i - 1][0][3] for i in range(1, len(lines)) if lines[i][0][1] > lines[i - 1][0][3]]
        heights = [b[3] - b[1] for b, _ in lines if b[3] > b[1]]
        med_h = statistics.median(heights) if heights else 10.0
        para_gap = max(med_h * 0.9, (statistics.median(gaps) * 1.5) if gaps else 0.0)
        cur_lines = [lines[0]]
        for line in lines[1:]:
            prev_bbox = cur_lines[-1][0]
            crosses_table = any(
                prev_bbox[3] <= t.bbox[1] + _TOL and line[0][1] >= t.bbox[1] - _TOL
                or prev_bbox[3] <= t.bbox[3] + _TOL and line[0][1] >= t.bbox[3] - _TOL
                for t in tables
            )
            if crosses_table or (line[0][1] - prev_bbox[3]) > para_gap:
                items.append((cur_lines[0][0][1], cur_lines[0][0][0], "\n".join(text for _, text in cur_lines)))
                cur_lines = [line]
            else:
                cur_lines.append(line)
        items.append((cur_lines[0][0][1], cur_lines[0][0][0], "\n".join(text for _, text in cur_lines)))

    items.sort(key=lambda item: (item[0], item[1]))
    return "\n\n".join(item[2] for item in items if item[2].strip())


def _interleave_markdown(chars, tables: list[PDFiumTable]) -> str:
    outside = [
        (ch, box)
        for ch, box in chars
        if not any(
            t.bbox[0] - _TOL <= (box[0] + box[2]) / 2.0 <= t.bbox[2] + _TOL
            and t.bbox[1] - _TOL <= (box[1] + box[3]) / 2.0 <= t.bbox[3] + _TOL
            for t in tables
        )
    ]
    bands = _split_column_bands(outside, tables)
    if bands is not None:
        parts = [_interleave_single_column(band_chars, band_tables) for band_chars, band_tables in bands]
        return "\n\n".join(part for part in parts if part.strip())
    return _interleave_single_column(outside, tables)


def analyze_pdfium_page(page, pdfium_raw, pdfium_error_type) -> PDFiumPageGeometry:
    """Inspect one PDFium page for images, verified ruled tables, and unresolved vectors."""
    page_bbox = _page_bbox(page)
    page_width = page_bbox[2] - page_bbox[0]
    page_height = page_bbox[3] - page_bbox[1]
    try:
        images, opaque_objects, h_segs, v_segs, filled_rects, all_paths, opaque_paths, opaque_bboxes = _extract_paths(
            page, pdfium_raw, page_bbox
        )
    except (pdfium_error_type, ValueError, RuntimeError):
        return PDFiumPageGeometry(False, True, (), False, True, None)

    if not h_segs and not v_segs and not filled_rects and not opaque_paths and not opaque_objects:
        return PDFiumPageGeometry(images, False, (), False, False, None)

    chars = _extract_chars(page, page_bbox) if (h_segs and v_segs) else []
    tables, ambiguous = _discover_tables(h_segs, v_segs, chars, page_width, page_height, opaque_paths, opaque_bboxes)
    accounted = set().union(*(t.object_indices for t in tables)) if tables else set()

    unresolved_structure = opaque_objects or bool(opaque_paths)
    if not unresolved_structure:
        for oid in all_paths - accounted:
            if not _is_decorative_path(oid, h_segs, v_segs, filled_rects, tables, page_width, page_height):
                unresolved_structure = True
                break

    markdown = _interleave_markdown(chars, tables) if tables else None
    return PDFiumPageGeometry(images, False, tuple(tables), ambiguous, unresolved_structure, markdown)
