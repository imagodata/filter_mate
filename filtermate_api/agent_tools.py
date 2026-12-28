"""The tools of the chat, running inside QGIS on an accessor (``accessors/``).

The argument schemas are enforced by ``core.agent.tool_executor`` before a handler runs.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from .accessors import (
    FavoriteNameTakenError,
    FavoriteSaveError,
    FavoritesUnavailable,
    FilterMateAccessor,
    FilterRejected,
    LayerProtected,
    NoActiveFilterError,
)
from .export_root import (
    ExportRootError, prepare_export_root, resolve_export_folder, resolve_exported_file, valid_subfolder,
)
from .filter_combine import combined, work_area
from .layer_listing import select_layers, short_filter
from .accessors.main_thread import QGISBusy

try:
    from ..core.agent.field_rows import field_row
    from ..core.agent.open_data import (
        FILE_CATALOGUE_KINDS, KIND_OVERPASS, KIND_WFS, REQUEST_WFS_LAYER, WFS_LAYER_ID_REQUIRED, catalogue_year_search,
        request_wfs_correction, request_wfs_typename, resolve_platform, source_problem, sources_with_copy_assessments,
        wfs_identifier_error,
    )
    from ..core.agent.processing_policy import zonal_raster_problem
    from ..core.agent.sql_guard import filter_problem
    from ..core.agent.tool_executor import ToolFailure
except ImportError:  # the API package loaded on its own, with the plugin root on the path
    from core.agent.field_rows import field_row
    from core.agent.open_data import (
        FILE_CATALOGUE_KINDS, KIND_OVERPASS, KIND_WFS, REQUEST_WFS_LAYER, WFS_LAYER_ID_REQUIRED, catalogue_year_search,
        request_wfs_correction, request_wfs_typename, resolve_platform, source_problem, sources_with_copy_assessments,
        wfs_identifier_error,
    )
    from core.agent.processing_policy import zonal_raster_problem
    from core.agent.sql_guard import filter_problem
    from core.agent.tool_executor import ToolFailure

logger = logging.getLogger("filtermate_api")
Handler = Callable[[Dict[str, Any]], Any]
SOURCE = "agent_chat"
# They accept invalid SQL in setSubsetString: the layer then just shows nothing.
_SILENT_SQL_PROVIDERS = ("ogr", "spatialite")


def _checked_expression(expression: str) -> str:
    problem = filter_problem(expression)
    if problem:
        raise ToolFailure(f"An expression is a single plain WHERE clause: {problem}.")
    return expression


def _point_cloud_criteria(values: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """``None`` when the criteria keep nothing in particular."""
    if not values:
        return None
    meaningful = (values.get(key) is not None for key in
                  ("z_min", "z_max", "intensity_min", "intensity_max", "return_number"))
    if values.get("classes") or (values.get("expression") or "").strip() or any(meaningful):
        return values
    return None


def _report(operation: str, result: Any) -> Dict[str, Any]:
    if result.error:
        raise ToolFailure(f"{operation} failed: {result.error}")
    answer = asdict(result)
    if answer.get("notes") == {}:  # said only when there is something to say
        del answer["notes"]
    return answer


MAX_LISTED_SELECTIONS = 50  # map_context lists at most this many layers with a selection (introspection.py)
NOTHING_KEPT_CHECK = ("Check the direction of the predicate (the target is tested against the source), the buffer, "
                      "and that the source holds the features meant (its selection, its filter).")
NOTHING_KEPT = "No feature kept. " + NOTHING_KEPT_CHECK
NOTHING_KEPT_OF = {"pixels": "No pixel kept. " + NOTHING_KEPT_CHECK, "points": "No point kept. " + NOTHING_KEPT_CHECK}


def _with_nothing_kept(answer: Dict[str, Any]) -> Dict[str, Any]:
    """A layer the filter emptied is said so: the model then checks its call instead of reporting success.

    A raster or a point cloud says it in its own unit (``measures``, 2026-11-30): it has no features to count."""
    for name, count in (answer.get("kept") or {}).items():
        if count == 0:
            answer.setdefault("warnings", {})[name] = NOTHING_KEPT
    for name, measure in (answer.get("measures") or {}).items():
        if measure.get("kept") == 0:
            answer.setdefault("warnings", {})[name] = NOTHING_KEPT_OF.get(measure.get("unit"), NOTHING_KEPT)
    return answer


def _found(value: Any, message: str) -> Any:
    if value is None:
        raise ToolFailure(message)
    return value


def _guarded(handler: Handler) -> Handler:
    """Turn what the accessor refuses into messages the model can act on."""
    def run(arguments: Dict[str, Any]) -> Any:
        try:
            return handler(arguments)
        except QGISBusy as exc:
            raise ToolFailure(f"QGIS is busy, nothing was changed: {exc}. Wait and try again.") from None
        except (FilterRejected, FavoritesUnavailable, LayerProtected) as exc:
            raise ToolFailure(str(exc)) from None
    return run


def _renamed(text: str, address: str, name: str) -> str:
    """``text`` with the address of a platform replaced by the name a model knows it by, whatever its case.

    And any other address of its server, then the name of that server alone: a request that failed is told by the
    address it was sent to, which is the one the user gave with a search added to it and still holds its key
    ("Error transferring https://api.example.org/search?apikey=...&q=Lyon"), and a server that could not be
    reached by its host ("Host overpass.example.org not found"). A model has no need of either (2026-11-15).
    """
    if not address or address.lower() == name.lower():
        return text
    text = re.sub(re.escape(address), lambda _match: name, text, flags=re.IGNORECASE)
    try:
        parts = urlsplit(address) if "://" in address else None
        host, server = (parts.hostname or "", parts.netloc.rsplit("@", 1)[-1]) if parts is not None else ("", "")
    except ValueError:
        host = server = ""
    if not host:
        return text
    # This machine holds other servers than the one named: there, only the same port is the same server.
    local = host in ("localhost", "127.0.0.1", "::1")
    there = re.escape(server) if local else re.escape(f"[{host}]" if ":" in host else host) + r"\.?(?::\d+)?"
    text = re.sub(r"https?://(?:[^/\s@]*@)?" + there + r"(?![\w.-])[^\s\"'<>]*", lambda _match: name, text,
                  flags=re.IGNORECASE)
    if not local and host.lower() != name.lower():
        text = re.sub(r"(?<![\w.-])" + re.escape(host) + r"\.?(?![\w-])", lambda _match: name, text, flags=re.IGNORECASE)
    return text


# The arguments of the tools that name a layer, by an id or a name.
LAYER_ARGUMENTS = ("layer", "layers", "layer_name", "source_layer", "target_layers", "extent_layer", "join_layer",
                   "raster", "guide_layer", "example_layer", "above")
# What set_layer_style takes besides the layer and the mode: always given (a default of the schema), or only when
# the model gave it.
_STYLE_DEFAULTS = ("field", "color", "ramp", "classes", "method", "invert", "band", "discrete", "blend",
                   "multidirectional")
_STYLE_OPTIONAL = ("opacity", "minimum", "maximum", "rules", "cut", "width", "z_factor", "per_dot", "center")
# What set_labels takes besides its first arguments: the look of the labels, passed only when the model gave it.
_LABEL_OPTIONS = ("visible_to_scale", "background", "background_opacity", "callouts", "font", "bold", "italic", "wrap",
                  "priority", "obstacle")


def _one_layer_per_name(accessor: FilterMateAccessor, handler: Handler) -> Handler:
    """Refuse a call that names a layer by a name several layers have: each tool picked one its own way, without a
    word (the first vector one, the first of the kind wanted, the first of any kind), and a call could reach another
    layer than the one before it. An id names one layer; list_layers gives it."""
    def run(arguments: Dict[str, Any]) -> Any:
        named = [str(value) for key in LAYER_ARGUMENTS
                 for value in (arguments.get(key) if isinstance(arguments.get(key), list) else [arguments.get(key)])
                 if isinstance(value, str) and value]
        if arguments.get("group") is True:  # rename_layer on a group: its "layer" is the name of a group
            named = []
        names = getattr(accessor, "layer_names", None)
        if named and names is not None:
            try:
                known = names()
            except QGISBusy:
                known = {}  # the tool itself says QGIS is busy
            for reference in dict.fromkeys(named):
                same = [layer_id for layer_id, name in known.items() if name == reference]
                if reference not in known and len(same) > 1:
                    raise ToolFailure(f"{len(same)} layers are named {reference!r}: name the one meant by its "
                                      f"layer_id ({', '.join(same[:6])}); list_layers and describe_layer tell them "
                                      "apart.")
        return handler(arguments)
    return run


def build_handlers(accessor: FilterMateAccessor, export_root: Union[Path, Callable[[], Path]], allow_remote_sources: bool = False,
                   platforms: Sequence[str] = (), extra_domains: str = "", share_values: bool = True,
                   platform_aliases: Optional[Mapping[str, str]] = None,
                   follow_panel: bool = False, request_text: Optional[Callable[[], str]] = None) -> Dict[str, Handler]:
    """One handler per tool of the chat (see ``core.agent.tool_catalog.chat_tools``).

    ``allow_remote_sources`` False: no layer is read over the network. ``platforms``: the only ones that can be
    searched, each as the user enabled it; ``extra_domains`` says where the user's own portals are.
    ``share_values`` False: what an algorithm answers besides its layers (statistics) is not sent.
    ``export_root`` may choose the folder lazily, only when a tool actually needs to write an export.
    ``follow_panel``: a cross filter is then shown in FilterMate's panel (its source, its options): for a request the
    user typed in the chat only, never for what runs by itself under the user's hands (a recipe, live or
    not).
    ``request_text`` resolves request-scoped references in the chat.
    """
    enabled_platforms = {name.lower() for name in platforms}

    def _allowed_platform(name: str) -> str:
        if name.lower() not in enabled_platforms:
            raise ToolFailure(f"{name!r} is not enabled in the agent sources. Enabled: "
                              f"{', '.join(sorted(enabled_platforms)) or 'none'}.")
        # A service the user added is named by its id: its address, which may hold a key, never goes to the model.
        return (platform_aliases or {}).get(name.lower(), name)

    def _asked(args: Dict[str, Any], call: Callable[[str], Any]) -> Any:
        """``call`` on the platform a model named; what it answers or refuses names the platform as the model did.

        2026-11-14: the id went in, and the address came back, in ``platform`` of the answer and in the words of a
        refusal ("https://api.example.org/search?apiKey=... did not answer").
        """
        named = args["platform"]
        resolved = _allowed_platform(named)
        try:
            answer = call(resolved)
        except FilterRejected as exc:
            raise FilterRejected(_renamed(str(exc), resolved, named)) from None
        if isinstance(answer, dict) and "platform" in answer:
            answer["platform"] = named
        return answer

    def list_layers(args: Dict[str, Any]) -> Dict[str, Any]:
        # What the agent did to a layer it added (``arranged``) is no news in a list: left out when empty, so that
        # every row of every list does not carry it.
        rows = ({key: value for key, value in asdict(layer).items() if key != "arranged"}
                for layer in accessor.list_layers())
        return select_layers(rows, args.get("kind"), args.get("name_contains"), args.get("limit"))

    def filter_state(_: Dict[str, Any]) -> Dict[str, Any]:
        return {"layers": [short_filter(asdict(layer), "subset") for layer in accessor.get_filter_state()]}

    def list_favorites(_: Dict[str, Any]) -> Dict[str, Any]:
        return {"favorites": [asdict(favorite) for favorite in accessor.list_favorites()]}

    def describe_layer(args: Dict[str, Any]) -> Dict[str, Any]:
        details = asdict(_found(accessor.describe_layer(args["layer"]), "Layer not found."))
        # Compact only what the model reads; the accessor keeps the complete field rows.
        details["fields"] = [field_row(row.get("name", ""), row.get("type", ""), row.get("alias") or "",
                                       row.get("filterable", True), row.get("avoid") or "",
                                       row.get("origin") or "")
                             for row in details.get("fields") or ()]
        if not details.get("widget_fields"):  # said of a vector layer whose values were read only
            details.pop("widget_fields", None)
        if not details.get("fields_unread"):  # said of a layer of many fields only
            details.pop("fields_unread", None)
        if sources := details.get("source_records"):
            details["source_records"] = sources_with_copy_assessments(sources)
        else:
            details.pop("source_records", None)
        rendered_copy = details.pop("rendered_map_copy")
        if details["layer_kind"] == "raster":
            if problem := zonal_raster_problem(details["provider_type"], rendered_map_copy=rendered_copy):
                details["zonal_statistics_limit"] = problem
        return details

    def field_values(args: Dict[str, Any]) -> Dict[str, Any]:
        values = accessor.field_values(args["layer"], args["field"], search=args["search"], limit=args["limit"])
        answer = asdict(_found(values, "Layer or field not found."))
        # What only a web service layer, read in its area, fills: not a key more in every answer.
        for key, empty in (("area", ""), ("features_read", None), ("note", ""), ("complete", True)):
            if answer.get(key) == empty:
                answer.pop(key, None)
        return answer

    def layer_statistics(args: Dict[str, Any]) -> Dict[str, Any]:
        statistics = accessor.layer_statistics(
            args["layer"], field_name=args["field"], group_by=args["group_by"], measure=args["measure"],
            selected_only=args["selected_only"], limit=args["limit"])
        answer = asdict(_found(statistics, "Layer or field not found."))
        if not answer.get("area"):  # said only for a web service layer, read in its area
            answer.pop("area", None)
        return answer

    def sample_features(args: Dict[str, Any]) -> Dict[str, Any]:
        sample = accessor.sample_features(
            args["layer"], limit=args["limit"], fields=args.get("fields"), expression=args["expression"],
            selected_only=args["selected_only"], geometry=args["geometry"])
        return asdict(_found(sample, "Layer not found."))

    def identify_at(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.identify_at(args["x"], args["y"], crs=args["crs"], layers=args.get("layers"),
                                           tolerance=args.get("tolerance"), limit=args["limit"]))

    def find_algorithms(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.find_algorithms(args["query"], limit=args["limit"]))

    def describe_algorithm(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.describe_algorithm(args["algorithm_id"]))
        if not answer.get("outside_note"):
            answer.pop("outside_note", None)
        return answer

    def run_algorithm(args: Dict[str, Any]) -> Dict[str, Any]:
        # The policy of the chat asked the user before a run of a script the
        # agent wrote (core/agent/permissions.py): the accessor refuses it to any other caller.
        answer = asdict(accessor.run_algorithm(args["algorithm_id"], parameters=args.get("parameters") or {},
                                               names=args.get("names"), share_values=share_values,
                                               agent_scripts_asked=True))
        counts = [row.get("feature_count") for row in answer["layers"]]
        if len(counts) == 1 and isinstance(counts[0], int):
            answer["feature_count"] = counts[0]  # what the card of the chat shows
        for key in ("measures", "warnings", "trace_id", "output_discrepancies", "enum_selections"):
            if not answer.get(key):
                answer.pop(key, None)
        return answer

    def preview_filter(args: Dict[str, Any]) -> Dict[str, Any]:
        preview = accessor.preview_filter(args["layer_name"], _checked_expression(args["expression"]))
        answer = asdict(_found(preview, "Layer not found."))
        for key, empty in (("area", ""), ("note", ""), ("complete", True)):  # said only for a web service layer
            if answer.get(key) == empty:
                answer.pop(key, None)
        return answer

    def map_context(_: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.map_context())
        if not answer.get("project_units"):  # said only when they are not metres
            answer.pop("project_units", None)
        return answer

    def _active_after_change() -> Dict[str, str]:
        """``{}`` when QGIS is too busy to read it back: the change is done, it must not look failed."""
        try:
            return accessor.get_active_filters()
        except QGISBusy:
            return {}

    def _resolved_layer(reference: str, expression: str,
                        operator: Optional[str]) -> Tuple[str, str, Optional[int], str, str]:
        """The layer an id or a name designates, once the expression passed a trial where one is needed.

        ``(target, name, total, applied, replaced)``: the id ``apply_filter`` applies to (the layer the protection
        checked: a name may be shared by several layers), the name the answer shows, the features of the layer when
        it had no filter yet (``None`` otherwise): the total to compare with; the expression to apply (the new
        condition combined with the current filter when ``operator`` says so), and the filter it replaces.
        """
        try:
            details = accessor.describe_layer(reference)
        except FilterRejected:  # memory layer, web service behind OGR: not tried, the apply says what it says
            details = None
        previous = details.subset if details is not None else (accessor.get_active_filters() or {}).get(reference, "")
        try:
            applied, replaced = combined(previous, expression, operator, work_area(accessor, reference))
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        if details is None:
            return reference, reference, None, applied, replaced
        if details.provider_type in _SILENT_SQL_PROVIDERS:
            try:
                preview = accessor.preview_filter(details.layer_id, applied)
            except FilterRejected:
                preview = None
            if preview is not None and not preview.valid:
                raise ToolFailure(f"Nothing was applied, the expression is invalid: {preview.error}")
        total = details.feature_count if not details.subset and details.feature_count >= 0 else None
        return details.layer_id, details.name, total, applied, replaced

    def _not_applied(reference: str) -> str:
        """Why ``apply_filter`` did nothing: no such layer, or a layer that is not a vector one (a WMTS image, a raster,
        a point cloud), which exists and is no layer "not found" (2026-11-29, audit P20)."""
        try:
            details = accessor.describe_layer(reference)
        except Exception:  # a layer held in memory, a web service behind OGR, a busy QGIS: described elsewhere
            return "Layer not found, or it is a layer this tool cannot describe (held in memory, a web service)."
        if details is None:
            return "Layer not found."
        kind = getattr(details, "layer_kind", "")
        if kind and kind != "vector":
            return (f"'{details.name}' is a {kind} layer: apply_filter filters vector layers by an attribute "
                    "expression. A raster or a point cloud is filtered by cross_filter (a vector source), "
                    "point_cloud_filter or the pixel tools, not by apply_filter.")
        return f"'{details.name}' could not be filtered: the provider refused the expression."

    def apply_filter(args: Dict[str, Any]) -> Dict[str, Any]:
        expression = _checked_expression(args["expression"])
        target, name, total, applied, replaced = _resolved_layer(args["layer_name"], expression, args.get("operator"))
        if not accessor.apply_filter(target, applied, SOURCE):
            raise ToolFailure(_not_applied(target))
        answer = {"success": True, "layer_id": target, "layer_name": name, "expression": applied,
                  "active_filters": _active_after_change()}
        if replaced and replaced != applied:
            answer["replaced_filter"] = replaced  # the model sees a filter it may have meant to keep
        try:
            details = accessor.describe_layer(target)
        except (QGISBusy, FilterRejected):
            details = None
        if details is not None and details.feature_count >= 0:
            answer["feature_count"] = details.feature_count
            if total is not None:
                answer["total_count"] = total
            if details.feature_count == 0:
                answer["warning"] = "No feature kept: check the values and the field names (describe_layer, field_values)."
        return answer

    def _check_source_selection(source: str) -> None:
        """A vector source with no selection and no filter would be used whole: the model must mean it."""
        try:
            details = accessor.describe_layer(source)
            if details is None or details.layer_kind != "vector" or details.subset:
                return
            selections = accessor.map_context().selections
        except (QGISBusy, FilterRejected):
            return
        if len(selections) >= MAX_LISTED_SELECTIONS:  # the list is cut: it cannot tell
            return
        if not any(source in (item.get("layer_id"), item.get("name")) or details.layer_id == item.get("layer_id")
                   for item in selections):
            raise ToolFailure(
                f"Nothing is selected on '{details.name}' and it has no filter, so every feature would be used. Select "
                "the features meant with select_features first, or call again with selected_only false to use them all.")

    def cross_filter(args: Dict[str, Any]) -> Dict[str, Any]:
        if args["selected_only"] and not args.get("raster_selection") and not args.get("point_cloud_criteria"):
            _check_source_selection(args["source_layer"])
        result = accessor.cross_filter(
            source_layer=args["source_layer"], target_layers=args["target_layers"], predicates=args["predicates"],
            buffer=args["buffer"], coverage_min=args["coverage_min"], operator=args.get("operator"),
            selected_only=args["selected_only"], raster_selection=args.get("raster_selection"),
            point_cloud_criteria=_point_cloud_criteria(args.get("point_cloud_criteria")),
            filter_source=args["filter_source"], centroid_targets=args.get("centroid_targets", []))
        answer = _with_nothing_kept(_report("Cross filter", _found(result, "Source layer not found.")))
        if follow_panel and answer.get("filtered") and _follow_in_panel(args, answer["filtered"]):
            answer["shown_in_panel"] = True  # the model need not set the options of the panel itself
        return answer

    def _follow_in_panel(args: Dict[str, Any], filtered: Sequence[str]) -> bool:
        """FilterMate's panel says the cross filter just made, as if the user had set it (the FILTERING options of its
        source, with the targets it filtered, the source shown); True when it does. Nothing without the panel
        (standalone app, headless), never a failure of the filter, which is made."""
        if args.get("centroid_targets"):
            return False  # this panel handoff does not represent per-target point-on-surface settings
        follow = getattr(accessor, "follow_cross_filter", None)
        if follow is None:
            return False
        try:
            return bool(follow(args["source_layer"], list(filtered), list(args["predicates"]), buffer=args["buffer"],
                               operator=args.get("operator"), coverage_min=args["coverage_min"]))
        except (QGISBusy, FilterRejected):
            return False
        except Exception:  # noqa: BLE001 - the filter is made: the model must not read it as failed
            logger.warning("Cross filter: the panel was not updated", exc_info=True)
            return False

    def geometry_filter(args: Dict[str, Any]) -> Dict[str, Any]:
        return _with_nothing_kept(_report("Geometry filter", accessor.cross_filter_by_geometry(
            wkt=args["wkt"], crs=args["crs"], target_layers=args["target_layers"], predicates=args["predicates"],
            buffer=args["buffer"], coverage_min=args["coverage_min"], operator=args.get("operator"))))

    def point_cloud_filter(args: Dict[str, Any]) -> Dict[str, Any]:
        criteria = _point_cloud_criteria(args["criteria"])
        if criteria is None:
            raise ToolFailure("At least one criterion is required.")
        return _report("Point cloud filter", accessor.filter_point_clouds(
            layers=args["layers"], criteria=criteria, operator=args.get("operator")))

    def clear_filters(args: Dict[str, Any]) -> Dict[str, Any]:
        return _report("Clear", accessor.clear_filters(layers=args["layers"]))

    def apply_favorite(args: Dict[str, Any]) -> Dict[str, Any]:
        step = _found(accessor.apply_favorite(args["favorite_id"]), "Favorite not found.")
        return {"step": asdict(step), "active_filters": _active_after_change()}

    def save_favorite(args: Dict[str, Any]) -> Dict[str, Any]:
        name = str(args.get("name") or "").strip()
        if not name:
            raise ToolFailure("A name is needed to keep the current filter as a favorite.")
        try:
            favorite = accessor.save_favorite(name, description=str(args.get("description") or ""))
        except FavoriteNameTakenError:
            raise ToolFailure(f"A favorite named {name!r} already exists: list_favorites shows the names taken. "
                              "Ask the user for another name.") from None
        except (NoActiveFilterError, FavoriteSaveError) as exc:
            raise ToolFailure(str(exc)) from None
        return {"favorite": asdict(favorite)}

    def zoom_to(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.zoom_to(layer=args.get("layer"), extent_wkt=args.get("extent_wkt"),
                                         crs=args.get("crs"), selected_only=args["selected_only"]))
        return {key: value for key, value in answer.items() if key != "interrupted" or value}

    def select_features(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.select_features(args["layer"], expression=args["expression"], clear=args["clear"],
                                               add=args["add"]))

    def set_layer_style(args: Dict[str, Any]) -> Dict[str, Any]:
        options = {key: args[key] for key in _STYLE_DEFAULTS}
        options.update({key: args.get(key) for key in _STYLE_OPTIONAL})
        # The light of a hillshade is no argument a model reads (the usual one is kept), but a recipe kept before,
        # or a client that knows them, still gives it: followed, and refused when it is no angle, never dropped
        # without a word. The schema no longer bounds them, so they are bounded here (not a number fails both ways).
        for key, top in (("azimuth", 360), ("altitude", 90)):
            value = args.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= top:
                raise ToolFailure(f"{key} is a number from 0 to {top}")
            options[key] = float(value)
        # A range read from the pixels of a raster is a value as much as a field: not told to a user who shares none.
        options["share_values"] = share_values
        answer = asdict(accessor.set_layer_style(args["layer"], args["mode"], **options))
        # What the call did not set is not told: a hillshade has no ramp, a vector no band.
        return {key: value for key, value in answer.items()
                if value not in (None, "") and not (key == "classes" and not value)}

    def set_labels(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.set_labels(args["layer"], field=args["field"], enabled=args["enabled"],
                                          size=args.get("size"), color=args["color"], buffer=args["buffer"],
                                          expression=args["expression"],
                                          visible_from_scale=args.get("visible_from_scale"),
                                          placement=args["placement"],
                                          **{key: args[key] for key in _LABEL_OPTIONS if args.get(key) is not None}))

    def create_layout(args: Dict[str, Any]) -> Dict[str, Any]:
        options = {key: args[key] for key in ("title", "page", "orientation", "extent_layer", "legend", "scale_bar",
                                              "north_arrow")}
        if args.get("template"):
            options["template"] = args["template"]
        options.update({key: args.get(key) for key in ("layers", "extent")})
        return asdict(accessor.create_layout(args["name"], **options))

    def export_layout(args: Dict[str, Any]) -> Dict[str, Any]:
        if not valid_subfolder(args["subfolder"]):  # before the export folder is asked for or made
            raise ToolFailure("Invalid subfolder.")
        try:
            folder = resolve_export_folder(prepare_export_root(export_root), args["subfolder"])
        except ExportRootError as exc:
            logger.error("Agent export refused: %s (%s)", exc, export_root)
            raise ToolFailure("The export folder is not available.") from None
        except ValueError:
            raise ToolFailure("Invalid subfolder.") from None
        answer = asdict(accessor.export_layout(args["name"], str(folder), file_format=args["format"], dpi=args["dpi"],
                                               georeference=args.get("georeference", True),
                                               atlas=bool(args.get("atlas")),
                                               single_file=args.get("single_file", True)))
        answer["path"] = os.path.relpath(answer["path"], str(folder))  # the paths of this machine are not sent
        if answer.get("sources_file"):
            answer["sources_file"] = os.path.relpath(answer["sources_file"], str(folder))
        # What a single file of one page does not need to say.
        return {key: value for key, value in answer.items()
                if value or key not in ("files", "pages", "atlas", "sources_file", "note")}

    def edit_layout(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.edit_layout(args["layout"], [dict(change) for change in args["changes"]])

    def describe_layout(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.describe_layout(args.get("name") or "")

    def set_atlas(args: Dict[str, Any]) -> Dict[str, Any]:
        options = {"coverage_layer": args.get("coverage_layer") or "", "enabled": args.get("enabled", True),
                   "filter_expression": args.get("filter") or "", "page_name": args.get("page_name") or "",
                   "sort_by": args.get("sort_by") or "", "descending": bool(args.get("descending")),
                   "hide_coverage": bool(args.get("hide_coverage")), "map_mode": args.get("map_mode") or "auto",
                   "margin": args.get("margin", 10), "file_name": args.get("file_name") or "",
                   "maps": args.get("maps")}
        return accessor.set_atlas(args["layout"], **options)

    def _edit_answer(result) -> Dict[str, Any]:
        answer = asdict(result)
        answer["feature_count"] = answer["changed"] + answer["deleted"] + answer["added"]  # what the card shows
        return answer

    def update_features(args: Dict[str, Any]) -> Dict[str, Any]:
        return _edit_answer(accessor.update_features(args["layer"], values=args.get("values"),
                                                     formulas=args.get("formulas"), expression=args["expression"],
                                                     selected_only=args["selected_only"]))

    def delete_features(args: Dict[str, Any]) -> Dict[str, Any]:
        return _edit_answer(accessor.delete_features(args["layer"], expression=args["expression"],
                                                     selected_only=args["selected_only"]))

    def add_features(args: Dict[str, Any]) -> Dict[str, Any]:
        return _edit_answer(accessor.add_features(args["layer"], features=args["features"], crs=args["crs"]))

    def set_project_crs(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.set_project_crs(args["crs"]))

    def make_cartogram(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.make_cartogram(args["layer"], args["field"], kind=args.get("kind") or "contiguous",
                                       iterations=args.get("iterations") or 8, name=args.get("name") or "")

    def design_style(args: Dict[str, Any]) -> Dict[str, Any]:
        keys = ("mode", "field", "palette", "look", "icon", "variant", "classes", "method", "limit", "reverse",
                "size", "opacity", "color")
        return accessor.design_style(args["layer"], **{key: args[key] for key in keys if args.get(key) is not None})

    def list_palettes(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.list_palettes(args.get("role") or "")

    def suggest_crs(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.suggest_crs(layers=args.get("layers"), purpose=args.get("purpose") or "general")

    def add_field(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.add_field(args["layer"], args["name"], field_type=args["type"],
                                           length=args["length"], formula=args["formula"]))
        if not answer.get("formula_error"):
            answer.pop("formula_error", None)
        return answer

    def list_style_presets(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.list_style_presets(args.get("layer") or "")

    def apply_style_preset(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.apply_style_preset(args["layer"], args["preset"], variant=args.get("variant") or "",
                                           all_scales=bool(args.get("all_scales")))

    def set_form(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.set_form(args["layer"], [dict(entry) for entry in args["fields"]])

    def relations(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.relations(args["action"], **{key: args[key] for key in (
            "name", "parent_layer", "parent_field", "child_layer", "child_field", "strength") if key in args})

    def join_layers(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.join_layers(args["layer"], args["join_layer"], args["target_field"], args["join_field"],
                                           fields=args.get("fields"), prefix=args.get("prefix")))

    def group_layers(args: Dict[str, Any]) -> Dict[str, Any]:
        done = asdict(accessor.group_layers(args["layers"], group=args["group"], at_top=args["at_top"],
                                            above=args.get("above", ""), position=args.get("position", 0)))
        if not done.get("note"):
            done.pop("note", None)  # nothing to say: not a key more in every answer
        return done

    def rename_layer(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.rename_layer(args["layer"], args["name"], group=args.get("group", False)))

    def bookmark(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.bookmark(args["action"], args["name"], extent_wkt=args.get("extent_wkt", ""),
                                        crs=args.get("crs", "")))

    def map_theme(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.map_theme(args["action"], args["name"]))

    def set_layers_visibility(args: Dict[str, Any]) -> Dict[str, Any]:
        return _report("Visibility", accessor.set_layers_visibility(args["layers"], args["visible"]))

    def segment_objects(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.segment_objects(args["raster"], args["guide_layer"], selected_only=args["selected_only"],
                                                 limit=args["limit"], name=args["name"]))
        return {key: value for key, value in answer.items() if value is not None}

    def similar_objects(args: Dict[str, Any]) -> Dict[str, Any]:
        if bool(args["example_layer"]) == bool(args["use_dock_object"]):
            raise ToolFailure("Give an example: example_layer (with its one feature selected) or use_dock_object, "
                              "one of them.")
        answer = asdict(accessor.similar_objects(
            args["raster"], example_layer=args["example_layer"], use_dock_object=args["use_dock_object"],
            extent_wkt=args["extent_wkt"], extent_crs=args["extent_crs"], same_shape=args["same_shape"],
            name=args["name"]))
        return {key: value for key, value in answer.items() if value is not None}

    def fallback_arguments(args):
        reference = args.get("fallback_from")
        if reference is None:
            return {}
        named = reference["platform"]
        # Looking up earlier catalogue evidence does not make another request to the original source.
        return {"fallback_from": dict(reference, platform=(platform_aliases or {}).get(named.lower(), named))}

    def detect_objects(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.detect_objects(
            args["raster"], args["classes"], extent_wkt=args["extent_wkt"], extent_crs=args["extent_crs"],
            min_area=args["min_area"], name=args["name"]))

    def add_layer(args: Dict[str, Any]) -> Dict[str, Any]:
        problem = source_problem(args["source"], allow_remote_sources)
        if problem:
            raise ToolFailure(f"This layer cannot be added: {problem}.")
        try:  # a file export_layers wrote, named as its answer names it (2026-11-24)
            source, title = resolve_exported_file(export_root, args["source"])
        except ExportRootError as exc:
            logger.error("Agent add_layer below the export root refused: %s (%s)", exc, export_root)
            raise ToolFailure("The export folder is not available.") from None
        except ValueError as exc:
            raise ToolFailure(f"This layer cannot be added: {exc}.") from None
        return asdict(accessor.add_layer(source, name=args["name"] or title, kind=args["kind"],
                                         **fallback_arguments(args)))

    def remove_layers(args: Dict[str, Any]) -> Dict[str, Any]:
        return _report("Remove", accessor.remove_layers(args["layers"]))

    def search_open_data(args: Dict[str, Any]) -> Dict[str, Any]:
        check = {key: args[key] for key in ("area", "resource_url") if args.get(key) is not None}

        def search(platform):
            query = args["query"]
            if query == REQUEST_WFS_LAYER:
                try:
                    kind, _ = resolve_platform(platform, extra_domains)
                except ValueError:
                    kind = None
                if request_text is None or kind != KIND_WFS or not check.get("area") or "resource_url" in check:
                    raise ToolFailure("@request_layer is for checking a WFS layer on an area from the current chat request.")
                try:
                    query = request_wfs_typename(request_text())
                except ValueError as exc:
                    raise ToolFailure(str(exc)) from None

            def lookup(identifier):
                return asdict(accessor.search_open_data(identifier, platform=platform, limit=args["limit"],
                                                        extra_domains=extra_domains, **check))

            try:
                return lookup(query)
            except FilterRejected as exc:
                if request_text is not None and str(exc) == WFS_LAYER_ID_REQUIRED:
                    text = request_text()
                    if corrected := request_wfs_correction(query, text):
                        return {**lookup(corrected), "query_corrected_from": query}
                    raise FilterRejected(wfs_identifier_error(query, text)) from None
                raise

        return _asked(args, search)

    def search_datasets(args: Dict[str, Any]) -> Dict[str, Any]:
        fallback = args.get("fallback")
        if fallback is None:
            return search_open_data({key: args[key] for key in ("query", "platform", "limit")})

        primary = _allowed_platform(args["platform"])
        secondary = _allowed_platform(fallback["platform"])
        try:
            first = resolve_platform(primary, extra_domains)
            second = resolve_platform(secondary, extra_domains)
        except ValueError:
            raise ToolFailure("The two catalogues must be configured open data portals.") from None
        if first[0] not in FILE_CATALOGUE_KINDS or second[0] not in FILE_CATALOGUE_KINDS:
            raise ToolFailure("A year fallback needs two data.gouv.fr, Opendatasoft or CKAN catalogues.")
        if first == second:
            raise ToolFailure("Choose two different catalogues for the year search.")

        def lookup(platform, query):
            try:
                return search_open_data({"platform": platform, "query": query, "limit": args["limit"]})
            except FilterRejected as exc:
                if not str(exc).endswith(": stopped"):
                    return None
                raise

        return catalogue_year_search(lookup, query=args["query"], platform=args["platform"], fallback=fallback)

    def check_dataset_file(args: Dict[str, Any]) -> Dict[str, Any]:
        return search_open_data({"query": args["dataset_id"], "platform": args["platform"], "limit": 1,
                                 "resource_url": args["resource_url"], "area": args["area"]})

    def search_imagery(args: Dict[str, Any]) -> Dict[str, Any]:
        named_fallback = args.get("fallback_platform", "")
        fallback = _allowed_platform(named_fallback) if named_fallback else ""

        def search(platform):
            try:
                answer = asdict(accessor.search_imagery(
                    bbox=args.get("bbox"), start=args["start"], end=args["end"], max_cloud=args["max_cloud"],
                    collections=args.get("collections"), limit=args["limit"], platform=platform,
                    extra_domains=extra_domains, area=args.get("area") or None,
                    **({"fallback_platform": fallback} if fallback else {}),
                    **({"verify_assets": args["verify_assets"]} if args.get("verify_assets") is not None else {})))
            except FilterRejected as exc:
                if fallback and fallback != platform:
                    raise FilterRejected(_renamed(str(exc), fallback, named_fallback)) from None
                raise
            if answer.get("fallback"):
                answer["fallback"]["platform"] = named_fallback
            if answer.get("requested_bbox") is None:
                answer.pop("requested_bbox", None)
            return answer

        return _asked(args, search)

    def add_service_layer(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = _asked(args, lambda platform: asdict(accessor.add_service_layer(
            platform, args["typename"], name=args["name"], extra_domains=extra_domains,
            area=args.get("area") or None, filter=args.get("filter") or "", **fallback_arguments(args))))
        for key in ("existing", "mode", "area", "complete", "note", "filter"):  # said only when there is something to say
            if answer.get(key) in ("", None, False) and not (key == "complete" and answer.get(key) is False):
                answer.pop(key, None)
        for key in ("vector_observation", "replacement_source"):
            if not answer.get(key):
                answer.pop(key, None)
        return answer

    def find_place(args: Dict[str, Any]) -> Dict[str, Any]:
        return _asked(args, lambda platform: asdict(accessor.find_place(
            args["query"], platform=platform, limit=args["limit"], extra_domains=extra_domains)))

    def add_basemap(args: Dict[str, Any]) -> Dict[str, Any]:
        return _asked(args, lambda platform: asdict(accessor.add_basemap(
            platform, name=args["name"], extra_domains=extra_domains)))

    def add_elevation(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = _asked(args, lambda platform: asdict(accessor.add_elevation(
            platform, extent_wkt=args["extent_wkt"], crs=args["crs"], resolution=args.get("resolution"),
            target_crs=args["target_crs"], name=args["name"], extra_domains=extra_domains,
            area=args.get("area") or None)))
        return {key: value for key, value in answer.items() if value not in (None, "")}

    def add_population(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = _asked(args, lambda platform: asdict(accessor.add_population(
            platform, extent_wkt=args["extent_wkt"], crs=args["crs"], resolution=args.get("resolution"),
            name=args["name"], extra_domains=extra_domains, area=args.get("area") or None)))
        return {key: value for key, value in answer.items() if value not in (None, "")}

    def _other_osm_servers(named: str) -> list:
        """The other OpenStreetMap servers the user enabled, as ``(name of the model, platform)``: where a request
        goes when the server named is busy. Never one the user did not tick."""
        others = []
        for name in sorted(enabled_platforms):
            if name == named.lower():
                continue
            resolved = _allowed_platform(name)
            try:
                kind, _ = resolve_platform(resolved, extra_domains)
            except ValueError:
                continue
            if kind == KIND_OVERPASS:
                others.append((name, resolved))
        return others

    def add_osm_features(args: Dict[str, Any]) -> Dict[str, Any]:
        named = args["platform"]
        resolved = _allowed_platform(named)
        others = _other_osm_servers(named)
        known = [(named, resolved)] + others

        def as_named(text: str) -> str:  # every server asked is told by the name a model knows, never its address
            for name, platform in known:
                text = _renamed(text, platform, name)
            return text

        try:
            answer = asdict(accessor.add_osm_features(
                resolved, args["tags"], extent_wkt=args["extent_wkt"], crs=args["crs"], geometry=args["geometry"],
                name=args["name"], extra_domains=extra_domains, area=args.get("area") or None,
                **({"fallbacks": [platform for _name, platform in others]} if others else {})))
        except FilterRejected as exc:
            raise FilterRejected(as_named(str(exc))) from None
        # The server that gave the features, which is another one when the one named was busy.
        gave = str(answer.get("platform") or "").lower()
        answer["platform"] = next((name for name, platform in known if platform.lower() == gave), named)
        answer["note"] = as_named(answer.get("note") or "")
        answer["feature_count"] = sum(row.get("feature_count", 0) for row in answer["layers"])  # the card shows it
        return {key: value for key, value in answer.items() if value not in (None, "")}

    def contour_lines(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.contour_lines(args["layer"], args["interval"],
                                               index_interval=args.get("index_interval"), band=args["band"],
                                               name=args["name"], min_length=args.get("min_length"),
                                               # The heights of a raster of the user are values of the project:
                                               # told neither in the answer nor in a refusal.
                                               share_values=share_values))
        return {key: value for key, value in answer.items() if value is not None}

    def duplicate_layer(args: Dict[str, Any]) -> Dict[str, Any]:
        return asdict(accessor.duplicate_layer(args["layer"], name=args["name"]))

    def local_copy(args: Dict[str, Any]) -> Dict[str, Any]:
        answer = asdict(accessor.local_copy(args["layer"], action=args["action"],
                                            extent_wkt=args.get("extent_wkt") or "", crs=args.get("crs") or "",
                                            area=args.get("area") or None))
        return {key: value for key, value in answer.items() if key != "area" or value}

    def export_layers(args: Dict[str, Any]) -> Dict[str, Any]:
        if not valid_subfolder(args["subfolder"]):  # before the export folder is asked for or made
            raise ToolFailure("Invalid subfolder.")
        layers = args["layers"]
        expected = args.get("expected_subset")
        if expected is not None and (not isinstance(expected, str) or not expected or len(layers) != 1):
            raise ToolFailure("An expected filter requires one vector layer and a non-empty expression.")
        raster_format = args["raster_format"]
        if raster_format == "none":
            details = [accessor.describe_layer(layer) for layer in layers]
            if any(layer is None or layer.layer_kind != "vector" for layer in details):
                raise ToolFailure("raster_format 'none' requires vector layers only. For rasters use COG or GTiff.")
            layers = [layer.layer_id for layer in details]
            raster_format = "COG"  # ignored by the exporter for these vector layers
        try:
            folder = resolve_export_folder(prepare_export_root(export_root), args["subfolder"])
        except ExportRootError as exc:
            logger.error("Agent export refused: %s (%s)", exc, export_root)
            raise ToolFailure("The export folder is not available.") from None
        except ValueError:
            raise ToolFailure("Invalid subfolder.") from None
        if expected is not None:
            current = accessor.describe_layer(layers[0])
            if current is None or current.layer_kind != "vector" or current.subset != expected:
                raise ToolFailure("The filter changed before export. No files were written.")
        answer = _report("Export", accessor.export_layers(
            layers=layers, folder=str(folder), vector_format=args["vector_format"],
            raster_format=raster_format, point_cloud_format=args["point_cloud_format"],
            crs=args.get("crs"), styles=args.get("styles") or "none", single_file=bool(args.get("single_file")),
            zip_archive=bool(args.get("zip")), package_name=args.get("package_name") or "export"))

        def relative(path: str) -> str:
            """The paths of this machine are not sent to the provider; a name in the zip is relative already."""
            return os.path.relpath(path, str(folder)) if os.path.isabs(path) else path

        answer["outputs"] = {name: relative(path) for name, path in answer["outputs"].items()}
        answer["styles"] = {name: relative(path) for name, path in answer["styles"].items()}
        if answer["package"]:
            answer["package"] = relative(answer["package"])
        # What only a package or styles fill stays out of the answer otherwise.
        return {key: value for key, value in answer.items() if value or key not in ("package", "tables", "styles")}

    def layer_options(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.layer_options(args["layer"])

    def set_layer_options(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.set_layer_options(args["layers"])

    def set_exploring(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.set_exploring(layer=args.get("layer") or "", tools=args.get("tools"),
                                      press=args.get("press"), show=bool(args.get("show")),
                                      raster=args.get("raster"), point_cloud=args.get("point_cloud"))

    def export_options(_: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.export_options()

    def set_export_options(args: Dict[str, Any]) -> Dict[str, Any]:
        return accessor.set_export_options(args["changes"])

    handlers = {
        "list_layers": list_layers, "filter_state": filter_state, "list_favorites": list_favorites,
        "describe_layer": describe_layer, "field_values": field_values, "preview_filter": preview_filter,
        "layer_statistics": layer_statistics, "sample_features": sample_features, "identify_at": identify_at,
        "find_algorithms": find_algorithms, "describe_algorithm": describe_algorithm, "run_algorithm": run_algorithm,
        "set_layer_style": set_layer_style, "set_labels": set_labels,
        "list_style_presets": list_style_presets, "apply_style_preset": apply_style_preset,
        "update_features": update_features, "delete_features": delete_features, "add_features": add_features,
        "create_layout": create_layout, "export_layout": export_layout, "set_project_crs": set_project_crs,
        "suggest_crs": suggest_crs, "design_style": design_style, "list_palettes": list_palettes, "make_cartogram": make_cartogram,
        "describe_layout": describe_layout, "set_atlas": set_atlas, "edit_layout": edit_layout,
        "add_field": add_field, "join_layers": join_layers, "set_form": set_form, "relations": relations,
        "group_layers": group_layers, "rename_layer": rename_layer, "map_theme": map_theme,
        "bookmark": bookmark,
        "map_context": map_context, "apply_filter": apply_filter, "cross_filter": cross_filter,
        "geometry_filter": geometry_filter, "point_cloud_filter": point_cloud_filter,
        "clear_filters": clear_filters, "apply_favorite": apply_favorite, "save_favorite": save_favorite,
        "export_layers": export_layers,
        "zoom_to": zoom_to, "select_features": select_features, "set_layers_visibility": set_layers_visibility,
        "add_layer": add_layer, "remove_layers": remove_layers, "search_open_data": search_open_data,
        "search_datasets": search_datasets,
        "check_dataset_file": check_dataset_file,
        "add_service_layer": add_service_layer, "add_basemap": add_basemap, "find_place": find_place, "search_imagery": search_imagery,
        "add_elevation": add_elevation, "contour_lines": contour_lines, "duplicate_layer": duplicate_layer,
        "local_copy": local_copy,
        "add_population": add_population,
        "add_osm_features": add_osm_features,
        "segment_objects": segment_objects, "similar_objects": similar_objects,
        "detect_objects": detect_objects,
        "layer_options": layer_options, "set_layer_options": set_layer_options, "set_exploring": set_exploring,
        "export_options": export_options,
        "set_export_options": set_export_options,
    }
    return {name: _guarded(_one_layer_per_name(accessor, handler)) for name, handler in handlers.items()}
