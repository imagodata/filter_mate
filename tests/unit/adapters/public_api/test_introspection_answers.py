# -*- coding: utf-8 -*-
"""Answers of the introspection tools.

Audit 2026-11-18: ``layer_statistics`` ranked its groups by number of features whatever was asked.

"Which commune has the largest built area?", grouped by commune with ``measure=area``, answered with the ten
communes holding the most buildings: when the true largest was not among them, only ``truncated`` said so.
The module is loaded for real under a synthetic package; layers are small stand-ins (see test_operations.py).
"""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_statistics_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.domain", _ROOT / "core" / "domain"),
                       (".core.services", _ROOT / "core" / "services"), (".adapters", _ROOT / "adapters"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api"),
                       (".adapters.qgis", _ROOT / "adapters" / "qgis"),
                       (".adapters.qgis.coverage_layers", _ROOT / "adapters" / "qgis" / "coverage_layers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.public_api.introspection")


introspection = _load()


def test_vector_details_keep_default_field_keys_for_api_clients(monkeypatch):
    from unittest.mock import MagicMock
    stored = MagicMock()
    stored.name.return_value, stored.typeName.return_value, stored.alias.return_value = "name", "String", ""
    virtual = MagicMock()
    virtual.name.return_value, virtual.typeName.return_value, virtual.alias.return_value = "total", "Real", "Total"
    layer = MagicMock()
    layer.fields.return_value = [stored, virtual]
    layer.dataProvider.return_value.fields.return_value = [stored]
    monkeypatch.setattr(introspection, "exact_feature_count", lambda layer: 10)
    monkeypatch.setattr(introspection, "sql_dialect", lambda layer: "ogr_sql")
    assert introspection._vector_details(layer)["fields"] == [
        {"name": "name", "type": "String", "alias": "", "filterable": True},
        {"name": "total", "type": "Real", "alias": "Total", "filterable": False}]


def test_vector_details_say_why_a_count_is_not_that_of_what_was_asked(monkeypatch):
    """2026-12-28: the dock said « ≈ 33 », the agent told 33 as an exact number."""
    from unittest.mock import MagicMock
    monkeypatch.setattr(introspection, "exact_feature_count", lambda layer: 33)
    monkeypatch.setattr(introspection, "sql_dialect", lambda layer: "ogr_sql")
    why = "Approximate distance: 100 m measured in EPSG:3857 are 71 m on the ground here."
    monkeypatch.setattr(introspection, "result_note", lambda layer: why)
    details = introspection._vector_details(MagicMock())
    assert details["feature_count"] == 33 and details["approximate"] == why
    monkeypatch.setattr(introspection, "result_note", lambda layer: "")
    assert "approximate" not in introspection._vector_details(MagicMock())


def test_vector_details_tell_the_fields_worth_a_widget_and_those_worth_none_from_one_reading(monkeypatch):
    """Review of 26/12/2026: no test read ``widget_fields`` where describe_layer takes it; and the layer was read
    once for ``avoid`` and once more for it when the time ran out."""
    from unittest.mock import MagicMock
    name, total = MagicMock(), MagicMock()
    name.name.return_value, name.typeName.return_value, name.alias.return_value = "name", "String", ""
    total.name.return_value, total.typeName.return_value, total.alias.return_value = "total", "Real", ""
    layer = MagicMock()
    layer.fields.return_value = layer.dataProvider.return_value.fields.return_value = [name, total]
    monkeypatch.setattr(introspection, "exact_feature_count", lambda layer: 10)
    monkeypatch.setattr(introspection, "sql_dialect", lambda layer: "ogr_sql")
    readings = []
    monkeypatch.setattr(introspection, "_told", lambda read: readings.append(read) or (
        {"total": "constant"}, {"name": "name"}))
    details = introspection._vector_details(layer)
    assert details["widget_fields"] == {"name": "name"} and readings == [layer]
    assert [field.get("avoid") for field in details["fields"]] == [None, "constant"]
    monkeypatch.setattr(introspection, "_told", lambda read: ({}, {}))
    assert "widget_fields" not in introspection._vector_details(layer)  # not a key more for a layer not read


def test_what_cannot_be_told_of_the_fields_describes_the_layer_as_before():
    assert introspection._told(object()) == ({}, {})  # the reading is not there (this package), or fails


class _Field:
    def __init__(self, name, numeric):
        self._name, self._numeric = name, numeric

    def name(self):
        return self._name

    def isNumeric(self):
        return self._numeric

    def isDateOrTime(self):
        return False


class _Fields:
    def __init__(self, *fields):
        self._fields = list(fields)

    def lookupField(self, name):
        return next((index for index, field in enumerate(self._fields) if field.name() == name), -1)

    def at(self, index):
        return self._fields[index]

    def names(self):
        return [field.name() for field in self._fields]


class _Geometry:
    def __init__(self, size):
        self.size = size

    def isNull(self):
        return False


class _Feature:
    def __init__(self, commune, pop, size):
        self._attributes, self._geometry = [commune, pop], _Geometry(size)

    def attribute(self, index):
        return self._attributes[index]

    def geometry(self):
        return self._geometry


class _Layer:
    def __init__(self, features):
        self._features = features

    def name(self):
        return "buildings"

    def fields(self):
        return _Fields(_Field("commune", False), _Field("pop", True))

    def getFeatures(self, request):
        return iter(self._features)

    def selectedFeatureCount(self):
        return 0


@pytest.fixture
def buildings(monkeypatch):
    """Twelve communes: "big" has two huge buildings, the other eleven have three small ones each."""
    features = [_Feature("big", 1000, 500), _Feature("big", 900, 400)]
    for number in range(11):
        features.extend(_Feature(f"c{number:02d}", 10, 5) for _ in range(3))
    layer = _Layer(features)
    monkeypatch.setattr(introspection, "_vector_layer", lambda reference: layer)
    monkeypatch.setattr(introspection, "_refuse_web_service", lambda layer: None)
    monkeypatch.setattr(introspection, "features_to_read", lambda layer: len(features))
    monkeypatch.setattr(introspection, "_request", lambda *args: None)
    monkeypatch.setattr(introspection, "_measurer", lambda layer, measure: (lambda geometry: geometry.size, "m2", ""))
    return layer


def test_the_groups_are_ranked_by_the_measure_asked(buildings):
    answer = introspection.layer_statistics("buildings", group_by="commune", measure="area", limit=10)
    assert answer["ranked_by"] == "sum" and answer["truncated"] and answer["groups_total"] == 12
    assert answer["groups"][0]["value"] == "big" and answer["groups"][0]["sum"] == 900
    sums = [row["sum"] for row in answer["groups"]]
    assert sums == sorted(sums, reverse=True)


def test_the_groups_are_ranked_by_the_sum_of_a_numeric_field(buildings):
    answer = introspection.layer_statistics("buildings", "pop", group_by="commune", limit=3)
    assert answer["ranked_by"] == "sum" and answer["groups"][0]["value"] == "big"


def test_without_a_field_or_a_measure_the_groups_are_ranked_by_features(buildings):
    answer = introspection.layer_statistics("buildings", group_by="commune", limit=3)
    assert answer["ranked_by"] == "feature_count" and answer["groups"][0]["value"] != "big"
    assert answer["groups"][0]["feature_count"] == 3
    text = introspection.layer_statistics("buildings", "commune", group_by="commune", limit=3)
    assert text["ranked_by"] == "feature_count"


def test_a_crs_without_identifier_is_given_by_its_description():
    """Review 2026-11-18: authid() is "" for a CRS defined in the project: map_context gave no CRS, so a change of it
    could not be told to the model."""
    class Crs:
        def __init__(self, authid, description):
            self._authid, self._description = authid, description

        def authid(self):
            return self._authid

        def description(self):
            return self._description

    assert introspection._crs_label(Crs("EPSG:2154", "RGF93 v1 / Lambert-93")) == "EPSG:2154"
    assert introspection._crs_label(Crs("", "Custom Lambert")) == "Custom Lambert"
    assert introspection._crs_label(Crs("", "")) == ""


# --- a web service read in its area (audit of 2026-11-30, T9 and T10) ------------------------------------------------

class _ServiceLayer(_Layer):
    """A WFS layer: 'commune' and 'pop' come from its server, 'density' is a virtual field of the project."""

    def __init__(self, features, virtual=("density",)):
        super().__init__(features)
        self._virtual = virtual

    def fields(self):
        return _Fields(_Field("commune", False), _Field("pop", True), *(_Field(name, True) for name in self._virtual))

    def dataProvider(self):
        return types.SimpleNamespace(fields=lambda: [_Field("commune", False), _Field("pop", True)])

    def subsetString(self):
        return ""


@pytest.fixture
def service(monkeypatch):
    """The read of a service in an area, a stand-in that notes the busy guard it ran under."""
    from types import SimpleNamespace
    operations = sys.modules[f"{_PKG}.adapters.public_api.operations"]
    reads = []

    def read(layer, rect, cap, seconds, expression="", own_filter=True):
        reads.append(list(operations._RUNNING))
        return SimpleNamespace(features=[_Feature("big", 1000, 500), _Feature("c00", 10, 5)], complete=True,
                               reason="", announced=None)
    area = types.ModuleType(f"{_PKG}.adapters.qgis.service_area")
    area.read, area.count = read, None
    materializer = types.ModuleType(f"{_PKG}.adapters.qgis.remote_materializer")
    materializer.materialization_limits = lambda options: SimpleNamespace(max_features=1000, timeout_seconds=30.0)
    config = types.ModuleType(f"{_PKG}.config")
    config.__path__ = []
    config_module = types.ModuleType(f"{_PKG}.config.config")
    config_module.ENV_VARS = {}
    for name, module in (("adapters.qgis.service_area", area), ("adapters.qgis.remote_materializer", materializer),
                         ("config", config), ("config.config", config_module)):
        monkeypatch.setitem(sys.modules, f"{_PKG}.{name}", module)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis"], "service_area", area, raising=False)
    monkeypatch.setattr(introspection, "_copyable_service", lambda layer: True)
    monkeypatch.setattr(introspection, "_service_zone", lambda layer: (None, "the area"))
    monkeypatch.setattr(introspection, "_json_value", lambda value: value)
    return SimpleNamespace(reads=reads, running=operations._RUNNING)


@pytest.mark.parametrize("call", [
    lambda layer: introspection.field_values("wfs", "commune"),
    lambda layer: introspection.field_values("wfs", "density"),
    lambda layer: introspection.layer_statistics("wfs", "pop", group_by="density"),
])
def test_a_service_with_virtual_or_joined_fields_is_refused_before_it_is_read(service, monkeypatch, call):
    """The service is read through a copy of the fields of its server: an index of the layer past them was a KeyError,
    and a copy whose fields differ from the layer's read as "the service did not answer"."""
    layer = _ServiceLayer([])
    monkeypatch.setattr(introspection, "_vector_layer", lambda reference: layer)
    with pytest.raises(ValueError, match="virtual or joined fields.*density"):
        call(layer)
    assert service.reads == []


def test_a_service_read_holds_the_busy_guard(service, monkeypatch):
    """A REST call queued during the read (remove_layers) ran in its event loop, then the layer was gone."""
    monkeypatch.setattr(introspection, "_vector_layer", lambda reference: _ServiceLayer([], virtual=()))
    answer = introspection.field_values("wfs", "commune")
    assert answer["values"] == ["big", "c00"]
    assert service.reads == [["a service read"]] and service.running == []


def test_a_service_read_inside_another_operation_is_refused(service, monkeypatch):
    monkeypatch.setattr(introspection, "_vector_layer", lambda reference: _ServiceLayer([], virtual=()))
    service.running.append("local_copy")
    try:
        with pytest.raises(ValueError, match="already running local_copy"):
            introspection.field_values("wfs", "commune")
        assert service.reads == [] and service.running == ["local_copy"]
    finally:
        service.running.clear()


# --- the fields a style is drawn by (21/12/2026) ------------------------------------------------------------------

class _Rule:
    def __init__(self, text):
        self._text = text

    def filterExpression(self):
        return self._text


class _Renderer:
    """A renderer of QGIS: its type, the field or the expression it classifies on when it has one
    (``classAttribute``), and for one by rules the filters of its rules (``rootRule().descendants()``)."""

    def __init__(self, kind, rules=None, attribute=None):
        self._kind = kind
        if attribute is not None:
            self.classAttribute = lambda: attribute
        if rules is not None:
            self.rootRule = lambda: types.SimpleNamespace(descendants=lambda: [_Rule(text) for text in rules])

    def type(self):
        return self._kind


class _Expression:
    """QgsExpression: the columns a text reads are its names in double quotes; ``$currentfeature`` reads them all."""

    def __init__(self, text):
        self._text = text

    def referencedColumns(self):
        if "broken" in self._text:
            raise RuntimeError("a parser error")
        import re
        every = {"#!allattributes!#"} if "$currentfeature" in self._text else set()
        return set(re.findall(r'"([^"]+)"', self._text)) | every


class _Drawn:
    def __init__(self, renderer, names=("status", "kind", "name")):
        self._renderer, self._names = renderer, names

    def renderer(self):
        return self._renderer

    def fields(self):
        return types.SimpleNamespace(names=lambda: list(self._names))

    def labelsEnabled(self):
        return False

    def opacity(self):
        return 1.0

    def hasScaleBasedVisibility(self):
        return False


@pytest.fixture
def drawn(monkeypatch):
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsExpression", _Expression, raising=False)
    monkeypatch.setattr(core, "QgsFeatureRequest", types.SimpleNamespace(ALL_ATTRIBUTES="#!allattributes!#"),
                        raising=False)
    from importlib import import_module
    monkeypatch.setattr(import_module(f"{_PKG}.adapters.public_api.map_coherence"), "layer_colors", lambda layer: [])
    return lambda layer: introspection._style(layer, introspection.LayerKind.VECTOR)


BY_STATUS = ['"kind" = \'cabinet\'', '"status" = \'todo\' OR "status" IS NULL', '"status" = \'done\'',
             '"kind" = \'manhole\'', '"status" = \'todo\'', '"status" = \'done\' AND "gone" = 1', ""]


def test_a_rule_based_style_says_the_fields_its_rules_read_the_most_read_first(drawn):
    """The style of the product owner: rules by status within rules by kind of structure. The status is what the
    colours follow, read by more rules than the kind: it comes first, whatever the alphabet says."""
    style = drawn(_Drawn(_Renderer("RuleRenderer", BY_STATUS)))
    assert style["renderer"] == "RuleRenderer" and style["fields"] == ["status", "kind"]
    assert "field" not in style


def test_a_style_by_a_field_says_that_field_and_no_fields(drawn):
    style = drawn(_Drawn(_Renderer("categorizedSymbol", attribute="status")))
    assert style["field"] == "status" and "fields" not in style


def test_a_style_by_an_expression_says_the_fields_the_expression_reads(drawn):
    style = drawn(_Drawn(_Renderer("categorizedSymbol", attribute='"status" || "kind"')))
    assert style["fields"] == ["kind", "status"]


def test_a_field_is_named_as_the_layer_writes_it(drawn):
    style = drawn(_Drawn(_Renderer("RuleRenderer", ['"STATUS" = 1']), names=("Status", "kind")))
    assert style["fields"] == ["Status"]


def test_the_fields_of_a_style_are_eight_at_most_and_cut(drawn):
    names = [f"f{number}" for number in range(12)] + ["zz", "x" * 300]
    rules = [f'"{name}" = 1' for name in names] + ['"zz" = 2', '"zz" = 3']
    style = drawn(_Drawn(_Renderer("RuleRenderer", rules), names))
    assert len(style["fields"]) == 8 and style["fields"] == ["zz"] + sorted(names[:12])[:7]
    long = drawn(_Drawn(_Renderer("RuleRenderer", ['"' + "x" * 300 + '" = 1']), ["x" * 300]))
    assert long["fields"] == ["x" * introspection.MAX_VALUE_CHARS]


@pytest.mark.parametrize("rules", [
    [], [""], ['"nothing of the layer" = 1'],
    ['"status" = 1', "attribute($currentfeature, 'kind') = 2"],  # every attribute: no field to name
])
def test_a_style_that_reads_everything_or_no_field_says_no_fields(drawn, rules):
    assert "fields" not in drawn(_Drawn(_Renderer("RuleRenderer", rules)))


def test_a_style_that_draws_no_class_says_no_fields(drawn):
    """A single symbol sized or turned by a field has one colour: a chart of that field takes nothing from it."""
    assert "fields" not in drawn(_Drawn(_Renderer("singleSymbol")))


def test_a_style_that_cannot_say_its_fields_is_no_failure(drawn):
    renderer = _Renderer("RuleRenderer", [])
    renderer.rootRule = lambda: (_ for _ in ()).throw(RuntimeError("wrapped C++ object deleted"))
    style = drawn(_Drawn(renderer))
    assert style["renderer"] == "RuleRenderer" and "fields" not in style
    style = drawn(_Drawn(_Renderer("RuleRenderer", ['"status" = 1', 'broken "kind"'])))
    assert style["fields"] == ["status"], "a rule that cannot be read is left out"


def test_a_build_of_qgis_without_the_mark_of_every_attribute_is_no_failure(drawn, monkeypatch):
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsFeatureRequest", types.SimpleNamespace(), raising=False)
    assert drawn(_Drawn(_Renderer("RuleRenderer", ['"status" = 1'])))["fields"] == ["status"]
    assert "fields" not in drawn(_Drawn(_Renderer("RuleRenderer", ["attribute($currentfeature, 'kind') = 2"])))


def _named_fields(count):
    from unittest.mock import MagicMock
    made = []
    for rank in range(1, count + 1):
        field = MagicMock()
        field.name.return_value, field.typeName.return_value, field.alias.return_value = f"f{rank}", "String", ""
        made.append(field)
    return made


class _OriginFields(list):
    """QgsFields as far as describe_layer asks: 1 the source, 2 a join, 4 an expression."""

    def __init__(self, fields, origins=()):
        super().__init__(fields)
        self.origins = dict(origins)

    def fieldOrigin(self, index):  # noqa: N802 - QGIS
        return self.origins.get(index, 1)


def _described(monkeypatch, fields):
    from unittest.mock import MagicMock
    layer = MagicMock()
    layer.fields.return_value = fields
    layer.dataProvider.return_value.fields.return_value = list(fields)[:1]
    monkeypatch.setattr(introspection, "exact_feature_count", lambda layer: 10)
    monkeypatch.setattr(introspection, "sql_dialect", lambda layer: "ogr_sql")
    monkeypatch.setattr(introspection, "_told", lambda read: ({}, {}))
    return introspection._vector_details(layer)


def test_the_fields_whose_values_are_not_read_are_counted_and_placed(monkeypatch):
    """Audit 27/12/2026: past the 40th field nothing was read, and nothing said it."""
    assert "fields_unread" not in _described(monkeypatch, _OriginFields(_named_fields(40)))
    told = _described(monkeypatch, _OriginFields(_named_fields(60)))
    assert "last 20 of fields" in told["fields_unread"] and "'f41'" in told["fields_unread"]
    assert len(told["fields"]) == 60


def test_the_fields_not_listed_are_counted_and_named(monkeypatch):
    told = _described(monkeypatch, _OriginFields(_named_fields(introspection.MAX_FIELDS + 10)))
    assert len(told["fields"]) == introspection.MAX_FIELDS
    assert "10 more are not listed" in told["fields_unread"] and "f501 (String)" in told["fields_unread"]
    assert "f510 (String)" in told["fields_unread"]
    huge = _described(monkeypatch, _OriginFields(_named_fields(introspection.MAX_FIELDS + 5000)))
    assert len(huge["fields_unread"]) < 2000 and "5000 more are not listed" in huge["fields_unread"]


def test_virtual_and_joined_fields_are_marked_and_no_other(monkeypatch):
    fields = _described(monkeypatch, _OriginFields(_named_fields(4), {1: 2, 2: 4, 3: 3}))["fields"]
    assert [field.get("origin") for field in fields] == [None, "joined", "virtual", None]


# --- the links of a layer (28/12/2026): its relations, then those the project says without one, and which are followed


@pytest.fixture
def linked(monkeypatch):
    """Plots of a town (a relation of the project) and of a county (a key of the database), named by a street in their
    form, joined to their owners."""
    from collections import namedtuple
    Link = namedtuple("Link", "parent parent_field child child_field")
    layers = {name: types.SimpleNamespace(id=lambda name=name: name, name=name.title)
              for name in ("towns", "plots", "streets", "owners", "counties")}
    pairs, remote = {"town": "code"}, set()
    relation = types.SimpleNamespace(name=lambda: "of_town", fieldPairs=lambda: pairs,
                                     referencedLayer=lambda: layers["towns"], referencingLayer=lambda: layers["plots"])
    manager = types.SimpleNamespace(
        referencingRelations=lambda layer: [relation] if layer is layers["plots"] else [],
        referencedRelations=lambda layer: [relation] if layer is layers["towns"] else [])
    project = types.SimpleNamespace(relationManager=lambda: manager, mapLayer=layers.get)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(introspection, "_is_web_service", lambda layer: layer.id() in remote)
    said = {Link("towns", "code", "plots", "town"): "relation", Link("counties", "id", "plots", "county"): "database",
            Link("streets", "id", "plots", "street"): "form", Link("plots", "owner", "owners", "id"): "join"}
    package = types.ModuleType(_PKG + ".adapters.modules")
    package.links = types.SimpleNamespace(
        RELATION="relation", JOIN="join", FOLLOWED=("relation", "database"),
        around=lambda layer, _p: {link: origin for link, origin in said.items() if layer.id() in (link.parent, link.child)})
    monkeypatch.setitem(sys.modules, _PKG + ".adapters.modules", package)
    return types.SimpleNamespace(layers=layers, said=said, links=package.links, Link=Link, pairs=pairs, remote=remote)


OF_TOWN = {"name": "of_town", "role": "child", "layer": "Towns", "fields": [{"field": "town", "other_field": "code"}]}


def _said(role, layer, field, other, origin, followed):
    return {"role": role, "layer": layer, "fields": [{"field": field, "other_field": other}], "origin": origin,
            "followed": followed}


def test_a_layer_says_its_relations_then_its_other_links_what_says_them_and_which_the_panels_follow(linked):
    """Which side of a join holds the key is not known (review of 29/12/2026, n° 1)."""
    assert introspection._relations(linked.layers["plots"]) == [
        {**OF_TOWN, "followed": True},  # once
        _said("child", "Counties", "county", "id", "database", True),
        _said("child", "Streets", "street", "id", "form", False),
        _said("unknown", "Owners", "owner", "id", "join", False)]
    assert introspection._relations(linked.layers["owners"]) == [_said("unknown", "Plots", "id", "owner", "join", False)]
    assert introspection._relations(linked.layers["towns"]) == [
        {"name": "of_town", "role": "parent", "layer": "Plots", "fields": [{"field": "code", "other_field": "town"}],
         "followed": True}]


def test_a_relation_no_panel_follows_says_so(linked):
    """Of two fields, or made for a polymorphic one, it is none of the links read; and a widget takes no web service."""
    linked.pairs["dep"] = "dep"
    assert introspection._relations(linked.layers["plots"])[0]["followed"] is False
    del linked.pairs["dep"]
    linked.remote.add("towns")
    rows = introspection._relations(linked.layers["plots"])
    assert [row["followed"] for row in rows] == [False, True, False, False]
    linked.remote.add("plots")
    assert not any(row["followed"] for row in introspection._relations(linked.layers["plots"]))
    linked.remote.clear()
    del linked.said[linked.Link("towns", "code", "plots", "town")]
    assert introspection._relations(linked.layers["plots"])[0] == {**OF_TOWN, "followed": False}


def test_the_links_of_a_layer_are_twenty_at_most_its_relations_first(linked):
    linked.said.update({linked.Link("streets", f"f{number}", "plots", "street"): "form" for number in range(40)})
    rows = introspection._relations(linked.layers["plots"])
    assert len(rows) == introspection.MAX_RELATIONS == 20 and rows[0] == {**OF_TOWN, "followed": True}


def test_links_that_cannot_be_read_leave_the_relations_as_before(linked, monkeypatch):
    def failing(_layer, _project):
        raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
    monkeypatch.setattr(linked.links, "around", failing)
    assert introspection._relations(linked.layers["plots"]) == [OF_TOWN]
