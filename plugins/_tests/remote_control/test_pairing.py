"""Pairing: the PIN, its lockout, the paired browsers."""

import importlib
import json

pairing_mod = importlib.import_module("plugins.remote-control.pairing")

KEY = "plugin_remote-control"


def test_right_pin_pairs_once(pairing):
    pin = pairing.pin
    token, why = pairing.pair(pin, "10.0.0.5", "Chrome on Android")
    assert token and why is None
    assert pairing.pin != pin, "a PIN pairs one browser, then a new one is drawn"
    assert pairing.pair(pin, "10.0.0.6")[0] is None


def test_wrong_pins_lock_the_sender_out(pairing):
    wrong = "000000" if pairing.pin != "000000" else "111111"
    for _ in range(pairing_mod.MAX_TRIES - 1):
        assert pairing.pair(wrong, "10.0.0.5") == (None, "Wrong PIN.")
    assert pairing.pair(wrong, "10.0.0.5") == (None, "Wrong PIN.")
    token, why = pairing.pair(pairing.pin, "10.0.0.5")
    assert token is None and why.startswith("Too many wrong PINs")
    assert pairing.pair(pairing.pin, "10.0.0.6")[0], "another sender isn't locked out"


def test_a_right_pin_clears_the_tries(pairing):
    wrong = "000000" if pairing.pin != "000000" else "111111"
    for _ in range(pairing_mod.MAX_TRIES - 1):
        pairing.pair(wrong, "10.0.0.5")
    assert pairing.pair(pairing.pin, "10.0.0.5")[0]
    assert pairing.pair(wrong, "10.0.0.5") == (None, "Wrong PIN.")    # counting from 0 again


def test_check_knows_paired_tokens_only(pairing):
    token, _ = pairing.pair(pairing.pin, "p", "Safari on iPhone")
    browser = pairing.check(token)
    assert browser and pairing.check("not-a-token") is None and pairing.check(None) is None
    [b] = pairing.browsers()
    assert b["id"] == browser and b["name"] == "Safari on iPhone" and b["seen"] >= b["paired"]
    assert token not in json.dumps(pairing.browsers()), "only the token's hash is kept"


def test_forget_one_browser(pairing):
    a, _ = pairing.pair(pairing.pin, "p", "A")
    b, _ = pairing.pair(pairing.pin, "p", "B")
    pairing.forget(pairing.check(a))
    assert pairing.check(a) is None and pairing.check(b)


def test_reset_forgets_all_and_draws_a_new_pin(pairing):
    token, _ = pairing.pair(pairing.pin, "p")
    pin = pairing.pin
    pairing.reset()
    assert pairing.check(token) is None and pairing.browsers() == [] and pairing.pin != pin


def test_kept_across_starts(pairing):
    token, _ = pairing.pair(pairing.pin, "p", "Edge on Windows")
    again = pairing_mod.Pairing()
    assert again.pin == pairing.pin and again.check(token)
    assert again.browsers()[0]["name"] == "Edge on Windows"


def test_names_are_capped(pairing):
    pairing.pair(pairing.pin, "p", "x" * 500)
    assert len(pairing.browsers()[0]["name"]) == 64


def test_tokens_from_1x_become_unnamed_browsers(settings):
    settings.setValue(f"{KEY}/tokens", json.dumps([pairing_mod._digest("old")]))
    pairing = pairing_mod.Pairing()
    assert pairing.check("old")
    [b] = pairing.browsers()
    assert b["name"] == "" and b["paired"] is None
    assert not settings.contains(f"{KEY}/tokens")


def test_a_damaged_save_is_ignored(settings):
    settings.setValue(f"{KEY}/browsers_json", "{not json")
    assert pairing_mod.Pairing().browsers() == []
