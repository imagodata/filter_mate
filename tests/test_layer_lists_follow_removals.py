# -*- coding: utf-8 -*-
"""
2026-12-29: a ``QgsMapLayerComboBox`` made while QGIS announces a removal keeps the layer that leaves, and QGIS dies at a
later removal. The dock turns to another layer, and builds panels, within that announcement: in the code of the extension,
only ``ui/widgets/project_layer_combo.py`` makes one, whose list lets go of these layers.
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


@pytest.mark.unit
def test_only_the_combo_that_follows_removals_lists_the_layers():
    makers = set()
    for path in PLUGIN_ROOT.rglob("*.py"):
        inside = path.relative_to(PLUGIN_ROOT)
        if any(part in EXCLUDED_DIRS for part in inside.parts):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            made = [node.func] if isinstance(node, ast.Call) else node.bases if isinstance(node, ast.ClassDef) else []
            if any((getattr(name, "id", None) or getattr(name, "attr", None)) in LISTS for name in made):
                makers.add(inside.as_posix())
    assert makers == {"ui/widgets/project_layer_combo.py"}
