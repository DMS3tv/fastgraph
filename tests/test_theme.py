from pathlib import Path

import dms.settings_manager as settings_module
from dms.settings_manager import SettingsManager
from dms.style_tokens import DARK_TOKENS, LIGHT_TOKENS, THEME_DEFINITIONS, tokens_for
from dms.theme import ThemeController, _status_accent_colors, application_stylesheet
from dms.theme_colors import (
    DARK,
    LIGHT,
    ensure_graph_color,
    graph_contrast_ratio,
    normalize_theme,
    theme_trace_palette,
)


def test_theme_defaults_and_legacy_migration() -> None:
    assert [d.key for d in THEME_DEFINITIONS] == [LIGHT, DARK]
    assert normalize_theme(None) == LIGHT
    assert normalize_theme("unexpected") == LIGHT
    assert normalize_theme("LIGHT") == LIGHT
    assert normalize_theme("DARK") == DARK
    # Legacy retired theme keys migrate cleanly to Light or Dark
    assert normalize_theme("joel") == LIGHT
    assert normalize_theme("fastgraph95") == LIGHT
    assert normalize_theme("joel_dark") == DARK
    assert normalize_theme("fastgraph95_dark") == DARK
    assert normalize_theme("hackerman95") == DARK
    assert normalize_theme("dither") == DARK
    assert tokens_for(LIGHT) is LIGHT_TOKENS
    assert tokens_for(DARK) is DARK_TOKENS
    assert LIGHT_TOKENS.background.lower() in application_stylesheet(LIGHT)
    assert DARK_TOKENS.background.lower() in application_stylesheet(DARK)


def test_trace_palettes_have_contrast_and_distinct_entries() -> None:
    for theme, tokens in ((LIGHT, LIGHT_TOKENS), (DARK, DARK_TOKENS)):
        palette = theme_trace_palette(theme)
        assert len(palette) == 8
        assert len(set(palette)) == 8
        assert all(graph_contrast_ratio(color, tokens.plot_bg) >= 4.5 for color in palette)


def test_status_accent_colors_use_crisp_primary_accents() -> None:
    assert _status_accent_colors(LIGHT_TOKENS)["start"][0] == "#147354"
    assert _status_accent_colors(DARK_TOKENS)["start"][0] == "#1A825F"


def test_graph_colors_are_adjusted_for_light_and_dark_backgrounds() -> None:
    light_adjusted = ensure_graph_color("#c8ff00", "#ffffff")
    dark_adjusted = ensure_graph_color("#101010", "#13161b")

    assert graph_contrast_ratio(light_adjusted, "#ffffff") >= 4.5
    assert graph_contrast_ratio(dark_adjusted, "#13161b") >= 4.5


def test_theme_controller_applies_and_persists(qapp, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings_module, "_config_dir", lambda: tmp_path)
    settings = SettingsManager()
    controller = ThemeController(qapp, settings)

    assert controller.theme == LIGHT
    controller.set_theme(DARK)

    assert controller.theme == DARK
    assert settings.get("theme") == DARK
    assert DARK_TOKENS.background.lower() in qapp.styleSheet()


def test_theme_controller_brand_mode_persists_and_signals(
    qapp, monkeypatch, tmp_path: Path, fake_brand
) -> None:
    monkeypatch.setattr(settings_module, "_config_dir", lambda: tmp_path)
    settings = SettingsManager()
    controller = ThemeController(qapp, settings)

    received: list[bool] = []
    controller.brand_mode_changed.connect(received.append)

    controller.set_brand_mode(True)

    assert controller.brand_mode is True
    assert settings.get("brand_mode") is True
    assert qapp.property("fastgraphVisualMode") == "brand"
    assert qapp.styleSheet().endswith(fake_brand.stylesheet_extra)
    assert received == [True]

    controller.set_brand_mode(True)
    assert received == [True]

    controller.set_brand_mode(False)

    assert controller.brand_mode is False
    assert settings.get("brand_mode") is False
    assert qapp.styleSheet() == application_stylesheet(controller.theme)
    assert received == [True, False]


def test_brand_mode_is_refused_without_a_brand(qapp, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings_module, "_config_dir", lambda: tmp_path)
    settings = SettingsManager()
    settings.set("brand_mode", True)
    controller = ThemeController(qapp, settings)

    assert controller.brand_mode is False
    controller.set_brand_mode(True)
    assert controller.brand_mode is False
    assert qapp.styleSheet() == application_stylesheet(controller.theme)
