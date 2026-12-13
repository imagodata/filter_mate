"""Live chart controls relay transient choices through their custom panel without saving widget rows."""
import copy
import importlib

import pytest

from . import test_module_tab_qt as support

QtCore = support.QtCore
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
real_qt = support.real_qt
pytestmark = pytest.mark.unit
BARS = [dict(value="a", count=3), dict(value="b", count=2)]


def chart_row(row_id):
    return support.kinds.get("chart").make(dict(id=row_id, kind="chart", layer_id="L",
                                                layer_name="Layer", title="Chart", field="f"))


def click(chart):
    QTest.mouseClick(chart, QtCore.Qt.MouseButton.LeftButton, pos=chart.bar_rects()[0].center().toPoint())


@pytest.fixture
def tab():
    module = support.model.make_module([], "Charts")
    module = support.model.with_row([module], "m1", chart_row("m1.w1"))[0]
    widget = support.tab_module.ModuleTab(module, None)
    widget.resize(500, 300)
    widget.set_bars("m1.w1", BARS)
    widget.show()
    support._APP.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()


def test_module_tab_relays_picks_without_changing_its_rows(tab):
    before = copy.deepcopy(tab.widgets())
    picked, changed = [], []
    tab.picks_changed.connect(picked.append)
    tab.changed.connect(changed.append)
    click(tab.control("m1.w1").chart)
    assert picked == ["m1.w1"]
    assert tab.picks() == {"m1.w1": dict(values=["a"], others=False, named=["a", "b"])}
    assert tab.widgets() == before and changed == []


def test_rebuilt_module_chart_drops_its_old_choice(tab):
    click(tab.control("m1.w1").chart)
    assert tab.picks()
    tab.set_widgets([dict(chart_row("m1.w1"), title="Rebuilt")])
    assert tab.picks() == {}
