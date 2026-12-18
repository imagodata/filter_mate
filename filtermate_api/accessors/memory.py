"""InMemoryAccessor: the accessor of the tests, and of a server started without QGIS."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .errors import FavoriteNameTakenError, FavoriteSaveError, FilterRejected, NoActiveFilterError
from .results import (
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


@dataclass
class InMemoryAccessor:
    """Test-only accessor backed by an in-memory layer list.

    Keeps a side-table of active filters + a tiny undo/redo history so
    apply/undo/redo behave consistently across requests in a single test.
    """
    layers: List[LayerSummary] = field(default_factory=list)
    favorites: List[Favorite] = field(default_factory=list)
    _active: Dict[str, str] = field(default_factory=dict)
    _last_applied_at: Optional[str] = None
    _last_applied_layer: Optional[str] = None
    _last_applied_source: Optional[str] = None
    # Stacks of HistoryStep — _undo_stack stores past states (newest first),
    # _redo_stack stores undone steps available for redo.
    _undo_stack: List[HistoryStep] = field(default_factory=list)
    _redo_stack: List[HistoryStep] = field(default_factory=list)
    # Rows of ``MapContext.drawn_objects``: the rasters that have objects drawn in the dock.
    drawn_objects: List[Dict[str, Any]] = field(default_factory=list)
    # The options of FilterMate's panels: by layer id ({"exploring": {...}, "filtering": {...}}), and the export ones.
    panel_layers: Dict[str, Dict[str, Dict[str, Any]]] = field(default_factory=dict)
    export_panel: Dict[str, Any] = field(default_factory=dict)
    exploring_panel: Dict[str, Any] = field(default_factory=dict)

    def list_layers(self) -> List[LayerSummary]:
        return [self._with_active(layer) for layer in self.layers]

    def layer_names(self) -> Dict[str, str]:
        return {layer.layer_id: layer.name for layer in self.layers}

    def _find(self, reference: str) -> Optional[LayerSummary]:
        """By id, then by name (the first of that name), as the plugin resolves a layer."""
        return (next((layer for layer in self.layers if layer.layer_id == reference), None)
                or next((layer for layer in self.layers if layer.name == reference), None))

    def describe_layer(self, layer: str) -> Optional[LayerDetails]:
        found = self._find(layer)
        if found is None:
            return None
        return LayerDetails(layer_id=found.layer_id, name=found.name, layer_kind=found.layer_kind,
                            provider_type=found.provider_type, crs_authid=found.crs_authid,
                            geometry_type=found.geometry_type, feature_count=found.feature_count,
                            subset=self._active.get(found.name, ""))

    def field_values(self, layer: str, field_name: str, search: str = "", limit: int = 50) -> Optional[FieldValues]:
        found = self._find(layer)
        return None if found is None else FieldValues(layer_name=found.name, field=field_name)

    def layer_statistics(self, layer: str, field_name: str = "", group_by: str = "", measure: str = "",
                         selected_only: bool = False, limit: int = 20) -> Optional[LayerStatistics]:
        found = self._find(layer)
        if found is None:
            return None
        return LayerStatistics(layer_name=found.name, field=field_name, measure=measure, group_by=group_by,
                               selected_only=selected_only, feature_count=max(found.feature_count, 0))

    def sample_features(self, layer: str, limit: int = 5, fields: Optional[List[str]] = None, expression: str = "",
                        selected_only: bool = False, geometry: bool = False) -> Optional[FeatureSample]:
        found = self._find(layer)
        return None if found is None else FeatureSample(layer_name=found.name, crs_authid=found.crs_authid)

    def identify_at(self, x: float, y: float, crs: str = "", layers: Optional[List[str]] = None,
                    tolerance: Optional[float] = None, limit: int = 5) -> IdentifyResult:
        for reference in layers or []:
            if self._find(reference) is None:
                raise FilterRejected(f"layer {reference!r} not found")
        return IdentifyResult(x=x, y=y, crs=crs, tolerance=tolerance or 0.0)

    def find_algorithms(self, query: str, limit: int = 20) -> AlgorithmList:
        found = [{"id": "native:buffer", "name": "Buffer", "group": "Vector geometry", "summary": "Buffers"}]
        return AlgorithmList(query=query, algorithms=found if "buffer" in query.lower() else [],
                             total=1 if "buffer" in query.lower() else 0)

    def describe_algorithm(self, algorithm_id: str) -> AlgorithmDescription:
        if algorithm_id != "native:buffer":
            raise FilterRejected(f"no Processing algorithm {algorithm_id!r}")
        return AlgorithmDescription(id=algorithm_id, name="Buffer", parameters=[
            {"name": "INPUT", "type": "source", "description": "Input layer", "optional": False},
            {"name": "OUTPUT", "type": "sink", "description": "Buffered", "optional": False, "destination": "..."}])

    def run_algorithm(self, algorithm_id: str, parameters: Optional[Dict[str, Any]] = None,
                      names: Optional[Dict[str, str]] = None, share_values: bool = True,
                      agent_scripts_asked: bool = False) -> AlgorithmRun:
        self.describe_algorithm(algorithm_id)
        source = self._find(str((parameters or {}).get("INPUT", "")))
        if source is None:
            raise FilterRejected("INPUT is not a layer of the project")
        name = (names or {}).get("OUTPUT") or "Buffer"
        return AlgorithmRun(algorithm=algorithm_id, name="Buffer", layers=[
            {"output": "OUTPUT", "layer_id": "buffer_1", "name": name, "layer_kind": "vector",
             "feature_count": max(source.feature_count, 0)}])

    def set_layer_style(self, layer: str, mode: str, **options: Any) -> StyleResult:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return StyleResult(layer_name=found.name, mode=mode, field=options.get("field") or "",
                           classes=(len(options.get("rules") or []) if mode == "rules" else
                                    options.get("classes", 5) if mode in ("categorized", "graduated") else 0),
                           opacity=options.get("opacity"), blend=options.get("blend") or "")

    def set_labels(self, layer: str, field: str = "", enabled: bool = True, size: Optional[float] = None,
                   color: str = "", buffer: bool = True, expression: str = "",
                   visible_from_scale: Optional[float] = None, placement: str = "auto",
                   **options: Any) -> LabelsResult:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return LabelsResult(layer_name=found.name, labels=enabled, field=field if enabled else "",
                            expression=expression if enabled else "", visible_from_scale=visible_from_scale,
                            placement=placement if enabled else "")

    def create_layout(self, name: str, **options: Any) -> LayoutResult:
        if not name.strip():
            raise FilterRejected("a layout needs a name")
        return LayoutResult(name=name, page=options.get("page", "A4"), items=["map"])

    def export_layout(self, name: str, folder: str, file_format: str = "pdf", dpi: int = 150,
                      georeference: bool = True, atlas: bool = False, single_file: bool = True) -> LayoutExport:
        import os
        if atlas:
            return LayoutExport(name=name, format=file_format, dpi=dpi, path=os.path.join(folder, f"{name}_atlas"),
                                bytes=1, files=1 if single_file and file_format == "pdf" else 3, pages=3, atlas=True)
        path = os.path.join(folder, f"{name}.{file_format}")
        return LayoutExport(name=name, format=file_format, dpi=dpi, path=path, bytes=1)

    def describe_layout(self, name: str = "") -> Dict[str, Any]:
        if not name:
            return {"layouts": [], "templates": []}
        return {"name": name, "pages": [{"page": 1, "width_mm": 297.0, "height_mm": 210.0}],
                "items": [{"ref": "map1", "type": "map", "page": 1, "x_mm": 10.0, "y_mm": 24.0, "width_mm": 277.0,
                           "height_mm": 176.0}]}

    def set_atlas(self, layout: str, **options: Any) -> Dict[str, Any]:
        if not options.get("enabled", True):
            return {"layout": layout, "atlas": False}
        found = self._find(options.get("coverage_layer", ""))
        if found is None:
            raise FilterRejected(f"layer {options.get('coverage_layer', '')!r} not found")
        return {"layout": layout, "atlas": True, "coverage_layer": found.name, "pages": 3, "maps": ["map1"],
                "map_mode": options.get("map_mode", "auto")}

    def edit_layout(self, layout: str, changes: List[Dict[str, Any]]) -> Dict[str, Any]:
        done = []
        for index, change in enumerate(changes, 1):
            if change.get("do") in ("move", "remove", "set_text") and change.get("ref") != "map1":
                raise FilterRejected(f"change {index} ({change.get('do')}): no item {change.get('ref')!r}")
            done.append({"do": change.get("do"), "ref": change.get("ref") or f"item{index}"})
        return {"layout": layout, "done": done, "items": 1 + len(done), "pages": 1}

    def add_field(self, layer: str, name: str, field_type: str = "text", length: int = 0,
                  formula: str = "") -> FieldAdded:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return FieldAdded(layer_name=found.name, field=name, type=field_type, computed=found.feature_count if formula else 0)

    def join_layers(self, layer: str, join_layer: str, target_field: str, join_field: str,
                    fields: Optional[List[str]] = None, prefix: Optional[str] = None) -> JoinAdded:
        found, other = self._find(layer), self._find(join_layer)
        if found is None or other is None or found is other:
            raise FilterRejected("give two different layers of the project")
        named = fields or [join_field]
        return JoinAdded(layer_name=found.name, join_layer=other.name,
                         fields_added=[f"{other.name + '_' if prefix is None else prefix}{name}" for name in named])

    # The presets of the fake, and the layers each fits, by their name.
    _STYLE_PRESETS = {"ign/bdtopo/classique": ("batiment", "communes"), "osm/colorful": ("routes",)}

    def list_style_presets(self, layer: str = "") -> Dict[str, Any]:
        if not layer:
            return {"presets": [{"preset": key, "tables": list(tables)} for key, tables in self._STYLE_PRESETS.items()]}
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return {"layer_name": found.name, "presets": [
            {"preset": key, "table": found.name} for key, tables in self._STYLE_PRESETS.items()
            if found.name in tables]}

    def apply_style_preset(self, layer: str, preset: str, variant: str = "",
                           all_scales: bool = False) -> Dict[str, Any]:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        tables = self._STYLE_PRESETS.get(preset)
        if tables is None:
            raise FilterRejected(f"{preset!r} names no preset; they are: {', '.join(self._STYLE_PRESETS)}")
        if found.name not in tables:
            raise FilterRejected(f"no table of {preset} fits {found.name!r}")
        return {"layer_name": found.name, "preset": preset, "table": found.name, "variant": variant or "none",
                "rules": 3, "labels": 0, "attribution": "IGN, BD TOPO®"}

    def set_form(self, layer: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        names = [entry.get("field") for entry in fields]
        if len(set(names)) < len(names):
            raise FilterRejected("a field is given twice. Nothing was changed")
        return {"layer_name": found.name, "fields": [{"field": name, "changed": ["form"]} for name in names],
                "note": "The form of the layer: nothing is written to the data."}

    def relations(self, action: str, **options: Any) -> Dict[str, Any]:
        kept = getattr(self, "_relations", [])
        if action == "list":
            return {"action": "list", "relations": list(kept)}
        if action == "remove":
            found = [row for row in kept if options.get("name") in (row["id"], row["name"])]
            if not found:
                raise FilterRejected(f"no relation {options.get('name')!r} in the project")
            self._relations = [row for row in kept if row is not found[0]]
            return {"action": "remove", "removed": found[0], "relations": len(self._relations)}
        parent, child = self._find(options.get("parent_layer", "")), self._find(options.get("child_layer", ""))
        if parent is None or child is None:
            raise FilterRejected("give parent_layer and child_layer, layers of the project")
        row = {"id": f"{child.layer_id}_{parent.layer_id}", "parent": parent.name, "child": child.name,
               "name": options.get("name") or f"{child.name} of {parent.name}",
               "fields": [{"parent": options.get("parent_field", ""), "child": options.get("child_field", "")}],
               "strength": options.get("strength", "association")}
        self._relations = kept + [row]
        return {"action": "add", "relation": row}

    def bookmark(self, action: str, name: str = "", extent_wkt: str = "", crs: str = "") -> Bookmarks:
        marks = getattr(self, "_bookmarks", [])
        if action in ("zoom", "remove") and name not in marks:
            raise FilterRejected(f"no bookmark {name!r}")
        if action == "add" and name not in marks:
            marks = marks + [name]
        elif action == "remove":
            marks = [mark for mark in marks if mark != name]
        self._bookmarks = marks
        return Bookmarks(action=action, name=name, bookmarks=list(marks))

    def group_layers(self, layers: List[str], group: str = "", at_top: bool = True,
                     above: str = "", position: int = 0) -> LayerTreeChange:
        moved = [found.name for found in (self._find(name) for name in layers) if found is not None]
        if not moved:
            raise FilterRejected("no layer of the project among " + ", ".join(repr(name) for name in layers))
        return LayerTreeChange(group=group, groups_made=[group] if group else [], moved=moved,
                               not_found=[name for name in layers if self._find(name) is None])

    def rename_layer(self, layer: str, name: str, group: bool = False) -> LayerRename:
        if group:
            return LayerRename(layer_id="", name=name.strip(), previous=layer)
        found = self._find(layer)
        if found is None or not name.strip():
            raise FilterRejected(f"no layer {layer!r} in the project" if found is None else "give a name")
        return LayerRename(layer_id=found.layer_id, name=name.strip(), previous=found.name)

    def map_theme(self, action: str, name: str = "") -> MapThemes:
        themes = getattr(self, "_themes", [])
        if action == "save" and name not in themes:
            themes = themes + [name]
        elif action in ("apply", "remove") and name not in themes:
            raise FilterRejected(f"no map theme {name!r}")
        elif action == "remove":
            themes = [theme for theme in themes if theme != name]
        self._themes = themes
        return MapThemes(action=action, name=name, themes=list(themes))

    def set_project_crs(self, crs: str) -> ProjectCrs:
        if not crs.upper().startswith(("EPSG:", "PROJ:+PROJ=")) and not crs.isdigit():
            raise FilterRejected(f"{crs!r} is no CRS QGIS knows")
        return ProjectCrs(crs=crs if ":" in crs else f"EPSG:{crs}")

    def design_style(self, layer: str, **options: Any) -> Dict[str, Any]:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        mode = options.get("mode", "single")
        if mode not in ("single", "categorized", "graduated"):
            raise FilterRejected("mode is one of single, categorized, graduated")
        answer = {"layer_name": found.name, "mode": mode, "look": options.get("look", "flat"),
                  "variant": options.get("variant", "light"), "palette": options.get("palette") or "filtermate",
                  "colors": ["#2a78d6", "#eb6834", "#1baf7a"]}
        if mode != "single":
            answer.update(field=options.get("field", ""), categories=3, others=False)
        return answer

    def list_palettes(self, role: str = "") -> Dict[str, Any]:
        rows = [{"name": "filtermate", "role": "categorical", "colors": ["#2a78d6", "#eb6834"], "problems": []},
                {"name": "blues", "role": "sequential", "colors": ["#deebf7", "#08306b"], "problems": []}]
        if role and role not in ("categorical", "sequential", "diverging", "status"):
            raise FilterRejected("role is one of categorical, sequential, diverging, status")
        return {"palettes": [row for row in rows if not role or row["role"] == role],
                "defaults": {"categorical": "filtermate", "sequential": "blues"}}

    def suggest_crs(self, layers: Optional[List[str]] = None, purpose: str = "general") -> Dict[str, Any]:
        try:
            from ...core.agent.projections import ProjectionError, suggest
        except ImportError:  # the API package loaded on its own, with the plugin root on the path
            from core.agent.projections import ProjectionError, suggest
        for name in layers or []:
            if self._find(name) is None:
                raise FilterRejected(f"layer {name!r} not found")
        try:
            result = suggest([1.0, 43.2, 1.9, 43.9], purpose)
        except ProjectionError as exc:
            raise FilterRejected(str(exc)) from None
        return {"bounds_wgs84": [1.0, 43.2, 1.9, 43.9], "from": "layers" if layers else "layers shown",
                "purpose": purpose, "scale": result["scale"], "current": "EPSG:4326",
                "suggestions": result["suggestions"]}

    def make_cartogram(self, layer: str, field: str, kind: str = "contiguous", iterations: int = 8,
                       name: str = "") -> Dict[str, Any]:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        if kind not in ("contiguous", "noncontiguous", "dorling", "demers"):
            raise FilterRejected("kind is one of contiguous, noncontiguous, dorling, demers")
        answer = {"layer": name or f"{found.name} - cartogram ({field})", "layer_id": "cartogram_1", "kind": kind,
                  "features": 3, "field": field, "crs": "EPSG:2154"}
        if kind in ("contiguous", "noncontiguous"):
            answer.update(error_before=1.8, error_after=1.1)
        return answer

    def _edited(self, layer: str, **counts: int) -> EditResult:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return EditResult(layer_name=found.name, **counts)

    def update_features(self, layer: str, values: Optional[Dict[str, Any]] = None,
                        formulas: Optional[Dict[str, str]] = None, expression: str = "",
                        selected_only: bool = False) -> EditResult:
        if not values and not formulas:
            raise FilterRejected("give values or formulas")
        return self._edited(layer, changed=1)

    def delete_features(self, layer: str, expression: str = "", selected_only: bool = False) -> EditResult:
        return self._edited(layer, deleted=1)

    def add_features(self, layer: str, features: List[Dict[str, Any]], crs: str = "") -> EditResult:
        return self._edited(layer, added=len(features))

    def preview_filter(self, layer_name: str, expression: str) -> Optional[FilterPreview]:
        found = self._find(layer_name)
        if found is None:
            return None
        return FilterPreview(layer_name=found.name, expression=expression, valid=True,
                             feature_count=found.feature_count)

    def map_context(self) -> MapContext:
        return MapContext(drawn_objects=list(self.drawn_objects))

    def segment_objects(self, raster: str, guide_layer: str, selected_only: bool = True, limit: int = 50,
                        name: str = "") -> SegmentResult:
        image, guide = self._find(raster), self._find(guide_layer)
        if image is None or image.layer_kind != "raster":
            raise FilterRejected(f"raster layer {raster!r} not found")
        if guide is None or guide.layer_kind != "vector":
            raise FilterRejected(f"guide layer {guide_layer!r} not found")
        count = max(guide.feature_count, 0)
        if count > limit:
            raise FilterRejected(f"'{guide.name}' gives {count} guide features and at most {limit} are taken in one call")
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or f"{guide.name} (SAM)",
                               provider_type="memory", feature_count=count, geometry_type="MultiPolygon",
                               crs_authid=image.crs_authid)
        self.layers.append(summary)
        return SegmentResult(layer={"layer_id": summary.layer_id, "name": summary.name, "layer_kind": "vector",
                                    "provider_type": "memory", "crs_authid": summary.crs_authid, "feature_count": count},
                             guide_features=count, drawn=count)

    def similar_objects(self, raster: str, example_layer: str = "", use_dock_object: bool = False,
                        extent_wkt: str = "", extent_crs: str = "", same_shape: bool = True,
                        name: str = "") -> SimilarResult:
        image = self._find(raster)
        if image is None or image.layer_kind != "raster":
            raise FilterRejected(f"raster layer {raster!r} not found")
        if bool(example_layer) == bool(use_dock_object):
            raise FilterRejected("give an example: example_layer or use_dock_object, one of them")
        if use_dock_object and not any(image.layer_id == row.get("layer_id") for row in self.drawn_objects):
            raise FilterRejected(f"no object is drawn on '{image.name}' in the FilterMate dock")
        if example_layer and (self._find(example_layer) is None or self._find(example_layer).layer_kind != "vector"):
            raise FilterRejected(f"example layer {example_layer!r} not found among the vector layers")
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or f"{image.name} (similar objects)",
                               provider_type="ogr", feature_count=3, geometry_type="MultiPolygon",
                               crs_authid=image.crs_authid)
        self.layers.append(summary)
        return SimilarResult(layer={"layer_id": summary.layer_id, "name": summary.name, "layer_kind": "vector",
                                    "provider_type": "ogr", "crs_authid": summary.crs_authid, "feature_count": 3},
                             objects=3, examined=12, windows=1, windows_planned=1,
                             examples={"count": 1, "sam_score": {"median": 0.9, "minimum": 0.9}})

    def detect_objects(self, raster: str, classes: List[str], extent_wkt: str = "", extent_crs: str = "",
                       min_area: float = 20.0, name: str = "") -> DetectResult:
        image = self._find(raster)
        if image is None or image.layer_kind != "raster":
            raise FilterRejected(f"raster layer {raster!r} not found")
        count = 3 * len(classes)
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or f"{image.name} ({', '.join(classes)})",
                               provider_type="ogr", feature_count=count, geometry_type="MultiPolygon",
                               crs_authid=image.crs_authid)
        self.layers.append(summary)
        return DetectResult(layer={"layer_id": summary.layer_id, "name": summary.name, "layer_kind": "vector",
                                   "provider_type": "ogr", "crs_authid": summary.crs_authid, "feature_count": count},
                            objects=count, by_class={item: {"count": 3, "area_m2": 360.0} for item in classes}, area_km2=0.5)

    def zoom_to(self, layer: Optional[str] = None, extent_wkt: Optional[str] = None, crs: Optional[str] = None,
                selected_only: bool = False) -> ViewState:
        if layer is not None and self._find(layer) is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return ViewState(extent_wkt=extent_wkt or "POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))", scale=10000.0)

    def select_features(self, layer: str, expression: str = "", clear: bool = False, add: bool = False) -> SelectionResult:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        return SelectionResult(found.layer_id, found.name, 0 if clear else 3)

    def set_layers_visibility(self, layers: List[str], visible: bool) -> OperationResult:
        done = [found.name for found in (self._find(name) for name in layers) if found is not None]
        failed = {name: "layer not found" for name in layers if self._find(name) is None}
        return OperationResult(done=done, failed=failed)

    def layer_options(self, layer: str) -> Dict[str, Any]:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        options = self.panel_layers.get(found.layer_id, {})
        return {"layer_name": found.name, "layer_id": found.layer_id, "exploring": dict(options.get("exploring", {})),
                "filtering": dict(options.get("filtering", {}))}

    def set_layer_options(self, layers: List[Dict[str, Any]]) -> Dict[str, Any]:
        targets = [self._find(str(item.get("layer", ""))) for item in layers]
        if not layers or None in targets:
            raise FilterRejected("layer not found")
        for found, item in zip(targets, layers):
            options = self.panel_layers.setdefault(found.layer_id, {})
            for group in ("exploring", "filtering"):
                options.setdefault(group, {}).update(item.get(group) or {})
        return {"changed": [dict(item, layer_name=found.name) for found, item in zip(targets, layers)],
                "shown_in_panel": False}

    def set_exploring(self, layer: str = "", tools: Optional[Dict[str, bool]] = None,
                      press: Optional[List[str]] = None, show: bool = False,
                      raster: Optional[Dict[str, Any]] = None,
                      point_cloud: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        found = self._find(layer) if layer else self._find(self.exploring_panel.get("layer_id", ""))
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found" if layer else "EXPLORING shows no layer: name one (layer).")
        changed = ["layer"] if found.layer_id != self.exploring_panel.get("layer_id") else []
        if changed:
            self.exploring_panel.update(layer_id=found.layer_id, tools={})
        held = self.exploring_panel.setdefault("tools", {})
        for name, value in (tools or {}).items():
            if bool(held.get(name)) != bool(value):
                changed.append(name)
            held[name] = bool(value)
        return {"layer_name": found.name, "layer_id": found.layer_id, "kind": found.layer_kind, "in_view": bool(show),
                "tools": {name: "on" if value else "off" for name, value in held.items()},
                "changed": changed + (["values"] if raster or point_cloud else []), "pressed": list(press or []),
                **({"values": dict(raster or point_cloud)} if raster or point_cloud else {})}

    def export_options(self) -> Dict[str, Any]:
        return dict(self.export_panel, saved=True)

    def set_export_options(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        self.export_panel.update(changes)
        return {"changed": dict(changes), "saved": True}

    def add_layer(self, source: str, name: str = "", kind: str = "vector",
                  fallback_from: Optional[Dict[str, Any]] = None) -> LayerSummary:
        if fallback_from is not None:
            raise FilterRejected("Catalogue replacement requires the current QGIS project's catalogue results.")
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or source.rsplit("/", 1)[-1],
                               provider_type={"vector": "ogr", "raster": "gdal"}.get(kind, "pdal"), layer_kind=kind)
        self.layers.append(summary)
        return summary

    def remove_layers(self, layers: List[str]) -> OperationResult:
        done, failed = [], {}
        for name in layers:
            found = self._find(name)
            if found is None:
                failed[name] = "layer not found"
            else:
                self.layers.remove(found)
                done.append(found.name)
        return OperationResult(done=done, failed=failed)

    def search_open_data(self, query: str, platform: str = "datagouv", limit: int = 10,
                         extra_domains: Optional[str] = None, area=None, resource_url: Optional[str] = None) -> OpenDataResult:
        return OpenDataResult(platform, query, [], 0)

    def search_imagery(self, bbox: Optional[List[float]] = None, start: str = "", end: str = "", max_cloud: float = 20.0,
                       collections: Optional[List[str]] = None, limit: int = 5, platform: str = "earth_search",
                       extra_domains: Optional[str] = None, area: Optional[str] = None,
                       fallback_platform: str = "", verify_assets: Optional[List[str]] = None) -> OpenDataResult:
        return OpenDataResult(platform, "imagery", [], 0)

    def add_service_layer(self, platform: str, typename: str, name: str = "",
                          extra_domains: Optional[str] = None, area: Optional[str] = None,
                          filter: str = "", fallback_from: Optional[Dict[str, Any]] = None) -> AddedServiceLayer:
        if fallback_from is not None:
            raise FilterRejected("Catalogue replacement requires the current QGIS project's catalogue results.")
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or typename, provider_type="WFS")
        self.layers.append(summary)
        return AddedServiceLayer(**asdict(summary))

    def add_basemap(self, platform: str, name: str = "", extra_domains: Optional[str] = None) -> LayerSummary:
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or platform, provider_type="wms")
        self.layers.append(summary)
        return summary

    def check_basemap(self, platform: str, extra_domains: Optional[str] = None) -> None:
        return None

    def add_elevation(self, platform: str = "copernicus_dem", extent_wkt: str = "", crs: str = "",
                      resolution: Optional[float] = None, target_crs: str = "", name: str = "",
                      extra_domains: Optional[str] = None, area: Optional[str] = None) -> ElevationResult:
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or "Elevation", provider_type="gdal",
                               layer_kind="raster")
        self.layers.append(summary)
        return ElevationResult(layer_id=summary.layer_id, name=summary.name, platform=platform,
                               crs_authid=target_crs or "EPSG:32631", resolution=resolution or 30.0, width=400,
                               height=400, minimum=150.0, maximum=600.0, mean=230.0)

    def check_elevation(self, platform: str, extra_domains: Optional[str] = None) -> None:
        return None

    def add_population(self, platform: str = "meta_population", extent_wkt: str = "", crs: str = "",
                       resolution: Optional[float] = None, name: str = "",
                       extra_domains: Optional[str] = None, area: Optional[str] = None) -> PopulationResult:
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or "Population", provider_type="gdal",
                               layer_kind="raster")
        self.layers.append(summary)
        return PopulationResult(layer_id=summary.layer_id, name=summary.name, platform=platform,
                                crs_authid="EPSG:4326", resolution="about 65 x 93 m", width=157, height=133,
                                total=823263, maximum=214.2)

    def check_population(self, platform: str, extra_domains: Optional[str] = None) -> None:
        return None

    def add_osm_features(self, platform: str, tags: List[Dict[str, Any]], extent_wkt: str = "", crs: str = "",
                         geometry: str = "as_mapped", name: str = "",
                         extra_domains: Optional[str] = None, area: Optional[str] = None,
                         fallbacks: Optional[List[str]] = None) -> OsmResult:
        shown = [f"{tag['key']}={tag['value']}" if tag.get("value") else tag["key"] for tag in tags]
        kinds = ["points", "polygons"] if geometry == "as_mapped" else [geometry]
        made = []
        for kind in kinds:
            title = (name or "OSM " + ", ".join(shown)) + (f" ({kind})" if len(kinds) > 1 else "")
            summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=title, provider_type="ogr",
                                   feature_count=12, crs_authid="EPSG:4326")
            self.layers.append(summary)
            made.append({"layer_id": summary.layer_id, "name": title, "geometry": kind, "feature_count": 12,
                         "fields": ["osm_id", "osm_type", "name"] + [tag["key"].replace(":", "_") for tag in tags]})
        return OsmResult(platform=platform, tags=shown, layers=made, feature_count=12 if len(made) == 1 else None,
                         counts=", ".join(f"12 {row['geometry']}" for row in made),
                         crs_authid="EPSG:4326", attribution="© OpenStreetMap contributors (ODbL)")

    def check_osm(self, platform: str, extra_domains: Optional[str] = None) -> None:
        return None

    def contour_lines(self, layer: str, interval: float, index_interval: Optional[float] = None, band: int = 1,
                      name: str = "", min_length: Optional[float] = None, share_values: bool = True) -> ContourResult:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        summary = LayerSummary(layer_id=f"L{len(self.layers) + 1}", name=name or f"Contours {interval:g}",
                               provider_type="ogr", layer_kind="vector", feature_count=18)
        self.layers.append(summary)
        return ContourResult(layer_id=summary.layer_id, name=summary.name, source_layer=found.name, feature_count=18,
                             interval=interval, index_interval=index_interval,
                             index_count=4 if index_interval else 0, left_out=0 if min_length == 0 else 7,
                             minimum=175.0 if share_values else None, maximum=600.0 if share_values else None,
                             fields=["elevation", "is_index"])

    def duplicate_layer(self, layer: str, name: str = "") -> LayerSummary:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        summary = replace(found, layer_id=f"L{len(self.layers) + 1}", name=name or f"{found.name} (copy)")
        self.layers.append(summary)
        return summary

    def local_copy(self, layer: str, action: str = "copy", extent_wkt: str = "", crs: str = "",
                   area: Optional[str] = None) -> LocalCopyResult:
        found = self._find(layer)
        if found is None:
            raise FilterRejected(f"layer {layer!r} not found")
        if action == "back":
            return LocalCopyResult(layer_id=found.layer_id, name=found.name)
        if action not in ("copy", "again"):
            raise FilterRejected("action is one of copy, back, again")
        if found.provider_type.lower() not in ("wfs", "oapif", "arcgisfeatureserver", "wms"):
            raise FilterRejected(f"'{found.name}' is not a layer of a web service: only those are copied")
        features = found.provider_type.lower() != "wms"
        return LocalCopyResult(layer_id=found.layer_id, name=found.name, reads="local copy",
                               kind="features" if features else "image", file=f"{found.name}.gpkg" if features
                               else f"{found.name}.tif", folder="project_filtermate_local", summary="Local copy",
                               feature_count=found.feature_count if features else None,
                               resolution=None if features else 2.4, holes=None if features else 0)

    def find_place(self, query: str, platform: str = "ign_geocoder", limit: int = 5,
                   extra_domains: Optional[str] = None) -> PlacesResult:
        return PlacesResult(platform, query, [], 0)

    def apply_filter(self, layer_name: str, expression: str, source: str) -> bool:
        found = self._find(layer_name)  # an id or a name
        if found is None:
            return False
        layer_name = found.name
        # Capture the previous state for undo BEFORE we overwrite it.
        previous = self._active.get(layer_name, "")
        self._undo_stack.append(
            HistoryStep(layer_name=layer_name, expression=previous, is_clear=not previous)
        )
        # A user-driven action invalidates the redo branch.
        self._redo_stack.clear()

        self._active[layer_name] = expression
        self._last_applied_at = datetime.now(timezone.utc).isoformat()
        self._last_applied_layer = layer_name
        self._last_applied_source = source
        return True

    def get_active_filters(self) -> Dict[str, str]:
        return dict(self._active)

    def get_filter_status(self) -> FilterStatus:
        active = self.get_active_filters()
        return FilterStatus(
            status="completed" if active else "idle",
            active_filters=active,
            active_filters_count=len(active),
            last_applied_at=self._last_applied_at,
            last_applied_layer=self._last_applied_layer,
            last_applied_source=self._last_applied_source,
        )

    def undo_filter(self) -> Optional[HistoryStep]:
        if not self._undo_stack:
            return None
        prev = self._undo_stack.pop()
        # Push the CURRENT state onto the redo stack so we can re-apply it later.
        current_expr = self._active.get(prev.layer_name, "")
        self._redo_stack.append(
            HistoryStep(layer_name=prev.layer_name, expression=current_expr,
                        is_clear=not current_expr)
        )
        # Restore the previous state (clear the active filter when prev.is_clear).
        if prev.is_clear:
            self._active.pop(prev.layer_name, None)
        else:
            self._active[prev.layer_name] = prev.expression
        return prev

    def redo_filter(self) -> Optional[HistoryStep]:
        if not self._redo_stack:
            return None
        nxt = self._redo_stack.pop()
        # Push the current state onto the undo stack to keep both directions consistent.
        current_expr = self._active.get(nxt.layer_name, "")
        self._undo_stack.append(
            HistoryStep(layer_name=nxt.layer_name, expression=current_expr,
                        is_clear=not current_expr)
        )
        if nxt.is_clear:
            self._active.pop(nxt.layer_name, None)
        else:
            self._active[nxt.layer_name] = nxt.expression
        return nxt

    def list_favorites(self) -> List[Favorite]:
        return list(self.favorites)

    def save_favorite(self, name: str, description: str = "") -> Favorite:
        name = (name or "").strip()
        if not name:
            raise FavoriteSaveError("A name is needed to keep the current filter as a favorite")
        if any(favorite.name == name for favorite in self.favorites):
            raise FavoriteNameTakenError(name)
        layer = self._last_applied_layer if self._last_applied_layer in self._active else None
        if layer is None and len(self._active) == 1:
            layer = next(iter(self._active))
        expression = self._active.get(layer, "") if layer is not None else ""
        if not expression:
            raise NoActiveFilterError("No active filter to save: filter a layer first")
        favorite = Favorite(favorite_id=f"fav-{uuid4().hex[:8]}", name=name, description=description,
                            layer_name=layer or "", expression=expression)
        self.favorites.append(favorite)
        return favorite

    def apply_favorite(self, favorite_id: str) -> Optional[HistoryStep]:
        fav = next((f for f in self.favorites if f.favorite_id == favorite_id), None)
        if fav is None or not fav.layer_name:
            return None
        applied = self.apply_filter(
            layer_name=fav.layer_name,
            expression=fav.expression,
            source=f"favorite:{favorite_id}",
        )
        if not applied:
            return None
        return HistoryStep(layer_name=fav.layer_name, expression=fav.expression)

    def cross_filter(self, source_layer: str, target_layers: List[str], predicates: List[str],
                     buffer: float = 0.0, coverage_min: float = 0.0, operator: Optional[str] = None,
                     selected_only: bool = True, raster_selection: Optional[Dict] = None,
                     point_cloud_criteria: Optional[Dict] = None,
                     filter_source: bool = False, centroid_targets: Optional[List[str]] = None) -> Optional[CrossFilterResult]:
        names = {layer.name: layer for layer in self.layers}
        source = names.get(source_layer)
        if source is None:
            return None
        if source.layer_kind == "raster" and not raster_selection:
            return CrossFilterResult(error="a raster source needs a pixel selection")
        if (raster_selection or {}).get("dock_objects") and not any(
                source.layer_id == row.get("layer_id") for row in self.drawn_objects):
            return CrossFilterResult(error=f"no object is drawn on '{source.name}' in the FilterMate dock")
        for name in centroid_targets or []:
            if name not in target_layers or name not in names or name == source_layer:
                return CrossFilterResult(error=f"centroid target not among the targets: {name}")
            if names[name].layer_kind != "vector":
                return CrossFilterResult(error=f"centroid target needs a vector layer: {name}")
        filtered = [name for name in target_layers if name in names and name != source_layer]
        failed = {name: "layer not found" for name in target_layers if name not in names}
        for name in filtered:
            self._active[name] = f"cross:{source_layer}"
        if source.layer_kind == "raster" and filter_source:
            self._active[source_layer] = "selection"  # the source changes, it is not a target
        return CrossFilterResult(filtered=filtered, failed=failed)

    def cross_filter_by_geometry(self, wkt: str, crs: str, target_layers: List[str], predicates: List[str],
                                 buffer: float = 0.0, coverage_min: float = 0.0,
                                 operator: Optional[str] = None) -> CrossFilterResult:
        names = {layer.name for layer in self.layers}
        filtered = [name for name in target_layers if name in names]
        for name in filtered:
            self._active[name] = "cross:geometry"
        return CrossFilterResult(filtered=filtered,
                                 failed={name: "layer not found" for name in target_layers if name not in names},
                                 error=None if filtered else "no filterable target layer")

    def filter_point_clouds(self, layers: List[str], criteria: Dict,
                            operator: Optional[str] = None) -> OperationResult:
        kinds = {layer.name: layer.layer_kind for layer in self.layers}
        done = [name for name in layers if kinds.get(name) == "point_cloud"]
        for name in done:
            self._active[name] = "point_cloud:criteria"
        skipped = {name: "not a point cloud layer" if name in kinds else "layer not found"
                   for name in layers if name not in done}
        return OperationResult(done=done, skipped=skipped, error=None if done else "no point cloud layer to filter")

    def clear_filters(self, layers: List[str]) -> OperationResult:
        done = [name for name in layers if name in self._active]
        for name in done:
            self._active.pop(name, None)
        return OperationResult(done=done, skipped={name: "not filtered" for name in layers if name not in done})

    def export_layers(self, layers: List[str], folder: str, vector_format: str, raster_format: str,
                      point_cloud_format: str, crs: Optional[str] = None, styles: str = "none",
                      single_file: bool = False, zip_archive: bool = False,
                      package_name: str = "export") -> OperationResult:
        extensions = {"vector": ".gpkg", "raster": ".tif", "point_cloud": ".laz"}
        kinds = {layer.name: layer.layer_kind for layer in self.layers}
        found = [name for name in layers if name in kinds]
        tables = {name: name for name in found if single_file and kinds[name] == "vector"}
        prefix = "" if zip_archive else f"{folder}/"
        outputs = {name: f"{prefix}{name}{extensions.get(kinds[name], '')}" for name in found if name not in tables}
        style_files = {name: f"{prefix}{name}.{styles}" for name in outputs if styles != "none"}
        package = (f"{folder}/{package_name}.zip" if zip_archive
                   else f"{folder}/{package_name}.gpkg" if tables else None)
        return OperationResult(done=found, outputs=outputs, package=package, tables=tables, styles=style_files,
                               skipped={name: "layer not found" for name in layers if name not in kinds})

    def get_filter_state(self) -> List[FilteredLayer]:
        by_name = {layer.name: layer for layer in self.layers}
        return [FilteredLayer(layer_id=by_name[name].layer_id, name=name, layer_kind=by_name[name].layer_kind,
                              subset=expression, derived=by_name[name].layer_kind != "vector")
                for name, expression in self._active.items() if name in by_name]

    def _with_active(self, layer: LayerSummary) -> LayerSummary:
        expr = self._active.get(layer.name, layer.active_filter_expression)
        if not expr:
            return layer
        return LayerSummary(
            layer_id=layer.layer_id,
            name=layer.name,
            provider_type=layer.provider_type,
            feature_count=layer.feature_count,
            geometry_type=layer.geometry_type,
            crs_authid=layer.crs_authid,
            has_active_filter=True,
            active_filter_expression=expr,
            layer_kind=layer.layer_kind,
        )
