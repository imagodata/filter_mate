# -*- coding: utf-8 -*-
"""zoom_to on a map whose first layer just came, or whose layers cannot be drawn (review of #672, 2026-11-30).

- An extent given without its CRS is in the CRS the map had when the call came, not the one the first layer gives
  it before the zoom (a basemap: Web Mercator, and degrees read as metres put the view off Null Island at 1:2).
- A project whose layers cannot be drawn names them, and a more precise refusal (a layer not found, a layer with
  nothing to show, a WKT that cannot be read) comes first.

Same harness as test_project_control_crs.py: the module loads for real, QGIS is stand-ins.
"""
import sys
import types

import pytest

from .test_project_control_crs import _load

pytestmark = pytest.mark.unit

project_control = _load()


class Crs:
    def __init__(self, authid):
        self._authid = authid

    def authid(self):
        return self._authid

    def isValid(self):
        return bool(self._authid)

    def __eq__(self, other):
        return isinstance(other, Crs) and other._authid == self._authid

    def __ne__(self, other):
        return not self == other


class Rect:
    def __init__(self, *box):
        self.box = box

    def xMinimum(self):
        return self.box[0]

    def yMinimum(self):
        return self.box[1]

    def xMaximum(self):
        return self.box[2]

    def yMaximum(self):
        return self.box[3]

    def isEmpty(self):
        return False

    def isNull(self):
        return not self.box


class Layer:
    def __init__(self, name, valid=True, spatial=True, in_tree=True):
        self._name, self.valid, self.spatial, self.in_tree = name, valid, spatial, in_tree

    def name(self):
        return self._name

    def id(self):
        return self._name

    def isValid(self):
        return self.valid

    def isSpatial(self):
        return self.spatial

    def extent(self):
        return Rect() if not self.valid else Rect(0, 0, 1, 1)

    def crs(self):
        return Crs("EPSG:2154")


class Canvas:
    def __init__(self, crs):
        self.crs = crs

    def mapSettings(self):
        return types.SimpleNamespace(destinationCrs=lambda: Crs(self.crs))

    def extent(self):
        return types.SimpleNamespace(asWktPolygon=lambda: "POLYGON(...)")

    def scale(self):
        return 50000.0


@pytest.fixture
def qgis(monkeypatch):
    state = types.SimpleNamespace(layers=[], transforms=[], navigated=[], canvas=Canvas("EPSG:4326"))

    class Project:
        @staticmethod
        def instance():
            return Project()

        def mapLayers(self):
            return {layer.id(): layer for layer in state.layers}

        def layerTreeRoot(self):
            return types.SimpleNamespace(findLayers=lambda: [types.SimpleNamespace(layer=lambda layer=layer: layer)
                                                             for layer in state.layers if layer.in_tree])

    class Transform:
        def __init__(self, source, target, project):
            self.source, self.target = source, target

        def transformBoundingBox(self, rect):
            state.transforms.append((self.source.authid(), self.target.authid()))
            return rect

    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsProject", Project, raising=False)
    monkeypatch.setattr(core, "QgsCoordinateReferenceSystem", Crs, raising=False)
    monkeypatch.setattr(core, "QgsCoordinateTransform", Transform, raising=False)
    monkeypatch.setattr(core, "QgsCsException", type("QgsCsException", (Exception,), {}), raising=False)
    monkeypatch.setattr(core, "QgsGeometry", types.SimpleNamespace(fromWkt=lambda wkt: types.SimpleNamespace(
        isNull=lambda: wkt == "bad", isEmpty=lambda: False, boundingBox=lambda: Rect(1.35, 43.53, 1.52, 43.67))),
        raising=False)
    monkeypatch.setattr(project_control, "_canvas", lambda: state.canvas)
    monkeypatch.setattr(project_control, "resolve_layer",
                        lambda reference: next((layer for layer in state.layers if layer.name() == reference), None))
    navigation = types.ModuleType(project_control.__package__.rsplit(".", 1)[0] + ".qgis.navigation")
    navigation.navigate_extent = lambda canvas, rect, wait=False: state.navigated.append(rect.box) or True
    monkeypatch.setitem(sys.modules, navigation.__name__, navigation)
    return state


def test_an_extent_without_crs_is_read_in_the_crs_the_map_had_when_the_call_came(qgis, monkeypatch):
    qgis.layers = [Layer("OpenStreetMap")]  # just added: QGIS gives the map its Web Mercator once settled

    def settle():
        qgis.canvas.crs = "EPSG:3857"
    monkeypatch.setattr(project_control, "_settle_canvas", settle)
    project_control.zoom_to(extent_wkt="POLYGON((1.35 43.53, 1.52 43.53, 1.52 43.67, 1.35 43.67, 1.35 43.53))")
    assert qgis.transforms == [("EPSG:4326", "EPSG:3857")]


def test_an_extent_in_the_crs_of_the_map_is_not_transformed(qgis, monkeypatch):
    qgis.layers = [Layer("roads")]
    monkeypatch.setattr(project_control, "_settle_canvas", lambda: None)
    project_control.zoom_to(extent_wkt="POLYGON((0 0, 1 0, 1 1, 0 0))")
    assert qgis.transforms == [] and qgis.navigated


def test_layers_that_cannot_be_drawn_are_named(qgis, monkeypatch):
    monkeypatch.setattr(project_control, "_settle_canvas", lambda: None)
    qgis.layers = [Layer("broken", valid=False), Layer("table", spatial=False)]
    with pytest.raises(ValueError) as caught:
        project_control.zoom_to(extent_wkt="POLYGON((0 0, 1 0, 1 1, 0 0))")
    text = str(caught.value)
    assert "no layer of the project can be drawn" in text and "'broken' cannot be opened" in text \
        and "'table' have no geometry" in text and "the map has no layer" not in text
    assert not qgis.navigated


def test_a_project_without_any_layer_says_so(qgis, monkeypatch):
    monkeypatch.setattr(project_control, "_settle_canvas", lambda: None)
    with pytest.raises(ValueError, match="the map has no layer"):
        project_control.zoom_to()


@pytest.mark.parametrize("arguments, message", [
    ({"layer": "nowhere"}, "layer 'nowhere' not found"),
    ({"layer": "broken"}, "'broken' has nothing to zoom to"),
    ({"extent_wkt": "bad"}, "the WKT could not be read"),
])
def test_a_more_precise_refusal_comes_before_the_blank_map(qgis, monkeypatch, arguments, message):
    monkeypatch.setattr(project_control, "_settle_canvas", lambda: None)
    qgis.layers = [Layer("broken", valid=False)]
    with pytest.raises(ValueError, match=message):
        project_control.zoom_to(**arguments)


def test_zoom_problem_reads_the_arguments_alone(qgis):
    assert project_control.zoom_problem("bad", "") == "the WKT could not be read"
    assert project_control.zoom_problem("POLYGON((0 0, 1 0, 1 1, 0 0))", "") == ""
    assert project_control.zoom_problem("", "") == ""


@pytest.mark.parametrize("held, bounds", [(4, [0, 0, 50, 40]), (3, [0, 0, 1, 1])])
def test_the_bounds_of_a_view_guessed_small_are_not_those_of_its_first_features(qgis, monkeypatch, held, bounds):
    """2 told by the planner of PostgreSQL, 4 held, 3 read at most: the projection was chosen for those read (review
    of #207). Past what is read, the extent of the layer counts."""
    class Vector(Layer):
        def extent(self):
            return Rect(0, 0, 50, 40)

        def updateExtents(self):
            pass

        def subsetString(self):
            return '"kept"'

        def featureCount(self):
            return 2

        def getFeatures(self, limit):
            part = types.SimpleNamespace(boundingBox=lambda: Rect(0, 0, 1, 1))
            geometry = types.SimpleNamespace(constParts=lambda: [part])
            return [types.SimpleNamespace(hasGeometry=lambda: True, geometry=lambda: geometry)] * min(held, limit)
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsVectorLayer", Vector, raising=False)
    monkeypatch.setattr(core, "QgsFeatureRequest", lambda: types.SimpleNamespace(
        setNoAttributes=lambda: types.SimpleNamespace(setLimit=lambda limit: limit)), raising=False)
    monkeypatch.setattr(project_control, "MAX_FEATURES_READ", 3)
    qgis.layers = [Vector("view")]
    assert project_control._bounds_in_degrees(["view"])[0] == bounds
