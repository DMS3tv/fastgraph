from PyQt6.QtCore import QPointF, QSize, Qt
from PyQt6.QtGui import QEnterEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QWidget

from dms.style_tokens import (
    DARK_TOKENS,
    LIGHT_TOKENS,
    THEME_DEFINITIONS,
    tokens_for,
)
from dms.theme import application_stylesheet
from dms.theme_colors import DARK, LIGHT
from dms.ui.modern_button import ModernButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox, ModernSpinBox
from dms.ui.rounded_viewport import RoundedViewportFrame


def test_style_tokens_define_the_precision_scale() -> None:
    geometry = DARK_TOKENS.geometry
    assert geometry.radius_micro == 2
    assert geometry.radius_field == 3
    assert geometry.radius_tab == 3
    assert geometry.radius_button == 3
    assert geometry.radius_surface == 0
    assert (
        geometry.spacing_xs,
        geometry.spacing_sm,
        geometry.spacing_md,
        geometry.spacing_lg,
        geometry.spacing_xl,
    ) == (4, 8, 12, 16, 24)
    assert DARK_TOKENS.typography.ui_family == "Inter"
    assert DARK_TOKENS.typography.technical_family == "Inconsolata"


def test_theme_definitions_are_light_and_dark() -> None:
    assert [definition.key for definition in THEME_DEFINITIONS] == [LIGHT, DARK]
    assert [definition.label for definition in THEME_DEFINITIONS] == ["Light", "Dark"]
    assert tokens_for(LIGHT) is LIGHT_TOKENS
    assert tokens_for(DARK) is DARK_TOKENS
    assert tokens_for(DARK, brand_mode=True) is DARK_TOKENS
    assert LIGHT_TOKENS.viewport == "#FFFFFF"
    assert DARK_TOKENS.background == "#111111"


def test_modern_button_roles_and_hover_press_transitions(qapp) -> None:
    qapp.setStyleSheet(application_stylesheet(LIGHT))
    button = ModernButton("Measure")
    assert button.role() == "primary"
    button.setRole("danger")
    assert button.role() == "danger"
    button.resize(120, 32)
    button.show()
    qapp.processEvents()

    button.enterEvent(QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
    button._hover_animation.setCurrentTime(DARK_TOKENS.motion.hover_in_ms)
    assert button.hoverProgress() == 1.0

    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    button._press_animation.setCurrentTime(80)
    assert button.pressProgress() == 1.0
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton)

    assert not button.grab().toImage().isNull()
    button.close()


def test_modern_spinboxes_and_rounded_viewport_render(qapp) -> None:
    spin = ModernSpinBox()
    spin.setValue(5)
    dspin = ModernDoubleSpinBox()
    dspin.setRange(-20.0, 20.0)
    dspin.setValue(-6.0)
    assert spin.value() == 5
    assert dspin.value() == -6.0

    inner = QWidget()
    inner.resize(QSize(200, 120))
    frame = RoundedViewportFrame(inner)
    frame.resize(220, 140)
    assert not frame.grab().toImage().isNull()
    frame.close()
