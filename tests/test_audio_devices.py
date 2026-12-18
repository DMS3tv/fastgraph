import logging
from types import SimpleNamespace

import numpy as np
import pytest
import sounddevice as sd

from dms import audio_engine
from dms.measurement_alignment import MeasurementDiagnostics


def _mock_windows_devices(monkeypatch):
    devices = [
        {
            "name": "in 1-2 (motu m series)",
            "hostapi": 0,
            "max_input_channels": 2,
            "max_output_channels": 0,
        },
        {
            "name": "Main Out",
            "hostapi": 2,
            "max_input_channels": 0,
            "max_output_channels": 2,
        },
        {
            "name": "Main Out",
            "hostapi": 1,
            "max_input_channels": 0,
            "max_output_channels": 2,
        },
        {
            "name": "Unique Mic",
            "hostapi": 2,
            "max_input_channels": 1,
            "max_output_channels": 0,
        },
    ]
    while len(devices) <= 17:
        devices.append(
            {
                "name": f"unused {len(devices)}",
                "hostapi": 0,
                "max_input_channels": 0,
                "max_output_channels": 0,
            }
        )
    devices[17] = {
        "name": "in 1-2 (motu m series)",
        "hostapi": 1,
        "max_input_channels": 2,
        "max_output_channels": 0,
    }
    while len(devices) <= 43:
        devices.append(
            {
                "name": f"unused {len(devices)}",
                "hostapi": 0,
                "max_input_channels": 0,
                "max_output_channels": 0,
            }
        )
    devices[43] = {
        "name": "in 1-2 (motu m series)",
        "hostapi": 2,
        "max_input_channels": 2,
        "max_output_channels": 0,
    }
    devices.append(
        {
            "name": "in 1-2 (motu m series)",
            "hostapi": 3,
            "max_input_channels": 2,
            "max_output_channels": 0,
        }
    )
    devices.append(
        {
            "name": "Main Out",
            "hostapi": 3,
            "max_input_channels": 0,
            "max_output_channels": 2,
        }
    )
    hostapis = [
        {"name": "MME"},
        {"name": "Windows DirectSound"},
        {"name": "Windows WASAPI"},
        {"name": "Windows WDM-KS"},
    ]
    monkeypatch.setattr(audio_engine.sd, "query_devices", lambda: devices)
    monkeypatch.setattr(audio_engine.sd, "query_hostapis", lambda: hostapis)
    return devices


def _stub_private_backend_calls(monkeypatch, terminate_error=None, initialize_error=None):
    calls = []

    def _terminate():
        calls.append("terminate")
        if terminate_error is not None:
            raise terminate_error

    def _initialize():
        calls.append("initialize")
        if initialize_error is not None:
            raise initialize_error

    monkeypatch.setattr(audio_engine.sd, "_terminate", _terminate)
    monkeypatch.setattr(audio_engine.sd, "_initialize", _initialize)
    return calls


def test_refresh_audio_backend_terminates_then_initializes(monkeypatch) -> None:
    calls = _stub_private_backend_calls(monkeypatch)

    assert audio_engine.refresh_audio_backend() is True
    assert calls == ["terminate", "initialize"]


def test_refresh_audio_backend_reports_portaudio_error_without_raising(monkeypatch, caplog) -> None:
    _stub_private_backend_calls(monkeypatch, terminate_error=sd.PortAudioError("boom"))

    with caplog.at_level(logging.WARNING, logger="dms.audio_engine"):
        assert audio_engine.refresh_audio_backend() is False

    assert "Audio backend refresh failed" in caplog.text
    assert "PortAudio error" in caplog.text


def test_refresh_audio_backend_reports_failed_reinitialize(monkeypatch, caplog) -> None:
    """Terminate succeeded but initialize failed: the backend is left terminated.

    The log must say so explicitly at ERROR level, so this ``False`` can never
    be mistaken for a harmless skip.
    """
    _stub_private_backend_calls(monkeypatch, initialize_error=sd.PortAudioError("late"))

    with caplog.at_level(logging.WARNING, logger="dms.audio_engine"):
        assert audio_engine.refresh_audio_backend() is False

    assert "Audio backend refresh failed" in caplog.text
    assert "left TERMINATED" in caplog.text
    failures = [record for record in caplog.records if "refresh failed" in record.getMessage()]
    assert failures and failures[-1].levelname == "ERROR"


def test_refresh_audio_backend_skips_when_private_api_is_gone(monkeypatch, caplog) -> None:
    monkeypatch.setattr(audio_engine.sd, "_terminate", None)
    monkeypatch.setattr(audio_engine.sd, "_initialize", None)

    with caplog.at_level(logging.WARNING, logger="dms.audio_engine"):
        assert audio_engine.refresh_audio_backend() is False

    assert "refresh unavailable" in caplog.text


def test_refresh_audio_backend_lets_unexpected_errors_propagate(monkeypatch) -> None:
    _stub_private_backend_calls(monkeypatch, initialize_error=RuntimeError("bug"))

    with pytest.raises(RuntimeError, match="bug"):
        audio_engine.refresh_audio_backend()


def test_duplicate_windows_device_names_get_distinct_labels(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)

    devices = audio_engine.get_input_devices()
    duplicates = audio_engine.duplicate_device_names(devices)
    labels = [audio_engine.device_label(d, duplicates) for d in devices]

    assert "in 1-2 (motu m series) (MME)" in labels
    assert "in 1-2 (motu m series) (Windows DirectSound)" in labels
    assert "in 1-2 (motu m series) (Windows WASAPI)" in labels
    assert "in 1-2 (motu m series) (Windows WDM-KS)" in labels
    assert "Unique Mic" in labels


def test_windows_preferred_hostapi_uses_wasapi_when_available(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)

    preferred = audio_engine.preferred_windows_hostapi(
        audio_engine.get_input_devices(),
        audio_engine.get_output_devices(),
    )
    filtered = audio_engine.filter_devices_by_hostapi(
        audio_engine.get_input_devices(),
        preferred,
    )

    assert preferred == 2
    assert {d["hostapi_name"] for d in filtered} == {"Windows WASAPI"}


def test_windows_device_pair_requires_matching_hostapi(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)
    monkeypatch.setattr(audio_engine.os, "name", "nt")
    inputs = {d["index"]: d for d in audio_engine.get_input_devices()}
    outputs = {d["index"]: d for d in audio_engine.get_output_devices()}

    assert audio_engine.is_compatible_device_pair(inputs[43], outputs[1]) is True
    assert audio_engine.is_compatible_device_pair(inputs[43], outputs[2]) is False


def test_structured_device_setting_resolves_wasapi_duplicate(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)
    selection = {
        "index": 43,
        "name": "in 1-2 (motu m series)",
        "hostapi": 2,
        "hostapi_name": "Windows WASAPI",
        "kind": "input",
    }

    device, ambiguous = audio_engine.resolve_device_selection(selection, "input")

    assert ambiguous is False
    assert device is not None
    assert device["index"] == 43
    assert device["hostapi_name"] == "Windows WASAPI"


def test_legacy_string_selection_resolves_only_when_unique(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)

    unique, unique_ambiguous = audio_engine.resolve_device_selection("Unique Mic", "input")
    duplicate, duplicate_ambiguous = audio_engine.resolve_device_selection(
        "in 1-2 (motu m series)",
        "input",
    )

    assert unique_ambiguous is False
    assert unique is not None
    assert unique["name"] == "Unique Mic"
    assert duplicate is None
    assert duplicate_ambiguous is True


def test_sweep_worker_passes_numeric_portaudio_indices(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)
    playrec_calls = []
    monkeypatch.setattr(
        audio_engine,
        "build_measurement_layout",
        lambda **_kwargs: SimpleNamespace(total_samples=1, fs=48000),
    )
    monkeypatch.setattr(
        audio_engine,
        "build_output_signal",
        lambda _layout, n_out_ch: np.zeros((1, n_out_ch), dtype=np.float32),
    )
    monkeypatch.setattr(
        audio_engine,
        "align_recording_to_layout",
        lambda **_kwargs: SimpleNamespace(
            aligned_recording=np.zeros(1, dtype=np.float32),
            diagnostics=MeasurementDiagnostics(
                fs=48000,
                bluetooth_headphone_mode=False,
                latency="low",
                start_alignment_confidence_min=9.0,
                end_marker_confidence_min=7.0,
                timing_drift_max_ms=35.0,
            ),
            start=SimpleNamespace(start_confidence=10.0),
            end=SimpleNamespace(marker_confidence=8.0, timing_error_ms=0.0),
            snr_db=60.0,
        ),
    )
    times = iter([0.0, 1.0, 2.0, 3.0])
    monkeypatch.setattr(audio_engine.time, "monotonic", lambda: next(times, 3.0))
    monkeypatch.setattr(audio_engine.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(audio_engine.sd, "wait", lambda: None)

    def fake_playrec(*args, **kwargs):
        playrec_calls.append(kwargs)
        return np.zeros((1, 1), dtype=np.float32)

    monkeypatch.setattr(audio_engine.sd, "playrec", fake_playrec)

    worker = audio_engine.SweepWorker()
    worker._run_inner(
        sweep=np.zeros(1, dtype=np.float32),
        output_device=1,
        input_device=43,
        input_channel=0,
        fs=48000,
        buffer_size=256,
        pre_silence=0.1,
        post_silence=0.1,
        latency="low",
        output_device_label="Main Out",
        input_device_label="in 1-2 (motu m series) (Windows WASAPI)",
        bluetooth_headphone_mode=False,
        start_alignment_confidence_min=9.0,
        end_marker_confidence_min=7.0,
        timing_drift_max_ms=35.0,
    )

    assert playrec_calls
    assert playrec_calls[0]["device"] == (43, 1)

    worker._run_inner(
        sweep=np.zeros(1, dtype=np.float32),
        output_device=1,
        input_device=43,
        input_channel=1,
        output_channel=1,
        fs=48000,
        buffer_size=256,
        pre_silence=0.1,
        post_silence=0.1,
        latency="low",
        output_device_label="Main Out",
        input_device_label="in 1-2 (motu m series) (Windows WASAPI)",
        bluetooth_headphone_mode=False,
        start_alignment_confidence_min=9.0,
        end_marker_confidence_min=7.0,
        timing_drift_max_ms=35.0,
    )

    assert playrec_calls[1]["input_mapping"] == [2]
    assert playrec_calls[1]["output_mapping"] == [2]


def test_dual_level_monitor_uses_one_two_channel_stream(monkeypatch) -> None:
    stream_calls = []

    class _FakeInputStream:
        def __init__(self, **kwargs):
            stream_calls.append(kwargs)

        def start(self) -> None:
            pass

    monkeypatch.setattr(
        audio_engine,
        "device_by_index",
        lambda _device_index, kind="input": {"max_input_channels": 2},
    )
    monkeypatch.setattr(audio_engine.sd, "InputStream", _FakeInputStream)

    monitor = audio_engine.DualLevelMonitor()
    monitor.start(4, "Two In", 48000, 256)

    assert stream_calls[0]["device"] == 4
    assert stream_calls[0]["channels"] == 2


def test_level_monitor_passes_numeric_portaudio_index(monkeypatch) -> None:
    _mock_windows_devices(monkeypatch)
    stream_calls = []

    class _FakeInputStream:
        def __init__(self, **kwargs):
            stream_calls.append(kwargs)

        def start(self) -> None:
            pass

    monkeypatch.setattr(audio_engine.sd, "InputStream", _FakeInputStream)

    monitor = audio_engine.LevelMonitor()
    monitor.start(
        device_index=43,
        device_label="in 1-2 (motu m series) (Windows WASAPI)",
        channel_index=0,
        fs=48000,
        buffer_size=256,
    )

    assert stream_calls
    assert stream_calls[0]["device"] == 43
    assert stream_calls[0]["channels"] == 1


def test_level_monitor_opens_only_through_selected_channel(monkeypatch) -> None:
    stream_calls = []

    class _FakeInputStream:
        def __init__(self, **kwargs):
            stream_calls.append(kwargs)

        def start(self) -> None:
            pass

    monkeypatch.setattr(
        audio_engine,
        "device_by_index",
        lambda device_index, kind="input": {"max_input_channels": 128},
    )
    monkeypatch.setattr(audio_engine.sd, "InputStream", _FakeInputStream)

    monitor = audio_engine.LevelMonitor()
    monitor.start(
        device_index=8,
        device_label="pipewire (ALSA)",
        channel_index=1,
        fs=48000,
        buffer_size=256,
    )

    assert stream_calls
    assert stream_calls[0]["device"] == 8
    assert stream_calls[0]["channels"] == 2


@pytest.mark.parametrize("channel_index", [-1, 128])
def test_level_monitor_rejects_invalid_channel(monkeypatch, channel_index) -> None:
    stream_calls = []
    errors = []

    monkeypatch.setattr(
        audio_engine,
        "device_by_index",
        lambda device_index, kind="input": {"max_input_channels": 128},
    )
    monkeypatch.setattr(
        audio_engine.sd,
        "InputStream",
        lambda **kwargs: stream_calls.append(kwargs),
    )

    monitor = audio_engine.LevelMonitor()
    monitor.error_occurred.connect(errors.append)
    monitor.start(
        device_index=8,
        device_label="pipewire (ALSA)",
        channel_index=channel_index,
        fs=48000,
        buffer_size=256,
    )

    assert stream_calls == []
    assert errors == [f"Channel {channel_index} not available on pipewire (ALSA)"]
    assert monitor._running is False
