"""The System monitor row in the editor (one line: a summary button and the preview
dot) and its popover, offscreen, with fake readers."""

import sys

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@pytest.fixture
def row(plugin, qapp):
    import ui
    r = plugin.editor_widget()
    r.setFixedWidth(ui.PANEL_WIDTH - 40)
    r.show()
    qapp.processEvents()
    yield r
    r._menu.close()
    r.deleteLater()


def test_off_is_one_line(row):
    assert row._summary.text() == "Off ▾"
    assert row._chips[None].isChecked()


def test_gpu_summary(plugin, row):
    plugin.set_source("gpu")
    assert row._summary.text() == "GPU 50 °C · 40–85 °C · 2 s ▾"
    assert row._chips["gpu"].isChecked() and not row._chips[None].isChecked()
    assert row._measure_row.isHidden()
    assert row._limit_values["low"].text() == "40 °C"


def test_cpu_summary_before_and_after_the_first_reading(plugin, row, fake_cpu):
    fake_cpu[:] = [[(0, 0, 0)], [(63, 100, 0)]]
    plugin.set_source("cpu")
    assert row._summary.text() == "CPU avg · 5–60 % · 2 s ▾"
    plugin._read()
    assert row._summary.text() == "CPU avg 37 % · 5–60 % · 2 s ▾"


def test_cpu_measure(plugin, row):
    plugin.set_source("cpu")
    assert not row._measure_row.isHidden()
    assert row._measure_chips["average"].isChecked()
    row._measure_chips["busiest"].click()
    assert plugin.measure == "busiest"
    assert row._limit_values["low"].text() == "30 %"
    assert row._summary.text() == "CPU busiest · 30–100 % · 2 s ▾"
    assert row._measure_chips["busiest"].isChecked() and not row._measure_chips["average"].isChecked()


def test_the_summary_opens_the_popover(row, qapp):
    row._summary.click()
    qapp.processEvents()
    assert row._menu.isVisible()


def test_choosing_keeps_the_popover_open(row, win, qapp):
    row._summary.click()
    qapp.processEvents()
    row._chips["gpu"].click()
    qapp.processEvents()
    assert row._menu.isVisible()
    assert win.api.state()["live"] == "System: GPU temp"


def test_source_chips_start_and_stop(row, win):
    row._chips["gpu"].click()
    assert win.api.state()["live"] == "System: GPU temp"
    row._chips[None].click()
    assert win.api.state()["live"] is None
    assert row._summary.text() == "Off ▾"


def test_refresh_chips(plugin, row):
    plugin.set_source("gpu")
    row._refresh_chips[5].click()
    assert plugin.refresh == 5
    assert [s for s, c in row._refresh_chips.items() if c.isChecked()] == [5]
    assert row._summary.text().endswith("· 5 s ▾")


def test_range_bar_drag_sets_a_limit(plugin, row):
    plugin.set_source("gpu")
    bar = row._range
    bar.setFixedWidth(300)
    y = bar.height() // 2
    low_x = round((40 - 20) / (110 - 20) * 300)
    QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=QPoint(low_x, y))
    QTest.mouseMove(bar, QPoint(150, y))
    QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=QPoint(150, y))
    assert abs(plugin.limits["gpu"][0] - 65) <= 2
    assert plugin.limits["gpu"][1] == 85


def test_preview_follows_what_the_devices_get(row, win):
    win.api.frame.emit("#123456")
    assert row._preview._color.name() == "#123456"


def test_colour_chips_show_the_colours(plugin, row):
    plugin.set_color(2, "#0000ff")
    icon = row._swatches[2].icon().pixmap(14, 14).toImage()
    assert icon.pixelColor(7, 7).name() == "#0000ff"


# ---- colours from the app's presets -------------------------------------------------------------

def test_a_colour_chip_shows_the_presets(row, win):
    assert row._palette_row.isHidden()
    row._swatches[2].click()
    assert not row._palette_row.isHidden()
    assert row._swatches[2].isChecked()
    presets = win.api.state()["presets"]
    assert [d.property("color") for d in row._preset_dots] == presets


def test_a_preset_sets_the_colour(plugin, row, win):
    row._swatches[0].click()
    row._preset_dots[3].click()
    assert plugin.colors[0] == QColor(win.api.state()["presets"][3]).name()
    assert row._palette_row.isHidden()
    assert not row._swatches[0].isChecked()


def test_the_same_chip_again_hides_the_presets(row):
    row._swatches[1].click()
    row._swatches[1].click()
    assert row._palette_row.isHidden()


def test_another_chip_switches_the_slot(plugin, row, win):
    row._swatches[0].click()
    row._swatches[2].click()
    assert row._swatches[2].isChecked() and not row._swatches[0].isChecked()
    row._preset_dots[0].click()
    assert plugin.colors[2] == QColor(win.api.state()["presets"][0]).name()


def test_more_opens_the_colour_dialog(row, qapp):
    from PySide6.QtWidgets import QColorDialog
    row._swatches[1].click()
    row._more.click()
    qapp.processEvents()
    dialog = row.findChild(QColorDialog)
    assert dialog is not None and dialog.isVisible()
    dialog.reject()


def test_the_popover_shows_the_reading(plugin, row, fake_gpu, fake_cpu):
    fake_gpu.readings = [54.4]
    plugin.set_source("gpu")
    assert row._reading.text() == "GPU 54 °C"
    fake_cpu[:] = [[(0, 0, 0)], [(63, 100, 0)]]
    plugin.set_source("cpu")
    assert row._reading.text() == ""                 # no CPU value yet
    plugin._read()
    assert row._reading.text() == "CPU 37 %"


def test_the_range_bar_lights_up_in_the_lights_colour(plugin, row, win, fake_gpu):
    # 50 on limits 40-85 (span 20-110): the light at 10/45 of the way, lit from the
    # low handle (x 67) to x 100 on a 300 px bar, in the colour the devices got.
    win.api.set_brightness(100)
    frames = []
    win.api.frame.connect(frames.append)
    try:
        fake_gpu.readings = [50.0]
        plugin.set_source("gpu")
        bar = row._range
        bar.setFixedWidth(300)
        plugin._frame()
        image = bar.grab().toImage()
        assert image.pixelColor(85, 10).name() == frames[-1]
        assert image.pixelColor(200, 10).name() != frames[-1]
    finally:
        win.api.frame.disconnect(frames.append)


def test_the_range_bar_mark_moves_smoothly_to_the_reading(plugin, row, fake_gpu):
    fake_gpu.readings = [50.0]                       # a third of the way along 20-110
    plugin.set_source("gpu")
    plugin._frame()
    assert 0 < row._range._mark < 1 / 3              # on its way after one frame
    for _ in range(40):
        plugin._frame()
    assert abs(row._range._mark - 1 / 3) < 0.01


def test_blend_chips(plugin, row):
    assert row._blend_chips["smooth"].isChecked()
    row._blend_chips["zones"].click()
    assert plugin.blend == "zones"
    assert row._blend_chips["zones"].isChecked() and not row._blend_chips["smooth"].isChecked()
