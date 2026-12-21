"""Klippel-style Polar Globe, directivity sonogram, and per-angle FR/IR preview."""

from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QSizePolicy,
    QSplitter,
    QWidget,
)

from dms.graph_display import MEASURE_FREQUENCY_TICKS
from dms.polar.processing import DirectivityGrid
from dms.processing import TimeGate, impulse_response_view_data
from dms.style_tokens import mode_tokens
from dms.ui.dual_plot_widget import _NoWheelPlotWidget

SONOGRAM_DB_MIN = -24.0
SONOGRAM_DB_MAX = 0.0
GLOBE_FREQ_MIN = 200.0
GLOBE_FREQ_MAX = 20000.0

# Classic Klippel / CEA-2034 8-band 3 dB stepped palette (high → low: 0 dB → -24 dB)
_KLIPPEL_BANDS_TOP_DOWN: tuple[tuple[int, int, int], ...] = (
    (155, 0, 0),  # 0 to -3 dB: deep crimson
    (225, 22, 16),  # -3 to -6 dB: bright red
    (242, 152, 24),  # -6 to -9 dB: amber-orange
    (238, 224, 34),  # -9 to -12 dB: yellow
    (118, 224, 58),  # -12 to -15 dB: lime green
    (92, 198, 242),  # -15 to -18 dB: sky cyan
    (0, 62, 212),  # -18 to -21 dB: royal blue
    (0, 14, 138),  # -21 to -24 dB: deep navy
)


def _build_lut(*, stepped: bool) -> np.ndarray:
    """Build a 256×4 RGBA LUT from -24 dB (index 0) to 0 dB (index 255)."""
    low_to_high = list(reversed(_KLIPPEL_BANDS_TOP_DOWN))
    lut = np.zeros((256, 4), dtype=np.ubyte)
    n_bands = len(low_to_high)
    if stepped:
        for i in range(256):
            band = min(n_bands - 1, int(i * n_bands / 256))
            r, g, b = low_to_high[band]
            lut[i] = (r, g, b, 255)
    else:
        xs = np.linspace(0.0, 1.0, 256)
        stop_x = np.linspace(0.0, 1.0, n_bands)
        for ch in range(3):
            stop_y = [c[ch] for c in low_to_high]
            lut[:, ch] = np.clip(np.round(np.interp(xs, stop_x, stop_y)), 0, 255).astype(np.ubyte)
        lut[:, 3] = 255
    return lut


_STEPPED_LUT = _build_lut(stepped=True)
_SMOOTH_LUT = _build_lut(stepped=False)
_LOG_FREQ_TICKS = [(math.log10(freq), label) for freq, label in MEASURE_FREQUENCY_TICKS]

_GLOBE_RING_FREQS: tuple[tuple[float, str], ...] = (
    (200.0, "200"),
    (320.0, "320"),
    (510.0, "510"),
    (800.0, "800"),
    (1300.0, "1.3k"),
    (2000.0, "2.0k"),
    (3200.0, "3.2k"),
    (5000.0, "5k"),
    (8000.0, "8k"),
    (13000.0, "13k"),
    (20000.0, "20k"),
)


def _draw_contour_colorbar(
    painter: QPainter, rect: QRectF, *, stepped: bool, tokens, scale: float = 1.0
) -> None:
    """Draw a vertical 0 dB → -24 dB contour legend bar."""
    bar_rect = QRectF(rect.left(), rect.top(), 14.0 * scale, rect.height())
    n_bands = len(_KLIPPEL_BANDS_TOP_DOWN)
    if stepped:
        band_h = bar_rect.height() / n_bands
        for idx, (r, g, b) in enumerate(_KLIPPEL_BANDS_TOP_DOWN):
            painter.fillRect(
                QRectF(bar_rect.left(), bar_rect.top() + idx * band_h, bar_rect.width(), band_h),
                QColor(r, g, b),
            )
    else:
        ys = np.linspace(0.0, 1.0, max(2, int(bar_rect.height())))
        for row_idx, frac in enumerate(ys):
            lut_idx = int(np.clip(round((1.0 - frac) * 255.0), 0, 255))
            r, g, b, _ = _SMOOTH_LUT[lut_idx]
            painter.fillRect(
                QRectF(bar_rect.left(), bar_rect.top() + row_idx, bar_rect.width(), 1.2),
                QColor(int(r), int(g), int(b)),
            )

    painter.setPen(QPen(QColor(tokens.border), max(1.0, scale)))
    painter.drawRect(bar_rect)

    font = QFont(tokens.typography.ui_family)
    font.setPixelSize(max(9, int(round(10 * scale))))
    painter.setFont(font)
    painter.setPen(QColor(tokens.plot_fg))
    for db_val in (0, -3, -6, -9, -12, -15, -18, -21, -24):
        frac = (SONOGRAM_DB_MAX - db_val) / (SONOGRAM_DB_MAX - SONOGRAM_DB_MIN)
        y = bar_rect.top() + frac * bar_rect.height()
        label = (
            f"{db_val:+d}"
            if db_val > 0
            else f"{db_val:d} dB"
            if db_val in (0, -24)
            else f"{db_val:d}"
        )
        painter.drawText(
            QRectF(
                bar_rect.right() + 5.0 * scale,
                y - 7.0 * scale,
                42.0 * scale,
                14.0 * scale,
            ),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            label,
        )


class _ColorbarWidget(QWidget):
    """Compact vertical dB legend strip for the directivity sonogram."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stepped = True
        self.setFixedWidth(58)

    def set_stepped(self, stepped: bool) -> None:
        self._stepped = bool(stepped)
        self.update()

    def paintEvent(self, _event) -> None:
        app = QApplication.instance()
        tokens = mode_tokens(app.property("fastgraphVisualMode") if app is not None else "dark")
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor(tokens.plot_bg))
            top = 28.0
            h = max(40.0, float(self.height()) - 66.0)
            _draw_contour_colorbar(
                painter, QRectF(8.0, top, 48.0, h), stepped=self._stepped, tokens=tokens
            )
        finally:
            painter.end()


class PolarGlobeWidget(QWidget):
    """Klippel / Erin's Audio Corner style combined radial + contour polar globe.

    0° sits at the bottom (6 o'clock), +90° right, -90° left, ±180° at top.
    Radius maps log10(frequency) from 200 Hz (center) to 20 kHz (outer ring).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._grid: DirectivityGrid | None = None
        self._stepped = True
        self._cached_image: QImage | None = None
        self._cached_key: tuple[int, bool] | None = None
        self._cached_rgba: np.ndarray | None = None
        self.setMinimumSize(320, 280)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def apply_theme(self, theme: str, _brand_mode: bool = False) -> None:
        self._theme = theme
        self.update()

    def set_stepped(self, stepped: bool) -> None:
        stepped = bool(stepped)
        if stepped != self._stepped:
            self._stepped = stepped
            self._cached_image = None
            self._cached_key = None
            self.update()

    def set_grid(self, grid: DirectivityGrid) -> None:
        self._grid = grid
        self._cached_image = None
        self._cached_key = None
        self.update()

    def _render_globe_image(self, size_px: int) -> QImage | None:
        grid = self._grid
        if grid is None or grid.mag_db.size == 0 or not np.any(grid.measured_mask):
            return None

        key = (size_px, self._stepped)
        if self._cached_image is not None and self._cached_key == key:
            return self._cached_image

        # Build polar pixel coordinate grid (x right, y down)
        lin = np.linspace(-1.0, 1.0, size_px, dtype=np.float32)
        xx, yy = np.meshgrid(lin, lin)
        rr = np.sqrt(xx * xx + yy * yy)
        inside = rr <= 1.0

        # 0° at bottom (x=0, y=+1), +90° right (x=+1, y=0), ±180° top (x=0, y=-1)
        angle_deg = np.degrees(np.arctan2(xx, yy))  # in [-180, +180]
        log_min = math.log10(GLOBE_FREQ_MIN)
        log_max = math.log10(GLOBE_FREQ_MAX)
        log_freq = log_min + rr * (log_max - log_min)

        measured_idx = np.where(grid.measured_mask)[0]
        meas_angles = grid.angles_deg[measured_idx].astype(np.float64)
        meas_data = grid.mag_db[measured_idx]  # (n_meas, n_freqs)
        src_log_f = np.log10(grid.freqs.astype(np.float64))

        # Resample measured rows onto the globe's radial log-freq bins
        n_r = 256
        r_log_f = np.linspace(log_min, log_max, n_r)
        r_matrix = np.empty((meas_angles.size, n_r), dtype=np.float64)
        for i in range(meas_angles.size):
            row = meas_data[i]
            valid = np.isfinite(row)
            if np.count_nonzero(valid) >= 2:
                r_matrix[i] = np.interp(r_log_f, src_log_f[valid], row[valid])
            else:
                r_matrix[i] = np.nan

        # Sort angles and compute angular step for gap masking on partial scans
        order = np.argsort(meas_angles)
        meas_angles = meas_angles[order]
        r_matrix = r_matrix[order]
        all_angles = grid.angles_deg.astype(np.float64)
        step_deg = float(np.median(np.diff(all_angles))) if all_angles.size > 1 else 30.0
        max_gap = step_deg * 1.15

        # Map each pixel to radial index & angularly interpolate across adjacent measured angles
        r_idx = np.clip(
            np.round((log_freq - log_min) / (log_max - log_min) * (n_r - 1)), 0, n_r - 1
        ).astype(np.int32)
        flat_ang = angle_deg[inside].astype(np.float64)
        flat_r = r_idx[inside]

        # Circular interpolation across [-180, +180]
        ext_angles = np.concatenate(
            [meas_angles[-1:] - 360.0, meas_angles, meas_angles[:1] + 360.0]
        )
        ext_data = np.vstack([r_matrix[-1:], r_matrix, r_matrix[:1]])

        hi = np.searchsorted(ext_angles, flat_ang, side="right")
        lo = hi - 1
        a_lo = ext_angles[lo]
        a_hi = ext_angles[hi]
        gap = a_hi - a_lo
        weight = np.where(gap > 1e-6, (flat_ang - a_lo) / gap, 0.0)

        v_lo = ext_data[lo, flat_r]
        v_hi = ext_data[hi, flat_r]
        interp_val = (1.0 - weight) * v_lo + weight * v_hi

        # Fill isolated measured wedges within ±step/2; keep large unmeasured gaps transparent
        near_lo = (flat_ang - a_lo) <= step_deg * 0.55
        near_hi = (a_hi - flat_ang) <= step_deg * 0.55
        gap_ok = gap <= max_gap
        valid_px = np.isfinite(interp_val) & (gap_ok | near_lo | near_hi)
        # For large gaps, snap to the nearest measured edge instead of stretching across empty arc
        wide_lo = (~gap_ok) & near_lo & np.isfinite(v_lo)
        wide_hi = (~gap_ok) & near_hi & np.isfinite(v_hi)
        interp_val = np.where(wide_lo, v_lo, np.where(wide_hi, v_hi, interp_val))

        rgba = np.zeros((size_px, size_px, 4), dtype=np.ubyte)
        lut = _STEPPED_LUT if self._stepped else _SMOOTH_LUT
        norm = np.clip(
            (interp_val - SONOGRAM_DB_MIN) / (SONOGRAM_DB_MAX - SONOGRAM_DB_MIN), 0.0, 1.0
        )
        lut_idx = np.nan_to_num(norm * 255.0, nan=0.0).astype(np.int64)
        px_rgba = lut[lut_idx]
        px_rgba[~valid_px, 3] = 0
        rgba[inside] = px_rgba

        self._cached_rgba = np.ascontiguousarray(rgba)
        image = QImage(
            self._cached_rgba.data,
            size_px,
            size_px,
            size_px * 4,
            QImage.Format.Format_RGBA8888,
        )
        self._cached_image = image
        self._cached_key = key
        return image

    def render_export_image(self, width: int = 1400, height: int = 1200) -> QImage:
        """Render a tightly-framed, high-resolution Polar Globe image for PNG export."""
        image = QImage(int(width), int(height), QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        try:
            self._paint_globe(painter, float(width), float(height), scale=1.7)
        finally:
            painter.end()
        return image

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            self._paint_globe(painter, float(self.width()), float(self.height()), scale=1.0)
        finally:
            painter.end()

    def _paint_globe(self, painter: QPainter, w: float, h: float, *, scale: float = 1.0) -> None:
        app = QApplication.instance()
        tokens = mode_tokens(app.property("fastgraphVisualMode") if app is not None else "dark")
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(QRectF(0.0, 0.0, w, h), QColor(tokens.plot_bg))

        bar_area_w = 78.0 * scale
        pad_x = 38.0 * scale
        pad_top = 50.0 * scale
        pad_bottom = 36.0 * scale
        diameter = max(120.0, min(w - bar_area_w - 2.0 * pad_x, h - pad_top - pad_bottom))
        radius = diameter / 2.0
        total_w = diameter + 2.0 * pad_x + bar_area_w
        left_x = max(0.0, (w - total_w) / 2.0)
        center = QPointF(left_x + pad_x + radius, pad_top + (h - pad_top - pad_bottom) / 2.0)
        globe_rect = QRectF(center.x() - radius, center.y() - radius, diameter, diameter)

        self._draw_title(painter, w, tokens, scale=scale)
        img = self._render_globe_image(max(240, min(1024, int(round(diameter)))))
        if img is not None:
            painter.drawImage(globe_rect, img)
        self._draw_globe_grid(painter, center, radius, tokens, scale=scale)
        bar_left = center.x() + radius + 34.0 * scale
        self._draw_colorbar(painter, bar_left, center.y(), diameter, tokens, scale=scale)

    def _draw_title(self, painter: QPainter, w: float, tokens, *, scale: float = 1.0) -> None:
        title_font = QFont(tokens.typography.ui_family)
        title_font.setPixelSize(max(11, int(round(12 * scale))))
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(tokens.text))
        plane = (self._grid.plane if self._grid is not None else "horizontal").capitalize()
        if self._grid is not None and self._grid.normalized:
            title = f"{plane} Polar Directivity Globe (Normalized to 0°, 200 Hz – 20 kHz)"
        else:
            title = f"{plane} Polar Directivity Globe (Relative SPL, 200 Hz – 20 kHz)"
        painter.drawText(
            QRectF(14.0 * scale, 6.0 * scale, w - 28.0 * scale, 22.0 * scale),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title,
        )

    def _draw_globe_grid(
        self, painter: QPainter, center: QPointF, radius: float, tokens, *, scale: float = 1.0
    ) -> None:
        log_min = math.log10(GLOBE_FREQ_MIN)
        log_max = math.log10(GLOBE_FREQ_MAX)
        ring_pen = QPen(QColor(180, 180, 180, 115), 0.9 * scale)
        spoke_pen = QPen(QColor(180, 180, 180, 90), 0.8 * scale)

        # Radial spokes every 10°
        painter.setPen(spoke_pen)
        for deg in range(-170, 181, 10):
            rad = math.radians(deg)
            outer = QPointF(
                center.x() + radius * math.sin(rad),
                center.y() + radius * math.cos(rad),
            )
            painter.drawLine(center, outer)

        # Concentric log-frequency rings
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for freq, _label in _GLOBE_RING_FREQS:
            frac = (math.log10(freq) - log_min) / (log_max - log_min)
            r = radius * frac
            painter.setPen(
                QPen(QColor(tokens.border), 1.3 * scale) if freq == 20000.0 else ring_pen
            )
            if r > 0.5:
                painter.drawEllipse(center, r, r)

        # Optional gate cutoff ring when > 200 Hz
        if self._grid is not None and self._grid.gate_cutoff_hz is not None:
            hz = self._grid.gate_cutoff_hz
            if GLOBE_FREQ_MIN < hz < GLOBE_FREQ_MAX:
                frac = (math.log10(hz) - log_min) / (log_max - log_min)
                r = radius * frac
                gate_pen = QPen(QColor(tokens.warning), 1.5 * scale, Qt.PenStyle.DashLine)
                painter.setPen(gate_pen)
                painter.drawEllipse(center, r, r)

        # Frequency labels along the -130° upper-left diagonal
        label_font = QFont(tokens.typography.ui_family)
        label_font.setPixelSize(max(9, int(round(9 * scale))))
        painter.setFont(label_font)
        diag_rad = math.radians(-130.0)
        for freq, label in _GLOBE_RING_FREQS:
            frac = (math.log10(freq) - log_min) / (log_max - log_min)
            r = radius * frac
            pt = QPointF(center.x() + r * math.sin(diag_rad), center.y() + r * math.cos(diag_rad))
            painter.setPen(QColor(tokens.text))
            painter.drawText(
                QRectF(pt.x() - 16.0 * scale, pt.y() - 7.0 * scale, 32.0 * scale, 14.0 * scale),
                Qt.AlignmentFlag.AlignCenter,
                label,
            )

        # Outer degree labels (0° bottom, ±180° top)
        deg_font = QFont(tokens.typography.ui_family)
        deg_font.setPixelSize(max(9, int(round(9 * scale))))
        painter.setFont(deg_font)
        painter.setPen(QColor(tokens.plot_fg))
        step_label = 10 if radius >= 180.0 else 20
        for deg in range(-170, 181, step_label):
            if deg == 180:
                text = "±180°"
            elif deg == 0:
                text = "0°"
            else:
                text = f"{deg:+d}°" if deg > 0 else f"{deg:d}°"
            rad = math.radians(deg)
            pt = QPointF(
                center.x() + (radius + 19.0 * scale) * math.sin(rad),
                center.y() + (radius + 19.0 * scale) * math.cos(rad),
            )
            painter.drawText(
                QRectF(pt.x() - 22.0 * scale, pt.y() - 7.0 * scale, 44.0 * scale, 14.0 * scale),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )

    def _draw_colorbar(
        self,
        painter: QPainter,
        bar_left: float,
        center_y: float,
        diameter: float,
        tokens,
        *,
        scale: float = 1.0,
    ) -> None:
        bar_h = max(80.0 * scale, min(diameter * 0.72, 340.0 * scale))
        top = center_y - bar_h / 2.0
        _draw_contour_colorbar(
            painter,
            QRectF(bar_left, top, 52.0 * scale, bar_h),
            stepped=self._stepped,
            tokens=tokens,
            scale=scale,
        )


class DirectivitySonogramWidget(QWidget):
    """Frequency × Angle directivity contour/heatmap with gate cutoff indicator."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._stepped = True
        self._last_grid: DirectivityGrid | None = None
        self._current_title = "Directivity Contour (dB)"
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._plot = _NoWheelPlotWidget(title=self._current_title)
        self._plot.setMinimumHeight(220)
        self._plot.setMouseEnabled(x=False, y=False)
        self._plot.hideButtons()
        self._plot.getAxis("bottom").setTicks([_LOG_FREQ_TICKS])
        self._plot.getAxis("bottom").setLabel("Frequency (Hz)")
        self._plot.getAxis("left").setTicks(
            [
                [
                    (deg, f"{deg:+d}°" if deg not in (0, 180, -180) else f"{deg}°")
                    for deg in (-180, -135, -90, -45, 0, 45, 90, 135, 180)
                ]
            ]
        )
        self._plot.getAxis("left").setLabel("Angle")
        self._plot.setXRange(math.log10(20.0), math.log10(20000.0), padding=0)
        self._plot.setYRange(-185.0, 185.0, padding=0)
        self._plot.showGrid(x=True, y=True, alpha=0.14)

        self._image = pg.ImageItem(axisOrder="col-major")
        self._plot.addItem(self._image)

        self._zero_line = pg.InfiniteLine(
            pos=0.0,
            angle=0,
            pen=pg.mkPen(color=(160, 160, 160, 120), style=Qt.PenStyle.DashLine, width=1.0),
        )
        self._plot.addItem(self._zero_line)

        self._gate_line = pg.InfiniteLine(
            pos=math.log10(200.0),
            angle=90,
            pen=pg.mkPen(color=(232, 186, 68, 220), style=Qt.PenStyle.DashLine, width=1.5),
        )
        self._gate_line.setVisible(False)
        self._plot.addItem(self._gate_line)

        self._gate_label = pg.TextItem(text="", anchor=(0.0, 1.0))
        self._gate_label.setVisible(False)
        self._plot.addItem(self._gate_label)

        self._colorbar = _ColorbarWidget()
        layout.addWidget(self._plot, 1)
        layout.addWidget(self._colorbar, 0)
        self.apply_theme("dark")

    def apply_theme(self, theme: str, _brand_mode: bool = False) -> None:
        self._theme = theme
        tokens = mode_tokens(theme)
        self._plot.setBackground(tokens.plot_bg)
        for axis_name in ("left", "bottom"):
            axis = self._plot.getAxis(axis_name)
            axis.setPen(pg.mkPen(tokens.plot_fg))
            axis.setTextPen(pg.mkPen(tokens.plot_fg))
        self._plot.getPlotItem().setTitle(self._current_title, color=tokens.text)
        self._gate_line.setPen(
            pg.mkPen(color=tokens.warning, style=Qt.PenStyle.DashLine, width=1.5)
        )
        self._gate_label.setColor(QColor(tokens.warning))
        self._colorbar.update()

    def set_stepped(self, stepped: bool) -> None:
        self._stepped = bool(stepped)
        self._colorbar.set_stepped(self._stepped)
        if self._last_grid is not None:
            self.set_grid(self._last_grid)

    def set_grid(self, grid: DirectivityGrid) -> None:
        self._last_grid = grid
        tokens = mode_tokens(self._theme)
        plane = grid.plane.capitalize()
        self._current_title = (
            f"{plane} Directivity Contour (Normalized to 0°, dB)"
            if grid.normalized
            else f"{plane} Directivity Contour (Relative SPL, dB)"
        )
        self._plot.getPlotItem().setTitle(self._current_title, color=tokens.text)
        if grid.mag_db.size == 0 or grid.angles_deg.size == 0 or grid.freqs.size == 0:
            self._image.clear()
            return

        lut = _STEPPED_LUT if self._stepped else _SMOOTH_LUT
        data = grid.mag_db
        norm = np.clip((data - SONOGRAM_DB_MIN) / (SONOGRAM_DB_MAX - SONOGRAM_DB_MIN), 0.0, 1.0)
        indices = np.nan_to_num(norm * 255.0, nan=0.0).astype(np.int64)
        rgba = lut[indices].copy()
        rgba[~np.isfinite(data), 3] = 0
        self._image.setImage(rgba.transpose(1, 0, 2), autoLevels=False, levels=(0, 255))

        x0 = float(np.log10(grid.freqs[0]))
        x1 = float(np.log10(grid.freqs[-1]))
        y0 = float(grid.angles_deg[0])
        y1 = float(grid.angles_deg[-1])
        step_y = float(np.median(np.diff(grid.angles_deg))) if grid.angles_deg.size > 1 else 30.0
        self._image.setRect(QRectF(x0, y0 - step_y / 2.0, x1 - x0, (y1 - y0) + step_y))

        if grid.gate_cutoff_hz is not None and 20.0 <= grid.gate_cutoff_hz <= 20000.0:
            gx = math.log10(grid.gate_cutoff_hz)
            self._gate_line.setPos(gx)
            self._gate_line.setVisible(True)
            self._gate_label.setText(f"Gate {grid.gate_cutoff_hz:.0f} Hz")
            self._gate_label.setPos(gx, 178.0)
            self._gate_label.setVisible(True)
        else:
            self._gate_line.setVisible(False)
            self._gate_label.setVisible(False)


class PolarAnglePreviewWidget(QWidget):
    """Side-by-side FR and IR preview strip for the currently selected polar angle."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self.setMinimumHeight(140)
        self.setMaximumHeight(185)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        layout.addWidget(splitter, 1)

        self._fr_plot = _NoWheelPlotWidget(title="Selected Angle FR")
        self._fr_plot.getAxis("bottom").setTicks([_LOG_FREQ_TICKS])
        self._fr_plot.getAxis("bottom").setLabel("Frequency (Hz)")
        self._fr_plot.getAxis("left").setLabel("dB")
        self._fr_plot.setXRange(math.log10(20.0), math.log10(20000.0), padding=0)
        self._fr_plot.showGrid(x=True, y=True, alpha=0.14)
        self._fr_gate_line = pg.InfiniteLine(
            pos=math.log10(200.0),
            angle=90,
            pen=pg.mkPen(color=(217, 155, 56), style=Qt.PenStyle.DashLine, width=1.2),
        )
        self._fr_gate_line.setVisible(False)
        self._fr_plot.addItem(self._fr_gate_line)

        self._ir_plot = _NoWheelPlotWidget(title="Impulse Response (dB)")
        self._ir_plot.getAxis("bottom").setLabel("Time (ms)")
        self._ir_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self._ir_plot.getAxis("left").setLabel("dB")
        self._ir_plot.setXRange(-4.0, 20.0, padding=0)
        self._ir_plot.setYRange(-60.0, 3.0, padding=0)
        self._ir_plot.showGrid(x=True, y=True, alpha=0.14)
        self._ir_gate_region = pg.LinearRegionItem(
            values=(-1.0, 5.0),
            movable=False,
            brush=(26, 130, 95, 36),
            pen=pg.mkPen(color=(26, 130, 95, 180), width=1.0),
        )
        self._ir_gate_region.setVisible(False)
        self._ir_plot.addItem(self._ir_gate_region)

        splitter.addWidget(self._fr_plot)
        splitter.addWidget(self._ir_plot)
        splitter.setSizes([640, 420])

        self._fr_items: list[pg.PlotDataItem] = []
        self._ir_curve: pg.PlotDataItem | None = None
        self.apply_theme("dark")

    def apply_theme(self, theme: str, _brand_mode: bool = False) -> None:
        self._theme = theme
        tokens = mode_tokens(theme)
        for plot in (self._fr_plot, self._ir_plot):
            plot.setBackground(tokens.plot_bg)
            for axis_name in ("left", "bottom"):
                axis = plot.getAxis(axis_name)
                axis.setPen(pg.mkPen(tokens.plot_fg))
                axis.setTextPen(pg.mkPen(tokens.plot_fg))
            plot.getPlotItem().titleLabel.setAttr("color", tokens.muted)
        self._fr_gate_line.setPen(
            pg.mkPen(color=tokens.warning, style=Qt.PenStyle.DashLine, width=1.2)
        )

    def update_preview(
        self,
        *,
        angle_deg: int,
        avg_curve: tuple[np.ndarray, np.ndarray] | None,
        pending_curve: tuple[np.ndarray, np.ndarray] | None,
        deconv,
        gate: TimeGate,
        gate_cutoff_hz: float | None,
    ) -> None:
        tokens = mode_tokens(self._theme)
        for item in self._fr_items:
            self._fr_plot.removeItem(item)
        self._fr_items.clear()
        if self._ir_curve is not None:
            self._ir_plot.removeItem(self._ir_curve)
            self._ir_curve = None

        status = " (Pending Review)" if pending_curve is not None else ""
        self._fr_plot.getPlotItem().setTitle(
            f"Angle {angle_deg:+d}° FR{status}", color=tokens.muted
        )

        if avg_curve is not None:
            f, m = avg_curve
            mask = np.isfinite(f) & (f > 0) & np.isfinite(m)
            if np.any(mask):
                self._fr_items.append(
                    self._fr_plot.plot(
                        np.log10(f[mask]),
                        m[mask],
                        pen=pg.mkPen(color=tokens.accent, width=2.0),
                        antialias=True,
                    )
                )
        if pending_curve is not None:
            f, m = pending_curve
            mask = np.isfinite(f) & (f > 0) & np.isfinite(m)
            if np.any(mask):
                self._fr_items.append(
                    self._fr_plot.plot(
                        np.log10(f[mask]),
                        m[mask],
                        pen=pg.mkPen(color=tokens.warning, width=1.8, style=Qt.PenStyle.DashLine),
                        antialias=True,
                    )
                )

        if gate_cutoff_hz is not None and 20.0 <= gate_cutoff_hz <= 20000.0:
            self._fr_gate_line.setPos(math.log10(gate_cutoff_hz))
            self._fr_gate_line.setVisible(True)
        else:
            self._fr_gate_line.setVisible(False)

        if deconv is not None:
            time_ms, _linear, db_vals = impulse_response_view_data(
                deconv, pre_ms=4.0, post_ms=max(20.0, gate.post_ms + 8.0)
            )
            self._ir_curve = self._ir_plot.plot(
                time_ms,
                db_vals,
                pen=pg.mkPen(color=tokens.text, width=1.2),
                antialias=True,
            )
            self._ir_plot.setXRange(-4.0, max(20.0, gate.post_ms + 8.0), padding=0)
            if gate.enabled:
                self._ir_gate_region.setRegion((-gate.pre_ms, gate.post_ms))
                self._ir_gate_region.setVisible(True)
            else:
                self._ir_gate_region.setVisible(False)
        else:
            self._ir_gate_region.setVisible(False)
