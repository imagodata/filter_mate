# -*- coding: utf-8 -*-
"""The same registered controls work as standalone rows and inside dashboard cards."""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit
QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_row_controls_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore,
          "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        for suffix in ("", ".core", ".core.agent", ".ui", ".ui.widgets", ".ui.styles", ".ui.widgets.coverage_panels"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[_PKG + suffix] = package
        controls = importlib.import_module(f"{_PKG}.ui.widgets.row_controls")
        strip = importlib.import_module(f"{_PKG}.ui.widgets.agent_widgets_strip")
        model = importlib.import_module(f"{_PKG}.core.agent.widgets")
        kinds = importlib.import_module(f"{_PKG}.core.modules.kinds")
        catalog = importlib.import_module(f"{_PKG}.core.agent.tool_catalog")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return app, controls, strip, model, kinds, catalog


_APP, controls, strip, model, kinds, catalog = _load()


def test_the_core_ui_and_tool_schema_agree_on_the_dashboard_kinds():
    schema = next(tool.input_schema for tool in catalog.chat_tools() if tool.name == "create_widget")
    # The agent makes a spatial list as "cross" (the spatial filter is set by the agent in PR 7); a row of kind cross
    # is read as a spatial filter before it reaches a control: the controls draw every kind but that reader.
    assert tuple(schema["properties"]["kind"]["enum"]) == tuple(name for name in kinds.names() if name != kinds.SPATIAL)
    assert model.KINDS == kinds.names(dashboard=True)
    assert controls.kinds() == tuple(name for name in kinds.names() if name != "cross")
    assert kinds.get("cross").role == kinds.CROSS and kinds.get(kinds.SPATIAL).role == kinds.SPATIAL
    with pytest.raises(ValueError):
        controls.register("range", lambda row, parent: QtWidgets.QWidget(parent))


def test_an_unknown_kind_is_shown_as_plain_text():
    control = controls.build({"id": "m1.w1", "kind": "from_the_future"}, None)
    assert isinstance(control, QtWidgets.QLabel)
    assert control.text() == "Unknown kind in this version"
    assert control.textFormat() == QtCore.Qt.TextFormat.PlainText
    control.deleteLater()


@pytest.mark.parametrize("name, args", [
    ("range", {"field": "height", "minimum": 0.125, "maximum": 10.006}),
    ("values", {"field": "status", "values": ["closed", "open"]}),
    ("stat", {}), ("chart", {"field": "status"}),
])
def test_a_card_and_a_standalone_row_use_the_same_control(name, args):
    row = model.make([], name, "L", "Layer", **args)
    standalone = controls.build(row, None)
    card = strip.WidgetCard(row)
    assert type(card.control) is type(standalone)
    if name == "stat":
        standalone.set_value("42")
        card.set_value("42")
        assert standalone.value.text() == card.value.text() == "42"
    if name == "chart":
        bars = [{"value": "open", "count": 2, "others": False}]
        standalone.set_bars(bars)
        assert standalone.chart.bars == bars
    card.deleteLater()
    standalone.deleteLater()


def test_a_standalone_range_emits_a_new_state_without_changing_the_input():
    row = model.make([], "range", "L", "Layer", field="n", minimum=0, maximum=100)
    control = controls.build(row, None)
    said = []
    control.changed.connect(said.append)
    control.low.setValue(40)
    assert said == [] and row["low"] == 0
    assert control.flush() is True
    assert said[-1]["low"] == 40 and control.applied == said[-1]
    assert control.flush() is False
    control.deleteLater()
