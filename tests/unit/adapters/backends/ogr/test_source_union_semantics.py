# -*- coding: utf-8 -*-
"""The OGR backend tests the union of the source, like the SQL backends (2026-10-17).

SpatiaLite / GeoPackage inline one dissolved WKT of the source. The OGR
backend - which also takes over the layers whose source is too costly to
inline - ran select-by-location with one test per source feature: on the
Toulouse rivers, "Cross" returned 702 roads against ~747 for the union (a
road meeting two rivers at a junction crosses the network, not either river)
and ran 691 target requests (98 s for troncon_de_route). Now the source is
dissolved once per task and each target is read once and tested against the
prepared union. These tests pin that semantics for every predicate.
"""
import importlib.util
import json
import re
import sys
import threading
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

PLUGIN_ROOT = Path(__file__).resolve().parents[5]
ROOT = "filter_mate"


class _FakePort:
    def __init__(self, task_params):
        self.task_params = task_params
        self.warnings = []

    def log_debug(self, msg): pass
    def log_info(self, msg): pass
    def log_warning(self, msg): self.warnings.append(msg)
    def log_error(self, msg): pass


def _package(name):
    module = types.ModuleType(name)
    module.__path__ = []
    return module


def _load_builder():
    port = types.ModuleType(f"{ROOT}.filtermate_core.ports.geometric_filter_port")
    port.GeometricFilterPort = _FakePort
    sql_utils = types.ModuleType(f"{ROOT}.infrastructure.database.sql_utils")
    sql_utils.safe_set_subset_string = MagicMock(return_value=True)
    stubs = {
        ROOT: _package(ROOT),
        f"{ROOT}.core": _package(f"{ROOT}.core"),
        f"{ROOT}.core.ports": _package(f"{ROOT}.core.ports"),
        f"{ROOT}.filtermate_core.ports.geometric_filter_port": port,
        f"{ROOT}.infrastructure": _package(f"{ROOT}.infrastructure"),
        f"{ROOT}.infrastructure.database": _package(f"{ROOT}.infrastructure.database"),
        f"{ROOT}.infrastructure.database.sql_utils": sql_utils,
        f"{ROOT}.adapters": _package(f"{ROOT}.adapters"),
        f"{ROOT}.adapters.backends": _package(f"{ROOT}.adapters.backends"),
        f"{ROOT}.adapters.backends.ogr": _package(f"{ROOT}.adapters.backends.ogr"),
    }
    saved = {key: sys.modules.get(key) for key in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            f"{ROOT}.adapters.backends.ogr._fm_test_union_expression_builder",
            PLUGIN_ROOT / "adapters" / "backends" / "ogr" / "expression_builder.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


ogr_builder = _load_builder()
LINE, MULTILINE, COLLECTION, POLYGON, POINT = 2, 5, 7, 3, 1
GEOMETRY_TYPES = {LINE: "line", MULTILINE: "line", COLLECTION: "unknown", POLYGON: "polygon", POINT: "point"}


class _Geom:
    """A geometry known by name; ``relations`` says how it relates to the source union."""

    def __init__(self, name="g", wkb_type=LINE, empty=False, parts=None):
        self.name = name
        self._type = wkb_type
        self._empty = empty
        self.parts = parts or []
        self.buffers = []

    def isEmpty(self):
        return self._empty

    def wkbType(self):
        return self._type

    def makeValid(self):
        return self

    def constGet(self):
        return self

    def boundingBox(self):
        return ("bbox", self.name)

    # collection API (constGet() of a GeometryCollection)
    def numGeometries(self):
        return len(self.parts)

    def geometryN(self, index):
        return self.parts[index]

    def clone(self):
        return self

    def buffer(self, distance, segments, cap, join, miter):
        self.buffers.append(distance)
        return _Geom(f"{self.name}+buffer{distance}", POLYGON)


class _Feature:
    def __init__(self, fid=0, geometry=None, attributes=None):
        self._fid = fid
        self._geometry = geometry
        self._attributes = attributes or {}

    def __getitem__(self, name):
        return self._attributes[name]

    def id(self):
        return self._fid

    def hasGeometry(self):
        return self._geometry is not None

    def geometry(self):
        return self._geometry


class _Request:
    Flag = types.SimpleNamespace(NoGeometry=1)

    def __init__(self):
        self.rect = None
        self.crs = None
        self.expression = None
        self.fids = None

    def setFilterFids(self, fids):
        self.fids = fids
        return self

    def setFlags(self, flags):
        return self

    def setSubsetOfAttributes(self, names, fields):
        return self

    def setNoAttributes(self):
        return self

    def setDestinationCrs(self, crs, context):
        self.crs = crs
        return self

    def setFilterRect(self, rect):
        self.rect = rect
        return self

    def setFilterExpression(self, expression):
        self.expression = expression
        return self


BOUNDS = re.compile(r"^x_min\(\$geometry\) <= (\S+) AND x_max\(\$geometry\) >= (\S+) "
                    r"AND y_min\(\$geometry\) <= (\S+) AND y_max\(\$geometry\) >= (\S+)$")


def _read(features, request, provider):
    """What a provider gives for a request, for the features known by their box (:class:`_BoxGeom`).

    OGR tests the SHAPE of a feature against a rectangle (GDAL, seen in QGIS 3.44 on GeoPackage, Shapefile,
    GeoJSON, FlatGeobuf and SQLite), the memory, PostgreSQL and SpatiaLite providers its box; a filter on the
    bounds is evaluated as QGIS evaluates it, in the CRS of the layer.
    """
    window = getattr(request, "rect", None)
    expression = getattr(request, "expression", None)
    kept = []
    for feature in features:
        geometry = feature.geometry()
        if isinstance(geometry, _BoxGeom):
            if isinstance(window, _Rect) and not window.intersects(
                    geometry.shape() if provider == "ogr" else geometry.boundingBox()):
                continue
            if expression:
                xmax, xmin, ymax, ymin = (float(value) for value in BOUNDS.match(expression).groups())
                if not _Rect(xmin, ymin, xmax, ymax).intersects(geometry.boundingBox()):
                    continue
        kept.append(feature)
    return kept


CLONES = {}


class _Layer:
    """A vector layer: ``features`` visible through ``subset``; ``all_features`` without it.

    Built as ``_Layer("clone:<id>", "<name> (unfiltered)", provider)`` by the
    fake provider registry: the same data read without any subset.
    """

    def __init__(self, name, features=(), wkb_type=LINE, layer_id=None, subset="", all_features=None,
                 storage="ESRI Shapefile"):
        if isinstance(name, str) and name.startswith("clone:"):
            original = CLONES[name[len("clone:"):]]
            name, features, wkb_type, layer_id = original._name, original.all_features, original._type, original._id
            subset, all_features, storage = "", original.all_features, original.storage
            self.is_clone = True
            self.provider, self.crs_id = original.provider, original.crs_id
        else:
            self.is_clone = False
            self.provider, self.crs_id = "ogr", "EPSG:2154"
        self._name = name
        self.features = list(features)
        self.all_features = list(all_features if all_features is not None else features)
        self._type = wkb_type
        self._id = layer_id or name
        self.subset = subset
        self.storage = storage
        self.requests = []
        CLONES[self._id] = self

    def id(self):
        return self._id

    def name(self):
        return self._name

    def isValid(self):
        return True

    def featureCount(self):
        return len(self.features)

    def getFeatures(self, request=None):
        self.requests.append(request)
        return iter(_read(self.features, request, self.provider))

    def wkbType(self):
        return self._type

    def crs(self):
        return self.crs_id

    def fields(self):
        return types.SimpleNamespace(indexOf=lambda name: -1)

    def removeSelection(self):
        pass

    def subsetString(self):
        return self.subset

    def source(self):
        return self._id

    def providerType(self):
        return self.provider

    def dataProvider(self):
        return types.SimpleNamespace(storageType=lambda: self.storage)


class _Engine:
    """Answers from ``relations[target name]`` (a set of predicate names, or 'relate:<matrix>')."""

    def __init__(self, source, relations):
        self.source = source
        self.relations = relations
        self.prepared = False

    def prepareGeometry(self):
        self.prepared = True

    def _has(self, name):
        return lambda geometry: name in self.relations.get(geometry.name, set())

    def relate(self, geometry):
        for item in self.relations.get(geometry.name, set()):
            if item.startswith("relate:"):
                return item[len("relate:"):]
        return "FF*FF****"

    def __getattr__(self, name):
        if name in ("intersects", "within", "contains", "touches", "overlaps", "crosses", "isEqual"):
            return self._has(name)
        raise AttributeError(name)


class _Registry:
    def decodeUri(self, provider, source):
        return {"path": source, "subset": "old"}

    def encodeUri(self, provider, parts):
        assert "subset" not in parts
        return f"clone:{parts['path']}"


@pytest.fixture
def qgis(monkeypatch):
    # This fixture models geometry/selection only. The actual QGIS AST and
    # dialect validation are exercised by check_stream_vector_filters.py.
    translation = types.ModuleType('filter_mate.adapters.qgis.server_filter_translation')
    translation.dialect_for_layer = lambda layer: 'wfs' if layer.providerType().lower() == 'wfs' else None
    translation.prepare_server_subset = lambda layer, expression: expression
    monkeypatch.setitem(sys.modules, translation.__name__, translation)
    state = types.SimpleNamespace(unions=[], engines=[], relations={}, union_result=_Geom("union", MULTILINE))

    def _union(geometries):
        state.unions.append(list(geometries))
        return state.union_result

    def _engine(geometry):
        engine = _Engine(geometry, state.relations)
        state.engines.append(engine)
        return engine

    class _QgsGeometry:
        unaryUnion = staticmethod(_union)
        createGeometryEngine = staticmethod(_engine)

        def __new__(cls, geometry=None):  # copy constructor
            return geometry

        @staticmethod
        def collectGeometry(geometries):
            return _Geom("collected:" + ",".join(g.name for g in geometries), geometries[0].wkbType())

    wkb_types = types.SimpleNamespace(
        geometryType=lambda t: GEOMETRY_TYPES[t],
        displayString=lambda t: "GeometryCollection" if t == COLLECTION else "MultiLineString",
        GeometryType=types.SimpleNamespace(PolygonGeometry="polygon", LineGeometry="line", PointGeometry="point"),
    )

    class _Transform:
        """QgsCoordinateTransform: the window ten times as large in the CRS of the target, or a failure."""

        def __init__(self, *crs):
            state.transforms.append(crs)

        def setBallparkTransformsAreAppropriate(self, appropriate):
            pass

        def transformBoundingBox(self, rect):
            if state.transform_fails:
                raise ValueError("no transformation")
            return _Rect(*(value * 10 for value in rect.box))

    state.transforms, state.transform_fails = [], False
    core = types.SimpleNamespace(
        QgsCoordinateTransform=_Transform,
        QgsFeatureRequest=_Request,
        QgsGeometry=_QgsGeometry,
        QgsVectorLayer=_Layer,
        QgsRectangle=_Rect,
        QgsSpatialIndex=_Index,
        QgsWkbTypes=wkb_types,
        QgsProject=types.SimpleNamespace(instance=lambda: types.SimpleNamespace(transformContext=lambda: "ctx")),
        QgsProviderRegistry=types.SimpleNamespace(instance=lambda: _Registry()),
        Qgis=types.SimpleNamespace(
            EndCapStyle=types.SimpleNamespace(Round="round", Flat="flat", Square="square"),
            JoinStyle=types.SimpleNamespace(Round="round"),
        ),
    )
    state.processing = types.SimpleNamespace(run=MagicMock())
    monkeypatch.setitem(sys.modules, "qgis", types.SimpleNamespace(core=core, processing=state.processing))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    monkeypatch.setitem(sys.modules, "qgis.processing", state.processing)
    # The module subclassed the conftest's QgsProcessingFeedback mock.
    feedback = MagicMock()
    feedback.return_value.isCanceled.return_value = False
    monkeypatch.setattr(ogr_builder, "CancellableFeedback", feedback)
    return state


def _rivers(count=691):
    return _Layer("cours_d_eau", [_Feature(i, _Geom(f"river{i}")) for i in range(count)], layer_id="rivers")


# Roads: how each relates to the river network (the union), per DE-9IM.
ROADS = {
    1: {"intersects", "crosses"},             # crosses one river
    2: {"intersects", "crosses"},             # meets two rivers at a junction: crosses the network
    3: {"intersects", "touches"},             # ends on a river bank
    4: set(),                                  # far away
    5: {"intersects", "within"},              # source within this target (target contains it)
    6: {"intersects", "contains"},            # target within the source
}


def _roads(visible=None, subset=""):
    every = [_Feature(fid, _Geom(f"road{fid}")) for fid in ROADS]
    shown = every if visible is None else [f for f in every if f.id() in visible]
    return _Layer("troncon_de_route", shown, subset=subset, all_features=every)


def _builder(qgis, task_params=None, rivers=None):
    qgis.relations.update({f"road{fid}": rel for fid, rel in ROADS.items()})
    params = task_params if task_params is not None else {}
    params["_subset_queue_callback"] = MagicMock()
    builder = ogr_builder.OGRExpressionBuilder(task_params=params)
    builder._build_fid_filter = lambda layer, fids: f"fid IN ({', '.join(str(i) for i in sorted(fids))})"
    builder._get_primary_key = lambda layer: "fid"
    builder.source_geom = rivers or _rivers()
    return builder, params["_subset_queue_callback"]


def _apply(qgis, predicate, task_params=None, rivers=None, roads=None, old_subset=None, operator=None, extra=None):
    builder, queue = _builder(qgis, task_params, rivers)
    roads = roads or _roads()
    payload = {"predicates": [predicate]}
    payload.update(extra or {})
    assert builder.apply_filter(roads, json.dumps(payload), old_subset, operator) is True, builder.last_error
    return queue.call_args.args[1], roads


@pytest.mark.parametrize("predicate, expected", [
    ("ST_Crosses", "fid IN (1, 2)"),
    ("ST_Intersects", "fid IN (1, 2, 3, 5, 6)"),
    ("ST_Touches", "fid IN (3)"),
    ("ST_Contains", "fid IN (5)"),   # the target contains the source
    ("ST_Within", "fid IN (6)"),     # the target is within the source
])
def test_targets_are_tested_against_the_union_of_the_source(qgis, predicate, expected):
    subset, roads = _apply(qgis, predicate)
    assert subset == expected
    # One union of the 691 rivers, one prepared engine on it, no select-by-location.
    assert len(qgis.unions) == 1 and len(qgis.unions[0]) == 691
    assert len(qgis.engines) == 1 and qgis.engines[0].source is qgis.union_result and qgis.engines[0].prepared
    qgis.processing.run.assert_not_called()
    # One request through the target, in the source CRS, on the source window.
    (request,) = roads.requests
    assert request.crs == "EPSG:2154"
    assert request.rect == ("bbox", "union")


class _View(_Layer):
    """A view of a GeoPackage without key: a feature id is the row of the answer, and changes with the request.

    With its geometry the view is read in the order of its table, without it in that of the index that holds the key;
    asked by its id, a feature is counted in the whole view, whatever the filter.
    """

    def __init__(self, visible=None, subset=""):
        roads = _roads(visible, subset)
        super().__init__("vue", roads.features, subset=subset, all_features=roads.all_features, storage="GPKG")
        self.primaryKeyAttributes = lambda: []

    def getFeatures(self, request=None):
        self.requests.append(request)
        asked = getattr(request, "fids", None)
        rows = self.features if asked is None else sorted(self.all_features, key=lambda road: -road.id())
        rows = [_Feature(row, road.geometry(), {"code": f"r{road.id()}"}) for row, road in enumerate(rows)]
        return iter(rows if asked is None else [rows[number] for number in asked])


@pytest.mark.parametrize("visible, operator, expected", [
    (None, None, "\"code\" IN ('r1', 'r2')"),
    ({2, 3, 5}, "AND", "(\"n\" > 1) AND (\"code\" IN ('r2'))"),
    ({2, 3, 5}, "AND NOT", "(\"n\" > 1) AND NOT (\"code\" IN ('r2'))"),
])
def test_a_view_without_key_lists_the_keys_of_its_features(qgis, visible, operator, expected):
    """2026-12-28: the ids read with the geometries, asked again for the key, gave the keys of other features."""
    subset = '"n" > 1' if visible else ""
    builder, queue = _builder(qgis)
    builder._get_primary_key = lambda layer: "code"
    view = _View(visible, subset)
    assert builder.apply_filter(view, '{"predicates": ["ST_Crosses"]}', subset or None, operator), builder.last_error
    assert queue.call_args.args[1] == expected
    (request,) = view.requests  # the key and the geometry in one reading, on the window of the source
    assert request.rect is not None


def test_a_view_without_key_is_read_so_against_each_source_feature_too(qgis, monkeypatch):
    """The source that cannot be merged into one geometry."""
    qgis.union_result = None
    monkeypatch.setattr(_Index, "addFeature", lambda self, feature: None)
    monkeypatch.setattr(_Index, "intersects", lambda self, box: [0])
    builder, queue = _builder(qgis, rivers=_rivers(1))
    builder._get_primary_key = lambda layer: "code"
    view = _View()
    assert builder.apply_filter(view, '{"predicates": ["ST_Crosses"]}'), builder.last_error
    assert queue.call_args.args[1] == "\"code\" IN ('r1', 'r2')" and len(view.requests) == 1


def test_a_key_that_cannot_be_read_leaves_the_layer_as_it_was(qgis):
    """2026-12-28: without any value of the key, the ids of QGIS were listed as if they were values; with some missing,
    their features were left out without a word."""
    for read in ([], ["r1"]):
        builder, queue = _builder(qgis)
        builder._get_primary_key = lambda layer: "code"
        builder._fetch_pk_values = lambda *asked, read=read: read
        assert builder.apply_filter(_roads(), '{"predicates": ["ST_Crosses"]}') is False
        assert not queue.called and "could not be read" in builder.last_error
        assert builder.user_warnings == [builder.last_error]


@pytest.mark.parametrize("subset, own", [
    ('"fid" IN (1, 2)', False),   # a filter of the user on the field "fid", which is not the key
    ('FID IN (1, 2)', True),      # the feature id, as it is written since 2026-12-27
    ('$id IN (1, 2)', True),
    ("\"code\" IN ('r1')", True),
])
def test_a_filter_on_a_field_fid_is_no_key_list_where_the_key_is_another(subset, own):
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    builder._get_primary_key = lambda asked: "code"
    layer = _ServiceLayer("communes", provider="ogr", source="/data/communes.shp", field_names=["fid", "code"])
    assert builder._is_own_key_list(layer, subset) is own


def test_disjoint_is_the_complement_of_the_intersecting_window(qgis):
    # 2026-10-17: NOT (keys of the intersecting features): the key list stays
    # the size of the source window instead of the whole table.
    subset, roads = _apply(qgis, "ST_Disjoint")
    assert subset == "NOT (fid IN (1, 2, 3, 5, 6))"
    (request,) = roads.requests
    assert request.rect == ("bbox", "union")


def test_disjoint_with_nothing_intersecting_keeps_everything(qgis):
    qgis.relations.clear()
    builder, queue = _builder(qgis)
    qgis.relations.clear()  # nothing intersects the source
    assert builder.apply_filter(_roads(), '{"predicates": ["ST_Disjoint"]}') is True
    assert queue.call_args.args[1] == "1 = 1"


@pytest.mark.parametrize("predicate, matrix, expected", [
    # relate(source, target): target covers source <=> source covered by target
    ("ST_Covers", "1FF0FF212", "fid IN (1)"),     # source line inside the target, touching its end
    ("ST_Covers", "1010F0212", ""),                # crossing: not covered
    ("ST_CoveredBy", "1F1F00FF2", "fid IN (1)"),  # source covers the target
])
def test_covers_and_coveredby_are_exact_on_the_union_path(qgis, predicate, matrix, expected):
    qgis.relations.clear()
    roads = _Layer("troncon_de_route", [_Feature(1, _Geom("road1"))])
    builder, queue = _builder(qgis)
    qgis.relations["road1"] = {"intersects", f"relate:{matrix}"}
    assert builder.apply_filter(roads, json.dumps({"predicates": [predicate]})) is True
    assert queue.call_args.args[1] == (expected or "1 = 0")


# ---------------------------------------------------------------------------
# Old subset: the same rules as the SQL backends (2026-10-17)
# ---------------------------------------------------------------------------

def test_or_reads_the_target_without_its_filter(qgis):
    # The layer shows only road 4 (attribute filter "nature" = 'x'); in OR
    # the new keys are those of the whole layer, not of road 4 only.
    roads = _roads(visible={4}, subset='"nature" = \'x\'')
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset='"nature" = \'x\'', operator="OR")
    assert subset == '("nature" = \'x\') OR (fid IN (1, 2))'
    assert not roads.requests, "read through a reopened layer without subset"


def test_previous_spatial_filter_is_replaced_not_intersected(qgis):
    # The layer shows roads 4 and 5 (key list of a previous spatial step);
    # combination unchecked, the orchestrator passes (old, None): the new filter replaces it.
    roads = _roads(visible={4, 5}, subset='"fid" IN (4, 5)')
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset='"fid" IN (4, 5)', operator=None)
    assert subset == "fid IN (1, 2)"


def test_previous_spatial_key_list_is_combined_under_or(qgis):
    """2026-11-12 (user decision): the union of the two spatial steps, the new keys read on the whole layer."""
    roads = _roads(visible={4, 5}, subset='"fid" IN (4, 5)')
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset='"fid" IN (4, 5)', operator="OR")
    assert subset == '("fid" IN (4, 5)) OR (fid IN (1, 2))'
    assert not roads.requests, "read through a reopened layer without subset"


@pytest.mark.parametrize("old_subset", [
    '"fid" IN (1, 3)',
    'ST_Intersects("geom", ST_GeomFromText(\'POINT(0 0)\', 2154))',
])
def test_previous_spatial_filter_is_combined_under_and(qgis, old_subset):
    """2026-11-12 (user decision): the intersection, read through the previous filter (same keys, faster).

    2026-11-12 (review): read through it, the new keys alone ARE the intersection: the previous key list or
    geometric filter is not written again (it grew by the whole old list at each AND step)."""
    roads = _roads(visible={1, 3}, subset=old_subset)
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset=old_subset, operator="AND")
    assert subset == 'fid IN (1)'
    assert roads.requests, "AND: reading through the previous filter gives the same keys"


def test_and_through_an_attribute_filter_keeps_it(qgis):
    roads = _roads(visible={1, 3}, subset='"nature" = \'x\'')
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset='"nature" = \'x\'', operator="AND")
    assert subset == '("nature" = \'x\') AND (fid IN (1))'


def test_and_through_a_previous_disjoint_complement_keeps_the_old_subset(qgis):
    """NOT (keys) read through the old subset needs it around: the complement of the whole layer is wider."""
    old_subset = '"fid" IN (1, 3, 4)'
    roads = _roads(visible={1, 3, 4}, subset=old_subset)
    subset, _ = _apply(qgis, "ST_Disjoint", roads=roads, old_subset=old_subset, operator="AND")
    assert subset.startswith(f'({old_subset}) AND (NOT (')


def test_and_through_old_keys_counts_the_new_keys_only(qgis, monkeypatch):
    """2026-11-12 (review): 3 old + 1 new keys against a bound of 3 were refused; the 1 new key is exact."""
    monkeypatch.setattr(ogr_builder, "PLAIN_KEY_LIST_WARNING", 1)
    monkeypatch.setattr(ogr_builder, "PLAIN_KEY_LIST_MAX", 3)
    monkeypatch.setattr(ogr_builder.OGRExpressionBuilder, "_rescans_key_lists", staticmethod(lambda layer: True))
    old_subset = '"fid" IN (1, 3, 4)'
    roads = _roads(visible={1, 3, 4}, subset=old_subset)
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset=old_subset, operator="AND")
    assert subset == 'fid IN (1)'


def test_and_not_lists_the_features_the_filter_shows(qgis, monkeypatch):
    """2026-12-27: the keys of the whole layer were counted: refused for the features the filter already hides."""
    monkeypatch.setattr(ogr_builder, "PLAIN_KEY_LIST_WARNING", 1)
    monkeypatch.setattr(ogr_builder, "PLAIN_KEY_LIST_MAX", 1)
    old_subset = '"nature" = \'x\''
    roads = _roads(visible={1, 3}, subset=old_subset)  # road 2 crosses too, hidden
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset=old_subset, operator="AND NOT")
    assert subset == '("nature" = \'x\') AND NOT (fid IN (1))'
    assert roads.requests, "AND NOT: read through the attribute filter"
    roads = _roads(visible={3}, subset=subset)  # the same selection taken out again adds no operand
    assert _apply(qgis, "ST_Crosses", roads=roads, old_subset=subset, operator="AND NOT")[0] == subset


def test_and_not_disjoint_keeps_the_features_that_meet(qgis):
    """The complement is taken of what the filter shows: (old) AND NOT (NOT (keys)) is old and the keys."""
    old_subset = '"nature" = \'x\''
    roads = _roads(visible={1, 4}, subset=old_subset)
    subset, _ = _apply(qgis, "ST_Disjoint", roads=roads, old_subset=old_subset, operator="AND NOT")
    assert subset == '("nature" = \'x\') AND NOT (NOT (fid IN (1)))'


def test_the_same_selection_again_adds_no_duplicate(qgis):
    """2026-11-12 (review): (E) OR (E), then ((E) OR (E)) OR (E)."""
    roads = _roads(subset='fid IN (1, 2)')
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset='fid IN (1, 2)', operator="OR")
    assert subset == 'fid IN (1, 2)'
    old_subset = '("fid" IN (4, 5)) OR (fid IN (1, 2))'
    roads = _roads(subset=old_subset)
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset=old_subset, operator="OR")
    assert subset == old_subset


@pytest.mark.parametrize("subset, count", [
    ('"fid" IN (1, 2, 3)', 3),
    ('("fid" IN (4, 5)) OR (fid IN (1, 2))', 4),
    ('NOT ("fid" IN (1, 2))', 2),
    ('"code" IN (\'a,b\', \'c)\', \'d\'\'e\')', 3),       # commas and parentheses in literals
    ('"nature" = \'x IN (a, b)\'', 0),                     # a literal, not a list
    ('"fid" IN (SELECT value FROM json_each(\'[1,2,3]\'))', 0),   # the JSON form lists nothing in SQL
    ('ST_Intersects("geom", ST_GeomFromText(\'POINT(0 0)\', 2154))', 0),
    ('"fid" IN ()', 0),
    ('"fid" IN (1, 2', 0),                                  # 2026-11-12 (review): unclosed, nothing listed
    ('("fid" IN (1, 2)) OR ("fid" IN (3', 2),
    ('', 0),
])
def test_listed_key_count(subset, count):
    assert ogr_builder.listed_key_count(subset) == count


@pytest.mark.parametrize("old_subset, operator, through_old, listed", [
    ('"fid" IN (4, 5)', "OR", False, 7),        # kept: its keys count
    ('"fid" IN (4, 5)', "AND", False, 7),
    ('"fid" IN (4, 5)', "AND", True, 5),         # read through it: the new keys alone are written
    ('"fid" IN (4, 5)', "AND NOT", False, 7),
    ('"fid" IN (4, 5)', None, False, 5),         # replaced
    ('("fid" IN (4, 5)) OR ("fid" IN (6))', "OR", False, 8),
    ('"code" IN (1, 2, 3)', "OR", False, 5),     # 2026-11-12 (review): a user filter, no key list
    ('ST_Intersects("geom", X) AND "fid" IN (1)', "AND NOT", False, 5),   # geometric: kept, no key list
    ('ST_Intersects("geom", X) AND "fid" IN (1)', "OR", False, 5),        # as under OR
    (None, "OR", False, 5),
])
def test_the_keys_of_a_kept_subset_count_in_the_bounds(old_subset, operator, through_old, listed):
    """2026-11-12: (old keys) OR (new keys) lists both (PLAIN_KEY_LIST_MAX, web service key_list_limit)."""
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    builder._get_primary_key = lambda layer: "fid"
    layer = types.SimpleNamespace(subsetString=lambda: old_subset)
    assert builder._listed_keys(layer, old_subset, operator, 5, through_old) == listed


def test_a_combination_listing_too_many_keys_is_refused_on_a_rescanning_format(qgis, monkeypatch):
    """2026-11-12: the bound of the formats that rescan the list counts the keys of the kept subset."""
    monkeypatch.setattr(ogr_builder, "PLAIN_KEY_LIST_WARNING", 1)
    monkeypatch.setattr(ogr_builder, "PLAIN_KEY_LIST_MAX", 3)
    monkeypatch.setattr(ogr_builder.OGRExpressionBuilder, "_rescans_key_lists", staticmethod(lambda layer: True))
    old_subset = '"fid" IN (4, 5)'
    builder, queue = _builder(qgis)
    roads = _roads(visible={4, 5}, subset=old_subset)
    assert builder.apply_filter(roads, '{"predicates": ["ST_Crosses"]}', old_subset, "OR") is False
    assert "4 features to list" in builder.last_error and "keeps its previous filter" in builder.last_error
    queue.assert_not_called()
    builder, queue = _builder(qgis)
    assert builder.apply_filter(roads, '{"predicates": ["ST_Crosses"]}', old_subset, None) is True
    assert queue.call_args.args[1] == "fid IN (1, 2)"


def test_and_with_an_attribute_filter_reads_through_it(qgis):
    roads = _roads(visible={1, 3}, subset='"nature" = \'x\'')
    subset, _ = _apply(qgis, "ST_Crosses", roads=roads, old_subset='"nature" = \'x\'', operator="AND")
    assert subset == '("nature" = \'x\') AND (fid IN (1))'
    assert roads.requests, "AND: reading through the attribute filter gives the same keys"


@pytest.mark.parametrize("operator, expected", [
    ("OR", '("nature" = \'x\') OR (1 = 0)'),
    ("AND", '("nature" = \'x\') AND (1 = 0)'),
    ("AND NOT", '"nature" = \'x\''),  # 2026-12-27: nothing to take out, the filter stays as it is
    (None, "1 = 0"),
])
def test_empty_selection_follows_the_combination_rules(qgis, operator, expected):
    qgis.relations.clear()
    builder, queue = _builder(qgis)
    qgis.relations.clear()
    roads = _roads(subset='"nature" = \'x\'')
    assert builder.apply_filter(roads, '{"predicates": ["ST_Crosses"]}', '"nature" = \'x\'', operator) is True
    assert queue.call_args.args[1] == expected


@pytest.mark.parametrize("old_subset, operator", [
    ('"nature" = \'x\'', "AND"),
    ('"nature" = \'x\'', "OR"),
    ('"nature" = \'x\'', "AND NOT"),
    ('ST_Intersects("geom", ST_GeomFromText(\'POINT(0 0)\', 2154))', "AND"),
    ('ST_Intersects("geom", ST_GeomFromText(\'POINT(0 0)\', 2154))', "OR"),   # 2026-11-12: combined
    ('"fid" IN (4, 5)', "OR"),
    ('"fid" IN (4, 5)', "AND"),
    ('"fid" IN (4, 5)', None),
    (None, None),
    (None, "AND"),
    (None, "AND NOT"),   # 2026-11-12: NOT (NEW) on both paths
    ('ST_Intersects("geom", ST_GeomFromText(\'POINT(0 0)\', 2154))', "AND NOT"),   # 2026-12-17: combined too
    ('"fid" IN (4, 5)', "AND NOT"),   # the keys of a previous step minus the new selection
])
def test_same_combination_on_the_sql_and_the_ogr_paths(qgis, old_subset, operator):
    """The SpatiaLite / GeoPackage SQL path and the OGR path combine identically."""
    ogr = ogr_builder.OGRExpressionBuilder(task_params={})
    ogr_final = ogr._combine_with_old_subset(old_subset, operator, "NEW")
    sql_final = _spatialite_final(old_subset, operator, "NEW")
    assert ogr_final == sql_final
    if operator == "AND NOT" and old_subset is None:
        assert ogr_final == "NOT (\nNEW\n)"
    elif operator and old_subset:
        # 2026-11-12: a spatial filter too; 2026-12-17: under AND NOT as well
        assert ogr_final == f"({old_subset}) {operator} (NEW)"


def _spatialite_final(old_subset, operator, expression):
    """What SpatialiteExpressionBuilder.apply_filter queues, read from its source (rule copied verbatim)."""
    import ast
    import textwrap

    source = (PLUGIN_ROOT / "adapters" / "backends" / "spatialite" / "expression_builder.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "apply_filter"
    )
    snippet = ast.get_source_segment(source, method)
    start = snippet.index("            # Combine with existing filter if needed")
    end = snippet.index("            # 2026-04-29 fix: prefer the task's subset queue")
    body = textwrap.dedent(snippet[start:end])
    sql = types.SimpleNamespace(log_info=lambda msg: None)
    scope = {"self": sql, "old_subset": old_subset, "combine_operator": operator, "expression": expression}
    exec(body, {"combine_without_old_subset": ogr_builder.combine_without_old_subset,  # nosec B102
                "combine_target_subset": ogr_builder.combine_target_subset}, scope)  # nosec B102 - test reads the production rule
    return scope["final_expression"]


# ---------------------------------------------------------------------------
# Source geometry as the SQL executor builds it (2026-10-17)
# ---------------------------------------------------------------------------

def test_union_computed_once_per_task_for_all_targets(qgis):
    task_params = {"_parent_task": types.SimpleNamespace()}
    rivers = _rivers()
    for _target_layer in range(3):
        _apply(qgis, "ST_Crosses", task_params=task_params, rivers=rivers)
    assert len(qgis.unions) == 1


def test_caches_do_not_outlive_the_task(qgis):
    stale = {"_ogr_source_union_cache": {"rivers": "old"}, "_ogr_buffered_source_cache": {"k": "v"},
             "_spatialite_source_bbox_cache": {"k": "v"}}
    task_params = dict(stale, _parent_task=types.SimpleNamespace())
    _apply(qgis, "ST_Crosses", task_params=task_params)
    assert not set(stale) & set(task_params), "legacy caches in PROJECT_LAYERS are dropped"
    _apply(qgis, "ST_Crosses", task_params={"_parent_task": types.SimpleNamespace()})
    assert len(qgis.unions) == 2, "a new task computes its own union"


def test_single_feature_source_is_its_own_union(qgis):
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    rivers = _rivers(1)
    union = builder._source_geometry(rivers)
    assert union is rivers.features[0].geometry()
    assert qgis.unions == []


def test_negative_buffer_applies_to_the_union(qgis):
    # 2026-10-17: like the SQL executor: union first, then the erosion.
    builder = ogr_builder.OGRExpressionBuilder(task_params={"buffer_segments": 8})
    union = builder._source_geometry(_rivers(3), buffer_value=-5.0)
    assert qgis.union_result.buffers == [-5.0]
    assert union.name == "union+buffer-5.0"


def test_mixed_source_keeps_its_highest_dimension(qgis):
    polygon, line = _Geom("poly", POLYGON), _Geom("line", LINE)
    qgis.union_result = _Geom("union", COLLECTION, parts=[line, polygon])
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    union = builder._source_geometry(_rivers(3))
    assert union.name == "collected:poly"


def test_failed_union_falls_back_with_a_warning(qgis):
    qgis.union_result = None
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    assert builder._source_geometry(_rivers(3)) is None
    assert any("each source feature is tested on its own" in w for w in builder.warnings)


# ---------------------------------------------------------------------------
# BBOX (2026-12-07): the box of the target meets the box of ONE source element,
# after its buffer. Never the box of the union, which covers what lies between.
# ---------------------------------------------------------------------------

class _Rect:
    """QgsRectangle: (xmin, ymin, xmax, ymax), or a copy."""

    def __init__(self, *args):
        self.box = tuple(args[0].box) if len(args) == 1 else tuple(float(value) for value in args)

    def intersects(self, other):
        a, b = self.box, other.box
        return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]

    def combineExtentWith(self, other):
        a, b = self.box, other.box
        self.box = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))

    def xMinimum(self):
        return self.box[0]

    def yMinimum(self):
        return self.box[1]

    def xMaximum(self):
        return self.box[2]

    def yMaximum(self):
        return self.box[3]

    def __eq__(self, other):
        return isinstance(other, _Rect) and self.box == other.box

    def __repr__(self):
        return f"_Rect{self.box}"


class _Index:
    """QgsSpatialIndex of boxes."""

    def __init__(self):
        self.boxes = {}

    def addFeature(self, number, box):
        self.boxes[number] = box
        return True

    def intersects(self, box):
        return [number for number, known in self.boxes.items() if known.intersects(box)]


class _BoxGeom(_Geom):
    """A geometry known by its box (and by its name on the union path)."""

    def __init__(self, name, *box):
        super().__init__(name, POLYGON)
        self._box = box

    def isNull(self):
        return False

    def boundingBox(self):
        return _Rect(*self._box)

    def shape(self):
        """The box of what the shape covers near the source, where it does not fill its own box."""
        return _Rect(*SHAPES.get(self.name, self._box))

    def buffer(self, distance, segments, cap, join, miter):
        x0, y0, x1, y1 = self._box
        if x1 + distance < x0 - distance or y1 + distance < y0 - distance:
            return _Geom(f"{self.name} eroded", POLYGON, empty=True)
        return _BoxGeom(f"{self.name}{distance:+}", x0 - distance, y0 - distance, x1 + distance, y1 + distance)

    def pointOnSurface(self):
        x, y = (self._box[0] + self._box[2]) / 2, (self._box[1] + self._box[3]) / 2
        return _BoxGeom(f"{self.name} point", x, y, x, y)


# Two source squares far apart; the targets sit around the first one (the geometries of the cross engine's tests).
SQUARES = [("square_a", 0, 0, 1, 1), ("square_b", 10, 0, 11, 1)]
AROUND = {
    1: ("triangle", 0.8, 0.8, 2, 2),              # its box meets the box of square_a (its shape does not)
    2: ("touching_square", 1, 0, 2, 1),           # shares a side of square_a
    3: ("between", 5, 0, 6, 1),                   # in the box of the union only
    4: ("near_square", 2.6, -1.9, 2.9, -1.6),     # in the box of square_a buffered by 2
}
# The triangle lies in the far corner of its box: (1.4, 1.4) is its point nearest to square_a.
SHAPES = {"triangle": (1.4, 1.4, 2, 2)}


def _apply_boxes(qgis, predicates, squares=SQUARES, provider="ogr", crs="EPSG:2154", **extra):
    source = _Layer("squares", [_Feature(i, _BoxGeom(*square)) for i, square in enumerate(squares)], layer_id="squares")
    builder, queue = _builder(qgis, rivers=source)
    target = _Layer("around", [_Feature(fid, _BoxGeom(*box)) for fid, box in AROUND.items()])
    target.provider, target.crs_id = provider, crs
    payload = dict({"predicates": predicates}, **extra)
    assert builder.apply_filter(target, json.dumps(payload)) is True, builder.last_error
    return queue.call_args.args[1], target


def test_bbox_keeps_the_targets_whose_box_meets_the_box_of_one_element(qgis):
    subset, target = _apply_boxes(qgis, ["BBOX"])
    assert subset == "fid IN (1, 2)"
    # No union of the source and no exact predicate: one request, in the source CRS.
    assert qgis.unions == [] and qgis.engines == []
    qgis.processing.run.assert_not_called()
    (request,) = target.requests
    assert request.crs == "EPSG:2154"


def test_bbox_reads_a_file_by_the_bounds_of_its_features(qgis):
    """OGR gives a rectangle the features whose SHAPE meets it: the triangle, whose box alone meets the box of
    square_a, was lost on a GeoPackage or a Shapefile (2026-12-07, final review)."""
    subset, target = _apply_boxes(qgis, ["BBOX"], squares=SQUARES[:1])
    assert subset == "fid IN (1, 2)"
    (request,) = target.requests
    assert request.rect is None
    assert request.expression == ("x_min($geometry) <= 1.0 AND x_max($geometry) >= 0.0 "
                                  "AND y_min($geometry) <= 1.0 AND y_max($geometry) >= 0.0")


@pytest.mark.parametrize("provider", ["memory", "postgres", "spatialite"])
def test_bbox_reads_a_provider_that_compares_boxes_by_rectangle(qgis, monkeypatch, provider):
    """Their rectangle filter uses the index and compares boxes: no need to read the whole layer."""
    monkeypatch.setitem(sys.modules, f"{ROOT}.adapters.backends.source_refusal",
                        types.SimpleNamespace(own_reading=lambda layer: layer))
    subset, target = _apply_boxes(qgis, ["BBOX"], squares=SQUARES[:1], provider=provider)
    assert subset == "fid IN (1, 2)"
    (request,) = target.requests
    assert request.rect == _Rect(0, 0, 1, 1) and request.expression is None


def test_bbox_compares_the_bounds_in_the_crs_of_the_target(qgis):
    """A filter expression is evaluated in the CRS of the layer, before the features are brought to the source's."""
    subset, target = _apply_boxes(qgis, ["BBOX"], squares=SQUARES[:1], crs="EPSG:4326")
    assert qgis.transforms == [("EPSG:2154", "EPSG:4326", "ctx")]
    (request,) = target.requests
    assert request.crs == "EPSG:2154" and request.rect is None
    assert request.expression == ("x_min($geometry) <= 10.0 AND x_max($geometry) >= 0.0 "
                                  "AND y_min($geometry) <= 10.0 AND y_max($geometry) >= 0.0")
    assert subset == "fid IN (1, 2)"


def test_bbox_reads_every_feature_when_the_window_cannot_be_brought_to_the_target(qgis):
    qgis.transform_fails = True
    subset, target = _apply_boxes(qgis, ["BBOX"], squares=SQUARES[:1], crs="EPSG:4326")
    (request,) = target.requests
    assert request.rect is None and request.expression is None
    assert subset == "fid IN (1, 2)"


def test_bbox_uses_the_box_of_each_buffered_element(qgis):
    assert _apply_boxes(qgis, ["BBOX"], buffer_value=2.0)[0] == "fid IN (1, 2, 4)"


def test_bbox_of_elements_the_buffer_erased_keeps_nothing(qgis):
    assert _apply_boxes(qgis, ["BBOX"], buffer_value=-0.6)[0] == "1 = 0"


def test_bbox_tests_the_point_on_surface_of_the_targets_with_centroids(qgis):
    # Boxes grown to 1.45: the point of the triangle (1.4, 1.4) is inside, the one of touching_square (1.5, 0.5) is not.
    assert _apply_boxes(qgis, ["BBOX"], buffer_value=0.45)[0] == "fid IN (1, 2)"
    assert _apply_boxes(qgis, ["BBOX"], buffer_value=0.45, use_centroids=True)[0] == "fid IN (1)"


def test_bbox_or_another_predicate_keeps_what_either_keeps(qgis):
    qgis.relations["between"] = {"intersects", "touches"}
    subset, _ = _apply_boxes(qgis, ["BBOX", "ST_Touches"])
    assert subset == "fid IN (1, 2, 3)"
    assert len(qgis.unions) == 1  # the other predicate is tested against the union, as ever


def test_bbox_with_disjoint_lists_what_either_keeps(qgis):
    # Not the complement form (NOT the intersecting keys): BBOX keeps targets the union meets.
    qgis.relations["touching_square"] = {"intersects"}
    assert _apply_boxes(qgis, ["BBOX", "ST_Disjoint"])[0] == "fid IN (1, 2, 3, 4)"


def test_the_processing_codes_come_from_the_catalog():
    codes = ogr_builder.OGRExpressionBuilder.PREDICATE_CODES
    assert codes["intersects"] == 0 and codes["within"] == 6 and codes["crosses"] == 7
    assert "bbox" not in codes  # native:selectbylocation has no test of the boxes


def test_covers_and_coveredby_codes_are_marked_as_approximations():
    codes = ogr_builder.OGRExpressionBuilder.PREDICATE_CODES
    assert codes["covers"] == codes["contains"]
    assert codes["coveredby"] == codes["within"]
    source = (PLUGIN_ROOT / "adapters" / "backends" / "ogr" / "expression_builder.py").read_text(encoding="utf-8")
    assert "APPROXIMATE" in source


@pytest.mark.parametrize("subset, geometric", [
    ('"st_code" = 3', False),
    ('"name" LIKE \'%contains%\'', False),
    ('"post_status" = \'ok\'', False),
    ('ST_Intersects("geom", X)', True),
    ('Intersects ( "geom", X)', True),
    ('ROWID IN (SELECT id FROM "rtree_t_geom") AND ST_Crosses("geom", X)', True),
])
def test_geometric_filter_detection_uses_function_calls(subset, geometric):
    assert ogr_builder.OGRExpressionBuilder(task_params={})._is_geometric_filter(subset) is geometric


# ---------------------------------------------------------------------------
# Key-list subsets (2026-10-17): QGIS 4.2.3 froze for more than 25 min in
# setSubsetString with "fid" IN (98,687 literals) on a GeoPackage.
# ---------------------------------------------------------------------------

def _gpkg_layer(storage="GPKG"):
    layer = MagicMock()
    layer.dataProvider.return_value.storageType.return_value = storage
    layer.fields.return_value.indexOf.return_value = 0
    return layer


@pytest.mark.parametrize("count, json_form", [(1000, False), (1001, True), (98_687, True)])
def test_large_geopackage_key_list_is_one_json_literal(count, json_form):
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    clause = builder._build_fid_filter_with_values(_gpkg_layer(), list(range(1, count + 1)), "fid")
    if json_form:
        assert clause.startswith('"fid" IN (SELECT value FROM json_each(\'[1,2,3,')
        assert clause.endswith(f",{count}]'))")
        assert ", " not in clause, "one literal, not a list of SQL tokens"
    else:
        assert clause.startswith('"fid" IN (1, 2, 3')


def test_json_key_list_quotes_text_keys():
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    clause = builder._json_key_clause('"cleabs"', ["TRON'1", "TRON2"], numeric=False)
    assert clause == '"cleabs" IN (SELECT value FROM json_each(\'["TRON\'\'1","TRON2"]\'))'


@pytest.mark.parametrize("storage, pk_name, expected", [
    ("GPKG", "fid", True),            # GeoPackage FID column: QGIS feature id == value
    ("GPKG", "ogc_fid", False),       # another column named like the asked field
    ("ESRI Shapefile", "fid", False),
])
def test_geopackage_fid_values_are_the_feature_ids(storage, pk_name, expected):
    layer = _gpkg_layer(storage)
    layer.dataProvider.return_value.pkAttributeIndexes.return_value = [0]
    layer.fields.return_value.at.return_value.name.return_value = pk_name
    assert ogr_builder.OGRExpressionBuilder._pk_is_feature_id(layer, "fid") is expected


def test_other_formats_keep_the_plain_list():
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    clause = builder._build_fid_filter_with_values(_gpkg_layer("ESRI Shapefile"), list(range(2000)), "fid")
    assert clause.startswith('"fid" IN (0, 1, 2')


def _text_key_layer(storage="ESRI Shapefile"):
    """Layer whose key field is a text field (QgsField.isNumeric() False)."""
    layer = _gpkg_layer(storage)
    layer.fields.return_value.__getitem__.return_value.isNumeric.return_value = False
    return layer


def test_text_key_values_are_escaped_literals():
    """2026-10-17: f"'{v}'" let the quote of L'Isle-Jourdain end the literal."""
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    clause = builder._build_fid_filter_with_values(_text_key_layer(), ["L'Isle-Jourdain", "Auch"], "nom")
    assert clause == "\"nom\" IN ('L''Isle-Jourdain', 'Auch')"


def test_text_key_made_of_digits_stays_quoted():
    """'01001' (INSEE code, text field) was read as the number 1001: the first values decided first."""
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    clause = builder._build_fid_filter_with_values(_text_key_layer(), ["01001", "31555"], "insee")
    assert clause == "\"insee\" IN ('01001', '31555')"


def _many_roads(count):
    return _Layer("troncon_de_route", [_Feature(fid, _Geom("near")) for fid in range(count)])


@pytest.mark.parametrize("count, applied", [(1500, True), (5000, True), (5001, False)])
def test_plain_key_list_is_bounded_on_other_formats(qgis, count, applied):
    qgis.relations["near"] = {"intersects"}
    queue = MagicMock()
    builder = ogr_builder.OGRExpressionBuilder(task_params={"_subset_queue_callback": queue})
    builder._get_primary_key = lambda layer: "fid"
    builder.source_geom = _rivers(3)
    roads = _many_roads(count)
    assert builder.apply_filter(roads, '{"predicates": ["ST_Intersects"]}') is applied
    if applied:
        queue.assert_called_once()
        assert any("rescans the list" in w for w in builder.warnings)
    else:
        queue.assert_not_called()
        assert "is left unfiltered" in builder.last_error
        # 2026-10-17: the refusal reaches the message bar (user_warnings)
        assert builder.user_warnings == [builder.last_error]


def test_refusal_says_the_previous_filter_is_kept(qgis):
    qgis.relations["near"] = {"intersects"}
    builder = ogr_builder.OGRExpressionBuilder(task_params={"_subset_queue_callback": MagicMock()})
    builder._get_primary_key = lambda layer: "fid"
    builder.source_geom = _rivers(3)
    roads = _many_roads(5001)
    roads.subset = '"nature" = \'x\''
    roads.all_features = roads.features
    assert builder.apply_filter(roads, '{"predicates": ["ST_Intersects"]}', roads.subset, "AND") is False
    assert "keeps its previous filter" in builder.last_error


@pytest.mark.parametrize("provider, storage, bounded", [
    ("ogr", "ESRI Shapefile", True),
    ("ogr", "GeoJSON", True),
    ("ogr", "GPKG", False),
    ("postgres", "PostgreSQL database with PostGIS extension", False),
    ("memory", "Memory storage", True),           # QgsExpression scans the list per feature
    ("WFS", "", False),
])
def test_key_list_bound_only_for_ogr_files(provider, storage, bounded):
    layer = MagicMock()
    layer.providerType.return_value = provider
    layer.dataProvider.return_value.storageType.return_value = storage
    assert ogr_builder.OGRExpressionBuilder._rescans_key_lists(layer) is bounded


@pytest.mark.parametrize("values, numeric, expected", [
    ([1, 2**60 + 1], True, "[1,1152921504606846977]"),        # int64 beyond 2^53 kept exact
    ([3.0, "42", None], True, "[3,42]"),                       # integral float, digit string, None dropped
    ([1.5], True, "[1.5]"),                                  # a non-integral number is not truncated
    (["TRON'1", "Ü"], False, '["TRON\'\'1","Ü"]'),
    (["²", "-²"], True, '["²","-²"]'),                       # Unicode digits: isdigit() lies, int() refuses
])
def test_json_key_clause_keeps_the_values(values, numeric, expected):
    clause = ogr_builder.OGRExpressionBuilder(task_params={})._json_key_clause('"k"', values, numeric)
    assert clause == f"\"k\" IN (SELECT value FROM json_each('{expected}'))"


def test_json_key_clause_huge_digit_string_is_left_as_text():
    huge = "9" * 5000  # Python 3.11+ reads no such integer (int max str digits): no ValueError
    clause = ogr_builder.OGRExpressionBuilder(task_params={})._json_key_clause('"k"', [huge, 7], numeric=True)
    assert clause == f"\"k\" IN (SELECT value FROM json_each('[\"{huge}\",7]'))"


# ---------------------------------------------------------------------------
# Stable key and web-service guards (2026-10-17)
# ---------------------------------------------------------------------------

WFS_URI = "typename='ADMINEXPRESS-COG.LATEST:commune' url='https://data.geopf.fr/wfs/ows' version='auto'"


class _KeyField:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class _KeyFields:
    def __init__(self, names):
        self._names = list(names)

    def __iter__(self):
        return iter(_KeyField(name) for name in self._names)

    def indexOf(self, name):
        return self._names.index(name) if name in self._names else -1

    def at(self, index):
        return _KeyField(self._names[index])


class _ServiceLayer(_Layer):
    """A web layer (WFS by default) with real field names."""

    def __init__(self, *args, provider="WFS", source=WFS_URI, field_names=("nom", "population"), **kwargs):
        super().__init__(*args, **kwargs)
        self._provider, self._source, self._field_names = provider, source, list(field_names)

    def providerType(self):
        return self._provider

    def source(self):
        return self._source

    def fields(self):
        return _KeyFields(self._field_names)

    def dataProvider(self):
        return types.SimpleNamespace(storageType=lambda: "", pkAttributeIndexes=lambda: [])


@pytest.mark.parametrize("provider, source, field_names, expected", [
    ("ogr", "/data/communes.shp", ["nom", "population"], "$id"),        # was "population"
    ("ogr", "/data/communes.shp", ["nom", "population", "ID"], "$id"),  # "ID" not proven unique here
    ("WFS", WFS_URI, ["cleabs", "nom_officiel", "code_insee", "population"], "cleabs"),
    ("WFS", WFS_URI, ["fid", "population"], "$id"),                     # a WFS "fid" is never trusted
])
def test_primary_key_never_falls_back_to_the_first_integer_field(provider, source, field_names, expected, monkeypatch):
    """Names only: the uniqueness probe is kept out (see test_stable_key.py).

    It was out only when another test had left a stand-in of the plugin package: run alone, the real probe was
    imported and found "ID" unique on this stand-in layer."""
    monkeypatch.setitem(sys.modules, f"{ROOT}.adapters.qgis.source_capability_probe", None)  # import halted
    layer = _ServiceLayer("communes", provider=provider, source=source, field_names=field_names)
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    assert builder._get_primary_key(layer) == expected


@pytest.mark.parametrize("storage, provider, pk_field, expected", [
    # 2026-12-27: fid IN (1, 2) read a field "fid" of the file; in capitals, OGR SQL reads the feature id
    ("ESRI Shapefile", "ogr", "$id", "FID IN (1, 2)"),
    ("GeoJSON", "ogr", "$id", "FID IN (1, 2)"),
    ("CSV", "ogr", "$id", "FID IN (1, 2)"),
    ("GPKG", "ogr", "fid", '"fid" IN (1, 2)'),
    ("Memory storage", "memory", "$id", "$id IN (1, 2)"),
])
def test_the_feature_ids_are_written_as_the_format_reads_them(storage, provider, pk_field, expected):
    layer = _ServiceLayer("communes", provider=provider, source="/data/communes", field_names=["fid", "nom"])
    layer.dataProvider = lambda: types.SimpleNamespace(storageType=lambda: storage, pkAttributeIndexes=lambda: [])
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    builder._get_primary_key = lambda asked: pk_field
    assert builder._build_fid_filter(layer, [1, 2]) == expected


@pytest.mark.parametrize("storage", ["GPKG", "ESRI Shapefile"])
def test_a_quote_in_the_name_of_the_key_is_doubled(storage):
    """2026-12-27: "a"b" IN (1) kept nothing on a GeoPackage, without an error."""
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    assert builder._build_fid_filter_with_values(_gpkg_layer(storage), [1], 'a"b') == '"a""b" IN (1)'
    many = builder._build_fid_filter_with_values(_gpkg_layer("GPKG"), list(range(1001)), 'a"b')
    assert many.startswith('"a""b" IN (SELECT value FROM json_each(')


@pytest.mark.parametrize("pk_field, key_count, refused", [
    ("$id", None, True), ("$id", 12, False),  # asked once, before the features are read
    ("nom", None, False),                     # a key field: its values are listed
])
def test_a_file_where_nothing_reads_the_feature_id_is_refused(monkeypatch, pk_field, key_count, refused):
    monkeypatch.setattr(ogr_builder, "feature_ids_refusal", lambda layer: "communes: rename the field")
    layer = _ServiceLayer("communes", provider="ogr", source="/data/communes.shp", field_names=["FID", "nom"])
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    builder._get_primary_key = lambda asked: pk_field
    assert (builder._key_list_refusal(layer, key_count) is not None) is refused


def test_primary_key_is_the_stable_key_of_the_probe(monkeypatch):
    monkeypatch.setattr(ogr_builder, "stable_key", lambda layer: ogr_builder.KeyChoice("ID", "named"))
    layer = _ServiceLayer("communes", provider="ogr", source="/data/communes.shp", field_names=["ID", "nom"])
    assert ogr_builder.OGRExpressionBuilder(task_params={})._get_primary_key(layer) == "ID"


def test_virtual_layer_without_key_is_refused(qgis):
    """QGIS 3.44 / 4.2: on a virtual layer without uid, fid IN / $id IN keep 0 feature without an error."""
    qgis.relations["near"] = {"intersects"}
    queue = MagicMock()
    builder = ogr_builder.OGRExpressionBuilder(task_params={"_subset_queue_callback": queue})
    builder.source_geom = _rivers(3)
    view = _ServiceLayer("vue", [_Feature(1, _Geom("near"))], provider="virtual", source="?query=SELECT * FROM t")
    assert builder.apply_filter(view, '{"predicates": ["ST_Intersects"]}') is False
    assert "virtual layer" in builder.last_error and builder.user_warnings == [builder.last_error]
    queue.assert_not_called()


def _with_text_key(layer):
    field = MagicMock()
    field.isNumeric.return_value = False
    fields = MagicMock()
    fields.indexOf.side_effect = lambda name: 0 if name == "name" else -1
    fields.__getitem__ = MagicMock(return_value=field)
    layer.fields = lambda: fields
    return layer


def test_memory_text_keys_are_qgis_expression_literals():
    r"""A backslash is an escape in a QGIS expression: 'b\c' matched nothing on a memory layer."""
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    memory = _ServiceLayer("m", provider="memory", source="Point?crs=EPSG:4326", field_names=["name"])
    clause = builder._build_fid_filter_with_values(_with_text_key(memory), ["b\\c", "L'Isle"], "name")
    assert clause == '"name" IN (' + "'b" + "\\" * 2 + "c', 'L''Isle')"
    shapefile = _ServiceLayer("s", provider="ogr", source="/data/x.shp", field_names=["name"])
    clause = builder._build_fid_filter_with_values(_with_text_key(shapefile), ["b\\c"], "name")
    assert clause == '"name" IN (' + "'b" + "\\" + "c')"


def test_null_qvariant_keys_are_dropped():
    class _Null:
        def isNull(self):
            return True

    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    clause = builder._json_key_clause('"k"', [1, _Null(), 2], numeric=True)
    assert clause == '"k" IN (SELECT value FROM json_each(\'[1,2]\'))'


def test_web_service_without_key_is_refused_before_any_request(qgis):
    qgis.relations["near"] = {"intersects"}
    queue = MagicMock()
    builder = ogr_builder.OGRExpressionBuilder(task_params={"_subset_queue_callback": queue})
    builder.source_geom = _rivers(3)
    communes = _ServiceLayer("communes", [_Feature(1, _Geom("near"))])
    assert builder.apply_filter(communes, '{"predicates": ["ST_Intersects"]}') is False
    assert "no unique key field" in builder.last_error and "is left unfiltered" in builder.last_error
    assert builder.user_warnings == [builder.last_error]
    assert not communes.requests, "refused before reading the service"
    queue.assert_not_called()


@pytest.mark.parametrize("count, applied", [(500, True), (501, False)])
def test_web_service_key_list_is_bounded(qgis, count, applied):
    qgis.relations.update({f"commune{i}": {"intersects"} for i in range(count)})
    queue = MagicMock()
    builder = ogr_builder.OGRExpressionBuilder(task_params={"_subset_queue_callback": queue})
    builder.source_geom = _rivers(3)
    builder._fetch_pk_values = lambda layer, ids, pk: [f"COMMUNE_{i:06d}" for i in sorted(ids)]
    communes = _ServiceLayer("communes", [_Feature(i, _Geom(f"commune{i}")) for i in range(count)],
                             field_names=["cleabs", "population"])
    # The network execution is covered with real QGIS by check_stream_vector_spatial.
    # This harness verifies the shared refusal and literal contract independently.
    refusal = builder._key_list_refusal(communes, count)
    assert (refusal is None) is applied
    if applied:
        subset = builder._build_fid_filter_with_values(
            communes, [f'COMMUNE_{i:06d}' for i in range(count)], 'cleabs')
        assert subset.startswith("\"cleabs\" IN ('COMMUNE_000000', ")
    else:
        assert "more than the 500 sent to a web service" in refusal
        queue.assert_not_called()


def test_oracle_key_lists_are_split_by_1000():
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    layer = _ServiceLayer("communes", provider="oracle", source="dbname='x' table=\"A\".\"COMMUNES\"",
                          field_names=["ID"])
    clause = builder._in_list(layer, '"ID"', [str(i) for i in range(2500)])
    assert clause.count(" IN (") == 3 and clause.startswith('("ID" IN (0, 1') and " OR " in clause
    assert builder._in_list(_ServiceLayer("x", provider="mssql", source="", field_names=["ID"]), '"ID"',
                            ["1", "2"]) == '"ID" IN (1, 2)'


def test_memory_layer_without_key_is_filtered_by_feature_id():
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    layer = _ServiceLayer("points", provider="memory", source="Point?crs=EPSG:2154", field_names=["nom"])
    assert builder._build_fid_filter(layer, [3, 7]) == "$id IN (3, 7)"


class _NoDecodeRegistry:
    """QGIS 3.44 decodes nothing for a WFS URI."""

    def decodeUri(self, provider, source):
        return {}

    def encodeUri(self, provider, parts):  # pragma: no cover - must not be used
        raise AssertionError("encodeUri without parts")


def test_unfiltered_web_layer_when_decode_uri_gives_nothing(qgis, monkeypatch):
    made = []

    class _ClonedWfs:
        def __init__(self, source, name, provider):
            made.append((source, provider))
            self._subset = "\"nom_officiel\" = 'Auch'"

        def isValid(self):
            return True

        def subsetString(self):
            return self._subset

        def setSubsetString(self, subset):
            self._subset = subset
            return True

    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProviderRegistry",
                        types.SimpleNamespace(instance=lambda: _NoDecodeRegistry()))
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorLayer", _ClonedWfs)
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    layer = _ServiceLayer("communes", subset="\"nom_officiel\" = 'Auch'",
                          source="filter='\"nom_officiel\" = ''Auch''' " + WFS_URI)
    clone = builder._unfiltered_target(layer)
    assert isinstance(clone, _ClonedWfs) and clone.subsetString() == ""
    assert made == [(layer.source(), "WFS")]


def test_unfiltered_target_drops_the_wfs_filter_key(qgis, monkeypatch):
    seen = {}

    class _Registry2:
        def decodeUri(self, provider, source):
            return {"path": "communes", "filter": "\"a\" = 1", "typename": "x"}

        def encodeUri(self, provider, parts):
            seen.update(parts)
            return "clone:communes"

    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProviderRegistry",
                        types.SimpleNamespace(instance=lambda: _Registry2()))
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    layer = _ServiceLayer("communes", subset="\"a\" = 1", layer_id="communes")
    builder._unfiltered_target(layer)
    assert "filter" not in seen and seen["typename"] == "x"


@pytest.mark.parametrize("opened", [True, False])
def test_unfiltered_memory_layer_is_read_from_its_copy(qgis, monkeypatch, opened):
    """2026-12-16: read through its subset, « Disjoint » took the features it hides for apart from the source."""
    copy = object() if opened else None
    monkeypatch.setitem(sys.modules, f"{ROOT}.adapters.backends.source_refusal",
                        types.SimpleNamespace(memory_copy=lambda layer: copy))
    builder = ogr_builder.OGRExpressionBuilder(task_params={})
    layer = _ServiceLayer("points", subset="\"type\" = 'cafe'", provider="memory", source="Point?crs=EPSG:2154")
    target = builder._unfiltered_target(layer)
    assert target is (copy if opened else layer) and (target in builder._temp_layers_keep_alive) is opened


@pytest.mark.parametrize("subset, old_subset, operator, expected", [
    ("", None, None, "fid IN (1, 2, 3, 5, 6)"),
    ('"fid" IN (1, 3, 4)', '"fid" IN (1, 3, 4)', "AND", "fid IN (1, 3)")], ids=["whole", "through its filter"])
def test_a_memory_target_is_not_read_where_it_is_edited(qgis, monkeypatch, subset, old_subset, operator, expected):
    """2026-12-28: the worker read the features of the layer of the project, that the main thread changes as the edits of
    the layer are saved. The result is the same, the filter of before too: the new keys alone."""
    layer, shown = _roads(subset=subset), _roads(visible={1, 3, 4} if subset else None, subset=subset)
    layer.provider = shown.provider = "memory"
    monkeypatch.setitem(sys.modules, f"{ROOT}.adapters.backends.source_refusal", types.SimpleNamespace(
        own_reading=lambda given: shown if given is layer else given))
    done = []
    worker = threading.Thread(target=lambda: done.append(
        _apply(qgis, "ST_Intersects", roads=layer, old_subset=old_subset, operator=operator)))
    worker.start()
    worker.join()
    (found, _), = done
    assert found == expected and layer.requests == [] and len(shown.requests) == 1


@pytest.mark.parametrize("operator, old_subset, said", [
    (None, None, True), ("OR", "\"type\" = 'cafe'", True), ("AND NOT", "\"type\" = 'cafe'", False)])
def test_a_target_searched_within_its_filter_is_said_beside_its_count(qgis, monkeypatch, operator, old_subset, said):
    """2026-12-28: « Replace » or « Add » on a layer that cannot be read without its filter leaves out what the filter
    hides: only a line of the log said it. « Exclude » finds the same features either way."""
    monkeypatch.setattr(ogr_builder, "translate", lambda _context, text: text)
    notes = []
    task = types.SimpleNamespace(_note_result=lambda why, layer_ids=None: notes.append((why, layer_ids)))
    monkeypatch.setitem(sys.modules, f"{ROOT}.adapters.backends.source_refusal",
                        types.SimpleNamespace(memory_copy=lambda layer: None))
    builder = ogr_builder.OGRExpressionBuilder(task_params={"_parent_task": task})
    layer = _ServiceLayer("points", subset="\"type\" = 'cafe'", provider="memory", source="Point?crs=EPSG:2154")
    assert builder._unfiltered_target(layer, old_subset, operator) is layer
    assert notes == ([("Only the features the previous filter showed were searched: this layer cannot be read without it.",
                       [layer.id()])] if said else [])
