"""Non-modal Room & Decay Analysis dialog (RT60, 3D Waterfall / CSD, Schroeder EDC)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from scipy.io import wavfile

from dms.decay import (
    Rt60Result,
    WaterfallConfig,
    WaterfallResult,
    compute_rt60,
    compute_waterfall,
)
from dms.file_io import atomic_write_text
from dms.processing import SweepDeconvolution
from dms.ui.decay_plots import Rt60PlotWidget, SchroederEdcPlotWidget, WaterfallPlotWidget
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox
from dms.ui.modern_spinbox import ModernSpinBox as QSpinBox
from dms.ui.toggle_switch import ToggleSwitch

if TYPE_CHECKING:
    from dms.ui.main_window import MainWindow

WATERFALL_PRESETS: tuple[tuple[str, float, float, float, float], ...] = (
    ("Room Bass (20–300 Hz)", 20.0, 300.0, 300.0, 150.0),
    ("Full Range (20–20 kHz)", 20.0, 20000.0, 300.0, 100.0),
    ("Driver / Headphone (200–20 kHz)", 200.0, 20000.0, 20.0, 10.0),
)

SMOOTHING_OPTIONS: tuple[tuple[int | None, str], ...] = (
    (None, "None"),
    (24, "1/24 octave"),
    (12, "1/12 octave"),
    (6, "1/6 octave"),
    (3, "1/3 octave"),
)


def _load_ir_wav(path: Path) -> tuple[np.ndarray, int]:
    """Read a mono or multi-channel WAV file as float64 mono impulse response."""
    fs, data = wavfile.read(str(path))
    arr = np.asarray(data)
    if arr.ndim > 1:
        arr = arr[:, 0]
    if np.issubdtype(arr.dtype, np.integer):
        max_val = float(np.iinfo(arr.dtype).max)
        arr = arr.astype(np.float64) / max(max_val, 1.0)
    else:
        arr = arr.astype(np.float64)
    return arr, int(fs)


class DecayAnalysisDialog(QDialog):
    """Interactive Room & Decay Analysis workspace for RT60, Waterfall/CSD, and EDC."""

    def __init__(self, window: MainWindow, parent: QWidget | None = None) -> None:
        super().__init__(parent or window)
        self._window = window
        self.setWindowTitle("Room & Decay Analysis — RT60 & Waterfall / CSD")
        self.resize(1060, 680)
        self.setMinimumSize(860, 560)

        self._sources: list[tuple[str, SweepDeconvolution | tuple[np.ndarray, int]]] = []
        self._rt60_result: Rt60Result | None = None
        self._waterfall_result: WaterfallResult | None = None
        # Coalesce bursts of spinbox steps/typing into one Waterfall recompute.
        self._wf_timer = QTimer(self)
        self._wf_timer.setSingleShot(True)
        self._wf_timer.setInterval(120)
        self._wf_timer.timeout.connect(self._recompute_waterfall)

        self._build_ui()
        self.apply_theme(self._window._theme_controller.theme)
        self.refresh_sources()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)

        # Top source bar
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Source:"))

        self.source_combo = QComboBox()
        self.source_combo.setMinimumWidth(260)
        self.source_combo.currentIndexChanged.connect(self.recompute)
        top.addWidget(self.source_combo, 1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh_sources)
        top.addWidget(self.refresh_btn)

        self.load_wav_btn = QPushButton("Load IR WAV…")
        self.load_wav_btn.clicked.connect(self.load_ir_wav)
        top.addWidget(self.load_wav_btn)

        root.addLayout(top)

        # Tabs: Waterfall/CSD | RT60 | Schroeder EDC
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_waterfall_tab(), "Waterfall / CSD")
        self.tabs.addTab(self._build_rt60_tab(), "RT60")
        self.tabs.addTab(self._build_edc_tab(), "Schroeder EDC")
        root.addWidget(self.tabs, 1)

    def _build_waterfall_tab(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(6, 8, 6, 6)
        layout.setSpacing(10)
        layout.addWidget(self._build_waterfall_controls())
        self.waterfall_plot = WaterfallPlotWidget(self)
        layout.addWidget(self.waterfall_plot, 1)
        return page

    def _build_waterfall_controls(self) -> QWidget:
        ctrl = QWidget()
        ctrl.setFixedWidth(250)
        ctrl_layout = QVBoxLayout(ctrl)
        ctrl_layout.setContentsMargins(0, 0, 0, 0)
        ctrl_layout.setSpacing(8)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.wf_preset_combo = QComboBox()
        for label, *_ in WATERFALL_PRESETS:
            self.wf_preset_combo.addItem(label)
        self.wf_preset_combo.setCurrentIndex(1)  # Full Range default
        self.wf_preset_combo.currentIndexChanged.connect(self._apply_waterfall_preset)
        form.addRow("Preset", self.wf_preset_combo)

        self.wf_fmin_spin = self._make_double_spin(10.0, 5000.0, 20.0, " Hz", 10.0)
        form.addRow("Low Freq", self.wf_fmin_spin)
        self.wf_fmax_spin = self._make_double_spin(100.0, 22000.0, 20000.0, " Hz", 100.0)
        form.addRow("High Freq", self.wf_fmax_spin)
        self.wf_time_spin = self._make_double_spin(2.0, 2000.0, 300.0, " ms", 25.0)
        form.addRow("Time Range", self.wf_time_spin)
        self.wf_window_spin = self._make_double_spin(2.0, 1000.0, 100.0, " ms", 10.0)
        form.addRow("Window", self.wf_window_spin)

        self.wf_slices_spin = QSpinBox()
        self.wf_slices_spin.setRange(8, 100)
        self.wf_slices_spin.setValue(36)
        self.wf_slices_spin.valueChanged.connect(self._schedule_waterfall)
        form.addRow("Slices", self.wf_slices_spin)

        self.wf_dbrange_spin = self._make_double_spin(15.0, 90.0, 45.0, " dB", 5.0)
        form.addRow("dB Range", self.wf_dbrange_spin)

        self.wf_smooth_combo = QComboBox()
        for val, label in SMOOTHING_OPTIONS:
            self.wf_smooth_combo.addItem(label, val)
        self.wf_smooth_combo.setCurrentIndex(2)  # 1/12 octave
        self.wf_smooth_combo.currentIndexChanged.connect(self._recompute_waterfall)
        form.addRow("Smoothing", self.wf_smooth_combo)

        self.wf_perspective_slider = QSlider(Qt.Orientation.Horizontal)
        self.wf_perspective_slider.setRange(15, 55)
        self.wf_perspective_slider.setValue(32)
        self.wf_perspective_slider.valueChanged.connect(
            lambda v: self.waterfall_plot.set_perspective(v / 100.0)
        )
        form.addRow("Depth", self.wf_perspective_slider)

        ctrl_layout.addLayout(form)

        self.spectrogram_toggle = ToggleSwitch("2D Spectrogram")
        self.spectrogram_toggle.stateChanged.connect(
            lambda _s: self.waterfall_plot.set_spectrogram_mode(self.spectrogram_toggle.isChecked())
        )
        ctrl_layout.addWidget(self.spectrogram_toggle)

        ctrl_layout.addStretch(1)

        self.export_wf_png_btn = QPushButton("Export PNG…")
        self.export_wf_png_btn.clicked.connect(self.export_waterfall_png)
        ctrl_layout.addWidget(self.export_wf_png_btn)
        return ctrl

    def _make_double_spin(
        self, low: float, high: float, value: float, suffix: str, step: float
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(0)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        spin.setValue(value)
        spin.valueChanged.connect(self._schedule_waterfall)
        return spin

    def _schedule_waterfall(self, *_args) -> None:
        self._wf_timer.start()

    def _build_rt60_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 8, 6, 6)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        bar.addWidget(QLabel("Bands:"))
        self.rt60_res_combo = QComboBox()
        self.rt60_res_combo.addItem("1/3 Octave", 3)
        self.rt60_res_combo.addItem("1/1 Octave", 1)
        self.rt60_res_combo.currentIndexChanged.connect(self._recompute_rt60)
        bar.addWidget(self.rt60_res_combo)

        self.show_best_toggle = ToggleSwitch("Best")
        self.show_best_toggle.setToolTip(
            "Most reliable value per band: T30 when the decay range allows, else T20, else EDT."
        )
        self.show_best_toggle.setChecked(True)
        self.show_best_toggle.stateChanged.connect(self._sync_rt60_visibility)
        bar.addWidget(self.show_best_toggle)

        self.show_t30_toggle = ToggleSwitch("T30")
        self.show_t30_toggle.setChecked(True)
        self.show_t30_toggle.stateChanged.connect(self._sync_rt60_visibility)
        bar.addWidget(self.show_t30_toggle)

        self.show_t20_toggle = ToggleSwitch("T20")
        self.show_t20_toggle.setChecked(True)
        self.show_t20_toggle.stateChanged.connect(self._sync_rt60_visibility)
        bar.addWidget(self.show_t20_toggle)

        self.show_edt_toggle = ToggleSwitch("EDT")
        self.show_edt_toggle.setChecked(True)
        self.show_edt_toggle.stateChanged.connect(self._sync_rt60_visibility)
        bar.addWidget(self.show_edt_toggle)

        bar.addStretch(1)

        self.export_rt60_csv_btn = QPushButton("Export CSV…")
        self.export_rt60_csv_btn.clicked.connect(self.export_rt60_csv)
        bar.addWidget(self.export_rt60_csv_btn)
        layout.addLayout(bar)

        self.rt60_plot = Rt60PlotWidget(self)
        layout.addWidget(self.rt60_plot, 1)
        return page

    def _build_edc_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 8, 6, 6)
        self.edc_plot = SchroederEdcPlotWidget(self)
        layout.addWidget(self.edc_plot, 1)
        return page

    # ------------------------------------------------------------------
    # Sources & Computation
    # ------------------------------------------------------------------

    def refresh_sources(self) -> None:
        """Populate the source dropdown from Measurements list deconvolutions & latest sweep."""
        prev_label = self.source_combo.currentText()
        sources: list[tuple[str, SweepDeconvolution | tuple[np.ndarray, int]]] = []

        rnd = getattr(self._window, "_rnd_widget", None)
        if rnd is not None:
            deconvs = getattr(rnd, "_deconvolutions", {})
            for m in rnd.session.measurements:
                if m.id in deconvs:
                    sources.append((m.name, deconvs[m.id]))

        last_deconv = getattr(self._window.measure, "last_deconvolution", None)
        if last_deconv is not None and all(src is not last_deconv for _, src in sources):
            sources.insert(0, ("Latest Sweep", last_deconv))

        # Preserve any manually loaded WAV sources
        for label, src in self._sources:
            if isinstance(src, tuple):
                sources.append((label, src))

        self._sources = sources
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        if not sources:
            self.source_combo.addItem("No live impulse responses available")
            self.source_combo.setEnabled(False)
        else:
            self.source_combo.setEnabled(True)
            for label, _ in sources:
                self.source_combo.addItem(label)
            idx = self.source_combo.findText(prev_label)
            if idx >= 0:
                self.source_combo.setCurrentIndex(idx)
        self.source_combo.blockSignals(False)
        self.recompute()

    def load_ir_wav(self) -> Path | None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Load Impulse Response WAV",
            str(Path.home()),
            "WAV Audio (*.wav);;All Files (*)",
        )
        if not path_str:
            return None
        path = Path(path_str)
        try:
            ir, fs = _load_ir_wav(path)
        except Exception as exc:
            self._window.show_status(f"Failed to load IR WAV: {exc}")
            return None
        self.add_external_ir(path.name, ir, fs)
        return path

    def add_external_ir(self, label: str, ir: np.ndarray, fs: int) -> None:
        """Add an impulse response array (e.g. loaded WAV or synthetic IR) and select it."""
        self._sources.append((label, (np.asarray(ir, dtype=np.float64), int(fs))))
        self.source_combo.blockSignals(True)
        if not self.source_combo.isEnabled():
            self.source_combo.clear()
            self.source_combo.setEnabled(True)
        self.source_combo.addItem(label)
        self.source_combo.setCurrentIndex(self.source_combo.count() - 1)
        self.source_combo.blockSignals(False)
        self.recompute()

    def _active_source(self) -> SweepDeconvolution | tuple[np.ndarray, int] | None:
        idx = self.source_combo.currentIndex()
        if not self.source_combo.isEnabled() or idx < 0 or idx >= len(self._sources):
            return None
        return self._sources[idx][1]

    def recompute(self, *_args) -> None:
        self._recompute_waterfall()
        self._recompute_rt60()

    def _apply_waterfall_preset(self, index: int) -> None:
        if not (0 <= index < len(WATERFALL_PRESETS)):
            return
        _label, f_min, f_max, time_ms, win_ms = WATERFALL_PRESETS[index]
        for widget in (
            self.wf_fmin_spin,
            self.wf_fmax_spin,
            self.wf_time_spin,
            self.wf_window_spin,
        ):
            widget.blockSignals(True)
        self.wf_fmin_spin.setValue(f_min)
        self.wf_fmax_spin.setValue(f_max)
        self.wf_time_spin.setValue(time_ms)
        self.wf_window_spin.setValue(win_ms)
        for widget in (
            self.wf_fmin_spin,
            self.wf_fmax_spin,
            self.wf_time_spin,
            self.wf_window_spin,
        ):
            widget.blockSignals(False)
        self._recompute_waterfall()

    def _recompute_waterfall(self, *_args) -> None:
        self._wf_timer.stop()
        src = self._active_source()
        if src is None:
            self._waterfall_result = None
            self.waterfall_plot.set_result(None)
            return
        cfg = WaterfallConfig(
            f_min=float(self.wf_fmin_spin.value()),
            f_max=float(self.wf_fmax_spin.value()),
            time_range_ms=float(self.wf_time_spin.value()),
            num_slices=int(self.wf_slices_spin.value()),
            window_ms=float(self.wf_window_spin.value()),
            db_range=float(self.wf_dbrange_spin.value()),
            smoothing_fraction=self.wf_smooth_combo.currentData(),
        )
        if isinstance(src, SweepDeconvolution):
            res = compute_waterfall(src, config=cfg)
        else:
            ir, fs = src
            res = compute_waterfall(ir, fs, config=cfg)
        self._waterfall_result = res
        self.waterfall_plot.set_result(res)

    def _recompute_rt60(self, *_args) -> None:
        src = self._active_source()
        if src is None:
            self._rt60_result = None
            self.rt60_plot.set_result(None)
            self.edc_plot.set_result(None)
            return
        frac = int(self.rt60_res_combo.currentData() or 3)
        if isinstance(src, SweepDeconvolution):
            res = compute_rt60(src, octave_fraction=frac)
        else:
            ir, fs = src
            res = compute_rt60(ir, fs, octave_fraction=frac)
        self._rt60_result = res
        self.rt60_plot.set_result(res)
        self.edc_plot.set_result(res)

    def _sync_rt60_visibility(self, *_args) -> None:
        self.rt60_plot.set_visibility(
            best=self.show_best_toggle.isChecked(),
            t30=self.show_t30_toggle.isChecked(),
            t20=self.show_t20_toggle.isChecked(),
            edt=self.show_edt_toggle.isChecked(),
        )

    # ------------------------------------------------------------------
    # Export & Theme
    # ------------------------------------------------------------------

    def export_waterfall_png(self) -> Path | None:
        if self._waterfall_result is None:
            return None
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Waterfall / CSD PNG",
            str(Path.home() / "fastgraph_waterfall.png"),
            "PNG Images (*.png)",
        )
        if not path_str:
            return None
        target = Path(path_str)
        self.waterfall_plot.export_png(target, scale=2.0)
        self._window.show_status(f"Exported Waterfall PNG to {target.name}.")
        return target

    def export_rt60_csv(self) -> Path | None:
        res = self._rt60_result
        if res is None:
            return None
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export RT60 CSV",
            str(Path.home() / "fastgraph_rt60.csv"),
            "CSV Files (*.csv)",
        )
        if not path_str:
            return None
        target = Path(path_str)
        lines = ["Frequency_Hz,Best_s,T30_s,T20_s,EDT_s,DecayRange_dB,R2"]
        for i, fc in enumerate(res.band_freqs):

            def _f(v: float) -> str:
                return f"{v:.4f}" if np.isfinite(v) else ""

            lines.append(
                f"{fc:.1f},{_f(res.best_s[i])},{_f(res.t30_s[i])},"
                f"{_f(res.t20_s[i])},{_f(res.edt_s[i])},{_f(res.snr_db[i])},{_f(res.r2[i])}"
            )
        atomic_write_text(target, "\n".join(lines) + "\n")
        self._window.show_status(f"Exported RT60 CSV to {target.name}.")
        return target

    def apply_theme(self, theme: str) -> None:
        self.waterfall_plot.apply_theme(theme)
        self.rt60_plot.apply_theme(theme)
        self.edc_plot.apply_theme(theme)
