# -*- coding: utf-8 -*-
"""Ground, heights, buildings and trees of a point cloud, from grids PDAL counts in one read. No model.

numpy and GDAL only (QGIS ships neither scipy nor scikit-image everywhere), no QGIS import: the grids are arrays,
first row at the north, NaN where nothing is known.
"""
import math
from typing import Any, List, Sequence, Tuple

import numpy as np

CELL_METRES = 0.5
# filters.smrf (PDAL), in metres: a window of 40 takes the large halls away, at a slope of 0.1.
SMRF = {'cell': 1.0, 'window': 40.0, 'slope': 0.1, 'scalar': 0.5, 'threshold': 0.5}
# The classes of the file are used when they hold at least this part of the points.
GROUND_SHARE = 0.01

# Buildings, in metres (the window is in cells).
BUILDING_HEIGHT = 2.5
ROOF_ROUGHNESS = 0.15
ROOF_RETURNS = 0.25  # part of the points whose pulse came back more than once: 0.1 on a roof, 0.5 in a crown
EDGE_RETURNS = 0.85
EDGE_CELLS = 4
CORE_SHARE = 0.4
THICK_SHARE = 0.55
ROOF_CORE_AREA = 10.0

# Trees, in metres.
TREE_BLUR_CELLS = 1.0
CROWN_BASE, CROWN_SLOPE = 2.0, 0.15  # a summit under a higher one nearer than base + slope * height belongs to it
TREE_HEIGHT, TREE_AREA = 3.0, 2.0  # the least height (m) and crown (m2) of a tree
WOOD_HEIGHT = 2.0  # what is lower belongs to no crown
# Without classes, what stands up and is no building is also a car, a wall, the rim of a roof: a crown lets pulses through
# and does not hold to a building.
CROWN_RETURNS = 0.3
CROWN_BESIDE = 0.5


# === Windows ===

def box_sum(values: Any, radius: int) -> Any:
    """Sum of ``values`` in the square window of ``2 radius + 1`` cells around each cell, what is past the grid left out."""
    grid = np.asarray(values, dtype=np.float64)
    for axis in (0, 1):
        size = grid.shape[axis]
        total = np.concatenate([np.zeros_like(np.take(grid, [0], axis)), np.cumsum(grid, axis=axis)], axis=axis)
        places = np.arange(size)
        grid = np.take(total, np.minimum(places + radius + 1, size), axis) - np.take(total, np.maximum(places - radius, 0), axis)
    return grid


def blur(values: Any, sigma: float) -> Any:
    """Gaussian blur, the edges repeated."""
    grid = np.asarray(values, dtype=np.float32)
    if sigma <= 0:
        return grid
    radius = int(np.ceil(3 * sigma))
    weights = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    weights = (weights / weights.sum()).astype(np.float32)
    for _ in range(2):
        padded = np.pad(grid, ((radius, radius), (0, 0)), mode='edge')
        total = np.zeros_like(grid)
        for step, weight in enumerate(weights):
            total += weight * padded[step:step + grid.shape[0]]
        grid = total.T
    return grid


# === Buildings ===

def roughness(surface: Any, wanted: Any, radius: int = 2) -> Any:
    """Standard deviation, in map units, of the cells of ``surface`` around the plane that fits their window best.

    A roof, flat or pitched, is a plane a few cells wide; a crown is not. Read for the cells of ``wanted`` only,
    over the known cells of their window (NaN with fewer than half of them).
    """
    surface = np.asarray(surface, dtype=np.float64)
    known = np.isfinite(surface)
    level = float(surface[known].mean()) if known.any() else 0.0
    z = np.where(known, surface - level, 0.0)
    rows, columns = np.indices(surface.shape, dtype=np.float64)
    w = known.astype(np.float64)
    at = np.asarray(wanted, dtype=bool) & known
    n, sx, sy, sz = (box_sum(v, radius)[at] for v in (w, w * columns, w * rows, z))
    sxx, syy, sxy = (box_sum(v, radius)[at] for v in (w * columns * columns, w * rows * rows, w * columns * rows))
    sxz, syz, szz = (box_sum(v, radius)[at] for v in (z * columns, z * rows, z * z))
    # Moments about the mean of the window: small numbers, and the constant of the plane drops out.
    cxx, cyy, cxy = sxx - sx * sx / n, syy - sy * sy / n, sxy - sx * sy / n
    cxz, cyz, czz = sxz - sx * sz / n, syz - sy * sz / n, szz - sz * sz / n
    determinant = cxx * cyy - cxy * cxy
    sound = determinant > 1e-6
    safe = np.where(sound, determinant, 1.0)
    a, b = (cxz * cyy - cyz * cxy) / safe, (cyz * cxx - cxz * cxy) / safe
    left = np.clip(czz - a * cxz - b * cyz, 0.0, None)
    result = np.full(surface.shape, np.nan, dtype=np.float32)
    enough = sound & (n >= (2 * radius + 1) ** 2 / 2.0)
    result[at] = np.where(enough, np.sqrt(left / np.maximum(n, 1.0)), np.nan)
    return result


# === Trees ===

def climb(height: Any, wooded: Any) -> Any:
    """Index (flat) of the summit each cell of ``wooded`` reaches by its highest neighbour, step by step; -1 elsewhere.

    The patch of a summit is its watershed, without a queue: every cell points to the highest of its eight
    neighbours and the pointers are followed by doubling.
    """
    height = np.where(wooded, np.asarray(height, dtype=np.float32), -np.inf)
    rows, columns = height.shape
    best = height.copy()
    target = np.arange(rows * columns).reshape(rows, columns)
    flat = target.copy()
    padded = np.pad(height, 1, constant_values=-np.inf)
    places = np.pad(flat, 1, constant_values=-1)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if not (dy or dx):
                continue
            window = (slice(1 + dy, 1 + dy + rows), slice(1 + dx, 1 + dx + columns))
            value, place = padded[window], places[window]
            higher = (value > best) | ((value == best) & (place > target) & np.isfinite(value))  # a flat top has one summit
            best = np.where(higher, value, best)
            target = np.where(higher, place, target)
    return np.where(wooded, follow(target.ravel()).reshape(rows, columns), -1)


def follow(pointers: Any) -> Any:
    """Where each pointer ends, for pointers without a loop."""
    while True:
        further = pointers[pointers]
        if np.array_equal(further, pointers):
            return pointers
        pointers = further


def merge_summits(height: Any, labels: Any, cell: float) -> Any:
    """The patches of :func:`climb`, those of a summit too near a higher one given to the highest near it.

    Too near: ``CROWN_BASE + CROWN_SLOPE * height`` metres, the height being that of the lower summit. ``cell`` in metres.
    """
    rows, columns = labels.shape
    inside = labels >= 0
    summits = np.unique(labels[inside])
    if not len(summits):
        return labels
    tops = np.asarray(height, dtype=np.float32).ravel()[summits]
    reach = np.maximum(1.0, (CROWN_BASE + CROWN_SLOPE * tops) / cell)
    widest = int(math.ceil(float(reach.max())))
    level = np.full((rows + 2 * widest, columns + 2 * widest), -np.inf, dtype=np.float32)
    y, x = summits // columns + widest, summits % columns + widest
    level[y, x] = tops
    order = np.full(level.shape, -1, dtype=np.int64)
    order[y, x] = np.arange(len(summits))
    best, goal = tops.copy(), np.arange(len(summits))
    for dy in range(-widest, widest + 1):
        for dx in range(-widest, widest + 1):
            distance = math.hypot(dy, dx)
            if not distance or distance > widest:
                continue
            value, place = level[y + dy, x + dx], order[y + dy, x + dx]
            higher = (distance <= reach) & ((value > best) | ((value == best) & (place > goal)))
            best, goal = np.where(higher, value, best), np.where(higher, place, goal)
    goal = follow(goal)
    merged = labels.copy()
    merged[inside] = summits[goal[np.searchsorted(summits, labels[inside])]]
    return merged


def crowns(height: Any, wooded: Any, cell: float) -> Any:
    """Crown of each cell (1, 2, 3...), 0 outside ``wooded``; ``height`` above the ground and ``cell`` in metres."""
    wooded = np.asarray(wooded, dtype=bool) & np.isfinite(height)
    smooth = blur(np.where(wooded, height, 0.0), TREE_BLUR_CELLS)
    labels = merge_summits(smooth, climb(smooth, wooded), cell)
    _, numbers = np.unique(labels, return_inverse=True)
    numbers = np.asarray(numbers).reshape(labels.shape)
    return numbers if (labels < 0).any() else numbers + 1  # -1 sorts first: it is the number 0


# === Patches (GDAL) ===

def _memory(array: Any, kind: int, transform: Sequence[float] = (0.0, 1.0, 0.0, 0.0, 0.0, 1.0)) -> Any:
    from osgeo import gdal
    dataset = gdal.GetDriverByName('MEM').Create('', int(array.shape[1]), int(array.shape[0]), 1, kind)
    dataset.SetGeoTransform([float(v) for v in transform])
    dataset.GetRasterBand(1).WriteArray(array)
    return dataset


def filled(values: Any) -> Any:
    """The unknown cells of a grid given the value of the known ones around them (GDAL FillNodata); NaN when none is known."""
    from osgeo import gdal
    known = np.isfinite(values)
    if known.all() or not known.any():
        return np.asarray(values, dtype=np.float32)
    data = _memory(np.where(known, values, 0.0).astype(np.float32), gdal.GDT_Float32)
    mask = _memory(known.astype(np.uint8), gdal.GDT_Byte)
    gdal.FillNodata(data.GetRasterBand(1), mask.GetRasterBand(1), float(max(values.shape)), 0)
    return data.GetRasterBand(1).ReadAsArray()


def patch_polygons(labels: Any, transform: Sequence[float]) -> List[Tuple[int, bytes]]:
    """``(label, WKB)`` of each patch of equal, non zero, ``labels`` (cells joined by their sides)."""
    from osgeo import gdal, ogr
    grid = np.ascontiguousarray(np.asarray(labels).astype(np.int32))
    if not grid.any():
        return []
    source = _memory(grid, gdal.GDT_Int32, transform)
    driver = ogr.GetDriverByName('Memory') or ogr.GetDriverByName('MEM')
    vector = driver.CreateDataSource('patches')
    layer = vector.CreateLayer('patches', None, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('v', ogr.OFTInteger))
    band = source.GetRasterBand(1)
    gdal.Polygonize(band, band, layer, 0, [], callback=None)
    return [(feature.GetField(0), bytes(feature.GetGeometryRef().ExportToWkb())) for feature in layer]


def patches(mask: Any, fill: bool = False) -> Any:
    """Number (1, 2, 3...) of the patch of each true cell, 0 elsewhere; with ``fill`` the holes belong to their patch."""
    from osgeo import gdal, ogr
    mask = np.asarray(mask, dtype=bool)
    vector = (ogr.GetDriverByName('Memory') or ogr.GetDriverByName('MEM')).CreateDataSource('patches')
    layer = vector.CreateLayer('patches', None, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('v', ogr.OFTInteger))
    found = []
    for _, wkb in patch_polygons(mask, (0.0, 1.0, 0.0, 0.0, 0.0, 1.0)):
        polygon = ogr.CreateGeometryFromWkb(wkb)
        if fill and polygon.GetGeometryCount() > 1:
            outline = ogr.Geometry(ogr.wkbPolygon)
            outline.AddGeometry(polygon.GetGeometryRef(0))
            polygon = outline
        found.append((polygon.GetArea(), polygon))
    for number, (_, polygon) in enumerate(sorted(found, key=lambda item: -item[0]), 1):  # a patch in a hole is written last
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetField(0, number)
        feature.SetGeometry(polygon)
        layer.CreateFeature(feature)
    target = _memory(np.zeros(mask.shape, dtype=np.int32), gdal.GDT_Int32)
    if found:
        gdal.RasterizeLayer(target, [1], layer, options=['ATTRIBUTE=v'])
    return target.GetRasterBand(1).ReadAsArray()


def shares(labels: Any, *grids: Any) -> Tuple[Any, ...]:
    """Cells of each patch (index 0: outside), then the mean of each of ``grids`` over it."""
    flat = np.asarray(labels).ravel()
    cells = np.bincount(flat).astype(np.float64)
    return (cells,) + tuple(np.bincount(flat, weights=np.asarray(grid, dtype=np.float64).ravel(), minlength=len(cells))
                            / np.maximum(cells, 1.0) for grid in grids)


# === The chain ===

def roofs(height: Any, surface: Any, points: Any, several: Any, cell: float, least: float = 20.0) -> Any:
    """Cells of the buildings of a cloud without classes: high, plane, and whose pulses came back once.

    Args:
        height, surface: Above the ground, and as read, in metres; NaN where unknown.
        points, several: Points of each cell, those of a pulse that came back more than once.
        cell: Cell in metres.
        least: Least area of a building, in m2.
    """
    from .geometry_tools import dilate_mask, erode_mask, open_mask
    high = np.nan_to_num(height) > BUILDING_HEIGHT
    rough = np.nan_to_num(roughness(surface, high, 1), nan=np.inf)
    near = box_sum(several, 1) / np.maximum(box_sum(points, 1), 1.0)
    core = high & (rough < ROOF_ROUGHNESS) & (box_sum(several, 2) / np.maximum(box_sum(points, 2), 1.0) < ROOF_RETURNS)
    numbers = patches(core)
    (cells,) = shares(numbers)
    cells[0] = 0
    grown = cells[numbers] * cell * cell >= ROOF_CORE_AREA
    edges = high & (near < EDGE_RETURNS)
    for _ in range(EDGE_CELLS):  # the rim of a roof is rough, and seen with the ground beside it
        grown = grown | (dilate_mask(grown) & edges)
    grown = patches(grown | erode_mask(dilate_mask(grown)), fill=True) > 0
    numbers = patches(open_mask(grown))
    cells, plane, thick = shares(numbers, core, erode_mask(numbers > 0, 2))
    kept = (cells * cell * cell >= least) & (plane >= CORE_SHARE) & (thick >= THICK_SHARE)
    kept[0] = False
    return kept[numbers]


def trees(height: Any, wooded: Any, cell: float, least: float = TREE_HEIGHT, points: Any = None, several: Any = None,
          buildings: Any = None) -> Any:
    """Number (1, 2, 3...) of the tree of each cell, 0 elsewhere.

    Args:
        height: Of the vegetation above the ground, in metres; NaN where there is none.
        wooded: Cells that may belong to a tree.
        least: Least height of a tree, in metres.
        points, several, buildings: For a cloud without classes: points of each cell, those of a pulse that came back
            more than once, cells of the buildings. Without them every crown is kept.
    """
    from .geometry_tools import dilate_mask
    numbers = crowns(height, np.asarray(wooded, dtype=bool) & (np.nan_to_num(height) > WOOD_HEIGHT), cell)
    flat = numbers.ravel()
    cells = np.bincount(flat)
    tops = np.zeros(len(cells), dtype=np.float32)
    np.maximum.at(tops, flat, np.nan_to_num(np.asarray(height, dtype=np.float32)).ravel())
    kept = (cells * cell * cell >= TREE_AREA) & (tops >= least)
    if points is not None:
        _, hit, through = shares(numbers, points, several)
        kept &= through >= CROWN_RETURNS * hit
        kept &= shares(numbers, dilate_mask(buildings, 2))[1] < CROWN_BESIDE
    kept[0] = False
    order = np.zeros(len(cells), dtype=np.int64)
    order[kept] = np.arange(1, int(kept.sum()) + 1)
    return order[numbers]
