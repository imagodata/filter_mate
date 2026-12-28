"""A dock put in order is a preference of the person, kept in the profile: the sections apart, the order of the tabs and
the tools of the rail. A project that has no layout of its own is neither written nor marked modified by it, and one
that has a layout keeps what is chosen in it."""
import pytest

from .test_layout_session_persist_qt import _dirty_project
from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    host, layout_editor, real_qt,
)
from .test_panels_across_projects_qt import (  # noqa: F401 - apart, plugin and profile are fixtures
    APART, BOTTOM, ENTRY, M1, _dragged, _groups, _kept, _open, apart, plugin, profile,
)

pytestmark = pytest.mark.unit
HIDDEN = "APP.DOCKWIDGET.EXPLORING_TOOLS.vector_hidden"


class _Configuration:
    """``ConfigModelManager.apply_settings``: the value set in the configuration of the dock."""

    def __init__(self, dock):
        self.dock = dock

    def apply_settings(self, values):
        for path, value in values.items():
            node = self.dock.CONFIG_DATA
            *parents, leaf = path.split(".")
            for name in parents:
                node = node.setdefault(name, {})
            node[leaf] = {"value": value}


def _hidden(dock):
    return dock.CONFIG_DATA["APP"]["DOCKWIDGET"]["EXPLORING_TOOLS"]["vector_hidden"]["value"]


@pytest.fixture
def chosen(plugin):  # noqa: F811 - the fixture
    editor, panels, dock, entries = plugin
    dock.CONFIG_DATA = {"APP": {"DOCKWIDGET": {"EXPLORING_TOOLS": {"vector_hidden": {"value": "reset"}}}}}
    dock._config_model_manager = _Configuration(dock)
    state = _dirty_project(editor.project)
    return editor, panels, dock, entries, state


def _untouched(entries, state):
    return ENTRY not in entries and not state["dirty"]


def test_a_tool_ticked_in_a_project_without_a_layout_is_for_every_such_project(chosen):
    editor, _panels, dock, entries, state = chosen
    _open(editor, entries)
    state["dirty"] = False
    assert editor.choose_exploring_tool("vector", "identify", False)
    assert _hidden(dock) == "identify, reset" and _untouched(entries, state)
    _open(editor, entries)
    assert "identify" in editor.exploring_layout_hidden("vector")
    assert editor.choose_exploring_tool("vector", "identify", True) and _hidden(dock) == "reset"


def test_a_tool_ticked_in_a_project_with_a_layout_stays_in_it_too(chosen):
    editor, _panels, dock, entries, state = chosen
    _open(editor, entries, panels=[])
    state["dirty"] = False
    assert editor.choose_exploring_tool("vector", "identify", False)
    assert _hidden(dock) == "identify, reset" and state["dirty"]
    assert "identify" in _kept(entries)["exploring"]["vector"]["hidden"]
    # What the project chose wins over what is chosen elsewhere afterwards
    dock._config_model_manager.apply_settings({HIDDEN: "zoom"})
    assert "identify" in editor.exploring_layout_hidden("vector")
    assert "zoom" not in editor.exploring_layout_hidden("vector")


def test_a_tool_the_configuration_cannot_say_is_of_the_project_alone(chosen):
    editor, _panels, dock, entries, state = chosen
    _open(editor, entries)
    state["dirty"] = False
    assert editor.choose_exploring_tool("vector", "more", False)
    assert _hidden(dock) == "reset" and "more" in _kept(entries)["exploring"]["vector"]["hidden"] and state["dirty"]


@pytest.mark.parametrize("way", ("undo", "abandon"))
def test_a_tool_ticked_during_a_session_is_taken_back_in_the_configuration_too(chosen, way):
    editor, _panels, dock, entries, _state = chosen
    _open(editor, entries)
    assert editor.begin_panel("exploring")
    assert editor.choose_exploring_tool("vector", "identify", False) and _hidden(dock) == "identify, reset"
    getattr(editor, way)()
    assert _hidden(dock) == "reset" and "identify" not in editor.exploring_layout_hidden("vector")
    if way == "undo":
        editor.redo()
        assert _hidden(dock) == "identify, reset" and "identify" in editor.exploring_layout_hidden("vector")


def test_a_section_taken_out_of_a_project_without_a_layout_writes_nothing_in_it(chosen, profile):  # noqa: F811
    editor, panels, _dock, entries, state = chosen
    _open(editor, entries)
    state["dirty"] = False
    assert panels.detach("filtering")
    assert profile[APART] == "filtering" and _untouched(entries, state)
    _open(editor, entries)
    assert panels.groups() == _groups("filtering") and _untouched(entries, state)
    state["dirty"] = False
    panels.attach_all()
    assert panels.groups() == () and profile[APART] == "" and _untouched(entries, state)


def test_a_tab_dragged_in_a_project_without_a_layout_writes_nothing_in_it(chosen, profile):  # noqa: F811
    editor, _panels, dock, entries, state = chosen
    _open(editor, entries)
    state["dirty"] = False
    _dragged(dock, ["exporting", "filtering"])
    assert profile[BOTTOM] == "exporting,filtering,configuration" and _untouched(entries, state)


def test_a_custom_panel_taken_out_is_of_its_project_and_written(chosen):
    editor, panels, _dock, entries, state = chosen
    _open(editor, entries, custom=True)
    state["dirty"] = False
    assert panels.detach(M1)
    assert state["dirty"] and [M1] in _kept(entries)["panels"]


def test_a_section_moved_in_a_session_of_every_panel_is_written(chosen):
    editor, panels, _dock, entries, state = chosen
    _open(editor, entries)
    state["dirty"] = False
    assert editor.begin()
    editor.section_drag_started()
    assert panels.detach("filtering")
    editor.section_drag_finished()
    assert state["dirty"] and ["filtering"] in _kept(entries)["panels"]
    editor.finish()


def test_what_was_tidied_is_written_with_the_layout_the_project_is_given_later(chosen):
    editor, panels, _dock, entries, _state = chosen
    _open(editor, entries)
    assert panels.detach("filtering")
    assert editor.change_exploring_tools("vector", ["identify"])
    assert _kept(entries)["panels"] == [["filtering"]]
