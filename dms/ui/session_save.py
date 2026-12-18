"""Shared final-path handling for the session save dialogs.

The Measure and R&D save flows accept a name the user typed and append the
canonical session extension afterwards, so the name the dialog validated is
not the name that gets written. The check therefore happens here, on the
final path: an existing file is always confirmed before it is replaced.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QMessageBox, QWidget

from dms.file_io import ensure_extension


def resolve_session_save_path(
    parent: QWidget,
    selected_path: str | Path,
    suffix: str,
    *,
    title: str,
) -> Path | None:
    """Return the canonical save path, or ``None`` when replacement is declined.

    ``ensure_extension`` can append or widen the suffix after the save dialog
    has accepted the typed name, so a file can hide behind a name the dialog
    approved. The final path is checked for existence here and the user is
    asked before an existing file is overwritten; declining leaves it
    untouched and signals the cancellation with ``None``.
    """
    path = ensure_extension(Path(selected_path), suffix)
    if path.exists():
        choice = QMessageBox.question(
            parent,
            title,
            f"Replace {path.name}?\n\n{path.parent}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return None
    return path
