"""The server: who gets in, which commands run, what is served."""

import importlib
import json

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtTest import QTest

server_mod = importlib.import_module("plugins.remote-control.server")


def wait_for(cond, ms=2000):
    """Run the event loop until ``cond()`` (PySide6 has no QTest.qWaitFor)."""
    for _ in range(ms // 10):
        if cond():
            return True
        QTest.qWait(10)
    return cond()


# ---- before pairing ---------------------------------------------------------------------------------------

def test_nothing_but_pairing_before_paired(server, api, sock, say):
    say(sock, type="cmd", name="set_power", args=[False])
    assert sock.of("denied")[0]["reason"] == "Not paired." and sock.closed
    assert api.calls == []


def test_a_wrong_pin_is_denied(server, sock, say):
    say(sock, type="pair", pin="not it")
    assert sock.of("denied")[0]["reason"] == "Wrong PIN." and sock.closed


def test_pairing_hands_out_a_token_once(server, api, sock, pair, say, new_sock):
    token = pair(sock)
    assert sock.of("state")[0]["state"] == api.snapshot and server.paired_clients == 1
    later = new_sock()
    say(later, type="hello", token=token)
    assert "token" not in later.of("welcome")[0], "only a new pairing carries the token"
    assert server.paired_clients == 2


def test_the_pin_changes_after_pairing(server, sock, pair, say, new_sock):
    pin = server._pairing.pin
    pair(sock)
    other = new_sock("10.0.0.9")
    say(other, type="pair", pin=pin)
    assert other.of("denied")[0]["reason"] == "Wrong PIN."


@pytest.mark.parametrize("text", ["{not json", "[1]", '"text"', "null", '{"no": "type"}'])
def test_a_bad_message_is_answered(server, sock, text):
    server._clients[sock] = None
    server._on_message(sock, text)
    assert sock.of("error")[0]["message"] == "Bad message."


# ---- commands --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, args, ok", [
    ("set_color", ["#ff0000"], True),
    ("set_brightness", [40], True),
    ("set_brightness", [True], False),             # a bool isn't an int here
    ("set_brightness", ["40"], False),
    ("set_power", [True], True),
    ("set_power", [1], False),
    ("set_target", [None], True),
    ("set_target", [["a", "b"]], True),
    ("set_checked", ["dev", True], True),
    ("set_checked", ["dev"], False),               # one argument short
    ("scan", [], True),
    ("delete_everything", [], False),
    ("set_color", "#ff0000", False),               # args not a list
])
def test_commands_are_an_allow_list_with_types(server, api, sock, pair, say, name, args, ok):
    pair(sock)
    say(sock, type="cmd", name=name, args=args)
    assert (api.calls == [(name, tuple(args))]) is ok
    assert bool(sock.of("error")) is not ok


def test_plugin_commands_go_to_the_plugin(server, api, sock, pair, say):
    pair(sock)
    say(sock, type="cmd", name="music.set_mode", args=["pulse"])
    assert api.calls == [("music.set_mode", ("pulse",))]
    say(sock, type="cmd", name="nobody.thing", args=[])
    assert sock.of("error")[-1]["message"] == "Unknown command 'nobody.thing'."


def test_a_failing_command_is_reported(server, api, sock, pair, say, monkeypatch):
    pair(sock)

    def boom(*args):
        raise ValueError("no such device")
    monkeypatch.setattr(type(api), "call", lambda self, *a: boom())
    say(sock, type="cmd", name="music.set_mode", args=["pulse"])
    assert sock.of("error")[-1]["message"] == "no such device"


# ---- leaving ---------------------------------------------------------------------------------------------

def test_unpair_forgets_this_browser(server, sock, pair, say, new_sock):
    token = pair(sock)
    say(sock, type="unpair")
    assert sock.closed and server._pairing.check(token) is None


def test_forget_browser_drops_its_sockets_only(server, sock, pair, new_sock):
    token = pair(sock)
    other = new_sock()
    other_token = pair(other)
    server.forget_browser(server._pairing.check(token))
    assert sock.closed and sock.of("denied")[0]["reason"].startswith("This browser was unpaired")
    assert not other.closed and server._pairing.check(other_token)


def test_reset_drops_everyone(server, sock, pair):
    pair(sock)
    server._pairing.reset()
    server.drop_clients()
    assert sock.closed and sock.of("denied")[-1]["reason"].startswith("Pairings were reset")


def test_state_and_frames_reach_paired_browsers_only(server, api, sock, pair, new_sock):
    pair(sock)
    stranger = new_sock()
    server._clients[stranger] = None
    api.changed.emit()
    api.frame.emit("#123456")
    assert len(sock.of("state")) == 2 and sock.of("frame")[-1]["color"] == "#123456"
    assert stranger.sent == []


def test_info_counts_browsers(server, sock, pair):
    pair(sock)
    info = sock.of("info")[-1]
    assert info["browsers"] == 1 and info["port"] == server.port and info["peers"] == []


# ---- over the network ------------------------------------------------------------------------------------

def _get(port, path):
    s = QTcpSocket()
    s.connectToHost("127.0.0.1", port)
    assert wait_for(lambda: s.state() == QTcpSocket.SocketState.ConnectedState, 2000)
    s.write(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
    data = b""
    wait_for(lambda: s.state() == QTcpSocket.SocketState.UnconnectedState, 2000)
    data += bytes(s.readAll())
    head, _, body = data.partition(b"\r\n\r\n")
    return head.split(b"\r\n")[0], head, body


@pytest.mark.parametrize("path, kind", [("/", b"text/html"), ("/?pin=123456", b"text/html"),
                                        ("/page.css", b"text/css"), ("/page.js", b"text/javascript")])
def test_serves_the_page(server, path, kind):
    status, head, body = _get(server.port, path)
    assert status == b"HTTP/1.1 200 OK" and b"Content-Type: " + kind in head and body


@pytest.mark.parametrize("path", ["/server.py", "/../server.py", "/pairing.py", "/favicon.ico"])
def test_serves_nothing_else(server, path):
    assert _get(server.port, path)[0] == b"HTTP/1.1 404 Not Found"


def _ws(port, origin):
    from PySide6.QtWebSockets import QWebSocket
    ws = QWebSocket(origin)
    got = []
    ws.textMessageReceived.connect(lambda t: got.append(json.loads(t)))
    ws.open(QUrl(f"ws://127.0.0.1:{port}"))
    wait_for(lambda: ws.state().name in ("ConnectedState", "UnconnectedState"), 2000)
    return ws, got


def test_the_page_itself_may_connect(server):
    ws, got = _ws(server.port, f"http://127.0.0.1:{server.port}")
    ws.sendTextMessage(json.dumps({"type": "pair", "pin": server._pairing.pin}))
    assert wait_for(lambda: any(m["type"] == "welcome" for m in got), 2000)
    ws.close()


def test_another_site_may_not(server):
    ws, got = _ws(server.port, "http://evil.example")
    assert wait_for(lambda: ws.state().name == "UnconnectedState", 2000)
    assert server.paired_clients == 0 and server._clients == {}
