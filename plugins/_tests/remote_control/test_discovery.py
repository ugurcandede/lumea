"""Discovery: the beacons sent, and the other PCs read from theirs. The UDP socket is a
fake, so nothing goes on the network (a running Lumea would list the test as a PC)."""

import importlib
import json

import pytest

discovery = importlib.import_module("plugins.remote-control.discovery")


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class _Datagram:
    def __init__(self, data, sender):
        self._data, self._sender = data, sender

    def data(self):
        return self._data

    def senderAddress(self):
        sender = self._sender

        class Addr:
            def toString(self):
                return sender
        return Addr()


class FakeUdp:
    """Records what is written; datagrams queued with arrive() are read on readyRead."""

    def __init__(self, parent=None):
        self.readyRead, self.written, self.queue, self.bound = _Signal(), [], [], True

    def bind(self, *args):
        return self.bound

    def writeDatagram(self, data, target, port):
        self.written.append(json.loads(bytes(data)))

    def hasPendingDatagrams(self):
        return bool(self.queue)

    def receiveDatagram(self, size):
        return self.queue.pop(0)

    def close(self):
        pass

    def arrive(self, msg, sender="192.168.1.20"):
        self.queue.append(_Datagram(json.dumps(msg).encode() if isinstance(msg, dict) else msg, sender))
        for slot in self.readyRead.slots:
            slot()


@pytest.fixture
def disc(qapp, monkeypatch):
    monkeypatch.setattr(discovery, "QUdpSocket", FakeUdp)
    d = discovery.Discovery("DESK", 8765)
    yield d
    d.stop()


def beacon(**kw):
    return {"lumea": 1, "id": "other", "name": "LAPTOP", "port": 8800, "hosts": ["192.168.1.20"], **kw}


def test_beacons_say_who_and_where(disc):
    sent = disc._sock.written[0]
    assert sent["lumea"] == 1 and sent["name"] == "DESK" and sent["port"] == 8765 and sent["id"]


def test_reads_another_pc(disc):
    changed = []
    disc.peers_changed.connect(lambda: changed.append(1))
    disc._sock.arrive(beacon())
    assert disc.peers() == [{"name": "LAPTOP", "url": "http://192.168.1.20:8800/"}] and changed == [1]
    disc._sock.arrive(beacon())
    assert changed == [1], "the same beacon again changes nothing"


def test_prefers_the_senders_own_lan_address(disc):
    disc._sock.arrive(beacon(hosts=["192.168.1.30"]), sender="172.20.0.1")    # sent from a WSL adapter
    assert disc.peers()[0]["url"] == "http://192.168.1.30:8800/"


@pytest.mark.parametrize("msg", [
    b"not json", {"lumea": 2, "id": "x", "name": "N", "port": 1}, {"lumea": 1, "name": "N", "port": 1},
    {"lumea": 1, "id": "x", "name": "N", "port": "eighty"}, b"[1, 2]", b'"text"', b"null",
])
def test_ignores_what_isnt_a_beacon(disc, msg):
    disc._sock.arrive(msg)
    assert disc.peers() == []


def test_ignores_its_own_beacon(disc):
    disc._sock.arrive(beacon(id=disc._me))
    assert disc.peers() == []


def test_caps_what_it_takes(disc):
    disc._sock.arrive(beacon(name="x" * 500))
    assert len(disc.peers()[0]["name"]) == 64


def test_forgets_a_quiet_pc(disc, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(discovery.time, "monotonic", lambda: now[0])
    disc._sock.arrive(beacon())
    now[0] += discovery.FORGET_AFTER + 1
    disc._tick()
    assert disc.peers() == []


def test_sorted_by_name(disc):
    disc._sock.arrive(beacon(id="b", name="zeta"))
    disc._sock.arrive(beacon(id="a", name="Alpha"))
    assert [p["name"] for p in disc.peers()] == ["Alpha", "zeta"]


def test_off_when_the_port_cant_be_bound(qapp, monkeypatch):
    class Unbound(FakeUdp):
        def bind(self, *args):
            return False
    monkeypatch.setattr(discovery, "QUdpSocket", Unbound)
    d = discovery.Discovery("DESK", 8765)
    assert not d.active and d._sock.written == [] and d.peers() == []
    d.stop()


@pytest.mark.parametrize("ip, rank", [("192.168.1.2", 0), ("10.0.0.2", 1), ("172.16.0.2", 2), ("172.32.0.2", 3),
                                      ("100.64.0.1", 3)])
def test_home_networks_first(ip, rank):
    assert discovery._home_network_rank(ip) == rank
