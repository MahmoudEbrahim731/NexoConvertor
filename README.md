<div align="center">

<img src="app/assets/logo.png" alt="NexoConvertor" width="96" />

# NexoConvertor

**100% offline Windows file converter, smart optimizer, and multi-file merger.**

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-12151C?style=flat-square&labelColor=262B36)
![Stack](https://img.shields.io/badge/Stack-Python%20%7C%20PySide6-12151C?style=flat-square&labelColor=262B36)
![Privacy](https://img.shields.io/badge/Privacy-100%25%20Offline-12151C?style=flat-square&labelColor=262B36)
![Version](https://img.shields.io/badge/Version-v1.0.0-12151C?style=flat-square&labelColor=262B36)

</div>

---

## Key Features

### Supported Formats

| Category | Formats | Notes |
| :--- | :--- | :--- |
| **Documents** | `PDF`, `DOCX`, `MD`, `TXT`, `HTML`, `RTF` | UTF-8 with Arabic RTL & English LTR fidelity, headings, lists, and tables |
| **Data** | `CSV`, `XLSX`, `JSON`, `XML`, `MD` | Preserves leading zeros; multi-file CSV merge creates separate Excel sheets |
| **Images** | `PNG`, `JPG` / `JPEG`, `WEBP`, `BMP`, `TIFF`, `ICO`, `PDF` | Pillow `LANCZOS` resampling, EXIF orientation preservation, multi-page PDF/TIFF |
| **Media** | `MP4`, `MKV`, `MOV`, `AVI`, `GIF`, `MP3`, `WAV`, `FLAC`, `OGG` | Powered by local offline FFmpeg (auto-detected from `./bin/` or `PATH`) |

### Multi-File Merging & Smart Optimization
- **Exact Queue-Order Merging:** Combine multiple homogeneous or mixed files (e.g., multiple PDFs → single `.md` / `.pdf` / `.docx`, multiple CSVs → multi-sheet `.xlsx`, multiple images → multi-page `.pdf` / `.tiff` / `.gif`) in the exact drag-and-drop sequence. Includes an optional `Include Source File Headers / Dividers` toggle (off by default).
- **PDF Page Ranges & Encryption:** Filter pages inline on any queued PDF (`1-5, 8, 12-15` or `All`) across single conversions, merges, and OCR. Encrypted PDFs prompt for a password and decrypt strictly in memory without saving credentials.
- **Smart Resize & Compression:** Optional `Original (Lossless)`, `Balanced`, and `Compact` presets supporting same-format optimization (`PDF → PDF`, `JPG → JPG`, `PNG → PNG`, `WEBP → WEBP`, and video resolution scaling `1080p` / `720p` / `Original`) with aspect-ratio lock enabled by default.
- **Fidelity Report Badge:** Displays a concise summary badge after every job (pages/files processed and size reduction percentage) with one-click **Open File** and **Open Folder** actions.

### Workflow & Windows Integration
- **Effortless Intake:** Drag-and-drop files or folders, or press `Ctrl+V` anywhere in the window to paste screenshots, plain/rich text, or copied file paths directly into the queue.
- **Quick Presets & Watch Folder:** Ships with built-in presets (*Merge PDFs → Single Markdown*, *Resize & Compress Images → WebP*, *Scanned PDF → Arabic/English Text*), supports custom saved presets, and includes an event-driven **Watch Folder** with 1.5s write-stability debouncing (~0% idle CPU).
- **Desktop Polish:** Monochrome **Obsidian & Titanium (Dark)** and **Studio Platinum (Light)** themes with native Windows title-bar syncing, Quick Preview modal, Conversion History drawer, System Tray minimize, single-instance IPC, optional Explorer Right-Click menu, and `%APPDATA%\NexoConvertor` persistence.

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

1. Download **`NexoConvertor Setup.exe`** from the [**Latest GitHub Release**](https://github.com/MahmoudEbrahim731/NexoConvertor/releases/latest).
2. Run **`NexoConvertor Setup.exe`**.
   - *Windows Defender SmartScreen note:* Because this open-source installer is not commercially code-signed, Windows may display *"Windows protected your PC"*. Click **More info → Run anyway** to proceed.
3. In the Setup Wizard, choose your install mode:
   - **Install for me only** (no administrator privileges required), or
   - **Install for all users** (installs to `Program Files`).
4. Select optional tasks:
   - **Create a desktop shortcut** (checked by default; a Start Menu shortcut is always created).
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
- **Zero Telemetry & Zero Credential Storage:** No analytics, update pings, or cloud API keys. Passwords entered for encrypted PDFs are used in memory only and never logged or written to disk.
- **Clean Persistence:** User settings, custom presets, conversion history, and rotating logs are stored in `%APPDATA%\NexoConvertor\`, keeping the installation directory read-only and cleanly uninstallable.
