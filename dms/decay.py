"""Room & decay analysis: ISO 3382-1 RT60 (EDT/T20/T30) and Waterfall / CSD."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal as sp_signal

from dms.processing import SweepDeconvolution, smooth_fractional_octave

OCTAVE_1_BANDS_HZ: tuple[float, ...] = (
    63.0,
    125.0,
    250.0,
    500.0,
    1000.0,
    2000.0,
    4000.0,
    8000.0,
)

OCTAVE_3_BANDS_HZ: tuple[float, ...] = (
    50.0,
    63.0,
    80.0,
    100.0,
    125.0,
    160.0,
    200.0,
    250.0,
    315.0,
    400.0,
    500.0,
    630.0,
    800.0,
    1000.0,
    1250.0,
    1600.0,
    2000.0,
    2500.0,
    3150.0,
    4000.0,
    5000.0,
    6300.0,
    8000.0,
    10000.0,
)


@dataclass(frozen=True)
class Rt60Result:
    """ISO 3382-1 reverberation time metrics per frequency band."""

    band_freqs: np.ndarray
    edt_s: np.ndarray
    t20_s: np.ndarray
    t30_s: np.ndarray
    best_s: np.ndarray  # T30 when valid, else T20, else EDT
    snr_db: np.ndarray  # decay range above the noise floor (dB)
    r2: np.ndarray
    edc_time_ms: np.ndarray
    edc_curves_db: dict[float, np.ndarray]
    octave_fraction: int
    broadband_edt_s: float | None
    broadband_t20_s: float | None
    broadband_t30_s: float | None
    midband_rt60_s: float | None


@dataclass(frozen=True)
class WaterfallConfig:
    """Parameters controlling Cumulative Spectral Decay (CSD) / Waterfall computation."""

    f_min: float = 20.0
    f_max: float = 20000.0
    time_range_ms: float = 300.0
    num_slices: int = 36
    window_ms: float = 100.0
    rise_ms: float = 2.0
    db_range: float = 45.0
    smoothing_fraction: int | None = 12
    freq_points: int = 220

    def validated(self, fs: int = 48000) -> WaterfallConfig:
        nyq_cap = min(22000.0, 0.45 * float(fs))
        f_min = max(10.0, min(nyq_cap * 0.5, float(self.f_min)))
        f_max = max(f_min * 1.5, min(nyq_cap, float(self.f_max)))
        time_range_ms = max(2.0, min(2000.0, float(self.time_range_ms)))
        num_slices = max(6, min(120, int(self.num_slices)))
        window_ms = max(2.0, min(1000.0, float(self.window_ms)))
        rise_ms = max(0.1, min(window_ms * 0.25, float(self.rise_ms)))
        db_range = max(15.0, min(90.0, float(self.db_range)))
        smoothing = (
            int(self.smoothing_fraction)
            if self.smoothing_fraction is not None and int(self.smoothing_fraction) > 0
            else None
        )
        freq_points = max(64, min(600, int(self.freq_points)))
        return WaterfallConfig(
            f_min=f_min,
            f_max=f_max,
            time_range_ms=time_range_ms,
            num_slices=num_slices,
            window_ms=window_ms,
            rise_ms=rise_ms,
            db_range=db_range,
            smoothing_fraction=smoothing,
            freq_points=freq_points,
        )


@dataclass(frozen=True)
class WaterfallResult:
    """Computed Cumulative Spectral Decay surface."""

    freqs: np.ndarray
    times_ms: np.ndarray
    mag_db: np.ndarray  # shape: (num_slices, len(freqs)), peak-normalized to 0 dB
    peak_db: float
    db_range: float


def extract_causal_ir(
    ir_or_deconv: SweepDeconvolution | np.ndarray,
    fs: int | None = None,
    *,
    max_duration_s: float = 2.5,
) -> tuple[np.ndarray, int]:
    """Extract a clean causal impulse response starting at the direct-sound peak.

    For a circular ``SweepDeconvolution``, rotates ``peak_index`` to index 0 and
    truncates before the harmonic-distortion region at the end of the buffer.
    """
    if isinstance(ir_or_deconv, SweepDeconvolution):
        sample_rate = int(ir_or_deconv.fs)
        rolled = np.roll(
            np.asarray(ir_or_deconv.ir, dtype=np.float64), -int(ir_or_deconv.peak_index)
        )
        # Stay well clear of negative-time Farina harmonic distortion packets
        safe_limit = max(64, len(rolled) // 2)
        max_samples = min(safe_limit, int(round(max_duration_s * sample_rate)))
        return rolled[:max_samples].copy(), sample_rate

    if fs is None or int(fs) <= 0:
        raise ValueError("fs must be provided when passing a raw impulse response array")
    sample_rate = int(fs)
    raw = np.asarray(ir_or_deconv, dtype=np.float64).ravel()
    if len(raw) == 0:
        return np.zeros(0, dtype=np.float64), sample_rate
    peak_idx = int(np.argmax(np.abs(raw)))
    max_samples = int(round(max_duration_s * sample_rate))
    return raw[peak_idx : peak_idx + max_samples].copy(), sample_rate


# Minimum decay range above the noise floor each metric needs. ISO 3382-2
# asks for the noise floor to sit at least 10 dB below the bottom of the
# evaluation range: EDT ends at -10 dB, T20 at -25 dB, T30 at -35 dB.
_MIN_RANGE_EDT_DB = 20.0
_MIN_RANGE_T20_DB = 35.0
_MIN_RANGE_T30_DB = 45.0

# Midband reverberation time T_mid averages the 500 Hz and 1 kHz octaves; in
# 1/3-octave mode those octaves span the 400 Hz to 1.25 kHz bands.
_MIDBAND_LOW_HZ = 355.0
_MIDBAND_HIGH_HZ = 1410.0


@dataclass(frozen=True)
class _DecayAnalysis:
    """Noise-compensated Schroeder curve plus where the decay meets the noise."""

    edc_db: np.ndarray
    decay_range_db: float  # start-of-decay level above the noise floor (dB)
    cross_index: int  # sample where the decay reaches the noise floor


def _block_envelope(energy: np.ndarray, fs: int, block: int) -> tuple[np.ndarray, np.ndarray]:
    block = max(1, int(block))
    count = len(energy) // block
    if count == 0:
        return np.zeros(0), np.zeros(0)
    env = energy[: count * block].reshape(count, block).mean(axis=1)
    times = (np.arange(count, dtype=np.float64) + 0.5) * block / float(fs)
    return times, env


def _fit_line(x: np.ndarray, y: np.ndarray) -> tuple[float, float] | None:
    if len(x) < 2:
        return None
    slope, intercept = np.polyfit(x, y, 1)
    if not np.isfinite(slope) or slope >= -1e-6:
        return None
    return float(slope), float(intercept)


def _analyze_decay(band_ir: np.ndarray, fs: int) -> _DecayAnalysis:
    """Lundeby-style noise-floor detection with Schroeder tail compensation.

    Iteratively estimates the noise floor and the late-decay slope on a
    block-averaged energy envelope, finds where the decay crosses the noise,
    integrates backwards only up to that point, and adds the modelled energy
    of the decay beyond it so the curve is not bent down by truncation.
    """
    h = np.asarray(band_ir, dtype=np.float64)
    n = len(h)
    energy = h * h
    ref = float(np.max(energy)) if n else 0.0
    if n < 16 or ref <= 1e-30:
        return _DecayAnalysis(np.full(n, -120.0), 0.0, n)

    tail_start = int(n * 0.9)
    noise = max(float(np.mean(energy[tail_start:])), ref * 1e-15)

    def to_db(values: np.ndarray | float) -> np.ndarray | float:
        return 10.0 * np.log10(np.maximum(values, 1e-30) / ref)

    times, env = _block_envelope(energy, fs, int(round(0.010 * fs)))
    if len(env) < 4:
        times, env = _block_envelope(energy, fs, max(1, n // 8))
    env_db = to_db(env)
    noise_db = float(to_db(noise))
    peak_block = int(np.argmax(env_db))
    start_level_db = float(env_db[peak_block])

    cross_t = n / float(fs)
    fit = None
    after = np.flatnonzero(env_db[peak_block:] <= noise_db + 10.0)
    stop = peak_block + int(after[0]) if len(after) else len(env_db)
    if stop - peak_block >= 2:
        fit = _fit_line(times[peak_block:stop], env_db[peak_block:stop])
    if fit is not None:
        slope, intercept = fit
        cross_t = (noise_db - intercept) / slope
        for _ in range(6):
            # About five envelope blocks per 10 dB of decay.
            block = int(round((10.0 / -slope) / 5.0 * fs))
            block = max(int(0.001 * fs), min(block, max(1, n // 8)))
            times, env = _block_envelope(energy, fs, block)
            env_db = to_db(env)
            # Noise: from 10 dB of decay past the crossing to the end, but
            # always at least the last 10 % of the response.
            noise_start = int((cross_t + 10.0 / -slope) * fs)
            noise_start = max(0, min(noise_start, tail_start))
            noise = max(float(np.mean(energy[noise_start:])), ref * 1e-15)
            noise_db = float(to_db(noise))
            # Late decay: from 25 dB down to 5 dB above the noise.
            peak_block = int(np.argmax(env_db))
            seg = env_db[peak_block:]
            hi_idx = np.flatnonzero(seg <= min(noise_db + 25.0, float(seg[0])))
            lo_idx = np.flatnonzero(seg <= noise_db + 5.0)
            if len(hi_idx) == 0:
                break
            i0 = peak_block + int(hi_idx[0])
            i1 = peak_block + int(lo_idx[0]) if len(lo_idx) else len(env_db)
            new_fit = _fit_line(times[i0:i1], env_db[i0:i1])
            if new_fit is None:
                break
            slope, intercept = new_fit
            new_cross = (noise_db - intercept) / slope
            converged = abs(new_cross - cross_t) < 0.001
            cross_t = new_cross
            if converged:
                break

    cross = int(round(cross_t * fs))
    cross = max(min(n, int(round(0.010 * fs))), min(n, cross))
    decay_range_db = max(0.0, start_level_db - noise_db)

    tail_sum = np.cumsum(energy[:cross][::-1])[::-1]
    compensation = 0.0
    tail_model = np.zeros(0)
    if fit is not None and cross < n:
        # Energy per sample follows ref * 10^((intercept + slope * t) / 10).
        k = slope * np.log(10.0) / 10.0
        level_at_cross = ref * 10.0 ** ((intercept + slope * cross / fs) / 10.0)
        compensation = level_at_cross * fs / -k
        t_after = np.arange(n - cross, dtype=np.float64) / float(fs)
        tail_model = compensation * np.exp(k * t_after)
    edc = np.empty(n, dtype=np.float64)
    edc[:cross] = tail_sum + compensation
    if cross < n:
        edc[cross:] = tail_model if len(tail_model) else max(float(energy[cross - 1]), 1e-30)
    e0 = max(float(edc[0]), 1e-30)
    edc_db = 10.0 * np.log10(np.maximum(edc / e0, 1e-12))
    return _DecayAnalysis(edc_db, float(decay_range_db), int(cross))


def schroeder_edc_db(
    band_ir: np.ndarray,
    fs: int,
) -> tuple[np.ndarray, float]:
    """Noise-compensated Schroeder decay curve (dB) and decay range above noise (dB)."""
    analysis = _analyze_decay(band_ir, fs)
    return analysis.edc_db, analysis.decay_range_db


def _fit_decay_interval(
    edc_db: np.ndarray,
    fs: int,
    start_db: float,
    end_db: float,
) -> tuple[float, float, int]:
    """Fit ``edc_db`` between ``start_db`` and ``end_db``; return ``(rt60_s, r2, end_index)``."""
    nan = float("nan")
    idx_start = np.flatnonzero(edc_db <= start_db)
    idx_end = np.flatnonzero(edc_db <= end_db)
    if len(idx_start) == 0 or len(idx_end) == 0:
        return nan, nan, -1
    i0 = int(idx_start[0])
    i1 = int(idx_end[0])
    if i1 <= i0 + 4:
        return nan, nan, i1

    t = np.arange(i0, i1 + 1, dtype=np.float64) / float(fs)
    y = edc_db[i0 : i1 + 1]
    t_mean = float(np.mean(t))
    y_mean = float(np.mean(y))
    dt = t - t_mean
    dy = y - y_mean
    denom = float(np.sum(dt * dt))
    if denom <= 1e-18:
        return nan, nan, i1

    slope = float(np.sum(dt * dy)) / denom  # dB / s (negative for decay)
    if slope >= -1e-6:
        return nan, nan, i1

    y_pred = y_mean + slope * dt
    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_tot = float(np.sum(dy * dy))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-18 else 0.0
    rt60 = -60.0 / slope
    if not np.isfinite(rt60) or rt60 <= 0.0 or rt60 > 30.0:
        return nan, nan, i1
    return float(rt60), float(max(0.0, min(1.0, r2))), i1


def _gated_metric(
    analysis: _DecayAnalysis, fs: int, start_db: float, end_db: float, min_range_db: float
) -> tuple[float, float]:
    """RT60 for one evaluation range, or NaN when the decay is too close to the noise."""
    rt60, r2, end_index = _fit_decay_interval(analysis.edc_db, fs, start_db, end_db)
    if (
        not np.isfinite(rt60)
        or analysis.decay_range_db < min_range_db
        or end_index < 0
        or end_index > analysis.cross_index
    ):
        return float("nan"), float("nan")
    return rt60, r2


def compute_rt60(
    ir_or_deconv: SweepDeconvolution | np.ndarray,
    fs: int | None = None,
    *,
    octave_fraction: int = 3,
    max_duration_s: float = 2.5,
) -> Rt60Result:
    """Compute ISO 3382-1 EDT, T20, T30 and the best available value per band.

    Each metric is reported only when the band's decay range above the noise
    floor covers its evaluation range plus a 10 dB margin, and the fit ends
    before the decay reaches the noise. ``best_s`` is T30 when valid, else
    T20, else EDT.
    """
    h, sample_rate = extract_causal_ir(ir_or_deconv, fs, max_duration_s=max_duration_s)
    frac = 1 if int(octave_fraction) == 1 else 3
    raw_bands = OCTAVE_1_BANDS_HZ if frac == 1 else OCTAVE_3_BANDS_HZ
    nyq = 0.5 * float(sample_rate)
    half_step = 2.0 ** (1.0 / (2.0 * float(frac)))
    bands = np.array([f for f in raw_bands if f * half_step < 0.92 * nyq], dtype=np.float64)

    n_bands = len(bands)
    edt_s = np.full(n_bands, np.nan, dtype=np.float64)
    t20_s = np.full(n_bands, np.nan, dtype=np.float64)
    t30_s = np.full(n_bands, np.nan, dtype=np.float64)
    best_s = np.full(n_bands, np.nan, dtype=np.float64)
    range_arr = np.full(n_bands, np.nan, dtype=np.float64)
    r2_arr = np.full(n_bands, np.nan, dtype=np.float64)

    # Downsampled time axis for storing displayable Schroeder EDC curves (~400 points)
    n_samples = len(h)
    edc_points = min(n_samples, 400) if n_samples > 0 else 0
    edc_indices = (
        np.linspace(0, n_samples - 1, edc_points, dtype=np.int64)
        if edc_points > 0
        else np.array([], dtype=np.int64)
    )
    edc_time_ms = edc_indices.astype(np.float64) / float(sample_rate) * 1000.0
    edc_curves: dict[float, np.ndarray] = {}

    if n_samples < 32:
        return Rt60Result(
            band_freqs=bands,
            edt_s=edt_s,
            t20_s=t20_s,
            t30_s=t30_s,
            best_s=best_s,
            snr_db=range_arr,
            r2=r2_arr,
            edc_time_ms=edc_time_ms,
            edc_curves_db=edc_curves,
            octave_fraction=frac,
            broadband_edt_s=None,
            broadband_t20_s=None,
            broadband_t30_s=None,
            midband_rt60_s=None,
        )

    bb = _analyze_decay(h, sample_rate)
    bb_edt, _ = _gated_metric(bb, sample_rate, 0.0, -10.0, _MIN_RANGE_EDT_DB)
    bb_t20, _ = _gated_metric(bb, sample_rate, -5.0, -25.0, _MIN_RANGE_T20_DB)
    bb_t30, _ = _gated_metric(bb, sample_rate, -5.0, -35.0, _MIN_RANGE_T30_DB)

    for i, fc in enumerate(bands):
        lo = max(10.0, fc / half_step) / nyq
        hi = min(0.96, (fc * half_step) / nyq)
        if hi <= lo + 1e-4:
            continue
        sos = sp_signal.butter(4, [lo, hi], btype="bandpass", output="sos")
        filtered = sp_signal.sosfilt(sos, h)
        analysis = _analyze_decay(filtered, sample_rate)
        range_arr[i] = analysis.decay_range_db
        if len(edc_indices) > 0:
            edc_curves[float(fc)] = analysis.edc_db[edc_indices]

        edt_s[i], edt_r2 = _gated_metric(analysis, sample_rate, 0.0, -10.0, _MIN_RANGE_EDT_DB)
        t20_s[i], t20_r2 = _gated_metric(analysis, sample_rate, -5.0, -25.0, _MIN_RANGE_T20_DB)
        t30_s[i], t30_r2 = _gated_metric(analysis, sample_rate, -5.0, -35.0, _MIN_RANGE_T30_DB)

        if np.isfinite(t30_s[i]):
            best_s[i], r2_arr[i] = t30_s[i], t30_r2
        elif np.isfinite(t20_s[i]):
            best_s[i], r2_arr[i] = t20_s[i], t20_r2
        elif np.isfinite(edt_s[i]):
            best_s[i], r2_arr[i] = edt_s[i], edt_r2

    mid_mask = (bands >= _MIDBAND_LOW_HZ) & (bands <= _MIDBAND_HIGH_HZ) & np.isfinite(best_s)
    midband = float(np.mean(best_s[mid_mask])) if np.any(mid_mask) else None

    return Rt60Result(
        band_freqs=bands,
        edt_s=edt_s,
        t20_s=t20_s,
        t30_s=t30_s,
        best_s=best_s,
        snr_db=range_arr,
        r2=r2_arr,
        edc_time_ms=edc_time_ms,
        edc_curves_db=edc_curves,
        octave_fraction=frac,
        broadband_edt_s=bb_edt if np.isfinite(bb_edt) else None,
        broadband_t20_s=bb_t20 if np.isfinite(bb_t20) else None,
        broadband_t30_s=bb_t30 if np.isfinite(bb_t30) else None,
        midband_rt60_s=midband,
    )


def compute_waterfall(
    ir_or_deconv: SweepDeconvolution | np.ndarray,
    fs: int | None = None,
    config: WaterfallConfig | None = None,
) -> WaterfallResult:
    """Compute a Cumulative Spectral Decay (CSD) / Waterfall surface from an impulse response."""
    h, sample_rate = extract_causal_ir(ir_or_deconv, fs, max_duration_s=3.0)
    cfg = (config or WaterfallConfig()).validated(sample_rate)

    freqs_grid = np.geomspace(cfg.f_min, cfg.f_max, cfg.freq_points)
    times_ms = np.linspace(0.0, cfg.time_range_ms, cfg.num_slices)

    if len(h) < 32:
        return WaterfallResult(
            freqs=freqs_grid,
            times_ms=times_ms,
            mag_db=np.full((cfg.num_slices, cfg.freq_points), -cfg.db_range, dtype=np.float64),
            peak_db=0.0,
            db_range=cfg.db_range,
        )

    win_samples = max(32, int(round(cfg.window_ms * 1e-3 * sample_rate)))
    rise_samples = max(2, min(win_samples // 4, int(round(cfg.rise_ms * 1e-3 * sample_rate))))
    decay_samples = win_samples - rise_samples

    # Asymmetric CSD window: smooth cosine rise + half-Hann decay
    window = np.ones(win_samples, dtype=np.float64)
    window[:rise_samples] = 0.5 * (1.0 - np.cos(np.pi * np.arange(rise_samples) / rise_samples))
    if decay_samples > 0:
        t_dec = np.linspace(0.0, np.pi, decay_samples, dtype=np.float64)
        window[rise_samples:] = 0.5 * (1.0 + np.cos(t_dec))

    n_fft = int(2 ** np.ceil(np.log2(max(win_samples * 2, 4096))))
    fft_freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sample_rate))
    log_fft_f = np.log10(np.maximum(fft_freqs[1:], 1e-6))
    log_grid_f = np.log10(freqs_grid)

    surface = np.empty((cfg.num_slices, cfg.freq_points), dtype=np.float64)
    n_h = len(h)

    for s_idx, t_ms in enumerate(times_ms):
        start = int(round(t_ms * 1e-3 * sample_rate))
        seg = np.zeros(win_samples, dtype=np.float64)
        if start < n_h:
            avail = min(win_samples, n_h - start)
            seg[:avail] = h[start : start + avail]
        # Shift slight pre-rise for t=0 so the main impulse peak isn't attenuated by the cosine rise
        if s_idx == 0:
            win0 = window.copy()
            win0[:rise_samples] = 1.0
            seg *= win0
        else:
            seg *= window

        spec = np.fft.rfft(seg, n=n_fft)
        mag = np.abs(spec[1:])
        mag_db = 20.0 * np.log10(np.maximum(mag, 1e-12))
        interp_db = np.interp(log_grid_f, log_fft_f, mag_db)
        if cfg.smoothing_fraction is not None:
            _, interp_db = smooth_fractional_octave(freqs_grid, interp_db, cfg.smoothing_fraction)
        surface[s_idx, :] = interp_db

    peak_db = float(np.max(surface[0])) if surface.size else 0.0
    normalized = np.clip(surface - peak_db, -cfg.db_range, 0.0)

    return WaterfallResult(
        freqs=freqs_grid,
        times_ms=times_ms,
        mag_db=normalized,
        peak_db=peak_db,
        db_range=cfg.db_range,
    )
