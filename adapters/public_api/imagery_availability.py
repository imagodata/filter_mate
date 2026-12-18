"""Read small samples of identified STAC GeoTIFFs without creating a QGIS layer."""
from __future__ import annotations

import math
import re
import struct
from datetime import datetime, timezone

from ...core.agent.open_data import KIND_STAC, extent_note, extent_relation, source_problem
from ..agent import source_metadata
from ..agent.bounded_http import STOPPED
from .operations import running
from .terrain import _Gdal, _attempt, _in_background


_POSITIONS = ((0.5, 0.5), (0.25, 0.25), (0.25, 0.75), (0.75, 0.25), (0.75, 0.75))
_TIFF = ('.tif', '.tiff')


def inspect(platform, assets, zone):
    """Check only unambiguous resources returned by an earlier search of this catalogue."""
    from qgis.core import QgsProject

    if not isinstance(assets, list) or not 1 <= len(assets) <= 2 or not all(isinstance(url, str) for url in assets):
        raise ValueError("Check one or two distinct GeoTIFF URLs from the earlier imagery search.")
    if len(set(assets)) != len(assets):
        raise ValueError("Give a different URL for each asset to check.")
    if any(not url.lower().startswith('https://') or source_problem(url, allow_remote=True) for url in assets):
        raise ValueError("Use public HTTPS GeoTIFF URLs from the imagery results.")
    candidates = [source_metadata.candidate(url) for url in assets]
    if any(not row or row.get('service') != KIND_STAC or row.get('platform') != platform
           or not row.get('id') or not row.get('collection_id') for row in candidates):
        raise ValueError("Search the enabled STAC catalogue first and give the exact GeoTIFF URLs it returned.")
    scene = candidates[0]
    if any((row['collection_id'], row['id']) != (scene['collection_id'], scene['id']) for row in candidates):
        raise ValueError("Choose assets from the same STAC scene and collection.")
    if len({row.get('format') for row in candidates}) != len(assets):
        raise ValueError("Choose a different band for each asset to check.")

    requested = zone.degrees()
    metadata = dict(scene.get('metadata', {}))
    if metadata.get('requested_bbox') != requested:
        metadata.pop('footprint_relation', None)
    metadata.update(requested_bbox=requested, extent_relation=extent_relation(metadata.get('bbox'), requested))
    context = QgsProject.instance().transformContext()
    with running('check_imagery_assets'):
        checked = {}
        targets = [_range_source(url, checked) for url in assets]
        readings = _in_background('check_imagery_assets', lambda ended: _read(targets, zone, context, ended))

    resources = []
    for url, row, (evidence, _samples, _grid) in zip(assets, candidates, readings):
        resource = {'format': row.get('format', ''), 'url': url, 'availability': evidence}
        if row.get('raster'):
            resource['raster'] = row['raster']
        resources.append(resource)
    availability = _joint_reading(readings)
    availability.update(checked_at=datetime.now(timezone.utc).isoformat(), declared_bounds_note=extent_note(metadata))
    evidence = {key: scene[key] for key in ('id', 'title', 'publisher', 'page', 'collection_id') if key in scene}
    evidence.update(metadata=metadata, resources=resources, availability=availability)
    if fallback := scene.get('imagery_fallback'):
        # A configured catalogue can use an address with credentials as its internal identifier.
        evidence['imagery_fallback'] = dict(fallback)
        if not re.fullmatch(r'[A-Za-z0-9_-]+', fallback['primary_platform']):
            evidence['imagery_fallback'].pop('primary_platform', None)
    return {'platform': platform, 'query': scene['id'], 'datasets': [evidence], 'count': 1}


def _range_source(url, checked):
    from .project_control import _probe

    try:
        final, found = _probe(url, checked, timeout_ms=8_000)
    except ValueError as exc:
        if str(exc).endswith(STOPPED):
            raise
        return None, {'status': 'unverified', 'note': "The asset could not be reached with an HTTPS byte-range request."}
    if not found.name.lower().endswith(_TIFF) or not found.by_parts:
        return None, {'status': 'range_unavailable', 'note': "The asset did not answer a GeoTIFF byte-range request."}
    return '/vsicurl/' + final, {}


def _read(targets, zone, context, ended):
    options = {'GDAL_HTTP_TIMEOUT': '12', 'GDAL_HTTP_CONNECTTIMEOUT': '5', 'GDAL_HTTP_MAX_RETRY': '0',
               'GDAL_HTTP_UNSAFESSL': 'NO', 'GDAL_PAM_ENABLED': 'NO', 'VSI_CACHE': 'FALSE'}
    readings = []
    with _Gdal(tiles=True, extensions='.tif,.tiff', options=options) as gdal:
        for path, error in targets:
            if reason := ended():
                raise ValueError(f"The imagery check was {reason}.")
            readings.append((error, set(), None) if path is None else _read_geotiff(gdal, path, zone, context, ended))
        if reason := ended():
            raise ValueError(f"The imagery check was {reason}.")
    return readings


def _read_geotiff(gdal, path, zone, context, ended):
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsPointXY, QgsRectangle

    dataset, failure = _attempt(gdal, lambda: gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff']))
    if dataset is None:
        return {'status': 'unverified', 'note': failure or "GDAL could not read the GeoTIFF."}, set(), None
    projection = QgsCoordinateReferenceSystem()
    left, dx, skew_x, top, skew_y, dy = affine = dataset.GetGeoTransform()
    width, height = dataset.RasterXSize, dataset.RasterYSize
    if (not projection.createFromWkt(dataset.GetProjection()) or not dataset.RasterCount
            or not all(math.isfinite(value) for value in affine) or skew_x or skew_y or dx <= 0 or dy >= 0
            or min(width, height) < 1):
        return {'status': 'unverified_grid', 'note': "The asset did not expose a readable north-up grid and coordinate system."}, set(), None
    bounds = QgsRectangle(left, top + height * dy, left + width * dx, top)
    grid = (projection, affine, width, height)
    transform = QgsCoordinateTransform(zone.crs, projection, context)
    try:
        rect = transform.transformBoundingBox(zone.rect)
        points = [transform.transform(QgsPointXY(zone.rect.xMinimum() + x * zone.rect.width(),
                                                zone.rect.yMinimum() + y * zone.rect.height())) for x, y in _POSITIONS]
    except QgsCsException:
        return {'status': 'unverified_grid', 'note': "The requested area could not be transformed to the asset grid."}, set(), None
    projected_bounds = (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
    if rect.isEmpty() or not all(math.isfinite(value) for value in projected_bounds):
        return {'status': 'unverified_grid', 'note': "The requested area has no usable bounds in the asset CRS."}, set(), None
    relation = 'within' if bounds.contains(rect) else ('partial' if bounds.intersects(rect) else 'outside')
    evidence = {'crs': projection.authid(), 'bounds_relation': relation,
                'native_bounds': [bounds.xMinimum(), bounds.yMinimum(), bounds.xMaximum(), bounds.yMaximum()],
                'pixel_size': [dx, -dy]}
    if relation == 'outside':
        return dict(evidence, status='outside'), set(), grid

    band = dataset.GetRasterBand(1)
    valid, tested, failed = set(), set(), 0
    for point in points:
        if reason := ended():
            raise ValueError(f"The imagery check was {reason}.")
        if not (math.isfinite(point.x()) and math.isfinite(point.y())):
            continue
        col, row = math.floor((point.x() - left) / dx), math.floor((point.y() - top) / dy)
        if 0 <= col < width and 0 <= row < height and (col, row) not in tested:
            tested.add((col, row))
            sample = _sample(gdal, band, col, row)
            if sample is None:
                failed += 1
            elif sample:
                valid.add((col, row))
    status = ('sample_readable' if valid else 'unverified' if failed
              else 'no_valid_sample' if tested else 'no_sample_in_bounds')
    return dict(evidence, status=status, tested_pixels=len(tested), valid_pixels=len(valid), read_errors=failed), valid, grid


def _sample(gdal, band, col, row):
    raw, _error = _attempt(gdal, lambda: band.ReadRaster(col, row, 1, 1, buf_type=gdal.GDT_Float64))
    if not raw:
        return None
    value, = struct.unpack('=d', raw)
    if not math.isfinite(value) or value == band.GetNoDataValue():
        return False
    if band.GetMaskFlags() == gdal.GMF_ALL_VALID:
        return True
    mask, _error = _attempt(gdal, lambda: band.GetMaskBand().ReadRaster(col, row, 1, 1, buf_type=gdal.GDT_Byte))
    return mask[0] != 0 if mask else None


def _joint_reading(readings):
    if len(readings) == 1:
        return dict(readings[0][0])
    (first, first_valid, first_grid), (second, second_valid, second_grid) = readings
    if first_grid is None or second_grid is None:
        return {'status': 'unverified_pair'}
    if 'outside' in (first['bounds_relation'], second['bounds_relation']):
        return {'status': 'outside', 'grids_aligned': first_grid == second_grid}
    if first_grid != second_grid:
        return {'status': 'grid_mismatch', 'grids_aligned': False}
    common = len(first_valid & second_valid)
    status = ('pair_sample_readable' if common else 'unverified_pair' if any(r.get('read_errors') for r in (first, second))
              else 'no_common_valid_sample')
    return {'status': status,
            'grids_aligned': True, 'common_valid_pixels': common,
            'note': "The tested positions describe local readability. Full coverage and radiometry remain unverified."}
