"""The R&D display maths: what a row draws, at what offset, as what delta.

Pure functions and one curve cache; no widget state. The widget passes the
session, the HRTF resolver and the missing-HRTF sink in, so every rule here
can be read — and tested — without a window.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from dms.hrtf import HRTFCurve
from dms.processing import DEFAULT_SMOOTHING, VariationBand, smooth_fractional_octave
from dms.rnd.models import RnDGroup, RnDMeasurement


def cached_hrtf_curve(path: str) -> HRTFCurve:
    """Return a parsed ``HRTFCurve``, reusing one while the file is unchanged.

    A redraw asks for the same handful of files once per measurement; without
    the cache every one of those reads and interpolates the file again.
    """
    stat = os.stat(path)
    return _parsed_hrtf_curve(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=24)
def _parsed_hrtf_curve(path: str, _mtime_ns: int, _size: int) -> HRTFCurve:
    return HRTFCurve(path)


def hrtf_label(path: str | None, name: str | None) -> str:
    label = str(name or "").strip()
    if label:
        return label
    requested_path = str(path or "")
    return Path(requested_path).stem if requested_path else "Unknown"


def resolve_hrtf_path(path: str | None, name: str | None, options: list[tuple[str, str]]) -> str:
    """The installed HRTF a measurement's stored path/name points at, or ""."""
    requested_path = str(path or "")
    if requested_path and Path(requested_path).exists():
        return requested_path
    requested_name = str(name or "").strip()
    fallback_name = Path(requested_path).stem if requested_path else ""
    wanted = (requested_name or fallback_name).casefold()
    if wanted:
        for label, value in options:
            if value and label.casefold() == wanted:
                return value
    return ""


def displayed_offset_db(
    measurement: RnDMeasurement,
    group: RnDGroup | None,
    session,
) -> float:
    """Vertical offset applied to the displayed curve: measurement plus group."""
    offset = float(measurement.vertical_offset_db)
    if group is None:
        parent_id = session.parent_group_id(measurement.id)
        group = session.group_by_id(parent_id) if parent_id is not None else None
    if group is not None:
        offset += float(group.vertical_offset_db)
    return offset


def display_mag(
    measurement: RnDMeasurement,
    group: RnDGroup | None,
    *,
    session,
    resolve_hrtf,
    missing_names: set[str],
) -> np.ndarray:
    """The magnitudes a row shows: HRTF applied where it resolves, offsets added."""
    mag = np.array(measurement.mag_db, dtype=float, copy=True)
    hrtf_path = resolve_hrtf(measurement.hrtf_path, measurement.hrtf_name)
    if hrtf_path:
        try:
            mag = cached_hrtf_curve(hrtf_path).apply(measurement.freqs, mag)
        except Exception:
            missing_names.add(hrtf_label(measurement.hrtf_path, measurement.hrtf_name))
    elif measurement.hrtf_path or measurement.hrtf_name:
        missing_names.add(hrtf_label(measurement.hrtf_path, measurement.hrtf_name))
    return mag + displayed_offset_db(measurement, group, session)


def smooth_curve(
    freqs: np.ndarray, mag_db: np.ndarray, fraction: int | None
) -> tuple[np.ndarray, np.ndarray]:
    fraction = int(fraction or DEFAULT_SMOOTHING)
    if fraction <= 0:
        return freqs, mag_db
    return smooth_fractional_octave(freqs, mag_db, fraction=fraction)


def with_mag(measurement: RnDMeasurement, mag_db: np.ndarray) -> RnDMeasurement:
    copy = RnDMeasurement(
        id=measurement.id,
        name=measurement.name,
        freqs=measurement.freqs,
        mag_db=np.array(mag_db, dtype=float, copy=True),
        metadata=dict(measurement.metadata),
        rig=measurement.rig,
        input_device_label=measurement.input_device_label,
        input_channel_index=measurement.input_channel_index,
        input_channel_label=measurement.input_channel_label,
        output_device_label=measurement.output_device_label,
        timestamp=measurement.timestamp,
        notes=measurement.notes,
        change_status=measurement.change_status,
        milestone=measurement.milestone,
        top_visible=measurement.top_visible,
        pinned=measurement.pinned,
        color=measurement.color,
        hrtf_path=measurement.hrtf_path,
        hrtf_name=measurement.hrtf_name,
        vertical_offset_db=measurement.vertical_offset_db,
    )
    return copy


def delta_reference_curve(curve: object) -> tuple[np.ndarray, np.ndarray]:
    if len(curve) == 2:
        freqs, mag = curve
        return freqs, mag
    return curve.freqs, curve.median


def bottom_delta_items(
    items: list[tuple[str, object, object]],
) -> tuple[
    list[tuple[RnDMeasurement, np.ndarray, np.ndarray]],
    list[tuple[RnDGroup, VariationBand]],
    bool,
]:
    if len(items) < 2:
        return [], [], True
    _ref_kind, _ref_owner, ref_curve = items[0]
    ref_freqs, ref_mag = delta_reference_curve(ref_curve)
    measurement_deltas: list[tuple[RnDMeasurement, np.ndarray, np.ndarray]] = []
    variation_deltas: list[tuple[RnDGroup, VariationBand]] = []
    for kind, owner, curve in items[1:]:
        if kind == "measurement":
            freqs, mag = curve
            ref = np.interp(freqs, ref_freqs, ref_mag)
            measurement_deltas.append((owner, freqs, mag - ref))
        else:
            ref = np.interp(curve.freqs, ref_freqs, ref_mag)
            variation_deltas.append(
                (
                    owner,
                    VariationBand(
                        curve.freqs,
                        curve.p10 - ref,
                        curve.p25 - ref,
                        curve.median - ref,
                        curve.p75 - ref,
                        curve.p90 - ref,
                        None if curve.p0 is None else curve.p0 - ref,
                        None if curve.p100 is None else curve.p100 - ref,
                    ),
                )
            )
    return measurement_deltas, variation_deltas, False
