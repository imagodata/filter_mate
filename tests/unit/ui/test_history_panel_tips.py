# -*- coding: utf-8 -*-
"""H14 (audit of 2026-12-08): the history panel named a step of a custom panel "vector filters of the dock"."""
import ast
import pathlib

import pytest

from core.domain.history_timeline import KIND_AGENT, KIND_COVERAGE, KIND_STEP, KIND_VECTOR, TimelineItem

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]


def _history_name(kind, source=""):
    return {KIND_VECTOR: source or "vector filters of the dock", KIND_COVERAGE: "raster / point cloud filters of "
            + source, KIND_AGENT: "turns of the agent"}.get(kind, "")


def _tip():
    tree = ast.parse((_ROOT / "ui/controllers/history_controller.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "HistoryPanel")
    method = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "_tip")
    method.decorator_list = []
    namespace = {"_tr": lambda text: text, "_clock": lambda seconds: "", "history_name": _history_name,
                 "KIND_AGENT": KIND_AGENT, "KIND_COVERAGE": KIND_COVERAGE, "KIND_STEP": KIND_STEP,
                 "KIND_VECTOR": KIND_VECTOR, "TimelineItem": TimelineItem, "PANEL_KEY_PREFIX": "filtermate_module:"}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), "history_controller.py",
                 "exec"), namespace)
    return namespace["_tip"]


def _item(kind, key):
    return TimelineItem(kind, 0.0, "", (), True, "", key, 0, (), None)


def test_a_step_of_a_panel_names_its_panel():
    tip = _tip()(_item(KIND_VECTOR, "filtermate_module:m1"), "", {"filtermate_module:m1": "Zones"})
    assert tip.splitlines()[0] == "History: panel Zones"


def test_a_panel_without_a_title_and_the_dock_keep_their_words():
    assert _tip()(_item(KIND_VECTOR, "filtermate_module:m1"), "", {}).splitlines()[0] == "History: a panel"
    assert _tip()(_item(KIND_VECTOR, ""), "", {}).splitlines()[0] == "History: vector filters of the dock"


def _sync_buttons():
    """``HistoryPanel._sync_buttons`` alone, over stand-ins of its widgets."""
    from unittest.mock import MagicMock
    from core.domain.history_timeline import can_go_back, last_of_panel
    tree = ast.parse((_ROOT / "ui/controllers/history_controller.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "HistoryPanel")
    method = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "_sync_buttons")
    namespace = {"_tr": lambda text: text, "can_go_back": can_go_back, "last_of_panel": last_of_panel,
                 "PANEL_KEY_PREFIX": "filtermate_module:", "COLUMN_ORIGIN": 0, "INDEX_ROLE": 256}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), "history_controller.py",
                 "exec"), namespace)

    def panel(items, selected):
        widgets = {name: MagicMock() for name in ("compare_button", "pin_button", "compare_pin_button",
                                                  "unpin_button", "back_button", "undo_back_button", "note")}
        made = type("Panel", (), {})()
        made.__dict__.update(widgets, items=items, _back_tip="Back tip", latest_agent=None,
                             refusal=MagicMock(return_value="Undo refused: …"))
        made.selected, made.pin_row_selected = (lambda: selected), (lambda: False)
        made.tree = MagicMock(selectedItems=lambda: [])
        namespace["_sync_buttons"](made)
        return made.back_button.setToolTip.call_args.args[0], made.refusal
    return panel


def _step(seconds, key, layer, position, applied=True):
    from types import SimpleNamespace
    return TimelineItem(KIND_VECTOR, seconds, "step", (), applied, "", key, position, (), SimpleNamespace(
        timestamp=seconds, changes=((SimpleNamespace(layer_id=layer), SimpleNamespace(layer_id=layer)),)))


def test_a_step_of_a_panel_that_is_not_its_last_says_so_under_a_go_back_too():
    """H10 before H7: under a go-back on roads, the first step of a panel of two is not its last one: going back
    there is several steps of its Undo, not a go-back that refuses it."""
    from types import SimpleNamespace
    sync = _sync_buttons()
    back_ref = SimpleNamespace(timestamp=400, changes=((SimpleNamespace(layer_id="roads"),) * 2,),
                               went_back_before="F1")
    back = TimelineItem(KIND_AGENT, 400, "Back", (), True, "", "agent", 0, (), back_ref)
    first, last = _step(300, "filtermate_module:m1", "roads", 0), _step(350, "filtermate_module:m1", "towns", 1)
    tip, refusal = sync([back, first, last], first)
    assert tip == "A panel goes back one step at a time, from its last one: undo its later steps first."
    assert not refusal.called
    tip, refusal = sync([back, first, last], last)
    assert tip == "Back tip"
    alone = _step(350, "filtermate_module:m2", "roads", 0)
    tip, refusal = sync([back, alone], alone)
    assert tip == "Undo refused: …" and refusal.call_args.args == (alone.ref,)
