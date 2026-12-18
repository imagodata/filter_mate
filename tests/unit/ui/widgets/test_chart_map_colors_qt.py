"""The colours of the map in the charts and the lists of a panel: drawn where the map gives one, never a filter."""
import importlib

import pytest

from . import test_module_tab_qt as support

QtCore, QtWidgets = support.QtCore, support.QtWidgets
QtGui = importlib.import_module(support.BINDING + ".QtGui")
controls = importlib.import_module(support.PKG + ".ui.widgets.row_controls")
real_qt = support.real_qt
pytestmark = pytest.mark.unit
BARS = [dict(value="a", count=4), dict(value="b", count=2), dict(others=True, count=1)]
ORANGE, TEAL = "#d9783e", "#2a9d9f"


def chart(shape="bars", bars=BARS):
    view = controls.ChartView("categories", shape=shape)
    view.resize(320, 120)
    view.set_bars(bars)
    view.show()
    support._APP.processEvents()
    return view


def pixel(view, point):
    image = view.grab().toImage()
    ratio = image.devicePixelRatio()
    return image.pixelColor(int(point.x() * ratio), int(point.y() * ratio)).name()


def names(colors):
    return [color.name() for color in colors]


def test_without_a_colour_of_the_map_a_chart_keeps_its_own():
    view = chart()
    assert view.colors is None
    assert names(view.bar_colors()) == [view.accent.name(), view.accent.name(), view.muted.name()]
    view.set_colors([None, None, None])
    assert view.colors is None  # no colour at all is no colour of the map
    view.close()


def test_bars_are_drawn_in_the_colours_of_the_map():
    view = chart()
    view.set_colors([ORANGE, TEAL, None])
    assert names(view.bar_colors()) == [ORANGE, TEAL, view.muted.name()]
    fills = view._fill_rects()
    assert pixel(view, fills[0].center()) == ORANGE
    assert pixel(view, fills[1].center()) == TEAL
    view.close()


def test_a_bar_the_map_gives_no_colour_is_grey_beside_the_others():
    view = chart(bars=[dict(value="a", count=4), dict(value="b", count=2)])
    view.set_colors([ORANGE, None])
    assert names(view.bar_colors()) == [ORANGE, view.muted.name()]
    view.close()


def test_a_chosen_bar_keeps_its_colour_and_the_others_fade():
    view = chart()
    view.set_colors([ORANGE, TEAL, None])
    view.set_picked(dict(values=["a"], others=False, named=["a", "b"]))
    support._APP.processEvents()
    fills = view._fill_rects()
    assert pixel(view, fills[0].center()) == ORANGE
    assert pixel(view, fills[1].center()) != TEAL  # faded, not another hue
    view.close()


def test_colours_of_other_bars_are_dropped_with_them():
    view = chart()
    view.set_colors([ORANGE, TEAL, None])
    view.set_bars(BARS)
    assert view.colors == [ORANGE, TEAL, None]  # the same bars keep them
    view.set_bars([dict(value="b", count=2)])
    assert view.colors is None
    view.set_colors([ORANGE, TEAL])  # a list of another length is not the bars'
    assert view.colors is None
    view.close()


def test_pie_slices_take_the_colours_of_the_map():
    view = chart("pie")
    view.set_colors([ORANGE, TEAL, None])
    colors = names(view.bar_colors())
    assert colors[:2] == [ORANGE, TEAL] and colors[2] not in (ORANGE, TEAL)
    _circle, _angles, legend = view._pie_layout()
    assert pixel(view, QtCore.QPointF(legend[0].x() + 4, legend[0].center().y())) == ORANGE
    view.close()


def test_a_pie_of_one_colour_is_drawn_in_shades_of_it():
    view = chart("pie", bars=[dict(value="a", count=4), dict(value="b", count=2), dict(value="c", count=1)])
    view.set_colors([ORANGE, ORANGE, ORANGE])
    colors = view.bar_colors()
    assert colors[0].name() == ORANGE
    assert len({color.name() for color in colors}) == 3
    assert {color.hslHue() for color in colors} == {QtGui.QColor(ORANGE).hslHue()}
    view.close()


def test_two_slices_of_one_symbol_keep_the_colour_of_the_map():
    view = chart("pie", bars=[dict(value="a", count=4), dict(value="b", count=2), dict(value="c", count=1)])
    view.set_colors([ORANGE, ORANGE, TEAL])
    assert names(view.bar_colors()) == [ORANGE, ORANGE, TEAL]
    view.close()


def test_shades_go_dark_for_a_pale_colour():
    pale = controls.shades(QtGui.QColor("#f5e6b8"), 3)
    dark = controls.shades(QtGui.QColor("#3d5a80"), 3)
    assert controls.lightness(pale[-1]) < controls.lightness(pale[0])
    assert controls.lightness(dark[-1]) > controls.lightness(dark[0])


def values_control():
    widget = dict(id="m1.w1", kind="values", layer_id="L", layer_name="L", field="type", title="",
                  values=["a", "b", "c"], chosen=["a", "b", "c"])
    control = controls.ValuesControl(widget)
    control.show()
    support._APP.processEvents()
    return control


def test_a_list_shows_a_dot_per_value_without_filtering(real_qt):
    control = values_control()
    said = []
    control.changed.connect(said.append)
    control.set_colors([ORANGE, None, TEAL])
    icons = [control.values.item(index).icon() for index in range(3)]
    assert all(not icon.isNull() for icon in icons)  # an empty dot keeps the texts aligned
    first = icons[0].pixmap(controls.VALUE_DOT, controls.VALUE_DOT).toImage()
    assert first.pixelColor(first.width() // 2, first.height() // 2).name() == ORANGE
    empty = icons[1].pixmap(controls.VALUE_DOT, controls.VALUE_DOT).toImage()
    assert empty.pixelColor(empty.width() // 2, empty.height() // 2).alpha() == 0
    assert not control._timer.isActive() and said == []
    assert control.widget["chosen"] == ["a", "b", "c"]
    control.close()


def test_a_list_without_any_colour_has_no_dot(real_qt):
    control = values_control()
    control.set_colors([ORANGE, None, TEAL])
    control.set_colors([None, None, None])
    assert all(control.values.item(index).icon().isNull() for index in range(3))
    control.set_colors([ORANGE])  # not the values of this list
    assert all(control.values.item(index).icon().isNull() for index in range(3))
    control.close()


def test_a_list_shows_whole_lines(real_qt):
    control = values_control()
    for size in (0, 7, 30):  # the font of the binding, then short and tall lines
        if size:
            font = control.values.font()
            font.setPixelSize(size)
            control.values.setFont(font)
            control._fit_values()
        line, frame = control.values.sizeHintForRow(0), 2 * control.values.frameWidth()
        room = control.values.maximumHeight() - frame
        assert room % line == 0, (size, line, room)
        assert room // line == 3 and control.values.minimumHeight() == control.values.maximumHeight(), (size, room)
    control.close()


LONG_VALUE = "Établissement recevant du public de 1re catégorie, bâtiment principal et annexes"


@pytest.mark.parametrize("count", [1, 2])
def test_a_long_value_is_elided_on_its_line_without_a_scrollbar(real_qt, count):
    widget = dict(id="m1.w1", kind="values", layer_id="L", layer_name="L", field="type", title="",
                  values=[f"{LONG_VALUE} {index}" for index in range(count)], chosen=[])
    control = controls.ValuesControl(widget)
    control.resize(160, 200)
    control.show()
    support._APP.processEvents()
    values = control.values
    line, frame = values.sizeHintForRow(0), 2 * values.frameWidth()
    assert values.height() == count * line + frame  # whole lines
    assert not values.horizontalScrollBar().isVisible() and not values.verticalScrollBar().isVisible()
    assert values.viewport().height() >= count * line
    assert values.textElideMode() == QtCore.Qt.TextElideMode.ElideMiddle
    assert [values.item(index).toolTip() for index in range(count)] == widget["values"]
    control.close()


def test_a_list_without_values_is_one_line_high(real_qt):
    widget = dict(id="m1.w1", kind="values", layer_id="L", layer_name="L", field="type", title="",
                  values=[], chosen=[])
    control = controls.ValuesControl(widget)
    control.show()
    support._APP.processEvents()
    values = control.values
    assert values.height() == values.fontMetrics().height() + 4 + 2 * values.frameWidth()
    control.close()


def test_a_list_is_as_tall_as_its_values_then_scrolls(real_qt):
    for count, lines in ((1, 1), (5, 5), (controls.VALUES_LINES, controls.VALUES_LINES), (30, controls.VALUES_LINES)):
        widget = dict(id="m1.w1", kind="values", layer_id="L", layer_name="L", field="type", title="",
                      values=[f"v{index}" for index in range(count)], chosen=[])
        control = controls.ValuesControl(widget)
        control.show()
        support._APP.processEvents()
        line, frame = control.values.sizeHintForRow(0), 2 * control.values.frameWidth()
        assert control.values.height() == lines * line + frame, (count, control.values.height())
        control.close()


def test_all_and_none_are_buttons(real_qt):
    control = values_control()
    buttons = control.findChildren(QtWidgets.QPushButton, "pushButton_agent_widget_tick")
    assert [button.text() for button in buttons] == ["All", "None"]
    assert not any(button.isFlat() for button in buttons)
    buttons[1].click()
    assert control.widget["chosen"] == []
    control.close()


def test_on_a_dark_panel_the_grey_of_a_chart_can_be_read():
    view = chart()
    light = (view.accent.name(), view.muted.name())
    assert light == (controls.CHART_ACCENT, controls.CHART_MUTED)
    view.setStyleSheet("color: #e6e6e6; background-color: #2b2b2b;")
    support._APP.processEvents()
    view.grab()
    assert (view.accent.name(), view.muted.name()) == (controls.CHART_ACCENT_DARK, controls.CHART_MUTED_DARK)
    background = view._background()
    assert controls.lightness(view.muted) - controls.lightness(background) > 0.4
    view.setStyleSheet("")
    support._APP.processEvents()
    view.grab()
    assert (view.accent.name(), view.muted.name()) == light
    view.close()


def test_a_pale_colour_is_outlined_on_a_light_panel_only():
    view = chart()
    view.set_colors(["#e6e6e6", "#d9783e", None])
    view.grab()
    assert view._faint(QtGui.QColor("#e6e6e6")) and not view._faint(QtGui.QColor("#d9783e"))
    view.setStyleSheet("color: #e6e6e6; background-color: #2b2b2b;")
    support._APP.processEvents()
    view.grab()
    assert not view._faint(QtGui.QColor("#e6e6e6")) and view._faint(QtGui.QColor("#3a3a3a"))
    view.close()
