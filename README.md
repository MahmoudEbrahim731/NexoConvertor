<div align="center">

<img src="app/assets/logo.png" alt="NexoConvertor" width="96" />

# NexoConvertor

**100% offline Windows file converter, smart optimizer, and multi-file merger.**

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-12151C?style=flat-square&labelColor=262B36)
![Stack](https://img.shields.io/badge/Stack-Python%20%7C%20PySide6-12151C?style=flat-square&labelColor=262B36)
![Privacy](https://img.shields.io/badge/Privacy-100%25%20Offline-12151C?style=flat-square&labelColor=262B36)
![Version](https://img.shields.io/badge/Version-v1.1.0-12151C?style=flat-square&labelColor=262B36)

</div>

---

## Interface

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/Screenshot%202026-12-30%20000525.png" alt="Monochrome Obsidian (Dark)" width="100%" />
      <br />
      <sub><strong>Monochrome Obsidian (Dark)</strong></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/Screenshot%202026-12-30%20000449.png" alt="Studio Platinum (Light)" width="100%" />
      <br />
      <sub><strong>Studio Platinum (Light)</strong></sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/Screenshot%202026-12-29%20235427.png" alt="File Queue & Contextual PDF Options" width="100%" />
      <br />
      <sub><strong>File Queue &amp; Contextual PDF Options</strong></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/Screenshot%202026-12-29%20235541.png" alt="Format Selector & Watch Folder Drawer" width="100%" />
      <br />
      <sub><strong>Format Selector &amp; Watch Folder Drawer</strong></sub>
    </td>
  </tr>
</table>

---

## Key Features

### Supported Formats

| Category | Formats | Notes |
| :--- | :--- | :--- |
| **Documents** | `PDF`, `DOCX`, `MD`, `TXT`, `HTML`, `RTF`, `EPUB` | UTF-8 with Arabic RTL & English LTR fidelity, headings, lists, tables, and full offline PDF tools |
| **Data** | `CSV`, `XLSX`, `JSON`, `XML`, `MD` | Auto-sniffs CSV delimiters, Excel-safe UTF-8 BOM, JSONL/Minified JSON, streaming large XLSX |
| **Images** | `PNG`, `JPG` / `JPEG`, `WEBP`, `BMP`, `TIFF`, `ICO`, `HEIC`, `AVIF`, `SVG`, `PDF` | Pillow `LANCZOS` resampling, EXIF strip, PNG-8 quantize, animated GIF/WEBP/TIFF, A4/DPI PDF fit |
| **Media** | `MP4`, `MKV`, `MOV`, `AVI`, `GIF`, `MP3`, `WAV`, `FLAC`, `OGG` | Powered by local offline FFmpeg (auto-detected from `./bin/` or `PATH`) |

### Multi-File Merging, Offline PDF Suite & Smart Optimization
- **Exact Queue-Order Merging:** Combine multiple homogeneous or mixed files (e.g., multiple PDFs → single `.md` / `.pdf` / `.docx`, multiple CSVs → multi-sheet `.xlsx`, multiple images → multi-page `.pdf` / `.tiff` / `.gif`) in exact drag-and-drop sequence, with an inline editable merged filename field and optional `Include Source File Headers / Dividers` toggle.
- **Offline PDF Tools Suite:** Split/Burst PDFs (every page, every *N* pages, or custom semicolon ranges `1-3; 4-6`), AES-256 Encrypt & Permanent Unlock, Global & Per-Page Rotate (`90°`/`180°`/`270°`), Searchable PDF OCR layer, 3-tier DPI compression (`72`/`150`/`300`) + Grayscale + Strip Metadata, and diagonal vector Watermarks & `Page X of Y` footers.
- **Visual PDF Thumbnails & Live Page Ranges:** Double-click any queued PDF to toggle page inclusion or rotate individual pages in an async thumbnail grid; inline per-file PDF page-count pills (`24 pp`) validate ranges live before converting.
- **Smart Resize, Privacy & Naming Patterns:** Optional `Original (Lossless)`, `Balanced`, and `Compact` presets, EXIF/GPS stripping, PNG-8 quantization, custom quality overrides, and configurable Output Naming Patterns (`{name}`, `{ext}`, `{date}`, `{time}`, `{index}`).
- **Real-Time Per-Row Size Delta & Fidelity Report:** Displays per-row size deltas (`4.8 MB → 1.2 MB (-75%)`), per-row `Reveal Output (↗)` buttons, one-click `Retry Failed` on partial batches, and a dismissible Fidelity Report Badge.

### Workflow & Windows Integration
- **Effortless Intake:** Full-window frosted drag-and-drop overlay, or press `Ctrl+V` anywhere to paste screenshots, plain/rich text, or copied file paths directly into the queue.
- **Expanded Presets & Watch Folder:** Ships with built-in presets, saves all PDF/Image/Data/Naming options in custom presets (`%APPDATA%\NexoConvertor`), and includes an event-driven **Watch Folder** with 1.5s write-stability debouncing (~0% idle CPU).
- **Desktop Polish & Opt-In Update Check:** Monochrome **Obsidian & Titanium (Dark)** and **Studio Platinum (Light)** themes with native Windows title-bar syncing, Conversion History drawer, System Tray minimize, single-instance IPC, optional **Remember Last Output Folder**, Windows Explorer Right-Click menu, and a strictly manual opt-in **Check for Updates** button in Settings (zero background network calls).

<details>
<summary><strong>Keyboard Shortcuts</strong></summary>

| Shortcut | Action |
| :--- | :--- |
| `Ctrl+O` / `Ctrl+Shift+O` | Add files / Add folder |
| `Ctrl+V` | Paste image, text, or file paths from clipboard |
| `Alt+Up` / `Alt+Down` | Reorder selected file in queue |
| `Delete` | Remove selected file from queue |
| `Ctrl+Enter` | Start conversion or merge |
| `Ctrl+H` | Toggle Conversion History drawer |
| `Ctrl+T` | Toggle Light / Dark theme |
| `Ctrl+Shift+N` | Global hotkey to summon NexoConvertor |

</details>

---

## Bilingual OCR (Arabic & English)

NexoConvertor includes offline OCR for scanned PDFs and raster images using **Tesseract OCR** with pre-bundled `ara.traineddata` and `eng.traineddata` models in `app/assets/tessdata/`—requiring zero internet access and zero API keys.

- **Smart Scanned-Page Detection:** Text-based PDFs skip OCR automatically for maximum speed; only image-only/scanned pages are rendered at 300 DPI via PyMuPDF (no Poppler required), preprocessed with Pillow, and recognized on background worker threads with live per-page progress and cancel support.
- **Language & Mode Options:** Choose `Arabic + English`, `Arabic`, or `English`, and enable `Force OCR` when needed. Scanned PDFs and images can be converted individually or merged into `.md`, `.txt`, `.docx`, `.html`, or `.rtf`.
- **Tesseract & FFmpeg Setup (Installed or Source):** The `ara` and `eng` language models are already bundled in both the repository and the Windows installer. To enable OCR or Media conversions locally, install the offline binaries once via `winget` (or place `tesseract.exe` / `ffmpeg.exe` in a `./bin/` folder beside `NexoConvertor.exe`):

```powershell
# Optional offline OCR engine (Arabic + English tessdata is already bundled)
winget install --id UB-Mannheim.TesseractOCR -e --accept-package-agreements --accept-source-agreements

# Optional offline media engine (MP4, MKV, MOV, AVI, MP3, WAV, FLAC, OGG)
winget install Gyan.FFmpeg
```

---

## Download & Installation (Windows)

1. Download **`NexoConvertor Setup.exe`** (installer) or **`NexoConvertor-1.1.0-Portable.zip`** (no-install portable bundle) along with **`SHA256SUMS.txt`** from the [**Latest GitHub Release**](https://github.com/MahmoudEbrahim731/NexoConvertor/releases/latest).
2. Run **`NexoConvertor Setup.exe`**.
   - *Windows Defender SmartScreen note:* Because this open-source installer is not commercially code-signed, Windows may display *"Windows protected your PC"*. Click **More info → Run anyway** to proceed.
3. In the Setup Wizard, choose your install mode:
   - **Install for me only** (no administrator privileges required), or
   - **Install for all users** (installs to `Program Files`).
4. Select optional tasks (both checked by default):
   - **Create a desktop shortcut** (a Start Menu shortcut is always created).
   - **Add "Convert with NexoConvertor" to Windows Right-Click Menu** (on Windows 11, find it under **Show more options** or press `Shift + Right-Click`).
5. Click **Install** and optionally check **Launch NexoConvertor** on completion.

To uninstall cleanly at any time, open **Windows Settings → Apps → Installed apps → NexoConvertor → Uninstall**. Uninstalling removes all program files, shortcuts, and Explorer right-click menu entries while preserving your user preferences and history in `%APPDATA%\NexoConvertor`.

---

## Run from Source & Build Installer (Developers)

Requires **Windows 10/11 (x64)** and **Python 3.11+**.

```powershell
# 1. Clone and create a virtual environment
git clone https://github.com/MahmoudEbrahim731/NexoConvertor.git
cd NexoConvertor
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Launch NexoConvertor
python main.py

# 4. Run the automated test suite
pytest -v
```

### Build the Windows Installer (`release/NexoConvertor Setup.exe`)

Install **Inno Setup 6** once, then run the one-command release script (builds the fast `--onedir` PyInstaller bundle and compiles `installer/NexoConvertor.iss` with `lzma2/ultra64` compression):

```powershell
winget install --id JRSoftware.InnoSetup -e --accept-package-agreements --accept-source-agreements
python scripts/build_installer.py
```

---

## Privacy & Architecture

- **100% Local Processing:** All document, data, image, OCR, and media operations execute strictly on your machine—no files or text ever leave your device.
- **Zero Telemetry & Zero Credential Storage:** No analytics, background update pings, or cloud API keys (the optional **Check for Updates** button only queries GitHub Releases when you explicitly click it). Passwords entered for encrypted PDFs are used in memory only and never logged or written to disk.
- **Clean Persistence:** User settings, custom presets, conversion history, and rotating logs are stored in `%APPDATA%\NexoConvertor\`, keeping the installation directory read-only and cleanly uninstallable.
