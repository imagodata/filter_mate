# -*- coding: utf-8 -*-
"""The expert mode: a tool of the chat alone, always confirmed, the one place of the plugin that runs code, and what of
its results goes back to the model."""
import importlib
import os
import re
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core.agent.tool_catalog import RUN_PYTHON, chat_tools

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SKIPPED = {"tests", ".git", ".claude", "website", "scripts", "docs", "_bmad", "_bmad-output", "dist",
           "build", "node_modules", "__pycache__", "i18n", "resources"}


def test_run_pyqgis_is_confirmed_and_never_served_to_another_application():
    tool = {item.name: item for item in chat_tools()}[RUN_PYTHON]
    assert tool.chat_only and tool.destructive and tool.requires_confirmation and not tool.read_only
    assert tool.input_schema["required"] == ["purpose", "code"]


def test_the_expert_mode_is_the_one_place_that_runs_code():
    found = []
    for path in ROOT.rglob("*.py"):
        if SKIPPED & set(path.relative_to(ROOT).parts):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            code = line.split("#", 1)[0]
            if re.search(r"(?<![\w.])(exec|eval)\(", code) and not re.match(r"\s*def ", code):
                found.append(f"{path.relative_to(ROOT)}:{number}")
    assert len(found) == 1 and found[0].startswith("adapters/agent/expert_python.py:"), found


@pytest.fixture
def expert(monkeypatch):
    """The module under a package of its own, FilterMate being free."""
    package = "fm_expert_python_test"
    for name, path in (("", ROOT), (".adapters", ROOT / "adapters"), (".adapters.agent", ROOT / "adapters" / "agent"),
                       (".adapters.public_api", ROOT / "adapters" / "public_api"),
                       (".infrastructure", ROOT / "infrastructure"),
                       (".infrastructure.logging", ROOT / "infrastructure" / "logging")):
        module = types.ModuleType(package + name)
        module.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, package + name, module)
    operations = types.ModuleType(package + ".adapters.public_api.operations")
    operations.busy_reason = lambda: ""
    monkeypatch.setitem(sys.modules, operations.__name__, operations)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", MagicMock())
    yield importlib.import_module(package + ".adapters.agent.expert_python")
    for name in [name for name in sys.modules if name.startswith(package)]:
        monkeypatch.delitem(sys.modules, name)


def test_the_home_folder_does_not_leave_with_the_results(expert):
    """The path of a file names the user of the computer: printed, returned or in an error, it was sent as it was."""
    answer = expert.run_code("""
import os, sys
home = os.path.expanduser("~")
print("the project is", os.path.join(home, "town", "plan.qgz"))
print("in", home, file=sys.stderr)
result = [home, {"folder": home}]
raise OSError(home + ": not a folder")
""")
    home = os.path.expanduser("~")
    assert answer["printed"] == "the project is " + os.path.join("~", "town", "plan.qgz") + "\n"
    assert answer["stderr"] == "in ~\n"
    assert answer["result"] == "['~', {'folder': '~'}]"
    assert "OSError: ~: not a folder" in answer["error"] and home not in str(answer)


def test_the_secrets_of_an_address_do_not_leave_with_the_results(expert):
    answer = expert.run_code("print('https://h/x?apikey=ABC123'); raise OSError('https://u:pa@ss@h/x')")
    assert "ABC123" not in str(answer) and "pa@ss" not in answer["error"].split("OSError:")[1]
    assert answer["printed"] == "https://h/x?apikey=***\n"


def test_a_long_result_is_not_cut_in_the_middle_of_the_folder(expert):
    for cut in range(1, len(os.path.expanduser("~")) + 2):  # each place where the folder could be cut
        after = expert.MAX_OUTPUT_CHARS - cut
        sent = expert.run_code(f"import os; print('x' * 99, os.path.expanduser('~'), 'y' * {after}, sep='/')")["printed"]
        assert len(sent) == expert.MAX_OUTPUT_CHARS + 1 and set(sent) <= set("…x/~y\n"), cut
