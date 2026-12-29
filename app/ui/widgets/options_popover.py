"""Contextual Options popover (Strict Progressive Disclosure: only shows controls for queued file types)."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.matrix import AUDIO_FORMATS, RASTER_IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import (
    ConversionOptions,
    ExecutionMode,
    FileFormat,
    OcrLanguage,
    QualityPreset,
    ResizeUnit,
    VideoResolution,
)

_RASTER_SET = set(RASTER_IMAGE_FORMATS)
_MEDIA_SET = set(VIDEO_FORMATS) | set(AUDIO_FORMATS) | {FileFormat.GIF}


class OptionsPopoverDialog(QDialog):
    """Compact contextual options popover revealing only sections relevant to the active queue."""

    options_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Conversion Options")
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        header = QLabel("Contextual Options")
        header.setObjectName("sectionHeader")
        root.addWidget(header)

        # --- 1. PDF Page Range Section ---
        self._pdf_box = QFrame()
        self._pdf_box.setObjectName("drawerSection")
        pdf_l = QVBoxLayout(self._pdf_box)
        pdf_l.setContentsMargins(12, 10, 12, 10)
        pdf_l.setSpacing(8)
        pdf_row = QHBoxLayout()
        pdf_row.addWidget(QLabel("PDF Pages:"))
        self._page_range_edit = QLineEdit()
        self._page_range_edit.setFixedHeight(34)
        self._page_range_edit.setPlaceholderText("All (e.g. 1-5, 8, 12-15)")
        self._page_range_edit.textChanged.connect(self.options_changed.emit)
        pdf_row.addWidget(self._page_range_edit, stretch=1)
        pdf_l.addLayout(pdf_row)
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
        self._auto_ocr_cb.toggled.connect(self.options_changed.emit)
        ocr_row1.addWidget(self._auto_ocr_cb)

        self._force_ocr_cb = QCheckBox("Force OCR")
        self._force_ocr_cb.setChecked(False)
        self._force_ocr_cb.toggled.connect(self.options_changed.emit)
        ocr_row1.addWidget(self._force_ocr_cb)
        ocr_row1.addStretch(1)
        ocr_l.addLayout(ocr_row1)

        ocr_row2 = QHBoxLayout()
        ocr_row2.addWidget(QLabel("OCR Language:"))
        self._ocr_lang_combo = QComboBox()
        for lang in OcrLanguage:
            self._ocr_lang_combo.addItem(lang.label, lang.value)
        self._ocr_lang_combo.currentIndexChanged.connect(self.options_changed.emit)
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
        self._quality_combo.currentIndexChanged.connect(self.options_changed.emit)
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
        self._lock_aspect_cb.toggled.connect(self.options_changed.emit)
        unit_row.addWidget(self._lock_aspect_cb)
        rc_l.addLayout(unit_row)

        self._px_row_widget = QWidget()
        px_row = QHBoxLayout(self._px_row_widget)
        px_row.setContentsMargins(0, 0, 0, 0)
        px_row.addWidget(QLabel("Max W:"))
        self._width_spin = QSpinBox()
        self._width_spin.setRange(0, 16000)
        self._width_spin.setSpecialValueText("Auto")
        self._width_spin.valueChanged.connect(self.options_changed.emit)
        px_row.addWidget(self._width_spin)

        px_row.addWidget(QLabel("Max H:"))
        self._height_spin = QSpinBox()
        self._height_spin.setRange(0, 16000)
        self._height_spin.setSpecialValueText("Auto")
        self._height_spin.valueChanged.connect(self.options_changed.emit)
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
        self._pct_spin.valueChanged.connect(self.options_changed.emit)
        pct_row.addWidget(self._pct_spin)
        pct_row.addStretch(1)
        rc_l.addWidget(self._pct_row_widget)

        ir_l.addWidget(self._resize_controls)
        q_l.addWidget(self._img_resize_wrap)

        # Video Resolution sub-section
        self._video_res_wrap = QWidget()
        vr_row = QHBoxLayout(self._video_res_wrap)
        vr_row.setContentsMargins(0, 0, 0, 0)
        vr_row.addWidget(QLabel("Video Resolution:"))
        self._video_res_combo = QComboBox()
        for res in VideoResolution:
            self._video_res_combo.addItem(res.label, res)
        self._video_res_combo.currentIndexChanged.connect(self.options_changed.emit)
        vr_row.addWidget(self._video_res_combo, stretch=1)
        q_l.addWidget(self._video_res_wrap)

        root.addWidget(self._quality_box)

        # --- 4. Merge Section ---
        self._merge_box = QFrame()
        self._merge_box.setObjectName("drawerSection")
        m_l = QVBoxLayout(self._merge_box)
        m_l.setContentsMargins(12, 10, 12, 10)
        self._headers_cb = QCheckBox("Include Source File Headers / Dividers")
        self._headers_cb.setChecked(False)
        self._headers_cb.toggled.connect(self.options_changed.emit)
        m_l.addWidget(self._headers_cb)
        root.addWidget(self._merge_box)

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
        root.addLayout(btn_row)

        self._sync_resize_enabled(False)
        self._sync_unit_fields()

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

        self._pdf_box.setVisible(has_pdf)
        self._ocr_box.setVisible(has_pdf or has_img)
        self._force_ocr_cb.setVisible(has_pdf)
        self._quality_box.setVisible(has_pdf or has_img or has_media)
        self._img_resize_wrap.setVisible(has_img or has_pdf)
        self._video_res_wrap.setVisible(has_video)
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
        self._video_res_combo.setCurrentIndex(0)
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
        self.options_changed.emit()

    def build_options(self, max_workers: int = 3) -> ConversionOptions:
        return ConversionOptions(
            include_source_headers=self._headers_cb.isChecked(),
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
        )

    def has_custom_options(self) -> bool:
        return bool(
            self._page_range_edit.text().strip()
            or self._force_ocr_cb.isChecked()
            or self._quality_combo.currentData() != QualityPreset.ORIGINAL
            or self._resize_cb.isChecked()
            or self._video_res_combo.currentData() != VideoResolution.ORIGINAL
            or self._headers_cb.isChecked()
        )
