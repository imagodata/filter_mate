# -*- coding: utf-8 -*-
"""Measures of the agent: square metres and metres, on the ellipsoid, whatever the CRS and the settings of the project.

``$area``, ``$length`` and ``$perimeter`` are measured by QGIS from the variables of the expression context
(``project_ellipsoid``, ``project_distance_units``, ``project_area_units``, and ``_layer_crs`` of the layer). A context
without them (the one of a Processing run: 2026-11-29, ``$area >= 10000`` kept nothing on a layer in degrees) or a project
with no ellipsoid or with other units measures in the units of the CRS of the layer. :func:`measure_scope` gives a scope
to append last, which overrides them, without touching the settings of the project. Planar functions (``area($geometry)``,
``buffer``...) cannot be made right that way: :func:`needs_metric_crs` says when a layer must be reprojected first.
"""
from __future__ import annotations

import re
from typing import Any, Collection, Dict, Optional

NO_ELLIPSOID = ('', 'NONE')
# Web Mercator keeps no distance or area but at the equator (+87 % of an area at 43 degrees of latitude).
_WEB_MERCATOR = frozenset({'EPSG:3857', 'EPSG:900913', 'EPSG:3785', 'ESRI:102100', 'ESRI:102113'})


def _safe(function, default: Any = '') -> Any:
    try:
        return function()
    except Exception:  # an API a version of QGIS does not have, a CRS without an ellipsoid
        return default


def measure_ellipsoid(crs=None, project=None) -> str:
    """The ellipsoid to measure on: the one of the project, else the one of ``crs`` ('' when it has none)."""
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    ellipsoid = _safe(project.ellipsoid) or ''
    if ellipsoid.upper() in NO_ELLIPSOID and crs is not None and crs.isValid():
        ellipsoid = _safe(crs.ellipsoidAcronym) or ''
    return '' if ellipsoid.upper() in NO_ELLIPSOID else ellipsoid


def measure_scope(crs=None, project=None):
    """A QgsExpressionContextScope for ``$area``, ``$length`` and ``$perimeter`` in square metres and metres.

    Append it after the project scope. Its ellipsoid is the one of the project or, when it has none, the one of
    ``crs`` (the CRS of the layer measured): never a planar measure in degrees, nor in the units of a projection.
    """
    from qgis.core import QgsExpressionContextScope, QgsProject, QgsUnitTypes
    project = project or QgsProject.instance()
    scope = QgsExpressionContextScope()
    ellipsoid = measure_ellipsoid(crs, project)
    # Settings of the project are never changed: the variables of this scope shadow the ones of its project scope.
    scope.setVariable('project_ellipsoid', ellipsoid or 'NONE')
    scope.setVariable('project_distance_units', QgsUnitTypes.encodeUnit(metres()))
    scope.setVariable('project_area_units', QgsUnitTypes.encodeUnit(square_metres()))
    return scope


def metres():
    from qgis.core import QgsUnitTypes
    holder = QgsUnitTypes.DistanceUnit
    return getattr(holder, 'Meters', None) or getattr(holder, 'DistanceMeters')


def square_metres():
    from qgis.core import QgsUnitTypes
    holder = QgsUnitTypes.AreaUnit
    return getattr(holder, 'SquareMeters', None) or getattr(holder, 'AreaSquareMeters')


# A measure of an expression; the texts and the names of fields between quotes are matched first, to be left alone.
_MEASURED = re.compile(r"""'(?:[^'\\]|\\.|'')*'|"(?:[^"]|"")*"|\$(?P<measure>area|length|perimeter)\b""", re.IGNORECASE)
# How QGIS writes a unit (QgsUnitTypes.encodeUnit), said in words; another one is said as QGIS writes it.
_UNIT_WORDS = {'km': 'kilometres', 'mi': 'miles', 'yd': 'yards', 'ft2': 'square feet', 'y2': 'square yards',
               'ac': 'acres', 'mi2': 'square miles', 'ha': 'hectares', 'km2': 'square kilometres',
               'nm2': 'square nautical miles', 'cm2': 'square centimetres', 'mm2': 'square millimetres'}


def _measures_in(text: str) -> bool:
    return any(found.group('measure') for found in _MEASURED.finditer(text or ''))


def project_units(project=None) -> str:
    """The units the project shows its measures in, "distances in feet, areas in acres"; what is in metres is left out.

    '' in metres and square metres, and for the units that measure nothing on the ground (degrees, unknown).
    """
    from qgis.core import QgsProject, QgsUnitTypes
    project = project or QgsProject.instance()
    said = []
    for what, unit, plain in (('distances', _safe(project.distanceUnits, None), metres()),
                              ('areas', _safe(project.areaUnits, None), square_metres())):
        code = '' if unit in (None, plain) else str(_safe(lambda unit=unit: QgsUnitTypes.encodeUnit(unit)) or '')
        if code and code not in ('degrees', 'deg2', '<unknown>'):
            said.append(f"{what} in {_UNIT_WORDS.get(code, code)}")
    return ', '.join(said)


def project_measure_problem(layer, text: str) -> str:
    """Why ``$area``, ``$length`` or ``$perimeter`` of ``text``, kept in a style or a form, cannot be put in metres.

    What QGIS keeps is evaluated later, with the measure settings of the project. With no ellipsoid, a layer in degrees
    or in Web Mercator is measured on the plane: no factor makes it right. '' otherwise: see :func:`kept_in_metres`.
    """
    if not _measures_in(text):
        return ''
    if measure_ellipsoid() or not needs_metric_crs(layer.crs()):
        return ''
    return (f"$area, $length and $perimeter follow the measure settings of the project (no ellipsoid, on a layer in "
            f"{crs_label(layer.crs())}): they would not be in metres. Choose an ellipsoid in Project Properties > General > "
            "Measurements, or compute the value in a field first (add_field with a formula)")


def with_factors(text: str, factors: Dict[str, str]) -> str:
    """``text`` with each measure of ``factors`` multiplied by its factor: ``$area`` becomes ``($area * 0.09290304)``.

    A measure whose factor the expression already holds as a number is left as it is, however it is written
    (``$area * 0.09290304 / 10000``): read back from a style and sent again, it must not be converted twice.
    """
    outside = _MEASURED.sub(lambda found: found.group(0) if found.group('measure') else ' ', text)
    written = {factor for factor in factors.values()
               if factor and re.search(rf'(?<![\d.]){re.escape(factor)}(?![\d.])', outside)}

    def one(found) -> str:
        factor = factors.get((found.group('measure') or '').lower())
        if not factor or factor in written:
            return found.group(0)
        return f'({found.group(0)} * {factor})'
    return _MEASURED.sub(one, text)


def kept_in_metres(layer, text: str, current: Collection[str] = ()) -> str:
    """``text``, an expression QGIS keeps (a rule, a label, a form), whose measures stay in metres and square metres.

    The project of someone who works in feet gives ``$area`` in square feet there: it was refused until 2026-12-26.
    The factor is that of the units the project has now. An expression the layer already holds (``current``) is
    left as it is: the user may have written it for their units, and the model only sends it again (a bigger label).

    Raises:
        ValueError: The measures cannot be put in metres (:func:`project_measure_problem`), or the layer has no CRS:
            QGIS then measures on the plane, whatever the units, and no factor applies.
    """
    if text in current:
        return text
    problem = project_measure_problem(layer, text)
    if problem:
        raise ValueError(problem)
    if not _measures_in(text):
        return text
    from qgis.core import QgsProject, QgsUnitTypes
    project = QgsProject.instance()

    def factor(unit, plain) -> str:
        value = 1.0 if unit in (None, plain) else float(QgsUnitTypes.fromUnitToUnitFactor(unit, plain))
        return '' if value == 1.0 else format(value, '.9g')  # nine digits: longer numbers are refused in a style
    length = factor(_safe(project.distanceUnits, None), metres())
    factors = {'area': factor(_safe(project.areaUnits, None), square_metres()), 'length': length, 'perimeter': length}
    if any(factors.values()) and not layer.crs().isValid():
        raise ValueError("the layer has no CRS: $area, $length and $perimeter cannot be put in metres. Give it its "
                         "CRS first, or compute the value in a field")
    return with_factors(text, factors)


def measure_context(layer):
    """The global, project and layer variables of ``layer`` with the measures in metres (a QgsExpressionContext)."""
    from qgis.core import QgsExpressionContext, QgsExpressionContextUtils
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    context.appendScope(measure_scope(layer.crs()))
    return context


def is_web_mercator(crs) -> bool:
    return crs is not None and (_safe(crs.authid) or '').upper() in _WEB_MERCATOR


def needs_metric_crs(crs) -> bool:
    """True when a planar measure in ``crs`` is not in metres, or not true: degrees, feet, Web Mercator."""
    if crs is None or not crs.isValid():
        return False
    if crs.isGeographic():
        return True
    if is_web_mercator(crs):
        return True
    return _safe(crs.mapUnits, None) != metres()


def crs_label(crs) -> str:
    """``EPSG:4326`` or, for a CRS of its own, its description."""
    if crs is None:
        return ''
    return _safe(crs.authid) or (_safe(crs.toProj) or _safe(crs.description) or 'a custom CRS')[:120]


def metric_crs_for(layer, purpose: str = 'distances') -> Optional[Any]:
    """The CRS in metres to measure ``layer`` in: the one of the project when it is one, else a suggested one.

    The CRS of the project when it is projected, in metres and not Web Mercator. Else the first projection in metres
    ``suggest_crs`` proposes for the data of the layer (``purpose``: areas, distances, shapes), else the UTM zone of its
    centre. None when the layer has no extent to place it.
    """
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject
    project_crs = QgsProject.instance().crs()
    if project_crs.isValid() and not needs_metric_crs(project_crs):
        return project_crs
    try:
        from .project_control import suggest_crs
        custom = None
        for row in suggest_crs([layer.id()], purpose).get('suggestions', []):
            crs = QgsCoordinateReferenceSystem(row['crs'])
            if crs.isValid() and not needs_metric_crs(crs):
                if crs.authid():  # an official system first: a CRS made for the data has no name to give back
                    return crs
                custom = custom or crs
        if custom is not None:
            return custom
    except (ValueError, KeyError, TypeError):
        pass
    try:
        from ...core.agent.projections import utm
        from qgis.core import QgsCoordinateTransform
        wgs84 = QgsCoordinateReferenceSystem('EPSG:4326')
        centre = QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance().transformContext()).transform(
            layer.extent().center())
        crs = QgsCoordinateReferenceSystem(utm(centre.x(), centre.y())[0])
        return crs if crs.isValid() else None
    except Exception:  # no extent, a CRS that cannot be transformed
        return None
