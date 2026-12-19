"""__init__.py: the Plugin's commands, settings, Auto, ticks and how it ends."""

import json
import sys

import numpy as np
import pytest

import signals
from conftest import chunks
from plugins.music import capture, engine


def start(plugin, mode="pulse"):
    plugin.set_mode(mode)
    assert plugin.mode == mode


# ---- state and settings ----------------------------------------------------------------------------

def test_defaults(plugin):
    s = plugin.state()
    assert s["modes"] == list(engine.MODES)
    assert s["mode"] is None and s["auto"] is False
    assert s["gain"] == engine.DEFAULT_GAIN == 0
    assert s["dynamics"] == engine.DEFAULT_DYNAMICS
    assert s["bands"] == {"low": 100, "mid": 100, "high": 100}
    assert s["meter_colors"] == ["#00ff00", "#ffcc00", "#ff0000"]
    assert s["limits"] == {"low": engine.DEFAULT_LIMITS[0], "high": engine.DEFAULT_LIMITS[1]}


@pytest.mark.parametrize("value, ok", [(-20, True), (20, True), (5, True), (-15, True), (-21, False), (21, False),
                                       (3, False), (-7, False), ("5", False), (5.0, False)])
def test_set_gain_checks_its_argument(plugin, value, ok):
    plugin.set_gain(value)
    assert (plugin.gain == value and type(plugin.gain) is int) is ok


@pytest.mark.parametrize("value, ok", [(0, True), (100, True), (-1, False), (101, False), (None, False)])
def test_set_dynamics_checks_its_argument(plugin, value, ok):
    plugin.set_dynamics(value)
    assert (plugin.dynamics == value) is ok


@pytest.mark.parametrize("band, value, ok", [("low", 1, True), ("high", 100, True), ("bass", 50, False),
                                             ("mid", 0, False), ("mid", 101, False)])
def test_set_band_checks_its_arguments(plugin, band, value, ok):
    plugin.set_band(band, value)
    changed = band in engine.BANDS and plugin.bands[engine.BANDS.index(band)] == value
    assert changed is ok


@pytest.mark.parametrize("index, color, ok", [(0, "#123456", True), (2, "blue", True), (3, "#123456", False),
                                              (-1, "#123456", False), (1, "nonsense", False), (1, 5, False)])
def test_set_meter_color_checks_its_arguments(plugin, index, color, ok):
    before = list(plugin.meter_colors)
    plugin.set_meter_color(index, color)
    assert (plugin.meter_colors != before) is ok
    assert all(c.startswith("#") and len(c) == 7 for c in plugin.meter_colors)


def test_settings_persist_and_reload(win, fake_capture, settings):
    from plugins.music import Plugin
    p = Plugin(win.api)
    p.set_gain(15)
    p.set_dynamics(34)
    p.set_band("mid", 56)
    p.set_meter_color(1, "#abcdef")
    p.stop()
    q = Plugin(win.api)
    assert (q.gain, q.dynamics, q.bands, q.meter_colors[1]) == (15, 34, [100, 56, 100], "#abcdef")
    q.stop()


def test_old_settings_are_not_reused(win, fake_capture, settings):
    """1.0's keys meant a fixed level and band cuts: they'd read wrongly now."""
    from plugins.music import Plugin
    settings.setValue("plugin_music/sensitivity", 12)
    settings.setValue("plugin_music/bands_json", json.dumps([30, 80, 100]))
    p = Plugin(win.api)
    assert p.gain == engine.DEFAULT_GAIN and p.bands == [100, 100, 100]
    p.stop()


def test_a_change_reaches_the_running_engine(plugin):
    start(plugin)
    plugin.set_gain(-10)
    plugin.set_dynamics(90)
    plugin.set_band("low", 20)
    plugin.set_meter_color(0, "#0000ff")
    e = plugin._engine
    assert (e.gain, e.dynamics, e.bands, e.meter_colors[0]) == (-10, 90, [20, 100, 100], (0, 0, 255))


def test_one_notify_per_change(plugin, win):
    calls = []
    win.api.notify = lambda: calls.append(1)
    plugin.set_dynamics(10)
    plugin.set_meter_color(0, "#000000")
    assert len(calls) == 2


def test_ui_off_shows_only_the_modes(plugin):
    ui = plugin.state()["ui"]
    assert ui["label"] == "Music" and ui["live"] is False and ui["settings"] == []
    assert [value for value, _ in ui["controls"][0]["options"]] == [None, *engine.MODES]


def test_ui_settings_follow_the_mode(plugin, fake_capture):
    start(plugin, "meter")
    ui = plugin.state()["ui"]
    assert ui["live"] is True and ui["uses_color"] is False and ui["controls"][0]["value"] == "meter"
    assert [c["label"] for c in ui["settings"]] == ["Auto", "Low", "Mid", "High", "Limits", "Gain", "Spread",
                                                    "Colors"]
    start(plugin, "pulse")
    ui = plugin.state()["ui"]
    assert ui["uses_color"] is True and "Colors" not in [c["label"] for c in ui["settings"]]


def test_ui_controls_drive_the_plugin(plugin, win, fake_capture):
    """What the remote sends for each control (plugins/README.md) reaches the plugin."""
    start(plugin, "meter")
    ui = plugin.state()["ui"]
    by_label = {c["label"]: c for c in ui["settings"]}
    call = win.api.call

    def send(c, *value):
        assert call("music", c["command"], [*c.get("args", []), *value])

    send(by_label["Mid"], 33)
    send(by_label["Limits"], "high", 70)
    send(by_label["Gain"], by_label["Gain"]["value"] + by_label["Gain"]["step"])
    send(by_label["Colors"], 1, "#123456")
    send(ui["controls"][0], "flow")
    assert plugin.bands[1] == 33 and plugin.limits[1] == 70 and plugin.gain == engine.GAIN_STEP
    assert plugin.meter_colors[1] == "#123456" and plugin.mode == "flow"
    send(plugin.state()["ui"]["settings"][0])         # Auto
    assert plugin.auto_running and plugin.state()["ui"]["settings"][0]["disabled"] is True


# ---- modes -------------------------------------------------------------------------------------------

def test_set_mode_starts_the_lights(plugin, win, fake_capture):
    start(plugin, "spectrum")
    assert win.api.state()["live"] == "Music: Spectrum"
    assert plugin._timer.isActive()
    assert plugin._engine is not None and plugin._capture is fake_capture


def test_switching_modes_keeps_the_capture(plugin, fake_capture):
    start(plugin, "pulse")
    eng = plugin._engine
    start(plugin, "meter")
    assert plugin._engine is eng and not fake_capture.closed


def test_off_stops_and_hands_back(plugin, win, fake_capture):
    start(plugin)
    plugin.set_mode(None)
    assert plugin.mode is None and not plugin._timer.isActive()
    assert fake_capture.closed and plugin._capture is None
    assert win.api.state()["live"] is None


def test_off_when_already_off_is_harmless(plugin):
    plugin.set_mode(None)
    assert plugin.mode is None


def test_unknown_mode_is_ignored(plugin):
    plugin.set_mode("disco")
    assert plugin.mode is None and plugin._capture is None


def test_no_audio_device(plugin, win, monkeypatch):
    def fail():
        raise capture.CaptureError("No audio output to listen to.")
    monkeypatch.setattr(capture, "open_capture", fail)
    plugin.set_mode("pulse")
    assert plugin.mode is None
    assert win.api.state()["status"] == "No audio output to listen to."


def test_the_app_ending_the_session_stops_music(plugin, win, qapp):
    start(plugin)
    win.api.begin_live("Something else")             # an effect, another plugin, power off ...
    for _ in range(5):
        qapp.processEvents()                          # `changed` is coalesced
    assert plugin.mode is None and plugin._capture is None


def test_stop_cleans_up(plugin, win):
    start(plugin)
    plugin.stop()
    assert plugin.mode is None and "music" not in win.api.state()["plugins"]


# ---- ticks ---------------------------------------------------------------------------------------------

def test_a_tick_sends_a_frame(plugin, win, fake_capture):
    frames = []
    win.api.frame.connect(frames.append)
    start(plugin)
    fake_capture.feed(chunks(signals.song(3)))
    for _ in range(80):
        plugin._tick()
    assert frames and any(f != "#000000" for f in frames)


@pytest.mark.parametrize("error, status", [
    (capture.PermissionDenied("Allow Lumea"), "Allow Lumea"),
    (capture.CaptureError("Music stopped: stream ended"), "Music stopped: stream ended"),
    (OSError("device gone"), "Music stopped: the audio device went away."),
])
def test_losing_the_audio_stops_music(plugin, win, fake_capture, monkeypatch, error, status):
    opened = []
    monkeypatch.setattr("plugins.music.QDesktopServices.openUrl", lambda url: opened.append(url))
    start(plugin)
    fake_capture.error = error
    plugin._tick()
    assert plugin.mode is None and win.api.state()["status"] == status
    assert bool(opened) is isinstance(error, capture.PermissionDenied), "only a permission opens Settings"


# ---- Auto --------------------------------------------------------------------------------------------

def run_auto(plugin, fake_capture, audio):
    plugin.start_auto()
    fake_capture.feed(chunks(audio))
    for _ in range(engine.AUTO_TICKS):
        plugin._tick()


def test_auto_needs_a_running_mode(plugin):
    plugin.start_auto()
    assert not plugin.auto_running


def test_auto_listens_then_sets(plugin, win, fake_capture, monkeypatch):
    heard = []
    real = engine.auto_settings

    def auto(history, mode, gain, limits):
        heard.append((len(history), mode))
        return real(history, mode, gain, limits) and (15, [40, 100, 70], 22)
    monkeypatch.setattr(engine, "auto_settings", auto)
    start(plugin, "spectrum")
    plugin.start_auto()
    assert plugin.state()["auto"] is True
    plugin.start_auto()                               # a second press while listening changes nothing
    run_auto(plugin, fake_capture, signals.song(9))
    assert heard == [(engine.AUTO_TICKS, "spectrum")]
    assert not plugin.auto_running
    assert (plugin.gain, plugin.bands, plugin.dynamics) == (15, [40, 100, 70], 22)


def test_auto_over_silence_changes_nothing(plugin, win, fake_capture):
    start(plugin)
    before = (plugin.gain, list(plugin.bands), plugin.dynamics)
    run_auto(plugin, fake_capture, np.zeros(48000 * 9))
    assert (plugin.gain, plugin.bands, plugin.dynamics) == before
    assert win.api.state()["status"] == "Auto needs music playing."


def test_a_change_by_hand_cancels_auto(plugin, fake_capture):
    start(plugin)
    plugin.start_auto()
    plugin.set_gain(10)
    assert not plugin.auto_running
    fake_capture.feed(chunks(signals.song(9)))
    for _ in range(engine.AUTO_TICKS):
        plugin._tick()
    assert plugin.gain == 10


def test_turning_music_off_drops_auto(plugin):
    start(plugin)
    plugin.start_auto()
    plugin.set_mode(None)
    assert not plugin.auto_running


def test_auto_applies_in_one_notify(plugin, win, fake_capture):
    start(plugin)
    plugin.start_auto()
    fake_capture.feed(chunks(signals.song(9)))
    for _ in range(engine.AUTO_TICKS - 1):
        plugin._tick()
    calls = []
    win.api.notify = lambda: calls.append(1)
    plugin._tick()
    assert len(calls) == 1 and not plugin.auto_running


# ---- the remote ------------------------------------------------------------------------------------

def test_the_remote_drives_every_command(plugin, win, fake_capture):
    call = win.api.call
    assert call("music", "set_mode", ["beat"]) and plugin.mode == "beat"
    assert call("music", "set_gain", [-15]) and plugin.gain == -15
    assert call("music", "set_dynamics", [44]) and plugin.dynamics == 44
    assert call("music", "set_band", ["high", 55]) and plugin.bands[2] == 55
    assert call("music", "set_meter_color", [2, "#010203"]) and plugin.meter_colors[2] == "#010203"
    assert call("music", "auto", []) and plugin.auto_running
    assert call("music", "set_mode", [None]) and plugin.mode is None
    assert not call("music", "no_such_command", [])
    music = win.api.state()["plugins"]["music"]
    assert music["dynamics"] == 44 and music["meter_colors"][2] == "#010203"


# ---- macOS: say why before the system prompt -----------------------------------------------------------

@pytest.mark.parametrize("accept", [True, False])
def test_macos_explains_once_before_asking(plugin, row, settings, monkeypatch, accept):
    from PySide6.QtWidgets import QDialog
    monkeypatch.setattr(sys, "platform", "darwin")
    plugin.set_mode("pulse")
    assert plugin.mode is None, "nothing starts before the explanation"
    dialog = [w for w in row.window().findChildren(QDialog) if w.isVisible()][-1]
    dialog.done(QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected)
    assert (plugin.mode == "pulse") is accept
    assert settings.value("plugin_music/explained", False, type=bool) is accept


def test_trace_logs_once_a_second(plugin, fake_capture, monkeypatch, caplog):
    import logging
    import plugins.music as music
    monkeypatch.setattr(music, "_TRACE", True)
    start(plugin)
    fake_capture.feed(chunks(signals.song(3)))
    with caplog.at_level(logging.INFO, logger=music.log.name):
        for _ in range(music._TRACE_TICKS * 2):
            plugin._tick()
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("trace")]
    assert len(lines) == 2 and "gain=+0%" in lines[0] and "limits=[10, 90]" in lines[0] and "rank" in lines[0]



# ---- limits ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("which, value, expected", [
    ("low", 30, [30, 90]), ("high", 60, [10, 60]), ("low", 0, [0, 90]), ("high", 100, [10, 100]),
    ("low", 95, [95, 100]), ("low", 100, [95, 100]), ("high", 8, [3, 8]), ("high", 0, [0, 5]),
    ("middle", 50, [10, 90]), ("low", -1, [10, 90]), ("high", 101, [10, 90]), ("low", "30", [10, 90]),
])
def test_set_limit_keeps_them_ordered(plugin, which, value, expected):
    plugin.set_limit(which, value)
    assert plugin.limits == expected
    assert plugin.limits[1] - plugin.limits[0] >= engine._LIMIT_GAP


def test_limits_persist_and_reach_the_engine(win, fake_capture, settings):
    from plugins.music import Plugin
    p = Plugin(win.api)
    p.set_mode("pulse")
    p.set_limit("low", 25)
    p.set_limit("high", 70)
    assert p._engine.limits == [25, 70]
    p.stop()
    q = Plugin(win.api)
    assert q.limits == [25, 70] and q.state()["limits"] == {"low": 25, "high": 70}
    q.stop()


def test_a_limit_change_cancels_auto(plugin):
    start(plugin)
    plugin.start_auto()
    plugin.set_limit("low", 20)
    assert not plugin.auto_running


def test_the_remote_sets_limits(plugin, win):
    assert win.api.call("music", "set_limit", ["high", 75]) and plugin.limits[1] == 75



def test_a_saved_gain_off_the_steps_snaps_to_them(win, fake_capture, settings):
    from plugins.music import Plugin
    settings.setValue("plugin_music/gain", 7)
    p = Plugin(win.api)
    assert p.gain == 5
    p.stop()


def test_ticks_feed_the_bar_the_shaped_music(plugin, fake_capture):
    import signals
    from conftest import chunks
    seen = []
    plugin.set_mode("pulse")
    plugin.editor_widget().show_levels = lambda bars, shown, mark, light: seen.append((shown, mark, light))
    fake_capture.feed(chunks(signals.song(2)))
    for _ in range(40):
        plugin._tick()
    e = plugin._engine
    assert seen and seen[-1] == (e.shown, e.shaped, e.light)
