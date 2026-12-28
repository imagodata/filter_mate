"""« Zoom to the result » of a panel (adapters/modules/result_zoom.py): the map goes to the choice of its spatial
filter, grown by its buffer in metres as the pass reads it.

The QGIS classes are stand-ins here: a degree is 100 km in the metric CRS of a layer in degrees, and a buffer grown
in the wrong units shows at once. tests/qgis_headless/check_result_zoom.py does the same with QGIS' own transforms.
"""
import importlib
from pathlib import Path
import sys
import types

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_result_zoom_test"
DEGREE = 100000.0  # metres of a degree in the metric CRS the stand-in transform goes to


class Rect:
    def __init__(self, *corners):
        if len(corners) == 1:
            corners = (corners[0].x0, corners[0].y0, corners[0].x1, corners[0].y1)
        self.x0, self.y0, self.x1, self.y1 = corners if corners else (0.0, 0.0, 0.0, 0.0)

    def grow(self, delta):
        self.x0, self.y0, self.x1, self.y1 = self.x0 - delta, self.y0 - delta, self.x1 + delta, self.y1 + delta

    def combineExtentWith(self, other):  # noqa: N802 - QGIS name
        self.x0, self.y0 = min(self.x0, other.x0), min(self.y0, other.y0)
        self.x1, self.y1 = max(self.x1, other.x1), max(self.y1, other.y1)

    def isNull(self):  # noqa: N802 - QGIS name
        return (self.x0, self.y0, self.x1, self.y1) == (0.0, 0.0, 0.0, 0.0)

    def isEmpty(self):  # noqa: N802 - QGIS name
        return self.x1 <= self.x0 or self.y1 <= self.y0

    def center(self):
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)

    def corners(self):
        return (self.x0, self.y0, self.x1, self.y1)


class Crs:
    def __init__(self, name, geographic=False, metric=True):
        self.name, self.geographic, self.metric = name, geographic, metric

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def __eq__(self, other):
        return isinstance(other, Crs) and other.name == self.name

    def __hash__(self):
        return hash(self.name)


DEGREES, LAMBERT, METRIC = Crs("EPSG:4326", geographic=True, metric=False), Crs("EPSG:2154"), Crs("UTM")


class Transform:
    """Degrees to the metric CRS: times DEGREE; from the metric CRS to Lambert: the same numbers; to a CRS named
    ``"outside"``: out of its domain."""

    def __init__(self, source, destination, _context):
        self.source, self.destination = source, destination

    def transformBoundingBox(self, box):  # noqa: N802 - QGIS name
        if self.destination.name == "outside":
            raise RuntimeError("QgsCsException")
        scale = DEGREE if self.source.geographic and not self.destination.geographic else 1.0
        return Rect(box.x0 * scale, box.y0 * scale, box.x1 * scale, box.y1 * scale)


class Feature:
    def __init__(self, box, **attributes):
        self.box, self.attributes = box, attributes

    def hasGeometry(self):  # noqa: N802 - QGIS name
        return self.box is not None

    def geometry(self):
        return types.SimpleNamespace(boundingBox=lambda: Rect(*self.box))


class Request:
    def setFilterExpression(self, expression):  # noqa: N802 - QGIS name
        self.expression = expression
        return self

    def setNoAttributes(self):  # noqa: N802 - QGIS name
        return self

    def setSubsetOfAttributes(self, *_args):  # noqa: N802 - QGIS name
        return self


class Expression:
    """An expression that is the name of a field."""

    def __init__(self, text):
        self.text = text

    def prepare(self, _context):
        return True

    def referencedColumns(self):  # noqa: N802 - QGIS name
        return {self.text}

    def evaluate(self, context):
        return context.feature.attributes.get(self.text)


class Context:
    def __init__(self, *_scopes):
        self.feature = None

    def setFeature(self, feature):  # noqa: N802 - QGIS name
        self.feature = feature


class Layer:
    def __init__(self, crs, features):
        self._crs, self.features, self.requests = crs, features, []

    def crs(self):
        return self._crs

    def extent(self):
        return Rect(0, 0, 1, 1)

    def fields(self):
        return None

    def getFeatures(self, request):  # noqa: N802 - QGIS name
        self.requests.append(request.expression)
        return iter(self.features)


class Canvas:
    def __init__(self, crs):
        self.crs, self.centered = crs, None

    def mapSettings(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(destinationCrs=lambda: self.crs)

    def setCenter(self, point):  # noqa: N802 - QGIS name
        self.centered = point

    def refresh(self):
        pass


@pytest.fixture()
def zoom(monkeypatch):
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.native_filter", ".adapters.qgis", ".core",
                   ".core.geometry", ".core.modules", ".filtermate_core", ".filtermate_core.filter"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for name in [name for name in sys.modules if name.startswith(PKG + ".")]:
        if not hasattr(sys.modules[name], "__path__"):
            monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module(PKG + ".adapters.modules.result_zoom")
    world = types.SimpleNamespace(module=module, moved=[], metric_for=[], around=[])
    project = types.SimpleNamespace(transformContext=lambda: None)

    def metric_crs_for(crs, layer, shapes, distance):
        if crs.metric:
            return None
        world.metric_for.append(crs)
        world.around.append((layer, [shape.boundingBox().corners() for shape in shapes], distance))
        return METRIC
    for name, value in (("QgsRectangle", Rect), ("QgsCoordinateTransform", Transform), ("QgsFeatureRequest", Request),
                        ("QgsExpression", Expression), ("QgsExpressionContext", Context),
                        ("QgsGeometry", types.SimpleNamespace(fromRect=lambda rect: rect)),
                        ("QgsExpressionContextUtils", types.SimpleNamespace(globalProjectLayerScopes=lambda _l: [])),
                        ("QgsProject", types.SimpleNamespace(instance=lambda: project)),
                        ("metric_crs_for", metric_crs_for),
                        ("navigate_extent", lambda canvas, extent, feature_margin: world.moved.append(extent)),
                        ("key_expression", lambda key, keys, numeric: f'"{key}" IN {tuple(keys)}' if keys else None)):
        monkeypatch.setattr(module, name, value)

    def run(layer, canvas_crs=LAMBERT, chosen=(1,), **settings):
        mode = settings.pop("mode", "single_selection")
        row = dict(mode=mode, key="id", chosen=list(chosen), key_numeric=True, expression=settings.pop("expression", ""),
                   settings=dict(dict(buffer_value=0.0, buffer_value_expression=""), **settings))
        monkeypatch.setattr(module, "layer_of", lambda _row, _project: layer)
        canvas = Canvas(canvas_crs)
        moved = module.zoom_to_choice(row, iface_obj=types.SimpleNamespace(mapCanvas=lambda: canvas))
        return moved, canvas
    world.run = run
    return world


def test_a_buffer_on_a_layer_in_metres_grows_the_extent_by_it(zoom):
    layer = Layer(LAMBERT, [Feature((700000, 6600000, 701000, 6601000))])
    moved, _ = zoom.run(layer, buffer_value=50)
    assert moved and [box.corners() for box in zoom.moved] == [(699950, 6599950, 701050, 6601050)]
    assert zoom.metric_for == []


def test_a_buffer_on_a_layer_in_degrees_is_metres_in_the_metric_crs_of_the_pass(zoom):
    layer = Layer(DEGREES, [Feature((2.0, 48.0, 2.01, 48.01))])
    moved, _ = zoom.run(layer, buffer_value=50)
    (box,) = zoom.moved
    assert moved and zoom.metric_for == [DEGREES]
    assert box.corners() == pytest.approx((200000 - 50, 4800000 - 50, 201000 + 50, 4801000 + 50))


@pytest.mark.parametrize("settings, distance", [({"buffer_value": 50}, 50), ({"buffer_value_expression": "width"}, 1.0)])
def test_the_metric_crs_is_that_of_the_features_chosen(zoom, settings, distance):
    """2026-12-28: in a layer of a continent the pass takes the zone of what is chosen, the zoom took that of the
    middle of the layer."""
    layer = Layer(DEGREES, [Feature((2.0, 48.0, 2.01, 48.01), width=7), Feature(None, width=7), Feature((3, 48, 3, 48), width=7)])
    zoom.run(layer, chosen=(1, 2, 3), **settings)
    assert zoom.around == [(layer, [(2.0, 48.0, 2.01, 48.01), (3, 48, 3, 48)], distance)]


def test_without_a_buffer_the_extent_stays_in_the_crs_of_the_layer(zoom):
    layer = Layer(DEGREES, [Feature((2.0, 48.0, 2.01, 48.01))])
    zoom.run(layer, canvas_crs=DEGREES)
    assert zoom.metric_for == [] and [box.corners() for box in zoom.moved] == [(2.0, 48.0, 2.01, 48.01)]


@pytest.mark.parametrize("value", [-30, None, "50", True])
def test_a_negative_or_unreadable_buffer_zooms_to_the_choice_itself(zoom, value):
    layer = Layer(LAMBERT, [Feature((0, 0, 10, 10))])
    zoom.run(layer, buffer_value=value)
    assert [box.corners() for box in zoom.moved] == [(0, 0, 10, 10)]


def test_a_buffer_by_expression_is_read_for_each_feature_and_takes_over_the_value(zoom):
    layer = Layer(LAMBERT, [Feature((0, 0, 10, 10), width=5), Feature((100, 0, 110, 10), width=20),
                            Feature((50, 50, 60, 60), width=None)])
    zoom.run(layer, chosen=(1, 2, 3), buffer_value=1000, buffer_value_expression="width")
    assert [box.corners() for box in zoom.moved] == [(-5, -20, 130, 60)]


def test_a_buffer_by_expression_on_a_layer_in_degrees_is_metres_too(zoom):
    layer = Layer(DEGREES, [Feature((2.0, 48.0, 2.01, 48.01), width=7)])
    zoom.run(layer, buffer_value_expression="width")
    assert zoom.metric_for == [DEGREES]
    assert zoom.moved[0].corners() == pytest.approx((199993, 4799993, 201007, 4801007))


def test_a_point_is_centered_at_the_scale_the_map_has(zoom):
    layer = Layer(LAMBERT, [Feature((5, 7, 5, 7))])
    moved, canvas = zoom.run(layer)
    assert moved and canvas.centered == (5, 7) and zoom.moved == []


def test_a_choice_without_a_geometry_or_out_of_the_map_moves_nothing(zoom):
    assert zoom.run(Layer(LAMBERT, [Feature(None)]))[0] is False
    assert zoom.run(Layer(LAMBERT, [Feature((0, 0, 1, 1))]), canvas_crs=Crs("outside"))[0] is False
    assert zoom.run(Layer(LAMBERT, [Feature((0, 0, 1, 1))]), chosen=())[0] is False
    assert zoom.moved == []


def test_a_custom_filter_goes_to_the_features_of_its_expression(zoom):
    layer = Layer(LAMBERT, [Feature((0, 0, 1, 1))])
    zoom.run(layer, mode="custom_selection", expression=' "kind" = \'zone\' ', chosen=())
    assert layer.requests == ['"kind" = \'zone\'']
