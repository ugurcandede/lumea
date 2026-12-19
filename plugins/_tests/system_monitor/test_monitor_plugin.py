"""The System monitor plugin against the real app (offscreen), with fake readers."""

import sys

import pytest

from plugins.system_monitor import Plugin, sensors

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_defaults(plugin):
    assert plugin.source is None
    assert plugin.measure == "average"
    assert plugin.refresh == 2
    assert plugin.limits == {"gpu": [40, 85], "average": [5, 60], "busiest": [30, 100]}
    assert plugin.colors == ["#00ff00", "#ffcc00", "#ff0000"]


def test_gpu_starts_the_lights(plugin, win, fake_gpu):
    fake_gpu.readings = [62.5]
    plugin.set_source("gpu")
    assert win.api.state()["live"] == "System: GPU temp"
    assert plugin.value == 62.5


def test_frames_ease_to_the_reading(plugin, win, fake_gpu):
    win.api.set_brightness(100)
    frames = []
    win.api.frame.connect(frames.append)
    try:
        plugin.set_refresh(0.5)
        fake_gpu.readings = [40.0, 85.0]
        plugin.set_source("gpu")
        plugin._frame()
        assert frames[-1] == "#00ff00"               # the first value is shown as is
        plugin._read()
        for _ in range(round(500 / 33)):
            plugin._frame()
        assert frames[-1] == "#ff0000"
        assert any(f not in ("#00ff00", "#ff0000") for f in frames)
    finally:
        win.api.frame.disconnect(frames.append)


def test_no_frame_before_a_value(plugin, win, fake_cpu):
    frames = []
    win.api.frame.connect(frames.append)
    try:
        plugin.set_source("cpu")                     # the first CPU value comes after a moment
        plugin._frame()
        assert frames == []
    finally:
        win.api.frame.disconnect(frames.append)


def test_cpu_average_and_busiest(plugin, fake_cpu):
    fake_cpu[:] = [[(0, 0, 0), (0, 0, 0)], [(50, 100, 0), (100, 100, 0)]]
    plugin.set_source("cpu")
    plugin._read()
    assert plugin.value == 25.0
    plugin.set_measure("busiest")
    fake_cpu.append([(100, 200, 0), (200, 200, 0)])   # core 0 at 0.5, core 1 idle
    plugin._read()
    assert plugin.value == 50.0


def test_no_gpu(plugin, win, monkeypatch):
    def no_gpu():
        raise sensors.SensorError("No graphics card reports its temperature.")
    monkeypatch.setattr(sensors, "GpuTemp", no_gpu)
    plugin.set_source("gpu")
    assert plugin.source is None
    assert win.api.state()["live"] is None
    assert "No graphics card reports its temperature." in win.api.state()["status"]


def test_gpu_lost_mid_run(plugin, win, fake_gpu):
    plugin.set_source("gpu")
    fake_gpu.error = sensors.SensorError("The graphics card stopped reporting its temperature.")
    plugin._read()
    assert plugin.source is None
    assert win.api.state()["live"] is None
    assert "stopped reporting" in win.api.state()["status"]
    assert fake_gpu.closed


def test_switching_source_closes_the_gpu(plugin, fake_gpu, fake_cpu):
    plugin.set_source("gpu")
    timer = plugin._read_timer
    plugin.set_source("cpu")
    assert fake_gpu.closed
    assert plugin.source == "cpu"
    assert plugin._read_timer is timer
    assert not timer.isActive() and plugin._first_read.isActive()   # it starts at the first CPU read


def test_the_app_ending_the_session_stops_it(plugin, win, fake_gpu, qapp):
    plugin.set_source("gpu")
    win.api.set_effect("rainbow")
    qapp.processEvents()
    win.api.set_effect(None)
    assert plugin.source is None
    assert not plugin._read_timer.isActive() and not plugin._frame_timer.isActive()
    assert fake_gpu.closed


def test_off_hands_back(plugin, win, fake_gpu):
    plugin.set_source("gpu")
    plugin.set_source(None)
    assert win.api.state()["live"] is None
    assert plugin.source is None


def test_bad_arguments_are_ignored(plugin):
    before = (plugin.source, plugin.measure, plugin.refresh, {k: list(v) for k, v in plugin.limits.items()},
              list(plugin.colors))
    plugin.set_source("x")
    plugin.set_measure("x")
    plugin.set_refresh(3)
    plugin.set_limit("mid", 50)
    plugin.set_limit("low", "50")
    plugin.set_color(3, "#ffffff")
    plugin.set_color(0, "nope")
    plugin.set_color(0, 5)
    assert (plugin.source, plugin.measure, plugin.refresh, plugin.limits, plugin.colors) == before


def test_set_limit_applies_to_the_running_source(plugin, fake_cpu):
    plugin.set_limit("low", 50)
    assert plugin.limits["gpu"] == [40, 85]          # no source: ignored
    plugin.set_measure("busiest")
    plugin.set_source("cpu")
    plugin.set_limit("low", 50)
    assert plugin.limits == {"gpu": [40, 85], "average": [5, 60], "busiest": [50, 100]}


def test_settings_persist(win, fake_gpu, fake_cpu, settings):
    p = Plugin(win.api)
    p.set_measure("busiest")
    p.set_refresh(0.5)
    p.set_color(1, "#123456")
    p.set_source("cpu")
    p.set_limit("high", 90)
    p.stop()
    q = Plugin(win.api)
    try:
        assert q.measure == "busiest" and q.refresh == 0.5
        assert q.colors[1] == "#123456"
        assert q.limits["busiest"] == [30, 90]
        assert q.source is None
    finally:
        q.stop()


def test_bad_settings_fall_back(win, fake_gpu, fake_cpu, settings):
    settings.setValue("plugin_system_monitor/limits_json", "{nope")
    settings.setValue("plugin_system_monitor/colors_json", '["#zzz"]')
    settings.setValue("plugin_system_monitor/refresh", 3)
    settings.setValue("plugin_system_monitor/measure", "x")
    p = Plugin(win.api)
    try:
        assert p.limits == {"gpu": [40, 85], "average": [5, 60], "busiest": [30, 100]}
        assert p.colors == ["#00ff00", "#ffcc00", "#ff0000"]
        assert p.refresh == 2 and p.measure == "average"
    finally:
        p.stop()


def test_bad_limit_pairs_fall_back_one_by_one(win, fake_gpu, fake_cpu, settings):
    settings.setValue("plugin_system_monitor/limits_json",
                      '{"gpu": [50, 52], "average": [10, 70], "busiest": "x"}')
    p = Plugin(win.api)
    try:
        assert p.limits == {"gpu": [40, 85], "average": [10, 70], "busiest": [30, 100]}
    finally:
        p.stop()


def test_not_on_other_systems(win, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="Windows only"):
        Plugin(win.api)


def test_stop_cleans_up(win, fake_gpu, fake_cpu, qapp):
    p = Plugin(win.api)
    p.set_source("gpu")
    p.stop()
    assert win.api.state()["live"] is None
    assert not p._read_timer.isActive() and not p._frame_timer.isActive()
    win.api.notify()
    qapp.processEvents()                             # no longer listening: nothing to call into


# ---- from the final review ----------------------------------------------------------------------

def _read_times(monkeypatch):
    """Patches cpu_times to note when each read happens (s since the patch)."""
    import time
    t0, times = time.monotonic(), []

    def cpu_times():
        times.append(time.monotonic() - t0)
        return [(0, 0, 0)]
    monkeypatch.setattr(sensors, "cpu_times", cpu_times)
    return times


def test_cpu_first_read_is_not_doubled_at_half_a_second(plugin, win, monkeypatch, qapp):
    from PySide6.QtTest import QTest
    monkeypatch.setattr(win.api, "live_frame", lambda rgb: None)   # timing only: no sends while waiting
    plugin.set_refresh(0.5)
    times = _read_times(monkeypatch)
    plugin.set_source("cpu")
    QTest.qWait(1150)
    reads = times[1:]                                # times[0]: the baseline sample at start
    assert len(reads) == 2
    assert all(b - a > 0.3 for a, b in zip(times, reads))


def test_a_quick_restart_drops_the_old_first_read(plugin, win, monkeypatch, qapp):
    from PySide6.QtTest import QTest
    monkeypatch.setattr(win.api, "live_frame", lambda rgb: None)   # timing only: no sends while waiting
    times = _read_times(monkeypatch)
    plugin.set_source("cpu")
    QTest.qWait(200)
    plugin.set_source(None)
    plugin.set_source("cpu")
    restart = times[-1]
    QTest.qWait(400)                                 # the first run's 500 ms shot would land here
    assert times[-1] == restart


def test_a_failed_start_leaves_another_driver_alone(plugin, win, monkeypatch):
    def no_gpu():
        raise sensors.SensorError("No graphics card reports its temperature.")
    monkeypatch.setattr(sensors, "GpuTemp", no_gpu)
    win.api.begin_live("Music: Pulse")
    plugin.set_source("gpu")
    assert win.api.state()["live"] == "Music: Pulse"


def test_non_text_settings_fall_back(win, fake_gpu, fake_cpu, settings):
    settings.setValue("plugin_system_monitor/limits_json", 5)
    settings.setValue("plugin_system_monitor/colors_json", 7)
    p = Plugin(win.api)
    try:
        assert p.limits == {"gpu": [40, 85], "average": [5, 60], "busiest": [30, 100]}
        assert p.colors == ["#00ff00", "#ffcc00", "#ff0000"]
    finally:
        p.stop()


def test_switching_measure_shows_the_new_measure_at_once(plugin, fake_cpu):
    fake_cpu[:] = [[(0, 0, 0), (0, 0, 0)], [(50, 100, 0), (100, 100, 0)]]   # cores at 0.5 and 0.0
    plugin.set_source("cpu")
    plugin._read()
    assert plugin.value == 25.0
    plugin.set_measure("busiest")
    assert plugin.value == 50.0


# ---- blend: smooth or zones ---------------------------------------------------------------------

def test_blend_defaults_to_smooth_and_is_saved(win, fake_gpu, fake_cpu, settings):
    p = Plugin(win.api)
    assert p.blend == "smooth"
    p.set_blend("zones")
    p.set_blend("x")                                 # ignored
    p.stop()
    q = Plugin(win.api)
    try:
        assert q.blend == "zones"
    finally:
        q.stop()


def test_a_bad_blend_setting_falls_back(win, fake_gpu, fake_cpu, settings):
    settings.setValue("plugin_system_monitor/blend", "x")
    p = Plugin(win.api)
    try:
        assert p.blend == "smooth"
    finally:
        p.stop()


@pytest.mark.parametrize("reading, colour", [(30.0, "#00ff00"), (40.0, "#ffcc00"), (84.0, "#ffcc00"),
                                             (90.0, "#ff0000")])
def test_zones_show_one_colour_per_zone(plugin, win, fake_gpu, reading, colour):
    win.api.set_brightness(100)
    frames = []
    win.api.frame.connect(frames.append)
    try:
        plugin.set_blend("zones")
        fake_gpu.readings = [reading]
        plugin.set_source("gpu")
        plugin._frame()
        assert frames[-1] == colour
    finally:
        win.api.frame.disconnect(frames.append)


def test_zones_change_the_moment_a_reading_crosses_a_limit(plugin, win, fake_gpu):
    win.api.set_brightness(100)
    frames = []
    win.api.frame.connect(frames.append)
    try:
        plugin.set_blend("zones")
        fake_gpu.readings = [30.0, 50.0]
        plugin.set_source("gpu")
        plugin._frame()
        plugin._read()
        plugin._frame()                              # the very next frame: no fade
        assert frames[-2:] == ["#00ff00", "#ffcc00"]
    finally:
        win.api.frame.disconnect(frames.append)


# ---- the remote control (state()["plugins"]["system_monitor"]) ------------------------------------------

def test_registers_for_the_remote(plugin, win):
    ui = win.api.state()["plugins"]["system_monitor"]["ui"]
    assert ui["label"] == "System" and ui["live"] is False and ui["settings"] == []
    assert [value for value, _ in ui["controls"][0]["options"]] == [None, "gpu", "cpu"]


def test_unregisters_on_stop(win, fake_gpu, fake_cpu):
    p = Plugin(win.api)
    p.stop()
    assert "system_monitor" not in win.api.state()["plugins"]


def test_ui_while_the_gpu_runs(plugin, win, fake_gpu):
    fake_gpu.readings = [62.4]
    assert win.api.call("system_monitor", "set_source", ["gpu"])
    ui = win.api.state()["plugins"]["system_monitor"]["ui"]
    assert ui["live"] is True and ui["uses_color"] is False
    assert ui["controls"][1] == {"type": "text", "label": "Reading", "value": "62 °C"}
    assert [c["label"] for c in ui["settings"]] == ["Refresh", "Limits", "Blend", "Colors"]
    limits = ui["settings"][1]
    assert (limits["min"], limits["max"], limits["value"], limits["unit"], limits["mark"]) == (20, 110, [40, 85],
                                                                                            " °C", 62.4)


def test_ui_cpu_adds_measure(plugin, fake_cpu):
    plugin.set_source("cpu")
    ui = plugin.state()["ui"]
    assert ui["controls"][1]["value"] == "…"                 # no reading yet
    assert ui["settings"][0]["label"] == "Measure"
    assert ui["settings"][2]["min"] == 0 and ui["settings"][2]["max"] == 100 and ui["settings"][2]["mark"] is None


def test_ui_controls_drive_the_plugin(plugin, win, fake_gpu):
    plugin.set_source("gpu")
    by_label = {c["label"]: c for c in plugin.state()["ui"]["settings"]}
    call = win.api.call
    assert call("system_monitor", by_label["Limits"]["command"], ["high", 95])
    assert call("system_monitor", by_label["Refresh"]["command"], [1])
    assert call("system_monitor", by_label["Blend"]["command"], ["zones"])
    assert call("system_monitor", by_label["Colors"]["command"], [2, "#abcdef"])
    assert plugin.limits["gpu"] == [40, 95] and plugin.refresh == 1 and plugin.blend == "zones"
    assert plugin.colors[2] == "#abcdef"


def test_a_reading_notifies(plugin, win, fake_gpu, monkeypatch):
    plugin.set_source("gpu")
    calls = []
    monkeypatch.setattr(win.api, "notify", lambda: calls.append(1))
    plugin._read()
    assert calls == [1]
