"""Data models and constants for Noise Generation and RTA Averaging."""

from __future__ import annotations

from dataclasses import dataclass

# Exact REW RTA mode set: Spectrum + fractional-octave bands from 1/1 to 1/48.
RTA_MODES: tuple[tuple[str, str], ...] = (
    ("spectrum", "Spectrum"),
    ("1/1", "RTA 1/1 octave"),
    ("1/2", "RTA 1/2 octave"),
    ("1/3", "RTA 1/3 octave"),
    ("1/6", "RTA 1/6 octave"),
    ("1/12", "RTA 1/12 octave"),
    ("1/24", "RTA 1/24 octave"),
    ("1/48", "RTA 1/48 octave"),
)

_RTA_MODE_FRACTIONS: dict[str, int | None] = {
    "spectrum": None,
    "1/1": 1,
    "1/2": 2,
    "1/3": 3,
    "1/6": 6,
    "1/12": 12,
    "1/24": 24,
    "1/48": 48,
}

AVERAGING_MODES: tuple[tuple[str, str], ...] = (
    ("forever", "Forever (MMM)"),
    ("exponential", "Exponential"),
    ("linear_n", "Linear (N)"),
    ("none", "None"),
)

FFT_SIZES: tuple[int, ...] = (4096, 8192, 16384, 32768, 65536)

WINDOW_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("hann", "Hann"),
    ("blackman_harris", "Blackman-Harris"),
    ("flat_top", "Flat-Top"),
    ("rectangular", "Rectangular"),
)

OVERLAP_OPTIONS: tuple[tuple[float, str], ...] = (
    (0.0, "0%"),
    (0.5, "50%"),
    (0.75, "75%"),
)

NOISE_TYPES: tuple[tuple[str, str], ...] = (
    ("pink", "Pink Noise"),
    ("pink_pn", "Pink PN (Periodic)"),
    ("white", "White Noise"),
    ("band_limited", "Band-Limited Pink"),
)

OUTPUT_ROUTES: tuple[tuple[str, str], ...] = (
    ("both", "L + R (Both)"),
    ("left", "Left (Ch 1)"),
    ("right", "Right (Ch 2)"),
    ("all", "All Channels"),
)

CHANNEL_MODES: tuple[tuple[str, str], ...] = (
    ("single", "Single Channel"),
    ("stereo", "Stereo (Ch 1–2)"),
    ("multi", "Multi-Channel"),
)

MAX_RTA_CHANNELS = 8

# Highest allowed noise RMS level. Random noise peaks reach about 4x its RMS
# (+12 dB), so anything louder than -12 dBFS RMS would hard-clip at full scale
# and add distortion to the test signal.
MAX_NOISE_LEVEL_DBFS = -12.0


def rta_mode_fraction(mode: str) -> int | None:
    """Return the fractional-octave divisor (1..48) or None for Spectrum."""
    key = str(mode or "1/48").strip().lower()
    if key not in _RTA_MODE_FRACTIONS:
        raise ValueError(f"Unsupported RTA mode: {mode!r}")
    return _RTA_MODE_FRACTIONS[key]


@dataclass(frozen=True)
class RtaConfig:
    """Configuration for the RTA FFT & fractional-octave analyzer."""

    mode: str = "1/48"
    averaging: str = "forever"
    avg_count: int = 16
    fft_size: int = 16384
    window: str = "hann"
    overlap: float = 0.5
    f_min: float = 20.0
    f_max: float = 20000.0
    peak_hold: bool = False

    def validated(self) -> RtaConfig:
        mode = self.mode if self.mode in _RTA_MODE_FRACTIONS else "1/48"
        valid_avg = {key for key, _ in AVERAGING_MODES}
        averaging = self.averaging if self.averaging in valid_avg else "forever"
        avg_count = max(2, min(512, int(self.avg_count)))
        fft_size = int(self.fft_size) if int(self.fft_size) in FFT_SIZES else 16384
        valid_win = {key for key, _ in WINDOW_FUNCTIONS}
        window = self.window if self.window in valid_win else "hann"
        overlap = float(self.overlap)
        if overlap not in {0.0, 0.5, 0.75}:
            overlap = 0.5
        f_min = max(10.0, float(self.f_min))
        f_max = max(f_min * 2.0, min(24000.0, float(self.f_max)))
        return RtaConfig(
            mode=mode,
            averaging=averaging,
            avg_count=avg_count,
            fft_size=fft_size,
            window=window,
            overlap=overlap,
            f_min=f_min,
            f_max=f_max,
            peak_hold=bool(self.peak_hold),
        )


@dataclass(frozen=True)
class NoiseConfig:
    """Configuration for the continuous noise generator."""

    noise_type: str = "pink"
    level_dbfs: float = -20.0
    low_hz: float = 20.0
    high_hz: float = 20000.0
    output_route: str = "both"
    fft_size: int = 16384

    def validated(self, sample_rate: int = 48000) -> NoiseConfig:
        valid_types = {key for key, _ in NOISE_TYPES}
        noise_type = self.noise_type if self.noise_type in valid_types else "pink"
        level_dbfs = max(-80.0, min(MAX_NOISE_LEVEL_DBFS, float(self.level_dbfs)))
        nyquist_cap = max(1000.0, 0.45 * float(sample_rate))
        low_hz = max(10.0, min(nyquist_cap * 0.5, float(self.low_hz)))
        high_hz = max(low_hz * 1.25, min(nyquist_cap, float(self.high_hz)))
        valid_routes = {key for key, _ in OUTPUT_ROUTES}
        output_route = self.output_route if self.output_route in valid_routes else "both"
        fft_size = int(self.fft_size) if int(self.fft_size) in FFT_SIZES else 16384
        return NoiseConfig(
            noise_type=noise_type,
            level_dbfs=level_dbfs,
            low_hz=low_hz,
            high_hz=high_hz,
            output_route=output_route,
            fft_size=fft_size,
        )
