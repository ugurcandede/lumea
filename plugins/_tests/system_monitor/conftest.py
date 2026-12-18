"""Tests for the System monitor plugin (plugins/system_monitor). This folder is not a
plugin -- its name starts with "_", so tools/plugins.py and the app skip it -- and
changes under plugins/ don't build an app release.

    pip install -r plugins/_tests/requirements.txt
    python -m pytest plugins/_tests --cov --cov-config=plugins/_tests/.coveragerc
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


class FakeGpu:
    """Stands in for sensors.GpuTemp: hands out the given readings (the last one
    repeats), or raises ``error``."""

    def __init__(self, readings=(50.0,)):
        self.readings, self.error, self.closed = list(readings), None, False

    def read(self):
        if self.error:
            raise self.error
        return self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]

    def close(self):
        self.closed = True


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    from qasync import QEventLoop
    app = QApplication.instance()
    if app is None:                                  # else Music's tests made it, and its loop: reuse both
        app = QApplication([])
        app.setOrganizationName("ugurcandede-test")
        app.setApplicationName("LumeaSystemMonitorTests")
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
def fake_gpu(monkeypatch):
    from plugins.system_monitor import sensors
    gpu = FakeGpu()
    monkeypatch.setattr(sensors, "GpuTemp", lambda: gpu)
    return gpu


@pytest.fixture
def fake_cpu(monkeypatch):
    """cpu_times() hands out the queued samples, then repeats the last one handed out:
    set the list before set_source("cpu") and append one before each _read()."""
    from plugins.system_monitor import sensors
    samples = [[(0, 0, 0), (0, 0, 0)]]
    last = []

    def cpu_times():
        if samples:
            last[:] = [samples.pop(0)]
        return last[0]
    monkeypatch.setattr(sensors, "cpu_times", cpu_times)
    return samples


@pytest.fixture
def plugin(win, fake_gpu, fake_cpu):
    from plugins.system_monitor import Plugin
    p = Plugin(win.api)
    yield p
    p.stop()
