"""What a range and a list of values read on a point cloud.

A cloud has no feature to read, to count nor to select. Its attributes are known by the statistics QGIS keeps of it:
the extremes written in the file, then what it reads in the background once the layer is open, of about a million
points when there are more. A class of a few points may be missing there, and no count is shown
(``point_cloud_layer_adapter.class_counts``). What these widgets choose goes into the filter of the cloud (its subset
string), as the one of a vector layer does: the pass, Unfilter and Undo are the same.
"""
from qgis.core import QgsField, QgsFields
from qgis.PyQt.QtCore import QCoreApplication, QVariant

from ...core.modules.errors import WidgetError
from ...core.modules.cloud_cut import CLOUD_CUT, FIELD as CUT_FIELD
from ...core.modules.widget_types import LAS, RANGE, VALUES
from ..qgis.point_cloud_capability import is_point_cloud_layer as is_cloud  # noqa: F401 - cloud_rows.is_cloud
from ..qgis.point_cloud_layer_adapter import (
    _read_attribute_names, _to_float, class_counts, cloud_statistics, read_whole, sampled_class_counts,
)

try:
    from ...filtermate_core.domain import point_cloud_attributes as attributes
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain import point_cloud_attributes as attributes

# Offered first; the others of the cloud follow, in its order.
FIRST = (attributes.CLASSIFICATION, attributes.Z, attributes.INTENSITY, attributes.RETURN_NUMBER,
         attributes.NUMBER_OF_RETURNS)
# The attributes QGIS counts by value, the same from 3.28 to 4.4: those a list of values can show.
LISTED = (attributes.CLASSIFICATION, attributes.RETURN_NUMBER, attributes.NUMBER_OF_RETURNS, "PointSourceId",
          "ScannerChannel", "ScanDirectionFlag", "EdgeOfFlightLine", "Synthetic", "KeyPoint", "Withheld", "Overlap")
# QgsPointCloudAttribute::DataType: a float, a double.
_DECIMAL_TYPES = (8, 9)


def _tr(text):
    return QCoreApplication.translate("AgentWidgets", text)


def _listed(name):
    return (attributes.canonical_attribute_name(name) or name) in LISTED


def names(layer, kind=""):
    """The attributes of a cloud a widget of this kind can filter; X and Y are the map. A section draws elevations."""
    if kind == CLOUD_CUT:
        return [CUT_FIELD]
    found = [name for name in _read_attribute_names(layer) if name not in attributes.NON_CONDITION_ATTRIBUTES]
    found.sort(key=lambda name: FIRST.index(name) if name in FIRST else len(FIRST))
    return [name for name in found if kind != VALUES or _listed(name)]


def spelled(layer, name):
    """The attribute ``name`` as the cloud writes it, whatever its case or its other name (NIR, ScanAngle): its filter
    knows no other. ``name`` itself when the cloud has none like it."""
    known = names(layer)
    wanted = attributes.canonical_attribute_name(name)
    return name if name in known else next((held for held in known if held.lower() == str(name).lower()
                                            or wanted and attributes.canonical_attribute_name(held) == wanted), name)


def fields(layer, kind=""):
    """``names`` as fields, for the field picker of QGIS: a cloud has none."""
    found = QgsFields()
    for name in names(layer, kind):
        found.append(QgsField(name, QVariant.Int if _whole(layer, name) else QVariant.Double))
    return found


def kind_for(name):
    """The widget that suits an attribute: the list of the classes, of the returns; else a range."""
    return VALUES if _listed(name) else RANGE


def title(name, kind=""):
    """The name of a widget of an attribute that is given none, in the words of EXPLORING."""
    if kind == CLOUD_CUT:
        return _tr("Section")
    if attributes.canonical_attribute_name(name) == attributes.CLASSIFICATION:
        return _tr("Classes")
    return QCoreApplication.translate("PointCloudExploringPanel", attributes.attribute_info(name).label)


def _whole(layer, name):
    """Whether an attribute holds whole numbers: as the standard says, else by its type in the cloud."""
    if attributes.canonical_attribute_name(name) is not None:
        return attributes.attribute_info(name).integer
    for attribute in layer.attributes().attributes():
        if attribute.name() == name:
            kind = attribute.type()
            return int(getattr(kind, "value", kind)) not in _DECIMAL_TYPES
    return False


def options(layer, kind, field):
    """What ``kind`` is made from on the attribute ``field`` of a cloud (``widget_types.make_range``, ``make_values``).

    Raises:
        WidgetError: In the words of the user: another kind, no such attribute, statistics not read yet.
    """
    if kind == CLOUD_CUT:
        from .cloud_cuts import refusal as unreadable
        if unreadable(layer):
            raise WidgetError(unreadable(layer))
        return {}
    if field not in names(layer):
        raise WidgetError(_tr("The point cloud “{0}” has no attribute “{1}” to filter.").format(layer.name(), field))
    if kind == VALUES and not _listed(field):
        raise WidgetError(_tr("“{0}” is a measure: a range filters it, not a list of values.").format(field))
    if kind not in (VALUES, RANGE):
        raise WidgetError(refusal())
    if kind == RANGE and field == attributes.Z and layer.providerType() == "ept":
        # QGIS gives them as the file stores them, before its scale and its origin (none at all in 3.28)
        raise WidgetError(_tr("QGIS does not give the elevations of “{0}”, an EPT cloud: filter a COPC copy of it.")
                          .format(layer.name()))
    stats = cloud_statistics(layer)
    # Statistics read through a filter would leave classes and elevations out of the widget for good: the whole
    # cloud is read first (in the background, once), and the widget made then.
    if stats is None or not read_whole(layer):
        raise WidgetError(_unread(layer, field))
    stats = cloud_statistics(layer)
    if kind == VALUES:
        codes = sampled_class_counts(stats, field)
        if not codes:
            raise WidgetError(_unread(layer, field))
        las = attributes.canonical_attribute_name(field) == attributes.CLASSIFICATION
        return dict(values=sorted(codes), coding=LAS if las else "")
    low, high = _to_float(stats.minimum(field)), _to_float(stats.maximum(field))
    if low is None or high is None:
        raise WidgetError(_unread(layer, field))
    return dict(minimum=low, maximum=high, integer=_whole(layer, field) and low.is_integer() and high.is_integer())


def points(layer, field):
    """``{value: points}`` of an attribute over the whole cloud, whatever filters it; None when QGIS has not read it
    whole (it samples a large one: those counts are far from the true ones) or not yet."""
    counts = class_counts(layer, field)
    return counts if counts and min(counts.values()) >= 0 else None


def refusal():
    return _tr("A point cloud takes a range, a list of values or a section: it has no features to count nor to draw.")


def _unread(layer, field):
    return _tr("QGIS has not read the values of “{1}” in “{0}” yet: try again in a moment.").format(
        layer.name(), field)


def value_colors(layer, field, values=None):
    """``{value: colour}`` the map draws ``values`` with (None: every value of its legend): the classes of a cloud drawn
    by this attribute, but those unticked in its legend. Nothing for a cloud drawn another way (its elevation, its
    colours)."""
    renderer = layer.renderer()
    categories = getattr(renderer, "categories", None)
    if not callable(categories) or renderer.attribute() != field:
        return {}
    drawn = {category.value(): category.color().name() for category in categories() if category.renderState()}
    return drawn if values is None else {value: drawn[value] for value in values if value in drawn}
