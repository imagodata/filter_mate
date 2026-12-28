# -*- coding: utf-8 -*-
"""The buffer of the source of a cross filter in metres (``coverage_layers.source_jobs.SourceJob._buffer``).

Audit of 2026-11-30 (D13): the centre of a source in a projected CRS that is not in metres is taken in degrees to pick
its UTM zone; a centre out of the domain of its CRS raised QgsCsException and failed the whole cross filter task.
"""
import importlib.util
import pathlib
import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


def _fakes():
    if "fm_coverage_fakes" not in sys.modules:
        spec = importlib.util.spec_from_file_location("fm_coverage_fakes", pathlib.Path(__file__).with_name("coverage_fakes.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["fm_coverage_fakes"] = module
        spec.loader.exec_module(module)
    return sys.modules["fm_coverage_fakes"]


source_jobs = _fakes().load("source_jobs")


class _CsException(Exception):
    pass


def test_a_centre_out_of_the_domain_of_its_crs_falls_back_to_the_planar_buffer(monkeypatch):
    class Transform:
        def __init__(self, *args):
            pass

        def transform(self, point):
            raise _CsException("forward transform of (1e30, 1e30) failed")

    buffered = []
    monkeypatch.setattr(source_jobs, "needs_metric_crs", lambda crs: True)
    monkeypatch.setattr(source_jobs, "QgsCsException", _CsException, raising=False)
    monkeypatch.setattr(source_jobs, "QgsCoordinateTransform", Transform)
    monkeypatch.setattr(source_jobs, "buffer_geometry", lambda raw, *args: buffered.append((raw, args)) or "planar")
    monkeypatch.setattr(source_jobs, "transform_geometry", lambda *args: pytest.fail("no UTM zone without a centre"))
    job = object.__new__(source_jobs.SourceJob)
    job.crs = SimpleNamespace(isGeographic=lambda: False)  # Web Mercator, a CRS in feet...
    job.layer_name = "zones"
    raw = SimpleNamespace(isEmpty=lambda: False, centroid=lambda: SimpleNamespace(asPoint=lambda: (1e30, 1e30)))
    request = SimpleNamespace(buffer_value=100.0, buffer_segments=5, buffer_type=0)

    assert job._buffer(raw, request) == "planar"
    assert buffered == [(raw, (100.0, 5, 0))]


@pytest.mark.parametrize("ground, said", [((0.9, 1.2), "zone (0.9, 1.2)"), (None, "")])
def test_a_distance_drawn_far_out_of_its_zone_is_said_approximate(monkeypatch, ground, said):
    """2026-12-28: the zone is that of the middle of the features chosen, however far they go."""
    root = source_jobs.__name__.rsplit(".adapters.", 1)[0]
    asked = []
    for name, module in ((".core.geometry.crs_utils", SimpleNamespace(
            approximate_ground=lambda *given: asked.append(given) or ground)),
            (".adapters.qgis.result_notes", SimpleNamespace(approximate_distance_text=lambda crs, metres: f"{crs} {metres}"))):
        monkeypatch.setitem(sys.modules, root + name, module)
    monkeypatch.setattr(source_jobs, "needs_metric_crs", lambda crs: True)
    monkeypatch.setattr(source_jobs, "QgsCoordinateReferenceSystem", lambda authid: "zone")
    monkeypatch.setattr(source_jobs, "transform_geometry", lambda geometry, *args: geometry)
    monkeypatch.setattr(source_jobs, "buffer_geometry", lambda raw, *args: "drawn")
    job = object.__new__(source_jobs.SourceJob)
    job.crs, job._drawn_in = SimpleNamespace(isGeographic=lambda: True), None
    centre = SimpleNamespace(x=lambda: 2.0, y=lambda: 48.0)
    job.raw_geometry = SimpleNamespace(isEmpty=lambda: False, boundingBox=lambda: "around them",
                                       centroid=lambda: SimpleNamespace(asPoint=lambda: centre))
    assert job.distance_note() == ""  # no distance was drawn
    assert job._buffer(job.raw_geometry, SimpleNamespace(buffer_value=100.0, buffer_segments=5, buffer_type=0)) == "drawn"
    assert job.distance_note() == said and asked == [("zone", "around them", job.crs)]
