# -*- coding: utf-8 -*-
"""The agent is told of the twin of a panel it made or renamed, a panel of its title in its stack: FilterMate offers
the user to merge them, the answer says it (core/modules/twins.py, asked on 18/12/2026). The real tools, loaded as in
test_layout_edit_guards."""
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import dock, modules_tools  # noqa: F401 - dock is a fixture
from .test_layout_edit_guards import store

pytestmark = pytest.mark.unit


def run(dock, name, **arguments):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock()).run(name, arguments)


@pytest.fixture
def apart(monkeypatch):
    """The pairs the user kept apart in the project."""
    kept = set()
    monkeypatch.setattr(modules_tools.twins_store, "read_apart", lambda project=None: frozenset(kept))
    return kept


def test_a_panel_made_beside_one_of_its_title_is_said_with_the_offer(dock, apart):  # noqa: F811
    made = run(dock, "create_module", title=" zones ", place="bottom")  # m1 « Zones » is in the lower stack
    assert made["module"]["id"] == "m2" and "lower stack" in made["twins"] and "Zones (m1)" in made["twins"]
    assert "do not merge them yourself" in made["twins"]
    assert "twins" not in run(dock, "create_module", title="Zones", place="top")  # the other stack: no twin
    moved = run(dock, "set_module", module_id="m3", place="bottom")
    assert "Zones (m1)" in moved["twins"] and "(m2)" in moved["twins"]
    assert "twins" not in run(dock, "set_module", module_id="m3", auto=True)  # neither its title nor its place


def test_a_pair_kept_apart_is_not_said_again(dock, apart):  # noqa: F811
    apart.add("m1|m2")
    assert "twins" not in run(dock, "create_module", title="Zones", place="bottom")


def test_a_project_that_cannot_be_read_takes_nothing_from_the_tool(dock, monkeypatch):  # noqa: F811
    monkeypatch.setattr(modules_tools.twins_store, "read_apart", MagicMock(side_effect=RuntimeError("gone")))
    made = run(dock, "create_module", title="Zones", place="bottom")
    assert made["module"]["id"] == "m2" and "twins" not in made


def test_nothing_is_said_when_no_note_would_show_it(dock, apart, monkeypatch):  # noqa: F811
    """A layout edited hides the notes, a project of a newer format has none: the tool is refused before."""
    dock._fm_layout_editor.editing = True
    with pytest.raises(modules_tools.ToolFailure):
        run(dock, "create_module", title="Zones")
    dock._fm_layout_editor.editing = False
    monkeypatch.setattr(store, "writable", lambda project=None: False)
    with pytest.raises(modules_tools.ToolFailure):
        run(dock, "create_module", title="Zones")
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1"]
