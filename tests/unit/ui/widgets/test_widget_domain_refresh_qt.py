"""Saving a panel widget retains newly read values without silently changing its criteria (audit W11)."""
import copy
import importlib
import types

import pytest

from . import test_module_tab_qt as support

PKG, kinds, model = support.PKG, support.kinds, support.model
host, real_qt = support.host, support.real_qt  # shared Qt/controller fixtures

pytestmark = pytest.mark.unit


def save_refreshed(host, monkeypatch, old, fresh):
    ctrl, state, *_ = host
    tab = model.make_module([], "Zones")
    tab = model.with_row([tab], "m1", old)[0]
    ctrl.save([tab])
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    before = copy.deepcopy((old, fresh))
    monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
    ctrl.save_widget("m1", {"kind": old["kind"]}, old["id"])
    assert (old, fresh) == before
    return state.data[0]["rows"][0]


def base(kind):
    return dict(id="m1.w1", kind=kind, layer_id="L", layer_name="Layer", field="n", title="Before", on=True)


@pytest.mark.parametrize("low, high", [(0, 10), (3, 10), (0, 8), (3, 8)])
@pytest.mark.parametrize("minimum, maximum", [(-5, 20), (4, 6)])
def test_saving_a_range_keeps_new_extremes_and_its_existing_restrictions(host, monkeypatch, low, high, minimum, maximum):
    old = kinds.get("range").make(base("range"), minimum=0, maximum=10, integer=True)
    old.update(low=low, high=high)
    fresh = kinds.get("range").make(dict(old, id="m1.w99", title="After"), minimum=minimum, maximum=maximum, integer=True)
    saved = save_refreshed(host, monkeypatch, old, fresh)
    assert (saved["minimum"], saved["maximum"]) == (min(0, minimum), max(10, maximum))
    assert saved["low"] == (min(0, minimum) if low == 0 else low)
    assert saved["high"] == (max(10, maximum) if high == 10 else high)
    assert kinds.get("range").condition(saved, repr, repr) == kinds.get("range").condition(old, repr, repr)
    assert (saved["id"], saved["on"], saved["title"]) == ("m1.w1", True, "After")


@pytest.mark.parametrize("chosen", [["a", "b"], ["a"], []])
@pytest.mark.parametrize("available", [["a", "b", "c"], ["a"], ["c"]])
def test_saving_values_keeps_new_categories_and_the_existing_criterion(host, monkeypatch, chosen, available):
    old = kinds.get("values").make(base("values"), values=["a", "b"])
    old["chosen"] = chosen
    fresh = kinds.get("values").make(dict(old, id="m1.w99", title="After"), values=available)
    saved = save_refreshed(host, monkeypatch, old, fresh)
    assert saved["values"] == sorted(set(["a", "b"] + available))
    assert saved["chosen"] == (saved["values"] if chosen == ["a", "b"] else chosen)
    assert kinds.get("values").condition(saved, repr, repr) == kinds.get("values").condition(old, repr, repr)
    assert (saved["id"], saved["on"], saved["title"]) == ("m1.w1", True, "After")


def test_new_fractional_extremes_do_not_keep_an_integer_only_control(host, monkeypatch):
    old = kinds.get("range").make(base("range"), minimum=0, maximum=10, integer=True)
    fresh = kinds.get("range").make(old, minimum=-0.25, maximum=10.5, integer=False)
    saved = save_refreshed(host, monkeypatch, old, fresh)
    assert not saved["integer"] and saved["low"] == -0.25 and saved["high"] == 10.5


def test_refresh_over_the_category_limit_leaves_the_saved_widget_intact(host, monkeypatch):
    ctrl, state, *_ = host
    old = kinds.get("values").make(base("values"), values=list(range(50)))
    old["chosen"] = [0]
    ctrl.save(model.with_row([model.make_module([], "Zones")], "m1", old))
    before, writes = copy.deepcopy(state.data), state.writes
    fresh = kinds.get("values").make(old, values=[50])
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
    with pytest.raises(factory.WidgetError, match="50"):
        ctrl.save_widget("m1", {"kind": "values"}, "m1.w1")
    assert state.data == before and state.writes == writes


@pytest.mark.parametrize("changed", [{"layer_id": "other"}, {"field": "other"}])
def test_a_different_source_or_field_starts_from_the_fresh_domain(host, monkeypatch, changed):
    old = kinds.get("values").make(base("values"), values=["a", "b"])
    old["chosen"] = ["a"]
    fresh = kinds.get("values").make(dict(old, **changed), values=["c", "d"])
    saved = save_refreshed(host, monkeypatch, old, fresh)
    assert saved["values"] == saved["chosen"] == ["c", "d"]


def test_a_target_found_by_its_name_in_a_table_without_geometries_is_away_for_the_form(host, monkeypatch):
    """Fourth review of 20/12/2026: the row keeps such a target for the day its layer comes back; the form, which
    lists no table, read it as unticked and dropped it."""
    ctrl = host[0]
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller")
    table = types.SimpleNamespace(id=lambda: "T1", isSpatial=lambda: False)
    roads = types.SimpleNamespace(id=lambda: "R2", isSpatial=lambda: True)
    found = {"Gone": table, "Roads": roads, "T1": table}
    monkeypatch.setattr(controller.store, "layer_of", lambda stored, project=None: found.get(stored["layer_name"]))
    assert ctrl._stands_for(dict(layer_id="old", layer_name="Gone")) is None
    assert ctrl._stands_for(dict(layer_id="old", layer_name="Roads")) == "R2"  # taken away and added again
    assert ctrl._stands_for(dict(layer_id="T1", layer_name="T1")) == "T1"  # the table itself: not asked, it goes
    assert ctrl._stands_for(dict(layer_id="x", layer_name="Nowhere")) is None


@pytest.mark.parametrize("was, now", [("results", "record"), ("record", "results")])
def test_a_list_made_a_card_keeps_the_feature_chosen(host, monkeypatch, was, now):
    """One line of the form for the results and the card of a feature, « List · Card » under it (asked on
    21/12/2026): switching keeps the feature chosen, by the same key of the same layer. It was lost, the kinds being
    two."""
    ctrl = host[0]
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    old = kinds.get(was).make(base(was), key="id", fields=["a"])
    old.update(chosen=[7], name="Seven")
    tab = model.with_row([model.make_module([], "Zones")], "m1", old)
    monkeypatch.setattr(ctrl, "modules", lambda: copy.deepcopy(tab))

    def saved_as(**changes):
        fresh = kinds.get(now).make(dict(base(now), id="m1.w99", title="After", **changes.pop("entry", {})),
                                    **dict(dict(key="id", fields=["a"]), **changes))
        monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
        return ctrl._prepared_widget("m1", {"kind": now}, "m1.w1")[1]

    saved = saved_as()
    assert (saved["id"], saved["kind"], saved["title"]) == ("m1.w1", now, "After")
    assert (saved["chosen"], saved.get("name")) == ([7], "Seven")
    assert saved_as(key="code")["chosen"] == [], "another key: its values are not those chosen"
    assert saved_as(entry=dict(layer_id="M"))["chosen"] == [], "another layer"
    # What the view left had of its own is kept beside the other, as « List · Card » on the widget keeps it
    choosers = importlib.import_module(PKG + ".core.modules.choosers")
    assert saved["other_view"] == choosers.own(old) and "other_view" not in saved_as(key="code")


@pytest.mark.parametrize("kind", ["results", "record"])
def test_a_view_edited_in_the_form_keeps_what_its_other_view_had(host, monkeypatch, kind):
    """The form holds the settings of the view it shows: those the other view keeps beside the row stay."""
    ctrl = host[0]
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    choosers = importlib.import_module(PKG + ".core.modules.choosers")
    old = choosers.switched(kinds.get(choosers.other(kind)).make(base(choosers.other(kind)), key="id", fields=["a"]))
    assert old["kind"] == kind and old["other_view"]
    tab = model.with_row([model.make_module([], "Zones")], "m1", old)
    monkeypatch.setattr(ctrl, "modules", lambda: copy.deepcopy(tab))
    fresh = kinds.get(kind).make(dict(base(kind), id="m1.w99", title="After"), key="id", fields=["a", "b"])
    monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
    saved = ctrl._prepared_widget("m1", {"kind": kind}, "m1.w1")[1]
    assert (saved["kind"], saved["fields"], saved["other_view"]) == (kind, ["a", "b"], old["other_view"])


@pytest.mark.parametrize("said, mode", [((), "multiple_selection"), (("mode", "expression"), "custom_selection")])
def test_what_the_agent_says_wins_over_what_the_widget_kept(host, monkeypatch, said, mode):
    """set_widget (23/12/2026): « One · Several » is clicked on the widget, and the form keeps it; a mode the agent
    gives is the one asked. Kept, a pick by an expression lost its expression (review of the set_widget)."""
    ctrl = host[0]
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    old = kinds.get("pick").make(base("pick"), key="id", mode="multiple_selection")
    old.update(chosen=[1, 2])
    tab = model.with_row([model.make_module([], "Zones")], "m1", old)
    monkeypatch.setattr(ctrl, "modules", lambda: copy.deepcopy(tab))
    fresh = kinds.get("pick").make(dict(base("pick"), id="m1.w99"), key="id", mode="custom_selection",
                                   expression='"n" > 3')
    monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
    saved = ctrl._prepared_widget("m1", {"kind": "pick"}, "m1.w1", said=said)[1]
    assert saved["mode"] == mode and saved["id"] == "m1.w1"
    assert saved.get("expression") == '"n" > 3'  # the factory's, as the agent gave it


@pytest.mark.parametrize("was", [dict(mode="multiple_selection"), dict(mode="custom_selection", expression='"n" > 3')])
def test_one_the_agent_asks_of_a_list_is_one_and_takes_its_expression_away(host, monkeypatch, was):
    """Second review of set_widget: a list of « One » has no mode written, so the mode the widget kept came back."""
    ctrl = host[0]
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    old = kinds.get("pick").make(base("pick"), key="id", **was)
    tab = model.with_row([model.make_module([], "Zones")], "m1", old)
    monkeypatch.setattr(ctrl, "modules", lambda: copy.deepcopy(tab))
    fresh = kinds.get("pick").make(dict(base("pick"), id="m1.w99"), key="id")
    assert "mode" not in fresh and "expression" not in fresh
    monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
    saved = ctrl._prepared_widget("m1", {"kind": "pick"}, "m1.w1", said=("mode", "expression"))[1]
    assert "mode" not in saved and "expression" not in saved
    saved = ctrl._prepared_widget("m1", {"kind": "pick"}, "m1.w1")[1]  # its form, which says neither
    assert {name: saved.get(name) for name in was} == was  # a list by an expression keeps it with its mode


def test_values_read_again_keep_the_look_of_the_row_read(host, monkeypatch):
    """Second review of set_widget: the values read again lost « segments » at each saving of their form."""
    old = kinds.get("values").make(base("values"), values=["a", "b"], look="segments")
    fresh = kinds.get("values").make(dict(base("values"), id="m1.w99"), values=["a", "b", "c"], look="segments")
    assert save_refreshed(host, monkeypatch, old, fresh).get("look") == "segments"


def test_saving_a_spatial_filter_keeps_the_place_of_its_targets_and_those_whose_layer_is_away(host, monkeypatch):
    """Review of 20/12/2026: the form lists the layers of the project by name. Saved from it, the targets whose
    layer is away were dropped, the others reordered, and one found by its name was listed unticked."""
    def target(name, centroid=False):
        return dict(layer_id=name, layer_name=name, centroid=centroid)
    ctrl = host[0]
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller")
    factory = importlib.import_module(PKG + ".adapters.modules.rows")
    here = {"Roads", "Plots", "Lakes"}
    monkeypatch.setattr(controller.store, "layer_of", lambda stored, project=None: (
        types.SimpleNamespace(id=lambda: stored["layer_id"]) if stored.get("layer_id") in here else None))
    make = kinds.get("spatial").make
    old = make(base("spatial"), key="id", targets=[target("Roads"), target("Gone"), target("Plots")])
    old["chosen"] = [3]
    fresh = make(dict(old, id="m1.w99", title="After"), key="id",
                 targets=[target("Lakes"), target("Plots", True), target("Roads")])
    # Its row is not drawn here: the panels as they are saved, and what the form gives
    tab = model.with_row([model.make_module([], "Zones")], "m1", old)
    monkeypatch.setattr(ctrl, "modules", lambda: copy.deepcopy(tab))
    monkeypatch.setattr(factory, "create_row", lambda *args, **kwargs: copy.deepcopy(fresh))
    _modules, saved = ctrl._prepared_widget("m1", {"kind": "spatial"}, "m1.w1")
    assert saved["targets"] == [target("Roads"), target("Gone"), target("Plots", True), target("Lakes")]
    assert (saved["id"], saved["title"], saved["chosen"]) == ("m1.w1", "After", [3])
    assert model.with_row(tab, "m1", saved)[0]["rows"][0]["targets"] == saved["targets"], "a row the model takes"
