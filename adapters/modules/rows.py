"""Resolve tab row descriptions against actual project layers."""
from qgis.core import QgsExpression, QgsFeatureRequest, QgsProject

from ...core.modules import kinds, model
from ...core.modules.cross import MAX_CHOSEN
from ...core.modules.errors import WidgetError
from ..agent.agent_widgets import _plain, quote_field, quote_value
from .store import layer_of


def _layer(reference, project):
    layer = layer_of(dict(layer_id=reference, layer_name=reference), project)
    if layer is None:
        raise WidgetError(f"No unambiguous vector layer {reference!r} in the project.")
    return layer


def create_row(modules, module_id, kind, layer="", title="", project=None, **args):
    project = project if project is not None else QgsProject.instance()
    descriptor = kinds.get(kind)
    if descriptor is None:
        raise WidgetError("Unknown row kind.")
    tab = next((item for item in modules if item["id"] == module_id), None)
    if tab is None:
        raise WidgetError("No such custom panel.")
    target = _layer(layer, project)
    # Match the dashboard's source policy before fields, extrema or distinct values can read a service.
    from ..public_api.introspection import _refuse_web_service
    try:
        _refuse_web_service(target)
    except ValueError as exc:
        raise WidgetError(str(exc)) from None
    field = args.get("field") or ""
    index = target.fields().lookupField(field) if field else -1
    if field and index < 0:
        raise WidgetError(f"No field {field!r} in {target.name()!r}: see describe_layer.")
    definition = target.fields().at(index) if index >= 0 else None
    if definition is not None:
        # As the layer spells it: lookupField also finds a name in another case, or an alias, and a provider that
        # reads the filter as SQL (PostGIS) refuses a quoted name that is not exactly its column.
        field = definition.name()
    if descriptor.role == kinds.FIELD:
        if definition is None:
            raise WidgetError("A filtering row needs a field.")
        if any(row.get("layer_id") == target.id() and row.get("field") == field
               and kinds.get(row.get("kind")) is not None and kinds.get(row["kind"]).role == kinds.FIELD
               for row in tab["rows"]):
            raise WidgetError(f"A row of this panel already filters {field!r} of this layer.")
    if kind in ("range", "stat") and (kind == "range" or args.get("aggregate") not in (None, "", "count")):
        if definition is None or not definition.isNumeric():
            raise WidgetError("This row needs a numeric field.")
    options = dict(args)
    if kind == "range":
        low, high = _plain(target.minimumValue(index)), _plain(target.maximumValue(index))
        options.update(minimum=low, maximum=high, integer=isinstance(low, int) and isinstance(high, int))
    elif kind == "values":
        options["values"] = [_plain(value) for value in target.uniqueValues(index, 51)]
    elif kind == "chart":
        if definition is None:
            raise WidgetError("A chart needs a field.")
        options["numeric"] = definition.isNumeric()
    elif kind == "cross":
        from ..qgis.source_capability_probe import stable_key_for_layer
        key = stable_key_for_layer(target)
        if not key.is_field:
            raise WidgetError(f"{target.name()} has no unique key field: its features cannot be listed.")
        display = args.get("display") or next((f.name() for f in target.fields() if f.typeName().lower() in
                                               ("text", "string", "varchar")), key.name)
        if target.fields().lookupField(display) >= 0:
            display = quote_field(display)
        if QgsExpression(display).hasParserError():
            raise WidgetError("The display expression is invalid.")
        centroid_refs = args.get("centroid_targets") or []
        targets = []
        for ref in args.get("targets", []):
            resolved = _layer(ref, project)
            targets.append(dict(layer_id=resolved.id(), layer_name=resolved.name(),
                                centroid=resolved.id() in centroid_refs or resolved.name() in centroid_refs))
        if any(ref not in {value for t in targets for value in (t["layer_id"], t["layer_name"])}
               for ref in centroid_refs):
            raise WidgetError("A centroid target must belong to this row's targets.")
        options.update(key=key.name, display=display, targets=targets)
    base = dict(id=model.new_row_id(tab), kind=kind, layer_id=target.id(), layer_name=target.name(),
                field=field, title=title, show_title=bool(args.get("show_title", False)))
    return model.with_row(modules, module_id, descriptor.make(base, **options))[
        next(n for n, item in enumerate(modules) if item["id"] == module_id)]["rows"][-1]


def chosen_features(row, project=None):
    layer = layer_of(row, project)
    if layer is None:
        raise WidgetError("Its layer is no longer in the project.")
    if layer.fields().lookupField(row["key"]) < 0:
        raise WidgetError("The unique key field is no longer in the layer.")
    keys = row.get("chosen", [])[:MAX_CHOSEN]
    if not keys:
        return []
    expression = quote_field(row["key"]) + " IN (" + ", ".join(quote_value(key) for key in keys) + ")"
    return list(layer.getFeatures(QgsFeatureRequest().setFilterExpression(expression).setLimit(MAX_CHOSEN)))
