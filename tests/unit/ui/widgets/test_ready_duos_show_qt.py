# -*- coding: utf-8 -*-
"""What opens once « + » or the card of the agent made panels (ui/controllers/ready_duos.py, ``show_made``): the duo by
its upper panel, the two panels made apart each in its half, the single one. The dock is a stand-in; the whole way is
tests/qgis_headless/check_ready_duos.py."""
import importlib
import sys
import types
from types import SimpleNamespace

import pytest

from .test_module_tab_qt import PKG, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
PAIR = [dict(id="m2", place="bottom"), dict(id="m3", place="top"), dict(id="m4", place="bottom"),
        dict(id="m5", place="top")]


@pytest.fixture
def scene(real_qt):  # noqa: F811
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    said, view = [], SimpleNamespace(on=True, unchained=False)

    def set_apart(apart):
        said.append(("apart", apart))
        view.unchained = apart
    view.set_apart = set_apart
    waits, asked = set(), []

    def open_section(key, by_user=False):
        said.append(("open", key))
        asked.append(by_user)
        return key not in waits  # False: AGENT has the whole dock and the panel waits there

    sections = SimpleNamespace(open_section=open_section)
    panels = SimpleNamespace(_dock=SimpleNamespace(_fm_sections=sections), _view=view,
                             section_opened=lambda key: said.append(("opened", key)))
    return SimpleNamespace(show=module.show_made, forms=module.ready_duos, panels=panels, view=view, said=said,
                           waits=waits, asked=asked)


def test_a_duo_opens_by_its_upper_panel(scene):
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.DUO)
    assert scene.said == [("open", "module_m3"), ("opened", "module_m3")]


def test_panels_of_a_card_wait_under_agent_and_those_of_the_plus_page_take_the_dock(scene):
    """21/12/2026: made by the agent from a card, they wait while it has the whole dock (``open_section`` says so, and
    the panels are not told it is open); made by the page of the button « + », they take the dock."""
    scene.waits.add("module_m3")
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.DUO)
    assert scene.said == [("open", "module_m3")] and scene.asked == [False]
    del scene.said[:], scene.asked[:]
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.DUO, by_user=True)
    assert scene.asked == [True]


def test_a_duo_made_after_panels_made_apart_closes_the_chain(scene):
    """Reviewed on 2026-12-18: the chain left open (it is kept from one session to the next), the upper panel of the
    duo opened without the lower one, and the two did not filter together."""
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.APART)
    assert scene.said == [("apart", True), ("open", "module_m2"), ("opened", "module_m2"), ("open", "module_m3"),
                          ("opened", "module_m3")]
    del scene.said[:]
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.DUO)
    assert scene.said == [("apart", False), ("open", "module_m3"), ("opened", "module_m3")]


def test_a_single_panel_leaves_the_chain_as_it_is(scene):
    scene.view.unchained = True
    scene.show(scene.panels, [dict(id="m2", place="bottom")], ["m2"], scene.forms.SINGLE)
    assert scene.said == [("open", "module_m2"), ("opened", "module_m2")]


def test_the_classic_dock_has_no_chain_to_open(scene):
    scene.view.on = False
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.APART)
    assert ("apart", True) not in scene.said and ("open", "module_m3") in scene.said


def test_filtering_is_set_layer_by_layer_and_what_was_not_is_known(scene, monkeypatch):
    """Review of 20/12/2026: one layer refused, none was set, and nothing said so (the page had just said what
    FILTERING would filter)."""
    asked = []

    def set_layer_options(dock, layers, project):
        asked.append([layer["layer"] for layer in layers])
        if layers[0]["layer"] == "bad":
            raise ValueError("bad: unknown layer")
    stub = types.ModuleType(PKG + ".adapters.public_api.panel_options")
    stub.set_layer_options = set_layer_options
    monkeypatch.setitem(sys.modules, stub.__name__, stub)
    ready = importlib.import_module(PKG + ".ui.controllers.ready_duos").ReadyDuos._ready_filtering
    page = SimpleNamespace(_panels=scene.panels)
    assert ready(page, [dict(layer="a"), dict(layer="b")], None) == []
    assert ready(page, [dict(layer="bad"), dict(layer="b")], None) == ["bad"]
    assert asked == [["a"], ["b"], ["bad"], ["b"]], "the layer after the one refused is set all the same"
    # What the offer sets is the layer's own: FILTERING kept under another panel does not replace it
    # (third review of 20/12/2026)
    own = []
    scene.panels._follower = SimpleNamespace(set_otherwise=lambda layer, options: own.append((layer, list(options))))
    said = dict(has_buffer_value=True, buffer_value=150.0, geometric_predicates=["Intersect"])
    assert ready(page, [dict(layer="a", filtering=said), dict(layer="bad", filtering=said), dict(layer="b")],
                 None) == ["bad"]
    assert own == [("a", ["buffer_value", "buffer_value", "geometric_predicates"]), ("b", [])]
    assert ready(page, [], None) == []


def test_panels_made_above_filtering_open_with_it_and_say_what_could_not_be_set(scene, monkeypatch):
    """Review of 20/12/2026: nothing went the whole way of « + » with the form above FILTERING. The panels are saved,
    FILTERING is set for their layers, the first one opens with it in its short form, and the one whose layer was
    refused says so; what FILTERING is set to that cannot be read is no failure of Add either."""
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    store = importlib.import_module(PKG + ".adapters.modules.store")
    made = [dict(id="m3", place="top", duo="filtering", rows=[dict(id="m3.w1", kind="stat", layer_id="a")]),
            dict(id="m5", place="top", duo="filtering", rows=[dict(id="m5.w1", kind="stat", layer_id="bad")])]
    settings = [dict(layer="a"), dict(layer="bad")]
    monkeypatch.setattr(store, "writable", lambda project=None: True)
    monkeypatch.setattr(adapter, "add_links", lambda found, project: [])
    monkeypatch.setattr(adapter, "panels",
                        lambda modules, duos, words, project, form: (list(modules) + made, ["m3", "m5"]))
    monkeypatch.setattr(adapter, "native_settings", lambda duos, new, project=None: settings)

    def set_layer_options(dock, layers, project):
        if layers[0]["layer"] == "bad":
            raise ValueError("bad: unknown layer")
    stub = types.ModuleType(PKG + ".adapters.public_api.panel_options")
    stub.set_layer_options = set_layer_options
    monkeypatch.setitem(sys.modules, stub.__name__, stub)
    saved, statuses, panels = [], {}, scene.panels
    panels._project, panels._feedback, panels._closed, panels._loading = object(), None, False, False
    panels._flush_tabs, panels.modules, panels.save = lambda: None, lambda: [dict(id="m1", place="bottom")], saved.append
    panels.tab = lambda module_id: SimpleNamespace(
        set_status=lambda text, error=False: statuses.__setitem__(module_id, (text, error)))
    pairs = []  # « + » is a click: the panels it makes take the dock from AGENT, ``show_made`` and ``open_pair`` both
    panels.open_pair = lambda module_id, mate, by_user=False: (
        scene.said.append(("pair", module_id, mate)), pairs.append(by_user))
    page = SimpleNamespace(_panels=panels)
    page._ready_filtering = lambda layers, project: module.ReadyDuos._ready_filtering(page, layers, project)
    assert module.ReadyDuos.create(page, ["around a"], form=scene.forms.ABOVE) == ["m3", "m5"]
    assert [item["id"] for item in saved[0]] == ["m1", "m3", "m5"]
    assert scene.said == [("open", "module_m3"), ("opened", "module_m3"), ("pair", "m3", "filtering")]
    assert scene.asked == [True] and pairs == [True]
    assert list(statuses) == ["m5"] and statuses["m5"][1] is True and "FILTERING" in statuses["m5"][0]
    # What FILTERING is set to cannot be read: the panels are made all the same, and each says it
    statuses.clear()
    monkeypatch.setattr(adapter, "native_settings", lambda duos, new, project=None: 1 / 0)
    assert module.ReadyDuos.create(page, ["around a"], form=scene.forms.ABOVE) == ["m3", "m5"]
    assert sorted(statuses) == ["m3", "m5"] and scene.said[-1] == ("pair", "m3", "filtering")
    # A duo of two panels: FILTERING is not touched, nothing more opens
    del scene.said[:]
    statuses.clear()
    pair = [dict(id="m3", place="top", rows=[]), dict(id="m2", place="bottom", duo="m3", rows=[])]
    monkeypatch.setattr(adapter, "panels", lambda modules, duos, words, project, form: (list(modules) + pair, ["m3"]))
    assert module.ReadyDuos.create(page, ["around a"], form=scene.forms.DUO) == ["m3"]
    assert scene.said == [("open", "module_m3"), ("opened", "module_m3")] and statuses == {}
