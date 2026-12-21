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
    radius_micro: int = 4
    radius_field: int = 6
    radius_tab: int = 6
    radius_button: int = 6
    radius_surface: int = 8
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
    background="#F4F6F9",
    viewport="#FFFFFF",
    panel="#FFFFFF",
    raised="#F0F2F6",
    control="#FFFFFF",
    control_hover="#EEF1F6",
    alternate="#E9EDF3",
    text="#11161D",
    muted="#556070",
    disabled="#96A0AF",
    border="#D6DCE5",
    selected="#DDE8FF",
    accent="#1A5CFF",
    focus="#1A5CFF",
    shadow="#11161D",
    danger="#C62828",
    positive="#137A3D",
    warning="#B26A00",
    plot_bg="#FFFFFF",
    plot_fg="#525D6D",
    plot_grid="#E5E9F0",
    typography=STANDARD_TYPOGRAPHY,
    trace_palette=(
        "#11161D",
        "#C62828",
        "#1A5CFF",
        "#A85400",
        "#137A3D",
        "#7B3FE4",
        "#007680",
        "#B0175B",
    ),
)

DARK_TOKENS = ThemeTokens(
    name="dark",
    background="#111317",
    viewport="#14171C",
    panel="#181C22",
    raised="#1F242D",
    control="#252B36",
    control_hover="#2F3745",
    alternate="#1B1F27",
    text="#ECEFF4",
    muted="#929CA9",
    disabled="#636D7A",
    border="#2E3542",
    selected="#1F355C",
    accent="#4D8BFF",
    focus="#4D8BFF",
    shadow="#000000",
    danger="#F26363",
    positive="#34C77B",
    warning="#E8A838",
    plot_bg="#13161B",
    plot_fg="#8E98A6",
    plot_grid="#252B35",
    typography=STANDARD_TYPOGRAPHY,
    trace_palette=(
        "#ECEFF4",
        "#FF6B6B",
        "#5AA9FF",
        "#FFB020",
        "#3DDC84",
        "#C38BFF",
        "#3ED6E0",
        "#FF7AC6",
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
