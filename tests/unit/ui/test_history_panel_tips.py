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
