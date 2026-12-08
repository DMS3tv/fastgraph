"""The photo strip in the R&D notes panel.

Attached photos belong to whichever measurement or group is selected, so the
panel is handed a callable that answers "what is selected right now" and never
reaches into the tree itself.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.rnd_photo_dialogs import CameraCaptureDialog, PhotoViewerDialog

if TYPE_CHECKING:
    from dms.rnd.models import RnDPhoto
    from dms.rnd.photos import RnDPhotoStore


class RnDPhotosPanel(QWidget):
    """Capture, import, review and remove the selected item's photos."""

    changed = pyqtSignal()

    def __init__(
        self,
        photo_store: RnDPhotoStore,
        selected_photos: Callable[[], list[RnDPhoto] | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("layoutRole", "transparent")
        self._photo_store = photo_store
        self._selected_photos = selected_photos
        self._busy = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        header = QHBoxLayout()
        self._photo_count = QLabel("Photos (0)")
        header.addWidget(self._photo_count)
        header.addStretch(1)
        self._capture_photo_btn = QPushButton("Capture...")
        self._capture_photo_btn.setToolTip("Capture a photo from a webcam for the selected item")
        self._capture_photo_btn.clicked.connect(self._capture_photo)
        header.addWidget(self._capture_photo_btn)
        self._import_photo_btn = QPushButton("Import...")
        self._import_photo_btn.setToolTip("Attach an existing image file to the selected item")
        self._import_photo_btn.clicked.connect(self._import_photo)
        header.addWidget(self._import_photo_btn)
        layout.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMaximumHeight(92)
        self._photo_strip = QWidget()
        self._photo_strip.setProperty("layoutRole", "transparent")
        self._photo_strip_layout = QHBoxLayout(self._photo_strip)
        self._photo_strip_layout.setContentsMargins(2, 2, 2, 2)
        self._photo_strip_layout.setSpacing(5)
        self._photo_strip_layout.addStretch(1)
        scroll.setWidget(self._photo_strip)
        layout.addWidget(scroll)

        self.refresh()

    def set_busy(self, busy: bool) -> None:
        """Grey the panel out while the window is busy."""
        self._busy = busy
        self.refresh()

    def selected(self) -> list[RnDPhoto] | None:
        return self._selected_photos()

    def refresh(self) -> None:
        """Redraw the strip from whatever is selected now."""
        photos = self._selected_photos()
        enabled = photos is not None and not self._busy
        self._capture_photo_btn.setEnabled(enabled)
        self._import_photo_btn.setEnabled(enabled)
        self._photo_count.setText(f"Photos ({len(photos or [])})")
        while self._photo_strip_layout.count():
            item = self._photo_strip_layout.takeAt(0)
            if widget := item.widget():
                widget.deleteLater()
        if not photos:
            empty = QLabel("Select an item and add a photo, or no photos attached")
            empty.setProperty("tone", "muted")
            self._photo_strip_layout.addWidget(empty)
        else:
            for photo in photos:
                self._photo_strip_layout.addWidget(self._thumb(photo))
        self._photo_strip_layout.addStretch(1)

    def _thumb(self, photo: RnDPhoto) -> QPushButton:
        button = QPushButton()
        button.setFixedSize(76, 76)
        image = QImage(photo.runtime_path) if photo.runtime_path else QImage()
        if image.isNull():
            button.setText("Missing\nphoto")
        else:
            button.setIcon(
                QIcon(
                    QPixmap.fromImage(image).scaled(
                        68,
                        68,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            )
            button.setIconSize(QSize(68, 68))
        button.setToolTip(photo.caption or photo.display_name)
        button.setEnabled(not self._busy)
        button.clicked.connect(lambda _checked=False, selected=photo: self._open_photo(selected))
        return button

    def _capture_photo(self) -> None:
        photos = self._selected_photos()
        if photos is None:
            return
        dialog = CameraCaptureDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.image is None:
            return
        try:
            photos.append(
                self._photo_store.add_image(
                    dialog.image, display_name="Webcam photo", caption=dialog.caption
                )
            )
        except Exception as exc:
            QMessageBox.warning(self, "Photo Capture Failed", str(exc))
            return
        self.refresh()
        self.changed.emit()

    def _import_photo(self) -> None:
        photos = self._selected_photos()
        if photos is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import R&D Photo",
            "",
            "Image Files (*.jpg *.jpeg *.png *.bmp *.webp);;All Files (*)",
        )
        if not path:
            return
        try:
            photos.append(self._photo_store.import_file(path))
        except Exception as exc:
            QMessageBox.warning(self, "Photo Import Failed", str(exc))
            return
        self.refresh()
        self.changed.emit()

    def _open_photo(self, photo: RnDPhoto) -> None:
        photos = self._selected_photos()
        if photos is None:
            return
        index = photos.index(photo)
        entries = [
            (
                QImage(item.runtime_path) if item.runtime_path else None,
                item.caption,
                item.display_name,
            )
            for item in photos
        ]
        dialog = PhotoViewerDialog(entries, index, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        # Captions are applied first: removing one photo must not throw away
        # the caption the user just typed on another.
        for item, caption in zip(photos, dialog.captions):
            item.caption = caption
        if dialog.remove_requested and dialog.remove_index is not None:
            photos.pop(dialog.remove_index)
        self.refresh()
        self.changed.emit()
