# -*- coding: utf-8 -*-
"""describe_module: a custom panel read as it stands, with what FilterMate remarks of it (26/12/2026).

The agent is sent the custom tabs by their ids, kinds and titles; to say what would make a panel better it reads one
whole: its widgets in the order shown, each with its field and its settings, the panel it opens with, and the remarks
of core/modules/panel_review.py. Nothing is written, so it reads during a layout session too. The real tools, loaded
as in test_layout_edit_guards; the store of the tabs is a stand-in.
"""
import copy
import importlib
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
    monkeypatch.setattr(modules_tools.dashboard_page.pages_store, "read_pages", lambda project=None: {})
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


def test_the_pages_the_project_keeps_are_named_whatever_panel_is_read(project, monkeypatch):
    """Review of 27/12/2026: only a panel of the dashboard page said them, and the user has no list of them."""
    monkeypatch.setattr(modules_tools.dashboard_page.pages_store, "read_pages", lambda project=None: {"Meeting": {}, "Site": {}})
    assert describe(project)["dashboard"] == {"saved": ["Meeting", "Site"]}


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


def test_the_other_layer_of_a_widget_is_looked_at_too(project, monkeypatch):
    """Follow-up of 26/12/2026: a figure counted per a layer that is gone, a list whose related layer does not
    answer. Only the layer of the widget was asked for: the panel was said to read well."""
    rows = [dict(SITES, id="m1.w1", kind="stat", title="Per zone", field="", aggregate="per",
                 per=dict(layer_id="zones_b2", layer_name="Zones")),
            dict(SITES, id="m1.w2", kind="results", title="List", field="nom", key="id", fields=[],
                 related=dict(layer_id="visits_c3", layer_name="Visits")),
            dict(SITES, id="m1.w3", kind="stat", title="Sites", field="", aggregate="count")]
    project.saved["modules"] = model.with_module([], panel(rows))
    asked = []

    def state(row, project=None):
        asked.append(row.get("layer_id"))
        return {"zones_b2": store.GONE, "visits_c3": store.UNREAD}.get(row.get("layer_id"), "")

    monkeypatch.setattr(store, "layer_state", state)
    review = modules_tools.panel_review
    assert describe(project)["remarks"] == [review.OTHER_GONE.format(ids="m1.w1"),
                                            review.OTHER_UNREAD.format(ids="m1.w2")]
    assert asked == ["sites_a1", "zones_b2", "sites_a1", "visits_c3", "sites_a1"]  # a widget without one: not asked


def test_the_widgets_and_what_is_remarked_follow_the_order_shown(project, monkeypatch):
    """The order the panel shows (the layout of the dock keeps it once a widget was moved), not that of the project:
    the agent counts ``options.position`` from it. Follow-up of 26/12/2026: no test held it."""
    rows = [dict(SITES, id="m1.w1", kind="values", title="", field="usage", values=["a"], chosen=["a"]),
            dict(SITES, id="m1.w2", kind="stat", title="Sites", field="", aggregate="count"),
            dict(SITES, id="m1.w3", kind="values", title="", field="nature", values=["a"], chosen=["a"])]
    project.saved["modules"] = model.with_module([], panel(rows))
    review = modules_tools.panel_review
    assert describe(project)["remarks"] == [review.NO_TITLE.format(ids="m1.w1, m1.w3", fields="usage, nature")]
    monkeypatch.setattr(modules_tools, "row_lines",
                        lambda shown_in: {model.section_key("m1"): ["m1.w3", "m1.w2", "m1.w1"]})
    answer = describe(project)
    assert [row["id"] for row in answer["module"]["rows"]] == ["m1.w3", "m1.w2", "m1.w1"]
    assert answer["remarks"] == [review.NO_TITLE.format(ids="m1.w3, m1.w1", fields="nature, usage")]
    assert [row["id"] for row in project.saved["modules"][0]["rows"]] == ["m1.w1", "m1.w2", "m1.w3"]  # not written


def test_a_split_is_promised_only_while_the_project_has_room_for_one_more_panel(project):
    """The panels of the project are told to the remarks (follow-up of 26/12/2026: left out, a project that is full
    was promised a split split_module then refuses)."""
    rows = ([dict(SITES, id=f"m1.w{n}", kind="values", title=f"T{n}", field=f"f{n}", values=["a"], chosen=["a"])
             for n in range(1, 5)]
            + [dict(layer_id="zones_b2", layer_name="Zones", id=f"m1.w{n}", kind="values", title=f"U{n}",
                    field=f"g{n}", values=["a"], chosen=["a"]) for n in range(5, 9)])
    modules = model.with_module([], panel(rows))
    project.saved["modules"] = modules
    review = modules_tools.panel_review
    assert describe(project)["remarks"] == [review.LONG.format(count=8, most=6) + review.LONG_SPLIT]
    for number in range(2, model.MAX_MODULES + 1):
        modules = model.with_module(modules, panel([], id=f"m{number}", title=f"P{number}", place="bottom"))
    assert len(modules) == model.MAX_MODULES
    project.saved["modules"] = modules
    assert describe(project)["remarks"] == [review.LONG.format(count=8, most=6)]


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
    (dict(layer_id="a1", layer_name="Sites"), False, dict(a1="Renamed"), "unread"),  # there by its id alone
    (dict(layer_id="a1", layer_name="Sites"), False, dict(b2="Sites"), "unread"),  # ... by its name alone
    (dict(layer_id="a1", layer_name="Sites"), False, dict(b2="Zones"), "gone"),
    (dict(layer_id="a1", layer_name="Sites"), False, {}, "gone"),
    (dict(layer_id="", layer_name=""), False, {}, ""),  # a widget that names no layer (a kind of a newer version)
    (dict(id="m1.w9", kind="later"), False, {}, ""),
    ("not a row", False, {}, ""),
], ids=["read", "invalid", "two of that name", "by its id alone", "by its name alone", "another layer",
        "empty project", "no layer", "no key", "no row"])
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


def test_a_widget_whose_field_another_shows_better_is_remarked(project, monkeypatch):
    """27/12/2026: what create_widget says of the widget it makes, said of those that are there."""
    project_profile = importlib.import_module(modules_tools.__name__.rsplit(".", 2)[0] + ".modules.project_profile")
    asked, read = [], []

    def fit(row, reading, beside=(), made=True):
        asked.append((row["id"], reading, len(beside), made))
        return "a pie reads up to 6 values" if row["id"] == "m1.w2" else ""

    monkeypatch.setattr(project_profile, "widget_reading", lambda row, project=None: read.append(row["id"]) or "read")
    monkeypatch.setattr(project_profile, "widget_fit", fit)
    assert describe(project)["remarks"][0] == "m1.w2: a pie reads up to 6 values"
    # The count reads no field, and the layer of the three others is read once
    assert asked == [(f"m1.w{rank}", "read", 4, False) for rank in (2, 3, 4)] and read == ["m1.w2"]


def test_the_layers_of_a_panel_are_read_for_a_time_only(monkeypatch):
    project_profile = importlib.import_module(modules_tools.__name__.rsplit(".", 2)[0] + ".modules.project_profile")
    monkeypatch.setattr(project_profile, "widget_reading", lambda row, project=None: None)
    monkeypatch.setattr(project_profile, "widget_fit", lambda row, read, beside=(), made=True: "said")
    ticks = iter([0.0, 0.0, 1.0, 9.0])  # the start, then before each widget: the third one is past the budget
    rows = [dict(id=name, kind="values", field="usage", layer_id=name) for name in "abc"]
    assert project_profile.widget_misfits(rows, clock=lambda: next(ticks)) == {"a": "said", "b": "said"}
