# -*- coding: utf-8 -*-
"""The agent leaves the custom tabs alone while the user edits the layout of the dock (audit of 2026-12-06, E3).

Discard of a session put the tabs back as they were at its start (those the agent made meanwhile were lost), its Undo
took back what the agent changed, and the undo of a turn reloaded the tabs, which closed the session. The real tools
and the real undo of a turn, loaded under a synthetic package; QGIS stays mocked by the root conftest, the dock and
the store of the tabs are stand-ins.
"""
import importlib
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_layout_edit_guards_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".adapters", _ROOT / "adapters"),
                       (".adapters.agent", _ROOT / "adapters" / "agent"),
                       (".adapters.modules", _ROOT / "adapters" / "modules"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubs = [name for name in ("qgis.PyQt.QtXml", "qgis.PyQt.QtNetwork") if name not in sys.modules]
    sys.modules.update({name: MagicMock() for name in stubs})
    try:
        return tuple(importlib.import_module(f"{_PKG}.adapters.{name}") for name in (
            "agent.modules_tools", "agent.turn_effects", "modules.store", "public_api.panel_options"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


modules_tools, turn_effects, store, panel_options = _load()
from fm_layout_edit_guards_test.core.agent.tool_executor import ToolFailure  # noqa: E402
from fm_layout_edit_guards_test.core.modules import model  # noqa: E402

TAB = {"id": "m1", "title": "Zones", "place": "bottom", "icon": model.DEFAULT_ICON, "rows": []}


@pytest.fixture
def dock(monkeypatch):
    """A dock whose layout editor has no session open, and the custom tabs of a project in memory."""
    saved = {"modules": [dict(TAB)]}
    monkeypatch.setattr(store, "read_modules", lambda project=None: [dict(tab) for tab in saved["modules"]])
    monkeypatch.setattr(store, "writable", lambda project=None: True)
    monkeypatch.setattr(store, "write_modules", lambda modules, project=None: saved.update(modules=list(modules)))
    controller = MagicMock()
    controller.save.side_effect = lambda modules: saved.update(modules=list(modules)) or modules
    result = types.SimpleNamespace(_fm_layout_editor=types.SimpleNamespace(editing=False), _fm_modules=controller,
                                   saved=saved)
    monkeypatch.setattr(panel_options, "running_dock", lambda: result)
    return result


@pytest.mark.parametrize("name, arguments", [
    ("create_module", {"title": "Other"}),
    ("set_module", {"module_id": "m1", "title": "Renamed"}),
    ("remove_module", {"module_id": "m1"}),
    ("remove_widget", {"widget_id": "m1.w1"}),
    ("set_widget", {"widget_id": "m1.w1", "title": "Renamed"}),
])
def test_module_tools_are_refused_during_a_layout_session(dock, name, arguments):
    dock._fm_layout_editor.editing = True
    with pytest.raises(ToolFailure, match="rearranging the panels"):
        modules_tools.ModuleTools(dock, MagicMock()).run(name, arguments)
    dock._fm_modules.save.assert_not_called()
    assert dock.saved["modules"] == [TAB]


def test_module_tools_work_again_once_the_session_is_over(dock):
    answer = modules_tools.ModuleTools(dock, MagicMock()).run("create_module", {"title": "Other"})
    assert [tab["title"] for tab in answer["modules"]] == ["Zones", "Other"]
    dock._fm_modules.save.assert_called_once()


@pytest.mark.parametrize("arguments", [{"title": "N", "place": "bottom"}, {"title": "N", "place": "top"},
                                       {"title": "N"}, {"title": "N", "duo_with": "m1"}])
@pytest.mark.parametrize("filtering", [True, False])
def test_a_panel_of_the_agent_takes_no_id_of_a_panel_gone(dock, monkeypatch, arguments, filtering):
    monkeypatch.setattr(store, "_RETIRED", {"m2", "m3"})
    monkeypatch.setattr(modules_tools.ModuleTools, "_has_filtering", lambda self: filtering)
    modules_tools.ModuleTools(dock, MagicMock()).run("create_module", arguments)
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1", "m4"]


def _modules_effect(before, after):
    return ("modules", "", model.dumps(before), model.dumps(after))


def test_undoing_a_turn_leaves_the_tabs_during_a_layout_session(dock, monkeypatch):
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())
    made = dict(TAB, id="m2", title="Made by the agent")
    dock.saved["modules"] = model.parse(model.dumps([TAB, made]))[0]  # as the project keeps them
    dock._fm_layout_editor.editing = True
    done, left = turn_effects.apply_effects([_modules_effect([TAB], [TAB, made])], undo=True)
    assert done == [] and len(left) == 1  # said as left as it is, never reloaded under the session
    dock._fm_modules.reload.assert_not_called()
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1", "m2"]
    dock._fm_layout_editor.editing = False
    done, left = turn_effects.apply_effects([_modules_effect([TAB], [TAB, made])], undo=True)
    assert len(done) == 1 and left == []
    dock._fm_modules.reload.assert_called_once()
    assert [tab["id"] for tab in dock.saved["modules"]] == ["m1"]
