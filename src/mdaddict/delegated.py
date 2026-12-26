"""Explicit local-only extended readers using small permissive packages or stdlib.

Delegated Markdown has document-level provenance. It does not establish native
page, cell, or visual fidelity, and omitted content remains a blocking issue.
"""
from __future__ import annotations

from pathlib import Path

from .strategy import ExtractOptions, ExtractResult, ExtractionIssue, SourceBlock, SourceLocator, normalize, sha256_file

LEGACY_TYPES = frozenset({".doc", ".ppt", ".odt", ".rtf", ".org", ".adoc", ".asciidoc", ".tex", ".latex", ".opml", ".fb2", ".typ"})


def coarse_result(path: Path, markdown: str, backend: str, *, issues=(), metadata_extra=None):
    """Wrap delegated output without fabricating fine-grained source locations."""
    markdown = normalize(markdown)
    locator = SourceLocator("document", 1, "delegated whole document")
    blocks = [SourceBlock("document-1", "document", locator, 0, len(markdown))]
    notices = [ExtractionIssue("delegated_provenance_coarse",
        "Delegated output is located to the whole original document; internal layout and completeness are not certified.",
        locator, ["document-1"], "informational")]
    notices.extend(ExtractionIssue(code, message, locator, ["document-1"], "unresolved")
                   for code, message in issues)
    if not markdown.strip():
        notices.append(ExtractionIssue("delegated_content_empty",
            "The reader produced no body content; this is not a complete conversion.",
            locator, ["document-1"], "unresolved"))
    result = ExtractResult(sha256_file(path), markdown, path.name, backend,
        blocks=blocks, issues=notices, usage={"requests": 0},
        metadata={"delegated": {"backend": backend, "provenance": "document", "network": "none",
                                **(metadata_extra or {})}})
    result.refresh_status()
    return result


def extract_extended(path: Path, options: ExtractOptions) -> ExtractResult:
    """Read supported extended files offline; missing capabilities fail explicitly."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".srt", ".vtt"}:
        from .subtitles import extract_subtitles
        return extract_subtitles(path, options)
    if suffix in {".zip", ".eml", ".p7s"}:
        from .containers import extract_container
        return extract_container(path, options)
    if suffix in LEGACY_TYPES:
        from .legacy import extract_legacy
        return extract_legacy(path, options)
    from . import extended_readers as readers
    dispatch = {
        ".ipynb": ("native-ipynb", readers.read_notebook),
        ".xls": ("xlrd-xls", readers.read_xls),
        ".epub": ("native-epub", readers.read_epub),
        ".msg": ("olefile-msg", readers.read_msg),
        ".rss": ("native-rss", readers.read_feed),
        ".atom": ("native-atom", readers.read_feed),
    }
    entry = dispatch.get(suffix)
    if entry is None:
        raise ValueError(f"No offline extended reader for {suffix!r}")
    if suffix == ".epub":
        from .containers import check_zip_budget
        check_zip_budget(path, options)
    backend, reader = entry
    markdown, issues = reader(path, options)
    return coarse_result(path, markdown, backend, issues=issues)


def extract_web_snapshot(path, options, url):
    """Convert selected Wikipedia/Bing HTML snapshots locally, without fetching."""
    from .extended_readers import read_web_snapshot
    result = read_web_snapshot(Path(path), url)
    if result is None:
        return None
    backend, markdown = result
    return coarse_result(Path(path), markdown, backend,
        issues=[("web_snapshot_scope", "Only the selected static page content was converted; dynamic and linked content were not fetched.")])
