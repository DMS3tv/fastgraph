"""Free-field speaker polar and directivity measurement workspace."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from dms.audio_engine import SweepWorker
from dms.polar.io import export_polar_txt_folder, load_polar_session, save_polar_session
from dms.polar.models import POLAR_STEP_OPTIONS, PolarSession
from dms.polar.processing import (
    angle_average_curve,
    compute_directivity_grid,
)
from dms.processing import (
    FEET_TO_METERS,
    GATE_MS_MAX,
    GATE_MS_MIN,
    SweepDeconvolution,
    cutoff_hz_to_gate_ms,
    deconvolve_sweep,
    frequency_response_from_ir,
    gate_from_geometry,
    gate_ms_to_cutoff_hz,
    generate_log_sweep,
    window_impulse_response,
)
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox
from dms.ui.modern_spinbox import ModernSpinBox as QSpinBox
from dms.ui.polar_plots import (
    DirectivitySonogramWidget,
    PolarAnglePreviewWidget,
    PolarGlobeWidget,
)
from dms.ui.polar_stage_widget import PolarStageWidget
from dms.ui.sweep_runner import SweepRunner
from dms.ui.toggle_switch import ToggleSwitch

if TYPE_CHECKING:
    from dms.settings_manager import SettingsManager
    from dms.ui.main_window import MainWindow

_SWEEP_F_MIN = 20.0
_SWEEP_F_MAX = 20000.0


def _section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("typographyRole", "section")
    return label


def _hairline_divider() -> QWidget:
    line = QWidget()
    line.setFixedHeight(1)
    line.setObjectName("polar_section_divider")
    return line


class PolarTab(QWidget):
    """Guided multi-angle free-field speaker polar measurement tab."""

    session_changed = pyqtSignal()

    def __init__(self, window: MainWindow, settings: SettingsManager) -> None:
        super().__init__()
        self._window = window
        self._settings = settings
        self.session = PolarSession()
        self._active_angle: int = 0
        self._last_plane: str = self.session.config.plane
        self._view_mode: str = "globe"
        self._sweeping: bool = False
        self._pending_deconv: SweepDeconvolution | None = None
        self._pending_angle: int | None = None
        self.sweep_runner = SweepRunner(self)

        self._build_ui()
        self._sync_controls_from_session()
        self._refresh_all()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)
        root.addWidget(splitter, 1)

        splitter.addWidget(self._build_sidebar())
        splitter.addWidget(self._build_workspace())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([350, 930])

    def _build_sidebar(self) -> QWidget:
        sidebar_container = QWidget()
        sidebar_container.setObjectName("polar_sidebar_container")
        sidebar_container.setMinimumWidth(330)
        sidebar_container.setMaximumWidth(440)
        sidebar_outer = QVBoxLayout(sidebar_container)
        sidebar_outer.setContentsMargins(0, 0, 0, 0)
        sidebar_outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_body = QWidget()
        scroll_body.setProperty("layoutRole", "transparent")
        side = QVBoxLayout(scroll_body)
        side.setContentsMargins(10, 10, 10, 10)
        side.setSpacing(8)

        self.stage_widget = PolarStageWidget(self.session)
        self.stage_widget.angle_selected.connect(self.select_angle)
        side.addWidget(self.stage_widget)

        self.instruction_label = QLabel()
        self.instruction_label.setWordWrap(True)
        self.instruction_label.setProperty("tone", "accent")
        side.addWidget(self.instruction_label)

        side.addWidget(_hairline_divider())
        side.addWidget(_section_label("Scan Setup"))
        side.addLayout(self._build_scan_form())
        side.addWidget(_hairline_divider())
        side.addWidget(_section_label("Geometry & Gate"))
        side.addLayout(self._build_geometry_form())
        side.addStretch(1)
        scroll.setWidget(scroll_body)
        sidebar_outer.addWidget(scroll, 1)
        sidebar_outer.addWidget(self._build_sidebar_footer(), 0)
        return sidebar_container

    def _build_scan_form(self) -> QFormLayout:
        scan_form = QFormLayout()
        scan_form.setContentsMargins(0, 0, 0, 0)
        scan_form.setSpacing(6)

        self.symmetry_combo = QComboBox()
        self.symmetry_combo.addItem("0°–180° Mirrored", "half")
        self.symmetry_combo.addItem("Front ±90°", "front")
        self.symmetry_combo.addItem("Full 360°", "full")
        self.symmetry_combo.currentIndexChanged.connect(self._on_scan_config_changed)
        scan_form.addRow("Symmetry", self.symmetry_combo)

        self.step_combo = QComboBox()
        for step in POLAR_STEP_OPTIONS:
            self.step_combo.addItem(f"{step}°", step)
        self.step_combo.currentIndexChanged.connect(self._on_scan_config_changed)
        scan_form.addRow("Step", self.step_combo)

        self.plane_combo = QComboBox()
        self.plane_combo.addItem("Horizontal", "horizontal")
        self.plane_combo.addItem("Vertical", "vertical")
        self.plane_combo.currentIndexChanged.connect(self._on_scan_config_changed)
        scan_form.addRow("Plane", self.plane_combo)

        self.sweeps_per_angle_spin = QSpinBox()
        self.sweeps_per_angle_spin.setRange(1, 10)
        self.sweeps_per_angle_spin.valueChanged.connect(self._on_scan_config_changed)
        scan_form.addRow("Sweeps / angle", self.sweeps_per_angle_spin)

        self.method_combo = QComboBox()
        self.method_combo.addItem("Rotate Speaker", "rotate_speaker")
        self.method_combo.addItem("Lay Speaker on Side", "side_mounted")
        self.method_combo.addItem("Move Mic", "move_mic")
        self.method_combo.currentIndexChanged.connect(self._on_scan_config_changed)
        scan_form.addRow("Method", self.method_combo)

        self.auto_keep_toggle = ToggleSwitch("Auto-keep sweeps")
        self.auto_keep_toggle.toggled.connect(self._on_scan_config_changed)
        scan_form.addRow("", self.auto_keep_toggle)
        return scan_form

    def _build_geometry_form(self) -> QFormLayout:
        geo_form = QFormLayout()
        geo_form.setContentsMargins(0, 0, 0, 0)
        geo_form.setSpacing(6)

        self.geo_unit_combo = QComboBox()
        self.geo_unit_combo.addItem("Meters (m)", "m")
        self.geo_unit_combo.addItem("Feet (ft)", "ft")
        self.geo_unit_combo.currentIndexChanged.connect(self._on_geo_unit_changed)
        geo_form.addRow("Units", self.geo_unit_combo)

        self.mic_dist_spin = QDoubleSpinBox()
        self.mic_dist_spin.setRange(0.05, 50.0)
        self.mic_dist_spin.setSingleStep(0.1)
        self.mic_dist_spin.setDecimals(2)
        self.mic_dist_spin.valueChanged.connect(self._on_geometry_spin_changed)
        geo_form.addRow("Mic distance", self.mic_dist_spin)

        self.spk_height_spin = QDoubleSpinBox()
        self.spk_height_spin.setRange(0.05, 50.0)
        self.spk_height_spin.setSingleStep(0.1)
        self.spk_height_spin.setDecimals(2)
        self.spk_height_spin.valueChanged.connect(self._on_geometry_spin_changed)
        geo_form.addRow("Speaker height", self.spk_height_spin)

        self.mic_height_spin = QDoubleSpinBox()
        self.mic_height_spin.setRange(0.05, 50.0)
        self.mic_height_spin.setSingleStep(0.1)
        self.mic_height_spin.setDecimals(2)
        geo_form.addRow("Mic height", self.mic_height_spin)

        self.apply_geo_btn = QPushButton("Apply Geometry Gate")
        self.apply_geo_btn.clicked.connect(self._apply_geometry_gate)
        geo_form.addRow("", self.apply_geo_btn)

        self.gate_toggle = ToggleSwitch("Time gate enabled")
        self.gate_toggle.toggled.connect(self._on_gate_changed)
        geo_form.addRow("", self.gate_toggle)

        self.gate_ms_spin = QDoubleSpinBox()
        self.gate_ms_spin.setRange(GATE_MS_MIN, GATE_MS_MAX)
        self.gate_ms_spin.setSingleStep(0.5)
        self.gate_ms_spin.setDecimals(1)
        self.gate_ms_spin.setSuffix(" ms")
        self.gate_ms_spin.valueChanged.connect(self._on_gate_ms_changed)
        geo_form.addRow("Post window", self.gate_ms_spin)

        self.gate_hz_spin = QDoubleSpinBox()
        self.gate_hz_spin.setRange(5.0, 20000.0)
        self.gate_hz_spin.setSingleStep(10.0)
        self.gate_hz_spin.setDecimals(0)
        self.gate_hz_spin.setSuffix(" Hz")
        self.gate_hz_spin.valueChanged.connect(self._on_gate_hz_changed)
        geo_form.addRow("Valid above", self.gate_hz_spin)
        return geo_form

    def _build_sidebar_footer(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("polar_sidebar_footer")
        footer_row = QHBoxLayout(footer)
        footer_row.setContentsMargins(8, 6, 8, 6)
        footer_row.setSpacing(6)
        self.save_btn = QPushButton("Save")
        self.save_btn.setRole("default")
        self.save_btn.clicked.connect(self._save_session_dialog)
        self.load_btn = QPushButton("Load")
        self.load_btn.clicked.connect(self._load_session_dialog)
        self.export_txt_btn = QPushButton("Export .txt")
        self.export_txt_btn.clicked.connect(self._export_txt_dialog)
        self.export_png_btn = QPushButton("PNG")
        self.export_png_btn.setToolTip("Export the active polar chart as a PNG image")
        self.export_png_btn.clicked.connect(self._export_png_dialog)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setRole("danger")
        self.reset_btn.clicked.connect(self._reset_session)
        for btn in (
            self.save_btn,
            self.load_btn,
            self.export_txt_btn,
            self.export_png_btn,
            self.reset_btn,
        ):
            footer_row.addWidget(btn)
        return footer

    def _build_workspace(self) -> QWidget:
        right = QWidget()
        right.setProperty("layoutRole", "transparent")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        right_layout.addWidget(self._build_capture_bar(), 0)
        right_layout.addWidget(self._build_view_bar(), 0)

        self.globe_widget = PolarGlobeWidget()
        self.sonogram_widget = DirectivitySonogramWidget()
        self.sonogram_widget.setVisible(False)
        right_layout.addWidget(self.globe_widget, 1)
        right_layout.addWidget(self.sonogram_widget, 1)

        self.preview_widget = PolarAnglePreviewWidget()
        right_layout.addWidget(self.preview_widget, 0)
        return right

    def _build_capture_bar(self) -> QWidget:
        capture_bar = QWidget()
        capture_bar.setObjectName("polar_capture_bar")
        cap = QHBoxLayout(capture_bar)
        cap.setContentsMargins(10, 6, 10, 6)
        cap.setSpacing(8)

        self.measure_btn = QPushButton("Measure 0°")
        self.measure_btn.setObjectName("btn_start")
        self.measure_btn.clicked.connect(self.start_sweep)
        cap.addWidget(self.measure_btn)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("btn_cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_sweep)
        cap.addWidget(self.cancel_btn)

        self.keep_btn = QPushButton("Keep")
        self.keep_btn.setObjectName("btn_keep")
        self.keep_btn.setEnabled(False)
        self.keep_btn.clicked.connect(self.keep_pending_sweep)
        cap.addWidget(self.keep_btn)

        self.fail_btn = QPushButton("Fail / Redo")
        self.fail_btn.setObjectName("btn_fail")
        self.fail_btn.setEnabled(False)
        self.fail_btn.clicked.connect(self.fail_pending_sweep)
        cap.addWidget(self.fail_btn)

        cap.addStretch(1)
        out_label = QLabel("Output")
        out_label.setProperty("tone", "muted")
        cap.addWidget(out_label)
        self.output_level_spin = QDoubleSpinBox()
        self.output_level_spin.setRange(-120.0, 0.0)
        self.output_level_spin.setSingleStep(0.5)
        self.output_level_spin.setDecimals(1)
        self.output_level_spin.setSuffix(" dB")
        self.output_level_spin.setFixedWidth(96)
        self.output_level_spin.setValue(
            max(-120.0, min(0.0, float(self._settings.get("queue_output_level_db") or -12.0)))
        )
        cap.addWidget(self.output_level_spin)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(120)
        cap.addWidget(self.progress_bar)

        self.progress_label = QLabel("0 / 13 angles")
        self.progress_label.setProperty("tone", "muted")
        cap.addWidget(self.progress_label)
        return capture_bar

    def _build_view_bar(self) -> QWidget:
        view_bar = QWidget()
        view_bar.setObjectName("polar_view_bar")
        vb = QHBoxLayout(view_bar)
        vb.setContentsMargins(10, 5, 10, 5)
        vb.setSpacing(8)

        self._view_buttons: dict[str, QPushButton] = {}
        for idx, (mode, label) in enumerate((("globe", "Polar Globe"), ("sonogram", "Sonogram"))):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(mode == self._view_mode)
            btn.setProperty("measureSegment", True)
            btn.setProperty("segmentPosition", "first" if idx == 0 else "last")
            btn.clicked.connect(lambda _c=False, m=mode: self.set_view_mode(m))
            vb.addWidget(btn)
            self._view_buttons[mode] = btn

        self.normalize_toggle = ToggleSwitch("Normalize to 0°")
        self.normalize_toggle.setChecked(self.session.normalized_to_on_axis)
        self.normalize_toggle.toggled.connect(self._on_view_options_changed)
        vb.addWidget(self.normalize_toggle)

        self.stepped_toggle = ToggleSwitch("Stepped 3 dB")
        self.stepped_toggle.setChecked(True)
        self.stepped_toggle.toggled.connect(self._on_stepped_toggled)
        vb.addWidget(self.stepped_toggle)

        smooth_label = QLabel("Smoothing")
        smooth_label.setProperty("tone", "muted")
        vb.addWidget(smooth_label)
        self.smoothing_combo = QComboBox()
        for frac in (6, 12, 24, 48):
            self.smoothing_combo.addItem(f"1/{frac} oct", frac)
        self.smoothing_combo.setCurrentIndex(1)
        self.smoothing_combo.currentIndexChanged.connect(self._on_view_options_changed)
        vb.addWidget(self.smoothing_combo)

        vb.addStretch(1)
        return view_bar

    def apply_theme(self, theme: str, brand_mode: bool = False) -> None:
        self.stage_widget.apply_theme(theme, brand_mode)
        self.globe_widget.apply_theme(theme, brand_mode)
        self.sonogram_widget.apply_theme(theme, brand_mode)
        self.preview_widget.apply_theme(theme, brand_mode)

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode if mode in {"globe", "sonogram"} else "globe"
        for key, btn in self._view_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == self._view_mode)
            btn.blockSignals(False)
        self.globe_widget.setVisible(self._view_mode == "globe")
        self.sonogram_widget.setVisible(self._view_mode == "sonogram")

    def _on_stepped_toggled(self, checked: bool) -> None:
        self.globe_widget.set_stepped(bool(checked))
        self.sonogram_widget.set_stepped(bool(checked))

    def select_angle(self, angle_deg: int) -> None:
        self._active_angle = int(angle_deg)
        self.stage_widget.set_active_angle(self._active_angle)
        self._refresh_status_and_preview()

    def _sync_controls_from_session(self) -> None:
        widgets = (
            self.symmetry_combo,
            self.step_combo,
            self.plane_combo,
            self.sweeps_per_angle_spin,
            self.method_combo,
            self.auto_keep_toggle,
            self.geo_unit_combo,
            self.mic_dist_spin,
            self.spk_height_spin,
            self.mic_height_spin,
            self.gate_toggle,
            self.gate_ms_spin,
            self.gate_hz_spin,
            self.normalize_toggle,
            self.smoothing_combo,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.symmetry_combo.setCurrentIndex(
                self.symmetry_combo.findData(self.session.config.symmetry)
            )
            step_idx = self.step_combo.findData(self.session.config.normalized_step())
            self.step_combo.setCurrentIndex(max(0, step_idx))
            self.plane_combo.setCurrentIndex(self.plane_combo.findData(self.session.config.plane))
            self.sweeps_per_angle_spin.setValue(int(self.session.config.sweeps_per_angle))
            self.method_combo.setCurrentIndex(
                self.method_combo.findData(self.session.config.measurement_method)
            )
            self.auto_keep_toggle.setChecked(bool(self.session.config.auto_keep))

            unit = self.session.geometry.unit
            factor = 1.0 / FEET_TO_METERS if unit == "ft" else 1.0
            suffix = " ft" if unit == "ft" else " m"
            self.geo_unit_combo.setCurrentIndex(self.geo_unit_combo.findData(unit))
            for spin, val in (
                (self.mic_dist_spin, self.session.geometry.mic_distance_m),
                (self.spk_height_spin, self.session.geometry.speaker_height_m),
                (self.mic_height_spin, self.session.geometry.mic_height_m),
            ):
                spin.setSuffix(suffix)
                spin.setValue(val * factor)

            self.gate_toggle.setChecked(bool(self.session.gate.enabled))
            self.gate_ms_spin.setValue(self.session.gate.post_ms)
            self.gate_hz_spin.setValue(gate_ms_to_cutoff_hz(self.session.gate.post_ms))
            self.normalize_toggle.setChecked(bool(self.session.normalized_to_on_axis))
            sm_idx = self.smoothing_combo.findData(int(self.session.smoothing_fraction))
            self.smoothing_combo.setCurrentIndex(max(0, sm_idx))
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _on_scan_config_changed(self, *_args) -> None:
        new_plane = str(self.plane_combo.currentData())
        new_sym = str(self.symmetry_combo.currentData())
        new_method = str(self.method_combo.currentData())

        # Smart defaults when switching between horizontal and vertical planes.
        if new_plane == "vertical" and self._last_plane != "vertical":
            if new_sym == "half":
                new_sym = "front"
            if new_method == "rotate_speaker":
                new_method = "side_mounted"
        elif new_plane == "horizontal" and self._last_plane != "horizontal":
            if new_method == "side_mounted":
                new_method = "rotate_speaker"
        self._last_plane = new_plane

        self.session.config.symmetry = new_sym  # type: ignore[assignment]
        self.session.config.step_deg = int(self.step_combo.currentData())
        self.session.config.plane = new_plane  # type: ignore[assignment]
        self.session.config.sweeps_per_angle = int(self.sweeps_per_angle_spin.value())
        self.session.config.measurement_method = new_method  # type: ignore[assignment]
        self.session.config.auto_keep = bool(self.auto_keep_toggle.isChecked())
        self._sync_controls_from_session()
        targets = self.session.target_angles()
        if self._active_angle not in targets and targets:
            self._active_angle = targets[0]
        self.stage_widget.set_session(self.session)
        self.stage_widget.set_active_angle(self._active_angle)
        self._refresh_all()
        self.session_changed.emit()

    def _on_geometry_spin_changed(self, *_args) -> None:
        d_m, h1_m, h2_m = self._geometry_meters()
        self.session.geometry.mic_distance_m = d_m
        self.session.geometry.speaker_height_m = h1_m
        self.session.geometry.mic_height_m = h2_m
        self.instruction_label.setText(self.stage_widget.instruction_text())

    def _on_geo_unit_changed(self, *_args) -> None:
        unit = str(self.geo_unit_combo.currentData())
        self.session.geometry.unit = "ft" if unit == "ft" else "m"
        self._sync_controls_from_session()

    def _geometry_meters(self) -> tuple[float, float, float]:
        factor = FEET_TO_METERS if self.session.geometry.unit == "ft" else 1.0
        return (
            float(self.mic_dist_spin.value()) * factor,
            float(self.spk_height_spin.value()) * factor,
            float(self.mic_height_spin.value()) * factor,
        )

    def _apply_geometry_gate(self) -> None:
        d_m, h1_m, h2_m = self._geometry_meters()
        self.session.geometry.mic_distance_m = d_m
        self.session.geometry.speaker_height_m = h1_m
        self.session.geometry.mic_height_m = h2_m
        try:
            result = gate_from_geometry(d_m, h1_m, h2_m)
        except ValueError as exc:
            self._window.show_status(f"Geometry gate error: {exc}")
            return
        self.session.gate = replace(
            self.session.gate,
            enabled=True,
            post_ms=max(GATE_MS_MIN, min(GATE_MS_MAX, result.gate_ms)),
        )
        self._sync_controls_from_session()
        self._refresh_all()
        self._window.show_status(
            f"Polar gate set to {self.session.gate.post_ms:.1f} ms "
            f"(valid above {result.cutoff_hz:.0f} Hz)." + self._fixed_gate_note()
        )

    def _fixed_gate_note(self) -> str:
        """Explain that sweeps loaded from a saved session cannot be re-gated."""
        loaded = sum(len(data.raw_curves) for data in self.session.angles.values())
        if loaded == 0:
            return ""
        subject = (
            "1 loaded sweep keeps the gate it was"
            if loaded == 1
            else (f"{loaded} loaded sweeps keep the gate they were")
        )
        return f" {subject} saved with; only sweeps measured this session are re-gated."

    def _after_gate_change(self) -> None:
        self._refresh_all()
        note = self._fixed_gate_note()
        if note:
            self._window.show_status(note.strip())

    def _on_gate_changed(self, checked: bool) -> None:
        self.session.gate = replace(self.session.gate, enabled=bool(checked))
        self._after_gate_change()

    def _on_gate_ms_changed(self, value: float) -> None:
        ms = max(GATE_MS_MIN, min(GATE_MS_MAX, float(value)))
        self.session.gate = replace(self.session.gate, post_ms=ms)
        self.gate_hz_spin.blockSignals(True)
        self.gate_hz_spin.setValue(gate_ms_to_cutoff_hz(ms))
        self.gate_hz_spin.blockSignals(False)
        self._after_gate_change()

    def _on_gate_hz_changed(self, value: float) -> None:
        ms = max(GATE_MS_MIN, min(GATE_MS_MAX, cutoff_hz_to_gate_ms(max(0.1, float(value)))))
        self.session.gate = replace(self.session.gate, post_ms=ms)
        self.gate_ms_spin.blockSignals(True)
        self.gate_ms_spin.setValue(ms)
        self.gate_ms_spin.blockSignals(False)
        self._after_gate_change()

    def _on_view_options_changed(self, *_args) -> None:
        self.session.normalized_to_on_axis = bool(self.normalize_toggle.isChecked())
        self.session.smoothing_fraction = int(self.smoothing_combo.currentData() or 12)
        self._refresh_all()

    def _refresh_all(self) -> None:
        self._refresh_plots()
        self._refresh_status_and_preview()

    def _refresh_plots(self) -> None:
        grid = compute_directivity_grid(self.session)
        self.globe_widget.set_grid(grid)
        self.sonogram_widget.set_grid(grid)

    def _refresh_status_and_preview(self) -> None:
        targets = self.session.target_angles()
        completed = self.session.completed_count()
        total = len(targets)
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(completed)
        self.progress_label.setText(f"{completed} / {total} angles")
        self.instruction_label.setText(self.stage_widget.instruction_text())
        self.measure_btn.setText(f"Measure {self._active_angle:+d}°")

        reviewing = self._pending_deconv is not None
        self.measure_btn.setEnabled(not self._sweeping and not reviewing)
        self.cancel_btn.setEnabled(self._sweeping)
        self.keep_btn.setEnabled(reviewing)
        self.fail_btn.setEnabled(reviewing)

        data = self.session.angles.get(self._active_angle)
        avg_curve = (
            angle_average_curve(data, self.session.gate, self.session.smoothing_fraction)
            if data is not None and data.sweep_count > 0
            else None
        )
        pending_curve = None
        deconv_for_ir = None
        if self._pending_deconv is not None and self._pending_angle == self._active_angle:
            deconv_for_ir = self._pending_deconv
            ir_win = (
                window_impulse_response(
                    deconv_for_ir,
                    **self.session.gate.window_kwargs(),
                )
                if self.session.gate.enabled
                else window_impulse_response(deconv_for_ir)
            )
            pending_curve = frequency_response_from_ir(ir_win, deconv_for_ir.fs, bin_hz_max=0.5)
        elif data is not None and data.deconvolutions:
            deconv_for_ir = data.deconvolutions[-1]

        cutoff = (
            gate_ms_to_cutoff_hz(self.session.gate.post_ms) if self.session.gate.enabled else None
        )
        self.preview_widget.update_preview(
            angle_deg=self._active_angle,
            avg_curve=avg_curve,
            pending_curve=pending_curve,
            deconv=deconv_for_ir,
            gate=self.session.gate,
            gate_cutoff_hz=cutoff,
        )
        self.stage_widget.update()

    def start_sweep(self) -> None:
        if self._sweeping or self._pending_deconv is not None:
            return
        output_device = self._window.devices.current_output_device()
        input_device = self._window.devices.current_input_device()
        if output_device is None or input_device is None:
            self._window.show_status("Select audio input and output devices before measuring.")
            return
        self._window.stop_rta_audio()
        self._window.devices.stop_level_monitor()
        fs = int(self._settings.get("sample_rate"))
        sweep = generate_log_sweep(
            duration=float(self._settings.get("sweep_duration")),
            fs=fs,
            f_low=_SWEEP_F_MIN,
            f_high=_SWEEP_F_MAX,
        )
        gain = 10.0 ** (float(self.output_level_spin.value()) / 20.0)
        sweep = (sweep * gain).astype(np.float32, copy=False)

        worker = SweepWorker()
        worker.finished.connect(lambda rec, sw, rate=fs: self.receive_sweep(rec, sw, rate))
        worker.error.connect(self._on_sweep_error)
        self._sweeping = True
        self._refresh_status_and_preview()

        started = self.sweep_runner.start(
            lambda: worker,
            sweep=sweep,
            output_device=output_device,
            input_device=input_device,
            output_device_label=self._window.devices.current_output_device_label(),
            input_device_label=self._window.devices.current_input_device_label(),
            input_channel=self._window.devices.current_input_channel(),
            output_channel=None,
            fs=fs,
            buffer_size=int(self._settings.get("buffer_size")),
            pre_silence=float(self._settings.get("pre_sweep_silence")),
            post_silence=float(self._settings.get("post_sweep_silence")),
            latency=self._window.devices.sweep_latency_mode(),
            bluetooth_headphone_mode=bool(self._settings.get("bluetooth_headphone_mode")),
            start_alignment_confidence_min=float(
                self._settings.get("start_alignment_confidence_min")
            ),
            end_marker_confidence_min=float(self._settings.get("end_marker_confidence_min")),
            timing_drift_max_ms=float(self._settings.get("timing_drift_max_ms")),
            sweep_noise_margin_min_db=float(self._settings.get("sweep_noise_margin_min_db")),
            snr_warn_db=float(self._settings.get("snr_warn_db")),
            failed_recording_dir=None,
            sweep_f_low=_SWEEP_F_MIN,
            sweep_f_high=_SWEEP_F_MAX,
        )
        if not started:
            self._on_sweep_error("Previous sweep is still stopping.")
            return
        self._window.show_status(f"Polar sweep at {self._active_angle:+d}°...")

    def cancel_sweep(self) -> None:
        if self._sweeping:
            if self.sweep_runner.abort():
                self._sweeping = False
                self._window.show_status("Polar sweep canceled.")
                self._refresh_status_and_preview()
            else:
                # abort() timed out waiting for the sweep thread; keep
                # _sweeping set so a new sweep cannot start over it.
                self._window.show_status("Polar sweep is still stopping.")

    def _on_sweep_error(self, message: str) -> None:
        self._sweeping = False
        self._window.show_status(f"Polar sweep failed: {message}")
        self._refresh_status_and_preview()

    def receive_sweep(self, recording: np.ndarray, sweep: np.ndarray, fs: int) -> None:
        """Process a captured sweep (also used directly in unit tests)."""
        self._sweeping = False
        deconv = deconvolve_sweep(recording, sweep, fs, f_low=_SWEEP_F_MIN, f_high=_SWEEP_F_MAX)
        self._pending_deconv = deconv
        self._pending_angle = self._active_angle
        if self.session.config.auto_keep:
            self.keep_pending_sweep()
            return
        self._window.show_status(f"Review sweep at {self._active_angle:+d}°: Keep or Fail / Redo.")
        self._refresh_status_and_preview()

    def keep_pending_sweep(self) -> None:
        if self._pending_deconv is None or self._pending_angle is None:
            return
        angle = self._pending_angle
        data = self.session.get_or_create_angle(angle)
        data.deconvolutions.append(self._pending_deconv)
        self._pending_deconv = None
        self._pending_angle = None

        if self.session.is_angle_complete(angle):
            nxt = self.session.next_incomplete_angle(after=angle)
            if nxt is not None:
                self._active_angle = nxt
                self.stage_widget.set_active_angle(nxt)
                self._window.show_status(f"Angle {angle:+d}° complete. Next: {nxt:+d}°.")
            else:
                self._window.show_status("Polar scan complete!")
        else:
            needed = max(1, int(self.session.config.sweeps_per_angle))
            self._window.show_status(f"Kept sweep at {angle:+d}° ({data.sweep_count}/{needed}).")
        self._refresh_all()
        self.session_changed.emit()

    def fail_pending_sweep(self) -> None:
        if self._pending_deconv is None:
            return
        angle = self._pending_angle
        self._pending_deconv = None
        self._pending_angle = None
        self._window.show_status(f"Discarded sweep at {angle:+d}°. Ready to re-measure.")
        self._refresh_status_and_preview()

    def _save_session_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Polar Session", "polar-session.json", "JSON Files (*.json)"
        )
        if not path:
            return
        save_polar_session(self.session, Path(path))
        self._window.show_status(f"Saved polar session to {path}")

    def _load_session_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load Polar Session", "", "JSON Files (*.json)")
        if not path:
            return
        self.session = load_polar_session(Path(path))
        self.stage_widget.set_session(self.session)
        nxt = self.session.next_incomplete_angle()
        self._active_angle = nxt if nxt is not None else 0
        self.stage_widget.set_active_angle(self._active_angle)
        self._sync_controls_from_session()
        self._refresh_all()
        self._window.show_status(f"Loaded polar session from {path}")

    def _export_txt_dialog(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Export Polar .txt Folder")
        if not directory:
            return
        files = export_polar_txt_folder(self.session, Path(directory))
        self._window.show_status(f"Exported {len(files)} polar .txt files to {directory}")

    def _export_png_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Polar Plot PNG", "polar-directivity.png", "PNG Images (*.png)"
        )
        if not path:
            return
        if self._view_mode == "globe":
            self.globe_widget.render_export_image().save(path, "PNG")
        else:
            self.sonogram_widget.grab().save(path, "PNG")
        self._window.show_status(f"Exported polar PNG to {path}")

    def _reset_session(self) -> None:
        reply = QMessageBox.question(
            self,
            "Reset Polar Scan",
            "Clear all captured angles in the current polar session?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.session.angles.clear()
        self._pending_deconv = None
        self._pending_angle = None
        self._active_angle = 0
        self.stage_widget.set_active_angle(0)
        self._refresh_all()
        self.session_changed.emit()
