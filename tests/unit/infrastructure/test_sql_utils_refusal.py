# -*- coding: utf-8 -*-
"""2026-12-28: a filter a server refuses is remembered and logged without the key the refusal quotes."""
import importlib
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_sql_utils_refusal_test"


class _Refused(Exception):
    pass


def test_a_refusal_of_the_server_holds_no_key(monkeypatch):
    for name in ("", "core", "core.domain", "infrastructure", "infrastructure.database", "infrastructure.logging",
                 "adapters", "adapters.qgis", "filtermate_core", "filtermate_core.domain"):
        full = f"{_PKG}.{name}".rstrip(".")
        package = types.ModuleType(full)
        package.__path__ = [str(_ROOT.joinpath(*name.split(".")))] if name else [str(_ROOT)]
        monkeypatch.setitem(sys.modules, full, package)
    capability = types.ModuleType(f"{_PKG}.filtermate_core.domain.source_capability")
    capability.classify_layer = lambda layer: types.SimpleNamespace(requires_server_translation=True)
    monkeypatch.setitem(sys.modules, capability.__name__, capability)
    remembered = []

    def apply_server_subset(layer, expression):
        raise _Refused("refused by https://h/ows?token=ZZsecret9ZZ")
    translation = types.ModuleType(f"{_PKG}.adapters.qgis.server_filter_translation")
    translation.ServerFilterError = _Refused
    translation.apply_server_subset = apply_server_subset
    translation.remember_server_filter_error = lambda layer, message, kind="": remembered.append(message)
    monkeypatch.setitem(sys.modules, translation.__name__, translation)
    qgis_log, logged = MagicMock(), MagicMock()
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsMessageLog", qgis_log, raising=False)
    # core/filter/test_result_processor_notifier.py leaves the class MagicMock as Qgis, which has no MessageLevel
    monkeypatch.setattr(sys.modules["qgis.core"], "Qgis", MagicMock(), raising=False)
    sql_utils = importlib.import_module(f"{_PKG}.infrastructure.database.sql_utils")
    monkeypatch.setattr(sql_utils, "logger", logged)

    assert sql_utils.safe_set_subset_string(MagicMock(), '"a" = 1') is False

    said = "refused by https://h/ows?token=***"
    assert remembered == ["", said]
    assert logged.warning.call_args.args == ("%s", said)
    assert qgis_log.logMessage.call_args.args[0] == said
