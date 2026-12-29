# NexoConvertor — Exhaustive Quality, Architecture & UX Audit

> **Scope:** Read-only line-by-line audit of `app/core/`, `app/core/converters/`, and `app/ui/` (`APP_VERSION = "1.0.0"`, zero code modified).
> **Benchmarks:** Stirling-PDF, Pandoc, File Converter (Tichau), PDFsam, iLovePDF, FFmpeg & Pillow production best practices.

---

## Part 1 — Conversion Coverage Matrix & Health Scorecard

### 1.1 Category Health Scorecard

| Pillar | Health Score | Summary |
| :--- | :---: | :--- |
| **Documents** (`PDF, DOCX, MD, TXT, HTML, RTF`) | **78 / 100** | Strong Arabic RTL PDF extraction & table reconstruction, but DOCX drops rich inline styling/merged cells, `QTextDocument` PDF rendering runs off GUI thread & clips page breaks, RTL HTML tables force `text-align: left`, and `ocr_image()` has a global `os.environ` race & non-cancellable Tesseract call. |
| **Data** (`CSV, XLSX, JSON, XML, MD`) | **72 / 100** | Clean multi-sheet XLSX & leading-zero preservation, but Arabic CSVs open as mojibake in Excel (`csv_utf8_bom=False`), semicolon/tab CSVs fail (`sep=","` hardcoded), and nested XML child elements/attributes are silently dropped. |
| **Images** (`PNG, JPG, WEBP, BMP, TIFF, ICO, PDF, GIF`) | **71 / 100** | Good EXIF transposition & Lanczos resizing, but `RGBA → BMP` has black-background risk, `I;16`/CMYK lack proper scaling/ICC transforms, animated GIF/WEBP drops frames, `Images → PDF` ignores DPI & quality presets, and `webp_lossless or True` forces lossless WebP bloat. |
| **Media** (`MP4, MKV, MOV, AVI, GIF, MP3, WAV, FLAC, OGG`) | **76 / 100** | Solid `palettegen`/`paletteuse` GIF pipeline, `-movflags +faststart`, and cancellable `Popen`, but `Video → Video` crashes on odd-dimension recordings, drops subtitles/extra tracks, and `_merge_media` crashes on mixed-resolution or no-audio clips. |
| **Core Pipeline, Reliability & UX** | **82 / 100** | Clean atomic writes, collision-safe naming, lazy imports, and Obsidian/Titanium UI, but Watch Folder leaks `_watch_threads` & lacks file-lock checks, `clipboard_staging` grows unbounded, parallel `Separate` defers row completion UI, and per-PDF inline `Pages` ignores PDFs #2..N. |
| **Overall Composite Score** | **76 / 100** | Solid offline foundation with clear, high-impact fixes (`FIX-01..20`) that raise production reliability to 95+ with `+0 MB` bloat. |

---

### 1.2 Complete Conversion Coverage Matrix (Single & Merge)

| Category | Input → Output Path | Mode | Current Status | Key Gaps / Linked Findings |
| :--- | :--- | :--- | :--- | :--- |
| **Documents** | `PDF → MD / TXT / HTML / DOCX / RTF` | Single & Merge | Mostly Solid | `FIX-01` (OCR filter/cancel/env race), `FIX-04` (RTL table align), `FIX-07` (RTF structure), `FIX-20` (per-PDF inline pages) |
| **Documents** | `PDF → PDF` (Optimize / Page Range) | Single & Merge | Needs Hardening | `FIX-05` (RGBA/SMask transparency flattened to white boxes), `FIX-20` (per-PDF page ranges) |
| **Documents** | `PDF → PNG / JPG / WEBP / BMP / TIFF` | Single | Mostly Solid | `FIX-12` (BMP alpha), `FIX-15` (WebP lossless default) |
| **Documents** | `DOCX → MD / TXT / HTML / PDF / RTF` | Single & Merge | Lossy | `FIX-02` (inline bold/italic/links, images, merged cells duplicated), `FIX-03` (PDF pagination), `FIX-04` (RTL tables) |
| **Documents** | `MD / HTML / TXT → PDF / DOCX / HTML / MD / RTF` | Single & Merge | Mostly Solid | `FIX-03` (Qt GUI-thread & line slicing), `FIX-04` (RTL tables), `FIX-06` (empty HTML→MD), `FIX-07` (RTF tables) |
| **Documents** | `RTF → MD / TXT / HTML / PDF / DOCX` | Single & Merge | Lossy | `FIX-07` (`striprtf` drops tables & headings) |
| **Documents** | `Raster Image → MD / TXT / DOCX / HTML / RTF` (OCR) | Single & Merge | Needs Hardening | `FIX-01` (non-cancellable Tesseract, global `TESSDATA_PREFIX` race, garbage filter unused) |
| **Data** | `CSV → XLSX / JSON / XML / MD / HTML / TXT / PDF` | Single & Merge | Buggy on Locales | `FIX-09` (comma-only delimiter breaks `;` / `\t` CSVs), `FIX-04` (RTL HTML/PDF tables), `FIX-11` (large XLSX RAM) |
| **Data** | `XLSX / JSON / XML / MD → CSV` | Single & Merge | Critical Excel Bug | `FIX-08` (`csv_utf8_bom=False` causes Arabic mojibake in Excel) |
| **Data** | `XML → CSV / XLSX / JSON / MD / HTML / PDF` | Single & Merge | Silent Data Loss | `FIX-10` (nested child elements & attributes silently dropped) |
| **Data** | `JSON → CSV / XLSX / XML / MD / HTML / PDF` | Single & Merge | Solid | `FIX-08` (CSV BOM), `FIX-11` (XLSX numeric types & streaming) |
| **Data** | `Multiple CSV/XLSX/JSON/XML → Single XLSX` | Merge | Solid | `FIX-09` (semicolon CSVs), `FIX-11` (large sheet memory) |
| **Images** | `PNG / WEBP / TIFF / ICO → JPG / JPEG` | Single | Solid | `FIX-12` (16-bit & CMYK ICC shift) |
| **Images** | `PNG / WEBP (RGBA) → BMP` | Single | Buggy | `FIX-12` (skips white alpha compositing → black background in Windows viewers) |
| **Images** | `JPG / PNG / BMP / TIFF / GIF → WEBP` | Single | Unoptimized | `FIX-15` (`webp_lossless or True` forces lossless bloat), `FIX-12` (animated GIF drops frames) |
| **Images** | `GIF / WEBP (Animated) → WEBP / GIF / TIFF` | Single | Lossy | `FIX-12` (drops frames 2..N, only converts frame 0) |
| **Images** | `Images → PDF` | Single & Merge | Unoptimized | `FIX-13` (1 px = 1 pt giant pages; ignores `quality_preset`, always embeds PNG) |
| **Images** | `Images → ICO` | Single & Merge | Partial | `FIX-14` (missing `24×24` frame; merge silently discards images 2..N) |
| **Media** | `MP4 / MKV / MOV / AVI → MP4 / MKV / MOV / AVI` | Single | Edge-Case Crash | `FIX-16` (crashes on odd dimensions when resolution=Original; drops subtitles/extra audio) |
| **Media** | `Video → GIF` | Single | Solid | Good `palettegen`/`paletteuse` filter; could expose FPS/width in Options |
| **Media** | `GIF → MP4 / MKV / MOV / AVI` | Single | Solid | Even-dimension pad + `yuv420p` + `+faststart` already present |
| **Media** | `Video / Audio → MP3 / WAV / FLAC / OGG` | Single | Mostly Solid | `FIX-16` (opaque FFmpeg error on silent/no-audio video inputs) |
| **Media** | `Multiple Videos / Audios → Unified Video / Audio` | Merge | Fragile | `FIX-17` (`concat=n=N:v=1:a=1` crashes on mixed resolution, mixed FPS, or no-audio clips; missing `+faststart`) |

---

## Part 2 — Quality Bugs & Hidden Edge Cases (`FIX-01` – `FIX-20`)

### Documents & OCR

#### `FIX-01` — Uncancellable Tesseract Subprocess, Global `TESSDATA_PREFIX` Race & Unused Garbage Filter
- **Location:** `app/core/ocr_engine.py` (`ocr_image`, L253–315)
- **Severity:** `High` | **Effort:** `Medium` | **Size Impact:** `+0 MB`
- **Failure Mechanism:**
  1. `os.environ["TESSDATA_PREFIX"] = str(tessdata_dir)` mutates process-wide environment variables without synchronization. Under `ConversionWorker`'s 2-worker parallel OCR pool, Thread A's `finally` block deletes `TESSDATA_PREFIX` while Thread B is launching Tesseract, causing intermittent `Failed loading language 'ara'` failures.
  2. `pytesseract.image_to_string()` blocks inside `subprocess.run()`, so clicking **Cancel** cannot terminate an in-flight Tesseract process (leaving orphan CPU spikes across up to 4 fallback passes).
  3. `filter_ocr_output()` / `is_garbage_ocr_line()` (L156–224) is implemented in `ocr_engine.py` but never invoked inside `ocr_image()` or `ocr_pdf_page()`.
- **Offline Fix:** Invoke `tesseract.exe` directly via `subprocess.Popen` with per-process `env={**os.environ, "TESSDATA_PREFIX": str(tessdata_dir)}`, poll `cancel_event` to `terminate()`/`kill()` immediately on cancel, and optionally parse Tesseract TSV output to apply `filter_ocr_output()` with real per-line confidence scores.

#### `FIX-02` — DOCX Extraction Drops Inline Formatting/Images & Duplicates Merged Table Cells
- **Location:** `app/core/converters/document.py` (`_extract_docx_blocks`, L504–536)
- **Severity:** `High` | **Effort:** `Medium` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `element.text` strips bold, italic, inline code, and hyperlinks when converting `DOCX → MD/HTML/PDF`. Word tables with merged cells yield the same underlying `_tc` XML node multiple times in `row.cells`, duplicating cell text across merged columns/rows. Embedded images inside DOCX are silently skipped.
- **Offline Fix:** Deduplicate `row.cells` by `cell._tc` identity (`seen_tc`), serialize run-level `bold`/`italic`/`monospace` formatting cleanly into Markdown/HTML, and optionally extract inline shapes when targeting HTML/PDF.

#### `FIX-03` — `render_html_to_pdf()` Worker-Thread Qt Violation & Page-Break Line Slicing
- **Location:** `app/core/converters/document.py` (`render_html_to_pdf`, L896–929)
- **Severity:** `High` | **Effort:** `Medium` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `QTextDocument` + `QPdfWriter` + `QPainter` executes inside background worker threads guarded only by `_QT_PDF_LOCK`, which violates Qt6's GUI-thread affinity rules on Windows. Furthermore, `doc.drawContents(painter, QRectF(0, page_idx * page_h, ...))` slices blindly at fixed `page_h` heights, cutting table rows and Arabic glyph ascenders in half across page boundaries.
- **Offline Fix:** Marshal `QTextDocument` PDF rendering to the main thread via `QMetaObject.invokeMethod(..., Qt.BlockingQueuedConnection)` when invoked from worker threads (falling back to direct call in headless unit tests) and add `table-layout: fixed; word-wrap: break-word;` + block-boundary page breaks.

#### `FIX-04` — RTL Arabic Tables Forced Left-Aligned in HTML & Rendered PDFs
- **Location:** `app/core/converters/document.py` (`blocks_to_html`, L879) & `app/core/converters/data.py` (`datasets_to_html`, L303)
- **Severity:** `High` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** Inline CSS hardcodes `th, td { text-align: left; }`, overriding `dir="rtl"` on Arabic tables in both HTML exports and Qt6-rendered PDFs.
- **Offline Fix:** Replace with `th, td { text-align: start; }` plus explicit `table[dir="rtl"] th, table[dir="rtl"] td { text-align: right; }` for Qt6 CSS2 compatibility.

#### `FIX-05` — `PDF → PDF` Optimization Destroys Transparency / `/SMask` Images
- **Location:** `app/core/converters/document.py` (`_optimize_pdf`, L1145–1179)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** In `Balanced`/`Compact` mode, `_optimize_pdf` converts `RGBA` / palette / `/SMask`-linked PDF images to opaque white-backed JPEG and calls `page.replace_image(xref, stream=reencoded)`, producing harsh white boxes around transparent logos/diagrams on dark slides or desyncing PDF `/SMask` objects.
- **Offline Fix:** Inspect `smask_xref = int(img_info[1])`; skip JPEG re-encoding when `smask_xref != 0` or `im.mode in ("RGBA", "LA")`, optimizing those images losslessly with PNG deflate instead.

#### `FIX-06` — `HTML → MD` Writes Empty Output on Script-Only / Empty-Body HTML
- **Location:** `app/core/converters/document.py` (`DocumentConverter.convert`, L1052–1065)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** After stripping `<script>`/`<style>`/`<noscript>`, an empty body yields `"\n"` (1 byte), bypassing `atomic_output_path`'s 0-byte guard and succeeding silently with an empty Markdown file.
- **Offline Fix:** Validate `if not md_text.strip(): raise ConversionError(f"'{src.name}' contains no readable HTML content.")`.

#### `FIX-07` — `RTF` Conversions Flatten Tables & Strip Headings
- **Location:** `app/core/converters/document.py` (`extract_document_blocks`, L768–773; `blocks_to_rtf`, L982–995)
- **Severity:** `Medium` | **Effort:** `Medium` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `blocks_to_rtf` exports headings as normal paragraphs (`\fs22`) and tables as tab-separated lines rather than RTF `\trowd`/`\cellx`/`\cell` rows and bold/sized headings.
- **Offline Fix:** Emit proper RTF heading font sizes (`\b\fs32` / `\fs28` / `\fs24`) and valid RTF table control sequences in `blocks_to_rtf` and `text_to_rtf_unicode`.

---

### Data

#### `FIX-08` — Arabic CSV Exports Open as Mojibake in Microsoft Excel (`csv_utf8_bom=False`)
- **Location:** `app/core/models.py` (`ConversionOptions.csv_utf8_bom`, L137) & `app/core/converters/data.py` (`write_datasets`, L322)
- **Severity:** `Critical` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `csv_utf8_bom` defaults to `False` and is not exposed in the UI. Double-clicking any exported Arabic CSV on Windows opens Microsoft Excel in ANSI (`cp1252`/`cp1256`), corrupting every Arabic cell (`تقرير` → `ØªÙ‚Ø±ÙŠØ±`).
- **Offline Fix:** Default `csv_utf8_bom: bool = True` (or auto-write `utf-8-sig` whenever non-ASCII characters exist) and expose an optional toggle in Data Options.

#### `FIX-09` — Semicolon (`;`) and Tab (`\t`) Delimited CSVs Parse into One Broken Column
- **Location:** `app/core/converters/data.py` (`load_datasets`, L171–178)
- **Severity:** `High` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `pd.read_csv(StringIO(text), dtype=str, keep_default_na=False)` assumes `,` strictly. CSVs exported by European/Arabic regional Windows Excel (`;` delimiter) or tab-separated files merge all columns into one corrupted column.
- **Offline Fix:** Detect delimiter via `csv.Sniffer().sniff(sample, delimiters=",;\t|")` with safe fallback to `,`.

#### `FIX-10` — Nested XML Silently Drops Grandchildren & Element Attributes
- **Location:** `app/core/converters/data.py` (`_load_xml_datasets`, L97–107)
- **Severity:** `High` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `rec[col_name] = ch.text or ""` reads only direct text of first-level children. Any nested XML structure (`<order><customer id="5"><name>Ali</name></customer></order>`) produces empty strings `""`, causing silent data loss.
- **Offline Fix:** Recursively flatten nested XML children into dot-notation columns (`customer.name`, `customer.@id`) or compact JSON for repeated sibling tags.

#### `FIX-11` — Large XLSX Exports Spike Memory & Force String-Only Cells
- **Location:** `app/core/converters/data.py` (`_write_xlsx`, L209–232)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `_write_xlsx` copies every column via `df.iloc[:, col_idx - 1].tolist()` to compute widths (doubling RAM on large sheets) and doesn't use `openpyxl.Workbook(write_only=True)` for sheets >20,000 rows.
- **Offline Fix:** Sample first 1,000 rows for auto-column width and switch to `write_only=True` streaming mode for sheets exceeding 20,000 rows.

---

### Images

#### `FIX-12` — `RGBA → BMP` Black Background, 16-bit/CMYK Color Corruption & Animated Frame Loss
- **Location:** `app/core/converters/image.py` (`load_oriented_image`, L30–46; `ImageConverter.convert`, L215–221)
- **Severity:** `Critical` | **Effort:** `Medium` | **Size Impact:** `+0 MB`
- **Failure Mechanism:**
  1. `dst_fmt == FileFormat.BMP` writes `RGBA` directly instead of calling `composite_rgb_white(img)`, causing black backgrounds in standard Windows viewers.
  2. 16-bit grayscale (`I;16`) TIFF/PNG files clip to white or fail when converted via `.convert("RGB")`.
  3. `CMYK` images converted via `.convert("RGB")` without `PIL.ImageCms` ICC transform suffer severe neon color distortion.
  4. Animated `GIF` / animated `WEBP` files converted to `WEBP`/`GIF`/`TIFF` silently discard frames 2..N because `load_oriented_image()` reads only frame 0.
- **Offline Fix:** Composite `BMP` onto white (`composite_rgb_white`), scale `I;16` via `point(lambda v: v >> 8, mode="L")`, apply `ImageCms.profileToProfile` when `CMYK` + `icc_profile` exist, and preserve all frames (`ImageSequence.Iterator`) when both source and target support animation/multi-frame (`GIF ↔ WEBP ↔ TIFF`).

#### `FIX-13` — `Images → PDF` Creates Giant 55-Inch Pages & Bloats File Sizes
- **Location:** `app/core/converters/image.py` (`save_images_to_pdf`, L127–139) & `app/core/merger.py` (`_merge_to_pdf`, L124–138)
- **Severity:** `High` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** Sets `rect = pymupdf.Rect(0, 0, width, height)` (1 pixel = 1 pt = 72 DPI), turning a 4000×3000px photo into a 55×41-inch PDF page that breaks printing and dwarfs A4 pages during mixed merges. Always embeds lossless PNG even in `Balanced`/`Compact` mode, inflating 15 MB of JPEGs into a 90+ MB PDF.
- **Offline Fix:** Scale page rect using DPI / A4 fit-to-page option, and embed optimized JPEG streams when `quality_preset` is `Balanced`/`Compact` (keeping lossless PNG for `Original` or transparent images).

#### `FIX-14` — `ICO` Export Missing `24×24` Frame & Multi-Image Merge to `.ico` Drops Images 2..N
- **Location:** `app/core/converters/image.py` (`ICO_STANDARD_SIZES`, L25) & `app/core/merger.py` (`_merge_images`, L333–341)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `ICO_STANDARD_SIZES` omits `(24, 24)` (used by Windows Explorer/taskbar at 150% DPI). `_merge_images(..., FileFormat.ICO)` uses only `loaded_images[0]` and silently ignores images 2..N.
- **Offline Fix:** Add `(24, 24)` to `ICO_STANDARD_SIZES` and remove `ICO` from multi-image merge targets (or pack each queued image as its matching icon resolution frame).

#### `FIX-15` — `_webp_save_kwargs()` Logic Bug Forces Lossless WebP Bloat
- **Location:** `app/core/converters/image.py` (`_webp_save_kwargs`, L159)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `options.webp_lossless or True` always evaluates to `True`, ignoring `ConversionOptions.webp_lossless = False` and making `JPG → WEBP` at `Original` 3–5× larger than the source JPEG.
- **Offline Fix:** Respect `options.webp_lossless` directly (defaulting to lossless only for lossless sources like PNG/BMP/TIFF or when `webp_lossless=True`, and high-quality lossy `quality=92` for JPEG sources).

---

### Media

#### `FIX-16` — `Video → Video` Crashes on Odd Dimensions, Drops Subtitles & Cryptic No-Audio Error
- **Location:** `app/core/converters/media.py` (`build_ffmpeg_args`, L210–242)
- **Severity:** `High` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `libx264` + `-pix_fmt yuv420p` requires even width and height, yet `pad=ceil(iw/2)*2:ceil(ih/2)*2` is only applied to `GIF → Video`—screen recordings with odd dimensions (e.g., `1365×768`) crash FFmpeg. Default stream mapping also drops subtitles/secondary audio tracks on `MKV → MKV/MP4`, and extracting audio from a silent video surfaces raw FFmpeg stderr.
- **Offline Fix:** Append `scale=trunc(iw/2)*2:trunc(ih/2)*2` (or `pad=ceil(iw/2)*2:ceil(ih/2)*2`) on all `libx264` encodes, map optional streams (`-map 0:v:0 -map 0:a? -map 0:s?` with `-c:s mov_text` for MP4 / `-c:s copy` for MKV), and probe for audio stream presence before `Video → Audio` with a clear error if none exists.

#### `FIX-17` — `_merge_media()` Crashes on Mixed-Resolution, Mixed-FPS, or Silent Clips
- **Location:** `app/core/merger.py` (`_merge_media`, L391–411)
- **Severity:** `High` | **Effort:** `Medium` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** `concat=n={n}:v=1:a=1` fails immediately if two clips differ in resolution (e.g., 1080p + 720p), SAR, or frame rate, or if any clip lacks an audio stream. Output MP4/MOV also omits `-movflags +faststart`.
- **Offline Fix:** Probe clip dimensions/audio via `ffprobe`, normalize each video input with `scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30`, synthesize silent audio (`anullsrc`) for silent clips when merging with audio clips, and add `-movflags +faststart` for MP4/MOV.

---

### Core Pipeline, Reliability & Performance

#### `FIX-18` — Watch Folder File-Lock Race, Thread Memory Leak & Self-Trigger Loop
- **Location:** `app/core/watch_folder.py` (`_check_pending_stability`, L101–128) & `app/ui/main_window.py` (`_on_watch_file_ready`, L670–699)
- **Severity:** `High` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:**
  1. Never verifies exclusive/read-openability or ignores browser partial download suffixes (`.crdownload`, `.part`, `.tmp`, `.download`), risking premature reads on slow network/browser writes.
  2. `MainWindow._watch_threads.append((thread, worker))` never removes finished tuples, leaking memory indefinitely during long Watch Folder sessions.
  3. Setting Watch Output Folder == Watch Input Folder causes converted files to re-trigger `directoryChanged` in a loop.
- **Offline Fix:** Skip partial-download extensions, probe `path.open("rb")` before emitting `file_ready`, prune finished entries from `self._watch_threads` on `thread.finished`, and register Watch Folder output paths in `watch_service._seen_files`.

#### `FIX-19` — Unbounded `%APPDATA%\NexoConvertor\clipboard_staging\` Disk Growth
- **Location:** `app/core/clipboard_intake.py` (`_unique_staged_file`, L35–38)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:** Every `Ctrl+V` paste writes a permanent file into `%APPDATA%\NexoConvertor\clipboard_staging\` that is never deleted.
- **Offline Fix:** Prune staged files older than 24 hours on startup (or clean staging directory on app quit once no jobs are active).

#### `FIX-20` — Deferred Parallel UI Updates & Ignored Per-PDF Inline Page Ranges
- **Location:** `app/core/worker.py` (`_run_separate`, L216–240) & `app/ui/main_window.py` (`start_conversion`, L556–558)
- **Severity:** `Medium` | **Effort:** `Low` | **Size Impact:** `+0 MB`
- **Failure Mechanism:**
  1. In `ThreadPoolExecutor` mode, `item_finished` is only emitted after `as_completed` finishes every file in the batch, leaving finished rows stuck at `99%` until the slowest file completes.
  2. Each PDF row displays its own inline `Pages` input (`QueueItem.page_range`), but `start_conversion()` reads only `first_inline_page_range()`, silently ignoring custom ranges entered on PDF #2, #3, etc.
- **Offline Fix:** Emit `item_finished` immediately inside the `as_completed` loop as each future finishes, and pass a `per_file_page_ranges: dict[str, str]` map on `ConversionOptions` so every queued PDF honors its own inline `Pages` spec.

---

## Part 3 — Benchmarked Offline Feature Proposals (`FEAT-01` – `FEAT-10`)

| ID | Feature | Benchmark Reference | Offline Engine / Library | Installer Size Impact | Priority | Effort |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: |
| **FEAT-01** | **PDF Split & Burst Modes** (split every page, every *N* pages, or by ranges `1-3; 4-6`) | PDFsam / iLovePDF / Stirling-PDF | `pymupdf` (bundled) | `+0 MB` | **P0** | Low |
| **FEAT-02** | **PDF Protect (AES-256 Encrypt) & Permanent Unlock** (save unlocked copy) | Stirling-PDF / iLovePDF | `pymupdf` (bundled) | `+0 MB` | **P0** | Low |
| **FEAT-03** | **PDF Page Rotate (90°/180°/270°) & Delete Pages** | PDFsam / Stirling-PDF | `pymupdf` (bundled) | `+0 MB` | **P0** | Low |
| **FEAT-04** | **Searchable PDF Output** (invisible Arabic+English OCR text layer over scanned PDFs) | Stirling-PDF / OCRmyPDF | Tesseract `pdf` + `pymupdf` | `+0 MB` | **P1** | Medium |
| **FEAT-05** | **3-Tier PDF Compression** with explicit DPI (`72/150/300`), Grayscale & Strip-Metadata | iLovePDF / Stirling-PDF | `pymupdf` + `Pillow` (bundled) | `+0 MB` | **P1** | Low |
| **FEAT-06** | **Offline PDF Watermark & Page Numbers** (`Page X of Y` footers / diagonal stamp) | Stirling-PDF / iLovePDF | `pymupdf` vector draw (bundled) | `+0 MB` | **P1** | Low |
| **FEAT-07** | **Image Strip EXIF/GPS Metadata, Quality Slider & PNG-8 Quantize** | File Converter (Tichau) | `Pillow` (bundled) | `+0 MB` | **P1** | Low |
| **FEAT-08** | **Audio/Video Trim (Start/End), Mute Audio (`-an`) & Thumbnail Extract** | File Converter / FFmpeg | Local `ffmpeg` | `+0 MB` | **P1** | Medium |
| **FEAT-09** | **Data Export Controls** (CSV delimiter `,` / `;` / `\t`, UTF-8 BOM toggle, JSONL/Minified) | Pandoc / Data Tools | `pandas` / `json` (bundled) | `+0 MB` | **P2** | Low |
| **FEAT-10** | **Modern Format Expansion** (`HEIC/AVIF` iPhone photos, `SVG → PNG/PDF`, `EPUB → PDF/MD`) | File Converter / Pandoc | `pillow-heif` / `QtSvg` / `zipfile` | `+0–4 MB` | **P2** | Medium |

---

## Part 4 — Standout UX/UI Proposals (`UX-01` – `UX-08`)

All proposals preserve NexoConvertor's exact **Monochrome Obsidian & Titanium (Dark)** / **Studio Platinum (Light)** minimalist identity and 3-part layout:

| ID | UX/UI Improvement | Reference Inspiration | Why It's Genuinely Better & How It Fits NexoConvertor | Priority | Effort |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **UX-01** | **Real-Time Per-Row Size Delta Pill & `Retry Failed` Button** | File Converter / iLovePDF | Immediately shows `4.8 MB → 1.2 MB (-75%)` on each finished queue card as it completes, plus a one-click `Retry Failed` pill on partial batch failures so users don't rebuild the queue. | **P0** | Low |
| **UX-02** | **Visual PDF Thumbnail Grid & Click-to-Select/Rotate in Preview** | PDFsam / iLovePDF | Upgrades `QuickPreviewDialog` for PDFs from plain-text dump to rendered page thumbnails (`pymupdf` low-DPI pixmaps) where clicking toggles pages or rotates them, syncing directly to the inline `Pages` field. | **P0** | Medium |
| **UX-03** | **Inline Editable Merged Output Filename Field** | PDFsam / iLovePDF | Reveals a sleek compact filename input (`merged_output`) inside the Action Bar only when **Merge into Single File** is active, avoiding silent `<first>_merged.ext` naming. | **P1** | Low |
| **UX-04** | **Full-Window Frosted Drag-and-Drop Overlay** | iLovePDF | When files are already queued, dragging additional files anywhere over the window displays a subtle translucent Obsidian/Platinum `"Drop to add to queue"` veil instead of requiring precise drops inside the table. | **P1** | Low |
| **UX-05** | **Inline PDF Page-Count Pill (`24 pp`) & Live Range Validation** | PDFsam | Shows total pages beside the inline `Pages` input and highlights out-of-bounds ranges (e.g., `1-99` on a 10-page PDF) with a subtle error border + tooltip before clicking Convert. | **P1** | Low |
| **UX-06** | **Per-Row `Reveal Output (↗)` Action on Completed Cards** | File Converter | After `Convert Separately` finishes 5 files, lets users jump straight to any individual output file in Explorer—not just `outputs[0]`. | **P1** | Low |
| **UX-07** | **Proactive Inline Missing-Engine Pill with Copy-Command Button** | File Converter | If media/scanned files are queued without FFmpeg/Tesseract, shows a subtle non-blocking inline notice with a 1-click **Copy Install Command** button instead of surprising the user with a modal after clicking Convert. | **P2** | Low |
| **UX-08** | **Pin / Remember Last Output Folder Toggle** | PDFsam | Optional setting in the Settings drawer to remember the last chosen output folder across sessions (while keeping `"Same folder as source"` as the clean default). | **P2** | Low |
