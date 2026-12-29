# NexoConvertor — Master Architecture & Implementation Plan

> **Status:** Phase 1 Complete (Architecture, Dependencies & Brand Assets). Awaiting `"Proceed"` before Phase 2 implementation.

---

## 1. Executive Overview & Global Engineering Constraints

**NexoConvertor** is a 100% offline Windows 10/11 desktop utility for lossless single-file format conversion and deterministic multi-file-to-single-file merging across Documents, Tabular/Structured Data, Images, and Audio/Video Media.

### Non-Negotiable Engineering Constraints
- **Target Platform:** Windows 10/11 (64-bit), Python 3.11+ (verified on Python 3.14.2), PySide6 / Qt6.
- **100% Offline Execution:** Zero cloud APIs, zero telemetry, zero paid SDKs, and zero runtime network calls.
- **Standalone `.exe` Packaging Readiness:**
  - All asset, icon, and bundled binary lookups route through a single `sys._MEIPASS`-aware resolver in `app/config.py`.
  - `main.py` calls `ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NexoConvertor.Desktop.App.1")` prior to `QApplication` initialization so Windows 10/11 binds `app/assets/logo.ico` cleanly to the taskbar and Alt+Tab switcher.
  - All FFmpeg subprocesses launch with `subprocess.CREATE_NO_WINDOW` so zero flashing black console windows appear in GUI `.exe` builds.
- **Strict Content Fidelity Invariant (Zero Additions, Zero Omissions):**
  - Conversions and merges **never** inject unsolicited filenames, headers, timestamps, watermarks, AI commentary, or automatic page numbers.
  - Full UTF-8 support with BOM-safe decoding, targeted PDF Presentation-Form restoration, and per-paragraph Arabic RTL / English LTR directionality preservation.
- **Atomic File Safety:** Every conversion and merge writes to a sibling temporary file (`.nexo_tmp_<uuid>.<ext>`) and commits via `os.replace()` only after verifying non-empty output. Source files are never overwritten; failed or cancelled jobs remove temp files immediately.

---

## 2. Brand Identity & Classic-Modern Hybrid Design System

### 2.1 Reference Visual DNA (`F:\logo_designs\N_logos` & User Desktop Icon Spec)
Combining the 3D folded-ribbon DNA from `F:\logo_designs\N_logos` (`images.jpg`, `images (1).jpg`, `images (4).jpg`) with the user's borderless Windows desktop shortcut direction:
1. **Borderless Transparent Silhouette:** **Zero outer box, squircle, frame, or border** (`alpha = 0` outside the glyph) so the free-standing `"N"` floats directly on Windows desktop wallpapers, File Explorer, taskbar, and UI headers.
2. **Sculpted 3D Black Material:** Physically accurate axonometric 3D extrusion ($\vec{E} = (+26, +22)$) in obsidian/anodized black (`#030405`–`#353B48`) with folded-ribbon cast depth shadows separating the foreground diagonal bar from the recessed vertical pillars.
3. **Dark-Wallpaper Visibility:** Crisp 10-unit top-left machined metallic chamfer bevels (`#7A8499` → `#3E4554`) ensure the 3D black `"N"` remains sharp and legible on both pitch-dark starry desktop wallpapers and light Alabaster (`#F6F4EF`) UI surfaces.

### 2.2 Emblem Assets (`scripts/generate_logo.py`)
- `app/assets/logo.svg`: Pure vector `512×512` borderless 3D Black `"N"` emblem on a 100% transparent canvas.
- `app/assets/logo.ico`: 6-frame multi-resolution Windows icon (`16, 32, 48, 64, 128, 256px`) rendered via `PySide6.QtSvg.QSvgRenderer` at 4× supersampling and downsampled with Pillow Lanczos, preserving full alpha transparency around the glyph.

### 2.3 Classic-Modern Hybrid UI Design Tokens

| Token Role | Light Mode (`Alabaster Heritage`) | Dark Mode (`Dark Slate Atelier`) | Usage |
| :--- | :--- | :--- | :--- |
| `bg_canvas` | `#F6F4EF` (Alabaster) | `#16181D` (Dark Slate) | Main window canvas background |
| `bg_surface` | `#FFFFFF` (Pure White) | `#1C222D` (Charcoal Navy) | Elevated cards, queue table, inspector panel |
| `bg_subtle` | `#EFECE4` (Warm Ivory) | `#232A37` (Midnight Slate) | Row hover, inactive pills, secondary fills |
| `border_hairline` | `#DFDAD0` (`1px solid`) | `#2C3342` (`1px solid`) | Architectural structural dividers & card borders |
| `text_primary` | `#1E2126` (Deep Ink) | `#F6F4EF` (Warm Alabaster) | Primary headings, filenames, labels |
| `text_secondary` | `#5C626D` (Slate Graphite) | `#9BA2B0` (Muted Pewter) | Metadata, sizes, hints, secondary captions |
| `brand_navy` | `#1C222D` (Charcoal Navy) | `#1C222D` (Charcoal Navy) | Brand crest field & dark chrome accents |
| `accent_brass` | `#B5945B` (Antique Brass) | `#B5945B` (Antique Brass) | Primary CTA, active drop border, focus ring |
| `accent_brass_hover` | `#9E7F49` (Burnished Brass) | `#C8A86E` (Warm Brass) | Hover / active states on primary actions |
| `accent_brass_tint` | `#F3EDE1` | `#2A2722` | Selected row / active mode pill subtle tint |
| `status_success` | `#2E6B4E` (bg `#EAF3EE`) | `#58A882` (bg `#1B2D25`) | Completed conversion badge |
| `status_warning` | `#9A6B21` (bg `#F8F1E3`) | `#D4A04A` (bg `#2D261A`) | Missing FFmpeg or schema warning |
| `status_error` | `#A63A3A` (bg `#F9ECEC`) | `#D46A6A` (bg `#2E1D1E`) | Validation or conversion failure badge |

### 2.4 Typography & Desktop Window Ergonomics
- **Wordmark, Section Headers & Dialog Titles:** `Georgia`, `"Times New Roman"`, `serif`.
- **UI Controls, Queue Table, Badges & Counters:** `Segoe UI`, `sans-serif` (tabular numerals for file sizes, progress percentages, and elapsed durations).
- **Technical Diagnostic Drawer:** `Consolas`, `monospace`.
- **Window Architecture:**
  - **Top Engraved Header Bar:** `logo.svg` emblem + `Georgia` `"NexoConvertor"` wordmark + offline FFmpeg readiness badge + Light/Dark theme toggle.
  - **Left/Center Workspace (65%):** Hairline drag-and-drop intake zone + Reorderable Queue Table (`#`, File Name, Format Badge, Size, Status/Progress) with drag-reorder, Move Up/Down, Remove, Clear, and keyboard shortcuts (`Ctrl+O`, `Delete`, `Alt+Up`/`Alt+Down`, `Ctrl+Return`).
  - **Right Inspector Rail (35%):** Mode toggle (`Convert Individually` vs `Merge Queue into Single File`), dynamically filtered Target Format selector, Output Folder picker & filename collision rule (safe `_1` suffix by default; never overwrites source), format-specific lossless options, and primary Antique Brass CTA.
  - **Bottom Collapsible Drawer:** Non-intrusive summary banner with `"Open Output Folder"` button and expandable diagnostic log.

---

## 3. Directory Tree & File Responsibility Map

```text
NexoConvertor/
├── PLAN.md                          # Master architecture specification, matrices & UI tokens
├── requirements.txt                 # Pinned offline Windows Python 3.11+ dependencies
├── NexoConvertor.spec               # PyInstaller Windows .exe build spec (bundles logo.ico & assets)
├── main.py                          # Entry point: High-DPI, AppUserModelID, QApplication & MainWindow bootstrap
├── scripts/
│   └── generate_logo.py             # Deterministic SVG + 6-frame Windows ICO generator
├── app/
│   ├── __init__.py                  # Application metadata & semantic version
│   ├── config.py                    # Constants, sys._MEIPASS asset resolver, RotatingFileHandler logs/app.log
│   ├── assets/
│   │   ├── logo.svg                 # Master 512x512 vector emblem (#1C222D & #B5945B)
│   │   └── logo.ico                 # Multi-size Windows icon (16, 32, 48, 64, 128, 256px)
│   ├── core/
│   │   ├── __init__.py
│   │   ├── models.py                # Enums & immutable dataclasses: FormatCategory, FileFormat, QueueItem, ConversionOptions, ConversionJob, ConversionResult, BatchSummary
│   │   ├── matrix.py                # Authoritative Single-File Conversion Graph & Multi-File Merge Target Intersection Resolver
│   │   ├── text_fidelity.py         # BOM-safe UTF-8 reader, targeted PDF Presentation-Form normalizer, Arabic RTL/LTR paragraph detector, XML/Markdown/RTF escaping helpers
│   │   ├── ffmpeg_locator.py        # Offline ffmpeg.exe / ffprobe.exe discovery (./bin -> sys._MEIPASS/bin -> PATH) & capability probe
│   │   ├── merger.py                # Deterministic Multi-File-to-Single-File Merge Engine preserving exact queue order & strict content fidelity
│   │   ├── worker.py                # Non-blocking QThread + ConversionWorker(QObject) with progress signals, cancellation & structured error reporting
│   │   └── converters/
│   │       ├── __init__.py          # Converter registry & format dispatcher
│   │       ├── base.py              # BaseConverter ABC, atomic sibling temp-file context manager, safe collision-free output path resolver
│   │       ├── document.py          # PDF, DOCX, MD, TXT, HTML, RTF converter + Qt6 DirectWrite QTextDocument/QPdfWriter PDF engine
│   │       ├── data.py              # CSV, XLSX, JSON, XML, MD lossless tabular & hierarchical converter
│   │       ├── image.py             # PNG, JPG/JPEG, WEBP, BMP, TIFF, ICO, PDF raster & multi-frame converter
│   │       └── media.py             # MP4, MKV, MOV, AVI, GIF, MP3, WAV, FLAC, OGG offline FFmpeg converter with real-time progress
│   └── ui/
│       ├── __init__.py
│       ├── theme.py                 # Light/Dark token dataclasses & complete Qt6 QSS generator
│       ├── main_window.py           # Main desktop shell coordinating header, queue panel, inspector, worker & status bar
│       └── widgets/
│           ├── __init__.py
│           ├── drop_zone.py         # Drag-and-drop file/folder intake widget with Antique Brass active focus border
│           ├── queue_table.py       # Reorderable queue table (exact row index governs merge order)
│           ├── control_panel.py     # Mode switch, valid target format selector, output directory & options panel
│           └── toast_log.py         # Summary banner, "Open Output Folder" trigger & collapsible Consolas log drawer
└── tests/
    ├── conftest.py                  # Shared headless QGuiApplication fixture & bilingual Arabic/English, tabular, raster, synthetic media fixtures
    ├── test_logo_assets.py          # Validates logo.svg tokens/XML & logo.ico 6-frame dimensions
    ├── test_matrix.py               # Validates single-file graph & mixed-queue merge target intersections
    ├── test_document_converter.py   # Verifies zero-addition/zero-omission round-trips & Arabic RTL/LTR preservation
    ├── test_data_converter.py       # Verifies leading-zero safety, multi-sheet XLSX, Arabic XML headers & GFM tables
    ├── test_image_converter.py      # Verifies EXIF transpose, RGBA->JPEG white compositing, square ICO padding & Image->PDF
    ├── test_media_converter.py      # Verifies FFmpeg argument builders, progress parser & offline media conversions
    └── test_merger.py               # Verifies exact queue order & fidelity across all 5 merge families
```

---

## 4. Lossless Single-File Conversion Matrix & Pitfall Mitigations

### 4.1 Documents (`PDF, DOCX, MD, TXT, HTML, RTF` + `PDF -> Image`)
- **Supported Edges:** Full 6×5 all-to-all conversion among `{PDF, DOCX, MD, TXT, HTML, RTF}`, plus `PDF -> PNG, JPG/JPEG, WEBP, BMP, TIFF` (300 DPI default via `pymupdf` `page.get_pixmap(dpi=dpi)`).
- **Verified Windows API Decisions & Pitfalls Solved:**
  1. **HTML/MD/TXT/DOCX/RTF -> PDF via Qt6 DirectWrite (`QTextDocument` + `QPdfWriter` + `QPainter`):**
     - *Pitfall avoided:* `WeasyPrint` crashes on Windows without GTK3 (`libgobject-2.0-0`), and `QTextDocument.print_(writer)` injects an unsolicited page number (`"1"`) at the bottom of pages.
     - *Solution:* Render pages explicitly via `doc.setPageSize(...)` and `doc.drawContents(painter, clip_rect)` in a page loop (`writer.newPage()`). Confirmed thread-safe inside `QThread`, 100% offline, zero external DLLs, native Windows DirectWrite/HarfBuzz Arabic RTL shaping, and zero injected page numbers.
  2. **PyMuPDF 2.x Canonical API:** Always `import pymupdf` (never deprecated `import fitz`).
  3. **Targeted Presentation-Form Unicode Restoration (`text_fidelity.py`):**
     - *Pitfall avoided:* Global `unicodedata.normalize("NFKC", text)` mutates mathematical superscripts/fractions (`²` → `2`, `½` → `1/2`).
     - *Solution:* Apply `NFKC` **only** to PDF glyph presentation ranges (`\uFB00-\uFB06` Latin ligatures, `\uFB50-\uFDFF` and `\uFE70-\uFEFF` Arabic Presentation Forms A/B), restoring canonical Arabic/Latin codepoints while leaving math symbols intact.
  4. **Sequential DOCX Body Order:** Use `python-docx >= 1.1.2`'s `doc.iter_inner_content()` to iterate `Paragraph` and `Table` elements in true document order (never separate `doc.paragraphs` + `doc.tables`).
  5. **Bidirectional RTL/LTR Fidelity:** Detect dominant script direction per paragraph via `unicodedata.bidirectional`. Emit `dir="rtl"` in HTML, `<w:bidi w:val="1"/>` + `w:cs` font binding in DOCX, and `\rtlpar` / `\ltrpar` resets + signed 16-bit Unicode `\uc1\uN?` escapes in RTF.

### 4.2 Data (`CSV, XLSX, JSON, XML, MD`)
- **Supported Edges:** Full 5×4 all-to-all conversion among `{CSV, XLSX, JSON, XML, MD}` (plus optional tabular export to `HTML`/`TXT`/`PDF`).
- **Verified Fidelity Mitigations:**
  1. **Leading Zeros & Literal `"NA"` Safety:** Read raw string tables with `dtype=str, keep_default_na=False` so IDs/ZIPs like `"00123"` never mutate to `123` and literal `"NA"`/`"null"` never silently vanish into `NaN`.
  2. **Multi-Sheet `XLSX` Preservation:** Single-sheet exports `list[dict]` in JSON; multi-sheet workbooks export `{sheet_name: list[dict]}` in JSON, `<workbook><sheet name="...">` in XML, and `## SheetName` sections in MD so zero sheets are dropped.
  3. **Valid XML for Arabic & Spaced Headers:** Use `<row><field name="اسم العميل">...</field></row>` via `lxml.etree` whenever column names are not valid ASCII XML NCNames, preserving exact column headers without XML syntax errors.
  4. **GFM Pipe-Table Escaping & Round-Trip Parsing:** Escape literal `|` as `\|` and embedded newlines as `<br>` when exporting to MD, and parse GFM pipe tables cleanly back into `DataFrame`s on `MD -> CSV/XLSX/JSON/XML`.
  5. **UTF-8 Encoding:** Pure UTF-8 output by default, BOM-tolerant (`utf-8-sig`) on read, with an optional `"Excel UTF-8 BOM"` toggle for `-> CSV`.

### 4.3 Images (`PNG, JPG/JPEG, WEBP, BMP, TIFF, ICO, PDF`)
- **Supported Edges:** Full 7×6 all-to-all conversion (`JPG` and `JPEG` share the JPEG encoder while preserving the user's chosen output extension).
- **Verified Fidelity Mitigations:**
  1. **EXIF Orientation:** Always apply `ImageOps.exif_transpose(img)` on load so portrait photos never rotate incorrectly.
  2. **Alpha Transparency Compositing:** Preserve RGBA natively for `PNG, WEBP, TIFF, ICO, BMP`; composite cleanly over pure white `#FFFFFF` before converting to `RGB` for `JPG/JPEG` (preventing Pillow `RGBA -> JPEG` crashes or black backgrounds).
  3. **Aspect-Ratio-Safe `-> ICO`:** Pad non-square images onto a centered transparent square canvas before generating `[16, 32, 48, 64, 128, 256]` Lanczos frames.
  4. **Lossless `Image -> PDF`:** Embed images at native resolution via `pymupdf` without forced lossy recompression.

### 4.4 Media (`MP4, MKV, MOV, AVI, GIF, MP3, WAV, FLAC, OGG` via Offline FFmpeg)
- **Supported Edges:**
  - Video ↔ Video (`MP4, MKV, MOV, AVI`): Fast-path `-c copy` stream copy when codecs are container-compatible; automatic fallback to high-fidelity `libx264 -crf 18 -preset medium -pix_fmt yuv420p` + `aac -b:a 192k` (`mpeg4 -qscale:v 2` + `libmp3lame` for AVI), preserving metadata (`-map_metadata 0`) and `-movflags +faststart`.
  - Video → Audio (`MP4/MKV/MOV/AVI -> MP3/WAV/FLAC/OGG`): Clean `-vn` audio extraction.
  - Audio ↔ Audio (`MP3, WAV, FLAC, OGG`): Full all-to-all matrix (`pcm_s16le` WAV, lossless `flac`, `libmp3lame -q:a 0`, `libvorbis -q:a 6`) with `-map_metadata 0`.
  - Video ↔ `GIF`: Single-pass `split` + `palettegen=stats_mode=diff` + `paletteuse=dither=bayer:bayer_scale=5` for Video → GIF; automatic even-dimension padding (`pad=ceil(iw/2)*2:ceil(ih/2)*2`) for `GIF -> MP4/MKV/MOV/AVI` so odd-pixel GIFs never fail `yuv420p` encoding.
- **Subprocess Discipline:** `subprocess.CREATE_NO_WINDOW`, `-hide_banner -nostdin -y -progress pipe:1`, `ffprobe` duration lookup for accurate 0–100% progress reporting, and clean `terminate()` + temp-file cleanup on user cancellation.

---

## 5. Deterministic Multi-File-to-Single-File Merge Pipeline (`app/core/merger.py`)

The queue table's exact row order `[item_0, item_1, ..., item_{n-1}]` is the sole authority for merge order. `matrix.get_valid_merge_targets(formats)` dynamically intersects supported merge families so the UI only offers valid targets for the active queue.

| Merge Family | Example Queues | Valid Single-File Targets | Fidelity & Ordering Guarantees |
| :--- | :--- | :--- | :--- |
| **1. Native PDF Assembly** | 3 PDFs; or mixed `DOCX + TXT + PNG + PDF` | `.pdf` | Pure PDFs use lossless vector `out_doc.insert_pdf(src_doc)`; non-PDF items render to intermediate PDFs in exact queue order with zero injected headers or page numbers. |
| **2. Unified Document Stream** | 3 PDFs → 1 `.md`; mixed `DOCX + TXT + MD` → 1 `.docx`/`.md`/`.html`/`.txt`/`.rtf` | `.md`, `.docx`, `.txt`, `.html`, `.rtf` | Strict zero-addition concatenation separated solely by native block boundaries (`\n\n` in `.txt`/`.md`, `<section dir="auto">` in `.html`, sequential body blocks in `.docx`, `\par` with `\rtlpar`/`\ltrpar` resets in `.rtf`). Optional user-opt-in separator defaulted **OFF**. |
| **3. Multi-Sheet & Tabular Data** | Multiple `CSV`s (or `CSV + JSON + XLSX`) → 1 `.xlsx` | `.xlsx`, `.csv`, `.json`, `.xml`, `.md` | `-> .xlsx` places each queued file on its own worksheet in queue order (31-char Excel-safe sanitized stem with `_2`, `_3` collision suffixes; multi-sheet `.xlsx` inputs preserve all sheets). Auto-fitted column widths without modifying a single cell value. |
| **4. Multi-Frame Image Stack** | Multiple `PNG/JPG/WEBP/BMP/TIFF` | `.pdf`, `.tiff`, `.gif`, `.ico` | Preserves exact queue order: one lossless page per image in `.pdf`, multi-page `.tiff` (`save_all=True`), animated `.gif` sequence, or `.ico`. |
| **5. Sequential Media Concat** | Multiple `MP4/MKV/MOV` or multiple `MP3/WAV/FLAC/OGG` | Matching video or audio format | Uses FFmpeg concat demuxer (`-f concat -safe 0 -c copy`) when stream parameters match, automatically falling back to normalized `filter_complex` `concat` when codecs/sample rates differ. |

---

## 6. Thread-Safe Worker & Atomic I/O Lifecycle (`app/core/worker.py` & `base.py`)

- **Worker Architecture:** `ConversionWorker(QObject)` executes inside a dedicated `QThread`, keeping the Qt6 UI event loop 100% responsive during heavy PDF/media operations.
- **Signals:**
  - `job_started(int total_items, str mode)`
  - `item_progress(int row_index, int percent, str stage)`
  - `item_finished(int row_index, object result)` (`ConversionResult`)
  - `batch_finished(object summary)` (`BatchSummary`)
  - `error_occurred(int row_index, str user_message, str traceback_detail)`
- **Cancellation:** Thread-safe `threading.Event` checked between files, between PDF pages, and during FFmpeg stdout progress reads; terminates active subprocesses cleanly and removes any `.nexo_tmp_*` staging file.
- **Logging:** Detailed stack traces write to local `logs/app.log` (`RotatingFileHandler`, 2 MB × 3 backups, UTF-8) while the UI displays concise, actionable error messages.

---

## 7. Phased Implementation Roadmap (Post-Approval)

- **Phase 2 — Core Engine & Single-File Converters:** Implement `app/config.py`, `models.py`, `matrix.py`, `text_fidelity.py`, `ffmpeg_locator.py`, `converters/base.py`, `document.py`, `data.py`, `image.py`, `media.py`, plus `tests/test_logo_assets.py`, `test_matrix.py`, `test_document_converter.py`, `test_data_converter.py`, `test_image_converter.py`, `test_media_converter.py`.
- **Phase 3 — Multi-File Merge Engine & Background Worker:** Implement `app/core/merger.py` and `app/core/worker.py` plus comprehensive `tests/test_merger.py` (3 PDFs → 1 `.md`, mixed Arabic+English DOCX/TXT → 1 `.pdf`/`.docx`/`.md`, multiple CSVs → 1 multi-sheet `.xlsx`, multi-image → 1 `.pdf`/`.tiff`).
- **Phase 4 — Classic-Modern Hybrid Desktop UI:** Implement `app/ui/theme.py`, `main_window.py`, `drop_zone.py`, `queue_table.py`, `control_panel.py`, `toast_log.py`, `main.py`, plus `pytest-qt` UI & signal tests.
- **Phase 5 — PyInstaller `.exe` Packaging & Verification:** Create `NexoConvertor.spec`, verify standalone `.exe` asset resolution & taskbar icon binding, and run full test suite + codebase hygiene audit.
