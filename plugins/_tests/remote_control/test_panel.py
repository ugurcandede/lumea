"""The panel on the Plugins page, with the real Plugin (fake app, free port)."""

import importlib

import pytest
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtWidgets import QLabel, QPushButton

remote = importlib.import_module("plugins.remote-control")
panel_mod = importlib.import_module("plugins.remote-control.panel")


def _free_port():
    probe = QTcpServer()
    probe.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0)
    port = probe.serverPort()
    probe.close()
    return port


@pytest.fixture
def plugin(api, settings, no_discovery):
    settings.setValue("plugin_remote-control/port", _free_port())
    p = remote.Plugin(api)
    yield p
    p.stop()


@pytest.fixture
def panel(plugin):
    return panel_mod.Panel(plugin)


def texts(widget):
    return [w.text() for w in widget.findChildren(QLabel)]


def test_shows_where_and_how_to_pair(plugin, panel, api):
    pin = plugin.pairing.pin
    assert f"{pin[:3]} {pin[3:]}" in texts(panel)
    assert any(t.endswith(f":{plugin.server.port}") for t in texts(panel))
    assert "No browser connected" in texts(panel)
    assert not panel._qr.pixmap().isNull()
    assert api.statuses == [f"Remote control: {plugin.address()}"]


def test_the_qr_pairs_with_the_pin(plugin):
    assert panel_mod.pair_url("192.168.1.7", 8765, "123456") == "http://192.168.1.7:8765/?pin=123456"


def test_lists_and_forgets_paired_browsers(plugin, panel):
    token, _ = plugin.pairing.pair(plugin.pairing.pin, "p", "Chrome on Android")
    plugin.pairing.pair(plugin.pairing.pin, "p", "")
    panel.refresh()
    menu = texts(panel._menu)
    assert "Chrome on Android" in menu and "A browser" in menu and "Last seen just now" in menu
    forget = {texts(b.parentWidget())[0]: b for b in panel._menu.findChildren(QPushButton) if b.text() == "Forget"}
    assert set(forget) == {"Chrome on Android", "A browser"}
    forget["A browser"].click()
    assert plugin.pairing.check(token) and len(plugin.pairing.browsers()) == 1


def test_a_new_pin_shows_after_pairing(plugin, panel):
    plugin.pairing.pair(plugin.pairing.pin, "p")
    plugin.server.clients_changed.emit()               # what a welcome does
    pin = plugin.pairing.pin
    assert f"{pin[:3]} {pin[3:]}" in texts(panel)


def test_reset_pairings(plugin, panel):
    token, _ = plugin.pairing.pair(plugin.pairing.pin, "p")
    pin = plugin.pairing.pin
    next(b for b in panel._menu.findChildren(QPushButton) if b.text() == "Reset pairings").click()
    assert plugin.pairing.check(token) is None and plugin.pairing.pin != pin
    assert "No browser yet." in texts(panel._menu)


def test_port_must_be_in_range(plugin, panel):
    port = plugin.server.port
    panel._port.setText("80")
    panel._apply_port()
    assert plugin.server.port == port and panel._port_note.text().startswith("Pick a port from 1024")


def test_port_taken_keeps_the_old_one(plugin, panel):
    taken = QTcpServer()
    taken.listen(QHostAddress(QHostAddress.SpecialAddress.Any), 0)
    port = plugin.server.port
    panel._port.setText(str(taken.serverPort()))
    panel._apply_port()
    assert plugin.server.port == port and panel._port_note.text().startswith("Couldn't use it")
    taken.close()


def test_port_moves(plugin, panel, settings):
    new = _free_port()
    panel._port.setText(str(new))
    panel._apply_port()
    assert plugin.server.port == new and settings.value("plugin_remote-control/port", type=int) == new
    assert any(t.endswith(f":{new}") for t in texts(panel))


@pytest.mark.parametrize("ago, text", [(None, "Paired before Lumea kept names"), (5, "Last seen just now"),
                                       (120, "Last seen 2 min ago"), (3 * 3600, "Last seen 3 h ago"),
                                       (86400, "Last seen 1 day ago"), (3 * 86400, "Last seen 3 days ago")])
def test_last_seen(ago, text):
    import time
    assert panel_mod._ago(None if ago is None else int(time.time()) - ago) == text
