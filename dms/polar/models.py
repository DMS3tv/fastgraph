"""Data models for free-field polar / directivity speaker measurements."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from dms.processing import SweepDeconvolution, TimeGate

POLAR_STEP_OPTIONS: tuple[int, ...] = (10, 15, 30, 45)


@dataclass
class PolarScanConfig:
    symmetry: Literal["half", "front", "full"] = "half"
    step_deg: int = 30
    plane: Literal["horizontal", "vertical"] = "horizontal"
    sweeps_per_angle: int = 2
    auto_keep: bool = False
    measurement_method: Literal["rotate_speaker", "move_mic", "side_mounted"] = "rotate_speaker"

    def normalized_step(self) -> int:
        step = int(self.step_deg)
        return step if step in POLAR_STEP_OPTIONS else 30


@dataclass
class PolarGeometry:
    mic_distance_m: float = 1.0
    speaker_height_m: float = 1.2
    mic_height_m: float = 1.2
    unit: Literal["m", "ft"] = "m"


@dataclass
class PolarAngleData:
    angle_deg: int
    deconvolutions: list[SweepDeconvolution] = field(default_factory=list)
    raw_curves: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    notes: str = ""

    @property
    def sweep_count(self) -> int:
        return max(len(self.deconvolutions), len(self.raw_curves))


@dataclass
class PolarSession:
    title: str = "Speaker Directivity"
    config: PolarScanConfig = field(default_factory=PolarScanConfig)
    geometry: PolarGeometry = field(default_factory=PolarGeometry)
    gate: TimeGate = field(default_factory=lambda: TimeGate(enabled=True, pre_ms=1.0, post_ms=5.0))
    normalized_to_on_axis: bool = True
    smoothing_fraction: int = 12
    angles: dict[int, PolarAngleData] = field(default_factory=dict)

    def target_angles(self) -> list[int]:
        """Return ordered measurement angles for the configured symmetry and step."""
        step = self.config.normalized_step()
        if self.config.symmetry == "half":
            vals = list(range(0, 181, step))
            if vals[-1] != 180:
                vals.append(180)
            return vals
        if self.config.symmetry == "front":
            pos = list(range(0, 91, step))
            if pos[-1] != 90:
                pos.append(90)
            neg = [-a for a in reversed(pos) if a != 0]
            return neg + pos
        pos = list(range(0, 181, step))
        if pos[-1] != 180:
            pos.append(180)
        neg = [-a for a in reversed(pos) if a != 0]
        return neg + pos

    def full_angles(self) -> list[int]:
        """Return the symmetric -180..+180 angle grid at the configured step."""
        step = self.config.normalized_step()
        pos = list(range(0, 181, step))
        if pos[-1] != 180:
            pos.append(180)
        neg = [-a for a in reversed(pos) if a != 0]
        return neg + pos

    def get_or_create_angle(self, angle_deg: int) -> PolarAngleData:
        angle = int(angle_deg)
        data = self.angles.get(angle)
        if data is None:
            data = PolarAngleData(angle_deg=angle)
            self.angles[angle] = data
        return data

    def is_angle_complete(self, angle_deg: int) -> bool:
        data = self.angles.get(int(angle_deg))
        if data is None:
            return False
        return data.sweep_count >= max(1, int(self.config.sweeps_per_angle))

    def completed_count(self) -> int:
        return sum(1 for angle in self.target_angles() if self.is_angle_complete(angle))

    def next_incomplete_angle(self, after: int | None = None) -> int | None:
        """Pick 0° first if incomplete, else next incomplete angle wrapping around."""
        targets = self.target_angles()
        if not targets:
            return None
        if 0 in targets and not self.is_angle_complete(0):
            return 0
        if after is not None and int(after) in targets:
            start = (targets.index(int(after)) + 1) % len(targets)
        else:
            start = 0
        for offset in range(len(targets)):
            candidate = targets[(start + offset) % len(targets)]
            if not self.is_angle_complete(candidate):
                return candidate
        return None
