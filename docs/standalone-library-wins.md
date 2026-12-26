# mdaddict as a Standalone Library: High-Leverage Wins

> **Status:** Working roadmap (updated after Tier 1–3 quick wins landed unstaged).
> **Scope:** Turning `mdaddict` into a clean, widely adoptable standalone Python library aimed at *"the best Markdown converter that simply works"*—without sacrificing its offline-first, provenance-backed core.

## Positioning

`mdaddict` does not need to out-ecosystem MarkItDown or out-GPU Docling/Marker/MinerU. Its defensible wedge is:

> **Offline-first, permissive-by-default file-to-Markdown conversion with exact source locations, honest uncertainty, and zero hidden AI or network calls.**

### What "permissive-by-default" means

When a developer runs `pip install mdaddict` or `pip install "mdaddict[all]"`, every Python dependency pulled in should carry a **permissive license** (MIT, Apache-2.0, BSD-2/3, ISC, PSF-2.0) that allows proprietary, closed-source, and SaaS commercial use without open-sourcing the app or buying a separate vendor license.

Copyleft or capped licenses stay out of the default install:
- **Strong network copyleft (AGPL v3):** `PyMuPDF` / `PyMuPDF4LLM` require either open-sourcing a SaaS backend or buying an Artifex commercial license. Keep strictly behind `[pdf-pymupdf]`.
- **Strong copyleft bundled in wheels (GPL v2+):** `pillow-heif` binary wheels bundle `x265` (GPL v2). Keep strictly behind `[heif]`.
- **Weight / revenue-capped licenses (Open RAIL-M, custom Apache variants):** `Marker` weights and `MinerU` impose revenue/MAU/attribution thresholds. Never pull into defaults.
- **External CLI binaries (GPL v2+):** `Pandoc` (and system tools like `Tesseract`, `LibreOffice`, `ffmpeg`) are invoked as separate subprocesses rather than linked Python libraries, so most proprietary apps can use them without infecting app code—but they remain optional system prerequisites, not default pip deps.

### Native vs. library principle

Write thin native code **only** for simple, well-specified JSON/XML container glue where a dependency drags in disproportionate bloat (`ipynb` JSON, `epub`/`rss`/`atom` XML over `defusedxml` + `markdownify`, OOXML fallback over already-required `lxml` + vendored `omml2latex.py`). Delegate binary/complex formats (`pdf`, `xls` via `xlrd`, `msg` via `olefile`, `xlsx` via `openpyxl`, `pptx` via `python-pptx`, OCR via Tesseract, legacy `.doc`/`.ppt` via LibreOffice, high-fidelity `.docx`/markup via Pandoc) to focused, permissive libraries or external tools.

---

## Completed Wins (Unstaged)

| # | Win | What Landed |
|---|---|---|
| 1 | **Add MIT `LICENSE` and package metadata** | Added `LICENSE` (`Copyright (c) 2026 Jaxon Larsen`), set `project.license = "MIT"` and `license-files = ["LICENSE"]`, included `"/LICENSE"` in sdist (`pyproject.toml`). |
| 2 | **Relax exact `==` pins in `pyproject.toml`** | All optional dependencies now use loose compatible ranges (`>=minor,<next_major` for `>=1.0`, `>=tested,<next_minor` for `0.x`); zero exact `==` pins remain after removing `markitdown`. |
| 5 | **Zero-binary fallback for `.docx`** | Added [`docx_fallback.py`](../src/mdaddict/docx_fallback.py) reusing `lxml`, `table_markdown`, `ImageEvidence`, and vendored `omml2latex.py` when Pandoc is absent. Preserves exact paragraph/table spans, image crops, footnotes/endnotes, headings, lists, bold/italic/strike, safe links, tables, and OMML math; records `docx_pandoc_unavailable` (`review`). |
| 6 | **Uniform `MissingDependencyError`** | Converted remaining missing-tool/missing-extra `RuntimeError` sites (`docx_native.py`, `extract_offline.py`, `media.py`, `acquisition.py`) to `MissingDependencyError` and removed `"or use the Docker image."`. |
| 7a | **CLI `--version` and grouped `--help`** | Added `--version` and grouped flags into `input and output`, `capabilities`, `extraction options`, and `limits` in [`cli.py`](../src/mdaddict/cli.py). |
| 8 | **Human-readable capabilities view** | Added `mdaddict --capabilities-text` while keeping `mdaddict --capabilities` JSON unchanged. |
| 9a | **Skip cache fingerprinting when `out_dir` is `None`** | [`_run_extraction()`](../src/mdaddict/extract.py) skips `dependency_versions()`, `legacy_tool`, `ocr_data_identity()`, and `implementation_identity()` for uncached calls (while keeping `engine`/`strategy`/`suffix`/`options` metadata). Full invalidation stays active whenever `out_dir` is passed. |
| 14 | **Remove `markitdown==0.1.9` and its transitive tree** | Replaced private MarkItDown converter imports with [`extended_readers.py`](../src/mdaddict/extended_readers.py): stdlib `json` (`.ipynb`, now core with zero extras), `xlrd` (`.xls`, drops `pandas`/`numpy` and `Pandas4Warning`), `zipfile`/`defusedxml`/`markdownify` (`.epub`, `.rss`/`.atom`), `olefile`/`charset-normalizer` (`.msg` with Windows codepage/CP1252/`iso2022_jp_ext` support), and `bs4`/`markdownify` (Wikipedia/Bing snapshots). Eliminates `markitdown`, `magika`, `onnxruntime`, `pandas`, `numpy`, `protobuf`, `flatbuffers`, `requests`, and `certifi` from `[extended]`/`[all]`. |
| 11 | **Permissive ruled-table recovery on PDFium** | Added [`pdfium_tables.py`](../src/mdaddict/pdfium_tables.py) reusing `pypdfium2` paths/loose charboxes and shared `pdf_tables.render_grid_markdown()`. Zero new deps. Recovers `table-controls.pdf` page 1 (GFM pipe table, empty cell, zero, repeated rows) and page 3 (`colspan`/`rowspan` HTML table) with zero false tables on pages 4–5; holds ambiguous grids as `pdf_table_structure_unresolved`. |
| 12 | **Reduce noisy `pdf_layout_unresolved` holds on PDFium** | Classifies wide horizontal divider rules (`>= 60%` width), large solid background fills / header-footer bars / behind-table zebra fills, and outer page borders (`>= 80%` W & H) as decorative while keeping strict holds on short fraction bars, blank boxes, curves, diagonals, Form XObjects, and shadings. |
| 13 | **Enable optional `ai_provider` on PDFium** | Added `VisionExtractor._pdf_pdfium()` in [`extract_vision.py`](../src/mdaddict/extract_vision.py) reusing `pdfium_tables` and `_render_png()` with zero `pymupdf` imports; honors `max_ai_pages`, `max_ai_requests` (including `0`), `VisionRunner` caching, and `ai_transcription_review`. |

---

## Remaining High-Leverage Wins

### Tier 1 — Adoption & Defaults

| # | Win | Current Friction | Change |
|---|---|---|---|
| 3 | **Remove remaining host-app leakage** | `"before assessed practice"` is asserted by `tests/test_format_parity.py`; `ExtractOptions` carries unused `model_id`/`region="us-east-1"`; `README.md` / `docs/` still mention *"the education app"* and backlog IDs. | Coordinate wording update in `extract_offline.py` + `tests/test_format_parity.py`; deprecate unused Bedrock-era `ExtractOptions` fields; rewrite `README.md` for standalone users first. |
| 4 | **Flip `pdf_backend="auto"` to permissive-first** | `ExtractOptions.pdf_backend="auto"` currently prefers AGPL PyMuPDF if both extras are installed during transition. | Make `"auto"` prefer `pdfium` (requiring explicit `pdf_backend="pymupdf"` to opt into AGPL) only after qualifying `pdfium_tables` on real multi-page PDFs (including rotated pages, non-zero MediaBox origins, dense tables, and multi-column layouts) and updating the legacy `test_format_parity.py` baseline. |

### Tier 2 — CLI & Output Polish

| # | Win | Current Friction | Change |
|---|---|---|---|
| 7b | **Batch / directory CLI mode** | `cli.py` converts one input at a time. | Accept multiple paths or directories with `--output-dir` and a concise `--summary` / `--quiet` mode. |
| 9b | **Lighter remote-acquisition metadata** | `ingestion.py` still computes `acquisition_identity` (`dependency_versions()` + `implementation_identity()`) without `out_dir` (asserted by `test_youtube_keeps_caption_times_and_holds_visuals`). | Decide whether uncached remote calls actually need full implementation hashes. |
| 10 | **Reader-friendly output & asset export** | Provenance comments (`<!-- frame: 1 -->`, `<!-- fig: ... -->`) and `asset:ast_...` links appear without exported files. | Add opt-in clean rendering (strip provenance comments) and optional `export_assets_dir` to write referenced images to disk. |

### Tier 3 — Default PDF Gap

| # | Win | Current Friction | Change |
|---|---|---|---|
| 15 | **Isolate bespoke PyMuPDF geometry/math heuristics** | `fidelity_geometry.py` (994 LOC) and `native_math.py` (448 LOC) are heavy, PyMuPDF-coupled, and showed run-to-run variance on the 24-page probe. | Freeze new bespoke rule classes; keep isolated to `[pdf-pymupdf]` and add determinism checks on long multi-page PDFs. |

### Tier 4 — Ecosystem Polish (Later)

- Lightweight RAG chunking helper over `result.blocks` (stdlib-only).
- Plugin/hook registration (`register_reader(suffix, fn)` or entry points).
- Public, reproducible benchmark comparing permissive default vs PyMuPDF vs MarkItDown / Xberg / Docling / Pandoc on a public-only corpus.
- Docs quick-start recipes (one-liner, bytes/streams/stdin, offline OCR setup, custom AI provider, proprietary-licensing FAQ).

---

## Explicit Non-Goals

- Do **not** add PyTorch, Docling, Marker, or MinerU to core or `[all]`.
- Do **not** add AGPL (`PyMuPDF`), GPL (`pillow-heif`), or revenue-capped dependencies to core or `[all]`.
- Do **not** enable implicit network fetches, env-var AI provider selection, or silent model downloads.
- Do **not** hide extraction uncertainty by silently guessing table spans, equations, or OCR output.

---

## Remaining Open Decisions

1. **PDFium table path:** Qualify optional `pdfplumber` `find_tables()` first, or a smaller PDFium-only ruled-grid extractor?
2. **Asset links / comments default:** Keep provenance comments and `asset:` links on by default with an opt-in clean mode, or separate `extract()` (full provenance) from `to_markdown()` (clean reader output)?
3. **DOCX fallback maturity:** Keep the zero-dependency `lxml` + `omml2latex` fallback as-is, or also evaluate optional `mammoth` on broader real-world Word files (nested lists, complex styling)?
