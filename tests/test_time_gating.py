"""Tests for non-destructive per-measurement / per-group impulse-response time gating."""

from __future__ import annotations

import numpy as np
import pytest

from dms.measure_queue import QueueState
from dms.processing import (
    TimeGate,
    compute_frequency_response,
    cutoff_hz_to_gate_ms,
    deconvolve_sweep,
    frequency_response_from_ir,
    gate_from_geometry,
    gate_ms_to_cutoff_hz,
    generate_log_sweep,
    impulse_response_view_data,
    window_impulse_response,
)
from dms.rnd.models import RnDGroup, RnDMeasurement


def _reflective_recording(fs: int = 48000, delay_ms: float = 12.0, amp: float = 0.5):
    sweep = generate_log_sweep(duration=1.0, fs=fs)
    delay_samples = int(round(delay_ms * 1e-3 * fs))
    tail = np.zeros(int(round(0.3 * fs)), dtype=np.float64)
    direct = np.concatenate([sweep.astype(np.float64), tail])
    reflected = np.concatenate([np.zeros(delay_samples), amp * sweep.astype(np.float64), tail])[
        : direct.size
    ]
    return sweep, direct + reflected


def _keep_sweep(window, recording: np.ndarray, sweep: np.ndarray) -> str:
    (freqs, mag_db), _ = window.measure.analyze_sweep(recording, sweep, with_distortion=True)
    window.measure.queue.pending_curve = (freqs, mag_db)
    window.measure.queue.state = QueueState.PASS_FAIL
    window.measure.on_keep()
    return window._rnd_widget.session.measurements[-1].id


def test_gate_ms_and_cutoff_hz_round_trip_and_validation() -> None:
    assert gate_ms_to_cutoff_hz(5.0) == pytest.approx(200.0)
    assert cutoff_hz_to_gate_ms(200.0) == pytest.approx(5.0)
    assert gate_ms_to_cutoff_hz(cutoff_hz_to_gate_ms(350.0)) == pytest.approx(350.0)

    with pytest.raises(ValueError, match="positive"):
        gate_ms_to_cutoff_hz(0.0)
    with pytest.raises(ValueError, match="positive"):
        gate_ms_to_cutoff_hz(-2.0)
    with pytest.raises(ValueError, match="positive"):
        cutoff_hz_to_gate_ms(0.0)


def test_time_gate_window_kwargs_defaults_and_clamping() -> None:
    assert TimeGate(enabled=False).window_kwargs() == {}

    kwargs = TimeGate(enabled=True, post_ms=5.0, pre_ms=1.0).window_kwargs()
    assert kwargs["post_ms"] == pytest.approx(5.0)
    assert kwargs["pre_ms"] == pytest.approx(1.0)
    assert kwargs["head_taper_ms"] <= kwargs["pre_ms"]
    assert 0.1 <= kwargs["tail_taper_ms"] <= 20.0
    assert kwargs["tail_taper_ms"] < kwargs["post_ms"]


def test_time_gate_rejects_late_reflection_comb_filtering() -> None:
    fs = 48000
    sweep, recording = _reflective_recording(fs=fs, delay_ms=12.0, amp=0.5)

    freqs_ungated, mag_ungated = compute_frequency_response(recording, sweep, fs)
    gate = TimeGate(enabled=True, post_ms=5.0, pre_ms=1.0)
    freqs_gated, mag_gated = compute_frequency_response(
        recording, sweep, fs, **gate.window_kwargs()
    )

    band_ungated = (freqs_ungated >= 500.0) & (freqs_ungated <= 8000.0)
    band_gated = (freqs_gated >= 500.0) & (freqs_gated <= 8000.0)

    assert float(np.ptp(mag_ungated[band_ungated])) > 6.0
    assert float(np.ptp(mag_gated[band_gated])) < 1.0


def test_impulse_response_view_data_aligns_peak_and_shows_reflection() -> None:
    fs = 48000
    sweep, recording = _reflective_recording(fs=fs, delay_ms=12.0, amp=0.5)
    deconv = deconvolve_sweep(recording, sweep, fs)
    times_ms, linear_norm, db_norm = impulse_response_view_data(deconv, pre_ms=5.0, post_ms=25.0)

    peak_idx = int(np.argmin(np.abs(times_ms)))
    assert times_ms[peak_idx] == pytest.approx(0.0)
    assert abs(linear_norm[peak_idx]) == pytest.approx(1.0, abs=1e-6)
    assert db_norm[peak_idx] == pytest.approx(0.0, abs=1e-6)

    refl_window = (times_ms >= 11.5) & (times_ms <= 12.5)
    assert float(np.max(db_norm[refl_window])) == pytest.approx(-6.0, abs=0.8)


def test_per_selection_non_destructive_realtime_gating(make_main_window) -> None:
    window = make_main_window()
    tab = window.measure_tab
    plot = window._plots.single
    rnd = window._rnd_widget

    # No selection -> no gate line and controls disabled.
    assert tab.gate_menu_btn.text() == "Gate ▾"
    assert plot._gate_line is None
    assert tab.time_gate_toggle.isEnabled() is False

    fs = int(window._settings.get("sample_rate"))
    sweep, recording = _reflective_recording(fs=fs, delay_ms=12.0, amp=0.5)
    window.measure.queue.target = 1
    window.measure._active_queue_target = 1
    m_id = _keep_sweep(window, recording, sweep)

    # Measurement is selected with live IR stored; ungated initially.
    assert tab.time_gate_toggle.isEnabled() is True
    assert tab.time_gate_toggle.isChecked() is False
    assert plot._gate_line is None

    _name, freqs_raw, mag_raw, _color = plot._reference_layers[0]
    band = (freqs_raw >= 500.0) & (freqs_raw <= 8000.0)
    assert float(np.ptp(mag_raw[band])) > 6.0

    # Enable gate in real time -> flattens comb-filtering & shows gate line at 200 Hz.
    tab.time_gate_toggle.setChecked(True)
    assert tab.gate_menu_btn.text() == "Gate: 5.0 ms ▾"
    assert plot._gate_line is not None
    assert plot._gate_line.value() == pytest.approx(np.log10(200.0), abs=1e-3)
    _name, freqs_gated, mag_gated, _color = plot._reference_layers[0]
    band_g = (freqs_gated >= 500.0) & (freqs_gated <= 8000.0)
    assert float(np.ptp(mag_gated[band_g])) < 1.5

    # Dragging gate region updates spinboxes, model, and FR cutoff line.
    tab.ir_view_toggle.setChecked(True)
    plot.time_gate_dragged.emit(1.2, 6.5)
    assert tab.time_gate_pre_spin.value() == pytest.approx(1.2, abs=0.05)
    assert tab.time_gate_ms_spin.value() == pytest.approx(6.5, abs=0.05)
    assert plot._gate_line.value() == pytest.approx(np.log10(1000.0 / 6.5), abs=1e-2)

    # Deselecting hides the gate line while keeping the measurement gated.
    rnd._tree.setCurrentItem(None)
    assert plot._gate_line is None
    assert tab.gate_menu_btn.text() == "Gate ▾"
    _name, freqs_still, mag_still, _color = plot._reference_layers[0]
    band_s = (freqs_still >= 500.0) & (freqs_still <= 8000.0)
    assert float(np.ptp(mag_still[band_s])) < 1.5

    # Reselecting and turning gate off restores the full ungated response!
    rnd._select_id(m_id)
    assert plot._gate_line is not None
    tab.time_gate_toggle.setChecked(False)
    assert plot._gate_line is None
    _name, freqs_back, mag_back, _color = plot._reference_layers[0]
    band_b = (freqs_back >= 500.0) & (freqs_back <= 8000.0)
    assert float(np.ptp(mag_back[band_b])) > 6.0


def test_per_group_gating_and_console_commands(make_main_window) -> None:
    window = make_main_window()
    tab = window.measure_tab
    plot = window._plots.single
    rnd = window._rnd_widget

    fs = int(window._settings.get("sample_rate"))
    sweep, recording = _reflective_recording(fs=fs, delay_ms=12.0, amp=0.5)
    deconv = deconvolve_sweep(recording, sweep, fs)
    freqs, mag_db = compute_frequency_response(recording, sweep, fs)

    m1 = RnDMeasurement(
        id="g1m1",
        name="Take 1",
        freqs=freqs,
        mag_db=mag_db,
        metadata={},
        rig="",
        input_device_label="",
        input_channel_index=0,
        input_channel_label="",
        output_device_label="",
        top_visible=True,
    )
    m2 = RnDMeasurement(
        id="g1m2",
        name="Take 2",
        freqs=freqs,
        mag_db=mag_db,
        metadata={},
        rig="",
        input_device_label="",
        input_channel_index=0,
        input_channel_label="",
        output_device_label="",
        top_visible=True,
    )
    group = RnDGroup(id="g1", name="Speaker Queue", visible=True, expanded=True)
    rnd.add_measurement_batch([m1, m2], group=group, inherit_default_hrtf=False)
    rnd.register_deconvolution(m1.id, deconv)
    rnd.register_deconvolution(m2.id, deconv)

    rnd._select_id(group.id)
    window.measure.sync_time_gate()
    assert tab.time_gate_toggle.isEnabled() is True

    # Console commands gate the selected group.
    window.commands.run_console_command("measure gate 4ms")
    assert group.gate_enabled is True
    assert group.gate_post_ms == pytest.approx(4.0)
    assert plot._gate_line is not None
    assert plot._gate_line.value() == pytest.approx(np.log10(250.0), abs=1e-2)

    # Both members in the group are now gated.
    for _name, f, m, _color in plot._reference_layers:
        band = (f >= 500.0) & (f <= 8000.0)
        assert float(np.ptp(m[band])) < 1.5

    # Geometry command also works on the selected group.
    window.commands.run_console_command("measure gate geometry 1.0 1.2 0.8")
    expected_ms = (float(np.sqrt(1.0 + 4.0 * 1.2 * 0.8)) - 1.0) / 343.0 * 1000.0
    assert group.gate_post_ms == pytest.approx(expected_ms, abs=0.05)

    # Turn off via console.
    window.commands.run_console_command("measure gate off")
    assert group.gate_enabled is False
    assert plot._gate_line is None


def test_deconvolve_sweep_rejects_out_of_band_rumble_and_noise() -> None:
    fs = 48000
    sweep = generate_log_sweep(duration=1.0, fs=fs, f_low=20.0, f_high=20000.0)
    t = np.arange(sweep.size) / fs
    rumble = 0.005 * np.sin(2.0 * np.pi * 10.0 * t) + 0.003 * np.sin(2.0 * np.pi * 6.0 * t)
    rng = np.random.default_rng(7)
    recording = (0.03 * sweep + rumble + rng.normal(0.0, 0.0005, size=sweep.size)).astype(
        np.float32
    )
    deconv = deconvolve_sweep(recording, sweep, fs)
    rms = float(np.sqrt(np.mean(deconv.ir**2)))
    peak = float(np.abs(deconv.ir[deconv.peak_index]))
    assert deconv.peak_index == 0
    assert peak / max(rms, 1e-12) > 25.0

    gate = TimeGate(enabled=True, pre_ms=1.0, post_ms=5.8)
    f_g, m_g = frequency_response_from_ir(
        window_impulse_response(deconv, **gate.window_kwargs()), fs, bin_hz_max=0.5
    )
    f_u, m_u = frequency_response_from_ir(window_impulse_response(deconv), fs, bin_hz_max=0.5)
    assert abs(float(np.interp(1000.0, f_g, m_g)) - float(np.interp(1000.0, f_u, m_u))) < 1.0


def test_gate_from_geometry_math_validation_and_clamping() -> None:
    eq = gate_from_geometry(1.0, 1.0)
    expected_reflected = float(np.sqrt(1.0 + 4.0 * 1.0 * 1.0))
    expected_ms = (expected_reflected - 1.0) / 343.0 * 1000.0
    assert eq.reflected_distance_m == pytest.approx(expected_reflected)
    assert eq.reflection_ms == pytest.approx(expected_ms)
    assert eq.gate_ms == pytest.approx(expected_ms)
    assert eq.cutoff_hz == pytest.approx(1000.0 / expected_ms)

    uneq = gate_from_geometry(1.0, 1.2, 0.8)
    expected_uneq = float(np.sqrt(1.0 + 4.0 * 1.2 * 0.8))
    assert uneq.reflected_distance_m == pytest.approx(expected_uneq)

    with pytest.raises(ValueError, match="positive"):
        gate_from_geometry(0.0, 1.0)
    with pytest.raises(ValueError, match="positive"):
        gate_from_geometry(1.0, 0.0)
    with pytest.raises(ValueError, match="exceed mic distance"):
        gate_from_geometry(0.5, 2.0, 0.5)

    tiny = gate_from_geometry(5.0, 0.1)
    assert tiny.gate_ms == pytest.approx(0.5)


def test_model_gate_fields_round_trip_and_backward_compat() -> None:
    freqs = np.array([100.0, 1000.0])
    mag = np.array([0.0, 0.0])
    m = RnDMeasurement(
        name="Gated",
        freqs=freqs,
        mag_db=mag,
        metadata={},
        rig="",
        input_device_label="",
        input_channel_index=0,
        input_channel_label="",
        output_device_label="",
        gate_enabled=True,
        gate_post_ms=4.5,
        gate_pre_ms=0.8,
    )
    m2 = RnDMeasurement.from_dict(m.to_dict())
    assert m2.gate_enabled is True
    assert m2.gate_post_ms == pytest.approx(4.5)
    assert m2.gate_pre_ms == pytest.approx(0.8)

    # Legacy dict without gate fields defaults cleanly.
    legacy = m.to_dict()
    for k in ("gate_enabled", "gate_post_ms", "gate_pre_ms"):
        legacy.pop(k)
    m3 = RnDMeasurement.from_dict(legacy)
    assert m3.gate_enabled is False
    assert m3.gate_post_ms == pytest.approx(5.0)
    assert m3.gate_pre_ms == pytest.approx(1.0)
