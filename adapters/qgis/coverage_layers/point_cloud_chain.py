# -*- coding: utf-8 -*-
"""Terrain, heights, buildings and trees of a point cloud file: what PDAL counts, then ``point_cloud_terrain``.

A read of the file by ``pdal``, in its own process, writes grids of 0.5 m (height of the ground, highest point, number
of points...). Two ways in:

- the classes of the file, when the area read holds ground points (class 2);
- without classes (a second read, unless it was asked from the start): the ground is found by ``filters.smrf``, the buildings by their planes, the trees by the
  pulses that go through them.

Measured 2026-12-16 on five tiles of LiDAR HD (IGN) kept apart until the settings were frozen, the gates written before
the run (``scripts/lidar_chain/README.md``): all passed, without classes too. What was not measured: a file that has its
ground but no class of buildings or of vegetation (they are then found as without classes, over the ground of the file).

No QGIS import: the caller gives the file and the area, in metres.
"""
import logging
import math
import os
import shutil
import tempfile
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from . import pdal_cli
from . import point_cloud_terrain as terrain

logger = logging.getLogger(__name__)

AUTO, FROM_CLASSES, WITHOUT_CLASSES = 0, 1, 2

# Cells of one run: 4 km2. Points of one run without classes: filters.smrf holds them all, some 90 bytes each (44 million:
# 3.9 GB).
MAX_AREA_KM2 = 4.0
MAX_POINTS_WITHOUT_CLASSES = 60_000_000
TIMEOUT = 3600.0
NODATA = -9999.0
# The terrain is filled under the buildings and the water, not past the points: up to this many cells from one.
REACH_CELLS = 80

CLASS_GROUND, CLASS_WATER, CLASS_BUILDING = 2, 9, 6


class ChainError(Exception):
    """Nothing could be computed. ``reason`` is one word for the caller, who has the sentences; the text is for the log."""

    def __init__(self, reason: str, text: str = '') -> None:
        super().__init__(text or reason)
        self.reason = reason


@dataclass
class Grid:
    """Cells of :data:`terrain.CELL_METRES`, the first row at the north."""

    left: float
    bottom: float
    columns: int
    rows: int
    cell: float = terrain.CELL_METRES

    @property
    def transform(self) -> Tuple[float, float, float, float, float, float]:
        return (self.left, self.cell, 0.0, self.bottom + self.rows * self.cell, 0.0, -self.cell)

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        return (self.left, self.bottom, self.left + self.columns * self.cell, self.bottom + self.rows * self.cell)


@dataclass
class ChainResult:
    """What was found; arrays on ``grid``."""

    grid: Grid
    ground: Any  # height of the terrain, NaN past the points
    height: Any  # of the highest point over it, NaN where there is no point
    buildings: Any = None  # number of the building of each cell, 0 elsewhere
    trees: Any = None  # number of the tree
    tree_height: Any = None  # height the trees are read in
    points: int = 0
    ground_from_classes: bool = False
    buildings_from_classes: bool = False
    trees_from_classes: bool = False
    single_return: bool = False  # no pulse came back twice: nothing tells a tree from a roof
    canceled: bool = False


def plan_grid(bounds: Tuple[float, float, float, float]) -> Grid:
    """The cells covering ``bounds`` (xmin, ymin, xmax, ymax, in metres), on the multiples of a cell."""
    cell = terrain.CELL_METRES
    if not all(math.isfinite(value) for value in bounds) or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise ChainError('area')
    if (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]) > MAX_AREA_KM2 * 1e6 * 1.02:  # a tile of 2 km and its rim
        raise ChainError('too_large')
    left, bottom = math.floor(bounds[0] / cell + 1e-6), math.floor(bounds[1] / cell + 1e-6)
    right, top = math.ceil(bounds[2] / cell - 1e-6), math.ceil(bounds[3] / cell - 1e-6)
    return Grid(left * cell, bottom * cell, max(1, right - left), max(1, top - bottom))


def stages(source: str, grid: Grid, folder: str, classes: bool) -> List[dict]:
    """The pipeline of one read, its grids in ``folder``."""
    read = pdal_cli.read_stages(source, grid.bounds)
    if not pdal_cli.is_remote_source(source):
        read[0].pop('threads', None)  # counted by cell: the order of the points does not matter

    def grid_of(name: str, kind: str, where: str = '', data_type: str = 'uint32') -> dict:
        stage = {'type': 'writers.gdal', 'filename': os.path.join(folder, name + '.tif'), 'resolution': grid.cell,
                 'binmode': True, 'output_type': kind, 'data_type': data_type,
                 'nodata': NODATA if data_type == 'float32' else 0,
                 'origin_x': grid.left, 'origin_y': grid.bottom, 'width': grid.columns, 'height': grid.rows}
        if where:
            stage['where'] = where
        return stage

    # ReturnNumber 0: the virtual points IGN adds over the water and under the bridges.
    kept = 'ReturnNumber > 0'
    ground = f'Classification == {CLASS_GROUND}'
    if classes:
        kept += ' && Classification != 7 && Classification != 18 && Classification < 64'  # noise, and what is no class
        ground += f' || Classification == {CLASS_WATER}'
    read.append({'type': 'filters.expression', 'expression': kept})
    if not classes:
        smrf = {key: value for key, value in terrain.SMRF.items()}
        read += [{'type': 'filters.assign', 'value': 'Classification = 0'}, dict(smrf, type='filters.smrf')]
    read += [grid_of('ground', 'mean', ground, 'float32'), grid_of('top', 'max', data_type='float32'),
             grid_of('points', 'count'), grid_of('several', 'count', 'NumberOfReturns > 1')]
    if classes:
        read += [grid_of('ground_points', 'count', ground),
                 grid_of('building', 'count', f'Classification == {CLASS_BUILDING}'),
                 grid_of('vegetation', 'max', 'Classification >= 3 && Classification <= 5', 'float32')]
    return read


def _band(folder: str, name: str, grid: Grid) -> Any:
    """A grid PDAL wrote, checked to be where it was asked; NaN (heights) or 0 (counts) where there is no point."""
    from osgeo import gdal
    path = os.path.join(folder, name + '.tif')
    try:
        dataset = gdal.Open(path) if os.path.exists(path) else None
        if dataset is None:
            raise ChainError('pdal', f'{name}: not written')
        transform, values = dataset.GetGeoTransform(), dataset.GetRasterBand(1).ReadAsArray()
    except RuntimeError as exc:  # GDAL exceptions turned on
        raise ChainError('pdal', f'{name}: {exc}') from exc
    finally:
        dataset = None  # noqa: F841 - closed before its folder is removed (Windows)
    wanted = grid.transform
    if values is None or values.shape != (grid.rows, grid.columns) \
            or max(abs(transform[0] - wanted[0]), abs(transform[3] - wanted[3])) > grid.cell * 0.01:
        raise ChainError('pdal', f'{name}: not on the grid asked')
    if values.dtype.kind == 'f':
        values = values.astype(np.float32)
        values[values <= NODATA] = np.nan
    return values


def _run(source: str, grid: Grid, classes: bool, is_canceled: Optional[Callable[[], bool]]) -> Optional[Dict[str, Any]]:
    """The grids of one read by name; None when it was canceled."""
    folder = tempfile.mkdtemp(prefix='fm5_chain_')
    try:
        try:
            pipeline = stages(source, grid, folder, classes)
        except ValueError as exc:
            raise ChainError('format', str(exc)) from exc
        done, message = pdal_cli.run_pipeline(pipeline, timeout=TIMEOUT, is_canceled=is_canceled)
        if not done:
            if is_canceled is not None and is_canceled():
                return None
            raise ChainError('timeout' if message == 'timeout' else 'pdal', message)
        names = ['ground', 'top', 'points', 'several'] + (['ground_points', 'building', 'vegetation'] if classes else [])
        return {name: _band(folder, name, grid) for name in names}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def has_ground(grids: Dict[str, Any]) -> bool:
    """Whether the classes of the file hold its ground."""
    return int(grids['ground_points'].sum()) >= max(1.0, terrain.GROUND_SHARE * int(grids['points'].sum()))


def compute(source: str, bounds: Tuple[float, float, float, float], way: int = AUTO, expected_points: float = 0.0,
            want_buildings: bool = True, want_trees: bool = True, least_building: float = 20.0,
            least_tree: float = terrain.TREE_HEIGHT, is_canceled: Optional[Callable[[], bool]] = None,
            on_step: Optional[Callable[[str], None]] = None) -> ChainResult:
    """Read ``source`` over ``bounds`` (metres) and find what is asked.

    Args:
        way: AUTO (the classes when the file has its ground), FROM_CLASSES or WITHOUT_CLASSES.
        expected_points: Points of the area, as far as the caller knows: too many are not read without classes.
        on_step: Told 'classes', 'ground' (a second read, or the only one), 'buildings', 'trees' before each step.

    Raises:
        ChainError: ``area``, ``too_large``, ``too_many_points``, ``format``, ``pdal``, ``timeout``, ``empty`` (no point
            with a return number), ``no_ground``.
    """
    step = on_step or (lambda name: None)
    grid = plan_grid(bounds)
    grids = None
    classes = way != WITHOUT_CLASSES
    if classes:
        step('classes')
        grids = _run(source, grid, True, is_canceled)
        if grids is None:
            return ChainResult(grid, None, None, canceled=True)
        if not int(grids['points'].sum()):
            raise ChainError('empty')
        expected_points = float(grids['points'].sum())
        if not has_ground(grids):
            if way == FROM_CLASSES:
                raise ChainError('no_ground')
            classes = False
    if not classes:
        if expected_points > MAX_POINTS_WITHOUT_CLASSES:
            raise ChainError('too_many_points')
        step('ground')
        grids = _run(source, grid, False, is_canceled)
        if grids is None:
            return ChainResult(grid, None, None, canceled=True)
        if not int(grids['points'].sum()):
            raise ChainError('empty')
    if not np.isfinite(grids['ground']).any():
        raise ChainError('no_ground')
    return _found(grid, grids, classes, want_buildings, want_trees, least_building, least_tree, is_canceled, step)


def _found(grid: Grid, grids: Dict[str, Any], classes: bool, want_buildings: bool, want_trees: bool, least_building: float,
           least_tree: float, is_canceled: Optional[Callable[[], bool]], step: Callable[[str], None]) -> ChainResult:
    from .geometry_tools import dilate_mask, shrink_back
    points, several = grids['points'].astype(np.float64), grids['several'].astype(np.float64)
    ground, top = terrain.filled(grids['ground']), grids['top']
    height = top - ground
    result = ChainResult(grid, np.where(terrain.box_sum(points > 0, REACH_CELLS) > 0, ground, np.nan), height,
                         points=int(points.sum()), ground_from_classes=classes, single_return=not several.any())
    stop = is_canceled or (lambda: False)
    by_class = classes and bool(grids['building'].any())
    by_vegetation = classes and bool(np.isfinite(grids['vegetation']).any())
    roofs = None
    if (want_buildings or (want_trees and not by_vegetation)) and not stop():
        step('buildings')
        if by_class:
            occupied = grids['building'] > 0
            roofs = shrink_back(dilate_mask(occupied), occupied)
        else:
            roofs = terrain.roofs(height, top, points, several, grid.cell, least_building)
        if want_buildings and not stop():
            numbers = terrain.patches(roofs)
            (cells,) = terrain.shares(numbers)
            kept = cells * grid.cell ** 2 >= least_building
            kept[0] = False
            result.buildings = np.where(kept[numbers], numbers, 0)
            result.buildings_from_classes = by_class
    if want_trees and not stop():
        step('trees')
        if by_vegetation:
            result.tree_height = grids['vegetation'] - ground
            result.trees = terrain.trees(result.tree_height, np.isfinite(result.tree_height), grid.cell, least_tree)
        else:
            result.tree_height = height
            result.trees = terrain.trees(height, ~roofs, grid.cell, least_tree, points, several, roofs)
        result.trees_from_classes = by_vegetation
    result.canceled = stop()
    return result


def objects(labels: Any, height: Any, grid: Grid) -> List[Tuple[List[bytes], float, float, float]]:
    """``(polygons as WKB, area in m2, highest, median height)`` of each number of ``labels``, the largest height first."""
    flat = np.asarray(labels).ravel()
    order = np.argsort(flat, kind='stable')
    numbers, starts = np.unique(flat[order], return_index=True)
    heights = np.asarray(height, dtype=np.float64).ravel()[order]
    parts: Dict[int, List[bytes]] = {}
    for number, wkb in terrain.patch_polygons(labels, grid.transform):
        parts.setdefault(int(number), []).append(wkb)
    found = []
    ends = starts[1:].tolist() + [len(flat)]  # plain numbers: QGIS 3.28 refuses a feature holding one of numpy
    for number, start, end in zip(numbers.tolist(), starts.tolist(), ends):
        if not number or number not in parts:
            continue
        values = heights[start:end]
        values = values[np.isfinite(values)]
        found.append((parts[number], (end - start) * grid.cell ** 2, float(values.max()) if len(values) else math.nan,
                      float(np.median(values)) if len(values) else math.nan))
    return sorted(found, key=lambda item: -item[2] if item[2] == item[2] else math.inf)


def _driver(extension: str) -> str:
    """Name of the GDAL driver that writes a raster of this extension."""
    from osgeo import gdal
    known = {'': 'GTiff', 'tif': 'GTiff', 'tiff': 'GTiff', 'img': 'HFA', 'asc': 'AAIGrid'}
    if extension in known:
        return known[extension]
    for index in range(gdal.GetDriverCount()):
        driver = gdal.GetDriver(index)
        data = driver.GetMetadata() or {}
        if data.get('DCAP_RASTER') and (data.get('DCAP_CREATECOPY') or data.get('DCAP_CREATE')) \
                and driver.ShortName != 'VRT' and extension in (data.get('DMD_EXTENSIONS') or '').lower().split():
            return driver.ShortName  # a VRT would only point at the memory of this run
    raise ChainError('write', f'no format for .{extension}')


def write_grid(path: str, values: Any, grid: Grid, wkt: str) -> None:
    """``values`` (NaN: no data) as a compressed raster, its format after the name of the file."""
    from osgeo import gdal
    kind = _driver(os.path.splitext(path)[1].lower().lstrip('.'))
    memory = gdal.GetDriverByName('MEM').Create('', grid.columns, grid.rows, 1, gdal.GDT_Float32)
    memory.SetGeoTransform(list(grid.transform))
    if wkt:
        memory.SetProjection(wkt)
    band = memory.GetRasterBand(1)
    band.SetNoDataValue(NODATA)
    band.WriteArray(np.where(np.isfinite(values), values, NODATA).astype(np.float32))
    options = ['COMPRESS=DEFLATE', 'PREDICTOR=3', 'TILED=YES'] if kind == 'GTiff' else []
    copy = gdal.GetDriverByName(kind).CreateCopy(path, memory, options=options)
    if copy is None:
        raise ChainError('write', path)
    copy = None  # noqa: F841 - written when it is closed
