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

:func:`class_footprint_by_pdal` returns None whenever it does not apply (no PDAL, a
remote or virtual cloud, a filter on the layer, a grid too large, a failed run): the
caller then reads through QGIS as before.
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
# Seconds given to pdal before QGIS reads the cloud instead (a tile of 28 M points: 14 s on a busy machine).
PDAL_TIMEOUT = 90.0
# Empty cells kept around the points, for the closing.
MARGIN_CELLS = 4


def aligned_grid(xmin: float, ymin: float, xmax: float, ymax: float, cell: float) -> Tuple[float, float, int, int]:
    """``(left, bottom, columns, rows)`` of the cells covering an extent, on the multiples of ``cell``.

    The clicked objects are read on the same multiples (``point_cloud_objects.object_window``):
    an area measured on a grid half a cell off differs by 10 to 20 % on a small object.
    """
    left = (math.floor(xmin / cell) - MARGIN_CELLS) * cell
    bottom = (math.floor(ymin / cell) - MARGIN_CELLS) * cell
    columns = int(math.floor(xmax / cell) - math.floor(xmin / cell)) + 1 + 2 * MARGIN_CELLS
    rows = int(math.floor(ymax / cell) - math.floor(ymin / cell)) + 1 + 2 * MARGIN_CELLS
    return left, bottom, columns, rows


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


def _usable_source(layer: Any, base_subset: str) -> str:
    """The local file of ``layer`` PDAL can read whole, '' when QGIS must read it."""
    from . import pdal_cli
    if (base_subset or '').strip():
        return ''  # a QGIS expression: PDAL has its own language
    source = layer.source() or ''
    if pdal_cli.is_remote_source(source) or not os.path.isfile(source):
        return ''
    try:
        pdal_cli.reader_for(source)
    except ValueError:
        return ''
    return source if pdal_cli.is_available() else ''


def class_footprint_by_pdal(layer: Any, code: int, base_subset: str = '', metres: float = CELL_METRES) -> Optional[Any]:
    """:class:`point_cloud_footprint.FootprintResult` of the class ``code`` of ``layer``; None when QGIS must read it."""
    from . import pdal_cli
    from .geometry_tools import dilate_mask, mask_to_geometry, shrink_back
    from .point_cloud_footprint import MAX_GRID_CELLS, FootprintResult, layer_resolution
    source = _usable_source(layer, base_subset)
    if not source:
        return None
    cell = layer_resolution(metres, layer.crs())
    extent = layer.extent()
    grid = aligned_grid(extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum(), cell)
    left, bottom, columns, rows = grid
    if columns * rows > MAX_GRID_CELLS + 2 * MARGIN_CELLS * (columns + rows):
        return None
    started = time.perf_counter()
    folder = tempfile.mkdtemp(prefix='fm5_cells_')
    try:
        target = os.path.join(folder, 'cells.tif')
        done, message = pdal_cli.run_pipeline(count_stages(source, code, grid, cell, target), timeout=PDAL_TIMEOUT)
        if not done:
            logger.warning(f"[FM5] class {int(code)} not counted by pdal, read by QGIS instead: {message[:300]}")
            return None
        counts = _read_counts(target)
    except Exception as exc:  # noqa: BLE001 - QGIS reads the cloud instead
        logger.warning(f"[FM5] class {int(code)} not counted by pdal, read by QGIS instead: {exc}", exc_info=True)
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    occupied = counts > 0
    mask = shrink_back(dilate_mask(occupied, CLOSE_CELLS), occupied, CLOSE_CELLS)
    geometry = mask_to_geometry(mask, (left, cell, 0.0, bottom + rows * cell, 0.0, -cell), layer.crs().toWkt(),
                                simplify_tolerance=cell * 0.5)
    points = int(counts.sum())
    logger.info(f"⏱ [FM5] point cloud class {int(code)} footprint by pdal: {points} points, cells of {cell:.3g}, "
                f"{time.perf_counter() - started:.2f} s")
    return FootprintResult(geometry, points, cell, resolution=float(metres))


def _read_counts(path: str):
    """The counts of the raster written by PDAL, north up."""
    from osgeo import gdal
    dataset = gdal.Open(path)
    if dataset is None:
        raise RuntimeError("the raster of pdal could not be opened")
    counts = dataset.GetRasterBand(1).ReadAsArray()
    dataset = None  # noqa: F841 - closed before its folder is removed (Windows)
    if counts is None:
        raise RuntimeError("the raster of pdal could not be read")
    return counts
