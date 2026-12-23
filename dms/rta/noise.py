"""Continuous real-time noise generator (Pink, Periodic Pink PN, White, Band-Limited)."""

from __future__ import annotations

import threading

import numpy as np
from scipy import signal as sp_signal

from dms.rta.models import NoiseConfig


def _design_pink_filter(sample_rate: int) -> tuple[np.ndarray, np.ndarray]:
    """Design a 3-pole/3-zero IIR pinking filter (-3.01 dB/octave) via bilinear transform.

    Matches Paul Kellet's high-precision pink filter pole/zero frequencies scaled
    properly to ``sample_rate`` so the -3 dB/octave slope holds from 20 Hz to 20 kHz
    across 44.1 kHz, 48 kHz, and 96 kHz.
    """
    fs = float(sample_rate)
    # Analog pole/zero frequencies (Hz) for accurate 1/f power spectrum over 10 Hz..22 kHz
    poles_hz = np.array([15.85, 199.5, 2512.0], dtype=np.float64)
    zeros_hz = np.array([56.23, 707.9, 8913.0], dtype=np.float64)
    z_a = -2.0 * np.pi * zeros_hz
    p_a = -2.0 * np.pi * poles_hz
    b_a, a_a = sp_signal.zpk2tf(z_a, p_a, 1.0)
    b, a = sp_signal.bilinear(b_a, a_a, fs=fs)

    # Normalize filter so unit-variance white noise yields unit RMS output over 20 Hz..20 kHz
    w, h = sp_signal.freqz(b, a, worN=4096, fs=fs)
    band = (w >= 20.0) & (w <= min(20000.0, 0.45 * fs))
    mean_power = float(np.mean(np.abs(h[band]) ** 2)) if np.any(band) else 1.0
    gain = 1.0 / np.sqrt(max(mean_power, 1e-12))
    return (b * gain).astype(np.float64), a.astype(np.float64)


def generate_periodic_pink_buffer(
    fft_size: int,
    sample_rate: int,
    *,
    low_hz: float = 20.0,
    high_hz: float = 20000.0,
    seed: int = 42,
) -> np.ndarray:
    """Synthesize a unit-RMS periodic pink noise buffer of length ``fft_size``.

    Because the sequence is strictly periodic over ``fft_size`` samples, analyzing
    it with an FFT of matching size yields zero spectral leakage and ultra-low
    variance across fractional-octave RTA bands.
    """
    n = max(256, int(fft_size))
    fs = float(sample_rate)
    freqs = np.fft.rfftfreq(n, d=1.0 / fs)
    mag = np.zeros_like(freqs, dtype=np.float64)
    hi = min(float(high_hz), 0.48 * fs)
    lo = max(1.0, float(low_hz))
    mask = (freqs >= lo) & (freqs <= hi) & (freqs > 0.0)
    mag[mask] = 1.0 / np.sqrt(freqs[mask])

    rng = np.random.default_rng(seed)
    phases = rng.uniform(0.0, 2.0 * np.pi, size=freqs.shape)
    phases[0] = 0.0
    if n % 2 == 0:
        phases[-1] = 0.0
    spectrum = mag * np.exp(1j * phases)
    wave = np.fft.irfft(spectrum, n=n)
    rms = float(np.sqrt(np.mean(wave**2)))
    if rms > 1e-12:
        wave = wave / rms
    return wave.astype(np.float32)


class NoiseGenerator:
    """Thread-safe block-by-block continuous noise synthesizer with clickless ramps."""

    def __init__(
        self,
        sample_rate: int = 48000,
        config: NoiseConfig | None = None,
        *,
        seed: int | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._sample_rate = max(8000, int(sample_rate))
        self._rng = np.random.default_rng(seed)
        self._config = (config or NoiseConfig()).validated(self._sample_rate)

        self._pink_b, self._pink_a = _design_pink_filter(self._sample_rate)
        self._pink_zi = np.zeros(max(len(self._pink_b), len(self._pink_a)) - 1, dtype=np.float64)

        self._bp_sos: np.ndarray | None = None
        self._bp_zi: np.ndarray | None = None
        self._rebuild_bandpass()

        self._pn_buffer = generate_periodic_pink_buffer(
            self._config.fft_size,
            self._sample_rate,
            low_hz=self._config.low_hz,
            high_hz=self._config.high_hz,
        )
        self._pn_cursor = 0

        self._prev_tail = 0.0
        self._needs_ramp = True

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def config(self) -> NoiseConfig:
        with self._lock:
            return self._config

    def set_sample_rate(self, sample_rate: int) -> None:
        sr = max(8000, int(sample_rate))
        with self._lock:
            if sr == self._sample_rate:
                return
            self._sample_rate = sr
            self._config = self._config.validated(sr)
            self._pink_b, self._pink_a = _design_pink_filter(sr)
            self._pink_zi = np.zeros(
                max(len(self._pink_b), len(self._pink_a)) - 1, dtype=np.float64
            )
            self._rebuild_bandpass()
            self._rebuild_pn_buffer()
            self._needs_ramp = True

    def set_config(self, config: NoiseConfig) -> None:
        with self._lock:
            new_cfg = config.validated(self._sample_rate)
            old_cfg = self._config
            self._config = new_cfg
            if (
                new_cfg.low_hz != old_cfg.low_hz
                or new_cfg.high_hz != old_cfg.high_hz
                or new_cfg.fft_size != old_cfg.fft_size
            ):
                self._rebuild_bandpass()
                self._rebuild_pn_buffer()
            if new_cfg != old_cfg:
                self._needs_ramp = True

    def reset_ramp(self) -> None:
        with self._lock:
            self._prev_tail = 0.0
            self._needs_ramp = True

    def _rebuild_bandpass(self) -> None:
        nyq = 0.5 * float(self._sample_rate)
        lo = max(10.0, self._config.low_hz) / nyq
        hi = min(0.95, self._config.high_hz / nyq)
        if hi <= lo + 1e-4:
            self._bp_sos = None
            self._bp_zi = None
            return
        self._bp_sos = sp_signal.butter(4, [lo, hi], btype="bandpass", output="sos")
        self._bp_zi = np.zeros((self._bp_sos.shape[0], 2), dtype=np.float64)

    def _rebuild_pn_buffer(self) -> None:
        self._pn_buffer = generate_periodic_pink_buffer(
            self._config.fft_size,
            self._sample_rate,
            low_hz=self._config.low_hz,
            high_hz=self._config.high_hz,
        )
        self._pn_cursor = 0

    def next_mono_block(self, frames: int, *, fade_out: bool = False) -> np.ndarray:
        """Generate ``frames`` samples of mono float32 noise at the configured RMS level."""
        n = max(0, int(frames))
        if n == 0:
            return np.zeros(0, dtype=np.float32)

        with self._lock:
            cfg = self._config
            sr = self._sample_rate
            if fade_out:
                block = np.linspace(float(self._prev_tail), 0.0, n, dtype=np.float32)
                self._prev_tail = 0.0
                self._needs_ramp = True
                return block

            if cfg.noise_type == "white":
                raw = self._rng.standard_normal(n)
            elif cfg.noise_type == "pink":
                white = self._rng.standard_normal(n)
                raw, self._pink_zi = sp_signal.lfilter(
                    self._pink_b, self._pink_a, white, zi=self._pink_zi
                )
            elif cfg.noise_type == "band_limited":
                white = self._rng.standard_normal(n)
                pink, self._pink_zi = sp_signal.lfilter(
                    self._pink_b, self._pink_a, white, zi=self._pink_zi
                )
                if self._bp_sos is not None and self._bp_zi is not None:
                    raw, self._bp_zi = sp_signal.sosfilt(self._bp_sos, pink, zi=self._bp_zi)
                else:
                    raw = pink
            else:  # pink_pn
                buf = self._pn_buffer
                buf_len = len(buf)
                idx = (self._pn_cursor + np.arange(n, dtype=np.int64)) % buf_len
                raw = buf[idx].astype(np.float64)
                self._pn_cursor = int((self._pn_cursor + n) % buf_len)

            gain = 10.0 ** (cfg.level_dbfs / 20.0)
            out = np.clip(raw * gain, -0.999, 0.999).astype(np.float32)

            if self._needs_ramp:
                ramp_n = min(n, max(1, int(round(0.010 * sr))))
                start = float(self._prev_tail)
                end = float(out[ramp_n - 1])
                out[:ramp_n] = np.linspace(start, end, ramp_n, dtype=np.float32)
                self._needs_ramp = False

            self._prev_tail = float(out[-1])
            return out

    def fill_output_buffer(self, outdata: np.ndarray, *, fade_out: bool = False) -> None:
        """Fill a multi-channel PortAudio ``outdata`` buffer according to ``output_route``."""
        frames = outdata.shape[0]
        channels = outdata.shape[1] if outdata.ndim > 1 else 1
        mono = self.next_mono_block(frames, fade_out=fade_out)
        if outdata.ndim == 1:
            outdata[:] = mono
            return
        outdata.fill(0.0)
        route = self.config.output_route
        if route == "left":
            if channels >= 1:
                outdata[:, 0] = mono
        elif route == "right":
            if channels >= 2:
                outdata[:, 1] = mono
            elif channels >= 1:
                outdata[:, 0] = mono
        elif route == "both":
            if channels >= 1:
                outdata[:, 0] = mono
            if channels >= 2:
                outdata[:, 1] = mono
        else:  # all
            for ch in range(channels):
                outdata[:, ch] = mono
