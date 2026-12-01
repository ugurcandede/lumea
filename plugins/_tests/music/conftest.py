"""Tests for the Music plugin (plugins/music). This folder is not a plugin -- its
name starts with "_", so tools/plugins.py and the app skip it -- and changes under
plugins/ don't build an app release.

    pip install -r plugins/_tests/requirements.txt
    python -m pytest plugins/_tests --cov --cov-config=plugins/_tests/.coveragerc

Qt runs offscreen with its own settings (organization "ugurcandede-test"), so the
real Lumea settings are never touched. No audio device is used: a FakeCapture
feeds the plugin.
"""

import asyncio
import os
import sys
from collections import namedtuple
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from plugins.music import engine  # noqa: E402

TICK = 1600                                            # samples per tick at 48 kHz (~33 ms)
WHITE = (255, 255, 255)
PALETTE = [(255, 0, 0), (255, 128, 0), (255, 255, 0), (128, 255, 0), (0, 255, 0), (0, 255, 128),
           (0, 255, 255), (0, 128, 255), (0, 0, 255), (128, 0, 255), (255, 0, 255), (255, 0, 128)]
WARM = 60                                              # ticks the trackers settle in (~2 s)

Render = namedtuple("Render", "rgb pos beats engine")


def chunks(x, tick=TICK):
    x = np.asarray(x, dtype=np.float32)
    return [x[i:i + tick] for i in range(0, len(x) - tick + 1, tick)]


def render(x, mode, rate=48000, tick=TICK, gain=0, bands=(100, 100, 100), dynamics=engine.DEFAULT_DYNAMICS, colors=None,
           limits=engine.DEFAULT_LIMITS):
    """Feed ``x`` through an Engine tick by tick; the frames, Meter positions and beats."""
    e = engine.Engine(rate, gain, bands, dynamics, limits)
    if colors:
        e.meter_colors = list(colors)
    rgb, pos, beats = [], [], []
    for c in chunks(x, tick):
        rgb.append(e.step(c, mode, WHITE, PALETTE))
        pos.append(e.meter_pos)
        beats.append(e.beat)
    return Render(np.array(rgb, dtype=float), np.array(pos), np.array(beats), e)


def bright(rgb):
    return rgb.max(axis=1) / 255


def saturation(rgb):
    hi, lo = rgb.max(axis=1), rgb.min(axis=1)
    return np.where(hi > 0, 1 - lo / np.maximum(hi, 1e-9), 0)


# ---- Qt side -----------------------------------------------------------------------------------

class FakeCapture:
    """Stands in for capture.Capture: hands out the given chunks, then nothing."""

    def __init__(self, chunks_=(), rate=48000):
        self.rate = rate
        self._chunks = list(chunks_)
        self.closed = False
        self.error = None

    def feed(self, chunks_):
        self._chunks.extend(chunks_)

    def read(self):
        if self.error is not None:
            raise self.error
        return self._chunks.pop(0) if self._chunks else np.zeros(0, dtype=np.float32)

    def close(self):
        self.closed = True


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    from qasync import QEventLoop
    app = QApplication.instance() or QApplication([])
    app.setOrganizationName("ugurcandede-test")
    app.setApplicationName("LumeaMusicTests")
    asyncio.set_event_loop(QEventLoop(app))
    yield app


@pytest.fixture
def settings(qapp):
    from PySide6.QtCore import QSettings
    QSettings().clear()
    yield QSettings()
    QSettings().clear()


@pytest.fixture(scope="session")
def _controller(qapp):
    from ui import LedController
    yield LedController(asyncio.Event())             # built once: it is slow; each test clears settings


@pytest.fixture
def win(_controller, settings):
    yield _controller
    _controller.api.end_live()


@pytest.fixture
def fake_capture(monkeypatch):
    """The capture every set_mode opens; its feed() queues audio for the ticks."""
    from plugins.music import capture
    cap = FakeCapture()
    monkeypatch.setattr(capture, "open_capture", lambda: cap)
    return cap


@pytest.fixture
def plugin(win, fake_capture):
    from plugins.music import Plugin
    p = Plugin(win.api)
    yield p
    if "music" in win.api.state()["plugins"]:         # unless a test stopped it already
        p.stop()


@pytest.fixture
def row(plugin, qapp):
    import ui
    r = plugin.editor_widget()
    r.setFixedWidth(ui.PANEL_WIDTH - 40)
    r.show()
    qapp.processEvents()
    yield r
    r.deleteLater()
