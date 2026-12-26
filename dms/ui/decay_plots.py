"""Plot widgets for Room & Decay Analysis: 3D Waterfall / CSD, 2D Spectrogram, RT60, and EDC."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from dms.decay import Rt60Result, WaterfallResult
from dms.graph_display import FREQUENCY_TICKS
from dms.style_tokens import DEFAULT_TRACE_COLORS, mode_tokens
from dms.ui.dual_plot_widget import _NoWheelPlotWidget

_RT60_TICKS = [
    (math.log10(f), label)
    for f, label in (
        (50, "50"),
        (63, "63"),
        (125, "125"),
        (250, "250"),
        (500, "500"),
        (1000, "1k"),
        (2000, "2k"),
        (4000, "4k"),
        (8000, "8k"),
        (10000, "10k"),
    )
]

# Smooth perceptually legible thermal palette for 2D spectrogram (low → high)
_SPECTROGRAM_STOPS: tuple[tuple[int, int, int], ...] = (
    (10, 14, 24),
    (22, 46, 98),
    (20, 128, 168),
    (44, 194, 140),
    (234, 206, 62),
    (235, 92, 44),
    (185, 20, 32),
)


def _build_spectrogram_lut() -> np.ndarray:
    lut = np.zeros((256, 3), dtype=np.uint8)
    xs = np.linspace(0.0, 1.0, 256)
    stop_x = np.linspace(0.0, 1.0, len(_SPECTROGRAM_STOPS))
    for ch in range(3):
        vals = [c[ch] for c in _SPECTROGRAM_STOPS]
        lut[:, ch] = np.clip(np.round(np.interp(xs, stop_x, vals)), 0, 255).astype(np.uint8)
    return lut


_SPECTROGRAM_LUT = _build_spectrogram_lut()


def _format_freq_label(freq: float) -> str:
    if freq >= 1000.0:
        val = freq / 1000.0
        return f"{val:g}k"
    return f"{freq:g}"


class WaterfallPlotWidget(QWidget):
    """3D perspective Cumulative Spectral Decay (Waterfall) & 2D Spectrogram renderer."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._result: WaterfallResult | None = None
        self._spectrogram_mode = False
        self._perspective = 0.32  # depth shift fraction (0.15..0.55)
        self.setMinimumSize(480, 320)

    def set_result(self, result: WaterfallResult | None) -> None:
        self._result = result
        self.update()

    def set_spectrogram_mode(self, enabled: bool) -> None:
        self._spectrogram_mode = bool(enabled)
        self.update()

    def set_perspective(self, value: float) -> None:
        self._perspective = max(0.12, min(0.55, float(value)))
        self.update()

    def apply_theme(self, theme: str) -> None:
        self._theme = str(theme or "dark")
        self.update()

    def export_png(self, path: Path, *, scale: float = 2.0) -> None:
        w = max(800, int(round(self.width() * scale)))
        h = max(500, int(round(self.height() * scale)))
        image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self._render(painter, QRectF(0.0, 0.0, float(w), float(h)), scale=scale)
        painter.end()
        image.save(str(path), "PNG")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self._render(painter, QRectF(self.rect()), scale=1.0)
        painter.end()

    def _render(self, painter: QPainter, bounds: QRectF, *, scale: float) -> None:
        tokens = mode_tokens(self._theme)
        bg = QColor(tokens.plot_bg)
        fg = QColor(tokens.plot_fg)
        grid = QColor(tokens.plot_grid)
        accent = QColor(tokens.accent)
        muted = QColor(tokens.muted)

        painter.fillRect(bounds, bg)

        font = QFont(tokens.typography.ui_family)
        font.setPixelSize(max(10, int(round(11 * scale))))
        painter.setFont(font)

        res = self._result
        if res is None or res.mag_db.size == 0:
            painter.setPen(muted)
            painter.drawText(
                bounds,
                Qt.AlignmentFlag.AlignCenter,
                "No impulse response loaded. Measure a sweep or load an IR WAV file.",
            )
            return

        if self._spectrogram_mode:
            self._render_spectrogram(painter, bounds, res, scale=scale, fg=fg, grid=grid)
        else:
            self._render_waterfall_3d(
                painter,
                bounds,
                res,
                scale=scale,
                bg=bg,
                fg=fg,
                grid=grid,
                accent=accent,
                muted=muted,
            )

    def _render_waterfall_3d(
        self,
        painter: QPainter,
        bounds: QRectF,
        res: WaterfallResult,
        *,
        scale: float,
        bg: QColor,
        fg: QColor,
        grid: QColor,
        accent: QColor,
        muted: QColor,
    ) -> None:
        m_left = 54.0 * scale
        m_right = 64.0 * scale
        m_top = 24.0 * scale
        m_bottom = 44.0 * scale

        plot_w = max(80.0, bounds.width() - m_left - m_right)
        plot_h = max(80.0, bounds.height() - m_top - m_bottom)

        # Depth vector: t=0 is front-left, t=max is shifted right & up
        depth_dx = plot_w * self._perspective * 0.42
        depth_dy = -plot_h * self._perspective * 0.78

        front_w = plot_w - abs(depth_dx)
        front_h = plot_h - abs(depth_dy)
        origin_x = bounds.left() + m_left
        origin_y = (
            bounds.top() + m_top + abs(depth_dy) + front_h
        )  # front-left floor (f_min, -db_range, t=0)

        log_f = np.log10(np.maximum(res.freqs, 1.0))
        log_min = float(log_f[0])
        log_max = float(log_f[-1])
        log_span = max(log_max - log_min, 1e-6)
        db_range = max(1.0, float(res.db_range))
        n_slices = res.mag_db.shape[0]

        def project(f_norm: float, db_val: float, t_norm: float) -> QPointF:
            db_norm = (db_val + db_range) / db_range  # 0 at floor, 1 at 0 dB
            x = origin_x + f_norm * front_w + t_norm * depth_dx
            y = origin_y - db_norm * front_h + t_norm * depth_dy
            return QPointF(x, y)

        # Back wall & floor grid
        grid_pen = QPen(grid, max(0.8, 0.8 * scale))
        grid_pen.setStyle(Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)

        # Horizontal dB lines on back wall (t=1) and left wall (f=0)
        db_step = 10 if db_range <= 50 else 15
        for db in range(0, -int(db_range) - 1, -db_step):
            p_bl = project(0.0, float(db), 1.0)
            p_br = project(1.0, float(db), 1.0)
            painter.drawLine(p_bl, p_br)
            p_fl = project(0.0, float(db), 0.0)
            painter.drawLine(p_fl, p_bl)

        # Vertical frequency grid lines on back wall & floor
        visible_ticks = [
            (f, lbl)
            for f, lbl in FREQUENCY_TICKS
            if res.freqs[0] * 0.98 <= f <= res.freqs[-1] * 1.02
        ]
        for freq, _lbl in visible_ticks:
            fn = (math.log10(freq) - log_min) / log_span
            if 0.0 <= fn <= 1.0:
                painter.drawLine(project(fn, -db_range, 0.0), project(fn, -db_range, 1.0))
                painter.drawLine(project(fn, -db_range, 1.0), project(fn, 0.0, 1.0))

        # Draw slices back-to-front (painter's algorithm for clean occlusion)
        f_norms = (log_f - log_min) / log_span
        fill_color = QColor(bg)
        fill_color.setAlpha(242)

        for s_idx in range(n_slices - 1, -1, -1):
            t_norm = float(s_idx) / float(max(1, n_slices - 1))
            row_db = res.mag_db[s_idx]

            poly = QPolygonF()
            poly.append(project(0.0, -db_range, t_norm))
            path = QPainterPath()
            for j in range(len(f_norms)):
                pt = project(float(f_norms[j]), float(row_db[j]), t_norm)
                poly.append(pt)
                if j == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            poly.append(project(1.0, -db_range, t_norm))

            # Occlude rear slices cleanly
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill_color)
            painter.drawPolygon(poly)

            # Stroke ridge: front slice bright accent, smoothly fading toward muted back
            blend = 1.0 - 0.68 * t_norm
            line_col = QColor(
                int(round(accent.red() * blend + muted.red() * (1.0 - blend))),
                int(round(accent.green() * blend + muted.green() * (1.0 - blend))),
                int(round(accent.blue() * blend + muted.blue() * (1.0 - blend))),
                245 if s_idx == 0 else int(round(215 - 65 * t_norm)),
            )
            width = (1.8 if s_idx == 0 else 1.15) * scale
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(line_col, width))
            painter.drawPath(path)

        # Axes borders & tick labels
        axis_pen = QPen(fg, max(1.0, scale))
        painter.setPen(axis_pen)
        painter.drawLine(project(0.0, -db_range, 0.0), project(1.0, -db_range, 0.0))
        painter.drawLine(project(0.0, -db_range, 0.0), project(0.0, 0.0, 0.0))
        painter.drawLine(project(1.0, -db_range, 0.0), project(1.0, -db_range, 1.0))

        # Frequency tick labels along front floor
        for freq, lbl in visible_ticks:
            fn = (math.log10(freq) - log_min) / log_span
            if 0.0 <= fn <= 1.0:
                p = project(fn, -db_range, 0.0)
                rect = QRectF(p.x() - 22 * scale, p.y() + 4 * scale, 44 * scale, 16 * scale)
                painter.drawText(
                    rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, lbl
                )

        painter.drawText(
            QRectF(origin_x, origin_y + 22 * scale, front_w, 16 * scale),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            "Frequency (Hz)",
        )

        # dB tick labels along front-left vertical axis
        for db in range(0, -int(db_range) - 1, -db_step):
            p = project(0.0, float(db), 0.0)
            rect = QRectF(
                bounds.left() + 4 * scale, p.y() - 8 * scale, m_left - 10 * scale, 16 * scale
            )
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{db}"
            )

        # Time (ms) tick labels along right-hand depth axis
        t_max = float(res.times_ms[-1])
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            p = project(1.0, -db_range, frac)
            t_val = frac * t_max
            rect = QRectF(p.x() + 6 * scale, p.y() - 8 * scale, 56 * scale, 16 * scale)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{t_val:.0f} ms",
            )

    def _render_spectrogram(
        self,
        painter: QPainter,
        bounds: QRectF,
        res: WaterfallResult,
        *,
        scale: float,
        fg: QColor,
        grid: QColor,
    ) -> None:
        m_left = 56.0 * scale
        m_right = 56.0 * scale
        m_top = 18.0 * scale
        m_bottom = 42.0 * scale
        img_rect = QRectF(
            bounds.left() + m_left,
            bounds.top() + m_top,
            max(60.0, bounds.width() - m_left - m_right),
            max(60.0, bounds.height() - m_top - m_bottom),
        )

        # Map mag_db (shape N_t x N_f) to RGB QImage (t=0 at bottom, t=max at top)
        db_range = max(1.0, float(res.db_range))
        norm = np.clip((res.mag_db + db_range) / db_range, 0.0, 1.0)
        idx = np.clip(np.round(norm * 255.0), 0, 255).astype(np.uint8)
        rgb = np.ascontiguousarray(_SPECTROGRAM_LUT[idx[::-1]])
        h_px, w_px, _ = rgb.shape
        qimg = QImage(rgb.data, w_px, h_px, w_px * 3, QImage.Format.Format_RGB888)
        painter.drawImage(img_rect, qimg)

        painter.setPen(QPen(grid, max(1.0, scale)))
        painter.drawRect(img_rect)

        # Frequency ticks
        log_min = math.log10(max(res.freqs[0], 1.0))
        log_max = math.log10(max(res.freqs[-1], 1.0))
        log_span = max(log_max - log_min, 1e-6)
        painter.setPen(fg)
        for freq, lbl in FREQUENCY_TICKS:
            if res.freqs[0] * 0.98 <= freq <= res.freqs[-1] * 1.02:
                fn = (math.log10(freq) - log_min) / log_span
                x = img_rect.left() + fn * img_rect.width()
                painter.drawText(
                    QRectF(x - 20 * scale, img_rect.bottom() + 4 * scale, 40 * scale, 16 * scale),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                    lbl,
                )
        painter.drawText(
            QRectF(img_rect.left(), img_rect.bottom() + 22 * scale, img_rect.width(), 16 * scale),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            "Frequency (Hz)",
        )

        # Time ticks (left axis: 0 ms at bottom, t_max at top)
        t_max = float(res.times_ms[-1])
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = img_rect.bottom() - frac * img_rect.height()
            painter.drawText(
                QRectF(bounds.left() + 4 * scale, y - 8 * scale, m_left - 10 * scale, 16 * scale),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{frac * t_max:.0f} ms",
            )

        # Colorbar (right side)
        bar_rect = QRectF(
            img_rect.right() + 10 * scale, img_rect.top(), 12 * scale, img_rect.height()
        )
        cb_rgb = np.ascontiguousarray(_SPECTROGRAM_LUT[::-1][:, np.newaxis, :])
        cb_img = QImage(cb_rgb.data, 1, 256, 3, QImage.Format.Format_RGB888)
        painter.drawImage(bar_rect, cb_img)
        painter.setPen(QPen(grid, max(0.8, scale)))
        painter.drawRect(bar_rect)
        painter.setPen(fg)
        painter.drawText(
            QRectF(
                bar_rect.right() + 4 * scale, bar_rect.top() - 4 * scale, 34 * scale, 16 * scale
            ),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            "0 dB",
        )
        painter.drawText(
            QRectF(
                bar_rect.right() + 4 * scale, bar_rect.bottom() - 12 * scale, 34 * scale, 16 * scale
            ),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            f"-{int(db_range)}",
        )


class Rt60PlotWidget(QWidget):
    """ISO 3382-1 RT60 (Best, T30, T20, EDT) plot and summary metrics strip."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._result: Rt60Result | None = None
        self._show_best = True
        self._show_t30 = True
        self._show_t20 = True
        self._show_edt = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # Summary metrics row
        summary_row = QHBoxLayout()
        summary_row.setSpacing(16)
        self.midband_label = QLabel("Midband RT60: —")
        self.t30_label = QLabel("Broadband T30: —")
        self.t20_label = QLabel("T20: —")
        self.edt_label = QLabel("EDT: —")
        for lbl in (self.midband_label, self.t30_label, self.t20_label, self.edt_label):
            lbl.setProperty("tone", "muted")
            summary_row.addWidget(lbl)
        summary_row.addStretch(1)
        layout.addLayout(summary_row)

        self.plot = _NoWheelPlotWidget()
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self.plot.setLabel("bottom", "Frequency (Hz)")
        self.plot.setLabel("left", "Decay Time (s)")
        self.plot.getAxis("bottom").setTicks([_RT60_TICKS])
        self.plot.setXRange(math.log10(45.0), math.log10(11000.0), padding=0.0)
        self.plot.setYRange(0.0, 1.0, padding=0.05)
        self.legend = self.plot.addLegend(offset=(12, 12))
        layout.addWidget(self.plot, 1)

        self._best_curve = self.plot.plot(
            [], [], name="Best", symbol="o", symbolSize=6, pen=pg.mkPen("#10B981", width=2.4)
        )
        self._t30_curve = self.plot.plot(
            [], [], name="T30", symbol="s", symbolSize=5, pen=pg.mkPen("#38BDF8", width=1.6)
        )
        self._t20_curve = self.plot.plot(
            [], [], name="T20", symbol="t", symbolSize=5, pen=pg.mkPen("#F59E0B", width=1.6)
        )
        self._edt_curve = self.plot.plot(
            [],
            [],
            name="EDT",
            symbol="d",
            symbolSize=5,
            pen=pg.mkPen("#A78BFA", width=1.4, style=Qt.PenStyle.DashLine),
        )
        self.apply_theme(self._theme)

    def set_visibility(
        self,
        *,
        best: bool | None = None,
        t30: bool | None = None,
        t20: bool | None = None,
        edt: bool | None = None,
    ) -> None:
        if best is not None:
            self._show_best = bool(best)
        if t30 is not None:
            self._show_t30 = bool(t30)
        if t20 is not None:
            self._show_t20 = bool(t20)
        if edt is not None:
            self._show_edt = bool(edt)
        self.set_result(self._result)

    def set_result(self, result: Rt60Result | None) -> None:
        self._result = result
        if result is None or len(result.band_freqs) == 0:
            for c in (self._best_curve, self._t30_curve, self._t20_curve, self._edt_curve):
                c.setData([], [])
            self.midband_label.setText("Midband RT60: —")
            self.t30_label.setText("Broadband T30: —")
            self.t20_label.setText("T20: —")
            self.edt_label.setText("EDT: —")
            return

        def _fmt(val: float | None) -> str:
            if val is None or not np.isfinite(val):
                return "—"
            return f"{val * 1000.0:.0f} ms" if val < 1.0 else f"{val:.2f} s"

        self.midband_label.setText(f"Midband T_mid (500 Hz–1 kHz): {_fmt(result.midband_rt60_s)}")
        self.t30_label.setText(f"Broadband T30: {_fmt(result.broadband_t30_s)}")
        self.t20_label.setText(f"T20: {_fmt(result.broadband_t20_s)}")
        self.edt_label.setText(f"EDT: {_fmt(result.broadband_edt_s)}")

        log_f = np.log10(np.maximum(result.band_freqs, 1.0))
        all_vals: list[np.ndarray] = []

        def _set(curve: pg.PlotDataItem, arr: np.ndarray, enabled: bool) -> None:
            if not enabled:
                curve.setData([], [])
                return
            mask = np.isfinite(arr)
            if np.any(mask):
                curve.setData(log_f[mask], arr[mask])
                all_vals.append(arr[mask])
            else:
                curve.setData([], [])

        _set(self._best_curve, result.best_s, self._show_best)
        _set(self._t30_curve, result.t30_s, self._show_t30)
        _set(self._t20_curve, result.t20_s, self._show_t20)
        _set(self._edt_curve, result.edt_s, self._show_edt)

        if all_vals:
            ymax = float(np.max(np.concatenate(all_vals)))
            y_top = max(0.25, math.ceil(ymax * 1.15 * 10.0) / 10.0)
            self.plot.setYRange(0.0, y_top, padding=0.04)

    def apply_theme(self, theme: str) -> None:
        self._theme = str(theme or "dark")
        tokens = mode_tokens(self._theme)
        self.plot.setBackground(tokens.plot_bg)
        for axis_name in ("bottom", "left"):
            axis = self.plot.getAxis(axis_name)
            axis.setPen(pg.mkPen(tokens.plot_grid))
            axis.setTextPen(pg.mkPen(tokens.plot_fg))
        self._best_curve.setPen(pg.mkPen(tokens.accent, width=2.4))
        self._best_curve.setSymbolBrush(tokens.accent)
        self._best_curve.setSymbolPen(tokens.accent)


class SchroederEdcPlotWidget(QWidget):
    """Schroeder backward-integrated energy decay curves (EDC) for key octave bands."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._curves: list[pg.PlotDataItem] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.plot = _NoWheelPlotWidget()
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self.plot.setLabel("bottom", "Time (ms)")
        self.plot.setLabel("left", "Energy Decay (dB)")
        self.plot.setYRange(-65.0, 2.0, padding=0.0)
        self.legend = self.plot.addLegend(offset=(12, 12))
        layout.addWidget(self.plot, 1)

        # ISO 3382-1 reference lines (-5 dB, -25 dB, -35 dB)
        self._ref_lines: list[pg.InfiniteLine] = []
        for db in (-5.0, -25.0, -35.0):
            line = pg.InfiniteLine(
                pos=db,
                angle=0,
                pen=pg.mkPen("#888888", width=1.0, style=Qt.PenStyle.DotLine),
            )
            self.plot.addItem(line)
            self._ref_lines.append(line)

        self.apply_theme(self._theme)

    def set_result(self, result: Rt60Result | None) -> None:
        for item in self._curves:
            self.plot.removeItem(item)
        self._curves.clear()
        if self.legend is not None:
            self.legend.clear()

        if result is None or not result.edc_curves_db:
            return

        # Display clean representative octave bands (125, 250, 500, 1k, 2k, 4k Hz)
        preferred = (125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0)
        chosen = [f for f in preferred if f in result.edc_curves_db]
        if not chosen:
            chosen = list(result.edc_curves_db.keys())[:6]

        t_ms = result.edc_time_ms
        for idx, fc in enumerate(chosen):
            color = DEFAULT_TRACE_COLORS[idx % len(DEFAULT_TRACE_COLORS)]
            curve = self.plot.plot(
                t_ms,
                result.edc_curves_db[fc],
                name=f"{_format_freq_label(fc)} Hz",
                pen=pg.mkPen(color, width=1.6),
            )
            self._curves.append(curve)

        if len(t_ms) > 1:
            self.plot.setXRange(0.0, float(t_ms[-1]), padding=0.02)

    def apply_theme(self, theme: str) -> None:
        self._theme = str(theme or "dark")
        tokens = mode_tokens(self._theme)
        self.plot.setBackground(tokens.plot_bg)
        for axis_name in ("bottom", "left"):
            axis = self.plot.getAxis(axis_name)
            axis.setPen(pg.mkPen(tokens.plot_grid))
            axis.setTextPen(pg.mkPen(tokens.plot_fg))
        for line in self._ref_lines:
            line.setPen(pg.mkPen(tokens.muted, width=1.0, style=Qt.PenStyle.DotLine))
