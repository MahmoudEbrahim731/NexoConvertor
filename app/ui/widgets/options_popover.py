"""Contextual Options popover (Strict Progressive Disclosure: only shows controls for queued file types)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.matrix import AUDIO_FORMATS, DATA_FORMATS, RASTER_IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import (
    ConversionOptions,
    ExecutionMode,
    FileFormat,
    OcrLanguage,
    QualityPreset,
    ResizeUnit,
    VideoResolution,
)

_RASTER_SET = set(RASTER_IMAGE_FORMATS) | {FileFormat.HEIC, FileFormat.AVIF, FileFormat.SVG}
_MEDIA_SET = set(VIDEO_FORMATS) | set(AUDIO_FORMATS) | {FileFormat.GIF}
_DATA_SET = set(DATA_FORMATS) - {FileFormat.MD}


class OptionsPopoverDialog(QDialog):
    """Compact contextual options popover revealing only sections relevant to the active queue."""

    options_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Conversion Options")
        self.setMinimumWidth(460)
        self.setMaximumHeight(640)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)

        header = QLabel("Contextual Options")
        header.setObjectName("sectionHeader")
        outer.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content_widget = QWidget()
        root = QVBoxLayout(content_widget)
        root.setContentsMargins(0, 0, 4, 0)
        root.setSpacing(10)
        scroll.setWidget(content_widget)
        outer.addWidget(scroll, stretch=1)

        # --- 1. PDF Tools Section (Page Range, Split, Rotate, Optimize, Watermark, Encrypt) ---
        self._pdf_box = QFrame()
        self._pdf_box.setObjectName("drawerSection")
        pdf_l = QVBoxLayout(self._pdf_box)
        pdf_l.setContentsMargins(12, 10, 12, 10)
        pdf_l.setSpacing(8)
        pdf_row = QHBoxLayout()
        pdf_row.addWidget(QLabel("PDF Pages:"))
        self._page_range_edit = QLineEdit()
        self._page_range_edit.setFixedHeight(32)
        self._page_range_edit.setPlaceholderText("All (e.g. 1-5, 8, 12-15)")
        self._page_range_edit.textChanged.connect(self._emit_options_changed)
        pdf_row.addWidget(self._page_range_edit, stretch=1)
        pdf_l.addLayout(pdf_row)

        # FEAT-01: PDF Split & Burst
        split_row = QHBoxLayout()
        split_row.addWidget(QLabel("PDF Split:"))
        self._pdf_split_combo = QComboBox()
        self._pdf_split_combo.addItem("Single Output (No Split)", "none")
        self._pdf_split_combo.addItem("Burst — Every Page", "every_page")
        self._pdf_split_combo.addItem("Split Every N Pages", "every_n")
        self._pdf_split_combo.addItem("Custom Ranges (1-3; 4-6)", "ranges")
        self._pdf_split_combo.currentIndexChanged.connect(self._sync_pdf_split_fields)
        split_row.addWidget(self._pdf_split_combo, stretch=1)
        pdf_l.addLayout(split_row)

        self._pdf_split_n_wrap = QWidget()
        sn_l = QHBoxLayout(self._pdf_split_n_wrap)
        sn_l.setContentsMargins(16, 0, 0, 0)
        sn_l.addWidget(QLabel("Pages per file:"))
        self._pdf_split_n_spin = QSpinBox()
        self._pdf_split_n_spin.setRange(1, 500)
        self._pdf_split_n_spin.setValue(2)
        self._pdf_split_n_spin.valueChanged.connect(self._emit_options_changed)
        sn_l.addWidget(self._pdf_split_n_spin)
        sn_l.addStretch(1)
        pdf_l.addWidget(self._pdf_split_n_wrap)

        self._pdf_split_ranges_wrap = QWidget()
        sr_l = QHBoxLayout(self._pdf_split_ranges_wrap)
        sr_l.setContentsMargins(16, 0, 0, 0)
        sr_l.addWidget(QLabel("Ranges:"))
        self._pdf_split_ranges_edit = QLineEdit()
        self._pdf_split_ranges_edit.setFixedHeight(30)
        self._pdf_split_ranges_edit.setPlaceholderText("1-3; 4-6; 7-10")
        self._pdf_split_ranges_edit.textChanged.connect(self._emit_options_changed)
        sr_l.addWidget(self._pdf_split_ranges_edit, stretch=1)
        pdf_l.addWidget(self._pdf_split_ranges_wrap)

        # FEAT-03 & FEAT-05: Rotate + DPI + Grayscale + Strip Metadata
        rot_dpi_row = QHBoxLayout()
        rot_dpi_row.addWidget(QLabel("Rotate:"))
        self._pdf_rotate_combo = QComboBox()
        for deg, lbl in ((0, "0°"), (90, "90° CW"), (180, "180°"), (270, "270° CW")):
            self._pdf_rotate_combo.addItem(lbl, deg)
        self._pdf_rotate_combo.currentIndexChanged.connect(self._emit_options_changed)
        rot_dpi_row.addWidget(self._pdf_rotate_combo)

        rot_dpi_row.addWidget(QLabel("PDF DPI:"))
        self._pdf_dpi_combo = QComboBox()
        for dpi_val, lbl in ((0, "Auto"), (72, "72 (Screen)"), (150, "150 (Ebook)"), (300, "300 (Print)")):
            self._pdf_dpi_combo.addItem(lbl, dpi_val)
        self._pdf_dpi_combo.currentIndexChanged.connect(self._emit_options_changed)
        rot_dpi_row.addWidget(self._pdf_dpi_combo, stretch=1)
        pdf_l.addLayout(rot_dpi_row)

        pdf_flags_row1 = QHBoxLayout()
        self._pdf_searchable_cb = QCheckBox("Searchable PDF (OCR Layer)")
        self._pdf_searchable_cb.toggled.connect(self._emit_options_changed)
        pdf_flags_row1.addWidget(self._pdf_searchable_cb)
        self._pdf_page_nums_cb = QCheckBox("Page Numbers")
        self._pdf_page_nums_cb.toggled.connect(self._emit_options_changed)
        pdf_flags_row1.addWidget(self._pdf_page_nums_cb)
        pdf_flags_row1.addStretch(1)
        pdf_l.addLayout(pdf_flags_row1)

        pdf_flags_row2 = QHBoxLayout()
        self._pdf_grayscale_cb = QCheckBox("Grayscale")
        self._pdf_grayscale_cb.toggled.connect(self._emit_options_changed)
        pdf_flags_row2.addWidget(self._pdf_grayscale_cb)
        self._pdf_strip_meta_cb = QCheckBox("Strip Metadata")
        self._pdf_strip_meta_cb.toggled.connect(self._emit_options_changed)
        pdf_flags_row2.addWidget(self._pdf_strip_meta_cb)
        pdf_flags_row2.addStretch(1)
        pdf_l.addLayout(pdf_flags_row2)

        # FEAT-06: Watermark
        wm_row = QHBoxLayout()
        wm_row.addWidget(QLabel("Watermark:"))
        self._pdf_watermark_edit = QLineEdit()
        self._pdf_watermark_edit.setFixedHeight(30)
        self._pdf_watermark_edit.setPlaceholderText("Optional diagonal stamp (e.g. CONFIDENTIAL)")
        self._pdf_watermark_edit.textChanged.connect(self._emit_options_changed)
        wm_row.addWidget(self._pdf_watermark_edit, stretch=1)
        pdf_l.addLayout(wm_row)

        # FEAT-02: AES-256 Encrypt Password
        enc_row = QHBoxLayout()
        enc_row.addWidget(QLabel("Encrypt PDF:"))
        self._pdf_encrypt_edit = QLineEdit()
        self._pdf_encrypt_edit.setFixedHeight(30)
        self._pdf_encrypt_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._pdf_encrypt_edit.setPlaceholderText("Optional AES-256 password (never saved)")
        self._pdf_encrypt_edit.textChanged.connect(self._emit_options_changed)
        enc_row.addWidget(self._pdf_encrypt_edit, stretch=1)
        pdf_l.addLayout(enc_row)

        root.addWidget(self._pdf_box)

        # --- 2. OCR Section (PDFs or Images) ---
        self._ocr_box = QFrame()
        self._ocr_box.setObjectName("drawerSection")
        ocr_l = QVBoxLayout(self._ocr_box)
        ocr_l.setContentsMargins(12, 10, 12, 10)
        ocr_l.setSpacing(8)
        ocr_row1 = QHBoxLayout()
        self._auto_ocr_cb = QCheckBox("Auto OCR (Scanned Files)")
        self._auto_ocr_cb.setChecked(True)
        self._auto_ocr_cb.toggled.connect(self._emit_options_changed)
        ocr_row1.addWidget(self._auto_ocr_cb)

        self._force_ocr_cb = QCheckBox("Force OCR")
        self._force_ocr_cb.setChecked(False)
        self._force_ocr_cb.toggled.connect(self._emit_options_changed)
        ocr_row1.addWidget(self._force_ocr_cb)
        ocr_row1.addStretch(1)
        ocr_l.addLayout(ocr_row1)

        ocr_row2 = QHBoxLayout()
        ocr_row2.addWidget(QLabel("OCR Language:"))
        self._ocr_lang_combo = QComboBox()
        for lang in OcrLanguage:
            self._ocr_lang_combo.addItem(lang.label, lang.value)
        self._ocr_lang_combo.currentIndexChanged.connect(self._emit_options_changed)
        ocr_row2.addWidget(self._ocr_lang_combo, stretch=1)
        ocr_l.addLayout(ocr_row2)
        root.addWidget(self._ocr_box)

        # --- 3. Smart Resize & Quality Section (Images, PDFs, Media) ---
        self._quality_box = QFrame()
        self._quality_box.setObjectName("drawerSection")
        q_l = QVBoxLayout(self._quality_box)
        q_l.setContentsMargins(12, 10, 12, 10)
        q_l.setSpacing(8)

        q_row = QHBoxLayout()
        q_row.addWidget(QLabel("Quality:"))
        self._quality_combo = QComboBox()
        for preset in QualityPreset:
            self._quality_combo.addItem(preset.label, preset)
        self._quality_combo.currentIndexChanged.connect(self._emit_options_changed)
        q_row.addWidget(self._quality_combo, stretch=1)
        q_l.addLayout(q_row)

        # Image Resize sub-section
        self._img_resize_wrap = QWidget()
        ir_l = QVBoxLayout(self._img_resize_wrap)
        ir_l.setContentsMargins(0, 0, 0, 0)
        ir_l.setSpacing(6)

        self._resize_cb = QCheckBox("Resize Image (Default: Original — No Resize)")
        self._resize_cb.setChecked(False)
        self._resize_cb.toggled.connect(self._sync_resize_enabled)
        ir_l.addWidget(self._resize_cb)

        self._resize_controls = QWidget()
        rc_l = QVBoxLayout(self._resize_controls)
        rc_l.setContentsMargins(16, 0, 0, 0)
        rc_l.setSpacing(6)

        unit_row = QHBoxLayout()
        unit_row.addWidget(QLabel("Unit:"))
        self._unit_combo = QComboBox()
        self._unit_combo.addItem("Pixels (px)", ResizeUnit.PIXELS)
        self._unit_combo.addItem("Percent (%)", ResizeUnit.PERCENT)
        self._unit_combo.currentIndexChanged.connect(self._sync_unit_fields)
        unit_row.addWidget(self._unit_combo)

        self._lock_aspect_cb = QCheckBox("Lock Aspect Ratio")
        self._lock_aspect_cb.setChecked(True)
        self._lock_aspect_cb.toggled.connect(self._emit_options_changed)
        unit_row.addWidget(self._lock_aspect_cb)
        rc_l.addLayout(unit_row)

        self._px_row_widget = QWidget()
        px_row = QHBoxLayout(self._px_row_widget)
        px_row.setContentsMargins(0, 0, 0, 0)
        px_row.addWidget(QLabel("Max W:"))
        self._width_spin = QSpinBox()
        self._width_spin.setRange(0, 16000)
        self._width_spin.setSpecialValueText("Auto")
        self._width_spin.valueChanged.connect(self._emit_options_changed)
        px_row.addWidget(self._width_spin)

        px_row.addWidget(QLabel("Max H:"))
        self._height_spin = QSpinBox()
        self._height_spin.setRange(0, 16000)
        self._height_spin.setSpecialValueText("Auto")
        self._height_spin.valueChanged.connect(self._emit_options_changed)
        px_row.addWidget(self._height_spin)
        rc_l.addWidget(self._px_row_widget)

        self._pct_row_widget = QWidget()
        pct_row = QHBoxLayout(self._pct_row_widget)
        pct_row.setContentsMargins(0, 0, 0, 0)
        pct_row.addWidget(QLabel("Scale:"))
        self._pct_spin = QSpinBox()
        self._pct_spin.setRange(5, 400)
        self._pct_spin.setValue(100)
        self._pct_spin.setSuffix("%")
        self._pct_spin.valueChanged.connect(self._emit_options_changed)
        pct_row.addWidget(self._pct_spin)
        pct_row.addStretch(1)
        rc_l.addWidget(self._pct_row_widget)

        ir_l.addWidget(self._resize_controls)

        # FEAT-07: Image Privacy & Compression Controls
        img_priv_row = QHBoxLayout()
        self._strip_exif_cb = QCheckBox("Strip EXIF / GPS")
        self._strip_exif_cb.toggled.connect(self._emit_options_changed)
        img_priv_row.addWidget(self._strip_exif_cb)

        self._png_quant_cb = QCheckBox("PNG-8 Quantize")
        self._png_quant_cb.toggled.connect(self._emit_options_changed)
        img_priv_row.addWidget(self._png_quant_cb)
        img_priv_row.addStretch(1)
        ir_l.addLayout(img_priv_row)

        img_q_row = QHBoxLayout()
        img_q_row.addWidget(QLabel("Custom Quality:"))
        self._img_quality_spin = QSpinBox()
        self._img_quality_spin.setRange(0, 100)
        self._img_quality_spin.setSpecialValueText("Auto")
        self._img_quality_spin.valueChanged.connect(self._emit_options_changed)
        img_q_row.addWidget(self._img_quality_spin)
        img_q_row.addStretch(1)
        ir_l.addLayout(img_q_row)

        q_l.addWidget(self._img_resize_wrap)

        # Video Resolution sub-section
        self._video_res_wrap = QWidget()
        vr_row = QHBoxLayout(self._video_res_wrap)
        vr_row.setContentsMargins(0, 0, 0, 0)
        vr_row.addWidget(QLabel("Video Resolution:"))
        self._video_res_combo = QComboBox()
        for res in VideoResolution:
            self._video_res_combo.addItem(res.label, res)
        self._video_res_combo.currentIndexChanged.connect(self._emit_options_changed)
        vr_row.addWidget(self._video_res_combo, stretch=1)
        q_l.addWidget(self._video_res_wrap)

        root.addWidget(self._quality_box)

        # --- 4. Data Export Section (FEAT-09, FIX-08) ---
        self._data_box = QFrame()
        self._data_box.setObjectName("drawerSection")
        d_l = QVBoxLayout(self._data_box)
        d_l.setContentsMargins(12, 10, 12, 10)
        d_l.setSpacing(8)
        d_row1 = QHBoxLayout()
        d_row1.addWidget(QLabel("CSV Delimiter:"))
        self._csv_delim_combo = QComboBox()
        self._csv_delim_combo.addItem("Comma (,)", ",")
        self._csv_delim_combo.addItem("Semicolon (;)", ";")
        self._csv_delim_combo.addItem("Tab (\\t)", "\t")
        self._csv_delim_combo.currentIndexChanged.connect(self._emit_options_changed)
        d_row1.addWidget(self._csv_delim_combo)
        self._csv_bom_cb = QCheckBox("UTF-8 BOM (Excel)")
        self._csv_bom_cb.setChecked(True)
        self._csv_bom_cb.toggled.connect(self._emit_options_changed)
        d_row1.addWidget(self._csv_bom_cb)
        d_l.addLayout(d_row1)

        d_row2 = QHBoxLayout()
        d_row2.addWidget(QLabel("JSON Format:"))
        self._json_fmt_combo = QComboBox()
        self._json_fmt_combo.addItem("Pretty (Indented)", "pretty")
        self._json_fmt_combo.addItem("Minified (Compact)", "minified")
        self._json_fmt_combo.addItem("JSON Lines (.jsonl)", "jsonl")
        self._json_fmt_combo.currentIndexChanged.connect(self._emit_options_changed)
        d_row2.addWidget(self._json_fmt_combo, stretch=1)
        d_l.addLayout(d_row2)
        root.addWidget(self._data_box)

        # --- 5. Merge Section ---
        self._merge_box = QFrame()
        self._merge_box.setObjectName("drawerSection")
        m_l = QVBoxLayout(self._merge_box)
        m_l.setContentsMargins(12, 10, 12, 10)
        self._headers_cb = QCheckBox("Include Source File Headers / Dividers")
        self._headers_cb.setChecked(False)
        self._headers_cb.toggled.connect(self._emit_options_changed)
        m_l.addWidget(self._headers_cb)
        root.addWidget(self._merge_box)
        root.addStretch(1)

        # Footer
        btn_row = QHBoxLayout()
        reset_btn = QPushButton("Reset Defaults")
        reset_btn.setFixedHeight(36)
        reset_btn.clicked.connect(self.reset_defaults)
        btn_row.addWidget(reset_btn)
        btn_row.addStretch(1)
        done_btn = QPushButton("Done")
        done_btn.setObjectName("primaryButton")
        done_btn.setFixedHeight(36)
        done_btn.setMinimumWidth(96)
        done_btn.clicked.connect(self.accept)
        btn_row.addWidget(done_btn)
        outer.addLayout(btn_row)

        self._sync_resize_enabled(False)
        self._sync_unit_fields()
        self._sync_pdf_split_fields()

    def _emit_options_changed(self, *_args: object) -> None:
        self.options_changed.emit()

    def _sync_pdf_split_fields(self) -> None:
        mode = str(self._pdf_split_combo.currentData() or "none")
        self._pdf_split_n_wrap.setVisible(mode == "every_n")
        self._pdf_split_ranges_wrap.setVisible(mode == "ranges")
        self.options_changed.emit()

    def _sync_resize_enabled(self, checked: bool) -> None:
        self._resize_controls.setVisible(checked)
        self.options_changed.emit()

    def _sync_unit_fields(self) -> None:
        is_pct = self._unit_combo.currentData() == ResizeUnit.PERCENT
        self._px_row_widget.setVisible(not is_pct)
        self._pct_row_widget.setVisible(is_pct)
        self._lock_aspect_cb.setVisible(not is_pct)
        self.options_changed.emit()

    def update_context(self, formats: list[FileFormat], mode: ExecutionMode) -> None:
        """Progressive Disclosure: reveal ONLY sections relevant to currently queued files."""
        has_pdf = any(f == FileFormat.PDF for f in formats)
        has_img = any(f in _RASTER_SET for f in formats)
        has_video = any(f in VIDEO_FORMATS for f in formats)
        has_media = any(f in _MEDIA_SET for f in formats)
        has_data = any(f in _DATA_SET for f in formats)

        self._pdf_box.setVisible(has_pdf)
        self._ocr_box.setVisible(has_pdf or has_img)
        self._force_ocr_cb.setVisible(has_pdf)
        self._quality_box.setVisible(has_pdf or has_img or has_media)
        self._img_resize_wrap.setVisible(has_img or has_pdf)
        self._video_res_wrap.setVisible(has_video)
        self._data_box.setVisible(has_data)
        self._merge_box.setVisible(mode == ExecutionMode.MERGE)
        self.adjustSize()

    def set_page_range(self, text: str) -> None:
        """Sync page range from inline PDF queue inputs without triggering recursive signals."""
        if self._page_range_edit.text().strip() == text.strip():
            return
        self._page_range_edit.blockSignals(True)
        self._page_range_edit.setText(text.strip())
        self._page_range_edit.blockSignals(False)
        self.options_changed.emit()

    def reset_defaults(self) -> None:
        self._page_range_edit.clear()
        self._pdf_split_combo.setCurrentIndex(0)
        self._pdf_split_n_spin.setValue(2)
        self._pdf_split_ranges_edit.clear()
        self._pdf_rotate_combo.setCurrentIndex(0)
        self._pdf_dpi_combo.setCurrentIndex(0)
        self._pdf_searchable_cb.setChecked(False)
        self._pdf_page_nums_cb.setChecked(False)
        self._pdf_grayscale_cb.setChecked(False)
        self._pdf_strip_meta_cb.setChecked(False)
        self._pdf_watermark_edit.clear()
        self._pdf_encrypt_edit.clear()
        self._auto_ocr_cb.setChecked(True)
        self._force_ocr_cb.setChecked(False)
        self._ocr_lang_combo.setCurrentIndex(0)
        self._quality_combo.setCurrentIndex(0)
        self._resize_cb.setChecked(False)
        self._unit_combo.setCurrentIndex(0)
        self._width_spin.setValue(0)
        self._height_spin.setValue(0)
        self._pct_spin.setValue(100)
        self._lock_aspect_cb.setChecked(True)
        self._strip_exif_cb.setChecked(False)
        self._png_quant_cb.setChecked(False)
        self._img_quality_spin.setValue(0)
        self._video_res_combo.setCurrentIndex(0)
        self._csv_delim_combo.setCurrentIndex(0)
        self._csv_bom_cb.setChecked(True)
        self._json_fmt_combo.setCurrentIndex(0)
        self._headers_cb.setChecked(False)
        self.options_changed.emit()

    def apply_preset_values(
        self,
        *,
        quality_preset: str = "original",
        resize_enabled: bool = False,
        resize_unit: str = "px",
        resize_width: int = 0,
        resize_height: int = 0,
        resize_percent: int = 100,
        lock_aspect_ratio: bool = True,
        video_resolution: str = "original",
        auto_ocr: bool = True,
        force_ocr: bool = False,
        ocr_language: str = "ara+eng",
        include_source_headers: bool = False,
        pdf_split_mode: str = "none",
        pdf_split_every_n: int = 1,
        pdf_split_ranges: str = "",
        pdf_rotate_degrees: int = 0,
        pdf_searchable_ocr: bool = False,
        pdf_target_dpi: int = 0,
        pdf_grayscale: bool = False,
        pdf_strip_metadata: bool = False,
        pdf_watermark_text: str = "",
        pdf_add_page_numbers: bool = False,
        image_strip_exif: bool = False,
        image_quality_override: int = 0,
        png_quantize_8bit: bool = False,
        csv_delimiter: str = ",",
        csv_utf8_bom: bool = True,
        json_format: str = "pretty",
    ) -> None:
        for i in range(self._quality_combo.count()):
            if self._quality_combo.itemData(i).value == quality_preset:
                self._quality_combo.setCurrentIndex(i)
                break
        self._resize_cb.setChecked(resize_enabled)
        self._unit_combo.setCurrentIndex(1 if resize_unit == "percent" else 0)
        self._width_spin.setValue(resize_width)
        self._height_spin.setValue(resize_height)
        self._pct_spin.setValue(resize_percent)
        self._lock_aspect_cb.setChecked(lock_aspect_ratio)
        for i in range(self._video_res_combo.count()):
            if self._video_res_combo.itemData(i).value == video_resolution:
                self._video_res_combo.setCurrentIndex(i)
                break
        self._auto_ocr_cb.setChecked(auto_ocr)
        self._force_ocr_cb.setChecked(force_ocr)
        for i in range(self._ocr_lang_combo.count()):
            if self._ocr_lang_combo.itemData(i) == ocr_language:
                self._ocr_lang_combo.setCurrentIndex(i)
                break
        self._headers_cb.setChecked(include_source_headers)

        # v1.1.0 Expanded Preset fields
        for i in range(self._pdf_split_combo.count()):
            if self._pdf_split_combo.itemData(i) == pdf_split_mode:
                self._pdf_split_combo.setCurrentIndex(i)
                break
        self._pdf_split_n_spin.setValue(max(1, int(pdf_split_every_n or 1)))
        self._pdf_split_ranges_edit.setText(pdf_split_ranges)
        for i in range(self._pdf_rotate_combo.count()):
            if self._pdf_rotate_combo.itemData(i) == int(pdf_rotate_degrees or 0):
                self._pdf_rotate_combo.setCurrentIndex(i)
                break
        self._pdf_searchable_cb.setChecked(pdf_searchable_ocr)
        for i in range(self._pdf_dpi_combo.count()):
            if self._pdf_dpi_combo.itemData(i) == int(pdf_target_dpi or 0):
                self._pdf_dpi_combo.setCurrentIndex(i)
                break
        self._pdf_grayscale_cb.setChecked(pdf_grayscale)
        self._pdf_strip_meta_cb.setChecked(pdf_strip_metadata)
        self._pdf_watermark_edit.setText(pdf_watermark_text)
        self._pdf_page_nums_cb.setChecked(pdf_add_page_numbers)
        self._strip_exif_cb.setChecked(image_strip_exif)
        self._img_quality_spin.setValue(max(0, min(100, int(image_quality_override or 0))))
        self._png_quant_cb.setChecked(png_quantize_8bit)
        for i in range(self._csv_delim_combo.count()):
            if self._csv_delim_combo.itemData(i) == csv_delimiter:
                self._csv_delim_combo.setCurrentIndex(i)
                break
        self._csv_bom_cb.setChecked(csv_utf8_bom)
        for i in range(self._json_fmt_combo.count()):
            if self._json_fmt_combo.itemData(i) == json_format:
                self._json_fmt_combo.setCurrentIndex(i)
                break
        self.options_changed.emit()

    def build_options(self, max_workers: int = 3) -> ConversionOptions:
        return ConversionOptions(
            include_source_headers=self._headers_cb.isChecked(),
            csv_utf8_bom=self._csv_bom_cb.isChecked(),
            auto_ocr=self._auto_ocr_cb.isChecked(),
            force_ocr=self._force_ocr_cb.isChecked(),
            ocr_language=str(self._ocr_lang_combo.currentData() or OcrLanguage.ARA_ENG.value),
            quality_preset=self._quality_combo.currentData() or QualityPreset.ORIGINAL,
            resize_enabled=self._resize_cb.isChecked(),
            resize_unit=self._unit_combo.currentData() or ResizeUnit.PIXELS,
            resize_width=self._width_spin.value(),
            resize_height=self._height_spin.value(),
            resize_percent=self._pct_spin.value(),
            lock_aspect_ratio=self._lock_aspect_cb.isChecked(),
            video_resolution=self._video_res_combo.currentData() or VideoResolution.ORIGINAL,
            page_range=self._page_range_edit.text().strip(),
            max_workers=max_workers,
            pdf_split_mode=str(self._pdf_split_combo.currentData() or "none"),
            pdf_split_every_n=self._pdf_split_n_spin.value(),
            pdf_split_ranges=self._pdf_split_ranges_edit.text().strip(),
            pdf_encrypt_password=self._pdf_encrypt_edit.text(),
            pdf_rotate_degrees=int(self._pdf_rotate_combo.currentData() or 0),
            pdf_searchable_ocr=self._pdf_searchable_cb.isChecked(),
            pdf_target_dpi=int(self._pdf_dpi_combo.currentData() or 0),
            pdf_grayscale=self._pdf_grayscale_cb.isChecked(),
            pdf_strip_metadata=self._pdf_strip_meta_cb.isChecked(),
            pdf_watermark_text=self._pdf_watermark_edit.text().strip(),
            pdf_add_page_numbers=self._pdf_page_nums_cb.isChecked(),
            image_strip_exif=self._strip_exif_cb.isChecked(),
            image_quality_override=self._img_quality_spin.value(),
            png_quantize_8bit=self._png_quant_cb.isChecked(),
            csv_delimiter=str(self._csv_delim_combo.currentData() or ","),
            json_format=str(self._json_fmt_combo.currentData() or "pretty"),
        )

    def has_custom_options(self) -> bool:
        return bool(
            self._page_range_edit.text().strip()
            or self._pdf_split_combo.currentData() != "none"
            or int(self._pdf_rotate_combo.currentData() or 0) != 0
            or int(self._pdf_dpi_combo.currentData() or 0) != 0
            or self._pdf_searchable_cb.isChecked()
            or self._pdf_page_nums_cb.isChecked()
            or self._pdf_grayscale_cb.isChecked()
            or self._pdf_strip_meta_cb.isChecked()
            or self._pdf_watermark_edit.text().strip()
            or self._pdf_encrypt_edit.text()
            or self._force_ocr_cb.isChecked()
            or self._quality_combo.currentData() != QualityPreset.ORIGINAL
            or self._resize_cb.isChecked()
            or self._strip_exif_cb.isChecked()
            or self._png_quant_cb.isChecked()
            or self._img_quality_spin.value() > 0
            or self._video_res_combo.currentData() != VideoResolution.ORIGINAL
            or self._csv_delim_combo.currentData() != ","
            or not self._csv_bom_cb.isChecked()
            or self._json_fmt_combo.currentData() != "pretty"
            or self._headers_cb.isChecked()
        )
