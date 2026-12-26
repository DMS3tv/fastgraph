"""Independent continuous audio streams for Noise Generation and Multi-Channel RTA."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections import deque

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QObject, pyqtSignal

from dms.rta.models import NoiseConfig
from dms.rta.noise import NoiseGenerator

logger = logging.getLogger(__name__)


class RtaAudioEngine(QObject):
    """Manage independent continuous Output (noise generator) and Input (RTA) streams.

    PortAudio callbacks never emit Qt signals or allocate FFTs. Captured blocks
    are appended to a lock-free deque and drained on the GUI thread timer.
    """

    error = pyqtSignal(str)
    generator_state_changed = pyqtSignal(bool)
    capture_state_changed = pyqtSignal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._noise = NoiseGenerator(sample_rate=48000)
        self._frames: deque[np.ndarray] = deque(maxlen=128)
        self._out_stream: sd.OutputStream | None = None
        self._in_stream: sd.InputStream | None = None
        self._gen_stop = threading.Event()
        self._gen_ramp_done = threading.Event()
        self._generator_running = False
        self._capture_running = False
        self._sample_rate = 48000
        self._input_channels = 1

    @property
    def generator_running(self) -> bool:
        return self._generator_running

    @property
    def capture_running(self) -> bool:
        return self._capture_running

    @property
    def input_channels(self) -> int:
        return self._input_channels

    @property
    def noise_generator(self) -> NoiseGenerator:
        return self._noise

    def set_noise_config(self, config: NoiseConfig) -> None:
        self._noise.set_config(config)

    def start_generator(
        self,
        *,
        output_device: int,
        sample_rate: int,
        block_size: int = 1024,
        channels: int = 2,
        latency: str = "high",
        config: NoiseConfig | None = None,
    ) -> bool:
        self.stop_generator()
        self._sample_rate = max(8000, int(sample_rate))
        self._noise.set_sample_rate(self._sample_rate)
        if config is not None:
            self._noise.set_config(config)
        self._noise.reset_ramp()
        self._gen_stop.clear()
        self._gen_ramp_done.clear()

        out_ch = max(1, int(channels))
        try:
            stream = sd.OutputStream(
                device=int(output_device),
                samplerate=self._sample_rate,
                blocksize=max(256, int(block_size)),
                channels=out_ch,
                dtype="float32",
                latency=latency,
                callback=self._output_callback,
            )
            stream.start()
        except Exception as exc:
            logger.warning("Failed to start RTA noise generator: %s", exc)
            self.error.emit(f"Noise generator failed to start: {exc}")
            self._generator_running = False
            self.generator_state_changed.emit(False)
            return False

        self._out_stream = stream
        self._generator_running = True
        self.generator_state_changed.emit(True)
        return True

    def stop_generator(self) -> None:
        stream = self._out_stream
        self._out_stream = None
        was_running = self._generator_running
        self._generator_running = False
        if stream is not None:
            self._gen_stop.set()
            self._gen_ramp_done.wait(0.15)
            with contextlib.suppress(Exception):
                stream.stop()
            with contextlib.suppress(Exception):
                stream.close()
        if was_running:
            self.generator_state_changed.emit(False)

    def start_capture(
        self,
        *,
        input_device: int,
        sample_rate: int,
        channels: int = 1,
        block_size: int = 1024,
        latency: str = "high",
    ) -> bool:
        self.stop_capture()
        self._sample_rate = max(8000, int(sample_rate))
        self._input_channels = max(1, int(channels))
        self._frames.clear()
        try:
            stream = sd.InputStream(
                device=int(input_device),
                samplerate=self._sample_rate,
                blocksize=max(256, int(block_size)),
                channels=self._input_channels,
                dtype="float32",
                latency=latency,
                callback=self._input_callback,
            )
            stream.start()
        except Exception as exc:
            logger.warning("Failed to start RTA capture: %s", exc)
            self.error.emit(f"RTA capture failed to start: {exc}")
            self._capture_running = False
            self.capture_state_changed.emit(False)
            return False

        self._in_stream = stream
        self._capture_running = True
        self.capture_state_changed.emit(True)
        return True

    def stop_capture(self) -> None:
        stream = self._in_stream
        self._in_stream = None
        was_running = self._capture_running
        self._capture_running = False
        if stream is not None:
            with contextlib.suppress(Exception):
                stream.stop()
            with contextlib.suppress(Exception):
                stream.close()
        self._frames.clear()
        if was_running:
            self.capture_state_changed.emit(False)

    def stop_all(self) -> None:
        self.stop_capture()
        self.stop_generator()

    def drain_blocks(self) -> list[np.ndarray]:
        """Drain all queued captured audio blocks for GUI-thread FFT accumulation."""
        blocks: list[np.ndarray] = []
        while self._frames:
            try:
                blocks.append(self._frames.popleft())
            except IndexError:
                break
        return blocks

    def _output_callback(self, outdata, _frames, _time_info, _status) -> None:
        if self._gen_stop.is_set():
            self._noise.fill_output_buffer(outdata, fade_out=True)
            self._gen_ramp_done.set()
            raise sd.CallbackStop
        self._noise.fill_output_buffer(outdata, fade_out=False)

    def _input_callback(self, indata, _frames, _time_info, _status) -> None:
        self._frames.append(np.array(indata, dtype=np.float32, copy=True))
