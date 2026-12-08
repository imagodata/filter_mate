# -*- coding: utf-8 -*-
"""What the tools of the custom panels take from the agent and answer it (audit of 2026-12-08, A5 to A9).

A model that builds a panel calls create_module, then create_widget several times. It lost turns on a layout its
schema did not list, on the title of a panel given for its id, and had to guess the id of the widget it had just
made. The real tools, loaded as in test_layout_edit_guards; the rows of a layer are stand-ins.
"""
from unittest.mock import MagicMock

import pytest

from core.agent.json_schema import validate
from core.agent.tool_catalog import chat_tools

from .test_layout_edit_guards import ToolFailure, dock, model, modules_tools  # noqa: F401 - dock is a fixture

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
    made = run(dock, "create_module", title="Groups", layout="groups")
    assert dock.saved["modules"][-1]["layout"] == "groups"
    assert made["module"]["layout"] == "groups"
    assert made["modules"][0]["layout"] == "rows"  # the panel that was there, in rows as every panel is at first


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
