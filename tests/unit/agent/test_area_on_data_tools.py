# -*- coding: utf-8 -*-
"""The tools that bring data in over an area take ``area`` as the other tools of the work area do (2026-11-30).

A real take: ``add_elevation {"platform": "copernicus_dem", "area": "POLYGON((5.89 44.03, ...))"}`` answered with the
relief of the whole project ("area: the extent of the data of the project"), 258 km wide: the tool declared no ``area``,
the schema let it pass, the handler never read it. ``add_service_layer`` and ``local_copy`` took it since the 5.1.4; a model
that writes ``area`` once writes it to every tool. The area is resolved by ``work_area.resolve`` for all of them.
"""
import ast
import inspect
from pathlib import Path

import pytest

from core.agent.tool_catalog import chat_tools

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ("add_elevation", "add_population", "add_osm_features", "search_imagery", "add_service_layer", "local_copy")


@pytest.mark.parametrize("name", TOOLS)
def test_the_tool_declares_an_area(name):
    tool = next(tool for tool in chat_tools() if tool.name == name)
    assert "area" in tool.input_schema["properties"], name
    assert "extent_wkt" in tool.input_schema["properties"] or name in ("search_imagery", "add_service_layer")


def _functions(relative):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    return {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}


@pytest.mark.parametrize("relative, name", [
    ("adapters/public_api/terrain.py", "add_elevation"),
    ("adapters/public_api/population.py", "add_population"),
    ("adapters/public_api/osm_features.py", "add_osm_features"),
    ("adapters/public_api/project_control.py", "search_imagery"),
    ("filtermate_api/accessors/qgis.py", "add_elevation"),
    ("filtermate_api/accessors/qgis.py", "add_population"),
    ("filtermate_api/accessors/qgis.py", "add_osm_features"),
    ("filtermate_api/accessors/qgis.py", "search_imagery"),
    ("filtermate_api/accessors/protocol.py", "add_elevation"),
    ("filtermate_api/accessors/protocol.py", "add_population"),
    ("filtermate_api/accessors/protocol.py", "add_osm_features"),
    ("filtermate_api/accessors/protocol.py", "search_imagery"),
    ("filtermate_api/accessors/memory.py", "add_elevation"),
    ("filtermate_api/accessors/memory.py", "add_population"),
    ("filtermate_api/accessors/memory.py", "add_osm_features"),
    ("filtermate_api/accessors/memory.py", "search_imagery"),
])
def test_every_layer_between_the_tool_and_the_work_area_takes_the_area(relative, name):
    function = _functions(relative)[name]
    assert "area" in [argument.arg for argument in function.args.args], (relative, name)


@pytest.mark.parametrize("relative, name", [
    ("adapters/public_api/terrain.py", "add_elevation"),
    ("adapters/public_api/population.py", "add_population"),
    ("adapters/public_api/osm_features.py", "add_osm_features"),
])
def test_the_area_of_the_request_is_the_one_resolved_not_the_data_of_the_project(relative, name):
    """The call that read the area dropped it: ``_area_in_degrees(extent_wkt, crs)`` took the data of the project."""
    calls = [node for node in ast.walk(_functions(relative)[name])
             if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_area_in_degrees"]
    assert calls and all(len(call.args) == 3 and getattr(call.args[2], "id", "") == "area" for call in calls)


def test_the_handlers_of_the_chat_hand_the_area_to_the_accessor():
    source = (ROOT / "filtermate_api" / "agent_tools.py").read_text(encoding="utf-8")
    functions = _functions("filtermate_api/agent_tools.py")
    for name in ("add_elevation", "add_population", "add_osm_features", "search_imagery"):
        assert 'area=args.get("area")' in ast.get_source_segment(source, functions[name]), name


def test_the_accessors_agree_on_what_they_take():
    from filtermate_api.accessors import FilterMateAccessor, InMemoryAccessor
    for name in ("add_elevation", "add_population", "add_osm_features", "search_imagery"):
        for cls in (FilterMateAccessor, InMemoryAccessor):
            assert "area" in inspect.signature(getattr(cls, name)).parameters, (cls.__name__, name)


def test_crs_of_the_call_is_the_crs_of_extent_wkt_only():
    """With an ``area`` (a WKT with no SRID) and a ``crs``, the area was read in the crs of the call: the extent of
    find_place in degrees with ``crs="EPSG:2154"`` became a square of a few metres in the wrong place, in silence."""
    resolve = _functions("adapters/public_api/work_area.py")["_resolve"]
    reads = [node for node in ast.walk(resolve)
             if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "wkt_crs"]
    assert reads, "the WKT is read through rules.wkt_crs"
    for call in reads:
        names = {node.id for node in ast.walk(call.args[0]) if isinstance(node, ast.Name)}
        assert "crs" not in names and "crs_of_wkt" in names, names
