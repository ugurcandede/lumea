"""The Music row in the editor, under Effect: Off plus one chip per mode and a
preview dot, then, while a mode runs, two parts. Listens to: Auto, the spectrum
and, under each part of it, the Low / Mid / High slider. Reacts: the level bar
(a VU meter in Meter) whose two handles set the limits, Gain's -/+ buttons,
Spread (the engine's dynamics) and Meter's three colours (in Meter). The widgets carry the same object names
as the app's own rows (chip, sectionLabel, value, brightness), so the app's
stylesheet styles them."""

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QColorDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QSlider, QVBoxLayout, QWidget)

from .engine import _GAIN_RANGE, AUTO_TICKS, BANDS, BAR_COUNTS, GAIN_STEP, MODES, gradient

_MODE_TIPS = {
    None: "Music off: the lights go back to the picked colour",
    "pulse": "Your picked colour, brighter when the music is louder",
    "spectrum": "Bass red, mids green, treble blue: the colour shows which part of the music leads",
    "beat": "A new preset colour on every kick drum: it flashes, then settles until the next beat",
    "flow": "A slow rainbow that speeds up and brightens with the music: calm background light "
            "rather than the beat",
    "meter": "Like a VU meter: the quiet, middle and peak colour (under Colors) with the loudness",
}

_TIPS = {
    "low": "How much the bass, 20-250 Hz, drives the light (red in Spectrum)",
    "mid": "How much the mids, 250 Hz-2 kHz, drive the light: vocals and most instruments (green in Spectrum)",
    "high": "How much the treble, 2-8 kHz, drives the light: hi-hats and cymbals (blue in Spectrum)",
}


class Row(QWidget):
    def __init__(self, plugin):
        super().__init__()
        self._plugin = plugin

        # One line, like Effect: "Music", Off plus the modes in a strip that
        # scrolls sideways (like the app's Editing chips: six don't fit the
        # panel's width), then the preview dot.
        strip = QHBoxLayout()
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(6)
        self._chips = {}
        for mode in (None,) + MODES:
            chip = QPushButton("Off" if mode is None else mode.capitalize())
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(_MODE_TIPS[mode])
            chip.clicked.connect(lambda _c=False, m=mode: plugin.set_mode(m))
            self._chips[mode] = chip
            strip.addWidget(chip)
        strip.addStretch()
        self._chip_strip = _ChipStrip(strip)
        self._title = _label("Music", "sectionLabel", 48)
        chips = QHBoxLayout()
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        chips.addWidget(self._title)
        chips.addWidget(self._chip_strip, 1)

        # The sound: Auto, the spectrum, and under each part of it the slider for
        # how much that band drives the light.
        self._auto = QPushButton("Auto")
        self._auto.setObjectName("chip")
        self._auto.setCursor(Qt.CursorShape.PointingHandCursor)
        self._auto.setToolTip(f"Listens for {AUTO_TICKS // 30} s and sets Spread and Low / Mid / High "
                              "for this music (Gain and the limits stay)")
        self._auto.clicked.connect(plugin.start_auto)
        self._auto.ensurePolished()            # the stylesheet's padding counts in the width
        self._auto.setText("Listening…")
        self._auto.setFixedWidth(self._auto.sizeHint().width())   # the header doesn't shift
        sound_head = QHBoxLayout()
        sound_head.setContentsMargins(0, 0, 0, 0)
        self._listens = _heading("Listens to")
        sound_head.addWidget(self._listens)
        sound_head.addStretch()
        sound_head.addWidget(self._auto)
        self._spectrum = _Spectrum()
        self._spectrum.setToolTip("Where the sound is right now, low to high; the slider under each part sets "
                                  "how much it drives the light")
        self._faders = []
        faders = QHBoxLayout()
        faders.setContentsMargins(0, 0, 0, 0)
        faders.setSpacing(8)
        for band, count in zip(BANDS, BAR_COUNTS):
            slider, readout = _slider(Qt.Orientation.Horizontal)
            slider.setToolTip(_TIPS[band])
            slider.valueChanged.connect(lambda v, b=band: plugin.set_band(b, v))
            head = QHBoxLayout()
            head.setContentsMargins(0, 0, 0, 0)
            head.addWidget(_label(band.capitalize(), "sectionLabel"))
            head.addStretch()
            head.addWidget(readout)
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            col.addLayout(head)
            col.addWidget(slider)
            faders.addLayout(col, count)       # as wide as its part of the spectrum
            self._faders.append((slider, readout))
        self._bands_row = QWidget()
        self._bands_row.setLayout(faders)

        # The light: the level bar, whose two handles are the limits, then Gain,
        # Spread and (in Meter) the colours.
        self._light = _LightBar(plugin.set_limit)
        self._light.setToolTip("The mark: how loud it is now against the last few seconds, after Gain and Spread "
                               "(Gain moves it, Spread swings it wider). Drag the two handles to set the limits: "
                               "with the mark left of the low one the light is dark, right of the high one full; "
                               "the bright part between them is what the light gets. "
                               "In Meter, a VU meter in its colours under it")
        self._limit_values = {}
        limits = QHBoxLayout()
        limits.setContentsMargins(0, 0, 0, 0)
        limits.setSpacing(6)
        for which, name in (("low", "Low limit"), ("high", "High limit")):
            if which == "high":
                limits.addStretch()
            limits.addWidget(_label(name, "sectionLabel"))
            self._limit_values[which] = _label("", "value")
            limits.addWidget(self._limit_values[which])
        self._limits_row = QWidget()
        self._limits_row.setLayout(limits)

        # Gain: -/+ buttons, GAIN_STEP a click (held, they repeat), _GAIN_RANGE percent.
        self._gain_down = _step_button("−", "Less gain: the music down before the limits, so less gets past them (to /1.2 at -20%)",
                                       lambda: plugin.set_gain(plugin.gain - GAIN_STEP))
        self._gain_up = _step_button("+", "More gain: the music up before the limits, so more gets past them (to x1.2 at +20%)",
                                     lambda: plugin.set_gain(plugin.gain + GAIN_STEP))
        self._gain_value = _label("", "value", 44)
        self._gain_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gain = QHBoxLayout()
        gain.setContentsMargins(0, 0, 0, 0)
        gain.setSpacing(6)
        gain.addWidget(_label("Gain", "sectionLabel", 64))
        gain.addWidget(self._gain_down)
        gain.addWidget(self._gain_value)
        gain.addWidget(self._gain_up)
        gain.addStretch()
        self._gain_row = QWidget()
        self._gain_row.setLayout(gain)

        self._dynamics, self._dynamics_value = _slider(Qt.Orientation.Horizontal)
        self._dynamics.setRange(0, 100)
        self._dynamics.setToolTip("Spreads the music's ups and downs before the limits: loud moments reach full "
                                  "and quiet ones dark more often. In Spectrum it pulls the colours apart. 0: as heard")
        self._dynamics.valueChanged.connect(plugin.set_dynamics)
        self._dynamics_label = _label("Spread", "sectionLabel", 64)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(10)
        line.addWidget(self._dynamics_label)
        line.addWidget(self._dynamics, 1)
        line.addWidget(self._dynamics_value)
        self._dynamics_hint = _label("", "hint")   # what it does, in this mode (refresh)
        self._dynamics_hint.setWordWrap(True)
        self._dynamics_hint.setContentsMargins(74, 0, 0, 0)   # under the slider: the label's 64 + 10
        dynamics = QVBoxLayout()
        dynamics.setContentsMargins(0, 0, 0, 0)
        dynamics.setSpacing(2)
        dynamics.addLayout(line)
        dynamics.addWidget(self._dynamics_hint)
        self._dynamics_row = QWidget()
        self._dynamics_row.setLayout(dynamics)

        # Meter: a chip per colour, quiet to peak; a click opens the colour dialog.
        meter = QHBoxLayout()
        meter.setContentsMargins(0, 0, 0, 0)
        meter.setSpacing(6)
        meter.addWidget(_label("Colors", "sectionLabel", 64))
        self._swatches = []
        for i, name in enumerate(("Quiet", "Middle", "Peak")):
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(f"Meter's colour when the music is {name.lower()}")
            chip.clicked.connect(lambda _c=False, i=i: self._pick_meter_color(i))
            self._swatches.append(chip)
            meter.addWidget(chip)
        meter.addStretch()
        self._meter_row = QWidget()
        self._meter_row.setLayout(meter)

        # Under the chips, while a mode runs: the sound, then the light.
        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        body.addLayout(sound_head)
        body.addWidget(self._spectrum)
        body.addWidget(self._bands_row)
        body.addSpacing(8)
        self._reacts = _heading("Reacts")
        body.addWidget(self._reacts)
        self._preview = _Dot()
        self._preview.setToolTip("What the lights show right now")
        dot = QVBoxLayout()
        dot.setContentsMargins(0, 2, 0, 0)     # level with the bar's marked strip
        dot.addWidget(self._preview)
        dot.addStretch()
        light = QHBoxLayout()
        light.setContentsMargins(0, 0, 0, 0)
        light.setSpacing(10)
        light.addWidget(self._light, 1)
        light.addLayout(dot)
        body.addLayout(light)
        body.addWidget(self._limits_row)
        body.addWidget(self._gain_row)
        body.addWidget(self._dynamics_row)
        body.addWidget(self._meter_row)
        self._body = QWidget()
        self._body.setLayout(body)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addLayout(chips)
        lay.addWidget(self._body)
        # A bound method of this widget: Qt drops the connection when the row is deleted.
        plugin.api.frame.connect(self._show_frame)
        self.refresh()

    def refresh(self):
        p = self._plugin
        running = p.mode is not None
        for mode, chip in self._chips.items():
            chip.setChecked(mode == p.mode)
        if running:
            self._chip_strip.ensureWidgetVisible(self._chips[p.mode], 0)   # should it sit past the edge
        self._body.setVisible(running)
        self._meter_row.setVisible(p.mode == "meter")
        self._light.set_meter(p.meter_colors if p.mode == "meter" else None)
        for chip, color in zip(self._swatches, p.meter_colors):
            chip.setIcon(_swatch(color))
        self._auto.setEnabled(not p.auto_running)
        self._auto.setText("Listening…" if p.auto_running else "Auto")
        lo, hi = _GAIN_RANGE
        self._gain_value.setText(f"{p.gain:+d}%")
        self._gain_down.setEnabled(p.gain > lo)
        self._gain_up.setEnabled(p.gain < hi)
        for label, value in zip(self._limit_values.values(), p.limits):
            label.setText(f"{value}%")
        self._light.set_limits(p.limits)
        _set(self._dynamics, self._dynamics_value, p.dynamics)
        self._dynamics_hint.setText("Pulls the colours apart: the leading band shows" if p.mode == "spectrum"
                                    else "Louder moments brighter, quieter ones darker")
        for (slider, readout), value in zip(self._faders, p.bands):
            _set(slider, readout, value)
        self._spectrum.set_weights(p.bands)

    def _pick_meter_color(self, index):
        # Not exec(): a nested loop would stall the lights (one event loop, no
        # blocking). The lights follow the dialog as it changes; Cancel puts the
        # colour back. Parented to the row, so it goes when the plugin stops.
        plugin = self._plugin
        before = plugin.meter_colors[index]
        dialog = QColorDialog(QColor(before), self)
        dialog.currentColorChanged.connect(lambda c: plugin.set_meter_color(index, c.name()))
        dialog.rejected.connect(lambda: plugin.set_meter_color(index, before))
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def show_levels(self, bars, shown, mark, light):
        """The live views, per tick: the spectrum's bars, and the level bar: the
        music's mark (engine.shaped), the light between the limits (engine.light)
        and, in Meter, the light as shown (Meter's place)."""
        if self._spectrum.isVisible():
            self._spectrum.set_bars(bars)
        if self._light.isVisible():
            self._light.set_light(shown, mark, light)

    def _show_frame(self, color):
        self._preview.set_color(color)


class _ChipStrip(QScrollArea):
    """A row of chips that scrolls sideways instead of being squeezed: the app's
    own _ChipStrip (ui.py, which a plugin can't import), with its object name so
    the stylesheet treats it the same. No scrollbar; the wheel scrolls it."""

    def __init__(self, layout):
        super().__init__()
        self.setObjectName("chipStrip")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        inner = QWidget()
        inner.setLayout(layout)
        self.setWidget(inner)

    def sizeHint(self):
        # As tall as the chips, no wider than the layout offers.
        return QSize(0, self.widget().sizeHint().height())

    minimumSizeHint = sizeHint

    def eventFilter(self, obj, event):
        if obj is self.widget() and event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self.updateGeometry()
        return super().eventFilter(obj, event)

    def wheelEvent(self, event):
        delta = event.angleDelta()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (delta.x() or delta.y()) // 2)
        event.accept()


class _Spectrum(QWidget):
    """Bars low to high in three groups, Low / Mid / High (engine.BAR_COUNTS), each
    as wide as the band slider under it: the same gap and the same share of the
    width as the sliders' layout. What the slider lets through (the bar times its
    weight, relative to the strongest band, as the engine weighs them) is lit, the
    rest faded, and a line marks the slider's level. In the palette's highlight
    colour so it follows the theme."""

    GAP = 8                                # the sliders' spacing

    def __init__(self):
        super().__init__()
        self.setFixedHeight(46)
        self._bars = [0.0] * sum(BAR_COUNTS)
        self._weights = [1.0] * len(BAR_COUNTS)

    def set_weights(self, bands):
        top = max(bands)
        self._weights = [b / top for b in bands]
        self.update()

    def line_y(self, weight):
        return min(self.height() - 1, round(self.height() * (1 - weight)))

    def set_bars(self, bars):
        self._bars = list(bars)
        self.update()

    def groups(self):
        """Each group's (left, right) x."""
        unit = (self.width() - self.GAP * (len(BAR_COUNTS) - 1)) / sum(BAR_COUNTS)
        out, x = [], 0.0
        for count in BAR_COUNTS:
            out.append((x, x + count * unit))
            x += count * unit + self.GAP
        return out

    def paintEvent(self, _event):
        p = QPainter(self)
        h = self.height()
        colour = self.palette().highlight().color()
        dim = QColor(colour)
        dim.setAlpha(40)
        heard = QColor(colour)
        heard.setAlpha(100)
        text = self.palette().text().color()
        bars = iter(self._bars)
        for (x0, x1), count, weight in zip(self.groups(), BAR_COUNTS, self._weights):
            step = (x1 - x0 + 2) / count   # 2 px between bars, none past the group's ends
            for i in range(count):
                v = next(bars)
                x = x0 + i * step
                p.fillRect(QRectF(x, 0, step - 2, h), dim)             # the empty track
                p.fillRect(QRectF(x, h * (1 - v), step - 2, h * v), heard)
                p.fillRect(QRectF(x, h * (1 - v * weight), step - 2, h * v * weight), colour)
            p.fillRect(QRectF(x0, self.line_y(weight), x1 - x0, 1), text)   # the slider's level


class _LightBar(QWidget):
    """Where the music stands against the limits: a mark at the rank after Gain and
    Spread (engine.shaped), the parts outside the limits darkened and a handle at
    each limit -- left of the low one the light is dark, right of the high one
    full. A press takes the nearer handle and dragging moves it
    (``on_limit(which, percent)``). In Meter, a VU meter under it: segments in
    Meter's colours lit up to the light, and a peak mark that holds a moment then
    falls."""

    SEGMENTS = 20                          # Meter's segments
    HOLD = 30                              # ticks Meter's peak mark holds (~1 s)
    FALL = 0.02                            # then falls this much per tick
    HANDLE = 8                             # a limit handle's width
    STRIP = 20                             # the marked strip's height, handles included
    WITH_METER = 36                        # ... with Meter's VU meter under it

    def __init__(self, on_limit):
        super().__init__()
        self.setFixedHeight(self.STRIP)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self._on_limit = on_limit
        self._dragging = None              # "low" / "high" while a handle is held
        self._shown = self._mark = self._lit = self._peak = 0.0
        self._held = 0
        self._limits = (0, 100)
        self._meter = None                 # Meter's segment colours, or None outside Meter

    def mousePressEvent(self, event):
        x = event.position().x() / self.width() * 100
        low, high = self._limits
        self._dragging = "low" if abs(x - low) < abs(x - high) else "high"
        self._drag_to(event)

    def mouseMoveEvent(self, event):
        if self._dragging is not None:
            self._drag_to(event)

    def mouseReleaseEvent(self, _event):
        self._dragging = None

    def _drag_to(self, event):
        x = min(1.0, max(0.0, event.position().x() / self.width()))
        self._on_limit(self._dragging, round(x * 100))

    def set_limits(self, limits):
        self._limits = tuple(limits)
        self.update()

    def set_meter(self, colors):
        """Add a VU meter in these three colours under the strip; None: none."""
        if colors is None:
            self._meter = None
        else:
            stops = [QColor(c).getRgb()[:3] for c in colors]
            self._meter = [QColor(*gradient((i + 0.5) / self.SEGMENTS, stops)) for i in range(self.SEGMENTS)]
        self.setFixedHeight(self.STRIP if colors is None else self.WITH_METER)
        self.update()

    def set_light(self, shown, mark, light):
        # The mark (the music) is eased like a meter's needle, so it doesn't tire
        # the eye. The lit part and Meter's VU meter are the light itself, as sent:
        # they keep time with the lights.
        self._shown, self._lit, self._mark = shown, light, _ease(self._mark, mark)
        if shown >= self._peak:
            self._peak, self._held = shown, 0
        elif self._held < self.HOLD:
            self._held += 1
        else:
            self._peak = max(shown, self._peak - self.FALL)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        w = self.width()
        colour = self.palette().highlight().color()
        text = self.palette().text().color()
        track = QColor(colour)
        track.setAlpha(35)
        cut = QColor(text)
        cut.setAlpha(60)
        # The strip (3-17): faded up to the mark (the music heard), lit from the
        # low limit as far as the light goes towards the high one, the cut ends
        # darkened, a thick line at the mark, the limits' handles.
        low, high = self._limits[0] / 100, self._limits[1] / 100
        mark = self._mark
        heard = QColor(colour)
        heard.setAlpha(90)
        p.fillRect(QRectF(0, 3, w, 14), track)
        p.fillRect(QRectF(0, 3, mark * w, 14), heard)
        p.fillRect(QRectF(low * w, 3, self._lit * (high - low) * w, 14), text)
        p.fillRect(QRectF(0, 3, low * w, 14), cut)
        p.fillRect(QRectF(high * w, 3, (1 - high) * w, 14), cut)
        p.fillRect(QRectF(mark * w - 2, 1, 4, 18), text)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(text, 2))
        p.setBrush(self.palette().window())
        half = self.HANDLE / 2
        for x in (low, high):
            cx = min(w - half - 1, max(half + 1, x * w))      # whole at the ends
            p.drawRoundedRect(QRectF(cx - half, 1, self.HANDLE, 18), half, half)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self._meter is None:
            return
        # Meter's VU meter (26-34).
        n = self.SEGMENTS
        step = w / n
        lit = round(self._shown * n)
        for i, segment in enumerate(self._meter):
            c = QColor(segment)
            if i >= lit:
                c.setAlpha(45)             # unlit: a faint segment of its colour
            p.fillRect(QRectF(i * step + 1, 26, step - 2, 8), c)
        if self._peak > 0:
            i = min(n - 1, int(self._peak * n))
            p.fillRect(QRectF(i * step + 1, 23, step - 2, 2), self._meter[i])


class _Dot(QLabel):
    """Filled circle showing the colour being sent, ringed so black still reads."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(16, 16)
        self._color = None

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event):
        if self._color is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(self._color)
        p.setPen(QPen(QColor(128, 128, 128, 128), 1))
        p.drawEllipse(QRectF(0.5, 0.5, 15, 15))


_RISE, _FALL = 0.5, 0.1                    # of the way to a new value, per tick (~33 ms)


def _ease(now, target):
    """A step from ``now`` towards ``target``: quick up, slow down (~0.3 s)."""
    return now + (target - now) * (_RISE if target > now else _FALL)


def _swatch(color):
    """A filled circle in ``color``, ringed so black still reads, as a chip's icon."""
    pix = QPixmap(14, 14)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(QPen(QColor(128, 128, 128, 128), 1))
    p.drawEllipse(QRectF(0.5, 0.5, 13, 13))
    p.end()
    return QIcon(pix)


def _step_button(text, tip, step):
    """A small -/+ chip that steps on a click and keeps stepping while held."""
    button = QPushButton(text)
    button.setObjectName("chip")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(tip)
    button.setAutoRepeat(True)
    button.setAutoRepeatDelay(400)
    button.setAutoRepeatInterval(80)
    button.clicked.connect(step)
    return button


def _heading(text):
    """A part's heading, LISTENS TO / REACTS: smaller capitals in the section label's colour."""
    label = _label(text.upper(), "sectionLabel")
    label.setStyleSheet("font-size: 11px; font-weight: 600;")
    return label


def _label(text, name, width=None):
    label = QLabel(text)
    label.setObjectName(name)
    if width is not None:
        label.setFixedWidth(width)
    return label


def _slider(orientation):
    """A 1-100 slider in the app's style, with its readout label."""
    slider = QSlider(orientation)
    slider.setObjectName("brightness")
    slider.setRange(1, 100)
    slider.setCursor(Qt.CursorShape.PointingHandCursor)
    readout = _label("", "value", 34)
    readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return slider, readout


def _set(slider, readout, value):
    slider.blockSignals(True)              # a remote change must not echo back as a command
    slider.setValue(value)
    slider.blockSignals(False)
    readout.setText(f"{value}%")
