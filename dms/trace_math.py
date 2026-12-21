"""Pure trace arithmetic operations on frequency-response curves (in dB)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from dms.processing import F_REF, normalize_at_1khz


@dataclass(frozen=True)
class TraceMathOp:
    key: str
    label: str
    requires_b: bool = True
    uses_scalar: bool = False
    scalar_suffix: str = ""
    default_scalar: float = 1.0


TRACE_MATH_OPERATIONS: tuple[TraceMathOp, ...] = (
    TraceMathOp("sub", "A − B (Difference / Ratio A÷B)", requires_b=True),
    TraceMathOp("add", "A + B (Sum / Product A×B)", requires_b=True),
    TraceMathOp("rms_avg", "RMS Average (A, B)", requires_b=True),
    TraceMathOp("db_avg", "dB Average (A, B)", requires_b=True),
    TraceMathOp("power_sum", "Power Sum (A ⊕ B)", requires_b=True),
    TraceMathOp("mag_sum", "Magnitude Sum (|A| + |B|)", requires_b=True),
    TraceMathOp("invert", "Invert (−A)", requires_b=False),
    TraceMathOp("scale", "Scale (A × k)", requires_b=False, uses_scalar=True, default_scalar=1.0),
    TraceMathOp(
        "offset",
        "Offset (A + c dB)",
        requires_b=False,
        uses_scalar=True,
        scalar_suffix=" dB",
        default_scalar=0.0,
    ),
)

_OPS_BY_KEY = {op.key: op for op in TRACE_MATH_OPERATIONS}


def get_trace_math_op(key: str) -> TraceMathOp:
    op = _OPS_BY_KEY.get(str(key))
    if op is None:
        raise ValueError(f"Unknown trace math operation: {key}")
    return op


def _clean_curve(
    freqs: np.ndarray, mag_db: np.ndarray, label: str
) -> tuple[np.ndarray, np.ndarray]:
    f = np.asarray(freqs, dtype=np.float64).ravel()
    m = np.asarray(mag_db, dtype=np.float64).ravel()
    if f.size == 0 or f.size != m.size:
        raise ValueError(f"{label} must have matching non-empty frequency and magnitude arrays.")
    mask = np.isfinite(f) & (f > 0.0) & np.isfinite(m)
    f = f[mask]
    m = m[mask]
    if f.size < 2:
        raise ValueError(f"{label} needs at least 2 valid frequency points.")
    order = np.argsort(f)
    return f[order], m[order]


def align_traces(
    freqs_a: np.ndarray,
    mag_a: np.ndarray,
    freqs_b: np.ndarray,
    mag_b: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Align trace B onto trace A's overlapping grid using log-frequency interpolation."""
    fa, ma = _clean_curve(freqs_a, mag_a, "Trace A")
    fb, mb = _clean_curve(freqs_b, mag_b, "Trace B")
    low = max(float(fa[0]), float(fb[0]))
    high = min(float(fa[-1]), float(fb[-1]))
    overlap = (fa >= low) & (fa <= high)
    if int(np.count_nonzero(overlap)) < 2:
        raise ValueError("Traces do not share enough overlapping frequencies.")
    f_common = fa[overlap]
    a_common = ma[overlap]
    b_common = np.interp(np.log10(f_common), np.log10(fb), mb)
    return f_common, a_common, b_common


def compute_trace_math(
    op: str,
    trace_a: tuple[np.ndarray, np.ndarray],
    trace_b: tuple[np.ndarray, np.ndarray] | None = None,
    *,
    scalar: float = 1.0,
    normalize_1khz: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute a trace arithmetic operation and return ``(freqs, result_db)``."""
    spec = get_trace_math_op(op)
    if spec.requires_b:
        if trace_b is None:
            raise ValueError(f"{spec.label} requires a second trace (B).")
        freqs, a, b = align_traces(trace_a[0], trace_a[1], trace_b[0], trace_b[1])
        if spec.key == "sub":
            result = a - b
        elif spec.key == "add":
            result = a + b
        elif spec.key == "rms_avg":
            power = 0.5 * (np.power(10.0, a / 10.0) + np.power(10.0, b / 10.0))
            result = 10.0 * np.log10(np.clip(power, 1e-18, None))
        elif spec.key == "db_avg":
            result = 0.5 * (a + b)
        elif spec.key == "power_sum":
            power = np.power(10.0, a / 10.0) + np.power(10.0, b / 10.0)
            result = 10.0 * np.log10(np.clip(power, 1e-18, None))
        elif spec.key == "mag_sum":
            mag = np.power(10.0, a / 20.0) + np.power(10.0, b / 20.0)
            result = 20.0 * np.log10(np.clip(mag, 1e-18, None))
        else:  # pragma: no cover - defensive
            raise ValueError(f"Unsupported binary trace math operation: {spec.key}")
    else:
        freqs, a = _clean_curve(trace_a[0], trace_a[1], "Trace A")
        k = float(scalar)
        if not np.isfinite(k):
            raise ValueError("Scalar value must be finite.")
        if spec.key == "invert":
            result = -a
        elif spec.key == "scale":
            result = a * k
        elif spec.key == "offset":
            result = a + k
        else:  # pragma: no cover - defensive
            raise ValueError(f"Unsupported unary trace math operation: {spec.key}")

    if normalize_1khz:
        result = normalize_at_1khz(freqs, result, f_ref=F_REF)
    return freqs, result


def default_result_name(
    op: str,
    name_a: str,
    name_b: str = "",
    scalar: float = 1.0,
) -> str:
    a = name_a.strip() or "A"
    b = name_b.strip() or "B"
    if op == "sub":
        return f"{a} − {b}"
    if op == "add":
        return f"{a} + {b}"
    if op == "rms_avg":
        return f"RMS Avg ({a}, {b})"
    if op == "db_avg":
        return f"dB Avg ({a}, {b})"
    if op == "power_sum":
        return f"{a} ⊕ {b}"
    if op == "mag_sum":
        return f"|{a}| + |{b}|"
    if op == "invert":
        return f"−{a}"
    if op == "scale":
        return f"{a} × {scalar:g}"
    if op == "offset":
        sign = "+" if scalar >= 0 else "−"
        return f"{a} {sign} {abs(scalar):g} dB"
    return f"{a} ({op})"
