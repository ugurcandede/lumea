"""System monitor: the lights follow the GPU temperature or the CPU usage, read from
Windows itself -- no monitoring app, no driver, no admin rights.

sensors.py reads, levels.py turns a reading into a colour, row.py is the row in the
editor. A reading comes every Refresh interval; between two, the colour eases from
one to the next. Frames go through api.begin_live / live_frame, the same path as
the app's effects and Music. It registers as "system_monitor", so the remote control
can show and drive it. Read plugins/README.md for the plugin contract.
"""

import json
import sys

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QColor

from . import levels, sensors
from .row import Row

FRAME_MS = 33               # ~30 colour frames/s, like Music
_SETTINGS = "plugin_system_monitor"
_LABELS = {"gpu": "System: GPU temp", "cpu": "System: CPU usage"}
_UNITS = {"gpu": "°C", "cpu": "%"}


class Plugin:
    def __init__(self, api):
        if sys.platform != "win32":
            raise RuntimeError("System monitor works on Windows only.")
        self.api = api
        self.limits = _load_limits()
        self.colors = _load_colors()
        s = QSettings()
        measure = s.value(f"{_SETTINGS}/measure", "average")
        self.measure = measure if measure in levels.MEASURES else "average"
        blend = s.value(f"{_SETTINGS}/blend", "smooth")
        self.blend = blend if blend in levels.BLENDS else "smooth"
        self.refresh = _load_refresh()
        self.source = None                   # None, "gpu" or "cpu"; never restored at start
        self.value = None                    # the last reading: °C or %
        self._gpu = None                     # sensors.GpuTemp while the GPU source runs
        self._cpu = None                     # the last cpu_times() sample while the CPU source runs
        self._usages = None                  # each core's usage at the last CPU read, for a measure change
        self._shown = None                   # the level the lights show now, 0..1
        self._from = self._to = 0.0          # easing: from one level to the next ...
        self._step = self._steps = 0         # ... over _steps frames
        self._row = None
        self._read_timer = QTimer()
        self._read_timer.timeout.connect(self._read)
        self._first_read = QTimer()          # the CPU's first value: usage needs a moment between two samples
        self._first_read.setSingleShot(True)
        self._first_read.setInterval(500)
        self._first_read.timeout.connect(self._read)
        self._frame_timer = QTimer()
        self._frame_timer.setInterval(FRAME_MS)
        self._frame_timer.setTimerType(Qt.TimerType.PreciseTimer)   # coarse timers run ~20 fps
        self._frame_timer.timeout.connect(self._frame)
        api.changed.connect(self._on_changed)
        api.register("system_monitor", self.state, {
            "set_source": self.set_source, "set_measure": self.set_measure, "set_blend": self.set_blend,
            "set_refresh": self.set_refresh, "set_limit": self.set_limit, "set_color": self.set_color})

    def stop(self):
        self.api.changed.disconnect(self._on_changed)
        self.set_source(None)
        self.api.unregister("system_monitor")

    def editor_widget(self):
        self._row = Row(self)
        return self._row

    def label(self):
        return _LABELS[self.source]

    def state(self):
        """state()["plugins"]["system_monitor"]: the choices, the reading and the
        remote's controls (see "Remote control" in plugins/README.md)."""
        return {"source": self.source, "value": self.value, "measure": self.measure, "blend": self.blend,
                "refresh": self.refresh, "limits": self.limits, "colors": list(self.colors), "ui": self._ui()}

    def _ui(self):
        controls = [{"type": "choice", "command": "set_source", "value": self.source,
                     "options": [[None, "Off"], ["gpu", "GPU temp"], ["cpu", "CPU usage"]]}]
        settings = []
        if self.source is not None:
            unit = _UNITS[self.source]
            controls.append({"type": "text", "label": "Reading",
                             "value": f"{self.value:.0f} {unit}" if self.value is not None else "…"})
            if self.source == "cpu":
                settings.append({"type": "choice", "label": "Measure", "command": "set_measure",
                                 "value": self.measure, "options": [["average", "Average"],
                                                                    ["busiest", "Busiest core"]]})
            low, high = self.limits_now()
            span_lo, span_hi = levels.SPANS[levels.range_key(self.source, self.measure)]
            settings += [
                {"type": "choice", "label": "Refresh", "command": "set_refresh", "value": self.refresh,
                 "options": [[s, f"{s:g} s"] for s in levels.REFRESH_S]},
                {"type": "interval", "label": "Limits", "command": "set_limit", "min": span_lo, "max": span_hi,
                 "value": [low, high], "gap": levels.LIMIT_GAP, "unit": f" {unit}", "mark": self.value},
                {"type": "choice", "label": "Blend", "command": "set_blend", "value": self.blend,
                 "options": [["smooth", "Smooth"], ["zones", "Zones"]]},
                {"type": "colors", "label": "Colors", "command": "set_color", "names": ["Cool", "Middle", "Hot"],
                 "values": list(self.colors)},
            ]
        return {"label": "System", "live": self.source is not None, "uses_color": False,
                "controls": controls, "settings": settings}

    def limits_now(self):
        """The running source's limits; with none, the GPU's."""
        return self.limits[levels.range_key(self.source or "gpu", self.measure)]

    # ---- commands (the row) ------------------------------------------------------

    def set_source(self, source):
        if source is not None and source not in levels.SOURCES:
            return
        if source == self.source:
            self._refresh()                  # re-check the chip: clicking a checked one unchecks it
            return
        was = self.source
        if was is not None:
            self._halt()
            if source is None:
                self.api.end_live()
        if source is not None:
            try:
                if source == "gpu":
                    self._gpu = sensors.GpuTemp()
                else:
                    self._cpu = sensors.cpu_times()
            except sensors.SensorError as e:
                if was is not None:          # ours ran until now; another driver's session stays
                    self.api.end_live()
                self.api.show_status(str(e))
                self._refresh()
                return
            self.source = source
            self.api.begin_live(self.label())
            self._frame_timer.start()
            if source == "gpu":
                self._read()                 # starts the read timer
            else:
                self._first_read.start()
        self._refresh()

    def set_measure(self, measure):
        if measure in levels.MEASURES:
            self.measure = measure
            QSettings().setValue(f"{_SETTINGS}/measure", measure)
            if self._usages is not None:     # the last CPU read, in the new measure
                self.value = levels.cpu_value(self._usages, measure)
            self._retarget()
            self._refresh()

    def set_blend(self, blend):
        """"smooth": the colour slides across the range; "zones": cool below it,
        middle inside, hot above, changing the moment a reading crosses a limit."""
        if blend in levels.BLENDS:
            self.blend = blend
            QSettings().setValue(f"{_SETTINGS}/blend", blend)
            self._refresh()

    def set_refresh(self, seconds):
        if type(seconds) in (int, float) and seconds in levels.REFRESH_S:
            self.refresh = seconds
            QSettings().setValue(f"{_SETTINGS}/refresh", seconds)
            if self._read_timer.isActive():
                self._read_timer.start(round(seconds * 1000))
            self._refresh()

    def set_limit(self, which, value):
        """The running source's ``"low"`` or ``"high"`` limit; the other one moves
        along if it has to (levels.move_limit)."""
        if self.source is None or which not in ("low", "high") or type(value) is not int:
            return
        key = levels.range_key(self.source, self.measure)
        self.limits[key] = list(levels.move_limit(self.limits[key], which, value, levels.SPANS[key]))
        QSettings().setValue(f"{_SETTINGS}/limits_json", json.dumps(self.limits))
        self._retarget()
        self._refresh()

    def set_color(self, index, color):
        """Colour ``index`` (0 cool, 1 middle, 2 hot) as "#rrggbb"."""
        if type(index) is int and 0 <= index < 3 and isinstance(color, str) and QColor(color).isValid():
            self.colors[index] = QColor(color).name()
            QSettings().setValue(f"{_SETTINGS}/colors_json", json.dumps(self.colors))
            self._refresh()

    # ---- running -------------------------------------------------------------------

    def _read(self):
        try:
            if self.source == "gpu":
                value = self._gpu.read()
            else:
                cur = sensors.cpu_times()
                self._usages = levels.core_usage(self._cpu, cur)
                value = levels.cpu_value(self._usages, self.measure)
                self._cpu = cur
        except sensors.SensorError as e:
            self._halt()
            self.api.end_live()
            self.api.show_status(str(e))
            self._refresh()
            return
        self.value = value
        if not self._read_timer.isActive():  # this run's first read
            self._read_timer.start(round(self.refresh * 1000))
        target = levels.level(value, *self.limits_now())
        if self._shown is None:              # a run's first value: shown as is
            self._shown = self._from = self._to = target
            self._step = self._steps = 0
        else:
            self._from, self._to = self._shown, target
            self._step, self._steps = 0, round(self.refresh * 1000 / FRAME_MS)
        self._refresh()

    def _retarget(self):
        """The limits or the measure changed: show the reading against them at once."""
        if self.value is not None:
            self._shown = self._from = self._to = levels.level(self.value, *self.limits_now())
            self._step = self._steps = 0

    def _frame(self):
        if self._shown is None:              # no reading yet
            return
        if self._step < self._steps:
            self._step += 1
            self._shown = self._from + (self._to - self._from) * self._step / self._steps
        stops = [QColor(c).getRgb()[:3] for c in self.colors]
        if self.blend == "zones":            # the latest reading's zone, not the eased level
            self.api.live_frame(stops[levels.zone(self.value, *self.limits_now())])
        else:
            self.api.live_frame(levels.gradient(self._shown, stops))
        if self._row is not None:
            self._row.show_level(self._shown)

    def _halt(self):
        """Stop reading; the lights are the app's business."""
        self.source = self.value = self._shown = None
        self._read_timer.stop()
        self._first_read.stop()
        self._frame_timer.stop()
        if self._gpu is not None:
            self._gpu.close()
            self._gpu = None
        self._cpu = self._usages = None

    def _refresh(self):
        self.api.notify()                    # state()["plugins"]["system_monitor"] moved
        if self._row is not None:
            self._row.refresh()

    def _on_changed(self):
        if self.source is not None and self.api.state()["live"] != self.label():
            # The app ended the session: an effect started, the power went off, ...
            self._halt()
            self._refresh()


def _load_limits():
    """The saved limits, each pair checked on its own; a bad one gets its default."""
    try:
        saved = json.loads(QSettings().value(f"{_SETTINGS}/limits_json", "{}"))
    except (TypeError, ValueError):     # not text: a hand-edited value
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    limits = {}
    for key, default in levels.DEFAULT_LIMITS.items():
        pair = saved.get(key)
        s_lo, s_hi = levels.SPANS[key]
        ok = (isinstance(pair, list) and len(pair) == 2 and all(type(v) is int for v in pair)
              and s_lo <= pair[0] and pair[1] <= s_hi and pair[1] - pair[0] >= levels.LIMIT_GAP)
        limits[key] = list(pair) if ok else list(default)
    return limits


def _load_colors():
    default = [QColor(*c).name() for c in levels.DEFAULT_COLORS]
    try:
        saved = json.loads(QSettings().value(f"{_SETTINGS}/colors_json", "[]"))
    except (TypeError, ValueError):     # not text: a hand-edited value
        return default
    ok = (isinstance(saved, list) and len(saved) == 3
          and all(isinstance(c, str) and QColor(c).isValid() for c in saved))
    return [QColor(c).name() for c in saved] if ok else default


def _load_refresh():
    try:
        seconds = float(QSettings().value(f"{_SETTINGS}/refresh", levels.DEFAULT_REFRESH))
    except (TypeError, ValueError):
        return levels.DEFAULT_REFRESH
    return next((s for s in levels.REFRESH_S if s == seconds), levels.DEFAULT_REFRESH)
