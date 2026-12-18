"""The System monitor row in the editor, under Effect: one line -- a button whose text
sums up the choices (source and reading, range, refresh) and a dot showing what the
lights get. The button opens a popover with the choices: the source, the CPU's
measure, Refresh, the range bar (Music's level bar: its two handles are the limits)
with the limits and the reading under it, Blend (smooth or zones) and the three
colours, each picked from the app's presets (or More…, the colour dialog). The
popover is a Qt.Popup window (a click outside closes it) holding the app's rounded
"panel" frame, as Music's dialog does; it sizes itself to its lines. The widgets
carry the app's object names (window, panel, chip, sectionLabel, value), so the
app's stylesheet styles them."""

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QColorDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QPushButton,
                               QVBoxLayout, QWidget)

from .levels import MEASURES, REFRESH_S, SPANS, range_key

_SOURCES = {None: ("Off", "System monitor off: the lights go back to the picked colour"),
            "gpu": ("GPU temp", "The graphics card's temperature, as Task Manager shows it"),
            "cpu": ("CPU usage", "How busy the processor is")}
_MEASURES = {"average": ("Average", "The mean of all cores: the number Task Manager shows"),
             "busiest": ("Busiest core", "The busiest single core: shows a game held back by one thread")}
_SHORT = {"average": "avg", "busiest": "busiest"}       # the measure in the summary
_BLENDS = {"smooth": ("Smooth", "The colour slides from cool to hot across the range"),
           "zones": ("Zones", "Cool below the range, middle inside it, hot above it: "
                              "it changes the moment the reading crosses a limit")}
_REFRESH_TIP = "How often it reads; with CPU usage also how long it averages: shorter is livelier, longer calmer"
_COLORS = (("Cool", "below the low limit"), ("Middle", "halfway"), ("Hot", "above the high limit"))


class Row(QWidget):
    def __init__(self, plugin):
        super().__init__()
        self._plugin = plugin

        # The row: the label, the summary button (opens the popover), the dot.
        self._summary = QPushButton()
        self._summary.setObjectName("chip")
        self._summary.setCursor(Qt.CursorShape.PointingHandCursor)
        self._summary.setToolTip("System monitor: click to choose what the lights follow, and how")
        self._summary.clicked.connect(self._open)
        self._preview = _Dot()
        self._preview.setToolTip("What the lights show right now")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(_label("System", "sectionLabel", 52))
        lay.addWidget(self._summary)
        lay.addStretch()
        lay.addWidget(self._preview)

        # The popover's lines.
        source = _line("Source")
        self._chips = {}
        for src, (text, tip) in _SOURCES.items():
            self._chips[src] = _chip(text, tip, lambda _c=False, s=src: plugin.set_source(s))
            source.addWidget(self._chips[src])
        source.addStretch()

        measure = _line("Measure")
        self._measure_chips = {}
        for m in MEASURES:
            text, tip = _MEASURES[m]
            self._measure_chips[m] = _chip(text, tip, lambda _c=False, m=m: plugin.set_measure(m))
            measure.addWidget(self._measure_chips[m])
        measure.addStretch()
        self._measure_row = QWidget()
        self._measure_row.setLayout(measure)

        refresh = _line("Refresh")
        self._refresh_chips = {}
        for s in REFRESH_S:
            self._refresh_chips[s] = _chip(f"{s:g} s", _REFRESH_TIP, lambda _c=False, s=s: plugin.set_refresh(s))
            refresh.addWidget(self._refresh_chips[s])
        refresh.addStretch()

        self._range = _RangeBar(plugin.set_limit)
        self._range.setToolTip("Drag the two handles to set the limits: below the low one the light is the cool "
                               "colour, above the high one the hot one; the mark is the reading")
        self._limit_values = {}
        limits = QHBoxLayout()
        limits.setContentsMargins(0, 0, 0, 0)
        limits.setSpacing(6)
        self._reading = _label("", "value")          # between Low and High
        for which, name in (("low", "Low"), ("high", "High")):
            if which == "high":
                limits.addStretch()
                limits.addWidget(self._reading)
                limits.addStretch()
            limits.addWidget(_label(name, "sectionLabel"))
            self._limit_values[which] = _label("", "value")
            limits.addWidget(self._limit_values[which])

        blend = _line("Blend")
        self._blend_chips = {}
        for b, (text, tip) in _BLENDS.items():
            self._blend_chips[b] = _chip(text, tip, lambda _c=False, b=b: plugin.set_blend(b))
            blend.addWidget(self._blend_chips[b])
        blend.addStretch()

        colors = _line("Colors")
        self._swatches = []
        for i, (name, where) in enumerate(_COLORS):
            chip = _chip(name, f"The colour {where}: click to pick it", lambda _c=False, i=i: self._toggle_palette(i))
            self._swatches.append(chip)
            colors.addWidget(chip)
        colors.addStretch()

        # Under Colors, while one is being picked: the app's presets as dots, and More….
        self._slot = None                    # the colour being picked (0 cool, 1 middle, 2 hot), or None
        self._preset_dots = []
        dots = QGridLayout()
        dots.setContentsMargins(0, 0, 0, 0)
        dots.setSpacing(6)
        for i in range(len(plugin.api.state()["presets"])):
            dot = QPushButton()
            dot.setFixedSize(18, 18)
            dot.setCursor(Qt.CursorShape.PointingHandCursor)
            dot.clicked.connect(lambda _c=False, d=dot: self._choose(d.property("color")))
            self._preset_dots.append(dot)
            dots.addWidget(dot, i // 6, i % 6)
        self._more = _chip("More…", "Any colour, in the colour picker", self._more_colors, checkable=False)
        palette = QHBoxLayout()
        palette.setContentsMargins(70, 0, 0, 0)      # under the chips: the title's 64 + 6
        palette.setSpacing(10)
        palette.addLayout(dots)
        palette.addWidget(self._more, 0, Qt.AlignmentFlag.AlignTop)
        palette.addStretch()
        self._palette_row = QWidget()
        self._palette_row.setLayout(palette)

        panel = QFrame()
        panel.setObjectName("panel")
        body = QVBoxLayout(panel)
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(8)
        body.addLayout(source)
        body.addWidget(self._measure_row)
        body.addLayout(refresh)
        body.addWidget(self._range)
        body.addLayout(limits)
        body.addLayout(blend)
        body.addLayout(colors)
        body.addWidget(self._palette_row)
        # A transparent popup window around the panel, so its rounded corners show.
        self._menu = QWidget(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                             | Qt.WindowType.NoDropShadowWindowHint)
        self._menu.setObjectName("window")
        self._menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self._menu)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)   # follows the Measure line
        outer.addWidget(panel)

        # Bound methods of widgets: Qt drops the connections when the row is deleted.
        plugin.api.frame.connect(self._preview.set_color)
        plugin.api.frame.connect(self._range.set_color)
        self.refresh()

    def refresh(self):
        p = self._plugin
        self._summary.setText(_summary(p))
        for source, chip in self._chips.items():
            chip.setChecked(source == p.source)
        self._measure_row.setVisible(p.source == "cpu")
        for m, chip in self._measure_chips.items():
            chip.setChecked(m == p.measure)
        for s, chip in self._refresh_chips.items():
            chip.setChecked(s == p.refresh)
        for b, chip in self._blend_chips.items():
            chip.setChecked(b == p.blend)
        unit = "°C" if (p.source or "gpu") == "gpu" else "%"
        reading = p.value is not None and p.source is not None
        self._reading.setText(f"{p.source.upper()} {p.value:.0f} {unit}" if reading else "")
        limits = p.limits_now()
        for label, value in zip(self._limit_values.values(), limits):
            label.setText(f"{value} {unit}")
        self._range.set_span(SPANS[range_key(p.source or "gpu", p.measure)])
        self._range.set_limits(limits)
        self._range.set_value(p.value)
        for i, (chip, color) in enumerate(zip(self._swatches, p.colors)):
            chip.setIcon(_swatch(color))
            chip.setChecked(i == self._slot)
        self._palette_row.setVisible(self._slot is not None)

    def show_level(self, level):
        """Per frame, from the plugin: the light's level as sent."""
        self._range.set_light(level)

    def _open(self):
        self._menu.move(self._summary.mapToGlobal(QPoint(0, self._summary.height() + 4)))
        self._menu.show()

    def _toggle_palette(self, index):
        """Show the presets for colour ``index``; the same chip again hides them."""
        self._slot = None if self._slot == index else index
        if self._slot is not None:           # the presets as they are now (they can be re-saved)
            for dot, hex_color in zip(self._preset_dots, self._plugin.api.state()["presets"]):
                dot.setProperty("color", hex_color)
                dot.setToolTip(hex_color)
                dot.setStyleSheet(f"QPushButton {{ background:{hex_color}; border:1px solid rgba(128,128,128,128);"
                                  " border-radius:9px; }"
                                  "QPushButton:hover { border:2px solid palette(text); }")
        self.refresh()

    def _choose(self, hex_color):
        index, self._slot = self._slot, None
        self._plugin.set_color(index, hex_color)     # refreshes the row: the presets go

    def _more_colors(self):
        index, self._slot = self._slot, None
        self.refresh()
        self._pick_color(index)

    def _pick_color(self, index):
        # Not exec(): a nested loop would stall the lights (one event loop, no
        # blocking). The lights follow the dialog as it changes; Cancel puts the
        # colour back. Parented to the row, so it outlives the popover and goes
        # when the plugin stops.
        plugin = self._plugin
        before = plugin.colors[index]
        dialog = QColorDialog(QColor(before), self)
        dialog.currentColorChanged.connect(lambda c: plugin.set_color(index, c.name()))
        dialog.rejected.connect(lambda: plugin.set_color(index, before))
        dialog.open()


def _summary(p):
    """The button's text: source and reading, range, refresh."""
    if p.source is None:
        return "Off ▾"
    name, unit = ("GPU", "°C") if p.source == "gpu" else (f"CPU {_SHORT[p.measure]}", "%")
    reading = f" {p.value:.0f} {unit}" if p.value is not None else ""
    low, high = p.limits_now()
    return f"{name}{reading} · {low}–{high} {unit} · {p.refresh:g} s ▾"


class _RangeBar(QWidget):
    """Music's level bar for a reading: the span of a source, faded up to a mark at
    the reading, lit from the low limit as far as the light goes towards the high
    one -- in the colour the devices got (api.frame) -- the parts outside the
    limits darkened, a handle at each limit. A press takes the nearer handle and
    dragging moves it (``on_limit(which, value)``)."""

    HANDLE = 8

    def __init__(self, on_limit):
        super().__init__()
        self.setFixedHeight(20)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self._on_limit = on_limit
        self._dragging = None              # "low" / "high" while a handle is held
        self._span = (0, 100)
        self._limits = (0, 100)
        self._value = None                 # the reading, or None
        self._mark = 0.0                   # its place on the bar, eased frame by frame
        self._lit = 0.0                    # the light's level between the limits, as sent
        self._color = None                 # the last frame the devices got

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def set_span(self, span):
        self._span = tuple(span)
        self.update()

    def set_limits(self, limits):
        self._limits = tuple(limits)
        self.update()

    def set_value(self, value):
        self._value = value
        if value is None:
            self._mark = self._lit = 0.0
        self.update()

    def set_light(self, level):
        """Per frame: the light's level as sent, and a step of the mark towards the
        reading. The mark is eased like a meter's needle; the lit part is the light
        itself, so it keeps time with the lights."""
        self._lit = level
        if self._value is not None:
            self._mark = _ease(self._mark, self._at(self._value))
        self.update()

    def _at(self, value):
        """A value's place along the bar, 0..1."""
        lo, hi = self._span
        return min(1.0, max(0.0, (value - lo) / (hi - lo)))

    def mousePressEvent(self, event):
        x = event.position().x() / self.width()
        low, high = (self._at(v) for v in self._limits)
        self._dragging = "low" if abs(x - low) < abs(x - high) else "high"
        self._drag_to(event)

    def mouseMoveEvent(self, event):
        if self._dragging is not None:
            self._drag_to(event)

    def mouseReleaseEvent(self, _event):
        self._dragging = None

    def _drag_to(self, event):
        lo, hi = self._span
        x = min(1.0, max(0.0, event.position().x() / self.width()))
        self._on_limit(self._dragging, round(lo + x * (hi - lo)))

    def paintEvent(self, _event):
        p = QPainter(self)
        w = self.width()
        colour = self.palette().highlight().color()
        text = self.palette().text().color()
        track = QColor(colour)
        track.setAlpha(90)
        cut = QColor(text)
        cut.setAlpha(60)
        heard = QColor(colour)
        heard.setAlpha(160)
        track.setAlpha(35)
        low, high = (self._at(v) for v in self._limits)
        p.fillRect(QRectF(0, 3, w, 14), track)
        if self._value is not None:
            p.fillRect(QRectF(0, 3, self._mark * w, 14), heard)
            if self._color is not None:
                p.fillRect(QRectF(low * w, 3, self._lit * (high - low) * w, 14), self._color)
        p.fillRect(QRectF(0, 3, low * w, 14), cut)
        p.fillRect(QRectF(high * w, 3, (1 - high) * w, 14), cut)
        if self._value is not None:
            p.fillRect(QRectF(self._mark * w - 2, 1, 4, 18), text)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(text, 2))
        p.setBrush(self.palette().window())
        half = self.HANDLE / 2
        for x in (low, high):
            cx = min(w - half - 1, max(half + 1, x * w))      # whole at the ends
            p.drawRoundedRect(QRectF(cx - half, 1, self.HANDLE, 18), half, half)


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


_RISE, _FALL = 0.5, 0.1                    # of the way to a new place, per frame (~33 ms), as Music's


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


def _chip(text, tip, on_click, checkable=True):
    chip = QPushButton(text)
    chip.setObjectName("chip")
    chip.setCheckable(checkable)
    chip.setCursor(Qt.CursorShape.PointingHandCursor)
    chip.setToolTip(tip)
    chip.clicked.connect(on_click)
    return chip


def _line(title):
    """A popover line: its title, then whatever is added."""
    line = QHBoxLayout()
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(6)
    line.addWidget(_label(title, "sectionLabel", 64))
    return line


def _label(text, name, width=None):
    label = QLabel(text)
    label.setObjectName(name)
    if width is not None:
        label.setFixedWidth(width)
    return label
