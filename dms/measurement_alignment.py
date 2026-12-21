"""
Pure measurement alignment and marker detection helpers.

These functions operate on already-recorded mono audio and a
MeasurementSignalLayout. They intentionally avoid Qt and sounddevice so timing
behavior can be characterized with synthetic Bluetooth-like recordings.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import NoReturn

import numpy as np

from dms.measurement_layout import MeasurementSignalLayout


@dataclass(frozen=True)
class AlignmentSettings:
    latency: str = "low"
    bluetooth_headphone_mode: bool = False
    start_alignment_confidence_min: float = 6.0
    end_marker_confidence_min: float = 7.0
    timing_drift_max_ms: float = 35.0
    sweep_noise_margin_min_db: float = 3.0
    snr_warn_db: float = 10.0
    peak_correlation_min: float = 0.10


class MeasurementFailureReason(StrEnum):
    LOW_START_CONFIDENCE = "low_start_confidence"
    LOW_END_MARKER_CONFIDENCE = "low_end_marker_confidence"
    TIMING_DRIFT_TOO_LARGE = "timing_drift_too_large"
    SHORT_RECORDING = "short_recording"
    SHORT_ALIGNED_RECORDING = "short_aligned_recording"
    END_MARKER_UNVERIFIED = "end_marker_unverified"
    LOW_SNR = "low_snr"
    INCOMPLETE_SWEEP = "incomplete_sweep"
    INVALID_RECORDING = "invalid_recording"
    # Two-channel only: the sweep reached the opposite ear's input.
    CHANNELS_CROSSED = "channels_crossed"


class MeasurementWarningReason(StrEnum):
    BLUETOOTH_MARGINAL_DRIFT = "bluetooth_marginal_drift"
    BLUETOOTH_SWEEP_FALLBACK = "bluetooth_sweep_fallback"
    LOW_SNR = "low_snr"


@dataclass(frozen=True)
class StartAlignmentResult:
    selected_sweep_start: int
    sweep_correlation_candidate: int
    marker_locked_candidate: int | None
    start_confidence: float
    start_marker_confidence: float
    nextbest_confidence: float = 0.0
    peak_correlation: float = 0.0


@dataclass(frozen=True)
class SweepIntegrity:
    """Level evidence that the aligned window contains the played sweep."""

    noise_rms: float
    signal_rms: float
    midband_margin_db: float
    coverage_db: tuple[float, ...]


@dataclass(frozen=True)
class EndMarkerResult:
    selected_sweep_start: int
    marker_1_start: int
    marker_2_start: int
    marker_confidence: float
    timing_error_samples: int
    timing_error_ms: float
    spacing_error_samples: int
    raw_marker_confidence: float | None = None
    marker_agreement: float | None = None
    marker_identity_ratio: float | None = None
    marker_template_stretch: float | None = None


@dataclass(frozen=True)
class MeasurementDiagnostics:
    fs: int
    bluetooth_headphone_mode: bool
    latency: str
    start_alignment_confidence_min: float
    end_marker_confidence_min: float
    timing_drift_max_ms: float
    selected_sweep_start: int | None = None
    sweep_correlation_candidate: int | None = None
    marker_locked_candidate: int | None = None
    start_confidence: float | None = None
    start_marker_confidence: float | None = None
    marker_1_start: int | None = None
    marker_2_start: int | None = None
    marker_confidence: float | None = None
    timing_error_samples: int | None = None
    timing_error_ms: float | None = None
    spacing_error_samples: int | None = None
    raw_marker_confidence: float | None = None
    marker_agreement: float | None = None
    marker_identity_ratio: float | None = None
    marker_template_stretch: float | None = None
    snr_db: float | None = None
    failure_reason: str | None = None
    failure_message: str | None = None
    warning_reason: str | None = None
    warning_message: str | None = None
    buffer_size: int | None = None
    alignment_mode: str | None = None
    marker_failure_reason: str | None = None
    peak_correlation: float | None = None
    start_background_confidence: float | None = None
    start_nextbest_confidence: float | None = None
    midband_margin_db: float | None = None
    coverage_db: tuple[float, ...] | None = None
    sweep_noise_margin_min_db: float | None = None
    # Two-channel stages also record the opposite ear's input to check routing.
    monitor_input: int | None = None  # 1-based, as the user numbers inputs
    monitor_start_confidence: float | None = None
    monitor_snr_db: float | None = None
    # Monitor mid-band level relative to the expected input, same window.
    monitor_relative_level_db: float | None = None


class MeasurementAlignmentError(ValueError):
    def __init__(
        self,
        message: str,
        reason: str,
        diagnostics: MeasurementDiagnostics,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason
        self.diagnostics = diagnostics


@dataclass(frozen=True)
class MeasurementAlignmentResult:
    aligned_recording: np.ndarray
    start: StartAlignmentResult
    end: EndMarkerResult
    snr_db: float
    diagnostics: MeasurementDiagnostics
    aligned_recording_tail: np.ndarray = field(
        default_factory=lambda: np.zeros(0, dtype=np.float32)
    )


_BLUETOOTH_FALLBACK_MIN_SWEEP_CONFIDENCE = 3.0
_BLUETOOTH_FALLBACK_STRONG_SWEEP_CONFIDENCE = 5.0
_BLUETOOTH_FALLBACK_MIN_START_MARKER_CONFIDENCE = 3.5
_BLUETOOTH_FALLBACK_MIN_SNR_DB = 10.0
_BLUETOOTH_FALLBACK_MIN_SWEEP_RMS = 1e-7
_BLUETOOTH_FALLBACK_MIN_PEAK_CORRELATION = 0.10
_MARKER_MIN_AGREEMENT = 0.18
_MARKER_MIN_IDENTITY_RATIO = 1.02


def _diagnostics_from_results(
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start: StartAlignmentResult | None = None,
    end: EndMarkerResult | None = None,
    snr_db: float | None = None,
    failure_reason: str | None = None,
    failure_message: str | None = None,
    warning_reason: str | None = None,
    warning_message: str | None = None,
    alignment_mode: str | None = None,
    marker_failure_reason: str | None = None,
    integrity: SweepIntegrity | None = None,
) -> MeasurementDiagnostics:
    selected_sweep_start = None
    if end is not None:
        selected_sweep_start = end.selected_sweep_start
    elif start is not None:
        selected_sweep_start = start.selected_sweep_start

    if alignment_mode is None:
        alignment_mode = "marker" if settings.bluetooth_headphone_mode else "sweep"

    return MeasurementDiagnostics(
        fs=int(layout.fs),
        bluetooth_headphone_mode=bool(settings.bluetooth_headphone_mode),
        latency=str(settings.latency),
        start_alignment_confidence_min=float(settings.start_alignment_confidence_min),
        end_marker_confidence_min=float(settings.end_marker_confidence_min),
        timing_drift_max_ms=float(settings.timing_drift_max_ms),
        selected_sweep_start=selected_sweep_start,
        sweep_correlation_candidate=(
            start.sweep_correlation_candidate if start is not None else None
        ),
        marker_locked_candidate=(start.marker_locked_candidate if start is not None else None),
        start_confidence=start.start_confidence if start is not None else None,
        start_marker_confidence=(start.start_marker_confidence if start is not None else None),
        marker_1_start=end.marker_1_start if end is not None else None,
        marker_2_start=end.marker_2_start if end is not None else None,
        marker_confidence=end.marker_confidence if end is not None else None,
        timing_error_samples=(end.timing_error_samples if end is not None else None),
        timing_error_ms=end.timing_error_ms if end is not None else None,
        spacing_error_samples=(end.spacing_error_samples if end is not None else None),
        raw_marker_confidence=(end.raw_marker_confidence if end is not None else None),
        marker_agreement=end.marker_agreement if end is not None else None,
        marker_identity_ratio=(end.marker_identity_ratio if end is not None else None),
        marker_template_stretch=(end.marker_template_stretch if end is not None else None),
        snr_db=snr_db,
        failure_reason=failure_reason,
        failure_message=failure_message,
        warning_reason=warning_reason,
        warning_message=warning_message,
        alignment_mode=alignment_mode,
        marker_failure_reason=marker_failure_reason,
        peak_correlation=(float(start.peak_correlation) if start is not None else None),
        start_background_confidence=(float(start.start_confidence) if start is not None else None),
        start_nextbest_confidence=(float(start.nextbest_confidence) if start is not None else None),
        midband_margin_db=(float(integrity.midband_margin_db) if integrity is not None else None),
        coverage_db=(
            tuple(float(v) for v in integrity.coverage_db) if integrity is not None else None
        ),
        sweep_noise_margin_min_db=float(settings.sweep_noise_margin_min_db),
    )


def _raise_alignment_error(
    message: str,
    reason: str,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start: StartAlignmentResult | None = None,
    end: EndMarkerResult | None = None,
    snr_db: float | None = None,
    integrity: SweepIntegrity | None = None,
) -> NoReturn:
    raise MeasurementAlignmentError(
        message,
        reason,
        _diagnostics_from_results(
            layout=layout,
            settings=settings,
            start=start,
            end=end,
            snr_db=snr_db,
            failure_reason=reason,
            failure_message=message,
            integrity=integrity,
        ),
    )


def format_diagnostics_summary(diagnostics: MeasurementDiagnostics) -> str:  # noqa: C901 - flat list of optional report lines
    def fmt_int(value: int | None) -> str:
        return "n/a" if value is None else str(value)

    def fmt_float(value: float | None, suffix: str = "") -> str:
        return "n/a" if value is None else f"{value:.1f}{suffix}"

    lines = [
        "Measurement diagnostics:",
        f"- Mode: {'Bluetooth' if diagnostics.bluetooth_headphone_mode else 'Standard'}",
        f"- Latency: {diagnostics.latency}",
    ]
    if diagnostics.buffer_size is not None:
        lines.append(f"- Buffer: {diagnostics.buffer_size}")
    if diagnostics.failure_reason:
        lines.append(f"- Failure reason: {diagnostics.failure_reason}")
    if diagnostics.warning_reason:
        lines.append(f"- Warning reason: {diagnostics.warning_reason}")
    if diagnostics.alignment_mode:
        lines.append(f"- Alignment mode: {diagnostics.alignment_mode}")
    if diagnostics.marker_failure_reason:
        lines.append(f"- Marker failure reason: {diagnostics.marker_failure_reason}")
    lines.extend(
        [
            f"- Selected sweep start: {fmt_int(diagnostics.selected_sweep_start)}",
            f"- Sweep-correlation candidate: {fmt_int(diagnostics.sweep_correlation_candidate)}",
            f"- Start confidence: {fmt_float(diagnostics.start_confidence)} "
            f"(min {diagnostics.start_alignment_confidence_min:.1f})",
        ]
    )
    if diagnostics.peak_correlation is not None:
        lines.append(f"- Sweep correlation peak: {diagnostics.peak_correlation:.3f}")
    if diagnostics.start_nextbest_confidence is not None:
        lines.append(
            f"- Next-best alignment ratio: {diagnostics.start_nextbest_confidence:.1f} "
            "(reported only)"
        )
    if diagnostics.midband_margin_db is not None:
        margin_min = diagnostics.sweep_noise_margin_min_db
        min_text = f" (min {margin_min:.1f} dB)" if margin_min is not None else ""
        lines.append(
            f"- Mid-band level above noise: {diagnostics.midband_margin_db:.1f} dB{min_text}"
        )
    if diagnostics.coverage_db:
        coverage = " ".join(f"{value:.0f}" for value in diagnostics.coverage_db)
        lines.append(f"- Sweep coverage by tenth (dB above noise): {coverage}")
    if diagnostics.bluetooth_headphone_mode:
        lines.extend(
            [
                f"- Marker-locked candidate: {fmt_int(diagnostics.marker_locked_candidate)}",
                f"- Start marker confidence: {fmt_float(diagnostics.start_marker_confidence)}",
                f"- End markers: {fmt_int(diagnostics.marker_1_start)}, {fmt_int(diagnostics.marker_2_start)}",
                f"- End confidence: {fmt_float(diagnostics.marker_confidence)} "
                f"(min {diagnostics.end_marker_confidence_min:.1f})",
                f"- Drift: {fmt_float(diagnostics.timing_error_ms, ' ms')} "
                f"(max {diagnostics.timing_drift_max_ms:.1f} ms)",
                f"- Marker spacing error: {fmt_int(diagnostics.spacing_error_samples)} samples",
            ]
        )
    lines.append(f"- SNR: {fmt_float(diagnostics.snr_db, ' dB')}")
    if diagnostics.monitor_input is not None:
        lines.append(
            f"- Opposite input {diagnostics.monitor_input}: start confidence "
            f"{fmt_float(diagnostics.monitor_start_confidence)}, SNR "
            f"{fmt_float(diagnostics.monitor_snr_db, ' dB')}, level vs expected "
            f"{fmt_float(diagnostics.monitor_relative_level_db, ' dB')}"
        )
    if diagnostics.marker_agreement is not None:
        if diagnostics.raw_marker_confidence is not None:
            lines.append(f"- Raw end confidence: {diagnostics.raw_marker_confidence:.1f}")
        lines.append(f"- Marker chip agreement: {diagnostics.marker_agreement:.2f}")
    if diagnostics.marker_identity_ratio is not None:
        lines.append(f"- Marker identity ratio: {diagnostics.marker_identity_ratio:.2f}")
    if diagnostics.marker_template_stretch is not None:
        lines.append(f"- Marker template stretch: {diagnostics.marker_template_stretch:.3f}x")
    if diagnostics.failure_message:
        lines.append(f"- Message: {diagnostics.failure_message}")
    if diagnostics.warning_message:
        lines.append(f"- Warning: {diagnostics.warning_message}")
    return "\n".join(lines)


def is_retryable_timing_failure(
    message: str,
    failure_reason: str | None,
) -> bool:
    """Return whether a measurement failure should trigger timing retry UI."""
    if failure_reason is not None:
        return failure_reason in {
            MeasurementFailureReason.LOW_START_CONFIDENCE,
            MeasurementFailureReason.LOW_END_MARKER_CONFIDENCE,
            MeasurementFailureReason.TIMING_DRIFT_TOO_LARGE,
            MeasurementFailureReason.END_MARKER_UNVERIFIED,
            MeasurementFailureReason.LOW_SNR,
            MeasurementFailureReason.INCOMPLETE_SWEEP,
            MeasurementFailureReason.INVALID_RECORDING,
        }

    msg = message.lower()
    return any(
        token in msg
        for token in [
            "start-alignment confidence",
            "end-marker confidence",
            "timing drift",
        ]
    )


_DEVICE_FAILURE_TOKENS = (
    "device unavailable",
    "not available (device has",
    "input device unavailable",
    "output device unavailable",
    "selected device is unavailable",
)


def is_device_failure(
    message: str,
    failure_reason: str | None,
) -> bool:
    """Return whether a sweep failure came from the audio device, not the data.

    A device failure is terminal: retrying it only produces the same error, so
    two-channel mode must not offer a "retry the pair?" prompt for it.

    ``failure_reason`` is set only by the measurement-quality checks that raise
    through :func:`_raise_alignment_error`; when it is present the failure is by
    definition a data-quality failure, never a device one.
    """
    if failure_reason is not None:
        return False
    msg = (message or "").lower()
    return any(token in msg for token in _DEVICE_FAILURE_TOKENS)


def _normalized_corr_valid(signal: np.ndarray, pattern: np.ndarray) -> np.ndarray:
    """Return valid cross-correlation sequence between signal and pattern."""
    sig = np.asarray(signal).astype(np.float64, copy=False)
    pat = np.asarray(pattern).astype(np.float64, copy=False)
    if len(sig) == 0 or len(pat) == 0:
        return np.array([], dtype=np.float64)
    full_len = len(sig) + len(pat) - 1
    nfft = int(2 ** np.ceil(np.log2(full_len)))
    corr_full = np.fft.irfft(
        np.fft.rfft(sig, n=nfft) * np.fft.rfft(pat[::-1], n=nfft),
        n=nfft,
    )[:full_len]
    return corr_full[len(pat) - 1 : len(sig)]


def _normalized_corrcoef_valid(signal: np.ndarray, pattern: np.ndarray) -> np.ndarray:
    """
    Return valid normalized cross-correlation coefficient sequence.

    Each lag is normalized by local signal-window energy and pattern energy.
    """
    corr = _normalized_corr_valid(signal, pattern).astype(np.float64, copy=False)
    sig = np.asarray(signal).astype(np.float64, copy=False)
    pat = np.asarray(pattern).astype(np.float64, copy=False)
    m = len(pat)
    if m <= 0 or len(sig) < m:
        return np.array([], dtype=np.float64)

    pat_norm = float(np.sqrt(np.sum(np.square(pat))))
    if pat_norm <= 1e-12:
        return np.array([], dtype=np.float64)

    sig_sq = np.square(sig)
    csum = np.concatenate(([0.0], np.cumsum(sig_sq)))
    win_energy = csum[m:] - csum[:-m]
    win_norm = np.sqrt(np.maximum(win_energy, 1e-24))

    denom = np.maximum(win_norm * pat_norm, 1e-12)
    return corr / denom


def _peak_to_rms_confidence(values: np.ndarray) -> float:
    if len(values) == 0:
        return 0.0
    peak = float(np.max(np.abs(values)))
    rms = float(np.sqrt(np.mean(np.square(values))))
    return peak / max(rms, 1e-12)


def _peak_to_background_confidence(
    values: np.ndarray,
    peak_idx: int,
    exclusion_radius: int,
) -> float:
    """
    Confidence metric using sidelobe floor instead of full-trace RMS.
    """
    if len(values) == 0:
        return 0.0
    mag = np.abs(values).astype(np.float64, copy=False)
    peak_idx = int(np.clip(peak_idx, 0, len(mag) - 1))
    peak = float(mag[peak_idx])

    lo = max(0, peak_idx - int(exclusion_radius))
    hi = min(len(mag), peak_idx + int(exclusion_radius) + 1)
    if lo >= hi:
        return peak / 1e-12

    mask = np.ones(len(mag), dtype=bool)
    mask[lo:hi] = False
    bg = mag[mask]
    if len(bg) < 16:
        floor = float(np.sqrt(np.mean(np.square(mag))))
    else:
        floor = float(np.sqrt(np.mean(np.square(bg))))
    return peak / max(floor, 1e-12)


def _peak_to_nextbest_confidence(
    values: np.ndarray,
    peak_idx: int,
    exclusion_radius: int,
) -> float:
    """
    Confidence metric comparing the best peak with the next-best alternative.
    """
    if len(values) == 0:
        return 0.0
    mag = np.abs(values).astype(np.float64, copy=False)
    peak_idx = int(np.clip(peak_idx, 0, len(mag) - 1))
    peak = float(mag[peak_idx])

    lo = max(0, peak_idx - int(exclusion_radius))
    hi = min(len(mag), peak_idx + int(exclusion_radius) + 1)
    mask = np.ones(len(mag), dtype=bool)
    mask[lo:hi] = False
    others = mag[mask]
    if len(others) == 0:
        return peak / 1e-12
    next_best = float(np.max(others))
    return peak / max(next_best, 1e-12)


def _marker_component_agreement(
    signal_window: np.ndarray,
    marker: np.ndarray,
    chip_count: int = 7,
) -> float:
    """
    Return how consistently a candidate matches the marker across chips.

    A narrow resonant peak can produce a large whole-marker correlation at one
    lag. Coded packets should also agree across their short time chips, so this
    score down-weights candidates explained by only part of the marker.
    """
    sig = np.asarray(signal_window).astype(np.float64, copy=False)
    pat = np.asarray(marker).astype(np.float64, copy=False)
    if len(sig) < len(pat) or len(pat) < chip_count:
        return 0.0

    sig = sig[: len(pat)]
    edges = np.linspace(0, len(pat), chip_count + 1, dtype=int)
    agreements = []
    for idx in range(chip_count):
        lo = edges[idx]
        hi = edges[idx + 1]
        if hi - lo < 4:
            continue
        sig_chip = sig[lo:hi]
        pat_chip = pat[lo:hi]
        sig_norm = float(np.sqrt(np.sum(np.square(sig_chip))))
        pat_norm = float(np.sqrt(np.sum(np.square(pat_chip))))
        if sig_norm <= 1e-12 or pat_norm <= 1e-12:
            continue
        corr = float(np.dot(sig_chip, pat_chip) / (sig_norm * pat_norm))
        agreements.append(max(0.0, corr))
    if not agreements:
        return 0.0
    return float(np.mean(agreements))


def _marker_identity_ratio(
    signal_window: np.ndarray,
    marker: np.ndarray,
    alternate_marker: np.ndarray | None,
) -> float:
    """Return intended-marker match strength relative to the alternate marker."""
    if alternate_marker is None:
        return 10.0
    sig = np.asarray(signal_window).astype(np.float64, copy=False)
    pat = np.asarray(marker).astype(np.float64, copy=False)
    alt = np.asarray(alternate_marker).astype(np.float64, copy=False)
    if len(sig) < len(pat) or len(pat) != len(alt):
        return 0.0
    sig = sig[: len(pat)]
    sig_norm = float(np.sqrt(np.sum(np.square(sig))))
    pat_norm = float(np.sqrt(np.sum(np.square(pat))))
    alt_norm = float(np.sqrt(np.sum(np.square(alt))))
    if sig_norm <= 1e-12 or pat_norm <= 1e-12 or alt_norm <= 1e-12:
        return 0.0
    intended = abs(float(np.dot(sig, pat) / (sig_norm * pat_norm)))
    alternate = abs(float(np.dot(sig, alt) / (sig_norm * alt_norm)))
    return intended / max(alternate, 1e-12)


def _stretched_marker(marker: np.ndarray, stretch: float) -> np.ndarray:
    pat = np.asarray(marker).astype(np.float32, copy=False)
    if len(pat) == 0:
        return pat
    target_n = max(1, int(round(len(pat) * float(stretch))))
    if target_n == len(pat):
        return pat
    src_x = np.arange(len(pat), dtype=np.float64)
    dst_x = np.linspace(0.0, float(len(pat) - 1), target_n)
    return np.interp(dst_x, src_x, pat).astype(np.float32)


def _marker_template_variants(
    marker: np.ndarray,
    alternate_marker: np.ndarray | None,
    bluetooth_headphone_mode: bool,
) -> list[tuple[np.ndarray, np.ndarray | None, float]]:
    """
    Return marker templates used for detection.

    Bluetooth devices can introduce small sample-rate or codec clock drift, so
    the recorded timing markers may be slightly time-stretched relative to the
    generated packet. Standard mode keeps the exact template only.
    """
    if not bool(bluetooth_headphone_mode):
        return [(np.asarray(marker), alternate_marker, 1.0)]

    stretch_factors = (1.0, 0.99, 1.01, 0.98, 1.02, 0.965, 1.035, 0.95, 1.05)
    variants: list[tuple[np.ndarray, np.ndarray | None, float]] = []
    seen_lengths: set[int] = set()
    for stretch in stretch_factors:
        stretched = _stretched_marker(marker, stretch)
        if len(stretched) in seen_lengths:
            continue
        seen_lengths.add(len(stretched))
        stretched_alt = (
            _stretched_marker(alternate_marker, stretch) if alternate_marker is not None else None
        )
        variants.append((stretched, stretched_alt, float(stretch)))
    return variants


def _marker_peak_candidates(
    corr: np.ndarray,
    marker_region: np.ndarray,
    marker: np.ndarray,
    alternate_marker: np.ndarray | None,
    search_start: int,
    expected_start: int,
    fs: int,
    max_peaks: int = 8,
    marker_stretch: float = 1.0,
) -> list[tuple[int, float, float, float, int, float]]:
    """
    Return distinct marker candidates as absolute sample positions plus confidence.

    End-marker search windows can overlap because the marker pair is close
    together. Suppressing nearby correlation lobes lets pair scoring compare
    meaningful marker starts instead of several adjacent samples from one peak.
    """
    if len(corr) == 0:
        return []

    mag = np.abs(corr).astype(np.float64, copy=False)
    rms = float(np.sqrt(np.mean(np.square(corr))))
    min_distance = max(1, int(round(0.01 * fs)))
    ranked = np.argsort(mag)[::-1]
    selected: list[int] = []

    expected_offset = int(expected_start) - int(search_start)
    if 0 <= expected_offset < len(corr):
        selected.append(expected_offset)

    for idx in ranked:
        idx = int(idx)
        if any(abs(idx - existing) < min_distance for existing in selected):
            continue
        selected.append(idx)
        if len(selected) >= max_peaks:
            break

    candidates = []
    seen = set()
    for idx in selected:
        if idx in seen:
            continue
        seen.add(idx)
        agreement = _marker_component_agreement(
            np.asarray(marker_region)[idx : idx + len(marker)],
            marker,
        )
        identity_ratio = _marker_identity_ratio(
            np.asarray(marker_region)[idx : idx + len(marker)],
            marker,
            alternate_marker,
        )
        confidence = float(mag[idx] / max(rms, 1e-12))
        candidates.append(
            (
                int(search_start + idx),
                confidence,
                agreement,
                identity_ratio,
                len(marker),
                float(marker_stretch),
            )
        )
    return candidates


def _build_start_result(
    start_idx: int,
    sweep_start_candidate: int,
    marker_locked_candidate: int | None,
    start_conf: float,
    start_marker_conf: float,
    nextbest_conf: float,
    peak_corr: float,
) -> StartAlignmentResult:
    """Assemble the result struct from the individual confidence reads."""
    return StartAlignmentResult(
        selected_sweep_start=int(start_idx),
        sweep_correlation_candidate=int(sweep_start_candidate),
        marker_locked_candidate=marker_locked_candidate,
        start_confidence=float(start_conf),
        start_marker_confidence=float(start_marker_conf),
        nextbest_confidence=float(nextbest_conf),
        peak_correlation=peak_corr,
    )


def _bluetooth_start_marker_lock(
    rec: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_idx: int,
    min_start_conf: float,
) -> tuple[float, int | None, int]:
    """Move the sweep start onto the coded start marker when one locks.

    Returns (marker confidence, locked candidate or None, possibly moved
    start index). In standard mode, or without a start marker in the
    layout, this changes nothing.
    """
    start_marker_conf = 0.0
    marker_locked_candidate = None
    if bool(settings.bluetooth_headphone_mode) and len(layout.start_marker) > 0:
        start_marker_search = int(round(0.35 * layout.fs))
        sm_lo = max(0, start_idx - start_marker_search)
        sm_hi = min(len(rec), start_idx + start_marker_search + len(layout.start_marker))
        sm_region = rec[sm_lo:sm_hi]
        start_marker_match = None
        for marker_template, _alternate_template, marker_stretch in _marker_template_variants(
            layout.start_marker,
            None,
            True,
        ):
            sm_corr = _normalized_corr_valid(sm_region, marker_template)
            if len(sm_corr) == 0:
                continue
            sm_offset = int(np.argmax(np.abs(sm_corr)))
            candidate_conf = _peak_to_rms_confidence(sm_corr)
            if start_marker_match is None or candidate_conf > start_marker_match[0]:
                start_marker_match = (
                    float(candidate_conf),
                    sm_lo + sm_offset,
                    len(marker_template),
                    float(marker_stretch),
                )

        if start_marker_match is not None:
            start_marker_conf, sm_idx, marker_len, marker_stretch = start_marker_match
            if start_marker_conf >= max(3.5, min_start_conf * 0.7):
                marker_locked_start = (
                    sm_idx
                    + marker_len
                    + int(round(layout.start_marker_gap_samples * marker_stretch))
                )
                max_start_idx = len(rec) - layout.sweep_samples
                if marker_locked_start <= max_start_idx:
                    start_idx = marker_locked_start
                    marker_locked_candidate = int(marker_locked_start)
    return float(start_marker_conf), marker_locked_candidate, start_idx


def find_start_alignment(
    rec_mono: np.ndarray,
    sweep: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
) -> StartAlignmentResult:
    rec = np.asarray(rec_mono)
    sweep_f32 = np.asarray(sweep).astype(np.float32, copy=False)
    sweep_n = layout.sweep_samples

    corr_valid = _normalized_corrcoef_valid(rec, sweep_f32)
    if len(corr_valid) == 0:
        _raise_alignment_error(
            "Unable to align recording to sweep.",
            MeasurementFailureReason.LOW_START_CONFIDENCE,
            layout,
            settings,
        )

    max_extra_latency_s = 2.0 if str(settings.latency).lower() == "high" else 1.2
    start_search_radius = int(round(max_extra_latency_s * layout.fs))
    start_search_lo = max(0, layout.excitation_start_sample - start_search_radius)
    start_search_hi = min(len(corr_valid), layout.excitation_start_sample + start_search_radius)
    if start_search_hi - start_search_lo < 32:
        start_search_lo = 0
        start_search_hi = len(corr_valid)
    corr_start = corr_valid[start_search_lo:start_search_hi]
    start_offset = int(np.argmax(np.abs(corr_start)))
    sweep_start_candidate = start_search_lo + start_offset
    start_idx = sweep_start_candidate

    exclusion = max(int(round(0.025 * layout.fs)), int(round(0.01 * sweep_n)))
    conf_bg = _peak_to_background_confidence(corr_valid, start_idx, exclusion)
    conf_next = _peak_to_nextbest_confidence(corr_valid, start_idx, exclusion)
    peak_corr = float(abs(corr_valid[start_idx]))
    start_conf = float(conf_bg)
    bluetooth_mode = bool(settings.bluetooth_headphone_mode)
    min_start_conf = float(settings.start_alignment_confidence_min)
    if bluetooth_mode and min_start_conf > 0.0:
        min_start_conf = min(min_start_conf, 3.0)

    start_marker_conf, marker_locked_candidate, start_idx = _bluetooth_start_marker_lock(
        rec, layout, settings, start_idx, min_start_conf
    )

    peak_corr_min = float(settings.peak_correlation_min)
    if (
        peak_corr_min > 0.0
        and peak_corr < peak_corr_min
        and (not bluetooth_mode or marker_locked_candidate is None)
    ):
        _raise_alignment_error(
            f"Low start-alignment confidence (sweep correlation {peak_corr:.3f}; "
            f"minimum {peak_corr_min:.2f}). No sweep signal was detected in the "
            "recording. Check the output device, the input device, the seal, "
            "and the playback level.",
            MeasurementFailureReason.LOW_START_CONFIDENCE,
            layout,
            settings,
            start=_build_start_result(
                start_idx,
                sweep_start_candidate,
                marker_locked_candidate,
                start_conf,
                start_marker_conf,
                conf_next,
                peak_corr,
            ),
        )

    if (
        bluetooth_mode
        and min_start_conf > 0.0
        and start_conf < min_start_conf
        and marker_locked_candidate is None
    ):
        _raise_alignment_error(
            f"Low start-alignment confidence ({start_conf:.1f}; marker {start_marker_conf:.1f}). "
            "Please reduce noise, increase playback level, or use higher latency.",
            MeasurementFailureReason.LOW_START_CONFIDENCE,
            layout,
            settings,
            start=_build_start_result(
                start_idx,
                sweep_start_candidate,
                marker_locked_candidate,
                start_conf,
                start_marker_conf,
                conf_next,
                peak_corr,
            ),
        )

    return _build_start_result(
        start_idx,
        sweep_start_candidate,
        marker_locked_candidate,
        start_conf,
        start_marker_conf,
        conf_next,
        peak_corr,
    )


def _standard_mode_end_result(start_result: StartAlignmentResult) -> EndMarkerResult:
    return EndMarkerResult(
        selected_sweep_start=int(start_result.selected_sweep_start),
        marker_1_start=-1,
        marker_2_start=-1,
        marker_confidence=0.0,
        timing_error_samples=0,
        timing_error_ms=0.0,
        spacing_error_samples=0,
    )


def _validate_aligned_sweep_window(
    rec: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
    end_result: EndMarkerResult,
) -> tuple[int, int]:
    start_idx = int(end_result.selected_sweep_start)
    end_idx = start_idx + layout.sweep_samples
    if start_idx < 0 or end_idx > len(rec):
        _raise_alignment_error(
            "Aligned recording shorter than expected. "
            "Please increase post-sweep silence or use Bluetooth mode.",
            MeasurementFailureReason.SHORT_ALIGNED_RECORDING,
            layout,
            settings,
            start=start_result,
            end=end_result if bool(settings.bluetooth_headphone_mode) else None,
        )
    return start_idx, end_idx


def _tail_after_sweep(
    rec: np.ndarray,
    end_idx: int,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
) -> np.ndarray:
    """Return the recorded decay that follows the aligned sweep.

    In standard mode the whole post-sweep silence is available. In Bluetooth
    mode the end markers are played after a shorter gap, so the tail stops at
    the gap: an end-marker packet inside the analysis window would show up as
    a spurious reflection in the impulse response.

    An empty tail is legal — a recording that stops at the sweep simply has no
    decay to offer.
    """
    end_idx = int(end_idx)
    if end_idx < 0 or end_idx >= len(rec):
        return np.zeros(0, dtype=np.float32)
    available = int(layout.post_silence_samples)
    if bool(settings.bluetooth_headphone_mode):
        available = min(int(layout.end_marker_gap_samples), available)
    if available <= 0:
        return np.zeros(0, dtype=np.float32)
    stop = min(end_idx + available, len(rec))
    return np.asarray(rec[end_idx:stop]).astype(np.float32, copy=False)


def _fallback_end_result(
    end_result: EndMarkerResult | None,
    settings: AlignmentSettings,
    marker_failure_reason: str,
    fallback_start: int,
) -> EndMarkerResult | None:
    """Build the end result for a sweep-correlation fallback, or None when
    the failure cannot be papered over.

    A reversed marker order means the recording is not what was played;
    nothing downstream can be trusted. Weak chip agreement or a small
    identity margin only means the markers are unusable for timing, which
    is exactly the case the sweep-correlation fallback exists for.
    """
    if end_result is None:
        return EndMarkerResult(
            selected_sweep_start=fallback_start,
            marker_1_start=-1,
            marker_2_start=-1,
            marker_confidence=0.0,
            timing_error_samples=0,
            timing_error_ms=0.0,
            spacing_error_samples=0,
        )
    raw_marker_conf = (
        end_result.raw_marker_confidence
        if end_result.raw_marker_confidence is not None
        else end_result.marker_confidence
    )
    strong_marker_conf_min = min(float(settings.end_marker_confidence_min), 2.5)
    reversed_marker_order = (
        raw_marker_conf >= 1.0
        and end_result.marker_identity_ratio is not None
        and end_result.marker_identity_ratio < 1.0
    )
    strong_invalid_drift = (
        marker_failure_reason == MeasurementFailureReason.TIMING_DRIFT_TOO_LARGE
        and raw_marker_conf >= strong_marker_conf_min
    )
    if reversed_marker_order or strong_invalid_drift:
        return None
    return EndMarkerResult(
        selected_sweep_start=fallback_start,
        marker_1_start=end_result.marker_1_start,
        marker_2_start=end_result.marker_2_start,
        marker_confidence=end_result.marker_confidence,
        timing_error_samples=end_result.timing_error_samples,
        timing_error_ms=end_result.timing_error_ms,
        spacing_error_samples=end_result.spacing_error_samples,
        raw_marker_confidence=end_result.raw_marker_confidence,
        marker_agreement=end_result.marker_agreement,
        marker_identity_ratio=end_result.marker_identity_ratio,
        marker_template_stretch=end_result.marker_template_stretch,
    )


def _fallback_acceptance_ok(
    start_result: StartAlignmentResult,
    sweep_rms: float,
    snr_db: float,
) -> bool:
    """Whether the sweep-correlation evidence is strong enough to stand in
    for unreliable end markers."""
    sweep_conf_ok = start_result.start_confidence >= _BLUETOOTH_FALLBACK_MIN_SWEEP_CONFIDENCE
    start_evidence_ok = (
        start_result.start_confidence >= _BLUETOOTH_FALLBACK_STRONG_SWEEP_CONFIDENCE
        or start_result.marker_locked_candidate is not None
        or start_result.start_marker_confidence >= _BLUETOOTH_FALLBACK_MIN_START_MARKER_CONFIDENCE
    )
    return (
        sweep_conf_ok
        and start_evidence_ok
        and snr_db >= _BLUETOOTH_FALLBACK_MIN_SNR_DB
        and sweep_rms >= _BLUETOOTH_FALLBACK_MIN_SWEEP_RMS
        and start_result.peak_correlation >= _BLUETOOTH_FALLBACK_MIN_PEAK_CORRELATION
    )


def _bluetooth_sweep_fallback_result(
    rec: np.ndarray,
    sweep: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
    marker_failure_reason: str,
    end_result: EndMarkerResult | None = None,
) -> MeasurementAlignmentResult | None:
    if not bool(settings.bluetooth_headphone_mode):
        return None

    fallback_start = int(start_result.sweep_correlation_candidate)
    fallback_start_result = StartAlignmentResult(
        selected_sweep_start=fallback_start,
        sweep_correlation_candidate=int(start_result.sweep_correlation_candidate),
        marker_locked_candidate=start_result.marker_locked_candidate,
        start_confidence=float(start_result.start_confidence),
        start_marker_confidence=float(start_result.start_marker_confidence),
        nextbest_confidence=float(start_result.nextbest_confidence),
        peak_correlation=float(start_result.peak_correlation),
    )
    fallback_end_result = _fallback_end_result(
        end_result, settings, marker_failure_reason, fallback_start
    )
    if fallback_end_result is None:
        return None

    start_idx, end_idx = _validate_aligned_sweep_window(
        rec,
        layout,
        settings,
        fallback_start_result,
        fallback_end_result,
    )
    sweep_rec = rec[start_idx:end_idx].astype(np.float32, copy=False)
    sweep_rms = float(np.sqrt(np.mean(np.square(sweep_rec))))
    snr_db = _estimate_bluetooth_fallback_snr_db(
        rec,
        sweep_rec,
        start_idx,
        layout,
    )
    if not _fallback_acceptance_ok(fallback_start_result, sweep_rms, snr_db):
        return None

    fallback_noise_rms = sweep_rms / (10.0 ** (snr_db / 20.0)) if 0.0 < snr_db < 120.0 else 0.0
    integrity = compute_sweep_integrity(sweep_rec, fallback_noise_rms)
    _enforce_sweep_integrity(
        layout,
        settings,
        fallback_start_result,
        integrity,
        snr_db,
        end_result=fallback_end_result,
    )
    warning_message = (
        "Bluetooth markers were unreliable; sweep correlation was used. "
        "Review repeatability before keeping."
    )
    return MeasurementAlignmentResult(
        aligned_recording=sweep_rec,
        aligned_recording_tail=_tail_after_sweep(rec, end_idx, layout, settings),
        start=fallback_start_result,
        end=fallback_end_result,
        snr_db=float(snr_db),
        diagnostics=_diagnostics_from_results(
            layout=layout,
            settings=settings,
            start=fallback_start_result,
            end=fallback_end_result,
            snr_db=float(snr_db),
            warning_reason=MeasurementWarningReason.BLUETOOTH_SWEEP_FALLBACK,
            warning_message=warning_message,
            alignment_mode="sweep_fallback",
            marker_failure_reason=marker_failure_reason,
            integrity=integrity,
        ),
    )


def _marker_peaks_in_region(
    rec: np.ndarray,
    layout: MeasurementSignalLayout,
    marker: np.ndarray,
    variants: list[tuple[np.ndarray, np.ndarray | None, float]],
    expected_start: int,
    marker_search: int,
) -> list[tuple[int, float, float, float, int, float]]:
    """Correlate one end marker's template variants around its expected start.

    Returns peak candidates as absolute sample positions; a window too short
    for the template simply yields no peaks.
    """
    search_start = max(0, expected_start - marker_search)
    search_stop = min(len(rec), expected_start + marker_search + len(marker))
    region = rec[search_start:search_stop]
    peaks: list[tuple[int, float, float, float, int, float]] = []
    for marker_template, alternate_template, marker_stretch in variants:
        marker_corr = _normalized_corr_valid(region, marker_template)
        peaks.extend(
            _marker_peak_candidates(
                marker_corr,
                region,
                marker_template,
                alternate_template,
                search_start,
                expected_start,
                layout.fs,
                marker_stretch=marker_stretch,
            )
        )
    return peaks


def _score_marker_pairs(
    peaks_1: list[tuple[int, float, float, float, int, float]],
    peaks_2: list[tuple[int, float, float, float, int, float]],
    cand: int,
    expected_marker_1: int,
    expected_marker_2: int,
    layout: MeasurementSignalLayout,
) -> list[tuple]:
    """Score every first/second marker combination for one start candidate.

    Each result is a tuple ordered (score, cand, marker_start_1,
    marker_start_2, timing_err, marker_conf, spacing_err, agreement,
    identity_ratio, stretch_1, stretch_2).
    """
    penalty_unit = max(1.0, 0.01 * layout.fs)
    pair_results: list[tuple] = []
    for (
        marker_start_1,
        marker_conf_1,
        agreement_1,
        identity_1,
        marker_len_1,
        stretch_1,
    ) in peaks_1:
        for (
            marker_start_2,
            marker_conf_2,
            agreement_2,
            identity_2,
            _marker_len_2,
            stretch_2,
        ) in peaks_2:
            spacing_stretch = 0.5 * (stretch_1 + stretch_2)
            spacing_expected = marker_len_1 + int(
                round(layout.end_marker_pair_gap_samples * spacing_stretch)
            )
            spacing_observed = marker_start_2 - marker_start_1
            if spacing_observed <= 0:
                continue

            timing_err_1 = abs(marker_start_1 - expected_marker_1)
            timing_err_2 = abs(marker_start_2 - expected_marker_2)
            timing_err = max(timing_err_1, timing_err_2)
            spacing_err = abs(spacing_observed - spacing_expected)
            marker_conf = min(marker_conf_1, marker_conf_2)
            agreement = min(agreement_1, agreement_2)
            identity_ratio = min(identity_1, identity_2)
            identity_penalty = max(0.0, 1.2 - identity_ratio) * 8.0
            score = (
                marker_conf
                - (timing_err / penalty_unit)
                - (spacing_err / penalty_unit)
                + (2.0 * agreement)
                - identity_penalty
            )
            pair_results.append(
                (
                    score,
                    cand,
                    marker_start_1,
                    marker_start_2,
                    timing_err,
                    marker_conf,
                    spacing_err,
                    agreement,
                    identity_ratio,
                    stretch_1,
                    stretch_2,
                )
            )
    return pair_results


def _choose_marker_pair(
    pair_results: list[tuple],
    end_conf_min: float,
    max_reasonable_spacing_error: int,
) -> tuple:
    """Pick the pair to report.

    The best score wins by default; a viable pair (enough confidence,
    agreement and identity) that scores strongly enough is preferred, with
    acceptable spacing above all.
    """
    best_result = max(pair_results, key=lambda result: result[0])
    viable_results = [
        result
        for result in pair_results
        if (
            result[5] >= max(1.8, end_conf_min * 0.85)
            and result[7] >= _MARKER_MIN_AGREEMENT
            and result[8] >= _MARKER_MIN_IDENTITY_RATIO
        )
    ]
    best_err_result = None
    if viable_results:
        max_viable_conf = max(result[5] for result in viable_results)
        strong_results = [
            result for result in viable_results if result[5] >= max(1.8, 0.60 * max_viable_conf)
        ]
        best_err_result = min(
            strong_results,
            key=lambda result: (
                result[6] > max_reasonable_spacing_error,
                result[4],
                result[6],
                -result[5],
            ),
        )
    return best_err_result if best_err_result is not None else best_result


def find_end_markers(
    rec_mono: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
) -> EndMarkerResult:
    rec = np.asarray(rec_mono)
    sweep_n = layout.sweep_samples
    max_start_idx = len(rec) - sweep_n
    if max_start_idx < 0:
        _raise_alignment_error(
            "Recording shorter than expected.",
            MeasurementFailureReason.SHORT_RECORDING,
            layout,
            settings,
            start=start_result,
        )

    candidates = [int(np.clip(start_result.sweep_correlation_candidate, 0, max_start_idx))]
    if start_result.selected_sweep_start != start_result.sweep_correlation_candidate:
        candidates.append(int(np.clip(start_result.selected_sweep_start, 0, max_start_idx)))

    marker_search = (
        int(round(0.22 * layout.fs))
        if bool(settings.bluetooth_headphone_mode)
        else int(round(0.08 * layout.fs))
    )
    end_conf_min = float(settings.end_marker_confidence_min)
    if bool(settings.bluetooth_headphone_mode):
        end_conf_min = min(end_conf_min, 2.5)

    marker_1 = layout.end_marker
    marker_2 = getattr(layout, "end_marker_2", layout.end_marker)
    marker_1_variants = _marker_template_variants(
        marker_1,
        marker_2,
        bool(settings.bluetooth_headphone_mode),
    )
    marker_2_variants = _marker_template_variants(
        marker_2,
        marker_1,
        bool(settings.bluetooth_headphone_mode),
    )
    max_reasonable_spacing_error = int(round(960.0 * float(layout.fs) / 48000.0))
    pair_results: list[tuple] = []
    for cand in candidates:
        expected_marker_1 = cand + sweep_n + layout.end_marker_gap_samples
        expected_marker_2 = expected_marker_1 + len(marker_1) + layout.end_marker_pair_gap_samples

        peaks_1 = _marker_peaks_in_region(
            rec, layout, marker_1, marker_1_variants, expected_marker_1, marker_search
        )
        if not peaks_1:
            continue

        peaks_2 = _marker_peaks_in_region(
            rec, layout, marker_2, marker_2_variants, expected_marker_2, marker_search
        )
        pair_results.extend(
            _score_marker_pairs(
                peaks_1, peaks_2, cand, expected_marker_1, expected_marker_2, layout
            )
        )

    if not pair_results:
        _raise_alignment_error(
            "Unable to verify end marker timing.",
            MeasurementFailureReason.END_MARKER_UNVERIFIED,
            layout,
            settings,
            start=start_result,
        )

    chosen = _choose_marker_pair(pair_results, end_conf_min, max_reasonable_spacing_error)
    (
        _score,
        start_idx,
        marker_start_1,
        marker_start_2,
        timing_err,
        marker_conf,
        spacing_err,
        agreement,
        identity_ratio,
        stretch_1,
        stretch_2,
    ) = chosen
    raw_marker_conf = marker_conf
    if agreement < _MARKER_MIN_AGREEMENT or identity_ratio < _MARKER_MIN_IDENTITY_RATIO:
        marker_conf = 0.0
    drift_ms = 1000.0 * timing_err / float(layout.fs)
    marker_template_stretch = 0.5 * (float(stretch_1) + float(stretch_2))
    return EndMarkerResult(
        selected_sweep_start=int(start_idx),
        marker_1_start=int(marker_start_1),
        marker_2_start=int(marker_start_2),
        marker_confidence=float(marker_conf),
        timing_error_samples=int(timing_err),
        timing_error_ms=float(drift_ms),
        spacing_error_samples=int(spacing_err),
        raw_marker_confidence=float(raw_marker_conf),
        marker_agreement=float(agreement),
        marker_identity_ratio=float(identity_ratio),
        marker_template_stretch=float(marker_template_stretch),
    )


def _rms(values: np.ndarray) -> float:
    if len(values) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(np.asarray(values, dtype=np.float64)))))


def _ratio_db(signal_rms: float, noise_rms: float) -> float:
    if noise_rms > 1e-12 and signal_rms > 0.0:
        return float(20.0 * np.log10(signal_rms / noise_rms))
    if signal_rms > 0.0:
        return 120.0
    return 0.0


def _noise_floor_rms(
    rec_mono: np.ndarray,
    post_noise_start: int,
    start_idx: int,
    fs: int,
) -> float:
    """RMS of the silence just before the sweep and just after it."""
    noise_win_n = int(round(0.12 * fs))
    rec = np.asarray(rec_mono)
    pre_noise = rec[max(0, start_idx - noise_win_n) : start_idx]
    post_noise = rec[post_noise_start : min(len(rec), post_noise_start + noise_win_n)]
    noise_parts = [seg for seg in (pre_noise, post_noise) if len(seg) > 8]
    if not noise_parts:
        return 0.0
    return _rms(np.concatenate(noise_parts))


def _midband_rms(aligned: np.ndarray) -> float:
    """RMS of the middle 60 % of an aligned sweep (about 63 Hz to 6.3 kHz)."""
    n = len(aligned)
    lo = int(round(0.2 * n))
    hi = max(lo + 1, int(round(0.8 * n)))
    return _rms(np.asarray(aligned)[lo:hi])


def compute_sweep_integrity(
    aligned_recording: np.ndarray,
    noise_rms: float,
    *,
    segments: int = 10,
) -> SweepIntegrity:
    """
    Level evidence that the aligned window holds the played sweep.

    ``midband_margin_db`` is the RMS of the middle 60 % of the aligned sweep
    relative to the noise floor. For a 20 Hz to 20 kHz log sweep that span
    covers roughly 63 Hz to 6.3 kHz, so headphones with little output at the
    band edges still score well. ``coverage_db`` reports the same ratio for
    each tenth of the sweep so a rolled-off but valid sweep reads as such in
    diagnostics.
    """
    aligned = np.asarray(aligned_recording, dtype=np.float64)
    n = len(aligned)
    if n == 0:
        return SweepIntegrity(
            noise_rms=float(noise_rms),
            signal_rms=0.0,
            midband_margin_db=0.0,
            coverage_db=tuple(0.0 for _ in range(segments)),
        )
    midband_rms = _midband_rms(aligned)
    edges = np.linspace(0, n, segments + 1, dtype=int)
    coverage = tuple(
        _ratio_db(_rms(aligned[edges[i] : edges[i + 1]]), noise_rms)
        if edges[i + 1] > edges[i]
        else 0.0
        for i in range(segments)
    )
    return SweepIntegrity(
        noise_rms=float(noise_rms),
        signal_rms=_rms(aligned),
        midband_margin_db=_ratio_db(midband_rms, noise_rms),
        coverage_db=coverage,
    )


def _enforce_sweep_integrity(
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
    integrity: SweepIntegrity,
    snr_db: float,
    end_result: EndMarkerResult | None = None,
) -> None:
    """
    Reject a recording only when both the alignment confidence and the
    mid-band level margin are below their minimums.

    Either metric alone has valid-measurement counterexamples: a sweep with a
    strong echo can score low on confidence while sitting 40 dB above the
    noise, and a very quiet but correct sweep can align with high confidence
    while sitting only 4 dB above the noise. Silence, hum, tones and unrelated
    signals fail both. A threshold of 0 turns that half of the check off, and
    the check needs both halves.
    """
    conf_min = float(settings.start_alignment_confidence_min)
    margin_min = float(settings.sweep_noise_margin_min_db)
    if conf_min <= 0.0 or margin_min <= 0.0:
        return
    conf = float(start_result.start_confidence)
    margin = float(integrity.midband_margin_db)
    if conf < conf_min and margin < margin_min:
        _raise_alignment_error(
            f"No usable sweep signal (alignment confidence {conf:.1f}, minimum "
            f"{conf_min:.1f}; mid-band level {margin:.1f} dB above noise, minimum "
            f"{margin_min:.1f} dB). Check the seal, the playback level, and the "
            "input device, then retry.",
            MeasurementFailureReason.LOW_SNR,
            layout,
            settings,
            start=start_result,
            end=end_result,
            snr_db=snr_db,
            integrity=integrity,
        )


def _low_snr_warning(
    settings: AlignmentSettings,
    snr_db: float,
) -> tuple[MeasurementWarningReason | None, str | None]:
    warn_db = float(settings.snr_warn_db)
    if warn_db > 0.0 and snr_db < warn_db:
        return (
            MeasurementWarningReason.LOW_SNR,
            f"Low signal-to-noise ratio ({snr_db:.1f} dB; warning below "
            f"{warn_db:.1f} dB). Check the seal, the playback level, and ambient "
            "noise before keeping this measurement.",
        )
    return None, None


def _estimate_bluetooth_fallback_snr_db(
    rec_mono: np.ndarray,
    aligned_recording: np.ndarray,
    start_idx: int,
    layout: MeasurementSignalLayout,
) -> float:
    noise_win_n = int(round(0.12 * layout.fs))
    rec = np.asarray(rec_mono)
    pre_noise_stop = max(
        0,
        int(start_idx) - int(layout.start_marker_gap_samples) - len(layout.start_marker),
    )
    pre_noise = rec[max(0, pre_noise_stop - noise_win_n) : pre_noise_stop]
    post_noise_start = (
        int(start_idx)
        + layout.sweep_samples
        + layout.end_marker_gap_samples
        + len(layout.end_marker)
        + layout.end_marker_pair_gap_samples
        + len(getattr(layout, "end_marker_2", layout.end_marker))
    )
    post_noise = rec[post_noise_start : min(len(rec), post_noise_start + noise_win_n)]
    noise_parts = [seg for seg in (pre_noise, post_noise) if len(seg) > 8]
    if noise_parts:
        noise_concat = np.concatenate(noise_parts)
        noise_rms = float(np.sqrt(np.mean(np.square(noise_concat))))
    else:
        noise_rms = 0.0
    signal_rms = float(np.sqrt(np.mean(np.square(aligned_recording))))
    if noise_rms > 1e-12 and signal_rms > 0.0:
        return float(20.0 * np.log10(signal_rms / noise_rms))
    if signal_rms > 0.0:
        return 120.0
    return 0.0


@dataclass(frozen=True)
class _BluetoothAcceptance:
    """The threshold set Bluetooth mode gates the end markers with.

    All five numbers are fixed by settings and layout; computing them once
    keeps the gate decisions readable and provably identical between the
    checks that consult them.
    """

    end_conf_min: float
    max_spacing_error_samples: int
    max_drift_samples: int
    marginal_ceiling_samples: int
    can_accept_marginal: bool


def _bluetooth_acceptance(
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
    end_result: EndMarkerResult,
) -> _BluetoothAcceptance:
    end_conf_min = min(float(settings.end_marker_confidence_min), 2.5)
    marker_conf = end_result.marker_confidence
    max_spacing_error_samples = int(round(960.0 * float(layout.fs) / 48000.0))
    max_drift_samples = int(round((float(settings.timing_drift_max_ms) / 1000.0) * layout.fs))
    marginal_ceiling_samples = int(round(0.160 * layout.fs))
    bluetooth_marginal_floor = 2.0
    bluetooth_start_evidence_ok = start_result.start_confidence >= 3.0 and (
        start_result.marker_locked_candidate is not None
        or start_result.start_marker_confidence >= 3.5
    )
    can_accept_bluetooth_marginal = (
        end_result.timing_error_samples <= marginal_ceiling_samples
        and bluetooth_start_evidence_ok
        and end_result.spacing_error_samples <= max_spacing_error_samples
        and marker_conf >= bluetooth_marginal_floor
        and (end_result.timing_error_samples > max_drift_samples or marker_conf < end_conf_min)
    )
    return _BluetoothAcceptance(
        end_conf_min=end_conf_min,
        max_spacing_error_samples=max_spacing_error_samples,
        max_drift_samples=max_drift_samples,
        marginal_ceiling_samples=marginal_ceiling_samples,
        can_accept_marginal=can_accept_bluetooth_marginal,
    )


def _bluetooth_fallback_or_raise(
    rec: np.ndarray,
    sweep: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
    end_result: EndMarkerResult,
    reason: str,
    message: str,
    snr_db: float,
    integrity: SweepIntegrity,
) -> MeasurementAlignmentResult:
    """Try the sweep-correlation fallback for an end-marker failure.

    Returns the fallback result when the markers can be discarded, and
    otherwise raises with the marker evidence attached. Never returns None.
    """
    fallback = _bluetooth_sweep_fallback_result(
        rec=rec,
        sweep=sweep,
        layout=layout,
        settings=settings,
        start_result=start_result,
        marker_failure_reason=reason,
        end_result=end_result,
    )
    if fallback is not None:
        return fallback
    _raise_alignment_error(
        message,
        reason,
        layout,
        settings,
        start=start_result,
        end=end_result,
        snr_db=snr_db,
        integrity=integrity,
    )


def _end_result_with_confidence_floor(
    end_result: EndMarkerResult,
    floor: float,
) -> EndMarkerResult:
    """Report a clean pass with the marker confidence lifted to the floor.

    The raw value stays in diagnostics; only the reported confidence is
    raised, so downstream consumers see a passing marker.
    """
    marker_conf = max(float(end_result.marker_confidence), floor)
    return EndMarkerResult(
        selected_sweep_start=end_result.selected_sweep_start,
        marker_1_start=end_result.marker_1_start,
        marker_2_start=end_result.marker_2_start,
        marker_confidence=float(marker_conf),
        timing_error_samples=end_result.timing_error_samples,
        timing_error_ms=end_result.timing_error_ms,
        spacing_error_samples=end_result.spacing_error_samples,
        raw_marker_confidence=end_result.raw_marker_confidence,
        marker_agreement=end_result.marker_agreement,
        marker_identity_ratio=end_result.marker_identity_ratio,
        marker_template_stretch=end_result.marker_template_stretch,
    )


def _align_standard_mode(
    rec: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
) -> MeasurementAlignmentResult:
    """Standard mode: the sweep correlation locates the start; there are no
    end markers to find, so the window is validated and measured directly."""
    end_result = _standard_mode_end_result(start_result)
    start_idx, end_idx = _validate_aligned_sweep_window(
        rec, layout, settings, start_result, end_result
    )
    sweep_rec = rec[start_idx:end_idx].astype(np.float32, copy=False)
    noise_rms = _noise_floor_rms(rec, end_idx, start_idx, layout.fs)
    snr_db = _ratio_db(_rms(sweep_rec), noise_rms)
    integrity = compute_sweep_integrity(sweep_rec, noise_rms)
    _enforce_sweep_integrity(layout, settings, start_result, integrity, snr_db)
    warning_reason, warning_message = _low_snr_warning(settings, snr_db)
    return MeasurementAlignmentResult(
        aligned_recording=sweep_rec,
        aligned_recording_tail=_tail_after_sweep(rec, end_idx, layout, settings),
        start=start_result,
        end=end_result,
        snr_db=float(snr_db),
        diagnostics=_diagnostics_from_results(
            layout=layout,
            settings=settings,
            start=start_result,
            end=None,
            snr_db=float(snr_db),
            warning_reason=warning_reason,
            warning_message=warning_message,
            integrity=integrity,
        ),
    )


def _bluetooth_level_evidence(
    rec: np.ndarray,
    sweep_rec: np.ndarray,
    end_result: EndMarkerResult,
    layout: MeasurementSignalLayout,
) -> tuple[float, SweepIntegrity]:
    """Measure the sweep's level against the noise after the markers.

    Computed before any marker decision so that every failure carries SNR
    and integrity metrics in its diagnostics.
    """
    noise_rms = _noise_floor_rms(
        rec,
        end_result.marker_2_start + len(getattr(layout, "end_marker_2", layout.end_marker)),
        end_result.selected_sweep_start,
        layout.fs,
    )
    snr_db = _ratio_db(_rms(sweep_rec), noise_rms)
    integrity = compute_sweep_integrity(sweep_rec, noise_rms)
    return snr_db, integrity


def _align_bluetooth_mode(
    rec: np.ndarray,
    sweep: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    start_result: StartAlignmentResult,
) -> MeasurementAlignmentResult:
    """Bluetooth mode: coded end markers verify the timing, and an
    unreliable marker pair falls back to the sweep-correlation start."""
    try:
        end_result = find_end_markers(rec, layout, settings, start_result)
    except MeasurementAlignmentError as exc:
        fallback = _bluetooth_sweep_fallback_result(
            rec=rec,
            sweep=sweep,
            layout=layout,
            settings=settings,
            start_result=start_result,
            marker_failure_reason=exc.reason,
        )
        if fallback is not None:
            return fallback
        raise

    start_idx, end_idx = _validate_aligned_sweep_window(
        rec, layout, settings, start_result, end_result
    )
    sweep_rec = rec[start_idx:end_idx].astype(np.float32, copy=False)
    snr_db, integrity = _bluetooth_level_evidence(rec, sweep_rec, end_result, layout)

    acceptance = _bluetooth_acceptance(layout, settings, start_result, end_result)
    marker_conf = end_result.marker_confidence
    if marker_conf < acceptance.end_conf_min and not acceptance.can_accept_marginal:
        return _bluetooth_fallback_or_raise(
            rec,
            sweep,
            layout,
            settings,
            start_result,
            end_result,
            MeasurementFailureReason.LOW_END_MARKER_CONFIDENCE,
            f"Low end-marker confidence ({marker_conf:.1f}). "
            "Timing reliability is low; retrying is recommended.",
            snr_db,
            integrity,
        )

    if end_result.spacing_error_samples > acceptance.max_spacing_error_samples:
        ms = 1000.0 * end_result.timing_error_samples / float(layout.fs)
        return _bluetooth_fallback_or_raise(
            rec,
            sweep,
            layout,
            settings,
            start_result,
            end_result,
            MeasurementFailureReason.TIMING_DRIFT_TOO_LARGE,
            f"Timing drift too large ({ms:.1f} ms). "
            "Please retry; Bluetooth marker spacing was unstable.",
            snr_db,
            integrity,
        )

    warning_reason: MeasurementWarningReason | None = None
    warning_message = None
    if acceptance.can_accept_marginal:
        ms = 1000.0 * end_result.timing_error_samples / float(layout.fs)
        warning_reason = MeasurementWarningReason.BLUETOOTH_MARGINAL_DRIFT
        warning_message = (
            f"Bluetooth timing drift is marginal (drift {ms:.1f} ms, "
            f"end confidence {marker_conf:.1f}). "
            "Review repeatability before keeping this measurement."
        )
    elif end_result.timing_error_samples > acceptance.max_drift_samples:
        ms = 1000.0 * end_result.timing_error_samples / float(layout.fs)
        hint = "Please retry; Bluetooth timing jitter exceeded the current tolerance."
        return _bluetooth_fallback_or_raise(
            rec,
            sweep,
            layout,
            settings,
            start_result,
            end_result,
            MeasurementFailureReason.TIMING_DRIFT_TOO_LARGE,
            f"Timing drift too large ({ms:.1f} ms). {hint}",
            snr_db,
            integrity,
        )

    if warning_reason is None:
        end_result = _end_result_with_confidence_floor(end_result, acceptance.end_conf_min)

    _enforce_sweep_integrity(
        layout, settings, start_result, integrity, snr_db, end_result=end_result
    )
    if warning_reason is None:
        warning_reason, warning_message = _low_snr_warning(settings, snr_db)
    return MeasurementAlignmentResult(
        aligned_recording=sweep_rec,
        aligned_recording_tail=_tail_after_sweep(rec, end_idx, layout, settings),
        start=start_result,
        end=end_result,
        snr_db=float(snr_db),
        diagnostics=_diagnostics_from_results(
            layout=layout,
            settings=settings,
            start=start_result,
            end=end_result,
            snr_db=float(snr_db),
            warning_reason=warning_reason,
            warning_message=warning_message,
            integrity=integrity,
        ),
    )


def align_recording_to_layout(
    rec_mono: np.ndarray,
    sweep: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
) -> MeasurementAlignmentResult:
    """Align a recorded measurement to its layout and gate it.

    Standard mode trusts the sweep correlation alone. Bluetooth mode adds
    coded end markers, discards a marker pair it cannot trust, and falls
    back to the sweep-correlation start when the fallback evidence holds.
    The gating rules are specified in docs/adr/0004-alignment-gating.md.
    """
    rec = np.asarray(rec_mono)
    if len(rec) < layout.sweep_samples:
        _raise_alignment_error(
            "Recording shorter than expected.",
            MeasurementFailureReason.SHORT_RECORDING,
            layout,
            settings,
        )
    if not np.all(np.isfinite(rec)):
        _raise_alignment_error(
            "Recording contains invalid samples. Check the input device and retry.",
            MeasurementFailureReason.INVALID_RECORDING,
            layout,
            settings,
        )

    start_result = find_start_alignment(rec, sweep, layout, settings)
    if not bool(settings.bluetooth_headphone_mode):
        return _align_standard_mode(rec, layout, settings, start_result)
    return _align_bluetooth_mode(rec, sweep, layout, settings, start_result)


ROUTING_CROSSED_MARGIN_DB = 10.0

_NOT_ROUTING_FAILURES = {
    MeasurementFailureReason.SHORT_RECORDING,
    MeasurementFailureReason.INVALID_RECORDING,
}


def align_two_channel_recording(
    rec_expected: np.ndarray,
    rec_monitor: np.ndarray,
    sweep: np.ndarray,
    layout: MeasurementSignalLayout,
    settings: AlignmentSettings,
    *,
    output_channel: int,
    expected_input: int,
    monitor_input: int,
) -> MeasurementAlignmentResult:
    """Align a two-channel stage and check the sweep reached the expected input.

    Channels are 0-based. ``rec_monitor`` is the opposite ear's input,
    recorded only for this check; it never enters the response. On success the
    result is exactly :func:`align_recording_to_layout` of ``rec_expected``,
    with the monitor's figures added to the diagnostics.
    """
    monitor: MeasurementAlignmentResult | None
    try:
        monitor = align_recording_to_layout(rec_monitor, sweep, layout, settings)
        monitor_diag = monitor.diagnostics
    except MeasurementAlignmentError as exc:
        monitor, monitor_diag = None, exc.diagnostics
    extra: dict = {
        "monitor_input": monitor_input + 1,
        "monitor_start_confidence": monitor_diag.start_confidence,
        "monitor_snr_db": monitor_diag.snr_db,
    }

    side = "L" if output_channel == 0 else "R"
    played = f"Output {output_channel + 1} ({side})"
    toggle = "off" if expected_input != output_channel else "on"
    crossed_message = (
        f"{played} was heard on input {monitor_input + 1}, not input "
        f"{expected_input + 1}. The headphone may be on backwards or the left and "
        f"right ear inputs swapped. Turn {toggle} Swap L/R inputs (Inputs panel) "
        "or fix the wiring."
    )

    def fail(base: MeasurementDiagnostics, message: str, reason: str) -> NoReturn:
        raise MeasurementAlignmentError(
            message,
            reason,
            replace(base, failure_reason=reason, failure_message=message, **extra),
        )

    try:
        result = align_recording_to_layout(rec_expected, sweep, layout, settings)
    except MeasurementAlignmentError as exc:
        if exc.reason in _NOT_ROUTING_FAILURES:
            raise
        if monitor is not None:
            fail(exc.diagnostics, crossed_message, MeasurementFailureReason.CHANNELS_CROSSED)
        fail(
            exc.diagnostics,
            f"{played} was not heard on input {expected_input + 1} or input "
            f"{monitor_input + 1}. Check that the selected output device is the one "
            "the headphone is plugged into and that its first two channels reach "
            "the headphone.",
            exc.reason,
        )

    start = int(result.end.selected_sweep_start)
    window = slice(start, start + len(result.aligned_recording))
    relative_db = _ratio_db(
        _midband_rms(np.asarray(rec_monitor)[window]),
        _midband_rms(result.aligned_recording),
    )
    extra["monitor_relative_level_db"] = relative_db
    if relative_db > ROUTING_CROSSED_MARGIN_DB:
        fail(result.diagnostics, crossed_message, MeasurementFailureReason.CHANNELS_CROSSED)
    return replace(result, diagnostics=replace(result.diagnostics, **extra))
