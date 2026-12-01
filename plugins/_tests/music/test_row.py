"""row.py: the Music row in the editor -- what shows in each mode and what each widget sends."""

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QColorDialog

from plugins.music import engine


def run(plugin, row, qapp, mode):
    plugin.set_mode(mode)
    row.refresh()
    qapp.processEvents()
    qapp.processEvents()                   # Meter's taller level bar lays out a second time


# ---- what shows when -----------------------------------------------------------------------------

def test_off_shows_only_the_chips(row, plugin):
    assert not row._body.isVisibleTo(row)
    assert row._chips[None].isChecked()


def test_off_then_a_chip_per_mode(row):
    assert list(row._chips) == [None, *engine.MODES]


def middle(row, w):
    return w.mapTo(row, w.rect().center()).y()


def test_title_and_chips_share_one_line_like_effect(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    assert abs(middle(row, row._chip_strip) - middle(row, row._title)) <= 3


@pytest.mark.parametrize("mode", ["pulse", "meter"])
def test_the_dot_sits_at_the_level_bars_right_end(row, plugin, qapp, mode):
    run(plugin, row, qapp, mode)
    bar, dot = row._light, row._preview
    assert dot.mapTo(row, dot.rect().topLeft()).x() >= bar.mapTo(row, bar.rect().topRight()).x()
    top = bar.mapTo(row, bar.rect().topLeft()).y()
    assert abs(middle(row, dot) - (top + 10)) <= 3, "level with the marked strip"


@pytest.mark.parametrize("mode", engine.MODES)
def test_each_mode_shows_its_controls(row, plugin, qapp, mode):
    run(plugin, row, qapp, mode)
    assert row._chips[mode].isChecked() and sum(c.isChecked() for c in row._chips.values()) == 1
    assert row._spectrum.isVisibleTo(row) and row._light.isVisibleTo(row), "one spectrum, one level bar"
    assert not hasattr(row, "_vu"), "no separate VU bar: the level bar is it in Meter"
    assert (row._light._meter is not None) == (mode == "meter")
    assert row._meter_row.isVisibleTo(row) == (mode == "meter")
    for w in (row._gain_row, row._limits_row, row._dynamics_row, row._bands_row):
        assert w.isVisibleTo(row) and w.isEnabled(), "Gain, the limits, Dynamics and the bands act in every mode"


def below(row, a, b):
    """a's top is under b's bottom, in the row."""
    return a.mapTo(row, a.rect().topLeft()).y() >= b.mapTo(row, b.rect().bottomLeft()).y()


def test_sound_then_light(row, plugin, qapp):
    """The sound (spectrum, the bands that read it, Auto) above the light (the level bar
    with its limits, Gain, Dynamics, Colors): what's heard, then what the light makes of it."""
    run(plugin, row, qapp, "meter")
    assert below(row, row._spectrum, row._auto) and below(row, row._bands_row, row._spectrum)
    assert below(row, row._light, row._bands_row) and below(row, row._limits_row, row._light)
    assert below(row, row._gain_row, row._limits_row) and below(row, row._dynamics_row, row._gain_row)
    assert below(row, row._meter_row, row._dynamics_row)
    assert not row._gain_row.isAncestorOf(row._auto), "Auto sets the bands and Dynamics, not Gain"
    assert (row._listens.text(), row._reacts.text()) == ("LISTENS TO", "REACTS")
    assert below(row, row._spectrum, row._listens) and below(row, row._light, row._reacts)


def test_each_band_slider_spans_its_part_of_the_spectrum(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    spectrum = row._spectrum
    groups = spectrum.groups()
    assert len(groups) == 3 and all(a[1] < b[0] for a, b in zip(groups, groups[1:])), "apart, with a gap"
    for (slider, _readout), (x0, x1) in zip(row._faders, groups):
        assert slider.orientation() == Qt.Orientation.Horizontal
        left = slider.mapTo(spectrum, slider.rect().topLeft()).x()
        assert abs(left - x0) <= 2 and abs(left + slider.width() - x1) <= 2


def test_the_checked_chip_is_scrolled_into_view(row, plugin, qapp):
    run(plugin, row, qapp, "meter")
    strip, chip = row._chip_strip, row._chips["meter"]
    x = chip.mapTo(strip.viewport(), chip.rect().topLeft()).x()
    assert 0 <= x and x + chip.width() <= strip.viewport().width()


def test_every_mode_chip_says_what_it_does(row):
    tips = [chip.toolTip() for chip in row._chips.values()]
    assert all(len(t) > 20 for t in tips), tips
    assert len(set(tips)) == len(tips), "each its own"


def test_no_chip_is_cut(row):
    for chip in row._chips.values():
        assert chip.width() >= chip.sizeHint().width(), chip.text()


def test_the_wheel_scrolls_the_chips(row, qapp):
    strip = row._chip_strip
    bar = strip.horizontalScrollBar()
    bar.setValue(0)
    event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -240), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    qapp.sendEvent(strip.viewport(), event)
    assert bar.maximum() == 0 or bar.value() > 0


# ---- what each widget sends ---------------------------------------------------------------------

def test_clicking_a_chip_picks_the_mode(row, plugin):
    row._chips["flow"].click()
    assert plugin.mode == "flow"
    row._chips["flow"].click()             # the lit chip again: stays, like Effect
    row.refresh()
    assert plugin.mode == "flow" and row._chips["flow"].isChecked()
    row._chips[None].click()
    assert plugin.mode is None


def test_sliders_send_their_values(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    row._dynamics.setValue(0)
    row._faders[1][0].setValue(64)
    assert (plugin.dynamics, plugin.bands[1]) == (0, 64)
    assert row._dynamics_value.text() == "0%"


def test_a_remote_change_shows_without_echo(row, plugin, win):
    sent = []
    plugin.set_dynamics = lambda v: sent.append(v)     # what the slider would call
    win.api.call("music", "set_dynamics", [17])
    row.refresh()
    assert row._dynamics.value() == 17 and sent == []


def test_auto_button_shows_listening(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    width = row._auto.width()
    row._auto.click()
    row.refresh()
    qapp.processEvents()
    assert plugin.auto_running and not row._auto.isEnabled() and row._auto.text() == "Listening…"
    assert row._auto.width() == width, "the slider beside it doesn't shift"


# ---- Meter's colours --------------------------------------------------------------------------------

def open_dialog(row, index):
    row._pick_meter_color(index)
    dialogs = [d for d in row.findChildren(QColorDialog) if d.isVisible()]
    assert len(dialogs) == 1, "one dialog, under the row (so it goes with it)"
    return dialogs[0]


def test_colour_dialog_previews_and_keeps(row, plugin, qapp):
    run(plugin, row, qapp, "meter")
    dialog = open_dialog(row, 0)
    dialog.setCurrentColor(QColor("#123456"))
    assert plugin.meter_colors[0] == "#123456", "the lights follow while choosing"
    dialog.accept()
    qapp.processEvents()
    assert plugin.meter_colors[0] == "#123456"


def test_colour_dialog_cancel_restores(row, plugin, qapp):
    run(plugin, row, qapp, "meter")
    dialog = open_dialog(row, 2)
    dialog.setCurrentColor(QColor("#123456"))
    dialog.reject()
    qapp.processEvents()
    assert plugin.meter_colors[2] == "#ff0000"


def test_swatches_show_the_colours(row, plugin, qapp):
    plugin.set_meter_color(1, "#0000ff")
    run(plugin, row, qapp, "meter")
    image = row._swatches[1].icon().pixmap(14, 14).toImage()
    assert QColor(image.pixel(7, 7)).name() == "#0000ff"


# ---- the live views ---------------------------------------------------------------------------------

def test_spectrum_view_takes_the_bars(row, plugin, qapp):
    run(plugin, row, qapp, "spectrum")
    bars = np.linspace(1, 0, sum(engine.BAR_COUNTS))
    row.show_levels(bars, 0.0, 0.0, 0.0)
    assert row._spectrum._bars == pytest.approx(list(bars))
    assert not row._spectrum.grab().isNull()


def test_in_meter_the_level_bar_holds_its_peak_then_falls(row, plugin, qapp):
    run(plugin, row, qapp, "meter")
    bar = row._light
    row.show_levels(np.zeros(22), 0.9, 0.0, 0.9)
    for _ in range(bar.HOLD):
        row.show_levels(np.zeros(22), 0.1, 0.0, 0.1)
    assert bar._peak == pytest.approx(0.9), "held for a moment"
    for _ in range(10):
        row.show_levels(np.zeros(22), 0.1, 0.0, 0.1)
    assert 0.1 < bar._peak < 0.9, "then falls"
    assert not bar.grab().isNull()


def test_in_meter_the_level_bar_uses_meter_colours(row, plugin, qapp):
    for i in range(3):
        plugin.set_meter_color(i, "#0000ff")
    run(plugin, row, qapp, "meter")
    assert {c.name() for c in row._light._meter} == {"#0000ff"}
    run(plugin, row, qapp, "pulse")
    assert row._light._meter is None


def test_ticks_feed_the_live_view(row, plugin, fake_capture, qapp):
    import signals
    from conftest import chunks
    run(plugin, row, qapp, "spectrum")
    fake_capture.feed(chunks(signals.song(3)))
    for _ in range(60):
        plugin._tick()
    assert max(row._spectrum._bars) > 0


def test_preview_dot_follows_the_frames(row, plugin, win, qapp):
    run(plugin, row, qapp, "pulse")
    win.api.frame.emit("#abcdef")
    assert row._preview._color.name() == "#abcdef"
    assert not row._preview.grab().isNull()


def test_views_skip_work_while_hidden(row, plugin, qapp):
    row.show_levels(np.ones(22), 0.7, 0.0, 0.7)                # Off: nothing shows
    assert row._light._shown == 0.0 and max(row._spectrum._bars) == 0


# ---- the light bar: the light's average and Dynamics' swing ----------------------------------------

@pytest.mark.parametrize("mode", engine.MODES)
def test_light_bar_shows_in_every_mode(row, plugin, qapp, mode):
    run(plugin, row, qapp, mode)
    assert row._light.isVisibleTo(row)


def test_light_bar_hidden_when_off(row):
    assert not row._light.isVisibleTo(row)


def test_outside_meter_the_level_bar_is_one_strip(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    one = row._light.height()
    assert one <= 22
    assert not row._light.grab().isNull()
    run(plugin, row, qapp, "meter")
    assert row._light.height() > one + 8, "the VU meter under it"


def test_ticks_feed_the_light_bar(row, plugin, fake_capture, qapp):
    import signals
    from conftest import chunks
    run(plugin, row, qapp, "pulse")
    fake_capture.feed(chunks(signals.song(3)))
    marks = []
    for _ in range(60):
        plugin._tick()
        marks.append(row._light._mark)
    assert max(marks) > 0


def settle(row, shown, mark, light=None):
    """The mark eases towards what it's shown: give it time to get there."""
    for _ in range(80):
        row.show_levels(np.zeros(22), shown, mark, shown if light is None else light)


def test_the_bar_rises_quickly_and_falls_slowly(row, plugin, qapp):
    """Easier on the eye than the light itself: a jump shows half way at once, a
    drop only a little at a time; it gets there in the end."""
    run(plugin, row, qapp, "pulse")
    bar = row._light
    row.show_levels(np.zeros(22), 1.0, 1.0, 1.0)
    assert 0.4 <= bar._mark <= 0.6
    settle(row, 1.0, 1.0)
    assert bar._mark == pytest.approx(1.0, abs=0.01)
    row.show_levels(np.zeros(22), 0.0, 0.0, 0.0)
    assert bar._mark >= 0.85
    settle(row, 0.0, 0.0)
    assert bar._mark == pytest.approx(0.0, abs=0.01)


def test_a_flickering_mark_shows_calmer(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    bar = row._light
    shown = []
    for i in range(120):
        row.show_levels(np.zeros(22), 0.5, 0.2 + 0.6 * (i % 2), 0.5)
        shown.append(bar._mark)
    late = shown[60:]
    assert max(late) - min(late) < 0.3, "a 0.6 flicker swings the bar less than half as far"


def test_in_meter_the_vu_is_the_light_at_once(row, plugin, qapp):
    """The VU meter is the light, so it keeps time with the lights: not eased."""
    run(plugin, row, qapp, "meter")
    bar = row._light
    row.show_levels(np.zeros(22), 0.0, 0.0, 0.0)
    row.show_levels(np.zeros(22), 1.0, 0.0, 1.0)
    assert bar._shown == 1.0 and bar._peak == pytest.approx(1.0)
    row.show_levels(np.zeros(22), 0.2, 0.0, 0.4)
    assert bar._shown == 0.2


# ---- the limits: two handles on the level bar --------------------------------------------------------

def mouse(bar, kind, x):
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    point = QPointF(x, bar.height() / 2)
    bar.event(QMouseEvent(kind, point, bar.mapToGlobal(point), Qt.MouseButton.LeftButton, button,
                          Qt.KeyboardModifier.NoModifier))


def drag(row, start, end):
    """Press at ``start`` % of the bar's width, move to ``end`` %, let go."""
    bar = row._light
    w = bar.width()
    mouse(bar, QEvent.Type.MouseButtonPress, start * w / 100)
    mouse(bar, QEvent.Type.MouseMove, end * w / 100)
    mouse(bar, QEvent.Type.MouseButtonRelease, end * w / 100)
    row.refresh()


def test_dragging_a_handle_sets_its_limit(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    drag(row, 10, 40)
    drag(row, 90, 60)
    assert plugin.limits == [40, 60]
    assert row._light._limits == (40, 60)
    assert row._limit_values["low"].text() == "40%" and row._limit_values["high"].text() == "60%"


def test_a_press_takes_the_nearer_handle(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    drag(row, 70, 80)                      # nearer 90 than 10
    drag(row, 30, 20)
    assert plugin.limits == [20, 80]


def test_a_handle_pushes_the_other_to_keep_the_gap(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    drag(row, 10, 40)
    drag(row, 90, 42)
    assert plugin.limits == [37, 42] and row._light._limits == (37, 42)


def test_dragging_past_the_ends_stops_there(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    drag(row, 10, -30)
    drag(row, 90, 130)
    assert plugin.limits == [0, 100]


def test_moving_after_letting_go_changes_nothing(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    drag(row, 10, 30)
    mouse(row._light, QEvent.Type.MouseMove, row._light.width() / 2)
    assert plugin.limits == [30, 90]


def test_the_bar_says_how_to_set_the_limits(row):
    assert "drag" in row._light.toolTip().lower()
    assert row._light.cursor().shape() == Qt.CursorShape.SizeHorCursor


def test_light_bar_marks_the_shaped_music(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    settle(row, 0.5, 0.73)
    assert row._light._mark == pytest.approx(0.73)
    assert not row._light.grab().isNull()



# ---- Gain: +/- buttons, -20 to +20 % -------------------------------------------------------------------

def test_gain_buttons_step_by_five(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    row._gain_up.click()
    row._gain_up.click()
    assert plugin.gain == 10 and row._gain_value.text() == "+10%"
    for _ in range(3):
        row._gain_down.click()
    assert plugin.gain == -5 and row._gain_value.text() == "-5%"


def test_gain_buttons_stop_at_the_ends(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    plugin.set_gain(20)
    row.refresh()
    assert not row._gain_up.isEnabled() and row._gain_down.isEnabled()
    row._gain_up.click()
    assert plugin.gain == 20
    plugin.set_gain(-20)
    row.refresh()
    assert not row._gain_down.isEnabled() and row._gain_up.isEnabled()


def test_gain_buttons_repeat_when_held(row):
    assert row._gain_up.autoRepeat() and row._gain_down.autoRepeat()
    assert row._gain_value.text() == "+0%"


# ---- Spread (the dynamics setting) and what it does -------------------------------------------------

def test_spread_is_named_and_described(row, plugin, qapp):
    run(plugin, row, qapp, "pulse")
    assert row._dynamics_label.text() == "Spread"
    hint = row._dynamics_hint
    assert hint.isVisibleTo(row) and "brighter" in hint.text() and "darker" in hint.text()
    run(plugin, row, qapp, "spectrum")
    assert "colours apart" in hint.text()


def test_no_widget_still_says_dynamics(row, plugin, qapp):
    from PySide6.QtWidgets import QLabel, QWidget
    run(plugin, row, qapp, "spectrum")
    texts = [w.toolTip() for w in row.findChildren(QWidget)] + [l.text() for l in row.findChildren(QLabel)]
    texts += [row._light.toolTip(), row._auto.toolTip()]
    assert not [t for t in texts if "Dynamics" in t]
    assert "Spread" in row._auto.toolTip() and "Spread" in row._light.toolTip()


# ---- the spectrum shows what each band slider lets through ------------------------------------------

def test_spectrum_takes_the_band_sliders_relative_to_the_strongest(row, plugin, qapp):
    plugin.set_band("mid", 50)
    plugin.set_band("high", 20)
    run(plugin, row, qapp, "pulse")
    assert row._spectrum._weights == pytest.approx([1.0, 0.5, 0.2])
    for band in ("low", "mid", "high"):
        plugin.set_band(band, 40)
    row.refresh()
    assert row._spectrum._weights == pytest.approx([1.0, 1.0, 1.0]), "all equal: each counts in full"


def test_spectrum_lights_the_counted_part_and_marks_the_slider(row, plugin, qapp):
    plugin.set_band("mid", 50)
    run(plugin, row, qapp, "pulse")
    spectrum = row._spectrum
    row.show_levels(np.ones(sum(engine.BAR_COUNTS)), 0.0, 0.0, 0.0)
    image = spectrum.grab().toImage()
    h = spectrum.height()
    x0, x1 = spectrum.groups()[1]
    x = int(x0) + 1                        # inside the mid group's first bar
    counted, heard = QColor(image.pixel(x, int(h * 0.8))), QColor(image.pixel(x, int(h * 0.2)))
    full = spectrum.palette().highlight().color().name()
    assert counted.name() == full and heard.name() != full, "under the slider's level lit, above it faded"
    line = QColor(image.pixel(int((x0 + x1) / 2), spectrum.line_y(0.5)))
    assert line.name() == spectrum.palette().text().color().name(), "a line at the slider's level"


def test_the_bar_fills_what_the_light_gets_and_marks_the_music(row, plugin, qapp):
    """Lit from the low limit to the mark (no further than the high limit): what the
    light gets; a thick line at the mark itself."""
    plugin.set_limit("low", 20)
    plugin.set_limit("high", 80)
    run(plugin, row, qapp, "pulse")
    bar = row._light
    w = bar.width()
    lit = bar.palette().text().color().name()

    def at(x, y=10):
        return QColor(bar.grab().toImage().pixel(int(x * w), y)).name()

    settle(row, 0.5, 0.5, 0.5)             # the light half way: lit from 20 % to 50 %
    assert at(0.35) == lit and at(0.65) != lit and at(0.1) != lit
    assert at(0.5, 1) == lit, "the mark stands above the strip"
    settle(row, 1.0, 0.95, 1.0)            # full: lit to the high limit, no further
    assert at(0.75) == lit and at(0.88) != lit
    assert at(0.95, 1) == lit


def test_the_lit_part_keeps_time_with_the_lights(row, plugin, qapp):
    """The lit part is the light itself, not eased: dark on the lights, dark on the bar.
    Only the mark (the music) eases."""
    plugin.set_limit("low", 20)
    plugin.set_limit("high", 80)
    run(plugin, row, qapp, "pulse")
    bar = row._light
    lit = bar.palette().text().color().name()
    settle(row, 1.0, 0.9, 1.0)
    row.show_levels(np.zeros(22), 0.0, 0.0, 0.0)
    assert QColor(bar.grab().toImage().pixel(int(0.4 * bar.width()), 10)).name() != lit
    assert bar._mark > 0.5, "the mark falls slowly"
