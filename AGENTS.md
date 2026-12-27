# mdaddict

This repository owns the offline-first file-to-Markdown package, its public
Python API and CLI, native format adapters, and optional AI repair protocol.
Use `mdaddict` in all public-facing names and documentation.

Default backend selection must prioritize permissive dependencies suitable for
proprietary/commercial consumers without a separate paid dependency license.
The current PyMuPDF backend is under review against this requirement; do not
describe the current stack as having completed license clearance. Model-based
backend evaluation is deferred until the user asks for it. Reuse established
implementations. The user favors copying bounded, useful components where this
improves the package; vendor with documented provenance,
dependency closure, license/notice review, and a demonstrated benefit.
The copied OMML parser remains byte-identical to upstream; keep local validation
and compatibility handling in office_math.py. Markdownify uses its public API
through the optional `html` and `extended` extras, with Pandoc retained for
complex content.
Public pdf/all extras use PDFium and exclude PyMuPDF; `[pdf-pymupdf]` remains
an optional compatibility extra. `auto` prefers an installed
PDFium stack and falls back to PyMuPDF only when PDFium is absent; callers must
pass `pdf_backend="pymupdf"` explicitly when both stacks are installed. PDFium recovers complete ruled tables (including `rowspan`/`colspan`),
open-grid numeric tables, bounded display equations, and supported matrices via
the shared `pdf_geometry.py` (`pypdfium2` + `pypdf`) adapter with zero PyMuPDF
imports, and skips clearly decorative page rules, backgrounds, and border
frames; ambiguous tables, non-decorative vectors, unmapped glyphs, and math
notation retain unresolved holds. Public `render_page_png()` renders PDF pages
via PDFium. Do not replace relationship checks with cell-word presence.
Optional AI repair works on both PDFium and PyMuPDF paths without cross-importing
the other backend.

Keep the core standard-library-only. Import format dependencies lazily and keep
them in optional extras. No automatic downloads, provider selection from the
environment, or model calls without an explicitly supplied adapter. Preserve
supported formats, source spans, issue semantics, and schema compatibility.
When changing extras, license, or fallback backends, sync `README.md`,
`RELEASING.md`, and `docs/target-plan.md`.

Run `python -m build .` and `python -m twine check --strict dist/*` to validate
artifacts. `python tests/check_distribution.py --extra core` verifies an installed
wheel outside the checkout. Repeat for each extra; `all` requires Pandoc and
Tesseract. Use deterministic model doubles for tests; live calls require explicit
authorization. Passing structural tests does not establish source fidelity.

Leave changes unstaged and uncommitted unless the user explicitly requests
staging or committing. Do not publish to PyPI or dispatch the publishing workflow
without an explicit release request. Stop and report after three consecutive
failed verification attempts instead of repeating an unsuccessful approach.
