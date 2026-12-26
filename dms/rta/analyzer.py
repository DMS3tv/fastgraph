"""Real-time FFT and REW-compatible fractional-octave RTA analyzer."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
from scipy import signal as sp_signal

from dms.processing import F_HIGH, F_LOW, GRID_POINTS
from dms.rta.models import RtaConfig, rta_mode_fraction

_MIN_POWER = 1e-18
_FLOOR_DB = -180.0


def build_window(name: str, length: int) -> np.ndarray:
    """Return a float64 analysis window of ``length`` samples."""
    n = max(16, int(length))
    key = str(name or "hann").strip().lower()
    if key == "blackman_harris":
        return sp_signal.windows.blackmanharris(n, sym=False).astype(np.float64)
    if key == "flat_top":
        return sp_signal.windows.flattop(n, sym=False).astype(np.float64)
    if key == "rectangular":
        return np.ones(n, dtype=np.float64)
    return sp_signal.windows.hann(n, sym=False).astype(np.float64)


def rta_band_edges(
    fraction: int,
    f_min: float = 20.0,
    f_max: float = 20000.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(centers, low_edges, high_edges)`` for 1/``fraction``-octave RTA bands.

    Uses ISO / IEC 61260 base-2 center frequencies anchored at 1000 Hz:
    ``f_c(k) = 1000 * 2**(k / fraction)``.
    """
    frac = max(1, int(fraction))
    lo = max(1.0, float(f_min))
    hi = max(lo * 1.1, float(f_max))
    k_min = int(np.ceil(frac * np.log2(lo / 1000.0)))
    k_max = int(np.floor(frac * np.log2(hi / 1000.0)))
    if k_max < k_min:
        k_max = k_min
    ks = np.arange(k_min, k_max + 1, dtype=np.float64)
    centers = 1000.0 * np.power(2.0, ks / float(frac))
    half_step = 2.0 ** (1.0 / (2.0 * float(frac)))
    low_edges = centers / half_step
    high_edges = centers * half_step
    return centers, low_edges, high_edges


def spectrum_to_rta_bands(
    freqs: np.ndarray,
    power_spectrum: np.ndarray,
    fraction: int | None,
    *,
    f_min: float = 20.0,
    f_max: float = 20000.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert a one-sided linear power spectrum into Spectrum or RTA 1/N-octave dBFS.

    - When ``fraction is None`` (``Spectrum`` mode): returns the FFT bin frequencies
      inside ``[f_min, f_max]`` and ``10 * log10(power)``.
    - When ``fraction`` is an int (1, 2, 3, 6, 12, 24, 48): integrates total power
      across each fractional-octave band with fractional bin-edge weighting so that
      pink noise (-3 dB/oct) yields a flat horizontal line and narrow low-frequency
      bands (e.g. 1/48 oct at 30 Hz) remain smooth and accurate.
    """
    f = np.asarray(freqs, dtype=np.float64)
    p = np.maximum(np.asarray(power_spectrum, dtype=np.float64), 0.0)
    if len(f) < 2 or len(p) != len(f):
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    df = float(f[1] - f[0])
    if df <= 0.0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    if fraction is None:
        mask = (f >= float(f_min)) & (f <= float(f_max))
        sel_f = f[mask]
        sel_p = np.maximum(p[mask], _MIN_POWER)
        return sel_f, 10.0 * np.log10(sel_p)

    centers, low_edges, high_edges = rta_band_edges(fraction, f_min=f_min, f_max=f_max)
    # Use cumulative integral of piecewise-constant bin power density so every band
    # (even narrower than a single FFT bin) integrates accurately in O(N_bands).
    # Bin i spans [f[i] - df/2, f[i] + df/2] with density p[i] / df.
    bin_edges = np.empty(len(f) + 1, dtype=np.float64)
    bin_edges[0] = max(0.0, f[0] - 0.5 * df)
    bin_edges[1:-1] = 0.5 * (f[:-1] + f[1:])
    bin_edges[-1] = f[-1] + 0.5 * df

    cumulative_power = np.empty(len(f) + 1, dtype=np.float64)
    cumulative_power[0] = 0.0
    np.cumsum(p, out=cumulative_power[1:])

    hi_cum = np.interp(high_edges, bin_edges, cumulative_power)
    lo_cum = np.interp(low_edges, bin_edges, cumulative_power)
    band_power = np.maximum(hi_cum - lo_cum, _MIN_POWER)
    band_db = 10.0 * np.log10(band_power)
    return centers, band_db


@dataclass(frozen=True)
class RtaSnapshot:
    """Immutable display snapshot emitted by ``RtaAccumulator``."""

    freqs: np.ndarray
    channel_db: dict[int, np.ndarray]
    average_db: np.ndarray | None
    peak_db: np.ndarray | None
    channel_rms_dbfs: dict[int, float]
    frame_count: int
    mode: str
    sample_rate: int


class RtaAccumulator:
    """Multi-channel overlapping FFT and power-averaging engine."""

    def __init__(
        self,
        sample_rate: int = 48000,
        config: RtaConfig | None = None,
        channel_indices: tuple[int, ...] = (0,),
    ) -> None:
        self._sample_rate = max(8000, int(sample_rate))
        self._config = (config or RtaConfig()).validated()
        self._channels: tuple[int, ...] = tuple(sorted(set(int(c) for c in channel_indices))) or (
            0,
        )
        self._rebuild_state()

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def config(self) -> RtaConfig:
        return self._config

    @property
    def channels(self) -> tuple[int, ...]:
        return self._channels

    @property
    def frame_count(self) -> int:
        return self._frame_count

    def _rebuild_state(self) -> None:
        n = self._config.fft_size
        self._window = build_window(self._config.window, n)
        # Scaling so a full-scale sine wave (amplitude 1.0, RMS 1/sqrt(2), -3.01 dBFS)
        # has total one-sided power = 0.5 (-3.01 dBFS) and noise power integrates accurately
        # across fractional-octave bands.
        win_enbw_norm = float(np.sum(self._window**2))
        self._power_scale = 2.0 / (float(n) * max(win_enbw_norm, 1e-12))
        # Spectrum mode shows per-bin levels, so a tone must read its true RMS
        # level whatever the window: scale by the window's equivalent noise
        # bandwidth in bins (Hann 1.5, Flat-Top ~3.8). Band modes integrate
        # power across bins and need no correction.
        coherent_sum = float(np.sum(self._window))
        self._enbw_bins = float(n) * win_enbw_norm / max(coherent_sum * coherent_sum, 1e-24)
        self._hop = max(1, int(round(n * (1.0 - self._config.overlap))))
        self._freqs = np.fft.rfftfreq(n, d=1.0 / float(self._sample_rate))
        self.reset()

    def set_config(self, config: RtaConfig) -> None:
        new_cfg = config.validated()
        old_cfg = self._config
        self._config = new_cfg
        structural_change = (
            new_cfg.fft_size != old_cfg.fft_size
            or new_cfg.window != old_cfg.window
            or new_cfg.overlap != old_cfg.overlap
            or new_cfg.averaging != old_cfg.averaging
            or new_cfg.avg_count != old_cfg.avg_count
        )
        if structural_change:
            self._rebuild_state()
        elif not new_cfg.peak_hold:
            self._peak_power = None

    @property
    def enbw_bins(self) -> float:
        return self._enbw_bins

    def set_sample_rate(self, sample_rate: int) -> None:
        sr = max(8000, int(sample_rate))
        if sr != self._sample_rate:
            self._sample_rate = sr
            self._rebuild_state()

    def set_channels(self, channel_indices: tuple[int, ...] | list[int]) -> None:
        cleaned = tuple(sorted(set(int(c) for c in channel_indices if int(c) >= 0))) or (0,)
        if cleaned == self._channels:
            return
        # Keep the running averages of channels that stay selected; only new
        # channels start fresh. Buffers restart so every channel stays aligned.
        self._channels = cleaned
        self._buffers = {ch: np.zeros(0, dtype=np.float64) for ch in cleaned}
        self._avg_power = {ch: self._avg_power.get(ch) for ch in cleaned}
        self._history = {
            ch: self._history.get(ch) or deque(maxlen=self._config.avg_count) for ch in cleaned
        }
        self._channel_frames = {ch: self._channel_frames.get(ch, 0) for ch in cleaned}
        self._channel_rms_dbfs = {ch: self._channel_rms_dbfs.get(ch, -120.0) for ch in cleaned}
        self._peak_power = None

    def reset(self) -> None:
        n_bins = self._config.fft_size // 2 + 1
        self._buffers: dict[int, np.ndarray] = {
            ch: np.zeros(0, dtype=np.float64) for ch in self._channels
        }
        self._avg_power: dict[int, np.ndarray | None] = {ch: None for ch in self._channels}
        self._history: dict[int, deque[np.ndarray]] = {
            ch: deque(maxlen=self._config.avg_count) for ch in self._channels
        }
        self._channel_rms_dbfs: dict[int, float] = {ch: -120.0 for ch in self._channels}
        self._channel_frames: dict[int, int] = {ch: 0 for ch in self._channels}
        self._peak_power: np.ndarray | None = None
        self._frame_count = 0
        self._n_bins = n_bins

    def reset_peak_hold(self) -> None:
        self._peak_power = None

    def push_block(self, block: np.ndarray) -> int:
        """Ingest a 1D or 2D ``(frames, channels)`` audio block. Returns new FFT frames processed."""
        arr = np.asarray(block, dtype=np.float64)
        if arr.size == 0:
            return 0
        if arr.ndim == 1:
            arr = arr[:, np.newaxis]

        n_cols = arr.shape[1]
        for ch in self._channels:
            if ch < n_cols:
                col = arr[:, ch]
                rms = float(np.sqrt(np.mean(col**2)))
                self._channel_rms_dbfs[ch] = 20.0 * np.log10(max(rms, 1e-6))
                self._buffers[ch] = np.concatenate((self._buffers[ch], col))

        # Process synchronized frames across all active channels
        n_fft = self._config.fft_size
        hop = self._hop
        available = min(
            (len(self._buffers[ch]) for ch in self._channels if ch < n_cols),
            default=0,
        )
        processed = 0
        while available >= n_fft:
            frame_powers: list[np.ndarray] = []
            for ch in self._channels:
                if ch >= n_cols:
                    continue
                seg = self._buffers[ch][:n_fft]
                self._buffers[ch] = self._buffers[ch][hop:]
                spec = np.fft.rfft(seg * self._window)
                power = (spec.real**2 + spec.imag**2) * self._power_scale
                # DC and Nyquist bins are not doubled in one-sided power spectrum
                power[0] *= 0.5
                if n_fft % 2 == 0:
                    power[-1] *= 0.5
                self._update_channel_average(ch, power)
                # Peak Hold tracks each instantaneous frame, not the running
                # average, so it shows the loudest moment in every bin.
                frame_powers.append(power)

            self._frame_count += 1
            processed += 1
            if self._config.peak_hold and frame_powers:
                combined = np.mean(frame_powers, axis=0)
                if self._peak_power is None:
                    self._peak_power = combined.copy()
                else:
                    self._peak_power = np.maximum(self._peak_power, combined)

            available = min(
                (len(self._buffers[ch]) for ch in self._channels if ch < n_cols),
                default=0,
            )

        return processed

    def _update_channel_average(self, ch: int, power: np.ndarray) -> None:
        mode = self._config.averaging
        prev = self._avg_power[ch]
        self._channel_frames[ch] = self._channel_frames.get(ch, 0) + 1
        if mode == "none" or prev is None:
            self._avg_power[ch] = power.copy()
            self._channel_frames[ch] = 1
            if mode == "linear_n":
                self._history[ch].clear()
                self._history[ch].append(power.copy())
            return

        if mode == "forever":
            n = self._channel_frames[ch]
            self._avg_power[ch] = prev + (power - prev) / float(n)
        elif mode == "exponential":
            alpha = 2.0 / (float(self._config.avg_count) + 1.0)
            self._avg_power[ch] = (1.0 - alpha) * prev + alpha * power
        elif mode == "linear_n":
            hist = self._history[ch]
            hist.append(power.copy())
            self._avg_power[ch] = np.mean(hist, axis=0)

    def snapshot(
        self,
        *,
        cal_offset_fn=None,
        enabled_channels: tuple[int, ...] | None = None,
    ) -> RtaSnapshot:
        """Build a display snapshot in the current RTA mode (Spectrum or 1/1..1/48 oct)."""
        frac = rta_mode_fraction(self._config.mode)
        active = (
            tuple(c for c in enabled_channels if c in self._channels)
            if enabled_channels is not None
            else self._channels
        )

        display_gain = self._enbw_bins if frac is None else 1.0
        freqs = np.array([], dtype=np.float64)
        channel_db: dict[int, np.ndarray] = {}
        active_powers: list[np.ndarray] = []

        for ch in active:
            pwr = self._avg_power.get(ch)
            if pwr is None:
                continue
            active_powers.append(pwr)
            f_out, db_out = spectrum_to_rta_bands(
                self._freqs,
                pwr * display_gain,
                frac,
                f_min=self._config.f_min,
                f_max=self._config.f_max,
            )
            if cal_offset_fn is not None and len(f_out) > 0:
                db_out = db_out + np.asarray(cal_offset_fn(f_out), dtype=np.float64)
            freqs = f_out
            channel_db[ch] = db_out

        average_db: np.ndarray | None = None
        if active_powers:
            mean_power = np.mean(active_powers, axis=0)
            f_avg, avg_db = spectrum_to_rta_bands(
                self._freqs,
                mean_power * display_gain,
                frac,
                f_min=self._config.f_min,
                f_max=self._config.f_max,
            )
            if cal_offset_fn is not None and len(f_avg) > 0:
                avg_db = avg_db + np.asarray(cal_offset_fn(f_avg), dtype=np.float64)
            freqs = f_avg
            average_db = avg_db

        peak_db: np.ndarray | None = None
        if self._config.peak_hold and self._peak_power is not None:
            f_pk, pk_db = spectrum_to_rta_bands(
                self._freqs,
                self._peak_power * display_gain,
                frac,
                f_min=self._config.f_min,
                f_max=self._config.f_max,
            )
            if cal_offset_fn is not None and len(f_pk) > 0:
                pk_db = pk_db + np.asarray(cal_offset_fn(f_pk), dtype=np.float64)
            if len(freqs) == 0:
                freqs = f_pk
            peak_db = pk_db

        return RtaSnapshot(
            freqs=freqs,
            channel_db=channel_db,
            average_db=average_db,
            peak_db=peak_db,
            channel_rms_dbfs=dict(self._channel_rms_dbfs),
            frame_count=self._frame_count,
            mode=self._config.mode,
            sample_rate=self._sample_rate,
        )

    def snapshot_on_log_grid(
        self,
        *,
        cal_offset_fn=None,
        enabled_channels: tuple[int, ...] | None = None,
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """Return the current averaged RTA curve resampled onto FastGraph's 600-point log grid."""
        snap = self.snapshot(cal_offset_fn=cal_offset_fn, enabled_channels=enabled_channels)
        if snap.average_db is None or len(snap.freqs) < 2:
            return None
        grid = np.geomspace(F_LOW, F_HIGH, GRID_POINTS)
        log_src = np.log10(np.maximum(snap.freqs, 1e-6))
        log_dst = np.log10(grid)
        interp_db = np.interp(log_dst, log_src, snap.average_db)
        return grid, interp_db
