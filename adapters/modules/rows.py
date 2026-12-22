"""Resolve tab row descriptions against actual project layers."""
from qgis.core import QgsExpression, QgsFeatureRequest, QgsProject

from ...core.agent.panel_options import LayerFacts, check_layer_changes
from ...core.modules import kinds, model, raster_filter
from ...core.modules.choosers import CHOOSERS, PERIOD
from ...core.modules.cross import MAX_CHOSEN
from ...core.modules.errors import WidgetError
from ...core.modules.pass_state import without_unapplied_picks
from ...core.modules.spatial import CUSTOM, SETTING_KEYS
from ...core.modules.widget_types import (
    CATEGORIES, CLOUD_ONLY, COUNTS, PER, PICK_FIELD, PICK_INVALID, PICTURE_KINDS, PIXEL_KINDS, RANGE, SEGMENTS, VALUES,
    left_pick, picked_rows, side_by_side,
)
from ..agent.agent_widgets import _plain, quote_field, quote_value, summary_expressions, value_quoter
from . import chooser_rows, cloud_rows, coverage_rows, raster_rows
from .store import layer_of

try:
    from ...filtermate_core.domain.filter_options import PREDICATE_LABELS
    from ...filtermate_core.domain.source_capability import classify_layer
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_options import PREDICATE_LABELS
    from filtermate_core.domain.source_capability import classify_layer

WEB_SERVICE_SOURCE = "A web service layer cannot be the source of a spatial filter: use a local copy of it."


def _layer(reference, project, kind=""):
    layer = layer_of(dict(kind=kind, layer_id=reference, layer_name=reference), project)
    if layer is None and kind not in (RANGE, VALUES):
        # A raster or a cloud asked a widget it does not take: said in its words, not as a layer that is not there
        other = layer_of(dict(kind=RANGE, layer_id=reference, layer_name=reference), project)
        if raster_rows.is_raster(other):
            raster_rows.options(other, kind, "")  # raises: why it takes no such widget
        if cloud_rows.is_cloud(other):
            raise WidgetError(cloud_rows.refusal())
    if layer is None:
        if kind in PIXEL_KINDS + PICTURE_KINDS:
            raise WidgetError(f"No unambiguous raster {reference!r} in the project: this widget reads pixels.")
        if kind in CLOUD_ONLY:
            raise WidgetError(f"No unambiguous point cloud {reference!r} in the project: this widget reads points.")
        raise WidgetError(f"No unambiguous vector layer {reference!r} in the project.")
    return layer


def _as_the_row_says(args):
    """A spatial filter asked in the words create_widget has for it (``display``, ``predicates``, ``buffer``: those of
    the spatial list of 5.1.5, the only ones the agent had until 21/12/2026), in the words of its row: the expression
    of its labels and its settings. A word of the row given too wins; a choice by an expression has no label."""
    said = {name: value for name, value in args.items() if name not in ("display", "predicates", "buffer")}
    if args.get("display") and not said.get("expression") and said.get("mode") != CUSTOM:
        said["expression"] = args["display"]
    settings = said.get("settings")
    if settings is None or isinstance(settings, dict):
        settings = dict(settings or {})
        for word, key in (("predicates", "geometric_predicates"), ("buffer", "buffer_value")):
            if args.get(word) is not None:
                settings.setdefault(key, args[word])
        said["settings"] = settings
    return said


def _spatial_options(source, project, args):
    """The key, choice, targets and settings of a spatial filter of ``source``, checked as the panel options are.

    The settings FILTERING keeps by layer go through ``check_layer_changes`` (the agent's panel options); the
    others (buffer expression, centroids of the source, simplify tolerance) are bounded by ``make_spatial``.

    Raises:
        WidgetError: A web service source, a source without key field for a choice by keys, an invalid expression
            or a setting out of its bounds.
    """
    if classify_layer(source).is_remote_service:
        raise WidgetError(WEB_SERVICE_SOURCE)
    mode, expression = args.get("mode", "multiple_selection"), args.get("expression") or ""
    settings, targets_asked = args.get("settings") or {}, args.get("targets") or []
    if not isinstance(expression, str) or not isinstance(settings, dict) or not isinstance(targets_asked, list):
        raise WidgetError("A spatial filter takes a text expression, settings and a list of targets.")
    unknown = sorted(str(name) for name in settings if name not in SETTING_KEYS)
    if unknown:
        raise WidgetError("Unknown settings of a spatial filter: " + ", ".join(unknown))
    from ..qgis.source_capability_probe import stable_key_for_layer
    key = stable_key_for_layer(source)
    if mode != CUSTOM and not key.is_field:
        raise WidgetError(f"{source.name()} has no unique key field: its features cannot be listed.")
    names = [field.name() for field in source.fields()]

    def problem(text):
        return "not a valid expression" if QgsExpression(text).hasParserError() else ""

    expression = expression.strip()
    if expression and mode != CUSTOM:
        if source.fields().lookupField(expression) >= 0:
            expression = quote_field(source.fields().at(source.fields().lookupField(expression)).name())
        if problem(expression):
            raise WidgetError("The display expression is invalid.")
    centroid_refs = args.get("centroid_targets") or []
    targets = []
    for ref in targets_asked:
        resolved = _layer(ref, project)
        targets.append(dict(layer_id=resolved.id(), layer_name=resolved.name(),
                            centroid=resolved.id() in centroid_refs or resolved.name() in centroid_refs))
    if any(ref not in {value for t in targets for value in (t["layer_id"], t["layer_name"])}
           for ref in centroid_refs):
        raise WidgetError("A centroid target must belong to this row's targets.")
    filtering = {name: settings[name] for name in ("geometric_predicates", "buffer_value", "buffer_type",
                                                   "buffer_segments") if name in settings}
    for name in ("source_layer_combine_operator", "other_layers_combine_operator"):
        if name in settings and settings[name] != "":  # "" replaces the filter of before: no operator to check
            filtering[name] = settings[name]
    filtering["layers_to_filter"] = [t["layer_id"] for t in targets]
    facts = [LayerFacts(source.id(), source.name(), True)] + [
        LayerFacts(t["layer_id"], t["layer_name"], True) for t in targets]
    _, problems = check_layer_changes(
        {"custom_selection_expression": expression} if mode == CUSTOM and expression else {}, filtering,
        layer=facts[0], layers=facts, predicates=PREDICATE_LABELS, expression_problem=problem, fields=names)
    wanted = settings.get("buffer_value_expression")
    if isinstance(wanted, str) and wanted.strip() and problem(wanted):
        problems.append("buffer_value_expression: not a valid expression")
    if problems:
        raise WidgetError("; ".join(problems))
    definition = source.fields().at(source.fields().lookupField(key.name)) if key.is_field else None
    return dict(mode=mode, expression=expression, key=key.name if key.is_field else "",
                key_numeric=definition.isNumeric() if definition is not None else True, targets=targets,
                settings=dict(settings), filter_source=args.get("filter_source", True))


def proposed_kind(layer, name):
    """The widget that suits the field ``name`` of ``layer``: a range for a number, a period for days, a list of values
    otherwise; for a point cloud or a raster, the one its attribute suits. What the form of a widget proposes for the
    field chosen, and what the « + » of a field of the map of the relations makes (ui/layout/relations_view.py)."""
    if coverage_rows.is_coverage(layer):
        return coverage_rows.kind_for(layer, name)
    field = next((item for item in layer.fields() if item.name() == name), None)
    if field is not None and field.isNumeric():
        return RANGE
    return PERIOD if field is not None and chooser_rows.holds_days(field) else VALUES


def create_row(modules, module_id, kind, layer="", title="", project=None, worth=False, **args):
    """Args:
        worth: Refuse a field worth no widget (``project_profile.field_refusal``: an identifier, web addresses as
            names or bars), as the agent asks; the user chooses the fields of their own widgets.
    """
    project = project if project is not None else QgsProject.instance()
    descriptor = kinds.get(kind)
    if descriptor is None or kinds.hidden(kind):
        raise WidgetError("Unknown row kind.")
    tab = next((item for item in modules if item["id"] == module_id), None)
    if tab is None:
        raise WidgetError("No such custom panel.")
    target = _layer(layer, project, kind)
    cloud, raster = cloud_rows.is_cloud(target), raster_rows.is_raster(target)
    field = args.get("field") or ""
    if cloud:
        field = cloud_rows.spelled(target, field)
        definition, known = None, cloud_rows.options(target, kind, field)
        title = title or cloud_rows.title(field, kind)
    elif raster:
        field = field or raster_filter.band_field(1)
        definition, known = None, raster_rows.options(target, kind, field)
        title = title or raster_rows.title(target, kind)
    else:
        # Match the dashboard's source policy before fields, extrema or distinct values can read a service.
        from ..public_api.introspection import _refuse_web_service
        try:
            _refuse_web_service(target)
        except ValueError as exc:
            raise WidgetError(str(exc)) from None
        index = target.fields().lookupField(field) if field else -1
        if field and index < 0:
            raise WidgetError(f"No field {field!r} in {target.name()!r}: see describe_layer.")
        definition = target.fields().at(index) if index >= 0 else None
    if definition is not None:
        # As the layer spells it: lookupField also finds a name in another case, or an alias, and a provider that
        # reads the filter as SQL (PostGIS) refuses a quoted name that is not exactly its column.
        field = definition.name()
        if worth:
            from .project_profile import field_refusal
            refusal = field_refusal(target, kind, field, project)
            if refusal:
                raise WidgetError(refusal)
    if descriptor.role == kinds.FIELD:
        if definition is None and not (cloud or raster):
            raise WidgetError("A filtering row needs a field.")
        if any(row.get("layer_id") == target.id() and row.get("field") == field
               and kinds.get(row.get("kind")) is not None and kinds.get(row["kind"]).role == kinds.FIELD
               for row in tab["rows"]):
            raise WidgetError(f"A row of this panel already filters {field!r} of this layer.")
    if not (cloud or raster) and kind in ("range", "stat") and (
            kind == "range" or args.get("aggregate") not in (None, "") + COUNTS):
        if not (definition is not None and definition.isNumeric() or kind == "stat" and args.get("data_expression")):
            raise WidgetError("This row needs a numeric field.")
    options = dict(args)
    if kind in ("chart", "stat", "summary"):
        options.update(summary_expressions(target, args.get("data_expression", ""), args.get("label_expression", "")))
    if kind == "summary" and definition is not None and not args.get("data_expression"):
        from ..agent.agent_widgets import field_value_type
        options["value_type"] = field_value_type(target, field)  # a median of a text is refused
    if cloud or raster:
        options.update(known)
    elif kind == "range":
        low, high = _plain(target.minimumValue(index)), _plain(target.maximumValue(index))
        options.update(minimum=low, maximum=high, integer=isinstance(low, int) and isinstance(high, int))
    elif kind == "values":
        options["values"] = [_plain(value) for value in target.uniqueValues(index, 51)]
        if args.get("look") is None and side_by_side(options["values"]):
            options["look"] = SEGMENTS
    elif kind == "chart":
        options["numeric"] = definition is not None and definition.isNumeric()
    elif kind == "stat" and args.get("aggregate") == PER:
        per = args.get("per")
        other = _layer(per.get("layer_id") if isinstance(per, dict) else per, project)
        options["per"] = dict(layer_id=other.id(), layer_name=other.name())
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
    elif kind == "spatial":
        said = _as_the_row_says(args)
        if worth and said.get("mode") == CUSTOM and not str(said.get("expression") or "").strip():
            # Asked by the agent: it would choose nothing, and the label asked (display) is not its expression
            raise WidgetError("custom_selection takes options.expression, the condition that chooses the features: "
                              "display only names them in the two other modes.")
        if worth and not said.get("expression") and said.get("mode") != CUSTOM:
            # Asked by the agent without a label: the first text of the layer names its features, as in the spatial
            # list it asked until 21/12/2026. Left empty, the list of several would show their key (1, 2, 3).
            said["expression"] = next((item.name() for item in target.fields()
                                       if item.typeName().lower() in ("text", "string", "varchar")), "")
        options.update(_spatial_options(target, project, said))
    elif kind in CHOOSERS:
        options = chooser_rows.options(kind, target, field, args, lambda ref: _layer(ref, project), project)
    base = dict(id=model.new_row_id(tab), kind=kind, layer_id=target.id(), layer_name=target.name(),
                field=field, title=title, show_title=bool(args.get("show_title", kinds.named_when_new(kind))))
    if args.get("card"):
        base["card"] = str(args["card"])
    return model.find_row(model.with_row(modules, module_id, descriptor.make(base, **options)), base["id"])[1]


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


# QgsFields.FieldOrigin of a field the provider holds: the only one its filter can name (not an expression field, a
# joined one, nor one added in an edit buffer).
_PROVIDER_ORIGIN = 1
# QVariant (Qt 5) and QMetaType (Qt 6) numbers of a time and of a date and time: the text a chart shows of them
# (ISO, without milliseconds) does not find their features again. A date does.
_CLOCK_TYPES = (15, 16)


def _number(value):
    return int(getattr(value, "value", value))


def pick_field_refusal(row, project=None):
    """Why no condition of its layer can say a choice of the chart ``row`` (``widget_types.pick_refusal``):
    ``PICK_FIELD`` for a layer or a field gone, ``PICK_INVALID`` for a field the provider does not hold, or a date and
    time (a time) in categories; "" otherwise."""
    layer = layer_of(row, project)
    if layer is None:
        return PICK_FIELD
    fields = layer.fields()
    index = fields.lookupField(row["field"])
    if index < 0:
        return PICK_FIELD
    if _number(fields.fieldOrigin(index)) != _PROVIDER_ORIGIN:
        return PICK_INVALID
    if row.get("mode") == CATEGORIES and _number(fields.at(index).type()) in _CLOCK_TYPES:
        return PICK_INVALID
    return ""


def with_picks(rows, picks, project=None):
    """The rows of a panel with the choices its charts show as what they apply (``widget_types.picked_rows``),
    their fields looked up in their layers as the pass finds them; a choice no condition can say is left out."""
    return picked_rows(rows, picks, lambda row: pick_field_refusal(row, project))


def left_out_pick(rows, picks, project=None):
    """Why the choice a chart of these rows shows stays a selection Filtrer leaves out (``widget_types.left_pick``):
    in English, one of the words of the dashboard's « Filter this choice » (context AgentWidgets); "" for none."""
    return left_pick(rows, picks, lambda row: pick_field_refusal(row, project))


def applied_picks_only(modules, project=None):
    """The panels of a project read, without the chart choices their applied conditions do not hold (spec § 3 bis);
    each condition is written in the words of its layer, as the pass wrote it."""
    project = project if project is not None else QgsProject.instance()

    def layer_id_of(row):
        layer = layer_of(row, project)
        return layer.id() if layer is not None else None

    return [without_unapplied_picks(module, quote_field, lambda key: value_quoter(project.mapLayer(key)), layer_id_of)
            for module in modules]
