"""Focused, permissive extended format readers without MarkItDown's dependency tree.

All output remains document-level provenance wrapped by delegated.coarse_result().
"""
from __future__ import annotations

import base64
import binascii
import codecs
from html import escape
import json
from pathlib import Path
import posixpath
import re
import struct
import textwrap
from urllib.parse import parse_qs, unquote, urljoin, urlparse
import zipfile

from .dependencies import MissingDependencyError
from .html_native import _code_language
from .strategy import ExtractOptions, table_markdown

_ATOM_NS = "http://www.w3.org/2005/Atom"
_XHTML_NS = "http://www.w3.org/1999/xhtml"
_CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
_XML_BASE_ATTR = "{http://www.w3.org/XML/1998/namespace}base"
_SAFE_LANG = re.compile(r"[A-Za-z0-9_+.-]{1,40}")

_PROPERTIES_STREAM = "__properties_version1.0"
_PROPERTIES_HEADER_SIZE = 32
_PROPERTY_ENTRY_SIZE = 16
_PT_LONG = 0x0003
_PR_MESSAGE_CODEPAGE = 0x3FFD
_PR_INTERNET_CPID = 0x3FDE

_CODEPAGE_CODECS = {
    708: "iso8859-6", 20127: "ascii", 20866: "koi8-r", 21866: "koi8-u",
    28591: "iso8859-1", 28592: "iso8859-2", 28593: "iso8859-3", 28594: "iso8859-4",
    28595: "iso8859-5", 28596: "iso8859-6", 28597: "iso8859-7", 28598: "iso8859-8",
    28599: "iso8859-9", 28603: "iso8859-13", 28605: "iso8859-15",
    10000: "mac_roman", 10006: "mac_greek", 10007: "mac_cyrillic",
    10029: "mac_latin2", 10079: "mac_iceland", 10081: "mac_turkish",
    50220: "iso2022_jp", 50221: "iso2022_jp_ext", 50222: "iso2022_jp_ext",
    50225: "iso2022_kr", 51932: "euc_jp", 51936: "gb2312",
    51949: "euc_kr", 54936: "gb18030", 65000: "utf-7", 65001: "utf-8",
}

_TEXT_BREAK_TAGS = frozenset(
    "address article aside blockquote br dd div dl dt figcaption figure footer "
    "h1 h2 h3 h4 h5 h6 header hr li main nav ol p pre section table td th tr ul".split()
)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _resolve_url(base_url: str, reference: str) -> str:
    try:
        return urljoin(base_url, reference)
    except ValueError:
        return reference


def _require_html_deps():
    try:
        from bs4 import BeautifulSoup, Tag
        from markdownify import MarkdownConverter
    except ImportError as exc:
        raise MissingDependencyError("Install mdaddict[extended] (or mdaddict[html]) to convert HTML content.") from exc
    return BeautifulSoup, Tag, MarkdownConverter


def _require_xml():
    try:
        from defusedxml import ElementTree
    except ImportError as exc:
        raise MissingDependencyError("Install mdaddict[extended] to parse XML-based formats.") from exc
    return ElementTree


def _resolve_content_links(soup, Tag, base_url: str) -> None:
    stack = [(soup, base_url)]
    while stack:
        node, inherited = stack.pop()
        override = node.get("xml:base")
        current = _resolve_url(inherited, override) if isinstance(override, str) else inherited
        if current:
            attrs = ("href",) if node.name == "a" else ("src", "data-src") if node.name == "img" else ()
            for attr in attrs:
                ref = node.get(attr)
                if isinstance(ref, str) and (ref or attr == "href"):
                    node[attr] = _resolve_url(current, ref)
        stack.extend((child, current) for child in node.children if isinstance(child, Tag))


def _html_to_md(html: str | bytes, *, base_url: str = "", encoding: str | None = None) -> str:
    BeautifulSoup, Tag, MarkdownConverter = _require_html_deps()
    soup = BeautifulSoup(html, "html.parser", from_encoding=encoding) if isinstance(html, bytes) else BeautifulSoup(html, "html.parser")
    for element in soup.find_all(["script", "style", "head"]):
        element.decompose()
    _resolve_content_links(soup, Tag, base_url)
    converter = MarkdownConverter(
        heading_style="ATX", sub_symbol="<sub>", sup_symbol="<sup>",
        escape_misc=True, code_language_callback=_code_language,
    )
    try:
        return converter.convert_soup(soup)
    except RecursionError:
        return soup.get_text("\n", strip=True)


def _fence_for(text: str) -> str:
    longest = max((len(m.group()) for m in re.finditer(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def read_notebook(path: Path, options: ExtractOptions) -> tuple[str, list[tuple[str, str]]]:
    """Read Jupyter Notebook JSON with the Python standard library."""
    from .intake import _encoding
    raw = path.read_bytes()
    encoding = _encoding(raw[:4], options.encoding)
    content = raw.decode(encoding).lstrip("\ufeff")
    notebook = json.loads(content)
    if not isinstance(notebook, dict):
        raise ValueError("Notebook root must be a JSON object")
    metadata = notebook.get("metadata") or {}
    language = (metadata.get("language_info") or {}).get("name") or (metadata.get("kernelspec") or {}).get("language") or ""
    language = language if isinstance(language, str) and _SAFE_LANG.fullmatch(language) else ""
    pieces: list[str] = []
    issues: list[tuple[str, str]] = []
    for cell in notebook.get("cells", []):
        if not isinstance(cell, dict):
            issues.append(("notebook_cell_unsupported", "A notebook cell entry was not a JSON object."))
            continue
        cell_type = cell.get("cell_type")
        source = cell.get("source", "")
        text = "".join(source) if isinstance(source, list) else ("" if source is None else str(source))
        if cell_type == "markdown":
            pieces.append(text)
        elif cell_type == "code":
            fence = _fence_for(text)
            body = text if not text or text.endswith("\n") else text + "\n"
            pieces.append(f"{fence}{language}\n{body}{fence}")
        elif cell_type == "raw":
            fence = _fence_for(text)
            body = text if not text or text.endswith("\n") else text + "\n"
            pieces.append(f"{fence}\n{body}{fence}")
        else:
            issues.append(("notebook_cell_unsupported", "A notebook cell type was not converted."))
        if cell.get("outputs") or cell.get("attachments"):
            issues.append(("notebook_outputs_omitted",
                "Saved notebook outputs or embedded attachments were not converted; inspect the original notebook."))
    return "\n\n".join(pieces), list(dict.fromkeys(issues))


def _xls_cell_text(xlrd, workbook, cell) -> str:
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return ""
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate_as_datetime(cell.value, workbook.datemode).isoformat(sep=" ")
        except (xlrd.XLDateError, ValueError, OverflowError):
            return str(cell.value)
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "TRUE" if cell.value else "FALSE"
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(cell.value, f"#ERR:{cell.value}")
    return str(cell.value)


def read_xls(path: Path, options: ExtractOptions) -> tuple[str, list[tuple[str, str]]]:
    """Read legacy BIFF8 .xls workbooks directly through xlrd (no pandas)."""
    try:
        import xlrd
    except ImportError as exc:
        raise MissingDependencyError("Install mdaddict[extended] to read XLS files.") from exc
    workbook = xlrd.open_workbook(str(path), on_demand=True)
    try:
        if options.max_pages is not None and workbook.nsheets > options.max_pages:
            raise ValueError(f"Document has {workbook.nsheets} pages/slides/sheets; limit is {options.max_pages}")
        total_cells = sum(
            workbook.sheet_by_index(i).nrows * workbook.sheet_by_index(i).ncols
            for i in range(workbook.nsheets)
        )
        if total_cells > options.max_cells:
            raise ValueError("XLS rectangular cell count exceeds max_cells")
        sections: list[str] = []
        for index in range(workbook.nsheets):
            sheet = workbook.sheet_by_index(index)
            rows = [
                [_xls_cell_text(xlrd, workbook, sheet.cell(r, c)) for c in range(sheet.ncols)]
                for r in range(sheet.nrows)
            ]
            body = table_markdown(rows, options.max_cells)
            sections.append(f"## {sheet.name}\n\n{body}" if body else f"## {sheet.name}")
    finally:
        workbook.release_resources()
    return "\n\n".join(sections), [(
        "xls_cached_values_unverified",
        "XLS conversion reads cached cell values; formulas, drawings and workbook behavior are not preserved.",
    )]


def _safe_archive_path(base_dir: str, href: str, zip_names: set[str]) -> str | None:
    for candidate in (unquote(href), href):
        joined = posixpath.join(base_dir, candidate) if base_dir else candidate
        normalized = posixpath.normpath(joined)
        if normalized.startswith("/") or normalized == ".." or normalized.startswith("../"):
            continue
        if normalized in zip_names:
            return normalized
    return None


def read_epub(path: Path, options: ExtractOptions) -> tuple[str, list[tuple[str, str]]]:
    """Read EPUB metadata and spine XHTML directly via zipfile + defusedxml."""
    ET = _require_xml()
    _require_html_deps()
    with zipfile.ZipFile(path, "r") as archive:
        zip_names = set(archive.namelist())
        container = ET.fromstring(archive.read("META-INF/container.xml"))
        rootfile = next((el for el in container.iter() if _local(el.tag) == "rootfile"), None)
        if rootfile is None or not rootfile.get("full-path"):
            raise ValueError("EPUB container.xml has no rootfile full-path")
        opf_path = _safe_archive_path("", rootfile.get("full-path", ""), zip_names)
        if opf_path is None:
            raise ValueError("EPUB OPF path is missing or invalid")
        opf = ET.fromstring(archive.read(opf_path))

        def meta_values(name: str) -> list[str]:
            values = []
            for node in opf.iter():
                if _local(node.tag) == name:
                    value = "".join(node.itertext()).strip()
                    if value:
                        values.append(value)
            return values

        meta_lines = []
        for label, key in (
            ("Title", "title"), ("Authors", "creator"), ("Language", "language"),
            ("Publisher", "publisher"), ("Date", "date"), ("Description", "description"),
            ("Identifier", "identifier"),
        ):
            vals = meta_values(key)
            if vals:
                meta_lines.append(f"**{label}:** {', '.join(vals)}")

        manifest = {
            node.get("id"): node.get("href")
            for node in opf.iter()
            if _local(node.tag) == "item" and node.get("id") and node.get("href")
        }
        base_dir = posixpath.dirname(opf_path)
        sections: list[str] = []
        if meta_lines:
            sections.append("\n".join(meta_lines))
        for node in opf.iter():
            if _local(node.tag) != "itemref":
                continue
            href = manifest.get(node.get("idref", ""))
            if not href:
                continue
            member = _safe_archive_path(base_dir, href, zip_names)
            if member is None:
                continue
            if posixpath.splitext(member)[1].lower() not in {".xhtml", ".html", ".htm"}:
                continue
            converted = _html_to_md(archive.read(member)).strip()
            if converted:
                sections.append(converted)
    return "\n\n".join(sections), [(
        "epub_visual_content_unverified",
        "EPUB spine text was converted; embedded images, media and non-spine material are not transcribed.",
    )]


def _serialize_inline_xml(node, *, strip_xhtml_ns: bool = True) -> str:
    parts: list[str] = []
    stack: list = [(node, False)]
    while stack:
        item, closing = stack.pop()
        if isinstance(item, str):
            parts.append(item)
            continue
        name = _local(item.tag) if strip_xhtml_ns and item.tag.startswith(f"{{{_XHTML_NS}}}") else item.tag
        if name.startswith("{"):
            name = _local(name)
        if closing:
            parts.append(f"</{name}>")
            continue
        attrs = "".join(
            f' {"xml:" + _local(k) if k.startswith("{http://www.w3.org/XML/1998/namespace}") else _local(k)}="{escape(v, quote=True)}"'
            for k, v in item.attrib.items()
        )
        children = list(item)
        if children or (item.text or ""):
            parts.append(f"<{name}{attrs}>")
            stack.append((item, True))
            for child in reversed(children):
                if child.tail:
                    stack.append((escape(child.tail, quote=False), False))
                stack.append((child, False))
            if item.text:
                stack.append((escape(item.text, quote=False), False))
        else:
            parts.append(f"<{name}{attrs}/>")
    return "".join(parts)


def _node_content(node, *, kind: str) -> str:
    if kind == "text":
        parts = [node.text or ""]
        for child in node:
            local = _local(child.tag).lower()
            if local in _TEXT_BREAK_TAGS:
                parts.append("\n")
            parts.append(_node_content(child, kind="text"))
            if local in _TEXT_BREAK_TAGS:
                parts.append("\n")
            if child.tail:
                parts.append(child.tail)
        return "".join(parts)
    is_xhtml = (kind == "xhtml")
    parts = [escape(node.text or "", quote=False) if is_xhtml else (node.text or "")]
    for child in node:
        parts.append(_serialize_inline_xml(child))
        if child.tail:
            parts.append(escape(child.tail, quote=False) if is_xhtml else child.tail)
    return "".join(parts)


def _flatten_text(value: str | None) -> str | None:
    if not value:
        return None
    parts = (line.strip() for line in value.splitlines())
    return " ".join(part for part in parts if part) or None


def _atom_kind(raw_type: str, *, allow_media_types: bool) -> str:
    raw_type = raw_type.strip().lower()
    if raw_type in ("", "text"):
        return "text"
    if raw_type in ("html", "xhtml"):
        return raw_type
    if not allow_media_types:
        return "text"
    media = raw_type.split(";", 1)[0].strip()
    if media == "text/html":
        return "html"
    if media.endswith(("+xml", "/xml")):
        return "xhtml"
    if media.startswith("text/"):
        return "text"
    return "binary"


def _element_base(chain: list, initial: str = "") -> str:
    base = initial
    for node in chain:
        attr = node.get(_XML_BASE_ATTR)
        if attr is not None:
            base = _resolve_url(base, attr)
    return base


def _direct_child(parent, local_name: str, namespace: str | None = None):
    for child in parent:
        if _local(child.tag) != local_name:
            continue
        if namespace is None or child.tag == f"{{{namespace}}}{local_name}":
            return child
    return None


def _direct_children(parent, local_name: str):
    return [child for child in parent if _local(child.tag) == local_name]


def _dedent_feed_text(value: str) -> str:
    lines = value.splitlines()
    if len(lines) > 1:
        value = lines[0] + "\n" + textwrap.dedent("\n".join(lines[1:]))
    return value.strip()


def read_feed(path: Path, options: ExtractOptions) -> tuple[str, list[tuple[str, str]]]:
    """Read RSS 2.0 and Atom feeds directly via defusedxml + markdownify."""
    ET = _require_xml()
    _require_html_deps()
    root = ET.fromstring(path.read_bytes())
    root_local = _local(root.tag)
    if root_local == "rss":
        channel = _direct_child(root, "channel")
        if channel is None:
            raise ValueError("No channel found in RSS feed")
        title_node = _direct_child(channel, "title")
        desc_node = _direct_child(channel, "description")
        out: list[str] = []
        title = _flatten_text(_node_content(title_node, kind="text")) if title_node is not None else None
        if title:
            out.append(f"# {title}")
        if desc_node is not None:
            desc = _node_content(desc_node, kind="text").strip()
            if desc:
                out.append(desc)
        for item in _direct_children(channel, "item"):
            item_lines: list[str] = []
            it = _direct_child(item, "title")
            item_title = _flatten_text(_node_content(it, kind="text")) if it is not None else None
            if item_title:
                item_lines.append(f"## {item_title}")
            pub = _direct_child(item, "pubDate")
            pub_text = _flatten_text(_node_content(pub, kind="text")) if pub is not None else None
            if pub_text:
                item_lines.append(f"Published on: {pub_text}")
            body_parts = []
            for tag, ns in (("description", None), ("encoded", _CONTENT_NS)):
                node = _direct_child(item, tag, namespace=ns)
                if node is None:
                    continue
                raw = _node_content(node, kind="html").strip()
                if raw:
                    base = _element_base([root, channel, item, node])
                    body_parts.append(_html_to_md(raw, base_url=base).strip())
            if body_parts:
                item_lines.append("\n\n".join(p for p in body_parts if p))
            if item_lines:
                out.append("\n\n".join(item_lines))
        return "\n\n".join(out), []

    if root_local == "feed" and (root.tag == "feed" or root.tag == f"{{{_ATOM_NS}}}feed"):
        BeautifulSoup, _, _ = _require_html_deps()
        out = []

        def atom_value(parent, tag: str) -> tuple[str | None, bool, object]:
            node = _direct_child(parent, tag)
            if node is None:
                return None, False, None
            kind = _atom_kind(node.get("type", ""), allow_media_types=(tag == "content"))
            if kind == "binary":
                return None, False, node
            if kind == "text":
                return _dedent_feed_text(_node_content(node, kind="text")), False, node
            return _node_content(node, kind=kind).strip() or None, True, node

        def atom_heading(parent, tag: str) -> str | None:
            val, is_markup, _ = atom_value(parent, tag)
            if not val:
                return None
            if is_markup:
                soup = BeautifulSoup(val, "html.parser")
                val = soup.get_text(" ")
            return _flatten_text(val)

        title = atom_heading(root, "title")
        subtitle = atom_heading(root, "subtitle")
        if title:
            out.append(f"# {title}")
        if subtitle:
            out.append(subtitle)
        for entry in _direct_children(root, "entry"):
            entry_lines: list[str] = []
            entry_title = atom_heading(entry, "title")
            if entry_title:
                entry_lines.append(f"## {entry_title}")
            updated = atom_heading(entry, "updated")
            if updated:
                entry_lines.append(f"Updated on: {updated}")
            body_parts = []
            for tag in ("summary", "content"):
                val, is_markup, node = atom_value(entry, tag)
                if not val:
                    continue
                if is_markup:
                    base = _element_base([root, entry, node])
                    body_parts.append(_html_to_md(val, base_url=base).strip())
                else:
                    body_parts.append(val)
            if body_parts:
                entry_lines.append("\n\n".join(p for p in body_parts if p))
            if entry_lines:
                out.append("\n\n".join(entry_lines))
        return "\n\n".join(out), []

    raise ValueError(f"Unsupported feed root element: {root.tag}")


def _decode_iso2022_jp(data: bytes) -> str:
    mode = b"\x1b(B"

    def replace_control(match: re.Match[bytes]) -> bytes:
        nonlocal mode
        control = match.group()
        if control == b"\x0e":
            return b"\x1b(I"
        if control == b"\x0f":
            return mode
        mode = control
        return control

    normalized = re.sub(rb"\x1b(?:\([BJI]|\$[@B]|\$\(D)|[\x0e\x0f]", replace_control, data)
    return normalized.decode("iso2022_jp_ext")


def _msg_codec(codepage: int | None) -> str | None:
    if not codepage:
        return None
    name = _CODEPAGE_CODECS.get(codepage, f"cp{codepage}")
    try:
        return codecs.lookup(name).name
    except LookupError:
        return None


def _msg_long_properties(msg) -> dict[int, int]:
    props: dict[int, int] = {}
    if not msg.exists(_PROPERTIES_STREAM):
        return props
    data = msg.openstream(_PROPERTIES_STREAM).read()
    offset = _PROPERTIES_HEADER_SIZE
    while offset + _PROPERTY_ENTRY_SIZE <= len(data):
        tag, _flags, value = struct.unpack("<III", data[offset:offset + 12])
        offset += _PROPERTY_ENTRY_SIZE
        if tag & 0xFFFF == _PT_LONG:
            props[tag >> 16] = value
    return props


def _msg_string(msg, prop_tag: str, encoding: str | None) -> str | None:
    unicode_stream = f"__substg1.0_{prop_tag}001F"
    if msg.exists(unicode_stream):
        data = msg.openstream(unicode_stream).read()
        try:
            value = data.decode("utf-16-le").rstrip("\x00").strip()
        except UnicodeDecodeError:
            value = data.decode("utf-8", errors="replace").rstrip("\x00").strip()
        if value:
            return value
    ansi_stream = f"__substg1.0_{prop_tag}001E"
    if not msg.exists(ansi_stream):
        return None
    data = msg.openstream(ansi_stream).read().rstrip(b"\x00")
    if not data:
        return None
    if encoding is not None:
        try:
            decoded = _decode_iso2022_jp(data) if encoding == "iso2022_jp_ext" else data.decode(encoding)
            return decoded.strip()
        except (UnicodeDecodeError, LookupError):
            pass
    try:
        from charset_normalizer import from_bytes
        detected = from_bytes(data).best()
        if detected is not None:
            return str(detected).strip()
    except ImportError:
        pass
    return data.decode("utf-8", errors="replace").strip()


def read_msg(path: Path, options: ExtractOptions) -> tuple[str, list[tuple[str, str]]]:
    """Read Outlook .msg OLE streams directly through olefile."""
    try:
        import olefile
    except ImportError as exc:
        raise MissingDependencyError("Install mdaddict[extended] to read MSG files.") from exc
    msg = olefile.OleFileIO(str(path))
    try:
        long_props = _msg_long_properties(msg)
        msg_enc = _msg_codec(long_props.get(_PR_MESSAGE_CODEPAGE))
        inet_enc = _msg_codec(long_props.get(_PR_INTERNET_CPID))
        header_enc = msg_enc or inet_enc
        body_enc = inet_enc or msg_enc
        lines = ["# Email Message", ""]
        for label, tag in (("From", "0C1F"), ("To", "0E04"), ("Subject", "0037")):
            value = _msg_string(msg, tag, header_enc)
            if value:
                lines.append(f"**{label}:** {value}")
        lines.extend(["", "## Content", ""])
        body = _msg_string(msg, "1000", body_enc) or ""
        if body:
            lines.append(body)
    finally:
        msg.close()
    issues: list[tuple[str, str]] = []
    if not body.strip():
        issues.append(("mail_body_unavailable", "Only mail metadata was read; no plain-text body was available."))
    issues.append(("mail_attachments_unconverted",
        "This MSG reader does not enumerate attachments or alternative rich bodies; inspect the original message."))
    return "\n".join(lines).strip(), issues


def read_web_snapshot(path: Path, url: str) -> tuple[str, str] | None:
    """Convert selected Wikipedia/Bing HTML snapshots directly with bs4 + markdownify."""
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    is_wikipedia = bool(re.fullmatch(r"[a-z]{2,3}(?:\.m)?\.wikipedia\.org", host))
    is_bing = host == "www.bing.com" and parts.path == "/search"
    if not is_wikipedia and not is_bing:
        return None
    BeautifulSoup, _, MarkdownConverter = _require_html_deps()
    soup = BeautifulSoup(path.read_bytes(), "html.parser", from_encoding="utf-8")
    for element in soup(["script", "style"]):
        element.decompose()
    converter = MarkdownConverter(
        heading_style="ATX", sub_symbol="<sub>", sup_symbol="<sup>",
        escape_misc=True, code_language_callback=_code_language,
    )
    if is_wikipedia:
        body = soup.find("div", {"id": "mw-content-text"})
        title_elm = soup.find("span", {"class": "mw-page-title-main"}) or soup.find("h1", {"id": "firstHeading"})
        title = title_elm.get_text().strip() if title_elm is not None else ""
        if body is not None:
            md = (f"# {title}\n\n" if title else "") + converter.convert_soup(body)
        else:
            md = converter.convert_soup(soup)
        return "web-snapshot-WikipediaConverter", md

    query = parse_qs(parts.query).get("q", [""])[0]
    for tptt in soup.find_all(class_="tptt"):
        if tptt.string:
            tptt.string = tptt.string + " "
    for slug in soup.find_all(class_="algoSlug_icon"):
        slug.decompose()
    results = []
    for result in soup.find_all(class_="b_algo"):
        for link in result.find_all("a", href=True):
            qs = parse_qs(urlparse(link["href"]).query)
            if "u" in qs and len(qs["u"][0]) > 2:
                encoded = qs["u"][0][2:].strip() + "=="
                try:
                    link["href"] = base64.b64decode(encoded, altchars="-_").decode("utf-8")
                except (UnicodeDecodeError, binascii.Error):
                    pass
        lines = [line.strip() for line in re.split(r"\n+", converter.convert_soup(result).strip()) if line.strip()]
        if lines:
            results.append("\n".join(lines))
    return "web-snapshot-BingSerpConverter", f"## A Bing search for '{query}' found the following results:\n\n" + "\n\n".join(results)
