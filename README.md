# mdaddict

Offline-first conversion of local files into Markdown, with optional source
locations, extraction issues, and explicitly enabled developer-supplied AI.

This is an unreleased working package licensed under the [MIT License](LICENSE).
PyPI publication and optional dependency-license review remain pending.

The direction is broad input coverage plus strong fidelity, provenance, and
honest uncertainty reporting for downstream AI and documentation ingestion.
Main input families have routes, though acceptance coverage remains incomplete
for some optional formats. See the
[coverage gaps and acceptance bar](docs/target-plan.md#input-coverage-and-parity).

## Install from source

```console
git clone https://github.com/jaxon-larsen/mdaddict.git
cd mdaddict
python -m pip install .
python -m pip install '.[all]'
```

The base install uses only the Python standard library. The optional `all` extra
includes the selected local readers and subtitle parser. Pandoc,
LibreOffice, Tesseract and ffmpeg remain separately installed tools. Online
caption retrieval uses a separate `online` extra; media transcription requires
an explicit developer-supplied audio provider.

## Python and command-line API

```python
from mdaddict import to_markdown, extract

markdown = to_markdown("notes.md")
result = extract("document.pdf")
print(result.markdown)
print(result.issues)
```

The base package has no runtime dependencies. Install `mdaddict[pdf]`,
`mdaddict[pdf-pymupdf]`, `mdaddict[office]`, `mdaddict[images]`,
`mdaddict[html]`, or `mdaddict[all]` for additional formats. Default PDF
conversion uses permissive pypdfium2 (+ pypdf for forms). Optional
`pdf-pymupdf` keeps the PyMuPDF4LLM stack for hard layout/math cases
(`ExtractOptions(pdf_backend="pymupdf")` or `--pdf-backend pymupdf`). Ordinary
HTML uses optional Markdownify. Native PowerPoint equations use a bounded,
vendored, standard-library-only OMML parser.
Pandoc is a separate optional requirement for highest-fidelity DOCX conversion,
complex HTML (math, merged/nested tables and certain code cases), and
unsupported PowerPoint equation structures. When Pandoc is absent, DOCX falls
back to a native OOXML reader (`offline:docx-native`) using `lxml` and the
vendored OMML parser, recording a `docx_pandoc_unavailable` review notice.
Existing installations with Pandoc can still convert HTML without the HTML extra.
Tesseract and language data are separate requirements for offline OCR.
On Fedora, install the CLI and English data with
`sudo dnf install tesseract tesseract-langpack-eng tesseract-osd`.
Check `tesseract --version` and `tesseract --list-langs`; `eng` must be listed
for the default language. A user-local installation also works when its executable
is on PATH. For language data outside the executable's compiled default, set
`TESSDATA_PREFIX` to the directory containing the `.traineddata` files. The Python
`all` extra does not install system tools or language data.
OCR defaults to `auto`; `ExtractOptions(ocr="off")` retains current unresolved
markers instead of performing OCR. Nothing downloads tools or models.

`[all]` includes the permissive PDF stack and excludes `[pdf-pymupdf]` and `[heif]`. Install
`mdaddict[all,pdf-pymupdf]` only when explicitly opting into that optional stack.
`pdf_backend="auto"` prefers PDFium when installed and falls back to PyMuPDF
only when PDFium is absent. Pass `pdf_backend="pymupdf"` (or
`--pdf-backend pymupdf`) to opt into the optional PyMuPDF stack when both are
installed.

`mdaddict FILE` prints Markdown. `--out DIR` enables persistent output/cache,
`--output FILE` exports a Markdown copy, `--export-assets DIR` writes extracted
visual occurrences and rewrites `asset:` links (without placing bitmaps inside
`.cache/`), `--clean` strips `mdaddict` provenance comments (incompatible with
`--json` so block offsets remain accurate), and `--json` prints the structured
result. Pass multiple files or a directory with `--output-dir DIR` for batch
conversion, optionally adding `--quiet` and `--summary`. Without an output
directory there are no persistent conversion files.
Temporary processing files may still be used by format adapters.

The Python API ignores provider-selection environment variables. Pass an
`ai_provider` explicitly to enable the shared repair workflow. Source content
is untrusted data, and extraction success does not certify fidelity.

`to_markdown()` and `extract()` both accept `options`, `ai_provider`, `out_dir`,
`force`, `export_assets_dir`, and `asset_link_base` keyword arguments;
`to_markdown(..., clean=True)` and `clean_markdown()` strip `mdaddict`
provenance comments without removing user HTML comments. `out_dir` enables the
validated Markdown/JSON cache; `force=True` bypasses its reads (and passing
`export_assets_dir` bypasses cache reads so assets can be exported while
keeping `.cache/` pure). Existing cache implementations are
fingerprinted, so moving/updating the package invalidates old cache entries.
Retained schema-1.0 extraction records still load through `load_extract()`.
The result is serializable with `dataclasses.asdict()`. Its blocks reference
zero-based Unicode code-point offsets with exclusive ends in `result.markdown`.
Diagnostics are advisory evidence about extraction, not application approval or
publication decisions. Temporary native conversion files never modify inputs.

## Broader inputs and explicit acquisition

```python
from mdaddict import capabilities, ingest

catalog = capabilities()  # dependency/provider/network availability; no fetches
archive = ingest("sources.zip")
captions = ingest("captions.vtt")  # requires mdaddict[captions]
snapshot = ingest("https://example.com/document.pdf", kind="url", allow_network=True,
                  out_dir="conversion-output")
video_captions = ingest("YOUTUBE_VIDEO_ID", kind="youtube", allow_network=True)
```

`extended` installs small permissive readers (`xlrd`, `olefile`,
`charset-normalizer`, `defusedxml`, and `markdownify`) for XLS, EPUB, MSG,
RSS/Atom, and selected Wikipedia/Bing HTML snapshots, without MarkItDown,
`pandas`, or ML runtime dependencies. Jupyter notebooks (`.ipynb`) use the
standard library directly.
Mail and bounded ZIP traversal use the standard library. DOC/PPT use a local
LibreOffice bridge; additional document readers use Pandoc (3.10 is the tested
version; older versions may lack readers). `heif` adds the HEIC/HEIF codec as an
explicit opt-in: the upstream binary wheels bundle GPLv2 components. It is
excluded from `all` pending a suitable decoder-build/license decision. See the
[upstream bundled-library notice](https://github.com/bigcat88/pillow_heif/blob/master/LICENSES_bundled.txt).

`images` uses Pillow's local raster decoders, including AVIF, WebP, TIFF, animated
PNG and GIF, JPEG 2000, and PSD. The `svg` and `jxl` extras add static SVG and
JPEG XL. SVG renders locally with external resources disabled. Camera RAW and
formats that require a separate renderer can be exported to PNG, JPEG, or PDF first.

`mdaddict --capabilities` prints the versioned extension/MIME catalog and current
prerequisites as JSON; `--capabilities-text` prints a human-readable summary
using `READY`, `OFFLINE`, `PROVIDER`, and `MISSING`. `ready` means configured
prerequisites were found; each row's `verification` field separately records
acceptance status. It does not certify content fidelity or guarantee that a
particular codec/provider can read an input.
Pass `options=ExtractOptions(...)` to inspect the intended configuration. Forced
OCR requires Tesseract for PDF and Office readers as well as standalone images.
`mdaddict URL --kind url --allow-network` and `--kind youtube` explicitly enable
acquisition. No remote fetching occurs for ordinary file conversion.

Remote source snapshots retain origin, final URL, digest and exact downloaded
bytes. Without `out_dir`, bytes are base64 metadata; with it, bytes live under
`.sources/`. YouTube evidence is the structured caption response, not the video
or original caption XML. Existing captions keep supplied timestamps and language
metadata; unavailable captions raise an error. Video visuals remain unresolved.
Remote sources are fetched afresh; their local conversion caches remain bound
to bytes and settings, and origin metadata is isolated from file caches.

For audio, supply an adapter with `modalities = {"audio"}`. Its `AIRequest.media`
contains `MediaAttachment` bytes/MIME/name, and it returns `AIResponse` with
optional `TranscriptSegment(text, start_seconds, end_seconds)` records. Existing
image adapters default to `vision`. Video uses ffmpeg to extract one bounded
mono, 16 kHz, signed 16-bit PCM WAV audio track and marks the attachment with
`normalized_pcm=True` so providers that accept this waveform can reuse it. The
request carries audio only and timestamps come from the adapter. The adapter owns its model transport timeout;
transcription is one request without automatic retries. A zero request budget
forbids a fresh media transcription. Speech remains subject to source review.

`ExtractOptions(max_archive_members=200, max_archive_depth=3,
max_expanded_mb=500)` bounds shared recursive ZIP/mail traversal. Member names
never become extraction paths. The manifest records hashes, original paths,
individual outcomes and child locators; unsupported members remain partial
results. Delegated documents use whole-document locators. Notebook outputs,
MSG attachments, EPUB visuals and legacy-layout limitations remain explicit
issues. `metadata["ingestion"]` provides the common versioned result summary;
schema 1.0, Markdown spans and existing local APIs remain compatible.

See the [implementation and acceptance receipt](docs/v1-implementation-2026-10-27.md)
for verified families and remaining deployment/quality work.

## Reproduce package verification

Install the development tools (`build`, `twine`, `pytest`), then run:

```console
python tools/verify_distribution.py --profiles core --out out/verification-core
```

The verifier freezes source and tests, builds one wheel/sdist pair, checks
metadata and tests the installed wheel outside the checkout. It retains logs,
artifact SHA-256 values and an input fingerprint in `manifest.json`, and refuses
to overwrite an existing evidence directory. Select a fresh `--out` for each run.
For the complete optional-dependency matrix, use
`--profiles core pdf pdf-pymupdf office images html extended captions heif svg jxl online all`.
The `all` check requires Pandoc and Tesseract on PATH. The `heif` check is an
explicit codec opt-in; it does not add HEIF to the default `all` dependencies.
CI uses the same command and uploads the receipts. These checks use authored
fixtures and deterministic providers; they make no live model/caption calls.

## Optional AI adapter

Implement `AIProvider` using any API client, local model, or other mechanism:

```python
from mdaddict import AIRequest, AIResponse, ExtractOptions, extract

class MyProvider:
    name = "my-adapter"
    model_id = "my-model"
    settings = {"temperature": 0}
    cache_identity = {"adapter_revision": "1", "model_revision": "my-model-v1"}

    def call(self, request: AIRequest) -> AIResponse:
        # Your implementation sends request.images, request.system,
        # request.prompt and request.max_tokens to the selected model.
        text, input_tokens, output_tokens = call_my_model(request)
        return AIResponse(text, input_tokens=input_tokens, output_tokens=output_tokens)

result = extract("document.pdf", ai_provider=MyProvider(),
                 options=ExtractOptions(max_ai_requests=4))
```

`call_my_model` above is developer-supplied. The adapter owns credentials,
transport timeouts and vendor-specific response decoding. Identity/settings
must be JSON-serializable, contain no secrets, and distinguish any configuration
or implementation change that could change responses. They are retained in
metadata/cache records. `AIResponse.finish_reason` must be `"complete"` for an
accepted response (the default); truncated/blocked responses must use another
value or raise `ProviderError`. Usage counters must be nonnegative integers.
Transport failures can raise `ProviderError(transient=True, retry_after=...)`;
configuration failures use `configuration=True` and propagate to the caller.

mdaddict manages region selection, transcription/verification, retry/request
budgets, response caches, and patch validation. It supplies untrusted source
evidence to the adapter; accepted repairs still retain source-review status.
`max_ai_requests=0` permits compatible cache replay but no new provider calls.
The standalone CLI uses offline conversion. AI adapters are supplied explicitly
through the Python API.

## Direction

The finished-package plan—permissive default PDF, delegated parsers, fidelity
for downstream AI use, and **no LLM dependency** for default conversion—is in
[docs/target-plan.md](docs/target-plan.md).

The [v1 formulation](docs/v1-formulation-2026-10-27.md) plans broad delegated
format support and explicit URL/media acquisition while retaining offline defaults.
These additional integrations are planned; the supported formats below describe
the current implementation.

The [website pipeline evaluation](docs/website-pipeline-2026-10-26.md) measures
native conversion, optional local formula proposals, caching, and API job behavior.
The model path remains experimental and retains source-review holds.
The [matched converter comparison](docs/converter-head-to-head-2026-10-26.md)
adds MarkItDown and Unstructured on identical PDF inputs.

## Supported formats and limits

Core routes include PDF, PPTX, DOCX, local HTML, text/Markdown, CSV/TSV, XLSX,
XLSM, and supported raster images. Output uses GitHub-flavored Markdown,
LaTeX math, fenced code, and HTML for tables where required. Diagnostics describe
actual source locations and Unicode offsets, not guessed semantic confidence.
New output dialects remain deferred; optional visual-occurrence export is
available via `export_assets_dir` / `--export-assets`. Default `[pdf]` uses
pypdfium2 and pypdf; optional `[pdf-pymupdf]` keeps PyMuPDF for hard cases.
Optional AI repair requires an explicit developer-supplied adapter and is not
part of the default conversion path.

XLSM uses the same read-only openpyxl route as XLSX. It preserves formulas as
expressions and omits macros. Pandoc converts reStructuredText (`.rst`) when it
is available. The core keeps readable source text with a warning when Pandoc is
absent. Ordinary HTML retains safe `language-*` labels on fenced code. For
OpenDocument spreadsheets (`.ods`), export to XLSX or CSV first.

PDFium recovers complete ruled tables (GFM pipe tables and HTML
`rowspan`/`colspan` when merged, via `pdfium_tables.py`), open-grid numeric
tables, bounded display equations, and supported 2×2/extensible matrices via
the shared `pdf_geometry.py` adapter (`pypdfium2` + `pypdf` font `/Differences`
maps, zero PyMuPDF imports), and skips clearly decorative vectors (wide
horizontal rules, large solid background fills, and outer page borders).
`render_page_png(source, page_index, dpi=120)` exposes PDFium page rendering
as a public API. Ambiguous/L-shaped tables, non-decorative vectors, nested PDF
objects, unmapped glyphs, mathematical notation, and failed object inspection
retain source-linked unresolved holds. Text-only extraction does not prove
row/column or formula relationships, and these checks are not a complete
ambiguity detector. OCR rendering is capped at a 2,400-pixel longest side.

The optional PyMuPDF path preserves proven ruled-table row/column spans as HTML
`rowspan`/`colspan`; ordinary rectangular tables remain GFM pipe tables. It reuses
the existing native cell API and requires a complete, nonoverlapping grid.
Ambiguous geometry or table mapping retains the original Markdown with a scoped
`pdf_table_structure_unresolved` hold. External merged headers and borderless
table discovery remain outside this correction. `pdf_backend="auto"` prefers
permissive PDFium when installed and falls back to PyMuPDF only when PDFium is
absent; explicit `pdf_backend="pymupdf"` opts into PyMuPDF. Implementation revision `mdaddict-10` prevents old
conversion caches from hiding the correction; retained source versions stay immutable.

Optional AI repair works on both `[pdf]` (PDFium) and `[pdf-pymupdf]`
(PyMuPDF) without importing the other backend. Omit `ai_provider` for offline
conversion. AI adapters for other supported formats retain their existing
behavior.

The copied Office-math component is attributed in the shipped
[third-party notice](src/mdaddict/_vendor/NOTICE), with its full Apache 2.0
license and [release hashes](src/mdaddict/_vendor/README.md). Its integration
retains source locations, equation diagnostics and unresolved-content handling.
`mdaddict` itself is MIT-licensed (see [LICENSE](LICENSE)).

## Visual occurrences

`AssetRecord` identifies an individual visual occurrence by source locator,
normalized visible bounds `(left, top, right, bottom)`, and original image SHA-256.
Use `AssetRecord.create(...)`; its `ast_` ID contains 24 hex characters and does
not change when the description changes. Associated `block_ids` are preserved in
the top-level asset catalog and cache roundtrips. Office crop margins are converted
to visible bounds at ingestion. Newly captured Office images remain unresolved
for visual meaning, including after AI transcription, until source review.
ZIP/mail extraction exposes member assets in the parent catalog with member
locators, rebased block IDs and matching Markdown references, including nested
containers. The member manifest retains original child metadata. Reference
rewrites preserve Unicode spans and distinct occurrences of identical images.
No bitmap sidecars are persisted. Re-extract older asset-bearing caches under the
`mdaddict-10` implementation revision; do not rewrite retained provenance in place.

## Distribution checks

Build with `python -m build .` from the repository root. This builds the
wheel from its source distribution. Validate metadata with
`python -m twine check --strict dist/*`.
`python tests/check_distribution.py --extra core` verifies the installed
wheel outside the checkout. Repeat for `pdf`, `pdf-pymupdf`, `office`, `images`,
`html`, `extended`, `captions`, `heif`, `svg`, `jxl`, `online`, and `all`.
the `all` check requires Pandoc and Tesseract on PATH. The CI matrix covers
Windows/Linux/macOS with Python 3.12/3.13. Declared support and configured CI are
distinct from recorded results. See [release setup](RELEASING.md) for publishing
configuration and remaining release prerequisites.

## Local development

- On Windows with multiple Python installations, invoke `.venv\Scripts\python.exe`
  directly instead of bare `python`.
- Scope recursive file searches to `src`, `tests`, `docs`, and `tools` to skip
  `.venv` and `out`.
- In Windows PowerShell 5.1, avoid nested-quote `python -c` strings; pipe a
  here-string instead: `@' ... '@ | .venv\Scripts\python.exe -`.
- Run targeted `pytest <file>` checks first before running `build`, `twine`, and
  `tests/check_distribution.py`. On machines without Pandoc or Tesseract on
  `PATH`, run `--extra core` and the other relevant profiles; `--extra all`
  requires both binaries.

## Bytes, streams, stdin and detected formats

```python
import io
from mdaddict import extract, to_markdown, ExtractOptions, detect_input

text = to_markdown(b"Source condition: x > 0.\n", name="notes.md")
result = extract(io.BytesIO(b"Source condition: x > 0.\n"))
legacy_text = to_markdown(b"caf\xe9", options=ExtractOptions(encoding="cp1252"))
```

`extract`, `to_markdown` and file-mode `ingest` accept paths, bytes or binary
readable streams. Streams start at the current cursor, advance, and remain open
on success or failure. `name` and `content_type` provide optional format hints;
anonymous decoded text defaults to `.txt`. Both the standalone and application
CLIs accept `- --name notes.md` for binary stdin. Use `--encoding` for known legacy
text and `--content-type` for a MIME hint.

Shared detection recognizes PDF/common raster signatures, Office ZIP members,
EPUB/ODT mimetypes, RTF, RIFF media, HTML/WebVTT headers and small notebook JSON.
Strong evidence overrides mismatched suffix/MIME hints, with request-specific
warnings in `result.metadata["input_detection"]`. OLE and other signatureless
formats still need a disambiguating supported hint; this is not universal format
identification. Ambiguous containers, unknown binary content and empty inputs
fail clearly. Native readers still validate selected content.

Encoding `auto` detects Unicode BOMs then uses strict UTF-8. Explicit overrides
must be valid and compatible with a present Unicode BOM. No legacy guessing or
replacement characters are inserted. Hashes always describe original consumed
bytes before decoding. Identical bytes with the same resolved suffix/options
share cache entries across input methods; names and detection warnings refresh
on every request. Text-first outputs preserve existing source spans and issues.

Reads are bounded by `max_mb`; expanded containers are bounded separately.
Temporary path-backed reader inputs are removed on normal completion/errors.
Deadlines are checked between reads, but an arbitrary blocking stream read or
stdin cannot be forcibly interrupted in-process. Callers requiring hard deadlines must isolate execution (for example, running
conversion in a killable worker process that owns its scratch directory). No
provider or acquisition is enabled by detection.
