# -*- coding: utf-8 -*-
"""The classes of a point cloud in a custom panel, drawn as in EXPLORING (``ClassesControl``), on real Qt widgets."""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit
BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui, QtTest = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui", "QtTest"))
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_cloud_classes_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for suffix in ("", ".core", ".core.modules", ".adapters", ".adapters.qgis", ".filtermate_core",
                       ".filtermate_core.domain", ".ui", ".ui.widgets", ".ui.styles", ".ui.widgets.coverage_panels"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        for later in ("adapters.qgis.point_cloud_classes", "ui.styles.mockup_design"):
            importlib.import_module(f"{_PKG}.{later}")  # imported when they are first needed, with the real Qt here
        return app, importlib.import_module(f"{_PKG}.ui.widgets.row_controls"), importlib.import_module(
            f"{_PKG}.core.modules.widget_types")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, controls, widget_types = _load()
ROLE = int(Qt.ItemDataRole.UserRole)


def classes(chosen=None):
    row = widget_types.make_values(dict(id="m1.w1", kind="values", layer_id="lidar", layer_name="LiDAR",
                                        field="Classification", title="Classes"), values=[6, 2, 5, 1], coding="las")
    if chosen is not None:
        row["chosen"] = list(chosen)
    control = controls.build(row)
    control.resize(300, 300)
    control.show()
    _APP.processEvents()
    return control


def rows(control):
    """``[(code, name, count written, kept)]``."""
    listed = control.values
    return [(listed.item(row).data(ROLE), listed.item(row).data(ROLE + 3), listed.item(row).data(ROLE + 4),
             listed.item(row).checkState() == Qt.CheckState.Checked) for row in range(listed.count())]


def click(control, code):
    listed = control.values
    item = next(listed.item(row) for row in range(listed.count()) if listed.item(row).data(ROLE) == code)
    QtTest.QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                            listed.visualItemRect(item).center())
    control.flush()


def test_the_classes_of_a_cloud_are_rows_named_as_in_exploring():
    control = classes()
    assert isinstance(control, controls.ClassesControl) and isinstance(control.values, controls.ClassRows)
    assert [(code, name) for code, name, _said, _kept in rows(control)] == [
        (1, "Unclassified"), (2, "Ground"), (5, "High vegetation"), (6, "Building")]
    assert control.field is None and control.search is None  # in view, not in a field
    assert not any(kept for *_rest, kept in rows(control))  # all of them: nothing is chosen
    control.close()


def test_a_list_of_plain_values_keeps_its_boxes():
    row = widget_types.make_values(dict(id="m1.w2", kind="values", layer_id="lidar", layer_name="LiDAR",
                                        field="ReturnNumber", title="Returns"), values=[1, 2])
    control = controls.build(row)
    assert type(control) is controls.ValuesControl and not isinstance(control.values, controls.ClassRows)
    control.close()


def test_a_click_keeps_one_class_the_last_left_is_all_of_them():
    control, said = classes(), []
    control.changed.connect(said.append)
    click(control, 6)
    assert control.widget["chosen"] == [6] and said[-1]["chosen"] == [6]
    assert [code for code, *_rest, kept in rows(control) if kept] == [6]
    click(control, 2)
    assert sorted(control.widget["chosen"]) == [2, 6]
    click(control, 6)
    click(control, 2)
    assert control.widget["chosen"] == [1, 2, 5, 6] and said[-1]["chosen"] == [1, 2, 5, 6]
    assert not any(kept for *_rest, kept in rows(control))
    control.close()


def test_a_choice_saved_is_shown_tinted():
    control = classes(chosen=[2, 5])
    assert [code for code, *_rest, kept in rows(control) if kept] == [2, 5]
    control.close()


def test_the_points_of_each_class_give_its_bar_and_its_count():
    control = classes()
    control.set_bars({1: 2700, 2: 39_700, 5: 67_400, 6: 12_200})
    assert [said for _code, _name, said, _kept in rows(control)] == ["2.7 k", "39.7 k", "67.4 k", "12.2 k"]
    assert control.values.most() == 67_400
    assert "39,700" in control.values.item(1).toolTip() or "39 700" in control.values.item(1).toolTip() \
        or "39 700" in control.values.item(1).toolTip()
    control.set_bars(None)  # QGIS read a sample of the cloud: no count to show
    assert [said for _code, _name, said, _kept in rows(control)] == ["", "", "", ""] and control.values.most() == 0
    control.close()


def test_a_count_changes_no_choice():
    control, said = classes(chosen=[2]), []
    control.changed.connect(said.append)
    control.set_bars({1: 1, 2: 2, 5: 3, 6: 4})
    control.set_colors(["#111111", None, "#333333", "#444444"])
    _APP.processEvents()
    assert not control.flush() and not said and control.widget["chosen"] == [2]
    control.close()


def test_its_colours_are_those_of_the_map_else_those_of_exploring():
    from importlib import import_module
    colors = import_module(controls.__name__.rsplit(".", 1)[0] + ".class_colors")
    control = classes()
    control.set_colors(["#123456", None, "#abcdef", None])
    assert [control.values.item(row).data(ROLE + 2) for row in range(4)] == [
        "#123456", colors.class_color(2), "#abcdef", colors.class_color(6)]
    control.set_colors(None)  # a cloud drawn by its elevation
    assert [control.values.item(row).data(ROLE + 2) for row in range(4)] == [colors.class_color(code)
                                                                            for code in (1, 2, 5, 6)]
    control.close()


def test_no_class_kept_is_stored_as_all_of_them():
    row = widget_types.make_values(dict(id="m1.w1", kind="values", layer_id="lidar", layer_name="LiDAR",
                                        field="Classification", title="Classes"), values=[2, 6], coding="las")
    stored = widget_types.clean_values(dict(row, chosen=[]), dict(row))
    assert stored["coding"] == "las" and stored["chosen"] == [2, 6]
    plain = dict(row)
    plain.pop("coding")
    assert widget_types.clean_values(dict(plain, chosen=[]), dict(plain))["chosen"] == []  # a list of values: none


def test_select_all_is_none_kept_and_the_next_click_keeps_one():
    """« Select all » of the menu checks every row: that is all the classes, drawn as the list draws them once built
    again, and the next click keeps one class instead of leaving one out."""
    control = classes(chosen=[2])
    listed = control.values
    blocked = listed.blockSignals(True)
    for row in range(listed.count()):
        listed.item(row).setCheckState(Qt.CheckState.Checked)
    listed.blockSignals(blocked)
    control._on_values()  # what the menu calls once its rows are checked
    assert control.widget["chosen"] == [1, 2, 5, 6]
    assert not any(kept for *_rest, kept in rows(control))
    click(control, 2)
    assert control.widget["chosen"] == [2]
    control.close()


def test_in_a_taller_tile_more_classes_show_those_it_scrolled_to_and_the_dock_is_as_before():
    """A tile of the panels window (ui/layout/panels_board.py) offers its height: whole rows, as many as it hides."""
    codes = list(range(1, 15))
    row = widget_types.make_values(dict(id="m1.w1", kind="values", layer_id="lidar", layer_name="LiDAR",
                                        field="Classification", title="Classes"), values=codes, coding="las")
    control = controls.build(row)
    control.resize(300, 600)
    control.show()
    _APP.processEvents()
    rows, step = controls.ClassRows, control.values
    from_class_rows = importlib.import_module(f"{_PKG}.ui.widgets.class_rows")
    line, most = from_class_rows.ROW, from_class_rows.MOST_ROWS
    natural = step.height()
    assert isinstance(step, rows) and control.unseen_height() == (len(codes) - most) * line
    assert control.more_height() == 0  # the dock gives it nothing more (ui/widgets/panel_room.py)
    assert control.offer_height(2 * line + 5) == 2 * line == control.taken_height()
    # What it hides with nothing offered, whatever it was offered: a page laid out again keeps the height of its tile
    assert step.height() == natural + 2 * line and control.unseen_height() == (len(codes) - most) * line
    assert control.offer_height(100 * line) == (len(codes) - most) * line and step.hidden() == 0
    assert control.unseen_height() == (len(codes) - most) * line
    assert control.offer_height(-40) == 0 and step.height() == natural  # a lower tile: it scrolls, as before
    control.deleteLater()
