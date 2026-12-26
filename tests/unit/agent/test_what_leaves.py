# -*- coding: utf-8 -*-
"""docs/AI_AND_DATA.md says what leaves this machine in the words of the consent (ui/widgets/agent_panel.py)."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PANEL = ast.parse((ROOT / "ui" / "widgets" / "agent_panel.py").read_text(encoding="utf-8"))


def _texts(tree) -> list:
    """The texts ``tree`` shows, in the order of the file."""
    return [node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_tr"]


def _consent() -> list:
    """The sentences above the box of the consent, then the box of the values and what is said under it."""
    shown = next(node for node in PANEL.body if isinstance(node, ast.FunctionDef) and node.name == "leaving_texts")
    dialog = next(node for node in PANEL.body if isinstance(node, ast.ClassDef) and node.name == "AgentSettingsDialog")
    values = [text for node in ast.walk(dialog) if isinstance(node, ast.Assign)
              and getattr(node.targets[0], "attr", getattr(node.targets[0], "id", "")) in ("send_values", "values_note")
              for text in _texts(node.value)]
    return _texts(shown) + values


def test_the_page_says_every_sentence_of_the_consent():
    page = " ".join((ROOT / "docs" / "AI_AND_DATA.md").read_text(encoding="utf-8").split())
    consent = _consent()
    assert len(consent) == 8
    assert [text for text in consent if text not in page] == []


def test_the_consent_names_the_model_and_the_exception():
    consent = " ".join(_consent())
    for word in ("Anthropic", "extent", "scale", "groups", "styles", "selections", "drew", "notes", "image", "expert mode"):
        assert word in consent
