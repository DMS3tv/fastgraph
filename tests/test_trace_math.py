"""Tests for trace arithmetic DSP, dialog, and Measure list integration."""

from __future__ import annotations

import numpy as np
import pytest

from dms.rnd.models import RnDMeasurement
from dms.trace_math import align_traces, compute_trace_math
from dms.ui.trace_math_dialog import TraceMathDialog


def _flat(val: float, n: int = 50, f_min: float = 20.0, f_max: float = 20000.0):
    freqs = np.geomspace(f_min, f_max, n)
    return freqs, np.full_like(freqs, val, dtype=float)


def _measurement(mid: str, name: str, val: float) -> RnDMeasurement:
    freqs, mag = _flat(val)
    return RnDMeasurement(
        id=mid,
        name=name,
        freqs=freqs,
        mag_db=mag,
        metadata={},
        rig="",
        input_device_label="",
        input_channel_index=0,
        input_channel_label="",
        output_device_label="",
        top_visible=True,
    )


def test_all_trace_math_operations_analytical() -> None:
    a = _flat(6.0)
    b = _flat(2.0)
    zero = _flat(0.0)

    _, sub = compute_trace_math("sub", a, b)
    assert np.allclose(sub, 4.0)

    _, add = compute_trace_math("add", a, b)
    assert np.allclose(add, 8.0)

    _, db_avg = compute_trace_math("db_avg", a, b)
    assert np.allclose(db_avg, 4.0)

    _, rms_avg = compute_trace_math("rms_avg", zero, a)
    expected_rms = 10.0 * np.log10(0.5 * (1.0 + 10.0 ** (6.0 / 10.0)))
    assert np.allclose(rms_avg, expected_rms)

    _, psum = compute_trace_math("power_sum", zero, zero)
    assert np.allclose(psum, 10.0 * np.log10(2.0))

    _, msum = compute_trace_math("mag_sum", zero, zero)
    assert np.allclose(msum, 20.0 * np.log10(2.0))

    _, inv = compute_trace_math("invert", a)
    assert np.allclose(inv, -6.0)

    _, scaled = compute_trace_math("scale", a, scalar=0.5)
    assert np.allclose(scaled, 3.0)

    _, offset = compute_trace_math("offset", a, scalar=-2.5)
    assert np.allclose(offset, 3.5)


def test_align_traces_different_grids_and_overlap_error() -> None:
    fa, ma = _flat(1.0, n=40, f_min=20.0, f_max=10000.0)
    fb, mb = _flat(3.0, n=25, f_min=100.0, f_max=20000.0)
    fc, ac, bc = align_traces(fa, ma, fb, mb)
    assert fc[0] >= 100.0
    assert fc[-1] <= 10000.0
    assert np.allclose(ac, 1.0)
    assert np.allclose(bc, 3.0)

    f_lo, m_lo = _flat(0.0, f_min=20.0, f_max=100.0)
    f_hi, m_hi = _flat(0.0, f_min=500.0, f_max=5000.0)
    with pytest.raises(ValueError, match="overlapping"):
        align_traces(f_lo, m_lo, f_hi, m_hi)


def test_normalize_1khz_pins_reference() -> None:
    freqs = np.geomspace(20.0, 20000.0, 200)
    mag = np.full_like(freqs, 5.0)
    _, result = compute_trace_math("offset", (freqs, mag), scalar=2.0, normalize_1khz=True)
    idx_1k = int(np.argmin(np.abs(freqs - 1000.0)))
    assert result[idx_1k] == pytest.approx(0.0, abs=0.05)


def test_trace_math_dialog_controls_and_accept(qapp) -> None:
    fa, ma = _flat(6.0)
    fb, mb = _flat(2.0)
    entries = [("a", "Left", fa, ma), ("b", "Right", fb, mb)]
    dialog = TraceMathDialog(entries, preselected=["a", "b"])

    assert dialog.trace_b_combo.isHidden() is False
    assert dialog.scalar_spin.isHidden() is True
    assert "Left" in dialog.name_edit.text() and "Right" in dialog.name_edit.text()

    # Switch to unary scale op -> hides Trace B, shows scalar.
    scale_idx = dialog.op_combo.findData("scale")
    dialog.op_combo.setCurrentIndex(scale_idx)
    assert dialog.trace_b_combo.isHidden() is True
    assert dialog.scalar_spin.isHidden() is False

    # Switch back to sub and accept.
    dialog.op_combo.setCurrentIndex(dialog.op_combo.findData("sub"))
    dialog._on_create()
    payload = dialog.result_payload()
    assert payload is not None
    name, freqs, mag_db, notes = payload
    assert "Left" in name
    assert freqs.size == fa.size
    assert np.allclose(mag_db, 4.0)
    assert "Trace math:" in notes
    dialog.deleteLater()


def test_trace_math_end_to_end_in_measure_list(make_main_window) -> None:
    window = make_main_window()
    rnd = window._rnd_widget
    m1 = _measurement("m1", "Driver A", 6.0)
    m2 = _measurement("m2", "Driver B", 2.0)
    rnd.add_measurement_batch([m1, m2], inherit_default_hrtf=False)

    result = rnd.run_trace_math("sub", m1.id, m2.id)
    assert len(rnd.session.measurements) == 3
    assert result.top_visible is True
    assert np.allclose(result.mag_db, 4.0)

    names = [entry[0] for entry in window._plots.single._reference_layers]
    assert result.name in names

    # Hiding via Show checkbox removes it from the Measure graph.
    rnd._set_measurement_field("top_visible", result.id, False)
    names_after = [entry[0] for entry in window._plots.single._reference_layers]
    assert result.name not in names_after
