"""Music mode: the lights follow whatever the PC is playing -- Pulse, Spectrum,
Beat, Flow or Meter. Windows (WASAPI loopback) and macOS 13+ (ScreenCaptureKit).

capture.py listens, engine.py turns audio into a colour per tick, row.py is the
row in the editor. Frames go through api.begin_live / live_frame, the same path
as the app's effects. Read plugins/README.md for the plugin contract.
"""

import json
import logging
import os
import sys

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QVBoxLayout

from . import capture, engine
from .row import Row

log = logging.getLogger(__name__)
# LUMEA_MUSIC_TRACE=1: once a second, log what the engine sees and does (for tuning).
_TRACE = bool(os.environ.get("LUMEA_MUSIC_TRACE"))
_TRACE_TICKS = 30

INTERVAL_MS = 33            # ~30 colour frames/s; slower links get the newest frame
_SETTINGS = "plugin_music"
_PRIVACY_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
# Shown once on macOS before the system asks: the permission sounds like more than
# the plugin uses, so say what it is for and what it isn't.
_WHY = ("macOS lets apps hear system audio only through Screen & System Audio Recording. "
        "Lumea reads the audio — never the screen or the microphone.\n\n"
        "After allowing, relaunch Lumea.")


class Plugin:
    def __init__(self, api):
        self.api = api
        s = QSettings()
        # New keys since 1.1.0: the old ones (and the built-in mode's music_*) meant a
        # fixed level and band cuts, which read wrongly as a window width and weights.
        gain = s.value(f"{_SETTINGS}/gain", engine.DEFAULT_GAIN, type=int)
        self.gain = engine.GAIN_STEP * round(gain / engine.GAIN_STEP)   # onto the steps
        self.bands = json.loads(s.value(f"{_SETTINGS}/weights_json", json.dumps(engine.DEFAULT_BANDS)))
        self.dynamics = s.value(f"{_SETTINGS}/dynamics", engine.DEFAULT_DYNAMICS, type=int)
        self.limits = json.loads(s.value(f"{_SETTINGS}/limits_json", json.dumps(engine.DEFAULT_LIMITS)))
        default = [QColor(*c).name() for c in engine.DEFAULT_METER_COLORS]
        self.meter_colors = json.loads(s.value(f"{_SETTINGS}/meter_colors_json", json.dumps(default)))
        self.mode = None                     # None, or one of engine.MODES
        self._capture = None
        self._engine = None
        self._base = (255, 255, 255)         # the picker's colour and the presets, kept
        self._palette = []                   # from state() on `changed` (not read per tick)
        self._row = None
        self._auto = None                    # (Engine.band_db, Engine.colour_levels) per tick while Auto listens
        self._trace = []                     # the last second's ticks, with _TRACE
        self._timer = QTimer()
        self._timer.setInterval(INTERVAL_MS)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)   # coarse timers run ~20 fps
        self._timer.timeout.connect(self._tick)
        api.changed.connect(self._on_changed)
        self._on_changed()
        api.register("music", self.state, {"set_mode": self.set_mode, "set_gain": self.set_gain,
                                           "set_band": self.set_band, "set_dynamics": self.set_dynamics,
                                           "set_limit": self.set_limit, "set_meter_color": self.set_meter_color,
                                           "auto": self.start_auto})

    def stop(self):
        self.api.changed.disconnect(self._on_changed)
        self.set_mode(None)
        self.api.unregister("music")

    def editor_widget(self):
        self._row = Row(self)
        return self._row

    def state(self):
        return {"modes": list(engine.MODES), "mode": self.mode, "gain": self.gain,
                "bands": dict(zip(engine.BANDS, self.bands)), "dynamics": self.dynamics,
                "limits": dict(zip(("low", "high"), self.limits)),
                "meter_colors": list(self.meter_colors), "auto": self.auto_running, "ui": self._ui()}

    def _ui(self):
        """The remote's controls for Music (see "Remote control" in plugins/README.md)."""
        controls = [{"type": "choice", "command": "set_mode", "value": self.mode,
                     "options": [[None, "Off"]] + [[m, m.capitalize()] for m in engine.MODES]}]
        settings = []
        if self.mode is not None:
            lo, hi = engine._GAIN_RANGE
            # In the desktop row's order: what it listens to, then how the light reacts.
            settings = [{"type": "button", "label": "Listening…" if self.auto_running else "Auto",
                         "command": "auto", "disabled": self.auto_running,
                         "hint": "Listens for a while and sets the limits for this track"}]
            settings += [{"type": "range", "label": band.capitalize(), "command": "set_band", "args": [band],
                          "min": 1, "max": 100, "value": value, "unit": "%"}
                         for band, value in zip(engine.BANDS, self.bands)]
            settings += [
                {"type": "interval", "label": "Limits", "command": "set_limit", "min": 0, "max": 100,
                 "value": list(self.limits), "gap": engine._LIMIT_GAP, "unit": "%"},
                {"type": "stepper", "label": "Gain", "command": "set_gain", "min": lo, "max": hi,
                 "step": engine.GAIN_STEP, "value": self.gain, "unit": "%", "signed": True},
                {"type": "range", "label": "Spread", "command": "set_dynamics", "min": 0, "max": 100,
                 "value": self.dynamics, "unit": "%"},
            ]
            if self.mode == "meter":
                settings.append({"type": "colors", "label": "Colors", "command": "set_meter_color",
                                 "names": ["Quiet", "Middle", "Peak"], "values": list(self.meter_colors)})
        return {"label": "Music", "live": self.mode is not None, "uses_color": self.mode == "pulse",
                "controls": controls, "settings": settings}

    @property
    def auto_running(self):
        return self._auto is not None

    # ---- commands (the row, and the remote through api.call) ----------------

    def set_mode(self, mode):
        if mode is None:
            if self.mode is not None:
                self._halt()
                self.api.end_live()
            self._refresh()                  # re-check Off: clicking a checked chip unchecks it
            return
        if mode not in engine.MODES:
            return
        if self._capture is None:
            if sys.platform == "darwin" and not QSettings().value(f"{_SETTINGS}/explained", False, type=bool):
                self._explain(mode)          # says why first; Continue comes back here
                return
            try:
                self._capture = capture.open_capture()
            except capture.CaptureError as e:
                self.api.show_status(str(e))
                self._refresh()              # drop the clicked chip's check
                return
            self._engine = engine.Engine(self._capture.rate, self.gain, self.bands, self.dynamics,
                                         self.limits)
            self._engine.meter_colors = [QColor(h).getRgb()[:3] for h in self.meter_colors]
        self.mode = mode
        self._timer.start()
        self.api.begin_live(self._label(), f"{self._label()}. Bluetooth strips may lag behind the music.")
        self._refresh()

    def set_gain(self, value):
        """Gain in percent: engine._GAIN_RANGE, in steps of engine.GAIN_STEP."""
        lo, hi = engine._GAIN_RANGE
        if type(value) is int and lo <= value <= hi and value % engine.GAIN_STEP == 0:
            self._set(value, self.bands, self.dynamics)

    def set_band(self, band, value):
        if band in engine.BANDS and isinstance(value, int) and 1 <= value <= 100:
            bands = list(self.bands)
            bands[engine.BANDS.index(band)] = value
            self._set(self.gain, bands, self.dynamics)

    def set_dynamics(self, value):
        if isinstance(value, int) and 0 <= value <= 100:
            self._set(self.gain, self.bands, value)

    def set_limit(self, which, value):
        """The ``"low"`` or ``"high"`` limit (0-100). The other one moves along if it
        has to, so high stays at least engine._LIMIT_GAP above low."""
        if which not in ("low", "high") or not isinstance(value, int) or not 0 <= value <= 100:
            return
        gap = engine._LIMIT_GAP
        low, high = self.limits
        if which == "low":
            low = min(value, 100 - gap)
            high = max(high, low + gap)
        else:
            high = max(value, gap)
            low = min(low, high - gap)
        self._auto = None                    # a change by hand (or the remote) wins over Auto
        self.limits = [low, high]
        if self._engine is not None:
            self._engine.limits = list(self.limits)
        QSettings().setValue(f"{_SETTINGS}/limits_json", json.dumps(self.limits))
        self._refresh()

    def set_meter_color(self, index, color):
        """Meter's colour ``index`` (0 quiet, 1 middle, 2 peak) as "#rrggbb"."""
        if isinstance(index, int) and 0 <= index < 3 and isinstance(color, str) and QColor(color).isValid():
            self.meter_colors[index] = QColor(color).name()
            if self._engine is not None:
                self._engine.meter_colors[index] = QColor(color).getRgb()[:3]
            QSettings().setValue(f"{_SETTINGS}/meter_colors_json", json.dumps(self.meter_colors))
            self._refresh()

    def _set(self, gain, bands, dynamics):
        self._auto = None                    # a change by hand (or the remote) wins over Auto
        self.gain, self.bands, self.dynamics = gain, list(bands), dynamics
        if self._engine is not None:
            e = self._engine
            e.gain, e.bands, e.dynamics = gain, list(bands), dynamics
        s = QSettings()
        s.setValue(f"{_SETTINGS}/gain", gain)
        s.setValue(f"{_SETTINGS}/weights_json", json.dumps(self.bands))
        s.setValue(f"{_SETTINGS}/dynamics", dynamics)
        self._refresh()

    def start_auto(self):
        """Listen for engine.AUTO_TICKS while the lights run, then set the bands and
        Dynamics for the running mode from what was heard (see engine.auto_settings);
        Gain and the limits stay as they are."""
        if self.mode is not None and self._auto is None:
            self._auto = []
            self._refresh()

    def _explain(self, mode):
        """macOS, once: _WHY, before the system's own prompt. Allow starts ``mode``.
        A frameless panel like the app's own window rather than a QMessageBox, whose
        native frame and system icon clash with it; it reuses the app's object names
        because a plugin can't add to the stylesheet."""
        box = QDialog(self._row.window(), Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        box.setObjectName("window")          # transparent, so the panel's rounded corners show
        box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        panel = QFrame()
        panel.setObjectName("panel")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        outer.addWidget(panel)

        title = QLabel("Allow system audio")
        title.setObjectName("appName")
        body = QLabel(_WHY)
        body.setObjectName("statusText")
        body.setWordWrap(True)
        body.setFixedWidth(280)              # a fixed width lets the wrapped text size its height
        later = QPushButton("Not now")
        later.setObjectName("ghost")
        later.clicked.connect(box.reject)
        allow = QPushButton("Allow")
        allow.setObjectName("primary")
        allow.setDefault(True)
        allow.clicked.connect(box.accept)
        for btn in (later, allow):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # macOS draws a focused QSS button blank

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(later)
        buttons.addWidget(allow)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(body)
        lay.addSpacing(6)
        lay.addLayout(buttons)

        def done(result):
            if result == QDialog.DialogCode.Accepted:
                QSettings().setValue(f"{_SETTINGS}/explained", True)
                self.set_mode(mode)
            else:
                self._refresh()              # drop the clicked chip's check

        box.finished.connect(done)
        box.open()

    # ---- running ---------------------------------------------------------------

    def _label(self):
        return f"Music: {self.mode.capitalize()}"

    def _halt(self):
        """Stop ticking and listening; the lights are the app's business."""
        self.mode = None
        self._auto = None                    # a half-heard Auto changes nothing
        self._timer.stop()
        if self._capture is not None:
            self._capture.close()
            self._capture = self._engine = None

    def _refresh(self):
        self.api.notify()                    # state()["plugins"]["music"] moved
        if self._row is not None:
            self._row.refresh()

    def _on_changed(self):
        s = self.api.state()
        c = QColor(s["color"])
        self._base = (c.red(), c.green(), c.blue())
        self._palette = [QColor(h).getRgb()[:3] for h in s["presets"]]
        if self.mode is not None and s["live"] != self._label():
            # The app ended the session: an effect started, the power went off, ...
            self._halt()
            self._refresh()

    def _tick(self):
        try:
            samples = self._capture.read()
        except capture.PermissionDenied as e:
            log.error("%s", e)
            QDesktopServices.openUrl(QUrl(_PRIVACY_PANE))   # System Settings, at the right pane
            self._lost(str(e))
            return
        except capture.CaptureError as e:    # the backend says why (stream ended, no device)
            log.error("%s", e)
            self._lost(str(e))
            return
        except Exception:                    # the output device went away
            log.exception("audio capture failed")
            self._lost("Music stopped: the audio device went away.")
            return
        self.api.live_frame(self._engine.step(samples, self.mode, self._base, self._palette))
        e = self._engine
        if self._row is not None:
            self._row.show_levels(e.bars, e.shown, e.shaped, e.light)
        if _TRACE:
            self._trace.append((e.shown, e.rank, e.band_db, e.beat))
            if len(self._trace) >= _TRACE_TICKS:
                self._log_trace()
        if self._auto is not None:
            self._auto.append((self._engine.band_db, self._engine.colour_levels))
            if len(self._auto) >= engine.AUTO_TICKS:
                self._finish_auto()

    def _log_trace(self):
        e, ticks = self._engine, self._trace
        self._trace = []
        shown = [s for s, _, _, _ in ticks]
        ranks = [r for _, r, _, _ in ticks]
        heard = [db for _, _, db, _ in ticks if db is not None]
        dbs = "/".join(f"{sum(d[i] for d in heard) / len(heard):.0f}" for i in range(3)) if heard else "-"
        log.info("trace %s gain=%+d%% dyn=%d limits=%s bands=%s | rank min/avg/max %.2f/%.2f/%.2f | "
                 "light min/avg/max %.2f/%.2f/%.2f | band dB %s | heard %d/%d flat %.2f | beats %d",
                 self.mode, e.gain, e.dynamics, e.limits, e.bands, min(ranks), sum(ranks) / len(ranks),
                 max(ranks), min(shown), sum(shown) / len(shown), max(shown), dbs, len(heard), len(ticks),
                 e._flat or 0.0, sum(b for _, _, _, b in ticks))

    def _finish_auto(self):
        result = engine.auto_settings(self._auto, self.mode, self.gain, self.limits)
        self._auto = None
        if result is None:
            self.api.show_status("Auto needs music playing.")
            self._refresh()
            return
        self._set(*result)

    def _lost(self, why):
        self._halt()
        self.api.end_live()
        self.api.show_status(why)
        self._refresh()
