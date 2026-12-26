"""Whoever makes a panel passes the ids of the panels gone (``store.retired``): an Undo of the agent brings a panel
back under its id, which a new panel had taken when one maker forgot them."""
import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
# What makes a panel, and how many arguments it takes before ``retired``
MAKERS = {"make_module": 7, "copy_module": 6, "to_module": 2, "made": 4, "dashboard_panel": 5}


def _makers():
    """Each call of a maker of a panel, under its own name: ``(where, name, whether it is given the ids gone)``."""
    for folder in ("adapters", "core", "ui"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            if not any(name + "(" in text for name in MAKERS):
                continue
            for node in ast.walk(ast.parse(text)):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in MAKERS and (name != "made" or getattr(getattr(node.func, "value", None), "id", "") == "split"):
                    given = len(node.args) > MAKERS[name] or any(word.arg == "retired" for word in node.keywords)
                    yield f"{path.relative_to(ROOT).as_posix()}:{node.lineno}", name, given


def test_every_maker_of_a_panel_passes_the_ids_of_the_panels_gone():
    found = list(_makers())
    assert {name for _where, name, _given in found} == set(MAKERS), "the makers are looked for under their names"
    # ``ModulesController.split`` makes its split once for nothing, to say what cannot be made before a session opens
    assert [name for _where, name, given in found if not given] == ["made"], found
