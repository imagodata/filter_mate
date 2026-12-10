"""Saving a panel widget retains newly read values without silently changing its criteria (audit W11)."""
import copy
import importlib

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
    return dict(id="m1.w1", kind=kind, layer_id="L", layer_name="Layer", field="n", title="Before", on=False)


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
    assert (saved["id"], saved["on"], saved["title"]) == ("m1.w1", False, "After")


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
    assert (saved["id"], saved["on"], saved["title"]) == ("m1.w1", False, "After")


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
