"""The free height of a panel goes to its lists and its charts (ui/widgets/panel_room.py), with real Qt controls."""
import types
from unittest.mock import Mock

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, QtWidgets, kinds, model, tab_module

real_qt = support.real_qt
pytestmark = pytest.mark.unit
VALUES = [f"value {number}" for number in range(40)]


def panel(*rows):
    made = model.make_module([], "Zones")
    for kind, args in rows:
        base = dict(id=model.new_row_id(made), kind=kind, layer_id="L", layer_name="Layer", title=kind, field="n")
        made = model.with_row([made], "m1", kinds.get(kind).make(base, **args))[0]
    return made


def settled():
    for _turn in range(12):
        _APP.processEvents()


@pytest.fixture
def shown():
    """A panel in a scroll area, at a height: ``(area, tab)``."""
    areas = []

    def show(height, *rows):
        tab = tab_module.ModuleTab(panel(*rows), types.SimpleNamespace(set_button_icon=Mock()))
        area = QtWidgets.QScrollArea()
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setWidget(tab)
        area.resize(320, height)
        area.show()
        settled()
        for number, (kind, _args) in enumerate(rows, 1):
            if kind == "chart":
                tab.set_bars(f"m1.w{number}", BARS)
        settled()
        areas.append(area)
        return area, tab
    yield show
    for area in areas:
        area.close()
        area.deleteLater()


def bar(area):
    return area.verticalScrollBar().maximum()


CHART = ("chart", dict(mode="categories", shape="columns"))
BARS = [dict(value="a", count=40), dict(value="b", count=2)]
LIST = ("values", dict(field="n", values=VALUES, chosen=VALUES))


def drawn(tab, row):
    return tab.control(row).chart.height()


def test_a_chart_keeps_its_height_in_a_taller_panel(shown):
    """The mockup of 16/12/2026: the room left stays under the cards, a histogram is not stretched over it."""
    area, tab = shown(160, CHART)
    short, needed = drawn(tab, "m1.w1"), tab.natural_height()
    area.resize(320, 600)
    settled()
    assert drawn(tab, "m1.w1") == short and tab.natural_height() == needed and bar(area) == 0
    area.resize(320, needed)
    settled()
    assert bar(area) == 0 and tab.control("m1.w1").taken_height() == 0


def test_a_panel_too_short_gives_everything_back(shown):
    area, tab = shown(700, CHART, CHART)
    assert bar(area) == 0 and abs(drawn(tab, "m1.w1") - drawn(tab, "m1.w2")) <= 1
    area.resize(320, 160)
    settled()
    assert tab.control("m1.w1").taken_height() == tab.control("m1.w2").taken_height() == 0 and bar(area) > 0


def test_a_long_list_takes_one_line(shown):
    area, tab = shown(700, LIST, CHART)
    listed = tab.control("m1.w1")
    assert listed.more_height() == 0 and listed.height() < 50 and not listed.values.isVisible()
    assert tab.control("m1.w2").taken_height() == 0 and bar(area) == 0


def test_an_edited_panel_keeps_the_heights_it_has(shown):
    area, tab = shown(200, CHART)
    taken = tab.control("m1.w1").taken_height()
    tab.set_editing(True)
    area.resize(320, 700)
    settled()
    assert tab.control("m1.w1").taken_height() == taken


def test_a_widget_that_comes_is_told_and_a_filter_applied_is_not(shown):
    _area, tab = shown(300, LIST)
    told = []
    tab.need_changed.connect(told.append)
    tab.set_module(dict(tab._module, applied={"L": {"print": "p", "conditions": [], "base": ""}}))
    assert told == []
    tab.set_module(panel(LIST, ("stat", {})))
    assert told == [False]
