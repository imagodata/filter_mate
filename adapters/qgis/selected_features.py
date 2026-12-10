"""Feature requests for the intersection of a layer's selection and its visible rows."""


def filter_selected(request, layer):
    """Keep the layer subset even when the provider's random FID reads bypass it."""
    ids = layer.selectedFeatureIds()
    if not ids or layer.providerType() != "ogr" or not layer.subsetString():
        request.setFilterFids(ids)
        return

    # OGR applies subsets to sequential reads, but its direct reads by FID can skip them.
    # Use its exposed FID column where possible so GeoPackage can use the primary-key index.
    from qgis.core import QgsExpression

    key = "$id"
    indexes = layer.primaryKeyAttributes()
    if len(indexes) == 1 and not layer.isEditable():
        key = QgsExpression.quotedColumnRef(layer.fields().at(indexes[0]).name())
    values = ", ".join(str(int(fid)) for fid in ids)
    request.setFilterExpression(f"{key} IN ({values})")
