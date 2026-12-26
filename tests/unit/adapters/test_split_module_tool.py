# -*- coding: utf-8 -*-
"""split_module: a panel of many widgets made several panels by the agent (2026-12-14).

The tool makes the split FilterMate proposes (core/modules/split.py), or the parts the model describes, all or
nothing, saved as the other tools of the custom panels save (``ModuleTools._save``); the panels it adds have applied
nothing yet, and the undo of the turn takes the split back. The real tools and the real undo of a turn, loaded as in
test_layout_edit_guards; the store of the tabs is a stand-in.
"""
import copy
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import ToolFailure, dock, model, modules_tools, turn_effects  # noqa: F401 - dock

pytestmark = pytest.mark.unit

COMMUNES = dict(layer_id="communes_a1", layer_name="communes")
ROUTES = dict(layer_id="routes_c3", layer_name="routes")
EXPLORE = [
    dict(COMMUNES, id="m1.w1", kind="values", title="Department", field="dept", values=["31", "32"], chosen=["31"]),
    dict(COMMUNES, id="m1.w2", kind="range", title="Population", field="population", minimum=120.0,
         maximum=498003.0, low=120.0, high=498003.0, integer=True),
    dict(COMMUNES, id="m1.w3", kind="stat", title="Communes", field="", aggregate="count"),
    dict(COMMUNES, id="m1.w4", kind="stat", title="Inhabitants", field="population", aggregate="sum"),
    dict(COMMUNES, id="m1.w5", kind="chart", title="By department", field="dept", mode="categories"),
    dict(ROUTES, id="m1.w6", kind="values", title="Road type", field="nature", values=["Chemin", "Nationale"],
         chosen=["Chemin", "Nationale"]),
    dict(ROUTES, id="m1.w7", kind="range", title="Width", field="largeur", minimum=1.5, maximum=32.0, low=1.5,
         high=32.0, integer=False),
    dict(ROUTES, id="m1.w8", kind="chart", title="Roads by type", field="nature", mode="categories"),
]
# One layer: what chooses stays, what shows goes beside (split.ROLES), titled "Explore · figures".
ONE_LAYER = EXPLORE[:5] + [
    dict(COMMUNES, id="m1.w6", kind="values", title="Code", field="insee", values=["31555"], chosen=["31555"]),
    dict(COMMUNES, id="m1.w7", kind="stat", title="Mean", field="population", aggregate="mean"),
    dict(COMMUNES, id="m1.w8", kind="chart", title="By code", field="insee", mode="categories"),
]


def panel(rows=EXPLORE, **extra):
    return dict({"id": "m1", "title": "Explore", "place": "top", "icon": "layers.png", "layout": "groups",
                 "auto": True, "rows": copy.deepcopy(rows)}, **extra)


@pytest.fixture
def project(dock):  # noqa: F811 - the fixture
    dock.saved["modules"] = model.with_module([], panel())
    return dock


def split(dock, words=str, **arguments):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock(), words=words).run("split_module", dict(
        {"module_id": "m1"}, **arguments))


def ids(module):
    return [row["id"] for row in module["rows"]]


# --- the split FilterMate proposes ----------------------------------------------------------------------------------

def test_the_panels_of_a_split_take_no_id_of_a_panel_gone(project, monkeypatch):
    monkeypatch.setattr(modules_tools.store, "_RETIRED", {"m2"})
    assert split(project)["created"] == ["m3"]


def test_a_panel_of_many_widgets_is_split_as_filtermate_proposes(project):
    answer = split(project)
    source, made = project.saved["modules"]
    assert (answer["created"], answer["how"]) == (["m2"], "layers")
    assert answer["module"]["id"] == "m1" and [tab["id"] for tab in answer["modules"]] == ["m1", "m2"]
    assert ids(source) == ["m1.w1", "m1.w2", "m1.w3", "m1.w4", "m1.w5"]
    assert made["title"] == "routes" and ids(made) == ["m2.w1", "m2.w2", "m2.w3"]
    assert [row["field"] for row in made["rows"]] == ["nature", "largeur", "nature"]
    assert made["rows"][0]["chosen"] == ["Chemin", "Nationale"]  # a widget keeps its choices where it goes
    # right after its source, with its place, its layout and the way it applies; the icon of its first widget, for the
    # two tabs not to show the same one (icon_choice)
    assert {key: made[key] for key in ("place", "icon", "layout", "auto")} == {
        "place": "top", "icon": "theme_road.svg", "layout": "groups", "auto": True}
    # what it applies is nothing yet, as a panel made in the dock
    assert made["applied_settings"] == modules_tools.settings(dict(made, rows=[]))
    project._fm_modules.save.assert_called_once()


def test_the_panel_split_then_those_it_made_are_asked_their_passes(project):
    """Follow-up of lot 6 (#162): as a split in the dock (ModulesController.split), the panels that apply by themselves
    take back what went away, then write it where it went; the agent's split asked nothing, and the condition of the
    widgets it moved stayed on the layers of the panel split."""
    before = copy.deepcopy(project.saved["modules"])
    answer = split(project)
    ask = project._fm_modules.ask_moved
    ask.assert_called_once()
    assert ask.call_args.args[0] == before and ask.call_args.args[1:] == ("m1", *answer["created"])
    assert ask.call_args.kwargs == {"hold": True}  # at the end of the turn, whose Undo takes them back (24/12/2026)


def test_a_split_refused_asks_no_pass(project):
    with pytest.raises(ToolFailure):
        split(project, parts=[["m1.w9"]])
    project._fm_modules.ask_moved.assert_not_called()


def test_a_panel_is_named_by_its_title_too(project):
    assert split(project, module_id="explore")["created"] == ["m2"]


def test_the_titles_a_split_gives_are_in_the_words_of_the_user(dock):  # noqa: F811 - the fixture
    dock.saved["modules"] = model.with_module([], panel(ONE_LAYER))
    answer = split(dock, words={"{} · figures": "{} · chiffres"}.get)
    assert answer["how"] == "roles"
    assert [tab["title"] for tab in dock.saved["modules"]] == ["Explore", "Explore · chiffres"]


def test_without_words_the_titles_are_english(dock):  # noqa: F811 - the fixture
    dock.saved["modules"] = model.with_module([], panel(ONE_LAYER))
    split(dock)
    assert dock.saved["modules"][1]["title"] == "Explore · figures"


# --- the parts the model describes ----------------------------------------------------------------------------------

def test_the_parts_the_model_describes_become_the_new_panels(project):
    answer = split(project, parts=[{"title": "Charts", "widgets": ["m1.w5", "m1.w8"]},
                                   {"title": "Counts", "widgets": ["m1.w3", "m1.w4"]}])
    assert (answer["created"], answer["how"]) == (["m2", "m3"], "chosen")
    source, charts, counts = project.saved["modules"]
    assert ids(source) == ["m1.w1", "m1.w2", "m1.w6", "m1.w7"]
    assert (charts["title"], [row["title"] for row in charts["rows"]]) == ("Charts", ["By department", "Roads by type"])
    assert (counts["title"], [row["title"] for row in counts["rows"]]) == ("Counts", ["Communes", "Inhabitants"])


def test_a_short_panel_is_split_with_the_parts_given(dock):  # noqa: F811 - the fixture
    dock.saved["modules"] = model.with_module([], panel(EXPLORE[:4]))
    split(dock, parts=[{"title": "Numbers", "widgets": ["m1.w3", "m1.w4"]}])
    assert [ids(tab) for tab in dock.saved["modules"]] == [["m1.w1", "m1.w2"], ["m2.w1", "m2.w2"]]


# --- refused: nothing changes ---------------------------------------------------------------------------------------

def _unchanged(dock, before):  # noqa: F811 - the fixture
    dock._fm_modules.save.assert_not_called()
    assert dock.saved["modules"] == before


def test_a_panel_a_dock_shows_whole_is_not_split_unless_parts_say_how(dock):  # noqa: F811 - the fixture
    dock.saved["modules"] = model.with_module([], panel(EXPLORE[:4]))
    before = copy.deepcopy(dock.saved["modules"])
    with pytest.raises(ToolFailure) as refused:
        split(dock)
    said = str(refused.value)
    assert "holds 4 widgets" in said and "about 6" in said and "parts" in said and "Nothing was changed" in said
    _unchanged(dock, before)


def test_a_long_panel_whose_filters_a_spatial_filter_chains_is_not_cut(dock):  # noqa: F811 - the fixture
    """One pass chains them: FilterMate proposes no split, and the refusal says what can still move (2026-12-14)."""
    from core.modules.spatial import make_spatial
    zones = make_spatial(dict(id="m1.w1", kind="spatial", layer_id="zones_z9", layer_name="zones", title="Zones",
                              field=""), key="id", targets=[dict(COMMUNES)])
    fields = [dict(COMMUNES, id=f"m1.w{number}", kind="values", title=f"F{number}", field=f"f{number}",
                   values=["a", "b"], chosen=["a"]) for number in range(2, 8)]
    dock.saved["modules"] = model.with_module([], panel([zones] + fields))
    before = copy.deepcopy(dock.saved["modules"])
    with pytest.raises(ToolFailure) as refused:
        split(dock)
    said = str(refused.value)
    assert "holds 7 widgets" in said and "one pass" in said and "parts" in said and "Nothing was changed" in said
    _unchanged(dock, before)


@pytest.mark.parametrize("parts, said", [
    ([{"title": "Charts", "widgets": ["m1.w9"]}], "No widget 'm1.w9'"),
    ([{"title": "Charts", "widgets": ["w5"]}], "No widget 'w5'"),
    ([{"title": "Charts", "widgets": ["m1.w5"]}, {"title": "Again", "widgets": ["m1.w5"]}], "named twice"),
    ([{"title": "All", "widgets": [row["id"] for row in EXPLORE]}], "at least one widget"),
    ([{"title": " ", "widgets": ["m1.w5"]}], "needs a title"),
])
def test_parts_that_cannot_be_had_are_refused(project, parts, said):
    before = copy.deepcopy(project.saved["modules"])
    with pytest.raises(ToolFailure, match=said):
        split(project, parts=parts)
    _unchanged(project, before)


@pytest.mark.parametrize("parts", [None, [{"title": "Charts", "widgets": ["m1.w5", "m1.w8"]}]])
def test_a_full_project_takes_no_panel_more(dock, parts):  # noqa: F811 - the fixture
    modules = model.with_module([], panel())
    for number in range(2, model.MAX_MODULES + 1):
        modules = model.with_module(modules, {"id": f"m{number}", "title": f"Panel {number}", "rows": []})
    dock.saved["modules"] = modules
    before = copy.deepcopy(modules)
    with pytest.raises(ToolFailure, match=f"at most {model.MAX_MODULES} panels"):
        split(dock, **({} if parts is None else {"parts": parts}))
    _unchanged(dock, before)


def test_a_layout_session_open_refuses_the_split(project):
    project._fm_layout_editor.editing = True
    before = copy.deepcopy(project.saved["modules"])
    with pytest.raises(ToolFailure, match="rearranging the panels"):
        split(project)
    _unchanged(project, before)


def test_an_unknown_panel_is_refused(project):
    with pytest.raises(ToolFailure, match="No custom panel 'm7'"):
        split(project, module_id="m7")


# --- undone with the turn -------------------------------------------------------------------------------------------

def _effect(before, after):
    return ("modules", "", model.dumps(before), model.dumps(after))


def test_the_undo_of_the_turn_takes_the_split_back(project, monkeypatch):
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())
    assert "split_module" in turn_effects.MODULE_TOOLS  # the panels are read before its first call in a turn
    before = copy.deepcopy(project.saved["modules"])
    split(project)
    after = copy.deepcopy(project.saved["modules"])
    effects = [_effect(before, after)]
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert len(done) == 1 and left == []
    assert project.saved["modules"] == before
    done, left = turn_effects.apply_effects(effects, undo=False)
    assert len(done) == 1 and left == [] and project.saved["modules"] == after


def test_a_panel_the_user_changed_since_keeps_the_panels_of_the_split(project, monkeypatch):
    """Undone, the panel the split added would leave with the widgets it took, while the source the user changed since
    stays as it is: they would be lost. Both stay, and are named."""
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())
    before = copy.deepcopy(project.saved["modules"])
    split(project)
    after = copy.deepcopy(project.saved["modules"])
    project.saved["modules"] = model.changed_module(project.saved["modules"], "m1", title="Communes")
    changed = copy.deepcopy(project.saved["modules"])
    done, left = turn_effects.apply_effects([_effect(before, after)], undo=True)
    assert left == ["Communes", "routes"]
    assert project.saved["modules"] == changed


def test_a_panel_the_turn_made_still_goes_when_nothing_is_the_users(project, monkeypatch):
    """The rule of the split does not keep the panels of a turn whose panels the user left alone."""
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())
    before = copy.deepcopy(project.saved["modules"])
    made = modules_tools.ModuleTools(project, MagicMock()).run("create_module", {"title": "Other"})["module"]
    assert made["id"] == "m2"
    after = copy.deepcopy(project.saved["modules"])
    done, left = turn_effects.apply_effects([_effect(before, after)], undo=True)
    assert left == [] and project.saved["modules"] == before
