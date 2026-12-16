# -*- coding: utf-8 -*-
"""Objects of a class (buildings, pools, greenhouses...) found on a raster by FLAIR, without a click.

The raster is drawn as on the map, in tiles of 512 pixels of 20 cm whose middle is kept, each pixel gets its
class (:mod:`flair_model`), and the patches of the classes asked become polygons: opened by one cell, holes
filled, those under a least area left out (as measured in ``scripts/flair_weights_bench.py``).

IGN hides the sensitive sites of its orthophotos under a mosaic of plain blocks, which the model takes for
anything: 42 ha of a site of Saint-Médard came out as a building. :func:`hidden_cells` finds it and nothing is
drawn there.

The planning, the assembly and the mosaic are plain numpy, testable without QGIS.
"""
import logging
import math
from dataclasses import dataclass
from typing import Any, Callable, Iterator, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# Pixels left out on each side of a tile: the model sees what is around the pixels it keeps.
MARGIN = 64
# Least area of an object in square metres, and that of the pools (8 m2: a small one is 3 x 3 m).
MIN_AREA = 20.0
POOL_MIN_AREA = 8.0
# Cells of 20 cm a run holds at most (a byte each): 16 km2, about a quarter of an hour.
MAX_CELLS = 400000000
NOT_READ = 255  # a cell outside the raster, or whose tile could not be drawn

# The mosaic of IGN. A pixel is plain when it differs from the next ones by 1 at most; a block of 16 pixels is when
# 6 of 10 are; a mosaic is at least 1 ha of such blocks whose colours jump from one to the next (a calm water does
# not). On the six zones of the bench: 42 ha for the hidden site, 0.8 ha at most elsewhere, without a jump.
HIDDEN_BLOCK = 16
HIDDEN_SHARE = 0.6
HIDDEN_AREA = 10000.0
HIDDEN_JUMP = 6.0
# Blocks a mosaic is wide around its middle at least, on each side: the search starts there, not in every small patch.
HIDDEN_CORE = 6
# A raster of larger cells drawn in cells of 20 cm is made of plain blocks everywhere: nothing can be told there.
HIDDEN_MAX_CELL = 0.3


@dataclass(frozen=True)
class DetectionGrid:
    """Cells of the run over an area, north up: ``left``, ``top`` and ``cell`` in map units."""
    left: float
    top: float
    cell: float
    columns: int
    rows: int

    @property
    def geotransform(self) -> Tuple[float, float, float, float, float, float]:
        return (self.left, self.cell, 0.0, self.top, 0.0, -self.cell)

    def tiles(self, size: int, margin: int = MARGIN) -> Iterator[Tuple[int, int]]:
        """``(row, column)`` of the first cell each tile keeps; its image starts ``margin`` cells before."""
        step = size - 2 * margin
        for row in range(0, self.rows, step):
            for column in range(0, self.columns, step):
                yield row, column

    def count(self, size: int, margin: int = MARGIN) -> int:
        step = size - 2 * margin
        return math.ceil(self.rows / step) * math.ceil(self.columns / step)


def plan_grid(bounds: Tuple[float, float, float, float], cell: float) -> DetectionGrid:
    """The grid of ``(xmin, ymin, xmax, ymax)``, from its top left corner.

    Raises:
        ValueError: For an empty area, or one of more than :data:`MAX_CELLS` cells.
    """
    xmin, ymin, xmax, ymax = bounds
    if not (math.isfinite(xmin + ymin + xmax + ymax) and xmax > xmin and ymax > ymin and cell > 0):
        raise ValueError('the area is empty')
    columns, rows = math.ceil((xmax - xmin) / cell - 1e-6), math.ceil((ymax - ymin) / cell - 1e-6)
    if columns * rows > MAX_CELLS:
        raise ValueError(f'the area holds {columns * rows / 1e6:.0f} million cells, {MAX_CELLS / 1e6:.0f} at most')
    return DetectionGrid(xmin, ymax, cell, max(1, columns), max(1, rows))


def fill_outside(image: Any, row: int, column: int, rows: int, columns: int) -> Any:
    """``image`` (its first pixel at ``(row, column)`` of a raster of ``rows`` x ``columns`` cells), what lies past the
    raster replaced by its mirror: a black band would be read as something."""
    import numpy as np
    height, width = image.shape[:2]
    top, left = max(0, -row), max(0, -column)
    bottom, right = min(height, rows - row), min(width, columns - column)
    if (top, left, bottom, right) == (0, 0, height, width) or bottom <= top or right <= left:
        return image
    inside = image[top:bottom, left:right]
    mode = 'reflect' if min(inside.shape[:2]) > 1 else 'edge'
    return np.pad(inside, ((top, height - bottom), (left, width - right), (0, 0)), mode)


def plain_share(image: Any, block: int = HIDDEN_BLOCK) -> Tuple[Any, Any]:
    """``(share, mean)`` of each block of an image: plain pixels from 0 to 1, and its mean colour."""
    import numpy as np
    pixels = np.asarray(image, dtype=np.int16)
    plain = np.zeros(pixels.shape[:2], dtype=bool)
    plain[:-1, :-1] = ((np.abs(pixels[:-1, 1:] - pixels[:-1, :-1]).max(axis=2) <= 1)
                       & (np.abs(pixels[1:, :-1] - pixels[:-1, :-1]).max(axis=2) <= 1))
    rows, columns = pixels.shape[0] // block, pixels.shape[1] // block
    cut = (rows, block, columns, block)
    return (plain[:rows * block, :columns * block].reshape(cut).mean(axis=(1, 3)),
            pixels[:rows * block, :columns * block].reshape(cut + (3,)).mean(axis=(1, 3)))


def hidden_cells(share: Any, mean: Any, block_metres: float) -> Any:
    """Blocks under a mosaic, from the :func:`plain_share` of the whole run."""
    import numpy as np
    from .geometry_tools import dilate_mask, erode_mask
    from .raster_adapter import flood_fill
    plain = erode_mask(dilate_mask(share > HIDDEN_SHARE, 2), 2) | (share > HIDDEN_SHARE)
    hidden, least = np.zeros_like(plain), HIDDEN_AREA / block_metres ** 2
    if plain.sum() < least:
        return hidden
    across = np.abs(np.diff(mean, axis=1)).max(axis=2)
    cores = erode_mask(plain, HIDDEN_CORE)
    while True:
        seeds = np.argwhere(cores)
        if not len(seeds):
            return hidden
        patch = flood_fill(plain, [tuple(seeds[0])])
        cores &= ~patch
        if patch.sum() >= least:
            pairs = patch[:, 1:] & patch[:, :-1]
            if pairs.any() and float(across[pairs].mean()) >= HIDDEN_JUMP:
                hidden |= dilate_mask(patch, 1)


@dataclass
class ClassRaster:
    """What a run read: the class of each cell, the tiles that failed, the part under a mosaic."""
    classes: Any
    grid: DetectionGrid
    tiles: int = 0
    failed: int = 0
    error: str = ''
    hidden_share: float = 0.0
    canceled: bool = False


def classify(model: Any, read: Callable[[float, float, float, int], Any], grid: DetectionGrid, metres: float,
             look_for_hidden: bool = True, is_canceled: Callable[[], bool] = lambda: False,
             progress: Optional[Callable[[float], None]] = None) -> ClassRaster:
    """The class of every cell of ``grid``.

    Args:
        model: ``input_size`` and ``classify(rgb)`` (:class:`flair_model.FlairProvider`).
        read: ``(x_min, y_max, cell, size) -> rgb``: the raster drawn in a square of ``size`` pixels.
        metres: Size of a cell on the ground.
        look_for_hidden: Leave out the mosaics of IGN (:func:`hidden_cells`).
        progress: Told the percentage done after each tile.
    """
    import numpy as np
    size = int(model.input_size)
    step, total = size - 2 * MARGIN, grid.count(size)
    result = ClassRaster(np.full((grid.rows, grid.columns), NOT_READ, dtype=np.uint8), grid)
    block = HIDDEN_BLOCK  # step is a multiple of it: the blocks of two tiles never overlap
    shares = np.zeros((math.ceil(grid.rows / block), math.ceil(grid.columns / block)), dtype=np.float32)
    means = np.zeros(shares.shape + (3,), dtype=np.float32)
    for row, column in grid.tiles(size):
        if is_canceled():
            result.canceled = True
            return result
        try:  # one tile that cannot be drawn (a service) loses its objects, not the run
            image = read(grid.left + (column - MARGIN) * grid.cell, grid.top - (row - MARGIN) * grid.cell, grid.cell, size)
            if is_canceled():
                result.canceled = True
                return result
            image = fill_outside(image, row - MARGIN, column - MARGIN, grid.rows, grid.columns)
            height, width = min(step, grid.rows - row), min(step, grid.columns - column)
            kept = model.classify(image)[MARGIN:MARGIN + height, MARGIN:MARGIN + width]
            result.classes[row:row + height, column:column + width] = kept
            if look_for_hidden:
                share, mean = plain_share(image[MARGIN:MARGIN + step, MARGIN:MARGIN + step])
                r, c = row // block, column // block
                h, w = min(share.shape[0], shares.shape[0] - r), min(share.shape[1], shares.shape[1] - c)
                shares[r:r + h, c:c + w], means[r:r + h, c:c + w] = share[:h, :w], mean[:h, :w]
        except Exception as exc:  # noqa: BLE001 - told, counted, the next tiles still run
            logger.warning(f"[FM5] a tile could not be classified: {exc}", exc_info=True)
            result.failed += 1
            result.error = str(exc) or type(exc).__name__
        result.tiles += 1
        if progress is not None:
            progress(100.0 * result.tiles / total)
    if look_for_hidden:
        hidden = hidden_cells(shares, means, block * metres)
        if hidden.any():
            cells = np.repeat(np.repeat(hidden, block, axis=0), block, axis=1)[:grid.rows, :grid.columns]
            result.hidden_share = float(cells.mean())
            result.classes[cells] = NOT_READ
    return result


def class_objects(result: ClassRaster, code: int, least: float) -> List[Any]:
    """Polygons of the class ``code``, of at least ``least`` (square map units): opened by a cell, holes filled."""
    from .geometry_tools import make_valid, open_mask, polygonize_mask
    from .raster_adapter import geometry_parts
    objects = []
    for patch in polygonize_mask(open_mask(result.classes == code, 1), result.grid.geotransform):
        ringed = patch.removeInteriorRings()
        simple = make_valid(ringed.simplify(result.grid.cell * 0.5))
        objects.extend((part, ringed.area() > patch.area()) for part in geometry_parts(simple) if part.area() >= least)
    return _without_nested(objects)


def _without_nested(objects: Sequence[Tuple[Any, bool]]) -> List[Any]:
    """The geometries but those inside the filled hole of another: ``(geometry, had a hole)``."""
    holders = [(geometry, geometry.boundingBox()) for geometry, hole in objects if hole]
    return [geometry for geometry, _hole in objects
            if not any(geometry is not other and box.contains(geometry.boundingBox()) and other.contains(geometry)
                       for other, box in holders)]


def ground_cell(crs: Any, bounds: Tuple[float, float, float, float], transform_context: Any, metres: float) -> float:
    """Map units of ``crs`` in ``metres`` on the ground at the middle of ``bounds`` (Web Mercator: 1.4 times more at 45°).

    Raises:
        ValueError: For a CRS in degrees: its cells are not square on the ground.
    """
    from qgis.core import QgsDistanceArea, QgsPointXY
    if crs is None or not crs.isValid():
        return metres  # a raster without a CRS: its units are taken for metres
    if crs.isGeographic():
        raise ValueError('the raster is in degrees: reproject it in metres first')
    measure = QgsDistanceArea()
    measure.setSourceCrs(crs, transform_context)
    measure.setEllipsoid(crs.ellipsoidAcronym() or 'EPSG:7030')
    x, y = (bounds[0] + bounds[2]) / 2.0, (bounds[1] + bounds[3]) / 2.0
    span = max(1.0, min(bounds[2] - bounds[0], bounds[3] - bounds[1]) / 10.0)
    length = measure.convertLengthMeasurement(measure.measureLine(QgsPointXY(x - span / 2, y), QgsPointXY(x + span / 2, y)),
                                              _metres())
    return metres * span / length if length and math.isfinite(length) and length > 0 else metres


def _metres() -> Any:
    from qgis.core import Qgis, QgsUnitTypes
    units = getattr(Qgis, 'DistanceUnit', None)
    return units.Meters if units is not None else QgsUnitTypes.DistanceUnit.DistanceMeters


def class_labels() -> List[str]:
    """The classes in the order of the model, as the user reads them."""
    from qgis.PyQt.QtCore import QCoreApplication
    return [
        QCoreApplication.translate('ClassDetection', 'Building'),
        QCoreApplication.translate('ClassDetection', 'Greenhouse'),
        QCoreApplication.translate('ClassDetection', 'Swimming pool'),
        QCoreApplication.translate('ClassDetection', 'Impervious surface'),
        QCoreApplication.translate('ClassDetection', 'Pervious surface'),
        QCoreApplication.translate('ClassDetection', 'Bare soil'),
        QCoreApplication.translate('ClassDetection', 'Water'),
        QCoreApplication.translate('ClassDetection', 'Snow'),
        QCoreApplication.translate('ClassDetection', 'Herbaceous vegetation'),
        QCoreApplication.translate('ClassDetection', 'Agricultural land'),
        QCoreApplication.translate('ClassDetection', 'Plowed land'),
        QCoreApplication.translate('ClassDetection', 'Vineyard'),
        QCoreApplication.translate('ClassDetection', 'Deciduous trees'),
        QCoreApplication.translate('ClassDetection', 'Coniferous trees'),
        QCoreApplication.translate('ClassDetection', 'Brushwood'),
    ]


# === The model at hand ===

_provider: Any = None


def model_directory() -> str:
    """The folder of the model in the QGIS profile, beside that of SAM."""
    import os
    from qgis.core import QgsApplication
    from . import flair_model
    return os.path.join(QgsApplication.qgisSettingsDirPath(), 'filtermate', 'models', flair_model.MODEL_FOLDER)


def missing_reason() -> str:
    """What the detection lacks: 'runtime' (onnxruntime), 'model' (its file), '' when it is ready."""
    from .. import python_dependencies
    from . import flair_model, sam_model
    if not sam_model.runtime_available() or not python_dependencies.is_intact(sam_model.RUNTIME_MODULE):
        return 'runtime'
    return '' if flair_model.is_installed(model_directory()) else 'model'


def find_detector() -> Optional[Any]:
    """The model, made once its file and onnxruntime are there (opened at its first use); None until then."""
    global _provider
    if missing_reason():
        _provider = None
    elif _provider is None:
        from . import flair_model
        _provider = flair_model.FlairProvider(model_directory())
    return _provider
