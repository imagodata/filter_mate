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


def test_a_layer_named_as_the_second_of_two_is_in_its_own_table(writer):
    names = [("one", "roads"), ("two", "roads"), ("three", "roads_2")]
    written_once = writer.tables_of(names, {"roads": {}, "roads_2": {}})  # native:package: one table for a name
    assert written_once == {"one": "roads", "two": "roads", "three": "roads_2"}
    assert writer.sole_tables(written_once) == {"three": "roads_2"}
    each = writer.tables_of(names, {"roads": {}, "roads_2": {}, "roads_2_2": {}})  # with a projection
    assert each == {"one": "roads", "two": "roads_2", "three": "roads_2_2"}


# --- what the file holds ----------------------------------------------------------------------------------------------


def test_the_values_and_the_ends_are_read_in_the_file(writer, gpkg):
    tables = writer.tables_written(gpkg, [("c", "communes"), ("q", 'a "b"'), ("away", "Roads")])
    assert tables == {"c": "Communes", "q": 'a "b"'}
    found = writer.read_domains(gpkg, tables, {
        ("c", "name", "values"): {"Albi", "Toulouse", None}, ("c", "People", "range"): set(),
        ("c", "People", "values"): {3, 40, 41}, ("c", "none", "range"): set(), ("q", "it's", "values"): {"x"},
        ("c", "no column", "values"): {"no column"}, ("away", "name", "values"): {"Albi"}})
    assert found == {("c", "name", "values"): {"Albi", None}, ("c", "People", "range"): (3, 40),
                     ("c", "People", "values"): {3, 40}, ("c", "none", "range"): (None, None),
                     ("q", "it's", "values"): {"x"}}


def test_an_infinite_number_is_no_end_of_a_range(writer, gpkg):
    conn = sqlite3.connect(gpkg)
    conn.executemany('UPDATE "Communes" SET none = ? WHERE fid = ?', [(1e999, 1), (-1e999, 2), (2.5, 3), (4, 4)])
    conn.commit()
    conn.close()
    assert writer.read_domains(gpkg, {"c": "Communes"}, {("c", "none", "range"): set()}) == {
        ("c", "none", "range"): (2.5, 4.0)}


def test_the_values_of_a_list_are_found_among_many_others(writer, gpkg):
    conn = sqlite3.connect(gpkg)
    conn.executemany('INSERT INTO "Communes" (name) VALUES (?)', [(f"n{number}",) for number in range(500)])
    conn.commit()
    conn.close()
    assert writer.read_domains(gpkg, {"c": "Communes"}, {("c", "name", "values"): {"n3", "n499", "gone"}}) == {
        ("c", "name", "values"): {"n3", "n499"}}


# --- the project ------------------------------------------------------------------------------------------------------


def _reads(layer_ids, wanted=()):
    """Panels m1, m2…: each a figure of its layer, and a list and a range of ``wanted`` ``(field, kind, options)``."""
    from core.modules import carried, kinds, model
    modules = []
    for number, layer_id in enumerate(layer_ids, 1):
        modules.append(dict(model.make_module(modules, f"P{number}"), rows=[]))
        for place, (field, kind, options) in enumerate([("", "stat", {}), *wanted], 1):
            base = {"id": f"m{number}.w{place}", "kind": kind, "layer_id": layer_id, "layer_name": "x", "field": field,
                    "title": ""}
            modules = model.with_row(modules, f"m{number}", kinds.get(kind).make(base, **options))
    return carried.Carried(modules=modules, known=carried.names_of(modules))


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


def _view(writer, meta, **options):
    layer_map = {f"l{number}": table for number, table in enumerate(meta)}
    hierarchy = {"type": "group", "name": "root", "children": [{"type": "layer", "layer_id": key} for key in layer_map]}
    root = ET.fromstring(writer._build_project_xml(  # nosec B314 - made here
        "Title", "3.44.0", "out.gpkg", layer_map, meta, hierarchy, **options))
    extent = root.find("mapcanvas/extent")
    return None if extent is None else [float(extent.findtext(side)) for side in ("xmin", "ymin", "xmax", "ymax")]


def test_the_map_opens_on_every_layer(writer):
    lambert = {"geom_type": "POINT", "authid": "EPSG:2154"}
    assert _view(writer, {"a": dict(lambert, extent=(100.0, 200.0, 300.0, 300.0)), "b": lambert,
                          "c": dict(lambert, extent=(150.0, 100.0, 200.0, 250.0))}) == [90, 90, 310, 310]
    assert _view(writer, {"a": lambert}) is None  # nothing in it: QGIS decides, as before
    assert _view(writer, {"a": dict(lambert, extent=(5.0, 6.0, 5.0, 6.0))}) == [-95, -94, 105, 106]  # one point
    degrees = _view(writer, {"a": {"geom_type": "POINT", "authid": "EPSG:4326", "extent": (5.0, 6.0, 5.0, 6.0)}})
    assert degrees == pytest.approx([4.999, 5.999, 5.001, 6.001])


def test_a_layer_of_another_projection_counts_where_the_project_sees_it(writer, monkeypatch):
    lambert = {"geom_type": "POINT", "authid": "EPSG:2154", "extent": (0.0, 0.0, 100.0, 100.0)}
    degrees = {"geom_type": "POINT", "authid": "EPSG:4326", "extent": (1.0, 43.0, 2.0, 44.0)}
    seen = {"EPSG:4326": (200.0, 0.0, 1100.0, 100.0), "EPSG:2154": (0.0, 0.0, 100.0, 100.0)}
    monkeypatch.setattr(writer, "_extent_in", lambda extent, source, target: seen[source["authid"]])
    assert _view(writer, {"a": lambert, "b": degrees}) == [-55, -55, 1155, 155]
    seen["EPSG:4326"] = None  # it cannot be told: the others say what to show
    assert _view(writer, {"a": lambert, "b": degrees}) == [-5, -5, 105, 105]


def test_the_extents_are_read_in_the_file(writer, tmp_path):
    path = str(tmp_path / "out.gpkg")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE gpkg_contents (table_name TEXT, data_type TEXT, min_x, min_y, max_x, max_y)")
    conn.executemany("INSERT INTO gpkg_contents VALUES (?, 'features', ?, ?, ?, ?)", [
        ("good", 1, 2.5, 3, 4), ("empty", None, None, None, None), ("wrong", 1e999, 0, -1e999, 0),
        ("turned", 3, 4, 1, 2)])
    conn.commit()
    conn.close()
    assert {table: meta.get("extent") for table, meta in writer._read_gpkg_metadata(path).items()} == {
        "good": (1, 2.5, 3, 4), "empty": None, "wrong": None, "turned": None}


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


def test_a_field_in_a_list_and_in_a_range_goes_as_both(writer, gpkg):
    wanted = [("people", "values", {"values": [3, 7, 40, 99]}),
              ("people", "range", {"minimum": 0, "maximum": 99, "integer": True})]
    for order in (wanted, wanted[::-1]):
        there, lost = writer.panels_of_the_file(gpkg, [("c", "Communes")], _reads(["c"], order))
        rows = {row["kind"]: row for row in there.modules[0]["rows"]}
        assert rows["values"]["values"] == [3, 7, 40] and (rows["range"]["low"], rows["range"]["high"]) == (3, 40)
        assert lost == 0


def test_panels_of_two_layers_in_one_table_do_not_go(writer, gpkg):
    names = [("c", "Communes"), ("d", "communes")]
    there, lost = writer.panels_of_the_file(gpkg, names, _reads(["c", "d"]))
    assert there.modules == [] and lost == 2


def test_a_widget_the_file_has_nothing_for_is_counted(writer, gpkg):
    panels = _reads(["c"], [("name", "values", {"values": ["Toulouse"]})])
    there, lost = writer.panels_of_the_file(gpkg, [("c", "Communes")], panels)
    assert [row["kind"] for row in there.modules[0]["rows"]] == ["stat"] and lost == 1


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


def test_panels_that_cannot_be_written_leave_the_groups(export, monkeypatch):
    from core.export import gpkg_layer_tree_writer as writer_module
    asked = []

    def written(*_paths, **options):
        asked.append(options["panels"] is not None)
        return options["panels"] is None
    monkeypatch.setattr(writer_module, "write_layer_tree_to_gpkg", written)
    _done, message, warnings = export.run(_panels(), with_panels=True, preserve_groups=True)
    assert asked == [True, False] and "with group structure" in message
    assert len(warnings) == 1 and "their groups" in warnings[0]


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
    _done, _message, warnings = export.run(_panels(), with_panels=True, zip_path="/tmp/out.zip")
    assert len(warnings) == 1 and "ZIP" in warnings[0]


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
