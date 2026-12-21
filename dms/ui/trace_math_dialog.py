"""Dialog for creating a new trace via arithmetic on list measurements."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from dms.trace_math import (
    TRACE_MATH_OPERATIONS,
    compute_trace_math,
    default_result_name,
    get_trace_math_op,
)
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox

TraceEntry = tuple[str, str, np.ndarray, np.ndarray]


class TraceMathDialog(QDialog):
    """Select one or two traces and an arithmetic operation to create a new trace."""

    def __init__(
        self,
        entries: list[TraceEntry],
        *,
        preselected: Sequence[str] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Trace Arithmetic")
        self.setMinimumWidth(420)
        self._entries = list(entries)
        self._entries_by_key = {key: (label, freqs, mag) for key, label, freqs, mag in entries}
        self._name_dirty = False
        self._result: tuple[str, np.ndarray, np.ndarray, str] | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel(
            "Combine or transform traces from the Measurements list. "
            "The result is added as a new trace."
        )
        intro.setWordWrap(True)
        intro.setProperty("tone", "muted")
        layout.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(8)

        self.op_combo = QComboBox()
        for op in TRACE_MATH_OPERATIONS:
            self.op_combo.addItem(op.label, op.key)
        form.addRow("Operation", self.op_combo)

        self.trace_a_combo = QComboBox()
        self.trace_b_combo = QComboBox()
        for key, label, _freqs, _mag in self._entries:
            self.trace_a_combo.addItem(label, key)
            self.trace_b_combo.addItem(label, key)
        form.addRow("Trace A", self.trace_a_combo)

        self._trace_b_label = QLabel("Trace B")
        form.addRow(self._trace_b_label, self.trace_b_combo)

        self._scalar_label = QLabel("Factor")
        self.scalar_spin = QDoubleSpinBox()
        self.scalar_spin.setRange(-120.0, 120.0)
        self.scalar_spin.setDecimals(2)
        self.scalar_spin.setSingleStep(0.5)
        self.scalar_spin.setValue(1.0)
        form.addRow(self._scalar_label, self.scalar_spin)

        self.normalize_check = QCheckBox("Normalize result to 0 dB at 1 kHz")
        form.addRow("", self.normalize_check)

        self.name_edit = QLineEdit()
        form.addRow("Result Name", self.name_edit)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        self.create_btn = QPushButton("Create Trace")
        self.create_btn.setObjectName("btn_start")
        self.create_btn.clicked.connect(self._on_create)
        buttons.addWidget(self.create_btn)
        layout.addLayout(buttons)

        # Preselect up to two traces.
        if preselected:
            idx_a = self.trace_a_combo.findData(preselected[0])
            if idx_a >= 0:
                self.trace_a_combo.setCurrentIndex(idx_a)
            if len(preselected) > 1:
                idx_b = self.trace_b_combo.findData(preselected[1])
                if idx_b >= 0:
                    self.trace_b_combo.setCurrentIndex(idx_b)
            elif self.trace_b_combo.count() > 1:
                self.trace_b_combo.setCurrentIndex(
                    1 if self.trace_a_combo.currentIndex() == 0 else 0
                )
        elif self.trace_b_combo.count() > 1:
            self.trace_b_combo.setCurrentIndex(1)

        self.op_combo.currentIndexChanged.connect(self._sync_controls)
        self.trace_a_combo.currentIndexChanged.connect(self._update_default_name)
        self.trace_b_combo.currentIndexChanged.connect(self._update_default_name)
        self.scalar_spin.valueChanged.connect(self._update_default_name)
        self.name_edit.textEdited.connect(self._mark_name_dirty)

        self._sync_controls()

    def _mark_name_dirty(self) -> None:
        self._name_dirty = True

    def _current_op(self):
        return get_trace_math_op(str(self.op_combo.currentData() or "sub"))

    def _sync_controls(self) -> None:
        op = self._current_op()
        self._trace_b_label.setVisible(op.requires_b)
        self.trace_b_combo.setVisible(op.requires_b)
        self.trace_b_combo.setEnabled(op.requires_b and self.trace_b_combo.count() > 0)
        self._scalar_label.setVisible(op.uses_scalar)
        self.scalar_spin.setVisible(op.uses_scalar)
        if op.uses_scalar:
            self._scalar_label.setText("Offset" if op.key == "offset" else "Factor")
            self.scalar_spin.blockSignals(True)
            self.scalar_spin.setSuffix(op.scalar_suffix)
            self.scalar_spin.setValue(op.default_scalar)
            self.scalar_spin.blockSignals(False)
        self._update_default_name()

    def _update_default_name(self) -> None:
        if self._name_dirty:
            return
        op = self._current_op()
        name_a = self.trace_a_combo.currentText()
        name_b = self.trace_b_combo.currentText() if op.requires_b else ""
        suggested = default_result_name(op.key, name_a, name_b, float(self.scalar_spin.value()))
        self.name_edit.blockSignals(True)
        self.name_edit.setText(suggested)
        self.name_edit.blockSignals(False)

    def _on_create(self) -> None:
        op = self._current_op()
        key_a = str(self.trace_a_combo.currentData() or "")
        entry_a = self._entries_by_key.get(key_a)
        if entry_a is None:
            QMessageBox.warning(self, "Trace Arithmetic", "Select a valid Trace A.")
            return
        label_a, fa, ma = entry_a
        trace_b = None
        label_b = ""
        if op.requires_b:
            key_b = str(self.trace_b_combo.currentData() or "")
            entry_b = self._entries_by_key.get(key_b)
            if entry_b is None:
                QMessageBox.warning(self, "Trace Arithmetic", "Select a valid Trace B.")
                return
            label_b, fb, mb = entry_b
            trace_b = (fb, mb)
        scalar = float(self.scalar_spin.value())
        normalize = bool(self.normalize_check.isChecked())
        try:
            freqs, mag_db = compute_trace_math(
                op.key,
                (fa, ma),
                trace_b,
                scalar=scalar,
                normalize_1khz=normalize,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Trace Arithmetic", str(exc))
            return
        name = self.name_edit.text().strip() or default_result_name(
            op.key, label_a, label_b, scalar
        )
        notes = f"Trace math: {op.label} (A={label_a}"
        if op.requires_b:
            notes += f", B={label_b}"
        if op.uses_scalar:
            notes += f", k={scalar:g}{op.scalar_suffix}"
        if normalize:
            notes += ", normalized at 1 kHz"
        notes += ")"
        self._result = (name, freqs, mag_db, notes)
        self.accept()

    def result_payload(self) -> tuple[str, np.ndarray, np.ndarray, str] | None:
        return self._result
