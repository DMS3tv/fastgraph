"""Theme identity and the colour derivations the whole UI layer shares.

This is the layer between the raw tokens in ``style_tokens`` and the
stylesheets in ``theme``: which themes exist, which colours a theme implies,
and the contrast maths that keeps a trace visible on its background. Nothing
here builds a stylesheet; import ``dms.theme`` for that.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette

from dms import branding
from dms.style_tokens import (
    DEFAULT_TRACE_COLORS,
    THEME_DEFINITIONS,
    ThemeTokens,
    tokens_for,
)

DARK = "dark"
LIGHT = "light"
FASTGRAPH_95 = "fastgraph95"
FASTGRAPH_95_DARK = "fastgraph95_dark"
HACKERMAN_95 = "hackerman95"
DITHER = "dither"
JOEL = "joel"
JOEL_DARK = "joel_dark"
VALID_THEMES = {definition.key for definition in THEME_DEFINITIONS}


def normalize_theme(value: object) -> str:
    value = str(value or "").strip().lower()
    return value if value in VALID_THEMES else JOEL


def _relative_luminance(color: QColor) -> float:
    channels = []
    for value in (color.redF(), color.greenF(), color.blueF()):
        channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def graph_contrast_ratio(foreground: object, background: object) -> float:
    """Return the WCAG contrast ratio for two solid colors."""
    foreground_color = QColor(foreground)
    background_color = QColor(background)
    lighter = max(_relative_luminance(foreground_color), _relative_luminance(background_color))
    darker = min(_relative_luminance(foreground_color), _relative_luminance(background_color))
    return (lighter + 0.05) / (darker + 0.05)


def ensure_graph_color(
    foreground: object,
    background: object,
    *,
    minimum_ratio: float = 4.5,
) -> QColor:
    """Adjust a display trace toward black or white until it stays visible."""
    source = QColor(foreground)
    backdrop = QColor(background)
    if not source.isValid():
        source = QColor("#000000")
    if not backdrop.isValid():
        backdrop = QColor("#ffffff")
    if graph_contrast_ratio(source, backdrop) >= minimum_ratio:
        return source

    black = QColor("#000000")
    white = QColor("#ffffff")
    target = (
        black
        if graph_contrast_ratio(black, backdrop) >= graph_contrast_ratio(white, backdrop)
        else white
    )
    low = 0.0
    high = 1.0
    for _ in range(14):
        amount = (low + high) / 2.0
        candidate = QColor(
            round(source.red() + (target.red() - source.red()) * amount),
            round(source.green() + (target.green() - source.green()) * amount),
            round(source.blue() + (target.blue() - source.blue()) * amount),
            source.alpha(),
        )
        if graph_contrast_ratio(candidate, backdrop) >= minimum_ratio:
            high = amount
        else:
            low = amount
    return QColor(
        round(source.red() + (target.red() - source.red()) * high),
        round(source.green() + (target.green() - source.green()) * high),
        round(source.blue() + (target.blue() - source.blue()) * high),
        source.alpha(),
    )


def theme_colors(theme: str) -> dict[str, str]:
    token = tokens_for(normalize_theme(theme))
    light = token.name in {LIGHT, JOEL}
    return _color_dict(
        token,
        meter_bg="#e1e5ea" if light else "#111111",
        meter_mark="#87909c" if light else "#555555",
        meter_peak="#20252d" if light else "#ffffff",
        lowercase=True,
    )


def theme_trace_palette(theme: str, *, brand_mode: bool = False) -> list[str]:
    """Return a copy of the ordered trace palette for one visual mode."""
    brand = branding.active() if brand_mode else None
    if brand is not None:
        return list(brand.trace_palette)
    palette = tokens_for(normalize_theme(theme)).trace_palette
    return list(palette) if palette else list(DEFAULT_TRACE_COLORS)


def _color_dict(
    token: ThemeTokens,
    *,
    meter_bg: str,
    meter_mark: str,
    meter_peak: str,
    lowercase: bool = False,
) -> dict[str, str]:
    values = {
        "window": token.background,
        "background": token.background,
        "viewport": token.viewport,
        "panel": token.panel,
        "raised": token.raised,
        "base": token.raised,
        "alternate": token.alternate,
        "text": token.text,
        "muted": token.muted,
        "disabled": token.disabled,
        "border": token.border,
        "control": token.control,
        "control_hover": token.control_hover,
        "selected": token.selected,
        "accent": token.accent,
        "plot_bg": token.plot_bg,
        "plot_fg": token.plot_fg,
        "plot_grid": token.plot_grid,
        "meter_bg": meter_bg,
        "meter_mark": meter_mark,
        "meter_peak": meter_peak,
    }
    if lowercase:
        return {key: value.lower() for key, value in values.items()}
    return values


def colors_for(theme: str, *, brand_mode: bool = False) -> dict[str, str]:
    """The colour set for one application mode; the brand overrides the theme."""
    brand = branding.active() if brand_mode else None
    return dict(brand.theme_colors) if brand is not None else theme_colors(theme)


def mix_colors(first: QColor, second: QColor, amount: float) -> QColor:
    """Blend two colours, alpha included; ``amount`` is clamped to 0..1."""
    amount = max(0.0, min(1.0, float(amount)))
    return QColor(
        round(first.red() + (second.red() - first.red()) * amount),
        round(first.green() + (second.green() - first.green()) * amount),
        round(first.blue() + (second.blue() - first.blue()) * amount),
        round(first.alpha() + (second.alpha() - first.alpha()) * amount),
    )


def _palette(theme: str) -> QPalette:
    return _palette_from_colors(theme_colors(theme))


def _palette_from_colors(c: dict[str, str]) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(c["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(c["base"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(c["alternate"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(c["control"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(c["selected"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Mid, QColor(c["border"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(c["disabled"]))
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(c["disabled"])
    )
    return palette
