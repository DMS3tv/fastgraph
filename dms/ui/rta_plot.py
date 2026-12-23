"""High-FPS PyQtGraph plot widget for Spectrum and REW-style fractional-octave RTA."""

from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from dms.graph_display import MEASURE_FREQUENCY_TICKS
from dms.rta.analyzer import RtaSnapshot
from dms.rta.models import rta_mode_fraction
from dms.style_tokens import DEFAULT_TRACE_COLORS, mode_tokens
from dms.ui.dual_plot_widget import _NoWheelPlotWidget

_LOG_FREQ_TICKS = [(math.log10(freq), label) for freq, label in MEASURE_FREQUENCY_TICKS]
_LOG_F_MIN = math.log10(20.0)
_LOG_F_MAX = math.log10(20000.0)


def channel_color(channel_index: int) -> str:
    """Return a consistent hex trace color for 0-based ``channel_index``."""
    return DEFAULT_TRACE_COLORS[int(channel_index) % len(DEFAULT_TRACE_COLORS)]


class RtaPlotWidget(QWidget):
    """Log-frequency real-time spectrum / fractional-octave RTA plot."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._brand_mode = False
        self._y_min = -100.0
        self._y_max = 0.0
        self._unit_label = "dBFS"
        self._show_bars = False
        self._show_channels = True
        self._show_average = True
        self._last_snapshot: RtaSnapshot | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.plot = _NoWheelPlotWidget()
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self.plot.setXRange(_LOG_F_MIN, _LOG_F_MAX, padding=0.0)
        self.plot.setYRange(self._y_min, self._y_max, padding=0.0)
        self.plot.setLabel("bottom", "Frequency (Hz)")
        self.plot.setLabel("left", f"Level ({self._unit_label})")
        self.plot.getAxis("bottom").setTicks([_LOG_FREQ_TICKS])
        layout.addWidget(self.plot, 1)

        self._channel_curves: dict[int, pg.PlotDataItem] = {}
        self._avg_curve = self.plot.plot([], [], pen=pg.mkPen("#38BDF8", width=2.2))
        self._avg_curve.setZValue(10)
        self._peak_curve = self.plot.plot(
            [],
            [],
            pen=pg.mkPen("#F59E0B", width=1.4, style=Qt.PenStyle.DashLine),
        )
        self._peak_curve.setZValue(8)
        self._bar_item: pg.BarGraphItem | None = None

        # Subtle hover crosshair & cursor readout
        self._vline = pg.InfiniteLine(angle=90, movable=False)
        self._hline = pg.InfiniteLine(angle=0, movable=False)
        self._vline.setVisible(False)
        self._hline.setVisible(False)
        self.plot.addItem(self._vline, ignoreBounds=True)
        self.plot.addItem(self._hline, ignoreBounds=True)

        self._readout = pg.TextItem("", anchor=(1.0, 0.0))
        self._readout.setVisible(False)
        self._readout.setZValue(20)
        self.plot.addItem(self._readout, ignoreBounds=True)

        self.plot.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self.apply_theme(self._theme, brand_mode=self._brand_mode)

    def set_y_range(self, y_min: float, y_max: float) -> None:
        lo = float(y_min)
        hi = max(lo + 10.0, float(y_max))
        self._y_min = lo
        self._y_max = hi
        self.plot.setYRange(lo, hi, padding=0.0)
        if self._last_snapshot is not None:
            self.update_snapshot(self._last_snapshot)

    def set_unit_label(self, unit: str) -> None:
        self._unit_label = str(unit or "dBFS")
        self.plot.setLabel("left", f"Level ({self._unit_label})")

    def set_display_options(
        self,
        *,
        show_bars: bool | None = None,
        show_channels: bool | None = None,
        show_average: bool | None = None,
    ) -> None:
        if show_bars is not None:
            self._show_bars = bool(show_bars)
        if show_channels is not None:
            self._show_channels = bool(show_channels)
        if show_average is not None:
            self._show_average = bool(show_average)
        if self._last_snapshot is not None:
            self.update_snapshot(self._last_snapshot)

    def clear_traces(self) -> None:
        self._last_snapshot = None
        for curve in self._channel_curves.values():
            curve.setData([], [])
        self._avg_curve.setData([], [])
        self._peak_curve.setData([], [])
        self._clear_bars()

    def _clear_bars(self) -> None:
        if self._bar_item is not None:
            self.plot.removeItem(self._bar_item)
            self._bar_item = None

    def _ensure_channel_curve(self, ch: int) -> pg.PlotDataItem:
        if ch not in self._channel_curves:
            color = QColor(channel_color(ch))
            color.setAlpha(185)
            curve = self.plot.plot([], [], pen=QPen(color, 1.5))
            curve.setZValue(5)
            self._channel_curves[ch] = curve
        return self._channel_curves[ch]

    def update_snapshot(self, snap: RtaSnapshot) -> None:
        self._last_snapshot = snap
        if len(snap.freqs) == 0:
            self.clear_traces()
            return

        log_f = np.log10(np.maximum(snap.freqs, 1.0))
        multi_active = len(snap.channel_db) > 1
        frac = rta_mode_fraction(snap.mode)
        use_bars = self._show_bars and frac is not None and snap.average_db is not None

        # Individual channel curves
        for ch, curve in list(self._channel_curves.items()):
            if not self._show_channels or ch not in snap.channel_db or use_bars:
                curve.setData([], [])
        if self._show_channels and not use_bars:
            for ch, db in snap.channel_db.items():
                # In single-channel mode, let the bold average/primary curve draw it cleanly
                if not multi_active and self._show_average:
                    if ch in self._channel_curves:
                        self._channel_curves[ch].setData([], [])
                    continue
                curve = self._ensure_channel_curve(ch)
                curve.setData(log_f, db)

        # Bar graph (for fractional-octave RTA modes when Bars toggle is on)
        if use_bars and snap.average_db is not None and frac is not None:
            bar_w = (1.0 / float(frac)) * math.log10(2.0) * 0.78
            heights = np.maximum(snap.average_db - self._y_min, 0.0)
            tokens = mode_tokens(self._theme)
            brush_color = QColor(tokens.accent)
            brush_color.setAlpha(155)
            pen_color = QColor(tokens.accent)
            if self._bar_item is None:
                self._bar_item = pg.BarGraphItem(
                    x=log_f,
                    height=heights,
                    y0=self._y_min,
                    width=bar_w,
                    brush=brush_color,
                    pen=pg.mkPen(pen_color, width=0.8),
                )
                self._bar_item.setZValue(4)
                self.plot.addItem(self._bar_item)
            else:
                self._bar_item.setOpts(
                    x=log_f,
                    height=heights,
                    y0=self._y_min,
                    width=bar_w,
                    brush=brush_color,
                    pen=pg.mkPen(pen_color, width=0.8),
                )
            self._avg_curve.setData([], [])
        else:
            self._clear_bars()
            if self._show_average and snap.average_db is not None:
                self._avg_curve.setData(log_f, snap.average_db)
            else:
                self._avg_curve.setData([], [])

        # Peak hold envelope
        if snap.peak_db is not None and len(snap.peak_db) == len(log_f):
            self._peak_curve.setData(log_f, snap.peak_db)
        else:
            self._peak_curve.setData([], [])

    def auto_scale_y(self) -> tuple[float, float] | None:
        """Compute a clean rounded Y range around the current trace."""
        snap = self._last_snapshot
        if snap is None or snap.average_db is None or len(snap.average_db) == 0:
            return None
        finite = snap.average_db[np.isfinite(snap.average_db)]
        if len(finite) == 0:
            return None
        hi = math.ceil((float(np.max(finite)) + 10.0) / 10.0) * 10.0
        lo = math.floor((float(np.percentile(finite, 5)) - 15.0) / 10.0) * 10.0
        lo = min(lo, hi - 50.0)
        self.set_y_range(lo, hi)
        return lo, hi

    def apply_theme(self, theme: str, *, brand_mode: bool = False) -> None:
        self._theme = str(theme or "dark")
        self._brand_mode = bool(brand_mode)
        tokens = mode_tokens(self._theme)

        self.plot.setBackground(tokens.plot_bg)
        for axis_name in ("bottom", "left"):
            axis = self.plot.getAxis(axis_name)
            axis.setPen(pg.mkPen(tokens.plot_grid))
            axis.setTextPen(pg.mkPen(tokens.plot_fg))

        self._avg_curve.setPen(pg.mkPen(tokens.accent, width=2.2))
        self._peak_curve.setPen(pg.mkPen(tokens.warning, width=1.4, style=Qt.PenStyle.DashLine))

        cross_pen = pg.mkPen(tokens.muted, width=1.0, style=Qt.PenStyle.DotLine)
        self._vline.setPen(cross_pen)
        self._hline.setPen(cross_pen)
        self._readout.setColor(tokens.plot_fg)

        if self._last_snapshot is not None:
            self.update_snapshot(self._last_snapshot)

    def _on_mouse_moved(self, pos) -> None:
        vb = self.plot.getPlotItem().vb
        if not self.plot.sceneBoundingRect().contains(pos):
            self._vline.setVisible(False)
            self._hline.setVisible(False)
            self._readout.setVisible(False)
            return
        pt = vb.mapSceneToView(pos)
        x_val = float(pt.x())
        y_val = float(pt.y())
        if not (_LOG_F_MIN <= x_val <= _LOG_F_MAX and self._y_min <= y_val <= self._y_max):
            self._vline.setVisible(False)
            self._hline.setVisible(False)
            self._readout.setVisible(False)
            return
        freq = 10.0**x_val
        self._vline.setPos(x_val)
        self._hline.setPos(y_val)
        self._vline.setVisible(True)
        self._hline.setVisible(True)
        freq_txt = f"{freq / 1000.0:.2f} kHz" if freq >= 1000.0 else f"{freq:.1f} Hz"
        self._readout.setText(f"{freq_txt}  ·  {y_val:.1f} {self._unit_label}")
        self._readout.setPos(_LOG_F_MAX - 0.02, self._y_max - 1.5)
        self._readout.setVisible(True)
