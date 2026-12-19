"""The phone-facing side: one port serving the page and a WebSocket that carries
state and commands.

A plain QTcpServer takes every connection and looks at the request: a WebSocket
upgrade is handed to QWebSocketServer, anything else gets one of the page's files
(FILES) or a 404.
QHttpServer isn't used: PySide6 can't hand a QHttpServerResponse back to C++, so
every response it sent was empty.

Protocol (JSON text frames on the WebSocket):

    browser -> Lumea   {"type": "hello", "token": "..."}        resume a pairing
                       {"type": "pair", "pin": "123456", "name": "Chrome on Android"}
                                                                 pair; answered with a token, and
                                                                 the PIN changes (one use each)
                       {"type": "unpair"}                       forget this browser's token, then close
                       {"type": "cmd", "name": "set_color", "args": ["#ff0000"]}
    Lumea -> browser   {"type": "welcome", "name": "<PC>", "token": "..."(after pair)}
                       {"type": "denied", "reason": "..."}      then the socket closes
                       {"type": "state", "state": {...}}        LumeaAPI.state(), on every change
                       {"type": "frame", "color": "#rrggbb"}    effect / music colour, <= 10/s
                       {"type": "info", "port": 8765, "browsers": 2, "peers": [{"name", "url"}]}
                                                                 this server and the other Lumea PCs
                                                                 found on the network (discovery.py)
                       {"type": "error", "message": "..."}      a command was refused

A WebSocket whose Origin is another site is refused, so a page elsewhere can't use
the visitor's browser to guess the PIN. Nothing but "hello" / "pair" is accepted
before a socket is paired. Commands are
an explicit allow-list of LumeaAPI methods with checked argument types, or
"<plugin>.<command>" for what another plugin registered (state()["plugins"]; the
page draws a plugin's controls from its "ui", see plugins/README.md).
"""

import json
import logging
from pathlib import Path

from PySide6.QtCore import QObject, QSysInfo, QTimer, QUrl, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtWebSockets import QWebSocketProtocol, QWebSocketServer

from .discovery import Discovery, lan_addresses  # noqa: F401  (lan_addresses: used via .server)

log = logging.getLogger(__name__)

DEFAULT_PORT = 8765
FRAME_INTERVAL_MS = 100
_MAX_HEAD = 8192                    # request head larger than this is dropped
_HERE = Path(__file__).parent
# path -> (file, Content-Type): all the page is; read per request, so they stay in step.
FILES = {
    b"/": ("page.html", b"text/html"),
    b"/page.css": ("page.css", b"text/css"),
    b"/page.js": ("page.js", b"text/javascript"),
}

# name -> argument types (a tuple per argument; type(None) where None is allowed)
_NONE = type(None)
COMMANDS = {
    "set_power": ((bool,),),
    "set_color": ((str,),),
    "set_brightness": ((int,),),
    "apply_preset": ((int,),),
    "save_preset": ((int,),),
    "set_target": ((str, list, _NONE),),
    "set_effect": ((str, _NONE),),
    "set_effect_speed": ((int,),),
    "set_checked": ((str,), (bool,)),
    "scan": (),
    "link": (),
    "rename": ((str,), (str,)),
    "forget": ((str,),),
    "set_theme": ((str,),),
    "set_tray_color_icon": ((bool,),),
    "check_updates": (),
    "install_update": (),
}


class Server(QObject):
    clients_changed = Signal()

    def __init__(self, api, pairing, port):
        super().__init__()
        self._api = api
        self._pairing = pairing
        self.port = port
        self.name = QSysInfo.machineHostName()
        self._clients = {}                  # QWebSocket -> its browser's id once paired, else None

        self._ws = QWebSocketServer("Lumea", QWebSocketServer.SslMode.NonSecureMode, self)
        self._ws.newConnection.connect(self._on_connection)
        self.clients_changed.connect(self._send_info)
        self._tcp = QTcpServer(self)
        if not self._tcp.listen(QHostAddress(QHostAddress.SpecialAddress.Any), port):
            raise OSError(f"port {port} is in use")
        self._tcp.newConnection.connect(self._on_tcp)
        self._discovery = Discovery(self.name, port)
        self._discovery.peers_changed.connect(self._send_info)

        self._frame = None                  # newest effect / music colour not yet sent
        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(FRAME_INTERVAL_MS)
        self._frame_timer.timeout.connect(self._send_frame)
        api.changed.connect(self._send_state)
        api.frame.connect(self._on_frame)

    @property
    def paired_clients(self):
        return sum(browser is not None for browser in self._clients.values())

    def connected_browsers(self):
        """Ids (Pairing.browsers()) of the paired browsers connected now."""
        return {browser for browser in self._clients.values() if browser is not None}

    def forget_browser(self, browser):
        """Unpair one browser from the panel; if it is connected, it is told and dropped."""
        self._pairing.forget(browser)
        for sock, b in list(self._clients.items()):
            if b == browser:
                self._deny(sock, "This browser was unpaired in Lumea. Pair again with the PIN.")
        self.clients_changed.emit()

    def drop_clients(self):
        """After a pairing reset: their tokens are void, so close them."""
        for sock in list(self._clients):
            self._deny(sock, "Pairings were reset. Pair again with the new PIN.")
        self.clients_changed.emit()         # the panel shows the new PIN

    def stop(self):
        self._api.changed.disconnect(self._send_state)
        self._api.frame.disconnect(self._on_frame)
        self._frame_timer.stop()
        for sock in list(self._clients):
            # Cut its signals first: the sockets die with the server right after,
            # and a late "disconnected" would reach an already deleted socket.
            sock.disconnected.disconnect()
            sock.textMessageReceived.disconnect()
            sock.close()
        self._clients.clear()
        self._discovery.stop()
        self._ws.close()
        self._tcp.close()

    # ---- sockets ------------------------------------------------------------

    def _on_tcp(self):
        while self._tcp.hasPendingConnections():
            sock = self._tcp.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._route(s))
            sock.disconnected.connect(sock.deleteLater)

    def _route(self, sock):
        # Peek, don't read: a WebSocket upgrade must reach QWebSocketServer intact.
        head = bytes(sock.peek(_MAX_HEAD))
        if b"\r\n\r\n" not in head:
            if len(head) >= _MAX_HEAD:
                sock.abort()
            return                          # wait for the rest of the head
        sock.readyRead.disconnect()
        sock.disconnected.disconnect()
        if b"\r\nupgrade: websocket" in head.lower():
            self._ws.handleConnection(sock)
            return
        parts = head.split(b" ", 2)
        found = FILES.get(parts[1].split(b"?")[0]) if len(parts) > 1 and parts[0] == b"GET" else None
        body, kind = ((_HERE / found[0]).read_bytes(), found[1]) if found else (b"Not found", b"text/plain")
        sock.write(b"HTTP/1.1 " + (b"200 OK" if found else b"404 Not Found") + b"\r\n"
                   + b"Content-Type: " + kind + b"; charset=utf-8\r\n"
                   + b"Content-Length: " + str(len(body)).encode() + b"\r\n"
                   + b"Cache-Control: no-store\r\nConnection: close\r\n\r\n" + body)
        sock.disconnectFromHost()
        sock.disconnected.connect(sock.deleteLater)

    def _on_connection(self):
        sock = self._ws.nextPendingConnection()
        # Browsers always send Origin: it must be this page's own address. (Other
        # clients send none; without a token they get no further than pairing.)
        origin = sock.origin()
        if origin and QUrl(origin).authority() != sock.requestUrl().authority():
            log.warning("remote: refused a WebSocket from %s", origin)
            sock.close(QWebSocketProtocol.CloseCode.CloseCodePolicyViolated, "Wrong origin")
            sock.deleteLater()
            return
        self._clients[sock] = None
        sock.textMessageReceived.connect(lambda text, s=sock: self._on_message(s, text))
        sock.disconnected.connect(lambda s=sock: self._on_disconnected(s))

    def _on_disconnected(self, sock):
        if sock in self._clients:
            browser = self._clients.pop(sock)
            if browser is not None:
                self._pairing.seen(browser)     # "last seen" is when it left
            sock.deleteLater()
            self.clients_changed.emit()

    def _on_message(self, sock, text):
        try:
            msg = json.loads(text)
            kind = msg["type"]
        except (ValueError, KeyError, TypeError):
            return self._send(sock, {"type": "error", "message": "Bad message."})
        browser = self._clients.get(sock)
        if browser is None:
            if kind == "hello" and (browser := self._pairing.check(msg.get("token"))):
                self._welcome(sock, browser)
            elif kind == "pair":
                token, why = self._pairing.pair(msg.get("pin", ""), sock.peerAddress().toString(),
                                                msg.get("name", ""))
                if token:
                    self._welcome(sock, self._pairing.check(token), token)
                else:
                    self._deny(sock, why)
            else:
                self._deny(sock, "Not paired.")
            return
        if kind == "cmd":
            self._run(sock, msg.get("name"), msg.get("args", []))
        elif kind == "unpair":
            self._pairing.forget(browser)
            sock.close()                    # -> _on_disconnected -> clients_changed

    def _welcome(self, sock, browser, token=None):
        self._clients[sock] = browser
        reply = {"type": "welcome", "name": self.name}
        if token:                           # just paired: the browser keeps it
            reply["token"] = token
        self._send(sock, reply)
        self._send(sock, {"type": "state", "state": self._api.state()})
        self.clients_changed.emit()

    def _send_info(self):
        self._broadcast({"type": "info", "port": self.port, "browsers": self.paired_clients,
                         "peers": self._discovery.peers()})

    def _deny(self, sock, reason):
        self._send(sock, {"type": "denied", "reason": reason})
        sock.close()

    def _run(self, sock, name, args):
        if isinstance(name, str) and "." in name:
            # "<plugin>.<command>": a command another plugin registered (API 2.0);
            # that plugin checks the arguments itself.
            plugin, command = name.split(".", 1)
            try:
                ok = isinstance(args, list) and self._api.call(plugin, command, args)
            except Exception as e:
                log.exception("remote command %s failed", name)
                return self._send(sock, {"type": "error", "message": str(e)})
            if not ok:
                self._send(sock, {"type": "error", "message": f"Unknown command {name!r}."})
            return
        spec = COMMANDS.get(name)
        if spec is None or not isinstance(args, list) or len(args) != len(spec) or not all(
                isinstance(a, t) and not (isinstance(a, bool) and bool not in t) for a, t in zip(args, spec)):
            return self._send(sock, {"type": "error", "message": f"Unknown or malformed command {name!r}."})
        try:
            getattr(self._api, name)(*args)
        except Exception as e:
            log.exception("remote command %s failed", name)
            self._send(sock, {"type": "error", "message": str(e)})

    # ---- pushing --------------------------------------------------------------

    def _send_state(self):
        self._broadcast({"type": "state", "state": self._api.state()})

    def _on_frame(self, color):
        self._frame = color
        if not self._frame_timer.isActive():
            self._send_frame()              # first one right away, then at most every interval
            self._frame_timer.start()

    def _send_frame(self):
        if self._frame is None:
            self._frame_timer.stop()
            return
        self._broadcast({"type": "frame", "color": self._frame})
        self._frame = None

    def _broadcast(self, msg):
        text = json.dumps(msg)
        for sock, browser in self._clients.items():
            if browser is not None:
                sock.sendTextMessage(text)

    @staticmethod
    def _send(sock, msg):
        sock.sendTextMessage(json.dumps(msg))
