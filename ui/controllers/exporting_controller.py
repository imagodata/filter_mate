"""
FilterMate Exporting Controller.

Manages exporting tab logic including layer selection,
format configuration, output path, CRS selection,
and export execution (single and batch).

IMPORTANT: Export is INDEPENDENT from "exploring" tab and QGIS selection.
==========================================================================

Export behavior:
- Exports ENTIRE layers (all features visible with current subset)
- WITH subset string: exports only filtered features (respects active filter)
- WITHOUT subset string: exports all features in the layer
- Layers to export are selected via checkboxes in the EXPORTING tab

Export does NOT use:
- exploring tab's current_layer
- exploring tab's selection expression
- QGIS selectedFeatures() or layer selection
- Any data from the filtering process

This design ensures export is a standalone operation that can be performed
independently of any filtering or exploring activity.
"""
from typing import TYPE_CHECKING, Optional, List, Dict, Any, Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import logging

from qgis.PyQt.QtCore import QTimer
from .base_controller import BaseController

# Module logger
logger = logging.getLogger(__name__)


def _is_coverage_layer(layer) -> bool:
    """FilterMate 5: raster and point cloud layers are exported by their own writers."""
    try:
        from ...adapters.qgis.point_cloud_capability import is_coverage_layer
        return bool(is_coverage_layer(layer))
    except Exception:
        return False


if TYPE_CHECKING:
    from filter_mate_dockwidget import FilterMateDockWidget
    from ...filtermate_core.services.filter_service import FilterService
    from ...adapters.qgis.signals.signal_manager import SignalManager


class ExportFormat(Enum):
    """Supported export formats."""
    GEOPACKAGE = "GPKG"
    SHAPEFILE = "ESRI Shapefile"
    GEOJSON = "GeoJSON"
    CSV = "CSV"
    KML = "KML"
    DXF = "DXF"

    @classmethod
    def from_extension(cls, ext: str) -> 'ExportFormat':
        """Get format from file extension."""
        ext_map = {
            '.gpkg': cls.GEOPACKAGE,
            '.shp': cls.SHAPEFILE,
            '.geojson': cls.GEOJSON,
            '.json': cls.GEOJSON,
            '.csv': cls.CSV,
            '.kml': cls.KML,
            '.dxf': cls.DXF,
        }
        return ext_map.get(ext.lower(), cls.GEOPACKAGE)

    @property
    def extension(self) -> str:
        """Get file extension for format."""
        ext_map = {
            ExportFormat.GEOPACKAGE: '.gpkg',
            ExportFormat.SHAPEFILE: '.shp',
            ExportFormat.GEOJSON: '.geojson',
            ExportFormat.CSV: '.csv',
            ExportFormat.KML: '.kml',
            ExportFormat.DXF: '.dxf',
        }
        return ext_map.get(self, '.gpkg')

    @property
    def supports_multiple_layers(self) -> bool:
        """Check if format supports multiple layers in one file."""
        return self in (ExportFormat.GEOPACKAGE, ExportFormat.KML)


class ExportMode(Enum):
    """Export mode options."""
    SINGLE = "single"       # Export one layer
    BATCH = "batch"         # Export multiple layers to separate files
    MERGED = "merged"       # Merge layers into one file (if format supports)


@dataclass
class ExportConfiguration:
    """
    Holds the current export configuration state.

    Immutable representation of an export setup.
    """
    layer_ids: List[str] = field(default_factory=list)
    output_format: ExportFormat = ExportFormat.GEOPACKAGE
    output_path: str = ""
    output_crs: Optional[str] = None  # EPSG code or WKT
    mode: ExportMode = ExportMode.SINGLE
    include_styles: bool = False
    zip_output: bool = False

    def is_valid(self) -> bool:
        """Check if configuration is valid for export."""
        return (
            len(self.layer_ids) > 0 and
            bool(self.output_path)
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "layer_ids": self.layer_ids,
            "output_format": self.output_format.value,
            "output_path": self.output_path,
            "output_crs": self.output_crs,
            "mode": self.mode.value,
            "include_styles": self.include_styles,
            "zip_output": self.zip_output
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ExportConfiguration':
        """Create from dictionary."""
        return cls(
            layer_ids=data.get("layer_ids", []),
            output_format=ExportFormat(data.get("output_format", "GPKG")),
            output_path=data.get("output_path", ""),
            output_crs=data.get("output_crs"),
            mode=ExportMode(data.get("mode", "single")),
            include_styles=data.get("include_styles", False),
            zip_output=data.get("zip_output", False)
        )


@dataclass
class ExportResult:
    """Result of an export operation."""
    success: bool
    exported_files: List[str] = field(default_factory=list)
    failed_layers: List[str] = field(default_factory=list)
    error_message: str = ""
    execution_time_ms: float = 0.0

    @property
    def partial_success(self) -> bool:
        """Check if export was partially successful."""
        return len(self.exported_files) > 0 and len(self.failed_layers) > 0


def _forbidden_web_map(layer) -> bool:
    """A web map whose terms forbid keeping its tiles (OpenStreetMap, Google, Bing): not offered for export."""
    try:
        from ...filtermate_core.domain.stream_copy import forbidden_by
        return layer is not None and layer.providerType().lower() == 'wms' and bool(forbidden_by(layer.source()))
    except Exception:
        return False


class ExportingController(BaseController):
    """
    Controller for the Exporting tab.

    Manages:
    - Layer selection for export
    - Format selection
    - Output path configuration
    - CRS selection
    - Single and batch export execution
    - Style and zip options

    Signals (emitted via callbacks):
    - exportStarted: Export started
    - exportCompleted: Export completed successfully
    - exportError: Export failed
    - exportProgress: Progress update for batch export
    """

    def __init__(
        self,
        dockwidget: 'FilterMateDockWidget',
        filter_service: Optional['FilterService'] = None,
        signal_manager: Optional['SignalManager'] = None
    ):
        """
        Initialize the exporting controller.

        Args:
            dockwidget: Parent dockwidget for UI access
            filter_service: Filter service for business logic
            signal_manager: Centralized signal manager
        """
        super().__init__(dockwidget, filter_service, signal_manager)

        # State
        self._layer_ids: List[str] = []
        self._listed_for: Optional[Dict[str, Any]] = None  # the options of the project whose layers the list shows
        self._output_format: ExportFormat = ExportFormat.GEOPACKAGE
        self._output_path: str = ""
        self._output_crs: Optional[str] = None
        self._export_mode: ExportMode = ExportMode.SINGLE
        self._include_styles: bool = False
        self._zip_output: bool = False

        # Execution state
        self._is_exporting: bool = False
        self._last_result: Optional[ExportResult] = None
        self._export_progress: float = 0.0

        # Callbacks
        self._on_export_started_callbacks: List[Callable[[], None]] = []
        self._on_export_completed_callbacks: List[Callable[[ExportResult], None]] = []
        self._on_progress_callbacks: List[Callable[[float], None]] = []
        self._on_config_changed_callbacks: List[Callable[[ExportConfiguration], None]] = []

    # === Layer Selection ===

    def get_layers_to_export(self) -> List[str]:
        """Get list of layer IDs selected for export."""
        return self._layer_ids.copy()

    def populate_export_combobox(self) -> bool:
        """
        Populate the export layers combobox with available layers.

        v3.1 Sprint 5: Migrated from dockwidget to controller.

        This method:
        - Clears existing items
        - Adds all valid vector layers from PROJECT_LAYERS
        - Handles PostgreSQL and remote layers missing from PROJECT_LAYERS
        - Sets check state based on saved preferences
        - Populates the datatype/format combobox with OGR drivers

        Returns:
            True if population succeeded, False otherwise
        """
        try:
            dockwidget = self._dockwidget
            if not dockwidget:
                return False

            # Check preconditions - v4.0.5: Relaxed check since _on_project_layers_ready sets has_loaded_layers
            if not dockwidget.widgets_initialized:
                logger.warning("populate_export_combobox: widgets not initialized")
                return False

            # v4.0.5: Check PROJECT_LAYERS instead of has_loaded_layers
            # The signal may fire before has_loaded_layers is set by filter_mate_app.py
            if not dockwidget.PROJECT_LAYERS:
                logger.info("populate_export_combobox: PROJECT_LAYERS empty, deferring until projectLayersReady signal")
                return False

            logger.info(f"populate_export_combobox: Starting with {len(dockwidget.PROJECT_LAYERS)} layers in PROJECT_LAYERS")

            # Get saved preferences
            layers_to_export = []
            datatype_to_export = ''

            if dockwidget.project_props.get('EXPORTING', {}).get('HAS_LAYERS_TO_EXPORT'):
                layers_to_export = dockwidget.project_props['EXPORTING']['LAYERS_TO_EXPORT']

            if dockwidget.project_props.get('EXPORTING', {}).get('HAS_DATATYPE_TO_EXPORT'):
                datatype_to_export = dockwidget.project_props['EXPORTING']['DATATYPE_TO_EXPORT']

            # Import required modules
            from qgis.core import QgsVectorLayer, QgsProject
            from qgis.PyQt.QtCore import Qt
            from ...adapters.qgis.source_capability_probe import is_remote_layer
            from ...adapters.qgis.point_cloud_capability import is_untargetable_raster
            from ...infrastructure.utils import geometry_type_to_string
            from ...infrastructure.utils.validation_utils import is_layer_source_available

            try:
                from osgeo import ogr
                ogr_available = True
                logger.debug(f"OGR available: {ogr.GetDriverCount()} drivers")
            except ImportError as e:
                ogr_available = False
                logger.warning(f"OGR not available: {e}. Export formats list will be empty.")

            project = QgsProject.instance()

            # Collect diagnostic info
            qgis_layers = [layer_item for layer_item in project.mapLayers().values() if isinstance(layer_item, QgsVectorLayer)]
            postgres_layers = [layer_item for layer_item in qgis_layers if layer_item.providerType() == 'postgres']
            remote_layers = [layer_item for layer_item in qgis_layers if is_remote_layer(layer_item)]

            # Find layers missing from PROJECT_LAYERS
            # Exclude non-spatial layers: add_project_layer intentionally skips them (isSpatial() = False)
            missing_postgres = [layer_item for layer_item in postgres_layers if layer_item.id() not in dockwidget.PROJECT_LAYERS and layer_item.isSpatial()]
            missing_remote = [layer_item for layer_item in remote_layers if layer_item.id() not in dockwidget.PROJECT_LAYERS and layer_item.isSpatial()]

            if missing_postgres:
                logger.warning(f"populate_export_combobox: {len(missing_postgres)} PostgreSQL layer(s) missing from PROJECT_LAYERS")
                logger.warning(f"Layers in QGIS but NOT in PROJECT_LAYERS: {[layer_item.name() for layer_item in missing_postgres]}")

                # FIX 2026-01-16 v2: Robust automatic addition with retry
                # BYPASS queue system for critical sync + retry after 1s
                if hasattr(dockwidget, 'app') and dockwidget.app:
                    logger.info("🔄 Triggering automatic add_layers for missing PostgreSQL layers...")
                    try:
                        # Reset counter to bypass queue
                        dockwidget.app._pending_add_layers_tasks = 0
                        dockwidget.app.manage_task('add_layers', missing_postgres)

                        # Retry after 1s to ensure completion
                        def retry_add_postgres():
                            still_missing = [layer_item for layer_item in missing_postgres
                                           if layer_item.id() not in dockwidget.PROJECT_LAYERS]
                            if still_missing:
                                logger.warning(f"⚠️ Retrying add_layers for {len(still_missing)} PostgreSQL layers")
                                dockwidget.app._pending_add_layers_tasks = 0
                                dockwidget.app.manage_task('add_layers', still_missing)
                        QTimer.singleShot(1000, retry_add_postgres)
                    except Exception as e:
                        logger.error(f"Failed to auto-add missing layers: {e}")

            if missing_remote:
                logger.warning(f"populate_export_combobox: {len(missing_remote)} remote layer(s) missing from PROJECT_LAYERS")
                logger.warning(f"Remote layers in QGIS but NOT in PROJECT_LAYERS: {[layer_item.name() for layer_item in missing_remote]}")

                # FIX 2026-01-16 v2: Robust automatic addition with retry
                if hasattr(dockwidget, 'app') and dockwidget.app:
                    logger.info("🔄 Triggering automatic add_layers for missing remote layers...")
                    try:
                        # Reset counter to bypass queue
                        dockwidget.app._pending_add_layers_tasks = 0
                        dockwidget.app.manage_task('add_layers', missing_remote)

                        # Retry after 1s to ensure completion
                        def retry_add_remote():
                            still_missing = [layer_item for layer_item in missing_remote
                                           if layer_item.id() not in dockwidget.PROJECT_LAYERS]
                            if still_missing:
                                logger.warning(f"⚠️ Retrying add_layers for {len(still_missing)} remote layers")
                                dockwidget.app._pending_add_layers_tasks = 0
                                dockwidget.app.manage_task('add_layers', still_missing)
                        QTimer.singleShot(1000, retry_add_remote)
                    except Exception as e:
                        logger.error(f"Failed to auto-add missing remote layers: {e}")

            # Clear and populate layers widget
            layers_widget = dockwidget.widgets["EXPORTING"]["LAYERS_TO_EXPORT"]["WIDGET"]
            layers_widget.clear()
            item_index = 0

            # Add layers from PROJECT_LAYERS
            for key in list(dockwidget.PROJECT_LAYERS.keys()):
                if key not in dockwidget.PROJECT_LAYERS or "infos" not in dockwidget.PROJECT_LAYERS[key]:
                    continue

                layer_info = dockwidget.PROJECT_LAYERS[key]["infos"]
                required_keys = ["layer_id", "layer_name", "layer_crs_authid", "layer_geometry_type"]
                if any(k not in layer_info or layer_info[k] is None for k in required_keys):
                    continue

                layer_id = layer_info["layer_id"]
                if is_untargetable_raster(project.mapLayer(layer_id)) or _forbidden_web_map(project.mapLayer(layer_id)):
                    # An ArcGIS MapServer, a GDAL web map: never exported (2026-11-13). A WMS, WMTS or XYZ layer is,
                    # as it draws over the visible map (2026-11-22).
                    continue
                layer_name = layer_info["layer_name"]
                layer_crs_authid = layer_info["layer_crs_authid"]
                geom_type = layer_info["layer_geometry_type"]
                layer_icon = dockwidget.icon_per_geometry_type(geom_type)

                # DIAGNOSTIC: Log geometry type and icon validity
                logger.debug(f"populate_export_combobox: layer='{layer_name}', geom_type='{geom_type}', icon_isNull={layer_icon.isNull() if layer_icon else 'None'}")

                # Validate layer is usable
                layer_obj = project.mapLayer(layer_id)
                if layer_obj and (_is_coverage_layer(layer_obj) or (isinstance(layer_obj, QgsVectorLayer) and is_layer_source_available(layer_obj, require_psycopg2=False))):
                    from ...core.domain.layer_label import layer_label
                    display_name = layer_label(layer_name, layer_crs_authid)
                    item_data = {"layer_id": key, "layer_geometry_type": layer_info["layer_geometry_type"]}
                    layers_widget.addItem(layer_icon, display_name, item_data)
                    item = layers_widget.model().item(item_index)
                    item.setCheckState(Qt.CheckState.Checked if key in layers_to_export else Qt.CheckState.Unchecked)
                    item_index += 1

            # Add missing PostgreSQL layers
            for pg_layer in missing_postgres:
                if pg_layer.isValid() and is_layer_source_available(pg_layer, require_psycopg2=False):
                    from ...core.domain.layer_label import layer_label
                    display_name = layer_label(pg_layer.name(), pg_layer.crs().authid())
                    geom_type_str = geometry_type_to_string(pg_layer)
                    layer_icon = dockwidget.icon_per_geometry_type(geom_type_str)
                    logger.debug(f"populate_export_combobox [PostgreSQL]: layer='{pg_layer.name()}', geom_type='{geom_type_str}', icon_isNull={layer_icon.isNull() if layer_icon else 'None'}")
                    item_data = {"layer_id": pg_layer.id(), "layer_geometry_type": geom_type_str}
                    layers_widget.addItem(layer_icon, display_name, item_data)
                    item = layers_widget.model().item(item_index)
                    item.setCheckState(Qt.CheckState.Checked if pg_layer.id() in layers_to_export else Qt.CheckState.Unchecked)
                    item_index += 1
                    logger.info(f"populate_export_combobox: Added missing PostgreSQL layer '{pg_layer.name()}'")

            # Add missing remote layers
            for remote_layer in missing_remote:
                if remote_layer.isValid() and is_layer_source_available(remote_layer, require_psycopg2=False):
                    from ...core.domain.layer_label import layer_label
                    display_name = layer_label(remote_layer.name(), remote_layer.crs().authid())
                    geom_type_str = geometry_type_to_string(remote_layer)
                    layer_icon = dockwidget.icon_per_geometry_type(geom_type_str)
                    logger.debug(f"populate_export_combobox [Remote]: layer='{remote_layer.name()}', geom_type='{geom_type_str}', icon_isNull={layer_icon.isNull() if layer_icon else 'None'}")
                    item_data = {"layer_id": remote_layer.id(), "layer_geometry_type": geom_type_str}
                    layers_widget.addItem(layer_icon, display_name, item_data)
                    item = layers_widget.model().item(item_index)
                    item.setCheckState(Qt.CheckState.Checked if remote_layer.id() in layers_to_export else Qt.CheckState.Unchecked)
                    item_index += 1
                    logger.info(f"populate_export_combobox: Added missing remote layer '{remote_layer.name()}'")

            logger.info(f"populate_export_combobox: Added {item_index} layers to export combobox")

            # Populate datatype/format combobox — writable vector drivers only
            # (DCAP_CREATE). Read-only drivers like XLS would otherwise fail at
            # export time with an opaque GDAL error.
            if ogr_available:
                from osgeo import gdal
                datatype_widget = dockwidget.widgets["EXPORTING"]["DATATYPE_TO_EXPORT"]["WIDGET"]
                datatype_widget.clear()
                ogr_driver_list = []
                for i in range(ogr.GetDriverCount()):
                    drv = ogr.GetDriver(i)
                    try:
                        meta = drv.GetMetadata_Dict()
                    except Exception:
                        meta = {}
                    if meta.get(gdal.DCAP_CREATE) != 'YES':
                        continue
                    ogr_driver_list.append(drv.GetDescription())
                ogr_driver_list = sorted(ogr_driver_list)
                datatype_widget.addItems(ogr_driver_list)
                logger.info(f"populate_export_combobox: Added {len(ogr_driver_list)} writable export formats")

                if datatype_to_export:
                    idx = datatype_widget.findText(datatype_to_export)
                    datatype_widget.setCurrentIndex(idx if idx >= 0 else datatype_widget.findText('GPKG'))
                else:
                    datatype_widget.setCurrentIndex(datatype_widget.findText('GPKG'))
            else:
                logger.warning("populate_export_combobox: OGR not available, cannot populate export formats")

            return True

        except Exception as e:
            logger.error(f"populate_export_combobox failed: {e}")
            return False

    def refill_export_combobox(self) -> bool:
        """Fill the list again when layers came or left: what was chosen on screen stays.

        A click in the list is saved when the export starts, not before: filled from what is saved, the list lost the
        ticks. A layer it did not have comes as saved; the format shown stays too. Another project was opened (the dock
        took its options): all of it comes as saved.
        """
        from qgis.PyQt.QtCore import Qt
        from .property_controller import _checked_target_ids, _listed_target_ids
        dw = self._dockwidget
        options = dw.project_props.get("EXPORTING")
        exporting = dw.widgets["EXPORTING"]
        layers, formats = exporting["LAYERS_TO_EXPORT"]["WIDGET"], exporting["DATATYPE_TO_EXPORT"]["WIDGET"]
        listed, ticked, shown = set(), set(), None
        if options is not None and options is self._listed_for:
            listed, ticked = set(_listed_target_ids(layers)), set(_checked_target_ids(layers))
            shown = formats.currentText()
        dw.manageSignal(["EXPORTING", "LAYERS_TO_EXPORT"], 'disconnect')
        try:
            filled = self.populate_export_combobox()
            model = layers.model()
            for item in (model.item(row) for row in range(model.rowCount())):
                layer_id = (item.data(Qt.ItemDataRole.UserRole) or {}).get("layer_id")
                if layer_id in listed:
                    item.setCheckState(Qt.CheckState.Checked if layer_id in ticked else Qt.CheckState.Unchecked)
            if shown and formats.findText(shown) >= 0:
                formats.setCurrentIndex(formats.findText(shown))
            if filled:
                self._listed_for = options
            return filled
        finally:
            dw.manageSignal(["EXPORTING", "LAYERS_TO_EXPORT"], 'connect', 'checkedItemsChanged')

    def set_layers_to_export(self, layer_ids: List[str]) -> None:
        """
        Set layers to export.

        Args:
            layer_ids: List of layer IDs to export
        """
        if layer_ids == self._layer_ids:
            return

        self._layer_ids = layer_ids.copy()

        # Update mode based on layer count
        if len(layer_ids) > 1:
            if not self._output_format.supports_multiple_layers:
                self._export_mode = ExportMode.BATCH
        else:
            self._export_mode = ExportMode.SINGLE

        self._notify_config_changed()

    def add_layer(self, layer_id: str) -> None:
        """Add a layer to export list."""
        if layer_id not in self._layer_ids:
            self._layer_ids.append(layer_id)
            self._notify_config_changed()

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer from export list."""
        if layer_id in self._layer_ids:
            self._layer_ids.remove(layer_id)
            self._notify_config_changed()

    def clear_layers(self) -> None:
        """Clear all layers from export list."""
        self._layer_ids.clear()
        self._notify_config_changed()

    def on_layer_selection_changed(self, layer_ids: List[str]) -> None:
        """
        Handle layer selection change from UI.

        Args:
            layer_ids: New list of selected layer IDs
        """
        self.set_layers_to_export(layer_ids)

    # === Format Selection ===

    def get_output_format(self) -> ExportFormat:
        """Get current export format."""
        return self._output_format

    def set_output_format(self, format_value: ExportFormat) -> None:
        """
        Set export format.

        Args:
            format_value: Export format to use
        """
        if format_value == self._output_format:
            return

        self._output_format = format_value

        # Update output path extension if set
        if self._output_path:
            self._update_output_extension()

        # Check if mode is still valid for format
        if len(self._layer_ids) > 1:
            if not format_value.supports_multiple_layers:
                self._export_mode = ExportMode.BATCH
            elif self._export_mode == ExportMode.BATCH:
                # Keep batch mode even if merged is now possible
                pass

        self._notify_config_changed()

    def get_available_formats(self) -> List[ExportFormat]:
        """Get list of available export formats."""
        return list(ExportFormat)

    def on_format_changed(self, format_value: str) -> None:
        """
        Handle format change from UI.

        Args:
            format_value: Format value string
        """
        try:
            export_format = ExportFormat(format_value)
            self.set_output_format(export_format)
        except ValueError:
            pass  # Invalid format, ignore

    # === Output Path ===

    def get_output_path(self) -> str:
        """Get current output path."""
        return self._output_path

    def set_output_path(self, path: str) -> None:
        """
        Set output path.

        Args:
            path: Output file or directory path
        """
        if path == self._output_path:
            return

        self._output_path = path

        # Try to detect format from extension
        if path:
            ext = Path(path).suffix.lower()
            if ext:
                try:
                    detected_format = ExportFormat.from_extension(ext)
                    if detected_format != self._output_format:
                        self._output_format = detected_format
                except ValueError:
                    pass

        self._notify_config_changed()

    def _update_output_extension(self) -> None:
        """Update output path extension to match format."""
        if not self._output_path:
            return

        path = Path(self._output_path)
        new_ext = self._output_format.extension

        if path.suffix.lower() != new_ext:
            self._output_path = str(path.with_suffix(new_ext))

    def on_output_path_changed(self, path: str) -> None:
        """
        Handle output path change from UI.

        Args:
            path: New output path
        """
        self.set_output_path(path)

    # === CRS Selection ===

    def get_output_crs(self) -> Optional[str]:
        """Get current output CRS (EPSG code or WKT)."""
        return self._output_crs

    def set_output_crs(self, crs: Optional[str]) -> None:
        """
        Set output CRS.

        Args:
            crs: CRS as EPSG code (e.g., "EPSG:4326") or WKT, or None for layer CRS
        """
        if crs == self._output_crs:
            return

        self._output_crs = crs
        self._notify_config_changed()

    def on_crs_changed(self, crs_string: str) -> None:
        """
        Handle CRS change from UI.

        Args:
            crs_string: CRS string from selector
        """
        self.set_output_crs(crs_string if crs_string else None)

    # === Export Mode ===

    def get_export_mode(self) -> ExportMode:
        """Get current export mode."""
        return self._export_mode

    def set_export_mode(self, mode: ExportMode) -> None:
        """
        Set export mode.

        Args:
            mode: Export mode
        """
        if mode == self._export_mode:
            return

        # Validate mode is compatible with format
        if mode == ExportMode.MERGED and not self._output_format.supports_multiple_layers:
            return  # Can't merge to shapefile

        self._export_mode = mode
        self._notify_config_changed()

    # === Options ===

    def get_include_styles(self) -> bool:
        """Get whether to include layer styles."""
        return self._include_styles

    def set_include_styles(self, include: bool) -> None:
        """Set whether to include layer styles."""
        if include == self._include_styles:
            return
        self._include_styles = include
        self._notify_config_changed()

    def get_zip_output(self) -> bool:
        """Get whether to zip output."""
        return self._zip_output

    def set_zip_output(self, zip_it: bool) -> None:
        """Set whether to zip output."""
        if zip_it == self._zip_output:
            return
        self._zip_output = zip_it
        self._notify_config_changed()

    # === Configuration ===

    def build_configuration(self) -> ExportConfiguration:
        """
        Build current configuration object.

        Returns:
            Current export configuration
        """
        return ExportConfiguration(
            layer_ids=self._layer_ids.copy(),
            output_format=self._output_format,
            output_path=self._output_path,
            output_crs=self._output_crs,
            mode=self._export_mode,
            include_styles=self._include_styles,
            zip_output=self._zip_output
        )

    def apply_configuration(self, config: ExportConfiguration) -> None:
        """
        Apply a saved configuration.

        Args:
            config: Configuration to apply
        """
        self._layer_ids = config.layer_ids.copy()
        self._output_format = config.output_format
        self._output_path = config.output_path
        self._output_crs = config.output_crs
        self._export_mode = config.mode
        self._include_styles = config.include_styles
        self._zip_output = config.zip_output

        self._notify_config_changed()

    # === Export Execution ===

    def can_export(self) -> bool:
        """
        Check if export can be executed.

        Returns:
            True if configuration is valid for export
        """
        if self._is_exporting:
            return False

        config = self.build_configuration()
        return config.is_valid()

    # NOTE: execute_export()/_execute_single_export/_execute_batch_export
    # were stubs ("Simulate successful export") that wrote no files. They
    # were removed along with their _on_export_success/_on_export_error
    # callback dispatchers — no caller invoked them in production. The live
    # export path goes through pushButton_action_export → FilterEngineTask
    # (task_action='export') → ExportHandler. See export_pipeline_audit
    # 2026-04-30 in MEMORY.md.

    def get_last_result(self) -> Optional[ExportResult]:
        """Get result of last export operation."""
        return self._last_result

    def get_progress(self) -> float:
        """Get current export progress (0.0 to 1.0)."""
        return self._export_progress

    def is_exporting(self) -> bool:
        """Check if export is in progress."""
        return self._is_exporting

    # === Callbacks ===

    def register_export_started_callback(self, callback: Callable[[], None]) -> None:
        """Register callback for export start."""
        if callback not in self._on_export_started_callbacks:
            self._on_export_started_callbacks.append(callback)

    def register_export_completed_callback(self, callback: Callable[[ExportResult], None]) -> None:
        """Register callback for export completion."""
        if callback not in self._on_export_completed_callbacks:
            self._on_export_completed_callbacks.append(callback)

    def register_progress_callback(self, callback: Callable[[float], None]) -> None:
        """Register callback for progress updates."""
        if callback not in self._on_progress_callbacks:
            self._on_progress_callbacks.append(callback)

    def register_config_callback(self, callback: Callable[[ExportConfiguration], None]) -> None:
        """Register callback for configuration changes."""
        if callback not in self._on_config_changed_callbacks:
            self._on_config_changed_callbacks.append(callback)

    def _notify_config_changed(self) -> None:
        """Notify listeners of configuration change."""
        config = self.build_configuration()
        for callback in self._on_config_changed_callbacks:
            try:
                callback(config)
            except Exception:  # nosec B110 - don't let a listener error break config-change notification
                pass

    def _notify_progress(self, progress: float) -> None:
        """Notify listeners of progress update."""
        for callback in self._on_progress_callbacks:
            try:
                callback(progress)
            except Exception:  # nosec B110 - don't let a listener error break progress notification
                pass

    # === Lifecycle ===

    def setup(self) -> None:
        """Initialize the controller."""
        # Connect signals would happen here

    def teardown(self) -> None:
        """Clean up the controller."""
        self._disconnect_all_signals()

        # Clear state
        self._layer_ids.clear()
        self._output_path = ""
        self._output_crs = None

        # Clear callbacks
        self._on_export_started_callbacks.clear()
        self._on_export_completed_callbacks.clear()
        self._on_progress_callbacks.clear()
        self._on_config_changed_callbacks.clear()

    def on_tab_activated(self) -> None:
        """Called when exporting tab becomes active."""
        super().on_tab_activated()

    def on_tab_deactivated(self) -> None:
        """Called when exporting tab becomes inactive."""
        super().on_tab_deactivated()

    # === Reset ===

    def reset(self) -> None:
        """Reset all export configuration."""
        self._layer_ids.clear()
        self._output_format = ExportFormat.GEOPACKAGE
        self._output_path = ""
        self._output_crs = None
        self._export_mode = ExportMode.SINGLE
        self._include_styles = False
        self._zip_output = False
        self._last_result = None

        self._notify_config_changed()

    # === String Representation ===

    def __repr__(self) -> str:
        """String representation for debugging."""
        layers = len(self._layer_ids)
        format_name = self._output_format.value
        path = self._output_path or "not set"

        return (
            "ExportingController("
            f"layers={layers}, "
            f"format={format_name}, "
            f"path={path}, "
            f"exporting={self._is_exporting})"
        )

    # === FIX 2026-01-16: Methods required by integration.py signal handlers ===

    def refresh_layers(self) -> bool:
        """
        Refresh the export layers list.

        Called by integration._on_widgets_initialized() when widgets are ready.
        Delegates to populate_export_combobox().

        Returns:
            True if refresh succeeded, False otherwise
        """
        logger.debug("ExportingController.refresh_layers() called")
        return self.populate_export_combobox()

    def on_task_started(self, task_type: str) -> None:
        """
        Handle task started notification.

        Called by integration._on_launching_task() when an export task starts.
        Can be used to update UI state (disable buttons, show progress).

        Args:
            task_type: Type of task started (e.g., 'export')
        """
        logger.info(f"ExportingController: Task started: {task_type}")
        if task_type == 'export':
            self._is_exporting = True
            # Notify callbacks that export started
            for callback in self._on_export_started_callbacks:
                try:
                    callback()
                except Exception as e:
                    logger.debug(f"Export started callback failed: {e}")

    def on_task_completed(self, task_type: str, success: bool) -> None:
        """
        Handle task completed notification.

        Called when an export task completes.

        Args:
            task_type: Type of task that completed
            success: Whether task succeeded
        """
        logger.info(f"ExportingController: Task completed: {task_type}, success={success}")
        if task_type == 'export':
            self._is_exporting = False
