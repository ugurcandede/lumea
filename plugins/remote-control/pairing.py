"""Who may drive Lumea: a 6-digit PIN pairs a browser, which then keeps a token.

Only sha256 hashes of the tokens are stored; a browser's hash is its id. With it go
the name the page gave when it paired ("Chrome on Android"), when it paired and when
it was last seen, so the panel can list the paired browsers and forget one. A PIN
works once: each pairing draws a new one (and the panel's QR follows). A wrong PIN
costs the sender a try; after MAX_TRIES it is locked out for LOCKOUT seconds, so
the PIN can't be guessed. Reset draws a new PIN and forgets every paired browser.
"""

import hashlib
import json
import os
import time

from PySide6.QtCore import QSettings

_KEY = "plugin_remote-control"
MAX_TRIES = 5
LOCKOUT = 60


class Pairing:
    def __init__(self):
        settings = QSettings()
        self.pin = settings.value(f"{_KEY}/pin") or _new_pin()
        self._browsers = _load(settings)     # id (token hash) -> {"name", "paired", "seen"}
        self._fails = {}                     # peer -> (failed tries, locked until)
        self._save()

    def pair(self, pin, peer, name=""):
        """A new token for a correct PIN, else None plus why."""
        tries, until = self._fails.get(peer, (0, 0))
        if time.monotonic() < until:
            return None, f"Too many wrong PINs. Try again in {int(until - time.monotonic()) + 1} s."
        if str(pin).strip() != self.pin:
            tries += 1
            locked = time.monotonic() + LOCKOUT if tries >= MAX_TRIES else 0
            self._fails[peer] = (0 if locked else tries, locked)
            return None, "Wrong PIN."
        self._fails.pop(peer, None)
        self.pin = _new_pin(self.pin)       # used up: someone who saw it can't pair later
        token = os.urandom(16).hex()
        now = int(time.time())
        self._browsers[_digest(token)] = {"name": str(name).strip()[:64], "paired": now, "seen": now}
        self._save()
        return token, None

    def check(self, token):
        """The browser's id if ``token`` is paired (and it counts as seen now), else None."""
        browser = _digest(token) if isinstance(token, str) else None
        if browser not in self._browsers:
            return None
        self.seen(browser)
        return browser

    def seen(self, browser):
        """Note that ``browser`` is (or was until just now) connected."""
        if browser in self._browsers:
            self._browsers[browser]["seen"] = int(time.time())
            self._save()

    def forget(self, browser):
        """Unpair one browser: its token stops working."""
        if self._browsers.pop(browser, None) is not None:
            self._save()

    def browsers(self):
        """The paired browsers, last seen first: [{"id", "name", "paired", "seen"}]
        (times in epoch seconds; None for a pairing from before they were kept)."""
        return sorted(({"id": k, **v} for k, v in self._browsers.items()),
                      key=lambda b: b["seen"] or 0, reverse=True)

    def reset(self):
        self.pin = _new_pin(self.pin)
        self._browsers.clear()
        self._fails.clear()
        self._save()

    def _save(self):
        settings = QSettings()
        settings.setValue(f"{_KEY}/pin", self.pin)
        settings.setValue(f"{_KEY}/browsers_json", json.dumps(self._browsers))


def _load(settings):
    """The saved browsers; a list of hashes saved by 1.x ("tokens") becomes unnamed ones."""
    try:
        saved = json.loads(settings.value(f"{_KEY}/browsers_json", "{}"))
    except (TypeError, ValueError):
        saved = {}
    browsers = {k: {"name": str(v.get("name", ""))[:64], "paired": v.get("paired"), "seen": v.get("seen")}
                for k, v in (saved.items() if isinstance(saved, dict) else ()) if isinstance(v, dict)}
    if settings.contains(f"{_KEY}/tokens"):
        try:
            old = json.loads(settings.value(f"{_KEY}/tokens"))
        except (TypeError, ValueError):
            old = []
        for digest in old if isinstance(old, list) else ():
            browsers.setdefault(str(digest), {"name": "", "paired": None, "seen": None})
        settings.remove(f"{_KEY}/tokens")
    return browsers


def _new_pin(old=None):
    while True:
        pin = f"{int.from_bytes(os.urandom(4), 'big') % 1_000_000:06d}"
        if pin != old:
            return pin


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()
