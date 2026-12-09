"""The R&D measurements tree: its widget class, rows and per-row cells.

Row construction and the checkbox/offset/HRTF cells are pure builders — they
take the model object and hand back a widget. Wiring a cell back to the
session is the caller's business: ``install_measurement_toggles`` and
``install_group_toggles`` receive an ``on_set(field, item_id, value)``
callback and never touch the session themselves.
"""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from dms.rnd.models import RnDGroup, RnDMeasurement
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox
from dms.ui.rnd_display import hrtf_label

ROLE_KIND = Qt.ItemDataRole.UserRole
ROLE_ID = Qt.ItemDataRole.UserRole + 1
KIND_GROUP = "group"
KIND_MEASUREMENT = "measurement"

#: Trailing " (3)" count suffix that group rows show after their name.
GROUP_COUNT_SUFFIX = re.compile(r"\s\(\d+\)$")


class RnDTree(QTreeWidget):
    structure_changed = pyqtSignal()

    def dropEvent(self, event) -> None:
        super().dropEvent(event)
        self.structure_changed.emit()


def measurement_item(measurement: RnDMeasurement) -> QTreeWidgetItem:
    item = QTreeWidgetItem([measurement.name, "", "", "", "", "", ""])
    item.setData(0, ROLE_KIND, KIND_MEASUREMENT)
    item.setData(0, ROLE_ID, measurement.id)
    # Drops land between rows, never on one: dropping onto an item is what
    # used to nest a group inside a group and empty it.
    item.setFlags(
        (item.flags() | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsDragEnabled)
        & ~Qt.ItemFlag.ItemIsDropEnabled
    )
    item.setText(1, "")
    item.setText(2, "")
    item.setText(3, "")
    item.setText(4, "")
    item.setText(5, "")
    if measurement.notes:
        item.setToolTip(0, measurement.notes)
    return item


def group_item(group: RnDGroup) -> QTreeWidgetItem:
    label = f"{group.name} ({len(group.measurement_ids)})"
    item = QTreeWidgetItem([label, "", "", "", "", "", ""])
    item.setData(0, ROLE_KIND, KIND_GROUP)
    item.setData(0, ROLE_ID, group.id)
    # Dropping a measurement onto a group is the natural way to file it,
    # so groups stay drop targets. A group dropped onto another group has
    # no place in the session model; the structure-changed handler moves
    # its measurements back to the parent level and warns.
    item.setFlags(
        item.flags()
        | Qt.ItemFlag.ItemIsEditable
        | Qt.ItemFlag.ItemIsDragEnabled
        | Qt.ItemFlag.ItemIsDropEnabled
    )
    item.setText(1, "")
    item.setText(2, "")
    item.setText(3, "")
    item.setText(4, "")
    item.setText(5, "")
    if group.notes:
        item.setToolTip(0, group.notes)
    return item


def checkbox_cell(checked: bool, callback, tooltip: str) -> QWidget:
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(3, 1, 3, 1)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    checkbox = QCheckBox()
    checkbox.setToolTip(tooltip)
    checkbox.setChecked(checked)
    checkbox.stateChanged.connect(lambda _state: callback(checkbox.isChecked()))
    layout.addWidget(checkbox)
    return container


def offset_cell(value: float, callback) -> QWidget:
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(2, 1, 2, 1)
    spin = QDoubleSpinBox()
    spin.setRange(-120.0, 120.0)
    spin.setDecimals(2)
    spin.setSingleStep(0.5)
    spin.setSuffix(" dB")
    spin.setFixedWidth(88)
    spin.setValue(float(value))
    spin.valueChanged.connect(lambda new_value: callback(float(new_value)))
    layout.addWidget(spin)
    return container


def combo_hrtf_name(combo: QComboBox) -> str:
    path = str(combo.currentData() or "")
    if not path:
        return ""
    label = combo.currentText().strip()
    if label.startswith("Missing: "):
        return label.removeprefix("Missing: ").strip()
    return label


def ensure_combo_option(combo: QComboBox, path: str | None, name: str | None, resolve_hrtf) -> None:
    """Add a "Missing: …" entry when the stored HRTF no longer resolves."""
    requested_path = str(path or "")
    if not requested_path and not name:
        return
    resolved = resolve_hrtf(requested_path, name)
    if resolved and combo.findData(resolved) >= 0:
        return
    if requested_path and combo.findData(requested_path) >= 0:
        return
    label = hrtf_label(requested_path, name)
    combo.addItem(f"Missing: {label}", requested_path)


def hrtf_cell(
    measurement: RnDMeasurement,
    options: list[tuple[str, str]],
    *,
    resolve_hrtf,
    on_change,
) -> QComboBox:
    """The row's HRTF combo. ``on_change(measurement_id, path, name)`` fires."""
    combo = QComboBox()
    combo.setToolTip("Apply an HRTF to this R&D measurement")
    combo.setMinimumWidth(92)
    combo.setMaximumWidth(108)
    for label, value in options:
        combo.addItem(label, value)
    resolved = resolve_hrtf(measurement.hrtf_path, measurement.hrtf_name)
    ensure_combo_option(combo, measurement.hrtf_path, measurement.hrtf_name, resolve_hrtf)
    index = combo.findData(resolved or measurement.hrtf_path)
    combo.setCurrentIndex(index if index >= 0 else 0)
    combo.currentIndexChanged.connect(
        lambda _index: on_change(
            measurement.id,
            str(combo.currentData() or ""),
            combo_hrtf_name(combo),
        )
    )
    return combo


def install_measurement_toggles(
    tree: QTreeWidget,
    item: QTreeWidgetItem,
    measurement: RnDMeasurement,
    on_set,
    *,
    hrtf_options: list[tuple[str, str]],
    resolve_hrtf,
    on_hrtf_change,
) -> None:
    """Place the row's cells; ``on_set(field, measurement_id, value)`` applies one.

    The HRTF combo needs the installed-options list, the resolver and the
    two-field change callback; the caller owns all three.
    """
    tree.setItemWidget(
        item,
        1,
        checkbox_cell(
            measurement.top_visible,
            lambda checked, measurement_id=measurement.id: on_set(
                "top_visible", measurement_id, checked
            ),
            "Show this measurement in View 1",
        ),
    )
    tree.setItemWidget(
        item,
        2,
        checkbox_cell(
            measurement.pinned,
            lambda checked, measurement_id=measurement.id: on_set(
                "pinned", measurement_id, checked
            ),
            "Show this measurement in View 2",
        ),
    )
    tree.setItemWidget(
        item,
        4,
        checkbox_cell(
            measurement.milestone,
            lambda checked, measurement_id=measurement.id: on_set(
                "milestone", measurement_id, checked
            ),
            "Mark this measurement as a milestone",
        ),
    )
    tree.setItemWidget(
        item,
        5,
        offset_cell(
            measurement.vertical_offset_db,
            lambda value, measurement_id=measurement.id: on_set(
                "vertical_offset_db", measurement_id, value
            ),
        ),
    )
    tree.setItemWidget(
        item,
        6,
        hrtf_cell(
            measurement,
            hrtf_options,
            resolve_hrtf=resolve_hrtf,
            on_change=on_hrtf_change,
        ),
    )


def install_group_toggles(
    tree: QTreeWidget,
    item: QTreeWidgetItem,
    group: RnDGroup,
    on_set,
) -> None:
    """Place the group row's cells; ``on_set(field, group_id, value)`` applies one."""
    tree.setItemWidget(
        item,
        1,
        checkbox_cell(
            group.visible,
            lambda checked, group_id=group.id: on_set("visible", group_id, checked),
            "Show this whole group in View 1",
        ),
    )
    tree.setItemWidget(
        item,
        2,
        checkbox_cell(
            group.pinned,
            lambda checked, group_id=group.id: on_set("pinned", group_id, checked),
            "Show this whole group in View 2",
        ),
    )
    tree.setItemWidget(
        item,
        3,
        checkbox_cell(
            group.variation_enabled,
            lambda checked, group_id=group.id: on_set("variation_enabled", group_id, checked),
            "Show this group's variation band",
        ),
    )
    tree.setItemWidget(
        item,
        4,
        checkbox_cell(
            group.milestone,
            lambda checked, group_id=group.id: on_set("milestone", group_id, checked),
            "Mark this group as a milestone",
        ),
    )
    tree.setItemWidget(
        item,
        5,
        offset_cell(
            group.vertical_offset_db,
            lambda value, group_id=group.id: on_set("vertical_offset_db", group_id, value),
        ),
    )
    group_label = QLabel("Group")
    group_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    group_label.setProperty("tone", "muted")
    tree.setItemWidget(item, 6, group_label)
