"""Unit and UI tests for Room & Decay Analysis (RT60 & Waterfall / CSD)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from dms.decay import (
    WaterfallConfig,
    compute_rt60,
    compute_waterfall,
    schroeder_edc_db,
)
from dms.processing import deconvolve_sweep, generate_log_sweep


def _synthetic_decay_ir(
    rt60_s: float,
    fs: int = 48000,
    duration_s: float = 1.5,
    noise_floor_db: float | None = None,
    seed: int = 42,
) -> np.ndarray:
    """Create a white-noise-modulated exponential decay with exact target ``rt60_s``."""
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * fs))
    t = np.arange(n, dtype=np.float64) / float(fs)
    # 20 * log10(10^(-3 * t / rt60_s)) = -60 * t / rt60_s
    env = np.power(10.0, -3.0 * t / float(rt60_s))
    ir = rng.standard_normal(n) * env
    ir[0] = 1.0
    if noise_floor_db is not None:
        ir += rng.standard_normal(n) * (10.0 ** (noise_floor_db / 20.0))
    return ir


def test_rt60_recovers_known_decay_time_1_3_and_1_1_octave() -> None:
    fs = 48000
    target_rt60 = 0.50
    ir = _synthetic_decay_ir(target_rt60, fs=fs, duration_s=1.8, seed=101)

    res3 = compute_rt60(ir, fs, octave_fraction=3)
    assert res3.octave_fraction == 3
    assert res3.broadband_t30_s is not None
    assert res3.broadband_t20_s is not None
    assert res3.broadband_edt_s is not None
    assert res3.midband_rt60_s is not None
    assert abs(res3.broadband_t30_s - target_rt60) < 0.05
    assert abs(res3.broadband_t20_s - target_rt60) < 0.05
    assert abs(res3.midband_rt60_s - target_rt60) < 0.08
    assert len(res3.edc_curves_db) > 10

    res1 = compute_rt60(ir, fs, octave_fraction=1)
    assert res1.octave_fraction == 1
    assert res1.midband_rt60_s is not None
    assert abs(res1.midband_rt60_s - target_rt60) < 0.08


def test_rt60_handles_background_noise_floor() -> None:
    fs = 48000
    target_rt60 = 0.40
    ir = _synthetic_decay_ir(target_rt60, fs=fs, duration_s=1.6, noise_floor_db=-55.0, seed=7)
    edc_db, snr_db = schroeder_edc_db(ir, fs)
    assert snr_db > 35.0
    assert edc_db[0] == 0.0
    assert edc_db[-1] < -35.0

    res = compute_rt60(ir, fs, octave_fraction=1)
    assert res.broadband_t20_s is not None
    assert abs(res.broadband_t20_s - target_rt60) < 0.08


def test_waterfall_highlights_ringing_resonance_over_time() -> None:
    fs = 48000
    n = int(0.6 * fs)
    t = np.arange(n, dtype=np.float64) / float(fs)
    # Broadband direct impulse + long-ringing 1000 Hz resonance (tau = 60 ms)
    ir = np.zeros(n, dtype=np.float64)
    ir[0] = 1.0
    ir += 0.12 * np.exp(-t / 0.060) * np.sin(2.0 * np.pi * 1000.0 * t)

    cfg = WaterfallConfig(
        f_min=100.0,
        f_max=10000.0,
        time_range_ms=120.0,
        num_slices=20,
        window_ms=40.0,
        db_range=50.0,
        smoothing_fraction=12,
    )
    wf = compute_waterfall(ir, fs, config=cfg)
    assert wf.mag_db.shape == (20, cfg.freq_points)
    assert np.isclose(np.max(wf.mag_db[0]), 0.0, atol=1e-6)
    assert np.min(wf.mag_db) >= -cfg.db_range - 1e-6

    # At a later slice (~60 ms), 1 kHz should tower above 300 Hz and 4 kHz
    late_slice = wf.mag_db[10]
    idx_1k = int(np.argmin(np.abs(wf.freqs - 1000.0)))
    idx_300 = int(np.argmin(np.abs(wf.freqs - 300.0)))
    idx_4k = int(np.argmin(np.abs(wf.freqs - 4000.0)))
    assert late_slice[idx_1k] > late_slice[idx_300] + 15.0
    assert late_slice[idx_1k] > late_slice[idx_4k] + 15.0


def test_decay_works_directly_on_sweep_deconvolution() -> None:
    fs = 48000
    sweep = generate_log_sweep(fs=fs, duration=1.0)
    ir_true = _synthetic_decay_ir(0.35, fs=fs, duration_s=0.6, seed=9)
    # Convolve sweep with short synthetic room IR
    rec = np.convolve(sweep, ir_true)[: len(sweep) + int(0.6 * fs)]
    deconv = deconvolve_sweep(rec, sweep, fs)

    rt60 = compute_rt60(deconv, octave_fraction=1)
    assert rt60.midband_rt60_s is not None
    assert 0.15 < rt60.midband_rt60_s < 0.70

    wf = compute_waterfall(deconv, config=WaterfallConfig(time_range_ms=200.0, num_slices=16))
    assert wf.mag_db.shape[0] == 16
    assert np.all(np.isfinite(wf.mag_db))


def test_decay_dialog_ui_and_png_export(make_main_window, tmp_path: Path) -> None:
    window = make_main_window()
    dlg = window.open_decay_dialog()
    try:
        ir = _synthetic_decay_ir(0.45, fs=48000, duration_s=1.2, seed=5)
        dlg.add_external_ir("Synthetic Room", ir, 48000)

        assert dlg._waterfall_result is not None
        assert dlg._rt60_result is not None
        assert "—" not in dlg.rt60_plot.midband_label.text()

        # Switch presets, toggle 2D spectrogram, switch RT60 resolution, switch themes
        dlg.wf_preset_combo.setCurrentIndex(0)  # Room Bass
        dlg.spectrogram_toggle.setChecked(True)
        dlg.spectrogram_toggle.setChecked(False)
        dlg.rt60_res_combo.setCurrentIndex(1)  # 1/1 Octave
        dlg.apply_theme("light")
        dlg.apply_theme("dark")

        # Export Waterfall PNG
        out_png = tmp_path / "waterfall.png"
        dlg.waterfall_plot.export_png(out_png, scale=1.5)
        assert out_png.exists()
        assert out_png.stat().st_size > 2000
    finally:
        dlg.close()
        dlg.deleteLater()


def _noisy_decay_ir(
    rt60_s: float, noise_db: float, *, fs: int = 48000, seed: int = 0
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(2.5 * fs)
    t = np.arange(n) / fs
    ir = rng.standard_normal(n) * np.power(10.0, -3.0 * t / rt60_s)
    return ir + rng.standard_normal(n) * 10.0 ** (noise_db / 20.0)


def test_rt60_rejects_t20_t30_when_noise_floor_is_too_high() -> None:
    fs = 48000
    # Only ~30 dB of decay above the noise: T20 (needs 35 dB) and T30 (45 dB)
    # must be withheld instead of reported short.
    res = compute_rt60(_noisy_decay_ir(0.30, -30.0, fs=fs), fs, octave_fraction=1)
    mid = (res.band_freqs >= 250.0) & (res.band_freqs <= 4000.0)
    assert np.all(np.isnan(res.t30_s[mid]))
    assert np.all(np.isnan(res.t20_s[mid]))
    assert np.all(res.snr_db[mid] < 35.0)
    # EDT still available and close to the true value.
    assert np.nanmedian(res.edt_s[mid]) == pytest.approx(0.30, rel=0.15)


@pytest.mark.parametrize("noise_db", [-55.0, -45.0])
def test_rt60_noise_compensation_stays_accurate(noise_db: float) -> None:
    fs = 48000
    res = compute_rt60(_noisy_decay_ir(1.0, noise_db, fs=fs, seed=2), fs, octave_fraction=1)
    mid = (res.band_freqs >= 250.0) & (res.band_freqs <= 4000.0)
    assert np.nanmedian(res.t20_s[mid]) == pytest.approx(1.0, rel=0.06)
    assert np.nanmedian(res.best_s[mid]) == pytest.approx(1.0, rel=0.06)


def test_midband_uses_500hz_and_1khz_octaves() -> None:
    fs = 48000
    res = compute_rt60(_noisy_decay_ir(0.6, -70.0, fs=fs, seed=4), fs, octave_fraction=1)
    in_mid = np.isin(res.band_freqs, (500.0, 1000.0))
    assert res.midband_rt60_s == pytest.approx(float(np.mean(res.best_s[in_mid])))
