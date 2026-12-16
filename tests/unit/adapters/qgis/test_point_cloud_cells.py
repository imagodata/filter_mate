# -*- coding: utf-8 -*-
"""The footprint of a class counted by PDAL in cells of 0.5 m, and when QGIS reads the cloud instead."""
import importlib.util
import pathlib
import sys
import types

import pytest

np = pytest.importorskip("numpy")

pytestmark = pytest.mark.unit


def _fakes():
    if "fm_coverage_fakes" not in sys.modules:
        spec = importlib.util.spec_from_file_location("fm_coverage_fakes", pathlib.Path(__file__).with_name("coverage_fakes.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["fm_coverage_fakes"] = module
        spec.loader.exec_module(module)
    return sys.modules["fm_coverage_fakes"]


fk = _fakes()
cells = fk.load("point_cloud_cells")
objects = fk.load("point_cloud_objects")
footprint = fk.load("point_cloud_footprint")
geometry_tools = fk.load("geometry_tools")
pdal_cli = fk.load("pdal_cli")


class Layer:
    def __init__(self, source, extent=(1000.2, 2000.2, 1009.9, 2004.9)):
        self._source, self._extent = source, extent

    def source(self):
        return self._source

    def name(self):
        return "tile"

    def providerType(self):
        return "copc"

    def crs(self):
        return types.SimpleNamespace(toWkt=lambda: "WKT")

    def extent(self):
        x0, y0, x1, y1 = self._extent
        return types.SimpleNamespace(xMinimum=lambda: x0, yMinimum=lambda: y0, xMaximum=lambda: x1, yMaximum=lambda: y1)


@pytest.fixture
def tile(tmp_path, monkeypatch):
    path = tmp_path / "tile.copc.laz"
    path.write_bytes(b"")
    monkeypatch.setattr(pdal_cli, "is_available", lambda: True)
    monkeypatch.setattr(footprint, "layer_resolution", lambda metres, crs: metres)
    return Layer(str(path))


def test_the_grid_lies_on_the_multiples_of_two_metres():
    left, bottom, columns, rows = cells.aligned_grid(1000.2, 2000.2, 1009.9, 2004.9, 0.5)
    assert (left, bottom, columns, rows) == (998.0, 1998.0, 28, 20)
    assert (left / 2.0).is_integer() and (bottom / 2.0).is_integer()
    assert columns % cells.GRID_CELLS == 0 and rows % cells.GRID_CELLS == 0


@pytest.mark.parametrize("x", [0.0, 0.3, 1.99, -0.1, -7.0])
def test_every_point_keeps_the_margin_around_it(x):
    left, _bottom, columns, _rows = cells.aligned_grid(x, 0.0, x + 10.0, 10.0, 0.5)
    margin = cells.MARGIN_CELLS * 0.5
    assert left + margin <= x and left + columns * 0.5 - margin > x + 10.0


def test_the_edges_are_the_sides_of_the_cells():
    mask = np.zeros((6, 6), dtype=bool)
    mask[1:3, 1:3] = True
    mask[4, 4] = True
    assert cells.edge_count(mask) == 8 + 4


def test_a_compact_class_keeps_its_cells():
    occupied = np.zeros((16, 16), dtype=bool)
    occupied[4:10, 4:10] = True
    mask, factor = cells.closed_cells(occupied)
    assert factor == 1 and (mask == occupied).all()


@pytest.mark.parametrize("limit, factor, shape", [(64, 1, (16, 16)), (63, 2, (8, 8)), (0, 4, (4, 4))])
def test_a_scattered_class_is_put_in_larger_cells(limit, factor, shape, monkeypatch):
    monkeypatch.setattr(cells, "MAX_EDGES", limit)
    occupied = np.zeros((16, 16), dtype=bool)
    occupied[2:16:4, 2:16:4] = True  # 16 single cells: 64 sides
    mask, found = cells.closed_cells(occupied)
    assert (found, mask.shape) == (factor, shape)


def test_the_larger_cells_keep_the_place_and_tell_their_size(tile, monkeypatch):
    seen = {}
    counts = np.zeros((20, 28), dtype="uint32")
    counts[6, 6] = 3

    def to_geometry(mask, geotransform, wkt, simplify_tolerance=0.0):
        seen.update(mask=mask, geotransform=geotransform)
        return "geometry"

    monkeypatch.setattr(cells, "MAX_EDGES", 3)
    monkeypatch.setattr(pdal_cli, "run_pipeline", lambda stages, timeout: (True, ""))
    monkeypatch.setattr(cells, "_read_counts", lambda path: counts)
    monkeypatch.setattr(geometry_tools, "mask_to_geometry", to_geometry)
    result = cells.class_footprint_by_pdal(tile, 4)
    assert (result.cell_size, result.resolution, result.points_read) == (2.0, 2.0, 3)
    assert not result.coarse
    assert [tuple(c) for c in np.argwhere(seen["mask"])] == [(1, 1)]
    assert seen["geotransform"] == (998.0, 2.0, 0.0, 2008.0, 0.0, -2.0)


def test_the_pipeline_counts_one_class():
    reader, keep, writer = cells.count_stages("/d/a.copc.laz", 6, (998.0, 1998.0, 28, 18), 0.5, "/t/cells.tif")
    assert reader == {"type": "readers.copc", "filename": "/d/a.copc.laz"}
    assert keep["expression"] == "Classification == 6"
    assert (writer["output_type"], writer["binmode"], writer["nodata"]) == ("count", True, 0)
    assert (writer["origin_x"], writer["origin_y"], writer["width"], writer["height"]) == (998.0, 1998.0, 28, 18)


@pytest.mark.parametrize("case", ["filter", "remote", "missing", "format", "no pdal"])
def test_qgis_reads_what_pdal_cannot(case, tile, tmp_path, monkeypatch):
    monkeypatch.setattr(pdal_cli, "run_pipeline", lambda *a, **k: pytest.fail("pdal was run"))
    layer, base = tile, ""
    if case == "filter":
        base = "Z > 100"
    elif case == "remote":
        layer = Layer("https://example.org/tile.copc.laz")
    elif case == "missing":
        layer = Layer(str(tmp_path / "gone.copc.laz"))
    elif case == "format":
        other = tmp_path / "tile.vpc"
        other.write_bytes(b"")
        layer = Layer(str(other))
    else:
        monkeypatch.setattr(pdal_cli, "is_available", lambda: False)
    assert cells.class_footprint_by_pdal(layer, 6, base) is None


def test_a_cloud_of_several_km_is_left_to_qgis(tile, monkeypatch):
    monkeypatch.setattr(pdal_cli, "run_pipeline", lambda *a, **k: pytest.fail("pdal was run"))
    assert cells.class_footprint_by_pdal(Layer(tile.source(), (0.0, 0.0, 9000.0, 9000.0)), 6) is None


def test_a_failed_run_is_left_to_qgis(tile, monkeypatch):
    monkeypatch.setattr(pdal_cli, "run_pipeline", lambda *a, **k: (False, "unknown option binmode"))
    assert cells.class_footprint_by_pdal(tile, 6) is None


def test_an_unreadable_raster_is_left_to_qgis(tile, monkeypatch):
    def broken(path):
        raise RuntimeError("no raster")
    monkeypatch.setattr(pdal_cli, "run_pipeline", lambda *a, **k: (True, ""))
    monkeypatch.setattr(cells, "_read_counts", broken)
    assert cells.class_footprint_by_pdal(tile, 6) is None


def test_the_counts_become_a_footprint_of_half_a_metre(tile, monkeypatch):
    seen = {}
    counts = np.zeros((20, 28), dtype="uint32")
    counts[6, 6], counts[6, 8] = 3, 2  # a gap of one cell: closed

    def to_geometry(mask, geotransform, wkt, simplify_tolerance=0.0):
        seen.update(mask=mask, geotransform=geotransform)
        return "geometry"

    monkeypatch.setattr(pdal_cli, "run_pipeline", lambda stages, timeout: (True, ""))
    monkeypatch.setattr(cells, "_read_counts", lambda path: counts)
    monkeypatch.setattr(geometry_tools, "mask_to_geometry", to_geometry)
    result = cells.class_footprint_by_pdal(tile, 6)
    assert (result.geometry, result.points_read, result.cell_size, result.resolution) == ("geometry", 5, 0.5, 0.5)
    assert not result.truncated and not result.coarse
    assert [tuple(c) for c in np.argwhere(seen["mask"])] == [(6, 6), (6, 7), (6, 8)]
    assert seen["geotransform"] == (998.0, 0.5, 0.0, 2008.0, 0.0, -0.5)


def test_the_class_footprint_asks_pdal_first(monkeypatch):
    asked = []
    monkeypatch.setattr(objects, "_readable_reason", lambda layer: "")
    monkeypatch.setattr(cells, "class_footprint_by_pdal", lambda *a: asked.append(a) or "counted")
    monkeypatch.setattr(footprint, "open_point_cloud", lambda *a: pytest.fail("read by QGIS"))
    assert objects.class_footprint("layer", 6, "Z > 1") == "counted" and asked == [("layer", 6, "Z > 1")]


def test_cells_asked_by_the_caller_are_read_by_qgis(monkeypatch):
    class Read(Exception):
        pass

    def opened(*args):
        raise Read

    monkeypatch.setattr(objects, "_readable_reason", lambda layer: "")
    monkeypatch.setattr(cells, "class_footprint_by_pdal", lambda *a: pytest.fail("pdal was asked"))
    monkeypatch.setattr(footprint, "open_point_cloud", opened)
    with pytest.raises(Read):
        objects.class_footprint(Layer("/d/a.copc.laz"), 6, resolution=1.0)
