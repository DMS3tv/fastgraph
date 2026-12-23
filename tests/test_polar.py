"""Tests for free-field polar / directivity models, processing, IO, and UI."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from dms.polar import (
    POLAR_FREQ_GRID,
    PolarAngleData,
    PolarScanConfig,
    PolarSession,
    compute_directivity_grid,
    compute_radial_slices,
    export_polar_txt_folder,
    load_polar_session,
    save_polar_session,
)
from dms.polar.processing import angle_average_curve
from dms.processing import TimeGate, deconvolve_sweep, generate_log_sweep


def _make_synthetic_deconv(fs: int = 48000, attenuation_db: float = 0.0):
    sweep = generate_log_sweep(duration=0.25, fs=fs, f_low=20.0, f_high=20000.0)
    gain = 10.0 ** (attenuation_db / 20.0)
    recording = (sweep * gain).astype(np.float32)
    return deconvolve_sweep(recording, sweep, fs)


def test_polar_session_angles_and_completion() -> None:
    session = PolarSession(config=PolarScanConfig(symmetry="half", step_deg=30, sweeps_per_angle=2))
    assert session.target_angles() == [0, 30, 60, 90, 120, 150, 180]
    assert session.next_incomplete_angle() == 0

    data0 = session.get_or_create_angle(0)
    data0.raw_curves.append((POLAR_FREQ_GRID, np.zeros_like(POLAR_FREQ_GRID)))
    assert not session.is_angle_complete(0)
    assert session.next_incomplete_angle(after=0) == 0

    data0.raw_curves.append((POLAR_FREQ_GRID, np.zeros_like(POLAR_FREQ_GRID)))
    assert session.is_angle_complete(0)
    assert session.completed_count() == 1
    assert session.next_incomplete_angle(after=0) == 30

    full_session = PolarSession(config=PolarScanConfig(symmetry="full", step_deg=30))
    assert len(full_session.target_angles()) == 13
    assert full_session.target_angles()[0] == -180
    assert full_session.target_angles()[-1] == 180
    assert 0 in full_session.target_angles()

    front_session = PolarSession(config=PolarScanConfig(symmetry="front", step_deg=30))
    assert front_session.target_angles() == [-90, -60, -30, 0, 30, 60, 90]


def test_vertical_front_no_mirror_and_stage_guidance(make_main_window, tmp_path: Path) -> None:
    session = PolarSession(
        config=PolarScanConfig(
            symmetry="front",
            step_deg=30,
            plane="vertical",
            measurement_method="side_mounted",
        ),
        normalized_to_on_axis=False,
        smoothing_fraction=0,
    )
    session.angles[30] = PolarAngleData(
        angle_deg=30,
        raw_curves=[(POLAR_FREQ_GRID, np.full_like(POLAR_FREQ_GRID, -2.0))],
    )
    grid = compute_directivity_grid(session)
    assert grid.plane == "vertical"
    # Front mode must not mirror +30° onto -30°
    assert np.all(np.isfinite(grid.mag_db[np.where(grid.angles_deg == 30)[0][0]]))
    assert np.all(np.isnan(grid.mag_db[np.where(grid.angles_deg == -30)[0][0]]))
    assert np.all(np.isnan(grid.mag_db[np.where(grid.angles_deg == 150)[0][0]]))

    # JSON round-trip preserves front symmetry & side_mounted method
    p = tmp_path / "vert.json"
    save_polar_session(session, p)
    loaded = load_polar_session(p)
    assert loaded.config.symmetry == "front"
    assert loaded.config.measurement_method == "side_mounted"

    window = make_main_window()
    try:
        tab = window.polar_tab
        tab.plane_combo.setCurrentIndex(tab.plane_combo.findData("vertical"))
        assert tab.session.config.symmetry == "front"
        assert tab.session.config.measurement_method == "side_mounted"
        tab.select_angle(30)
        assert "tweeter" in tab.stage_widget.instruction_text().lower()
        tab.select_angle(-30)
        assert "woofer" in tab.stage_widget.instruction_text().lower()

        # Upright move-mic height assistant + floor warning
        tab.method_combo.setCurrentIndex(tab.method_combo.findData("move_mic"))
        tab.mic_dist_spin.setValue(1.0)
        tab.spk_height_spin.setValue(1.0)
        tab.select_angle(30)
        assert "1.50 m" in tab.stage_widget.instruction_text()
        tab.select_angle(-90)
        assert "near floor" in tab.stage_widget.instruction_text().lower()
    finally:
        window.close()


def test_directivity_grid_mirroring_nan_rows_and_normalization() -> None:
    session = PolarSession(
        config=PolarScanConfig(symmetry="half", step_deg=30),
        gate=TimeGate(enabled=True, pre_ms=1.0, post_ms=5.0),
        normalized_to_on_axis=True,
        smoothing_fraction=0,
    )
    session.angles[0] = PolarAngleData(
        angle_deg=0,
        raw_curves=[(POLAR_FREQ_GRID, np.full_like(POLAR_FREQ_GRID, 80.0))],
    )
    session.angles[30] = PolarAngleData(
        angle_deg=30,
        raw_curves=[(POLAR_FREQ_GRID, np.full_like(POLAR_FREQ_GRID, 74.0))],
    )

    grid = compute_directivity_grid(session)
    assert grid.normalized is True
    assert grid.gate_cutoff_hz is not None
    idx_0 = int(np.where(grid.angles_deg == 0)[0][0])
    idx_p30 = int(np.where(grid.angles_deg == 30)[0][0])
    idx_m30 = int(np.where(grid.angles_deg == -30)[0][0])
    idx_90 = int(np.where(grid.angles_deg == 90)[0][0])

    np.testing.assert_allclose(grid.mag_db[idx_0], 0.0, atol=1e-6)
    np.testing.assert_allclose(grid.mag_db[idx_p30], -6.0, atol=1e-6)
    np.testing.assert_allclose(grid.mag_db[idx_m30], -6.0, atol=1e-6)
    assert np.all(np.isnan(grid.mag_db[idx_90]))

    slices = compute_radial_slices(grid, (1000.0,))
    angles, vals = slices[1000.0]
    assert angles.shape == grid.angles_deg.shape
    assert np.isclose(vals[idx_p30], -6.0, atol=1e-3)
    assert np.isnan(vals[idx_90])


def test_directivity_grid_live_regating_with_deconvolutions() -> None:
    deconv = _make_synthetic_deconv(attenuation_db=0.0)
    session = PolarSession(
        config=PolarScanConfig(symmetry="half", step_deg=90),
        gate=TimeGate(enabled=True, pre_ms=1.0, post_ms=5.0),
        normalized_to_on_axis=False,
        smoothing_fraction=0,
    )
    session.angles[0] = PolarAngleData(angle_deg=0, deconvolutions=[deconv])

    grid_5ms = compute_directivity_grid(session)
    assert np.isclose(grid_5ms.gate_cutoff_hz, 200.0, atol=0.5)
    session.gate = replace(session.gate, post_ms=10.0)
    grid_10ms = compute_directivity_grid(session)
    assert np.isclose(grid_10ms.gate_cutoff_hz, 100.0, atol=0.5)
    assert np.any(np.isfinite(grid_10ms.mag_db[np.where(grid_10ms.angles_deg == 0)[0][0]]))


def test_save_load_and_export_polar_txt(tmp_path: Path) -> None:
    session = PolarSession(
        title="Studio Monitor",
        config=PolarScanConfig(symmetry="half", step_deg=30, plane="horizontal"),
    )
    session.angles[0] = PolarAngleData(
        angle_deg=0,
        raw_curves=[(POLAR_FREQ_GRID, np.full_like(POLAR_FREQ_GRID, 0.0))],
        notes="on-axis",
    )
    session.angles[30] = PolarAngleData(
        angle_deg=30,
        raw_curves=[(POLAR_FREQ_GRID, np.full_like(POLAR_FREQ_GRID, -4.5))],
    )

    json_path = tmp_path / "polar.json"
    save_polar_session(session, json_path)
    loaded = load_polar_session(json_path)
    assert loaded.title == "Studio Monitor"
    assert set(loaded.angles.keys()) == {0, 30}
    assert loaded.angles[0].notes == "on-axis"

    txt_dir = tmp_path / "txt"
    written = export_polar_txt_folder(loaded, txt_dir)
    assert [p.name for p in written] == ["0deg.txt", "30deg.txt"]
    assert "0 deg" in written[0].read_text(encoding="utf-8")


def test_polar_tab_workflow_and_main_window_tabs(make_main_window) -> None:
    window = make_main_window()
    try:
        labels = [window._tabs.tabText(i) for i in range(window._tabs.count())]
        assert labels == ["Frequency Response", "Polar", "RTA", "Curator", "Automation", "Settings"]

        window._shortcut_switch_tab("tab_polar")
        assert window._tabs.currentWidget() is window.polar_tab

        tab = window.polar_tab
        tab.session.config.sweeps_per_angle = 1
        tab.session.config.auto_keep = False
        tab.select_angle(0)

        sweep = generate_log_sweep(duration=0.1, fs=48000, f_low=20.0, f_high=20000.0)
        tab.receive_sweep(sweep, sweep, 48000)
        assert tab.keep_btn.isEnabled()
        assert tab.fail_btn.isEnabled()

        tab.fail_pending_sweep()
        assert not tab.keep_btn.isEnabled()
        assert not tab.session.is_angle_complete(0)

        tab.receive_sweep(sweep, sweep, 48000)
        tab.keep_pending_sweep()
        assert tab.session.is_angle_complete(0)
        assert tab.stage_widget.active_angle() == 30
        assert "1 /" in tab.progress_label.text()
        assert tab.globe_widget.grab().toImage().width() > 0
        export_img = tab.globe_widget.render_export_image()
        assert not export_img.isNull()
        assert (export_img.width(), export_img.height()) == (1400, 1200)
    finally:
        window.close()


def test_cancel_sweep_calls_abort_and_clears_state(make_main_window, monkeypatch) -> None:
    """Bug #1: cancel_sweep used nonexistent SweepRunner.stop()."""
    window = make_main_window()
    try:
        tab = window.polar_tab
        statuses: list[str] = []
        monkeypatch.setattr(window, "show_status", statuses.append)

        class FakeRunner:
            def __init__(self, result: bool) -> None:
                self.result = result
                self.abort_calls = 0

            def abort(self) -> bool:
                self.abort_calls += 1
                return self.result

        fake = FakeRunner(result=True)
        monkeypatch.setattr(tab, "sweep_runner", fake)
        tab._sweeping = True

        tab.cancel_sweep()

        assert fake.abort_calls == 1
        assert tab._sweeping is False
        assert statuses == ["Polar sweep canceled."]
        assert tab.cancel_btn.isEnabled() is False

        # abort() timing out keeps _sweeping set so no new sweep can start.
        fake = FakeRunner(result=False)
        monkeypatch.setattr(tab, "sweep_runner", fake)
        tab._sweeping = True
        statuses.clear()

        tab.cancel_sweep()

        assert fake.abort_calls == 1
        assert tab._sweeping is True
        assert statuses == ["Polar sweep is still stopping."]
    finally:
        window.close()


def test_save_load_preserves_nan_bins_and_individual_sweeps(tmp_path: Path) -> None:
    """Bug #3: NaN bins must not become 0.0 dB, and sweeps must not collapse."""
    # Raw curve with unmeasured (NaN) bins.
    mag = np.full_like(POLAR_FREQ_GRID, -3.0)
    mag[:5] = np.nan
    mag[-3:] = np.nan
    session = PolarSession(
        config=PolarScanConfig(symmetry="half", step_deg=30),
        normalized_to_on_axis=False,
        smoothing_fraction=0,
    )
    session.angles[0] = PolarAngleData(angle_deg=0, raw_curves=[(POLAR_FREQ_GRID, mag)])
    # Two distinct deconvolutions at another angle.
    deconv_a = _make_synthetic_deconv(attenuation_db=0.0)
    deconv_b = _make_synthetic_deconv(attenuation_db=-6.0)
    session.angles[30] = PolarAngleData(
        angle_deg=30, deconvolutions=[deconv_a, deconv_b]
    )
    expected_avg = angle_average_curve(session.angles[30], session.gate, 0, POLAR_FREQ_GRID)

    path = tmp_path / "polar.json"
    save_polar_session(session, path)
    assert "NaN" not in path.read_text(encoding="utf-8")

    loaded = load_polar_session(path)
    # NaN positions survive; finite bins unchanged.
    loaded_mag = loaded.angles[0].raw_curves[0][1]
    np.testing.assert_array_equal(np.isnan(loaded_mag), np.isnan(mag))
    np.testing.assert_allclose(loaded_mag[~np.isnan(mag)], mag[~np.isnan(mag)])
    # Both deconvolutions persisted as separate curves, not one averaged curve.
    assert len(loaded.angles[30].raw_curves) == 2
    assert loaded.angles[30].sweep_count == 2
    loaded_avg = angle_average_curve(loaded.angles[30], loaded.gate, 0, POLAR_FREQ_GRID)
    assert expected_avg is not None and loaded_avg is not None
    np.testing.assert_array_equal(np.isnan(loaded_avg[1]), np.isnan(expected_avg[1]))
    np.testing.assert_allclose(
        loaded_avg[1][np.isfinite(expected_avg[1])],
        expected_avg[1][np.isfinite(expected_avg[1])],
        atol=1e-6,
    )


def test_angle_average_combines_raw_curves_and_deconvolutions() -> None:
    """Bug #4: a new sweep must not shadow loaded raw_curves."""
    deconv = _make_synthetic_deconv(attenuation_db=0.0)
    raw_mag = np.full_like(POLAR_FREQ_GRID, -3.0)
    data = PolarAngleData(
        angle_deg=0,
        raw_curves=[(POLAR_FREQ_GRID, raw_mag)],
        deconvolutions=[deconv],
    )
    assert data.sweep_count == 2

    gate = TimeGate(enabled=False)
    combined = angle_average_curve(data, gate, 0, POLAR_FREQ_GRID)
    deconv_only = angle_average_curve(
        PolarAngleData(angle_deg=0, deconvolutions=[deconv]), gate, 0, POLAR_FREQ_GRID
    )
    assert combined is not None and deconv_only is not None
    # Power average of the deconv curve and the constant -3 dB raw curve.
    with np.errstate(invalid="ignore"):
        expected = 10.0 * np.log10(
            (np.power(10.0, deconv_only[1] / 10.0) + np.power(10.0, raw_mag / 10.0)) / 2.0
        )
    finite = np.isfinite(expected) & np.isfinite(combined[1])
    assert np.any(finite)
    np.testing.assert_allclose(combined[1][finite], expected[finite], atol=1e-6)
    # The raw curve pulls the average below the deconv-only curve.
    assert np.all(combined[1][finite] <= deconv_only[1][finite] + 1e-9)


def test_polar_save_is_atomic_and_load_backs_up_corrupt_file(
    monkeypatch, tmp_path: Path
) -> None:
    """Bug #5: polar save/load must use atomic writes and corrupt-file backup."""
    import dms.polar.io as polar_io

    session = PolarSession(title="Atomic")
    session.angles[0] = PolarAngleData(
        angle_deg=0, raw_curves=[(POLAR_FREQ_GRID, np.zeros_like(POLAR_FREQ_GRID))]
    )
    path = tmp_path / "polar.json"
    save_polar_session(session, path)
    original = path.read_text(encoding="utf-8")

    # A failing atomic write leaves the previous file untouched.
    def fail_write(*args, **kwargs):
        raise OSError("simulated disk full")

    monkeypatch.setattr(polar_io, "atomic_write_text", fail_write)
    with pytest.raises(OSError, match="simulated disk full"):
        save_polar_session(session, path)
    assert path.read_text(encoding="utf-8") == original

    # A corrupt file is moved aside and reported, not raised as JSONDecodeError.
    monkeypatch.undo()
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="damaged"):
        load_polar_session(path)
    assert not path.exists()
    backups = list(tmp_path.glob("polar.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"

    with pytest.raises(FileNotFoundError):
        load_polar_session(tmp_path / "missing.json")
