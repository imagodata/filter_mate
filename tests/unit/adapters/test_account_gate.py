# -*- coding: utf-8 -*-
"""What goes with an account of FilterMate Cloud (decided on 18/12/2026): the recipes and the algorithms of FilterMate
in Processing, in the published plugin alone, and by the sign-in kept here: the service is not asked."""
import importlib
import sys
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
_ROOT = Path(__file__).resolve().parents[3]
_PKG = "fm_account_gate_test"
REFUSALS = ("algorithms_refusal", "recipes_refusal", "processing_refusal")


@pytest.fixture
def gate(monkeypatch):
    for name in ("", ".core", ".core.agent", ".adapters", ".adapters.agent"):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(_ROOT / name[1:].replace(".", "/"))]
        monkeypatch.setitem(sys.modules, _PKG + name, package)
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                        types.SimpleNamespace(translate=lambda context, text: text), raising=False)
    module = importlib.import_module(f"{_PKG}.adapters.agent.account_gate")
    account = types.ModuleType(f"{_PKG}.adapters.agent.speech_settings")
    account.signed_in, account.asked = False, 0

    def cloud_signed_in():
        account.asked += 1
        return account.signed_in
    account.cloud_signed_in = cloud_signed_in
    monkeypatch.setitem(sys.modules, account.__name__, account)
    module.account = account
    yield module
    for name in [name for name in sys.modules if name.startswith(_PKG)]:
        monkeypatch.delitem(sys.modules, name, raising=False)


def test_a_copy_of_the_repository_asks_for_nothing(gate):
    assert gate.served.CLOUD_ONLY is False
    assert not gate.account_missing() and [getattr(gate, name)() for name in REFUSALS] == ["", "", ""]
    assert gate.account.asked == 0


def test_the_published_plugin_asks_for_the_account(gate, monkeypatch):
    monkeypatch.setattr(gate.served, "CLOUD_ONLY", True)
    assert gate.account_missing()
    for name in REFUSALS:
        assert "FilterMate Cloud account" in getattr(gate, name)(), name
    gate.account.signed_in = True
    assert not gate.account_missing() and [getattr(gate, name)() for name in REFUSALS] == ["", "", ""]


def test_the_search_by_class_waits_for_its_model_in_the_published_plugin(gate):
    """Its two names go together: what the agent is offered and what the toolbox lists."""
    catalog = importlib.import_module(f"{_PKG}.core.agent.tool_catalog")
    assert gate.served.CLASS_DETECTION is True and catalog.DETECT_OBJECTS not in catalog.DISABLED_TOOLS
    source = (_ROOT / "core" / "agent" / "served.py").read_text(encoding="utf-8")
    assert "CLASS_DETECTION = not CLOUD_ONLY\n" in source
    assert catalog.DETECT_OBJECTS in {tool.name for tool in catalog.chat_tools()}  # the name is still the one of the tool
