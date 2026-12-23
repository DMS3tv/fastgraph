"""Sweep deconvolution: IR windowing, harmonic packets, band edges.

The reference system is a linear 2nd-order 40 Hz highpass plus a 2nd-order
15 kHz lowpass, driven by a 2 s / 48 kHz log sweep with 0.5 s of post-silence.
Everything here is pure DSP; nothing touches audio hardware or the UI.
"""

import numpy as np
import pytest
from scipy import signal

from dms.processing import (
    compute_frequency_response,
    deconvolve_sweep,
    frequency_response_from_ir,
    generate_log_sweep,
    harmonic_responses,
    harmonic_time_offsets,
    normalize_at_1khz,
    resample_log_band_average,
    window_impulse_response,
)

FS = 48000
DURATION = 2.0
F_LOW = 20.0
F_HIGH = 20000.0


def _sweep() -> np.ndarray:
    return generate_log_sweep(DURATION, FS, F_LOW, F_HIGH).astype(np.float64)


def _system() -> np.ndarray:
    """Second-order 40 Hz highpass cascaded with a 15 kHz lowpass."""
    return np.vstack(
        [
            signal.butter(2, 40.0, "highpass", fs=FS, output="sos"),
            signal.butter(2, 15000.0, "lowpass", fs=FS, output="sos"),
        ]
    )


def _excitation(sweep: np.ndarray, tail_s: float = 0.5) -> np.ndarray:
    return np.concatenate([sweep, np.zeros(int(round(tail_s * FS)))])


def _record(sweep: np.ndarray, tail_s: float = 0.5) -> np.ndarray:
    return signal.sosfilt(_system(), _excitation(sweep, tail_s))


def _spectral_division(
    recording: np.ndarray,
    sweep: np.ndarray,
    fs: int,
    f_low: float = 20.0,
    f_high: float = 20000.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Regularized spectral division over the whole recording.

    The unwindowed response the application used before IR windowing, kept
    here as the reference the windowed path is checked against.
    """
    sweep64 = sweep.astype(np.float64)
    rec64 = recording.astype(np.float64)
    nfft = int(2 ** np.ceil(np.log2(max(len(sweep64), len(rec64)))))
    SWEEP = np.fft.rfft(sweep64, n=nfft)
    REC = np.fft.rfft(rec64, n=nfft)
    sweep_power = np.abs(SWEEP) ** 2
    eps = max(float(np.max(sweep_power)) * 1e-12, 1e-18)
    H_fr = REC * np.conj(SWEEP) / (sweep_power + eps)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / fs)
    mag_db = 20.0 * np.log10(np.clip(np.abs(H_fr), 1e-12, None))
    mask = (freqs >= f_low) & (freqs <= f_high)
    return freqs[mask], mag_db[mask]


def _plotted_curve(recording: np.ndarray, sweep: np.ndarray, response=compute_frequency_response):
    """The 600-point normalized curve the application would plot."""
    freqs, mag_db = response(recording, sweep, FS, F_LOW, F_HIGH)
    return resample_log_band_average(
        freqs,
        normalize_at_1khz(freqs, mag_db),
        n_points=600,
        f_ref=1000.0,
        f_min=20.0,
        f_max=20000.0,
    )


def _largest_reversal(values: np.ndarray) -> float:
    """How far the curve turns back on itself, in its better direction.

    A monotonically rising segment never dips below its running maximum; a
    falling one never climbs above its running minimum. Taking the smaller of
    the two measures asks only that the segment be monotone *somehow*, which is
    what a band-edge rolloff must be.
    """
    if values.size < 2:
        return 0.0
    falling = float(np.max(values - np.minimum.accumulate(values)))
    rising = float(np.max(np.maximum.accumulate(values) - values))
    return min(falling, rising)


def test_deconvolved_ir_matches_legacy_response_within_0_1_db() -> None:
    sweep = _sweep()
    recording = _record(sweep)

    freqs_win, mag_win = _plotted_curve(recording, sweep)
    freqs_legacy, mag_legacy = _plotted_curve(recording, sweep, response=_spectral_division)

    np.testing.assert_allclose(freqs_win, freqs_legacy)
    band = (freqs_win >= 20.0) & (freqs_win <= 20000.0)
    assert np.max(np.abs(mag_win[band] - mag_legacy[band])) < 0.1


def test_deconvolved_ir_peak_is_near_zero_delay() -> None:
    sweep = _sweep()
    deconv = deconvolve_sweep(_record(sweep), sweep, FS)

    signed = deconv.peak_index
    if signed > deconv.nfft // 2:
        signed -= deconv.nfft
    assert abs(signed) <= 2
    assert deconv.nfft >= 2 * max(sweep.size, deconv.recording_samples)
    assert deconv.sweep_samples == sweep.size
    assert deconv.duration_s == pytest.approx(DURATION)


def test_harmonic_time_offsets_match_farina_formula() -> None:
    offsets = harmonic_time_offsets(
        (1, 2, 3, 4, 5), duration_s=DURATION, f_low=F_LOW, f_high=F_HIGH
    )

    ratio = np.log(F_HIGH / F_LOW)
    assert offsets[1] == 0.0
    for order in (2, 3, 4, 5):
        assert offsets[order] == pytest.approx(DURATION * np.log(order) / ratio, rel=1e-12)
    assert offsets[2] == pytest.approx(0.2007, abs=1e-4)
    assert offsets[2] < offsets[3] < offsets[4] < offsets[5]


def test_window_uses_post_sweep_tail_when_available() -> None:
    sweep = _sweep()
    n_pre = int(round(0.005 * FS))

    short_tail = deconvolve_sweep(_record(sweep, tail_s=0.02), sweep, FS)
    long_tail = deconvolve_sweep(_record(sweep, tail_s=0.5), sweep, FS)

    assert short_tail.available_tail_ms == pytest.approx(20.0)
    short_window = window_impulse_response(short_tail)
    long_window = window_impulse_response(long_tail)

    assert short_window.size == n_pre + int(round(0.020 * FS)) + 1
    assert long_window.size > short_window.size

    no_tail = deconvolve_sweep(_record(sweep, tail_s=0.0), sweep, FS)
    assert no_tail.available_tail_ms == 0.0
    assert window_impulse_response(no_tail).size == no_tail.nfft


def test_window_post_length_capped_below_second_harmonic_delay() -> None:
    sweep = _sweep()
    deconv = deconvolve_sweep(_record(sweep, tail_s=1.0), sweep, FS)

    window = window_impulse_response(deconv)

    delta_t2 = harmonic_time_offsets((2,), duration_s=DURATION, f_low=F_LOW, f_high=F_HIGH)[2]
    expected_post = int(round(0.45 * delta_t2 * FS))
    assert window.size == int(round(0.005 * FS)) + expected_post + 1
    assert expected_post / FS * 1000.0 < 300.0
    assert expected_post < int(round(delta_t2 * FS))


def test_harmonic_responses_recovers_known_h2_h3_levels() -> None:
    sweep = _sweep()
    drive = _excitation(sweep, tail_s=0.3)
    recording = drive + 0.05 * drive**2 + 0.02 * drive**3

    analysis = harmonic_responses(
        deconvolve_sweep(recording, sweep, FS), f_low=F_LOW, f_high=F_HIGH
    )

    band = (analysis.freqs >= 100.0) & (analysis.freqs <= 5000.0)
    assert np.allclose(analysis.orders[2][band], -32.17, atol=0.2)
    assert np.allclose(analysis.orders[3][band], -46.15, atol=0.2)
    assert np.nanmax(analysis.orders[4][band]) < -80.0
    assert np.nanmax(analysis.orders[5][band]) < -80.0

    expected_thd = np.sqrt(10 ** (-32.17 / 10) + 10 ** (-46.15 / 10))
    assert np.allclose(analysis.thd_db[band], 20 * np.log10(expected_thd), atol=0.2)
    assert np.allclose(analysis.thd_percent[band], 100 * expected_thd, atol=0.05)

    assert np.all(np.isnan(analysis.orders[2][analysis.freqs > 10000.0]))
    assert np.all(np.isfinite(analysis.orders[2][analysis.freqs < 9000.0]))
    assert analysis.freqs.size == analysis.linear_db.size == 600


def test_windowing_rejects_harmonic_energy() -> None:
    sweep = _sweep()
    drive = _excitation(sweep)
    system = _system()
    clean = signal.sosfilt(system, drive)
    distorted = signal.sosfilt(system, drive + 0.05 * drive**2 + 0.02 * drive**3)

    freqs, clean_db = _plotted_curve(clean, sweep)
    _, distorted_db = _plotted_curve(distorted, sweep)

    band = (freqs >= 20.0) & (freqs <= 15000.0)
    assert np.max(np.abs(distorted_db[band] - clean_db[band])) < 0.1

    _, clean_raw = _plotted_curve(clean, sweep, response=_spectral_division)
    _, distorted_raw = _plotted_curve(distorted, sweep, response=_spectral_division)
    assert np.max(np.abs(distorted_raw[band] - clean_raw[band])) > 0.2


def test_band_edge_rolloff_has_no_ripple() -> None:
    sweep = _sweep()
    freqs, mag_db = _plotted_curve(_record(sweep), sweep)

    top = freqs >= 18000.0
    bottom = freqs <= 25.0
    assert np.count_nonzero(top) > 5
    assert np.count_nonzero(bottom) > 5
    assert _largest_reversal(mag_db[top]) <= 1.0
    assert _largest_reversal(mag_db[bottom]) <= 1.0


def test_deconvolution_handles_recording_shorter_than_sweep() -> None:
    sweep = _sweep()
    truncated = _record(sweep)[: sweep.size // 2]

    try:
        freqs, mag_db = compute_frequency_response(truncated, sweep, FS, F_LOW, F_HIGH)
    except ValueError:
        return

    assert freqs.size == mag_db.size > 0
    assert np.all(np.isfinite(mag_db))

    deconv = deconvolve_sweep(truncated, sweep, FS)
    assert deconv.available_tail_ms == 0.0
    window = window_impulse_response(deconv)
    band_freqs, band_mag = frequency_response_from_ir(window, FS)
    assert np.all(np.isfinite(band_mag))
    assert band_freqs[0] >= F_LOW


def test_empty_input_is_rejected() -> None:
    with pytest.raises(ValueError):
        deconvolve_sweep(np.zeros(0), _sweep(), FS)


def test_custom_band_uses_band_specific_peak_guard() -> None:
    """Bug #8: _find_linear_peak must use the sweep band, not 20 Hz–20 kHz."""
    from dms.processing import _find_linear_peak

    fs = 48000
    ir = np.zeros(48000, dtype=float)
    ir[0] = 1.0
    ir[int(0.045 * fs)] = 2.0  # 45 ms peak: inside a 100–1000 Hz guard, outside default
    assert _find_linear_peak(ir, fs, duration_s=1.0) == 0
    assert _find_linear_peak(ir, fs, duration_s=1.0, f_low=100.0, f_high=1000.0) == int(0.045 * fs)


def test_compute_frequency_response_honors_custom_band(monkeypatch) -> None:
    """Bug #8: compute_frequency_response forwards f_low/f_high to deconvolution."""
    import dms.processing as processing_module

    real_deconvolve = processing_module.deconvolve_sweep
    seen: dict[str, float] = {}

    def spy(recording, sweep, fs, **kwargs):
        seen.update(kwargs)
        return real_deconvolve(recording, sweep, fs, **kwargs)

    monkeypatch.setattr(processing_module, "deconvolve_sweep", spy)
    fs = 48000
    sweep = generate_log_sweep(duration=1.0, fs=fs, f_low=100.0, f_high=1000.0)
    freqs, mag_db = compute_frequency_response(
        sweep.copy(), sweep, fs, f_low=100.0, f_high=1000.0
    )
    assert seen == {"f_low": 100.0, "f_high": 1000.0}
    in_band = (freqs >= 100.0) & (freqs <= 1000.0)
    assert np.any(in_band)
    assert np.all(np.isfinite(mag_db[in_band]))
