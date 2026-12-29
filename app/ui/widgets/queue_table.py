"""Modern rounded-card File Queue with extension pills, inline PDF Pages, drag handle & slim progress bars."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.models import FileFormat, ItemStatus, QueueItem
from app.ui.widgets.drop_zone import expand_dropped_paths


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


class ReorderableTableWidget(QTableWidget):
    """QTableWidget supporting both internal drag-to-reorder rows and external file/folder drops."""

    row_moved = Signal(int, int)
    external_paths_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("queueCardList")
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        elif event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls() or event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            raw_paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
            expanded = expand_dropped_paths(raw_paths)
            if expanded:
                self.external_paths_dropped.emit(expanded)
                event.acceptProposedAction()
            return

        if event.source() is self:
            src_row = self.currentRow()
            drop_pos = event.position().toPoint()
            dst_row = self.rowAt(drop_pos.y())
            if dst_row < 0:
                dst_row = self.rowCount() - 1
            if src_row >= 0 and dst_row >= 0 and src_row != dst_row:
                self.row_moved.emit(src_row, dst_row)
            event.accept()


class _QueueRowWidgets:
    """Holds live references to a single queued row's card, progress bar, status label & controls."""

    __slots__ = ("card", "progress_bar", "status_lbl", "pages_edit", "remove_btn")

    def __init__(
        self,
        card: QFrame,
        progress_bar: QProgressBar,
        status_lbl: QLabel,
        pages_edit: QLineEdit | None,
        remove_btn: QPushButton,
    ) -> None:
        self.card = card
        self.progress_bar = progress_bar
        self.status_lbl = status_lbl
        self.pages_edit = pages_edit
        self.remove_btn = remove_btn


class QueuePanelWidget(QWidget):
    """Displays the ordered file queue as sleek rounded cards with drag-reorder, badges & inline PDF Pages."""

    queue_changed = Signal()
    preview_requested = Signal(object)
    add_files_clicked = Signal()
    add_folder_clicked = Signal()
    external_paths_dropped = Signal(list)
    pdf_page_range_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[QueueItem] = []
        self._row_refs: list[_QueueRowWidgets] = []
        self._busy = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # Toolbar row
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self._title_lbl = QLabel("File Queue")
        self._title_lbl.setObjectName("sectionHeader")
        toolbar.addWidget(self._title_lbl)

        self._count_lbl = QLabel("0 files")
        self._count_lbl.setObjectName("mutedLabel")
        toolbar.addWidget(self._count_lbl)
        toolbar.addStretch(1)

        self._add_files_btn = QPushButton("+ Files")
        self._add_files_btn.setFixedHeight(32)
        self._add_files_btn.clicked.connect(self.add_files_clicked.emit)
        toolbar.addWidget(self._add_files_btn)

        self._add_folder_btn = QPushButton("+ Folder")
        self._add_folder_btn.setFixedHeight(32)
        self._add_folder_btn.clicked.connect(self.add_folder_clicked.emit)
        toolbar.addWidget(self._add_folder_btn)

        self._up_btn = QPushButton("Up")
        self._up_btn.setFixedHeight(32)
        self._up_btn.setToolTip("Move selected file up (Alt+Up)")
        self._up_btn.clicked.connect(self.move_selected_up)
        toolbar.addWidget(self._up_btn)

        self._down_btn = QPushButton("Down")
        self._down_btn.setFixedHeight(32)
        self._down_btn.setToolTip("Move selected file down (Alt+Down)")
        self._down_btn.clicked.connect(self.move_selected_down)
        toolbar.addWidget(self._down_btn)

        self._preview_btn = QPushButton("Preview")
        self._preview_btn.setFixedHeight(32)
        self._preview_btn.setToolTip("Preview selected file")
        self._preview_btn.clicked.connect(self._emit_selected_preview)
        toolbar.addWidget(self._preview_btn)

        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setFixedHeight(32)
        self._clear_btn.clicked.connect(self.clear_queue)
        toolbar.addWidget(self._clear_btn)

        layout.addLayout(toolbar)

        # Single-column sleek card list
        self.table = ReorderableTableWidget(self)
        self.table.setColumnCount(1)
        self.table.horizontalHeader().setVisible(False)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setFrameShape(QFrame.Shape.NoFrame)

        self.table.row_moved.connect(self._handle_row_moved)
        self.table.external_paths_dropped.connect(self.external_paths_dropped.emit)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.currentCellChanged.connect(self._sync_selected_card_style)
        layout.addWidget(self.table, stretch=1)

        hint = QLabel("Drag rows or press Alt+Up / Alt+Down to set exact merge order. Double-click any item to preview.")
        hint.setObjectName("mutedLabel")
        layout.addWidget(hint)

    @property
    def items(self) -> list[QueueItem]:
        return list(self._items)

    def paths(self) -> list[Path]:
        return [item.source_path for item in self._items]

    def formats(self) -> list[FileFormat]:
        return [item.file_format for item in self._items]

    def first_inline_page_range(self) -> str:
        """Return the first non-empty inline PDF page range entered in the queue."""
        for item in self._items:
            if item.file_format == FileFormat.PDF and item.page_range.strip():
                return item.page_range.strip()
        return ""

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        for btn in (self._add_files_btn, self._add_folder_btn, self._up_btn, self._down_btn, self._clear_btn):
            btn.setEnabled(not busy)
        self.table.setDragEnabled(not busy)
        for ref in self._row_refs:
            ref.remove_btn.setEnabled(not busy)
            if ref.pages_edit is not None:
                ref.pages_edit.setEnabled(not busy)

    def add_paths(self, paths: list[Path]) -> int:
        existing = {item.source_path.resolve() for item in self._items}
        added = 0
        for p in paths:
            try:
                resolved = p.resolve()
                if resolved in existing or not resolved.is_file():
                    continue
                size_bytes = resolved.stat().st_size
            except OSError:
                continue
            fmt = FileFormat.from_path(resolved)
            if fmt is None:
                continue
            self._items.append(
                QueueItem(
                    source_path=resolved,
                    file_format=fmt,
                    size_bytes=size_bytes,
                )
            )
            existing.add(resolved)
            added += 1

        if added:
            self._rebuild_table()
            self.queue_changed.emit()
        return added

    def remove_row(self, row: int) -> None:
        if self._busy or not (0 <= row < len(self._items)):
            return
        self._items.pop(row)
        self._rebuild_table()
        self.queue_changed.emit()

    def remove_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.remove_row(row)

    def clear_queue(self) -> None:
        if self._busy or not self._items:
            return
        self._items.clear()
        self._rebuild_table()
        self.queue_changed.emit()

    def move_selected_up(self) -> None:
        row = self.table.currentRow()
        if not self._busy and row > 0:
            self._handle_row_moved(row, row - 1)

    def move_selected_down(self) -> None:
        row = self.table.currentRow()
        if not self._busy and 0 <= row < len(self._items) - 1:
            self._handle_row_moved(row, row + 1)

    def reset_statuses(self) -> None:
        for item in self._items:
            item.status = ItemStatus.PENDING
            item.progress = 0
            item.error_message = ""
        self._rebuild_table()

    def update_item_progress(self, row: int, percent: int, stage: str) -> None:
        if not (0 <= row < len(self._items)):
            return
        item = self._items[row]
        item.status = ItemStatus.RUNNING
        item.progress = percent
        if row < len(self._row_refs):
            ref = self._row_refs[row]
            ref.progress_bar.setValue(percent)
            ref.status_lbl.setText(stage if "OCR" in stage else f"{percent}%")
            ref.card.setToolTip(stage)

    def mark_item_finished(self, row: int, success: bool, error_message: str = "") -> None:
        if not (0 <= row < len(self._items)):
            return
        item = self._items[row]
        item.status = ItemStatus.DONE if success else ItemStatus.FAILED
        item.progress = 100 if success else 0
        item.error_message = error_message
        if row < len(self._row_refs):
            ref = self._row_refs[row]
            ref.progress_bar.setValue(100 if success else 0)
            ref.status_lbl.setText("Done" if success else "Failed")
            if error_message:
                ref.card.setToolTip(error_message)

    def _handle_row_moved(self, src_row: int, dst_row: int) -> None:
        if self._busy or src_row == dst_row:
            return
        moved = self._items.pop(src_row)
        self._items.insert(dst_row, moved)
        self._rebuild_table(selected_row=dst_row)
        self.queue_changed.emit()

    def _on_double_click(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._items):
            self.preview_requested.emit(self._items[row].source_path)

    def _emit_selected_preview(self) -> None:
        row = self.table.currentRow()
        if row < 0 and self._items:
            row = 0
        if 0 <= row < len(self._items):
            self.preview_requested.emit(self._items[row].source_path)

    def _sync_selected_card_style(self, current_row: int, _c: int, _prev_row: int, _pc: int) -> None:
        for idx, ref in enumerate(self._row_refs):
            is_sel = idx == current_row
            if ref.card.property("selected") != is_sel:
                ref.card.setProperty("selected", is_sel)
                ref.card.style().unpolish(ref.card)
                ref.card.style().polish(ref.card)

    def _on_inline_pages_changed(self, row: int, text: str) -> None:
        if 0 <= row < len(self._items):
            self._items[row].page_range = text.strip()
            self.pdf_page_range_changed.emit(self.first_inline_page_range())

    def _rebuild_table(self, selected_row: int | None = None) -> None:
        self.table.setRowCount(len(self._items))
        self._row_refs.clear()
        count = len(self._items)
        self._count_lbl.setText(f"{count} file" if count == 1 else f"{count} files")

        for idx, item in enumerate(self._items):
            self.table.setRowHeight(idx, 56)
            placeholder = QTableWidgetItem("")
            self.table.setItem(idx, 0, placeholder)

            wrapper = QWidget()
            wrap_layout = QVBoxLayout(wrapper)
            wrap_layout.setContentsMargins(0, 3, 2, 3)
            wrap_layout.setSpacing(0)

            card = QFrame()
            card.setObjectName("queueRowCard")
            card.setProperty("selected", selected_row == idx)
            card.setToolTip(item.error_message or str(item.source_path))
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(12, 6, 10, 6)
            card_layout.setSpacing(10)

            # Drag-reorder handle + index
            grip = QLabel("⋮⋮")
            grip.setObjectName("dragHandle")
            grip.setFixedWidth(14)
            grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            card_layout.addWidget(grip)

            idx_lbl = QLabel(str(idx + 1))
            idx_lbl.setObjectName("mutedLabel")
            idx_lbl.setFixedWidth(18)
            idx_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            idx_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            card_layout.addWidget(idx_lbl)

            # Monochrome extension badge pill
            badge = QLabel(item.file_format.label)
            badge.setObjectName("extBadge")
            badge.setFixedWidth(50)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            card_layout.addWidget(badge)

            # File name + muted size
            info_col = QVBoxLayout()
            info_col.setContentsMargins(0, 0, 0, 0)
            info_col.setSpacing(1)
            name_lbl = QLabel(item.source_path.name)
            name_lbl.setObjectName("queueFileName")
            name_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            size_lbl = QLabel(_format_size(item.size_bytes))
            size_lbl.setObjectName("mutedLabel")
            size_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            info_col.addWidget(name_lbl)
            info_col.addWidget(size_lbl)
            card_layout.addLayout(info_col, stretch=1)

            # Optional inline PDF Pages input
            pages_edit: QLineEdit | None = None
            if item.file_format == FileFormat.PDF:
                pages_edit = QLineEdit(item.page_range)
                pages_edit.setObjectName("inlinePagesEdit")
                pages_edit.setPlaceholderText("Pages: All")
                pages_edit.setToolTip("PDF page range (e.g. 1-5, 8, 12-15)")
                pages_edit.setFixedWidth(104)
                pages_edit.setFixedHeight(26)
                pages_edit.setEnabled(not self._busy)
                pages_edit.textChanged.connect(lambda txt, r=idx: self._on_inline_pages_changed(r, txt))
                card_layout.addWidget(pages_edit)

            # Slim 6px progress bar + compact status label
            prog_col = QVBoxLayout()
            prog_col.setContentsMargins(4, 0, 4, 0)
            prog_col.setSpacing(4)
            status_lbl = QLabel(item.status.value)
            status_lbl.setObjectName("queueStatusLabel")
            status_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            status_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            bar = QProgressBar()
            bar.setObjectName("slimProgress")
            bar.setRange(0, 100)
            bar.setValue(item.progress)
            bar.setTextVisible(False)
            bar.setFixedWidth(112)
            bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            prog_col.addWidget(status_lbl)
            prog_col.addWidget(bar)
            card_layout.addLayout(prog_col)

            # Subtle View & Remove actions
            prev_btn = QPushButton("View")
            prev_btn.setObjectName("rowIconButton")
            prev_btn.setFixedHeight(26)
            prev_btn.clicked.connect(lambda _c=False, p=item.source_path: self.preview_requested.emit(p))
            card_layout.addWidget(prev_btn)

            rem_btn = QPushButton("✕")
            rem_btn.setObjectName("rowRemoveButton")
            rem_btn.setToolTip("Remove from queue")
            rem_btn.setFixedSize(26, 26)
            rem_btn.setEnabled(not self._busy)
            rem_btn.clicked.connect(lambda _c=False, r=idx: self.remove_row(r))
            card_layout.addWidget(rem_btn)

            wrap_layout.addWidget(card)
            self.table.setCellWidget(idx, 0, wrapper)
            self._row_refs.append(_QueueRowWidgets(card, bar, status_lbl, pages_edit, rem_btn))

        if selected_row is not None and 0 <= selected_row < len(self._items):
            self.table.selectRow(selected_row)
