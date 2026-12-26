"""Unit and UI tests for Noise Generation and Single-/Multi-Channel RTA Averaging."""

from __future__ import annotations

import numpy as np
import pytest

from dms.processing import F_HIGH, F_LOW, GRID_POINTS
from dms.rta.analyzer import RtaAccumulator, rta_band_edges, spectrum_to_rta_bands
from dms.rta.models import RTA_MODES, NoiseConfig, RtaConfig, rta_mode_fraction
from dms.rta.noise import NoiseGenerator


def test_rew_rta_modes_complete_and_ordered() -> None:
    expected = [
        ("spectrum", "Spectrum"),
        ("1/1", "RTA 1/1 octave"),
        ("1/2", "RTA 1/2 octave"),
        ("1/3", "RTA 1/3 octave"),
        ("1/6", "RTA 1/6 octave"),
        ("1/12", "RTA 1/12 octave"),
        ("1/24", "RTA 1/24 octave"),
        ("1/48", "RTA 1/48 octave"),
    ]
    assert list(RTA_MODES) == expected
    assert rta_mode_fraction("spectrum") is None
    for key, _ in expected[1:]:
        assert rta_mode_fraction(key) == int(key.split("/")[1])
    with pytest.raises(ValueError):
        rta_mode_fraction("1/99")


def test_rta_band_edges_and_spectrum_to_bands_all_modes() -> None:
    sr = 48000
    n_fft = 16384
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
    # Synthetic 1/f power spectrum (ideal pink noise)
    power = np.zeros_like(freqs)
    power[1:] = 1.0 / freqs[1:]

    for mode_key, _label in RTA_MODES:
        frac = rta_mode_fraction(mode_key)
        f_out, db_out = spectrum_to_rta_bands(freqs, power, frac, f_min=20.0, f_max=20000.0)
        assert len(f_out) > 5
        assert len(f_out) == len(db_out)
        assert np.all(np.isfinite(db_out))
        if frac is not None:
            # Ideal 1/f spectrum should be flat across fractional-octave bands
            mid = (f_out >= 100.0) & (f_out <= 10000.0)
            span = float(np.max(db_out[mid]) - np.min(db_out[mid]))
            assert span < 0.6, f"Mode {mode_key} not flat on 1/f spectrum: span={span:.2f} dB"

    centers, lo, hi = rta_band_edges(3, 20.0, 20000.0)
    assert np.all(lo < centers)
    assert np.all(centers < hi)
    assert np.any(np.isclose(centers, 1000.0, rtol=1e-6))


def test_noise_generator_levels_spectra_and_routing() -> None:
    sr = 48000
    # 1. White noise RMS near configured -20 dBFS
    gen = NoiseGenerator(
        sample_rate=sr,
        config=NoiseConfig(noise_type="white", level_dbfs=-20.0),
        seed=123,
    )
    white = gen.next_mono_block(sr * 2)
    rms_db = 20.0 * np.log10(float(np.sqrt(np.mean(white.astype(np.float64) ** 2))))
    assert abs(rms_db - (-20.0)) < 0.6

    # 2. Pink noise is flat across 1/3-octave RTA bands (100 Hz..8 kHz)
    gen.set_config(NoiseConfig(noise_type="pink", level_dbfs=-20.0))
    pink = gen.next_mono_block(sr * 4)
    acc = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="1/3", averaging="forever", fft_size=16384),
        channel_indices=(0,),
    )
    acc.push_block(pink)
    snap = acc.snapshot()
    assert snap.average_db is not None
    mid = (snap.freqs >= 100.0) & (snap.freqs <= 8000.0)
    pink_span = float(np.max(snap.average_db[mid]) - np.min(snap.average_db[mid]))
    assert pink_span < 3.0, f"Pink noise 1/3-oct span too wide: {pink_span:.2f} dB"

    # 3. Periodic Pink PN is ultra-flat on 1/12-octave RTA
    gen.set_config(NoiseConfig(noise_type="pink_pn", level_dbfs=-20.0, fft_size=16384))
    _ = gen.next_mono_block(1024)  # settle initial ramp
    pn = gen.next_mono_block(16384 * 3)
    acc_pn = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="1/12", averaging="forever", fft_size=16384, window="rectangular"),
        channel_indices=(0,),
    )
    acc_pn.push_block(pn)
    snap_pn = acc_pn.snapshot()
    assert snap_pn.average_db is not None
    mid_pn = (snap_pn.freqs >= 100.0) & (snap_pn.freqs <= 10000.0)
    pn_span = float(np.max(snap_pn.average_db[mid_pn]) - np.min(snap_pn.average_db[mid_pn]))
    assert pn_span < 1.5, f"Periodic Pink PN span too wide: {pn_span:.2f} dB"

    # 4. Band-limited pink attenuates outside [500, 2000] Hz
    gen.set_config(
        NoiseConfig(noise_type="band_limited", level_dbfs=-20.0, low_hz=500.0, high_hz=2000.0)
    )
    _ = gen.next_mono_block(4096)
    bl = gen.next_mono_block(sr * 2)
    acc_bl = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="1/3", averaging="forever", fft_size=8192),
        channel_indices=(0,),
    )
    acc_bl.push_block(bl)
    snap_bl = acc_bl.snapshot()
    assert snap_bl.average_db is not None
    in_band = float(
        np.mean(snap_bl.average_db[(snap_bl.freqs >= 700.0) & (snap_bl.freqs <= 1400.0)])
    )
    out_low = float(np.mean(snap_bl.average_db[snap_bl.freqs <= 125.0]))
    out_high = float(np.mean(snap_bl.average_db[snap_bl.freqs >= 8000.0]))
    assert in_band - out_low > 20.0
    assert in_band - out_high > 20.0

    # 5. Output routing & fade-out ramp
    buf = np.zeros((512, 4), dtype=np.float32)
    gen.set_config(NoiseConfig(noise_type="white", level_dbfs=-20.0, output_route="left"))
    gen.fill_output_buffer(buf)
    assert np.any(buf[:, 0] != 0.0)
    assert np.all(buf[:, 1:] == 0.0)

    gen.set_config(NoiseConfig(noise_type="white", level_dbfs=-20.0, output_route="right"))
    gen.fill_output_buffer(buf)
    assert np.all(buf[:, 0] == 0.0)
    assert np.any(buf[:, 1] != 0.0)
    assert np.all(buf[:, 2:] == 0.0)

    gen.set_config(NoiseConfig(noise_type="white", level_dbfs=-20.0, output_route="all"))
    gen.fill_output_buffer(buf)
    for ch in range(4):
        assert np.any(buf[:, ch] != 0.0)

    fade = gen.next_mono_block(256, fade_out=True)
    assert fade[-1] == 0.0


def test_rta_accumulator_sine_multichannel_averaging_and_peak_hold() -> None:
    sr = 48000
    n = 32768
    t = np.arange(n, dtype=np.float64) / sr
    sine_1k = 0.5 * np.sin(2.0 * np.pi * 1000.0 * t)
    sine_4k = 0.5 * np.sin(2.0 * np.pi * 4000.0 * t)

    # Single-channel sine peak in Spectrum and 1/48-oct modes
    acc = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="spectrum", fft_size=8192, averaging="forever", peak_hold=True),
        channel_indices=(0,),
    )
    frames = acc.push_block(sine_1k)
    assert frames >= 3
    snap = acc.snapshot()
    assert snap.average_db is not None
    peak_freq = float(snap.freqs[int(np.argmax(snap.average_db))])
    assert abs(peak_freq - 1000.0) < 10.0
    assert snap.peak_db is not None

    acc.set_config(RtaConfig(mode="1/48", fft_size=8192, averaging="forever", peak_hold=True))
    acc.push_block(sine_1k)
    snap_48 = acc.snapshot()
    assert snap_48.average_db is not None
    peak_48 = float(snap_48.freqs[int(np.argmax(snap_48.average_db))])
    assert abs(peak_48 - 1000.0) < 20.0

    # Snapshot onto standard 600-point log grid
    grid_pair = acc.snapshot_on_log_grid()
    assert grid_pair is not None
    grid_f, grid_db = grid_pair
    assert len(grid_f) == GRID_POINTS
    assert len(grid_db) == GRID_POINTS
    assert np.isclose(grid_f[0], F_LOW)
    assert np.isclose(grid_f[-1], F_HIGH)

    # Multi-channel (4 channels): Ch 0 & 2 carry 1 kHz, Ch 1 & 3 carry 4 kHz
    multi = np.column_stack([sine_1k, sine_4k, sine_1k, sine_4k])
    acc_m = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="1/12", fft_size=8192, averaging="linear_n", avg_count=4),
        channel_indices=(0, 1, 2, 3),
    )
    acc_m.push_block(multi)
    snap_m = acc_m.snapshot()
    assert set(snap_m.channel_db.keys()) == {0, 1, 2, 3}
    assert snap_m.average_db is not None
    # Combined average should show strong energy at both 1 kHz and 4 kHz
    idx_1k = int(np.argmin(np.abs(snap_m.freqs - 1000.0)))
    idx_4k = int(np.argmin(np.abs(snap_m.freqs - 4000.0)))
    idx_250 = int(np.argmin(np.abs(snap_m.freqs - 250.0)))
    assert snap_m.average_db[idx_1k] > snap_m.average_db[idx_250] + 25.0
    assert snap_m.average_db[idx_4k] > snap_m.average_db[idx_250] + 25.0

    # Exponential and None averaging modes
    for avg_mode in ("exponential", "none"):
        acc_a = RtaAccumulator(
            sample_rate=sr,
            config=RtaConfig(mode="1/6", fft_size=4096, averaging=avg_mode, avg_count=8),
            channel_indices=(0,),
        )
        acc_a.push_block(sine_1k)
        assert acc_a.frame_count > 0
        assert acc_a.snapshot().average_db is not None

    # Peak hold reset
    acc.reset_peak_hold()
    assert acc.snapshot().peak_db is None


def test_rta_tab_ui_modes_snapshot_and_save_to_list(make_main_window) -> None:
    window = make_main_window()
    window._shortcut_switch_tab("tab_rta")
    assert window._tabs.currentWidget() is window.rta_tab

    tab = window.rta_tab
    labels = [tab.mode_combo.itemText(i) for i in range(tab.mode_combo.count())]
    assert labels == [label for _key, label in RTA_MODES]

    # Push synthetic stereo audio into the accumulator and refresh plot
    sr = tab.accumulator.sample_rate
    t = np.arange(24000, dtype=np.float64) / sr
    stereo = np.column_stack(
        [
            0.25 * np.sin(2.0 * np.pi * 1000.0 * t),
            0.25 * np.sin(2.0 * np.pi * 2000.0 * t),
        ]
    )
    tab.channel_mode_combo.setCurrentIndex(1)  # Stereo
    tab.accumulator.push_block(stereo)
    tab._refresh_plot_from_accumulator()

    assert tab.save_to_list_btn.isEnabled()
    assert tab.export_txt_btn.isEnabled()
    assert "avgs" in tab.status_label.text()

    # Toggle Bars mode and themes without error
    tab.mode_combo.setCurrentIndex(3)  # RTA 1/3 octave
    tab.bars_toggle.setChecked(True)
    tab.apply_theme("light")
    tab.apply_theme("dark")
    tab.auto_scale_y()

    # Save to Measure List adds an RnDMeasurement
    before = len(window._rnd_widget.session.measurements)
    saved = tab.save_to_measure_list()
    assert saved is not None
    assert len(window._rnd_widget.session.measurements) == before + 1
    assert "RTA" in saved.name


@pytest.mark.parametrize("window", ["hann", "blackman_harris", "flat_top", "rectangular"])
def test_spectrum_mode_reads_true_tone_level_for_every_window(window: str) -> None:
    sr = 48000
    n_fft = 8192
    # Bin-centred tone so scalloping loss does not blur the window comparison.
    freq = 64 * sr / n_fft
    t = np.arange(4 * n_fft, dtype=np.float64) / sr
    tone = np.sin(2.0 * np.pi * freq * t)  # full-scale sine: -3.01 dBFS RMS
    acc = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="spectrum", fft_size=n_fft, window=window, averaging="none"),
    )
    acc.push_block(tone)
    snap = acc.snapshot()
    assert snap.average_db is not None
    assert float(np.max(snap.average_db)) == pytest.approx(-3.01, abs=0.05)

    acc.set_config(RtaConfig(mode="1/3", fft_size=n_fft, window=window, averaging="none"))
    assert float(np.max(acc.snapshot().average_db)) == pytest.approx(-3.01, abs=0.05)


def test_peak_hold_tracks_instantaneous_frames_not_the_average() -> None:
    sr = 48000
    n_fft = 4096
    acc = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="1/3", fft_size=n_fft, averaging="forever", peak_hold=True),
    )
    t = np.arange(n_fft * 8, dtype=np.float64) / sr
    quiet = 0.01 * np.sin(2.0 * np.pi * 1000.0 * t)
    acc.push_block(quiet)
    loud = 0.5 * np.sin(2.0 * np.pi * 1000.0 * t[:n_fft])
    acc.push_block(loud)
    acc.push_block(quiet)
    snap = acc.snapshot()
    assert snap.peak_db is not None and snap.average_db is not None
    # The single loud frame (-9 dBFS) sets the peak; the forever average stays far lower.
    assert float(np.max(snap.peak_db)) == pytest.approx(-9.03, abs=1.0)
    assert float(np.max(snap.average_db)) < float(np.max(snap.peak_db)) - 6.0


def test_adding_a_channel_keeps_existing_averages_and_new_channel_converges() -> None:
    sr = 48000
    n_fft = 4096
    acc = RtaAccumulator(
        sample_rate=sr,
        config=RtaConfig(mode="1/3", fft_size=n_fft, averaging="forever"),
        channel_indices=(0,),
    )
    t = np.arange(n_fft * 20, dtype=np.float64) / sr
    stereo = np.column_stack(
        [0.5 * np.sin(2.0 * np.pi * 1000.0 * t), 0.1 * np.sin(2.0 * np.pi * 1000.0 * t)]
    )
    acc.push_block(stereo)
    before = acc.snapshot().channel_db[0].copy()

    acc.set_channels((0, 1))
    assert np.allclose(acc.snapshot().channel_db[0], before)

    # New channel's forever average must follow its own frame count, so a level
    # change after joining is reflected (a global count would freeze it).
    acc.push_block(stereo[: n_fft * 2])
    louder = np.column_stack([stereo[:, 0], stereo[:, 0]])
    acc.push_block(louder)
    ch1_peak = float(np.max(acc.snapshot().channel_db[1]))
    assert ch1_peak > -12.0


def test_noise_level_is_capped_so_peaks_do_not_clip() -> None:
    from dms.rta.models import MAX_NOISE_LEVEL_DBFS

    cfg = NoiseConfig(noise_type="pink", level_dbfs=-3.0).validated()
    assert cfg.level_dbfs == MAX_NOISE_LEVEL_DBFS
    gen = NoiseGenerator(sample_rate=48000, config=cfg, seed=3)
    block = np.concatenate([gen.next_mono_block(4800) for _ in range(20)])
    clipped = np.mean(np.abs(block) >= 0.999)
    assert clipped < 1e-3


def test_leaving_rta_tab_or_starting_a_sweep_stops_rta_audio(make_main_window, monkeypatch) -> None:
    window = make_main_window()
    tab = window.rta_tab
    state = {"capture": True, "generator": True}
    monkeypatch.setattr(type(tab.engine), "capture_running", property(lambda _s: state["capture"]))
    monkeypatch.setattr(
        type(tab.engine), "generator_running", property(lambda _s: state["generator"])
    )
    stopped: list[str] = []

    def _fake_stop_all() -> None:
        stopped.append("stop")
        state["capture"] = False
        state["generator"] = False

    monkeypatch.setattr(tab, "stop_all", _fake_stop_all)

    window._shortcut_switch_tab("tab_rta")
    assert stopped == []
    window._shortcut_switch_tab("tab_measure")
    assert stopped == ["stop"]

    # Nothing running: helper reports False but still releases streams.
    assert window.stop_rta_audio() is False
    state["generator"] = True
    assert window.stop_rta_audio() is True
