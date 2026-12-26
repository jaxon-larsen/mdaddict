"""Standalone conversion and explicit acquisition command."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import asdict
import json
from pathlib import Path
import sys

from . import __version__
from .capabilities import CATALOG_REVISION, Capability, capabilities
from .ingestion import ingest
from .strategy import ExtractOptions, atomic_write


_STATUS_LABELS = {
    "ready": "READY",
    "network_disabled": "OFFLINE",
    "missing_provider": "PROVIDER",
    "missing_dependency": "MISSING",
}


def _format_capabilities(rows: list[Capability]) -> str:
    lines = [f"mdaddict {__version__} capabilities (catalog: {CATALOG_REVISION})"]
    for row in rows:
        status = _STATUS_LABELS.get(row.availability, row.availability.upper())
        exts = ", ".join(row.extensions)
        if len(exts) > 28:
            exts = f"{', '.join(row.extensions[:3])}, ... ({len(row.extensions)} exts)"
        elif not exts:
            exts = "(remote)"
        line = f"{status:<8} {row.id:<16} {exts:<30} [{row.backend}]"
        hints = []
        if row.missing:
            hints.append(f"missing: {', '.join(row.missing)}")
        if row.extra and any(item.startswith("module:") for item in row.missing):
            hints.append(f"pip install 'mdaddict[{row.extra}]'")
        if row.requires_network:
            hints.append("requires --allow-network")
        if hints:
            line += "  (" + "; ".join(hints) + ")"
        lines.append(line)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    # Redirected Windows streams otherwise use the legacy console code page.
    # Markdown/JSON pipes have a fixed UTF-8 contract, including without PYTHONUTF8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")
    parser = argparse.ArgumentParser(prog="mdaddict", description="Convert files to Markdown; remote sources require explicit opt-in")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    io_group = parser.add_argument_group("input and output")
    io_group.add_argument("path", nargs="?", help="Input file path, '-' for stdin, or URL/video ID with --kind")
    io_group.add_argument("--kind", choices=["file", "url", "youtube"], default="file")
    io_group.add_argument("--allow-network", action="store_true")
    io_group.add_argument("--out", type=Path, help="Optional persistent output/cache directory")
    io_group.add_argument("--output", type=Path, help="Optional Markdown export filename")
    io_group.add_argument("--json", action="store_true", help="Print the complete structured result")
    io_group.add_argument("--force", action="store_true", help="Ignore cached conversion")
    io_group.add_argument("--name", help="Display filename/reader hint for anonymous input")
    io_group.add_argument("--content-type", help="Optional MIME hint")

    cap_group = parser.add_argument_group("capabilities")
    cap_group.add_argument("--capabilities", action="store_true", help="Print the input catalog and installed feature availability as JSON")
    cap_group.add_argument("--capabilities-text", action="store_true", help="Print a human-readable summary of input capabilities and missing prerequisites")

    extract_group = parser.add_argument_group("extraction options")
    extract_group.add_argument("--encoding", default="auto")
    extract_group.add_argument("--ocr", choices=["auto", "off", "force"], default="auto")
    extract_group.add_argument("--pdf-backend", choices=["auto", "pdfium", "pymupdf"], default="auto",
                               dest="pdf_backend")
    extract_group.add_argument("--language", default="eng")
    extract_group.add_argument("--dpi", type=int, default=150)

    limit_group = parser.add_argument_group("limits")
    limit_group.add_argument("--max-pages", type=int)
    for name, default in {"max-mb": 25, "max-cells": 100_000, "workers": 3,
                          "timeout": 90, "max-archive-members": 200,
                          "max-archive-depth": 3, "max-expanded-mb": 500}.items():
        limit_group.add_argument("--" + name, type=int, default=default)

    args = parser.parse_args(argv)
    if args.capabilities or args.capabilities_text:
        rows = capabilities(allow_network=args.allow_network)
        if args.capabilities_text:
            sys.stdout.write(_format_capabilities(rows))
        else:
            print(json.dumps([asdict(row) for row in rows]))
        return 0
    if args.path is None:
        parser.error("path is required unless --capabilities or --capabilities-text is used")
    try:
        if args.kind == "file" and args.output is not None and args.output.resolve() == Path(args.path).resolve():
            raise ValueError("--output must not overwrite the input")
        options = ExtractOptions(**{name: getattr(args, name) for name in (
            "encoding", "ocr", "pdf_backend", "language", "max_pages", "max_mb", "max_cells",
            "workers", "dpi", "timeout", "max_archive_members", "max_archive_depth", "max_expanded_mb")})
        with redirect_stdout(sys.stderr):
            result = ingest(sys.stdin.buffer if args.path == "-" and args.kind == "file" else args.path, kind=args.kind, allow_network=args.allow_network,
                            options=options, out_dir=args.out, force=args.force, name=args.name, content_type=args.content_type)
        if args.output is not None:
            atomic_write(args.output, result.markdown)
        if args.json:
            print(json.dumps(asdict(result), ensure_ascii=False))
        else:
            sys.stdout.write(result.markdown)
        for warning in result.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        return 0
    except Exception as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
