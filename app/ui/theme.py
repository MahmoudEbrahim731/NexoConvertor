"""Monochrome Obsidian & Titanium (Dark) and Studio Platinum & Obsidian (Light) Qt6 design system."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from PySide6.QtGui import QColor, QPalette

from app.config import get_asset_path


class ThemeMode(Enum):
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    bg_canvas: str
    bg_surface: str
    bg_control: str
    bg_control_hover: str
    bg_control_pressed: str
    bg_segment_track: str
    bg_segment_active: str
    border_hairline: str
    border_hover: str
    border_focus: str
    topbar_bg: str
    topbar_hover: str
    topbar_pressed: str
    topbar_checked: str
    topbar_text: str
    text_primary: str
    text_secondary: str
    text_disabled: str
    cta_bg: str
    cta_hover: str
    cta_pressed: str
    cta_text: str
    cta_disabled_bg: str
    cta_disabled_text: str
    badge_bg: str
    badge_border: str
    badge_text: str
    progress_track: str
    progress_fill: str
    status_success: str
    status_success_bg: str
    status_success_border: str
    status_warning: str
    status_warning_bg: str
    status_warning_border: str
    status_error: str
    status_error_bg: str
    status_error_border: str


LIGHT_TOKENS = ThemeTokens(
    bg_canvas="#F5F6F8",
    bg_surface="#FFFFFF",
    bg_control="#ECEEF2",
    bg_control_hover="#E2E5EC",
    bg_control_pressed="#D6DAE3",
    bg_segment_track="#E8EBF0",
    bg_segment_active="#FFFFFF",
    border_hairline="#DCDEE5",
    border_hover="#C8CDD8",
    border_focus="#181B22",
    topbar_bg="transparent",
    topbar_hover="#E5E8EF",
    topbar_pressed="#D9DDE7",
    topbar_checked="#E2E6EF",
    topbar_text="#181B22",
    text_primary="#111318",
    text_secondary="#646B7A",
    text_disabled="#9AA0AE",
    cta_bg="#14171F",
    cta_hover="#222735",
    cta_pressed="#0B0D12",
    cta_text="#FFFFFF",
    cta_disabled_bg="#E4E7EE",
    cta_disabled_text="#9AA0AE",
    badge_bg="#ECEEF2",
    badge_border="#D5D8E0",
    badge_text="#272B36",
    progress_track="#E2E5EC",
    progress_fill="#181B22",
    status_success="#1E6B47",
    status_success_bg="#EAF5EF",
    status_success_border="#B7DFCA",
    status_warning="#8F5E14",
    status_warning_bg="#FAF3E6",
    status_warning_border="#E6CFA3",
    status_error="#B4343C",
    status_error_bg="#FCEEEF",
    status_error_border="#EBC0C4",
)

DARK_TOKENS = ThemeTokens(
    bg_canvas="#0B0D12",
    bg_surface="#12151C",
    bg_control="#1A1E27",
    bg_control_hover="#232836",
    bg_control_pressed="#2B3142",
    bg_segment_track="#0E1117",
    bg_segment_active="#1F2430",
    border_hairline="#262B36",
    border_hover="#3A4152",
    border_focus="#A1A8B8",
    topbar_bg="transparent",
    topbar_hover="#232836",
    topbar_pressed="#2C3242",
    topbar_checked="#262C3A",
    topbar_text="#E6E8EE",
    text_primary="#F4F5F7",
    text_secondary="#8E95A5",
    text_disabled="#565C6B",
    cta_bg="#F4F5F7",
    cta_hover="#FFFFFF",
    cta_pressed="#E2E5EC",
    cta_text="#0B0D12",
    cta_disabled_bg="#1A1E27",
    cta_disabled_text="#565C6B",
    badge_bg="#1E232E",
    badge_border="#2E3544",
    badge_text="#D8DCE6",
    progress_track="#1E232E",
    progress_fill="#E6E8EE",
    status_success="#4CC38A",
    status_success_bg="#12231B",
    status_success_border="#214D39",
    status_warning="#E0A84B",
    status_warning_bg="#241E12",
    status_warning_border="#4D3C1D",
    status_error="#E06C75",
    status_error_bg="#261518",
    status_error_border="#54262C",
)


def get_tokens(mode: ThemeMode) -> ThemeTokens:
    return LIGHT_TOKENS if mode == ThemeMode.LIGHT else DARK_TOKENS


def build_palette(mode: ThemeMode) -> QPalette:
    """Build a matching QPalette so native Qt primitives (dropdowns, dialogs, text) match the theme."""
    t = get_tokens(mode)
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(t.bg_canvas))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(t.text_primary))
    pal.setColor(QPalette.ColorRole.Base, QColor(t.bg_control))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(t.bg_surface))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(t.bg_surface))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(t.text_primary))
    pal.setColor(QPalette.ColorRole.Text, QColor(t.text_primary))
    pal.setColor(QPalette.ColorRole.Button, QColor(t.bg_control))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(t.text_primary))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(t.cta_text))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(t.bg_control_hover))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(t.text_primary))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t.text_secondary))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t.text_disabled))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t.text_disabled))
    return pal


def build_stylesheet(mode: ThemeMode) -> str:
    """Generate clean, strictly valid Qt6 QSS for Obsidian & Titanium (Dark) and Studio Platinum (Light)."""
    t = get_tokens(mode)
    suffix = "dark" if mode == ThemeMode.DARK else "light"
    up_svg = get_asset_path(f"icons/chevron_up_{suffix}.svg").as_posix()
    down_svg = get_asset_path(f"icons/chevron_down_{suffix}.svg").as_posix()
    return f"""
QWidget {{
    background-color: transparent;
    color: {t.text_primary};
    font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QMainWindow, QDialog, QInputDialog, QMessageBox {{
    background-color: {t.bg_canvas};
}}

QToolTip {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
}}

/* --- Top Header Bar --- */
QFrame#topHeaderBar {{
    background-color: {t.bg_surface};
    border-bottom: 1px solid {t.border_hairline};
}}

QLabel#brandWordmark {{
    font-family: "Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif;
    font-size: 19px;
    font-weight: 700;
    color: {t.text_primary};
    letter-spacing: -0.3px;
}}

QLabel#brandSubtitle {{
    font-size: 11px;
    color: {t.text_secondary};
}}

QLabel#sectionHeader {{
    font-family: "Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif;
    font-size: 15px;
    font-weight: 600;
    color: {t.text_primary};
    letter-spacing: -0.2px;
}}

QLabel#drawerSubheader {{
    font-family: "Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif;
    font-size: 11px;
    font-weight: 600;
    color: {t.text_secondary};
    letter-spacing: 0.4px;
}}

QLabel#mutedLabel {{
    color: {t.text_secondary};
    font-size: 12px;
}}

/* --- Center Drop Zone --- */
QFrame#dropZoneCard {{
    background-color: {t.bg_surface};
    border: 1.5px dashed {t.border_hairline};
    border-radius: 16px;
}}

QFrame#dropZoneCard[dragActive="true"] {{
    background-color: {t.bg_control};
    border: 1.5px dashed {t.border_focus};
}}

/* --- Bottom Action Bar & Segmented Mode Control --- */
QFrame#bottomActionBar {{
    background-color: {t.bg_surface};
    border-top: 1px solid {t.border_hairline};
}}

QFrame#segmentedControl {{
    background-color: {t.bg_segment_track};
    border: 1px solid {t.border_hairline};
    border-radius: 10px;
}}

QPushButton#modeSegment {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px 16px;
    font-weight: 500;
    outline: none;
}}

QPushButton#modeSegment:hover {{
    color: {t.text_primary};
    background-color: {t.bg_control};
}}

QPushButton#modeSegment:checked {{
    background-color: {t.bg_segment_active};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    padding: 4px 16px;
    font-weight: 600;
}}

/* --- Fidelity Report Badge Pill --- */
QFrame#postBanner {{
    background-color: {t.status_success_bg};
    border: 1px solid {t.status_success_border};
    border-radius: 18px;
}}

QFrame#postBanner QLabel {{
    color: {t.status_success};
    font-weight: 500;
    font-size: 12px;
}}

QFrame#postBanner[state="error"] {{
    background-color: {t.status_error_bg};
    border: 1px solid {t.status_error_border};
}}

QFrame#postBanner[state="error"] QLabel {{
    color: {t.status_error};
}}

QFrame#postBanner[state="warning"] {{
    background-color: {t.status_warning_bg};
    border: 1px solid {t.status_warning_border};
}}

QFrame#postBanner[state="warning"] QLabel {{
    color: {t.status_warning};
}}

QPushButton#bannerPillButton {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 12px;
    padding: 3px 12px;
    font-size: 11px;
    font-weight: 600;
}}

QPushButton#bannerPillButton:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_hover};
}}

QPushButton#bannerDismissButton {{
    background-color: transparent;
    color: {t.text_secondary};
    border: none;
    border-radius: 6px;
    padding: 0px;
    font-size: 15px;
    font-weight: 600;
    outline: none;
}}

QPushButton#bannerDismissButton:hover {{
    background-color: {t.topbar_hover};
    color: {t.text_primary};
    border: none;
}}

QPushButton#bannerDismissButton:pressed {{
    background-color: {t.topbar_pressed};
    border: none;
}}

/* --- Slide-Over Drawers & Modal Sections --- */
QFrame#historyDrawer {{
    background-color: {t.bg_surface};
    border-left: 1px solid {t.border_hairline};
}}

QFrame#drawerSection {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_hairline};
    border-radius: 12px;
}}

QFrame#hairlineDivider {{
    background-color: {t.border_hairline};
    border: none;
    min-height: 1px;
    max-height: 1px;
}}

/* --- Buttons --- */
QPushButton {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
    padding: 6px 14px;
    font-weight: 500;
    outline: none;
}}

QPushButton:focus {{
    outline: none;
}}

QPushButton:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_hover};
}}

QPushButton:pressed {{
    background-color: {t.bg_control_pressed};
}}

QPushButton:disabled {{
    color: {t.text_disabled};
    background-color: {t.bg_canvas};
    border-color: {t.border_hairline};
}}

QPushButton#ghostPillButton {{
    background-color: {t.topbar_bg};
    color: {t.topbar_text};
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-weight: 500;
    outline: none;
}}

QPushButton#ghostPillButton:hover {{
    background-color: {t.topbar_hover};
    color: {t.topbar_text};
    border: none;
}}

QPushButton#ghostPillButton:pressed {{
    background-color: {t.topbar_pressed};
    color: {t.topbar_text};
    border: none;
}}

QPushButton#ghostPillButton:focus {{
    border: none;
    outline: none;
}}

QPushButton#ghostPillButton:checked,
QPushButton#ghostPillButton[watchActive="true"] {{
    background-color: {t.topbar_checked};
    color: {t.topbar_text};
    border: none;
    font-weight: 500;
}}

QPushButton#primaryButton {{
    background-color: {t.cta_bg};
    color: {t.cta_text};
    border: 1px solid {t.cta_bg};
    border-radius: 8px;
    font-weight: 700;
    padding: 0px 20px;
}}

QPushButton#primaryButton:hover {{
    background-color: {t.cta_hover};
    border-color: {t.cta_hover};
}}

QPushButton#primaryButton:pressed {{
    background-color: {t.cta_pressed};
    border-color: {t.cta_pressed};
}}

QPushButton#primaryButton:disabled {{
    background-color: {t.cta_disabled_bg};
    color: {t.cta_disabled_text};
    border-color: {t.border_hairline};
    font-weight: 600;
}}

QPushButton#dangerButton {{
    background-color: {t.status_error_bg};
    color: {t.status_error};
    border: 1px solid {t.status_error_border};
    border-radius: 8px;
    font-weight: 600;
    padding: 0px 16px;
}}

QPushButton#dangerButton:hover {{
    background-color: {t.status_error};
    color: #FFFFFF;
    border-color: {t.status_error};
}}

QPushButton#rowIconButton, QPushButton#rowRemoveButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 12px;
    color: {t.text_secondary};
}}

QPushButton#rowIconButton:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_hairline};
    color: {t.text_primary};
}}

QPushButton#rowRemoveButton:hover {{
    background-color: {t.status_error_bg};
    border-color: {t.status_error_border};
    color: {t.status_error};
}}

/* --- Inputs & Dropdowns --- */
QComboBox, QLineEdit, QSpinBox {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
    padding: 4px 10px;
}}

QComboBox:hover, QLineEdit:hover, QSpinBox:hover {{
    background-color: {t.bg_control_hover};
}}

QComboBox:focus, QLineEdit:focus, QSpinBox:focus {{
    border: 1px solid {t.border_hover};
    background-color: {t.bg_surface};
}}

QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled {{
    color: {t.text_disabled};
    background-color: {t.bg_canvas};
    border: 1px solid {t.border_hairline};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border: none;
    border-top-right-radius: 8px;
    border-bottom-right-radius: 8px;
}}

QComboBox::down-arrow {{
    image: url("{down_svg}");
    width: 10px;
    height: 10px;
}}

QSpinBox {{
    padding-right: 24px;
}}

QSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid {t.border_hairline};
    border-bottom: 1px solid {t.border_hairline};
    border-top-right-radius: 7px;
    background-color: transparent;
}}

QSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border-left: 1px solid {t.border_hairline};
    border-bottom-right-radius: 7px;
    background-color: transparent;
}}

QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: {t.bg_control_hover};
}}

QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
    background-color: {t.bg_control_pressed};
}}

QSpinBox::up-arrow {{
    image: url("{up_svg}");
    width: 10px;
    height: 10px;
}}

QSpinBox::down-arrow {{
    image: url("{down_svg}");
    width: 10px;
    height: 10px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {t.bg_control_hover};
    selection-color: {t.text_primary};
    outline: 0;
}}

/* --- Checkboxes --- */
QCheckBox {{
    spacing: 8px;
    color: {t.text_primary};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1.5px solid {t.border_hairline};
    background-color: {t.bg_control};
}}

QCheckBox::indicator:hover {{
    border-color: {t.border_focus};
    background-color: {t.bg_control_hover};
}}

QCheckBox::indicator:checked {{
    background-color: {t.cta_bg};
    border: 3px solid {t.bg_control};
}}

/* --- File Queue Card List --- */
QTableWidget#queueCardList {{
    background-color: transparent;
    border: none;
    outline: 0;
}}

QTableWidget#queueCardList::item {{
    background-color: transparent;
    border: none;
    padding: 0px;
}}

QTableWidget#queueCardList::item:selected {{
    background-color: transparent;
}}

QFrame#queueRowCard {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_hairline};
    border-radius: 10px;
}}

QFrame#queueRowCard:hover {{
    background-color: {t.bg_control};
    border-color: {t.border_hover};
}}

QFrame#queueRowCard[selected="true"] {{
    background-color: {t.bg_control};
    border: 1px solid {t.border_focus};
}}

QLabel#dragHandle {{
    color: {t.text_disabled};
    font-size: 13px;
    font-weight: 700;
}}

QLabel#extBadge {{
    background-color: {t.badge_bg};
    color: {t.badge_text};
    border: 1px solid {t.badge_border};
    border-radius: 6px;
    font-size: 10px;
    font-weight: 700;
    padding: 2px 6px;
}}

QLabel#queueFileName {{
    color: {t.text_primary};
    font-size: 13px;
    font-weight: 600;
}}

QLabel#queueStatusLabel {{
    color: {t.text_secondary};
    font-size: 11px;
    font-weight: 500;
}}

QLineEdit#inlinePagesEdit {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11px;
}}

QLineEdit#inlinePagesEdit:focus {{
    border-color: {t.border_focus};
}}

QLineEdit#inlinePagesEdit[invalid="true"] {{
    border: 1.5px solid {t.status_error};
    background-color: {t.status_error_bg};
}}

QLabel#pageCountPill {{
    background-color: {t.bg_control};
    color: {t.text_secondary};
    border: 1px solid {t.border_hairline};
    border-radius: 6px;
    font-size: 10px;
    font-weight: 600;
    padding: 2px 6px;
}}

QLabel#sizeDeltaPill {{
    background-color: {t.status_success_bg};
    color: {t.status_success};
    border: 1px solid {t.status_success_border};
    border-radius: 6px;
    font-size: 10px;
    font-weight: 600;
    padding: 2px 7px;
}}

QFrame#missingEnginePill {{
    background-color: {t.status_warning_bg};
    border: 1px solid {t.status_warning_border};
    border-radius: 14px;
}}

QFrame#missingEnginePill QLabel {{
    color: {t.status_warning};
    font-size: 12px;
    font-weight: 500;
}}

QFrame#dropOverlay {{
    background-color: {"rgba(11, 13, 18, 218)" if mode == ThemeMode.DARK else "rgba(245, 246, 248, 224)"};
    border: 2px dashed {t.border_focus};
    border-radius: 16px;
}}

QLabel#dropOverlayTitle {{
    font-family: "Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif;
    font-size: 20px;
    font-weight: 700;
    color: {t.text_primary};
}}

QFrame#pdfThumbCard {{
    background-color: {t.bg_surface};
    border: 1.5px solid {t.border_hairline};
    border-radius: 10px;
}}

QFrame#pdfThumbCard[selected="true"] {{
    border: 1.5px solid {t.border_focus};
}}

QFrame#pdfThumbCard[excluded="true"] {{
    background-color: {t.bg_canvas};
    border: 1.5px dashed {t.status_error_border};
}}

/* --- Slim Modern Progress Bar --- */
QProgressBar#slimProgress {{
    background-color: {t.progress_track};
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}}

QProgressBar#slimProgress::chunk {{
    background-color: {t.progress_fill};
    border-radius: 3px;
}}

/* --- Text Preview & History Lists --- */
QPlainTextEdit, QTextBrowser {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 10px;
    padding: 10px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}}

QListWidget {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 10px;
    padding: 4px;
    outline: 0;
}}

QListWidget::item {{
    border-bottom: 1px solid {t.border_hairline};
    padding: 6px;
}}

QMenu {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
}}

QMenu::item:selected {{
    background-color: {t.bg_control_hover};
}}

/* --- Scrollbars --- */
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px 0px;
}}

QScrollBar::handle:vertical {{
    background: {t.border_hairline};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.border_focus};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""
