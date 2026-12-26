# -*- coding: utf-8 -*-
"""describe_module: a custom panel read as it stands, with what FilterMate remarks of it (26/12/2026).

The agent is sent the custom tabs by their ids, kinds and titles; to say what would make a panel better it reads one
whole: its widgets in the order shown, each with its field and its settings, the panel it opens with, and the remarks
of core/modules/panel_review.py. Nothing is written, so it reads during a layout session too. The real tools, loaded
as in test_layout_edit_guards; the store of the tabs is a stand-in.
"""
import copy
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import ToolFailure, dock, model, modules_tools, store  # noqa: F401 - dock

pytestmark = pytest.mark.unit

SITES = dict(layer_id="sites_a1", layer_name="Sites")
ROWS = [
    dict(SITES, id="m1.w1", kind="stat", title="Sites", field="", aggregate="count"),
    dict(SITES, id="m1.w2", kind="chart", title="By usage", field="usage", mode="categories"),
    dict(SITES, id="m1.w3", kind="values", title="Usages", field="usage", values=["a", "b"], chosen=["a"]),
    dict(SITES, id="m1.w4", kind="values", title="", field="usage", values=["a", "b"], chosen=["a", "b"]),
]


def panel(rows=ROWS, **extra):
    return dict({"id": "m1", "title": "Sites", "place": "top", "icon": "layers.png", "layout": "groups",
                 "auto": True, "rows": copy.deepcopy(rows)}, **extra)


@pytest.fixture
def project(dock, monkeypatch):  # noqa: F811 - the fixture
    dock.saved["modules"] = model.with_module([], panel())
    monkeypatch.setattr(store, "layer_state", lambda row, project=None: "")
    return dock


def describe(dock, **arguments):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock()).describe(dict({"module_id": "m1"}, **arguments))


def test_a_panel_is_read_with_the_field_of_each_widget_and_what_is_remarked(project):
    answer = describe(project)
    assert list(answer) == ["module", "remarks"]
    assert [(row["id"], row["kind"], row.get("field", "")) for row in answer["module"]["rows"]] == [
        ("m1.w1", "stat", ""), ("m1.w2", "chart", "usage"), ("m1.w3", "values", "usage"), ("m1.w4", "values", "usage")]
    # The count first, the chart, the lists: the order skills/modules gives is no remark (review of 26/12/2026)
    assert answer["remarks"] == [modules_tools.panel_review.NO_TITLE.format(ids="m1.w4", fields="usage")]


def test_it_is_named_by_its_title_too_and_an_unknown_one_is_refused(project):
    assert describe(project, module_id="sites")["module"]["id"] == "m1"
    with pytest.raises(ToolFailure, match="No custom panel 'Zones'"):
        describe(project, module_id="Zones")


def test_nothing_is_written_and_it_reads_during_a_layout_session(project):
    before = copy.deepcopy(project.saved["modules"])
    project._fm_layout_editor.editing = True
    assert describe(project)["module"]["id"] == "m1"
    assert project.saved["modules"] == before
    project._fm_modules.save.assert_not_called()


def test_a_project_of_a_newer_format_is_said_so_not_a_project_without_a_panel(project, monkeypatch):
    """Review of 26/12/2026: its panels are not read (model.parse), and « make one with create_module » would have
    had the model make a panel the project cannot keep. Told as the tools that write tell it."""
    project.saved["modules"] = []
    with pytest.raises(ToolFailure, match="no custom panel yet"):
        describe(project)
    monkeypatch.setattr(store, "writable", lambda project=None: False)
    with pytest.raises(ToolFailure) as refused:
        describe(project)
    assert str(refused.value) == modules_tools.NEWER_FORMAT


def test_a_layer_gone_and_one_that_does_not_answer_are_told_apart_and_come_first(project, monkeypatch):
    states = {"m1.w2": store.GONE, "m1.w3": store.UNREAD}
    monkeypatch.setattr(store, "layer_state", lambda row, project=None: states.get(row.get("id"), ""))
    review = modules_tools.panel_review
    assert describe(project)["remarks"][:2] == [review.GONE.format(ids="m1.w2"), review.UNREAD.format(ids="m1.w3")]


def test_a_layer_that_cannot_be_asked_for_is_not_said_gone(project, monkeypatch):
    def broken(row, project=None):
        raise RuntimeError("no project")
    monkeypatch.setattr(store, "layer_state", broken)
    assert not [text for text in describe(project)["remarks"] if "project" in text]


def test_the_layers_to_filter_of_a_spatial_filter_that_are_gone_are_counted(project, monkeypatch):
    spatial = modules_tools.kinds.get("spatial").make(
        dict(SITES, id="m1.w1", kind="spatial", title="Zones", field=""), key="id",
        targets=[dict(layer_id=name, layer_name=name) for name in ("roads", "shops")])
    project.saved["modules"] = model.with_module([], panel([spatial]))
    gone = {"shops"}
    monkeypatch.setattr(store, "layer_state", lambda row, project=None: store.GONE if row.get("layer_id") in gone else "")
    review = modules_tools.panel_review
    assert describe(project)["remarks"] == [review.TARGETS_LESS.format(id="m1.w1", lost=1, count=2)]
    gone.add("roads")
    assert describe(project)["remarks"] == [review.TARGETS_GONE.format(id="m1.w1", count=2)]
    # Review of the correction: a PostGIS that is down, both layers to filter there and not read, was no remark
    monkeypatch.setattr(store, "layer_state",
                        lambda row, project=None: store.UNREAD if row.get("layer_id") in gone else "")
    assert describe(project)["remarks"] == [review.TARGETS_UNREAD.format(id="m1.w1", lost=2, count=2)]


class _Project:
    """The layers a project holds, by id and by name."""

    def __init__(self, **layers):
        self.layers = layers  # id -> name

    def mapLayer(self, layer_id):  # noqa: N802 - the name QGIS gives it
        return object() if layer_id in self.layers else None

    def mapLayersByName(self, name):  # noqa: N802
        return [object() for held in self.layers.values() if held == name]


@pytest.mark.parametrize("row, read, layers, state", [
    (dict(layer_id="a1", layer_name="Sites"), True, dict(a1="Sites"), ""),
    (dict(layer_id="a1", layer_name="Sites"), False, dict(a1="Sites"), "unread"),  # there by its id, not read: invalid
    (dict(layer_id="a1", layer_name="Sites"), False, dict(b2="Sites", c3="Sites"), "unread"),  # a name two layers bear
    (dict(layer_id="a1", layer_name="Sites"), False, dict(b2="Zones"), "gone"),
    (dict(layer_id="a1", layer_name="Sites"), False, {}, "gone"),
    (dict(layer_id="", layer_name=""), False, {}, ""),  # a widget that names no layer (a kind of a newer version)
    (dict(id="m1.w9", kind="later"), False, {}, ""),
    ("not a row", False, {}, ""),
], ids=["read", "invalid", "two of that name", "another layer", "empty project", "no layer", "no key", "no row"])
def test_the_state_of_a_layer_tells_gone_from_there_and_not_read(monkeypatch, row, read, layers, state):
    """Review of 26/12/2026: a PostGIS that is down was told as a layer taken out of the project (``layer_of`` is None
    for both), and the user was told to put back a layer that was there."""
    monkeypatch.setattr(store, "layer_of", lambda row, project=None: object() if read else None)
    assert store.layer_state(row, _Project(**layers)) == state
    assert (store.GONE, store.UNREAD) == ("gone", "unread")


def test_the_panel_it_opens_with_is_read_too(project):
    above = panel([dict(SITES, id="m1.w1", kind="values", title="Usages", field="usage", values=["a"], chosen=["a"])])
    below = panel([dict(SITES, id="m2.w1", kind="stat", title="Sites", field="", aggregate="count")], id="m2",
                  title="Figures", place="bottom")
    modules = model.with_module(model.with_module([], above), below)
    project.saved["modules"] = modules
    alone = describe(project)
    assert "mate" not in alone and alone["remarks"] == []  # the band of the panel counts: a list alone is no remark
    project.saved["modules"] = model.with_duo(modules, "m1", "m2")
    answer = describe(project)
    assert list(answer) == ["module", "mate", "remarks"]
    assert answer["mate"]["id"] == "m2" and answer["mate"]["rows"][0]["id"] == "m2.w1" and answer["remarks"] == []


def test_the_values_of_the_user_are_left_out_when_they_are_not_shared(project):
    """As the other tools of the panels: what is chosen is counted, not named (« Send the values » of the options)."""
    project.saved["modules"] = model.with_module([], panel([dict(
        SITES, id="m1.w1", kind="pick", title="A site", field="nom", key="id", chosen=["s12"], name="Usine Dupont")]))
    tools = modules_tools.ModuleTools(project, MagicMock())
    assert tools.describe({"module_id": "m1"})["module"]["rows"][0]["chosen"] == "Usine Dupont"
    told = tools.describe({"module_id": "m1"}, share_values=False)
    assert told["module"]["rows"][0]["chosen"] == 1 and "Dupont" not in str(told)
