"""Shared visual design tokens for the FastGraph interface."""

from __future__ import annotations

from dataclasses import dataclass

from dms import branding


@dataclass(frozen=True)
class TypographyTokens:
    ui_family: str
    heading_family: str
    technical_family: str
    caption_px: int = 11
    body_px: int = 13
    section_px: int = 14
    screen_px: int = 18


@dataclass(frozen=True)
class GeometryTokens:
    radius_micro: int = 2
    radius_field: int = 3
    radius_tab: int = 3
    radius_button: int = 3
    radius_surface: int = 0
    spacing_xs: int = 4
    spacing_sm: int = 8
    spacing_md: int = 12
    spacing_lg: int = 16
    spacing_xl: int = 24
    border_px: int = 1
    focus_border_px: int = 2
    button_height: int = 30
    compact_button_height: int = 26
    primary_button_height: int = 32


@dataclass(frozen=True)
class MotionTokens:
    hover_in_ms: int = 120
    hover_out_ms: int = 140
    press_ms: int = 80
    hover_tint_alpha: float = 0.12
    focus_glow_strength: float = 0.0
    hover_glow_alpha: int = 0
    rest_shadow_alpha: int = 0
    rest_shadow_blur: float = 0.0
    hover_shadow_blur: float = 0.0


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    background: str
    viewport: str
    panel: str
    raised: str
    control: str
    control_hover: str
    alternate: str
    text: str
    muted: str
    disabled: str
    border: str
    selected: str
    accent: str
    focus: str
    shadow: str
    danger: str
    positive: str
    warning: str
    plot_bg: str
    plot_fg: str
    plot_grid: str
    typography: TypographyTokens
    geometry: GeometryTokens = GeometryTokens()
    motion: MotionTokens = MotionTokens()
    classic_controls: bool = False
    flat_controls: bool = False
    dark_bevel: bool = False
    retro_graph: bool = False
    terminal_chrome: bool = False
    dither_chrome: bool = False
    stipple_traces: bool = False
    ink_controls: bool = False
    trace_palette: tuple[str, ...] = ()


@dataclass(frozen=True)
class ThemeDefinition:
    """One selectable theme and the style renderer that it uses."""

    key: str
    label: str
    tokens: ThemeTokens
    style_family: str = "standard"


STANDARD_TYPOGRAPHY = TypographyTokens(
    ui_family="Inter",
    heading_family="Inter",
    technical_family="Inconsolata",
)


LIGHT_TOKENS = ThemeTokens(
    name="light",
    background="#F2F2F0",
    viewport="#FFFFFF",
    panel="#FAFAFA",
    raised="#ECECEA",
    control="#FFFFFF",
    control_hover="#EAEAE8",
    alternate="#E4E4E2",
    text="#141414",
    muted="#565656",
    disabled="#767676",
    border="#D5D5D2",
    selected="#DDF1E9",
    accent="#147354",
    focus="#147354",
    shadow="#141414",
    danger="#B92626",
    positive="#146E3A",
    warning="#9C5A00",
    plot_bg="#FFFFFF",
    plot_fg="#565656",
    plot_grid="#E8E8E6",
    typography=STANDARD_TYPOGRAPHY,
    trace_palette=(
        "#141414",
        "#147354",
        "#1D5BB8",
        "#B92626",
        "#9C5A00",
        "#7B3FE4",
        "#007680",
        "#B0175B",
    ),
)

DARK_TOKENS = ThemeTokens(
    name="dark",
    background="#111111",
    viewport="#0D0D0D",
    panel="#161616",
    raised="#1D1D1D",
    control="#232323",
    control_hover="#2D2D2D",
    alternate="#1A1A1A",
    text="#EDEDED",
    muted="#929292",
    disabled="#606060",
    border="#2A2A2A",
    selected="#153227",
    accent="#1A825F",
    focus="#28A87C",
    shadow="#000000",
    danger="#DF5555",
    positive="#3EB47A",
    warning="#D99B38",
    plot_bg="#0E0E0E",
    plot_fg="#929292",
    plot_grid="#222222",
    typography=STANDARD_TYPOGRAPHY,
    trace_palette=(
        "#EDEDED",
        "#38C18B",
        "#5CA8FF",
        "#E5B24C",
        "#E06C75",
        "#C084FC",
        "#2DD4BF",
        "#F472B6",
    ),
)

DEFAULT_TRACE_COLORS = list(DARK_TOKENS.trace_palette)

THEME_DEFINITIONS: tuple[ThemeDefinition, ...] = (
    ThemeDefinition("light", "Light", LIGHT_TOKENS),
    ThemeDefinition("dark", "Dark", DARK_TOKENS),
)

_THEMES_BY_KEY = {definition.key: definition for definition in THEME_DEFINITIONS}
_LEGACY_DARK_KEYS = {"dark", "joel_dark", "fastgraph95_dark", "hackerman95", "dither"}


def theme_definition(theme: object) -> ThemeDefinition:
    """Return a registered theme, mapping retired keys to Light or Dark."""
    key = str(theme or "").strip().lower()
    if key in _THEMES_BY_KEY:
        return _THEMES_BY_KEY[key]
    if key in _LEGACY_DARK_KEYS:
        return _THEMES_BY_KEY["dark"]
    return _THEMES_BY_KEY["light"]


def tokens_for(theme: str = "light", *, brand_mode: bool = False) -> ThemeTokens:
    """Return the complete token set for one application mode."""
    brand = branding.active() if brand_mode else None
    if brand is not None:
        return brand.tokens
    return theme_definition(theme).tokens


def mode_tokens(mode: object) -> ThemeTokens:
    """Return tokens for the mode string stored on QApplication."""
    normalized = str(mode or "light").strip().lower()
    return tokens_for(normalized, brand_mode=normalized == "brand")
