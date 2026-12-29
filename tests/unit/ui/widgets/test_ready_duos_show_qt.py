# -*- coding: utf-8 -*-
"""What opens once « + » or the card of the agent made panels (ui/controllers/ready_duos.py, ``show_made``): the duo by
its upper panel, the two panels made apart each in its half, the single one. The dock is a stand-in; the whole way is
tests/qgis_headless/check_ready_duos.py."""
import importlib
import sys
import types
from types import SimpleNamespace

import pytest

from .test_module_tab_qt import PKG, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture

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
    page._ready_filtering = lambda layers, project, kept=None: module.ReadyDuos._ready_filtering(
        page, layers, project, kept)
    page.made = lambda *args, **kwargs: module.ReadyDuos.made(page, *args, **kwargs)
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


def test_a_link_its_values_no_longer_tell_is_not_written(scene, monkeypatch):
    """Review of 29/12/2026, n° 3: « + » wrote the links of its offer as they were when it opened; the map of the
    relations reads their values again. Nothing is written then, neither the other links nor the panels."""
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    store = importlib.import_module(PKG + ".adapters.modules.store")
    model = importlib.import_module(PKG + ".core.modules.model")
    Link = importlib.import_module(PKG + ".core.modules.facets").Link
    good, old = Link("t", "code", "p", "town"), Link("t", "code", "s", "town")
    names = {"t": "Towns", "p": "Plots", "s": "Streets"}
    written, asked, saved = [], [], []
    monkeypatch.setattr(store, "writable", lambda project=None: True)
    monkeypatch.setattr(adapter, "still_holds", lambda link, project: asked.append(project) or link == good)
    monkeypatch.setattr(adapter, "add_links", lambda found, project: written.extend(found) or ["r"])
    monkeypatch.setattr(adapter, "panels", lambda modules, duos, words, project, form: (list(modules) + PAIR[:2], ["m3"]))
    panels = scene.panels
    panels._project = SimpleNamespace(mapLayer=lambda name: SimpleNamespace(name=lambda: names[name]))
    panels._feedback, panels._closed, panels._loading = None, False, False
    panels._flush_tabs, panels.modules, panels.save = lambda: None, lambda: [], saved.append
    page = SimpleNamespace(_panels=panels)
    with pytest.raises(model.ModuleError) as refused:
        module.ReadyDuos.made(page, ["duo"], (good, old))
    assert str(refused.value) == "Streets.town → Towns.code: The values of its two layers no longer tell it."
    assert written == [] and saved == [] and scene.said == []
    module.ReadyDuos.made(page, ["duo"], (good,))
    assert written == [good] and len(saved) == 1 and asked == [panels._project] * 3


# --- « 2 panels added · Undo » (PR 3 of the simplified creation, 22/12/2026) ------------------------------------------

MADE = [dict(id="m3", place="top", duo="filtering", title="Arbres", rows=[dict(id="m3.w1", kind="pick", layer_id="a")]),
        dict(id="m5", place="bottom", title="Bancs", rows=[dict(id="m5.w1", kind="stat", layer_id="b")])]
BEFORE = dict(buffer_value=0.0, has_buffer_value=False, geometric_predicates=["Intersect"],
              has_geometric_predicates=True, layers_to_filter=["x"], has_layers_to_filter=True)
AFTER = dict(BEFORE, buffer_value=150.0, has_buffer_value=True)


@pytest.fixture
def undoing(scene, monkeypatch):
    """What an Add made (``Made``) and the panels, the links and FILTERING as they are after it; each call recorded."""
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    calls = SimpleNamespace(saved=[], dropped=[], options=[], carried=[], intact={"filtermate_q_l_id"})
    current = [dict(id="m1", place="bottom", title="Zones", rows=[])] + [dict(item) for item in MADE]
    filtering = dict(AFTER)
    panels = scene.panels
    panels._project, panels._closed, panels._loading = object(), False, False
    panels._flush_tabs = lambda: None
    panels.working = lambda: False
    panels.modules = lambda: [dict(item) for item in current]

    def save(modules):
        calls.saved.append([item["id"] for item in modules])
        current[:] = modules
        return modules
    panels.save = save
    panels._dock.PROJECT_LAYERS = {"a": dict(filtering=filtering)}
    panels._dock._fm_layout_editor = SimpleNamespace(editing=False)
    panels._follower = SimpleNamespace(carry=lambda layer, took: calls.carried.append((layer, dict(took))))
    monkeypatch.setattr(adapter, "still_added", lambda link, made, project=None: made[0] in calls.intact)
    monkeypatch.setattr(adapter, "drop_links", lambda made, project=None: calls.dropped.extend(made))

    def set_layer_options(dock, layers, project):
        calls.options.append(layers)
        for layer in layers:
            dock.PROJECT_LAYERS[layer["layer"]]["filtering"].update(layer["filtering"])
    stub = types.ModuleType(PKG + ".adapters.public_api.panel_options")
    stub.set_layer_options = set_layer_options
    monkeypatch.setitem(sys.modules, stub.__name__, stub)
    made = module.Made(uppers=["m3"], new=[dict(item) for item in MADE], links=[("link", "filtermate_q_l_id")],
                       filtering={"a": (dict(BEFORE), dict(AFTER), dict(buffer_value=50.0))})
    controller = SimpleNamespace(_panels=panels)
    controller._put_back = lambda *args: module.ReadyDuos._put_back(controller, *args)
    return SimpleNamespace(undo=lambda: module.ReadyDuos.undo(controller, made), made=made, calls=calls,
                           current=current, filtering=filtering, panels=panels, module=module)


def test_undo_takes_back_the_panels_the_links_and_filtering(undoing):
    assert undoing.undo() == ""
    assert undoing.calls.saved == [["m1"]], "the panels made go, in one save; the one of before stays"
    assert undoing.calls.dropped == ["filtermate_q_l_id"]
    assert undoing.filtering == BEFORE, "FILTERING as it was before Add"
    # What FILTERING had taken under another panel is taken again: Add had made it the layer's own
    assert undoing.calls.carried == [("a", dict(buffer_value=50.0))]


def test_undo_refuses_once_a_panel_changed(undoing):
    """Review focus of the plan: a panel made then changed (a widget added, renamed, a choice made in it) is the
    user's; nothing is taken back, and the line says so."""
    undoing.current[1] = dict(undoing.current[1], title="Mes arbres")
    said = undoing.undo()
    assert said == "Nothing to undo: the panels changed since." and not isinstance(said, undoing.module.Later)
    assert undoing.calls.saved == [] and undoing.calls.dropped == [] and undoing.calls.options == []
    assert undoing.filtering == AFTER
    del undoing.current[1]  # a panel deleted since: the same
    assert undoing.undo() == "Nothing to undo: the panels changed since." and undoing.calls.saved == []


def test_undo_leaves_a_filtering_option_the_user_changed_and_a_link_changed(undoing):
    undoing.filtering.update(buffer_value=300.0)  # the distance set again by the user, its box as Add ticked it
    undoing.calls.intact.clear()  # the relation written again by the user meanwhile
    assert undoing.undo() == ""
    assert undoing.calls.saved == [["m1"]] and undoing.calls.dropped == []
    assert undoing.filtering["buffer_value"] == 300.0 and undoing.filtering["has_buffer_value"] is True
    assert undoing.calls.carried == [], "the distance is the user's now: nothing taken from another panel"


def test_undo_puts_back_what_add_wrote_and_leaves_the_rest_as_it_is(undoing):
    """Only the options Add changed are written back, each with its box: a box left as it was keeps its value."""
    undoing.filtering.update(layers_to_filter=["y"])  # changed by the user, Add never wrote it
    assert undoing.undo() == ""
    asked = undoing.calls.options[-1][0]["filtering"]
    assert set(asked) == {"buffer_value", "has_buffer_value"}
    assert undoing.filtering["layers_to_filter"] == ["y"]


def test_undo_waits_for_a_filter(undoing):
    undoing.panels.working = lambda: True
    said = undoing.undo()
    assert isinstance(said, undoing.module.Later) and said == "Wait for filtering to finish."
    undoing.panels.working = lambda: False
    undoing.panels._dock._fm_layout_editor.editing = True
    assert isinstance(undoing.undo(), undoing.module.Later)
    assert undoing.calls.saved == [] and undoing.filtering == AFTER
    undoing.panels._dock._fm_layout_editor.editing = False
    assert undoing.undo() == "" and undoing.calls.saved == [["m1"]]


def test_the_choice_follower_gives_and_takes_back_what_a_layer_carried():
    follower = importlib.import_module(PKG + ".ui.controllers.choice_follower").ChoiceFollower
    held = SimpleNamespace(_carried={"a": dict(buffer_value=50.0)})
    took = follower.carried(held, "a")
    took["buffer_value"] = 1.0
    assert held._carried["a"] == dict(buffer_value=50.0) and follower.carried(held, "b") == {}
    follower.set_otherwise(held, "a", ["buffer_value"])
    follower.carry(held, "a", dict(buffer_value=50.0))
    follower.carry(held, "b", {})
    assert held._carried == {"a": dict(buffer_value=50.0)}


def test_add_offers_undo_over_the_first_panel(scene, real_qt):  # noqa: F811
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    lines = importlib.import_module(PKG + ".ui.widgets.undo_line")
    tab = QtWidgets.QWidget()
    tab.resize(320, 300)
    tab.show()
    asked, closed = [], []
    made = module.Made(uppers=["m3"], new=[dict(id="m3"), dict(id="m2")])
    controller = SimpleNamespace(
        _offers=[SimpleNamespace(made=lambda confirmed: ("duo",), links=())], close=lambda: closed.append(True),
        page=SimpleNamespace(form=lambda: "duo", say=lambda text: asked.append(("said", text))),
        _panels=SimpleNamespace(tab=lambda module_id: tab if module_id == "m3" else None),
        made=lambda duos, found, form: made, undo=lambda what: asked.append(what) or "")
    try:
        module.ReadyDuos._add(controller, 0, False)
        line = lines.shown_line(tab)
        assert closed == [True] and line is not None and line.text() == "2 panels added"
        line.button.click()
        assert asked == [made]
        made.new[:] = made.new[:1]  # a duo of the offer that its layers could not make: the true number
        module.ReadyDuos._add(controller, 0, False)
        assert lines.shown_line(tab).text() == "Panel added"
    finally:
        tab.close()
        tab.deleteLater()


def test_undo_takes_back_panels_only_looked_at_differently(undoing):
    """Review of 22/12/2026: a group folded, a list sorted in a panel made, or « Filter directly » of the dock turned,
    changes nothing the panel holds: Undo still takes it back. A choice made in it is a change (the test above)."""
    rows = [dict(undoing.current[1]["rows"][0], collapsed=True, sort="name", descending=True)]
    undoing.current[1] = dict(undoing.current[1], rows=rows, auto=True)
    assert undoing.undo() == "" and undoing.calls.saved == [["m1"]]


def test_undo_writes_back_only_what_add_set(undoing):
    """Only the options an offer sets (its layers to filter, its relation, its distance, with their boxes): another
    option the dock put in order meanwhile stays as it is, its box with it."""
    undoing.made.filtering["a"] = (dict(BEFORE, buffer_type="Flat"), dict(AFTER, buffer_type="Round"), {})
    undoing.filtering.update(buffer_type="Round")
    assert undoing.undo() == ""
    assert set(undoing.calls.options[-1][0]["filtering"]) == {"buffer_value", "has_buffer_value"}
    assert undoing.filtering["buffer_type"] == "Round"


def test_an_option_add_brought_is_taken_out_before_the_others_are_shown(undoing):
    """An option the layer did not have before Add goes again, out of its saved variables too, and before what is put
    back is shown (``set_layer_options`` shows the layer: what it shows is what is left)."""
    order, layer = [], object()
    before = {key: value for key, value in BEFORE.items() if key not in ("buffer_value", "has_buffer_value")}
    undoing.made.filtering["a"] = (before, dict(AFTER, geometric_predicates=["Within"]), {})
    undoing.filtering.update(geometric_predicates=["Within"])
    undoing.panels._project = SimpleNamespace(mapLayer=lambda layer_id: layer)
    undoing.panels._dock.resettingLayerVariable = SimpleNamespace(
        emit=lambda qgis_layer, keys: order.append(("reset", qgis_layer, sorted(keys))))
    shown = sys.modules[PKG + ".adapters.public_api.panel_options"].set_layer_options
    sys.modules[PKG + ".adapters.public_api.panel_options"].set_layer_options = (
        lambda dock, layers, project: (order.append(("set", sorted(layers[0]["filtering"]))),
                                       shown(dock, layers, project)))
    assert undoing.undo() == ""
    assert order == [("reset", layer, [("filtering", "buffer_value"), ("filtering", "has_buffer_value")]),
                     ("set", ["geometric_predicates", "has_geometric_predicates"])]
    assert "buffer_value" not in undoing.filtering and undoing.filtering["geometric_predicates"] == ["Intersect"]


def test_undo_waits_while_the_project_loads(undoing):
    undoing.panels._loading = True
    said = undoing.undo()
    assert isinstance(said, undoing.module.Later) and undoing.calls.saved == []


# --- « Dashboard », the fifth form of « + » (A8 of 23/12/2026) -------------------------------------------------------

@pytest.fixture
def board():
    """The panels window as a stand-in: what ``SectionPanels`` is asked, in the order it is asked."""
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    said, refuse, shown = [], set(), []

    def to_window(key, **_kwargs):
        said.append(("window", key))
        return key not in refuse

    sections = SimpleNamespace(
        to_window=to_window, raise_panel=lambda key, by_user=False: said.append(("raise", key, by_user)),
        open_section=lambda key, by_user=False: shown.append(key) or True, can_open_window=lambda: True)
    states = {}
    tabs = {name: SimpleNamespace(set_status=lambda text, error=False, name=name: states.update({name: (text, error)}))
            for name in ("m2", "m3")}
    panels = SimpleNamespace(_dock=SimpleNamespace(_fm_panels=sections, _fm_sections=sections), _view=None,
                             tab=lambda module_id: tabs.get(module_id), section_opened=lambda key: None,
                             working=lambda: False)
    return SimpleNamespace(module=module, said=said, refuse=refuse, panels=panels, shown=shown, states=states,
                           sections=sections)


def test_the_dashboard_form_is_of_the_page_and_of_a_card_whose_window_takes_panels(board):
    """26/12/2026 (« et dashboard aussi »): the card of the agent offers the form where the panels window can take
    its panels; until then the page of « + » alone had it. « Above FILTERING » stays of the page."""
    controller = board.module
    assert [key for key, _text in controller.forms()] == ["above", "duo", "apart", "single", "dashboard"]
    assert [key for key, _text in controller.forms(above=False)] == ["duo", "apart", "single"]
    assert [key for key, _text in controller.forms(above=False, dashboard=True)] == [
        "duo", "apart", "single", "dashboard"]
    assert [key for key, _text in controller.forms(dashboard=False)] == ["above", "duo", "apart", "single"]
    assert dict(controller.forms(above=False, dashboard=True))["dashboard"] == dict(controller.forms())["dashboard"]


def test_the_panels_of_a_card_made_as_a_dashboard_go_to_the_window_and_none_opens_in_the_dock(board):
    stayed, shown = board.module.placed(board.panels, [dict(id="m2"), dict(id="m3")], ["m2", "m3"], "dashboard")
    assert (stayed, shown) == ([], [])
    assert board.said == [("window", "module_m2"), ("window", "module_m3"), ("raise", "module_m2", True)]
    assert board.states == {}


def test_a_panel_of_a_card_the_window_does_not_take_opens_in_the_dock_and_says_so(board):
    board.refuse.add("module_m3")
    stayed, shown = board.module.placed(board.panels, [dict(id="m2"), dict(id="m3")], ["m2", "m3"], "dashboard")
    assert (stayed, shown) == (["m3"], ["m3"])
    assert list(board.states) == ["m3"] and board.states["m3"][1] is True
    board.panels.tab = lambda module_id: 1 / 0  # a panel that cannot say so fails nothing
    assert board.module.placed(board.panels, [dict(id="m3")], ["m3"], "dashboard") == (["m3"], ["m3"])


@pytest.mark.parametrize("form", ["duo", "apart", "single"])
def test_the_panels_of_a_card_made_in_another_form_stay_in_the_dock(board, form):
    made = [dict(id="m2"), dict(id="m3")]
    assert board.module.placed(board.panels, made, ["m2"], form) == (["m2", "m3"], ["m2"])
    assert board.said == [], "the window is not asked"


def test_the_panels_go_to_the_page_of_the_window_which_shows_the_first_one(board):
    left = board.module.to_dashboard(board.panels, [dict(id="m2"), dict(id="m3")])
    assert left == []
    assert board.said == [("window", "module_m2"), ("window", "module_m3"), ("raise", "module_m2", True)]


def test_a_panel_the_window_cannot_take_stays_in_the_dock_and_says_so(board):
    board.refuse.add("module_m2")
    assert board.module.to_dashboard(board.panels, [dict(id="m2"), dict(id="m3")]) == ["m2"]
    assert board.said[-1] == ("raise", "module_m3", True), "the window shows the one it took"
    board.said.clear()
    board.refuse.add("module_m3")
    assert board.module.to_dashboard(board.panels, [dict(id="m2"), dict(id="m3")]) == ["m2", "m3"]
    assert not [item for item in board.said if item[0] == "raise"], "no window to show"


def test_a_page_without_a_window_to_put_them_in_keeps_them_in_the_dock(board):
    board.panels._dock = SimpleNamespace()
    assert board.module.to_dashboard(board.panels, [dict(id="m2")]) == ["m2"]


def test_the_form_is_greyed_with_the_reason_of_the_menu_and_the_page_picks_another(board, real_qt):  # noqa: F811
    page_module = importlib.import_module(PKG + ".ui.widgets.ready_duos_page")
    host = QtWidgets.QWidget()
    page = page_module.ReadyDuosPage(host, QtWidgets.QWidget(host))
    try:
        page.set_forms(board.module.forms())
        dashboard = next(radio for radio in page.forms if radio.property("fm_form") == "dashboard")
        assert dashboard.isEnabled() and not dashboard.toolTip()
        dashboard.setChecked(True)
        page.set_unavailable({"dashboard": "Wait for filtering to finish."})
        assert not dashboard.isEnabled() and dashboard.toolTip() == "Wait for filtering to finish."
        assert not dashboard.isChecked() and page.form() != "dashboard", "a form greyed is not the one chosen"
        assert all(radio.isEnabled() for radio in page.forms if radio is not dashboard
                   and radio.property("fm_form") != "above")  # « above » waits for an offer FILTERING can stand for
        page.set_unavailable({"dashboard": ""})
        assert dashboard.isEnabled() and not dashboard.toolTip()
    finally:
        host.deleteLater()


def test_the_reasons_the_dashboard_is_refused(board, monkeypatch):
    store = importlib.import_module(PKG + ".adapters.modules.store")
    controller = SimpleNamespace(_panels=board.panels)
    refusal = lambda: board.module.ReadyDuos._dashboard_refusal(controller)  # noqa: E731
    monkeypatch.setattr(store, "writable", lambda *args: True)
    assert refusal() == ""
    board.panels.working = lambda: True
    assert refusal() == "Wait for filtering to finish."
    board.panels.working = lambda: False
    board.sections.can_open_window = lambda: False
    assert refusal() == "The panels window cannot open here."
    board.panels._dock = SimpleNamespace()
    assert refusal() == "The panels window cannot open here."
    monkeypatch.setattr(store, "writable", lambda *args: False)
    assert refusal() == "This project uses a newer custom panel format."
