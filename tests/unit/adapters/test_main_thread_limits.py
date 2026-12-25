# -*- coding: utf-8 -*-
"""The limits of what the agent reads on the main thread do not trust the count of QGIS (25/12/2026).

The planner of PostgreSQL guessed 125 for the 168 099 features of a view, and a limit let them all through:
``feature_count.count_up_to`` counts them, as far as the limit. The same on a real server:
tests/qgis_headless/check_pg_estimated_count.py.
"""
import importlib
from types import SimpleNamespace

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

counts = importlib.import_module(_PKG + ".adapters.qgis.feature_count")
probe = importlib.import_module(_PKG + ".adapters.qgis.source_capability_probe")
introspection = importlib.import_module(_PKG + ".adapters.public_api.introspection")
drawn_objects = importlib.import_module(_PKG + ".adapters.public_api.drawn_objects")
layer_style = importlib.import_module(_PKG + ".adapters.public_api.layer_style")


@pytest.fixture
def view(monkeypatch):
    """A layer of ``held`` features, 125 for QGIS: how far it was counted (``asked``)."""
    layer = SimpleNamespace(held=168_099, asked=[], name=lambda: "view", featureCount=lambda: 125,
                            selectedFeatureCount=lambda: 3)

    def count_up_to(found, most, exact=False):
        found.asked.append((most, exact))
        return min(found.held, most + 1)
    monkeypatch.setattr(counts, "count_up_to", count_up_to)
    monkeypatch.setattr(introspection, "_refuse_web_service", lambda _layer: None)
    monkeypatch.setattr(probe, "capability_for_layer", lambda _layer: SimpleNamespace(is_remote_service=False))
    return layer


def test_graduated_classes_refuse_a_view_guessed_small(view, monkeypatch):
    monkeypatch.setattr(introspection, "MAX_STAT_FEATURES", 500)
    with pytest.raises(ValueError, match="shows more than 500 features"):
        layer_style._read_values_guard(view, all_values=True)
    view.held = 500
    layer_style._read_values_guard(view, all_values=True)
    assert view.asked == [(500, False)] * 2
    layer_style._read_values_guard(view, all_values=False)
    assert len(view.asked) == 2, "nothing counted where the values are not read"


def test_the_guide_of_segment_objects_is_counted_as_far_as_its_limit(view, monkeypatch):
    assert drawn_objects._guide_count(view, False, 200) == 201
    view.held = 12
    assert drawn_objects._guide_count(view, False, 200) == 12 and view.asked == [(200, True)] * 2, "what is drawn is compared"
    assert drawn_objects._guide_count(view, True, 200) == 3, "the selection is counted by QGIS"
    view.held = -1
    assert drawn_objects._guide_count(view, False, 200) == -1, "not known"
    monkeypatch.setattr(probe, "capability_for_layer", lambda _layer: SimpleNamespace(is_remote_service=True))
    assert drawn_objects._guide_count(view, False, 200) == -1 and len(view.asked) == 3, "a web service is not asked"
