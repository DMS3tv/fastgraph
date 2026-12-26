"""Noise Generator & Single-/Multi-Channel RTA Averaging workspace tab."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from dms.file_io import atomic_write_text
from dms.rnd.models import RnDMeasurement
from dms.rta.analyzer import RtaAccumulator, RtaSnapshot
from dms.rta.engine import RtaAudioEngine
from dms.rta.models import (
    AVERAGING_MODES,
    CHANNEL_MODES,
    FFT_SIZES,
    MAX_NOISE_LEVEL_DBFS,
    MAX_RTA_CHANNELS,
    NOISE_TYPES,
    OUTPUT_ROUTES,
    OVERLAP_OPTIONS,
    RTA_MODES,
    WINDOW_FUNCTIONS,
    NoiseConfig,
    RtaConfig,
)
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox
from dms.ui.modern_spinbox import ModernSpinBox as QSpinBox
from dms.ui.rta_plot import RtaPlotWidget, channel_color
from dms.ui.toggle_switch import ToggleSwitch

if TYPE_CHECKING:
    from dms.settings_manager import SettingsManager
    from dms.ui.main_window import MainWindow

_UI_REFRESH_MS = 33


def _section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("typographyRole", "section")
    return label


def _hairline_divider() -> QWidget:
    line = QWidget()
    line.setFixedHeight(1)
    line.setObjectName("polar_section_divider")
    return line


class RtaTab(QWidget):
    """Real-time analyzer (REW modes) and continuous noise generator workspace."""

    def __init__(self, window: MainWindow, settings: SettingsManager) -> None:
        super().__init__()
        self._window = window
        self._settings = settings
        self._rta_config = RtaConfig()
        self._noise_config = NoiseConfig()
        self._channel_mode = "single"
        self._available_input_channels = 2
        self._last_snapshot: RtaSnapshot | None = None
        self._paused_level_monitor = False

        sample_rate = int(self._settings.get("sample_rate") or 48000)
        self.accumulator = RtaAccumulator(
            sample_rate=sample_rate,
            config=self._rta_config,
            channel_indices=(0,),
        )
        self.engine = RtaAudioEngine(self)
        self.engine.error.connect(self._on_engine_error)
        self.engine.generator_state_changed.connect(self._on_generator_state_changed)
        self.engine.capture_state_changed.connect(self._on_capture_state_changed)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(_UI_REFRESH_MS)
        self._poll_timer.timeout.connect(self._poll_audio_blocks)

        self._build_ui()
        self._sync_controls()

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
        sidebar_container.setObjectName("rta_sidebar_container")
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

        # --- RTA Analyzer section ---
        side.addWidget(_section_label("RTA Analyzer"))
        capture_row = QHBoxLayout()
        capture_row.setSpacing(6)
        self.start_rta_btn = QPushButton("Start RTA")
        self.start_rta_btn.setObjectName("btn_primary")
        self.start_rta_btn.setCheckable(True)
        self.start_rta_btn.clicked.connect(self.toggle_capture)
        capture_row.addWidget(self.start_rta_btn, 1)

        self.reset_avg_btn = QPushButton("Reset Avg")
        self.reset_avg_btn.clicked.connect(self.reset_averaging)
        capture_row.addWidget(self.reset_avg_btn)
        side.addLayout(capture_row)

        side.addLayout(self._build_rta_form())
        side.addWidget(_hairline_divider())

        # --- Input Channels section ---
        side.addWidget(_section_label("Input Channels"))
        side.addLayout(self._build_channels_section())
        side.addWidget(_hairline_divider())

        # --- Noise Generator section ---
        side.addWidget(_section_label("Noise Generator"))
        gen_row = QHBoxLayout()
        gen_row.setSpacing(6)
        self.start_gen_btn = QPushButton("Start Noise")
        self.start_gen_btn.setCheckable(True)
        self.start_gen_btn.clicked.connect(self.toggle_generator)
        gen_row.addWidget(self.start_gen_btn, 1)
        side.addLayout(gen_row)

        side.addLayout(self._build_generator_form())
        side.addStretch(1)

        scroll.setWidget(scroll_body)
        sidebar_outer.addWidget(scroll, 1)
        sidebar_outer.addWidget(self._build_sidebar_footer(), 0)
        return sidebar_container

    def _build_rta_form(self) -> QFormLayout:
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.mode_combo = QComboBox()
        for key, label in RTA_MODES:
            self.mode_combo.addItem(label, key)
        idx = self.mode_combo.findData(self._rta_config.mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.currentIndexChanged.connect(self._on_rta_params_changed)
        form.addRow("Mode", self.mode_combo)

        self.averaging_combo = QComboBox()
        for key, label in AVERAGING_MODES:
            self.averaging_combo.addItem(label, key)
        self.averaging_combo.currentIndexChanged.connect(self._on_rta_params_changed)
        form.addRow("Averaging", self.averaging_combo)

        self.avg_count_spin = QSpinBox()
        self.avg_count_spin.setRange(2, 512)
        self.avg_count_spin.setValue(self._rta_config.avg_count)
        self.avg_count_spin.valueChanged.connect(self._on_rta_params_changed)
        form.addRow("Avg Count", self.avg_count_spin)

        self.fft_combo = QComboBox()
        for size in FFT_SIZES:
            self.fft_combo.addItem(f"{size:,}", size)
        fft_idx = self.fft_combo.findData(self._rta_config.fft_size)
        if fft_idx >= 0:
            self.fft_combo.setCurrentIndex(fft_idx)
        self.fft_combo.currentIndexChanged.connect(self._on_rta_params_changed)
        form.addRow("FFT Length", self.fft_combo)

        self.window_combo = QComboBox()
        for key, label in WINDOW_FUNCTIONS:
            self.window_combo.addItem(label, key)
        self.window_combo.currentIndexChanged.connect(self._on_rta_params_changed)
        form.addRow("Window", self.window_combo)

        self.overlap_combo = QComboBox()
        for val, label in OVERLAP_OPTIONS:
            self.overlap_combo.addItem(label, val)
        ov_idx = self.overlap_combo.findData(self._rta_config.overlap)
        if ov_idx >= 0:
            self.overlap_combo.setCurrentIndex(ov_idx)
        self.overlap_combo.currentIndexChanged.connect(self._on_rta_params_changed)
        form.addRow("Overlap", self.overlap_combo)

        return form

    def _build_channels_section(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)

        mode_form = QFormLayout()
        mode_form.setContentsMargins(0, 0, 0, 0)
        mode_form.setSpacing(6)
        self.channel_mode_combo = QComboBox()
        for key, label in CHANNEL_MODES:
            self.channel_mode_combo.addItem(label, key)
        self.channel_mode_combo.currentIndexChanged.connect(self._on_channel_mode_changed)
        mode_form.addRow("Routing", self.channel_mode_combo)
        box.addLayout(mode_form)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.channel_checks: list[QCheckBox] = []
        self.channel_swatches: list[QLabel] = []
        self.channel_level_labels: list[QLabel] = []
        for idx in range(MAX_RTA_CHANNELS):
            row_box = QHBoxLayout()
            row_box.setContentsMargins(0, 0, 0, 0)
            row_box.setSpacing(5)
            swatch = QLabel()
            swatch.setFixedSize(8, 8)
            swatch.setStyleSheet(f"background-color: {channel_color(idx)}; border-radius: 4px;")
            cb = QCheckBox(f"Ch {idx + 1}")
            cb.setChecked(idx == 0)
            cb.toggled.connect(self._on_channel_selection_changed)
            row_box.addWidget(swatch, 0, Qt.AlignmentFlag.AlignVCenter)
            row_box.addWidget(cb, 1)
            lvl = QLabel("-- dB")
            lvl.setProperty("tone", "muted")
            lvl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row = idx // 2
            col = (idx % 2) * 2
            grid.addLayout(row_box, row, col)
            grid.addWidget(lvl, row, col + 1)
            self.channel_swatches.append(swatch)
            self.channel_checks.append(cb)
            self.channel_level_labels.append(lvl)
        box.addLayout(grid)

        toggles_row = QHBoxLayout()
        toggles_row.setSpacing(10)
        self.show_channels_toggle = ToggleSwitch("Channels")
        self.show_channels_toggle.setChecked(True)
        self.show_channels_toggle.stateChanged.connect(self._on_display_toggles_changed)
        toggles_row.addWidget(self.show_channels_toggle)

        self.show_average_toggle = ToggleSwitch("RMS Avg")
        self.show_average_toggle.setChecked(True)
        self.show_average_toggle.stateChanged.connect(self._on_display_toggles_changed)
        toggles_row.addWidget(self.show_average_toggle)
        toggles_row.addStretch(1)
        box.addLayout(toggles_row)
        return box

    def _build_generator_form(self) -> QFormLayout:
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.noise_type_combo = QComboBox()
        for key, label in NOISE_TYPES:
            self.noise_type_combo.addItem(label, key)
        self.noise_type_combo.currentIndexChanged.connect(self._on_noise_params_changed)
        form.addRow("Signal", self.noise_type_combo)

        self.noise_level_spin = QDoubleSpinBox()
        self.noise_level_spin.setRange(-80.0, MAX_NOISE_LEVEL_DBFS)
        self.noise_level_spin.setToolTip(
            "Noise RMS level. Capped at -12 dBFS so noise peaks never clip."
        )
        self.noise_level_spin.setSingleStep(1.0)
        self.noise_level_spin.setDecimals(1)
        self.noise_level_spin.setSuffix(" dBFS")
        self.noise_level_spin.setValue(self._noise_config.level_dbfs)
        self.noise_level_spin.valueChanged.connect(self._on_noise_params_changed)
        form.addRow("Level", self.noise_level_spin)

        band_row = QHBoxLayout()
        band_row.setSpacing(4)
        self.band_low_spin = QDoubleSpinBox()
        self.band_low_spin.setRange(10.0, 10000.0)
        self.band_low_spin.setDecimals(0)
        self.band_low_spin.setSuffix(" Hz")
        self.band_low_spin.setValue(self._noise_config.low_hz)
        self.band_low_spin.valueChanged.connect(self._on_noise_params_changed)
        band_row.addWidget(self.band_low_spin, 1)

        self.band_high_spin = QDoubleSpinBox()
        self.band_high_spin.setRange(50.0, 22000.0)
        self.band_high_spin.setDecimals(0)
        self.band_high_spin.setSuffix(" Hz")
        self.band_high_spin.setValue(self._noise_config.high_hz)
        self.band_high_spin.valueChanged.connect(self._on_noise_params_changed)
        band_row.addWidget(self.band_high_spin, 1)
        form.addRow("Band", band_row)

        self.output_route_combo = QComboBox()
        for key, label in OUTPUT_ROUTES:
            self.output_route_combo.addItem(label, key)
        self.output_route_combo.currentIndexChanged.connect(self._on_noise_params_changed)
        form.addRow("Output", self.output_route_combo)

        return form

    def _build_sidebar_footer(self) -> QWidget:
        footer = QWidget()
        layout = QVBoxLayout(footer)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)
        layout.addWidget(_hairline_divider())

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.save_to_list_btn = QPushButton("Save to List")
        self.save_to_list_btn.setToolTip(
            "Snapshot the current averaged RTA curve into the Frequency Response Measurements list"
        )
        self.save_to_list_btn.clicked.connect(self.save_to_measure_list)
        btn_row.addWidget(self.save_to_list_btn, 1)

        self.export_txt_btn = QPushButton("Export TXT…")
        self.export_txt_btn.clicked.connect(self.export_txt)
        btn_row.addWidget(self.export_txt_btn, 1)
        layout.addLayout(btn_row)
        return footer

    def _build_workspace(self) -> QWidget:
        workspace = QWidget()
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        # Top toolbar strip
        bar = QHBoxLayout()
        bar.setSpacing(8)

        self.status_label = QLabel("Idle")
        self.status_label.setProperty("tone", "muted")
        bar.addWidget(self.status_label)
        bar.addStretch(1)

        self.peak_hold_toggle = ToggleSwitch("Peak Hold")
        self.peak_hold_toggle.stateChanged.connect(self._on_rta_params_changed)
        bar.addWidget(self.peak_hold_toggle)

        self.bars_toggle = ToggleSwitch("Bars")
        self.bars_toggle.stateChanged.connect(self._on_display_toggles_changed)
        bar.addWidget(self.bars_toggle)

        self.spl_cal_toggle = ToggleSwitch("SPL Cal")
        self.spl_cal_toggle.setToolTip("Apply active microphone calibration (dB SPL)")
        self.spl_cal_toggle.stateChanged.connect(self._on_spl_cal_toggled)
        bar.addWidget(self.spl_cal_toggle)

        self.y_min_spin = QDoubleSpinBox()
        self.y_min_spin.setRange(-160.0, 120.0)
        self.y_min_spin.setSingleStep(10.0)
        self.y_min_spin.setDecimals(0)
        self.y_min_spin.setPrefix("Min ")
        self.y_min_spin.setSuffix(" dB")
        self.y_min_spin.setValue(-100.0)
        self.y_min_spin.valueChanged.connect(self._on_y_range_changed)
        bar.addWidget(self.y_min_spin)

        self.y_max_spin = QDoubleSpinBox()
        self.y_max_spin.setRange(-120.0, 150.0)
        self.y_max_spin.setSingleStep(10.0)
        self.y_max_spin.setDecimals(0)
        self.y_max_spin.setPrefix("Max ")
        self.y_max_spin.setSuffix(" dB")
        self.y_max_spin.setValue(0.0)
        self.y_max_spin.valueChanged.connect(self._on_y_range_changed)
        bar.addWidget(self.y_max_spin)

        self.auto_scale_btn = QPushButton("Auto Scale")
        self.auto_scale_btn.clicked.connect(self.auto_scale_y)
        bar.addWidget(self.auto_scale_btn)

        layout.addLayout(bar)

        self.plot_widget = RtaPlotWidget(self)
        layout.addWidget(self.plot_widget, 1)
        return workspace

    # ------------------------------------------------------------------
    # State & control sync
    # ------------------------------------------------------------------

    def refresh_device_channels(self) -> None:
        info = self._window.devices.current_input_device_info()
        max_ch = int(info.get("max_input_channels", 2) or 2) if info else 2
        self._available_input_channels = max(1, min(MAX_RTA_CHANNELS, max_ch))
        self._sync_channel_checkbox_visibility()

    def _sync_controls(self) -> None:
        avg_mode = str(self.averaging_combo.currentData() or "forever")
        self.avg_count_spin.setEnabled(avg_mode in {"exponential", "linear_n"})

        noise_type = str(self.noise_type_combo.currentData() or "pink")
        band_enabled = noise_type in {"band_limited", "pink_pn"}
        self.band_low_spin.setEnabled(band_enabled)
        self.band_high_spin.setEnabled(band_enabled)

        mode_key = str(self.mode_combo.currentData() or "1/48")
        self.bars_toggle.setEnabled(mode_key != "spectrum")
        if mode_key == "spectrum" and self.bars_toggle.isChecked():
            self.bars_toggle.blockSignals(True)
            self.bars_toggle.setChecked(False)
            self.bars_toggle.blockSignals(False)

        self._sync_channel_checkbox_visibility()
        self._sync_export_buttons()

    def _sync_channel_checkbox_visibility(self) -> None:
        mode = str(self.channel_mode_combo.currentData() or "single")
        avail = self._available_input_channels
        for idx in range(MAX_RTA_CHANNELS):
            swatch = self.channel_swatches[idx]
            cb = self.channel_checks[idx]
            lvl = self.channel_level_labels[idx]
            visible = idx < avail and (
                mode == "multi" or (mode == "stereo" and idx < 2) or (mode == "single" and idx < 2)
            )
            swatch.setVisible(visible)
            cb.setVisible(visible)
            lvl.setVisible(visible)
            # Stereo always analyzes Ch 1 and Ch 2, so its boxes are shown
            # checked but locked rather than looking editable and being ignored.
            cb.setEnabled(mode != "stereo")

    def _selected_channels(self) -> tuple[int, ...]:
        mode = str(self.channel_mode_combo.currentData() or "single")
        avail = self._available_input_channels
        if mode == "single":
            checked = [
                i for i in range(min(avail, MAX_RTA_CHANNELS)) if self.channel_checks[i].isChecked()
            ]
            if checked:
                return (checked[0],)
            return (0,)
        if mode == "stereo":
            return (0, 1) if avail >= 2 else (0,)
        checked = [
            i for i in range(min(avail, MAX_RTA_CHANNELS)) if self.channel_checks[i].isChecked()
        ]
        return tuple(checked) if checked else (0,)

    def _sync_export_buttons(self) -> None:
        has_data = (
            self._last_snapshot is not None
            and self._last_snapshot.average_db is not None
            and len(self._last_snapshot.freqs) > 1
        )
        self.save_to_list_btn.setEnabled(has_data)
        self.export_txt_btn.setEnabled(has_data)

    def _calibration_offset_fn(self):
        if not self.spl_cal_toggle.isChecked():
            return None
        label = self._window.devices.current_input_device_label()
        if not label:
            return None
        sens = self._window._cal_store.get_sensitivity(label)
        if sens is None or sens <= 0.0:
            return None
        offset = 20.0 * math.log10(sens / 20e-6)
        return lambda freqs, off=offset: np.full_like(freqs, off, dtype=np.float64)

    def _update_unit_label(self) -> None:
        cal_fn = self._calibration_offset_fn()
        self.plot_widget.set_unit_label("dB SPL" if cal_fn is not None else "dBFS")

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_rta_params_changed(self, *_args) -> None:
        self._rta_config = RtaConfig(
            mode=str(self.mode_combo.currentData() or "1/48"),
            averaging=str(self.averaging_combo.currentData() or "forever"),
            avg_count=int(self.avg_count_spin.value()),
            fft_size=int(self.fft_combo.currentData() or 16384),
            window=str(self.window_combo.currentData() or "hann"),
            overlap=float(self.overlap_combo.currentData() or 0.5),
            peak_hold=self.peak_hold_toggle.isChecked(),
        ).validated()
        self.accumulator.set_config(self._rta_config)
        # Keep Periodic Pink PN buffer synced to active FFT length
        self._noise_config = NoiseConfig(
            noise_type=self._noise_config.noise_type,
            level_dbfs=self._noise_config.level_dbfs,
            low_hz=self._noise_config.low_hz,
            high_hz=self._noise_config.high_hz,
            output_route=self._noise_config.output_route,
            fft_size=self._rta_config.fft_size,
        )
        self.engine.set_noise_config(self._noise_config)
        self._sync_controls()
        self._refresh_plot_from_accumulator()

    def _on_noise_params_changed(self, *_args) -> None:
        sample_rate = int(self._settings.get("sample_rate") or 48000)
        self._noise_config = NoiseConfig(
            noise_type=str(self.noise_type_combo.currentData() or "pink"),
            level_dbfs=float(self.noise_level_spin.value()),
            low_hz=float(self.band_low_spin.value()),
            high_hz=float(self.band_high_spin.value()),
            output_route=str(self.output_route_combo.currentData() or "both"),
            fft_size=self._rta_config.fft_size,
        ).validated(sample_rate)
        self.engine.set_noise_config(self._noise_config)
        self._sync_controls()

    def _on_channel_mode_changed(self, *_args) -> None:
        mode = str(self.channel_mode_combo.currentData() or "single")
        self._channel_mode = mode
        for idx, cb in enumerate(self.channel_checks):
            cb.blockSignals(True)
            if mode == "single":
                cb.setChecked(idx == 0)
            elif mode == "stereo":
                cb.setChecked(idx in (0, 1) and idx < self._available_input_channels)
            elif mode == "multi":
                cb.setChecked(idx < min(4, self._available_input_channels))
            cb.blockSignals(False)
        self._sync_channel_checkbox_visibility()
        self._apply_channel_selection()

    def _on_channel_selection_changed(self, checked: bool) -> None:
        sender = self.sender()
        if self._channel_mode == "single" and checked and isinstance(sender, QCheckBox):
            for cb in self.channel_checks:
                if cb is not sender and cb.isChecked():
                    cb.blockSignals(True)
                    cb.setChecked(False)
                    cb.blockSignals(False)
        self._apply_channel_selection()

    def _apply_channel_selection(self) -> None:
        selected = self._selected_channels()
        # Channels that stay selected keep their running averages.
        self.accumulator.set_channels(selected)
        needed_channels = max(selected) + 1
        if self.engine.capture_running and needed_channels > self.engine.input_channels:
            # The open stream lacks the new channel: reopen it wider, but
            # without clearing the averages already collected.
            self.stop_capture()
            self.start_capture(reset_averages=False)
        else:
            self._refresh_plot_from_accumulator()

    def _on_display_toggles_changed(self, *_args) -> None:
        self.plot_widget.set_display_options(
            show_bars=self.bars_toggle.isChecked(),
            show_channels=self.show_channels_toggle.isChecked(),
            show_average=self.show_average_toggle.isChecked(),
        )

    def _on_spl_cal_toggled(self, *_args) -> None:
        self._update_unit_label()
        self._refresh_plot_from_accumulator()

    def _on_y_range_changed(self, *_args) -> None:
        self.plot_widget.set_y_range(self.y_min_spin.value(), self.y_max_spin.value())

    def auto_scale_y(self) -> None:
        result = self.plot_widget.auto_scale_y()
        if result is not None:
            lo, hi = result
            self.y_min_spin.blockSignals(True)
            self.y_max_spin.blockSignals(True)
            self.y_min_spin.setValue(lo)
            self.y_max_spin.setValue(hi)
            self.y_min_spin.blockSignals(False)
            self.y_max_spin.blockSignals(False)

    # ------------------------------------------------------------------
    # Audio lifecycle
    # ------------------------------------------------------------------

    def toggle_capture(self) -> None:
        if self.engine.capture_running:
            self.stop_capture()
        else:
            self.start_capture()

    def start_capture(self, *, reset_averages: bool = True) -> bool:
        self.refresh_device_channels()
        input_dev = self._window.devices.current_input_device()
        if input_dev is None:
            self._window.show_status("Select an input device in Inputs before starting RTA.")
            self.start_rta_btn.setChecked(False)
            return False

        sample_rate = int(self._settings.get("sample_rate") or 48000)
        block_size = int(self._settings.get("buffer_size") or 1024)
        latency = str(self._settings.get("latency") or "high")
        selected = self._selected_channels()
        stream_channels = max(selected) + 1

        self.accumulator.set_sample_rate(sample_rate)
        self.accumulator.set_channels(selected)
        if reset_averages:
            self.accumulator.reset()

        # Pause background level monitors while RTA holds the input stream
        if not self._paused_level_monitor:
            self._window.devices.level_monitor.stop()
            self._window.devices.dual_level_monitor.stop()
            self._paused_level_monitor = True

        ok = self.engine.start_capture(
            input_device=input_dev,
            sample_rate=sample_rate,
            channels=stream_channels,
            block_size=block_size,
            latency=latency,
        )
        if not ok:
            self._resume_level_monitor()
            return False

        self._poll_timer.start()
        self._window.show_status(f"RTA running ({self._rta_config.mode}, {len(selected)} ch).")
        return True

    def stop_capture(self) -> None:
        self._poll_timer.stop()
        self.engine.stop_capture()
        self._resume_level_monitor()

    def toggle_generator(self) -> None:
        if self.engine.generator_running:
            self.stop_generator()
        else:
            self.start_generator()

    def start_generator(self) -> bool:
        output_dev = self._window.devices.current_output_device()
        if output_dev is None:
            self._window.show_status("Select an output device in Inputs before starting noise.")
            self.start_gen_btn.setChecked(False)
            return False

        sample_rate = int(self._settings.get("sample_rate") or 48000)
        block_size = int(self._settings.get("buffer_size") or 1024)
        latency = str(self._settings.get("latency") or "high")
        info = self._window.devices.current_output_device_info()
        out_ch = min(8, max(1, int(info.get("max_output_channels", 2) or 2))) if info else 2
        self._on_noise_params_changed()

        ok = self.engine.start_generator(
            output_device=output_dev,
            sample_rate=sample_rate,
            block_size=block_size,
            channels=out_ch,
            latency=latency,
            config=self._noise_config,
        )
        if ok:
            self._window.show_status(
                f"Noise generator active ({self._noise_config.noise_type} @ "
                f"{self._noise_config.level_dbfs:.1f} dBFS)."
            )
        return ok

    def stop_generator(self) -> None:
        self.engine.stop_generator()

    def reset_averaging(self) -> None:
        self.accumulator.reset()
        self._last_snapshot = None
        self.plot_widget.clear_traces()
        self._update_status_label()
        self._sync_export_buttons()

    def stop_all(self) -> None:
        self._poll_timer.stop()
        self.engine.stop_all()
        self._resume_level_monitor()

    def shutdown(self) -> None:
        self.stop_all()

    def _resume_level_monitor(self) -> None:
        if self._paused_level_monitor:
            self._paused_level_monitor = False
            self._window.devices.start_level_monitor()

    def _on_engine_error(self, message: str) -> None:
        self._window.show_status(message)

    def _on_generator_state_changed(self, running: bool) -> None:
        self.start_gen_btn.blockSignals(True)
        self.start_gen_btn.setChecked(running)
        self.start_gen_btn.setText("Stop Noise" if running else "Start Noise")
        self.start_gen_btn.blockSignals(False)
        self._update_status_label()

    def _on_capture_state_changed(self, running: bool) -> None:
        self.start_rta_btn.blockSignals(True)
        self.start_rta_btn.setChecked(running)
        self.start_rta_btn.setText("Stop RTA" if running else "Start RTA")
        self.start_rta_btn.blockSignals(False)
        self._update_status_label()

    def _poll_audio_blocks(self) -> None:
        blocks = self.engine.drain_blocks()
        if not blocks:
            return
        for blk in blocks:
            self.accumulator.push_block(blk)
        self._refresh_plot_from_accumulator()

    def _refresh_plot_from_accumulator(self) -> None:
        self._update_unit_label()
        snap = self.accumulator.snapshot(cal_offset_fn=self._calibration_offset_fn())
        self._last_snapshot = snap
        self.plot_widget.update_snapshot(snap)
        for idx, lbl in enumerate(self.channel_level_labels):
            if idx in snap.channel_rms_dbfs and snap.frame_count > 0:
                lbl.setText(f"{snap.channel_rms_dbfs[idx]:.1f} dB")
            else:
                lbl.setText("-- dB")
        self._update_status_label()
        self._sync_export_buttons()

    def _update_status_label(self) -> None:
        parts: list[str] = []
        if self.engine.capture_running:
            parts.append(f"RTA Running · {self.accumulator.frame_count} avgs")
        elif self.accumulator.frame_count > 0:
            parts.append(f"Paused · {self.accumulator.frame_count} avgs")
        else:
            parts.append("Idle")
        if self.engine.generator_running:
            parts.append(
                f"Noise ON ({self._noise_config.noise_type}, {self._noise_config.level_dbfs:.0f} dBFS)"
            )
        self.status_label.setText("  ·  ".join(parts))

    # ------------------------------------------------------------------
    # Save / Export
    # ------------------------------------------------------------------

    def save_to_measure_list(self) -> RnDMeasurement | None:
        grid_curve = self.accumulator.snapshot_on_log_grid(
            cal_offset_fn=self._calibration_offset_fn()
        )
        if grid_curve is None:
            self._window.show_status("No RTA data available to save.")
            return None
        freqs, mag_db = grid_curve
        selected = self._selected_channels()
        ch_desc = f"Ch {selected[0] + 1}" if len(selected) == 1 else f"{len(selected)}-Ch RMS Avg"
        mode_label = self.mode_combo.currentText()
        name = f"RTA {mode_label} ({ch_desc}, {self.accumulator.frame_count} avgs)"
        measurement = RnDMeasurement(
            name=name,
            freqs=freqs,
            mag_db=mag_db,
            metadata={
                "source": "rta",
                "rta_mode": self._rta_config.mode,
                "averaging": self._rta_config.averaging,
                "averages": self.accumulator.frame_count,
                "channels": [c + 1 for c in selected],
            },
            rig=self._window._session.rig,
            input_device_label=self._window.devices.current_input_device_label() or "Unknown",
            input_channel_index=selected[0],
            input_channel_label=ch_desc,
            output_device_label=self._window.devices.current_output_device_label() or "Unknown",
        )
        self._window._rnd_widget.add_measurement(measurement)
        self._window._sync_sidebar_overlays()
        self._window.show_status(f"Saved RTA snapshot '{name}' to Measurements list.")
        return measurement

    def export_txt(self) -> Path | None:
        if self._last_snapshot is None or self._last_snapshot.average_db is None:
            self._window.show_status("No RTA data available to export.")
            return None
        default_dir = str(self._settings.get("export_dir") or Path.home())
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export RTA Spectrum",
            str(Path(default_dir) / f"rta_{self._rta_config.mode.replace('/', '_')}.txt"),
            "Text Files (*.txt);;All Files (*)",
        )
        if not path_str:
            return None
        target = Path(path_str)
        lines = [
            f"* FastGraph RTA Export ({self.mode_combo.currentText()})",
            f"* Averaging: {self.averaging_combo.currentText()} ({self.accumulator.frame_count} frames)",
            f"* FFT: {self._rta_config.fft_size}, Window: {self._rta_config.window}",
            "*",
            "* Frequency(Hz)\tMagnitude(dB)",
        ]
        for freq, db in zip(self._last_snapshot.freqs, self._last_snapshot.average_db):
            lines.append(f"{float(freq):.4f}\t{float(db):.6f}")
        atomic_write_text(target, "\n".join(lines) + "\n")
        self._window.show_status(f"Exported RTA curve to {target.name}.")
        return target

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def apply_theme(self, theme: str, *, brand_mode: bool = False) -> None:
        self.plot_widget.apply_theme(theme, brand_mode=brand_mode)
