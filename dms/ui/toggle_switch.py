from PyQt6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    Qt,
    pyqtProperty,
)
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QCheckBox

from dms.style_tokens import mode_tokens
from dms.theme_colors import mix_colors


class ToggleSwitch(QCheckBox):
    _TRACK_WIDTH = 36
    _TRACK_HEIGHT = 20
    _HORIZONTAL_MARGIN = 4
    _TEXT_GAP = 8

    def __init__(self, label: str = "", parent=None) -> None:
        super().__init__(label, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(26)
        self._offset = 0.0

        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.toggled.connect(self._animate_to_state)
        self._offset = 1.0 if self.isChecked() else 0.0

    def sizeHint(self):
        hint = super().sizeHint()
        text_width = self.fontMetrics().horizontalAdvance(self.text()) if self.text() else 0
        painted_width = (
            self._HORIZONTAL_MARGIN
            + self._TRACK_WIDTH
            + (self._TEXT_GAP + text_width if text_width else 0)
            + self._HORIZONTAL_MARGIN
        )
        hint.setWidth(max(painted_width, hint.width()))
        hint.setHeight(max(26, hint.height()))
        return hint

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos) -> bool:
        """Treat the full custom-painted control as clickable."""
        return self.rect().contains(pos)

    def checkStateSet(self) -> None:
        super().checkStateSet()
        if self.signalsBlocked():
            self._anim.stop()
            self._offset = 1.0 if self.isChecked() else 0.0
            self.update()

    def _animate_to_state(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value: float) -> None:
        self._offset = max(0.0, min(1.0, float(value)))
        self.update()

    offset = pyqtProperty(float, get_offset, set_offset)

    def paintEvent(self, event) -> None:
        app = QApplication.instance()
        mode = app.property("fastgraphVisualMode") if app is not None else "light"
        tokens = mode_tokens(mode)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        track_w = self._TRACK_WIDTH
        track_h = self._TRACK_HEIGHT
        margin = self._HORIZONTAL_MARGIN
        text_gap = self._TEXT_GAP
        y = (self.height() - track_h) / 2.0

        track_rect = QRectF(margin, y, track_w, track_h)

        off_color = QColor(tokens.alternate)
        on_color = QColor(tokens.accent)
        if not self.isEnabled():
            on_color = mix_colors(off_color, on_color, 0.35)

        bg = mix_colors(off_color, on_color, self._offset)
        border = mix_colors(QColor(tokens.border), on_color, self._offset)

        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(track_rect, track_h / 2.0, track_h / 2.0)

        knob_d = 14
        knob_min_x = margin + 3.0
        knob_max_x = margin + track_w - knob_d - 3.0
        knob_x = knob_min_x + (knob_max_x - knob_min_x) * self._offset
        knob_y = y + (track_h - knob_d) / 2.0

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF") if self.isEnabled() else QColor(tokens.disabled))
        p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))

        if self.text():
            text_rect = QRectF(
                margin + track_w + text_gap,
                0,
                self.width() - (margin + track_w + text_gap),
                self.height(),
            )
            p.setPen(QColor(tokens.text if self.isEnabled() else tokens.disabled))
            p.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                self.text(),
            )

        p.end()
