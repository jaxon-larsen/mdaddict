# mdaddict as a Standalone Library: High-Leverage Wins

> **Status:** Working roadmap (`d4154b2` and `ca87b72` committed and pushed; CI run `51904499672` green).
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

Write thin native code **only** for simple, well-specified JSON/XML container glue where a dependency drags in disproportionate bloat (`ipynb` JSON, `epub`/`rss`/`atom` XML over `defusedxml` + `markdownify`, OOXML fallback over already-required `lxml` + vendored `omml2latex.py`, ruled-table geometry directly over `pypdfium2`). Delegate binary/complex formats (`pdf`, `xls` via `xlrd`, `msg` via `olefile`, `xlsx` via `openpyxl`, `pptx` via `python-pptx`, OCR via Tesseract, legacy `.doc`/`.ppt` via LibreOffice, high-fidelity `.docx`/markup via Pandoc) to focused, permissive libraries or external tools.

---

## Completed Wins

| # | Win | What Landed |
|---|---|---|
| 1 | **Add MIT `LICENSE` and package metadata** | Added `LICENSE` (`Copyright (c) 2026 Jaxon Larsen`), set `project.license = "MIT"` and `license-files = ["LICENSE"]`, included `"/LICENSE"` in sdist (`d4154b2`). |
| 2 | **Relax exact `==` pins in `pyproject.toml`** | All optional dependencies use loose compatible ranges (`>=minor,<next_major` for `>=1.0`, `>=tested,<next_minor` for `0.x`); zero exact `==` pins remain (`d4154b2`). |
| 3 | **Remove host-app wording from library & README** | Removed `"the education API"`, `"the education worker"`, and `"AI/wiki ingestion"` from `README.md`; neutralized `"before assessed practice"` in `extract_offline.py` and `tests/test_format_parity.py` (keeping `asset_context_unresolved` code unchanged). |
| 4 | **Flip `pdf_backend="auto"` to permissive-first** | [`_resolve_pdf_backend()`](../src/mdaddict/extract_offline.py) now prefers `pdfium` when installed (falling back to `pymupdf` only when `pypdfium2` is absent, or via explicit `pdf_backend="pymupdf"`). Hardened [`pdfium_tables.py`](../src/mdaddict/pdfium_tables.py) using unrotated `page.get_bbox()` coordinates for shifted MediaBox/rotated pages and vertical column-band splitting for multi-column pages with ruled tables. Updated `test_format_parity.py` to select `pymupdf` explicitly for the legacy `.pdf` snapshot. |
| 5 | **Zero-binary fallback for `.docx`** | Added [`docx_fallback.py`](../src/mdaddict/docx_fallback.py) reusing `lxml`, `table_markdown`, `ImageEvidence`, and vendored `omml2latex.py` when Pandoc is absent (`d4154b2`). |
| 6 | **Uniform `MissingDependencyError`** | Converted remaining missing-tool/missing-extra `RuntimeError` sites to `MissingDependencyError` and removed `"or use the Docker image."` (`d4154b2`). |
| 7a | **CLI `--version` and grouped `--help`** | Added `--version` and grouped flags into `input and output`, `capabilities`, `extraction options`, and `limits` in [`cli.py`](../src/mdaddict/cli.py) (`d4154b2`). |
| 7b | **Minimal batch / directory CLI mode** | Multi-path and directory conversion with `--output-dir`, collision-safe relative `.md` outputs, `--quiet`, and `--summary`. |
| 8 | **Human-readable capabilities view** | Added `mdaddict --capabilities-text` with explicit `READY`/`OFFLINE`/`PROVIDER`/`MISSING` labels while keeping `--capabilities` JSON unchanged (`d4154b2`). |
| 9a | **Skip cache fingerprinting when `out_dir` is `None`** | [`_run_extraction()`](../src/mdaddict/extract.py) skips `dependency_versions()`, `legacy_tool`, `ocr_data_identity()`, and `implementation_identity()` for uncached calls while keeping language validation active (`d4154b2`). |
| 10 | **Clean output mode & optional asset export** | Added `clean_markdown()` (plus `to_markdown(..., clean=True)` and CLI `--clean`) to strip `mdaddict` provenance comments non-destructively, and optional `export_assets_dir` / `--export-assets DIR` to save extracted assets and rewrite `asset:` links without putting bitmaps in `.cache/`. |
| 11 | **Permissive ruled-table recovery on PDFium** | Added [`pdfium_tables.py`](../src/mdaddict/pdfium_tables.py) reusing `pypdfium2` paths/loose charboxes and shared `pdf_tables.render_grid_markdown()` with zero new deps (`ca87b72`). |
| 12 | **Reduce noisy `pdf_layout_unresolved` holds on PDFium** | Classifies wide horizontal divider rules, large solid fills, header/footer bars, behind-table fills, and outer page borders as decorative while keeping holds on short fraction bars, blank boxes, `re B` non-decorative boxes, curves, diagonals, Form XObjects, and shadings (`ca87b72`). |
| 13 | **Enable optional `ai_provider` on PDFium** | Added `VisionExtractor._pdf_pdfium()` in [`extract_vision.py`](../src/mdaddict/extract_vision.py) with zero `pymupdf` imports (`ca87b72`); upgraded to region-level crops via `render_region_pdfium()`. |
| 14 | **Remove `markitdown==0.1.9` and its transitive tree** | Replaced private MarkItDown converter imports with [`extended_readers.py`](../src/mdaddict/extended_readers.py); eliminated `markitdown`, `magika`, `onnxruntime`, `pandas`, `numpy`, `protobuf`, `flatbuffers`, `requests`, and `certifi` from `[extended]`/`[all]` (`d4154b2`). |
| 16 | **Unified PDFium + `pypdf` geometry/math pipeline** | Added [`pdf_geometry.py`](../src/mdaddict/pdf_geometry.py) (CTM-scaled font sizes, Form XObject recursion, `pypdf` `/Differences` + embedded Type1 `/FontFile` encoding maps, stencil bitmap checks, `render_region_pdfium()`), public `render_page_png()`, single-pass `PdfReader` parsing shared with `pdf_forms.py`, and glyph-owned composition in [`pdf_pdfium.py`](../src/mdaddict/pdf_pdfium.py). Reached **`45/54` exact automatic content parity** with PyMuPDF on the 29-page corpus (`math` 15/21, `matrix` 2/2, `table` 3/4, `coverage` 6/6, `order` 3/4, `text` 16/17; `50` total passes incl. `quarantine` 5/6 vs. PyMuPDF `51`). |

---

## Remaining Helpful Work

| # | Win | Gate / Scope |
|---|---|---|
| — | **Public-only reproducible benchmark** | Small public fixture script comparing `mdaddict` (PDFium & PyMuPDF) vs. MarkItDown / Pandoc / Docling / Xberg without private textbook inputs. |

---

## Explicitly Deferred or Dropped

- **#9b Lighter `ingestion.py` acquisition metadata (Dropped):** Network I/O dominates remote calls, and `test_youtube_keeps_caption_times_and_holds_visuals` expects `acquisition_identity["implementation"]`.
- **Removing `ExtractOptions.model_id` / `region="us-east-1"` (Deferred):** Breaking dataclass change with zero runtime cost; wait for a planned breaking release.
- **#15 Refactoring `fidelity_geometry.py` / `native_math.py` (Deferred):** Already isolated to optional `[pdf-pymupdf]`; keep frozen.
- **RAG chunking helper (Dropped):** Downstream frameworks own chunking, and callers can slice `result.markdown[b.start:b.end]` directly from `result.blocks`.
- **Plugin / entry-point system (Deferred):** Wait for concrete downstream demand before expanding discovery/security surface.
- **Optional `mammoth` `.docx` fallback (Deferred):** Native `lxml` + `omml2latex` fallback handles `.docx` (including OMML math) with zero new deps; revisit only if real Word files fail on it.

---

## Explicit Non-Goals

- Do **not** add PyTorch, Docling, Marker, or MinerU to core or `[all]`.
- Do **not** add AGPL (`PyMuPDF`), GPL (`pillow-heif`), or revenue-capped dependencies to core or `[all]`.
- Do **not** enable implicit network fetches, env-var AI provider selection, or silent model downloads.
- Do **not** hide extraction uncertainty by silently guessing table spans, equations, or OCR output.
