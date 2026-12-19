"""Tests for the Remote control plugin (plugins/remote-control). This folder is not a
plugin -- its name starts with "_", so tools/plugins.py and the app skip it -- and
changes under plugins/ don't build an app release.

    pip install -r plugins/_tests/requirements.txt
    python -m pytest plugins/_tests --cov --cov-config=plugins/_tests/.coveragerc

Qt runs offscreen with its own settings (organization "ugurcandede-test"). The app
is a FakeApi, discovery a FakeDiscovery (no beacons on the network), and servers
listen on a free port, so a running Lumea is left alone.
"""

import asyncio
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

# "remote-control" isn't an identifier, so the plugin is imported by name.
remote = importlib.import_module("plugins.remote-control")
server_mod = importlib.import_module("plugins.remote-control.server")
pairing_mod = importlib.import_module("plugins.remote-control.pairing")
panel_mod = importlib.import_module("plugins.remote-control.panel")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    from qasync import QEventLoop
    app = QApplication.instance()
    if app is None:                                  # else another suite made it, and its loop: reuse both
        app = QApplication([])
        app.setOrganizationName("ugurcandede-test")
        app.setApplicationName("LumeaRemoteTests")
        asyncio.set_event_loop(QEventLoop(app))
    yield app


@pytest.fixture
def settings(qapp):
    from PySide6.QtCore import QSettings
    QSettings().clear()
    yield QSettings()
    QSettings().clear()


def free_port():
    from PySide6.QtNetwork import QHostAddress, QTcpServer
    probe = QTcpServer()
    probe.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0)
    port = probe.serverPort()
    probe.close()
    return port


def _fake_api_class():
    from PySide6.QtCore import QObject, Signal

    class FakeApi(QObject):
        """The LumeaAPI surface the server uses: state(), changed / frame, the
        allow-listed commands (recorded) and call() for plugin commands."""
        changed = Signal()
        frame = Signal(str)

        def __init__(self):
            super().__init__()
            self.calls, self.statuses = [], []
            self.snapshot = {"power": True, "plugins": {}}

        def state(self):
            return self.snapshot

        def call(self, plugin, command, args):
            if plugin != "music":
                return False
            self.calls.append((f"{plugin}.{command}", tuple(args)))
            return True

        def show_status(self, text):
            self.statuses.append(text)

        def __getattr__(self, name):              # set_color, set_power, ...: recorded
            if name in server_mod.COMMANDS:
                return lambda *args: self.calls.append((name, args))
            raise AttributeError(name)

    return FakeApi


@pytest.fixture
def api(qapp):
    return _fake_api_class()()


@pytest.fixture
def no_discovery(monkeypatch):
    from PySide6.QtCore import QObject, Signal

    class FakeDiscovery(QObject):
        peers_changed = Signal()

        def __init__(self, name, http_port):
            super().__init__()

        def peers(self):
            return []

        def stop(self):
            pass

    monkeypatch.setattr(server_mod, "Discovery", FakeDiscovery)


@pytest.fixture
def pairing(settings):
    return pairing_mod.Pairing()


@pytest.fixture
def server(api, pairing, no_discovery):
    s = server_mod.Server(api, pairing, free_port())
    yield s
    s.stop()


class _Signal:
    def connect(self, *args):
        pass

    def disconnect(self, *args):
        pass


class FakeSock:
    """Stands in for a QWebSocket in Server._on_message: what was sent, closed?"""

    disconnected = textMessageReceived = _Signal()

    def __init__(self, peer="10.0.0.5"):
        self.sent, self.closed, self._peer = [], False, peer

    def sendTextMessage(self, text):
        self.sent.append(json.loads(text))

    def close(self, *args):
        self.closed = True

    def peerAddress(self):
        peer = self._peer

        class Addr:
            def toString(self):
                return peer
        return Addr()

    def of(self, kind):
        return [m for m in self.sent if m["type"] == kind]


@pytest.fixture
def sock():
    return FakeSock()


@pytest.fixture
def new_sock():
    return FakeSock


def _say(server, sock, **msg):
    if sock not in server._clients:
        server._clients[sock] = None
    server._on_message(sock, json.dumps(msg))


@pytest.fixture
def say(server):
    """say(sock, **msg): a message from ``sock``, as the page sends it."""
    return lambda sock, **msg: _say(server, sock, **msg)


@pytest.fixture
def pair(server):
    """pair(sock): ``sock`` paired with the current PIN; returns its token."""
    def pair(sock):
        _say(server, sock, type="pair", pin=server._pairing.pin, name="Test browser")
        return sock.of("welcome")[-1]["token"]
    return pair
