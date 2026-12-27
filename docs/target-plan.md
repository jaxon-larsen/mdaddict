# mdaddict target plan

Approved direction for the finished package (2026-10-23), with input breadth
expanded on 2026-10-27 and quality-input coverage prioritized on 2026-11-03.
Dated bake-off and reuse receipts remain
evidence; this file owns the current priorities and acceptance bar. The
[v1 formulation](v1-formulation-2026-10-27.md) records the earlier family inventory
and implementation boundary. Video uses existing caption/audio paths;
visual-video extraction is outside this first milestone.

## Product

mdaddict is an **offline-first conversion shell**: local files to Markdown for
AI and wiki ingestion, with inspectable extraction and optional
developer-controlled repair.

Maximize the range of inputs that can yield useful, faithful source content for
the education app. MarkItDown input breadth is the baseline, not the ceiling;
reuse additional maintained readers when representative fixtures demonstrate
useful extraction. The intended advantage is broad conversion plus stronger
instructional fidelity, provenance and actionable uncertainty. Breadth must be
available through the application, not only listed in a package catalog.

Keep offline defaults, optional online/media behavior and the small public core.
Format extras can carry justified dependencies; a small core must not become a
reason to reject useful optional input families. mdaddict delegates maintained
parsers and is not a learning-content generator. It does not promise universal
layout recovery or compatibility with every third-party plugin/cloud service.

### Own permanently

- Simple conversion API with bounded path/bytes/binary-stream intake, CLI stdin,
  conservative content detection, and explicit encoding recovery.
- Consistent result: Markdown, source locations / character spans, extraction
  methods, actionable issues, content hashes, cache identity.
- Offline defaults and optional format extras.
- Repair orchestration when the caller supplies an adapter: region selection,
  verification rounds, budgets, patch checks, caching.
- Tests that decide whether conversion preserves instructional meaning for
  downstream wiki/claims work.

### Delegate permanently

- Document parsing, layout recognition, OCR, and ordinary format conversion to
  maintained libraries (or small, license-clear copied slices when install would
  be mostly unused machinery).
- Transport, credentials, and model choice for any optional AI call.

### Do not build into the default product

- Always-on LLM or VLM conversion.
- Torch / Docling / Marker (or similar) in the default `[pdf]` or `[all]` path.
- Public pluggable `backend=docling|marker|markitdown` surface; format routing
  stays internal. Selected MarkItDown delegation now has an explicit product need.
- Implicit network access, media-service selection or unbounded archive recursion.
  EPUB, mail, URLs, archives and the remaining selected-tool format families are
  included in the first website's capability plan.
- Endless custom PDF geometry/math rule growth when a simpler library path
  exists.
- Large table libraries (for example pdfplumber-scale trees) in default `[pdf]`
  merely for GFM pipe cosmetics.

## Input coverage and parity

This section owns current coverage limits and the forward acceptance bar.
The [v1 formulation](v1-formulation-2026-10-27.md#full-format-catalog) supplies
the broader family inventory. Pin the MarkItDown release/revision and enabled
extras when preparing the parity matrix; the existing delegation pin is 0.1.9.
The 2026-11-03 review inspected current upstream converter sources, but did not
run a new parity benchmark. Installed third-party plugins and optional cloud
enrichment are separate scopes that must be identified before comparing results.

| Input family | Extensions | Upstream MarkItDown 0.1.9 Converter | mdaddict Implemented Route | Configured Prerequisites / Provider | Fixture Evidence | App Exposure | Known Omissions & Limits |
|---|---|---|---|---|---|---|---|
| Text & Code | .md, .txt, .py, .json, .yaml, .xml, .csv, etc. | PlainTextConverter | Native stdlib reader | Python stdlib | Existing test_format_parity, test_ingestion | Upload dropzone & file picker | Preserves source characters; no layout reconstruction |
| reStructuredText | .rst | Plain text | Pandoc reader with a raw-source fallback | Pandoc optional | Declared-encoding, heading, code-language, and no-Pandoc controls | Capability-driven upload | Coarse document provenance with Pandoc. The core preserves source text and reports when conversion is unavailable. |
| Delimited Tables | .csv, .tsv, .tab | CsvConverter | Native stdlib csv parser | Python stdlib | Existing test_ingestion, test_format_parity | Upload dropzone & file picker | Tabular structure preserved; formulas not evaluated |
| HTML / Web | .html, .htm, .xhtml | HtmlConverter | Markdownify / Pandoc bridge | markdownify or Pandoc | `test_html_backend` includes code-language and complex-markup controls | Upload dropzone & file picker | Ordinary HTML keeps safe `language-*` hints. External resources and dynamic scripts are not fetched. |
| PDF Documents | .pdf | PdfConverter | pdfium / pypdfium2 / PyMuPDF | pypdfium2 (or PyMuPDF stack) | Existing test_pdfium, test_pdf_order, test_pdf_numeric | Upload dropzone & file picker | 2-D math and scanned vectors require review |
| Word Documents | .docx | DocxConverter | XML-anchored Pandoc bridge with native OOXML fallback | lxml, PIL (Pandoc optional) | test_format_parity, packaging baseline, test_docx_native_fallback_without_pandoc | Upload dropzone & file picker | Native fallback handles text/headings/lists/tables/footnotes/images/OMML with review notice; visuals unresolved; macros/drawings not certified |
| Presentations | .pptx | PptxConverter | python-pptx native reader | python-pptx, lxml, PIL | test_format_parity, procedures.pptx | Upload dropzone & file picker | Shapes/visuals require source review; no bitmap sidecars |
| Modern Spreadsheets | .xlsx, .xlsm | XlsxConverter | Read-only openpyxl reader | openpyxl | Workbook fixtures cover XLSM by filename and MIME type, including a zero and a formula | Capability-driven upload | Formulas are preserved as expressions. Macros, styling, and charts are omitted. |
| Legacy Spreadsheets | .xls | XlsConverter | Direct xlrd reader | xlrd | test_xls_meaningful_content (synthetic BIFF8) | Capability-driven upload | Cached cell values only; formulas and drawings omitted |
| Electronic Books | .epub | EpubConverter | zipfile / defusedxml / markdownify | defusedxml, bs4, markdownify | test_epub_spine_content_is_retained | Capability-driven upload | Spine text only; embedded visual/media omitted |
| Notebooks | .ipynb | IpynbConverter | Native stdlib json reader | Python stdlib | test_notebook_delegates_code_language | Capability-driven upload | Code/markdown cells only; outputs/attachments omitted |
| Outlook Mail | .msg | OutlookMsgConverter | Direct olefile reader | olefile, charset-normalizer | test_msg_meaningful_content, test_msg_cp1252_ansi_property_decoding | Capability-driven upload | Plain text body only; attachments not extracted |
| MIME Mail & Signatures | .eml, .p7s | None (mdaddict native) | Bounded container mail parser | Python stdlib email and the configured HTML or attachment readers | Plain and signed mail with 8-bit bodies, detached binary signatures, and container asset controls | Capability-driven upload | MIME charsets govern the selected body. Detached signature attachments are recorded by hash and excluded from Markdown. Alternative bodies and signatures remain unverified. |
| RSS / Atom Feeds | .rss, .atom | RssConverter | defusedxml / markdownify | defusedxml, bs4, markdownify | test_feed_uses_maintained_reader, test_atom_feed_meaningful_content | Capability-driven upload | Feed item body/titles only; dynamic links not fetched |
| Container Archives | .zip | ZipConverter | Bounded member dispatcher | Python stdlib zipfile | test_archive_rebases_spans, recursive budget tests | Capability-driven upload | Supported members only; recursive budget limits apply |
| Subtitles / Captions | .srt, .vtt | None (mdaddict native) | Local subtitle reader | pysubs2 | test_local_captions_have_exact_times | Capability-driven upload | Transcript text and segment timing only |
| Images (Raster) | .png, .jpg, .jpeg, .tiff, .bmp, .webp, etc. | ImageConverter | Pillow / Tesseract | PIL, optional Tesseract | Existing test_ingestion, test_ocr_benchmark | Upload dropzone & file picker | OCR review needed; diagrams/spatial context uncertified |
| HEIF Images | .heic, .heif, .hif, .heics, .heifs | None | Pillow / pillow-heif | pillow_heif, PIL | Structural control and rotated container OCR; representative phone photo fidelity pending | Capability-driven upload when installed | Outside all; OCR needed for text |
| Static SVG and JPEG XL | .svg, .jxl | None | Pillow with LunaSVG or pillow-jxl-plugin | `svg` or `jxl` | Generated structural controls | Capability-driven upload when installed | SVG external resources and animation omitted; OCR needed for text |
| Legacy Office | .doc, .ppt | None | LibreOffice headless bridge | LibreOffice (soffice/libreoffice) | test_legacy_readers | Capability-driven upload (disabled if missing) | Intermediate conversion; requires external LibreOffice |
| Extended Readers | .odt, .rtf, .org, .adoc, .tex, etc. | None | Pandoc CLI bridge | Pandoc | test_legacy_readers | Capability-driven upload (disabled if missing) | Requires Pandoc; format-specific parser behavior |
| Audio Files | .wav, .mp3, .flac, .ogg, etc. | AudioConverter | Explicit audio provider adapter | Explicit provider with 'audio' modality | Protocol doubles; real codec/speech acceptance pending | Unavailable (no app audio provider configured) | Speech transcript only; requires configured audio provider |
| Video Containers | .mp4, .mov, .webm, etc. | None | ffmpeg audio demux + audio provider | ffmpeg, audio provider | Provider prerequisites; real codec/transcript acceptance pending | Unavailable (no app audio provider configured) | Audio track only; video frames/visuals not extracted |
| Web URLs | None (HTTP) | Wikipedia/Bing converters | Bounded HTTP acquisition | Python urllib, network permitted | test_url_retains_exact_bytes | Remote import view | Static artifact only; dynamic/linked content omitted |
| YouTube URLs | None (URL) | YouTubeConverter | youtube-transcript-api | youtube_transcript_api, network permitted | test_youtube_keeps_caption_times | Remote import view | Captions only; video visuals/audio track not analyzed |
| Streams, Stdin & Raw Bytes | None | Supported in MarkItDown | Shared bounded intake; public APIs and CLI `-` | stdlib | tests/test_intake.py | Engine adapter; API upload and UI | Current cursor consumed; caller retains stream; blocking reads need process isolation |
| Content / MIME Detection | None | Supported in MarkItDown | Shared signatures, bounded container members, strict Unicode decoding | stdlib plus resolved reader prerequisites | tests/test_intake.py; education API tests/test_input_detection.py | Capability checks on detected format; visible warnings | Conservative detectors; ambiguous OLE needs a hint; arbitrary formats/codecs still need representative acceptance |

The education upload control is capability-driven, exposing configured local formats
(including ZIP, EPUB, XLS, IPYNB, MSG, and subtitles) dynamically when their prerequisites
are installed. Audio and video remain unavailable until an application audio provider
is configured. The application's capability endpoint represents both installed dependencies
and actually wired providers, driving truthful upload choices and admission gating.
Inspection accepts extraction options; forced OCR adds the Tesseract requirement
to PDF/Office readiness. Container controls cover parent asset catalogs and links
for ZIP, nested ZIP and mail; they do not certify visual meaning.

For each family and input method, record separately: implemented route,
configured prerequisites/provider, accepted fixture coverage, app exposure, and
known fidelity/omission limits. `ready` means prerequisites were found, not that
content quality passed. Extension recognition, metadata-only output, empty output,
or an entirely unresolved result cannot count as successful content parity.

Require representative source-bound positives, malformed/unsupported negatives,
and known-omission cases. Compare meaningful content and structure under matched
offline/provider settings. Preserve errors and holds in the denominator. A format
with incomplete acceptance remains explicitly pending; a successful small control
does not certify every codec, document variant or source page.

### Offline converter comparison

The 2026-12-04 run used 18 authored files across 11 formats on Windows and
Python 3.12. The shared scorer compares ordered content, table cells and spans,
fenced code, and equations. Matches are exact for these checks. Converter setup,
warm conversion, sampled peak process-tree RSS, output bytes, review issues, and
source blocks are recorded separately. The benchmark excludes cache writes from
warm conversion, disables OCR and provider calls, and blocks Python network
connections. The smaller comparison sets reflect each tool's selected formats.

| Tool | Source checks passed | Median warm time across tested files | Peak RSS |
|---|---:|---:|---:|
| mdaddict after changes | 16/18 | 20.5 ms | 180 MiB |
| MarkItDown 0.1.9 | 9/18 | 26.6 ms | 175 MiB |
| Markdownify 1.2.3 (HTML) | 3/5 | 0.35 ms | 40 MiB |
| Pandoc 3.10 (HTML and DOCX) | 5/8 | 133.5 ms | 139 MiB |
| Mammoth 1.13 with Markdownify (DOCX) | 2/3 | 117 ms | 65 MiB |
| python-docx 1.2 text probe (DOCX) | 2/3 | 6.9 ms | 65 MiB |

The initial mdaddict median was 94.1 ms across the same files. Profiling exposed
runtime discovery for every MIME lookup and two writes for a fresh cache result.
Input detection now uses the static MIME catalog. Fresh results persist once,
after input diagnostics and the display name are final. In a separate 12-repeat
small-text check, uncached conversion went from 36.1 to 5.9 ms, forced conversion
with a cache write went from 65.0 to 19.5 ms, and replay went from 52.4 to 21.1 ms.
These are local timings on small inputs.

Markdownify matched all three ordinary HTML controls. Pandoc also matched the
complex table and MathML controls, so the existing split earns its cost on this
sample. The two ordinary DOCX controls matched with Mammoth and python-docx plain
text. Both Office algebra files held the same pictured equation with OCR off.
Broader DOCX cases are needed before replacing the structured reader. mdaddict
matched the authored spreadsheet formula, signed-mail intake controls in its
tests, and the caption timing and ZIP order checks in the comparison. Record
coverage by fixture before considering another reader. [MarkItDown source](https://github.com/microsoft/markitdown)
and [Pandoc reader and writer reference](https://pandoc.org/MANUAL.html).

The separate PDF comparison checks reading order, table structure, prose
repetition, and text from a form. The 24-page mixed-layout probe measures speed
and repeatability. It has no source gold. The mdaddict times are from the rerun
after the intake fixes. The other rows are from the initial run.

| PDF route | Source checks passed | Warm median across 7 controls | Warm median on 24 pages |
|---|---:|---:|---:|
| mdaddict with PyMuPDF | 7/7 | 17.7 ms | 25.9 s |
| mdaddict with PDFium | 6/7, table held | 9.9 ms | 1.43 s |
| MarkItDown | 5/7 | 53.6 ms | 3.90 s |
| PyMuPDF4LLM | 5/7 | 5.9 ms | 4.68 s |
| PDFium text probe | 5/7 | 1.4 ms | 0.058 s |
| pypdf text probe | 5/7 | 0.9 ms | 0.411 s |
| pdfplumber text probe | 4/7 | 3.5 ms | 2.83 s |

PyMuPDF's mdaddict route varied between runs on the long probe. One captured
pair differed in blank lines. A later pair moved text passages, so the timing
remains marked unstable. PDFium's mdaddict route was stable
on that probe and kept its extraction hold. Raw text runtimes help isolate parser
cost. Evaluate table structure and usable review information before switching routes.

Use `tools/evaluate_reuse.py` with the application checkout as `--reference-root`.
Select the installed comparators with `--backends` and save a fresh `--out` for
each run. Pass the earlier `cases.json` via `--cases` for a before-and-after
comparison on identical bytes. The application repository's
`engine/tools/evaluate_pdf_bakeoff.py` owns PDF probes. The local reports are
under `out/converter-eval/{formats,formats-after,pdf,pdf-after}/report.json`.

Run from the application checkout with Pandoc 3.10 on `PATH`.

```powershell
$benchPython = '../mdaddict/out/converter-eval/.venv/Scripts/python.exe'
& $benchPython ../mdaddict/tools/evaluate_reuse.py --reference-root . `
  --out ../mdaddict/out/converter-eval/replay-formats --baseline-python $benchPython `
  --repeat 4 --backends mdaddict markitdown markdownify pandoc mammoth-markdownify python-docx-text
& $benchPython engine/tools/evaluate_pdf_bakeoff.py --baseline-python $benchPython `
  --out ../mdaddict/out/converter-eval/replay-pdf --repeat 4 `
  --backends mdaddict mdaddict-pdfium markitdown pymupdf4llm pdfium-text pypdf-text pdfplumber-text
```

### Reader shortlist

| Priority | Candidate | Acceptance before enabling |
|---|---|---|
| 1 | **`.ods` through optional Calamine.** Bounded intake now identifies the OpenDocument MIME marker and suggests XLSX or CSV. A direct Calamine probe read sheet names, a zero, a blank cell, and a cached formula value. | Reuse the workbook table renderer. Test multiple sheets, Unicode, leading blanks, cached and missing formula values, size limits, and a malformed package. Disclose cached-value and layout limits. [Calamine API](https://github.com/dimastbk/python-calamine) |
| 2 | **JATS `.nxml` / `.jats` through Pandoc.** A local probe recovered headings and body text. | Recognize the JATS document type without treating generic XML as articles. Check references, internal links, tables, and useful diagnostics for unavailable images. [Pandoc readers](https://pandoc.org/MANUAL.html#option--from) |
| 3 | **`.xlsb` through the same optional Calamine route.** | Qualify genuine binary workbooks separately. Check dates, cached formulas, blanks versus zeros, inherited size limits, and truthful reporting of unavailable structure. [Calamine format support](https://pandas.pydata.org/docs/reference/api/pandas.read_excel.html) |
| Later | **`.odp` through the existing LibreOffice bridge.** | Use an isolated profile and the existing PPTX reader. Check slide order, lists, notes, and review issues. Label locators as belonging to the intermediate representation. [LibreOffice filters](https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html) |

For PDFs, `pdfplumber.find_tables()` recovered the exact ordinary ruled grid
and found no tables in the multicolumn and prose controls. Qualify a narrow
fallback on broader controls before combining it with PDFium. Measure reading
order and repeatability with current PyMuPDF4LLM separately. For DOCX, use
Mammoth and python-docx as comparisons on headings, lists, footnotes, and tables
before changing the existing reader. [pdfplumber table API](https://github.com/jsvine/pdfplumber#extracting-tables)

The pinned inventory, selected local-reader controls and application admission
are implemented. Bounded bytes/stream/stdin intake and conservative content
detection (education backlog IC-4) now share ownership, encoding, limits, identity
and cleanup contracts across the package and application. See README input-method
details and the education acceptance commands for the bounded verified corpus. HEIF/media codec acceptance, app audio-provider
selection and live quality remain pending and do not block that offline phase.
Then deepen the instructional-fidelity improvements below. Critical
source-corruption defects remain eligible for immediate fixes throughout. Local
AI is unavailable; inference and live media quality require separate execution
instructions and recorded results.

## Quality bar for downstream AI use

Preserve instructional text, reading order, table **cell values and their
row/column/header relationships, including empty cells**, equation
**meaning**, and honest unresolved holds. Do not chase layout cosmetics,
decorative figures, or competitor-style confidence theaters.

**Priority:** accuracy of that Markdown, then conversion speed. Reject
**unneeded** install bloat (especially ML in the default PDF extra). Absolute
minimum wheel size is secondary.

Phase “good enough to pause mdaddict work”:

1. Offline suites pass or residuals are explicitly accepted holds.
2. Default PDF stack is permissive (no AGPL in `[pdf]`).
3. The versioned first-website format catalog has configured delegated routes,
   explicit omissions and passing format-family acceptance cases.
4. Input-family/method parity against the pinned baseline and app exposure are
   acceptance gates. Comparative fidelity gains require source-reviewed evidence;
   historical selected-check scores do not establish superiority on all inputs.

## Dependency layout (end state)

| Extra | Purpose |
|---|---|
| *(core)* | Standard library only; plain text-like formats |
| `[pdf]` | **pypdfium2 + pypdf + Pillow** — default PDF |
| `[pdf-pymupdf]` | Optional PyMuPDF / PyMuPDF4LLM for hard layout/math/render until removed |
| `[office]` | python-pptx, openpyxl, lxml; equations via focused OMML (vendored/copied parsers) |
| `[html]` | markdownify; external Pandoc handles complex HTML and highest-fidelity DOCX |
| `[images]` | Pillow; system Tesseract for OCR |
| `[extended]` | xlrd, olefile, charset-normalizer, defusedxml, markdownify for XLS/EPUB/MSG/feeds/snapshots (`.ipynb` is stdlib) |
| `[captions]` | Local SRT/WebVTT parsing |
| `[online]` | Explicit YouTube caption acquisition |
| `[heif]` | Explicit HEIC/HEIF codec integration; outside `all` |
| `[svg]`, `[jxl]` | Local static SVG and JPEG XL readers; outside `all` |
| `[all]` | PDFium + Office/HTML/images/extended/captions; excludes PyMuPDF, HEIF and mandatory model stacks |

These extras and the capability catalog are implemented; installed availability
and acceptance coverage vary. Audio/video require a supplied audio provider;
there is no configured application transcription path yet. Installing dependencies
must not itself enable network access or select an inference service.

System tools stay external: Pandoc (DOCX / complex HTML / additional readers /
unsupported OMML), Tesseract (OCR), LibreOffice (legacy Office bridges), and
ffmpeg (video audio extraction). Their presence does not configure a provider.

### Copy vs install

- Prefer installing a maintained public API when it covers the need.
- Copy and lightly adjust only small, dependency-light, license-clear modules
  when that is clearly better than importing a bloated tree (OMML pattern:
  provenance, hashes, notices ship with the package).
- Do not fork whole competitor converters.

### PDF policy

- Default engine: **pypdfium2**; forms: **pypdf**.
- `ExtractOptions.pdf_backend`: `auto` | `pdfium` | `pymupdf`.
- `auto`: prefers **pdfium** when installed; falls back to PyMuPDF only when
  pdfium is absent. Callers with both stacks installed must pass
  `pdf_backend="pymupdf"` explicitly to opt into PyMuPDF.
- GFM pipe syntax is presentation; cell boundaries, relationships, empties,
  repetition and spans are the acceptance bar. Plain cell-word presence is insufficient.
- PDFium recovers complete ruled tables (including `rowspan`/`colspan`) via
  `pdfium_tables.py`, plus open-grid numeric tables, bounded display equations,
  and supported matrices over the shared `pdf_geometry.py` (`pypdfium2` +
  `pypdf`) adapter without importing PyMuPDF. Clearly decorative page rules,
  backgrounds, and border frames are skipped. Ambiguous grids, unverified
  vectors/nested content, unmapped glyphs, and recognized mathematical notation
  retain unresolved holds; this guard does not certify arbitrary text-only
  layout or formulas.
- `render_page_png()` provides a public PDFium page-rendering API so downstream
  apps do not import private `_render_png` helpers.
- Optional AI repair works on both PDFium and PyMuPDF paths without importing
  the other backend (PDFium uses `render_region_pdfium()` for region crops).
- Public `[all]` remains permissive-only; `[pdf-pymupdf]` stays an optional
  compatibility extra.
- Retire or shrink custom native-math/geometry rules when the default engine
  makes them redundant; do not add new rule *classes* without a downstream
  gold gap that a library cannot cover more simply.

## Models and mdaddict (LLM policy)

**mdaddict must not depend on an LLM.**

| Situation | Prefer | Avoid |
|---|---|---|
| Digital PDF / Office / HTML with extractable text | Deterministic native / library conversion | Any neural model |
| Scans, screenshots, embedded picture text | **Local OCR** (Tesseract or similar) | LLM “describe the page” as primary extraction |
| Hard layout / difficult scans (optional extra) | Offline **layout/OCR** packages with explicit install and RAM gates | Always-on VLM in default path |
| Pictured equations | OCR / specialized math OCR, or **hold** + optional bounded repair | LLM as the main converter |
| Flagged uncertain regions | Optional **developer-supplied** adapter (LLM or otherwise) behind repair budgets, verification, and patch checks | Silent model rewrites of whole documents |

Rationale: extraction must preserve meaning for claims, not generate study text.
LLMs invent and normalize. Project live-repair pilots did not earn a mandatory
model path. Speed, offline use, and install size all favor deterministic plus
narrow OCR/layout over chat or vision-language models in the hot path.

Language models remain appropriate for host-application wiki proposals,
verification and grading under application policy. That does not
pull an LLM into mdaddict’s default conversion.

## Implementation sequence (remaining)

The first IC-5 correction preserves native ruled-table spans on the existing
optional PyMuPDF path. The authored merged-header control previously flattened
one colspan and one rowspan into blank cells; it now retains both in HTML while
keeping the genuine empty cell and recorded zero distinct. Native table mapping
or geometry uncertainty stays held under `pdf_table_structure_unresolved`.
The fixed comparison retains 5/6 existing table/matrix matches on compatibility
and 0/6 on PDFium; only the authored merged-header page changes. Other page
content and existing hold outcomes are unchanged. This adds no dependency or
backend switch and does not establish improved real-source table accuracy.
Reproduction and limits live in the education testing guide; portable controls
are in `tests/test_pdf_tables.py` and `tests/fixtures/table-controls.*`.

Structural acceptance is now implemented in the application: HTML/GFM/LaTeX
checks distinguish exact whole tables from uniquely labelled subgrids. Existing
gold remains unchanged. Native cell-text ordering (`pdf_cell_text.py`, revision
`mdaddict-12`) now uses source baselines within proven cells, repairing decimals,
comparison signs and citation punctuation on Demšar and DARTH page 11. Authored
variations cover scale, translation, negatives, percentages and uncertainty.
No source-specific values, coordinates, dimensions or separators enter runtime.

Source-proven word boundaries also survive: encoded spaces restore joined
descriptions such as DARTH's `Image and Text Embeddings`; physically contiguous
glyphs in the same source line can remove false within-word gaps. Independent
drawing runs and large geometric gaps alone cannot authorize a rewrite. Font,
size, Unicode, numeric-grouping and cache/isolated-ingestion controls exercise the
generic rule. Existing scores, issues and holds remain unchanged. See
[word-boundary verification](../../education/docs/testing.md#pdf-cell-word-boundaries).

Full reconstruction remains open: Demšar Table 4 still packs a 3×3 body into one
cell of an outer 2×2 grid. Maintained native text/mixed/refinement/union APIs do
not prove complete method/header/body ownership. Parallel multiline cells and
aligned internal columns retain text with `pdf_table_structure_unresolved`;
repairing punctuation cannot clear that uncertainty. DARTH's packed observations
also remain held. Other page content and existing target/control outcomes are
unchanged; source/gold hashes stay fixed. See the application's
[cell-text evidence and stop condition](../../education/docs/testing.md#native-pdf-cell-text-and-unresolved-subgrids).

**Next bounded work:** resume full subgrid recovery only with a maintained
representation that preserves complete labels/spans across varied source-backed
controls, after independent full-gold review. Until then, prioritize another
demonstrated fidelity defect; do not add a custom splitter or repeat native
parameter sweeps to force this target to pass.

After that measured repair, qualify a separate optional PDFium ruled-table
adapter against the same controls and prior library candidates. Promotion needs
useful structural recovery, no introduced false tables/critical content errors,
preserved neighboring content/provenance and justified latency/dependency cost.
No default dependency/backend change is implied. Other matrix/math/visual work
follows source-backed cases; media/provider and live quality gates stay pending.
The application [implementation sequence](../../education/docs/technical.md#next-fidelity-implementation)
and [acceptance contract](../../education/docs/testing.md#next-table-fidelity-pass)
record the concrete seams and stop conditions. Deferred work does not authorize
model calls or a different quarantine policy.

The [existing-corpus comparison](pdf-corpus-2026-10-23.md) now measures 29 reviewed
pages from 16 PDFs. PDFium matches the text/order sentinels but misses the 21
structured equation targets and six table/matrix targets. Keep the compatibility
path while evaluating library-backed structural extraction. The table experiment
below addresses relationships on these existing failing controls.
The [LiteParse evaluation](liteparse-evaluation-2026-10-23.md) matches 26/54
content checks with OCR off: it recovers the simple table, but leaves the
structured-math gap and introduces reading-order/stale-form regressions. Keep it
as an evaluation candidate. The [dedicated-table evaluation](table-library-evaluation-2026-10-23.md)
now tests pdfplumber and Camelot: line-based profiles recover the ordinary grid
and merged/empty-cell controls, but match only 1/6 existing targets. Network
adds borderless-table support with a prose false detection and a larger install.
Keep these as optional candidates; current evidence does not justify another
default dependency or broad code port. Prioritize demonstrated safety defects
and the source-to-wiki flow. Model downloads and backend switching remain separate.

The [decimal preservation guard](numeric-guard-2026-10-23.md) now holds a proven
compatibility conversion defect before dependent claims can publish. All content
verdicts remain unchanged; compatibility holds are 16/29 in the fresh corpus run.
The [numbered-column correction](reading-order-2026-10-23.md) then resolves the
ordinary multi-column mismatch by reusing the existing PPTX geometry/numbering
planner with unique PDF paragraph ownership. Compatibility now matches 44/54
content targets, with 16/29 pages held and no unheld mismatches among the selected
checks. Complex layouts, remaining held targets and manual review are still
unverified. Continue with retained-source-to-wiki acceptance before adding more
parser dependencies. The user subsequently authorized the isolated
[local OCR/model comparison](ocr-benchmark-2026-10-24.md), including downloads
and CPU inference. That evaluation supports optional specialist reuse while
preserving the native fast path; it does not authorize production model
integration or cloud calls. Its partial coverage and source-bound review
limitations remain explicit.

The [Linux website pipeline trial](website-pipeline-2026-10-26.md) now measures
100 target page cases and actual API job/cache/review behavior at 1/2/4 clients.
Native extraction remains fast; automatic layout plus specialist formula OCR
provides useful proposals but still produces wrong or malformed expressions.
Keep this evaluation-only and preserve holds. Before a public website, prioritize
bounded queuing, overall job deadlines and cancellation; then add an explicitly
optional repair adapter with candidate output separate from canonical Markdown.
Neither this trial nor its narrow source checks certify full-page accuracy.

The [matched converter comparison](converter-head-to-head-2026-10-26.md) adds
MarkItDown and four Unstructured profiles on those same 100 cases, plus an
installed-wheel native baseline. Shared strict matches are 39/85 for native,
22/85 for MarkItDown and 33–37/85 for Unstructured; text-format sensitivity and
partial gold remain explicit. MarkItDown recovers three table controls; the
heavy Unstructured layout profile recovers none of the strict table/matrix
targets. Keep the conversion shell and pursue bounded table-library reuse;
these results do not establish automatic mathematical fidelity or justify a
wholesale replacement. Competitor API integration remains unmeasured.

1. Keep the implemented [input coverage and parity](#input-coverage-and-parity)
   controls green; finish the explicitly deferred codec/provider acceptance
   separately. Intake, detection and application exposure are implemented within
   their declared bounds, not the next unstarted milestone.
2. Keep structural acceptance and native cell-text recovery green; resume full
   source-bound subgrid recovery when a maintained candidate qualifies. Optional
   PDFium table qualification remains conditional. Other equation/matrix, reading-order and qualifier
   repairs require their own demonstrated source cases; uncertainty stays explicit.
3. Improve provenance and issue locality so verified surrounding content remains
   useful without clearing unresolved regions or dependent content.
4. Account for native slide shapes/PDF vector diagrams and figure-caption links,
   not only embedded bitmap occurrences. A locator/hash is not visual meaning.
5. Evaluate comparative gains in preserved content, unflagged critical errors,
   usable content after holds, review effort, runtime and dependency footprint.
   Report safety separately from successful recovery.
6. Complete the permissive PDF cutover when residuals are recovered or explicitly
   accepted; remove the application's PyMuPDF requirement only with evidence.
   Optional specialist integrations require their own measured acceptance; no
   model downloads or inference are authorized by this plan.

## Related evidence

- [Package comparison](package-comparison-2026-10-23.md)
- [Reuse decisions](reuse-decisions-2026-10-23.md) /
  [reuse implementation](reuse-implementation-2026-10-23.md)
- [PDF bake-off](pdf-bakeoff-2026-10-23.md) /
  [PDF backend switch](pdf-backend-2026-10-23.md)
- [Existing PDF corpus comparison](pdf-corpus-2026-10-23.md)
- [LiteParse evaluation](liteparse-evaluation-2026-10-23.md)
- [Dedicated table APIs](table-library-evaluation-2026-10-23.md)
- [Decimal preservation guard](numeric-guard-2026-10-23.md)
- [Numbered PDF column ordering](reading-order-2026-10-23.md)
- [Local OCR and model benchmark](ocr-benchmark-2026-10-24.md)
- [Linux website pipeline evaluation](website-pipeline-2026-10-26.md)
- [Matched converter comparison](converter-head-to-head-2026-10-26.md)
- [Proposed v1 formulation](v1-formulation-2026-10-27.md)
