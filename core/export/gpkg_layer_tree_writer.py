"""
Write QGIS layer tree structure into an exported GeoPackage.

Embeds a minimal QGIS project inside the GPKG that preserves
the layer group hierarchy. When the GPKG is opened in QGIS,
the embedded project restores the group structure.

Implementation uses sqlite3 + xml.etree to avoid creating
QgsProject/QgsVectorLayer objects whose lifecycle crashes
QGIS 3.44 (access violation in QgsCustomization::preNotify).
"""

import io
import logging
import math
import os
import sqlite3
import sys
import uuid
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
try:
    from defusedxml.ElementTree import fromstring as _xml_fromstring, ParseError
    from xml.etree import ElementTree as ET  # nosec B405 - used only for tree construction/serialization (Element/SubElement/tostring); untrusted parsing goes through defusedxml's fromstring above
except ImportError:
    # nosec B405 - used only for tree construction/serialization (Element/SubElement/tostring);
    # untrusted parsing goes through _xml_fromstring, aliased to ET.fromstring only as a
    # last-resort fallback when defusedxml is unavailable
    from xml.etree import ElementTree as ET  # nosec B405
    _xml_fromstring = ET.fromstring
    ParseError = ET.ParseError

logger = logging.getLogger(__name__)

try:
    from qgis.core import (
        Qgis,
        QgsProject,
        QgsLayerTreeGroup,
        QgsLayerTreeLayer,
    )
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False


# OGR/GPKG geometry type → (QGIS geometry attr, wkbType attr, simplifyDrawingHints)
_GEOM_TYPE_MAP = {
    'POINT': ('Point', 'Point', '0'),
    'MULTIPOINT': ('Point', 'MultiPoint', '0'),
    'LINESTRING': ('Line', 'LineString', '1'),
    'MULTILINESTRING': ('Line', 'MultiLineString', '1'),
    'POLYGON': ('Polygon', 'Polygon', '1'),
    'MULTIPOLYGON': ('Polygon', 'MultiPolygon', '1'),
    'GEOMETRY': ('Unknown', 'Unknown', '0'),
    'GEOMETRYCOLLECTION': ('Unknown', 'GeometryCollection', '0'),
}


def write_layer_tree_to_gpkg(
    gpkg_path: str,
    layer_ids: List[str],
    project_title: str = "FilterMate Export",
    export_crs_authid: Optional[str] = None,
    save_styles: bool = False,
    panels: Optional[Any] = None,
    groups: bool = True,
) -> bool:
    """Embed a QGIS project with layer tree groups into a GeoPackage.

    Safe for QGIS 3.44: uses sqlite3 + xml.etree instead of temporary
    QgsProject/QgsVectorLayer objects.

    Args:
        gpkg_path: Path to the exported GPKG file.
        layer_ids: Original layer IDs from the source project.
        project_title: Title for the embedded project.
        export_crs_authid: If set, override layer CRS (data was reprojected).
        save_styles: Whether to embed layer styles in the project.
        panels: The panels that go with the layers (core/modules/carried.py ``Carried``), None for none.
        groups: Whether the layers stand in their groups; one after the other otherwise.

    Returns:
        True on success, False on failure.
    """
    if not QGIS_AVAILABLE:
        logger.warning("QGIS not available - cannot write layer tree to GPKG")
        return False

    if not os.path.isfile(gpkg_path):
        logger.warning(f"GPKG file not found: {gpkg_path}")
        return False

    try:
        return _do_write(gpkg_path, layer_ids, project_title, export_crs_authid, save_styles, panels, groups)
    except Exception as e:
        logger.error(f"Failed to write layer tree to GPKG: {e}", exc_info=True)
        return False


def _do_write(
    gpkg_path: str,
    layer_ids: List[str],
    project_title: str,
    export_crs_authid: Optional[str] = None,
    save_styles: bool = False,
    panels: Optional[Any] = None,
    groups: bool = True,
) -> bool:
    """Build project XML and write it into the GPKG via sqlite3."""
    gpkg_filename = os.path.basename(gpkg_path)

    # 1. Read GPKG metadata (layer names, geometry types, SRS) via sqlite3
    gpkg_meta = _read_gpkg_metadata(gpkg_path)
    if not gpkg_meta:
        logger.warning(f"No vector layers found in GPKG: {gpkg_path}")
        return False

    # 2. Read source project layer tree (read-only, no object creation)
    source_project = QgsProject.instance()
    layer_map = _map_layer_ids_to_gpkg(source_project, layer_ids, gpkg_meta)
    if not layer_map:
        logger.warning("No matching layers between source project and GPKG")
        return False

    hierarchy = _extract_hierarchy(source_project, set(layer_map.keys()))
    if not groups:
        hierarchy = {"type": "group", "name": "root", "children": _layers_in_order(hierarchy)}

    # 3. Build CRS from GPKG metadata (authoritative source for actual data CRS)
    layer_crs = {}      # layer_id → {authid, proj4, wkt, srid, description}

    # If export reprojected data, build CRS info from the export CRS
    override_crs = None
    if export_crs_authid:
        try:
            from qgis.core import QgsCoordinateReferenceSystem
            crs = QgsCoordinateReferenceSystem(export_crs_authid)
            if crs.isValid():
                override_crs = {
                    'authid': crs.authid(),
                    'proj4': crs.toProj(),
                    'wkt': crs.toWkt(),
                    'srid': crs.postgisSrid(),
                    'description': crs.description(),
                }
                logger.info(f"Export CRS override: {crs.authid()}")
        except Exception as e:
            logger.debug(f"Could not resolve export CRS {export_crs_authid}: {e}")

    # CRS: always from GPKG metadata (matches actual data in file)
    # This does NOT need the source layer objects
    for lid, table_name in layer_map.items():
        if override_crs:
            layer_crs[lid] = override_crs
        else:
            meta = gpkg_meta.get(table_name, {})
            gpkg_crs_info = {}
            if meta.get('authid'):
                gpkg_crs_info['authid'] = meta['authid']
            if meta.get('wkt'):
                gpkg_crs_info['wkt'] = meta['wkt']
            if meta.get('proj4'):
                gpkg_crs_info['proj4'] = meta['proj4']
            if meta.get('srid') is not None:
                gpkg_crs_info['srid'] = meta['srid']
            if meta.get('description'):
                gpkg_crs_info['description'] = meta['description']
            if gpkg_crs_info:
                layer_crs[lid] = gpkg_crs_info
                logger.debug(f"Using GPKG CRS for layer {lid}: {gpkg_crs_info.get('authid')}")

    # 4. Extract styles from source layers (requires source layer objects)
    layer_styles = {}   # layer_id → style XML string (from exportNamedStyle)
    if save_styles:
        for lid in layer_map:
            layer = source_project.mapLayer(lid)
            if not layer:
                continue
            try:
                from qgis.PyQt.QtXml import QDomDocument
                doc = QDomDocument()
                layer.exportNamedStyle(doc)
                layer_styles[lid] = doc.toString()
            except Exception as e:
                logger.debug(f"Could not export style for layer {lid}: {e}")

    # 4b. Read selection and canvas colors from source project
    project_colors = _read_project_colors(source_project)

    # 5. Build project XML
    qgis_version = getattr(Qgis, 'QGIS_VERSION', '3.44.0-Unknown')
    xml_str = _build_project_xml(
        project_title, qgis_version, gpkg_filename,
        layer_map, gpkg_meta, hierarchy,
        layer_styles=layer_styles,
        layer_crs=layer_crs,
        project_colors=project_colors,
        panels=panels,
    )

    # 6. Write into GPKG via sqlite3
    _insert_project_into_gpkg(gpkg_path, project_title, xml_str)

    logger.info(f"Layer tree project written to GPKG: {gpkg_path}")
    return True


# ---------------------------------------------------------------------------
# GPKG metadata reading (pure sqlite3, no QGIS objects)
# ---------------------------------------------------------------------------

def _read_gpkg_metadata(gpkg_path: str) -> Dict[str, dict]:
    """Read layer metadata from GPKG tables.

    Returns:
        Dict mapping table_name → {geom_column, geom_type, srs_id, authid, wkt, proj4, srid, description}, and the
        extent, ``(min_x, min_y, max_x, max_y)``, of a table that says one
    """
    meta = {}
    conn = sqlite3.connect(gpkg_path)
    try:
        cur = conn.cursor()

        # Get SRS mapping: srs_id → {authid, wkt, srid}
        srs_map = {}
        try:
            cur.execute(
                "SELECT srs_id, organization, organization_coordsys_id, definition "
                "FROM gpkg_spatial_ref_sys"
            )
            for srs_id, org, code, definition in cur.fetchall():
                authid = f"{org.upper()}:{code}" if org else f"EPSG:{code}"
                srs_entry = {'authid': authid, 'srid': code}
                # Parse WKT definition to extract CRS details
                if definition and definition.strip() and definition.strip() != 'undefined':
                    srs_entry['wkt'] = definition
                    # Try to build a full CRS from the WKT for proj4/description
                    try:
                        from qgis.core import QgsCoordinateReferenceSystem
                        crs = QgsCoordinateReferenceSystem()
                        crs.createFromWkt(definition)
                        if crs.isValid():
                            srs_entry['proj4'] = crs.toProj()
                            srs_entry['description'] = crs.description()
                            # Use the CRS authid if resolved (more reliable)
                            if crs.authid():
                                srs_entry['authid'] = crs.authid()
                            srs_entry['srid'] = crs.postgisSrid()
                    except Exception:  # nosec B110 - keep basic srs_entry without resolved CRS details on failure
                        pass
                srs_map[srs_id] = srs_entry
        except sqlite3.OperationalError:
            pass

        # Get geometry columns
        try:
            cur.execute(
                "SELECT table_name, column_name, geometry_type_name, srs_id "
                "FROM gpkg_geometry_columns"
            )
            for table_name, geom_col, geom_type, srs_id in cur.fetchall():
                srs_info = srs_map.get(srs_id, {'authid': f'EPSG:{srs_id}', 'srid': srs_id})
                meta[table_name] = {
                    'geom_column': geom_col,
                    'geom_type': geom_type.upper() if geom_type else 'GEOMETRY',
                    'srs_id': srs_id,
                    'authid': srs_info.get('authid', f'EPSG:{srs_id}'),
                    'wkt': srs_info.get('wkt'),
                    'proj4': srs_info.get('proj4'),
                    'srid': srs_info.get('srid', srs_id),
                    'description': srs_info.get('description'),
                }
        except sqlite3.OperationalError:
            pass

        # Also include non-spatial tables from gpkg_contents
        try:
            cur.execute(
                "SELECT table_name FROM gpkg_contents "
                "WHERE data_type IN ('features', 'attributes')"
            )
            for (table_name,) in cur.fetchall():
                if table_name not in meta:
                    meta[table_name] = {
                        'geom_column': '',
                        'geom_type': 'NONE',
                        'srs_id': 0,
                        'authid': 'EPSG:4326',
                    }
        except sqlite3.OperationalError:
            pass

        try:
            for table_name, *extent in cur.execute("SELECT table_name, min_x, min_y, max_x, max_y FROM gpkg_contents"):
                if table_name in meta and _is_extent(extent):
                    meta[table_name]['extent'] = tuple(extent)
        except sqlite3.OperationalError:
            pass

    finally:
        conn.close()

    return meta


def _is_extent(extent: Any) -> bool:
    return (all(isinstance(value, (int, float)) and math.isfinite(value) for value in extent)
            and extent[0] <= extent[2] and extent[1] <= extent[3])


def _extent_in(extent: Tuple[float, ...], source: dict, target: dict) -> Optional[Tuple[float, ...]]:
    """An extent of the CRS ``source`` in the CRS ``target``, None when it cannot be told."""
    if source.get('authid') == target.get('authid'):
        return extent
    try:
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsRectangle
        read = [QgsCoordinateReferenceSystem(one.get('authid') or '') for one in (source, target)]
        if not all(crs.isValid() for crs in read):
            return None
        moved = QgsCoordinateTransform(*read, QgsProject.instance().transformContext()).transformBoundingBox(
            QgsRectangle(*extent))
        found = (moved.xMinimum(), moved.yMinimum(), moved.xMaximum(), moved.yMaximum())
        return found if _is_extent(found) else None
    except Exception as e:  # a layer out of the area of the CRS of the project: the others say what to show
        logger.debug(f"No extent of {source.get('authid')} in {target.get('authid')}: {e}")
        return None


def _first_view(extents: List[Tuple[Tuple[float, ...], dict]], crs: dict) -> Optional[Tuple[float, ...]]:
    """What the map shows when the project opens: every layer, with a margin. Without it, QGIS opens the map around
    the point (0, 0) of the CRS, where there is nothing to see. ``extents``: ``(extent, its CRS)`` of each layer."""
    found = [one for one in (_extent_in(extent, source, crs) for extent, source in extents) if one]
    if not found:
        return None
    left, bottom = (min(one[side] for one in found) for side in (0, 1))
    right, top = (max(one[side] for one in found) for side in (2, 3))
    # One point has no size, and QGIS takes no extent without one: about 100 m around it
    alone = 0.001 if 'longlat' in (crs.get('proj4') or '') or crs.get('authid') == 'EPSG:4326' else 100.0
    margin = max(right - left, top - bottom) * 0.05 or alone
    return left - margin, bottom - margin, right + margin, top + margin


def _map_layer_ids_to_gpkg(
    project: 'QgsProject',
    layer_ids: List[str],
    gpkg_meta: Dict[str, dict],
) -> Dict[str, str]:
    """Map original layer IDs to GPKG table names.

    Returns:
        Dict mapping layer_id → gpkg_table_name (only for matching layers).
    """
    return tables_of(layer_names(project, layer_ids), gpkg_meta)


def layer_names(project: 'QgsProject', layer_ids: List[str]) -> List[Tuple[str, str]]:
    """``(id, name)`` of the layers of ``project`` among ``layer_ids``, in their order. Main thread."""
    layers = ((lid, project.mapLayer(lid)) for lid in layer_ids)
    return [(lid, layer.name()) for lid, layer in layers if layer]


def tables_of(names: List[Tuple[str, str]], gpkg_meta: Dict[str, dict]) -> Dict[str, str]:
    """``{layer id: table}``: the table each layer was written in, under its name whatever the case.

    Of several layers of one name, the second is in ``name_2`` when the export gave each its table
    (LayerExporter._export_to_gpkg_reproject). When it did not (``native:package``), they are all said to be in the
    one there is, and a layer whose own name is « name_2 » in its own.
    """
    by_lower = {name.lower(): name for name in gpkg_meta}
    given = _tables_given(names, gpkg_meta, by_lower)
    if len(set(given.values())) == len(given):
        return given
    plain = {lid: name if name in gpkg_meta else by_lower.get(name.lower()) for lid, name in names}
    return {lid: table for lid, table in plain.items() if table is not None}


def _tables_given(names: List[Tuple[str, str]], gpkg_meta: Dict[str, dict], by_lower: Dict[str, str]) -> Dict[str, str]:
    """``tables_of`` an export that gave each layer its table, in their order."""
    result: Dict[str, str] = {}
    taken = set()
    for lid, name in names:
        wanted, index = name, 2
        while wanted.lower() in taken and f"{name}_{index}".lower() in by_lower:
            wanted, index = f"{name}_{index}", index + 1
        table = wanted if wanted in gpkg_meta else by_lower.get(wanted.lower())
        if table is None:
            logger.debug(f"Layer '{name}' (id={lid}) not found in GPKG")
            continue
        taken.add(table.lower())
        result[lid] = table
    return result


def sole_tables(layer_map: Dict[str, str]) -> Dict[str, str]:
    """``layer_map`` without the layers said to be in one table: which of them it holds is not known."""
    tables = list(layer_map.values())
    return {lid: table for lid, table in layer_map.items() if tables.count(table) == 1}


def tables_written(gpkg_path: str, names: List[Tuple[str, str]]) -> Dict[str, str]:
    """``sole_tables`` of the layers ``names`` (``layer_names``) in the file: those whose panels can go."""
    conn = sqlite3.connect(gpkg_path)
    try:
        written = {name: {} for (name,) in conn.execute("SELECT table_name FROM gpkg_contents")}
    finally:
        conn.close()
    return sole_tables(tables_of(names, written))


def read_domains(gpkg_path: str, tables: Dict[str, str], wanted: Dict[Tuple[str, str, str], Any]
                 ) -> Dict[Tuple[str, str, str], Any]:
    """What the lists and the ranges of the panels say of the features exported (core/modules/carried.py). In the
    worker of the export: a large table takes a moment.

    Args:
        tables: ``tables_written``.
        wanted: ``carried.wanted``: ``{(layer id, field, "values" or "range"): the values to look for}``.

    Returns:
        For the fields the file has, those of the values that are there, or ``(lowest, highest)``, which an infinite
        number is not: a range cannot hold one.
    """
    from ..modules.carried import as_written
    found: Dict[Tuple[str, str, str], Any] = {}
    conn = sqlite3.connect(gpkg_path)
    try:
        for (lid, field, kind), values in wanted.items():
            if lid not in tables:
                continue
            table = _quoted(tables[lid])
            # A name that is no column would be read as a text: SQLite takes it for one between double quotes
            columns = {row[1].lower() for row in conn.execute(f"PRAGMA table_info({table})")}
            if field.lower() not in columns:
                continue
            column = _quoted(field)
            if kind == "range":
                found[lid, field, kind] = conn.execute(
                    f"SELECT MIN({column}), MAX({column}) FROM {table} "  # nosec B608 - quoted names
                    f"WHERE typeof({column}) IN ('integer', 'real') AND abs({column}) <= ?",
                    (sys.float_info.max,)).fetchone()
                continue
            there = set()
            for (value,) in conn.execute(f"SELECT DISTINCT {column} FROM {table}"):  # nosec B608 - quoted names
                if as_written(value) in values:
                    there.add(as_written(value))
                    if len(there) == len(values):
                        break
            found[lid, field, kind] = there
    finally:
        conn.close()
    return found


def panels_of_the_file(gpkg_path: str, names: List[Tuple[str, str]], panels: Any) -> Tuple[Any, int]:
    """``panels`` (``carried.Carried``) without what the file has nothing for, and how many widgets that takes away. In
    the worker of the export."""
    from ..modules import carried
    tables = tables_written(gpkg_path, names)
    there = carried.moved(panels, {lid: (lid, name) for lid, name in names if lid in tables})
    found = read_domains(gpkg_path, tables, carried.wanted(there.modules))
    there = there._replace(modules=carried.with_domains(there.modules, found))
    before, after = (sum(len(module["rows"]) for module in one.modules) for one in (panels, there))
    return there, before - after


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# ---------------------------------------------------------------------------
# Layer tree hierarchy extraction (read-only on source project)
# ---------------------------------------------------------------------------

def _extract_hierarchy(
    project: 'QgsProject',
    layer_id_set: set,
) -> dict:
    """Extract the layer tree hierarchy from the source project.

    Returns a tree structure:
    {
        "type": "group", "name": "root",
        "children": [
            {"type": "group", "name": "GroupA", "children": [...]},
            {"type": "layer", "layer_id": "xxx"},
        ]
    }
    """
    root = project.layerTreeRoot()
    if not root:
        return {"type": "group", "name": "root", "children": []}

    return _extract_node(root, layer_id_set)


def _extract_node(group, layer_id_set: set) -> dict:
    """Recursively extract tree structure (read-only)."""
    children = []

    for child in group.children():
        if isinstance(child, QgsLayerTreeGroup):
            sub = _extract_node(child, layer_id_set)
            if sub["children"]:  # Only include non-empty groups
                children.append(sub)
        elif isinstance(child, QgsLayerTreeLayer):
            lid = child.layerId()
            if lid in layer_id_set:
                children.append({"type": "layer", "layer_id": lid})

    name = group.name() if hasattr(group, 'name') and callable(group.name) else "root"
    return {"type": "group", "name": name, "children": children}


def _layers_in_order(node: dict) -> List[dict]:
    """The layers under ``node``, out of their groups, from the top of the tree down."""
    found = []
    for child in node["children"]:
        found.extend(_layers_in_order(child) if child["type"] == "group" else [child])
    return found


# ---------------------------------------------------------------------------
# Project XML generation (pure Python, no QGIS objects)
# ---------------------------------------------------------------------------


def _build_srs_xml(parent: ET.Element, crs_info: dict) -> None:
    """Build a <spatialrefsys> element with full CRS info."""
    spatial = ET.SubElement(parent, "spatialrefsys", attrib={"nativeFormat": "Wkt"})
    ET.SubElement(spatial, "authid").text = crs_info.get('authid', 'EPSG:4326')
    if 'wkt' in crs_info:
        ET.SubElement(spatial, "wkt").text = crs_info['wkt']
    if 'proj4' in crs_info:
        ET.SubElement(spatial, "proj4").text = crs_info['proj4']
    if 'srid' in crs_info:
        ET.SubElement(spatial, "srid").text = str(crs_info['srid'])
    if 'description' in crs_info:
        ET.SubElement(spatial, "description").text = crs_info['description']


def _embed_style_elements(maplayer: ET.Element, style_xml: str) -> None:
    """Parse exportNamedStyle() XML and embed style elements into <maplayer>.

    The style XML has a <qgis> root with child elements like <renderer-v2>,
    <labeling>, <blendMode>, etc. We extract these and append to maplayer.
    """
    try:
        style_root = _xml_fromstring(style_xml)
    except (ParseError, ET.ParseError) as e:
        logger.debug(f"Could not parse style XML: {e}")
        return

    # Copy labelsEnabled from style root attributes if present
    labels_enabled = style_root.get('labelsEnabled')
    if labels_enabled is not None:
        maplayer.set('labelsEnabled', labels_enabled)

    # Elements to skip (already set in maplayer or not relevant)
    skip_tags = {'id', 'datasource', 'layername', 'provider', 'srs',
                 'shortname', 'title', 'abstract', 'keywordList'}

    for child in style_root:
        tag = child.tag
        # Skip elements already defined in maplayer
        if tag in skip_tags:
            continue
        maplayer.append(child)


def _read_project_colors(project: 'QgsProject') -> Dict[str, Dict[str, int]]:
    """Read selection and canvas background colors from the source project.

    Returns:
        Dict with 'selection_color' and 'canvas_color' keys, each mapping to
        {'red': int, 'green': int, 'blue': int, 'alpha': int}.
    """
    colors = {}
    try:
        sel_color = project.selectionColor()
        colors['selection_color'] = {
            'red': sel_color.red(),
            'green': sel_color.green(),
            'blue': sel_color.blue(),
            'alpha': sel_color.alpha(),
        }
    except Exception:
        colors['selection_color'] = {'red': 255, 'green': 255, 'blue': 0, 'alpha': 255}

    try:
        bg_color = project.backgroundColor()
        colors['canvas_color'] = {
            'red': bg_color.red(),
            'green': bg_color.green(),
            'blue': bg_color.blue(),
            'alpha': bg_color.alpha(),
        }
    except Exception:
        colors['canvas_color'] = {'red': 255, 'green': 255, 'blue': 255, 'alpha': 255}

    return colors


def _build_project_xml(
    project_title: str,
    qgis_version: str,
    gpkg_filename: str,
    layer_map: Dict[str, str],
    gpkg_meta: Dict[str, dict],
    hierarchy: dict,
    layer_styles: Optional[Dict[str, str]] = None,
    layer_crs: Optional[Dict[str, dict]] = None,
    project_colors: Optional[Dict[str, Dict[str, int]]] = None,
    panels: Optional[Any] = None,
) -> str:
    """Build QGIS project XML with styles and CRS from source layers.

    Args:
        project_title: Project title.
        qgis_version: QGIS version string (e.g. "3.44.6-Solothurn").
        gpkg_filename: Basename of the GPKG file (for relative datasource).
        layer_map: layer_id → gpkg_table_name.
        gpkg_meta: gpkg_table_name → {geom_column, geom_type, srs_id, authid, wkt, proj4, srid, description}.
        hierarchy: Tree structure from _extract_hierarchy.
        layer_styles: layer_id → style XML string (from exportNamedStyle).
        layer_crs: layer_id → {authid, proj4, wkt, srid, description}.
        project_colors: selection_color and canvas_color as RGBA dicts.
        panels: The panels that go with the layers (core/modules/carried.py ``Carried``).

    Returns:
        Project XML as string.
    """
    if layer_styles is None:
        layer_styles = {}
    if layer_crs is None:
        layer_crs = {}
    if project_colors is None:
        project_colors = {}

    sel_color = project_colors.get('selection_color', {'red': 255, 'green': 255, 'blue': 0, 'alpha': 255})
    canvas_color = project_colors.get('canvas_color', {'red': 255, 'green': 255, 'blue': 255, 'alpha': 255})

    # Generate stable IDs for each layer in the embedded project
    embedded_ids = {}
    for lid, table_name in layer_map.items():
        embedded_ids[lid] = f"{table_name}_{uuid.uuid4().hex[:8]}"

    root = ET.Element("qgis", attrib={
        "version": qgis_version,
        "projectname": project_title,
    })

    ET.SubElement(root, "homePath", attrib={"path": ""})
    ET.SubElement(root, "title").text = project_title

    # --- Project CRS (use first layer's CRS) ---
    first_crs = None
    if layer_map:
        first_lid = next(iter(layer_map))
        first_crs = layer_crs.get(first_lid)
    if not first_crs:
        first_table = next(iter(layer_map.values())) if layer_map else None
        first_meta = gpkg_meta.get(first_table, {}) if first_table else {}
        first_crs = {'authid': first_meta.get('authid', 'EPSG:4326')}
        if first_meta.get('wkt'):
            first_crs['wkt'] = first_meta['wkt']
        if first_meta.get('proj4'):
            first_crs['proj4'] = first_meta['proj4']
        if first_meta.get('srid') is not None:
            first_crs['srid'] = first_meta['srid']
        if first_meta.get('description'):
            first_crs['description'] = first_meta['description']

    pcrs = ET.SubElement(root, "projectCrs")
    _build_srs_xml(pcrs, first_crs)

    # --- properties (QGIS reads SpatialRefSys and Gui colors from here) ---
    props = ET.SubElement(root, "properties")
    srs_props = ET.SubElement(props, "SpatialRefSys")
    pe = ET.SubElement(srs_props, "ProjectionsEnabled", attrib={"type": "int"})
    pe.text = "1"
    pc = ET.SubElement(srs_props, "ProjectCrs", attrib={"type": "QString"})
    pc.text = first_crs.get('authid', 'EPSG:4326')
    if first_crs.get('proj4'):
        pp = ET.SubElement(srs_props, "ProjectCRSProj4String", attrib={"type": "QString"})
        pp.text = first_crs['proj4']

    # Gui properties: selection color and canvas color
    gui_props = ET.SubElement(props, "Gui")
    for prefix, color in [("SelectionColor", sel_color), ("CanvasColor", canvas_color)]:
        for part in ["RedPart", "GreenPart", "BluePart", "AlphaPart"]:
            key_map = {"RedPart": "red", "GreenPart": "green", "BluePart": "blue", "AlphaPart": "alpha"}
            el = ET.SubElement(gui_props, f"{prefix}{part}", attrib={"type": "int"})
            el.text = str(color[key_map[part]])

    if panels is not None:
        _build_panels_xml(root, props, panels, {
            lid: (embedded_ids[lid], table) for lid, table in sole_tables(layer_map).items()})

    # --- mapcanvas (display CRS for theMapCanvas) ---
    mapcanvas = ET.SubElement(root, "mapcanvas", attrib={
        "name": "theMapCanvas",
        "annotationsVisible": "1",
    })
    ET.SubElement(mapcanvas, "units").text = "meters"
    shown = _first_view([
        (gpkg_meta[table]['extent'], layer_crs.get(lid) or gpkg_meta[table])
        for lid, table in layer_map.items() if gpkg_meta.get(table, {}).get('extent')], first_crs)
    if shown:
        extent = ET.SubElement(mapcanvas, "extent")
        for side, value in zip(("xmin", "ymin", "xmax", "ymax"), shown):
            ET.SubElement(extent, side).text = repr(float(value))
    ET.SubElement(mapcanvas, "rotation").text = "0"
    dsrs = ET.SubElement(mapcanvas, "destinationsrs")
    _build_srs_xml(dsrs, first_crs)
    ET.SubElement(mapcanvas, "rendermaptile").text = "0"

    # Canvas and selection colors in mapcanvas element
    ET.SubElement(mapcanvas, "canvascolor", attrib={
        "red": str(canvas_color['red']),
        "green": str(canvas_color['green']),
        "blue": str(canvas_color['blue']),
        "alpha": str(canvas_color['alpha']),
    })
    ET.SubElement(mapcanvas, "selectioncolor", attrib={
        "red": str(sel_color['red']),
        "green": str(sel_color['green']),
        "blue": str(sel_color['blue']),
        "alpha": str(sel_color['alpha']),
    })

    # --- layer-tree-group ---
    tree_root = ET.SubElement(root, "layer-tree-group")
    cp = ET.SubElement(tree_root, "customproperties")
    ET.SubElement(cp, "Option")
    _build_tree_xml(
        tree_root, hierarchy, embedded_ids, layer_map,
        gpkg_meta, gpkg_filename,
    )
    ET.SubElement(tree_root, "custom-order", attrib={"enabled": "0"})

    # --- projectlayers ---
    proj_layers = ET.SubElement(root, "projectlayers")
    for lid, table_name in layer_map.items():
        emb_id = embedded_ids[lid]
        meta = gpkg_meta.get(table_name, {})
        geom_type_raw = meta.get('geom_type', 'GEOMETRY')
        geom_str, wkb_type, simplify_hints = _GEOM_TYPE_MAP.get(
            geom_type_raw, ('Unknown', 'Unknown', '0')
        )
        datasource = f"./{gpkg_filename}|layername={table_name}"

        ml = ET.SubElement(proj_layers, "maplayer", attrib={
            "type": "vector",
            "geometry": geom_str,
            "wkbType": wkb_type,
            "maxScale": "0",
            "minScale": "1e+08",
            "autoRefreshEnabled": "0",
            "hasScaleBasedVisibilityFlag": "0",
            "simplifyDrawingHints": simplify_hints,
            "simplifyDrawingTol": "1",
            "simplifyAlgorithm": "0",
            "simplifyMaxScale": "1",
            "simplifyLocal": "1",
            "readOnly": "0",
        })
        ET.SubElement(ml, "id").text = emb_id
        ET.SubElement(ml, "datasource").text = datasource
        ET.SubElement(ml, "layername").text = table_name
        provider_el = ET.SubElement(ml, "provider", attrib={"encoding": "UTF-8"})
        provider_el.text = "ogr"

        # CRS from GPKG metadata (matches actual data in file)
        crs_info = layer_crs.get(lid)
        if not crs_info:
            # Fallback: build CRS info from GPKG metadata
            crs_info = {'authid': meta.get('authid', 'EPSG:4326')}
            if meta.get('wkt'):
                crs_info['wkt'] = meta['wkt']
            if meta.get('proj4'):
                crs_info['proj4'] = meta['proj4']
            if meta.get('srid') is not None:
                crs_info['srid'] = meta['srid']
            if meta.get('description'):
                crs_info['description'] = meta['description']
        srs = ET.SubElement(ml, "srs")
        _build_srs_xml(srs, crs_info)

        # Embed style from source layer (renderer, labeling, etc.)
        style_xml = layer_styles.get(lid)
        if style_xml:
            _embed_style_elements(ml, style_xml)

    # Serialize with DOCTYPE
    xml_body = ET.tostring(root, encoding="unicode", xml_declaration=True)
    doctype = "<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>\n"
    # Insert DOCTYPE after XML declaration
    if xml_body.startswith("<?xml"):
        decl_end = xml_body.index("?>") + 2
        return xml_body[:decl_end] + "\n" + doctype + xml_body[decl_end:]
    return doctype + xml_body


def _build_panels_xml(root: ET.Element, props: ET.Element, panels: Any, places: Dict[str, Tuple[str, str]]) -> None:
    """The panels among the layers of the file, as FilterMate keeps them in a project, and the links they count by, as
    relations of the project: a GeoPackage has none of the keys of a database."""
    from ..modules import carried
    there = carried.moved(panels, places)
    entries = carried.entries(there)
    if not entries:
        return
    scope = ET.SubElement(props, "FilterMate")
    for key, value in entries.items():
        entry = ET.SubElement(scope, key, attrib={"type": "bool" if isinstance(value, bool) else "QString"})
        entry.text = str(value).lower() if isinstance(value, bool) else value
    if not there.links:
        return
    names = dict(places.values())
    relations = ET.SubElement(root, "relations")
    for number, link in enumerate(there.links, 1):
        relation = ET.SubElement(relations, "relation", attrib={
            "id": f"filtermate_{number:03d}_{uuid.uuid4().hex[:8]}",
            "name": f"{names[link.parent]} → {names[link.child]}",
            "referencedLayer": link.parent, "referencingLayer": link.child, "strength": "Association"})
        ET.SubElement(relation, "fieldRef", attrib={
            "referencedField": link.parent_field, "referencingField": link.child_field})


def _build_tree_xml(
    parent_el: ET.Element,
    node: dict,
    embedded_ids: Dict[str, str],
    layer_map: Dict[str, str],
    gpkg_meta: Dict[str, dict],
    gpkg_filename: str,
) -> None:
    """Recursively build <layer-tree-group> / <layer-tree-layer> elements."""
    for child in node.get("children", []):
        if child["type"] == "group":
            group_el = ET.SubElement(parent_el, "layer-tree-group", attrib={
                "name": child["name"],
                "expanded": "1",
                "checked": "Qt::Checked",
            })
            cp = ET.SubElement(group_el, "customproperties")
            ET.SubElement(cp, "Option")
            _build_tree_xml(
                group_el, child, embedded_ids, layer_map,
                gpkg_meta, gpkg_filename,
            )
        elif child["type"] == "layer":
            lid = child["layer_id"]
            if lid not in embedded_ids:
                continue
            emb_id = embedded_ids[lid]
            table_name = layer_map[lid]
            datasource = f"./{gpkg_filename}|layername={table_name}"

            layer_el = ET.SubElement(parent_el, "layer-tree-layer", attrib={
                "id": emb_id,
                "source": datasource,
                "providerKey": "ogr",
                "name": table_name,
                "expanded": "0",
                "checked": "Qt::Checked",
            })
            cp = ET.SubElement(layer_el, "customproperties")
            ET.SubElement(cp, "Option")


# ---------------------------------------------------------------------------
# GPKG sqlite3 writer
# ---------------------------------------------------------------------------

def _insert_project_into_gpkg(
    gpkg_path: str,
    project_name: str,
    xml_str: str,
) -> None:
    """Insert the project XML into the GPKG's qgis_projects table.

    Uses the QGIS GeoPackage project storage format:
    - Table: qgis_projects (name TEXT PK, metadata BLOB, content BLOB)
    - Content is hex-encoded QGZ (ZIP containing .qgs XML)
    - QGIS always calls unzip() on storage-retrieved projects (no format check)
    """
    xml_bytes = xml_str.encode("utf-8")

    # Wrap XML in QGZ format (ZIP archive containing a .qgs file).
    # QGIS unconditionally calls unzip() on project storage content
    # (see QgsProject::read() — no isZipFile check for storage URIs).
    qgz_buffer = io.BytesIO()
    with zipfile.ZipFile(qgz_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{project_name}.qgs", xml_bytes)
    qgz_bytes = qgz_buffer.getvalue()

    # QGIS stores content as hex-encoded text (see writeProject in
    # qgsgeopackageprojectstorage.cpp: content.toHex())
    hex_content = qgz_bytes.hex()

    # Metadata JSON matching QGIS format
    metadata = (
        f'{{"last_modified_time": "{datetime.now().isoformat()}", '
        f'"last_modified_user": "FilterMate"}}'
    )

    conn = sqlite3.connect(gpkg_path)
    try:
        cur = conn.cursor()

        # Create table if needed (matches QgsGeoPackageProjectStorage schema)
        cur.execute(
            "CREATE TABLE IF NOT EXISTS qgis_projects ("
            "  name TEXT PRIMARY KEY NOT NULL,"
            "  metadata BLOB,"
            "  content BLOB"
            ")"
        )

        # Register GPKG extension (URL matches QGIS source)
        try:
            cur.execute(
                "INSERT OR IGNORE INTO gpkg_extensions "
                "(table_name, column_name, extension_name, definition, scope) "
                "VALUES ('qgis_projects', NULL, 'qgis', "
                "'https://github.com/qgis/QGIS', 'read-write')"
            )
        except sqlite3.OperationalError:
            pass  # gpkg_extensions might not exist in minimal GPKGs

        # Insert or replace the project (content as hex-encoded QGZ)
        cur.execute(
            "INSERT OR REPLACE INTO qgis_projects (name, metadata, content) "
            "VALUES (?, ?, ?)",
            (project_name, metadata, hex_content),
        )

        conn.commit()
        logger.debug(
            f"Inserted project '{project_name}' into GPKG "
            f"({len(xml_bytes)} bytes XML, {len(qgz_bytes)} bytes QGZ, "
            f"{len(hex_content)} chars hex)"
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# layer_styles writer — closes audit findings H1 (GPKG+CRS) and H2 (streaming
# GPKG) where save_styles was silently dropped because the writer paths
# bypassed processing.run("qgis:package", SAVE_STYLES=True).
# ---------------------------------------------------------------------------

# Standard QGIS layer_styles schema. Matches the table that
# processing.run("qgis:package", SAVE_STYLES=True) creates and that
# QgsVectorLayer.loadNamedStyle reads on import.
_LAYER_STYLES_DDL = """
CREATE TABLE IF NOT EXISTS layer_styles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    f_table_catalog TEXT(256),
    f_table_schema TEXT(256),
    f_table_name TEXT(256),
    f_geometry_column TEXT(256),
    styleName TEXT(30),
    styleQML TEXT,
    styleSLD TEXT,
    useAsDefault BOOLEAN,
    description TEXT,
    owner TEXT(30),
    ui TEXT(30),
    update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""


def write_layer_styles_to_gpkg(gpkg_path, layers_with_table_names) -> bool:
    """Embed QGIS QML styles into the GeoPackage's ``layer_styles`` table.

    Mirrors ``processing.run("qgis:package", SAVE_STYLES=True)`` for export
    paths that bypass that algorithm — specifically the GPKG reprojection
    branch (audit H1) and the streaming GPKG path (audit H2).

    Without this, layers in those branches end up without embedded styles
    even when the user ticked "Save styles" in the export dialog.

    Args:
        gpkg_path: Path to the exported GPKG file.
        layers_with_table_names: Iterable of ``(layer, table_name)`` tuples
            where ``layer`` is a QgsVectorLayer (or duck-type with the same
            ``exportNamedStyle`` interface) and ``table_name`` is the name
            of the table the layer was written under in the GPKG. The
            geometry column for each table is read from
            ``gpkg_geometry_columns``; tables without a geometry column
            entry get ``f_geometry_column = ''``.

    Returns:
        True on success, False on failure (logged at error level).
    """
    if not QGIS_AVAILABLE:
        logger.warning("QGIS not available - cannot write layer styles to GPKG")
        return False

    if not os.path.isfile(gpkg_path):
        logger.warning(f"GPKG file not found: {gpkg_path}")
        return False

    layer_list = list(layers_with_table_names)
    if not layer_list:
        return True  # nothing to embed; not an error

    try:
        from qgis.PyQt.QtXml import QDomDocument
    except ImportError:
        logger.error("QtXml unavailable — cannot serialize styles to QML")
        return False

    try:
        conn = sqlite3.connect(gpkg_path)
        try:
            cur = conn.cursor()
            cur.execute(_LAYER_STYLES_DDL)

            # Read geometry column names from gpkg_geometry_columns for each
            # table. Falls back to '' when missing (non-spatial tables).
            geom_columns = {}
            try:
                cur.execute(
                    "SELECT table_name, column_name FROM gpkg_geometry_columns"
                )
                for row in cur.fetchall():
                    geom_columns[row[0]] = row[1] or ""
            except sqlite3.OperationalError:
                # gpkg_geometry_columns missing — leave geom_columns empty.
                # Result: f_geometry_column = '' for all tables. Acceptable.
                pass

            embedded = 0
            for layer, table_name in layer_list:
                if not table_name:
                    logger.warning(
                        f"Skipping layer '{getattr(layer, 'name', lambda: '?')()}' "
                        f"— no table_name supplied"
                    )
                    continue

                # Serialize the layer's named style to QML XML.
                try:
                    doc = QDomDocument()
                    layer.exportNamedStyle(doc)
                    style_qml = doc.toString()
                except Exception as e:
                    logger.warning(
                        f"exportNamedStyle failed for '{table_name}': {e}"
                    )
                    continue

                if not style_qml:
                    logger.debug(f"Empty style for '{table_name}', skipping")
                    continue

                f_geometry_column = geom_columns.get(table_name, "")
                style_name = layer.name() if hasattr(layer, 'name') else table_name

                # Match the column order produced by qgis:package so QGIS reads
                # the row identically on Project > Open from > GeoPackage.
                cur.execute(
                    "INSERT INTO layer_styles "
                    "(f_table_catalog, f_table_schema, f_table_name, "
                    " f_geometry_column, styleName, styleQML, styleSLD, "
                    " useAsDefault, description, owner, ui) "
                    "VALUES ('', '', ?, ?, ?, ?, '', 1, '', '', '')",
                    (table_name, f_geometry_column, style_name, style_qml),
                )
                embedded += 1

            conn.commit()
            logger.info(
                f"Embedded {embedded}/{len(layer_list)} layer styles into "
                f"{gpkg_path} (layer_styles table)"
            )
            return embedded > 0
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"Failed to write layer_styles to GPKG: {e}", exc_info=True)
        return False
