# -*- coding: utf-8 -*-
"""Guard of tests/unit: a test file leaves the ``qgis`` modules as it found them.

A stand-in left in ``sys.modules`` is what every file collected or run afterwards imports: their tests then pass
or fail with the order of the files. ``module_sandbox.ModuleSandbox`` keeps a file's stand-ins to itself.
"""
import sys

import pytest


def _qgis_modules():
    return {name: module for name, module in sys.modules.items() if name == "qgis" or name.startswith("qgis.")}


def _left_behind(before):
    """The message for what differs from ``before``, or None."""
    after = _qgis_modules()
    names = sorted(name for name in set(before) | set(after) if before.get(name) is not after.get(name))
    if not names:
        return None
    return ("this test file leaves other modules in sys.modules than it found: %s. The files after it would get "
            "them. Install them with monkeypatch.setitem, or between ModuleSandbox.open() and close() "
            "(tests/unit/module_sandbox.py)." % ", ".join(names))


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    """What a test file leaves when it is imported (no fixture runs that early)."""
    before = _qgis_modules() if isinstance(collector, pytest.Module) else None
    outcome = yield
    message = None if before is None else _left_behind(before)
    report = outcome.get_result()
    if message and report.outcome == "passed":
        report.outcome, report.longrepr = "failed", message


@pytest.fixture(scope="module", autouse=True)
def _qgis_modules_left_as_found():
    """What a test file leaves once its tests have run."""
    before = _qgis_modules()
    yield
    message = _left_behind(before)
    if message:
        pytest.fail(message, pytrace=False)
