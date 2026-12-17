# -*- coding: utf-8 -*-
"""The registered controls of the rows of the custom panels."""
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
        model = importlib.import_module(f"{_PKG}.core.agent.widgets")
        kinds = importlib.import_module(f"{_PKG}.core.modules.kinds")
        catalog = importlib.import_module(f"{_PKG}.core.agent.tool_catalog")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return app, controls, model, kinds, catalog


_APP, controls, model, kinds, catalog = _load()


@pytest.fixture(autouse=True)
def english():
    """The figures of these tests in English, whatever the language of the machine running them (LC_ALL)."""
    before = QtCore.QLocale()
    QtCore.QLocale.setDefault(QtCore.QLocale(QtCore.QLocale.Language.English, QtCore.QLocale.Country.UnitedStates))
    yield
    QtCore.QLocale.setDefault(before)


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
def test_each_kind_builds_its_registered_control(name, args):
    row = model.make([], name, "L", "Layer", **args)
    standalone = controls.build(row, None)
    assert isinstance(standalone, controls.RowControl) and standalone.widget["id"] == row["id"]
    if name == "stat":
        standalone.set_value("42")
        assert standalone.value.text() == "42"
    if name == "chart":
        bars = [{"value": "open", "count": 2, "others": False}]
        standalone.set_bars(bars)
        assert standalone.chart.bars == bars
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


@pytest.mark.parametrize("value, text", [
    (12.0, "12"), (12.5, "12.5"), (3.33333, "3.33"), (0.004, "0.004"), (0.1234, "0.123"), (-0.004, "-0.004"),
    (1234567.891, "1 234 567.89"), (None, "—"), (float("nan"), "—"), (2e-8, "2e-08"),
])
def test_a_figure_has_the_decimals_it_needs(value, text):
    assert controls.number_text(value) == text


def test_a_stat_figure_keeps_its_plain_text_and_says_a_selection():
    row = model.make([], "stat", "L", "Layer")
    control = controls.build(row, None)
    control.resize(240, 60)
    control.set_value("1 / 5")
    assert control.value.text() == "1 / 5" and not control.caption.isHidden()
    assert control.value.sizeHint().height() > control.caption.sizeHint().height()  # the figure stands out
    control.set_value("5")
    assert control.value.text() == "5" and control.caption.isHidden()
    control.value.grab()  # paints without error, selection or not
    control.deleteLater()


def summary_row(**args):
    descriptor = kinds.get("summary")
    return descriptor.make(dict(id="m1.w1", kind="summary", layer_id="L", layer_name="Layer", title="", field="n"),
                           **args)


def test_a_summary_shows_its_statistics_in_order_and_its_note():
    control = controls.build(summary_row(statistics=["median", "count", "min_length"]), None)
    assert isinstance(control, controls.SummaryControl)
    assert control.shown() == {"Median": "—", "Count": "—", "Minimum length": "—"}  # before any reading
    reading = dict(type="number", features=224, reason="", statistics=dict(count=220, median=12.5, missing=4))
    control.set_statistics(dict(reading=reading, note="12 selected of 224"))
    assert list(control.shown().items()) == [("Median", "12.5"), ("Count", "220")]  # a length is not of a number
    assert control.note.text() == "12 selected of 224" and not control.note.isHidden()
    assert control.table.height() == 2 * control.table.line()
    control.table.resize(200, control.table.height())
    control.table.grab()
    control.set_statistics(dict(reading=dict(type="", statistics={}, features=None, reason="The field n is gone."),
                                note=""))
    assert control.shown() == {"Median": "—", "Count": "—", "Minimum length": "—"}
    assert control.note.text() == "The field n is gone."
    control.deleteLater()


def test_a_summary_without_statistics_named_shows_the_defaults_of_its_type():
    control = controls.build(summary_row(), None)
    dates = dict(type="date", features=3, reason="", statistics=dict(
        count=3, min="2020-01-01", max="2021-01-01", range=366 * 86400.0, distinct=3, missing=0))
    control.set_statistics(dict(reading=dates, note=""))
    assert control.shown() == {"Count": "3", "Minimum": "2020-01-01", "Maximum": "2021-01-01", "Range": "366 days"}
    texts = dict(type="text", features=4, reason="", statistics=dict(count=3, distinct=2, missing=1, majority=""))
    control.set_statistics(dict(reading=texts, note=""))
    assert control.shown() == {"Count": "3", "Distinct values": "2", "Missing (NULL)": "1", "Majority": "(empty)"}
    assert control.note.isHidden()
    control.deleteLater()


@pytest.mark.parametrize("seconds, text", [
    (86400.0, "1 day"), (2 * 86400 + 3 * 3600 + 15 * 60, "2 days 03:15:00"), (59.4, "00:00:59"), (None, "—"),
])
def test_a_span_of_dates_is_said_in_days_and_hours(seconds, text):
    assert controls.duration_text(seconds) == text


class TestNumberBoxOfARaster:
    """Without the ends of a field: those of the box, and the unit of a slope in it."""

    def test_it_writes_no_useless_zeros(self):
        box = controls.NumberBox()
        box.setDecimals(3)
        box.setRange(-1e9, 1e9)
        box.setValue(145.0)
        assert box.text() == "145"
        box.setValue(153.915)
        assert box.text() == "153.915"

    def test_a_unit_is_read_back(self):
        box = controls.NumberBox()
        box.setDecimals(1)
        box.setRange(0, 90)
        box.setSuffix(" °")
        box.setValue(12.5)
        assert box.text() == "12.5 °" and box.valueFromText("30 °") == 30.0
        assert box.validate("30 °", 0)[0] == QtGui.QValidator.State.Acceptable
        assert box.validate("3x °", 0)[0] == QtGui.QValidator.State.Invalid


def test_a_figure_stands_beside_that_of_the_whole_layer_once_something_is_chosen():
    def told(**widget):
        control = controls.build(model.make([], "stat", "L", "places", **widget), None)
        control.set_figure(24, 36)
        return control
    assert told().value.text() == "24 of 36"
    assert told(aggregate="sum", field="n").value.text() == "24 of 36"
    assert told(aggregate="mean", field="n").value.text() == "24 all: 36"
    assert told().value._parts() == ("24", "of 36")  # the first one large, the other small
    control = told()
    control.set_figure(36, 36)  # nothing chosen: nothing beside it
    assert control.value.text() == "36"
    control.set_figure(None, 36)  # an average of no place
    assert control.value.text().endswith("of 36") and "None" not in control.value.text()


def test_a_list_says_how_many_places_each_value_still_gives():
    row = model.make([], "values", "L", "places", field="type", values=["Bar", "Café", "Hôtel", "Pub"])
    control, changes = controls.build(dict(row, chosen=["Café"]), None), []
    control.changed.connect(changes.append)
    control.set_counts([1200, 20, 0, 3])
    names = [control.values.item(index).text() for index in range(4)]
    assert names[1:] == ["Café (20)", "Hôtel (0)", "Pub (3)"] and names[0].startswith("Bar (1")
    muted = [control.values.item(index).data(QtCore.Qt.ItemDataRole.ForegroundRole) is not None for index in range(4)]
    assert muted == [False, False, True, False]
    assert not changes, "a count is no choice"
    control.set_counts([1, 2])  # of another list: the values changed meanwhile
    assert control.values.item(1).text() == "Café (20)"
    # What is ticked is named without its count, and the search reads the names alone
    control.values.item(3).setCheckState(QtCore.Qt.CheckState.Checked)
    control.flush()
    assert changes[-1]["chosen"] == ["Café", "Pub"]
    assert "(" not in control.field.toolTip()
    control._search("20")
    assert all(control.values.item(index).isHidden() for index in range(4))
