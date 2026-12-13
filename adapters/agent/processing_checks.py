"""Bounded observations of the files and geometries produced by Processing."""
from __future__ import annotations

import math

MAX_EXACT_PIXELS = 65_536
SAMPLE_WINDOW = 16
MAX_NETWORK_FEATURES = 2_000
MAX_NETWORK_VERTICES = 50_000
MAX_ZONAL_FEATURES = 2_000


def _window_offsets(size, window):
    count = min(3, size // window)
    if count <= 1:
        return [(size - window) // 2]
    return [i * (size - window) // (count - 1) for i in range(count)]


def raster_pixel_coverage(layer, *, include_value_range=False):
    """Count valid native-grid pixels, exhaustively on small outputs and in windows on larger ones."""
    from qgis.core import QgsRectangle

    provider = layer.dataProvider()
    width, height = layer.width(), layer.height()
    bounds = layer.extent()
    if provider is None or layer.bandCount() != 1 or width <= 0 or height <= 0 or bounds.isEmpty():
        return None
    total = width * height
    exact = total <= MAX_EXACT_PIXELS
    columns, rows = (width, height) if exact else (min(width, SAMPLE_WINDOW), min(height, SAMPLE_WINDOW))
    dx, dy = bounds.width() / width, bounds.height() / height
    left, top = bounds.xMinimum(), bounds.yMaximum()
    valid, checked = 0, 0
    minimum, maximum = math.inf, -math.inf
    for y in _window_offsets(height, rows):
        for x in _window_offsets(width, columns):
            window = bounds if exact else QgsRectangle(left + x * dx, top - (y + rows) * dy,
                                                       left + (x + columns) * dx, top - y * dy)
            block = provider.block(1, window, columns, rows)
            if block is None or not block.isValid() or block.width() != columns or block.height() != rows:
                continue
            checked += columns * rows
            for row in range(rows):
                for col in range(columns):
                    if block.isNoData(row, col):
                        continue
                    value = block.value(row, col)
                    if not math.isfinite(value):
                        continue
                    valid += 1
                    if include_value_range:
                        minimum = min(minimum, value)
                        maximum = max(maximum, value)
    if not checked:
        return None
    result = {"method": "exact" if exact else "sampled", "valid_pixels": valid,
              "checked_pixels": checked, "total_pixels": total}
    if include_value_range and valid:
        result["value_range"] = [minimum, maximum]
    return result


def zonal_result_coverage(layer, statistics):
    """Use the returned Count, or the presence of a finite Mean, to check which zones have values."""
    from qgis.core import Qgis, QgsFeatureRequest

    selected = sorted(set(statistics))
    uses_count = 0 in selected
    statistic = 0 if uses_count else 2
    if statistic not in selected or len(selected) > layer.fields().count():
        return None
    # QGIS appends the chosen fields in algorithm order. A sink may prepend its primary key and rename fields.
    fields = layer.fields()
    first = fields.count() - len(selected)
    field = first + selected.index(statistic)
    request = QgsFeatureRequest()
    flags = getattr(Qgis, "FeatureRequestFlag", QgsFeatureRequest)
    request.setFlags(flags.NoGeometry).setSubsetOfAttributes([field]).setLimit(MAX_ZONAL_FEATURES + 1)
    observed = {"zones_checked": 0, "zones_without_values": 0, "complete": True}
    if 2 in selected:
        observed["mean_field"] = fields.at(first + selected.index(2)).name()
    for index, feature in enumerate(layer.getFeatures(request)):
        if index == MAX_ZONAL_FEATURES:
            observed["complete"] = False
            break
        value = feature[field]
        observed["zones_checked"] += 1
        if not isinstance(value, (int, float)) or not math.isfinite(value) or (uses_count and value <= 0):
            observed["zones_without_values"] += 1
    return observed


def _line_components(geometry, limit):
    """Count connected components across the vertices of a single route area."""
    parents = {}
    components, seen = 0, 0

    def root(vertex):
        while parents[vertex] != vertex:
            parents[vertex] = parents[parents[vertex]]
            vertex = parents[vertex]
        return vertex

    for part in geometry.constParts():
        previous = None
        for point in part.vertices():
            seen += 1
            if seen > limit:
                return None, seen
            vertex = (point.x(), point.y())
            if not all(math.isfinite(value) for value in vertex):
                return None, seen
            if vertex not in parents:
                parents[vertex] = vertex
                components += 1
            if previous is not None:
                a, b = root(previous), root(vertex)
                if a != b:
                    parents[b] = a
                    components -= 1
            previous = vertex
    return components, seen


def service_area_connectivity(layer):
    """Inspect each output separately. Two start points may legitimately reach separate networks."""
    from qgis.core import QgsFeatureRequest

    request = QgsFeatureRequest().setNoAttributes().setLimit(MAX_NETWORK_FEATURES + 1)
    observed = {"areas_checked": 0, "disconnected_areas": 0, "empty_areas": 0,
                "max_components": 0, "complete": True}
    remaining = MAX_NETWORK_VERTICES
    for index, feature in enumerate(layer.getFeatures(request)):
        if index == MAX_NETWORK_FEATURES:
            observed["complete"] = False
            break
        geometry = feature.geometry()
        if geometry.isEmpty():
            observed["empty_areas"] += 1
            continue
        components, used = _line_components(geometry, remaining)
        if components is None:
            observed["complete"] = False
            break
        remaining -= used
        observed["areas_checked"] += 1
        observed["disconnected_areas"] += int(components > 1)
        observed["max_components"] = max(observed["max_components"], components)
    return observed


def service_area_reached_points(layer):
    """Count only the native `within` points, excluding nodes outside the travel budget."""
    from qgis.core import QgsFeatureRequest

    fields = layer.fields()
    last = fields.count() - 1
    if last < 1 or fields.at(last).name().split("_", 1)[0].lower() != "start":
        return None
    # QGIS 3.22 can drop the appended type field when a start layer has a field with that name. In that case the
    # output's last field contains the native classification. In current releases it contains the coordinates.
    indices = [last]
    if fields.at(last - 1).name().split("_", 1)[0].lower() == "type":
        indices.append(last - 1)
    request = QgsFeatureRequest().setSubsetOfAttributes(indices).setLimit(MAX_NETWORK_FEATURES + 1)
    counts = dict.fromkeys(indices, 0)
    has_within = set()
    categories = ("within", "upper", "lower")
    for number, feature in enumerate(layer.getFeatures(request)):
        if number == MAX_NETWORK_FEATURES:
            return None
        for index in indices:
            if index not in counts:
                continue
            category = feature.attribute(index)
            if category not in categories:
                del counts[index]
            elif category == "within":
                has_within.add(index)
                geometry = feature.geometry()
                if not geometry.isEmpty():
                    counts[index] += geometry.constGet().nCoordinates()
    return next((counts[index] for index in indices if index in counts and index in has_within), None)
