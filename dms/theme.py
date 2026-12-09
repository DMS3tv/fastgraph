"""Application-wide theme management."""

from __future__ import annotations

import string
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication

from dms import branding
from dms.dither_fonts import configure_dither_typography, dither_font_status
from dms.settings_manager import SettingsManager
from dms.style_tokens import ThemeTokens, theme_definition, tokens_for
from dms.theme_colors import (
    JOEL,
    JOEL_DARK,
    LIGHT,
    _palette,
    _palette_from_colors,
    normalize_theme,
    theme_colors,
)

STYLESHEETS = Path(__file__).with_name("stylesheets")


def _load_stylesheet(name: str, values: dict[str, str]) -> str:
    """Return one stylesheet template with its placeholders filled in.

    The CSS lives in ``dms/stylesheets/*.qss`` so it can be read, diffed and
    checked like the CSS it is; ``${name}`` is the placeholder form, chosen
    over ``str.format`` because CSS is full of braces.
    """
    return string.Template((STYLESHEETS / name).read_text(encoding="utf-8")).substitute(values)


def _status_accent_colors(tokens: ThemeTokens) -> dict[str, tuple[str, str, str]]:
    """(background, hover, text) triples for the semantic status buttons."""
    if tokens.dither_chrome:
        return {
            "keep": ("#1E3A26", "#284A31", "#9CCFA6"),
            "fail": ("#4A2320", "#5C2C28", "#EE8C86"),
            "start": ("#4A2318", "#5C2D1E", "#E8845C"),
            "cancel": ("#4E3520", "#603F26", "#E0A87A"),
            "amber": ("#453A1C", "#554823", "#E3C67C"),
        }
    if tokens.name in {JOEL, JOEL_DARK}:
        # Monochrome: start is the inverted ink button, the rest stay paper
        # with only keep/fail text carrying colour.
        ink, paper, hover = tokens.text, tokens.background, tokens.control_hover
        return {
            "keep": (paper, hover, tokens.positive),
            "fail": (paper, hover, tokens.danger),
            "start": (ink, tokens.muted, paper),
            "cancel": (paper, hover, ink),
            "amber": (paper, hover, ink),
        }
    if tokens.name == LIGHT:
        return {
            "keep": ("#d9f2e1", "#c5e8d0", "#176b37"),
            "fail": ("#f7dddd", "#efc8c8", "#8a2525"),
            "start": ("#dcecf8", "#c8e0f1", "#17577f"),
            "cancel": ("#f8e5d4", "#f1d4b9", "#86440f"),
            "amber": ("#f7ead0", "#efdab0", "#764d00"),
        }
    return {
        "keep": ("#1d5e33", "#257743", "#9deab5"),
        "fail": ("#67292a", "#7a3133", "#f0a0a0"),
        "start": ("#204f73", "#296082", "#9ad3f6"),
        "cancel": ("#5a3218", "#6a3c1d", "#ffbb73"),
        "amber": ("#5a3c12", "#704b17", "#ffdca1"),
    }


def application_stylesheet(theme: str) -> str:
    normalized = normalize_theme(theme)
    c = theme_colors(normalized)
    light = normalized == LIGHT
    definition = theme_definition(normalized)
    token = definition.tokens
    base = _stylesheet_body(
        c,
        visual_tokens=token,
        status=_status_accent_colors(token),
        tab_bg="#e5e9ee" if light else token.alternate,
        tab_selected=token.raised,
        group_bg=token.panel,
    )
    style_builder = _STYLE_FAMILY_BUILDERS.get(definition.style_family)
    return base + style_builder(c) if style_builder is not None else base


def _fastgraph95_stylesheet(
    c: dict[str, str],
    *,
    dark_variant: bool = False,
    terminal_variant: bool = False,
) -> str:
    """Square, beveled FastGraph 95 overrides for the shared widget rules."""
    highlight = "#596259" if terminal_variant else ("#8f8f8f" if dark_variant else "#ffffff")
    mid_edge = "#121512" if terminal_variant else ("#1b1b1b" if dark_variant else "#808080")
    field_bg = c["raised"]
    field_text = c["text"]
    selection_text = c["text"] if terminal_variant else ("#eeeeee" if dark_variant else "#ffffff")
    segment_text = "#000000" if dark_variant or terminal_variant else "#ffffff"
    tooltip_bg = c["raised"] if terminal_variant else ("#303030" if dark_variant else "#ffffe1")
    font_stack = (
        "'Monaco', 'Courier New', monospace"
        if terminal_variant
        else "'Tahoma', 'MS Sans Serif', sans-serif"
    )
    return _load_stylesheet(
        "fastgraph95.qss",
        {
            "font_stack": font_stack,
            "panel": c["panel"],
            "highlight": highlight,
            "control": c["control"],
            "text": c["text"],
            "control_hover": c["control_hover"],
            "disabled": c["disabled"],
            "muted": c["muted"],
            "accent": c["accent"],
            "segment_text": segment_text,
            "alternate": c["alternate"],
            "border": c["border"],
            "selected": c["selected"],
            "selection_text": selection_text,
            "field_bg": field_bg,
            "field_text": field_text,
            "mid_edge": mid_edge,
            "tooltip_bg": tooltip_bg,
        },
    )


def _fastgraph95_dark_stylesheet(c: dict[str, str]) -> str:
    return _fastgraph95_stylesheet(c, dark_variant=True)


def _hackerman95_stylesheet(c: dict[str, str]) -> str:
    return _fastgraph95_stylesheet(c, dark_variant=True, terminal_variant=True) + _load_stylesheet(
        "hackerman95.qss", {"accent": c["accent"], "selected": c["selected"]}
    )


def _dither_stylesheet(c: dict[str, str]) -> str:
    """Return hard-edged print overrides for flat control themes."""

    heading = dither_font_status().heading_family
    return _load_stylesheet(
        "dither.qss",
        {
            "border": c["border"],
            "window": c["window"],
            "text": c["text"],
            "control": c["control"],
            "control_hover": c["control_hover"],
            "accent": c["accent"],
            "alternate": c["alternate"],
            "disabled": c["disabled"],
            "muted": c["muted"],
            "heading": heading,
            "selected": c["selected"],
            "panel": c["panel"],
            "viewport": c["viewport"],
            "raised": c["raised"],
        },
    )


def _joel_stylesheet(c: dict[str, str]) -> str:
    """Borderless monochrome overrides: soft fills, underlined tabs, no rounding."""
    return _load_stylesheet(
        "joel.qss",
        {
            "text": c["text"],
            "window": c["window"],
            "alternate": c["alternate"],
            "muted": c["muted"],
        },
    )


_STYLE_FAMILY_BUILDERS = {
    "fastgraph95": _fastgraph95_stylesheet,
    "fastgraph95_dark": _fastgraph95_dark_stylesheet,
    "hackerman95": _hackerman95_stylesheet,
    "dither": _dither_stylesheet,
    "joel": _joel_stylesheet,
}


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
    segment_checked_text = visual_tokens.background
    return _load_stylesheet(
        "base.qss",
        {
            "window": c["window"],
            "text": c["text"],
            "ui_family": typography.ui_family,
            "body_px": typography.body_px,
            "panel": c["panel"],
            "base": c["base"],
            "border": c["border"],
            "viewport": c["viewport"],
            "radius_surface": geometry.radius_surface,
            "raised": c["raised"],
            "caption_px": typography.caption_px,
            "muted": c["muted"],
            "heading_family": typography.heading_family,
            "section_px": typography.section_px,
            "screen_px": typography.screen_px,
            "technical_family": typography.technical_family,
            "control": c["control"],
            "radius_button": geometry.radius_button,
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
            "radius_field": geometry.radius_field,
            "group_bg": group_bg,
            "tab_bg": tab_bg,
            "radius_tab": geometry.radius_tab,
            "tab_selected": tab_selected,
            "radius_micro": geometry.radius_micro,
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
        # The controller is deliberately not parented to the application. The
        # owner (main.py or a MainWindow) keeps it alive; parenting it to the
        # QApplication made every controller permanent for the process
        # lifetime, which mattered for tests that build many windows.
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

    def set_theme(self, theme: str, *, persist: bool = True) -> None:
        normalized = normalize_theme(theme)
        changed = normalized != self._theme
        self._theme = normalized
        self._apply()
        if persist:
            self._settings.set("theme", normalized)
        if changed:
            self.theme_changed.emit(normalized)

    def set_brand_mode(self, enabled: bool, *, persist: bool = True) -> None:
        enabled = bool(enabled) and branding.active() is not None
        changed = enabled != self._brand_mode
        self._brand_mode = enabled
        self._apply()
        if persist:
            self._settings.set("brand_mode", enabled)
        if changed:
            self.brand_mode_changed.emit(enabled)

    def _apply(self) -> None:
        brand = branding.active() if self._brand_mode else None
        if brand is not None:
            mode = "brand"
            palette = _palette_from_colors(brand.theme_colors)
            stylesheet = brand_application_stylesheet(brand)
            print_fonts = False
        else:
            mode = self._theme
            palette = _palette(self._theme)
            stylesheet = application_stylesheet(self._theme)
            tokens = tokens_for(self._theme)
            print_fonts = tokens.flat_controls and tokens.dither_chrome

        # Qt re-polishes every live widget on setStyleSheet even when the
        # sheet is unchanged, so skip the whole application when nothing
        # differs from what is already applied.
        if (
            self._app.property("fastgraphVisualMode") == mode
            and self._app.styleSheet() == stylesheet
        ):
            return

        self._app.setProperty("fastgraphVisualMode", mode)
        self._app.setPalette(palette)
        self._app.setStyleSheet(stylesheet)
        configure_dither_typography(self._app, print_fonts)
