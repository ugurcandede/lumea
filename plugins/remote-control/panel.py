"""The Remote control panel on the Plugins page: the QR, the address and PIN to open
it by hand, how many browsers are connected, and an Options button whose popover
holds the port, the paired browsers (each can be forgotten) and Reset pairings. The popover is a Qt.Popup window (a click
outside closes it) around the app's rounded "panel" frame, as the System monitor's
is. The widgets carry the app's object names (rowName, rowSub, sectionLabel,
value, ghost, window, panel), so the app's stylesheet styles them."""

import time

import segno
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRectF, Qt
from PySide6.QtGui import QIntValidator, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton, QVBoxLayout,
                               QWidget)

from .server import lan_addresses

QR_SIZE = 96


def pair_url(ip, port, pin):
    """What the QR holds: the page pairs itself with the PIN from the URL."""
    return f"http://{ip}:{port}/?pin={pin}"


class Panel(QWidget):
    def __init__(self, plugin):
        super().__init__()
        self._plugin = plugin

        self._qr = QLabel()
        self._qr.setFixedSize(QR_SIZE, QR_SIZE)
        self._qr.setToolTip("Scan with a phone's camera: it opens the remote and pairs it")
        self._address = _label("", "rowName")
        self._address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._address.setToolTip("Or open this in any browser on the same network")
        self._pin = _label("", "rowName")
        self._pin.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._clients = _label("", "rowSub")
        options = QPushButton("Options")
        options.setObjectName("ghost")
        options.setCursor(Qt.CursorShape.PointingHandCursor)
        options.setToolTip("The port, other addresses of this PC, the paired browsers")
        options.clicked.connect(lambda: self._open(options))

        pin_line = QHBoxLayout()
        pin_line.setContentsMargins(0, 0, 0, 0)
        pin_line.setSpacing(6)
        pin_line.addWidget(_label("PIN", "sectionLabel"))
        pin_line.addWidget(self._pin)
        pin_line.addStretch()
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.addWidget(self._clients, 1)
        foot.addWidget(options)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        text.addWidget(_label("Scan the code, or open", "rowSub"))
        text.addWidget(self._address)
        text.addLayout(pin_line)
        text.addStretch()
        text.addLayout(foot)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 10)
        lay.setSpacing(12)
        lay.addWidget(self._qr, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(text, 1)

        self._menu = self._build_menu()
        self._watch()
        self.refresh()

    def _build_menu(self):
        self._port = QLineEdit()
        self._port.setValidator(QIntValidator(1024, 65535))
        self._port.setFixedSize(72, 26)     # the ghost button's height
        self._port.setToolTip("The port browsers connect to (1024-65535). Pick another if something else uses it.")
        self._port.returnPressed.connect(self._apply_port)
        apply = QPushButton("Apply")
        apply.setObjectName("ghost")
        apply.clicked.connect(self._apply_port)
        port = QHBoxLayout()
        port.setSpacing(6)
        port.addWidget(_label("Port", "sectionLabel", 64))
        port.addWidget(self._port)
        port.addWidget(apply)
        port.addStretch()
        self._port_note = _label("", "rowSub")
        self._port_note.setWordWrap(True)
        self._also = _label("", "rowSub")
        self._also.setWordWrap(True)
        self._also.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._browsers = QVBoxLayout()      # one row per paired browser, rebuilt by refresh()
        self._browsers.setSpacing(6)
        reset = QPushButton("Reset pairings")
        reset.setObjectName("ghost")
        reset.setToolTip("A new PIN; every paired browser has to pair again")
        reset.clicked.connect(self._reset)
        pairing = QHBoxLayout()
        pairing.setSpacing(6)
        pairing.addWidget(_label("Paired", "sectionLabel", 64))
        pairing.addStretch()
        pairing.addWidget(reset)

        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(300)
        body = QVBoxLayout(panel)
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(8)
        body.addLayout(port)
        body.addWidget(self._port_note)
        body.addWidget(self._also)
        body.addLayout(pairing)
        body.addLayout(self._browsers)
        # A transparent popup window around the panel, so its rounded corners show.
        menu = QWidget(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                       | Qt.WindowType.NoDropShadowWindowHint)
        menu.setObjectName("window")
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(menu)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        outer.addWidget(panel)
        return menu

    def _open(self, button):
        self._port.setText(str(self._plugin.server.port))
        self._port_note.hide()
        pos = button.mapToGlobal(QPoint(button.width(), button.height() + 4))
        self._menu.adjustSize()
        self._menu.move(pos.x() - self._menu.width(), pos.y())     # right-aligned under the button
        self._menu.show()

    def _watch(self):
        # Bound method of this widget: Qt drops it when the Plugins page rebuilds the panel.
        self._plugin.server.clients_changed.connect(self.refresh)

    def refresh(self):
        plugin = self._plugin
        pin, port = plugin.pairing.pin, plugin.server.port
        ips = lan_addresses() or ["127.0.0.1"]
        n = plugin.server.paired_clients
        self._address.setText(f"http://{ips[0]}:{port}")
        self._pin.setText(f"{pin[:3]} {pin[3:]}")
        self._clients.setText(f"{n} browser{'s' if n != 1 else ''} connected" if n else "No browser connected")
        self._also.setText("Also on " + ", ".join(f"{ip}:{port}" for ip in ips[1:]) if len(ips) > 1 else "")
        self._also.setVisible(len(ips) > 1)
        self._qr.setPixmap(_qr_pixmap(pair_url(ips[0], port, pin), self.devicePixelRatioF()))
        self._fill_browsers()

    def _fill_browsers(self):
        while self._browsers.count():
            item = self._browsers.takeAt(0)
            item.widget().deleteLater()
        server = self._plugin.server
        connected = server.connected_browsers()
        browsers = self._plugin.pairing.browsers()
        if not browsers:
            self._browsers.addWidget(_label("No browser yet.", "rowSub"))
        for b in browsers:
            name = _label(b["name"] or "A browser", "rowName")
            when = _label("Connected" if b["id"] in connected else _ago(b["seen"]), "rowSub")
            forget = QPushButton("Forget")
            forget.setObjectName("ghost")
            forget.setToolTip("Unpair it: it needs the PIN again")
            forget.clicked.connect(lambda _c=False, bid=b["id"]: self._plugin.server.forget_browser(bid))
            text = QVBoxLayout()
            text.setContentsMargins(0, 0, 0, 0)
            text.setSpacing(0)
            text.addWidget(name)
            text.addWidget(when)
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addLayout(text, 1)
            line.addWidget(forget)
            self._browsers.addWidget(row)
        if self._menu.isVisible():
            self._menu.adjustSize()

    def _apply_port(self):
        text = self._port.text()
        if not self._port.hasAcceptableInput():
            self._note(f"Pick a port from 1024 to 65535. Still on {self._plugin.server.port}.")
            return
        try:
            self._plugin.set_port(int(text))
        except OSError as e:
            self._note(f"Couldn't use it: {e}. Still on {self._plugin.server.port}.")
            self._port.setText(str(self._plugin.server.port))
            return
        self._note("Browsers paired before still work; open the new address on them.")
        self._watch()
        self.refresh()

    def _note(self, text):
        self._port_note.setText(text)
        self._port_note.show()
        self._menu.adjustSize()

    def _reset(self):
        self._menu.hide()
        self._plugin.reset()                # drop_clients -> clients_changed -> refresh


def _ago(seen):
    """When a browser was last seen, as the list says it."""
    if seen is None:
        return "Paired before Lumea kept names"
    s = max(0, int(time.time()) - seen)
    for limit, size, unit in ((3600, 60, "min"), (86400, 3600, "h"), (None, 86400, "day")):
        if limit is None or s < limit:
            n = s // size
            if n == 0:
                return "Last seen just now"
            return f"Last seen {n} {unit}{'s' if unit == 'day' and n != 1 else ''} ago"


def _qr_pixmap(text, dpr):
    """The code as dark modules on white (what every phone camera reads), with
    rounded corners so it sits in the page like the app's other insets."""
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    segno.make(text, error="m").save(buf, kind="png", scale=8, border=2)
    buf.close()
    code = QPixmap()
    code.loadFromData(bytes(data), "PNG")
    px = round(QR_SIZE * dpr)
    out = QPixmap(px, px)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, px, px), 8 * dpr, 8 * dpr)
    painter.setClipPath(clip)
    painter.drawPixmap(0, 0, code.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
    painter.end()
    out.setDevicePixelRatio(dpr)
    return out


def _label(text, name, width=None):
    label = QLabel(text)
    label.setObjectName(name)
    if width is not None:
        label.setFixedWidth(width)
    return label
