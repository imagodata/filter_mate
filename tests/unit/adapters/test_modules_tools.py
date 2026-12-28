# -*- coding: utf-8 -*-
"""What the tools of the custom panels take from the agent and answer it (audit of 2026-12-08, A5 to A9).

A model that builds a panel calls create_module, then create_widget several times. It lost turns on a layout its
schema did not list, on the title of a panel given for its id, and had to guess the id of the widget it had just
made. The real tools, loaded as in test_layout_edit_guards; the rows of a layer are stand-ins.
"""
import importlib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.agent.json_schema import validate
from core.agent.tool_catalog import chat_tools

from .test_layout_edit_guards import ToolFailure, dock, model, modules_tools, turn_effects  # noqa: F401 - dock is a fixture

pytestmark = pytest.mark.unit

RANGE = {"kind": "range", "layer": "communes", "field": "pop"}


def chat_tool(name):
    return next(tool for tool in chat_tools() if tool.name == name)


def run(dock, name, **arguments):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock()).run(name, arguments)


@pytest.fixture
def rows(monkeypatch):
    """create_row without a layer: a range on the field asked."""
    kinds = modules_tools.kinds

    def create_row(modules, module_id, **arguments):
        tab = next(tab for tab in modules if tab["id"] == module_id)
        return kinds.get("range").make(dict(id=model.new_row_id(tab), kind="range", layer_id="L",
                                            layer_name=arguments["layer"], field=arguments["field"],
                                            title=arguments.get("title", "")), minimum=0, maximum=100)

    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)


def test_every_option_of_a_widget_says_whether_it_filters():
    """28/12/2026: « Keep nearby » (near) and filter_source filtered a layer protected from the agent. The options are an
    object the schema leaves free: one that filters is counted by core/modules/call_layers.py (and by changed_layers when
    it needs no panel), before it is written here; one that only reads or shows is written below."""
    filters = {("pick", "mode"), ("pick", "expression"), ("spatial", "mode"), ("spatial", "expression"),
               ("spatial", "filter_source"), ("objects_alike", "near")}
    shows = {("pick", "key"), ("record", "key"), ("record", "fields"), ("record", "subtitle"), ("record", "related"),
             ("results", "key"), ("results", "fields"), ("results", "related"), ("results", "sort"),
             ("results", "descending"), ("results", "lines"), ("stat", "among"), ("stat", "per"), ("stat", "look"),
             ("values", "look"), ("spatial", "settings"), ("zone_values", "above"), ("zone_values", "quantity"),
             ("cloud_cut", "width"), ("cloud_cut", "at"), ("clicked_object", "engine"), ("objects_alike", "likeness")}
    assert {(kind, option) for kind, options in modules_tools.WIDGET_OPTIONS.items() for option in options} \
        == filters | shows
    assert set(modules_tools.LOOK_OPTIONS) == {"show_title", "folded", "height", "icon"}


# --- the panel it opens with ---------------------------------------------------------------------------------------

def test_a_panel_is_made_to_open_with_another_in_the_other_stack(dock):  # noqa: F811
    title = dock.saved["modules"][0]["title"]  # m1, in the lower stack
    made = run(dock, "create_module", title="Above", duo=title)
    assert (made["module"]["place"], made["module"]["duo"]) == ("top", "m1")
    assert made["modules"][0]["duo"] == made["module"]["id"]
    assert model.duos(dock.saved["modules"]) == {made["module"]["id"]: "m1"}


def test_a_duo_is_changed_and_taken_back(dock):  # noqa: F811
    above = run(dock, "create_module", title="Above", place="top")["module"]["id"]
    assert "duo" not in run(dock, "set_module", module_id=above, title="On top")["module"]
    assert run(dock, "set_module", module_id="m1", duo=above)["module"]["duo"] == above
    assert run(dock, "set_module", module_id="m1", auto=True)["module"]["duo"] == above  # not said: kept
    assert "duo" not in run(dock, "set_module", module_id=above, duo="")["module"]


def test_a_panel_takes_the_place_of_exploring_above_filtering(dock):  # noqa: F811
    made = run(dock, "create_module", title="Types", duo="FILTERING")["module"]
    assert (made["place"], made["duo"]) == ("top", "filtering")
    assert model.explorers(dock.saved["modules"]) == [made["id"]]
    assert run(dock, "set_module", module_id=made["id"], duo="m1")["module"]["duo"] == "m1"
    linked = run(dock, "set_module", module_id=made["id"], duo="filtering")
    assert linked["module"]["duo"] == "filtering"
    assert "note" not in linked, "it filters nothing by itself: FILTERING opens under it, nothing more to say"
    with pytest.raises(ToolFailure, match="upper stack"):
        run(dock, "set_module", module_id="m1", duo="filtering")


def test_a_panel_without_place_nor_duo_is_made_above_filtering(dock):  # noqa: F811
    """Asked by the product owner on 21/12/2026: « un filtre FILTERING associé comme duo », by default."""
    answer = run(dock, "create_module", title="Network")
    made = answer["module"]
    assert (made["place"], made["duo"]) == ("top", "filtering")
    assert model.explorers(dock.saved["modules"]) == [made["id"]]
    assert answer["note"].startswith("Above FILTERING (the default)") and "give place" in answer["note"]


@pytest.mark.parametrize("place", ["top", "bottom"])
def test_a_panel_with_a_place_and_no_duo_stays_on_its_own(dock, place):  # noqa: F811
    answer = run(dock, "create_module", title="Alone", place=place)
    assert answer["module"]["place"] == place and "duo" not in answer["module"]
    assert model.explorers(dock.saved["modules"]) == [] and "note" not in answer


def test_a_panel_with_a_duo_asked_is_made_as_it_was(dock):  # noqa: F811
    answer = run(dock, "create_module", title="Above", duo="m1")
    assert (answer["module"]["place"], answer["module"]["duo"]) == ("top", "m1") and "note" not in answer
    answer = run(dock, "create_module", title="Types", duo="filtering")
    assert (answer["module"]["place"], answer["module"]["duo"]) == ("top", "filtering") and "note" not in answer
    answer = run(dock, "create_module", title="Empty duo", duo="")  # an empty duo is no duo asked: the default
    assert answer["module"]["duo"] == "filtering"


def test_the_default_above_filtering_never_fails_a_call_that_worked(dock, monkeypatch):  # noqa: F811
    with_duo = model.with_duo

    def refused(modules, module_id, mate_id=""):
        if mate_id == "filtering":
            raise model.ModuleError("Only a panel of the upper stack opens with FILTERING.")
        return with_duo(modules, module_id, mate_id)
    monkeypatch.setattr(model, "with_duo", refused)
    answer = run(dock, "create_module", title="Network")
    assert (answer["module"]["place"], "duo" in answer["module"]) == ("bottom", False)
    assert "on its own at the bottom" in answer["note"] and "Only a panel of the upper stack" in answer["note"]
    assert [tab["place"] for tab in dock.saved["modules"]] == ["bottom", "bottom"]
    with pytest.raises(ToolFailure, match="upper stack"):  # a duo asked still fails as before
        run(dock, "create_module", title="Types", duo="filtering")


@pytest.mark.parametrize("name, arguments", [("create_module", {"title": "Network"}), ("create_widget", RANGE)])
def test_where_nothing_stands_above_filtering_the_default_is_a_panel_on_its_own(dock, rows, name, arguments):  # noqa: F811
    """FILTERING turned off, or a dock that lists its sections without the row of tabs: a panel linked to FILTERING
    filters by itself there (``ModulesController._has_filtering``), and the answer promised « FILTERING below filters
    from it » (review of 21/12/2026). The panel is made as before the default, and the answer says it."""
    dock._fm_modules.active_id.return_value = None
    dock._fm_modules._has_filtering.return_value = False
    answer = run(dock, name, **arguments)
    assert (answer["module"]["place"], "duo" in answer["module"]) == ("bottom", False)
    assert "on its own at the bottom" in answer["note"] and "FILTERING is turned off" in answer["note"]
    assert "filtering" not in answer, "no FILTERING to make ready"
    asked = run(dock, "create_module", title="Types", duo="filtering")["module"]  # asked, it is made as asked
    assert (asked["place"], asked["duo"]) == ("top", "filtering")


def test_a_dock_that_cannot_say_keeps_the_default(dock):  # noqa: F811
    dock._fm_modules._has_filtering.side_effect = RuntimeError("deleted")
    assert run(dock, "create_module", title="Network")["module"]["duo"] == "filtering"


def test_a_widget_removed_asks_the_pass_of_its_panel(dock, rows):  # noqa: F811
    """Follow-up of lot 6 (#162): as the same removal in the dock, a panel that applies by itself takes back the
    condition of the widget removed (ModulesController.ask_moved); it stayed on the layers before."""
    run(dock, "create_widget", module="m1", **RANGE)
    before = [dict(tab) for tab in dock.saved["modules"]]
    dock._fm_modules.ask_moved.assert_not_called()
    run(dock, "remove_widget", widget_id="m1.w1")
    ask = dock._fm_modules.ask_moved
    ask.assert_called_once()
    assert ask.call_args.args == (before, "m1") and dock.saved["modules"][0]["rows"] == []
    assert ask.call_args.kwargs == {"hold": True}  # at the end of the turn, whose Undo takes it back (24/12/2026)


@pytest.fixture
def lists(monkeypatch):
    """create_row of a spatial list: a spatial filter of the layers named in ``targets``, which it filters by itself;
    a range without them."""
    kinds = modules_tools.kinds

    def create_row(modules, module_id, **arguments):
        tab = next(tab for tab in modules if tab["id"] == module_id)
        base = dict(id=model.new_row_id(tab), layer_id="L", layer_name=arguments["layer"], title="")
        if arguments.get("targets"):
            return kinds.get("spatial").make(dict(base, kind="spatial", field=""), key="id", targets=[
                dict(layer_id=name, layer_name=name) for name in arguments["targets"]])
        return kinds.get("range").make(dict(base, kind="range", field=arguments["field"]), minimum=0, maximum=100)

    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)


LIST = dict(RANGE, targets=["MRO", "cables"])


@pytest.mark.parametrize("how", ["by default", "on purpose", "before this request"])
def test_a_widget_that_filters_by_itself_makes_its_panel_open_on_its_own_where_it_stands(dock, lists, how):  # noqa: F811
    """core/modules/roles.py, decided on 21/12/2026: a panel that filters other layers by itself opens without
    FILTERING under it, and the Filter button runs its widgets. Until then a panel this request had made above
    FILTERING by default was moved to the bottom, where it has no margin of buttons, and one put there on purpose
    kept FILTERING, whose Filter never ran the targets (review of 21/12/2026: « une liste POP filtre MRO et
    cables »). The link stays written: it holds again once no widget has a target."""
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    maker = modules_tools.ModuleTools(dock, MagicMock(), turn={}) if how == "before this request" else tools
    made = maker.run("create_module", {"title": "Zones", **({"duo": "filtering"} if how == "on purpose" else {})})
    assert made["module"]["duo"] == "filtering"
    answer = tools.run("create_widget", {"module": made["module"]["id"], **LIST})
    assert (answer["module"]["place"], "duo" in answer["module"]) == ("top", False), "it opens alone, above"
    assert model.explorers(dock.saved["modules"]) == [made["module"]["id"]], "the link stays in the project"
    assert "opens on its own from now on" in answer["note"] and "filters its targets by itself" in answer["note"]
    assert "filtering" not in answer, "no word on how to prepare FILTERING: it is not under the panel"
    again = tools.run("create_widget", {"module": made["module"]["id"], **LIST})
    assert "note" not in again, "said once"
    plain = tools.run("create_widget", {"module": made["module"]["id"], **RANGE})
    assert "note" not in plain and "filtering" not in plain


@pytest.mark.parametrize("how", ["changed", "removed", "one of two"])
def test_a_panel_whose_last_filter_goes_has_filtering_under_it_again_and_the_answer_says_it(
        dock, lists, monkeypatch, how):  # noqa: F811
    """The other way was said (« opens on its own from now on »), this one was not (review of #171): the link kept in
    the project holds again, and FILTERING comes back under the panel."""
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    above = tools.run("create_module", {"title": "Zones {a}"})["module"]["id"]
    first = tools.run("create_widget", {"module": above, **LIST})["widget"]["id"]
    if how == "one of two":
        tools.run("create_widget", {"module": above, **LIST})
    if how == "changed":
        _layer(monkeypatch)

        def save_widget(module_id, description, row_id="", **_said):
            old = model.find_row(dock.saved["modules"], row_id)[1]
            _stored(dock, modules_tools.kinds.get("range").make(
                {key: old[key] for key in ("id", "layer_id", "layer_name", "title")} | {"kind": "range", "field": "pop"},
                minimum=0, maximum=100))
        dock._fm_modules.save_widget.side_effect = save_widget
        answer = tools.run("set_widget", {"widget_id": first, **RANGE})
    else:
        answer = tools.run("remove_widget", {"widget_id": first})
    if how == "one of two":
        assert "duo" not in answer["module"] and "note" not in answer, "the other one still filters by itself"
        return
    assert answer["module"]["duo"] == "filtering"
    assert f"Zones {{a}} ({above}) opens with FILTERING under it again" in answer["note"]
    renamed = tools.run("set_module", {"module_id": above, "title": "Areas"})
    assert "note" not in renamed, "said once"


def test_a_panel_that_never_stood_above_filtering_is_told_nothing_when_its_filter_goes(dock, lists):  # noqa: F811
    made = run(dock, "create_widget", module="m1", **LIST)["widget"]["id"]
    assert "note" not in run(dock, "remove_widget", widget_id=made)


def test_where_nothing_stands_above_filtering_no_answer_says_it_comes_back(dock, lists):  # noqa: F811
    """FILTERING turned off, or a dock without the row of tabs: the answer promised that it filters (review)."""
    above = run(dock, "create_module", title="Zones", duo="filtering")["module"]["id"]
    made = run(dock, "create_widget", module=above, **LIST)["widget"]["id"]
    dock._fm_modules._has_filtering.return_value = False
    assert "note" not in run(dock, "remove_widget", widget_id=made)


def test_a_split_that_takes_the_last_filter_away_says_filtering_is_back(dock, lists):  # noqa: F811
    above = run(dock, "create_module", title="Zones")["module"]["id"]
    kept, taken = [run(dock, "create_widget", module=above, **given)["widget"]["id"] for given in (RANGE, LIST)]
    answer = run(dock, "split_module", module_id=above, parts=[{"title": "Links", "widgets": [taken]}])
    assert [row["id"] for row in answer["module"]["rows"]] == [kept] and answer["module"]["duo"] == "filtering"
    assert f"({above}) opens with FILTERING under it again" in answer["note"]


def test_a_panel_already_above_filtering_is_told_nothing_when_a_widget_goes(dock, lists):  # noqa: F811
    above = run(dock, "create_module", title="Zones")["module"]["id"]
    made = run(dock, "create_widget", module=above, **RANGE)["widget"]["id"]
    answer = run(dock, "remove_widget", widget_id=made)
    assert answer["module"]["duo"] == "filtering" and "note" not in answer


def test_a_spatial_filter_made_without_a_layer_to_filter_is_told_so(dock, monkeypatch):  # noqa: F811
    """Taken, as the form takes it (the user ticks the layers in its row, 20/12/2026); the spatial list the agent asked
    until 21/12/2026 refused it, so a model that forgets ``targets`` is told what it made."""
    kinds = modules_tools.kinds

    def create_row(modules, module_id, **arguments):
        tab = next(tab for tab in modules if tab["id"] == module_id)
        base = dict(id=model.new_row_id(tab), layer_id="L", layer_name=arguments["layer"], title="")
        return kinds.get("spatial").make(dict(base, kind="spatial", field=""), key="id", targets=[
            dict(layer_id=name, layer_name=name) for name in arguments.get("targets", [])])

    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)
    answer = run(dock, "create_widget", module="m1", kind="spatial", layer="zones")
    assert "names no layer to filter" in answer["note"] and "FILTERING under its panel" in answer["note"]
    named = run(dock, "create_widget", module="m1", kind="spatial", layer="zones", targets=["cables"])
    assert "names no layer to filter" not in named.get("note", "")


def test_the_agent_names_an_icon_by_its_word(dock, lists):  # noqa: F811
    made = run(dock, "create_module", title="Parcelles", icon="parcel")["module"]["id"]
    assert next(tab for tab in dock.saved["modules"] if tab["id"] == made)["icon"] == "theme_parcel.svg"
    run(dock, "set_module", module_id=made, icon="map")
    assert next(tab for tab in dock.saved["modules"] if tab["id"] == made)["icon"] == "map_black.png"


def test_a_first_widget_that_filters_by_itself_makes_its_panel_on_its_own(dock, lists):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    answer = run(dock, "create_widget", **LIST)
    assert (answer["module"]["place"], "duo" in answer["module"]) == ("top", False)
    assert "new custom panel" in answer["note"] and "opens on its own" in answer["note"]
    assert "above FILTERING" not in answer["note"] and "filtering" not in answer


def test_a_widget_that_only_chooses_leaves_filtering_under_its_panel(dock, lists):  # noqa: F811
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    above = tools.run("create_module", {"title": "Zones"})["module"]["id"]
    plain = tools.run("create_widget", {"module": above, **RANGE})
    assert plain["module"]["duo"] == "filtering" and "note" not in plain


def test_filtering_asked_for_a_panel_that_filters_by_itself_is_written_and_the_answer_says_it_waits(dock, lists):  # noqa: F811
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    alone = tools.run("create_module", {"title": "Zones", "place": "top"})["module"]["id"]
    tools.run("create_widget", {"module": alone, **LIST})
    answer = tools.run("set_module", {"module_id": alone, "duo": "filtering"})
    assert "duo" not in answer["module"] and model.explorers(dock.saved["modules"]) == [alone]
    assert "filters its targets by itself" in answer["note"] and "Zones (m" in answer["note"]
    plain = tools.run("set_module", {"module_id": alone, "title": "Areas"})
    assert "note" not in plain


def fake_layers(monkeypatch):
    """A project with one layer, Aménités (272 features, spatial), and the span the distance is read from."""
    import sys
    import types

    class Layer:
        def name(self):
            return "Aménités"

        def isSpatial(self):
            return True

        def featureCount(self):
            return 272
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsVectorLayer", Layer, raising=False)
    monkeypatch.setattr(core, "QgsProject", types.SimpleNamespace(
        instance=lambda: types.SimpleNamespace(mapLayer=lambda layer_id: Layer() if layer_id == "L" else None)),
        raising=False)
    import importlib
    package = modules_tools.__name__.rsplit(".adapters.", 1)[0]
    profile = importlib.import_module(package + ".adapters.modules.project_profile")
    monkeypatch.setattr(profile, "layer_span", lambda layer, project=None: (1150.0, 1060.0))


def test_the_first_widget_above_filtering_says_how_filtering_is_made_ready(dock, rows, monkeypatch):  # noqa: F811
    """« améliorer agent et skills » (18/12/2026): the layer, Intersect and the distance between its features."""
    fake_layers(monkeypatch)
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    above = tools.run("create_module", {"title": "Aménités", "duo": "FILTERING"})["module"]["id"]
    first = tools.run("create_widget", {"module": above, **RANGE})
    assert "set_layer_options on Aménités" in first["filtering"] and "buffer_value 150" in first["filtering"]
    assert "filtering" not in tools.run("create_widget", {"module": above, **dict(RANGE, field="area")}), "once"
    below = tools.run("create_widget", {"module": "m1", **RANGE})
    assert "filtering" not in below, "a panel that is not above FILTERING"


def test_the_first_widget_of_a_panel_above_filtering_by_default_says_how_filtering_is_made_ready(
        dock, rows, monkeypatch):  # noqa: F811
    fake_layers(monkeypatch)
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    above = tools.run("create_module", {"title": "Aménités"})["module"]["id"]
    first = tools.run("create_widget", {"module": above, **RANGE})
    assert "set_layer_options on Aménités" in first["filtering"]


def test_two_panels_of_the_same_stack_are_refused_as_a_duo(dock):  # noqa: F811
    with pytest.raises(ToolFailure, match="upper stack"):
        run(dock, "create_module", title="Below", place="bottom", duo="m1")
    assert len(dock.saved["modules"]) == 1
    for name, given in (("create_module", {"title": "A", "duo": "m1"}), ("set_module", {"module_id": "m1", "duo": ""})):
        assert validate(given, chat_tool(name).input_schema) == []


# --- the layout of a panel -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, given", [
    ("create_module", {"title": "Zones", "layout": "groups"}),
    ("set_module", {"module_id": "m1", "layout": "rows"}),
])
def test_the_layout_of_a_panel_is_an_argument_its_tools_list(name, given):
    schema = chat_tool(name).input_schema
    assert validate(given, schema) == []
    assert validate(dict(given, layout="columns"), schema) != []


def test_a_panel_is_made_with_the_layout_asked_and_says_it(dock):  # noqa: F811
    made = run(dock, "create_module", title="Rows", layout="rows")
    assert dock.saved["modules"][-1]["layout"] == "rows"
    assert made["module"]["layout"] == "rows"
    assert made["modules"][0]["layout"] == "groups"  # the panel that was there, in cards as every panel is at first


def test_the_layout_of_a_panel_is_changed(dock):  # noqa: F811
    changed = run(dock, "set_module", module_id="m1", layout="groups")
    assert changed["module"]["layout"] == "groups" and dock.saved["modules"][0]["layout"] == "groups"


# --- the widget made, and the panel it goes to ---------------------------------------------------------------------

def test_a_widget_made_in_a_panel_is_named_in_the_answer(dock, rows):  # noqa: F811
    first = run(dock, "create_widget", module="m1", **RANGE)
    above = run(dock, "create_widget", module="m1", position=0, **RANGE)
    assert first["widget"]["id"] == "m1.w1"
    assert above["widget"]["id"] == "m1.w2"  # not the first row of the panel: the one this call made
    assert [row["id"] for row in above["module"]["rows"]] == ["m1.w2", "m1.w1"]


def test_a_panel_is_found_by_its_title(dock, rows):  # noqa: F811
    made = run(dock, "create_widget", module="zones", **RANGE)
    assert made["module"]["id"] == "m1" and made["widget"]["id"] == "m1.w1"
    assert run(dock, "set_module", module_id="Zones", title="Areas")["module"]["title"] == "Areas"


@pytest.mark.parametrize("name, arguments", [
    ("create_widget", dict(RANGE, module="Networks")),
    ("set_module", {"module_id": "m9", "title": "Other"}),
    ("remove_module", {"module_id": "Networks"}),
])
def test_an_unknown_panel_is_answered_the_panels_there_are(dock, rows, name, arguments):  # noqa: F811
    with pytest.raises(ToolFailure, match=r"m1 \(Zones\)"):
        run(dock, name, **arguments)
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1"]


def test_two_panels_of_the_same_title_are_told_apart_by_their_id(dock, rows):  # noqa: F811
    run(dock, "create_module", title="Zones")
    with pytest.raises(ToolFailure, match=r"m1 \(Zones\), m2 \(Zones\)"):
        run(dock, "create_widget", module="Zones", **RANGE)
    assert run(dock, "create_widget", module="m2", **RANGE)["widget"]["id"] == "m2.w1"


# --- a widget asked without a panel (2026-12-13: the widgets live in the panels) -----------------------------------

def test_a_widget_without_a_panel_goes_to_the_custom_panel_open(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = "m1"
    made = run(dock, "create_widget", **RANGE)
    assert made["module"]["id"] == "m1" and made["widget"]["id"] == "m1.w1"
    assert "Zones (m1)" in made["note"]
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1"]


def test_a_dock_without_its_row_of_tabs_shows_no_panel_above_filtering(dock, rows):  # noqa: F811
    """``DuoView.showing`` keeps what the row showed last when it is turned off (the sections listed the old way)."""
    dock._fm_modules.active_id.return_value = None
    dock._fm_modules._view.on = False
    dock._fm_modules._view.showing.return_value = ("module_m1", "filtering")
    assert run(dock, "create_widget", **RANGE)["module"]["id"] == "m2"


@pytest.mark.parametrize("shown, target", [
    (("module_m1", "filtering"), "m1"),  # above FILTERING the dock names no active panel: it is the one open
    (("exploring", "filtering"), "m2"),  # the duo of FilterMate: no custom panel open, a new one
    (("module_m1", "module_m9"), "m2"),  # two panels, none active (EXPORTING open): a new one, as before
    (("module_m9", "filtering"), "m2"),  # a panel gone since
])
def test_a_widget_without_a_panel_goes_to_the_panel_above_filtering(dock, rows, shown, target):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    dock._fm_modules._view.showing.return_value = shown
    made = run(dock, "create_widget", **RANGE)
    assert made["module"]["id"] == target
    assert ("Zones (m1)" in made["note"]) is (target == "m1")


@pytest.mark.parametrize("open_id", [None, "m9", MagicMock()])  # none open, one gone, a controller that cannot say
def test_a_widget_without_a_panel_open_makes_a_panel_named_after_its_layer(dock, rows, open_id):  # noqa: F811
    dock._fm_modules.active_id.return_value = open_id
    made = run(dock, "create_widget", **dict(RANGE, layer="communes de la Haute-Garonne"))
    panel = dock.saved["modules"][-1]
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1", "m2"]
    assert panel["title"] == "communes de la Haute-Gar"[:model.MAX_TITLE] and "auto" not in panel
    assert [row["id"] for row in panel["rows"]] == ["m2.w1"]
    # Nothing applied yet: the panel reads as one made in the dock, with nothing to apply
    assert panel["applied"] == {} and panel["applied_settings"] == modules_tools.settings(dict(panel, rows=[]))
    assert made["module"]["id"] == "m2" and made["widget"]["id"] == "m2.w1"
    assert "new custom panel" in made["note"] and "(m2)" in made["note"]
    dock._fm_modules.save.assert_called_once()  # the panel and its widget, saved as one change
    # Above FILTERING, as a panel made by create_module without place nor duo (asked on 21/12/2026)
    assert (panel["place"], panel["duo"]) == ("top", "filtering") and model.explorers(dock.saved["modules"]) == ["m2"]
    assert "above FILTERING" in made["note"] and "FILTERING below filters from it" in made["note"]


def test_a_widget_without_a_panel_never_fails_for_the_default_above_filtering(dock, rows, monkeypatch):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    with_duo = model.with_duo

    def refused(modules, module_id, mate_id=""):
        if mate_id == "filtering":
            raise model.ModuleError("Only a panel of the upper stack opens with FILTERING.")
        return with_duo(modules, module_id, mate_id)
    monkeypatch.setattr(model, "with_duo", refused)
    made = run(dock, "create_widget", **RANGE)
    assert (made["module"]["place"], "duo" in made["module"]) == ("bottom", False)
    assert "new custom panel" in made["note"] and "on its own at the bottom" in made["note"]
    assert made["widget"]["id"] == "m2.w1"


def test_the_hint_of_filtering_is_for_a_panel_that_reads_one_layer(dock, monkeypatch):  # noqa: F811
    """FILTERING takes its source from a panel that reads one layer; one that reads two waits for a choice
    (``ModulesController.source_follows``): « that layer becomes its source » would be untrue."""
    fake_layers(monkeypatch)
    kinds = modules_tools.kinds

    def create_row(modules, module_id, **arguments):
        tab = next(tab for tab in modules if tab["id"] == module_id)
        return kinds.get("range").make(dict(
            id=model.new_row_id(tab), kind="range", layer_id="L" if arguments["layer"] == "communes" else "other",
            layer_name=arguments["layer"], field=arguments["field"], title=""), minimum=0, maximum=100)
    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)
    above = run(dock, "create_module", title="Aménités", duo="filtering")["module"]["id"]
    run(dock, "create_widget", module=above, **dict(RANGE, layer="routes"))  # a request of before, on another layer
    answer = run(dock, "create_widget", module=above, **RANGE)
    assert "filtering" not in answer


def test_a_panel_made_for_a_widget_gets_the_hint_of_filtering_at_its_first_widget(dock, rows, monkeypatch):  # noqa: F811
    fake_layers(monkeypatch)
    dock._fm_modules.active_id.return_value = None
    turn = {}
    first = modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", dict(RANGE, field="pop"))
    assert "set_layer_options on Aménités" in first["filtering"]
    second = modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", dict(RANGE, field="area"))
    assert "filtering" not in second and "before in this request" in second["note"]


def test_a_widget_named_to_a_panel_says_no_more_than_before(dock, rows):  # noqa: F811
    assert "note" not in run(dock, "create_widget", module="m1", **RANGE)


def test_a_widget_without_a_panel_is_refused_as_any_when_the_panels_are_full(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    dock.saved["modules"] = [dict(TAB_OF(n)) for n in range(1, model.MAX_MODULES + 1)]
    with pytest.raises(ToolFailure, match=str(model.MAX_MODULES)):
        run(dock, "create_widget", **RANGE)
    assert len(dock.saved["modules"]) == model.MAX_MODULES
    dock._fm_modules.save.assert_not_called()


def test_a_widget_without_a_panel_is_refused_while_the_layout_is_edited(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    dock._fm_layout_editor.editing = True
    with pytest.raises(ToolFailure, match="rearranging"):
        run(dock, "create_widget", **RANGE)
    dock._fm_modules.save.assert_not_called()


def test_a_widget_open_panel_full_is_refused_rather_than_sent_elsewhere(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = "m1"
    for _ in range(model.MAX_ROWS):
        run(dock, "create_widget", module="m1", **RANGE)
    with pytest.raises(ToolFailure, match=str(model.MAX_ROWS)):
        run(dock, "create_widget", **RANGE)
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1"]


def test_the_widgets_of_a_request_without_a_panel_go_to_one_panel(dock, rows):  # noqa: F811
    """Review of 2026-12-13: the panel made was not open, and each create_widget of the request made one more, all of
    the same title (module="communes" ambiguous then). The skill asks three or four widgets a request."""
    dock._fm_modules.active_id.return_value = None
    turn = {}
    tools = lambda: modules_tools.ModuleTools(dock, MagicMock(), turn)  # noqa: E731 - one per call, as the chat
    first = tools().run("create_widget", dict(RANGE, field="pop"))
    second = tools().run("create_widget", dict(RANGE, field="area"))
    third = tools().run("create_widget", dict(RANGE, field="density"))
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1", "m2"]
    assert [row["id"] for row in dock.saved["modules"][1]["rows"]] == ["m2.w1", "m2.w2", "m2.w3"]
    assert "new custom panel" in first["note"] and "(m2)" in first["note"]
    assert all("communes (m2)" in made["note"] and "before in this request" in made["note"] for made in (second, third))


def test_the_panel_of_the_request_wins_over_the_one_the_dock_shows_meanwhile(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    turn = {}
    modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", dict(RANGE, field="pop"))
    dock._fm_modules.active_id.return_value = "m1"  # the user opened another panel during the request
    made = modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", dict(RANGE, field="area"))
    assert made["module"]["id"] == "m2" and [row["id"] for row in dock.saved["modules"][0]["rows"]] == []


def test_the_panel_open_at_the_first_widget_of_a_request_takes_the_next_ones(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = "m1"
    turn = {}
    modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", dict(RANGE, field="pop"))
    dock._fm_modules.active_id.return_value = None
    made = modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", dict(RANGE, field="area"))
    assert made["module"]["id"] == "m1" and [tab["id"] for tab in dock.saved["modules"]] == ["m1"]


def test_the_panel_of_the_request_removed_since_is_not_taken(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    turn = {"panel": "m5"}
    made = modules_tools.ModuleTools(dock, MagicMock(), turn).run("create_widget", RANGE)
    assert made["module"]["id"] == "m2" and "new custom panel" in made["note"] and turn["panel"] == "m2"


def test_requests_apart_keep_nothing_of_each_other(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    run(dock, "create_widget", **RANGE)
    run(dock, "create_widget", **RANGE)
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1", "m2", "m3"]


def test_the_panel_made_for_a_widget_is_opened_as_the_panels_of_a_card(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    dock._fm_sections = MagicMock()
    run(dock, "create_widget", **RANGE)
    dock._fm_sections.open_section.assert_called_once_with("module_m2")
    dock._fm_modules.section_opened.assert_called_once_with("module_m2")
    dock._fm_sections.reset_mock()
    dock._fm_modules.active_id.return_value = "m2"
    run(dock, "create_widget", **RANGE)  # to the panel open: nothing more is opened
    dock._fm_sections.open_section.assert_not_called()


def test_the_request_knows_the_panel_made_for_a_widget_not_the_one_it_was_added_to(dock, rows):  # noqa: F811
    """What tells the chat that a plan is being built by create_widget alone (``_module_tool``)."""
    turn = {}
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn)
    dock._fm_modules.active_id.return_value = "m1"
    tools.run("create_widget", dict(RANGE))
    assert turn["panel"] == "m1" and "made" not in turn
    turn.clear()
    dock._fm_modules.active_id.return_value = None
    tools.run("create_widget", dict(RANGE))
    assert turn["made"] == turn["panel"] == "m2"


def test_a_panel_that_waits_under_agent_is_not_told_open(dock, rows):  # noqa: F811
    """21/12/2026: AGENT has the whole dock, ``open_section`` says the panel waits: it is not the open one."""
    dock._fm_modules.active_id.return_value = None
    dock._fm_sections = MagicMock()
    dock._fm_sections.open_section.return_value = False
    made = run(dock, "create_widget", **RANGE)
    assert made["widget"]["id"] == "m2.w1"
    dock._fm_sections.open_section.assert_called_once_with("module_m2")
    dock._fm_modules.section_opened.assert_not_called()


def test_a_panel_that_does_not_open_is_no_failure_of_the_widget(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    dock._fm_sections = MagicMock()
    dock._fm_sections.open_section.side_effect = RuntimeError("no dock")
    made = run(dock, "create_widget", **RANGE)
    assert made["widget"]["id"] == "m2.w1"


def test_the_panels_full_without_one_open_the_refusal_says_to_name_one(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = None
    dock.saved["modules"] = [dict(TAB_OF(n)) for n in range(1, model.MAX_MODULES + 1)]
    with pytest.raises(ToolFailure, match=r"no custom panel is open: name one with module \(m1 \(Panel 1\), m2 \(Panel 2\)"):
        run(dock, "create_widget", **RANGE)


def test_the_panel_open_full_the_refusal_names_it_and_says_what_to_do(dock, rows):  # noqa: F811
    dock._fm_modules.active_id.return_value = "m1"
    for _ in range(model.MAX_ROWS):
        run(dock, "create_widget", module="m1", **RANGE)
    with pytest.raises(ToolFailure, match=r"Zones \(m1\) holds 12 widgets already: name another panel with module"):
        run(dock, "create_widget", **RANGE)


@pytest.mark.parametrize("name, arguments", [("remove_widget", {}), ("set_widget", {"title": "Population"})])
def test_a_bare_widget_id_is_refused_with_the_scoped_form(dock, rows, name, arguments):  # noqa: F811
    with pytest.raises(ToolFailure, match=r"m1\.w1"):
        run(dock, name, widget_id="w1", **arguments)
    dock._fm_modules.save.assert_not_called()


# --- a widget changed in its place (set_widget, 23/12/2026) -------------------------------------------------------

def _remade(dock, layer_id="L"):  # noqa: F811 - the fixture
    """``save_widget`` of the controller, as the form saves: the row remade from the description, in its place."""
    calls = []
    others = {"layer_id": layer_id, "minimum": 0, "maximum": 100}

    def save_widget(module_id, description, row_id="", worth=False, said=(), ask=True, hold=False):
        # Its pass asked, at the end of the turn (24/12/2026): started between two calls, it refused the next one
        assert ask is True and hold is True
        calls.append((module_id, dict(description), row_id, worth, set(said)))
        field = description.get("field", "")
        old = model.find_row(dock.saved["modules"], row_id)[1]
        row = dict(old, field=field, title=description.get("title") or field,
                   **{key: description[key] for key in ("card", "show_title") if key in description}, **others)
        _stored(dock, row)
        return row
    dock._fm_modules.save_widget.side_effect = save_widget
    return calls


def _layer(monkeypatch, field="pop", layer_id="L"):
    """The layer ``layer_of`` finds: its field ``field`` found by its name in any case, as lookupField finds it."""
    layer = MagicMock()
    layer.id.return_value = layer_id
    layer.fields.return_value.lookupField.side_effect = lambda name: 0 if name.lower() == field else -1
    layer.fields.return_value.at.return_value.name.return_value = field
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: layer)
    return layer


def _stored(dock, row):  # noqa: F811 - the fixture
    """``row`` in the place of the one of its id, as a project holds it (unchecked: a row of no field, say)."""
    dock.saved["modules"] = [dict(tab, rows=[dict(row) if item["id"] == row["id"] else item for item in tab["rows"]])
                             for tab in dock.saved["modules"]]


def _named(dock, row_id="m1.w1", **changes):  # noqa: F811 - the fixture
    _stored(dock, dict(model.find_row(dock.saved["modules"], row_id)[1], **changes))


def test_set_widget_says_what_it_takes_and_fills_in_nothing():
    schema = chat_tool("set_widget").input_schema
    assert schema["required"] == ["widget_id"]
    assert {"module", "position"}.isdisjoint(schema["properties"])  # its place is the one it has
    assert set(chat_tool("create_widget").input_schema["properties"]) - {"module", "position"} | {"widget_id"} \
        == set(schema["properties"])  # what create_widget takes, else
    # A default would be filled in by the executor, and a title alone would no longer rename
    assert not [name for name, value in schema["properties"].items() if "default" in value]
    assert "default" in chat_tool("create_widget").input_schema["properties"]["aggregate"]  # untouched
    assert not validate({"widget_id": "m1.w1", "title": "Population"}, schema)
    assert "set_widget" in turn_effects.MODULE_TOOLS  # the panels are read before its first call in a turn
    from core.agent.tool_catalog import FORMER_VALUES
    assert FORMER_VALUES["set_widget"] == FORMER_VALUES["create_widget"]  # "cross", as a thread of before says it


@pytest.mark.parametrize("extra", [{}, {"field": "", "options": {}, "statistics": []}])
def test_a_widget_is_renamed_in_its_place_by_its_title_alone(dock, rows, monkeypatch, extra):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")
    project_profile = importlib.import_module(modules_tools.__name__.rsplit(".", 2)[0] + ".modules.project_profile")
    read = MagicMock(return_value="a flaw")
    monkeypatch.setattr(project_profile, "widget_note", read)
    answer = run(dock, "set_widget", widget_id="m1.w1", title="  Population ", **extra)
    assert answer["widget"]["id"] == "m1.w1" and answer["widget"]["title"] == "Population"
    assert [row["id"] for row in dock.saved["modules"][0]["rows"]] == ["m1.w1", "m1.w2"]  # in its place
    assert dock.saved["modules"][0]["rows"][0]["title"] == "Population"
    dock._fm_modules.save_widget.assert_not_called()  # nothing reread from its layer
    read.assert_not_called()  # nor said of it again
    assert "flaw" not in answer and "note" not in answer


@pytest.mark.parametrize("arguments", [{}, {"title": " "}, {"title": "", "field": ""}])
def test_set_widget_without_anything_to_change_is_refused(dock, rows, arguments):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    before = [dict(tab) for tab in dock.saved["modules"]]
    with pytest.raises(ToolFailure, match="Give what changes"):
        run(dock, "set_widget", widget_id="m1.w1", **arguments)
    assert dock.saved["modules"] == before


@pytest.mark.parametrize("arguments, missing", [({"field": "area"}, "kind, layer"),
                                                ({"kind": "range", "field": "area"}, "layer"),
                                                ({"layer": "communes", "title": "Area"}, "kind")])
def test_a_widget_changed_beyond_its_title_is_given_whole(dock, rows, arguments, missing):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    with pytest.raises(ToolFailure, match=rf"as create_widget takes it, kind and layer included \(missing: {missing}\)"):
        run(dock, "set_widget", widget_id="m1.w1", **arguments)
    dock._fm_modules.save_widget.assert_not_called()


def test_an_unknown_widget_is_refused(dock, rows):  # noqa: F811
    with pytest.raises(ToolFailure, match=r"No row 'm1\.w9'"):
        run(dock, "set_widget", widget_id="m1.w9", title="Population")


def test_the_choice_drawn_on_the_map_is_no_widget_to_change(dock):  # noqa: F811
    hidden = next(name for name in ("map_choice", "map_zone") if modules_tools.kinds.hidden(name))
    dock.saved["modules"] = [dict(dock.saved["modules"][0], rows=[{"id": "m1.w1", "kind": hidden, "title": ""}])]
    with pytest.raises(ToolFailure, match="the choice drawn on the map"):
        run(dock, "set_widget", widget_id="m1.w1", title="Zone")
    assert dock.saved["modules"][0]["rows"][0]["title"] == ""


@pytest.mark.parametrize("field, same", [("pop", True), ("POP", True), ("area", False)])
def test_a_widget_remade_goes_through_its_form_and_keeps_what_create_widget_cannot_say(
        dock, rows, monkeypatch, field, same):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")
    _named(dock, title="Inhabitants", card="Figures", show_title=True)
    _layer(monkeypatch)
    calls = _remade(dock)
    answer = run(dock, "set_widget", widget_id="m1.w1", kind="range", layer="communes", field=field)
    (module_id, description, row_id, worth, said), = calls
    assert (module_id, row_id) == ("m1", "m1.w1")
    dock._fm_modules.ask_moved.assert_not_called()  # save_widget asks its pass, held for the end of the turn
    # The field it read already was chosen: a field worth no widget is refused, as create_widget, only when it changes
    assert worth is not same
    assert said == {"kind", "layer", "field"}  # what the agent gave wins over what the widget kept
    assert description["kind"] == "range" and description["layer"] == "communes" and description["field"] == field
    assert description["aggregate"] == "count"  # as create_widget, whose schema gives it
    assert description["card"] == "Figures" and description["show_title"] is True  # as the form keeps them
    assert ("title" in description) is same and description.get("title", "Inhabitants") == "Inhabitants"
    assert answer["widget"]["id"] == "m1.w1"
    assert [row["id"] for row in dock.saved["modules"][0]["rows"]] == ["m1.w1", "m1.w2"]


@pytest.mark.parametrize("changes", [{"kind": "values"}, {"aggregate": "mean"}])
def test_a_title_that_no_longer_says_what_the_widget_shows_is_not_kept(dock, rows, monkeypatch, changes):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, title="Inhabitants")
    _layer(monkeypatch)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", **dict(dict(RANGE, kind="range"), **changes))
    assert "title" not in calls[0][1] and calls[0][3] is False  # its own title; the same field, not asked again


@pytest.mark.parametrize("options, card", [({"card": "Key figures"}, "Key figures"), ({"card": ""}, "")])
def test_the_card_the_agent_names_moves_the_widget(dock, rows, monkeypatch, options, card):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, card="Figures")
    _layer(monkeypatch)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", options=options, **RANGE)
    assert calls[0][1]["card"] == card and "card" in calls[0][4]


@pytest.mark.parametrize("kind, options, look", [("range", {}, "segments"), ("range", {"look": "compare"}, "compare"),
                                                 ("values", {}, None)])
def test_the_look_chosen_stays_while_the_kind_does(dock, rows, monkeypatch, kind, options, look):  # noqa: F811
    """Third review: « List » of a few short values was drawn side by side again, as a widget made anew."""
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, look="segments")
    _layer(monkeypatch)
    calls = _remade(dock)
    monkeypatch.setattr(modules_tools, "widget_options", lambda kind, given: dict(given))
    run(dock, "set_widget", widget_id="m1.w1", **dict(RANGE, kind=kind, options=options))
    assert calls[0][1].get("look") == look


def test_a_widget_stored_without_show_title_keeps_its_name_shown(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    modules = dock.saved["modules"]
    row = {key: value for key, value in model.find_row(modules, "m1.w1")[1].items() if key != "show_title"}
    dock.saved["modules"] = [dict(modules[0], rows=[row])]  # as stored before 08/12/2026
    _layer(monkeypatch)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", **RANGE)
    assert calls[0][1]["show_title"] is True  # as its form reads it


def test_a_widget_of_no_field_is_refused_what_create_widget_refuses(dock, rows, monkeypatch):  # noqa: F811
    """Second review: two empty fields were « the same field », and a spatial filter was taken as worth one."""
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, field="", title="Zones")
    _layer(monkeypatch)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", kind="range", layer="communes")
    assert calls[0][3] is True and calls[0][1]["title"] == "Zones"  # shown the same way: its title stays


@pytest.mark.parametrize("expression, kept", [("$area / 1e6", True), ("$length", False)])
def test_the_title_of_a_widget_of_an_expression_stays_while_it_shows_the_same(
        dock, rows, monkeypatch, expression, kept):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, field="", data_expression="$area / 1e6", title="Area (km2)")
    _layer(monkeypatch)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", kind="range", layer="communes", data_expression=expression)
    assert ("title" in calls[0][1]) is kept


def test_a_field_of_a_point_cloud_is_the_same_in_another_case(dock, rows, monkeypatch):  # noqa: F811
    """A cloud has no fields to look a name up: its attribute is the same in any case (cloud_rows.spelled)."""
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, field="Classification", title="Ground")
    cloud = MagicMock(spec=["id"])
    cloud.id.return_value = "L"
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: cloud)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", kind="range", layer="communes", field="classification")
    assert calls[0][3] is False and calls[0][1]["title"] == "Ground"


def test_the_mode_of_a_list_goes_with_its_expression(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: None)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w1", kind="pick", layer="communes", field="pop",
        options={"mode": "single_selection"})
    assert {"mode", "expression"} <= calls[0][4]  # « One » takes the expression of the list away


def test_another_error_of_the_dock_is_not_taken_for_a_dock_gone(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: None)
    dock._fm_modules.save_widget.side_effect = RecursionError("maximum recursion depth exceeded")
    with pytest.raises(RecursionError):
        run(dock, "set_widget", widget_id="m1.w1", **RANGE)


def test_a_title_given_with_the_widget_is_the_one_it_takes(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: None)  # another layer
    calls = _remade(dock)
    answer = run(dock, "set_widget", widget_id="m1.w1", kind="range", layer="communes", field="pop", title=" People ")
    assert calls[0][1]["title"] == "People" and answer["widget"]["title"] == "People"


def test_a_widget_refused_by_the_form_is_a_failure_of_the_tool(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: None)
    dock._fm_modules.save_widget.side_effect = modules_tools.WidgetError("No field 'nope' in 'communes'")
    with pytest.raises(ToolFailure, match="No field 'nope'"):
        run(dock, "set_widget", widget_id="m1.w1", kind="range", layer="communes", field="nope")


@pytest.mark.parametrize("state", ["_closed", "_loading", "gone"])
def test_a_dock_that_would_not_save_the_widget_is_a_failure_of_the_tool(dock, rows, monkeypatch, state):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda target, project=None: None)
    if state == "gone":  # the objects of Qt deleted under it
        dock._fm_modules.save_widget.side_effect = RuntimeError("wrapped C/C++ object has been deleted")
    else:  # its save would do nothing, and say nothing
        setattr(dock._fm_modules, state, True)
    with pytest.raises(ToolFailure, match="unavailable"):
        run(dock, "set_widget", widget_id="m1.w1", **RANGE)


def TAB_OF(number):
    return {"id": f"m{number}", "title": f"Panel {number}", "place": "bottom", "icon": model.DEFAULT_ICON, "rows": []}


# --- the widgets that choose one thing, or show it ------------------------------------------------------------------

def test_the_options_of_a_widget_reach_the_row(dock, monkeypatch):  # noqa: F811
    asked = []

    def create_row(modules, module_id, **arguments):
        asked.append(arguments)
        raise modules_tools.WidgetError("stop")
    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)
    options = {"fields": ["type"], "related": {"layer": "visits", "title": "visits"}, "sort": "related", "lines": 5}
    given = dict(module="m1", kind="results", layer="places", field="name", options=options)
    assert validate(given, chat_tool("create_widget").input_schema) == []
    with pytest.raises(ToolFailure, match="stop"):
        run(dock, "create_widget", **given)
    # worth: a field worth no widget is refused to the agent (the user chooses the fields of their own widgets)
    assert asked == [dict(options, kind="results", layer="places", field="name", worth=True)]


def test_the_clicked_object_of_a_photo_takes_what_outlines_it():
    assert modules_tools.widget_options("clicked_object", {"engine": "colour"}) == {"engine": "colour"}


def test_a_spatial_filter_takes_its_choice_and_its_other_settings_in_its_options():
    """Asked under its own name since 21/12/2026: what create_widget has no argument for goes in options."""
    given = {"mode": "custom_selection", "expression": '"pop" > 1000', "filter_source": False,
             "settings": {"buffer_type": "Flat", "source_layer_combine_operator": "AND"}}
    assert modules_tools.widget_options("spatial", given) == given
    assert modules_tools.widget_options("spatial", {}) == {}


def test_a_list_to_pick_from_chooses_one_or_several_or_by_an_expression():
    """« One · Several · Expression », as the card « Choose » of EXPLORING (lot 5)."""
    assert modules_tools.widget_options("pick", {"mode": "multiple_selection"}) == {"mode": "multiple_selection"}
    given = {"mode": "custom_selection", "expression": '"stars" > 3'}
    assert modules_tools.widget_options("pick", given) == given
    with pytest.raises(ToolFailure, match="mode is one of single_selection, multiple_selection, custom_selection"):
        modules_tools.widget_options("pick", {"mode": "several"})
    with pytest.raises(ToolFailure, match="expression is a text of"):
        modules_tools.widget_options("pick", {"expression": "x" * 5000})
    for alone in ({"mode": "custom_selection"}, {"expression": '"stars" > 3'},
                  {"mode": "multiple_selection", "expression": '"stars" > 3'}):
        with pytest.raises(ToolFailure, match="with mode custom_selection and options.expression together"):
            modules_tools.widget_options("pick", alone)
    with pytest.raises(ToolFailure, match="a field alone keeps all of them"):
        modules_tools.widget_options("pick", {"mode": "custom_selection", "expression": '"stars"'})


def test_similar_objects_take_a_likeness_in_percent_and_a_distance_of_the_mockup():
    assert modules_tools.widget_options("objects_alike", {"likeness": 80, "near": 25}) == {"likeness": 80, "near": 25}
    for wrong in (0, 50, 95, True, "80"):
        with pytest.raises(ToolFailure, match="likeness is a number, in percent"):
            modules_tools.widget_options("objects_alike", {"likeness": wrong})
    for wrong in (5, 100, "25", None, False):
        with pytest.raises(ToolFailure, match="near is one of 0, 10, 25, 50"):
            modules_tools.widget_options("objects_alike", {"near": wrong})


@pytest.mark.parametrize("kind, options, said", [
    ("pick", {"fields": ["a"]}, "pick takes these options: key, mode, expression, card; not fields"),
    ("chart", {"chosen": ["a"]}, "chart takes these options: card; not chosen"),
    ("period", {"project": 1, "modules": []}, "period takes these options: card; not modules, project"),
    ("record", {"related": {"fields": ["a"]}}, "layer is the linked layer"),
    ("results", {"related": {"layer": "v", "other": 1}}, "related takes"),
    ("results", {"fields": "a"}, "fields is a list"),
    ("record", {"related": {"layer": "v", "among": "x"}}, "among is a list"),
    ("pick", {"key": 3}, "key is a text"),
    ("clicked_object", {"width": 2}, "clicked_object takes these options: engine, card; not width"),
    ("clicked_object", {"engine": "color"}, "engine is one of sam, colour"),
    ("spatial", {"key": "id"}, "spatial takes these options: mode, expression, settings, filter_source, card; not key"),
    ("spatial", {"mode": "several"}, "mode is one of single_selection, multiple_selection, custom_selection"),
    ("spatial", {"settings": {"radius": 3}}, "settings takes geometric_predicates"),
    ("spatial", {"settings": ["Intersect"]}, "settings takes geometric_predicates"),
    ("spatial", {"filter_source": "no"}, "filter_source is true or false"),
    ("spatial", {"expression": 3}, "expression is a text"),
    # Named, where the row refused them as a whole (« A spatial filter needs a known mode, ... »)
    ("spatial", {"expression": "1" * 1001}, "expression is a text of 1000 characters at most"),
    ("spatial", {"settings": {"simplify_tolerance": -1}}, "settings.simplify_tolerance is a number, 0 or more"),
    ("spatial", {"settings": {"use_centroids_source_layer": "yes"}},
     "settings.use_centroids_source_layer is true or false"),
    ("spatial", {"settings": {"buffer_value_expression": 4}},
     "settings.buffer_value_expression is a text of 1000 characters at most"),
    ("spatial", {"settings": {"buffer_value_expression": "1" * 1001}},
     "settings.buffer_value_expression is a text of 1000 characters at most")])
def test_an_option_a_widget_does_not_take_is_refused_with_those_it_takes(dock, kind, options, said):  # noqa: F811
    with pytest.raises(ToolFailure, match=said):
        run(dock, "create_widget", module="m1", kind=kind, layer="places", field="name", options=options)
    assert len(dock.saved["modules"]) == 1


# --- « Filter directly », one option for the whole dock (review of 18/12/2026) ---------------------------------------

def test_auto_of_a_panel_is_filter_directly_of_the_whole_dock(dock):  # noqa: F811
    controller = dock._fm_modules
    controller.direct.return_value = (["m1"], False)
    run(dock, "create_module", title="Above", place="top", auto=True)
    controller.set_direct.assert_called_once_with(True, hold=True)  # the passes at the end of the turn
    assert all("auto" not in tab for tab in dock.saved["modules"])  # the option of the dock, not of the panel
    controller.direct.return_value = (["m1", "m2"], True)
    assert run(dock, "set_module", module_id="m1", auto=True)["module"]["auto"] is True  # what the dock says
    run(dock, "set_module", module_id="m1", title="Other")  # not said: the option stays as it is
    controller.set_direct.assert_called_once()  # already on: not asked again
    run(dock, "set_module", module_id="m1", auto=False)
    controller.set_direct.assert_called_with(False, hold=True)


def test_auto_refused_by_the_dock_changes_no_panel(dock):  # noqa: F811
    controller = dock._fm_modules
    controller.direct.return_value = (["m1"], False)
    controller.set_direct.side_effect = model.ModuleError("Wait for filtering to finish.")
    with pytest.raises(ToolFailure, match="Wait for filtering to finish."):
        run(dock, "set_module", module_id="m1", title="Other", auto=True)
    controller.save.assert_not_called()


def test_the_tools_say_auto_is_the_option_of_the_whole_dock():
    for name in ("create_module", "set_module"):
        schema = chat_tool(name).input_schema["properties"]["auto"]
        assert "whole dock" in schema["description"] and "default" not in schema


# --- the icon of a panel the agent makes (22/12/2026) ---------------------------------------------------------------

def icon_of(dock, module_id):  # noqa: F811 - the fixture
    return next(tab for tab in dock.saved["modules"] if tab["id"] == module_id)["icon"]


def test_a_panel_made_without_an_icon_takes_the_one_its_title_names(dock):  # noqa: F811
    answer = run(dock, "create_module", title="Écoles et collèges")
    assert icon_of(dock, answer["module"]["id"]) == "theme_school.svg"
    assert answer["module"]["icon"] == "school"  # the model is told, to say it


def test_its_widgets_of_the_request_choose_for_a_title_that_names_nothing(dock, rows):  # noqa: F811
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    made = tools.run("create_module", {"title": "Mon panneau"})["module"]["id"]
    assert icon_of(dock, made) == model.DEFAULT_ICON
    tools.run("create_widget", {"module": made, "kind": "range", "layer": "Bâtiments", "field": "hauteur"})
    assert icon_of(dock, made) == "theme_building.svg"


def test_a_title_that_names_a_subject_keeps_it_whatever_its_widgets(dock, rows):  # noqa: F811
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    made = tools.run("create_module", {"title": "Communes"})["module"]["id"]
    tools.run("create_widget", {"module": made, "kind": "range", "layer": "ecoles", "field": "eleves"})
    assert icon_of(dock, made) == "theme_boundary.svg"


def test_a_second_panel_of_the_same_subject_takes_the_icon_of_its_first_widget(dock, rows):  # noqa: F811
    """The tabs of two panels around one layer are told apart by their icon (audit of 23/12/2026, B1)."""
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    first = tools.run("create_module", {"title": "Communes"})["module"]["id"]
    tools.run("create_widget", {"module": first, "kind": "range", "layer": "communes", "field": "surface"})
    second = tools.run("create_module", {"title": "Communes par surface"})["module"]["id"]
    tools.run("create_widget", {"module": second, "kind": "range", "layer": "communes", "field": "surface"})
    assert icon_of(dock, first) == "theme_boundary.svg" and icon_of(dock, second) == "widget_range.svg"


def test_two_panels_made_empty_then_filled_the_first_one_keeps_its_subject(dock, rows):  # noqa: F811
    """Review: the second one, still empty, took the icon of the subject from the first as it was filled."""
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    first, second = (tools.run("create_module", {"title": title})["module"]["id"]
                     for title in ("Communes", "Communes par surface"))
    for made in (first, second):
        tools.run("create_widget", {"module": made, "kind": "range", "layer": "communes", "field": "surface"})
    assert icon_of(dock, first) == "theme_boundary.svg" and icon_of(dock, second) == "widget_range.svg"


def test_an_icon_the_model_names_is_never_changed_by_the_widgets(dock, rows):  # noqa: F811
    tools = modules_tools.ModuleTools(dock, MagicMock(), turn={})
    made = tools.run("create_module", {"title": "Mon panneau", "icon": "star"})["module"]["id"]
    tools.run("create_widget", {"module": made, "kind": "range", "layer": "Bâtiments", "field": "hauteur"})
    assert icon_of(dock, made) == "star.svg"
    other = tools.run("create_module", {"title": "Autre"})["module"]["id"]
    tools.run("set_module", {"module_id": other, "icon": "map"})
    tools.run("create_widget", {"module": other, "kind": "range", "layer": "Bâtiments", "field": "hauteur"})
    assert icon_of(dock, other) == "map_black.png"


def test_a_panel_of_another_request_keeps_its_icon(dock, rows):  # noqa: F811
    made = run(dock, "create_module", title="Mon panneau")["module"]["id"]
    run(dock, "create_widget", module=made, kind="range", layer="Bâtiments", field="hauteur")  # a new request
    assert icon_of(dock, made) == model.DEFAULT_ICON  # the user's panel, maybe: not changed without being asked


# --- how a widget shows, set by the agent (26/12/2026, « plus de personnalisation ») --------------------------------

def test_a_widget_is_made_with_its_name_hidden_folded_and_taller(dock, rows):  # noqa: F811
    answer = run(dock, "create_widget", module="m1", options={"show_title": False, "folded": True, "height": 120},
                 **RANGE)
    row = dock.saved["modules"][0]["rows"][0]
    assert (row["show_title"], row["collapsed"], row["height"]) == (False, True, 120)
    # The agent reads what is not the usual way, and only what shows: laid out in groups, a widget is a card under
    # its name (review of 26/12/2026: « show_title: false » was said of a name still shown)
    assert {key: answer["widget"].get(key) for key in ("show_title", "folded", "height")} == {
        "show_title": None, "folded": True, "height": 120}
    assert "show_title is kept and shows nothing yet" in answer["note"]
    plain = run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")
    assert {"show_title", "folded", "height", "card"}.isdisjoint(plain["widget"]) and "note" not in plain


def test_what_shows_of_a_look_depends_on_how_the_panel_is_laid_out(dock, rows):  # noqa: F811
    """Laid out in rows a name hides and only figures fold; in groups each widget is a card that folds, under its
    name (``module_tab._style_rows``). What is asked is kept either way, and the model is told what shows nothing."""
    run(dock, "create_widget", module="m1", **RANGE)
    run(dock, "set_module", module_id="m1", layout="rows")
    answer = run(dock, "set_widget", widget_id="m1.w1", options={"show_title": False, "folded": True})
    row = dock.saved["modules"][0]["rows"][0]
    assert (row["show_title"], row["collapsed"]) == (False, True)  # kept
    assert answer["widget"]["show_title"] is False and "folded" not in answer["widget"]
    assert "folded is kept and shows nothing yet" in answer["note"] and "show_title" not in answer["note"]
    back = run(dock, "set_module", module_id="m1", layout="groups")["module"]["rows"][0]
    assert back["folded"] is True and "show_title" not in back  # what shows now


def test_a_card_of_several_widgets_folds_with_its_first_one(dock, rows):  # noqa: F811
    for field, made in (("pop", "m1.w1"), ("area", "m1.w2")):
        run(dock, "create_widget", module="m1", kind="range", layer="communes", field=field)
        _named(dock, made, card="Figures")
    second = run(dock, "set_widget", widget_id="m1.w2", options={"folded": True})
    assert "folds with its first one, m1.w1" in second["note"] and "folded" not in second["widget"]
    first = run(dock, "set_widget", widget_id="m1.w1", options={"folded": True, "show_title": False})
    assert first["widget"]["folded"] is True and first["widget"]["show_title"] is False  # a name hides in a card
    assert "note" not in first


def test_what_shows_is_said_of_where_the_widget_stands_once_moved(dock, rows):  # noqa: F811
    """A card joins neighbours: a widget given a card is a card of its own while it stands apart, where its name hides
    and it folds; moved next to the others of the card in one call, it folds with the first of them, and the note
    says which."""
    _three(dock)
    _named(dock, "m1.w1", card="Figures")
    apart = run(dock, "set_widget", widget_id="m1.w3", options={"card": "Figures", "show_title": False, "folded": True})
    assert "note" not in apart and apart["widget"]["show_title"] is False and apart["widget"]["folded"] is True
    beside = run(dock, "set_widget", widget_id="m1.w3", options={"position": 1, "folded": True})
    assert "folds with its first one, m1.w1" in beside["note"] and "folded" not in beside["widget"]
    lines = _layout(dock, {"module_m1": ["m1.w1", "m1.w2", "m1.w3"]})  # shown otherwise than stored: apart again
    assert run(dock, "set_module", module_id="m1", title="Zones")["module"]["rows"][2]["folded"] is True
    again = run(dock, "set_widget", widget_id="m1.w3", options={"position": 1, "folded": True})
    assert "folds with its first one, m1.w1" in again["note"] and lines["module_m1"] == ["m1.w1", "m1.w3", "m1.w2"]


def test_a_widget_of_a_kind_unknown_here_is_kept_as_it_is(dock, rows):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")
    stored = {"id": "m1.w1", "kind": "from_a_later_version", "layer_id": "L", "answer": 42}
    dock.saved["modules"] = [dict(dock.saved["modules"][0], rows=[stored, dock.saved["modules"][0]["rows"][1]])]
    with pytest.raises(ToolFailure, match="does not know"):
        run(dock, "set_widget", widget_id="m1.w1", options={"folded": True})
    run(dock, "set_widget", widget_id="m1.w1", options={"position": 1})  # its place is not of the widget
    assert dock.saved["modules"][0]["rows"][1] == stored  # no title added, nothing lost


def test_an_option_given_null_is_not_given_and_a_whole_number_may_end_in_zero(dock, rows):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")
    run(dock, "set_widget", widget_id="m1.w1", options={"folded": None, "height": 80.0, "position": 1.0})
    assert order_of(dock) == ["m1.w2", "m1.w1"]
    row = dock.saved["modules"][0]["rows"][1]
    assert row["height"] == 80 and "collapsed" not in row
    with pytest.raises(ToolFailure, match="Give what changes"):
        run(dock, "set_widget", widget_id="m1.w1", options={"position": None, "show_title": None})


@pytest.mark.parametrize("options, key, value", [
    ({"folded": True}, "collapsed", True), ({"show_title": False}, "show_title", False),
    ({"height": 80}, "height", 80), ({"card": "Key figures"}, "card", "Key figures")])
def test_the_look_of_a_widget_alone_changes_it_in_its_place(dock, rows, monkeypatch, options, key, value):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")
    _named(dock, title="Inhabitants")
    project_profile = importlib.import_module(modules_tools.__name__.rsplit(".", 2)[0] + ".modules.project_profile")
    read = MagicMock(return_value="a flaw")
    monkeypatch.setattr(project_profile, "widget_note", read)
    before = model.find_row(dock.saved["modules"], "m1.w1")[1]
    answer = run(dock, "set_widget", widget_id="m1.w1", options=options)
    row = model.find_row(dock.saved["modules"], "m1.w1")[1]
    assert row[key] == value and row["title"] == "Inhabitants"
    # Nothing else of it changed: what it reads, what it chose, its place
    assert {name: item for name, item in row.items() if name != key} == {
        name: item for name, item in before.items() if name != key}
    assert [item["id"] for item in dock.saved["modules"][0]["rows"]] == ["m1.w1", "m1.w2"]
    dock._fm_modules.save_widget.assert_not_called()  # not remade: nothing reread from its layer
    read.assert_not_called()
    assert answer["widget"]["id"] == "m1.w1" and "flaw" not in answer


def test_the_look_of_a_widget_is_taken_back_and_goes_with_a_new_title(dock, rows):  # noqa: F811
    run(dock, "create_widget", module="m1", options={"folded": True, "height": 120, "card": "Figures"}, **RANGE)
    answer = run(dock, "set_widget", widget_id="m1.w1", title="Population",
                 options={"folded": False, "height": 0, "card": "", "show_title": True})
    row = dock.saved["modules"][0]["rows"][0]
    assert {"collapsed", "height", "card"}.isdisjoint(row) and row["show_title"] is True
    assert row["title"] == "Population" and answer["widget"]["title"] == "Population"
    assert {"folded", "height", "card"}.isdisjoint(answer["widget"])


@pytest.mark.parametrize("options, said", [
    ({"folded": "yes"}, "folded is true or false"), ({"show_title": 1}, "show_title is true or false"),
    ({"height": 999}, "height is a whole number"), ({"height": True}, "height is a whole number"),
    ({"height": -1}, "height is a whole number"), ({"card": 3}, "card is a text"),
    # What the widget reads is not changed without the whole of it, as before
    ({"look": "compare"}, "give the widget whole"), ({"folded": True, "look": "compare"}, "give the widget whole")])
def test_a_look_that_cannot_be_is_refused_and_nothing_changes(dock, rows, options, said):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    before = [dict(tab) for tab in dock.saved["modules"]]
    with pytest.raises(ToolFailure, match=said):
        run(dock, "set_widget", widget_id="m1.w1", options=options)
    assert dock.saved["modules"] == before


def test_a_height_is_refused_to_a_widget_that_keeps_the_height_of_what_it_shows(dock, rows):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, minimum=5, maximum=5, low=5, high=5)  # a range of one value, stored so: no histogram to draw
    with pytest.raises(ToolFailure, match="draws larger"):
        run(dock, "set_widget", widget_id="m1.w1", options={"height": 80})
    assert "height" not in dock.saved["modules"][0]["rows"][0]
    run(dock, "set_widget", widget_id="m1.w1", options={"folded": True})  # its fold is of any widget
    assert dock.saved["modules"][0]["rows"][0]["collapsed"] is True


def test_a_widget_remade_takes_the_look_given_with_it(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    _named(dock, show_title=True)
    _layer(monkeypatch)
    calls = _remade(dock)
    answer = run(dock, "set_widget", widget_id="m1.w1",
                 options={"folded": True, "height": 40, "show_title": False}, **RANGE)
    description = calls[0][1]
    # The form takes what it knows of (its name shown or not); the fold and the height are set on the widget remade
    assert description["show_title"] is False and {"folded", "height"}.isdisjoint(description)
    row = dock.saved["modules"][0]["rows"][0]
    assert (row["collapsed"], row["height"], row["show_title"]) == (True, 40, False)
    assert answer["widget"]["folded"] is True and answer["widget"]["height"] == 40


def test_set_module_takes_the_zoom_of_a_panel_and_says_it(dock):  # noqa: F811
    schema = chat_tool("set_module").input_schema
    assert schema["properties"]["zoom"]["type"] == "boolean"
    assert "zoom" not in chat_tool("create_module").input_schema["properties"]  # set once it has a spatial filter
    assert "zoom" not in run(dock, "set_module", module_id="m1", title="Zones")["module"]
    assert run(dock, "set_module", module_id="m1", zoom=True)["module"]["zoom"] is True
    assert dock.saved["modules"][0]["zoom"] is True
    assert "zoom" not in run(dock, "set_module", module_id="m1", zoom=False)["module"]
    assert "zoom" not in dock.saved["modules"][0]


def test_the_map_follows_a_duo_while_either_panel_says_so(dock):  # noqa: F811
    """Review of 26/12/2026: turned off on one half, the map still followed for the other (PanelActions.follows), and
    the answer said it did not. Off, neither says so any more, as their button of the margin leaves them."""
    other = run(dock, "create_module", title="Détail", duo="m1")["module"]["id"]
    assert run(dock, "set_module", module_id=other, zoom=True)["module"]["zoom"] is True
    both = {tab["id"]: tab for tab in run(dock, "set_module", module_id="m1", title="Zones")["modules"]}
    assert both["m1"]["zoom"] is True and "zoom" not in dock.saved["modules"][0]  # said of the duo, kept by one
    answer = run(dock, "set_module", module_id="m1", zoom=False)
    assert not [tab for tab in answer["modules"] if "zoom" in tab]
    assert not [tab for tab in dock.saved["modules"] if "zoom" in tab]


def test_the_zoom_turned_off_with_a_duo_given_is_that_of_the_new_duo(dock):  # noqa: F811
    """Second review of 26/12/2026: the other half was read before the duo was changed, so the panel left lost its
    zoom and the one joined kept it, the answer still saying the map followed."""
    left = run(dock, "create_module", title="Détail", duo="m1")["module"]["id"]
    joined = run(dock, "create_module", title="Carte", place="top")["module"]["id"]
    for name in (left, joined):
        run(dock, "set_module", module_id=name, zoom=True)
    answer = {tab["id"]: tab for tab in run(dock, "set_module", module_id="m1", zoom=False, duo=joined)["modules"]}
    assert "zoom" not in answer["m1"] and "zoom" not in answer[joined] and answer[left]["zoom"] is True
    assert answer["m1"]["duo"] == joined


# --- where a widget stands among those of its panel (26/12/2026) ----------------------------------------------------

def _three(dock):  # noqa: F811 - the fixture
    for field in ("pop", "area", "density"):
        run(dock, "create_widget", module="m1", kind="range", layer="communes", field=field)
    return [row["id"] for row in dock.saved["modules"][0]["rows"]]


def order_of(dock):  # noqa: F811 - the fixture
    return [row["id"] for row in dock.saved["modules"][0]["rows"]]


@pytest.mark.parametrize("widget, position, order", [
    ("m1.w3", 0, ["m1.w3", "m1.w1", "m1.w2"]), ("m1.w1", 2, ["m1.w2", "m1.w3", "m1.w1"]),
    ("m1.w1", 11, ["m1.w2", "m1.w3", "m1.w1"]),  # beyond the last: last
    ("m1.w2", 1, ["m1.w1", "m1.w2", "m1.w3"])])  # where it stands: nothing moves
def test_a_widget_is_moved_among_those_of_its_panel(dock, rows, widget, position, order):  # noqa: F811
    assert _three(dock) == ["m1.w1", "m1.w2", "m1.w3"]
    before = {row["id"]: row for row in dock.saved["modules"][0]["rows"]}
    answer = run(dock, "set_widget", widget_id=widget, options={"position": position})
    assert order_of(dock) == order
    assert [row["id"] for row in answer["module"]["rows"]] == order  # the agent reads the order it made
    assert {row["id"]: row for row in dock.saved["modules"][0]["rows"]} == before  # moved, not changed
    dock._fm_modules.save_widget.assert_not_called()  # not remade
    assert answer["widget"]["id"] == widget


def test_a_widget_is_moved_renamed_and_folded_in_one_call(dock, rows):  # noqa: F811
    _three(dock)
    run(dock, "set_widget", widget_id="m1.w3", title="Density", options={"position": 0, "folded": True})
    first = dock.saved["modules"][0]["rows"][0]
    assert (first["id"], first["title"], first["collapsed"]) == ("m1.w3", "Density", True)
    run(dock, "set_widget", widget_id="m1.w3", title="Per km²", options={"position": 1})  # no look: renamed and moved
    assert order_of(dock) == ["m1.w1", "m1.w3", "m1.w2"]
    assert dock.saved["modules"][0]["rows"][1]["title"] == "Per km²"


def _layout(dock, lines, takes=True, rank=None, kept=True):  # noqa: F811 - the fixture
    """A layout editor that keeps where the widgets are shown: ``lines`` of each panel, as a session left them;
    ``rank``: where the page of the panels window shows the widget moved; ``kept``: the project takes the layout."""
    def place_row(row_id, index):
        line = lines[model.section_key(row_id.split(".")[0])]
        if takes:
            line[:] = [name for name in line if name != row_id]
            line.insert(index, row_id)
        return takes

    def row_lines():
        shown = {host: list(line) for host, line in lines.items()}
        elsewhere = {name for line in shown.values() for name in line}
        for tab in dock.saved["modules"]:  # one just made is shown last in its panel until it is placed
            line = shown.setdefault(model.section_key(tab["id"]), [])
            line.extend(row["id"] for row in tab["rows"] if row["id"] not in elsewhere)
        return shown

    dock._fm_layout_editor.row_lines = row_lines
    dock._fm_layout_editor.place_row = place_row
    dock._fm_layout_editor.can_place = lambda row_id=None: takes and (
        row_id is None or row_id in lines.get(model.section_key(row_id.split(".")[0]), ()))
    dock._fm_layout_editor.page_rank = lambda row_id: rank
    dock._fm_layout_editor.unsaved = lambda: not kept
    return lines


def test_the_agent_moves_a_widget_where_the_dock_shows_it_and_in_the_panel(dock, rows):  # noqa: F811
    """Review of 26/12/2026: the dock shows the widgets as its layout places them, whatever the order of the rows of
    the panel once one was moved in a session; the agent moved rows no one saw move, and read an order no one saw.
    Second review: the pass of a panel follows the order shown, so the agent moves the widget in both, counted among
    those it reads; what the panel is said to apply then changes with the order of its steps."""
    _three(dock)
    lines = _layout(dock, {"module_m1": ["m1.w2", "m1.w3", "m1.w1"]})  # as the user arranged them
    read = run(dock, "set_module", module_id="m1", title="Zones")["module"]["rows"]
    assert [row["id"] for row in read] == ["m1.w2", "m1.w3", "m1.w1"]  # what is shown, not what is stored
    answer = run(dock, "set_widget", widget_id="m1.w1", options={"position": 0})
    assert lines["module_m1"] == ["m1.w1", "m1.w2", "m1.w3"]
    assert [row["id"] for row in answer["module"]["rows"]] == ["m1.w1", "m1.w2", "m1.w3"]
    assert order_of(dock) == ["m1.w1", "m1.w2", "m1.w3"] and "note" not in answer  # before the one that follows it
    run(dock, "set_widget", widget_id="m1.w3", title="Density", options={"position": 0, "folded": True})
    assert lines["module_m1"] == order_of(dock) == ["m1.w3", "m1.w1", "m1.w2"]
    assert dock.saved["modules"][0]["rows"][0]["collapsed"] is True
    made = run(dock, "create_widget", module="m1", kind="range", layer="communes", field="rate", position=1)
    assert lines["module_m1"] == order_of(dock) == ["m1.w3", "m1.w4", "m1.w1", "m1.w2"]
    assert made["widget"]["id"] == "m1.w4" and "note" not in made


def test_a_place_is_counted_among_the_widgets_the_agent_reads(dock, rows):  # noqa: F811
    """Second review of 26/12/2026: a row of FILTERING placed first in the panel by a session, or a widget of the
    panel shown elsewhere, shifted the rank asked: nothing moved, and nothing was said."""
    _three(dock)
    lines = _layout(dock, {"module_m1": ["filtering.buffer", "m1.w1", "m1.w2", "m1.w3"]})
    answer = run(dock, "set_widget", widget_id="m1.w1", options={"position": 1})
    assert lines["module_m1"] == ["filtering.buffer", "m1.w2", "m1.w1", "m1.w3"] and "note" not in answer
    assert [row["id"] for row in answer["module"]["rows"]] == order_of(dock) == ["m1.w2", "m1.w1", "m1.w3"]
    lines = _layout(dock, {"module_m1": ["m1.w1", "m1.w3"], "filtering": ["m1.w2"]})  # m1.w2 shown in FILTERING
    assert "note" not in run(dock, "set_widget", widget_id="m1.w3", options={"position": 0})
    assert lines["module_m1"] == ["m1.w3", "m1.w1"] and order_of(dock) == ["m1.w3", "m1.w2", "m1.w1"]
    elsewhere = run(dock, "set_widget", widget_id="m1.w2", options={"position": 0})  # no place to give it there
    assert "The widget is not moved" in elsewhere["note"] and lines["filtering"] == ["m1.w2"]
    assert order_of(dock) == ["m1.w3", "m1.w2", "m1.w1"]  # nor in the panel


def test_spatial_filters_moved_are_said_to_apply_in_another_order(dock, rows, monkeypatch):  # noqa: F811
    """Second review of 26/12/2026: the pass of a panel runs its spatial filters in the order shown. Moved, they
    give another result at the next Filter: the model is told, and the panel that applies by itself is asked."""
    _three(dock)
    assert "note" not in run(dock, "set_widget", widget_id="m1.w3", options={"position": 0})  # ranges: no order
    monkeypatch.setattr(modules_tools, "settings", lambda tab: [row["id"] for row in tab["rows"]])
    answer = run(dock, "set_widget", widget_id="m1.w3", options={"position": 2})
    assert "apply in the order shown" in answer["note"]
    dock._fm_modules.ask_moved.assert_called()
    assert "note" not in run(dock, "set_widget", widget_id="m1.w3", options={"position": 2})  # there already
    assert "note" not in run(dock, "create_widget", module="m1", position=0, **RANGE)  # one made says what it is


def test_a_widget_the_page_of_the_panels_window_shows_elsewhere_than_asked_is_said_with_its_place(dock, rows):  # noqa: F811
    _three(dock)
    _layout(dock, {"module_m1": ["m1.w1", "m1.w2", "m1.w3"]}, rank=2)
    answer = run(dock, "set_widget", widget_id="m1.w3", options={"position": 0})
    assert "it stands at rank 2 of its panel, not 0" in answer["note"] and order_of(dock)[0] == "m1.w3"
    assert "note" not in run(dock, "set_widget", widget_id="m1.w3", options={"folded": True})  # not moved: not said
    _layout(dock, {"module_m1": ["m1.w1", "m1.w2", "m1.w3"]}, rank=0)
    assert "note" not in run(dock, "set_widget", widget_id="m1.w3", options={"position": 0})  # where it was asked


def test_a_layout_the_project_does_not_take_is_said(dock, rows):  # noqa: F811
    """Left of n° 291: the project refused to write the layout, and the move was answered as done."""
    _three(dock)
    lines = _layout(dock, {"module_m1": ["m1.w1", "m1.w2", "m1.w3"]}, kept=False)
    answer = run(dock, "set_widget", widget_id="m1.w3", options={"position": 0})
    assert "refused to keep the layout" in answer["note"] and lines["module_m1"][0] == "m1.w3"  # shown so all the same
    assert "note" not in run(dock, "set_widget", widget_id="m1.w3", options={"folded": True})  # nothing of the layout


def test_a_widget_the_layout_cannot_move_is_said_and_the_rest_is_done(dock, rows):  # noqa: F811
    _three(dock)
    lines = _layout(dock, {"module_m1": ["m1.w1", "m1.w2", "m1.w3"]}, takes=False)
    answer = run(dock, "set_widget", widget_id="m1.w3", title="Density", options={"position": 0})
    assert "The widget is not moved" in answer["note"] and lines["module_m1"][0] == "m1.w1"
    assert order_of(dock) == ["m1.w1", "m1.w2", "m1.w3"]  # nor in the panel: what is shown and what applies agree
    assert dock.saved["modules"][0]["rows"][2]["title"] == "Density"  # renamed all the same
    made = run(dock, "create_widget", module="m1", kind="range", layer="communes", field="rate", position=0)
    assert "The widget is not moved" in made["note"] and order_of(dock)[-1] == made["widget"]["id"]
    dock._fm_layout_editor.place_row = MagicMock(side_effect=RuntimeError("wrapped C/C++ object deleted"))
    assert "The widget is not moved" in run(dock, "set_widget", widget_id="m1.w3", options={"position": 0})["note"]


@pytest.mark.parametrize("position", [-1, 12, 1.5, "0", True])
def test_a_place_that_is_not_one_of_a_panel_is_refused(dock, rows, position):  # noqa: F811
    _three(dock)
    with pytest.raises(ToolFailure, match="options.position is the place of the widget"):
        run(dock, "set_widget", widget_id="m1.w3", options={"position": position})
    assert order_of(dock) == ["m1.w1", "m1.w2", "m1.w3"]


def test_a_widget_remade_goes_where_it_is_asked(dock, rows, monkeypatch):  # noqa: F811
    _three(dock)
    _layer(monkeypatch)
    calls = _remade(dock)
    run(dock, "set_widget", widget_id="m1.w3", options={"position": 0}, **RANGE)
    assert len(calls) == 1 and "position" not in calls[0][1]  # the form is not told a place: it keeps the widget's
    assert order_of(dock) == ["m1.w3", "m1.w1", "m1.w2"]
    assert dock.saved["modules"][0]["rows"][0]["field"] == "pop"


def test_create_widget_takes_its_place_as_set_widget_does(dock, rows):  # noqa: F811
    _three(dock)
    made = run(dock, "create_widget", module="m1", kind="range", layer="communes", field="rate",
               options={"position": 0})["widget"]["id"]
    assert order_of(dock)[0] == made
    other = run(dock, "create_widget", module="m1", kind="range", layer="communes", field="share", position=1,
                options={"position": 3})["widget"]["id"]
    assert order_of(dock)[1] == other  # its own argument first
    third = run(dock, "create_widget", module="m1", kind="range", layer="communes", field="part", position=None,
                options={"position": 0})["widget"]["id"]
    assert order_of(dock)[0] == third  # a position given null is not given (second review of 26/12/2026)


def test_a_widget_remade_that_no_longer_draws_larger_is_remade_without_the_height(dock, rows, monkeypatch):  # noqa: F811
    run(dock, "create_widget", module="m1", **RANGE)
    _layer(monkeypatch)
    calls = _remade(dock)
    save_widget = dock._fm_modules.save_widget.side_effect

    def one_value(*args, **kwargs):
        row = save_widget(*args, **kwargs)
        _named(dock, minimum=5, maximum=5, low=5, high=5)  # stored with one value: no histogram to draw
        return row

    dock._fm_modules.save_widget.side_effect = one_value
    answer = run(dock, "set_widget", widget_id="m1.w1", options={"height": 80, "folded": True}, **RANGE)
    row = dock.saved["modules"][0]["rows"][0]
    assert len(calls) == 1 and "height" not in row and row["collapsed"] is True  # remade, folded, not taller
    assert "height was left out" in answer["note"]


@pytest.mark.parametrize("name, arguments", [
    ("create_widget", {"module": "m1", "kind": "values", "layer": "communes", "field": "nom"}),
    ("set_widget", {"widget_id": "m1.w1", "kind": "values", "layer": "communes", "field": "nom"})])
def test_a_height_is_refused_to_a_kind_that_never_grows_before_anything_is_made(dock, rows, monkeypatch, name,  # noqa: F811
                                                                              arguments):
    run(dock, "create_widget", module="m1", **RANGE)
    _layer(monkeypatch, field="nom")
    calls = _remade(dock)
    before = [dict(tab) for tab in dock.saved["modules"]]
    with pytest.raises(ToolFailure, match="draws larger"):
        run(dock, name, options={"height": 80}, **arguments)
    assert not calls and dock.saved["modules"] == before


# --- the widget that suits the field (27/12/2026, core/modules/widget_fit.py) -------------------------------------------

@pytest.fixture
def told(monkeypatch):
    """What is said of the field and of the widget just made: ``told(flaw, fit)``, the rows they were asked of kept."""
    project_profile = importlib.import_module(modules_tools.__name__.rsplit(".", 2)[0] + ".modules.project_profile")

    def say(flaw="", fit=""):
        asked = MagicMock(return_value=fit)
        monkeypatch.setattr(project_profile, "widget_note", MagicMock(return_value=flaw))
        monkeypatch.setattr(project_profile, "widget_fit", asked)
        return asked

    return say


def test_a_widget_made_tells_when_another_shows_its_field_better(dock, rows, told):  # noqa: F811
    asked = told(fit="a pie reads up to 6")
    made = run(dock, "create_widget", module="m1", **RANGE)
    assert made["fit"] == "a pie reads up to 6" and "flaw" not in made
    row, _read, beside = asked.call_args[0]
    assert row["field"] == "pop" and row["id"] in [item["id"] for item in beside]
    assert made["widget"]["id"] == "m1.w1", "made as asked"
    told()
    assert "fit" not in run(dock, "create_widget", module="m1", kind="range", layer="communes", field="area")


def test_a_field_worth_no_widget_is_said_alone(dock, rows, told):  # noqa: F811
    asked = told(flaw="has one value for every feature", fit="another widget")
    made = run(dock, "create_widget", module="m1", **RANGE)
    assert made["flaw"] == "has one value for every feature" and "fit" not in made
    asked.assert_not_called()


def test_a_widget_remade_is_told_again_and_one_renamed_is_not(dock, rows, told):  # noqa: F811
    told()
    run(dock, "create_widget", module="m1", **RANGE)
    asked = told(fit="reads as a code")
    assert "fit" not in run(dock, "set_widget", widget_id="m1.w1", title="Inhabitants")
    asked.assert_not_called()
    assert run(dock, "set_widget", widget_id="m1.w1", **dict(RANGE, field="area"))["fit"] == "reads as a code"


def test_the_third_layer_counted_in_a_panel_is_said_once(dock, monkeypatch, told):  # noqa: F811
    """32 of the 81 widgets of a real profile were counts, up to one for each layer of the project."""
    told()
    monkeypatch.setattr(modules_tools.rows, "create_row", lambda modules, module_id, **arguments: dict(
        id=model.new_row_id(next(tab for tab in modules if tab["id"] == module_id)), kind="stat",
        layer_id=arguments["layer"], layer_name=arguments["layer"], field="", aggregate="count", title=arguments["title"]))
    said = [run(dock, "create_widget", module="m1", kind="stat", layer=layer, title=f"Count {layer}").get("fit", "")
            for layer in ("communes", "communes", "roads", "rivers", "trees")]
    assert [bool(words) for words in said] == [False, False, False, True, False]
    assert "counts 3 layers" in said[3] and "remove_widget" in said[3]


@pytest.mark.parametrize("origin, noted", [(1, False), (2, True), (4, True)])
def test_a_chart_of_a_joined_or_virtual_field_says_its_clicks_do_not_filter(dock, monkeypatch, origin, noted):  # noqa: F811
    """A list of such a field filters; the choice of its chart is left a selection (``rows.pick_field_refusal``)."""
    kinds = modules_tools.kinds
    fields = SimpleNamespace(lookupField=lambda name: 0, fieldOrigin=lambda index: origin)
    monkeypatch.setattr(modules_tools.store, "layer_of", lambda row, project=None: SimpleNamespace(
        fields=lambda: fields))

    def create_row(modules, module_id, **arguments):
        tab = next(tab for tab in modules if tab["id"] == module_id)
        return kinds.get(arguments["kind"]).make(dict(
            id=model.new_row_id(tab), kind=arguments["kind"], layer_id="L", layer_name=arguments["layer"],
            field=arguments["field"], title=""), numeric=False)

    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)
    answer = run(dock, "create_widget", module="m1", kind="chart", layer="Roads", field="owner")

    assert ("Filter leaves them out" in answer.get("note", "")) is noted
