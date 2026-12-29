# Changelog

All notable changes to **NexoConvertor** are documented in this file.

## [1.1.0] — 2026-12-29

### Quality & Conversion Engine Fixes (`FIX-01` – `FIX-20`)
- **Documents & OCR:**
  - Replaced blocking `pytesseract` calls and global `TESSDATA_PREFIX` mutation with isolated per-process `subprocess.Popen` execution, responsive cancellation, TSV confidence filtering, and clean subprocess termination on app exit (`FIX-01`).
  - Improved DOCX extraction: deduplicated merged table cells via `_tc` XML identity, preserved bold/italic/monospace inline styles in Markdown, and extracted inline images for HTML/PDF outputs (`FIX-02`).
  - Marshaled `render_html_to_pdf()` onto the Qt GUI main thread via `BlockingQueuedConnection` when invoked from worker threads and improved table wrapping (`FIX-03`).
  - Fixed RTL table cell alignment across Document and Data HTML/PDF outputs (`text-align: start` + explicit `table[dir="rtl"]` right alignment) (`FIX-04`).
  - Preserved PDF image transparency (`/SMask` & alpha channels) during PDF optimization (`FIX-05`).
  - Raised clear errors on empty/script-only `HTML → MD` conversions (`FIX-06`).
  - Added native RTF heading sizing (`\b\fs32`/`\fs28`/`\fs24`) and RTF table control sequences (`\trowd`/`\cellx`/`\cell`) (`FIX-07`).
  - Improved PDF-to-Markdown table cell span reconstruction, nested table deduplication, Arabic Presentation Form / reversed RTL restoration, chart OCR noise filtering, and split-heading merging.
- **Data:**
  - Enabled UTF-8 BOM (`utf-8-sig`) by default for Excel-safe Arabic CSV exports (`FIX-08`) and added automatic CSV delimiter detection (`,`, `;`, `\t`, `|`) (`FIX-09`).
  - Added recursive XML child/attribute flattening (`parent.child`, `@attr`, and JSON arrays for repeated sibling tags) (`FIX-10`).
  - Sampled the first 1,000 rows for XLSX column widths and enabled `openpyxl` `write_only=True` streaming for sheets exceeding 20,000 rows (`FIX-11`).
- **Images:**
  - Composited `RGBA → BMP` cleanly onto white, added 16-bit grayscale (`I;16`) linear scaling, ICC-aware `CMYK → sRGB` conversion, and multi-frame animation preservation for `GIF ↔ WEBP ↔ TIFF` (`FIX-12`).
  - Added DPI/A4 fit-to-page scaling and preset JPEG stream embedding for `Images → PDF` (`FIX-13`).
  - Added `(24, 24)` to `ICO_STANDARD_SIZES` (7 frames) and excluded `ICO` from multi-image merge targets (`FIX-14`).
  - Fixed WebP lossless flag precedence for JPEG vs. lossless inputs (`FIX-15`).
- **Media:**
  - Enforced even dimensions on all `libx264` encodes, preserved optional audio/subtitle tracks, and probed audio track presence before `Video → Audio` extraction (`FIX-16`).
  - Normalized mixed resolution/SAR/FPS clips, synthesized `anullsrc` silence for mixed audio/silent merges, and added `-movflags +faststart` for MP4/MOV (`FIX-17`).
- **Pipeline Reliability:**
  - Hardened Watch Folder against partial-download suffixes (`.crdownload`, `.part`, `.tmp`, `.download`), read-lock checks, output anti-loop tracking, and thread cleanup (`FIX-18`).
  - Added automatic 24h pruning of `%APPDATA%\NexoConvertor\clipboard_staging\` on startup (`FIX-19`).
  - Streamed `item_finished` results immediately inside parallel `as_completed` runs and added per-file inline PDF page ranges (`FIX-20`).

### New Offline Features (`FEAT-01` – `FEAT-07`, `FEAT-09`, `FEAT-10`)
- **PDF Suite:** Split/Burst modes (`every_page`, `every_n`, custom semicolon ranges), AES-256 Encrypt & Permanent Unlock, Global/Per-Page Rotate (`90°`/`180°`/`270°`), Searchable PDF OCR output (invisible Arabic+English text layer), 3-Tier DPI compression (`72`/`150`/`300`) + Grayscale + Strip Metadata, and diagonal vector Watermark & `Page X of Y` footers.
- **Image Privacy & Quality:** Strip EXIF/GPS metadata, custom Quality override slider/spinbox, and PNG-8 quantization.
- **Data Export Controls:** Configurable CSV delimiter (`,`, `;`, `\t`), UTF-8 BOM toggle, and Pretty/Minified/JSONL JSON output modes.
- **Modern Formats:** Added `HEIC`/`AVIF` (`pillow-heif`), `SVG → PNG/JPG/WEBP/PDF` (`PySide6.QtSvg`), and `EPUB → PDF/MD/TXT/HTML/DOCX` (stdlib `zipfile`).

### UX, Performance & Windows Power-User Upgrades (`UX-01` – `UX-08`)
- Added real-time per-row size delta pills (`4.8 MB → 1.2 MB (-75%)`), one-click **Retry Failed**, and per-row **Reveal Output (`↗`)** buttons.
- Upgraded `QuickPreviewDialog` with an **asynchronous, lazy-loaded PDF Thumbnail Grid** supporting click-to-toggle page inclusion and `+90°` per-page rotation with instant cancellation and zero handle leaks on close.
- Added inline editable Merged Output Filename (Merge mode only), full-window frosted Drag-and-Drop Overlay, async PDF page-count pills (`24 pp`) with live range validation, proactive missing-engine pill with 1-click **Copy Install Command**, and **Remember Last Output Folder** in Settings.
- Added **Output Naming Patterns** (`{name}`, `{ext}`, `{date}`, `{time}`, `{index}`), **Expanded Presets** (100% backward-compatible with v1.0.0), manual opt-in **Check for Updates** button in Settings, checked-by-default Windows Explorer Right-Click Menu task in Inno Setup, and **Portable ZIP + `SHA256SUMS.txt`** release packaging.

## [1.0.0] — 2026-12-28
- Initial offline Windows release featuring Documents, Data, Images, and Media conversions, Multi-File Merging, bilingual Arabic/English Tesseract OCR, Watch Folder, Quick Presets, Monochrome Obsidian & Titanium / Studio Platinum UI, and fast `--onedir` Inno Setup installer.
