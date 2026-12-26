"""Pure-Python OOXML .docx fallback when Pandoc is not installed.

Reuses lxml (already in mdaddict[office]), table_markdown, ImageEvidence, and
the vendored OMML-to-LaTeX parser. Preserves exact paragraph/table source spans.
"""
from __future__ import annotations

import posixpath
import re
from urllib.parse import urlparse
import zipfile

from mdaddict.office_math import MATH_NS, convert_equation
from mdaddict.strategy import ExtractionIssue, SourceBlock, SourceLocator, normalize, table_markdown

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_SAFE_SCHEMES = frozenset({"http", "https", "mailto"})


def _flag_enabled(el) -> bool:
    if el is None:
        return False
    val = el.get(f"{{{W}}}val")
    return val is None or val.lower() not in {"0", "false", "off", "none"}


def _heading_prefix(para) -> str:
    style = para.find(f"{{{W}}}pPr/{{{W}}}pStyle")
    if style is None:
        return ""
    val = (style.get(f"{{{W}}}val") or "").strip()
    lowered = val.lower()
    if lowered == "title":
        return "# "
    if lowered == "subtitle":
        return "## "
    match = re.fullmatch(r"heading\s*([1-6])", lowered)
    if match:
        return "#" * int(match.group(1)) + " "
    return ""


def _read_relationships(archive: zipfile.ZipFile, part_name: str, etree) -> tuple[dict[str, str], dict[str, str]]:
    rel_name = posixpath.join(posixpath.dirname(part_name), "_rels", posixpath.basename(part_name) + ".rels")
    internal: dict[str, str] = {}
    external: dict[str, str] = {}
    if rel_name not in archive.namelist():
        return internal, external
    rel_root = etree.fromstring(archive.read(rel_name), etree.XMLParser(resolve_entities=False, no_network=True))
    base_dir = posixpath.dirname(part_name)
    for node in rel_root:
        rid = node.get("Id")
        target = node.get("Target", "")
        if not rid or not target:
            continue
        if node.get("TargetMode") == "External":
            if urlparse(target).scheme.lower() in _SAFE_SCHEMES:
                external[rid] = target
        else:
            normalized = posixpath.normpath(posixpath.join(base_dir, target))
            if not normalized.startswith("/") and normalized != ".." and not normalized.startswith("../"):
                internal[rid] = normalized
    return internal, external


def _format_run_text(text: str, rpr) -> str:
    if not text or rpr is None:
        return text
    bold = _flag_enabled(rpr.find(f"{{{W}}}b"))
    italic = _flag_enabled(rpr.find(f"{{{W}}}i"))
    strike = _flag_enabled(rpr.find(f"{{{W}}}strike"))
    if not (bold or italic or strike):
        return text
    leading = text[:len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()):]
    core = text.strip()
    if not core:
        return text
    if bold and italic:
        core = f"***{core}***"
    elif bold:
        core = f"**{core}**"
    elif italic:
        core = f"*{core}*"
    if strike:
        core = f"~~{core}~~"
    return f"{leading}{core}{trailing}"


def _convert_math(node, *, block: bool, record, source: SourceLocator, block_id: str) -> str:
    if node.tag == f"{{{MATH_NS}}}oMathPara":
        targets = node.findall(f"{{{MATH_NS}}}oMath")
        if not targets:
            record("docx_math_unresolved", f"{source.element}: empty display equation", source, block_id)
            return "[Office equation unresolved]"
    else:
        targets = [node]
    rendered_parts: list[str] = []
    for target in targets:
        try:
            rendered = convert_equation(target)
        except Exception as exc:
            record("docx_math_unresolved", f"{source.element}: unsupported equation ({exc})", source, block_id)
            rendered_parts.append("[Office equation unresolved]")
            continue
        stripped = rendered.rstrip()
        trailing = rendered[len(stripped):]
        if block and stripped.startswith("$") and stripped.endswith("$") and not stripped.startswith("$$"):
            rendered = "$$" + stripped[1:-1] + "$$" + trailing
        rendered_parts.append(rendered)
    return "\n".join(rendered_parts) if block else "".join(rendered_parts)


def _convert_drawing(drawing, archive, internal_rels, engine, source, block_id, context, record, mixed_blocks) -> list[str]:
    pieces: list[str] = []
    blips = drawing.findall(f".//{{{A}}}blip")
    if not blips:
        record("docx_drawing_unresolved", f"{source.element}: drawing has no supported raster image", source, block_id)
        return pieces
    for blip in blips:
        target = internal_rels.get(blip.get(f"{{{R}}}embed", ""))
        data = archive.read(target) if target and target in archive.namelist() else None
        rect = blip.getparent().find(f"{{{A}}}srcRect") if blip.getparent() is not None else None
        crop = tuple(float(rect.get(edge, "0")) / 100_000 if rect is not None else 0.0 for edge in ("l", "t", "r", "b"))
        passage = engine.image_evidence.describe(
            engine, data, "", source.element or f"image {target or ''}",
            source, block_id, crop=crop, context=context,
        )
        if passage.method != "native":
            mixed_blocks.add(block_id)
        for message in passage.messages:
            record(passage.code, message, source, block_id, "unresolved" if passage.method == "native" else "review")
        pieces.append(passage.text)
    return pieces


def _render_inline_container(container, *, archive, internal_rels, external_rels, engine, source, block_id, context, record, mixed_blocks) -> str:
    parts: list[str] = []
    for child in container:
        tag = child.tag
        if tag == f"{{{W}}}r":
            rpr = child.find(f"{{{W}}}rPr")
            run_buf: list[str] = []
            for sub in child:
                if sub.tag == f"{{{W}}}t":
                    run_buf.append(sub.text or "")
                elif sub.tag == f"{{{W}}}tab":
                    run_buf.append("\t")
                elif sub.tag == f"{{{W}}}br":
                    if run_buf:
                        parts.append(_format_run_text("".join(run_buf), rpr))
                        run_buf.clear()
                    parts.append("\n")
                elif sub.tag == f"{{{W}}}drawing":
                    if run_buf:
                        parts.append(_format_run_text("".join(run_buf), rpr))
                        run_buf.clear()
                    parts.extend(_convert_drawing(sub, archive, internal_rels, engine, source, block_id, context, record, mixed_blocks))
            if run_buf:
                parts.append(_format_run_text("".join(run_buf), rpr))
        elif tag == f"{{{W}}}hyperlink":
            label = _render_inline_container(
                child, archive=archive, internal_rels=internal_rels, external_rels=external_rels,
                engine=engine, source=source, block_id=block_id, context=context, record=record, mixed_blocks=mixed_blocks,
            )
            url = external_rels.get(child.get(f"{{{R}}}id", ""))
            parts.append(f"[{label}]({url})" if url and label else label)
        elif tag in {f"{{{MATH_NS}}}oMath", f"{{{MATH_NS}}}oMathPara"}:
            parts.append(_convert_math(child, block=(tag == f"{{{MATH_NS}}}oMathPara"),
                                       record=record, source=source, block_id=block_id))
        elif tag == f"{{{W}}}ins":
            parts.append(_render_inline_container(
                child, archive=archive, internal_rels=internal_rels, external_rels=external_rels,
                engine=engine, source=source, block_id=block_id, context=context, record=record, mixed_blocks=mixed_blocks,
            ))
        elif tag == f"{{{W}}}sdt":
            content = child.find(f"{{{W}}}sdtContent")
            if content is not None:
                parts.append(_render_inline_container(
                    content, archive=archive, internal_rels=internal_rels, external_rels=external_rels,
                    engine=engine, source=source, block_id=block_id, context=context, record=record, mixed_blocks=mixed_blocks,
                ))
    return "".join(parts)


def _iter_block_nodes(parent):
    for child in parent:
        if child.tag == f"{{{W}}}sdt":
            content = child.find(f"{{{W}}}sdtContent")
            if content is not None:
                yield from _iter_block_nodes(content)
        else:
            yield child


def convert_docx_native(engine, path) -> str:
    """Convert DOCX without Pandoc, recording a review notice for fallback fidelity."""
    from lxml import etree

    pending_issues: list[ExtractionIssue] = []
    mixed_blocks: set[str] = set()

    def record(code, message, source, block_id=None, severity="unresolved"):
        engine.warn(message)
        pending_issues.append(ExtractionIssue(code, message, source, [block_id] if block_id else [], severity))

    record(
        "docx_pandoc_unavailable",
        "Pandoc not found; converted DOCX with native OOXML fallback. Install Pandoc for highest layout fidelity.",
        SourceLocator(),
        severity="review",
    )

    chunks: list[str] = []
    block_entries: list[tuple[str, str, SourceLocator, int, int]] = []
    cursor = 0

    def append_chunk(text: str, block_id: str, kind: str, source: SourceLocator) -> None:
        nonlocal cursor
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not chunks:
            text = text.removeprefix("\ufeff")
        if not text:
            return
        if chunks:
            cursor += 2  # "\n\n" separator
        start = cursor
        chunks.append(text)
        cursor += len(text)
        block_entries.append((block_id, kind, source, start, cursor))

    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        for part_name in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml"):
            if part_name not in names:
                continue
            root = etree.fromstring(archive.read(part_name), etree.XMLParser(resolve_entities=False, no_network=True))
            tree = root.getroottree()
            internal_rels, external_rels = _read_relationships(archive, part_name, etree)
            for tag in ("altChunk", "del", "ins"):
                if root.findall(f".//{{{W}}}{tag}"):
                    record("docx_source_feature_review", f"{part_name}: {tag} content requires review", SourceLocator(), severity="unresolved")
            if root.findall(f".//{{{W}}}gridSpan") or root.findall(f".//{{{W}}}vMerge"):
                record("docx_table_spans_review", f"{part_name}: merged table cells require grid review", SourceLocator(), severity="review")

            if part_name == "word/document.xml":
                body = root.find(f"{{{W}}}body")
                containers = list(body) if body is not None else []
            else:
                containers = [
                    note for note in root
                    if note.tag in {f"{{{W}}}footnote", f"{{{W}}}endnote"}
                    and note.get(f"{{{W}}}type") not in {"separator", "continuationSeparator", "continuationNotice"}
                ]
                flattened = []
                for note in containers:
                    flattened.extend(list(note))
                containers = flattened

            for node in _iter_block_nodes(containers):
                if node.tag == f"{{{W}}}p":
                    if not any(child.tag != f"{{{W}}}pPr" for child in node):
                        continue
                    element = part_name + ":" + tree.getpath(node)
                    source = SourceLocator("document", 1, element)
                    block_id = "docx:" + element
                    if node.findall(f".//{{{W}}}object") or node.findall(f".//{{{W}}}pict"):
                        record("docx_object_unresolved", f"{element}: legacy/embedded object requires review", source, block_id)
                    context = "".join(node.xpath(".//w:t/text()", namespaces={"w": W}))
                    rendered = _render_inline_container(
                        node, archive=archive, internal_rels=internal_rels, external_rels=external_rels,
                        engine=engine, source=source, block_id=block_id, context=context,
                        record=record, mixed_blocks=mixed_blocks,
                    ).strip()
                    if not rendered:
                        continue
                    prefix = _heading_prefix(node)
                    if not prefix and node.find(f"{{{W}}}pPr/{{{W}}}numPr") is not None:
                        prefix = "- "
                    append_chunk(prefix + rendered, block_id, "paragraph", source)
                elif node.tag == f"{{{W}}}tbl":
                    element = part_name + ":" + tree.getpath(node)
                    source = SourceLocator("document", 1, element)
                    block_id = "docx:" + element
                    rows: list[list[str]] = []
                    for tr in node.findall(f"{{{W}}}tr"):
                        row: list[str] = []
                        for tc in tr.findall(f"{{{W}}}tc"):
                            engine.check_cells(1)
                            if tc.findall(f".//{{{W}}}object") or tc.findall(f".//{{{W}}}pict"):
                                record("docx_object_unresolved", f"{element}: legacy/embedded object inside table cell requires review", source, block_id)
                            if tc.findall(f".//{{{W}}}tbl"):
                                record("docx_table_nested_unresolved", f"{element}: nested table inside cell flattened; review original table", source, block_id)
                            cell_parts = []
                            for cell_node in _iter_block_nodes(tc):
                                if cell_node.tag == f"{{{W}}}p":
                                    context = "".join(cell_node.xpath(".//w:t/text()", namespaces={"w": W}))
                                    cell_text = _render_inline_container(
                                        cell_node, archive=archive, internal_rels=internal_rels, external_rels=external_rels,
                                        engine=engine, source=source, block_id=block_id, context=context,
                                        record=record, mixed_blocks=mixed_blocks,
                                    ).strip()
                                    if cell_text:
                                        cell_parts.append(cell_text)
                                elif cell_node.tag == f"{{{W}}}tbl":
                                    nested_text = " ".join(t.strip() for t in cell_node.xpath(".//w:t/text()", namespaces={"w": W}) if t.strip())
                                    if nested_text:
                                        cell_parts.append(nested_text)
                            row.append(" ".join(cell_parts))
                        rows.append(row)
                    md_table = table_markdown(rows, engine.options.max_cells)
                    if md_table:
                        append_chunk(md_table, block_id, "table", source)

        for info in archive.infolist():
            if re.fullmatch(r"word/(?:header\d+|footer\d+|comments)\.xml", info.filename):
                root = etree.fromstring(archive.read(info), etree.XMLParser(resolve_entities=False, no_network=True))
                if any(root.itertext()):
                    record("docx_part_unresolved", f"{info.filename}: header/footer/comments not included by this adapter", SourceLocator())

    output = normalize("\n\n".join(chunks))
    for block_id, kind, source, start, end in block_entries:
        engine.source_blocks.append(SourceBlock(
            block_id, kind, source, start, end,
            "mixed" if block_id in mixed_blocks else "native",
        ))
    available = {b.id for b in engine.source_blocks}
    for problem in pending_issues:
        problem.block_ids = [key for key in problem.block_ids if key in available]
        engine.issues.append(problem)
    return output
