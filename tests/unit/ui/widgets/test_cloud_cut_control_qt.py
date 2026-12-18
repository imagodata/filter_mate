# -*- coding: utf-8 -*-
"""The section of a point cloud in a custom panel (``cloud_cut_control``), on real Qt widgets."""
import importlib
import os
import pathlib
import sys
import types
from typing import Any, NamedTuple

import numpy as np
import pytest

pytestmark = pytest.mark.unit
BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui"))
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_cloud_cut_control_qt_test"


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
        for later in ("ui.styles.mockup_design", "ui.widgets.cloud_cut_control"):
            importlib.import_module(f"{_PKG}.{later}")  # imported when they are first needed, with the real Qt here
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.row_controls"),
                importlib.import_module(f"{_PKG}.ui.widgets.cloud_cut_control"),
                importlib.import_module(f"{_PKG}.core.modules.cloud_cut"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, controls, cut_control, cloud_cut = _load()
BASE = dict(id="m1.w1", kind="cloud_cut", layer_id="c", layer_name="LiDAR", field="", title="Section")
COLORS = {2: "#aa5500", 5: "#00aa00"}


class Cut(NamedTuple):
    along: Any
    heights: Any
    codes: Any
    kept: Any
    length: float
    thinned: bool = False


def cut(codes=(2, 2, 5, 5, 6), kept=(True, True, True, True, True), length=150.0, thinned=False):
    """Five points along 150 m: two of the ground, two of the trees above it, one of a class the map gives no colour."""
    return Cut(np.array([0.0, 75.0, 75.0, 150.0, 30.0], "float32"), np.array([100.0, 101.0, 112.0, 115.0, 104.0], "float32"),
               np.array(codes, "int16"), np.array(kept, bool), length, thinned)


def shown(**changed):
    control = controls.build(cloud_cut.make_cloud_cut(dict(BASE), **changed))
    control.resize(300, 200)
    control.show()
    _APP.processEvents()
    return control


def read(control, found=None, **more):
    control.set_cut(dict({"cut": cut() if found is None else found, "colors": COLORS, "width": 2.0, "reading": False},
                         **more))
    _APP.processEvents()


def plain(label):
    return " ".join(label.text().replace(" ", " ").replace(" ", " ").split())


def drawn(control):
    return {name: shape.count() for name, shape in control.view.groups()}


def test_the_card_is_the_one_of_a_section():
    control = shown()
    assert isinstance(control, cut_control.CutControl)
    assert control.handle.value() == cloud_cut.STEPS // 2 and control.handle.maximum() == cloud_cut.STEPS
    assert control.view.height() == cut_control.CutView.HEIGHT and control.view.accessibleName()
    assert plain(control.said) == "" and control.start.text() == "" and control.note.isHidden()
    assert drawn(control) == {}
    control.close()


def test_it_says_how_many_points_over_which_width_and_how_long():
    control = shown()
    read(control)
    assert (control.start.text(), plain(control.said), plain(control.end)) == ("0 m", "5 points over 2 m wide", "150 m")
    read(control, cut(length=7.25), width=0.5)
    assert (plain(control.said), plain(control.end)) == ("5 points over 0.5 m wide", "7.2 m")
    read(control, Cut(*(np.array([], kind) for kind in ("float32", "float32", "int16", "bool")), 150.0))
    assert plain(control.said) == "No point over 2 m wide" and drawn(control) == {}
    one = Cut(np.array([3.0], "float32"), np.array([9.0], "float32"), np.array([2], "int16"), np.array([True]), 150.0)
    read(control, one)
    assert plain(control.said) == "1 point over 2 m wide"
    read(control, cut(thinned=True))
    assert plain(control.said) == "5 points drawn, not all, over 2 m wide"  # a number says what it counts
    control.close()


def test_each_class_is_drawn_in_its_colour_and_what_the_panel_leaves_in_grey():
    control = shown()
    read(control)
    assert drawn(control) == {"#aa5500": 2, "#00aa00": 2, cut_control.OTHER: 1}
    read(control, cut(kept=(False, False, True, True, False)))
    assert drawn(control) == {"": 3, "#00aa00": 2}
    assert [name for name, _points in control.view.groups()][0] == ""  # under the points kept
    read(control, cut(kept=(False,) * 5))
    assert drawn(control) == {"": 5}
    control.close()


def test_west_is_on_the_left_and_the_ground_at_the_bottom():
    control = shown()
    read(control, cut(codes=(2, 2, 2, 2, 2)))
    points = control.view.groups()[0][1]
    places = sorted((points.at(index).x(), points.at(index).y()) for index in range(points.count()))
    width, height = control.view.width(), control.view.height()
    assert places[0][0] == pytest.approx(1, abs=0.5) and places[-1][0] == pytest.approx(width - 1, abs=0.5)
    assert places[0][1] > places[-1][1]  # the lowest point, at the west end, is drawn under the highest
    assert all(0 <= y <= height for _x, y in places)
    control.resize(500, 200)
    _APP.processEvents()
    wider = control.view.groups()[0][1]
    assert max(wider.at(index).x() for index in range(wider.count())) > places[-1][0]  # drawn again at its width
    control.close()


def test_the_handle_reads_at_once_and_keeps_its_place_after_a_pause():
    control, asked, kept = shown(), [], []
    control.changed.connect(lambda widget: kept.append(widget["at"]))
    control.set_reader(lambda at: asked.append(at) or {"cut": cut(), "colors": COLORS, "width": 2.0})
    assert asked == [0.5] and plain(control.said) == "5 points over 2 m wide"
    control.handle.setValue(20)
    assert asked == [0.5] and kept == []  # a reading at a time, and nothing kept while it moves
    control.handle.setValue(30)
    assert control.flush() and asked == [0.5, 0.3] and kept == [0.3]
    control.handle.setValue(30)
    assert not control.flush() and asked == [0.5, 0.3]
    control.close()


def test_the_last_section_stays_while_the_next_one_is_read():
    control = shown()
    read(control)
    control.set_cut({"cut": None, "colors": COLORS, "width": 2.0, "reading": True})
    assert drawn(control) == {"#aa5500": 2, "#00aa00": 2, cut_control.OTHER: 1}
    assert plain(control.said) == "Reading the points…" and control.note.isHidden()
    control.set_cut({"cut": None, "colors": COLORS, "width": 2.0, "reading": False})
    assert drawn(control) == {} and not control.note.isHidden() and "could not be read" in control.note.text()
    control.close()


def test_a_cloud_that_cannot_be_read_says_why_and_its_handle_waits():
    control = shown()
    control.set_cut({"refusal": "QGIS is still indexing “LiDAR”."})
    assert not control.note.isHidden() and "indexing" in control.note.text() and not control.handle.isEnabled()
    read(control)
    assert control.note.isHidden() and control.handle.isEnabled()
    control.set_reader(lambda at: None)  # its cloud left the project
    assert drawn(control) == {} and plain(control.said) == "" and control.note.isHidden()
    control.close()


def test_the_wheel_moves_the_handle_once_it_is_used_only():
    control = shown()

    def wheel():
        place = control.handle.rect().center()
        event = QtGui.QWheelEvent(QtCore.QPointF(place), QtCore.QPointF(control.handle.mapToGlobal(place)),
                                  QtCore.QPoint(0, 0), QtCore.QPoint(0, 120), Qt.MouseButton.NoButton,
                                  Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(control.handle, event)
        return event.isAccepted()
    control.handle.clearFocus()
    assert not control.handle.hasFocus()
    assert not wheel() and control.handle.value() == cloud_cut.STEPS // 2  # a panel scrolled under the pointer
    control.handle.setFocus()
    control.activateWindow()
    _APP.processEvents()
    if control.handle.hasFocus():  # an offscreen window may not take it
        assert wheel() and control.handle.value() != cloud_cut.STEPS // 2
    control.close()
