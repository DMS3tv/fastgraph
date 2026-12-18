"""The user-facing harmonic distortion overlay."""

import numpy as np

from dms.processing import HarmonicAnalysis, generate_log_sweep
from dms.theme_colors import VALID_THEMES
from dms.ui.dual_plot_widget import DualPlotWidget, _smooth_distortion_curve


def _analysis() -> HarmonicAnalysis:
    freqs = np.array([100.0, 1000.0, 10000.0])
    thd = np.array([-40.0, -50.0, -60.0])
    return HarmonicAnalysis(
        freqs=freqs,
        linear_db=np.zeros(freqs.size),
        orders={2: thd, 3: thd - 5.0},
        thd_db=thd,
        thd_percent=np.array([1.0, 0.5, 0.25]),
    )


def test_distortion_toggle_is_visible_and_saves_setting(make_main_window) -> None:
    window = make_main_window()
    toggle = window.measure_tab.distortion_toggle

    assert not toggle.isHidden()
    assert not toggle.isChecked()

    toggle.setChecked(True)
    assert window._settings.get("measure_distortion_overlay") is True


def test_distortion_toggle_restores_setting_and_draws_overlay(make_main_window) -> None:
    window = make_main_window(settings={"measure_distortion_overlay": True})
    toggle = window.measure_tab.distortion_toggle
    plots = window._plots.single

    assert toggle.isChecked()
    assert "20 dB SNR" in toggle.toolTip()

    window.measure.kept_distortion = _analysis()
    window.measure.refresh()
    assert len(plots._distortion_items) == 3
    assert plots._distortion_vb is not None

    toggle.setChecked(False)
    assert plots._distortion_items == []
    assert plots._last_distortion is None
    assert window._settings.get("measure_distortion_overlay") is False


def test_distortion_is_single_channel_and_snr_gated(make_main_window) -> None:
    window = make_main_window(
        settings={
            "measure_two_channel_enabled": True,
            "measure_distortion_overlay": True,
        }
    )
    toggle = window.measure_tab.distortion_toggle
    window.measure.queue.last_timing_quality = (1.0, 1.0, 0.0, 40.0)

    assert toggle.isHidden()
    assert toggle.isChecked()
    assert not window.measure.distortion_analysis_allowed()

    window.measure_tab.two_channel_toggle.setChecked(False)
    window.measure.queue.last_timing_quality = (1.0, 1.0, 0.0, 40.0)
    assert not toggle.isHidden()
    assert window.measure.distortion_analysis_allowed()

    window.measure.queue.last_timing_quality = (1.0, 1.0, 0.0, 19.0)
    assert not window.measure.distortion_analysis_allowed()


def test_rnd_sweep_does_not_feed_the_measure_overlay(make_main_window) -> None:
    window = make_main_window(settings={"measure_distortion_overlay": True})
    window.measure.queue.last_timing_quality = (1.0, 1.0, 0.0, 40.0)
    assert window.measure.distortion_analysis_allowed()
    fs = int(window._settings.get("sample_rate"))
    sweep = generate_log_sweep(1.0, fs)
    recording = np.concatenate([sweep, np.zeros(fs // 2)])

    window.rnd._on_rnd_sweep_finished(recording, sweep)

    assert window.measure.queue.pending_curve is not None
    assert window.measure.queue.last_distortion is None
    window.measure.refresh()
    assert window._plots.single._distortion_items == []


def test_two_channel_mode_saves_the_switch_checked_state(make_main_window) -> None:
    window = make_main_window(settings={"measure_two_channel_enabled": True})
    toggle = window.measure_tab.distortion_toggle

    toggle.setChecked(True)

    assert window._settings.get("measure_distortion_overlay") is True


def test_distortion_styles_are_distinct_in_every_theme(qapp) -> None:
    widget = DualPlotWidget()
    try:
        freqs = np.array([100.0, 1000.0, 10000.0])
        series = {name: np.array([-40.0, -50.0, -60.0]) for name in ("THD", "H2", "H3")}
        for theme in VALID_THEMES:
            widget.apply_theme(theme)
            widget.set_distortion_overlay(freqs, series)
            pens = [item.opts["pen"] for item in widget._distortion_items]
            assert len({pen.color().name() for pen in pens}) == 3, theme
            assert len({pen.style() for pen in pens}) == 3, theme
    finally:
        widget.deleteLater()


def test_h3_smoothing_preserves_gaps_and_source_data() -> None:
    freqs = np.logspace(np.log10(20.0), np.log10(20000.0), 600)
    values = np.full(freqs.size, np.nan)
    values[100:500] = np.random.default_rng(4).normal(-80.0, 10.0, 400)
    original = values.copy()

    smoothed = _smooth_distortion_curve(freqs, values)

    assert np.array_equal(np.isnan(smoothed), np.isnan(values))
    assert np.array_equal(values, original, equal_nan=True)
    assert np.nanstd(np.diff(smoothed[100:500])) < np.nanstd(np.diff(values[100:500]))
