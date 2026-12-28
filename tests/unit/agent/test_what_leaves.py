# -*- coding: utf-8 -*-
"""docs/AI_AND_DATA.md says what leaves this machine in the words of the consent (ui/widgets/agent_panel.py)."""
import ast
from pathlib import Path

import pytest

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


def test_the_page_says_each_thing_kept_of_the_last_reading_of_the_account():
    said = {"limit_micro_usd": "your units", "remaining_micro_usd": "your units",
            "trial_limit_micro_usd": "of the trial", "trial_remaining_micro_usd": "of the trial",
            "renewal_pending": "a renewal is under way", "period_ends_at": "when the period ends",
            "models": "the models of your account", "subscription_status": "the state of your subscription",
            "checkout_pending": "a first payment is open", "checkout_processing": "being confirmed",
            "model_by_request": "can choose the model", "power_more": "more power asked for one request"}
    tree = ast.parse((ROOT / "core" / "agent" / "cloud_usage.py").read_text(encoding="utf-8"))
    kept = next(ast.literal_eval(node.value) for node in tree.body
                if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "KEPT")
    assert sorted(kept) == sorted(said)  # one more kept is one more to say on the page
    page = " ".join((ROOT / "docs" / "AI_AND_DATA.md").read_text(encoding="utf-8").split())
    start = page.index("**The last reading of your account**")
    paragraph = page[start:page.index("**Microphone recordings**")]
    assert [words for words in said.values() if words not in paragraph] == []
    assert "date of the reading" in paragraph and "Neither your e-mail address nor the list" in paragraph


def test_the_consent_names_the_model_and_the_exception():
    consent = " ".join(_consent())
    for word in ("Anthropic", "extent", "scale", "groups", "styles", "selections", "drew", "notes", "image", "expert mode"):
        assert word in consent


def test_the_consent_and_the_page_say_what_is_kept_of_the_conversations():
    """They said « until you start a new one » while the archive kept the last 200, none of which could be deleted."""
    from core.agent.conversations import MAX_CONVERSATIONS, MAX_COPIES
    page = " ".join((ROOT / "docs" / "AI_AND_DATA.md").read_text(encoding="utf-8").split())
    said = next(text for text in _consent() if "kept on this computer" in text)
    kept = page[page.index("## What stays on your computer"):page.index("**The last reading of your account**")]
    for text in (said, kept):
        assert str(MAX_CONVERSATIONS) in text and "delete" in text.lower() and "until you start a new one" not in text
    assert "agent-conversations.sqlite3" in kept and f"the last {MAX_COPIES} copies" in kept
    assert "could not take yet" in kept  # what the settings of QGIS hold until the archive answers


@pytest.mark.parametrize("page, said, not_said", [
    ("guide.html", "deletes one conversation, or all of them", "forgets what was kept"),
    ("guide.fr.html", "supprime une conversation, ou toutes", "oublie ce qui était conservé"),
])
def test_the_public_guide_says_what_is_kept_of_the_conversations(page, said, not_said):
    """« New conversation » keeps the one before, and the agent goes on with that of a project opened again."""
    from core.agent.conversations import MAX_CONVERSATIONS
    text = (ROOT / "website" / page).read_text(encoding="utf-8")
    assert f"{MAX_CONVERSATIONS} " in text and said in text and not_said not in text
