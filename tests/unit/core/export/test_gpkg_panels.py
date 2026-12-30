# -*- coding: utf-8 -*-
"""The project a GeoPackage export writes holds the panels that read its layers (core/modules/carried.py)."""
import json
import sqlite3
from unittest.mock import MagicMock
from xml.etree import ElementTree as ET

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def writer():
    from core.export import gpkg_layer_tree_writer
    return gpkg_layer_tree_writer


@pytest.fixture
def gpkg(tmp_path):
    """Two layers, « Communes » and « a "b" » (a name to quote), and what their fields hold."""
    path = str(tmp_path / "out.gpkg")
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT);
        INSERT INTO gpkg_contents VALUES ('Communes', 'features'), ('a "b"', 'attributes');
        CREATE TABLE "Communes" (fid INTEGER PRIMARY KEY, name TEXT, people INTEGER, none REAL);
        INSERT INTO "Communes" (name, people) VALUES ('Albi', 40), ('Gaillac', 3), ('Albi', NULL), (NULL, 7);
        CREATE TABLE "a ""b""" (fid INTEGER PRIMARY KEY, "it's" TEXT);
        INSERT INTO "a ""b""" ("it's") VALUES ('x');''')
    conn.commit()
    conn.close()
    return path


# --- which table holds which layer ----------------------------------------------------------------------------------


def test_the_layers_of_one_name_are_in_the_tables_the_export_gave_them(writer):
    names = [("one", "roads"), ("two", "Roads"), ("three", "roads"), ("four", "gone")]
    meta = {"roads": {}, "Roads_2": {}, "roads_3": {}}
    assert writer.tables_of(names, meta) == {"one": "roads", "two": "Roads_2", "three": "roads_3"}


def test_a_layer_is_not_said_to_be_in_the_table_of_another_name(writer):
    assert writer.tables_of([("one", "roads"), ("two", "roads_2")], {"roads": {}, "roads_2": {}}) == {
        "one": "roads", "two": "roads_2"}


def test_one_table_for_two_layers_is_that_of_neither(writer):
    tables = writer.tables_of([("one", "roads"), ("two", "roads"), ("three", "rail")], {"roads": {}, "rail": {}})
    assert tables == {"one": "roads", "two": "roads", "three": "rail"}  # the tree shows them all, as before
    assert writer.sole_tables(tables) == {"three": "rail"}


# --- what the file holds ----------------------------------------------------------------------------------------------


def test_the_values_and_the_ends_are_read_in_the_file(writer, gpkg):
    names = [("c", "communes"), ("q", 'a "b"')]
    found = writer.read_domains(gpkg, names, {
        ("c", "name"): "values", ("c", "People"): "range", ("c", "none"): "range", ("q", "it's"): "values",
        ("c", "no column"): "values", ("away", "name"): "values"}, 50)
    assert set(found.pop(("c", "name"))) == {"Albi", "Gaillac", None}
    assert found == {("c", "People"): (3, 40), ("c", "none"): (None, None), ("q", "it's"): ["x"]}


def test_a_list_with_more_values_than_it_may_hold_is_not_read(writer, gpkg):
    assert writer.read_domains(gpkg, [("c", "Communes")], {("c", "name"): "values"}, 2) == {("c", "name"): None}
    assert len(writer.read_domains(gpkg, [("c", "Communes")], {("c", "name"): "values"}, 3)["c", "name"]) == 3


# --- the project ------------------------------------------------------------------------------------------------------


def _panels(layer_id="c", links=()):
    from core.modules import carried, kinds, model
    module = model.make_module([], "Démo <&>")
    row = kinds.get("stat").make({"id": "m1.w1", "kind": "stat", "layer_id": layer_id, "layer_name": "x", "field": "",
                                  "title": "Où"})
    modules = model.with_row([module], "m1", row)
    return carried.Carried(modules=modules, known=carried.names_of(modules), direct=True, links=tuple(links))


def _project(writer, layer_map, **options):
    hierarchy = {"type": "group", "name": "root", "children": [{"type": "layer", "layer_id": key} for key in layer_map]}
    text = writer._build_project_xml("Title", "3.44.0", "out.gpkg", layer_map, {
        table: {"geom_type": "POINT", "authid": "EPSG:2154"} for table in layer_map.values()}, hierarchy, **options)
    return ET.fromstring(text)  # nosec B314 - made here


def test_the_panels_are_kept_as_filtermate_keeps_them_in_a_project(writer):
    from core.modules import model
    from core.modules.facets import Link
    root = _project(writer, {"c": "Communes", "p": "Parcels"}, panels=_panels(
        links=[Link("c", "id", "p", "commune"), Link("c", "id", "away", "commune")]))
    ids = {layer.findtext("layername"): layer.findtext("id") for layer in root.iter("maplayer")}
    scope = root.find("properties/FilterMate")
    assert {entry.tag: entry.get("type") for entry in scope} == {"modules": "QString", "filter_directly": "bool"}
    assert scope.findtext("filter_directly") == "true"
    module, = model.parse(scope.findtext("modules"))[0]
    assert module["title"] == "Démo <&>"
    assert (module["rows"][0]["layer_id"], module["rows"][0]["layer_name"]) == (ids["Communes"], "Communes")
    relation, = root.findall("relations/relation")
    assert (relation.get("referencedLayer"), relation.get("referencingLayer")) == (ids["Communes"], ids["Parcels"])
    assert dict(relation.find("fieldRef").attrib) == {"referencedField": "id", "referencingField": "commune"}


@pytest.mark.parametrize("options", [{}, {"panels": None}])
def test_without_panels_the_project_is_as_before(writer, options):
    root = _project(writer, {"c": "Communes"}, **options)
    assert root.find("properties/FilterMate") is None and root.find("relations") is None


def test_panels_whose_layer_shares_its_table_do_not_go(writer):
    root = _project(writer, {"c": "Communes", "d": "Communes"}, panels=_panels())
    assert root.find("properties/FilterMate") is None and len(list(root.iter("maplayer"))) == 2


def test_the_layers_out_of_their_groups_keep_their_order(writer):
    layer = [{"type": "layer", "layer_id": name} for name in "abc"]
    tree = {"type": "group", "name": "root", "children": [
        layer[0], {"type": "group", "name": "G", "children": [{"type": "group", "name": "H", "children": [layer[1]]}]},
        layer[2]]}
    assert writer._layers_in_order(tree) == layer


# --- the export ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def export(monkeypatch, tmp_path):
    """``_export_gpkg`` with its writer and its reading of the panels replaced: what was written, in order."""
    from core.export import gpkg_layer_tree_writer as writer_module
    from core.tasks.export_handler import ExportHandler
    handler, done = ExportHandler(), []

    def written(*paths, **options):
        done.append(("project", options))
        return export.written

    def zipped(*_paths):
        done.append(("zip", None))
        return True

    export = MagicMock(written=True)
    monkeypatch.setattr(writer_module, "write_layer_tree_to_gpkg", written)
    project = MagicMock()
    project.title.return_value = "Tarn"
    exporter = MagicMock()
    exporter.export_to_gpkg.return_value = MagicMock(success=True)

    def run(panels=None, **options):
        monkeypatch.setattr(handler, "_panels_for", lambda *_args: panels)
        handler._last_warnings, done[:] = [], []
        ok, message, _details = handler._export_gpkg(
            [{"layer_id": "c", "layer_name": "Communes"}], str(tmp_path / "out.gpkg"), False,
            options.pop("zip_path", None), project, exporter, MagicMock(create_zip_archive=zipped), str, **options)
        assert ok
        return list(done), message, list(handler._last_warnings)

    export.run, export.handler = run, handler
    return export


def test_the_project_is_in_the_file_before_the_archive_takes_it(export):
    panels = _panels()
    done, message, warnings = export.run(panels, with_panels=True, zip_path="/tmp/out.zip")
    assert [what for what, _options in done] == ["project", "zip"]
    assert done[0][1]["panels"] is panels and done[0][1]["groups"] is False
    assert "with its panels" in message and warnings == []


def test_the_groups_alone_are_written_as_before(export):
    done, message, _warnings = export.run(preserve_groups=True)
    assert [what for what, _options in done] == ["project"]
    assert done[0][1]["panels"] is None and done[0][1]["groups"] is True and "with group structure" in message


def test_no_project_without_groups_nor_panels(export):
    done, message, warnings = export.run()
    assert done == [] and "To open" not in message and warnings == []
    done, message, _warnings = export.run(None, with_panels=True)  # asked for, and none reads what was exported
    assert done == [] and "To open" not in message


def test_a_project_that_cannot_be_written_is_said(export):
    export.written = False
    _done, message, warnings = export.run(_panels(), with_panels=True)
    assert "To open" not in message and len(warnings) == 1 and "not written" in warnings[0]


def test_a_main_thread_that_does_not_answer_leaves_the_project_to_the_end(export, monkeypatch):
    from core.tasks import export_handler

    def busy(*_args):
        raise TimeoutError
    monkeypatch.setattr(export_handler, "_on_main_thread", busy)
    done, message, warnings = export.run(_panels(), with_panels=True)
    assert done == [] and warnings == [] and "with its panels" in message
    assert export.handler._pending_layer_tree_write["groups"] is False
    assert export.handler._pending_layer_tree_write["panels"].modules


@pytest.mark.parametrize("asked, datatype, wanted", [
    (True, "GPKG", True), (True, "ESRI Shapefile", False), (True, "KML", False), (False, "GPKG", False)])
def test_the_panels_go_in_a_geopackage_only(asked, datatype, wanted):
    from core.export.export_validator import validate_export_parameters
    result = validate_export_parameters({"task": {
        "EXPORTING": {"HAS_LAYERS_TO_EXPORT": True, "HAS_DATATYPE_TO_EXPORT": True, "DATATYPE_TO_EXPORT": datatype,
                      "HAS_OUTPUT_FOLDER_TO_EXPORT": True, "OUTPUT_FOLDER_TO_EXPORT": "/tmp/out",
                      "HAS_PANELS_IN_EXPORT": asked},
        "layers": [{"layer_name": "x"}]}})
    assert result.valid and result.with_panels is wanted


def test_the_entry_is_one_json_text(writer):
    text = _project(writer, {"c": "Communes"}, panels=_panels()).findtext("properties/FilterMate/modules")
    assert json.loads(text)["modules"][0]["applied"] == {}
