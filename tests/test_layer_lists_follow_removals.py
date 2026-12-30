# -*- coding: utf-8 -*-
"""
2026-12-29: a ``QgsMapLayerComboBox`` made while QGIS announces a removal keeps the layer that leaves, and QGIS dies at a
later removal. The dock turns to another layer, and builds panels, within that announcement: in the Python code of the
extension, only ``ui/widgets/project_layer_combo.py`` makes one, whose list lets go of these layers.

Seen: a call or a subclass of a layer list of QGIS by its name, and an import that gives it another name. Not seen: a name
given by an assignment, ``getattr``, and the ``.ui`` files (the layer list of FILTERING comes from one: it is made with the
dock, not during a removal).
"""
import ast
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
EXCLUDED_DIRS = {
    "tests", ".git", ".claude", ".agents", ".codex", ".venv", "venv", "node_modules", "__pycache__",
    "_bmad", "_bmad-output", "website", "docs", "knowledge", "dist", "build", "scripts",
}
LISTS = {"QgsMapLayerComboBox", "QgsMapLayerModel", "QgsMapLayerProxyModel"}


def _makes_a_list(node):
    if isinstance(node, ast.ImportFrom):
        return any(alias.name in LISTS and alias.asname not in (None, alias.name) for alias in node.names)
    made = [node.func] if isinstance(node, ast.Call) else node.bases if isinstance(node, ast.ClassDef) else []
    return any((getattr(name, "id", None) or getattr(name, "attr", None)) in LISTS for name in made)


@pytest.mark.unit
@pytest.mark.parametrize("code, seen", [
    ("QgsMapLayerComboBox(group)", True),
    ("import qgis.gui as gui\ngui.QgsMapLayerComboBox(group)", True),
    ("class Combo(QgsMapLayerComboBox):\n    pass", True),
    ("from qgis.gui import QgsMapLayerComboBox as Combo", True),
    ("from qgis.gui import QgsMapLayerComboBox\ndock.findChildren(QgsMapLayerComboBox)", False),
    ("from qgis.core import QgsMapLayerProxyModel\ncombo.setFilters(QgsMapLayerProxyModel.Filter.RasterLayer)", False),
])
def test_what_the_guard_sees(code, seen):
    assert any(map(_makes_a_list, ast.walk(ast.parse(code)))) is seen


@pytest.mark.unit
def test_only_the_combo_that_follows_removals_lists_the_layers():
    makers = set()
    for path in PLUGIN_ROOT.rglob("*.py"):
        inside = path.relative_to(PLUGIN_ROOT)
        if any(part in EXCLUDED_DIRS for part in inside.parts):
            continue
        if any(map(_makes_a_list, ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))))):
            makers.add(inside.as_posix())
    assert makers == {"ui/widgets/project_layer_combo.py"}
