"""Unit tests for the helper functions Phase 4 split out of the long
alignment routines. They pin the behaviour of each piece on its own so the
split is provably the same algorithm, not just a passing end-to-end suite."""

import numpy as np
import pytest
from helpers import bluetooth_alignment_settings, short_layout

from dms.measurement_alignment import (
    EndMarkerResult,
    StartAlignmentResult,
    _bluetooth_acceptance,
    _bluetooth_level_evidence,
    _end_result_with_confidence_floor,
    _fallback_acceptance_ok,
    _fallback_end_result,
    _marker_peaks_in_region,
)


def _start_result(**overrides) -> StartAlignmentResult:
    base = dict(
        selected_sweep_start=1000,
        sweep_correlation_candidate=1000,
        marker_locked_candidate=None,
        start_confidence=4.0,
        start_marker_confidence=5.0,
        background_confidence=4.0,
        nextbest_confidence=2.0,
        peak_correlation=0.8,
    )
    base.update(overrides)
    return StartAlignmentResult(**base)


def _end_result(**overrides) -> EndMarkerResult:
    base = dict(
        selected_sweep_start=1000,
        marker_1_start=1500,
        marker_2_start=1600,
        marker_confidence=3.0,
        timing_error_samples=10,
        timing_error_ms=0.2,
        spacing_error_samples=5,
        raw_marker_confidence=3.0,
        marker_agreement=0.9,
        marker_identity_ratio=0.95,
        marker_template_stretch=1.0,
    )
    base.update(overrides)
    return EndMarkerResult(**base)


def test_fallback_end_result_without_markers_is_all_zeros() -> None:
    settings = bluetooth_alignment_settings()
    result = _fallback_end_result(None, settings, "timing", 4321)
    assert result is not None
    assert result.selected_sweep_start == 4321
    assert result.marker_1_start == -1
    assert result.marker_2_start == -1
    assert result.marker_confidence == 0.0


def test_fallback_end_result_rejects_reversed_marker_order() -> None:
    settings = bluetooth_alignment_settings()
    reversed_markers = _end_result(marker_identity_ratio=0.5, raw_marker_confidence=2.0)
    assert _fallback_end_result(reversed_markers, settings, "timing", 1000) is None


def test_fallback_end_result_keeps_weak_but_ordered_markers() -> None:
    settings = bluetooth_alignment_settings()
    weak = _end_result(marker_confidence=0.0, raw_marker_confidence=0.0, marker_identity_ratio=0.4)
    kept = _fallback_end_result(weak, settings, "timing", 1000)
    assert kept is not None
    assert kept.marker_confidence == 0.0
    assert kept.raw_marker_confidence == 0.0


def test_fallback_acceptance_rejects_low_snr() -> None:
    assert _fallback_acceptance_ok(_start_result(), sweep_rms=0.01, snr_db=-5.0) is False
    assert _fallback_acceptance_ok(_start_result(), sweep_rms=0.05, snr_db=30.0) is True


def test_fallback_acceptance_requires_start_evidence() -> None:
    weak_start = _start_result(start_confidence=0.5, start_marker_confidence=0.0)
    assert _fallback_acceptance_ok(weak_start, sweep_rms=0.05, snr_db=30.0) is False
    # A marker lock alone does not clear the sweep-confidence gate; it needs
    # a real correlation start (>= 3.0) plus the lock as evidence.
    locked = _start_result(
        start_confidence=3.0, start_marker_confidence=0.0, marker_locked_candidate=1000
    )
    assert _fallback_acceptance_ok(locked, sweep_rms=0.05, snr_db=30.0) is True


def test_bluetooth_acceptance_marginal_needs_strong_start_evidence() -> None:
    _sweep, layout = short_layout(bluetooth=True)
    settings = bluetooth_alignment_settings()
    marginal_end = _end_result(
        timing_error_samples=int(round(0.1 * layout.fs)),
        spacing_error_samples=10,
        marker_confidence=2.1,
    )
    strong_start = _start_result(start_confidence=3.5)
    acceptance = _bluetooth_acceptance(layout, settings, strong_start, marginal_end)
    assert acceptance.can_accept_marginal is True

    weak_start = _start_result(start_confidence=1.0)
    acceptance = _bluetooth_acceptance(layout, settings, weak_start, marginal_end)
    assert acceptance.can_accept_marginal is False


def test_end_result_confidence_floor_keeps_raw_value() -> None:
    end = _end_result(marker_confidence=1.5, raw_marker_confidence=1.5)
    lifted = _end_result_with_confidence_floor(end, 2.5)
    assert lifted.marker_confidence == 2.5
    assert lifted.raw_marker_confidence == 1.5
    assert lifted.timing_error_samples == end.timing_error_samples


def test_marker_peaks_in_region_short_window_yields_no_peaks() -> None:
    _sweep, layout = short_layout(bluetooth=True)
    rec = np.zeros(len(layout.excitation), dtype=np.float32)
    template = np.tile(np.linspace(-1.0, 1.0, 32, dtype=np.float32), 4)
    peaks = _marker_peaks_in_region(
        rec,
        layout,
        template,
        [(template, None, 1.0)],
        expected_start=len(rec) + 10_000,
        marker_search=int(round(0.05 * layout.fs)),
    )
    assert peaks == []


def test_bluetooth_level_evidence_reports_snr_and_integrity() -> None:
    _sweep, layout = short_layout(bluetooth=True)
    rec = np.zeros(int(1.5 * layout.fs), dtype=np.float32)
    rng = np.random.default_rng(7)
    sweep_rec = rng.normal(0.0, 0.01, layout.sweep_samples).astype(np.float32)
    snr_db, integrity = _bluetooth_level_evidence(rec, sweep_rec, _end_result(), layout)
    assert snr_db > 0.0
    assert integrity.signal_rms == pytest.approx(float(np.sqrt(np.mean(np.square(sweep_rec)))))
    assert integrity.noise_rms == pytest.approx(0.0, abs=1e-12)
