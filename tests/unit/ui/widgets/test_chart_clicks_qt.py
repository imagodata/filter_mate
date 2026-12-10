"""Mouse/keyboard choices are immediate chart state; row descriptions and filters stay unchanged."""
import copy
import importlib

import pytest

from . import test_module_tab_qt as support

QtCore, QtWidgets = support.QtCore, support.QtWidgets
QtGui = importlib.import_module(support.BINDING + ".QtGui")
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
controls = importlib.import_module(support.PKG + ".ui.widgets.row_controls")
real_qt = support.real_qt
pytestmark = pytest.mark.unit
LEFT = QtCore.Qt.MouseButton.LeftButton
CTRL = QtCore.Qt.KeyboardModifier.ControlModifier
BARS = [dict(value="a", count=4), dict(value="b", count=2), dict(others=True, count=1)]


@pytest.fixture
def view():
    chart = controls.ChartView("categories")
    chart.resize(320, 100)
    chart.set_bars(BARS)
    chart.show()
    support._APP.processEvents()
    yield chart
    chart.close()
    chart.deleteLater()


def click(chart, index, modifiers=QtCore.Qt.KeyboardModifier.NoModifier):
    QTest.mouseClick(chart, LEFT, modifiers, chart.bar_rects()[index].center().toPoint())


def histogram(chart, count=10):
    chart.mode = "histogram"
    chart.set_bars([dict(low=float(i), high=float(i + 1), count=i + 1) for i in range(count)])


def test_a_click_picks_a_category_and_says_so(view):
    said = []
    view.picked_changed.connect(said.append)
    click(view, 1)
    assert view.picked == {"values": ["b"], "others": False, "named": ["a", "b"]}
    assert said == [{"values": ["b"], "others": False, "named": ["a", "b"]}]
    assert view.highlighted() == [1]


def test_category_label_is_part_of_the_click_target(view):
    QTest.mouseClick(view, LEFT, pos=QtCore.QPoint(2, view.row() // 2))
    assert view.picked["values"] == ["a"]


@pytest.mark.parametrize("shape", ["bars", "columns", "histogram", "pie"])
def test_tooltip_hit_testing_supports_integer_qt_points(view, shape):
    view.shape = shape
    if shape == "histogram":
        histogram(view)
    view._fit()
    if shape == "pie":
        pos = view._pie_layout()[2][0].center().toPoint()
    else:
        pos = view.bar_rects()[0].center().toPoint()
    event = QtGui.QHelpEvent(QtCore.QEvent.Type.ToolTip, pos, view.mapToGlobal(pos))
    assert view.bar_at(pos) == 0
    assert QtWidgets.QApplication.sendEvent(view, event)


def test_ctrl_click_adds_then_removes(view):
    click(view, 0)
    click(view, 1, CTRL)
    click(view, 2, CTRL)
    assert view.picked == dict(values=["a", "b"], others=True, named=["a", "b"])
    click(view, 0, CTRL)
    assert view.picked == dict(values=["b"], others=True, named=["a", "b"])


def test_clicking_the_only_choice_clears_it(view):
    click(view, 1)
    said = []
    view.picked_changed.connect(said.append)
    click(view, 1)
    assert view.picked is None and said == [None]


def test_escape_and_empty_space_clear(view):
    said = []
    view.picked_changed.connect(said.append)
    click(view, 0)
    QTest.keyClick(view, QtCore.Qt.Key.Key_Escape)
    assert view.picked is None and said[-1] is None
    click(view, 1)
    QTest.mouseClick(view, LEFT, pos=QtCore.QPoint(2, view.height() - 1))
    assert view.picked is None and said[-1] is None and len(said) == 4


def test_histogram_click_and_brush(view):
    histogram(view)
    click(view, 2)
    assert view.picked == {"low": 2.0, "high": 3.0, "last": False}
    QTest.mousePress(view, LEFT, pos=view.bar_rects()[7].center().toPoint())
    QTest.mouseMove(view, QtCore.QPoint(view.width() + 50, 20))
    QTest.mouseRelease(view, LEFT, pos=QtCore.QPoint(view.width() + 50, 20))
    assert view.picked == {"low": 7.0, "high": 10.0, "last": True}
    assert view.highlighted() == [7, 8, 9]


def test_brushing_leftwards_clamps_to_the_first_bin(view):
    histogram(view)
    QTest.mousePress(view, LEFT, pos=view.bar_rects()[2].center().toPoint())
    QTest.mouseRelease(view, LEFT, pos=QtCore.QPoint(-50, 20))
    assert view.picked == {"low": 0.0, "high": 3.0, "last": False}


def test_single_bin_histogram(view):
    view.mode = "histogram"
    view.set_bars([dict(low=5.0, high=5.0, count=3)])
    click(view, 0)
    assert view.picked == {"low": 5.0, "high": 5.0, "last": True}


def test_no_bars_no_pick(view):
    view.set_bars([])
    said = []
    view.picked_changed.connect(said.append)
    QTest.mouseClick(view, LEFT, pos=QtCore.QPoint(5, 5))
    assert view.picked is None and said == [] and view.bar_rects() == []


def test_new_bars_keep_the_choice_by_value(view):
    click(view, 1)
    chosen = copy.deepcopy(view.picked)
    said = []
    view.picked_changed.connect(said.append)
    view.set_bars([dict(value="b", count=3), dict(value="c", count=2), dict(value="a", count=1)])
    assert view.picked == chosen and view.highlighted() == [0] and said == []


def test_others_freezes_its_named_values_while_bars_refresh(view):
    click(view, 2)
    view.set_bars([dict(value="c", count=3), dict(value="a", count=2), dict(others=True, count=1)])
    assert view.picked == dict(values=[], others=True, named=["a", "b"])
    click(view, 0, CTRL)
    assert view.picked == dict(values=["c"], others=True, named=["a", "b"])


def test_null_category_is_distinct_from_others(view):
    view.set_bars([dict(value=None, count=3), dict(value="a", count=2), dict(others=True, count=1)])
    click(view, 0)
    assert view.picked == dict(values=[None], others=False, named=[None, "a"])
    click(view, 2, CTRL)
    assert view.picked == dict(values=[None], others=True, named=[None, "a"])


def test_histogram_refresh_keeps_numeric_endpoints(view):
    histogram(view)
    click(view, 3)
    chosen = copy.deepcopy(view.picked)
    view.set_bars([dict(low=2.0, high=3.0, count=4), dict(low=3.0, high=4.0, count=8)])
    assert view.picked == chosen and view.highlighted() == [1]


def test_programmatic_choice_is_silent_and_does_not_alias_its_input(view):
    chosen = dict(values=["b"], others=False, named=["a", "b"])
    said = []
    view.picked_changed.connect(said.append)
    view.set_picked(chosen)
    chosen["values"].append("a")
    assert view.picked["values"] == ["b"] and view.highlighted() == [1] and said == []


def test_the_control_relays_and_never_changes_the_row():
    row = support.kinds.get("chart").make(dict(id="w1", kind="chart", layer_id="L", field="f"))
    before = copy.deepcopy(row)
    control = controls.ChartControl(row)
    control.resize(320, 100)
    control.set_bars(BARS)
    control.show()
    picks, changed = [], []
    control.picked_changed.connect(picks.append)
    control.changed.connect(changed.append)
    click(control.chart, 1)
    QTest.qWait(controls.APPLY_DELAY_MS + 100)
    assert control.picked == dict(values=["b"], others=False, named=["a", "b"])
    assert len(picks) == 1 and changed == [] and control.widget == row == before and not control.flush()
    control.close()
    control.deleteLater()
