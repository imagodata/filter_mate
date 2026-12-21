# -*- coding: utf-8 -*-
"""A filter of a panel its layer refuses leaves a line in the log (adapters/modules/layer_filter.py, 21/12/2026).

« The filter was refused by Cables. » was said in a panel while sixteen PostgreSQL layers refused every filter: the
pass of a panel writes the filter by itself, and nothing in the log told that it had been refused, nor what the
provider had said. The module is loaded as in test_layout_edit_guards; the layer is a small stand-in.
"""
import importlib
import logging
import types

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

layer_filter = importlib.import_module(_PKG + ".adapters.modules.layer_filter")


class Layer:
    def __init__(self, accepts):
        self.accepts, self.held, self.errors = accepts, "", ["an error of before this filter"]

    def name(self):
        return "Cables"

    def dataProvider(self):  # noqa: N802 - QGIS
        return types.SimpleNamespace(errors=lambda: list(self.errors))

    def setSubsetString(self, text):  # noqa: N802 - QGIS
        if not self.accepts:
            self.errors.append("no result buffer")
            return False
        self.held = text
        return True


@pytest.fixture
def said(monkeypatch):
    monkeypatch.setattr(layer_filter, "is_raster_layer", lambda layer: False)
    lines = []

    class _Said(logging.Handler):
        def emit(self, record):
            lines.append((record.levelname, record.getMessage()))

    handler = _Said()
    layer_filter.logger.addHandler(handler)
    yield lines
    layer_filter.logger.removeHandler(handler)


def test_a_filter_refused_is_in_the_log_with_what_the_provider_said(said):
    assert layer_filter.put(Layer(False), '"statut" = 1') is False
    assert said == [("WARNING", "The filter of a panel was refused by Cables; the provider said: no result buffer")]


def test_a_filter_written_says_nothing(said):
    layer = Layer(True)
    assert layer_filter.put(layer, '"statut" = 1') is True and layer.held == '"statut" = 1'
    assert said == []
