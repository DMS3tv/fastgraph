"""Directivity grid, radial polar slice, and per-angle FR processing."""

from __future__ import annotations

import warnings
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from dms.polar.models import PolarAngleData, PolarSession
from dms.processing import (
    TimeGate,
    frequency_response_from_ir,
    gate_ms_to_cutoff_hz,
    smooth_fractional_octave,
    window_impulse_response,
)

POLAR_FREQ_GRID: np.ndarray = np.geomspace(20.0, 20000.0, 360)
DEFAULT_RADIAL_FREQS_HZ: tuple[float, ...] = (500.0, 1000.0, 2000.0, 4000.0, 8000.0, 12000.0)


@dataclass(frozen=True)
class DirectivityGrid:
    """2D angle × frequency response matrix with NaN for unmeasured rows."""

    freqs: np.ndarray
    angles_deg: np.ndarray
    mag_db: np.ndarray
    measured_mask: np.ndarray
    normalized: bool
    gate_cutoff_hz: float | None
    plane: str = "horizontal"


def _interp_log_freq(
    src_freqs: np.ndarray, src_mag: np.ndarray, dst_freqs: np.ndarray
) -> np.ndarray:
    f = np.asarray(src_freqs, dtype=np.float64)
    m = np.asarray(src_mag, dtype=np.float64)
    valid = np.isfinite(f) & (f > 0.0) & np.isfinite(m)
    if np.count_nonzero(valid) < 2:
        return np.full(dst_freqs.shape, np.nan, dtype=np.float64)
    f = f[valid]
    m = m[valid]
    order = np.argsort(f)
    return np.interp(
        np.log10(dst_freqs),
        np.log10(f[order]),
        m[order],
        left=np.nan,
        right=np.nan,
    )


def _power_average_db(curves_db: list[np.ndarray]) -> np.ndarray:
    stack = np.vstack(curves_db)
    with np.errstate(over="ignore", under="ignore", invalid="ignore"), warnings.catch_warnings():
        # Bins unmeasured at every angle are expected; they become NaN below.
        warnings.simplefilter("ignore", category=RuntimeWarning)
        linear_power = np.power(10.0, stack / 10.0)
        mean_power = np.nanmean(linear_power, axis=0)
        avg_db = 10.0 * np.log10(np.clip(mean_power, 1e-24, None))
    all_nan = np.all(~np.isfinite(stack), axis=0)
    avg_db[all_nan] = np.nan
    return avg_db


def angle_average_curve(
    angle_data: PolarAngleData,
    gate: TimeGate,
    smoothing_fraction: int = 12,
    freqs_out: np.ndarray = POLAR_FREQ_GRID,
) -> tuple[np.ndarray, np.ndarray] | None:
    """Compute the gated, power-averaged, smoothed FR curve for one polar angle."""
    dst_freqs = np.asarray(freqs_out, dtype=np.float64)
    curves: list[np.ndarray] = []

    # Process both sources: a loaded session populates raw_curves and new
    # sweeps append to deconvolutions, so an if/elif here would silently drop
    # the loaded curves as soon as one new sweep was measured.
    if angle_data.deconvolutions:
        for deconv in angle_data.deconvolutions:
            if gate.enabled:
                ir_win = window_impulse_response(deconv, **gate.window_kwargs())
            else:
                ir_win = window_impulse_response(deconv)
            freqs, mag_db = frequency_response_from_ir(ir_win, deconv.fs, bin_hz_max=0.5)
            curves.append(_interp_log_freq(freqs, mag_db, dst_freqs))
    if angle_data.raw_curves:
        for freqs, mag_db in angle_data.raw_curves:
            curves.append(_interp_log_freq(freqs, mag_db, dst_freqs))

    if not curves:
        return None

    avg_db = _power_average_db(curves)
    if smoothing_fraction and smoothing_fraction > 0:
        finite = np.isfinite(avg_db)
        if np.count_nonzero(finite) >= 3:
            sm_f, sm_m = smooth_fractional_octave(
                dst_freqs[finite], avg_db[finite], fraction=int(smoothing_fraction)
            )
            avg_db = _interp_log_freq(sm_f, sm_m, dst_freqs)
    return dst_freqs, avg_db


def compute_directivity_grid(
    session: PolarSession,
    freqs_out: np.ndarray = POLAR_FREQ_GRID,
) -> DirectivityGrid:
    """Build a symmetric -180..+180 directivity grid from captured angles."""
    dst_freqs = np.asarray(freqs_out, dtype=np.float64)
    angles_list = session.full_angles()
    angles_arr = np.asarray(angles_list, dtype=np.int64)
    mag_db = np.full((len(angles_list), dst_freqs.size), np.nan, dtype=np.float64)
    measured_mask = np.zeros(len(angles_list), dtype=bool)

    angle_curves: dict[int, np.ndarray] = {}
    for angle, data in session.angles.items():
        if data.sweep_count <= 0:
            continue
        res = angle_average_curve(data, session.gate, session.smoothing_fraction, dst_freqs)
        if res is not None:
            angle_curves[int(angle)] = res[1]

    for row_idx, angle in enumerate(angles_list):
        curve = angle_curves.get(angle)
        if curve is None and session.config.symmetry == "half":
            mirror = abs(angle)
            curve = angle_curves.get(mirror)
        if curve is not None:
            mag_db[row_idx] = curve
            measured_mask[row_idx] = True

    normalized = False
    if session.normalized_to_on_axis and 0 in angle_curves:
        on_axis = angle_curves[0]
        for row_idx in range(len(angles_list)):
            if measured_mask[row_idx]:
                mag_db[row_idx] = mag_db[row_idx] - on_axis
        normalized = True

    gate_cutoff_hz = gate_ms_to_cutoff_hz(session.gate.post_ms) if session.gate.enabled else None
    return DirectivityGrid(
        freqs=dst_freqs,
        angles_deg=angles_arr,
        mag_db=mag_db,
        measured_mask=measured_mask,
        normalized=normalized,
        gate_cutoff_hz=gate_cutoff_hz,
        plane=session.config.plane,
    )


def compute_radial_slices(
    grid: DirectivityGrid,
    slice_freqs_hz: Sequence[float] = DEFAULT_RADIAL_FREQS_HZ,
) -> dict[float, tuple[np.ndarray, np.ndarray]]:
    """Extract angle-vs-dB polar slices at the requested frequencies."""
    slices: dict[float, tuple[np.ndarray, np.ndarray]] = {}
    if grid.freqs.size == 0 or grid.angles_deg.size == 0:
        return slices
    log_freqs = np.log10(grid.freqs)
    for freq in slice_freqs_hz:
        target = float(freq)
        if target <= 0.0:
            continue
        idx = int(np.argmin(np.abs(log_freqs - np.log10(target))))
        vals = grid.mag_db[:, idx].astype(np.float64, copy=True)
        if not grid.normalized and np.any(np.isfinite(vals)):
            vals = vals - float(np.nanmax(vals))
        slices[target] = (grid.angles_deg.copy(), vals)
    return slices
