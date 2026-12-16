# -*- coding: utf-8 -*-
"""
Footprint of a class of a point cloud counted by PDAL, outside QGIS, in cells of 0.5 m.

QGIS gives Python no access to the points of a cloud but ``identify``: a dict per
point, some 30 000 points a second on the main thread. Cells of 0.5 m were out of
reach that way, and a dense class stayed in cells of 2 m. The ``pdal`` shipped with
QGIS (already used for the height above ground) reads every point of the file in its
own process, keeps the class and writes the number of points of each cell.

Measured 2026-12-16 on LiDAR HD tiles of 21 to 28 million points, buildings against
the blocks of BD TOPO, rule set before the run (``scripts/pc_footprint_bench.py``):
over the three deciding tiles F1 0.57 -> 0.72 (precision 0.62 -> 0.72, recall
0.52 -> 0.71), better on each of them, the most where the class was dense enough to
be read in cells of 2 m (0.37 -> 0.72). Closing the gaps by two cells was worse than
by one.

A scattered class (the medium vegetation) is put in cells of 1 m, then 2 m, when its outline
is too long to be drawn in a few seconds (:data:`MAX_EDGES`): no class of buildings of the four
tiles was. Whole read in QGIS 4.2.3 for Windows, two tiles: 6 to 12 s for the buildings, 11 to
13 s for the vegetation, 9 to 17 s for the ground.

:func:`class_footprint_by_pdal` returns None whenever it does not apply (no PDAL, a
remote or virtual cloud, a filter on the layer, too few points for such cells, too many
to wait for, a failed run): the caller then reads through QGIS as before.
"""
import logging
import math
import os
import shutil
import tempfile
import time
from typing import Any, Optional, Tuple

logger = logging.getLogger(__name__)

# Cells in metres. Also those the clicked objects are measured again in (FootprintResult.resolution).
CELL_METRES = 0.5
# Gaps between the points closed by this many cells, then shrunk back.
CLOSE_CELLS = 1
# Seconds given to pdal before QGIS reads the cloud instead (a tile of 28 M points: 6 to 10 s, 14 s on a busy machine).
PDAL_TIMEOUT = 45.0
# A larger cloud is read by QGIS, which stops at a number of points: the read holds the main thread.
MAX_POINTS = 60000000
# Points a cell of 0.5 m needs on average for its gaps to be closed by one cell (the LiDAR HD tiles: 5 to 7; a survey of
# 2 points a square metre: 0.5, its roofs would fall into pieces). Read over the extent: an empty part of it lowers it.
MIN_POINTS_A_CELL = 2.0
# Empty cells kept around the points, for the closing (a multiple of GRID_CELLS).
MARGIN_CELLS = 4
# The grid lies on the multiples of this many cells, so that its cells can be put together two by two, twice.
GRID_CELLS = 4
# A class whose cells have more edges than this is kept in cells twice as large, then four times: what follows the
# read (one polygon per patch, their union, the simplification) grows with them. Measured 2026-12-16 (QGIS 4.2.3,
# Windows): 0.5 to 0.7 s for the buildings of a tile (80 000 edges at most), 18 s for a medium vegetation in 27 000
# patches (545 000 edges), 5 s in cells of 1 m.
MAX_EDGES = 250000


def aligned_grid(xmin: float, ymin: float, xmax: float, ymax: float, cell: float) -> Tuple[float, float, int, int]:
    """``(left, bottom, columns, rows)`` of the cells covering an extent, on the multiples of ``cell``.

    The clicked objects are read on the same multiples (``point_cloud_objects.object_window``):
    an area measured on a grid half a cell off differs by 10 to 20 % on a small object.
    """
    block = cell * GRID_CELLS
    margin = MARGIN_CELLS // GRID_CELLS
    first_column, first_row = math.floor(xmin / block) - margin, math.floor(ymin / block) - margin
    columns = (math.floor(xmax / block) + 1 + margin - first_column) * GRID_CELLS
    rows = (math.floor(ymax / block) + 1 + margin - first_row) * GRID_CELLS
    return first_column * block, first_row * block, int(columns), int(rows)


def edge_count(mask) -> int:
    """Sides between a cell of ``mask`` and an empty one: the length of its outline, in cells."""
    import numpy as np
    return int(np.count_nonzero(mask[1:] != mask[:-1]) + np.count_nonzero(mask[:, 1:] != mask[:, :-1]))


def closed_cells(occupied):
    """``(mask, factor)``: the cells holding a point, their gaps closed, ``factor`` (1, 2, 4) cells a side put together.

    The smallest factor whose outline stays under :data:`MAX_EDGES`, else the largest. The rows and the
    columns of ``occupied`` are multiples of :data:`GRID_CELLS`.
    """
    from .geometry_tools import dilate_mask, shrink_back
    factor = 1
    while True:
        mask = shrink_back(dilate_mask(occupied, CLOSE_CELLS), occupied, CLOSE_CELLS)
        if factor >= GRID_CELLS or edge_count(mask) <= MAX_EDGES:
            return mask, factor
        rows, columns = occupied.shape
        occupied = occupied.reshape(rows // 2, 2, columns // 2, 2).any(axis=(1, 3))
        factor *= 2


def count_stages(source: str, code: int, grid: Tuple[float, float, int, int], cell: float, target: str) -> list:
    """PDAL pipeline counting the points of class ``code`` of a local ``source`` in each cell of ``grid``."""
    from . import pdal_cli
    left, bottom, columns, rows = grid
    return [
        {'type': pdal_cli.reader_for(source), 'filename': source},  # the order of the points does not matter: all threads
        {'type': 'filters.expression', 'expression': f'Classification == {int(code)}'},
        {'type': 'writers.gdal', 'filename': target, 'resolution': cell, 'output_type': 'count', 'binmode': True,
         'data_type': 'uint32', 'nodata': 0, 'origin_x': left, 'origin_y': bottom, 'width': columns, 'height': rows},
    ]


def dense_enough(layer: Any, cell: float) -> bool:
    """Whether ``layer`` has the points for cells of ``cell`` (layer units); False when it cannot tell."""
    try:
        extent = layer.extent()
        area = float(extent.width()) * float(extent.height())
        points = float(layer.pointCount())
    except (AttributeError, TypeError, ValueError):
        return False
    return 0.0 < area < math.inf and points * cell * cell / area >= MIN_POINTS_A_CELL


# The files pdal failed on in this session: read by QGIS at once, not after another wait.
_refused: set = set()


def _usable_source(layer: Any, base_subset: str) -> str:
    """The local file of ``layer`` PDAL can read whole, '' when QGIS must read it."""
    from . import pdal_cli
    if (base_subset or '').strip():
        return ''  # a QGIS expression: PDAL has its own language
    source = layer.source() or ''
    if pdal_cli.is_remote_source(source) or not os.path.isfile(source) or source in _refused:
        return ''
    try:
        pdal_cli.reader_for(source)
    except ValueError:
        return ''
    return source if pdal_cli.is_available() else ''


def class_footprint_by_pdal(layer: Any, code: int, base_subset: str = '', metres: float = CELL_METRES) -> Optional[Any]:
    """:class:`point_cloud_footprint.FootprintResult` of the class ``code`` of ``layer``; None when QGIS must read it."""
    from . import pdal_cli
    from .geometry_tools import mask_to_geometry
    from .point_cloud_footprint import MAX_GRID_CELLS, FootprintResult, layer_resolution
    source = _usable_source(layer, base_subset)
    if not source:
        return None
    cell = layer_resolution(metres, layer.crs())
    if not dense_enough(layer, cell) or layer.pointCount() > MAX_POINTS:
        return None
    extent = layer.extent()
    grid = aligned_grid(extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum(), cell)
    left, bottom, columns, rows = grid
    if columns * rows > MAX_GRID_CELLS + 2 * (MARGIN_CELLS + GRID_CELLS) * (columns + rows):
        return None
    started = time.perf_counter()
    folder = tempfile.mkdtemp(prefix='fm5_cells_')
    try:
        target = os.path.join(folder, 'cells.tif')
        done, message = pdal_cli.run_pipeline(count_stages(source, code, grid, cell, target), timeout=PDAL_TIMEOUT)
        if not done:
            raise RuntimeError(message[:300])
        counts = _read_counts(target, (left, bottom + rows * cell), (rows, columns))
        points = int(counts.sum())
        if not points:  # the class was clicked: an extent that is not that of the points
            return None
        mask, factor = closed_cells(counts > 0)
        top = bottom + rows * cell
        cell, metres = cell * factor, float(metres) * factor
        geometry = mask_to_geometry(mask, (left, cell, 0.0, top, 0.0, -cell), layer.crs().toWkt(),
                                    simplify_tolerance=cell * 0.5)
    except Exception as exc:  # noqa: BLE001 - QGIS reads the cloud instead
        logger.warning(f"[FM5] class {int(code)} not counted by pdal, read by QGIS instead: {exc}", exc_info=True)
        _refused.add(source)
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    logger.info(f"⏱ [FM5] point cloud class {int(code)} footprint by pdal: {points} points, cells of {cell:.3g}, "
                f"{time.perf_counter() - started:.2f} s")
    return FootprintResult(geometry, points, cell, resolution=metres)


def _read_counts(path: str, corner: Tuple[float, float], shape: Tuple[int, int]):
    """The counts of the raster written by PDAL, north up, checked to be on the grid asked: ``corner`` (left, top), ``shape``."""
    from osgeo import gdal
    dataset = gdal.Open(path)
    if dataset is None:
        raise RuntimeError("the raster of pdal could not be opened")
    try:
        transform = dataset.GetGeoTransform()
        counts = dataset.GetRasterBand(1).ReadAsArray()
    finally:
        dataset = None  # noqa: F841 - closed before its folder is removed (Windows)
    if counts is None:
        raise RuntimeError("the raster of pdal could not be read")
    slack = abs(transform[1]) * 0.01
    if counts.shape != tuple(shape) or abs(transform[0] - corner[0]) > slack or abs(transform[3] - corner[1]) > slack:
        raise RuntimeError(f"the raster of pdal is not on the grid asked: {counts.shape} at {transform[0]}, {transform[3]}")
    return counts
