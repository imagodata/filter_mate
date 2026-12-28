# -*- coding: utf-8 -*-
"""What a filter task says of a result that is not exact (2026-12-27).

A distance drawn in EPSG:3857 is short by a third at 45° of latitude and the counts were written as exact ones. The task
notes it for the layers it filtered (``_note_result``, ``_write_result_notes``), as they are drawn by their engine. The
methods are extracted from filter_task.py with ast, the plugin module itself is never imported.
"""
import ast
import sys
import types
from pathlib import Path
from typing import Optional

import pytest

pytestmark = pytest.mark.unit

PLUGIN_ROOT = Path(__file__).resolve().parents[4]
_METHODS = ("_note_result", "_write_result_notes", "_follow_written_filters", "_distance_note", "_distance_crs",
            "prepare_spatialite_source_geom", "prepare_ogr_source_geom")
SHORT = (0.5, 0.71)
AROUND = 500.0, [], "the extent of the choice"


class _Crs:
    def __init__(self, authid):
        self._authid = authid

    def authid(self):
        return self._authid

    toWkt = authid  # noqa: N815 - QGIS name

    def isGeographic(self):  # noqa: N802 - QGIS name
        return self._authid == "EPSG:4326"


class _Layer:
    def __init__(self, layer_id, provider="ogr", crs="EPSG:4326", subset="old"):
        self.provider, self._crs, self._id, self.subset = provider, _Crs(crs), layer_id, subset

    def id(self):
        return self._id

    def crs(self):
        return self._crs

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset


@pytest.fixture
def world(monkeypatch):
    """``(make a task, the notes written {layer id: (filter, why)}, where the distance was measured)``."""
    package, noted, measured = "fm_result_notes_test", {}, []
    for name in ("", ".core", ".core.tasks", ".core.geometry", ".adapters", ".adapters.qgis"):
        module = types.ModuleType(package + name)
        module.__path__ = []
        monkeypatch.setitem(sys.modules, module.__name__, module)
    crs_utils = types.ModuleType(package + ".core.geometry.crs_utils")
    crs_utils.approximate_ground = lambda crs, extent, extent_crs: measured.append(
        (crs.authid(), extent, extent_crs.authid())) or (SHORT if crs.authid() == "EPSG:3857" else None)
    notes = types.ModuleType(package + ".adapters.qgis.result_notes")
    notes.approximate_distance_text = lambda crs, ground: f"{crs.authid()} {ground}"
    notes.note_result = lambda layer, expression, why: noted.update({layer.id(): (expression, why)}) if why else None
    notes.result_note = lambda layer: getattr(layer, "note", "")
    for module in (crs_utils, notes):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setitem(sys.modules, "qgis.core", types.SimpleNamespace(QgsCoordinateReferenceSystem=_Crs))
    tree = ast.parse((PLUGIN_ROOT / "core" / "tasks" / "filter_task.py").read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterEngineTask")
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in _METHODS]
    assert len(methods) == len(_METHODS)
    holder = ast.ClassDef(name="_Task", bases=[], keywords=[], body=methods, decorator_list=[])
    namespace = {"__package__": package + ".core.tasks", "__name__": package + ".core.tasks.filter_task",
                 "provider_key_of": lambda layer: layer.provider, "QGIS_PROVIDER_POSTGRES": "postgres",
                 "Optional": Optional, "ogr_executor": None, "OGR_EXECUTOR_AVAILABLE": True}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[holder], type_ignores=[])), "filter_task.py", "exec"),
         namespace)

    def task(source=None, drawn_in="EPSG:3857", around=AROUND, action="filter", operator=None, engines=None, expression=""):
        made = namespace["_Task"]()
        made.source_layer = source or _Layer("places")
        made.source_crs, made.source_layer_crs_authid = made.source_layer.crs(), drawn_in
        made.has_to_reproject_source_layer = drawn_in != made.source_crs.authid()
        made.task_action, made._drawn_around, made._result_notes, made._distance_notes = action, around, [], {}
        made._get_combine_operator, made.param_buffer_expression = lambda: operator, expression
        made.task_parameters, made.said = {"actual_backends": engines or {}}, []
        made._store_warning_message = made.said.append
        return made
    return task, noted, measured


def _filters(*layers):
    return [(layer, "new") for layer in layers]


def test_the_layers_filtered_by_a_short_distance_are_noted_and_not_their_source(world):
    make, noted, measured = world
    task = make()
    task._write_result_notes(_filters(task.source_layer, _Layer("shops"), _Layer("roads")))
    assert noted == {"shops": ("new", f"EPSG:3857 {SHORT}"), "roads": ("new", f"EPSG:3857 {SHORT}")}
    assert measured == [("EPSG:3857", "the extent of the choice", "EPSG:4326")]  # once for the two layers (2026-12-28)


@pytest.mark.parametrize("change", [{"drawn_in": "EPSG:32631"}, {"around": (0.0, [], None)}, {"action": "unfilter"}],
                         ids=["a zone", "no distance", "not a filter"])
def test_what_is_exact_is_not_noted(world, change):
    make, noted, _measured = world
    make(**change)._write_result_notes(_filters(_Layer("shops")))
    assert noted == {}


@pytest.mark.parametrize("operator, said", [("AND", ["new reason", "of before"]), ("OR", ["new reason", "of before"]),
                                            ("AND NOT", ["new reason", "of before"]), (None, ["new reason"])])
def test_a_result_read_through_the_one_of_before_keeps_its_reason(world, operator, said):
    """2026-12-28: « Refine » reads what the filter of before shows and writes the keys it finds alone: the « ≈ » of
    that filter went, though its features were still chosen by a distance too short."""
    make, noted, _measured = world
    task, shops = make(drawn_in="EPSG:32631", operator=operator), _Layer("shops")
    shops.note = "of before"
    task._note_result("new reason")
    task._write_result_notes(_filters(shops))
    assert noted == {"shops": ("new", "\n".join(said))}


def test_a_filter_the_provider_writes_otherwise_keeps_its_note(world):
    """A type cast of PostgreSQL. One that was refused, or that a timer sets later, has the filter of before still."""
    make, noted, _measured = world
    layers = {name: _Layer(name) for name in ("shops", "refused", "later", "roads")}
    task = make()
    task._write_result_notes(_filters(*layers.values()))
    layers["shops"].subset, layers["roads"].subset = "new::text", "new"
    noted.clear()
    task._follow_written_filters(["refused", "later"])
    assert noted == {"shops": ("new::text", f"EPSG:3857 {SHORT}")}
    exact = make(drawn_in="EPSG:32631")
    exact._write_result_notes(_filters(layers["shops"]))
    noted.clear()
    exact._follow_written_filters([])
    assert noted == {}


@pytest.mark.parametrize("source, target, drawn", [
    (("postgres", "EPSG:4326"), "EPSG:4326", None),  # on the geography
    (("postgres", "EPSG:4326"), "EPSG:3857", "EPSG:3857"),  # in the metres of the target
    (("ogr", "EPSG:4326"), "EPSG:4326", "EPSG:32631"),  # where the task reprojected the source
    (("postgres", "EPSG:2154"), "EPSG:4326", "EPSG:2154")])
def test_postgresql_draws_where_its_sql_draws(world, source, target, drawn):
    """``PostgreSQLSqlBuilder._source_in_target_srid``."""
    make, _noted, measured = world
    places = _Layer("places", *source)
    task = make(places, "EPSG:2154" if source[1] == "EPSG:2154" else "EPSG:32631")
    task._distance_note(_Layer("shops", "postgres", target))
    assert [crs for crs, *_rest in measured] == ([drawn] if drawn else [])


@pytest.mark.parametrize("engine, drawn", [("ogr", "EPSG:32631"), ("memory", "EPSG:32631"), ("postgresql", "EPSG:3857"),
                                           (None, "EPSG:3857")])
def test_the_distance_is_that_of_the_engine_that_filtered(world, engine, drawn):
    """2026-12-28: a layer of PostgreSQL filtered by the OGR engine (no psycopg2, another database, a fallback) was
    noted for the CRS of the layer, where nothing was drawn."""
    make, _noted, measured = world
    task = make(drawn_in="EPSG:32631", engines={"shops": engine} if engine else {})
    task._distance_note(_Layer("shops", "postgres", "EPSG:3857"))
    assert [crs for crs, *_rest in measured] == [drawn]


@pytest.mark.parametrize("source, drawn", [(("postgres", "EPSG:4326"), []), (("postgres", "EPSG:3857"), ["EPSG:3857"]),
                                           (("ogr", "EPSG:4326"), ["EPSG:32631"])])
def test_a_distance_an_expression_gives_is_drawn_around_the_table_of_the_source(world, source, drawn):
    """2026-12-28: PostgreSQL then draws in the CRS of the source, on its geography in degrees."""
    make, _noted, measured = world
    task = make(_Layer("places", *source), "EPSG:3857" if source[1] == "EPSG:3857" else "EPSG:32631", expression='"width"')
    task._distance_note(_Layer("shops", "postgres", "EPSG:2154"))
    assert [crs for crs, *_rest in measured] == drawn


def test_a_projection_without_a_code_is_not_lost(world):
    """2026-12-28: a projection of one's own has no code, and one made again from "" is not valid."""
    make, _noted, _measured = world
    task = make(_Layer("places", "ogr", ""), "")
    assert task._distance_crs(_Layer("shops")) is task.source_crs


def test_another_case_notes_its_own_reason(world):
    """The entry of the other cases: features of the source that cannot be read, a layer read through its filter."""
    make, noted, _measured = world
    task = make(drawn_in="EPSG:32631")
    task._note_result("3 features could not be read.", warn=True)
    task._note_result("Searched within its filter.", ["roads"])
    task._note_result("3 features could not be read.")  # said by each engine: once
    task._write_result_notes(_filters(_Layer("shops"), _Layer("roads")))
    assert noted == {"shops": ("new", "3 features could not be read."),
                     "roads": ("new", "3 features could not be read.\nSearched within its filter.")}
    assert task.said == ["3 features could not be read."]


@pytest.mark.parametrize("engine", ["spatialite", "ogr"])
def test_an_engine_that_reads_the_source_is_given_the_entry(world, engine):
    """2026-12-28: a chosen feature that cannot be read was said in the message bar only."""
    make, noted, _measured = world
    task = make(drawn_in="EPSG:32631")
    for name in ("_source_selection_qgis_expression", "_geometry_to_wkt", "_get_optimization_thresholds", "_predicate_names",
                 "_get_source_combine_operator", "param_use_centroids_source_layer", "_copy_filtered_layer_to_memory",
                 "_copy_selected_features_to_memory", "_create_memory_layer_from_features", "_reproject_layer",
                 "_convert_layer_to_centroids", "_get_buffer_distance_parameter"):
        setattr(task, name, lambda *_args: None)

    def prepare(note_result_fn=None, feedback=None, **_others):
        (note_result_fn or feedback._note_result)("1 feature could not be read.", warn=True)
        return {"success": False}
    task._source_geom_preparer = types.SimpleNamespace(**{f"prepare_{engine}_source_geom": prepare})
    getattr(task, f"prepare_{engine}_source_geom")()
    task._write_result_notes(_filters(_Layer("shops")))
    assert noted == {"shops": ("new", "1 feature could not be read.")} and task.said == ["1 feature could not be read."]
