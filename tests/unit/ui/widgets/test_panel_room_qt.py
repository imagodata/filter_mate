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
        areas.append(area)
        return area, tab
    yield show
    for area in areas:
        area.close()
        area.deleteLater()


def bar(area):
    return area.verticalScrollBar().maximum()


def test_a_long_list_shows_more_of_its_values_in_a_taller_panel_and_never_makes_it_scroll(shown):
    area, tab = shown(240, ("values", dict(field="n", values=VALUES, chosen=VALUES)))
    listed = tab.control("m1.w1").values
    short, needed = listed.height(), tab.natural_height()
    area.resize(320, 600)
    settled()
    assert listed.height() > short + 100 and bar(area) == 0
    assert tab.natural_height() == needed  # what it was given is not what it needs
    area.resize(320, needed)
    settled()
    assert bar(area) == 0 and tab.control("m1.w1").taken_height() == 0


def test_a_panel_too_short_gives_everything_back(shown):
    area, tab = shown(700, ("values", dict(field="n", values=VALUES, chosen=VALUES)),
                      ("values", dict(field="n", values=VALUES, chosen=VALUES)))
    first, second = (tab.control(row).values for row in ("m1.w1", "m1.w2"))
    assert bar(area) == 0 and abs(first.height() - second.height()) <= first.sizeHintForRow(0)
    area.resize(320, 200)
    settled()
    assert tab.control("m1.w1").taken_height() == tab.control("m1.w2").taken_height() == 0 and bar(area) > 0


def test_a_list_that_shows_all_its_values_leaves_the_room_to_the_others(shown):
    area, tab = shown(700, ("values", dict(field="n", values=VALUES[:3], chosen=VALUES[:3])),
                      ("values", dict(field="n", values=VALUES, chosen=VALUES)))
    assert tab.control("m1.w1").more_height() == 0
    assert tab.control("m1.w2").taken_height() > 100 and bar(area) == 0


def test_an_edited_panel_keeps_the_heights_it_has(shown):
    area, tab = shown(300, ("values", dict(field="n", values=VALUES, chosen=VALUES)))
    taken = tab.control("m1.w1").taken_height()
    tab.set_editing(True)
    area.resize(320, 700)
    settled()
    assert tab.control("m1.w1").taken_height() == taken


def test_a_widget_that_comes_is_told_and_a_filter_applied_is_not(shown):
    _area, tab = shown(300, ("values", dict(field="n", values=VALUES, chosen=VALUES)))
    told = []
    tab.need_changed.connect(told.append)
    tab.set_module(dict(tab._module, applied={"L": {"print": "p", "conditions": [], "base": ""}}))
    assert told == []
    tab.set_module(panel(("values", dict(field="n", values=VALUES, chosen=VALUES)), ("stat", {})))
    assert told == [False]
