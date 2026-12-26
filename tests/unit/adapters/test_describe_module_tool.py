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
    monkeypatch.setattr(store, "layer_of", lambda row, project=None: object())
    return dock


def describe(dock, **arguments):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock()).describe(dict({"module_id": "m1"}, **arguments))


def test_a_panel_is_read_with_the_field_of_each_widget_and_what_is_remarked(project):
    answer = describe(project)
    assert list(answer) == ["module", "remarks"]
    assert [(row["id"], row["kind"], row.get("field", "")) for row in answer["module"]["rows"]] == [
        ("m1.w1", "stat", ""), ("m1.w2", "chart", "usage"), ("m1.w3", "values", "usage"), ("m1.w4", "values", "usage")]
    review = modules_tools.panel_review
    assert answer["remarks"] == [
        review.SAME_FIELD.format(ids="m1.w3, m1.w4", field="usage", layer="Sites"),
        review.ORDER.format(low="m1.w3", low_part="chooses", high="m1.w2", high_part="a chart or a list of features",
                            more=", and 1 more do"),
        review.NO_TITLE.format(ids="m1.w4", fields="usage")]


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


def test_the_widgets_whose_layer_is_gone_are_said_first(project, monkeypatch):
    monkeypatch.setattr(store, "layer_of", lambda row, project=None: None if row["id"] == "m1.w2" else object())
    assert describe(project)["remarks"][0] == modules_tools.panel_review.GONE.format(ids="m1.w2")


def test_a_layer_that_cannot_be_asked_for_is_not_said_gone(project, monkeypatch):
    def broken(row, project=None):
        raise RuntimeError("no project")
    monkeypatch.setattr(store, "layer_of", broken)
    assert not [text for text in describe(project)["remarks"] if "no longer in the project" in text]


def test_the_panel_it_opens_with_is_read_too_and_counts_for_it(project):
    """A duo: what one half counts, the other need not (panel_review.remarks, ``mate``)."""
    above = panel([dict(SITES, id="m1.w1", kind="values", title="Usages", field="usage", values=["a"], chosen=["a"])])
    below = panel([dict(SITES, id="m2.w1", kind="stat", title="Sites", field="", aggregate="count")], id="m2",
                  title="Figures", place="bottom")
    modules = model.with_module(model.with_module([], above), below)
    project.saved["modules"] = modules
    alone = describe(project)
    assert "mate" not in alone and alone["remarks"] == [modules_tools.panel_review.NO_COUNT]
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
