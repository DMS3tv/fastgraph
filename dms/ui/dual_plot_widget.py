"""
The single-channel Measure graph.

Kept sweeps are drawn thin and grey with their RMS average on top in the
theme accent. With Variation on, the band replaces both. A sweep awaiting
pass/fail is drawn last, highlighted, until it is kept or failed.
"""

import numpy as np
import pyqtgraph as pg
import pyqtgraph.exporters
from PyQt6.QtCore import QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import QFileDialog, QMenu, QVBoxLayout, QWidget

from dms.curator.models import PreferenceBounds
from dms.graph_display import (
    MEASURE_FREQUENCY_TICKS,
    add_bounds_band,
    add_variation_band,
    retro_step_band,
    retro_step_group,
    retro_step_series,
    stipple_trace_pen,
    uses_retro_steps,
)
from dms.processing import (
    F_REF,
    GATE_MS_MAX,
    GATE_MS_MIN,
    GATE_PRE_MS_MAX,
    GATE_PRE_MS_MIN,
    TimeGate,
    VariationBand,
    smooth_fractional_octave,
)
from dms.style_tokens import tokens_for
from dms.theme_colors import (
    LIGHT,
    colors_for,
    ensure_graph_color,
    normalize_theme,
    theme_colors,
    theme_trace_palette,
)
from dms.ui.rounded_viewport import RoundedViewportFrame

pg.setConfigOption("background", "#1a1a1a")
pg.setConfigOption("foreground", "#888888")
pg.setConfigOption("antialias", True)


_TEAL = (80, 180, 170, 220)
_TEAL_LIGHT = (35, 135, 128, 235)
_GOLD = "#FCBE11"
_BAND_OUTER = (110, 160, 220, 55)
_BAND_INNER = (130, 185, 255, 90)
_BAND_MEDIAN = (170, 215, 255, 220)

_DISTORTION_Y_MIN = -110.0
_DISTORTION_Y_MAX = -20.0
_DISTORTION_STYLE = {
    "THD": ("danger", 1.6, Qt.PenStyle.DashLine),
    "H2": ("warning", 1.2, Qt.PenStyle.DotLine),
    "H3": ("muted", 1.0, Qt.PenStyle.DashDotLine),
}
_DISTORTION_SMOOTHING = 12


def _smooth_distortion_curve(freqs: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Smooth finite H3 runs without filling or spreading band-edge gaps."""
    freqs = np.asarray(freqs, dtype=float)
    values = np.asarray(values, dtype=float)
    smoothed = values.copy()
    finite = np.isfinite(values)
    start = None
    for index in range(values.size + 1):
        if index < values.size and finite[index]:
            if start is None:
                start = index
            continue
        if start is not None:
            if index - start >= 3:
                _, smoothed[start:index] = smooth_fractional_octave(
                    freqs[start:index], values[start:index], fraction=_DISTORTION_SMOOTHING
                )
            start = None
    return smoothed


_FREQ_MIN = 20.0
_FREQ_MAX = 20000.0
_X_RANGE_MARGIN = 0.025
_Y_WINDOW_DB = 30.0
_Y_DEFAULT_TOP_DB = 15.0
_Y_TOP_HEADROOM_DB = 1.0

_TARGET_WIDTH = 1.2
_REFERENCE_WIDTH = 1.3
_DELTA_Y_LIMIT_DB = 12.0
_DELTA_TITLE = "Delta vs Target (1/12 Oct)"
_AVERAGE_TITLE = "Measurements and Average (1/48 Oct RMS)"
_VARIATION_TITLE = "Variation Band (Confidence Style)"


class _NoWheelPlotWidget(pg.PlotWidget):
    def wheelEvent(self, event) -> None:
        event.ignore()


class _DropPlotWidget(_NoWheelPlotWidget):
    def __init__(self, title: str, on_paths_dropped) -> None:
        super().__init__(title=title)
        self._on_paths_dropped = on_paths_dropped
        self.setAcceptDrops(True)

    @staticmethod
    def _extract_txt_paths(event) -> list[str]:
        mime = event.mimeData()
        if mime is None or not mime.hasUrls():
            return []
        paths: list[str] = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if path.lower().endswith(".txt"):
                paths.append(path)
        return paths

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_txt_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._extract_txt_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self._extract_txt_paths(event)
        if not paths:
            event.ignore()
            return
        self._on_paths_dropped(paths)
        event.acceptProposedAction()


def _full_x_range() -> tuple[float, float]:
    log_min = np.log10(_FREQ_MIN)
    log_max = np.log10(_FREQ_MAX)
    margin = (log_max - log_min) * _X_RANGE_MARGIN
    return log_min - margin, log_max + margin


def _configure_plot_widget(pw: pg.PlotWidget) -> None:
    ax = pw.getAxis("bottom")
    ax.setLabel("Frequency", units="Hz")
    ax.enableAutoSIPrefix(False)
    pw.getAxis("left").setLabel("Magnitude", units="dB")
    pw.setLogMode(x=True, y=False)
    pw.showGrid(x=True, y=True, alpha=0.15)
    pw.setXRange(*_full_x_range(), padding=0)
    ax.setTicks([[(np.log10(freq), label) for freq, label in MEASURE_FREQUENCY_TICKS]])
    pw.getPlotItem().getViewBox().setAspectLocked(lock=True, ratio=25.0)


class DualPlotWidget(QWidget):
    measurement_files_dropped = pyqtSignal(list)
    time_gate_dragged = pyqtSignal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._brand_mode = False
        self._kept_curves: list[tuple[np.ndarray, np.ndarray]] = []
        self._last_average: tuple[np.ndarray, np.ndarray] | None = None
        self._last_variation: VariationBand | None = None
        self._last_bottom_mode = "average"

        self._pending: tuple[np.ndarray, np.ndarray] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._bot_plot = _DropPlotWidget(
            title=_AVERAGE_TITLE,
            on_paths_dropped=self._emit_measurement_files_dropped,
        )
        _configure_plot_widget(self._bot_plot)
        self._setup_plot_context_menu(self._bot_plot, "measure_plot")

        self._bot_frame = RoundedViewportFrame(self._bot_plot)
        layout.addWidget(self._bot_frame, 1)

        self._ir_plot = _NoWheelPlotWidget(title="Impulse Response (dB)")
        self._ir_plot.getAxis("bottom").setLabel("Time", units="ms")
        self._ir_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self._ir_plot.getAxis("left").setLabel("Level (dB)")
        self._ir_plot.showGrid(x=True, y=True, alpha=0.15)
        self._ir_plot.setXRange(-5.0, 30.0, padding=0)
        self._ir_plot.setYRange(-60.0, 3.0, padding=0)
        self._setup_plot_context_menu(self._ir_plot, "measure_ir")
        self._ir_zero_line = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            pen=pg.mkPen(color=(80, 80, 80), style=Qt.PenStyle.DashLine),
        )
        self._ir_plot.addItem(self._ir_zero_line)
        self._ir_frame = RoundedViewportFrame(self._ir_plot)
        self._ir_frame.setMinimumHeight(170)
        self._ir_frame.setMaximumHeight(240)
        self._ir_frame.setVisible(False)
        layout.addWidget(self._ir_frame, 0)

        self._ir_data: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
        self._ir_scale: str = "db"
        self._ir_gate: TimeGate | None = None
        self._ir_curve_item: pg.PlotDataItem | None = None
        self._ir_empty_label: pg.TextItem | None = None
        self._ir_gate_region: pg.LinearRegionItem | None = None
        self._ir_gate_dragging = False
        self._ir_gate_drag_timer = QTimer(self)
        self._ir_gate_drag_timer.setSingleShot(True)
        self._ir_gate_drag_timer.setInterval(40)
        self._ir_gate_drag_timer.timeout.connect(self._emit_ir_gate_region)

        self._header_widget: QWidget | None = None
        self._between_plots_widget: QWidget | None = None
        self._footer_widget: QWidget | None = None

        self._sweep_items: list[pg.PlotDataItem] = []
        self._bot_item: pg.PlotDataItem | None = None
        self._pending_item: pg.PlotDataItem | None = None
        self._bot_extra_items: list[object] = []
        self._distortion_vb: pg.ViewBox | None = None
        self._distortion_items: list[object] = []
        self._last_distortion: tuple[np.ndarray, dict] | None = None
        self._target_curve: tuple[np.ndarray, np.ndarray] | None = None
        self._reference_layers: list[tuple[str, np.ndarray, np.ndarray, str]] = []
        self._reference_bands: list[tuple[str, VariationBand, str]] = []
        self._preference_bounds: PreferenceBounds | None = None
        self._bounds_items: list[object] = []
        self._gate_cutoff_hz: float | None = None
        self._gate_label: str = ""
        self._gate_line: pg.InfiniteLine | None = None
        self._compare_items: list[object] = []
        self._compare_legend: pg.LegendItem | None = None
        self._delta_mode = False
        self._delta_zero_line: pg.InfiniteLine | None = None
        self._reveal_item: pg.PlotDataItem | None = None
        self._reveal_curve: tuple[np.ndarray, np.ndarray] | None = None
        self._reveal_progress = 0.0
        self._reveal_timer = QTimer(self)
        self._reveal_timer.setInterval(10)
        self._reveal_timer.timeout.connect(self._tick_reveal_animation)

        self._reference_lines: list[pg.InfiniteLine] = []
        for pw in (self._bot_plot,):
            ref = pg.InfiniteLine(
                pos=np.log10(F_REF),
                angle=90,
                pen=pg.mkPen(color=(80, 80, 80), style=Qt.PenStyle.DashLine),
            )
            pw.addItem(ref)
            self._reference_lines.append(ref)
            zero = pg.InfiniteLine(
                pos=0.0,
                angle=0,
                pen=pg.mkPen(color=(70, 70, 70), style=Qt.PenStyle.DashLine),
            )
            pw.addItem(zero)
            self._reference_lines.append(zero)

    def _emit_measurement_files_dropped(self, paths: list[str]) -> None:
        self.measurement_files_dropped.emit(paths)

    def _bottom_accent_color(self) -> str:
        if self._brand_mode:
            base = tokens_for(self._theme, brand_mode=True).accent
            background = colors_for(self._theme, brand_mode=True)["plot_bg"]
        else:
            custom_palette = tokens_for(self._theme).trace_palette
            base = theme_trace_palette(self._theme)[0] if custom_palette else _GOLD
            background = theme_colors(self._theme)["plot_bg"]
        return ensure_graph_color(base, background).name()

    def _pending_color(self) -> str:
        """Highlight for the sweep awaiting pass/fail: distinct from the average."""
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        if self._brand_mode or tokens_for(self._theme).trace_palette:
            base = theme_trace_palette(self._theme, brand_mode=self._brand_mode)[1]
        else:
            base = QColor(*(_TEAL_LIGHT if self._uses_light_plot() else _TEAL))
        return ensure_graph_color(base, colors["plot_bg"]).name()

    def _sweep_pen(self, index: int):
        color = QColor(colors_for(self._theme, brand_mode=self._brand_mode)["plot_fg"])
        color.setAlpha(110)
        return stipple_trace_pen(
            pg.mkPen(color=color, width=1.0),
            index,
            tokens_for(self._theme, brand_mode=self._brand_mode),
        )

    def _accent_pen(self, color: str, width: float, index: int):
        return stipple_trace_pen(
            pg.mkPen(color=color, width=width),
            index,
            tokens_for(self._theme, brand_mode=self._brand_mode),
        )

    def _uses_light_plot(self) -> bool:
        return self._theme == LIGHT

    def _uses_retro_steps(self) -> bool:
        return uses_retro_steps(self._theme, brand_mode=self._brand_mode)

    def _display_curve(
        self, freqs: np.ndarray, mag_db: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        if self._uses_retro_steps():
            return retro_step_series(freqs, mag_db)
        return freqs, mag_db

    def apply_theme(self, theme: str, brand_mode: bool = False) -> None:
        self._theme = normalize_theme(theme)
        self._brand_mode = bool(brand_mode)
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        foreground = colors["plot_fg"]
        for plot in (self._bot_plot, self._ir_plot):
            plot.setBackground(colors["plot_bg"])
            for axis_name in ("left", "bottom"):
                axis = plot.getAxis(axis_name)
                axis.setPen(pg.mkPen(foreground))
                axis.setTextPen(pg.mkPen(foreground))
            plot.getPlotItem().titleLabel.setAttr("color", foreground)
        light_plot = self._uses_light_plot()
        reference = (128, 128, 128) if light_plot else (75, 75, 75)
        for line in (*self._reference_lines, self._ir_zero_line):
            line.setPen(pg.mkPen(color=reference, style=Qt.PenStyle.DashLine))
        self._redraw()
        if self._last_distortion is not None:
            right = self._bot_plot.getPlotItem().getAxis("right")
            right.setPen(pg.mkPen(foreground))
            right.setTextPen(pg.mkPen(foreground))
            distortion_freqs, distortion_series = self._last_distortion
            self.set_distortion_overlay(distortion_freqs, distortion_series)
        self._redraw_preference_bounds()
        self._redraw_time_gate_line()
        self._redraw_compare_layers()
        self._redraw_ir_plot()
        self.update()

    def update_curves(
        self,
        kept: list[tuple[np.ndarray, np.ndarray]],
        average: tuple[np.ndarray, np.ndarray] | None,
        variation: VariationBand | None = None,
        bottom_mode: str = "average",
        pending: tuple[np.ndarray, np.ndarray] | None = None,
        animate_pending: bool = False,
    ) -> None:
        """Redraw the graph. ``pending`` is the sweep awaiting pass/fail.

        Call from the main thread only.
        """
        self._kept_curves = kept
        self._last_average = average
        self._last_variation = variation
        self._last_bottom_mode = bottom_mode
        self._pending = pending
        self._redraw()
        if animate_pending and pending is not None and self._pending_item is not None:
            self._start_last_curve_reveal(pending, self._pending_item)

    def clear_all(self) -> None:
        self._reveal_timer.stop()
        self._reveal_item = None
        self._reveal_curve = None
        self._kept_curves = []
        self._last_average = None
        self._last_variation = None
        self._last_bottom_mode = "average"
        self._pending = None
        self._clear_items()
        self.set_distortion_overlay(None, None)
        self._target_curve = None
        self._reference_layers = []
        self._reference_bands = []
        self.set_delta_mode(False)
        self._redraw_preference_bounds()
        self._redraw_compare_layers()

    def set_target_curve(
        self,
        freqs: np.ndarray | None,
        mag_db: np.ndarray | None = None,
    ) -> None:
        """Draw a target curve behind the average, or remove it with ``None``."""
        if freqs is None or mag_db is None or len(np.asarray(freqs)) == 0:
            self._target_curve = None
        else:
            self._target_curve = (
                np.asarray(freqs, dtype=float),
                np.asarray(mag_db, dtype=float),
            )
        self._redraw_compare_layers()

    def set_reference_layers(
        self,
        layers: list[tuple[str, np.ndarray, np.ndarray, str]] | None,
    ) -> None:
        """Draw ``(name, freqs, mag_db, colour)`` A/B layers, or clear them."""
        cleaned: list[tuple[str, np.ndarray, np.ndarray, str]] = []
        for entry in layers or []:
            name, freqs, mag_db, color = entry
            freqs = np.asarray(freqs, dtype=float)
            mag_db = np.asarray(mag_db, dtype=float)
            if freqs.size == 0 or freqs.size != mag_db.size:
                continue
            cleaned.append((str(name), freqs, mag_db, str(color)))
        self._reference_layers = cleaned
        self._redraw_compare_layers()
        self._reframe_y_axis()

    def set_reference_bands(
        self,
        bands: list[tuple[str, VariationBand, str]] | None,
    ) -> None:
        """Draw ``(name, VariationBand, colour)`` sidebar variation bands, or clear them."""
        cleaned: list[tuple[str, VariationBand, str]] = []
        for entry in bands or []:
            name, band, color = entry
            if band is None or len(band.freqs) == 0:
                continue
            cleaned.append((str(name), band, str(color)))
        self._reference_bands = cleaned
        self._redraw_compare_layers()
        self._reframe_y_axis()

    def set_preference_bounds(self, bounds: PreferenceBounds | None) -> None:
        """Draw preference bounds behind the traces, or hide them with ``None``."""
        self._preference_bounds = bounds
        self._redraw_preference_bounds()

    def set_time_gate_cutoff(self, cutoff_hz: float | None, label: str = "") -> None:
        """Draw a vertical marker at the active time-gate cutoff frequency."""
        self._gate_cutoff_hz = float(cutoff_hz) if cutoff_hz is not None else None
        self._gate_label = str(label or "")
        self._redraw_time_gate_line()

    def set_ir_view_visible(self, visible: bool) -> None:
        self._ir_frame.setVisible(bool(visible))
        if visible:
            self._redraw_ir_plot()

    def set_ir_scale(self, scale: str) -> None:
        self._ir_scale = "linear" if str(scale).lower() == "linear" else "db"
        self._redraw_ir_plot()

    def set_impulse_response(
        self,
        data: tuple[np.ndarray, np.ndarray, np.ndarray] | None,
        gate: TimeGate | None = None,
    ) -> None:
        self._ir_data = data
        self._ir_gate = gate
        self._redraw_ir_plot()

    def _redraw_ir_plot(self) -> None:
        if self._ir_gate_dragging and self._ir_gate_region is not None:
            return
        if self._ir_curve_item is not None:
            self._ir_plot.removeItem(self._ir_curve_item)
            self._ir_curve_item = None
        if self._ir_empty_label is not None:
            self._ir_plot.removeItem(self._ir_empty_label)
            self._ir_empty_label = None
        if self._ir_gate_region is not None:
            self._ir_plot.removeItem(self._ir_gate_region)
            self._ir_gate_region = None

        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        tokens = tokens_for(self._theme, brand_mode=self._brand_mode)
        background = colors["plot_bg"]

        is_linear = self._ir_scale == "linear"
        if is_linear:
            self._ir_plot.setTitle("Impulse Response (Linear)")
            self._ir_plot.getAxis("left").setLabel("Amplitude")
            self._ir_plot.setYRange(-1.05, 1.05, padding=0)
        else:
            self._ir_plot.setTitle("Impulse Response (dB)")
            self._ir_plot.getAxis("left").setLabel("Level (dB)")
            self._ir_plot.setYRange(-60.0, 3.0, padding=0)

        if self._ir_data is None or len(self._ir_data[0]) == 0:
            self._ir_plot.setXRange(-5.0, 30.0, padding=0)
            label = pg.TextItem(
                "Run a sweep to view the impulse response.",
                color=ensure_graph_color(tokens.muted, background),
                anchor=(0.5, 0.5),
            )
            label.setPos(12.5, 0.0 if is_linear else -28.0)
            self._ir_plot.addItem(label)
            self._ir_empty_label = label
            return

        times_ms, linear_norm, db_norm = self._ir_data
        values = linear_norm if is_linear else db_norm
        pen = pg.mkPen(color=self._bottom_accent_color(), width=1.4)
        self._ir_curve_item = self._ir_plot.plot(times_ms, values, pen=pen, antialias=True)
        x_min = float(times_ms[0])
        x_max = float(times_ms[-1])
        self._ir_plot.setXRange(x_min, x_max, padding=0)

        gate = self._ir_gate
        if gate is not None and gate.enabled:
            gate_color = ensure_graph_color(tokens.warning, background)
            brush_color = QColor(gate_color)
            brush_color.setAlpha(42)
            region = pg.LinearRegionItem(
                values=(max(x_min, -float(gate.pre_ms)), min(x_max, float(gate.post_ms))),
                bounds=(x_min, x_max),
                brush=brush_color,
                pen=pg.mkPen(color=gate_color, width=1.2, style=Qt.PenStyle.DashLine),
                movable=True,
            )
            region.setZValue(5)
            region.sigRegionChanged.connect(self._on_ir_gate_region_dragging)
            region.sigRegionChangeFinished.connect(self._on_ir_gate_region_changed)
            self._ir_plot.addItem(region)
            self._ir_gate_region = region

    def _on_ir_gate_region_dragging(self) -> None:
        self._ir_gate_dragging = True
        if not self._ir_gate_drag_timer.isActive():
            self._ir_gate_drag_timer.start()

    def _on_ir_gate_region_changed(self) -> None:
        self._ir_gate_drag_timer.stop()
        self._ir_gate_dragging = False
        self._emit_ir_gate_region()

    def _emit_ir_gate_region(self) -> None:
        region = self._ir_gate_region
        if region is None:
            return
        low, high = region.getRegion()
        pre_ms = max(GATE_PRE_MS_MIN, min(GATE_PRE_MS_MAX, max(0.0, -float(low))))
        post_ms = max(GATE_MS_MIN, min(GATE_MS_MAX, max(GATE_MS_MIN, float(high))))
        self.time_gate_dragged.emit(pre_ms, post_ms)

    def _redraw_time_gate_line(self) -> None:
        if self._gate_line is not None:
            self._bot_plot.removeItem(self._gate_line)
            self._gate_line = None
        cutoff = self._gate_cutoff_hz
        if self._delta_mode or cutoff is None or not (_FREQ_MIN <= cutoff <= _FREQ_MAX):
            return
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        tokens = tokens_for(self._theme, brand_mode=self._brand_mode)
        color = ensure_graph_color(tokens.warning, colors["plot_bg"])
        label = self._gate_label or f"Gate: {cutoff:.0f} Hz"
        line = pg.InfiniteLine(
            pos=np.log10(cutoff),
            angle=90,
            pen=pg.mkPen(color=color, width=1.2, style=Qt.PenStyle.DashLine),
            label=label,
            labelOpts={
                "position": 0.92,
                "color": color,
                "anchors": [(0.0, 0.5), (0.0, 0.5)],
            },
        )
        line.setZValue(-3)
        self._bot_plot.addItem(line)
        self._gate_line = line

    def _redraw_preference_bounds(self) -> None:
        for item in self._bounds_items:
            self._bot_plot.removeItem(item)
        self._bounds_items.clear()
        bounds = self._preference_bounds
        if self._delta_mode or bounds is None or not bounds.enabled:
            return
        if bounds.upper is None or bounds.lower is None:
            return
        if bounds.upper.mag_db is None or bounds.lower.mag_db is None:
            return
        freqs = np.array(bounds.upper.freqs, dtype=float, copy=True)
        upper = np.array(bounds.upper.mag_db, dtype=float, copy=True)
        lower = np.interp(freqs, bounds.lower.freqs, bounds.lower.mag_db)
        if len(freqs) < 2:
            return
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        tokens = tokens_for(self._theme, brand_mode=self._brand_mode)
        shown = (freqs, upper, lower)
        if self._uses_retro_steps():
            shown = retro_step_group(freqs, (upper, lower))
        items = add_bounds_band(
            self._bot_plot,
            *shown,
            tokens=tokens,
            color=ensure_graph_color("#969696", colors["plot_bg"]),
            plot_curve=lambda f, m, pen=None: self._bot_plot.plot(f, m, pen=pen, antialias=True),
        )
        for item in items:
            if hasattr(item, "setZValue"):
                item.setZValue(-5)
        self._bounds_items.extend(items)

    def set_delta_mode(self, enabled: bool) -> None:
        """Switch the bottom viewport between the response and a delta curve.

        A delta is not a response curve, so the 25 dB-per-decade aspect lock is
        released while it is on and the window is pinned to +/-12 dB around an
        emphasized 0 dB line.
        """
        enabled = bool(enabled)
        changed = enabled != self._delta_mode
        self._delta_mode = enabled
        plot_item = self._bot_plot.getPlotItem()
        view_box = plot_item.getViewBox()
        if enabled:
            view_box.setAspectLocked(lock=False)
            if self._delta_zero_line is None:
                line = pg.InfiniteLine(
                    pos=0.0,
                    angle=0,
                    pen=pg.mkPen(color=(150, 150, 150), width=1.0),
                )
                self._bot_plot.addItem(line)
                self._delta_zero_line = line
            self._bot_plot.setYRange(-_DELTA_Y_LIMIT_DB, _DELTA_Y_LIMIT_DB, padding=0)
        else:
            view_box.setAspectLocked(lock=True, ratio=25.0)
            if self._delta_zero_line is not None:
                self._bot_plot.removeItem(self._delta_zero_line)
                self._delta_zero_line = None
        if changed:
            self._redraw()
            self._redraw_preference_bounds()
            self._redraw_time_gate_line()
            self._redraw_compare_layers()

    def _redraw_compare_layers(self) -> None:
        for item in self._compare_items:
            self._bot_plot.removeItem(item)
        self._compare_items.clear()
        legend = self._compare_legend
        if legend is not None:
            legend.clear()
            legend.hide()

        if self._delta_mode:
            return

        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        background = colors["plot_bg"]
        entries: list[tuple[object, str]] = []

        if self._target_curve is not None:
            freqs, mag_db = self._target_curve
            display_freqs, display_mag = self._display_curve(freqs, mag_db)
            pen = pg.mkPen(
                color=ensure_graph_color("#9aa0a6", background),
                width=_TARGET_WIDTH,
                style=Qt.PenStyle.DashLine,
            )
            item = self._bot_plot.plot(display_freqs, display_mag, pen=pen, antialias=True)
            item.setZValue(-2)
            self._compare_items.append(item)
            entries.append((item, "Target"))

        for name, freqs, mag_db, color in self._reference_layers:
            display_freqs, display_mag = self._display_curve(freqs, mag_db)
            pen = pg.mkPen(
                color=ensure_graph_color(color, background),
                width=_REFERENCE_WIDTH,
            )
            item = self._bot_plot.plot(display_freqs, display_mag, pen=pen, antialias=True)
            item.setZValue(-1)
            self._compare_items.append(item)
            entries.append((item, name))

        for name, band, color in self._reference_bands:
            shown_band = retro_step_band(band) if self._uses_retro_steps() else band
            display_color = ensure_graph_color(color, background)
            outer = QColor(display_color)
            outer.setAlpha(48)
            inner = QColor(display_color)
            inner.setAlpha(84)
            extrema = QColor(outer)
            extrema.setAlpha(round(outer.alpha() * 0.4))
            median_pen = pg.mkPen(color=display_color, width=1.8)
            band_items = add_variation_band(
                self._bot_plot,
                shown_band,
                outer_brush=outer,
                inner_brush=inner,
                median_pen=median_pen,
                extrema_brush=extrema,
            )
            for item in band_items:
                if hasattr(item, "setZValue"):
                    item.setZValue(-1)
            self._compare_items.extend(band_items)
            if band_items:
                entries.append((band_items[-1], name))

        if not entries:
            return
        if legend is None:
            legend = pg.LegendItem(offset=(12, 8), verSpacing=-4)
            legend.setParentItem(self._bot_plot.getPlotItem().vb)
            self._compare_legend = legend
        legend.clear()
        legend.setLabelTextColor(ensure_graph_color(colors["text"], background))
        for item, name in entries:
            legend.addItem(item, name)
        legend.show()

    def set_distortion_overlay(
        self,
        freqs: np.ndarray | None,
        series: dict[str, np.ndarray] | None,
    ) -> None:
        """Draw THD/H2/H3 in dB relative to the fundamental, or hide them.

        The overlay is drawn into a secondary :class:`pg.ViewBox` that is
        x-linked to the bottom plot and carries its own right-hand axis on a
        fixed -110..-20 dB scale, so distortion never rescales the response
        curve underneath it. ``series=None`` hides the overlay entirely.
        """
        for item in self._distortion_items:
            if self._distortion_vb is not None:
                self._distortion_vb.removeItem(item)
        self._distortion_items.clear()
        legend = getattr(self, "_distortion_legend", None)
        if legend is not None:
            legend.clear()
            legend.hide()

        if freqs is None or series is None or len(np.asarray(freqs)) == 0:
            self._last_distortion = None
            if self._distortion_vb is not None:
                self._distortion_vb.setVisible(False)
                self._bot_plot.getPlotItem().hideAxis("right")
            return

        frequency_values = np.asarray(freqs, dtype=float)
        self._last_distortion = (frequency_values, dict(series))
        vb = self._ensure_distortion_viewbox()
        vb.setVisible(True)
        self._bot_plot.getPlotItem().showAxis("right")

        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        tokens = tokens_for(self._theme, brand_mode=self._brand_mode)
        background = colors["plot_bg"]
        log_freqs = np.log10(np.clip(frequency_values, 1e-6, None))
        for name, values in series.items():
            token_name, width, style = _DISTORTION_STYLE.get(
                name, ("muted", 1.2, Qt.PenStyle.DashLine)
            )
            color = ensure_graph_color(getattr(tokens, token_name), background)
            display_values = np.asarray(values, dtype=float)
            if name == "H3":
                display_values = _smooth_distortion_curve(frequency_values, display_values)
            pen = pg.mkPen(color=color, width=width, style=style)
            item = pg.PlotDataItem(
                log_freqs,
                display_values,
                pen=pen,
                antialias=True,
                connect="finite",
            )
            vb.addItem(item)
            self._distortion_items.append(item)

        legend = getattr(self, "_distortion_legend", None)
        if legend is None:
            legend = pg.LegendItem(offset=(-12, 8), verSpacing=-4)
            legend.setParentItem(self._bot_plot.getPlotItem().vb)
            self._distortion_legend = legend
        legend.clear()
        text_color = ensure_graph_color(colors["text"], background)
        legend.setLabelTextColor(text_color)
        for item, name in zip(self._distortion_items, series.keys()):
            legend.addItem(item, name)
        legend.show()
        self._sync_distortion_geometry()

    def _ensure_distortion_viewbox(self) -> pg.ViewBox:
        if self._distortion_vb is not None:
            return self._distortion_vb
        plot_item = self._bot_plot.getPlotItem()
        vb = pg.ViewBox(enableMenu=False)
        plot_item.scene().addItem(vb)
        axis = plot_item.getAxis("right")
        axis.linkToView(vb)
        axis.setLabel("Distortion (dB rel.)")
        vb.setXLink(plot_item.vb)
        vb.setYRange(_DISTORTION_Y_MIN, _DISTORTION_Y_MAX, padding=0)
        vb.setMouseEnabled(x=False, y=False)
        vb.setZValue(10)
        plot_item.vb.sigResized.connect(self._sync_distortion_geometry)
        self._distortion_vb = vb
        return vb

    def _sync_distortion_geometry(self, *_args) -> None:
        vb = self._distortion_vb
        if vb is None:
            return
        plot_item = self._bot_plot.getPlotItem()
        vb.setGeometry(plot_item.vb.sceneBoundingRect())
        vb.linkedViewChanged(plot_item.vb, vb.XAxis)
        vb.setYRange(_DISTORTION_Y_MIN, _DISTORTION_Y_MAX, padding=0)

    def set_between_plots_widget(self, widget: QWidget) -> None:
        """Insert application controls immediately above the graph."""
        if self._between_plots_widget is not None:
            self.layout().removeWidget(self._between_plots_widget)
            self._between_plots_widget.setParent(None)
        self._between_plots_widget = widget
        self.layout().insertWidget(self.layout().indexOf(self._bot_frame), widget, 0)

    def set_header_widget(self, widget: QWidget) -> None:
        """Insert application controls at the very top, above the controls row."""
        if self._header_widget is not None:
            self.layout().removeWidget(self._header_widget)
            self._header_widget.setParent(None)
        self._header_widget = widget
        self.layout().insertWidget(0, widget, 0)

    def set_footer_widget(self, widget: QWidget) -> None:
        """Insert application controls immediately below the graph."""
        if self._footer_widget is not None:
            self.layout().removeWidget(self._footer_widget)
            self._footer_widget.setParent(None)
        self._footer_widget = widget
        self.layout().addWidget(widget, 0)

    def release_shared_widgets(self) -> None:
        """Release header/control/footer widgets so another plot page can use them."""
        for name in ("_header_widget", "_between_plots_widget", "_footer_widget"):
            widget = getattr(self, name, None)
            if widget is not None:
                self.layout().removeWidget(widget)
                setattr(self, name, None)

    def bottom_plot_global_rect(self) -> QRect:
        top_left = self._bot_plot.mapToGlobal(self._bot_plot.rect().topLeft())
        return QRect(top_left, self._bot_plot.size())

    def export_bottom_plot_image(self, output_path: str) -> bool:
        pixmap = self._bot_plot.grab()
        return pixmap.save(output_path, "PNG")

    def bottom_plot_pixmap(self):
        return self._bot_plot.grab()

    def _setup_plot_context_menu(self, pw: pg.PlotWidget, default_name: str) -> None:
        pw.setMenuEnabled(False)
        pw.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        pw.customContextMenuRequested.connect(
            lambda pos, target=pw, name=default_name: self._show_export_menu(target, pos, name)
        )

    def _show_export_menu(self, pw: pg.PlotWidget, pos, default_name: str) -> None:
        menu = QMenu(self)
        export_png = menu.addAction("Export PNG...")
        export_svg = menu.addAction("Export SVG...")
        choice = menu.exec(pw.mapToGlobal(pos))
        if choice is None:
            return

        if choice == export_png:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Plot PNG",
                f"{default_name}.png",
                "PNG Image (*.png)",
            )
            if path:
                exporter = pyqtgraph.exporters.ImageExporter(pw.plotItem)
                exporter.export(path)
            return

        if choice == export_svg:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Plot SVG",
                f"{default_name}.svg",
                "SVG Vector Image (*.svg)",
            )
            if path:
                exporter = pyqtgraph.exporters.SVGExporter(pw.plotItem)
                exporter.export(path)

    def _clear_items(self) -> None:
        self._reveal_timer.stop()
        self._reveal_item = None
        self._reveal_curve = None
        for item in [
            *self._sweep_items,
            self._bot_item,
            self._pending_item,
            *self._bot_extra_items,
        ]:
            if item is not None:
                self._bot_plot.removeItem(item)
        self._sweep_items.clear()
        self._bot_item = None
        self._pending_item = None
        self._bot_extra_items.clear()

    def _plot(self, curve: tuple[np.ndarray, np.ndarray], pen) -> pg.PlotDataItem:
        display_freqs, display_mag = self._display_curve(*curve)
        return self._bot_plot.plot(display_freqs, display_mag, pen=pen, antialias=True)

    @staticmethod
    def _has_points(curve: tuple[np.ndarray, np.ndarray] | None) -> bool:
        return curve is not None and len(curve[0]) > 0

    def _redraw(self) -> None:
        self._clear_items()
        average = self._last_average
        framed: list[tuple[np.ndarray, np.ndarray]] = []
        if self._delta_mode:
            self._bot_plot.setTitle(_DELTA_TITLE)
            if self._has_points(average):
                self._bot_item = self._plot(
                    average, self._accent_pen(self._bottom_accent_color(), 2.0, 0)
                )
        elif self._last_bottom_mode == "variation":
            self._bot_plot.setTitle(_VARIATION_TITLE)
            framed = self._draw_variation_bottom(self._last_variation)
        else:
            self._bot_plot.setTitle(_AVERAGE_TITLE)
            for index, curve in enumerate(self._kept_curves):
                self._sweep_items.append(self._plot(curve, self._sweep_pen(index)))
            framed = list(self._kept_curves)
            if self._has_points(average):
                self._bot_item = self._plot(
                    average, self._accent_pen(self._bottom_accent_color(), 2.2, 0)
                )
                framed.append(average)

        if self._has_points(self._pending):
            self._pending_item = self._plot(
                self._pending, self._accent_pen(self._pending_color(), 2.0, 1)
            )
            self._pending_item.setZValue(5)
            framed.append(self._pending)

        if self._delta_mode:
            self._bot_plot.setYRange(-_DELTA_Y_LIMIT_DB, _DELTA_Y_LIMIT_DB, padding=0)
        else:
            self._reframe_y_axis(framed)

    def _reframe_y_axis(
        self,
        primary_curves: list[tuple[np.ndarray, np.ndarray]] | None = None,
    ) -> None:
        if self._delta_mode:
            return
        framed: list[tuple[np.ndarray, np.ndarray]] = (
            list(primary_curves) if primary_curves is not None else []
        )
        if primary_curves is None:
            if self._last_bottom_mode == "variation" and self._last_variation is not None:
                framed.extend(
                    [
                        (self._last_variation.freqs, self._last_variation.p10),
                        (self._last_variation.freqs, self._last_variation.p90),
                    ]
                )
            else:
                framed.extend(self._kept_curves)
                if self._has_points(self._last_average):
                    framed.append(self._last_average)
            if self._has_points(self._pending):
                framed.append(self._pending)
        if not framed:
            for _name, freqs, mag_db, _color in self._reference_layers:
                framed.append((freqs, mag_db))
            for _name, band, _color in self._reference_bands:
                framed.extend([(band.freqs, band.p10), (band.freqs, band.p90)])
        self._auto_center_y(self._bot_plot, framed)

    def _draw_variation_bottom(
        self, band: VariationBand | None
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        """Draw the band; return the curves that frame it for the y range."""
        if band is None or len(band.freqs) == 0:
            return []
        if self._uses_retro_steps():
            band = retro_step_band(band)

        if not self._brand_mode and tokens_for(self._theme).trace_palette:
            base = QColor(theme_trace_palette(self._theme)[0])
            outer_color = QColor(base)
            outer_color.setAlpha(55)
            inner_color = QColor(base)
            inner_color.setAlpha(90)
        else:
            outer_color = QColor(*_BAND_OUTER)
            inner_color = QColor(*_BAND_INNER)
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        median_base = (
            QColor(theme_trace_palette(self._theme)[0])
            if not self._brand_mode and tokens_for(self._theme).trace_palette
            else QColor(*_BAND_MEDIAN[:3])
        )
        median_color = ensure_graph_color(median_base, colors["plot_bg"])
        median_color.setAlpha(_BAND_MEDIAN[3])
        extrema_color = QColor(outer_color)
        extrema_color.setAlpha(round(outer_color.alpha() * 0.4))
        self._bot_extra_items.extend(
            add_variation_band(
                self._bot_plot,
                band,
                outer_brush=outer_color,
                inner_brush=inner_color,
                median_pen=pg.mkPen(color=median_color, width=1.8),
                extrema_brush=extrema_color,
            )
        )
        return [(band.freqs, band.p10), (band.freqs, band.p90)]

    def _auto_center_y(
        self,
        pw: pg.PlotWidget,
        curves: list[tuple[np.ndarray, np.ndarray]],
    ) -> None:
        all_db = np.concatenate([m for _, m in curves]) if curves else np.array([])
        hi = _Y_DEFAULT_TOP_DB
        if len(all_db) > 0:
            hi = max(hi, float(np.nanmax(all_db)) + _Y_TOP_HEADROOM_DB)
        pw.setRange(xRange=_full_x_range(), yRange=(hi - _Y_WINDOW_DB, hi), padding=0)

    def _start_last_curve_reveal(
        self,
        curve: tuple[np.ndarray, np.ndarray],
        item: pg.PlotDataItem,
    ) -> None:
        self._reveal_curve = curve
        self._reveal_item = item
        self._reveal_progress = 0.08
        self._tick_reveal_animation()
        self._reveal_timer.start()

    def _tick_reveal_animation(self) -> None:
        if self._reveal_curve is None or self._reveal_item is None:
            self._reveal_timer.stop()
            return

        freqs, mag_db = self._reveal_curve
        n = len(freqs)
        if n <= 1:
            self._reveal_timer.stop()
            return

        k = max(2, min(n, int(n * self._reveal_progress)))
        display_freqs, display_mag = self._display_curve(freqs[:k], mag_db[:k])
        self._reveal_item.setData(display_freqs, display_mag, antialias=True)

        self._reveal_progress += 0.14
        if self._reveal_progress >= 1.02:
            display_freqs, display_mag = self._display_curve(freqs, mag_db)
            self._reveal_item.setData(display_freqs, display_mag, antialias=True)
            self._reveal_timer.stop()
