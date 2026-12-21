"""Theme-aware precision button used by FastGraph user actions."""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QEvent, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QPushButton,
    QStyle,
    QStyleOptionButton,
)

from dms.style_tokens import ThemeTokens, mode_tokens
from dms.theme_colors import mix_colors

_OBJECT_ROLES = {
    "btn_keep": "positive",
    "btn_upload": "positive",
    "btn_update": "positive",
    "btn_fail": "danger",
    "btn_danger": "danger",
    "btn_feedback": "ghost",
    "btn_start": "primary",
    "btn_cancel": "warning",
}


class ModernButton(QPushButton):
    """A crisp, flat-precision QPushButton with smooth hover and press transitions."""

    VALID_ROLES = {
        "default",
        "primary",
        "positive",
        "warning",
        "danger",
        "ghost",
        "compact",
        "swatch",
    }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover_progress = 0.0
        self._press_progress = 0.0

        self._hover_animation = QVariantAnimation(self)
        self._hover_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_animation.valueChanged.connect(self._set_hover_progress)

        self._press_animation = QVariantAnimation(self)
        self._press_animation.setDuration(80)
        self._press_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._press_animation.valueChanged.connect(self._set_press_progress)

        self.pressed.connect(self._begin_press)
        self.released.connect(self._release_press)
        self._sync_visual_state()

    def setRole(self, role: str) -> None:
        normalized = str(role or "default").strip().lower()
        if normalized not in self.VALID_ROLES:
            raise ValueError(f"Unknown button role: {role}")
        self.setProperty("buttonRole", normalized)
        self._sync_visual_state()

    def role(self) -> str:
        explicit = str(self.property("buttonRole") or "").strip().lower()
        if explicit in self.VALID_ROLES:
            return explicit
        if self.objectName() in _OBJECT_ROLES:
            return _OBJECT_ROLES[self.objectName()]
        if not self.text().strip() and self.styleSheet():
            return "swatch"
        label = self.text().strip().lower()
        if any(word in label for word in ("remove", "delete", "clear all", "fail / redo")):
            return "danger"
        if label.startswith("cancel"):
            return "warning"
        if label.startswith(("keep", "accept", "save", "upload", "update")):
            return "positive"
        if label.startswith(("run", "measure", "capture")):
            return "primary"
        return "default"

    def hoverProgress(self) -> float:
        return self._hover_progress

    def pressProgress(self) -> float:
        return self._press_progress

    def _tokens(self) -> ThemeTokens:
        app = QApplication.instance()
        mode = app.property("fastgraphVisualMode") if app is not None else "light"
        return mode_tokens(mode)

    def _accent(self, tokens: ThemeTokens) -> QColor:
        role = self.role()
        if role == "danger":
            return QColor(tokens.danger)
        if role == "positive":
            return QColor(tokens.positive)
        if role == "warning":
            return QColor(tokens.warning)
        return QColor(tokens.accent)

    def _uses_stylesheet_only(self) -> bool:
        return bool(
            self.property("measureSegment")
            or self.property("navSegment")
            or self.property("navUtility")
            or self.role() == "swatch"
        )

    def _set_hover_progress(self, value: object) -> None:
        self._hover_progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _set_press_progress(self, value: object) -> None:
        self._press_progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _animate_hover(self, target: float) -> None:
        tokens = self._tokens()
        duration = (
            tokens.motion.hover_in_ms
            if target > self._hover_progress
            else tokens.motion.hover_out_ms
        )
        self._hover_animation.stop()
        if duration <= 0 or not self.isEnabled():
            self._set_hover_progress(target if self.isEnabled() else 0.0)
            return
        self._hover_animation.setDuration(duration)
        self._hover_animation.setStartValue(self._hover_progress)
        self._hover_animation.setEndValue(target)
        self._hover_animation.start()

    def _begin_press(self) -> None:
        if not self.isEnabled():
            return
        self._press_animation.stop()
        self._press_animation.setStartValue(self._press_progress)
        self._press_animation.setEndValue(1.0)
        self._press_animation.start()

    def _release_press(self) -> None:
        self._press_animation.stop()
        self._press_animation.setStartValue(self._press_progress)
        self._press_animation.setEndValue(0.0)
        self._press_animation.start()

    def _sync_visual_state(self) -> None:
        if not self.isEnabled():
            self._hover_animation.stop()
            self._press_animation.stop()
            self._hover_progress = 0.0
            self._press_progress = 0.0
        self.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        if self.isEnabled():
            self._animate_hover(1.0)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._animate_hover(0.0)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in {
            QEvent.Type.EnabledChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.StyleChange,
        }:
            self._sync_visual_state()

    def _colors_for_state(self, tokens: ThemeTokens) -> tuple[QColor, QColor, QColor]:
        """Return (fill, border, text) colors for the current role and interaction state."""
        if not self.isEnabled():
            return QColor(tokens.alternate), QColor(tokens.border), QColor(tokens.disabled)

        role = self.role()
        light = tokens.name == "light"
        base_panel = QColor(tokens.panel)
        hover = self._hover_progress
        press = self._press_progress

        if role == "primary":
            accent = QColor(tokens.accent)
            shift_target = QColor("#000000")
            fill = mix_colors(accent, shift_target, 0.12 * hover + 0.18 * press)
            border = fill
            luminance = 0.2126 * fill.redF() + 0.7152 * fill.greenF() + 0.0722 * fill.blueF()
            text = QColor("#141414" if luminance > 0.42 else "#FFFFFF")
            return fill, border, text

        if role in {"positive", "danger", "warning"}:
            semantic = QColor(getattr(tokens, role))
            rest_mix = 0.11 if light else 0.18
            hover_mix = 0.18 if light else 0.27
            press_mix = 0.24 if light else 0.34
            fill = mix_colors(
                base_panel,
                semantic,
                rest_mix + (hover_mix - rest_mix) * hover + (press_mix - hover_mix) * press,
            )
            border = mix_colors(QColor(tokens.border), semantic, 0.45 + 0.25 * hover)
            text = semantic
            return fill, border, text

        if role == "ghost":
            fill = QColor(tokens.control_hover)
            fill.setAlpha(round(255 * max(hover * 0.85, press)))
            border = QColor(tokens.border)
            border.setAlpha(round(255 * max(hover * 0.8, press)))
            text = QColor(tokens.text if hover > 0.2 else tokens.muted)
            return fill, border, text

        # default / compact
        rest = QColor(tokens.control)
        hov = QColor(tokens.control_hover)
        fill = mix_colors(rest, hov, hover)
        if press > 0.0:
            fill = mix_colors(fill, QColor(tokens.alternate), press * 0.7)
        border = mix_colors(QColor(tokens.border), QColor(tokens.muted), hover * 0.45)
        text = QColor(tokens.text)
        return fill, border, text

    def paintEvent(self, event) -> None:
        if self._uses_stylesheet_only():
            super().paintEvent(event)
            return

        tokens = self._tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = float(tokens.geometry.radius_button)
        fill, border, text_color = self._colors_for_state(tokens)

        painter.setBrush(fill)
        if self.hasFocus() and self.isEnabled():
            painter.setPen(QPen(QColor(tokens.focus), 1.5))
        else:
            painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(rect, radius, radius)

        option = QStyleOptionButton()
        option.initFrom(self)
        option.text = self.text()
        option.icon = self.icon()
        option.iconSize = self.iconSize()
        option.rect = self.rect().adjusted(6, 0, -6, 0)
        option.palette = QPalette(option.palette)
        option.palette.setColor(QPalette.ColorRole.ButtonText, text_color)
        self.style().drawControl(
            QStyle.ControlElement.CE_PushButtonLabel,
            option,
            painter,
            self,
        )
        painter.end()
