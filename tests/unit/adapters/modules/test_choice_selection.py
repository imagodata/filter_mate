"""What the choices of a panel that wait for Filter select on the map (adapters/modules/choice_selection.py)."""
import importlib
from pathlib import Path
import sys
import types

import pytest

from core.modules import kinds, model
from core.modules.apply_plan import settings

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_choice_selection_test"


@pytest.fixture
def selection(monkeypatch):
    for name in ("", ".adapters", ".adapters.modules", ".adapters.agent", ".core", ".core.modules"):
        package = types.ModuleType(PKG + name)
        package.__path__ = [str(ROOT.joinpath(*name.strip(".").split("."))) if name else str(ROOT)]
        monkeypatch.setitem(sys.modules, PKG + name, package)
    made = importlib.import_module(PKG + ".adapters.modules.choice_selection")
    # As QgsExpression writes them
    monkeypatch.setattr(made, "quote_field", lambda name: f'"{name}"')
    monkeypatch.setattr(made, "quote_value", lambda value: f"'{value}'" if isinstance(value, str) else str(value))
    yield made
    for name in [name for name in sys.modules if name.startswith(PKG)]:
        sys.modules.pop(name, None)


class Layer:
    def __init__(self, subset="", features=10, identity="L"):
        self.subset, self.features, self.identity = subset, features, identity

    def id(self):
        return self.identity

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def featureCount(self):  # noqa: N802 - QGIS name
        return self.features

    def providerType(self):  # noqa: N802 - QGIS name
        return "ogr"


def panel(**more):
    """A list with two of three values ticked, and a range whose low bound moved."""
    made = model.make_module([], "Zones")
    for kind, args, choice in (("values", dict(field="type", values=["a", "b", "c"], chosen=["a", "b", "c"]),
                                dict(chosen=["a", "b"])),
                               ("range", dict(field="n", minimum=0, maximum=10), dict(low=5))):
        base = dict(id=model.new_row_id(made), kind=kind, layer_id="L", layer_name="Layer", title=kind,
                    field=args["field"])
        made = model.with_row([made], "m1", dict(kinds.get(kind).make(base, **args), **choice))[0]
    return dict(made, **more)


def test_a_list_and_a_range_that_wait_ask_for_what_filter_would_keep(selection):
    found = selection.waiting(panel(), Layer())
    assert len(found) == 2 and '"type"' in found[0] and "'a'" in found[0] and "'c'" not in found[0]
    assert '"n"' in found[1] and "5" in found[1]


def test_another_layer_a_row_off_and_a_choice_of_everything_ask_for_nothing(selection):
    made = panel()
    assert selection.waiting(made, Layer(identity="other")) == []
    made["rows"][0]["on"] = False
    made["rows"][1]["low"] = 0
    assert selection.waiting(made, Layer()) == []


def test_a_panel_that_filters_by_itself_selects_nothing(selection):
    assert selection.waiting(panel(auto=True), Layer()) == []


def test_what_the_layer_already_holds_is_not_selected_again(selection, monkeypatch):
    """Everything the filter left would be selected: the map all yellow after each Filter."""
    made = panel()
    layer = Layer()
    quoter = selection.agent_widgets.value_quoter(layer)
    written = [kinds.get(row["kind"]).condition(row, selection.agent_widgets.quote_field, quoter) for row in made["rows"]]
    monkeypatch.setattr(selection.runner, "_carried", lambda _layer, _state: True)
    made["applied"] = {"L": {"print": "p", "conditions": written, "base": ""}}
    made["applied_settings"] = settings(made)
    assert selection.waiting(made, layer) == []
    made["rows"][1]["low"] = 7  # another bound: it waits, the list does not
    (found,) = selection.waiting(made, layer)
    assert '"n"' in found and "7" in found
    monkeypatch.setattr(selection.runner, "_carried", lambda _layer, _state: False)
    assert len(selection.waiting(made, layer)) == 2  # unfiltered elsewhere: both wait again


def test_a_layer_of_too_many_features_is_left_alone(selection):
    assert selection.too_many(Layer(features=selection.MAX_FEATURES + 1))
    assert not selection.too_many(Layer(features=selection.MAX_FEATURES))


def spatial_panel(**more):
    """A panel whose one row picks a zone of the layer L, to filter another layer."""
    row = dict(id="m1.w1", kind="spatial", layer_id="L", title="Zones", on=True)
    return dict(model.make_module([], "Zones"), rows=[row], **more)


@pytest.fixture
def spatial(selection, monkeypatch):
    """A spatial filter that chooses zone 3, whatever its other settings say."""
    monkeypatch.setattr(selection, "chooses", lambda row: True)
    monkeypatch.setattr(selection, "choice_expression", lambda row: '"id" = 3')
    return selection


def test_the_zone_of_a_spatial_filter_is_selected_until_it_is_filtered(spatial):
    made = spatial_panel()
    assert spatial.waiting(made, Layer()) == ['"id" = 3']
    made["applied"], made["applied_settings"] = {"T": {"print": "p", "conditions": [], "base": ""}}, settings(made)
    assert spatial.waiting(made, Layer()) == []


def test_a_filter_that_reads_the_list_of_its_layer_selects_nothing_of_its_own(spatial):
    """The list selects what it chooses: the choice made in the row of the filter is not what it starts from."""
    made = spatial_panel()
    values = kinds.get("values").make(dict(id="m1.w2", kind="values", layer_id="L", layer_name="Layer", title="",
                                           field="type"), values=["a", "b"])
    made["rows"].append(dict(values, chosen=["a"]))
    assert spatial.waiting(made, Layer()) == ['"type" IN (\'a\')']
    assert spatial.waiting(made, Layer(), pointed=True) == []
    made["rows"][1]["on"] = False  # the list turned off: the filter chooses by itself again
    assert spatial.waiting(made, Layer()) == ['"id" = 3']


def test_a_zone_that_leaves_its_layer_whole_is_shown_apart(spatial):
    made = spatial_panel()
    made["rows"][0]["filter_source"] = False
    assert spatial.waiting(made, Layer()) == [], "never crossed with the choices that filter the layer"
    assert spatial.waiting(made, Layer(), pointed=True) == ['"id" = 3']
    made["rows"][0]["filter_source"] = True
    assert spatial.waiting(made, Layer(), pointed=True) == []


def test_a_long_file_that_holds_a_filter_is_not_counted_here(selection, monkeypatch):
    """QGIS goes through all of it to count what its filter leaves: 1.1 s for a GeoJSON of 480 000 places (2026-12-28)."""
    layer = Layer(subset="\"type\" = 'bar'", features=selection.MAX_FEATURES + 1)
    monkeypatch.setattr(selection, "filtered_file", lambda given: ("the file", 1) if given is layer else None)
    monkeypatch.setattr(selection, "file_count", lambda _file, _layer: 12)
    assert not selection.too_many(layer), "a task counted it"
    monkeypatch.setattr(selection, "file_count", lambda _file, _layer: selection.MAX_FEATURES + 1)
    layer.features = 12
    assert selection.too_many(layer)
    for unknown in (-1, None):  # not counted yet, or no task can
        monkeypatch.setattr(selection, "file_count", lambda _file, _layer, unknown=unknown: unknown)
        assert not selection.too_many(layer)


def test_a_count_the_provider_does_not_know_is_too_many(selection):
    assert selection.too_many(Layer(features=-1)) and not selection.too_many(Layer(features=0))
    assert selection.too_many(Layer(features=selection.MAX_FEATURES + 1))
    assert not selection.too_many(Layer(features=selection.MAX_FEATURES))


def test_a_joined_field_filtered_is_not_selected_again(selection, monkeypatch):
    """Its filter lists the features: the words of the widget are not in it."""
    made = panel()
    monkeypatch.setattr(selection.runner, "_carried", lambda _layer, _state: True)
    monkeypatch.setattr(selection.pick_expression, "beyond_source", lambda _layer, _condition: True)
    made["applied"] = {"L": {"print": "p", "conditions": ['("fid" IN (1, 2))'], "base": ""}}
    made["applied_settings"] = settings(made)
    assert selection.waiting(made, Layer()) == []
    made["rows"][1]["low"] = 7  # another bound: it waits
    assert selection.waiting(made, Layer())
