# -*- coding: utf-8 -*-
"""No timer calls the emit of a signal itself (25/12/2026).

PyQt5 keeps no hold on the widget of ``timer.timeout.connect(self.changed.emit)``: once Python has let it go, before Qt
deletes it, the timer that was waiting calls the emit of a freed object, and Python crashes. A method of the widget is
not called then.
"""
import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
NOT_SHIPPED = {"tests", "scripts", "website", "docs", "knowledge", "dist", "build", ".git", "__pycache__"}


def _emits(node):
    return isinstance(node, ast.Attribute) and node.attr == "emit"


def timers_that_emit(source):
    """The lines where a timer is given the emit of a signal."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and any(map(_emits, node.args))):
            continue
        of_timer = isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "timeout"
        if node.func.attr == "singleShot" or (node.func.attr == "connect" and of_timer):
            found.append(node.lineno)
    return found


def test_the_two_ways_are_seen():
    assert timers_that_emit("timer.timeout.connect(self.changed.emit)\nQTimer.singleShot(0, self.changed.emit)\n"
                            "timer.timeout.connect(self._say)\nbutton.clicked.connect(self.changed.emit)") == [1, 2]


def test_no_timer_calls_the_emit_of_a_signal():
    files = [path for path in ROOT.rglob("*.py") if not set(path.relative_to(ROOT).parts[:-1]) & NOT_SHIPPED]
    assert len(files) > 100
    found = {str(path.relative_to(ROOT)): lines for path in files
             if (lines := timers_that_emit(path.read_text(encoding="utf-8")))}
    assert found == {}
