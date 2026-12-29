# -*- mode: python ; coding: utf-8 -*-
"""Lean PyInstaller build specification for NexoConvertor (standalone Windows GUI executable)."""

from pathlib import Path

spec_dir = Path(SPECPATH)

# Core static assets (strictly relative paths — zero hardcoded absolute paths)
datas = [
    ("app/assets/logo.ico", "app/assets"),
    ("app/assets/logo.png", "app/assets"),
    ("app/assets/icons", "app/assets/icons"),
    ("app/assets/tessdata", "app/assets/tessdata"),
]

# Bundle any external *.qss stylesheets dynamically if present under app/
for qss_file in (spec_dir / "app").rglob("*.qss"):
    rel_src = str(qss_file.relative_to(spec_dir))
    rel_dst = str(qss_file.parent.relative_to(spec_dir))
    datas.append((rel_src, rel_dst))

# Explicit hiddenimports for lazily-imported converters, merger, OCR, and runtime libraries
hiddenimports = [
    # Lazily-imported internal modules
    "app.core.converters.base",
    "app.core.converters.document",
    "app.core.converters.data",
    "app.core.converters.image",
    "app.core.converters.media",
    "app.core.merger",
    "app.core.ocr_engine",
    # Required runtime libraries
    "pymupdf",
    "fitz",
    "pytesseract",
    "docx",
    "docx.opc",
    "docx.oxml",
    "PIL",
    "PIL.Image",
    "PIL.ImageOps",
    "PIL.ImageEnhance",
    "PIL.ImageCms",
    "PIL.ImageSequence",
    "pillow_heif",
    "pandas",
    "openpyxl",
    "openpyxl.cell._writer",
    "lxml",
    "lxml.etree",
    "lxml._elementpath",
    "bs4",
    "markdown",
    "markdown.extensions.tables",
    "markdown.extensions.fenced_code",
    "markdown.extensions.sane_lists",
    "markdown.extensions.nl2br",
    "markdownify",
    "striprtf",
    "striprtf.striprtf",
    "PySide6.QtNetwork",
    "PySide6.QtSvg",
]

# Exclude dev, test, scientific, and unused heavy Qt modules to keep NexoConvertor.exe lean
excludes = [
    "pytest",
    "_pytest",
    "pytest_qt",
    "tkinter",
    "_tkinter",
    "tcl",
    "tk",
    "matplotlib",
    "scipy",
    "torch",
    "torchvision",
    "torchaudio",
    "onnxruntime",
    "sklearn",
    "scikit-learn",
    "numba",
    "llvmlite",
    "playwright",
    "cvxopt",
    "sympy",
    "plotly",
    "seaborn",
    "IPython",
    "jupyter",
    "notebook",
    "pyarrow",
    "faster_whisper",
    "ctranslate2",
    "av",
    "pypdf",
    "reportlab",
    "weasyprint",
    "customtkinter",
    "cairosvg",
    "pymupdf4llm",
    "arabic_reshaper",
    "bidi",
    # Unused PySide6 modules
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtGraphs",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtSpatialAudio",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtHttpServer",
    "PySide6.QtDataVisualization",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# Prune unused oversized Qt binaries and translations while preserving Core/Gui/Widgets/Svg/Network
_DROP_BINARY_PREFIXES = (
    "opengl32sw.dll",
    "qt6webengine",
    "qt6quick",
    "qt6qml",
    "qt63d",
    "qt6multimedia",
    "qt6designer",
    "qt6shadertools",
    "qt6pdf",
    "qt6charts",
    "qt6graphs",
    "qt6sql",
    "qt6virtualkeyboard",
    "qt6opengl",
)


def _keep_binary(entry: tuple) -> bool:
    name_l = entry[0].replace("\\", "/").lower()
    base = name_l.rsplit("/", 1)[-1]
    if any(base.startswith(prefix) for prefix in _DROP_BINARY_PREFIXES):
        return False
    if "pyside6/plugins/" in name_l:
        plugin_group = name_l.split("pyside6/plugins/", 1)[1].split("/", 1)[0]
        return plugin_group in {"platforms", "styles", "iconengines", "imageformats", "tls"}
    return True


def _keep_data(entry: tuple) -> bool:
    name_l = entry[0].replace("\\", "/").lower()
    if name_l.startswith("pyside6/translations/"):
        return False
    return True


a.binaries = [b for b in a.binaries if _keep_binary(b)]
a.datas = [d for d in a.datas if _keep_data(d)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NexoConvertor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="app/assets/logo.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="NexoConvertor",
)
