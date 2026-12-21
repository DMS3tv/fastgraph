"""Tests for list-driven Measure tab measurements, auto-grouping, and preference bounds."""

from __future__ import annotations

import numpy as np

from dms.measure_queue import QueueState


def _curve(offset: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    freqs = np.geomspace(20.0, 20000.0, 200)
    mag = np.sin(np.log10(freqs)) + offset
    return freqs, mag


def _keep_single_sweep(window, curve: tuple[np.ndarray, np.ndarray]) -> None:
    window.measure.queue.pending_curve = curve
    window.measure.queue.state = QueueState.PASS_FAIL
    window.measure.on_keep()


def test_single_measurement_added_to_list_and_toggled_by_show(make_main_window) -> None:
    window = make_main_window()
    window.measure.queue.target = 1
    window.measure._active_queue_target = 1
    window.measure._active_queue_group_id = None

    _keep_single_sweep(window, _curve(0.0))

    session = window._rnd_widget.session
    assert len(session.measurements) == 1
    assert len(session.groups) == 0
    assert len(session.ungrouped_order) == 1
    measurement = session.measurements[0]
    assert measurement.top_visible is True

    # Drawn via sidebar overlays, not duplicated in _kept_curves.
    assert window._plots.single._kept_curves == []
    assert [entry[0] for entry in window._plots.single._reference_layers] == [measurement.name]

    # Toggling Show off hides it from the Measure graph.
    window._rnd_widget._set_measurement_field("top_visible", measurement.id, False)
    assert window._plots.single._reference_layers == []

    # Toggling Show back on restores it on the Measure graph.
    window._rnd_widget._set_measurement_field("top_visible", measurement.id, True)
    assert [entry[0] for entry in window._plots.single._reference_layers] == [measurement.name]


def test_queue_measurements_auto_group_and_toggle_together(make_main_window) -> None:
    window = make_main_window()
    window.measure.start_next_sweep = lambda **_kwargs: None

    # Queue 1 of 2 measurements.
    window.measure.queue.target = 2
    window.measure.queue.index = 0
    window.measure._active_queue_target = 2
    window.measure._active_queue_group_id = None
    _keep_single_sweep(window, _curve(0.0))
    _keep_single_sweep(window, _curve(1.0))

    session = window._rnd_widget.session
    assert len(session.groups) == 1
    group1 = session.groups[0]
    assert len(group1.measurement_ids) == 2
    assert len(session.ungrouped_order) == 0
    assert len(window._plots.single._reference_layers) == 2

    # Queue 2 of 2 measurements creates a second group.
    window.measure.queue.target = 2
    window.measure.queue.index = 0
    window.measure._active_queue_target = 2
    window.measure._active_queue_group_id = None
    _keep_single_sweep(window, _curve(2.0))
    _keep_single_sweep(window, _curve(3.0))

    assert len(session.groups) == 2
    group2 = session.groups[1]
    assert len(group2.measurement_ids) == 2
    assert len(window._plots.single._reference_layers) == 4

    # Toggling group 1 Show off hides only group 1's measurements.
    window._rnd_widget._set_group_field("visible", group1.id, False)
    assert len(window._plots.single._reference_layers) == 2

    # Enabling Var on group 2 switches it to a shaded variation band.
    window._rnd_widget._set_group_field("variation_enabled", group2.id, True)
    assert len(window._plots.single._reference_layers) == 0
    assert len(window._plots.single._reference_bands) == 1


def test_undo_removes_measurement_and_empty_queue_group(make_main_window) -> None:
    window = make_main_window()
    window.measure.start_next_sweep = lambda **_kwargs: None
    window.measure.queue.target = 2
    window.measure.queue.index = 0
    window.measure._active_queue_target = 2
    window.measure._active_queue_group_id = None

    _keep_single_sweep(window, _curve(0.0))
    window.measure.cancel_queue()
    assert len(window._rnd_widget.session.groups) == 1
    assert len(window._rnd_widget.session.measurements) == 1

    window.measure.undo_last_measurement()
    assert len(window._rnd_widget.session.measurements) == 0
    assert len(window._rnd_widget.session.groups) == 0
    assert window._plots.single._reference_layers == []


def test_no_clear_all_button_on_measure_tab(make_main_window) -> None:
    window = make_main_window()
    assert not hasattr(window.measure_tab, "clear_btn")


def test_measure_preference_bounds_toggle_and_persistence(make_main_window) -> None:
    window = make_main_window()
    assert window.measure_tab.bounds_toggle.isChecked() is False
    assert window._plots.single._bounds_items == []

    window.measure_tab.bounds_toggle.setChecked(True)
    assert window._settings.get("measure_preference_bounds") is True
    assert len(window._plots.single._bounds_items) > 0

    window.measure_tab.bounds_toggle.setChecked(False)
    assert window._settings.get("measure_preference_bounds") is False
    assert window._plots.single._bounds_items == []

    # Restores preference bounds state on startup from saved settings.
    window2 = make_main_window(settings={"measure_preference_bounds": True})
    assert window2.measure_tab.bounds_toggle.isChecked() is True
    assert len(window2._plots.single._bounds_items) > 0
