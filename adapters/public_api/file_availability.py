"""Check one file selected from an enabled catalogue without adding it to the project."""
from __future__ import annotations

import gzip
import math
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from ...core.agent.open_data import archive_member, extent_note, extent_relation, is_web_page, source_problem
from ..agent.bounded_http import STOPPED, TOO_LARGE, HttpFailure, fetch


MAX_BYTES = 16 * 1024 * 1024
MAX_EXPANDED_BYTES = 4 * MAX_BYTES
_FORMATS = {'GeoJSON', 'GPKG', 'FlatGeobuf', 'ESRI Shapefile', 'CSV', 'GTiff'}
_LIMIT = "The file exceeds the 16 MiB check limit. Choose a smaller extract or inspect it after adding it."


def inspect(url, candidate, zone):
    """Keep the catalogue metadata separate from evidence observed in an isolated file."""
    if not url.lower().startswith('https://') or source_problem(url, allow_remote=True):
        raise ValueError("The resource check needs a public HTTPS file from the catalogue results.")
    requested = zone.degrees()
    metadata = dict(candidate.get('metadata', {}))
    # A previous search may have compared the record with a different extent.
    metadata.pop('footprint_relation', None)
    metadata.update(requested_bbox=requested, extent_relation=extent_relation(metadata.get('bbox'), requested))
    availability = _read_url(url, zone)
    availability.update(checked_at=datetime.now(timezone.utc).isoformat(), declared_bounds_note=extent_note(metadata))
    return {**candidate, 'metadata': metadata, 'availability': availability,
            'resources': [{'url': url, 'format': candidate.get('format', '')}]}


def _result(status, note, **observed):
    return dict(observed, status=status, note=note)


def _read_url(url, zone):
    from .project_control import _probe

    try:
        final, found = _probe(url, {}, timeout_ms=8_000)
        if found.size > MAX_BYTES:
            return _result('over_limit', _LIMIT, bytes_reported=found.size)
        reply = fetch(final, max_bytes=MAX_BYTES, timeout_ms=15_000)
    except HttpFailure as exc:
        if str(exc) == STOPPED:
            raise ValueError("The file check was stopped.") from None
        if str(exc) == TOO_LARGE:
            return _result('over_limit', _LIMIT)
        return _result('unverified', "The file could not be downloaded within the check limits.")
    except ValueError as exc:
        if str(exc).endswith(STOPPED):
            raise
        from ...infrastructure.logging.redaction import mask_for_model
        return _result('unverified', mask_for_model(str(exc)))
    if reply.status != 200 or not reply.content or is_web_page(reply.headers):
        return _result('unverified', "The service did not return a complete data file.", http_status=reply.status)

    try:
        with TemporaryDirectory(prefix='filtermate-source-check-') as folder:
            path = Path(folder) / found.name
            path.write_bytes(reply.content)
            opened = _data_path(path)
            return _inspect_layer(opened, zone)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError):
        return _result('unverified', "QGIS could not verify the downloaded file as a supported data layer.")


def _data_path(path):
    """Select an archive member using the same preference as layer acquisition."""
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
        if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ValueError('The expanded archive exceeds the file check limit')
        names = [entry.filename for entry in entries]
        member = archive_member(names, 'vector') or archive_member(names, 'raster')
        if not member:
            raise ValueError('No supported archive member')
        return f'/vsizip/{path.as_posix()}/{member}'
    if path.suffix.lower() == '.gz':
        with gzip.open(path, 'rb') as stream:
            decoded = stream.read(MAX_EXPANDED_BYTES + 1)
        if len(decoded) > MAX_EXPANDED_BYTES:
            raise ValueError('The expanded file exceeds the file check limit')
        plain = path.with_suffix('')
        plain.write_bytes(decoded)
        return str(plain)
    return str(path)


def _inspect_layer(path, zone):
    from osgeo import gdal
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
    from ..agent.source_metadata import grid_observation, vector_file_schema

    driver = gdal.IdentifyDriverEx(path)
    if driver is None or driver.ShortName not in _FORMATS:
        return _result('unsupported_format', "The file check supports GeoJSON, GeoPackage, FlatGeobuf, Shapefile, CSV and GeoTIFF.")
    raster = driver.ShortName == 'GTiff'
    options = QgsRasterLayer.LayerOptions() if raster else QgsVectorLayer.LayerOptions(QgsProject.instance().transformContext())
    options.loadDefaultStyle = False
    layer = (QgsRasterLayer(path, 'Resource check', 'gdal', options) if raster
             else QgsVectorLayer(path, 'Resource check', 'ogr', options))
    try:
        if not layer.isValid():
            return _result('unverified', "QGIS could not open this data resource.")
        schema = vector_file_schema(layer) if not raster else {}
        evidence = {'vector_schema': schema} if schema else {}
        if not raster and not layer.isSpatial():
            if _first_feature(layer) is not None:
                return _result('table_readable', "QGIS read a table row. The table has no geometry for this area check.",
                               rows_read=1, **evidence)
            return _result('empty_table', "QGIS opened a table and read no rows.", **evidence)
        if not layer.crs().isValid():
            return _result('unknown_crs', "QGIS opened the file. Its coordinate system does not allow an area check.", **evidence)
        rect = zone.rect_in(layer.crs())
        bounds = layer.extent()
        relation = 'within' if bounds.contains(rect) else ('partial' if bounds.intersects(rect) else 'outside')
        native_bounds = [bounds.xMinimum(), bounds.yMinimum(), bounds.xMaximum(), bounds.yMaximum()]
        evidence.update(bounds_relation=relation, crs=layer.crs().authid())
        if all(math.isfinite(value) for value in native_bounds):
            evidence['observed_bounds'] = native_bounds
        if raster and (grid := grid_observation(layer, include_bounds=True)):
            evidence['grid_observation'] = grid
        if relation == 'outside':
            return _result('outside', "The requested area is outside the bounds QGIS read from the file.", **evidence)
        if relation == 'partial':
            evidence['bounds_note'] = "The file bounds cover only part of the requested area."
        return _sample_raster(layer, rect, evidence) if raster else _sample_vector(layer, rect, evidence)
    finally:
        del layer  # release the provider before removing its files on Windows


def _first_feature(layer, rect=None):
    from qgis.core import QgsFeatureRequest

    request = QgsFeatureRequest().setLimit(1)
    if rect is not None:
        request.setFilterRect(rect).setFlags(QgsFeatureRequest.Flag.ExactIntersect)
    iterator = layer.getFeatures(request)
    try:
        return next(iterator, None)
    finally:
        iterator.close()


def _sample_vector(layer, rect, evidence):
    feature = _first_feature(layer, rect)
    if feature is None:
        return _result('empty_in_scope', "QGIS opened the file and found no intersecting feature in the requested area.", **evidence)
    return _result('sample_readable', "QGIS read one sample feature in the area. The total count and full coverage remain unverified.",
                   features_read=1, **evidence)


def _sample_raster(layer, rect, evidence):
    overlap = layer.extent().intersect(rect)
    if not overlap.isEmpty():
        value, valid = layer.dataProvider().sample(overlap.center(), 1)
        if valid and math.isfinite(value):
            return _result('sample_readable', "QGIS read one pixel in band 1 within the requested area. Full coverage is unverified.",
                           pixels_read=1, **evidence)
    return _result('no_valid_sample', "QGIS opened the raster. The band 1 sample yielded no valid pixel for the requested area.",
                   **evidence)
