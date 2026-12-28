# -*- coding: utf-8 -*-
"""Export writes the lines of EXPORTING that are ticked (decided by the user on 24/12/2026).

It read the fields, and ticked the line of each one that held something: the projection and the styles always do. The
other half: a project opened has its lines ticked again. The dock turned every key off when it closed the one before,
and nothing turned them on: the lines of a saved project were lost, unseen while Export ticked them by itself.
"""
import ast
import importlib
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_export_lines_test"


def _load():
    for name, path in ((_PKG, _ROOT), (_PKG + ".core", _ROOT / "core"),
                       (_PKG + ".core.domain", _ROOT / "core" / "domain"),
                       (_PKG + ".ui", _ROOT / "ui"), (_PKG + ".ui.managers", _ROOT / "ui" / "managers")):
        if name not in sys.modules:
            package = types.ModuleType(name)
            package.__path__ = [str(path)]
            sys.modules[name] = package
    return importlib.import_module(_PKG + ".ui.managers.export_dialog_manager")


manager = _load()
FORMAT, CRS, STYLES = "HAS_DATATYPE_TO_EXPORT", "HAS_PROJECTION_TO_EXPORT", "HAS_STYLES_TO_EXPORT"
FOLDER, ARCHIVE = "HAS_OUTPUT_FOLDER_TO_EXPORT", "HAS_ZIP_TO_EXPORT"


class Box:
    """A key of EXPORTING: ``told`` counts the signals a click would send."""

    def __init__(self, on=False):
        self.on, self.blocked, self.told = on, False, 0

    def isChecked(self):  # noqa: N802 - Qt name
        return self.on

    def setChecked(self, on):  # noqa: N802 - Qt name
        assert isinstance(on, bool)
        self.told += self.on != on and not self.blocked
        self.on = on

    def blockSignals(self, blocked):  # noqa: N802 - Qt name
        was, self.blocked = self.blocked, blocked
        return was


class Field:
    blocked = False

    def blockSignals(self, blocked):  # noqa: N802 - Qt name
        was, self.blocked = self.blocked, blocked
        return was


class List(Field):
    """The formats, or the kinds of styles: ``rows``, and the one shown."""

    enabled = False

    def __init__(self, *rows, shown=0):
        self.rows, self.index = rows, shown

    def count(self):
        return len(self.rows)

    def findText(self, text):  # noqa: N802 - Qt name
        return self.rows.index(text) if text in self.rows else -1

    def setCurrentIndex(self, index):  # noqa: N802 - Qt name
        self.index = index

    def currentText(self):  # noqa: N802 - Qt name
        return self.rows[self.index] if self.rows and self.index >= 0 else ""

    def setEnabled(self, enabled):  # noqa: N802 - Qt name
        self.enabled = enabled


class Line(Field):
    def __init__(self, shown=""):
        self.shown = shown

    def setText(self, shown):  # noqa: N802 - Qt name
        assert self.blocked
        self.shown = shown

    def text(self):
        return self.shown


class Crs:
    """A projection, by its WKT: "" and what is not one are not valid."""

    def __init__(self, wkt=""):
        self.wkt = wkt

    def isValid(self):  # noqa: N802 - QGIS name
        return self.wkt.startswith("PROJCRS")

    def toWkt(self):  # noqa: N802 - QGIS name
        return self.wkt


class Projection(Field):
    def __init__(self, wkt):
        self.shown = Crs(wkt)

    def setCrs(self, crs):  # noqa: N802 - Qt name
        assert self.blocked
        self.shown = crs

    def crs(self):
        return self.shown


@pytest.fixture(autouse=True)
def projections(monkeypatch):
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsCoordinateReferenceSystem", Crs, raising=False)


def make(ticked=(), **fields):
    shown = {FORMAT: List("ESRI Shapefile", "GPKG", shown=1), CRS: Projection("PROJCRS[other]"),
             STYLES: List("QML", "SLD"), FOLDER: Line(), ARCHIVE: Line()}
    shown.update(fields)
    parts = {"HAS_LAYERS_TO_EXPORT": {"WIDGET": Box()}, "BATCH_ZIP": {"WIDGET": Box()},
             "BATCH_OUTPUT_FOLDER": {"WIDGET": Box()}}
    for key, field in shown.items():
        parts[key] = {"WIDGET": Box(key in ticked)}
        parts[key[4:]] = {"WIDGET": field}
    dock = types.SimpleNamespace(widgets={"EXPORTING": parts}, project_props={"EXPORTING": {}},
                                 PROJECT=types.SimpleNamespace(crs=lambda: Crs("PROJCRS[this]")))
    return manager.ExportDialogManager(dock), dock


def boxes(dock):
    return {key for key, part in dock.widgets["EXPORTING"].items() if key.startswith("HAS_") and part["WIDGET"].on}


def test_a_line_that_is_not_ticked_is_left_out_whatever_its_field_shows():
    lines, dock = make(ticked=(FORMAT,), **{FOLDER: Line("/tmp/of/another/project"), ARCHIVE: Line("/tmp/a.zip")})
    lines.write_ticked_lines()
    assert boxes(dock) == {FORMAT}
    assert dock.project_props["EXPORTING"] == {
        FORMAT: True, "DATATYPE_TO_EXPORT": "GPKG", CRS: False, STYLES: False, FOLDER: False, ARCHIVE: False,
        "BATCH_OUTPUT_FOLDER": False, "BATCH_ZIP": False}


def test_the_batch_mode_of_a_line_that_is_not_ticked_is_left_out():
    lines, dock = make(ticked=(FORMAT, FOLDER), **{FOLDER: Line("/tmp/out")})
    dock.project_props["EXPORTING"] = {"BATCH_OUTPUT_FOLDER": True, "BATCH_ZIP": True}
    lines.write_ticked_lines()
    held = dock.project_props["EXPORTING"]
    assert held["BATCH_OUTPUT_FOLDER"] is True and held["BATCH_ZIP"] is False


def test_export_says_when_the_options_changed():
    lines, _dock = make(ticked=(FORMAT,))
    assert lines.write_ticked_lines() is True  # they are saved then, as at a click on a line
    assert lines.write_ticked_lines() is False


def test_a_format_the_list_does_not_have_stays_the_one_asked():
    """Asked by the agent: another one was written, and nothing said so."""
    lines, dock = make(ticked=(FORMAT,), **{FORMAT: List("GPKG", shown=-1)})
    dock.project_props["EXPORTING"] = {FORMAT: True, "DATATYPE_TO_EXPORT": "LIBKML"}
    lines.write_ticked_lines()
    assert dock.project_props["EXPORTING"]["DATATYPE_TO_EXPORT"] == "LIBKML"


def test_a_ticked_line_is_written_as_its_field_shows_it_now():
    lines, dock = make(ticked=(FORMAT, CRS, STYLES, FOLDER), **{FOLDER: Line(" /tmp/out ")})
    dock.project_props["EXPORTING"] = {"DATATYPE_TO_EXPORT": "ESRI Shapefile", "PROJECTION_TO_EXPORT": "EPSG:2154",
                                       "OUTPUT_FOLDER_TO_EXPORT": "/tmp/before"}
    lines.write_ticked_lines()
    held = dock.project_props["EXPORTING"]
    assert all(held[key] for key in (FORMAT, CRS, STYLES, FOLDER)) and held[ARCHIVE] is False
    assert (held["DATATYPE_TO_EXPORT"], held["PROJECTION_TO_EXPORT"], held["STYLES_TO_EXPORT"],
            held["OUTPUT_FOLDER_TO_EXPORT"]) == ("GPKG", "PROJCRS[other]", "QML", "/tmp/out")


def test_a_folder_wiped_from_its_field_is_not_the_one_of_before():
    lines, dock = make(ticked=(FORMAT, FOLDER))
    dock.project_props["EXPORTING"] = {"OUTPUT_FOLDER_TO_EXPORT": "/tmp/before"}
    lines.write_ticked_lines()
    assert dock.project_props["EXPORTING"]["OUTPUT_FOLDER_TO_EXPORT"] == ""


def test_nothing_is_written_without_a_format_so_its_line_is_ticked():
    lines, dock = make()
    lines.write_ticked_lines()
    held, part = dock.project_props["EXPORTING"], dock.widgets["EXPORTING"]
    assert held[FORMAT] is True and held["DATATYPE_TO_EXPORT"] == "GPKG" and boxes(dock) == {FORMAT}
    assert part["DATATYPE_TO_EXPORT"]["WIDGET"].enabled is True  # a ticked line has a field that can be used
    assert part[FORMAT]["WIDGET"].told == 0  # its signal puts the field back to its default


def test_a_project_that_opens_has_its_lines_ticked():
    lines, dock = make(ticked=(ARCHIVE,), **{ARCHIVE: Line("/of/the/other.zip")})
    dock.project_props["EXPORTING"] = {
        "HAS_LAYERS_TO_EXPORT": True, FORMAT: True, "DATATYPE_TO_EXPORT": "ESRI Shapefile", STYLES: True,
        "STYLES_TO_EXPORT": "SLD", CRS: True, "PROJECTION_TO_EXPORT": "PROJCRS[saved]", FOLDER: True,
        "OUTPUT_FOLDER_TO_EXPORT": "/of/this", "BATCH_OUTPUT_FOLDER": True}
    lines.tick_lines_of_project()
    parts = dock.widgets["EXPORTING"]
    assert boxes(dock) == {"HAS_LAYERS_TO_EXPORT", FORMAT, STYLES, CRS, FOLDER}
    assert [parts[key]["WIDGET"].currentText() for key in ("DATATYPE_TO_EXPORT", "STYLES_TO_EXPORT")] == [
        "ESRI Shapefile", "SLD"]
    assert parts["PROJECTION_TO_EXPORT"]["WIDGET"].crs().toWkt() == "PROJCRS[saved]"
    assert parts["OUTPUT_FOLDER_TO_EXPORT"]["WIDGET"].text() == "/of/this"
    assert parts["ZIP_TO_EXPORT"]["WIDGET"].text() == "" and parts["BATCH_OUTPUT_FOLDER"]["WIDGET"].on
    assert not any(part["WIDGET"].told for key, part in parts.items() if key.startswith(("HAS_", "BATCH_")))


def test_a_line_that_is_not_ticked_shows_nothing_of_the_project_before():
    """Ticked next, it would have written in the folder of the other project, in its projection: and its option says the
    same as its field, or the field jumped to it at the next refresh."""
    lines, dock = make(**{FOLDER: Line("/of/the/other"), FORMAT: List("ESRI Shapefile", "GPKG", shown=0)})
    dock.project_props["EXPORTING"] = {"PROJECTION_TO_EXPORT": "PROJCRS[other]", "BATCH_ZIP": True}
    lines.tick_lines_of_project()
    parts, held = dock.widgets["EXPORTING"], dock.project_props["EXPORTING"]
    assert boxes(dock) == set() and parts["OUTPUT_FOLDER_TO_EXPORT"]["WIDGET"].text() == ""
    assert parts["PROJECTION_TO_EXPORT"]["WIDGET"].crs().toWkt() == held["PROJECTION_TO_EXPORT"] == "PROJCRS[this]"
    assert parts["DATATYPE_TO_EXPORT"]["WIDGET"].currentText() == held["DATATYPE_TO_EXPORT"] == "GPKG"
    assert held["BATCH_ZIP"] is False


@pytest.mark.parametrize("key, option, value", [
    (CRS, "PROJECTION_TO_EXPORT", ""), (CRS, "PROJECTION_TO_EXPORT", "not one"),
    (FOLDER, "OUTPUT_FOLDER_TO_EXPORT", ""), (ARCHIVE, "ZIP_TO_EXPORT", None)])
def test_a_line_whose_value_says_nothing_is_not_ticked(key, option, value):
    """Ticked, it kept the field of the project before: Export wrote in its projection."""
    lines, dock = make(ticked=(key,), **{FOLDER: Line("/of/the/other"), ARCHIVE: Line("/of/the/other.zip")})
    dock.project_props["EXPORTING"] = {key: True, option: value}
    lines.tick_lines_of_project()
    lines.write_ticked_lines()
    held = dock.project_props["EXPORTING"]
    assert held[key] is False and "other" not in str(held[option]) and boxes(dock) == {FORMAT}


@pytest.mark.parametrize("read", [True, False], ids=["read", "not yet"])
def test_the_panel_opened_on_a_project_keeps_the_projection_it_holds(read):
    """QGIS started with a project: its lines were read, « EPSG:4326 » shown, then the panel put the projection of the
    project in the field, whose signal wrote it over (27/12/2026, with the profile of 5.1.4)."""
    path = _ROOT / "filter_mate_dockwidget.py"
    dock_class = next(node for node in ast.parse(path.read_text(encoding="utf-8")).body
                      if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    method = next(node for node in dock_class.body if getattr(node, "name", "") == "manage_interactions")
    namespace = {"logger": MagicMock(), "QgsCoordinateReferenceSystem": MagicMock(), "QgsVectorLayer": MagicMock}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)  # nosec B102
    field, dock = MagicMock(), MagicMock(_export_lines_due=not read)
    dock.widgets = {"EXPORTING": {"PROJECTION_TO_EXPORT": {"WIDGET": field}}}
    namespace["manage_interactions"](dock)
    assert [call.args for call in field.setCrs.call_args_list] == ([] if read else [(dock.PROJECT.crs(),)])
