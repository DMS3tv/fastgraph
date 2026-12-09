import hashlib
from pathlib import Path

import dms.settings_manager as settings_module
from dms.settings_manager import SettingsManager
from dms.style_tokens import DARK_TOKENS, DITHER_TOKENS, JOEL_DARK_TOKENS, JOEL_TOKENS, tokens_for
from dms.theme import ThemeController, _status_accent_colors, application_stylesheet
from dms.theme_colors import (
    DARK,
    DITHER,
    FASTGRAPH_95,
    FASTGRAPH_95_DARK,
    HACKERMAN_95,
    JOEL,
    JOEL_DARK,
    LIGHT,
    ensure_graph_color,
    graph_contrast_ratio,
    normalize_theme,
    theme_trace_palette,
)


def test_theme_defaults_and_validation() -> None:
    assert normalize_theme(None) == JOEL
    assert normalize_theme("unexpected") == JOEL
    assert normalize_theme("LIGHT") == LIGHT
    assert normalize_theme("FastGraph95") == FASTGRAPH_95
    assert normalize_theme("FastGraph95_Dark") == FASTGRAPH_95_DARK
    assert normalize_theme("Hackerman95") == HACKERMAN_95
    assert normalize_theme("Dither") == DITHER
    assert tokens_for("dither") is DITHER_TOKENS
    assert "#f3f5f8" in application_stylesheet(LIGHT)
    assert 'QWidget[ditherSurface="true"]' in application_stylesheet(FASTGRAPH_95)
    assert "border-top: 2px solid #ffffff" in application_stylesheet(FASTGRAPH_95)
    dark_classic = application_stylesheet(FASTGRAPH_95_DARK)
    assert "border-top: 2px solid #8f8f8f" in dark_classic
    assert "QDialogButtonBox QPushButton" in dark_classic
    assert "background-color: #292929" in dark_classic
    terminal_classic = application_stylesheet(HACKERMAN_95)
    assert "font-family: 'Monaco', 'Courier New', monospace" in terminal_classic
    assert "border-top: 2px solid #596259" in terminal_classic
    assert "background-color: #121512" in terminal_classic
    assert theme_trace_palette(HACKERMAN_95)[0] == "#39FF14"


def test_dither_trace_palette_has_contrast_and_distinct_entries() -> None:
    palette = theme_trace_palette(DITHER)

    assert palette[0] == "#E9E2D4"
    assert len(palette) == 8
    assert len(set(palette)) == 8
    assert all(graph_contrast_ratio(color, DITHER_TOKENS.plot_bg) >= 4.5 for color in palette)


def test_status_accent_colors_use_dither_rust_and_keep_dark_blue() -> None:
    assert _status_accent_colors(DITHER_TOKENS)["start"] == (
        "#4A2318",
        "#5C2D1E",
        "#E8845C",
    )
    assert _status_accent_colors(DARK_TOKENS)["start"] == (
        "#204f73",
        "#296082",
        "#9ad3f6",
    )


def test_dither_stylesheet_uses_rust_start_accent() -> None:
    stylesheet = application_stylesheet(DITHER)

    assert "#E8845C" in stylesheet
    assert "#9ad3f6" not in stylesheet


def test_existing_theme_stylesheets_match_pre_dither_status_snapshots() -> None:
    # A blunt guard: it fails for any stylesheet edit at all, including a
    # purely additive one. Re-snapshot it only after confirming with
    # ``git diff dms/theme.py`` that nothing existing was changed.
    # Last re-snapshotted 2026-09-10 for the ::menu-indicator rule that stops
    # the Session and Compare menu buttons from drawing a second arrow.
    expected = {
        DARK: "ad3eeca399558168b9791e20a9a3a1fbec9da1c65bfa78c23c0ea8a1f3c0ec92",
        LIGHT: "745c3bcd340ad60d69266e4bb23a712fd71b7733d1ab7b3673c330b749163bc7",
        FASTGRAPH_95: "b6c7fdc885853021c23320c9041080a3a16f38093a99abe91821705c258f7d0b",
        FASTGRAPH_95_DARK: "3b111c2cd3bb06b33276913fd6be3581126917f352242eb7c7d8907fb7977d6e",
        HACKERMAN_95: "99c5db59235f4393e83dda005f7c65fe00b180f41fc308bffb07267eba7ec0f1",
    }

    for theme, expected_digest in expected.items():
        stylesheet = application_stylesheet(theme)
        assert hashlib.sha256(stylesheet.encode()).hexdigest() == expected_digest


def test_graph_colors_are_adjusted_for_light_and_dark_backgrounds() -> None:
    light_adjusted = ensure_graph_color("#c8ff00", "#ffffff")
    dark_adjusted = ensure_graph_color("#101010", "#07090c")

    assert graph_contrast_ratio(light_adjusted, "#ffffff") >= 4.5
    assert graph_contrast_ratio(dark_adjusted, "#07090c") >= 4.5


def test_theme_controller_applies_and_persists(qapp, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings_module, "_config_dir", lambda: tmp_path)
    settings = SettingsManager()
    controller = ThemeController(qapp, settings)

    assert controller.theme == JOEL
    controller.set_theme(LIGHT)

    assert controller.theme == LIGHT
    assert settings.get("theme") == LIGHT
    assert "#f3f5f8" in qapp.styleSheet()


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
    controller.set_brand_mode(True, persist=False)
    assert controller.brand_mode is False
    assert qapp.styleSheet() == application_stylesheet(controller.theme)


def test_joel_themes_are_monochrome_with_readable_traces() -> None:
    for theme, tokens in ((JOEL, JOEL_TOKENS), (JOEL_DARK, JOEL_DARK_TOKENS)):
        palette = theme_trace_palette(theme)

        assert palette[0] == tokens.text == tokens.accent
        assert len(set(palette)) == 8
        assert all(graph_contrast_ratio(color, tokens.plot_bg) >= 4.5 for color in palette)
        assert "border-radius: 8px" not in application_stylesheet(theme)
        assert _status_accent_colors(tokens)["start"][0] == tokens.text
