"""Delta view must behave consistently across every two-channel viewport.

Issue #26: in two-channel mode the delta view used to replace only the active
bottom viewport's curve; the other viewports kept their averages, the pane
titles still said Average, and the delta panes kept the response aspect lock.
These tests pin the fixed contract: both bottom channels and the combined
view show measurement − target, titles say Delta, the delta geometry matches
the single-channel delta view, and exports keep carrying the raw average.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyqtgraph as pg
import pytest

from dms.processing import DEFAULT_SMOOTHING, smooth_fractional_octave
from dms.two_channel import TwoChannelCurvePair

_DELTA_Y_LIMIT_DB = 12.0
_KEYS = ("channel_1", "channel_2", "combined")


def _two_channel_window(make_main_window, bottom_mode: str = "separate"):
    return make_main_window(
        settings={
            "measure_two_channel_enabled": True,
            "measure_two_channel_bottom_mode": bottom_mode,
        }
    )


def _kept_pairs() -> list[TwoChannelCurvePair]:
    freqs = np.geomspace(20.0, 20000.0, 240)
    return [
        TwoChannelCurvePair(
            channel_1=(freqs, np.linspace(-2.0, 4.0, freqs.size) + 2.0),
            channel_2=(freqs, np.linspace(1.0, -3.0, freqs.size) - 1.0),
        )
    ]


def _enable_delta(window) -> None:
    target_freqs = np.geomspace(20.0, 20000.0, 240)
    window.measure_compare._measure_target = (
        target_freqs,
        np.zeros(target_freqs.size),
    )
    window.measure_compare._delta_view_action.setChecked(True)


def _redrawn(window) -> None:
    window.measure.refresh()


def _drawn_curve(pane):
    traces = [item for item in pane._items if isinstance(item, pg.PlotDataItem)]
    assert traces, "pane drew no curve"
    return traces[-1].getData()


def _displayed_average(window, key: str):
    """The smoothed average the controller feeds to the pane (no HRTF here)."""
    raw = window.measure.two_channel_averages.get(key)
    assert isinstance(raw, tuple)
    freqs, values = raw
    return smooth_fractional_octave(freqs, values, fraction=DEFAULT_SMOOTHING)


def _expected_delta(window, key: str):
    delta = window.measure_compare.delta_result(_displayed_average(window, key))
    assert delta is not None
    return delta.freqs, delta.delta_db


def _bottom_panes(window):
    two = window._plots.two
    return {"channel_1": two._bottom_1, "channel_2": two._bottom_2, "combined": two._combined}


def test_delta_view_replaces_both_bottom_channels_and_combined(make_main_window) -> None:
    window = _two_channel_window(make_main_window)
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    _enable_delta(window)
    _redrawn(window)

    panes = _bottom_panes(window)
    for key in _KEYS:
        freqs, values = _drawn_curve(panes[key])
        expected_freqs, expected_values = _expected_delta(window, key)
        np.testing.assert_allclose(values, expected_values, atol=1e-9)
        assert len(freqs) == len(expected_freqs)


def test_delta_view_titles_say_delta_in_separate_mode(make_main_window) -> None:
    window = _two_channel_window(make_main_window)
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    _enable_delta(window)
    _redrawn(window)

    panes = _bottom_panes(window)
    titles = {key: pane.plot.getPlotItem().titleLabel.text for key, pane in panes.items()}
    assert "Delta" in titles["channel_1"] and "Average" not in titles["channel_1"]
    assert "Delta" in titles["channel_2"] and "Average" not in titles["channel_2"]
    assert "Delta" in titles["combined"] and "Average" not in titles["combined"]


def test_delta_panes_release_the_response_aspect_lock(make_main_window) -> None:
    window = _two_channel_window(make_main_window)
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    _enable_delta(window)
    _redrawn(window)

    for key, pane in _bottom_panes(window).items():
        view_box = pane.plot.getViewBox()
        assert view_box.state["aspectLocked"] is False, key
        low, high = pane.plot.viewRange()[1]
        assert low == pytest.approx(-_DELTA_Y_LIMIT_DB, abs=1e-6)
        assert high == pytest.approx(_DELTA_Y_LIMIT_DB, abs=1e-6)


def test_delta_view_beats_variation_and_selection(make_main_window) -> None:
    """Delta replaces the variation band on every pane, whatever is selected."""
    window = _two_channel_window(make_main_window)
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    window.measure_tab.variation_toggle.setChecked(True)
    window._plots.two.set_selection("channel_2")
    _enable_delta(window)
    _redrawn(window)

    panes = _bottom_panes(window)
    for key in _KEYS:
        _freqs, values = _drawn_curve(panes[key])
        _expected_freqs, expected_values = _expected_delta(window, key)
        np.testing.assert_allclose(values, expected_values, atol=1e-9)
        title = panes[key].plot.getPlotItem().titleLabel.text
        assert "Variation" not in title


def test_delta_off_restores_average_titles_lock_and_curves(make_main_window) -> None:
    window = _two_channel_window(make_main_window)
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    _enable_delta(window)
    _redrawn(window)
    window.measure_compare._delta_view_action.setChecked(False)
    _redrawn(window)

    for key, pane in _bottom_panes(window).items():
        title = pane.plot.getPlotItem().titleLabel.text
        assert "Average" in title and "Delta" not in title
        assert pane.plot.getViewBox().state["aspectLocked"] == 25.0
        _freqs, values = _drawn_curve(pane)
        displayed = _displayed_average(window, key)
        np.testing.assert_allclose(values, displayed[1], atol=1e-9)


def test_combined_mode_delta_does_not_depend_on_selection(make_main_window) -> None:
    """In combined mode every viewport keeps its own delta, not just the active one."""
    window = _two_channel_window(make_main_window, bottom_mode="combined")
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    _enable_delta(window)
    _redrawn(window)
    window._plots.two.set_selection("channel_1")
    _redrawn(window)

    for key, pane in _bottom_panes(window).items():
        _freqs, values = _drawn_curve(pane)
        _expected_freqs, expected_values = _expected_delta(window, key)
        np.testing.assert_allclose(values, expected_values, atol=1e-9)


def test_export_average_ignores_delta_view(make_main_window, tmp_path: Path) -> None:
    """Export keeps carrying the raw average, like single-channel delta view."""
    window = _two_channel_window(make_main_window)
    window.measure.two_channel_pairs = _kept_pairs()
    window.measure.recompute_two_channel_results()
    _enable_delta(window)
    _redrawn(window)

    output = tmp_path / "average.txt"
    window.measure_io.export_average(str(output))

    rows = [
        line
        for line in output.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("*")
    ]
    exported = np.loadtxt(rows)
    displayed = window.measure.bottom_curve_for_display()
    assert displayed is not None
    np.testing.assert_allclose(exported[:, 0], displayed[0], atol=1e-3)
    np.testing.assert_allclose(exported[:, 1], displayed[1], atol=1e-5)
    for key in _KEYS:
        _freqs, values = _drawn_curve(_bottom_panes(window)[key])
        assert not np.allclose(values, exported[:, 1], atol=1e-3), key
