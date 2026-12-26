"""
QGIS-backed FilterMateAccessor — issue #45.

Bridges the standalone REST API to the running FilterMate QGIS plugin
by delegating each accessor method to:

* :class:`FilterMatePublicAPI` for ``apply_filter`` / ``get_active_filters``
  (the contract documented at #13).
* :class:`HistoryService` (the same instance shared with the legacy plugin
  via ``adapters.app_bridge.get_history_service`` after #41 M4) for the
  undo/redo stack.
* :class:`FavoritesService` (mounted on the plugin's ``FilterMateApp``,
  ``plugin.app``) for favorite listing and apply.
* ``adapters.public_api.operations`` for the FilterMate 5 operations
  (the same code as the Python API and the Processing algorithms).
* ``QgsProject.instance().mapLayers()`` for the layer enumeration.

The class is import-light: no Qt/QGIS imports at module top-level so it
can be loaded under the headless test harness. QGIS only enters the
picture when methods run, always on the Qt main thread
(:func:`run_on_main_thread`), and any QGIS access is wrapped in a defensive
try/except so a misconfigured plugin doesn't bring the API down.
"""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .errors import (
    FavoriteNameTakenError,
    FavoriteSaveError,
    FavoritesUnavailable,
    FilterRejected,
    LayerProtected,
    NoActiveFilterError,
)
from .results import (
    AddedCatalogueLayer,
    AddedServiceLayer,
    AlgorithmDescription,
    AlgorithmList,
    AlgorithmRun,
    Bookmarks,
    ContourResult,
    CrossFilterResult,
    EditResult,
    ElevationResult,
    Favorite,
    FeatureSample,
    FieldAdded,
    FieldValues,
    FilteredLayer,
    FilterPreview,
    FilterStatus,
    HistoryStep,
    IdentifyResult,
    ImagerySearchResult,
    JoinAdded,
    LabelsResult,
    LayerDetails,
    LayerRename,
    LayerStatistics,
    LayerSummary,
    LayerTreeChange,
    LayoutExport,
    LayoutResult,
    LocalCopyResult,
    MapContext,
    MapThemes,
    OpenDataResult,
    OperationResult,
    OsmResult,
    PlacesResult,
    PopulationResult,
    ProjectCrs,
    SegmentResult,
    SelectionResult,
    SimilarResult,
    DetectResult,
    StyleResult,
    ViewState,
)
from .main_thread import QGISBusy, run_on_main_thread

try:
    from ...core.agent.permissions import PROTECTION_UNREADABLE, PermissionPolicy, changes_layers
except ImportError:  # the API package loaded on its own, with the plugin root on the path
    from core.agent.permissions import PROTECTION_UNREADABLE, PermissionPolicy, changes_layers

logger = logging.getLogger("filtermate_api.accessors.qgis")


def _plugin_module(name: str):
    """Import a module of the FilterMate plugin, whatever way the API package was loaded.

    Inside the plugin the API is ``filter_mate.filtermate_api`` (relative
    import); launched by uvicorn it is the top-level ``filtermate_api``.
    """
    import importlib
    from ..plugin_package import plugin_package_names
    for candidate in (f"...{name}", *[f"{package}.{name}" for package in plugin_package_names()], name):
        try:
            if candidate.startswith("..."):
                if not __package__ or __package__.count(".") < 2:  # no package above filtermate_api
                    continue
                return importlib.import_module(candidate, __package__)
            return importlib.import_module(candidate)
        except ImportError:
            continue
    raise ImportError(name)


def _layer_kind(layer) -> str:
    """"vector", "raster", "point_cloud" or "other" (class based, see point_cloud_capability)."""
    try:
        from qgis.core import QgsVectorLayer
        if isinstance(QgsVectorLayer, type) and isinstance(layer, QgsVectorLayer):
            return "vector"
    except ImportError:
        pass
    try:
        return _plugin_module("adapters.qgis.point_cloud_capability").layer_kind_by_class(layer).value
    except Exception:
        return "other"


def _derived_marker(layer) -> str:
    """Short description of a FilterMate clip of a raster / point cloud layer, "" when none."""
    try:
        snapshot = _plugin_module("adapters.qgis.coverage_layers.snapshots").registry().get(layer.id())
    except Exception:
        return ""
    if snapshot is None:
        return ""
    return "filtermate:clip" if snapshot.geometry_wkt else "filtermate:selection"


def _unless_busy(fn, *args, **kwargs):
    """``fn(*args, **kwargs)`` (main thread), refused while FilterMate is busy.

    A FilterMate operation (possibly re-entered here through processEvents)
    or a filter task of the dock would land its own subsets over this
    change: :class:`QGISBusy` instead, nothing changed.
    """
    try:
        reason = _plugin_module("adapters.public_api.operations").busy_reason()
    except ImportError:
        reason = ""
    if reason:
        raise QGISBusy(reason)
    return fn(*args, **kwargs)


def _unless_editing(panel: str) -> None:
    """Raise :class:`QGISBusy` while the user rearranges ``panel`` of the dock (main thread).

    The operations of ``adapters/public_api/operations.py`` refuse by themselves; a filter written here directly, or a
    step of the dock's history, asks the same.
    """
    try:
        reason = _plugin_module("adapters.public_api.operations").editing_reason(panel)
    except ImportError:
        reason = ""
    if reason:
        raise QGISBusy(reason)


def _project_protection():
    """The layers the user protected from the agent in the open project (adapters/agent/protected_layers.py)."""
    return _plugin_module("adapters.agent.protected_layers").ProjectProtection()


def _refuse_protected(tool: str, arguments: Dict[str, Any]) -> None:
    """Raise :class:`LayerProtected` when the call ``tool(arguments)`` would change a layer the user protected.

    Main thread. The rule of the chat and of the MCP server of the plugin (``core/agent/permissions.py``), with the
    arguments of the chat tool: a REST client or the MCP server built on this API changes no protected layer either.
    Protected layers that cannot be read refuse the change.
    """
    if not changes_layers(tool, arguments):
        return
    try:
        protection = _project_protection()
    except Exception:  # not importable, no project: never let a change through unchecked
        logger.warning("Protected layers not read", exc_info=True)
        raise LayerProtected(PROTECTION_UNREADABLE) from None
    refusal = PermissionPolicy(protector=protection).protection_refusal(tool, arguments)
    if refusal:
        raise LayerProtected(refusal)


AGENT_SCRIPT_REFUSED = ("{} is a script the agent wrote, or a model with such a step: it runs only from the Processing "
                        "toolbox of QGIS, or from the FilterMate chat, where the user is asked before each run.")


def _refuse_agent_script(algorithm_id: str) -> None:
    """Raise :class:`FilterRejected` when running ``algorithm_id`` runs a script the agent wrote, or when that cannot
    be told (adapters/public_api/processing_install.py). Main thread."""
    try:
        written = bool(_plugin_module("adapters.public_api.processing_install").is_agent_script(algorithm_id))
    except Exception:  # a registry going away, an algorithm that cannot be read: refused rather than run unchecked
        logger.warning("Scripts of the agent not read", exc_info=True)
        written = True
    if written:
        raise FilterRejected(AGENT_SCRIPT_REFUSED.format(repr(str(algorithm_id))))


def _shown_name(reference: str) -> str:
    """The name of the layer ``reference`` designates by its id; ``reference`` itself otherwise. Main thread."""
    try:
        from qgis.core import QgsProject
        layer = QgsProject.instance().mapLayer(reference)
        name = layer.name() if layer is not None else reference
    except Exception:  # what the status shows, never a reason to fail
        return reference
    return name if isinstance(name, str) else reference


def _safe(callable_, default):
    """Call ``callable_()`` and return ``default`` on any exception.

    Used to wrap QGIS accessors that might fail when the project is in
    an unusual state — the REST API should never 500 because a layer
    has no CRS or a fields() call exploded.
    """
    try:
        return callable_()
    except Exception:
        return default


# What a REST client reads instead of an unexpected exception's text (paths of
# the cache, SQL, module names); the operation logged it in the QGIS log.
INTERNAL_ERROR = "unexpected error in QGIS: see the FilterMate log"


def _unavailable(exc: ImportError) -> str:
    logger.error("FilterMate operations not importable: %s", exc)
    return "FilterMate operations unavailable: see the FilterMate log"


def _client_messages(report):
    """``(error, failed)`` of ``report`` for a client: unexpected exceptions replaced by INTERNAL_ERROR.

    Validation messages (bad selection, layer not found, busy) are kept.
    """
    error = report.error or None
    if error and report.details.get("internal_error"):
        error = INTERNAL_ERROR
    failed = dict(report.failed)
    for label in report.details.get("internal_failures") or ():
        if label in failed:
            failed[label] = INTERNAL_ERROR
    return error, failed


def _report_busy(report) -> None:
    """Raise :class:`QGISBusy` when ``report`` was refused because FilterMate is busy."""
    if report.details.get("busy"):
        raise QGISBusy(report.error)


class QGISFilterMateAccessor:
    """Production accessor backed by a running FilterMate plugin instance.

    Construct from inside the plugin once everything is wired::

        accessor = QGISFilterMateAccessor(
            public_api=plugin.get_public_api(),
            plugin=plugin,
        )
        app = create_app(config=APIConfig.load(), accessor=accessor)
        # ... start uvicorn in a QThread, see #45 acceptance criteria.

    The ``plugin`` argument exposes the plugin singleton so the bridge
    can reach ``history_manager`` and ``favorites_manager`` — these live
    on its application object (``plugin.app``, a ``FilterMateApp``) and
    aren't on the public API surface today (#13 EPIC scoped them out),
    but the bridge is plugin-internal so reaching in is fine.

    Every method that touches QGIS (project, layers, history, favorites)
    runs its whole body on the Qt main thread: uvicorn calls the routes
    from a pool of worker threads, concurrently.
    """

    def __init__(self, public_api, plugin):
        self._public_api = public_api
        self._plugin = plugin
        # Track last-apply metadata locally so /filters/status can report
        # ``last_applied_at`` / ``last_applied_source``. The PublicAPI
        # doesn't expose this — it emits a Qt signal we can't easily tap
        # from outside Qt's event loop.
        self._last_applied_at: Optional[str] = None
        self._last_applied_layer: Optional[str] = None
        self._last_applied_source: Optional[str] = None
        self._last_error: Optional[str] = None

    def _app_attribute(self, name: str):
        """``name`` of the plugin's application (``plugin.app``), or of the plugin itself."""
        for owner in (self._plugin, getattr(self._plugin, "app", None)):
            value = getattr(owner, name, None) if owner is not None else None
            if value is not None:
                return value
        return None

    # ------------------------------------------------------------------
    # Layer enumeration
    # ------------------------------------------------------------------

    def list_layers(self) -> List[LayerSummary]:
        """Return all valid vector, raster and point cloud layers of the current QgsProject."""
        return run_on_main_thread(self._list_layers_main_thread)

    def layer_names(self) -> Dict[str, str]:
        """``{layer id: name}`` of every layer of the project: nothing is counted nor read."""
        def read() -> Dict[str, str]:
            try:
                from qgis.core import QgsProject
            except ImportError:
                return {}
            return {layer_id: _safe(layer.name, "") for layer_id, layer in QgsProject.instance().mapLayers().items()}
        return run_on_main_thread(read)

    def _list_layers_main_thread(self) -> List[LayerSummary]:
        try:
            from qgis.core import QgsProject, QgsVectorLayer
        except ImportError:
            # Bridge running outside QGIS — fail soft with empty list.
            return []

        project = QgsProject.instance()
        active_filters = self._active_filters_main_thread()
        count_module = _safe(lambda: _plugin_module("adapters.qgis.feature_count"), None)
        # One budget for every count of the list: filtered GeoPackages are read by GDAL (feature_count.py).
        deadline = time.monotonic() + (count_module.COUNT_BUDGET if count_module is not None else 0)
        # {layer id: (rank in the tree, groups, visible)}; a layer outside the tree comes last.
        places = _safe(lambda: _plugin_module("adapters.public_api.introspection").tree_places(), {}) or {}
        layers = sorted(project.mapLayers().values(),
                        key=lambda item: places.get(_safe(item.id, ""), (len(places), "", True))[0])

        out: List[LayerSummary] = []
        for layer in layers:
            kind = "vector" if isinstance(layer, QgsVectorLayer) else _layer_kind(layer)
            if kind not in ("vector", "raster", "point_cloud"):
                continue
            if not _safe(layer.isValid, False):
                continue

            name = _safe(layer.name, "")
            subset = (_safe(layer.subsetString, "") or "") if hasattr(layer, "subsetString") else ""
            crs_obj = _safe(layer.crs, None)
            crs_authid = _safe(crs_obj.authid, "") if crs_obj else ""
            if kind == "vector":
                if count_module is not None:
                    tables = count_module.table_seconds()
                    count = _safe(lambda: count_module.exact_feature_count(
                        layer, deadline - time.monotonic(), count_module.may_try()), None)
                    deadline += count_module.table_seconds() - tables  # a whole table counted has a budget of its own
                    count = -1 if count is None else count
                else:  # the plugin modules are not there: what QGIS says
                    count = _safe(layer.featureCount, -1)
                geometry = _geometry_type_name(_safe(layer.geometryType, -1))
            elif kind == "point_cloud":
                count = _safe(layer.pointCount, -1)
                geometry = "PointCloud"
            else:
                count = -1
                geometry = "Raster"
            derived = _derived_marker(layer)
            _, group, visible = places.get(_safe(layer.id, ""), (0, "", True))

            out.append(
                LayerSummary(
                    visible=visible,
                    group=group,
                    layer_id=_safe(layer.id, ""),
                    name=name,
                    provider_type=_safe(layer.providerType, ""),
                    feature_count=count,
                    geometry_type=geometry,
                    crs_authid=crs_authid,
                    has_active_filter=bool((subset and subset.strip()) or derived),
                    active_filter_expression=active_filters.get(name, subset or derived),
                    layer_kind=kind,
                )
            )
        return out

    # ------------------------------------------------------------------
    # FilterMate 5 operations — adapters.public_api.operations
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # What a filter can be built from (agent mode)
    # ------------------------------------------------------------------

    @staticmethod
    def _introspect(name: str, *args, **kwargs):
        """Call ``adapters.public_api.introspection.<name>`` on the main thread."""
        def call():
            function = getattr(_plugin_module("adapters.public_api.introspection"), name)
            try:
                return function(*args, **kwargs)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    def describe_layer(self, layer: str) -> Optional[LayerDetails]:
        details = self._introspect("describe_layer", layer)
        return None if details is None else LayerDetails(**details)

    def work_area_cut(self, layer: str) -> str:
        return self._introspect("work_area_cut", layer)

    def field_values(self, layer: str, field_name: str, search: str = "", limit: int = 50) -> Optional[FieldValues]:
        values = self._introspect("field_values", layer, field_name, search=search, limit=limit)
        return None if values is None else FieldValues(**values)

    def layer_statistics(self, layer: str, field_name: str = "", group_by: str = "", measure: str = "",
                         selected_only: bool = False, limit: int = 20) -> Optional[LayerStatistics]:
        statistics = self._introspect("layer_statistics", layer, field_name=field_name, group_by=group_by,
                                      measure=measure, selected_only=selected_only, limit=limit)
        return None if statistics is None else LayerStatistics(**statistics)

    def sample_features(self, layer: str, limit: int = 5, fields: Optional[List[str]] = None, expression: str = "",
                        selected_only: bool = False, geometry: bool = False) -> Optional[FeatureSample]:
        sample = self._introspect("sample_features", layer, limit=limit, fields=fields, expression=expression,
                                  selected_only=selected_only, geometry=geometry)
        return None if sample is None else FeatureSample(**sample)

    def identify_at(self, x: float, y: float, crs: str = "", layers: Optional[List[str]] = None,
                    tolerance: Optional[float] = None, limit: int = 5) -> IdentifyResult:
        return IdentifyResult(**self._introspect("identify_at", x, y, crs=crs, layers=layers, tolerance=tolerance,
                                                 limit=limit))

    @staticmethod
    def _processing(name: str, *args, **kwargs):
        """Call ``adapters.public_api.processing_tools.<name>`` on the main thread."""
        def call():
            function = getattr(_plugin_module("adapters.public_api.processing_tools"), name)
            try:
                return function(*args, **kwargs)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    def find_algorithms(self, query: str, limit: int = 20) -> AlgorithmList:
        return AlgorithmList(**self._processing("find_algorithms", query, limit=limit))

    def describe_algorithm(self, algorithm_id: str) -> AlgorithmDescription:
        return AlgorithmDescription(**self._processing("describe_algorithm", algorithm_id))

    def run_algorithm(self, algorithm_id: str, parameters: Optional[Dict[str, Any]] = None,
                      names: Optional[Dict[str, str]] = None, share_values: bool = True,
                      agent_scripts_asked: bool = False) -> AlgorithmRun:
        """Run an algorithm; a script the agent wrote (or a model with such a step) only when ``agent_scripts_asked``.

        Decided by Simon on 2026-12-01: such a script runs with the user's rights, so it runs from the Processing
        toolbox, or from the chat (and the MCP server of the plugin), whose policy asks the user before each run and
        says so here. A REST client, and the MCP server built on this API, are refused it; what cannot be told is
        refused too. Checked on the main thread, in the same call as the run.
        """
        def call():
            if not agent_scripts_asked:
                _refuse_agent_script(algorithm_id)
            tools = _plugin_module("adapters.public_api.processing_tools")
            try:
                options = {"record_trace": True} if agent_scripts_asked else {}
                return tools.run_algorithm(algorithm_id, parameters=parameters, names=names,
                                           share_values=share_values, **options)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return AlgorithmRun(**run_on_main_thread(call))

    def preview_filter(self, layer_name: str, expression: str) -> Optional[FilterPreview]:
        preview = self._introspect("preview_filter", layer_name, expression)
        return None if preview is None else FilterPreview(**preview)

    def map_context(self) -> MapContext:
        def call():
            context = _plugin_module("adapters.public_api.introspection").map_context()
            try:
                drawn = _plugin_module("adapters.public_api.drawn_objects").summarize_drawn(self._dock_objects())
            except Exception:  # the map is told without them
                logger.debug("objects drawn in the dock not read", exc_info=True)
                drawn = []
            return {**context, "drawn_objects": drawn}
        return MapContext(**run_on_main_thread(call))

    # ------------------------------------------------------------------
    # Objects drawn on a raster (agent mode)
    # ------------------------------------------------------------------

    def _dock_objects(self) -> Dict[str, List[str]]:
        """WKT of the objects drawn in the dock (SAM), by raster layer id; ``{}`` without a dock. Main thread."""
        dock = getattr(getattr(self._plugin, "app", None), "dockwidget", None)
        integration = getattr(dock, "_controller_integration", None)
        read = getattr(getattr(integration, "_point_cloud_ui_controller", None), "drawn_objects", None)
        found = read() if callable(read) else None
        return found if isinstance(found, dict) else {}

    def _dock_selection(self, source, selection: Dict) -> Dict:
        """``selection`` with the objects drawn in the dock on ``source`` in place of ``dock_objects``.

        Raises:
            ValueError: Nothing is drawn on this raster, or segments were given too.
        """
        if selection.get("segments"):
            raise ValueError("give either segments or dock_objects, not both")
        try:
            wkts = list(self._dock_objects().get(source.id()) or ())
        except RuntimeError:  # a dock being deleted
            wkts = []
        if not wkts:
            raise ValueError(f"no object is drawn on '{source.name()}' in the FilterMate dock: "
                             "map_context lists the rasters that have some (drawn_objects)")
        return {**{key: value for key, value in selection.items() if key != "dock_objects"}, "segments": wkts}

    def segment_objects(self, raster: str, guide_layer: str, selected_only: bool = True, limit: int = 50,
                        name: str = "") -> SegmentResult:
        return SegmentResult(**self._control(
            "segment_objects", raster, guide_layer, selected_only=bool(selected_only), limit=int(limit), name=name,
            module="adapters.public_api.drawn_objects"))

    def similar_objects(self, raster: str, example_layer: str = "", use_dock_object: bool = False,
                        extent_wkt: str = "", extent_crs: str = "", same_shape: bool = True,
                        name: str = "") -> SimilarResult:
        """``drawn_objects.similar_objects`` on the main thread, the objects of the dock read there too."""
        def call():
            function = getattr(_plugin_module("adapters.public_api.drawn_objects"), "similar_objects")
            dock = self._dock_objects() if use_dock_object else None
            try:
                return _unless_busy(function, raster, example_layer=example_layer, use_dock_object=bool(use_dock_object),
                                    dock_objects=dock, extent_wkt=extent_wkt, extent_crs=extent_crs,
                                    same_shape=bool(same_shape), name=name)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return SimilarResult(**run_on_main_thread(call))

    def detect_objects(self, raster: str, classes: List[str], extent_wkt: str = "", extent_crs: str = "",
                       min_area: float = 20.0, name: str = "") -> DetectResult:
        return DetectResult(**self._control(
            "detect_objects", raster, list(classes), extent_wkt=extent_wkt, extent_crs=extent_crs, min_area=float(min_area),
            name=name, module="adapters.public_api.detected_objects"))

    # ------------------------------------------------------------------
    # Driving QGIS (agent mode)
    # ------------------------------------------------------------------

    def _control(self, function_name: str, /, *args, module: str = "adapters.public_api.project_control",
                 changes: Optional[Dict[str, Any]] = None, **kwargs):
        """Call ``<module>.<function_name>`` of the plugin on the main thread, refused while FilterMate is busy.

        ``function_name`` is positional only: the function may take a ``name`` of its own (the layer it adds).
        ``changes``: the arguments of the chat tool of that name that say which layers it changes, checked against
        the layers the user protected.
        """
        def call():
            if changes is not None:
                _refuse_protected(function_name, changes)
            function = getattr(_plugin_module(module), function_name)
            try:
                return _unless_busy(function, *args, **kwargs)
            except ValueError as exc:
                if getattr(exc, "busy", False):  # the user rearranges the panel: to try again, not a wrong request
                    raise QGISBusy(str(exc)) from None
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    @staticmethod
    def _style(name: str, layer: str, *args, **kwargs):
        """Call ``adapters.public_api.layer_style.<name>`` on the main thread, unless ``layer`` is protected."""
        def call():
            _refuse_protected(name, {"layer": layer})
            function = getattr(_plugin_module("adapters.public_api.layer_style"), name)
            try:
                # Refused while FilterMate filters: a style reads the layer the task is changing.
                return _unless_busy(function, layer, *args, **kwargs)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    def set_layer_style(self, layer: str, mode: str, **options: Any) -> StyleResult:
        return StyleResult(**self._style("set_layer_style", layer, mode, **options))

    def set_labels(self, layer: str, field: str = "", enabled: bool = True, size: Optional[float] = None,
                   color: str = "", buffer: bool = True, expression: str = "",
                   visible_from_scale: Optional[float] = None, placement: str = "auto",
                   **options: Any) -> LabelsResult:
        return LabelsResult(**self._style("set_labels", layer, field=field, enabled=enabled, size=size, color=color,
                                          buffer=buffer, expression=expression, visible_from_scale=visible_from_scale,
                                          placement=placement, **options))

    @staticmethod
    def _layouts(name: str, *args, **kwargs):
        """Call ``adapters.public_api.layouts.<name>`` on the main thread."""
        def call():
            function = getattr(_plugin_module("adapters.public_api.layouts"), name)
            try:
                # Refused while FilterMate filters: a layout drawn now would show filters half applied.
                return _unless_busy(function, *args, **kwargs)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    def create_layout(self, name: str, **options: Any) -> LayoutResult:
        return LayoutResult(**self._layouts("create_layout", name, **options))

    def export_layout(self, name: str, folder: str, file_format: str = "pdf", dpi: int = 150,
                      georeference: bool = True, atlas: bool = False, single_file: bool = True) -> LayoutExport:
        return LayoutExport(**self._layouts("export_layout", name, folder, file_format=file_format, dpi=dpi,
                                            georeference=georeference, atlas=atlas, single_file=single_file))

    def describe_layout(self, name: str = "") -> Dict[str, Any]:
        return self._layouts("describe_layout", name)

    def set_atlas(self, layout: str, **options: Any) -> Dict[str, Any]:
        return self._layouts("set_atlas", layout, **options)

    def edit_layout(self, layout: str, changes: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._layouts("edit_layout", layout, changes)

    @staticmethod
    def _edit(name: str, layer: str, **kwargs):
        """Call ``adapters.public_api.feature_edits.<name>`` on the main thread, unless ``layer`` is protected."""
        def call():
            _refuse_protected(name, {"layer": layer})
            function = getattr(_plugin_module("adapters.public_api.feature_edits"), name)
            try:
                return function(layer, **kwargs)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    def update_features(self, layer: str, values: Optional[Dict[str, Any]] = None,
                        formulas: Optional[Dict[str, str]] = None, expression: str = "",
                        selected_only: bool = False) -> EditResult:
        return EditResult(**self._edit("update_features", layer, values=values, formulas=formulas,
                                       expression=expression, selected_only=selected_only))

    def delete_features(self, layer: str, expression: str = "", selected_only: bool = False) -> EditResult:
        return EditResult(**self._edit("delete_features", layer, expression=expression, selected_only=selected_only))

    def add_features(self, layer: str, features: List[Dict[str, Any]], crs: str = "") -> EditResult:
        return EditResult(**self._edit("add_features", layer, features=features, crs=crs))

    def set_project_crs(self, crs: str) -> ProjectCrs:
        return ProjectCrs(**self._control("set_project_crs", crs))

    def design_style(self, layer: str, **options: Any) -> Dict[str, Any]:
        return self._control("design_style", layer, module="adapters.public_api.style_design",
                             changes={"layer": layer}, **options)

    def list_palettes(self, role: str = "") -> Dict[str, Any]:
        return self._control("list_palettes", role, module="adapters.public_api.style_design")

    def suggest_crs(self, layers: Optional[List[str]] = None, purpose: str = "general") -> Dict[str, Any]:
        return self._control("suggest_crs", layers=list(layers or []), purpose=purpose)

    def make_cartogram(self, layer: str, field: str, kind: str = "contiguous", iterations: int = 8,
                       name: str = "") -> Dict[str, Any]:
        return self._control("make_cartogram", layer, field, kind=kind, iterations=iterations, name=name,
                             module="adapters.public_api.cartograms")

    def add_field(self, layer: str, name: str, field_type: str = "text", length: int = 0,
                  formula: str = "") -> FieldAdded:
        return FieldAdded(**self._control("add_field", layer, name, field_type=field_type, length=length,
                                          formula=formula, module="adapters.public_api.fields_joins",
                                          changes={"layer": layer}))

    def join_layers(self, layer: str, join_layer: str, target_field: str, join_field: str,
                    fields: Optional[List[str]] = None, prefix: Optional[str] = None) -> JoinAdded:
        return JoinAdded(**self._control("join_layers", layer, join_layer, target_field, join_field, fields=fields,
                                         prefix=prefix, module="adapters.public_api.fields_joins",
                                         changes={"layer": layer}))

    def list_style_presets(self, layer: str = "") -> Dict[str, Any]:
        return self._control("list_style_presets", layer, module="adapters.public_api.style_presets")

    def apply_style_preset(self, layer: str, preset: str, variant: str = "",
                           all_scales: bool = False) -> Dict[str, Any]:
        return self._control("apply_style_preset", layer, preset, variant=variant, all_scales=all_scales,
                             module="adapters.public_api.style_presets", changes={"layer": layer})

    def set_form(self, layer: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._control("set_form", layer, fields, module="adapters.public_api.forms", changes={"layer": layer})

    def relations(self, action: str, **options: Any) -> Dict[str, Any]:
        """``forms.relations`` on the main thread, unless a layer it links is protected: those named to add one, those
        of the relation named to remove one (found there, on the main thread)."""
        def call():
            module = _plugin_module("adapters.public_api.forms")
            parent, child = options.get("parent_layer", ""), options.get("child_layer", "")
            if action == "remove":
                parent, child = (module.relation_layers(options.get("name", "")) + ["", ""])[:2]
            named = {key: value for key, value in (("parent_layer", parent), ("child_layer", child)) if value}
            _refuse_protected("relations", {"action": action, **named})
            try:
                return _unless_busy(module.relations, action, **options)
            except ValueError as exc:
                raise FilterRejected(str(exc)) from None
        return run_on_main_thread(call)

    def group_layers(self, layers: List[str], group: str = "", at_top: bool = True,
                     above: str = "", position: int = 0) -> LayerTreeChange:
        return LayerTreeChange(**self._control("group_layers", layers, group=group, at_top=at_top, above=above,
                                               position=position, module="adapters.public_api.layer_tree"))

    def rename_layer(self, layer: str, name: str, group: bool = False) -> LayerRename:
        return LayerRename(**self._control("rename_layer", layer, name, group=group,
                                           module="adapters.public_api.layer_tree",
                                           changes={"layer": layer, "group": group}))

    def bookmark(self, action: str, name: str = "", extent_wkt: str = "", crs: str = "") -> Bookmarks:
        return Bookmarks(**self._control("bookmark", action, name, extent_wkt=extent_wkt, crs=crs,
                                         module="adapters.public_api.layer_tree"))

    def map_theme(self, action: str, name: str = "") -> MapThemes:
        return MapThemes(**self._control("map_theme", action, name, module="adapters.public_api.layer_tree",
                                         changes={"action": action, "name": name}))

    def zoom_to(self, layer=None, extent_wkt=None, crs=None, selected_only: bool = False) -> ViewState:
        return ViewState(**self._control("zoom_to", layer=layer, extent_wkt=extent_wkt, crs=crs, selected_only=selected_only))

    def select_features(self, layer: str, expression: str = "", clear: bool = False, add: bool = False) -> SelectionResult:
        return SelectionResult(**self._control("select_features", layer, expression=expression, clear=clear, add=add))

    def set_layers_visibility(self, layers: List[str], visible: bool) -> OperationResult:
        result = self._control("set_layers_visibility", layers, visible)
        return OperationResult(done=result["done"], failed=result["failed"])

    # ------------------------------------------------------------------
    # The options of FilterMate's panels (agent mode)
    # ------------------------------------------------------------------

    _PANELS = "adapters.public_api.panel_options"

    def _panel(self):
        """FilterMate's dock, its widgets made; FilterRejected without it."""
        dock = self._app_attribute("dockwidget")
        if dock is None or not getattr(dock, "widgets_initialized", False):
            raise FilterRejected("Open the FilterMate panel first: these options are those of its panels.")
        return dock

    def layer_options(self, layer: str) -> Dict[str, Any]:
        return self._control("layer_options", self._panel(), layer, module=self._PANELS)

    def set_layer_options(self, layers: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._control("set_layer_options", self._panel(), layers, module=self._PANELS,
                             changes={"layers": layers})

    def follow_cross_filter(self, source_layer: str, target_layers: List[str], predicates: List[str],
                            buffer: float = 0.0, operator: Optional[str] = None, coverage_min: float = 0.0) -> bool:
        """The panel says a cross filter the agent just made (``panel_options.follow_cross_filter``); False without
        the panel, or when it cannot say it."""
        dock = self._app_attribute("dockwidget")
        if dock is None or not getattr(dock, "widgets_initialized", False):
            return False
        return bool(self._control("follow_cross_filter", dock, source_layer, list(target_layers), list(predicates),
                                  buffer=float(buffer), operator=operator, coverage_min=float(coverage_min),
                                  module=self._PANELS))

    def set_exploring(self, layer: str = "", tools: Optional[Dict[str, bool]] = None,
                      press: Optional[List[str]] = None, show: bool = False,
                      raster: Optional[Dict[str, Any]] = None,
                      point_cloud: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._control("set_exploring", self._panel(), layer=layer, tools=tools, press=press, show=show,
                             raster=raster, point_cloud=point_cloud, module="adapters.public_api.exploring_drive")

    def export_options(self) -> Dict[str, Any]:
        return self._control("export_options", self._panel(), module=self._PANELS)

    def set_export_options(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        return self._control("set_export_options", self._panel(), changes, module=self._PANELS)

    def add_layer(self, source: str, name: str = "", kind: str = "vector",
                  fallback_from: Optional[Dict[str, Any]] = None) -> LayerSummary:
        comparison = {"fallback_from": fallback_from} if fallback_from is not None else {}
        result = self._control("add_layer", source, name=name, kind=kind, **comparison)
        return AddedCatalogueLayer(**result) if "replacement_source" in result else LayerSummary(**result)

    def remove_layers(self, layers: List[str]) -> OperationResult:
        result = self._control("remove_layers", layers, changes={"layers": list(layers)})
        return OperationResult(done=result["done"], failed=result["failed"])

    @staticmethod
    def configured_domains() -> str:
        try:
            config = _plugin_module("config.config")
            section = config.ENV_VARS.get("CONFIG_DATA", {}).get("APP", {}).get("OPTIONS", {}).get("AGENT", {})
            return str(config._get_option_value(section.get("open_data_domains"), "") or "")
        except Exception:  # the list of platforms is a convenience, not a dependency
            logger.debug("open_data_domains unreadable", exc_info=True)
            return ""

    def search_open_data(self, query: str, platform: str = "datagouv", limit: int = 10,
                         extra_domains: Optional[str] = None, area=None, resource_url: Optional[str] = None) -> OpenDataResult:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        check = {key: value for key, value in (("area", area), ("resource_url", resource_url)) if value is not None}
        return OpenDataResult(**self._control("search_open_data", query, platform=platform, limit=limit,
                                              extra_domains=extra, **check))

    def search_imagery(self, bbox=None, start: str = "", end: str = "", max_cloud: float = 20.0, collections=None,
                       limit: int = 5, platform: str = "earth_search", extra_domains: Optional[str] = None,
                       area: Optional[str] = None, fallback_platform: str = "",
                       verify_assets: Optional[List[str]] = None) -> ImagerySearchResult:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return ImagerySearchResult(**self._control(
            "search_imagery", bbox=bbox, start=start, end=end, max_cloud=max_cloud, collections=collections,
            limit=limit, platform=platform, extra_domains=extra, **({"area": area} if area else {}),
            **({"fallback_platform": fallback_platform} if fallback_platform else {}),
            **({"verify_assets": verify_assets} if verify_assets is not None else {})))

    def add_service_layer(self, platform: str, typename: str, name: str = "", extra_domains: Optional[str] = None,
                          area: Optional[str] = None, filter: str = "",
                          fallback_from: Optional[Dict[str, Any]] = None) -> AddedServiceLayer:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return AddedServiceLayer(**self._control("add_service_layer", platform, typename, name=name,
                                                 extra_domains=extra, **({"area": area} if area else {}),
                                                 **({"filter": filter} if filter else {}),
                                                 **({"fallback_from": fallback_from} if fallback_from is not None else {})))

    def add_basemap(self, platform: str, name: str = "", extra_domains: Optional[str] = None) -> LayerSummary:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return LayerSummary(**self._control("add_basemap", platform, name=name, extra_domains=extra))

    def add_elevation(self, platform: str = "copernicus_dem", extent_wkt: str = "", crs: str = "",
                      resolution: Optional[float] = None, target_crs: str = "", name: str = "",
                      extra_domains: Optional[str] = None, area: Optional[str] = None) -> ElevationResult:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return ElevationResult(**self._control(
            "add_elevation", platform, extent_wkt=extent_wkt, crs=crs, resolution=resolution, target_crs=target_crs,
            name=name, extra_domains=extra, **({"area": area} if area else {}), module="adapters.public_api.terrain"))

    def add_osm_features(self, platform: str, tags: List[Dict[str, Any]], extent_wkt: str = "", crs: str = "",
                         geometry: str = "as_mapped", name: str = "",
                         extra_domains: Optional[str] = None, area: Optional[str] = None,
                         fallbacks: Optional[List[str]] = None) -> OsmResult:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return OsmResult(**self._control(
            "add_osm_features", platform, tags, extent_wkt=extent_wkt, crs=crs, geometry=geometry, name=name,
            extra_domains=extra, **({"area": area} if area else {}),
            **({"fallbacks": list(fallbacks)} if fallbacks else {}), module="adapters.public_api.osm_features"))

    def check_osm(self, platform: str, extra_domains: Optional[str] = None) -> None:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        self._control("check_osm", platform, extra_domains=extra, module="adapters.public_api.osm_features")

    def check_elevation(self, platform: str, extra_domains: Optional[str] = None) -> None:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        self._control("check_elevation", platform, extra_domains=extra, module="adapters.public_api.terrain")

    def add_population(self, platform: str = "meta_population", extent_wkt: str = "", crs: str = "",
                       resolution: Optional[float] = None, name: str = "",
                       extra_domains: Optional[str] = None, area: Optional[str] = None) -> PopulationResult:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return PopulationResult(**self._control(
            "add_population", platform, extent_wkt=extent_wkt, crs=crs, resolution=resolution, name=name,
            extra_domains=extra, **({"area": area} if area else {}), module="adapters.public_api.population"))

    def check_population(self, platform: str, extra_domains: Optional[str] = None) -> None:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        self._control("check_population", platform, extra_domains=extra, module="adapters.public_api.population")

    def contour_lines(self, layer: str, interval: float, index_interval: Optional[float] = None, band: int = 1,
                      name: str = "", min_length: Optional[float] = None, share_values: bool = True) -> ContourResult:
        return ContourResult(**self._control(
            "contour_lines", layer, interval, index_interval=index_interval, band=band, name=name,
            min_length=min_length, share_values=share_values, module="adapters.public_api.terrain"))

    def duplicate_layer(self, layer: str, name: str = "") -> LayerSummary:
        return LayerSummary(**self._control("duplicate_layer", layer, name=name, changes={"layer": layer}))

    def local_copy(self, layer: str, action: str = "copy", extent_wkt: str = "", crs: str = "",
                   area: Optional[str] = None) -> LocalCopyResult:
        return LocalCopyResult(**self._control("local_copy", layer, action=action, extent_wkt=extent_wkt, crs=crs,
                                               **({"area": area} if area else {}),
                                               module="adapters.public_api.stream_copy", changes={"layer": layer}))

    def find_place(self, query: str, platform: str = "ign_geocoder", limit: int = 5,
                   extra_domains: Optional[str] = None) -> PlacesResult:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        return PlacesResult(**self._control("find_place", query, platform=platform, limit=limit, extra_domains=extra))

    def check_basemap(self, platform: str, extra_domains: Optional[str] = None) -> None:
        extra = self.configured_domains() if extra_domains is None else extra_domains
        self._control("check_basemap", platform, extra_domains=extra)

    def cross_filter(self, source_layer: str, target_layers: List[str], predicates: List[str],
                     buffer: float = 0.0, coverage_min: float = 0.0, operator: Optional[str] = None,
                     selected_only: bool = True, raster_selection: Optional[Dict] = None,
                     point_cloud_criteria: Optional[Dict] = None,
                     filter_source: bool = False, centroid_targets: Optional[List[str]] = None) -> Optional[CrossFilterResult]:
        """FilterMate 5 cross filter, run on the Qt main thread (it changes layers)."""
        return run_on_main_thread(self._cross_filter_main_thread, source_layer, list(target_layers), list(predicates),
                                  float(buffer), float(coverage_min), operator, bool(selected_only),
                                  raster_selection, point_cloud_criteria, bool(filter_source), list(centroid_targets or []))

    def _cross_filter_main_thread(self, source_layer, target_layers, predicates, buffer, coverage_min,
                                  operator, selected_only, raster_selection=None, point_cloud_criteria=None,
                                  filter_source=False, centroid_targets=None) -> Optional[CrossFilterResult]:
        try:
            from qgis.core import QgsProject
            operations = _plugin_module("adapters.public_api.operations")
            requests = _plugin_module("core.domain.api_requests")
        except ImportError as exc:
            return CrossFilterResult(error=_unavailable(exc))
        project = QgsProject.instance()
        # Same resolution as the Python API and Processing: layer id, then name.
        source = operations.resolve_layer(source_layer, project)
        if source is None or _layer_kind(source) == "other":
            return None
        _refuse_protected("cross_filter", {"source_layer": source_layer, "target_layers": list(target_layers),
                                           "filter_source": filter_source, "point_cloud_criteria": point_cloud_criteria})
        try:
            if isinstance(raster_selection, dict) and "dock_objects" in raster_selection:
                if raster_selection["dock_objects"]:
                    raster_selection = self._dock_selection(source, raster_selection)
                else:
                    raster_selection = {key: value for key, value in raster_selection.items() if key != "dock_objects"}
            report = operations.cross_filter(
                source, list(target_layers), predicates=tuple(predicates) or ("Intersect",), buffer=buffer,
                coverage_min=coverage_min, operator=operator, selected_only=selected_only,
                raster_selection=requests.raster_selection_from_dict(raster_selection),
                point_cloud_criteria=requests.point_cloud_criteria_from_dict(point_cloud_criteria),
                filter_source=filter_source, project=project, centroid_targets=centroid_targets or [])
        except ValueError as exc:
            return CrossFilterResult(error=str(exc))
        _report_busy(report)
        result = self._cross_result(report)
        if not result.error:
            self._mark_applied(source_layer, "rest_api:cross")
        return result

    @staticmethod
    def _cross_result(report) -> CrossFilterResult:
        error, failed = _client_messages(report)
        warnings = {name: info.get("partial") or info.get("by_extent") or info.get("captured")
                    for name, info in (report.details.get("layers") or {}).items()
                    if isinstance(info, dict) and (info.get("partial") or info.get("by_extent") or info.get("captured"))}
        kept = {name: info["kept"] for name, info in (report.details.get("layers") or {}).items()
                if isinstance(info, dict) and isinstance(info.get("kept"), int) and not isinstance(info["kept"], bool)
                and info["kept"] >= 0}
        measures = {name: dict(info["measure"]) for name, info in (report.details.get("layers") or {}).items()
                    if isinstance(info, dict) and isinstance(info.get("measure"), dict)}
        return CrossFilterResult(filtered=report.done_names, failed=failed, skipped=dict(report.skipped), error=error,
                                 warnings=warnings, kept=kept, measures=measures)

    @staticmethod
    def _operation_result(report) -> OperationResult:
        error, failed = _client_messages(report)
        return OperationResult(done=report.done_names, failed=failed, skipped=dict(report.skipped),
                               error=error, outputs=dict(report.outputs),
                               package=getattr(report, "package", "") or None,
                               tables=dict(getattr(report, "tables", {})), styles=dict(getattr(report, "styles", {})))

    def _mark_applied(self, layer: str, source: str) -> None:
        self._last_applied_at = datetime.now(timezone.utc).isoformat()
        self._last_applied_layer = layer
        self._last_applied_source = source

    def cross_filter_by_geometry(self, wkt: str, crs: str, target_layers: List[str], predicates: List[str],
                                 buffer: float = 0.0, coverage_min: float = 0.0,
                                 operator: Optional[str] = None) -> CrossFilterResult:
        return run_on_main_thread(self._geometry_main_thread, wkt, crs, list(target_layers), list(predicates),
                                  float(buffer), float(coverage_min), operator)

    def _geometry_main_thread(self, wkt, crs, target_layers, predicates, buffer, coverage_min, operator):
        try:
            from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry
            operations = _plugin_module("adapters.public_api.operations")
        except ImportError as exc:
            return CrossFilterResult(error=_unavailable(exc))
        reference = QgsCoordinateReferenceSystem(crs)
        geometry = QgsGeometry.fromWkt(wkt)
        if not reference.isValid() or geometry.isNull():
            return CrossFilterResult(error="invalid geometry or CRS")
        _refuse_protected("geometry_filter", {"target_layers": list(target_layers)})
        report = operations.cross_filter_by_geometry(geometry, reference, target_layers,
                                                     predicates=tuple(predicates) or ("Intersect",), buffer=buffer,
                                                     coverage_min=coverage_min, operator=operator)
        _report_busy(report)
        result = self._cross_result(report)
        if not result.error:
            self._mark_applied("geometry", "rest_api:geometry")
        return result

    def filter_point_clouds(self, layers: List[str], criteria: Dict,
                            operator: Optional[str] = None) -> OperationResult:
        return run_on_main_thread(self._point_clouds_main_thread, list(layers), dict(criteria or {}), operator)

    def _point_clouds_main_thread(self, layers, criteria, operator):
        _refuse_protected("point_cloud_filter", {"layers": list(layers)})
        try:
            operations = _plugin_module("adapters.public_api.operations")
            requests = _plugin_module("core.domain.api_requests")
            report = operations.filter_point_clouds(layers, requests.point_cloud_criteria_from_dict(criteria),
                                                    operator=operator)
        except ImportError as exc:
            return OperationResult(error=_unavailable(exc))
        except ValueError as exc:  # invalid criteria
            return OperationResult(error=str(exc))
        _report_busy(report)
        if report.done:
            self._mark_applied(report.done_names[0], "rest_api:point_cloud")
        return self._operation_result(report)

    def clear_filters(self, layers: List[str]) -> OperationResult:
        return run_on_main_thread(self._clear_main_thread, list(layers))

    def _clear_main_thread(self, layers):
        try:
            operations = _plugin_module("adapters.public_api.operations")
        except ImportError as exc:
            return OperationResult(error=_unavailable(exc))
        _refuse_protected("clear_filters", {"layers": list(layers)})  # none: every layer
        # The tool of the agent, the REST route and the MCP server come here: a web service layer keeps the work area it was
        # added over (2026-12-25). The Unfilter of the dock does not.
        report = operations.clear_filters(layers, keep_work_area=True)
        _report_busy(report)
        if report.done:
            self._mark_applied(report.done_names[0], "rest_api:clear")
        return replace(self._operation_result(report), notes=dict(report.details.get("notes") or {}))

    def export_layers(self, layers: List[str], folder: str, vector_format: str, raster_format: str,
                      point_cloud_format: str, crs: Optional[str] = None, styles: str = "none",
                      single_file: bool = False, zip_archive: bool = False,
                      package_name: str = "export") -> OperationResult:
        return run_on_main_thread(self._export_main_thread, list(layers), folder, vector_format, raster_format,
                                  point_cloud_format, crs, styles, single_file, zip_archive, package_name)

    def _export_main_thread(self, layers, folder, vector_format, raster_format, point_cloud_format, crs,
                            styles="none", single_file=False, zip_archive=False, package_name="export"):
        try:
            operations = _plugin_module("adapters.public_api.operations")
        except ImportError as exc:
            return OperationResult(error=_unavailable(exc))
        output_crs = None
        if crs:
            from qgis.core import QgsCoordinateReferenceSystem
            output_crs = QgsCoordinateReferenceSystem(crs)
            if not output_crs.isValid():
                return OperationResult(error="invalid CRS")
        report = operations.export_layers(layers, folder, vector_format=vector_format, raster_format=raster_format,
                                          point_cloud_format=point_cloud_format, crs=output_crs, styles=styles,
                                          single_file=single_file, zip_archive=zip_archive,
                                          package_name=package_name)
        _report_busy(report)
        return self._operation_result(report)

    def get_filter_state(self) -> List[FilteredLayer]:
        # A busy main thread raises QGISBusy (503): never answered as "no filter".
        return run_on_main_thread(self._filter_state_main_thread)

    @staticmethod
    def _filter_state_main_thread() -> List[FilteredLayer]:
        def _state():
            rows = _plugin_module("adapters.public_api.operations").filter_state()
            return [FilteredLayer(layer_id=row["id"], name=row["name"], layer_kind=row["kind"],
                                  subset=row["subset"], derived=row["derived"]) for row in rows]
        return _safe(_state, []) or []

    # ------------------------------------------------------------------
    # Filter mutations — delegated to the PublicAPI
    # ------------------------------------------------------------------

    def apply_filter(self, layer_name: str, expression: str, source: str) -> bool:
        # P0-B (audit 2026-04-29): ``PublicAPI.apply_filter`` ultimately
        # calls ``QgsVectorLayer.setSubsetString`` which is not
        # thread-safe outside the Qt main thread. ``uvicorn`` runs us
        # on a worker, so we marshal the call through the main-thread
        # dispatcher; under the headless test harness this is a no-op
        # inline call. Refused (QGISBusy) while a FilterMate operation or
        # filter task runs: its own subsets would land over this one.
        callback = self._public_api.apply_filter
        # Older plugin adapters keep their bool contract. The strict method
        # pairs a rejection with its reason on the same main-thread call.
        if callable(getattr(type(self._public_api), 'apply_filter_strict', None)):
            callback = self._public_api.apply_filter_strict

        def call():  # a layer the user protected from the agent is refused first, on the main thread too
            _refuse_protected("apply_filter", {"layer_name": layer_name})
            _unless_editing("filtering")
            done = _unless_busy(callback, layer_name=layer_name, filter_expr=expression, source_plugin=source)
            return done, _shown_name(layer_name) if done else layer_name

        try:
            ok, shown = run_on_main_thread(call)
        except ValueError as exc:
            self._last_error = str(exc)
            raise FilterRejected(str(exc)) from None
        if ok:
            self._last_applied_at = datetime.now(timezone.utc).isoformat()
            self._last_applied_layer = shown  # the chat applies by id: the status shows the name
            self._last_applied_source = source
            self._last_error = None
        else:
            self._last_error = f"apply_filter({layer_name!r}) returned False"
        return ok

    def get_active_filters(self) -> Dict[str, str]:
        return run_on_main_thread(self._active_filters_main_thread)

    def _active_filters_main_thread(self) -> Dict[str, str]:
        return _safe(self._public_api.get_active_filters, {}) or {}

    def get_filter_status(self) -> FilterStatus:
        active = self.get_active_filters()
        return FilterStatus(
            status="error" if self._last_error else ("completed" if active else "idle"),
            active_filters=active,
            active_filters_count=len(active),
            last_applied_at=self._last_applied_at,
            last_applied_layer=self._last_applied_layer,
            last_applied_source=self._last_applied_source,
            last_error=self._last_error,
        )

    # ------------------------------------------------------------------
    # Undo / redo — delegated to the shared HistoryService
    # ------------------------------------------------------------------

    def undo_filter(self) -> Optional[HistoryStep]:
        return self._step_via_history("undo")

    def redo_filter(self) -> Optional[HistoryStep]:
        return self._step_via_history("redo")

    # ------------------------------------------------------------------
    # Favorites — delegated to FavoritesService
    # ------------------------------------------------------------------

    def _favorites_service(self):
        favorites_service = self._app_attribute("favorites_manager")
        if favorites_service is None:
            # P1-API-HARDEN: surface "not ready" distinctly from "no
            # favorites" so the router can answer 503 instead of [].
            raise FavoritesUnavailable(
                "FavoritesService not mounted on the plugin application"
            )
        return favorites_service

    def list_favorites(self) -> List[Favorite]:
        return run_on_main_thread(self._list_favorites_main_thread)

    def _list_favorites_main_thread(self) -> List[Favorite]:
        favorites_service = self._favorites_service()
        try:
            entries = favorites_service.get_all_favorites() or []
        except FavoritesUnavailable:
            raise
        except Exception as exc:
            # ``FavoritesNotInitialized`` (and any other init-time failure
            # surfaced as a domain exception) propagates as a 503 too —
            # the favorites store is simply not available yet.
            if type(exc).__name__ == "FavoritesNotInitialized":
                raise FavoritesUnavailable(str(exc)) from exc
            return []
        return [self._favorite_from(entry) for entry in entries]

    def save_favorite(self, name: str, description: str = "") -> Favorite:
        return run_on_main_thread(self._save_favorite_main_thread, name, description)

    def _save_favorite_main_thread(self, name: str, description: str = "") -> Favorite:
        name = (name or "").strip()
        if not name:
            raise FavoriteSaveError("A name is needed to keep the current filter as a favorite")
        favorites_service = self._favorites_service()
        try:
            if favorites_service.get_favorite_by_name(name) is not None:
                raise FavoriteNameTakenError(name)
        except FavoriteNameTakenError:
            raise
        except FavoritesUnavailable:
            raise
        except Exception as exc:
            if type(exc).__name__ == "FavoritesNotInitialized":
                raise FavoritesUnavailable(str(exc)) from exc
            raise
        controller = self._favorites_controller()
        if controller is None:
            raise FavoritesUnavailable("FavoritesController not mounted on the dock")
        try:
            favorite_id = controller.create_favorite_from_current(name, description)
        except FavoritesUnavailable:
            raise
        except Exception as exc:
            if type(exc).__name__ == "FavoritesNotInitialized":
                raise FavoritesUnavailable(str(exc)) from exc
            raise FavoriteSaveError(f"Favorite {name!r} could not be saved: {exc}") from exc
        if favorite_id is None:
            # The controller re-checked after us: blank or taken (a favorite
            # saved under this name since), or no filter is active.
            try:
                taken = favorites_service.get_favorite_by_name(name) is not None
            except Exception:
                taken = False
            if taken:
                raise FavoriteNameTakenError(name)
            raise NoActiveFilterError("No active filter to save: filter a layer first")
        entry = favorites_service.get_favorite(favorite_id)
        if entry is None:  # removed between the save and this read: report the save, not a failure
            return Favorite(favorite_id=favorite_id, name=name, description=description)
        return self._favorite_from(entry)

    def _favorites_controller(self):
        """The dock's FavoritesController, through its integration registry (None when not set up)."""
        dock = getattr(getattr(self._plugin, "app", None), "dockwidget", None)
        integration = getattr(dock, "_controller_integration", None) if dock is not None else None
        return getattr(integration, "favorites_controller", None) if integration is not None else None

    def apply_favorite(self, favorite_id: str) -> Optional[HistoryStep]:
        return run_on_main_thread(self._apply_favorite_main_thread, favorite_id)

    def _apply_favorite_main_thread(self, favorite_id: str) -> Optional[HistoryStep]:
        favorites_service = self._favorites_service()
        try:
            entry = favorites_service.get_favorite(favorite_id)
        except FavoritesUnavailable:
            raise
        except Exception as exc:
            if type(exc).__name__ == "FavoritesNotInitialized":
                raise FavoritesUnavailable(str(exc)) from exc
            return None
        if entry is None:
            return None
        try:
            operations = _plugin_module("adapters.public_api.operations")
        except ImportError:
            return None
        _refuse_protected("apply_favorite", {"favorite_id": favorite_id})
        # Same replay as the dock's menu, the Python API and Processing: every
        # subset of the favorite (remote layers too, found by signature, id
        # then name), then its raster / point cloud clips.
        report = operations.apply_favorite(favorite_id, favorites_service)
        _report_busy(report)
        if report.error or not report.done:
            return None
        layer_name = getattr(entry, "layer_name", "") or report.done_names[0]
        self._mark_applied(layer_name, f"favorite:{favorite_id}")
        return HistoryStep(layer_name=layer_name, expression=getattr(entry, "expression", "") or "")

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _step_via_history(self, direction: str) -> Optional[HistoryStep]:
        """Undo / redo one step of the HistoryService shared with the dock, on the main thread.

        The dock's vector filter history: neither ``apply_filter`` nor the
        FilterMate 5 operations record anything in it.
        """
        return run_on_main_thread(_unless_busy, self._step_via_history_inline, direction)

    def _step_via_history_inline(self, direction: str) -> Optional[HistoryStep]:
        """Run HistoryService.undo/redo (main thread) and re-apply the resulting
        entry's previous filters back to QGIS layers.

        The history is shared with the dock (its buttons, its change
        callbacks): it is only ever touched on the main thread. Returns a
        :class:`HistoryStep` describing the layer most affected by the
        operation, or ``None`` when the stack is empty.
        """
        _unless_editing("filtering")  # the dock's Undo and Redo are held as well while FILTERING is rearranged
        svc = self._app_attribute("history_manager")
        action = getattr(svc, direction, None) if svc is not None else None
        peek = getattr(svc, 'peek_' + direction) if callable(getattr(type(svc), 'peek_' + direction, None)) else None
        entry = peek() if peek is not None else (action() if action is not None else None)
        if entry is None:
            return None

        try:
            from qgis.core import QgsProject
            project = QgsProject.instance()
        except ImportError:
            project = None

        previous_filters = getattr(entry, "previous_filters", ()) or ()
        if direction == 'redo':
            layer_ids = getattr(entry, 'layer_ids', ())
            if isinstance(layer_ids, (list, tuple)) and layer_ids:
                metadata = getattr(entry, 'get_metadata_value', lambda key: {})('remote_layers') or {}
                metadata = metadata if isinstance(metadata, dict) else {}
                previous_filters = [(layer_id, (getattr(entry, 'expression', '') or '') if index == 0 else
                                     (metadata.get(layer_id, {}).get('expression', '') if isinstance(metadata.get(layer_id), dict) else ''))
                                    for index, layer_id in enumerate(layer_ids)]
        try:
            touched = [layer_id for layer_id, _subset in previous_filters]
            if touched:  # the step sets the filters of these layers again: a protected one is refused
                _refuse_protected("clear_filters", {"layers": touched})
            target_layer_name, target_expression, target_is_clear = self._reapply_previous_filters_inline(project, previous_filters)
        except (FilterRejected, LayerProtected) as exc:
            if peek is None:
                inverse = getattr(svc, 'redo' if direction == 'undo' else 'undo', None)
                if callable(inverse):
                    inverse()
            self._last_error = str(exc)
            raise
        if peek is not None:
            action()
        refresh = self._app_attribute("update_undo_redo_buttons")
        if callable(refresh):  # H2: the dock shows Undo and Redo as this step left them
            try:
                refresh()
            except Exception:  # noqa: BLE001 - the step is done; the buttons follow at the next refresh
                logger.debug("Undo / Redo buttons of the dock not refreshed after an API step", exc_info=True)

        # If we couldn't reach any layer (no project / layer ids missing),
        # fall back to the entry's own metadata so the API still answers.
        if not target_layer_name:
            target_expression = getattr(entry, "expression", "") or ""
            target_is_clear = not target_expression
            target_layer_name = (
                getattr(entry, "layer_ids", ("",))[0]
                if getattr(entry, "layer_ids", None)
                else ""
            )

        return HistoryStep(
            layer_name=target_layer_name,
            expression=target_expression,
            is_clear=target_is_clear,
        )

    @staticmethod
    def _reapply_previous_filters_inline(project, previous_filters):
        """Apply ``previous_filters`` to project layers — main-thread only.

        Returns ``(layer_name, expression, is_clear)`` for the *last*
        layer successfully written. Missing layers are skipped; provider
        failures are reported and prevent committing the history move.
        """
        target_layer_name = ""
        target_expression = ""
        target_is_clear = True
        failures = []

        for layer_id, prev_subset in previous_filters:
            layer = project.mapLayer(layer_id) if project is not None else None
            if layer is None:
                continue
            try:
                provider = getattr(layer, 'providerType', lambda: None)()
                capability = _plugin_module('filtermate_core.domain.source_capability').classify_layer(layer) if isinstance(provider, str) else None
                if capability is not None and capability.requires_server_translation:
                    restored = _plugin_module('adapters.undo_redo_handler')._restore_history_subset(layer, prev_subset or '', failures)
                else:  # QGIS-free accessor doubles / older in-memory clients
                    restored = layer.setSubsetString(prev_subset or '')
                if not restored:
                    if not failures:
                        from_message = _safe(lambda: layer.error().message(), '') or _safe(layer.name, layer_id)
                        failures.append(from_message if isinstance(from_message, str) else layer_id)
                    continue
            except (ValueError, RuntimeError) as exc:
                failures.append(str(exc))
                continue
            target_layer_name = _safe(layer.name, layer_id)
            target_expression = prev_subset or ""
            target_is_clear = not target_expression

        if failures:
            raise FilterRejected('; '.join(failures))
        return target_layer_name, target_expression, target_is_clear

    @staticmethod
    def _favorite_from(entry: Any) -> Favorite:
        """Map FavoritesService entries to the API ``Favorite`` DTO."""
        return Favorite(
            favorite_id=str(getattr(entry, "favorite_id", "") or getattr(entry, "id", "")),
            name=str(getattr(entry, "name", "")),
            description=str(getattr(entry, "description", "") or ""),
            layer_name=str(getattr(entry, "layer_name", "") or ""),
            expression=str(getattr(entry, "expression", "") or ""),
        )


# Map QgsWkbTypes.GeometryType ints to the names the API exposes. Kept in
# this module rather than a domain enum because the REST contract is
# string-based (no need to leak QGIS enum values to clients).
_GEOMETRY_TYPE_NAMES: Dict[int, str] = {
    0: "Point",
    1: "LineString",
    2: "Polygon",
    3: "Unknown",
    4: "NoGeometry",
}


def _geometry_type_name(value) -> str:
    """API name of a geometry type: an int (PyQt5 enum) or an enum with ``.value`` (Qgis.GeometryType, PyQt6)."""
    try:
        return _GEOMETRY_TYPE_NAMES.get(int(getattr(value, "value", value)), "Unknown")
    except (TypeError, ValueError):
        return "Unknown"
