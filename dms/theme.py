"""Application-wide theme management."""

from __future__ import annotations

import string
import sys
from functools import cache
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication

from dms import branding
from dms.settings_manager import SettingsManager
from dms.style_tokens import ThemeTokens, theme_definition
from dms.theme_colors import (
    LIGHT,
    _palette,
    _palette_from_colors,
    normalize_theme,
    theme_colors,
)

STYLESHEETS = Path(__file__).with_name("stylesheets")


def _load_stylesheet(name: str, values: dict[str, str]) -> str:
    """Return one stylesheet template with its placeholders filled in."""
    return string.Template((STYLESHEETS / name).read_text(encoding="utf-8")).substitute(values)


def _status_accent_colors(tokens: ThemeTokens) -> dict[str, tuple[str, str, str]]:
    """(background, hover, text) triples for semantic status buttons."""
    if tokens.name == LIGHT:
        return {
            "keep": ("#E4F5EA", "#D2ECD9", "#116634"),
            "fail": ("#FCE8E8", "#F7D6D6", "#B42323"),
            "start": ("#1A5CFF", "#144AD6", "#FFFFFF"),
            "cancel": ("#FEF3E2", "#FBE4C2", "#9A5B00"),
            "amber": ("#1A5CFF", "#144AD6", "#FFFFFF"),
        }
    return {
        "keep": ("#173826", "#1F4B33", "#6BE09E"),
        "fail": ("#3D1E22", "#50262B", "#FF8585"),
        "start": ("#3B7BFF", "#538CFF", "#FFFFFF"),
        "cancel": ("#3B2D18", "#4D3B1F", "#F2BD66"),
        "amber": ("#3B7BFF", "#538CFF", "#FFFFFF"),
    }


def application_stylesheet(theme: str) -> str:
    normalized = normalize_theme(theme)
    c = theme_colors(normalized)
    token = theme_definition(normalized).tokens
    return _stylesheet_body(
        c,
        visual_tokens=token,
        status=_status_accent_colors(token),
        tab_bg=token.background,
        tab_selected=token.panel,
        group_bg=token.panel,
    )


@cache
def _installed_families() -> frozenset[str]:
    if QApplication.instance() is None:
        return frozenset()
    return frozenset(QFontDatabase.families())


def _resolve_font_family(preferred: str, *, monospace: bool = False) -> str:
    """Return ``preferred`` when installed, else a native platform font to avoid Qt alias warnings."""
    installed = _installed_families()
    if not installed or preferred in installed:
        return preferred
    fallbacks = (
        ("Menlo", "SF Mono", "Monaco", "Consolas", "DejaVu Sans Mono", "Courier New")
        if monospace
        else (
            ("Helvetica Neue", "SF Pro Text", "Arial")
            if sys.platform == "darwin"
            else ("Segoe UI", "DejaVu Sans", "Arial")
        )
    )
    for candidate in fallbacks:
        if candidate in installed:
            return candidate
    return preferred


def _stylesheet_body(
    c: dict[str, str],
    *,
    visual_tokens: ThemeTokens,
    status: dict[str, tuple[str, str, str]],
    tab_bg: str,
    tab_selected: str,
    group_bg: str,
) -> str:
    keep_bg, keep_hover, keep_text = status["keep"]
    fail_bg, fail_hover, fail_text = status["fail"]
    start_bg, start_hover, start_text = status["start"]
    cancel_bg, cancel_hover, cancel_text = status["cancel"]
    amber_bg, amber_hover, amber_text = status["amber"]
    geometry = visual_tokens.geometry
    typography = visual_tokens.typography
    segment_checked_text = "#FFFFFF" if visual_tokens.name == LIGHT else "#FFFFFF"
    return _load_stylesheet(
        "base.qss",
        {
            "window": c["window"],
            "text": c["text"],
            "ui_family": _resolve_font_family(typography.ui_family),
            "body_px": str(typography.body_px),
            "panel": c["panel"],
            "base": c["base"],
            "border": c["border"],
            "viewport": c["viewport"],
            "radius_surface": str(geometry.radius_surface),
            "raised": c["raised"],
            "caption_px": str(typography.caption_px),
            "muted": c["muted"],
            "heading_family": _resolve_font_family(typography.heading_family),
            "section_px": str(typography.section_px),
            "screen_px": str(typography.screen_px),
            "technical_family": _resolve_font_family(typography.technical_family, monospace=True),
            "control": c["control"],
            "radius_button": str(geometry.radius_button),
            "control_hover": c["control_hover"],
            "alternate": c["alternate"],
            "disabled": c["disabled"],
            "accent": c["accent"],
            "segment_checked_text": segment_checked_text,
            "selected": c["selected"],
            "keep_bg": keep_bg,
            "keep_text": keep_text,
            "keep_hover": keep_hover,
            "fail_bg": fail_bg,
            "fail_text": fail_text,
            "fail_hover": fail_hover,
            "start_bg": start_bg,
            "start_text": start_text,
            "start_hover": start_hover,
            "cancel_bg": cancel_bg,
            "cancel_text": cancel_text,
            "cancel_hover": cancel_hover,
            "amber_bg": amber_bg,
            "amber_text": amber_text,
            "amber_hover": amber_hover,
            "radius_field": str(geometry.radius_field),
            "group_bg": group_bg,
            "tab_bg": tab_bg,
            "radius_tab": str(geometry.radius_tab),
            "tab_selected": tab_selected,
            "radius_micro": str(geometry.radius_micro),
        },
    )


def brand_application_stylesheet(brand: branding.Brand) -> str:
    """The standard stylesheet built from the brand's tokens, plus its own rules."""
    c = brand.theme_colors
    base = _stylesheet_body(
        c,
        visual_tokens=brand.tokens,
        status=_status_accent_colors(brand.tokens),
        tab_bg=c["alternate"],
        tab_selected=c["base"],
        group_bg=c["panel"],
    )
    return base + brand.stylesheet_extra


class ThemeController(QObject):
    theme_changed = pyqtSignal(str)
    brand_mode_changed = pyqtSignal(bool)

    def __init__(
        self,
        app: QApplication,
        settings: SettingsManager,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app
        self._settings = settings
        self._theme = normalize_theme(settings.get("theme"))
        self._brand_mode = bool(settings.get("brand_mode")) and branding.active() is not None
        self._apply()

    @property
    def theme(self) -> str:
        return self._theme

    @property
    def brand_mode(self) -> bool:
        return self._brand_mode

    def set_theme(self, theme: str) -> None:
        normalized = normalize_theme(theme)
        changed = normalized != self._theme
        self._theme = normalized
        self._apply()
        self._settings.set("theme", normalized)
        if changed:
            self.theme_changed.emit(normalized)

    def set_brand_mode(self, enabled: bool) -> None:
        enabled = bool(enabled) and branding.active() is not None
        changed = enabled != self._brand_mode
        self._brand_mode = enabled
        self._apply()
        self._settings.set("brand_mode", enabled)
        if changed:
            self.brand_mode_changed.emit(enabled)

    def _apply(self) -> None:
        brand = branding.active() if self._brand_mode else None
        if brand is not None:
            mode = "brand"
            palette = _palette_from_colors(brand.theme_colors)
            stylesheet = brand_application_stylesheet(brand)
        else:
            mode = self._theme
            palette = _palette(self._theme)
            stylesheet = application_stylesheet(self._theme)

        if (
            self._app.property("fastgraphVisualMode") == mode
            and self._app.styleSheet() == stylesheet
        ):
            return

        self._app.setProperty("fastgraphVisualMode", mode)
        self._app.setPalette(palette)
        self._app.setStyleSheet(stylesheet)
