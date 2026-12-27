"""Standalone conversion and explicit acquisition command."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import asdict
import json
from pathlib import Path
import sys

from . import __version__
from .capabilities import CATALOG_REVISION, LOCAL_TYPES, Capability, capabilities
from .extract import extract
from .ingestion import ingest
from .strategy import ExtractOptions, atomic_write, clean_markdown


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


def _collect_batch_inputs(raw_paths: list[str]) -> tuple[list[tuple[Path, Path]], int]:
    """Return (source, relative_target) pairs and skipped unsupported-file count."""
    inputs: list[tuple[Path, Path]] = []
    skipped = 0
    for raw in raw_paths:
        target = Path(raw)
        if target.is_dir():
            root = target.resolve()
            for item in sorted(p for p in root.rglob("*") if p.is_file()):
                if item.suffix.lower() in LOCAL_TYPES:
                    inputs.append((item, item.relative_to(root)))
                else:
                    skipped += 1
        elif target.is_file():
            inputs.append((target.resolve(), Path(target.name)))
        else:
            raise FileNotFoundError(f"Input path not found: {target}")
    return inputs, skipped


def _run_batch(args, options: ExtractOptions) -> int:
    if args.kind != "file":
        raise ValueError("Batch mode only supports local files and directories (--kind file)")
    if args.output_dir is None:
        raise ValueError("Batch/directory mode requires --output-dir DIR")
    if args.json:
        raise ValueError("--json cannot be combined with batch/directory mode")
    if args.output is not None:
        raise ValueError("--output cannot be combined with batch/directory mode; use --output-dir DIR")
    if "-" in args.paths:
        raise ValueError("stdin '-' cannot be used with --output-dir")
    inputs, skipped = _collect_batch_inputs(args.paths)
    out_root = args.output_dir.resolve()
    claimed: set[Path] = set()
    converted = failed = 0
    for source, rel in inputs:
        dest = (out_root / rel).with_suffix(".md")
        if dest in claimed:
            dest = out_root / rel.with_name(rel.name + ".md")
        counter = 2
        while dest in claimed:
            dest = out_root / rel.with_name(f"{rel.name}-{counter}.md")
            counter += 1
        claimed.add(dest)
        try:
            if dest.resolve() == source.resolve():
                raise ValueError("Output path must not overwrite the input")
            with redirect_stdout(sys.stderr):
                result = extract(
                    source, options=options, out_dir=args.out, force=args.force,
                    export_assets_dir=args.export_assets, asset_link_base=dest.parent,
                )
            markdown = clean_markdown(result.markdown) if args.clean else result.markdown
            atomic_write(dest, markdown)
            converted += 1
            if not args.quiet:
                for warning in result.warnings:
                    print(f"warning: {source}: {warning}", file=sys.stderr)
                print(f"ok: {source} -> {dest}", file=sys.stderr)
        except Exception as error:
            failed += 1
            print(f"error: {source}: {type(error).__name__}: {error}", file=sys.stderr)
    if args.summary:
        print(f"converted={converted} failed={failed} skipped={skipped}", file=sys.stderr)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    # Redirected Windows streams otherwise use the legacy console code page.
    # Markdown/JSON pipes have a fixed UTF-8 contract, including without PYTHONUTF8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")
    parser = argparse.ArgumentParser(prog="mdaddict", description="Convert files to Markdown; remote sources require explicit opt-in")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    io_group = parser.add_argument_group("input and output")
    io_group.add_argument("paths", nargs="*", metavar="path", help="Input file(s)/directory, '-' for stdin, or URL/video ID with --kind")
    io_group.add_argument("--kind", choices=["file", "url", "youtube"], default="file")
    io_group.add_argument("--allow-network", action="store_true")
    io_group.add_argument("--out", type=Path, help="Optional persistent output/cache directory")
    io_group.add_argument("--output", type=Path, help="Optional Markdown export filename (single input)")
    io_group.add_argument("--output-dir", type=Path, help="Output directory for batch/directory conversion")
    io_group.add_argument("--export-assets", type=Path, help="Export extracted visual occurrences to DIR and rewrite asset: links")
    io_group.add_argument("--clean", action="store_true", help="Strip mdaddict provenance comments from Markdown output")
    io_group.add_argument("--json", action="store_true", help="Print the complete structured result")
    io_group.add_argument("--quiet", action="store_true", help="Suppress warnings and per-file progress on stderr")
    io_group.add_argument("--summary", action="store_true", help="Print converted/failed/skipped counts after batch conversion")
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
    if not args.paths:
        parser.error("path is required unless --capabilities or --capabilities-text is used")
    try:
        if args.json and args.clean:
            raise ValueError("--clean cannot be combined with --json because block offsets reference uncleaned Markdown")
        if args.kind != "file" and args.export_assets is not None:
            raise ValueError("--export-assets is only supported for local file inputs (--kind file)")
        options = ExtractOptions(**{name: getattr(args, name) for name in (
            "encoding", "ocr", "pdf_backend", "language", "max_pages", "max_mb", "max_cells",
            "workers", "dpi", "timeout", "max_archive_members", "max_archive_depth", "max_expanded_mb")})
        is_batch = args.output_dir is not None or len(args.paths) > 1 or (
            args.kind == "file" and args.paths[0] != "-" and Path(args.paths[0]).is_dir()
        )
        if is_batch:
            return _run_batch(args, options)
        single = args.paths[0]
        if args.kind == "file" and args.output is not None and single != "-" and args.output.resolve() == Path(single).resolve():
            raise ValueError("--output must not overwrite the input")
        link_base = args.output.parent if args.output is not None else None
        with redirect_stdout(sys.stderr):
            if args.kind == "file":
                result = extract(
                    sys.stdin.buffer if single == "-" else single,
                    options=options, out_dir=args.out, force=args.force,
                    name=args.name, content_type=args.content_type,
                    export_assets_dir=args.export_assets, asset_link_base=link_base,
                )
            else:
                result = ingest(single, kind=args.kind, allow_network=args.allow_network,
                                options=options, out_dir=args.out, force=args.force,
                                name=args.name, content_type=args.content_type)
        markdown = clean_markdown(result.markdown) if args.clean else result.markdown
        if args.output is not None:
            atomic_write(args.output, markdown)
        if args.json:
            print(json.dumps(asdict(result), ensure_ascii=False))
        else:
            sys.stdout.write(markdown)
        if not args.quiet:
            for warning in result.warnings:
                print(f"warning: {warning}", file=sys.stderr)
        return 0
    except Exception as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
