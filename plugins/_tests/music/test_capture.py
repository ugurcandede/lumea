"""capture.py on Windows (WASAPI loopback through PyAudioWPatch), with a fake PyAudio.
The macOS side (ScreenCaptureKit) needs a Mac and isn't covered here."""

import sys

import numpy as np
import pytest

from plugins.music import capture

windows = pytest.mark.skipif(sys.platform != "win32", reason="the Windows capture")


def test_other_systems_are_told_what_works(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(capture.CaptureError, match="Windows or macOS 13"):
        capture.open_capture()


class FakeStream:
    def __init__(self, data=b""):
        self.data = data
        self.closed = False

    def get_read_available(self):
        return len(self.data) // 4                   # stereo int16 frames

    def read(self, n, exception_on_overflow=True):
        out, self.data = self.data[:n * 4], self.data[n * 4:]
        return out

    def close(self):
        self.closed = True


class FakePyAudio:
    def __init__(self, stream=None, device=True):
        self.stream = stream or FakeStream()
        self.device = device
        self.terminated = False

    def get_default_wasapi_loopback(self):
        if not self.device:
            raise OSError("no loopback device")
        return {"maxInputChannels": 2, "defaultSampleRate": 44100.0, "index": 3}

    def open(self, **kwargs):
        self.opened = kwargs
        return self.stream

    def terminate(self):
        self.terminated = True


@windows
def test_open_capture_listens_to_the_default_output(monkeypatch):
    pa = FakePyAudio()
    monkeypatch.setattr(capture.pyaudio, "PyAudio", lambda: pa)
    cap = capture.open_capture()
    assert cap.rate == 44100
    assert pa.opened["channels"] == 2 and pa.opened["input_device_index"] == 3 and pa.opened["input"]


@windows
def test_no_output_device_says_so(monkeypatch):
    pa = FakePyAudio(device=False)
    monkeypatch.setattr(capture.pyaudio, "PyAudio", lambda: pa)
    with pytest.raises(capture.CaptureError, match="No audio output"):
        capture.open_capture()
    assert pa.terminated


@windows
def test_read_is_mono_float_and_never_blocks(monkeypatch):
    frames = np.array([[16384, -16384], [32767, 32767], [0, -32768]], dtype=np.int16)
    pa = FakePyAudio(FakeStream(frames.tobytes()))
    monkeypatch.setattr(capture.pyaudio, "PyAudio", lambda: pa)
    cap = capture.open_capture()
    out = cap.read()
    assert out.dtype == np.float32
    assert out == pytest.approx([0.0, 32767 / 32768, -0.5], abs=1e-4)
    assert len(cap.read()) == 0, "nothing new: empty, at once"


@windows
def test_close_releases_everything(monkeypatch):
    pa = FakePyAudio()
    monkeypatch.setattr(capture.pyaudio, "PyAudio", lambda: pa)
    cap = capture.open_capture()
    cap.close()
    assert pa.stream.closed and pa.terminated
