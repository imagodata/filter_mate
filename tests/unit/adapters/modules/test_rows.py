"""A "cross" row, the name the agent had for a spatial filter until 21/12/2026, comes out as one; so does a
spatial filter asked in the words create_widget has for it."""
import importlib
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import pytest

from core.modules import model
from core.modules.errors import WidgetError

pytestmark = pytest.mark.unit


class FakeField:
    def __init__(self, name, type_name="Integer"):
        self._name, self._type = name, type_name

    def name(self):
        return self._name

    def typeName(self):
        return self._type

    def isNumeric(self):
        return self._type == "Integer"


class FakeFields(list):
    def lookupField(self, name):
        return next((n for n, field in enumerate(self) if field.name().lower() == name.lower()), -1)

    def at(self, index):
        return self[index]


class FakeLayer:
    def __init__(self, layer_id, name, fields=()):
        self._id, self._name, self._fields = layer_id, name, FakeFields(fields)

    def id(self):
        return self._id

    def name(self):
        return self._name

    def fields(self):
        return self._fields


ZONES = FakeLayer("zones", "Zones", [FakeField("id"), FakeField("Name", "String")])
CABLES = FakeLayer("cables", "Cables", [FakeField("gid")])


@pytest.fixture
def rows(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    name = "fm_rows_test"
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.agent", ".adapters.qgis", ".core", ".core.modules"):
        package = types.ModuleType(name + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for real in ("core.modules.model", "core.modules.kinds", "core.modules.cross", "core.modules.errors",
                 "core.modules.spatial", "core.agent.panel_options"):
        monkeypatch.setitem(sys.modules, f"{name}.{real}", importlib.import_module(real))
    layers = {layer.id(): layer for layer in (ZONES, CABLES)}
    stubs = {
        ".adapters.agent.agent_widgets": types.SimpleNamespace(
            _plain=lambda value: value, quote_field=lambda field: '"' + field + '"', quote_value=repr,
            summary_expressions=MagicMock(side_effect=AssertionError("unexpected summary expression")),
            value_quoter=lambda layer: repr),
        ".adapters.modules.store": types.SimpleNamespace(
            layer_of=lambda row, project=None: layers.get(row["layer_id"]) or next(
                (layer for layer in layers.values() if layer.name() == row["layer_name"]), None)),
        ".adapters.qgis.source_capability_probe": types.SimpleNamespace(
            capability_for_layer=lambda layer: None,
            stable_key_for_layer=lambda layer: types.SimpleNamespace(is_field=True, name="id")),
    }
    for suffix, stub in stubs.items():
        monkeypatch.setitem(sys.modules, name + suffix, stub)
    module = importlib.import_module(name + ".adapters.modules.rows")
    monkeypatch.setattr(module, "QgsExpression", lambda text: types.SimpleNamespace(hasParserError=lambda: False))
    return module


def test_create_row_cross_makes_a_spatial_row(rows):
    modules = [model.make_module([], "Zones")]
    row = rows.create_row(modules, "m1", "cross", layer="zones", display="Name", targets=["Cables"],
                          centroid_targets=["Cables"], project=MagicMock())
    assert row["kind"] == "spatial" and row["mode"] == "multiple_selection"
    assert row["key"] == "id" and row["expression"] == '"Name"' and row["chosen"] == []
    assert row["targets"] == [dict(layer_id="cables", layer_name="Cables", centroid=True)]
    assert row["settings"]["geometric_predicates"] == ["Intersect"] and row["filter_source"] is True
    assert row["id"] == "m1.w1" and row["layer_id"] == "zones"


def spatial(rows, **args):
    modules = [model.make_module([], "Zones")]
    return rows.create_row(modules, "m1", "spatial", layer="zones", targets=["Cables"], project=MagicMock(), **args)


def test_create_row_spatial_takes_the_words_the_agent_had_for_the_list(rows):
    """create_widget asks a spatial filter under its own name since 21/12/2026, in the words it had for the spatial
    list: display is the expression of its labels, predicates and buffer two of its settings."""
    row = spatial(rows, display="Name", predicates=["Are within"], buffer=250, centroid_targets=["Cables"])
    assert row["kind"] == "spatial" and row["mode"] == "multiple_selection"
    assert row["key"] == "id" and row["expression"] == '"Name"' and row["chosen"] == []
    assert row["settings"]["geometric_predicates"] == ["Are within"] and row["settings"]["buffer_value"] == 250
    assert row["targets"] == [dict(layer_id="cables", layer_name="Cables", centroid=True)]
    assert not {"display", "predicates", "buffer"} & set(row)
    plain = spatial(rows)  # no word on them: the labels of the layer, Intersect, no buffer
    assert plain["expression"] == "" and plain["settings"]["geometric_predicates"] == ["Intersect"]
    assert plain["settings"]["buffer_value"] == 0


def test_create_row_spatial_reads_the_words_of_the_row_first(rows):
    """What options give in the words of the row (its expression, its settings) wins over display, predicates and
    buffer; a choice by an expression has no label."""
    row = spatial(rows, display="Name", expression='"id"', predicates=["Intersect"], buffer=5,
                  settings=dict(geometric_predicates=["Are within"], buffer_value=9))
    assert row["expression"] == '"id"'
    assert row["settings"]["geometric_predicates"] == ["Are within"] and row["settings"]["buffer_value"] == 9
    custom = spatial(rows, mode="custom_selection", display="Name", expression='"id" > 3', buffer=5)
    assert (custom["mode"], custom["expression"], custom["settings"]["buffer_value"]) == (
        "custom_selection", '"id" > 3', 5)
    assert spatial(rows, mode="custom_selection", display="Name")["expression"] == ""


def asked(rows, **args):
    """As create_widget asks (``worth``)."""
    modules = [model.make_module([], "Zones")]
    return rows.create_row(modules, "m1", "spatial", layer="zones", targets=["Cables"], project=MagicMock(),
                           worth=True, **args)


def test_a_spatial_filter_the_agent_asks_without_a_label_names_its_features(rows):
    """As the spatial list it asked until 21/12/2026: by the first text of the layer. Left empty, the list of several
    features shows their key (1, 2, 3), not the display expression of the layer."""
    assert asked(rows)["expression"] == '"Name"'
    assert asked(rows, mode="single_selection")["expression"] == '"Name"'
    assert asked(rows, display="id")["expression"] == '"id"'
    assert asked(rows, mode="single_selection", display="id")["expression"] == '"id"'
    assert asked(rows, display="id", expression="")["expression"] == '"id"'  # an empty word of the row says nothing
    modules = [model.make_module([], "Cables")]
    bare = rows.create_row(modules, "m1", "spatial", layer="cables", targets=["Zones"], project=MagicMock(), worth=True)
    assert bare["expression"] == ""  # no text in the layer: nothing names its features but their key


def test_a_choice_by_an_expression_the_agent_asks_needs_its_expression(rows):
    for args in (dict(mode="custom_selection"), dict(mode="custom_selection", display="Name"),
                 dict(mode="custom_selection", expression="  ")):
        with pytest.raises(WidgetError, match="custom_selection takes options.expression"):
            asked(rows, **args)
    assert asked(rows, mode="custom_selection", expression='"id" > 3')["expression"] == '"id" > 3'


def test_the_key_of_a_spatial_filter_is_a_number_or_a_text_as_its_field(rows, monkeypatch):
    assert spatial(rows)["key_numeric"] is True
    probe = sys.modules["fm_rows_test.adapters.qgis.source_capability_probe"]
    monkeypatch.setattr(probe, "stable_key_for_layer", lambda layer: types.SimpleNamespace(is_field=True, name="Name"))
    row = spatial(rows)
    assert (row["key"], row["key_numeric"]) == ("Name", False)


def test_create_row_spatial_keeps_the_choice_and_the_settings(rows):
    settings = dict(geometric_predicates=["Intersect", "BBOX"], source_layer_combine_operator="AND NOT",
                    other_layers_combine_operator="", buffer_value=-12.5, buffer_type="Flat", buffer_segments=8,
                    buffer_value_expression="", use_centroids_source_layer=True, simplify_tolerance=0.5)
    row = spatial(rows, mode="custom_selection", expression="\"id\" > 3", settings=settings, filter_source=False,
                  centroid_targets=["cables"])
    assert row["kind"] == "spatial" and row["layer_id"] == "zones" and row["field"] == ""
    assert (row["mode"], row["expression"], row["key"], row["chosen"]) == ("custom_selection", '"id" > 3', "id", [])
    assert row["targets"] == [dict(layer_id="cables", layer_name="Cables", centroid=True)]
    assert row["settings"] == settings and row["filter_source"] is False and row["key_numeric"] is True


def test_create_row_spatial_quotes_a_field_as_the_display_expression(rows):
    assert spatial(rows, mode="multiple_selection", expression="Name")["expression"] == '"Name"'
    assert spatial(rows, expression="")["expression"] == ""
    assert spatial(rows)["settings"]["geometric_predicates"] == ["Intersect"]  # the defaults of FILTERING


@pytest.mark.parametrize("settings", [
    dict(buffer_type="Pointy"), dict(geometric_predicates=["Nearby"]), dict(source_layer_combine_operator="XOR"),
    dict(buffer_value=float("nan")), dict(buffer_value=2_000_000), dict(buffer_segments=0),
    dict(buffer_segments=101), dict(simplify_tolerance=-1), dict(use_centroids_source_layer="yes"),
    dict(has_buffer_value=True)])
def test_create_row_spatial_refuses_what_the_panel_options_refuse(rows, settings):
    with pytest.raises(WidgetError):
        spatial(rows, settings=settings)


def test_create_row_spatial_refuses_its_source_among_the_targets_and_a_bad_expression(rows, monkeypatch):
    modules = [model.make_module([], "Zones")]
    with pytest.raises(WidgetError):
        rows.create_row(modules, "m1", "spatial", layer="zones", targets=["Zones"], project=MagicMock())
    # No target is no refusal since 20/12/2026: the layers to filter are ticked in the row, none by default
    assert rows.create_row(modules, "m1", "spatial", layer="zones", targets=[], project=MagicMock())["targets"] == []
    monkeypatch.setattr(rows, "QgsExpression", lambda text: types.SimpleNamespace(hasParserError=lambda: True))
    with pytest.raises(WidgetError):
        spatial(rows, expression="1 +")
    with pytest.raises(WidgetError):
        spatial(rows, mode="custom_selection", expression="1 +")
    with pytest.raises(WidgetError):
        spatial(rows, settings=dict(buffer_value_expression="1 +"))


def test_create_row_spatial_refuses_a_web_service_source_with_its_reason(rows, monkeypatch):
    remote = types.SimpleNamespace(is_remote_service=True)
    monkeypatch.setattr(rows, "classify_layer", lambda layer: remote)
    with pytest.raises(WidgetError, match="web service"):
        spatial(rows)


def test_a_new_chart_range_or_list_shows_its_name_a_spatial_filter_does_not(rows, monkeypatch):
    assert spatial(rows)["show_title"] is False
    monkeypatch.setattr(rows, "summary_expressions", lambda layer, data="", label="": {})

    class Numbers(FakeLayer):
        def minimumValue(self, index):  # noqa: N802 - QGIS name
            return 1

        def maximumValue(self, index):  # noqa: N802 - QGIS name
            return 9

        def uniqueValues(self, index, limit):  # noqa: N802 - QGIS name
            return {1, 9}

    numbers = Numbers("numbers", "Numbers", [FakeField("n")])
    monkeypatch.setattr(rows, "_layer", lambda ref, project, kind="": numbers)
    modules = [model.make_module([], "Numbers")]
    for kind, args in (("chart", dict(field="n")), ("range", dict(field="n")), ("values", dict(field="n"))):
        row = rows.create_row(modules, "m1", kind, layer="numbers", project=MagicMock(), **args)
        assert row["show_title"] is True, kind  # the agent and the dock alike, unless told otherwise
        told = rows.create_row(modules, "m1", kind, layer="numbers", project=MagicMock(), show_title=False, **args)
        assert told["show_title"] is False, kind


# --- one field, one widget that filters it (check of 28/12/2026: what the skills of the panels say) ----------------

class Counted(FakeLayer):
    """A layer whose values, least and greatest can be read, as a widget that chooses reads them."""

    def uniqueValues(self, index, limit=-1):  # noqa: N802 - QGIS name
        return ["a", "b"]

    def minimumValue(self, index):  # noqa: N802 - QGIS name
        return 0

    def maximumValue(self, index):  # noqa: N802 - QGIS name
        return 10


@pytest.fixture
def counted(rows, monkeypatch):
    town = Counted("town", "Town", [FakeField("id"), FakeField("kind", "Integer")])
    monkeypatch.setattr(rows, "_layer", lambda reference, project=None, kind=None: town)
    monkeypatch.setattr(rows, "summary_expressions", lambda *_args: {})
    return lambda modules, module_id, kind, **more: rows.create_row(
        modules, module_id, kind, layer="town", field="kind", project=MagicMock(), **more)


def _add(made, modules, module_id, kind):
    return model.with_row(modules, module_id, made(modules, module_id, kind))


@pytest.mark.parametrize("first", ["values", "range"])
def test_a_field_chosen_takes_a_chart_and_a_figure_beside_it_and_no_second_filter(counted, first):
    modules = _add(counted, [model.make_module([], "Zones")], "m1", first)
    for shown in ("chart", "stat"):
        modules = _add(counted, modules, "m1", shown)
    assert [row["kind"] for row in modules[0]["rows"]] == [first, "chart", "stat"]
    for second in ("values", "range"):
        with pytest.raises(WidgetError, match="already filters"):
            counted(modules, "m1", second)


def test_two_panels_may_each_filter_one_field(counted):
    modules = [model.make_module([], "Zones")]
    modules.append(model.make_module(modules, "Streets"))
    modules = _add(counted, _add(counted, modules, "m1", "values"), "m2", "values")
    assert [len(tab["rows"]) for tab in modules] == [1, 1]
    with pytest.raises(model.ModuleError, match="already filters"):
        model.moved_row(modules, "m2.w1", "m1", 0)  # the two in one panel: refused
