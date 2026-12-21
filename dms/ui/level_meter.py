from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation, pyqtSlot
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from dms.style_tokens import ThemeTokens, mode_tokens
from dms.theme_colors import mix_colors


class LevelMeterWidget(QWidget):
    """A crisp token-based RMS level meter."""

    _FLOOR = -60.0
    _CLIP = 0.0
    _ACCENT_BLEND_DB = -24.0
    _WARNING_BLEND_DB = -9.0
    _DANGER_BLEND_DB = -0.5
    _RISE_MS = 140
    _FALL_MS = 420

    def __init__(
        self,
        parent=None,
        orientation: Qt.Orientation = Qt.Orientation.Vertical,
    ) -> None:
        super().__init__(parent)
        self._orientation = orientation
        self._level_db = self._FLOOR
        self._display_db = self._FLOOR
        self._level_animation = QVariantAnimation(self)
        self._level_animation.valueChanged.connect(self._set_display_level)
        self.setAccessibleName("Input level")
        if self._orientation == Qt.Orientation.Horizontal:
            self.setMinimumSize(140, 20)
            self.setMaximumHeight(24)
        else:
            self.setMinimumSize(20, 120)
            self.setMaximumWidth(26)

    def _tokens(self) -> ThemeTokens:
        app = QApplication.instance()
        mode = app.property("fastgraphVisualMode") if app is not None else "light"
        return mode_tokens(mode)

    def _control_paint_path(self) -> str:
        return "modern"

    @classmethod
    def _fraction(cls, db: float) -> float:
        return max(0.0, min(1.0, (float(db) - cls._FLOOR) / (cls._CLIP - cls._FLOOR)))

    @classmethod
    def _smoothstep(cls, edge0: float, edge1: float, value: float) -> float:
        if edge1 == edge0:
            return 1.0 if value >= edge1 else 0.0
        amount = max(0.0, min(1.0, (value - edge0) / (edge1 - edge0)))
        return amount * amount * (3.0 - 2.0 * amount)

    @classmethod
    def _glow_color(cls, tokens: ThemeTokens, db: float) -> QColor:
        accent = QColor(tokens.accent)
        warning = QColor(tokens.warning)
        danger = QColor(tokens.danger)
        if db <= cls._ACCENT_BLEND_DB:
            return accent
        if db < cls._WARNING_BLEND_DB:
            amount = cls._smoothstep(cls._ACCENT_BLEND_DB, cls._WARNING_BLEND_DB, db)
            return mix_colors(accent, warning, amount)
        amount = cls._smoothstep(cls._WARNING_BLEND_DB, cls._DANGER_BLEND_DB, db)
        return mix_colors(warning, danger, amount)

    @pyqtSlot(float)
    def set_level(self, db: float) -> None:
        target = max(self._FLOOR, min(self._CLIP, float(db)))
        self._level_db = target
        self._level_animation.stop()
        rising = target > self._display_db
        self._level_animation.setDuration(self._RISE_MS if rising else self._FALL_MS)
        self._level_animation.setEasingCurve(
            QEasingCurve.Type.OutCubic if rising else QEasingCurve.Type.OutQuart
        )
        self._level_animation.setStartValue(self._display_db)
        self._level_animation.setEndValue(target)
        self._level_animation.start()
        self.setToolTip(f"Input level: {self._level_db:.1f} dBFS")

    def _set_display_level(self, value: object) -> None:
        self._display_db = max(self._FLOOR, min(self._CLIP, float(value)))
        self.update()

    def paintEvent(self, event) -> None:
        tokens = self._tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = 4.0

        painter.setBrush(QColor(tokens.raised))
        painter.setPen(QPen(QColor(tokens.border), 1.0))
        painter.drawRoundedRect(outer, radius, radius)

        track = outer.adjusted(2.0, 2.0, -2.0, -2.0)
        frac = self._fraction(self._display_db)
        if frac > 0.002:
            fill_color = self._glow_color(tokens, self._display_db)
            if self._orientation == Qt.Orientation.Horizontal:
                fill_rect = QRectF(track.left(), track.top(), track.width() * frac, track.height())
            else:
                h = track.height() * frac
                fill_rect = QRectF(track.left(), track.bottom() - h, track.width(), h)
            clip_path = QPainterPath()
            clip_path.addRoundedRect(track, 2.5, 2.5)
            painter.save()
            painter.setClipPath(clip_path)
            painter.fillRect(fill_rect, fill_color)
            painter.restore()

        # Subtle dBFS scale ticks (-48, -36, -24, -12, -6 dB)
        tick_color = QColor(tokens.muted)
        tick_color.setAlpha(90)
        painter.setPen(QPen(tick_color, 1.0))
        for db in (-48.0, -36.0, -24.0, -12.0, -6.0):
            f = self._fraction(db)
            if self._orientation == Qt.Orientation.Horizontal:
                x = track.left() + track.width() * f
                painter.drawLine(int(x), int(track.bottom() - 3), int(x), int(track.bottom()))
            else:
                y = track.bottom() - track.height() * f
                painter.drawLine(int(track.right() - 3), int(y), int(track.right()), int(y))

        painter.end()
