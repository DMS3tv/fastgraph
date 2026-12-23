"""Session save/load and VituixCAD/REW-compatible .txt export for polar scans."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

from dms.file_io import atomic_write_text, load_json_with_backup
from dms.polar.models import (
    PolarAngleData,
    PolarGeometry,
    PolarScanConfig,
    PolarSession,
)
from dms.polar.processing import POLAR_FREQ_GRID, angle_average_curve
from dms.processing import TimeGate

logger = logging.getLogger(__name__)


def _encode_values(values: np.ndarray) -> list[float | None]:
    """Serialize a float array, mapping non-finite values to JSON null.

    ``NaN``/``inf`` bins are unmeasured, not 0 dB; null round-trips back to
    ``np.nan`` on load instead of becoming a fabricated measurement.
    """
    return [
        float(v) if np.isfinite(v) else None for v in np.asarray(values, dtype=float)
    ]


def _decode_values(values: object) -> np.ndarray:
    """Restore a serialized float array, mapping null back to ``np.nan``."""
    return np.asarray(
        [np.nan if v is None else float(v) for v in values], dtype=np.float64  # type: ignore[union-attr]
    )


def save_polar_session(session: PolarSession, path: Path | str) -> None:
    """Serialize a polar session (config, geometry, gate, and angle curves) to JSON."""
    target = Path(path)
    angles_payload: dict[str, dict[str, object]] = {}
    for angle, data in sorted(session.angles.items()):
        curves_payload: list[dict[str, list[float | None]]] = []
        for freqs, mag in data.raw_curves:
            curves_payload.append(
                {"freqs": _encode_values(freqs), "mag_db": _encode_values(mag)}
            )
        # Persist each deconvolution as its own gated curve, not a single
        # pre-averaged snapshot: collapsing them discarded the sweep count
        # and any chance of re-averaging the individual sweeps after reload.
        for deconv in data.deconvolutions:
            single = PolarAngleData(angle_deg=int(angle), deconvolutions=[deconv])
            curve = angle_average_curve(single, session.gate, 0, POLAR_FREQ_GRID)
            if curve is not None:
                curves_payload.append(
                    {"freqs": _encode_values(curve[0]), "mag_db": _encode_values(curve[1])}
                )
            else:
                logger.warning(
                    "Skipping a deconvolution that produced no curve at angle %s; "
                    "it will not be persisted.",
                    int(angle),
                )
        angles_payload[str(int(angle))] = {
            "angle_deg": int(angle),
            "notes": data.notes,
            "raw_curves": curves_payload,
        }

    payload = {
        "version": 1,
        "title": session.title,
        "config": {
            "symmetry": session.config.symmetry,
            "step_deg": int(session.config.step_deg),
            "plane": session.config.plane,
            "sweeps_per_angle": int(session.config.sweeps_per_angle),
            "auto_keep": bool(session.config.auto_keep),
            "measurement_method": session.config.measurement_method,
        },
        "geometry": {
            "mic_distance_m": float(session.geometry.mic_distance_m),
            "speaker_height_m": float(session.geometry.speaker_height_m),
            "mic_height_m": float(session.geometry.mic_height_m),
            "unit": session.geometry.unit,
        },
        "gate": {
            "enabled": bool(session.gate.enabled),
            "pre_ms": float(session.gate.pre_ms),
            "post_ms": float(session.gate.post_ms),
        },
        "normalized_to_on_axis": bool(session.normalized_to_on_axis),
        "smoothing_fraction": int(session.smoothing_fraction),
        "angles": angles_payload,
    }
    atomic_write_text(target, json.dumps(payload, indent=2), validate=json.loads)


def load_polar_session(path: Path | str) -> PolarSession:
    """Load a polar session JSON file.

    A damaged file is moved aside by ``load_json_with_backup`` (preserving it
    for manual recovery) and reported as a ``ValueError`` naming the backup,
    instead of surfacing a raw ``JSONDecodeError``.
    """
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(f"{source.name} does not exist.")
    raw, error = load_json_with_backup(source)
    if error is not None:
        raise ValueError(error)
    if raw is None:  # pragma: no cover - guarded by the exists() check above
        raise FileNotFoundError(f"{source.name} does not exist.")
    cfg = raw.get("config", {})
    geo = raw.get("geometry", {})
    gate = raw.get("gate", {})
    raw_sym = str(cfg.get("symmetry", "half"))
    symmetry = raw_sym if raw_sym in {"half", "front", "full"} else "half"
    raw_method = str(cfg.get("measurement_method", "rotate_speaker"))
    method = (
        raw_method
        if raw_method in {"rotate_speaker", "move_mic", "side_mounted"}
        else "rotate_speaker"
    )
    session = PolarSession(
        title=str(raw.get("title", "Speaker Directivity")),
        config=PolarScanConfig(
            symmetry=symmetry,  # type: ignore[arg-type]
            step_deg=int(cfg.get("step_deg", 30)),
            plane="vertical" if cfg.get("plane") == "vertical" else "horizontal",
            sweeps_per_angle=max(1, int(cfg.get("sweeps_per_angle", 2))),
            auto_keep=bool(cfg.get("auto_keep", False)),
            measurement_method=method,  # type: ignore[arg-type]
        ),
        geometry=PolarGeometry(
            mic_distance_m=float(geo.get("mic_distance_m", 1.0)),
            speaker_height_m=float(geo.get("speaker_height_m", 1.2)),
            mic_height_m=float(geo.get("mic_height_m", 1.2)),
            unit="ft" if geo.get("unit") == "ft" else "m",
        ),
        gate=TimeGate(
            enabled=bool(gate.get("enabled", True)),
            pre_ms=float(gate.get("pre_ms", 1.0)),
            post_ms=float(gate.get("post_ms", 5.0)),
        ),
        normalized_to_on_axis=bool(raw.get("normalized_to_on_axis", True)),
        smoothing_fraction=int(raw.get("smoothing_fraction", 12)),
    )
    for key, entry in raw.get("angles", {}).items():
        angle = int(entry.get("angle_deg", key))
        raw_curves = [
            (_decode_values(c["freqs"]), _decode_values(c["mag_db"]))
            for c in entry.get("raw_curves", [])
            if c.get("freqs") and c.get("mag_db")
        ]
        session.angles[angle] = PolarAngleData(
            angle_deg=angle,
            raw_curves=raw_curves,
            notes=str(entry.get("notes", "")),
        )
    return session


def export_polar_txt_folder(session: PolarSession, directory: Path | str) -> list[Path]:
    """Export VituixCAD/REW-compatible two-column angle .txt files."""
    out_dir = Path(directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for angle in sorted(session.angles.keys()):
        data = session.angles[angle]
        if data.sweep_count <= 0:
            continue
        avg = angle_average_curve(data, session.gate, session.smoothing_fraction, POLAR_FREQ_GRID)
        if avg is None:
            continue
        freqs, mag_db = avg
        valid = np.isfinite(freqs) & np.isfinite(mag_db)
        if not np.any(valid):
            continue
        prefix = f"{int(angle)}deg.txt"
        out_path = out_dir / prefix
        lines = [
            f"* FastGraph Polar Export — {session.title}",
            f"* Plane: {session.config.plane} | Angle: {int(angle)} deg",
            f"* Gate: {'on' if session.gate.enabled else 'off'} "
            f"(pre {session.gate.pre_ms:.2f} ms, post {session.gate.post_ms:.2f} ms)",
        ]
        for f_val, m_val in zip(freqs[valid], mag_db[valid]):
            lines.append(f"{f_val:.3f}\t{m_val:.3f}")
        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(out_path)
    return written
