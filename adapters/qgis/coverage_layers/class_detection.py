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
# A service does not tell the size of its pixels. Plain blocks over more than this part of what was read: an image of
# large pixels (a satellite one, a tile past its last zoom) as well as a hidden site, so neither is claimed.
COARSE_SHARE = 0.95
# Classes whose holes are filled, as the bench did. The others keep theirs: a field does not cover the farm inside it.
WHOLE_CLASSES = ('building', 'greenhouse', 'swimming_pool')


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


def raster_cells(grid: DetectionGrid, bounds: Tuple[float, float, float, float]) -> Tuple[int, int, int, int]:
    """``(first row, first column, row after, column after)`` of the raster in the cells of ``grid``, whole cells only."""
    xmin, ymin, xmax, ymax = bounds
    top, left = math.ceil((grid.top - ymax) / grid.cell - 1e-6), math.ceil((xmin - grid.left) / grid.cell - 1e-6)
    return (top, left, max(top + 1, math.floor((grid.top - ymin) / grid.cell + 1e-6)),
            max(left + 1, math.floor((xmax - grid.left) / grid.cell + 1e-6)))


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


def hidden_cells(share: Any, mean: Any, block_metres: float, is_canceled: Callable[[], bool] = lambda: False) -> Any:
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
        if not len(seeds) or is_canceled():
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
    coarse: bool = False  # drawn in plain blocks everywhere: large pixels, or a hidden site (COARSE_SHARE)
    canceled: bool = False


def classify(model: Any, read: Callable[[float, float, float, int], Any], grid: DetectionGrid, metres: float,
             look_for_hidden: bool = True, is_canceled: Callable[[], bool] = lambda: False,
             progress: Optional[Callable[[float], None]] = None,
             raster: Optional[Tuple[int, int, int, int]] = None, fine: bool = True) -> ClassRaster:
    """The class of every cell of ``grid``.

    Args:
        model: ``input_size`` and ``classify(rgb)`` (:class:`flair_model.FlairProvider`).
        read: ``(x_min, y_max, cell, size) -> rgb or rgba``: the raster drawn in a square of ``size`` pixels. An alpha
            of 0 is no data: no class there.
        metres: Size of a cell on the ground.
        look_for_hidden: Leave out the mosaics of IGN (:func:`hidden_cells`).
        progress: Told the percentage done after each tile.
        raster: :func:`raster_cells` when the raster goes past ``grid``: the tiles of the edge then see it.
        fine: The pixels of the raster are known to be small; False for a service (:data:`COARSE_SHARE`).

    Raises:
        flair_model.ModelLoadError: The model does not load: no other tile would be read.
    """
    from .flair_model import ModelLoadError
    import numpy as np
    size = int(model.input_size)
    step, total = size - 2 * MARGIN, grid.count(size)
    result = ClassRaster(np.full((grid.rows, grid.columns), NOT_READ, dtype=np.uint8), grid)
    top, left, bottom, right = raster or (0, 0, grid.rows, grid.columns)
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
            height, width = min(step, grid.rows - row), min(step, grid.columns - column)
            inner = slice(MARGIN, MARGIN + step)
            empty = image[inner, inner, 3] == 0 if image.shape[2] == 4 else np.zeros((step, step), dtype=bool)
            image = fill_outside(image[:, :, :3], row - MARGIN - top, column - MARGIN - left, bottom - top, right - left)
            if not empty[:height, :width].all():
                kept = model.classify(image)[MARGIN:MARGIN + height, MARGIN:MARGIN + width]
                result.classes[row:row + height, column:column + width] = np.where(empty[:height, :width], NOT_READ, kept)
            if look_for_hidden:
                share, mean = plain_share(image[inner, inner])
                share[empty.reshape(step // block, block, step // block, block).any(axis=(1, 3))] = 0.0
                r, c = row // block, column // block
                h, w = min(share.shape[0], shares.shape[0] - r), min(share.shape[1], shares.shape[1] - c)
                shares[r:r + h, c:c + w], means[r:r + h, c:c + w] = share[:h, :w], mean[:h, :w]
        except ModelLoadError:
            raise
        except Exception as exc:  # noqa: BLE001 - told, counted, the next tiles still run
            logger.warning(f"[FM5] a tile could not be classified: {exc}", exc_info=True)
            result.failed += 1
            result.error = str(exc) or type(exc).__name__
        result.tiles += 1
        if progress is not None:
            progress(100.0 * result.tiles / total)
    if look_for_hidden:
        hidden = hidden_cells(shares, means, block * metres, is_canceled)
        result.coarse = not fine and float(hidden.mean()) > COARSE_SHARE
        if hidden.any() and not result.coarse:
            cells = np.repeat(np.repeat(hidden, block, axis=0), block, axis=1)[:grid.rows, :grid.columns]
            result.hidden_share = float(cells.mean())
            result.classes[cells] = NOT_READ
    return result


def class_objects(result: ClassRaster, code: int, least: float, is_canceled: Callable[[], bool] = lambda: False) -> List[Any]:
    """Polygons of the class ``code``, of at least ``least`` (square map units), opened by a cell.

    The holes of :data:`WHOLE_CLASSES` are filled, those of another class only under ``least``. Incomplete once canceled.
    """
    from .flair_model import CLASSES
    from .geometry_tools import make_valid, open_mask, polygonize_mask
    from .raster_adapter import geometry_parts
    objects, whole = [], CLASSES.get(code) in WHOLE_CLASSES
    for patch in polygonize_mask(open_mask(result.classes == code, 1), result.grid.geotransform):
        if is_canceled():
            break
        ringed = patch.removeInteriorRings() if whole else patch.removeInteriorRings(least)
        if ringed.area() < least:  # most patches are specks: not simplified for nothing
            continue
        simple = make_valid(ringed.simplify(result.grid.cell * 0.5))
        objects.extend((part, ringed.area() > patch.area()) for part in geometry_parts(simple) if part.area() >= least)
    return _without_nested(objects, is_canceled) if whole else [geometry for geometry, _hole in objects]


def _without_nested(objects: Sequence[Tuple[Any, bool]], is_canceled: Callable[[], bool]) -> List[Any]:
    """The geometries but those inside the filled hole of another: ``(geometry, had a hole)``."""
    from qgis.core import QgsSpatialIndex
    index, inside = QgsSpatialIndex(), set()
    for number, (geometry, _hole) in enumerate(objects):
        index.addFeature(number, geometry.boundingBox())
    for number, (holder, hole) in enumerate(objects):
        if is_canceled():
            break
        if hole:
            inside.update(other for other in index.intersects(holder.boundingBox())
                          if other != number and holder.contains(objects[other][0]))
    return [geometry for number, (geometry, _hole) in enumerate(objects) if number not in inside]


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


def panel_readiness() -> Tuple[bool, int]:
    """Whether the search by class can run, else the size in MB of the model to offer (0: nothing to offer).

    Nothing is offered without onnxruntime, which SAM installs first, nor while the model is hosted nowhere, nor in the
    published plugin while it leaves the search by class out.
    """
    from ....core.agent.served import CLASS_DETECTION
    from . import flair_model
    if not CLASS_DETECTION:
        return False, 0
    missing = missing_reason()
    return not missing, flair_model.megabytes() if missing == 'model' and flair_model.BASE_URL else 0


def find_detector() -> Optional[Any]:
    """The model, made once its file and onnxruntime are there (opened at its first use); None until then."""
    global _provider
    if missing_reason():
        _provider = None
    elif _provider is None:
        from . import flair_model
        _provider = flair_model.FlairProvider(model_directory())
    return _provider
