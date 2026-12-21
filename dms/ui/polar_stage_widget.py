"""Top-down interactive stage and angle dial for free-field polar measurements."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QSizePolicy, QWidget

from dms.polar.models import PolarSession
from dms.processing import FEET_TO_METERS
from dms.style_tokens import mode_tokens


class PolarStageWidget(QWidget):
    """Interactive top-down speaker/microphone dial with clickable angle nodes."""

    angle_selected = pyqtSignal(int)

    def __init__(self, session: PolarSession | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session = session or PolarSession()
        self._active_angle: int = 0
        self._hover_angle: int | None = None
        self._node_positions: list[tuple[int, QPointF]] = []
        self.setMouseTracking(True)
        self.setMinimumSize(250, 230)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(250)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_session(self, session: PolarSession) -> None:
        self._session = session
        self.update()

    def active_angle(self) -> int:
        return self._active_angle

    def set_active_angle(self, angle_deg: int) -> None:
        self._active_angle = int(angle_deg)
        self.update()

    def apply_theme(self, _theme: str, _brand_mode: bool = False) -> None:
        self.update()

    def instruction_text(self) -> str:
        """Return a concise step-by-step physical setup prompt for the active angle."""
        angle = self._active_angle
        data = self._session.angles.get(angle)
        count = data.sweep_count if data is not None else 0
        needed = max(1, int(self._session.config.sweeps_per_angle))
        plane = self._session.config.plane
        method = self._session.config.measurement_method

        if plane == "vertical" and method == "side_mounted":
            if angle == 0:
                move = "Lay speaker on side, align on-axis"
            elif angle > 0:
                return (
                    f"Angle {angle:+d}° (Up) · On side: rotate {angle}° toward tweeter "
                    f"({count}/{needed} sweeps)"
                )
            else:
                return (
                    f"Angle {angle:+d}° (Down) · On side: rotate {abs(angle)}° toward woofer "
                    f"({count}/{needed} sweeps)"
                )
            return f"Angle {angle:+d}° · {move} ({count}/{needed} sweeps)"

        if plane == "vertical" and method == "move_mic":
            geo = self._session.geometry
            h_mic_m = geo.speaker_height_m + geo.mic_distance_m * math.sin(math.radians(angle))
            if geo.unit == "ft":
                height_str = f"{h_mic_m / FEET_TO_METERS:.2f} ft"
            else:
                height_str = f"{h_mic_m:.2f} m"
            warn = " (near floor!)" if h_mic_m <= 0.15 else ""
            return f"Angle {angle:+d}° · Set mic height to {height_str}{warn} ({count}/{needed} sweeps)"

        if angle == 0:
            move = "Align speaker on-axis (0°)"
        elif abs(angle) == 180:
            move = (
                "Turn speaker 180° (rear facing mic)"
                if method in {"rotate_speaker", "side_mounted"}
                else "Move mic to 180° (behind speaker)"
            )
        elif method in {"rotate_speaker", "side_mounted"}:
            direction = "CCW" if angle > 0 else "CW"
            move = f"Rotate speaker {abs(angle)}° {direction}"
        else:
            direction = "CW" if angle > 0 else "CCW"
            move = f"Move mic {abs(angle)}° {direction}"
        return f"Angle {angle:+d}° · {move} ({count}/{needed} sweeps)"

    def _dial_geometry(self) -> tuple[QPointF, float]:
        w = float(self.width())
        h = float(self.height())
        radius = max(44.0, min(w, h) * 0.36)
        center = QPointF(w / 2.0, h / 2.0 + 4.0)
        return center, radius

    @staticmethod
    def _angle_point(center: QPointF, radius: float, angle_deg: float) -> QPointF:
        # 0° at top, +90° right, 180° bottom, -90° left
        rad = math.radians(angle_deg - 90.0)
        return QPointF(center.x() + radius * math.cos(rad), center.y() + radius * math.sin(rad))

    def _hit_test_angle(self, pos: QPointF) -> int | None:
        best_angle: int | None = None
        best_dist = 14.0
        for angle, point in self._node_positions:
            dist = math.hypot(pos.x() - point.x(), pos.y() - point.y())
            if dist <= best_dist:
                best_dist = dist
                best_angle = angle
        return best_angle

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        hit = self._hit_test_angle(event.position())
        if hit != self._hover_angle:
            self._hover_angle = hit
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_angle is not None:
            self._hover_angle = None
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_test_angle(event.position())
            if hit is not None:
                self._active_angle = hit
                self.angle_selected.emit(hit)
                self.update()
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        app = QApplication.instance()
        tokens = mode_tokens(app.property("fastgraphVisualMode") if app is not None else "dark")
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.fillRect(self.rect(), QColor(tokens.plot_bg))
            painter.setPen(QPen(QColor(tokens.border), 1.0))
            painter.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

            center, radius = self._dial_geometry()
            self._draw_rings_and_labels(painter, center, radius, tokens)
            self._draw_speaker_and_axis(painter, center, radius, tokens)
            self._draw_angle_nodes(painter, center, radius, tokens)
            self._draw_mode_badge(painter, tokens)
        finally:
            painter.end()

    def _draw_rings_and_labels(
        self, painter: QPainter, center: QPointF, radius: float, tokens
    ) -> None:
        painter.setPen(QPen(QColor(tokens.plot_grid), 1.0))
        for frac in (0.45, 0.72, 1.0):
            r = radius * frac
            painter.drawEllipse(center, r, r)
        painter.setPen(QPen(QColor(tokens.border), 1.2))
        painter.drawEllipse(center, radius, radius)

        label_font = QFont(tokens.typography.ui_family)
        label_font.setPixelSize(10)
        painter.setFont(label_font)
        painter.setPen(QColor(tokens.muted))
        label_radius = radius + 21.0
        for deg, label in (
            (0, "0°"),
            (45, "+45°"),
            (90, "+90°"),
            (135, "+135°"),
            (180, "180°"),
            (-135, "-135°"),
            (-90, "-90°"),
            (-45, "-45°"),
        ):
            pt = self._angle_point(center, label_radius, deg)
            painter.drawText(
                QRectF(pt.x() - 22.0, pt.y() - 8.0, 44.0, 16.0), Qt.AlignmentFlag.AlignCenter, label
            )

        if (
            self._session.config.plane == "vertical"
            and self._session.config.measurement_method == "side_mounted"
        ):
            side_font = QFont(tokens.typography.ui_family)
            side_font.setPixelSize(9)
            side_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(side_font)
            painter.setPen(QColor(tokens.accent))
            p_up = self._angle_point(center, label_radius, 90)
            p_dn = self._angle_point(center, label_radius, -90)
            painter.drawText(
                QRectF(p_up.x() - 28.0, p_up.y() + 8.0, 56.0, 14.0),
                Qt.AlignmentFlag.AlignCenter,
                "Tweeter",
            )
            painter.drawText(
                QRectF(p_dn.x() - 28.0, p_dn.y() + 8.0, 56.0, 14.0),
                Qt.AlignmentFlag.AlignCenter,
                "Woofer",
            )

    def _draw_speaker_and_axis(
        self, painter: QPainter, center: QPointF, radius: float, tokens
    ) -> None:
        accent = QColor(tokens.accent)
        if self._session.config.measurement_method in {"rotate_speaker", "side_mounted"}:
            mic_angle = 0.0
            speaker_rot = -float(self._active_angle)
        else:
            mic_angle = float(self._active_angle)
            speaker_rot = 0.0

        mic_pt = self._angle_point(center, radius, mic_angle)
        painter.setPen(QPen(accent, 1.2, Qt.PenStyle.DashLine))
        painter.drawLine(center, mic_pt)

        if self._session.config.symmetry == "half" and 0 < self._active_angle < 180:
            mirror_pt = self._angle_point(center, radius, -self._active_angle)
            mirror_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 80), 1.0)
            mirror_pen.setStyle(Qt.PenStyle.DotLine)
            painter.setPen(mirror_pen)
            painter.drawLine(center, mirror_pt)

        painter.save()
        painter.translate(center)
        painter.rotate(speaker_rot)
        painter.setBrush(QColor(tokens.control))
        painter.setPen(QPen(QColor(tokens.text), 1.2))
        painter.drawRect(QRectF(-13.0, -10.0, 26.0, 20.0))
        painter.setPen(QPen(accent, 3.0))
        painter.drawLine(QPointF(-12.0, -10.0), QPointF(12.0, -10.0))
        arrow = QPainterPath()
        arrow.moveTo(0.0, -17.0)
        arrow.lineTo(-4.0, -12.0)
        arrow.lineTo(4.0, -12.0)
        arrow.closeSubpath()
        painter.fillPath(arrow, accent)
        painter.restore()

        mic_marker = self._angle_point(center, radius - 13.0, mic_angle)
        painter.setBrush(QColor(tokens.text))
        painter.setPen(QPen(QColor(tokens.plot_bg), 1.0))
        painter.drawEllipse(mic_marker, 3.5, 3.5)

    def _draw_angle_nodes(self, painter: QPainter, center: QPointF, radius: float, tokens) -> None:
        accent = QColor(tokens.accent)
        warning = QColor(tokens.warning)
        muted = QColor(tokens.muted)
        border = QColor(tokens.border)
        panel = QColor(tokens.panel)
        bg = QColor(tokens.plot_bg)

        self._node_positions.clear()
        targets = set(self._session.target_angles())
        for angle in self._session.full_angles():
            pt = self._angle_point(center, radius, angle)
            is_target = angle in targets
            if is_target:
                self._node_positions.append((angle, pt))
            data = self._session.angles.get(angle)
            count = data.sweep_count if data is not None else 0
            complete = self._session.is_angle_complete(angle)
            mirrored = (
                not is_target
                and self._session.config.symmetry == "half"
                and self._session.is_angle_complete(abs(angle))
            )
            node_r = 5.0 if is_target else 3.0
            if angle == self._active_angle:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(accent, 1.8))
                painter.drawEllipse(pt, node_r + 4.0, node_r + 4.0)
            elif angle == self._hover_angle:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(muted, 1.2))
                painter.drawEllipse(pt, node_r + 3.0, node_r + 3.0)

            if complete:
                painter.setBrush(accent)
                painter.setPen(QPen(accent, 1.0))
            elif count > 0:
                painter.setBrush(warning)
                painter.setPen(QPen(warning, 1.0))
            elif mirrored:
                painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 110))
                painter.setPen(Qt.PenStyle.NoPen)
            else:
                painter.setBrush(panel if is_target else bg)
                painter.setPen(QPen(muted if is_target else border, 1.1))
            painter.drawEllipse(pt, node_r, node_r)

    def _draw_mode_badge(self, painter: QPainter, tokens) -> None:
        badge_font = QFont(tokens.typography.ui_family)
        badge_font.setPixelSize(10)
        badge_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(badge_font)
        painter.setPen(QColor(tokens.muted))
        plane_label = self._session.config.plane.capitalize()
        sym_labels = {
            "half": "0–180° Mirror",
            "front": "Front ±90°",
            "full": "Full 360°",
        }
        sym_label = sym_labels.get(self._session.config.symmetry, "0–180° Mirror")
        painter.drawText(
            QRectF(10.0, 6.0, self.width() - 20.0, 16.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"{plane_label} · {sym_label}",
        )
