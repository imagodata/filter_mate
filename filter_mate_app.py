"""
FilterMate Application Orchestrator

.. deprecated:: 3.0.0
    This module is a legacy God Class (5,900+ lines) and will be progressively
    refactored in future versions. New code should use the hexagonal architecture:

    - For filtering logic: filtermate_core/services/filter_service.py
    - For task management: adapters/qgis/tasks/
    - For backend operations: adapters/backends/

    This module is kept for backward compatibility. See docs/architecture.md.
"""

from qgis.PyQt.QtCore import Qt, QTimer, QCoreApplication
from qgis.PyQt.QtWidgets import QMessageBox
from .ui.cursors import CursorLease
import sys
import weakref
try:
    import sip
except ImportError:
    from PyQt6 import sip
from qgis.core import (
    QgsApplication,
    QgsProject,
    QgsVectorLayer
)
# FIX 2026-01-21: Import from correct location (gui in QGIS 3.30+, core in older versions)
try:
    from qgis.gui import QgsMapLayerProxyModel
except ImportError:
    from qgis.core import QgsMapLayerProxyModel
try:
    from .adapters.qgis.point_cloud_capability import (
        get_filterable_layer_types, get_current_layer_combo_filters, exclude_non_analysis_rasters,
        is_unsupported_raster)
except ImportError:
    def get_filterable_layer_types():
        """Vector-only fallback when the point cloud capability module is unavailable."""
        return (QgsVectorLayer,)

    def get_current_layer_combo_filters():
        """No combo filter override when the point cloud capability module is unavailable."""
        return None

    def exclude_non_analysis_rasters(_combo):
        """No provider exclusion when the point cloud capability module is unavailable."""
        return None

    def is_unsupported_raster(_layer):
        """Vector only when the point cloud capability module is unavailable: no raster to exclude."""
        return False
from qgis.utils import iface

import os.path
from .config.config import init_env_vars, ENV_VARS, _get_option_value  # noqa: F401 - ENV_VARS used via global
from .infrastructure.logging.redaction import mask_sensitive_text
from .infrastructure.utils.atomic_io import atomic_json_write
try:
    from .filtermate_core.digest import md5
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.digest import md5

# Core tasks (migrated from modules/tasks/)

# Infrastructure utilities (migrated from modules/appUtils)
from .infrastructure.utils import (
    POSTGRESQL_AVAILABLE,
    is_filtermate_temp_layer_id,
    is_layer_source_available,
)
from .infrastructure.perf_timer import perf_mark_start, perf_mark_end, perf_elapsed_ms
from .infrastructure.field_utils import cleanup_corrupted_layer_filters
from .infrastructure.utils.type_utils import return_typed_value
from .infrastructure.feedback import (
    show_backend_info, show_success_with_backend,
    show_info, show_success, show_warning, show_error
)
from .core.services.history_service import HistoryService
from .core.services.favorites_service import FavoritesService
from .core.services.favorites_migration_service import FavoritesMigrationService

# Config helpers (migrated to config/)
from .config.config import get_optimization_thresholds

# Object safety utilities (migrated to infrastructure/utils/)
from .infrastructure.utils import (
    is_sip_deleted, is_layer_valid as is_valid_layer, is_qgis_alive
)
from .infrastructure.logging import get_app_logger

# Get FilterMate logger BEFORE importing hexagonal services
logger = get_app_logger()

# v3.0: Hexagonal architecture services bridge
# Provides access to new architecture while maintaining backward compatibility
HEXAGONAL_AVAILABLE = False
# The one construction of the parameters of a native filter task (no QGIS import: never in the way)
from .adapters.native_filter.parameters import (  # noqa: E402
    NOT_LAUNCHED_BUSY, NOT_LAUNCHED_CLOSING, NOT_LAUNCHED_EDITS, NOT_LAUNCHED_GONE, build_filter_task_parameters,
    with_features,
)
from .adapters.native_filter.choice import REFUSED_KEEPS_NOTHING, features_matching  # noqa: E402
from .adapters.project_identity import loop_level  # noqa: E402

try:
    logger.debug("Loading hexagonal services...")
    from .adapters.app_bridge import (
        initialize_services as _init_hexagonal_services,
        cleanup_services as _cleanup_hexagonal_services,
        is_initialized as _hexagonal_initialized,
        get_filter_service,
        get_history_service,
        get_expression_service,
        validate_expression,
        parse_expression,
    )
    logger.debug("✓ app_bridge")
    from .adapters.task_builder import TaskParameterBuilder  # v4.0: Task parameter extraction
    logger.debug("✓ task_builder")
    from .core.services.layer_lifecycle_service import (  # v4.0: Layer lifecycle extraction
        LayerLifecycleService,
        LayerLifecycleConfig
    )
    logger.debug("✓ layer_lifecycle_service")
    from .core.services.task_management_service import (  # v4.0: Task management extraction
        TaskManagementService,
        TaskManagementConfig,
        hold_until_over
    )
    logger.debug("✓ task_management_service")
    from .adapters.undo_redo_handler import UndoRedoHandler  # v4.0: Undo/Redo extraction
    logger.debug("✓ undo_redo_handler")
    from .adapters.database_manager import DatabaseManager  # v4.0: Database operations extraction
    logger.debug("✓ database_manager")
    from .adapters.variables_manager import VariablesPersistenceManager  # v4.0: Variables persistence extraction
    logger.debug("✓ variables_manager")
    from .core.services.task_orchestrator import TaskOrchestrator  # v4.1: Task orchestration extraction
    logger.debug("✓ task_orchestrator")
    from .adapters.filter_result_handler import FilterResultHandler  # v4.3: Filter result handling extraction
    logger.debug("✓ filter_result_handler")
    from .core.services.app_initializer import AppInitializer  # v4.4: App initialization extraction
    logger.debug("✓ app_initializer")
    from .core.services.datasource_manager import DatasourceManager
    logger.debug("✓ datasource_manager")
    from .core.services.filter_config_builder import LayerFilterBuilder
    logger.debug("✓ layer_filter_builder (via filter_config_builder)")
    from .adapters.layer_refresh_manager import LayerRefreshManager
    logger.debug("✓ layer_refresh_manager")
    from .adapters.layer_task_completion_handler import LayerTaskCompletionHandler
    logger.debug("✓ layer_task_completion_handler")
    from .adapters.layer_validator import LayerValidator
    logger.debug("✓ layer_validator")
    from .core.services.filter_application_service import FilterApplicationService
    logger.debug("✓ filter_application_service")
    HEXAGONAL_AVAILABLE = True
    logger.debug("All hexagonal services loaded successfully")
except ImportError as e:
    import traceback
    logger.error(f"Failed to import hexagonal services: {e}")
    logger.error(f"Traceback: {traceback.format_exc()}")
    HEXAGONAL_AVAILABLE = False
    TaskParameterBuilder = LayerRefreshManager = LayerTaskCompletionHandler = None
    LayerLifecycleService = LayerLifecycleConfig = TaskManagementService = TaskManagementConfig = None
    UndoRedoHandler = DatabaseManager = VariablesPersistenceManager = TaskOrchestrator = None
    FilterResultHandler = AppInitializer = DatasourceManager = LayerFilterBuilder = None
    LayerValidator = FilterApplicationService = None
    def _init_hexagonal_services(config=None): pass
    def _cleanup_hexagonal_services(): pass
    def _hexagonal_initialized(): return False
    def hold_until_over(task): pass
    get_filter_service = get_history_service = get_expression_service = validate_expression = parse_expression = None

# Logger already initialized before hexagonal imports (line 78)

# Feedback level control
try:
    from .config.feedback_config import should_show_message
except ImportError:
    def should_show_message(category): return True


def safe_show_message(level, title, message):
    """Safely show a message in QGIS interface, catching RuntimeError if interface is destroyed."""
    try:
        mb = iface.messageBar()
        {'success': mb.pushSuccess, 'info': mb.pushInfo, 'warning': mb.pushWarning, 'critical': mb.pushCritical}.get(level, mb.pushInfo)(title, message)
        return True
    except (RuntimeError, AttributeError): return False


MESSAGE_TASKS_CATEGORIES = {'filter': 'FilterLayers', 'unfilter': 'FilterLayers', 'reset': 'FilterLayers', 'export': 'ExportLayers',
    'add_layers': 'ManageLayers', 'remove_layers': 'ManageLayers', 'remove_all_layers': 'ManageLayers',
    'new_project': 'ManageLayers', 'project_read': 'ManageLayers', 'reload_layers': 'ManageLayers'}

STABILITY_CONSTANTS = {
    'MAX_ADD_LAYERS_QUEUE': 50, 'FLAG_TIMEOUT_MS': 30000, 'LAYER_RETRY_DELAY_MS': 500,
    'LAYER_RETRY_SLOW_DELAY_MS': 30000,
    'UI_REFRESH_DELAY_MS': 300, 'PROJECT_LOAD_DELAY_MS': 2500, 'PROJECT_CHANGE_CLEANUP_DELAY_MS': 300,
    'PROJECT_CHANGE_REINIT_DELAY_MS': 500, 'MAX_RETRIES': 10, 'SIGNAL_DEBOUNCE_MS': 150,
    'POSTGRESQL_EXTRA_DELAY_MS': 1000, 'SPATIALITE_STABILIZATION_MS': 200}


# PERF 2026-09-12: the canvas stays frozen while a filter task runs (see
# FilterMateApp._freeze_canvas_for_task); this watchdog thaws it if neither
# taskCompleted nor taskTerminated ever fires.
CANVAS_FREEZE_WATCHDOG_MS = 600000


def _api_operation_running():
    """Whether a FilterMate API operation (adapters.public_api.operations) is running.

    An operation runs only from that module once loaded: while it is not, none
    runs. Importing it here compiled about 1 100 lines on the GUI thread at the
    first Filter click (2026-10-20: up to seconds on a loaded host).
    """
    package = __name__.rpartition('.')[0]
    operations = sys.modules.get(package + '.adapters.public_api.operations')
    return bool(getattr(operations, '_RUNNING', None))


def _panel_pass_running():
    """Whether a pass of a custom panel is under way (adapters.modules.runner), read only once that module is loaded.

    A pass leaves FILTERING's layers in its own state until it ends or puts them back: a Filter, Unfilter or Reset
    started meanwhile would build on that state, and read the history rows of the pass.
    """
    package = __name__.rpartition('.')[0]
    runner = sys.modules.get(package + '.adapters.modules.runner')
    return bool(runner is not None and runner.pass_running())


def _refuse_during_panel_pass(task_name):
    """Warn and return True when ``task_name`` must wait for the pass of a panel to end."""
    if task_name in ('filter', 'unfilter', 'reset') and _panel_pass_running():
        show_warning(QCoreApplication.translate("Modules", "Wait for filtering to finish."))
        return True
    return False


class FilterMateApp:
    """
    FilterMate Application Orchestrator (Legacy).

    .. deprecated:: 3.0.0
        This class is a legacy God Class (~2,400 lines) being progressively
        refactored to hexagonal architecture. For new code, use:

        - ``filtermate_core/services/filter_service.py`` for filtering logic
        - ``adapters/qgis/tasks/`` for task management
        - ``adapters/backends/`` for backend operations
        - ``core/tasks/filter_task.py`` for async filtering

    This class coordinates between the UI (FilterMateDockWidget) and the
    business logic. It manages layer state, task execution, and QGIS signals.

    Attributes:
        PROJECT_LAYERS (Dict[str, dict]): Cache of layer properties by layer ID.
            Keys are layer IDs, values contain layer metadata and filter state.
        CONFIG_DATA (dict): Plugin configuration loaded from config.json.
        dockwidget (FilterMateDockWidget): Reference to the main UI widget.

    Example:
        >>> app = FilterMateApp(iface, dockwidget)
        >>> app.manage_task('filter', parameters)

    See Also:
        - docs/ARCHITECTURE.md for the hexagonal architecture overview
        - core/services/ for the new service layer
    """

    PROJECT_LAYERS = {}

    def _get_layer_lifecycle_service(self):
        """Get or create LayerLifecycleService instance (lazy initialization)."""
        if not hasattr(self, '_lifecycle_service') or self._lifecycle_service is None:
            if LayerLifecycleService:
                config = LayerLifecycleConfig(
                    postgresql_temp_schema=self.app_postgresql_temp_schema if hasattr(self, 'app_postgresql_temp_schema') else 'public',
                    auto_cleanup_enabled=True
                )
                self._lifecycle_service = LayerLifecycleService(config)
            else:
                self._lifecycle_service = None
        return self._lifecycle_service

    def _get_task_management_service(self):
        """Get or create TaskManagementService instance (lazy initialization)."""
        if not hasattr(self, '_task_mgmt_service') or self._task_mgmt_service is None:
            if TaskManagementService:
                config = TaskManagementConfig()
                self._task_mgmt_service = TaskManagementService(config)
            else:
                self._task_mgmt_service = None
        return self._task_mgmt_service

    def _get_task_builder(self):
        """Get TaskParameterBuilder instance if available."""
        if TaskParameterBuilder and self.dockwidget:
            return TaskParameterBuilder(dockwidget=self.dockwidget, project_layers=self.PROJECT_LAYERS, config_data=self.CONFIG_DATA)
        return None

    def _filter_usable_layers(self, layers):
        """Return only valid vector layers with available sources."""
        service = self._get_layer_lifecycle_service()
        if service: return service.filter_usable_layers(layers, POSTGRESQL_AVAILABLE)
        # Fallback: admit supported rasters, including rendered colour sources.
        filterable_types = get_filterable_layer_types() or (QgsVectorLayer,)
        return [layer_item for layer_item in layers if isinstance(layer_item, filterable_types)
                and not is_unsupported_raster(layer_item) and layer_item.isValid() and is_layer_source_available(layer_item)]

    def _on_layers_added(self, layers):
        """Signal handler for layersAdded: accumulate layers and process as single batch."""
        if getattr(self, '_unloading', False):
            return
        # A real addition starts a new lifecycle after removeAllMapLayers().
        self._removing_all_layers = False
        # Accumulate layers during startup burst
        if not hasattr(self, '_pending_added_layers'):
            self._pending_added_layers = []

        self._pending_added_layers.extend(layers)

        # Cancel existing timer if running
        if hasattr(self, '_layers_added_timer') and self._layers_added_timer.isActive():
            self._layers_added_timer.stop()

        # Start/restart accumulation timer (500ms to batch all layersAdded signals)
        self._layers_added_timer = QTimer()
        self._layers_added_timer.setSingleShot(True)
        weak_self = weakref.ref(self)
        self._layers_added_timer.timeout.connect(
            lambda: (s := weak_self()) and s._process_pending_added_layers()
        )
        self._layers_added_timer.start(500)

    @staticmethod
    def _still_in_project(layer) -> bool:
        """Whether ``layer`` is alive and still in the project (by its id: a wrapper is not always the same object)."""
        if layer is None or is_sip_deleted(layer):
            return False
        try:
            return QgsProject.instance().mapLayer(layer.id()) is not None
        except RuntimeError:
            return False

    def _process_pending_added_layers(self):
        """Process all accumulated layers as a single batch."""
        if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
            return
        if not hasattr(self, '_pending_added_layers') or not self._pending_added_layers:
            return

        layers = self._pending_added_layers
        self._pending_added_layers = []
        # A layer added then removed within the 500 ms (the undo of an agent turn that a layer refused takes back the
        # layers it had just brought back): deleted, or no longer this object in the project. Reading it would raise.
        layers = [layer_item for layer_item in layers if self._still_in_project(layer_item)]
        if not layers:
            return

        import time
        self._last_layer_change_timestamp = time.time() * 1000
        self._check_and_reset_stale_flags()

        # Identify PostgreSQL layers
        all_postgres = [layer_item for layer_item in layers if isinstance(layer_item, QgsVectorLayer) and layer_item.providerType() == 'postgres']
        if all_postgres and not POSTGRESQL_AVAILABLE:
            names = ', '.join([layer_item.name() for layer_item in all_postgres[:3]]) + (" (+{0} more)".format(len(all_postgres) - 3) if len(all_postgres) > 3 else "")
            show_warning(QCoreApplication.translate("FilterMateApp", "PostgreSQL layers detected ({0}) but psycopg2 is not installed.").format(names))
            logger.warning(f"FilterMate: Cannot use {len(all_postgres)} PostgreSQL layer(s) - psycopg2 not available")

        filtered = self._filter_usable_layers(layers)
        postgres_pending = [layer_item for layer_item in all_postgres if layer_item.id() not in [f.id() for f in filtered] and not is_sip_deleted(layer_item)]

        if not filtered and not postgres_pending:
            logger.info("FilterMate: Ignoring layersAdded (no usable layers)"); return

        # Delegate PostgreSQL cleanup/retry to LayerLifecycleService
        service = self._get_layer_lifecycle_service()
        if service and (postgres_to_validate := [layer_item for layer_item in filtered if layer_item.providerType() == 'postgres']):
            service.validate_and_cleanup_postgres_layers_on_add(postgres_to_validate)

        if filtered: self.manage_task('add_layers', filtered)

        if postgres_pending and service:
            service.schedule_postgres_layer_retry(postgres_pending, self.PROJECT_LAYERS,
                                                 lambda layers: self.manage_task('add_layers', layers),
                                                 STABILITY_CONSTANTS)

    def cleanup(self):
        """Clean up plugin resources on unload or reload. Delegates to LayerLifecycleService."""
        if getattr(self, '_unloading', False):
            return
        if getattr(self, '_saved_file', None):  # saved under another name, and unloaded at once
            self._follow_in_database()
        self._unloading = True
        question = getattr(self, '_layer_settings_question', None)
        if question is not None:  # no question after the unload, the project's signals released
            question.teardown()
        # 2026-10-17: _disconnect_all_signals had no caller: the project kept calling the slots
        # of an unloaded instance (layer additions / removals, saves on fileNameChanged).
        self._disconnect_all_signals()
        # the project no longer calls the favorites (its next closing reached the widgets of this panel)
        if getattr(self, 'favorites_manager', None) is not None:  # an app whose construction failed has none
            self.favorites_manager.teardown()
        if getattr(self, '_legend_counts', None) is not None:
            self._legend_counts.teardown()
            self._legend_counts = None
        if getattr(self, '_key_verdicts', None) is not None:
            self._key_verdicts.teardown()
            self._key_verdicts = None
        self._stop_pending_layer_additions()
        self._safe_cancel_all_tasks()
        service = self._get_task_management_service()
        if service:
            service.keep_layers_after_unload()
        # A filter task just canceled ends later (its run() returns at the next check): its
        # completion does nothing once unloading, the canvas it froze is thawed now.
        frozen_token = getattr(self, '_canvas_frozen_token', None)
        if frozen_token is not None:
            self._unfreeze_canvas_after_task(frozen_token)
        service = self._get_layer_lifecycle_service()
        if service:
            # 2026-12-28: dropping objects in the database of the user is off unless the profile turns it on; the
            # switch of the session can only turn it off
            option = (ENV_VARS.get("CONFIG_DATA") or {}).get("APP", {}).get("OPTIONS", {}).get(
                "POSTGRESQL_DROP_SESSION_VIEWS_ON_CLOSE")
            auto_cleanup_enabled = (isinstance(option, dict) and option.get("value") is True
                                    and getattr(self.dockwidget, '_pg_auto_cleanup_enabled', True))
            service.cleanup(session_id=self.session_id, temp_schema=self.app_postgresql_temp_schema,
                          project_layers=self.PROJECT_LAYERS, dockwidget=self.dockwidget,
                          auto_cleanup_enabled=auto_cleanup_enabled, postgresql_available=POSTGRESQL_AVAILABLE,
                          db_file_path=self.db_file_path)
        self.PROJECT_LAYERS.clear(); self.project_datasources.clear()
        if HEXAGONAL_AVAILABLE:
            try: _cleanup_hexagonal_services()
            except Exception as e: logger.debug(f"Hexagonal services cleanup (expected during shutdown): {e}")

    def get_all_cache_stats(self):
        """
        Get statistics for all registered caches.

        Returns dictionary mapping cache names to their statistics.
        Useful for monitoring cache performance and debugging.

        Returns:
            dict: Cache name -> CacheStats mapping

        Example:
            >>> stats = app.get_all_cache_stats()
            >>> for cache_name, cache_stats in stats.items():
            ...     print(f"{cache_name}: {cache_stats.hits} hits, {cache_stats.misses} misses")
        """
        try:
            from .infrastructure.cache.cache_manager import CacheManager

            manager = CacheManager.get_instance()
            all_stats = manager.get_stats()

            logger.debug(f"Retrieved stats for {len(all_stats)} caches")
            return all_stats

        except Exception as e:
            logger.warning(f"Failed to get cache stats: {e}")
            return {}

    def clear_all_caches(self):
        """
        Clear all registered caches.

        Useful for debugging or when memory needs to be freed.
        All caches registered in CacheManager will be cleared.

        Returns:
            int: Number of caches cleared

        Example:
            >>> cleared_count = app.clear_all_caches()
            >>> print(f"Cleared {cleared_count} caches")
        """
        try:
            from .infrastructure.cache.cache_manager import CacheManager

            manager = CacheManager.get_instance()
            cleared_count = manager.clear_all_caches()

            logger.info(f"✅ Cleared {cleared_count} caches via CacheManager")

            # Also push feedback to user (verbose only)
            from qgis.utils import iface
            if iface and should_show_message('info'):
                iface.messageBar().pushSuccess(
                    "FilterMate",
                    QCoreApplication.translate("FilterMateApp", "Cleared {0} caches").format(cleared_count)
                )

            return cleared_count

        except Exception as e:
            logger.error(f"Failed to clear caches: {e}")
            return 0

    def _cleanup_postgresql_session_views(self):
        """Clean up all PostgreSQL materialized views created by this session."""
        service = self._get_layer_lifecycle_service()
        if service:
            service.cleanup_postgresql_session_views(
                session_id=self.session_id, temp_schema=self.app_postgresql_temp_schema,
                db_file_path=self.db_file_path, postgresql_available=POSTGRESQL_AVAILABLE
            )

    def __init__(self, plugin_dir):
        """v4.0 Sprint 16: Initialize FilterMate app with managers, services, and state."""
        self.iface, self.dockwidget, self.flags, self.plugin_dir = iface, None, {}, plugin_dir
        self.appTasks = {
            "filter": None, "unfilter": None, "reset": None, "export": None,
            "add_layers": None, "remove_layers": None, "remove_all_layers": None,
            "new_project": None, "project_read": None
        }

        def _tr(msg):
            return QCoreApplication.translate('FilterMateApp', msg)

        self.tasks_descriptions = {
            'filter': _tr('Filtering data'),
            'unfilter': _tr('Unfiltering data'),
            'reset': _tr('Reseting data'),
            'export': _tr('Exporting data'),
            'undo': _tr('Undo filter'),
            'redo': _tr('Redo filter'),
            'add_layers': _tr('Adding layers'),
            'remove_layers': _tr('Removing layers'),
            'remove_all_layers': _tr('Removing all layers'),
            'new_project': _tr('New project'),
            'project_read': _tr('Existing project loaded'),
            'reload_layers': _tr('Reloading layers'),
        }

        history_max_size = self._get_history_max_size_from_config()

        # PostgreSQL availability log (was below, moved up so the hexagonal
        # init block can see it before we read it).
        if POSTGRESQL_AVAILABLE:
            logger.info("FilterMate: PostgreSQL support enabled (psycopg2 available)")
        else:
            logger.warning(
                "FilterMate: PostgreSQL support DISABLED - psycopg2 not installed. "
                "Plugin will work with local files (Shapefile, GeoPackage, Spatialite) only. "
                "For PostgreSQL layers, install psycopg2."
            )

        # M4 (#41) — Initialize hexagonal services FIRST so the bridge's
        # HistoryService is available before legacy code instantiates its
        # own. Pre-fix, line 407 created a second HistoryService instance
        # that was invisible to anything reading via get_history_service()
        # (FilterMatePublicAPI), splitting undo/redo state.
        if HEXAGONAL_AVAILABLE:
            try:
                _init_hexagonal_services({
                    'history': {'max_depth': history_max_size},
                    'backends': {'postgresql_available': POSTGRESQL_AVAILABLE}
                })
                logger.debug("FilterMate: Hexagonal architecture services initialized")
            except Exception as e:
                logger.warning(f"FilterMate: Hexagonal services initialization failed: {e}")

        # History & Favorites — share the bridge's HistoryService when
        # available so undo/redo state stays consistent across legacy +
        # PublicAPI consumers.
        self.history_manager = None
        if HEXAGONAL_AVAILABLE:
            try:
                from .adapters.app_bridge import get_history_service, is_initialized as _hex_initialized
                if _hex_initialized():
                    self.history_manager = get_history_service()
                    logger.debug("FilterMate: HistoryService reused from app_bridge (single source)")
            except Exception as e:
                logger.debug(f"FilterMate: app_bridge HistoryService unavailable: {e}")
        if self.history_manager is None:
            self.history_manager = HistoryService(max_depth=history_max_size)
            logger.info(f"FilterMate: HistoryService initialized for undo/redo functionality (max_depth={history_max_size})")
        self._undo_redo_handler = UndoRedoHandler(self.history_manager, lambda: self.PROJECT_LAYERS, lambda: self.PROJECT, lambda: self.iface,
                                                   self._refresh_layers_and_canvas, lambda t, m: iface.messageBar().pushWarning(t, m)) if HEXAGONAL_AVAILABLE and UndoRedoHandler else None
        if self._undo_redo_handler:
            logger.debug("FilterMate: UndoRedoHandler initialized (v4.0 migration)")
        self.favorites_manager = FavoritesService()
        # A favorite made while no project is bound (Project > Close) binds the project on screen first
        self.favorites_manager.set_bind_callback(self.ensure_project_bound)
        self.favorites_manager.set_saved_elsewhere_callback(self._saved_elsewhere)
        logger.info(f"FilterMate: FavoritesService initialized ({self.favorites_manager.count} favorites)")

        # The class counts of the Layers panel follow the filters set (adapters/qgis/legend_counts.py)
        self._legend_counts = None
        try:
            from .adapters.qgis.legend_counts import LegendCounts
            self._legend_counts = LegendCounts(lambda: self.iface.layerTreeView() if self.iface is not None else None)
        except Exception as e:  # the legend keeps the counts QGIS made
            logger.debug(f"FilterMate: legend counts not followed: {e}")

        # A key proven unique is proven again once the data of its layer changed (adapters/qgis/key_verdicts.py)
        self._key_verdicts = None
        try:
            from .adapters.qgis.key_verdicts import KeyVerdicts
            self._key_verdicts = KeyVerdicts()
        except Exception as e:  # the keys stay as they were proven
            logger.warning(f"FilterMate: changes of the layers not followed for their keys: {e}")

        # v4.0.7: FavoritesMigrationService for orphan favorites handling
        self._favorites_migration_service = FavoritesMigrationService()
        logger.debug("FilterMate: FavoritesMigrationService initialized")

        # v4.0.1: Initialize BackendRegistry for hexagonal architecture compliance
        self._backend_registry = None
        try:
            from .adapters.backend_registry import BackendRegistry
            self._backend_registry = BackendRegistry()
            logger.info(f"FilterMate: BackendRegistry initialized (postgresql_available: {self._backend_registry.postgresql_available})")
        except Exception as e:
            logger.warning(f"FilterMate: BackendRegistry not available: {e}")

        init_env_vars()

        global ENV_VARS
        self.CONFIG_DATA = ENV_VARS["CONFIG_DATA"]
        self._init_feedback_level()
        self.PROJECT = ENV_VARS["PROJECT"]
        self.MapLayerStore, self.db_name = self.PROJECT.layerStore(), 'filterMate_db.sqlite'
        self.db_file_path = os.path.normpath(ENV_VARS["PLUGIN_CONFIG_DIRECTORY"] + os.sep + self.db_name)
        self.project_file_name, self.project_file_path, self.project_uuid = os.path.basename(self.PROJECT.absoluteFilePath()), self.PROJECT.absolutePath(), ''

        # DatabaseManager & VariablesPersistenceManager
        self._database_manager = DatabaseManager(ENV_VARS["PLUGIN_CONFIG_DIRECTORY"], self.PROJECT) if HEXAGONAL_AVAILABLE and DatabaseManager else None
        if self._database_manager:
            logger.debug("FilterMate: DatabaseManager initialized (v4.0 migration)")
        self._variables_manager = VariablesPersistenceManager(
            self.get_spatialite_connection, lambda: self.project_uuid,  # None while no project is bound: nothing written
            lambda: self.PROJECT_LAYERS, return_typed_value,
            lambda layer_id: (
                self._cancel_layer_tasks(layer_id)
                if hasattr(self, 'dockwidget') and self.dockwidget else None
            ),
            lambda: (
                hasattr(self, 'dockwidget') and self.dockwidget
                and getattr(self.dockwidget, '_updating_current_layer', False)
            )
        ) if HEXAGONAL_AVAILABLE and VariablesPersistenceManager else None
        if self._variables_manager:
            logger.debug("FilterMate: VariablesPersistenceManager initialized (v4.0 migration)")

        # « Save as »: where the project was saved, the favorites it had and the stamp of the file, until it is followed
        # (_follow_saved_file); and the same of each file saved since: another extension may write one aside
        self._saved_file, self._saved_since = None, {}
        self._wrote = {}  # {identity of a file: how many times the project on screen was saved there}, until followed
        self.saved_before = None  # [SavedCopy]: saved under another name before FilterMate was opened (filter_mate.py)
        self.PROJECT.projectSaved.connect(self._on_project_saved)
        self.PROJECT.projectSaved.connect(self._note_saved_views)
        self.PROJECT.fileNameChanged.connect(self._on_project_named)

        # Session & Flags
        self.project_datasources, self.app_postgresql_temp_schema, self.app_postgresql_temp_schema_setted = {}, 'filter_mate_temp', False
        import time
        self.session_id = md5(f"{time.time()}_{os.getpid()}_{id(self)}".encode()).hexdigest()[:8]
        self._signals_connected = self._dockwidget_signals_connected = self._loading_new_project = self._initializing_project = self._processing_queue = self._widgets_ready = False
        self._loading_new_project_timestamp = self._initializing_project_timestamp = self._last_layer_change_timestamp = self._pending_add_layers_tasks = 0
        self._add_layers_queue = []
        self._layer_recoveries = 0  # add_layers started again on a project of which no layer is known
        self._leaving_layer_ids = []  # announced by QGIS as removed, not given to a task yet
        self._removing_layer_ids = set()  # announced by QGIS as removed, still in the project
        self.PROJECT_LAYERS = {}

        # Managers v4.1-4.7
        self._task_orchestrator = TaskOrchestrator(lambda: self.dockwidget, lambda: self.PROJECT_LAYERS, lambda: self.CONFIG_DATA, lambda: self.PROJECT,
                                                    self._check_and_reset_stale_flags, self._set_loading_flag, self._set_initializing_flag, self.get_task_parameters,
                                                    self._execute_filter_task, self._execute_layer_task, self.handle_undo, self.handle_redo, self.force_reload_layers,
                                                    self._handle_remove_all_layers, self._handle_project_initialization) if HEXAGONAL_AVAILABLE and TaskOrchestrator else None
        if self._task_orchestrator:
            logger.debug("FilterMate: TaskOrchestrator initialized (v4.1 migration)")
        self._filter_result_handler = FilterResultHandler(self._refresh_layers_and_canvas, self._push_filter_to_history, self._clear_filter_history, self.update_undo_redo_buttons,
                                                           lambda: self.PROJECT_LAYERS, lambda: self.dockwidget, lambda: self.iface) if HEXAGONAL_AVAILABLE and FilterResultHandler else None
        if self._filter_result_handler:
            logger.debug("FilterMate: FilterResultHandler initialized (v4.3 migration)")
        self._app_initializer = AppInitializer(self.init_filterMate_db, self.get_spatialite_connection, cleanup_corrupted_layer_filters, self._filter_usable_layers, self.manage_task,
                                                lambda: self.PROJECT_LAYERS, lambda: self.CONFIG_DATA, lambda: self.PROJECT, lambda: self.plugin_dir, self._get_dock_position, lambda: self.iface,
                                                lambda: self.dockwidget, lambda dw: setattr(self, 'dockwidget', dw), lambda: self._task_orchestrator, lambda: self.favorites_manager,
                                                lambda: self._signals_connected, lambda val: setattr(self, '_signals_connected', val), lambda: self._dockwidget_signals_connected,
                                                lambda val: setattr(self, '_dockwidget_signals_connected', val), lambda: self.MapLayerStore, lambda mls: setattr(self, 'MapLayerStore', mls),
                                                self._on_widgets_initialized, self._on_layers_added, self.update_undo_redo_buttons, self.save_variables_from_layer,
                                                self.remove_variables_from_layer, self.save_project_variables,
                                                connect_layer_store_signals_callback=self._connect_layer_store_signals) if HEXAGONAL_AVAILABLE and AppInitializer else None
        if self._app_initializer:
            logger.debug("FilterMate: AppInitializer initialized (v4.4 migration)")

        # v4.5: Initialize DatasourceManager (extracted from FilterMateApp datasource methods)
        if HEXAGONAL_AVAILABLE and DatasourceManager:
            self._datasource_manager = DatasourceManager(
                get_project_callback=lambda: self.PROJECT,
                get_iface_callback=lambda: self.iface,
                get_config_data_callback=lambda: self.CONFIG_DATA,
                set_config_data_callback=lambda cd: setattr(self, 'CONFIG_DATA', cd),
                get_db_file_path_callback=lambda: self.db_file_path,
                get_temp_schema_callback=lambda: self.app_postgresql_temp_schema,
                show_error_callback=lambda msg: show_error(msg),
                show_warning_callback=lambda msg: show_warning(msg)
            )
            logger.debug("FilterMate: DatasourceManager initialized (v4.5 migration)")
        else:
            self._datasource_manager = None

        # v4.7: Initialize LayerRefreshManager (extracted from _refresh_layers_and_canvas)
        if HEXAGONAL_AVAILABLE and LayerRefreshManager:
            self._layer_refresh_manager = LayerRefreshManager(
                get_iface=lambda: self.iface,
                stabilization_ms=STABILITY_CONSTANTS.get('SPATIALITE_STABILIZATION_MS', 200),
                update_extents_threshold=get_optimization_thresholds(ENV_VARS).get('update_extents_threshold', 50000)
            )
            logger.debug("FilterMate: LayerRefreshManager initialized (v4.7 migration)")
        else:
            self._layer_refresh_manager = None

        # v4.7: Initialize LayerTaskCompletionHandler (extracted from layer_management_engine_task_completed)
        if HEXAGONAL_AVAILABLE and LayerTaskCompletionHandler:
            self._layer_task_completion_handler = LayerTaskCompletionHandler(
                get_spatialite_connection=self.get_spatialite_connection,
                get_project_uuid=lambda: self.project_uuid,
                get_project=lambda: self.PROJECT,
                get_dockwidget=lambda: self.dockwidget,
                get_project_layers=lambda: self.PROJECT_LAYERS,
                set_project_layers=lambda pl: setattr(self, 'PROJECT_LAYERS', pl),
                get_history_manager=lambda: self.history_manager,
                save_project_variables_callback=self.save_project_variables,
                update_datasource_callback=self.update_datasource,
                get_env_vars=lambda: ENV_VARS,
                warm_query_cache_callback=self._warm_query_cache_for_layers if hasattr(self, '_warm_query_cache_for_layers') else None,
                process_add_layers_queue_callback=self._process_add_layers_queue if hasattr(self, '_process_add_layers_queue') else None,
                refresh_ui_after_project_load_callback=self._refresh_ui_after_project_load if hasattr(self, '_refresh_ui_after_project_load') else None,
                set_loading_flag_callback=self._set_loading_flag if hasattr(self, '_set_loading_flag') else None,
                validate_layer_info_callback=self._validate_layer_info if hasattr(self, '_validate_layer_info') else None,
                update_datasource_for_layer_callback=self._update_datasource_for_layer if hasattr(self, '_update_datasource_for_layer') else None,
                remove_datasource_for_layer_callback=self._remove_datasource_for_layer if hasattr(self, '_remove_datasource_for_layer') else None,
                pending_tasks_counter_callbacks={
                    'get': lambda: self._pending_add_layers_tasks,
                    'decrement': lambda: setattr(self, '_pending_add_layers_tasks', self._pending_add_layers_tasks - 1),
                    'get_queue': lambda: self._add_layers_queue
                },
                stability_constants=STABILITY_CONSTANTS
            )
            logger.debug("FilterMate: LayerTaskCompletionHandler initialized (v4.7 migration)")
        else:
            self._layer_task_completion_handler = None

        # Sprint 17: Initialize LayerValidator
        if HEXAGONAL_AVAILABLE and LayerValidator:
            self._layer_validator = LayerValidator(postgresql_available=POSTGRESQL_AVAILABLE)
            logger.info("FilterMate: LayerValidator initialized (Sprint 17)")
        else:
            self._layer_validator = None

        # Sprint 17: Initialize FilterApplicationService
        if HEXAGONAL_AVAILABLE and FilterApplicationService:
            self._filter_application_service = FilterApplicationService(
                history_manager=self.history_manager,
                get_spatialite_connection=self.get_spatialite_connection,
                get_project_uuid=lambda: self.project_uuid,
                get_project_layers=lambda: self.PROJECT_LAYERS,
                show_warning=lambda t, m: iface.messageBar().pushWarning(t, m)
            )
            logger.info("FilterMate: FilterApplicationService initialized (Sprint 17)")
        else:
            self._filter_application_service = None

        # Note: Do NOT call self.run() here - it will be called from filter_mate.py
        # when the user actually activates the plugin to avoid QGIS initialization race conditions

    def _get_history_max_size_from_config(self):
        """Get history.max_history_size from config (default: 100)."""
        try:
            from .config.config import ENV_VARS
            config_data = ENV_VARS.get("CONFIG_DATA", {})
            history_config = config_data.get("APP", {}).get("OPTIONS", {}).get("HISTORY", {})
            max_size = history_config.get("max_history_size", {}).get("value", 100)
            return int(max_size)
        except Exception as e:
            logger.warning(f"FilterMate: Could not get history max_size from config: {e}. Using default 100.")
            return 100

    def _init_feedback_level(self):
        """Initialize feedback verbosity level from config.json."""
        try:
            from .config.feedback_config import set_feedback_level_from_string

            feedback_level = self.CONFIG_DATA.get("APP", {}).get("DOCKWIDGET", {}).get("FEEDBACK_LEVEL", {}).get("value", "normal")

            set_feedback_level_from_string(feedback_level)
            logger.info(f"FilterMate: Feedback level set to '{feedback_level}'")

        except Exception as e:
            logger.warning(f"FilterMate: Could not set feedback level: {e}. Using default 'normal'.")

    def _get_dock_position(self):
        """Get Qt.DockWidgetArea from config.DOCK_POSITION (default: right)."""
        try:
            dock_position_str = self.CONFIG_DATA.get("APP", {}).get("DOCKWIDGET", {}).get("DOCK_POSITION", {}).get("value", "right")

            position_mapping = {
                "left": Qt.DockWidgetArea.LeftDockWidgetArea,
                "right": Qt.DockWidgetArea.RightDockWidgetArea,
                "top": Qt.DockWidgetArea.TopDockWidgetArea,
                "bottom": Qt.DockWidgetArea.BottomDockWidgetArea,
            }

            dock_position = position_mapping.get(dock_position_str.lower(), Qt.DockWidgetArea.RightDockWidgetArea)
            logger.debug(f"FilterMate: Dock position configured as '{dock_position_str}'")
            return dock_position

        except Exception as e:
            logger.warning(f"FilterMate: Could not get dock position: {e}. Using default 'right'.")
            return Qt.DockWidgetArea.RightDockWidgetArea

    def _check_and_reset_stale_flags(self):
        """Check for stale flags that might block operations and reset them. Returns True if any flags were reset."""
        import time; current_time = time.time() * 1000; timeout = STABILITY_CONSTANTS['FLAG_TIMEOUT_MS']; flags_reset = False
        # Check _loading_new_project flag timeout
        if self._loading_new_project:
            if self._loading_new_project_timestamp > 0 and (elapsed := current_time - self._loading_new_project_timestamp) > timeout:
                logger.warning(f"🔧 STABILITY: Resetting stale _loading_new_project flag (elapsed: {elapsed:.0f}ms > {timeout}ms)")
                self._loading_new_project = False; self._loading_new_project_timestamp = 0; flags_reset = True
            elif self._loading_new_project_timestamp <= 0: self._loading_new_project_timestamp = current_time
        # Check _initializing_project flag timeout
        if self._initializing_project:
            if self._initializing_project_timestamp > 0 and (elapsed := current_time - self._initializing_project_timestamp) > timeout:
                logger.warning(f"🔧 STABILITY: Resetting stale _initializing_project flag (elapsed: {elapsed:.0f}ms > {timeout}ms)")
                self._initializing_project = False; self._initializing_project_timestamp = 0; flags_reset = True
            elif self._initializing_project_timestamp <= 0: self._initializing_project_timestamp = current_time
        # Check queue sizes
        max_queue = STABILITY_CONSTANTS['MAX_ADD_LAYERS_QUEUE']
        if len(self._add_layers_queue) > max_queue: self._add_layers_queue = self._add_layers_queue[-max_queue:]; flags_reset = True
        if self._pending_add_layers_tasks < 0 or self._pending_add_layers_tasks > 10: self._pending_add_layers_tasks = 0; flags_reset = True
        return flags_reset

    def _set_flag_with_timestamp(self, flag_name: str, value: bool):
        """Set flag with timestamp tracking (loading/initializing)."""
        import time
        setattr(self, flag_name, value)
        setattr(self, f"{flag_name}_timestamp", time.time() * 1000 if value else 0)

        # FIX 2026-04-22: when both init flags fall back to False, replay any
        # filter that launchTaskEvent deferred while init was in progress
        # (e.g. a favorite applied right after project reopen).
        if value is False and flag_name in ('_loading_new_project', '_initializing_project'):
            if getattr(self, '_loading_new_project', False) or getattr(self, '_initializing_project', False):
                return
            dw = getattr(self, 'dockwidget', None)
            if dw is not None and getattr(dw, '_pending_filter_after_init', False):
                dw._pending_filter_after_init = False
                try:
                    from qgis.PyQt.QtCore import QTimer
                    QTimer.singleShot(0, lambda: dw.launchTaskEvent(False, 'filter'))
                    logger.info("Replayed deferred filter task after project init complete")
                except Exception as e:
                    logger.debug(f"Could not replay deferred filter: {e}")

    def _set_loading_flag(self, loading: bool):
        """Set _loading_new_project flag with timestamp tracking."""
        self._set_flag_with_timestamp('_loading_new_project', loading)

    def _set_initializing_flag(self, initializing: bool):
        """Set _initializing_project flag with timestamp tracking."""
        self._set_flag_with_timestamp('_initializing_project', initializing)

    def force_reload_layers(self):
        """Force a complete reload of all layers. Delegates to LayerLifecycleService."""
        global ENV_VARS

        service = self._get_layer_lifecycle_service()
        if not service:
            logger.error("LayerLifecycleService not available, cannot force reload layers")
            return

        # Update project reference
        init_env_vars()
        self.PROJECT = ENV_VARS["PROJECT"]
        self.MapLayerStore = self.PROJECT.layerStore()

        service.force_reload_layers(
            cancel_tasks_callback=lambda: self._safe_cancel_all_tasks(keep_exports=True),
            reset_flags_callback=lambda: (
                self._check_and_reset_stale_flags(),
                self._set_loading_flag(False),
                self._set_initializing_flag(False),
                setattr(self, '_add_layers_queue', []),
                setattr(self, '_pending_add_layers_tasks', 0),
                setattr(self, '_layer_recoveries', 0)
            ),
            init_db_callback=self.init_filterMate_db,
            manage_task_callback=lambda layers: self.manage_task('add_layers', layers),
            project_layers=self.PROJECT_LAYERS,
            dockwidget=self.dockwidget,
            stability_constants=STABILITY_CONSTANTS
        )

    def apply_layer_kind_options(self):
        """Raster / point cloud layers switched on or off in the Configuration tab.

        Registers the project layers of the kinds now enabled, unregisters those of the kinds
        turned off and re-filters the current-layer combo box. Unlike F5 (force_reload_layers),
        nothing else is reset and no task is canceled: a running export or height-above-ground
        computation, or another plugin's task, keeps going.

        Returns:
            tuple: ``(added, removed)`` layer counts.
        """
        if getattr(self, '_unloading', False) or not self.dockwidget or not self.PROJECT:
            return 0, 0
        filterable = get_filterable_layer_types() or (QgsVectorLayer,)
        coverage = [layer for layer in self.PROJECT.mapLayers().values() if not isinstance(layer, QgsVectorLayer)]
        # Layer objects: the task removes them whatever their type (ids are left alone there).
        removed = [layer for layer in coverage if layer.id() in self.PROJECT_LAYERS and not isinstance(layer, filterable)]
        added = self._filter_usable_layers([layer for layer in coverage if layer.id() not in self.PROJECT_LAYERS])
        combo = getattr(self.dockwidget, 'comboBox_filtering_current_layer', None)
        if combo is not None:
            try:
                flags = get_current_layer_combo_filters()
                if flags is not None:
                    combo.setFilters(flags)
                exclude_non_analysis_rasters(combo)
            except Exception as e:
                logger.debug(f"Current-layer combo box not re-filtered: {e}")
        if removed:
            self._warn_filtered_layers_left([layer.id() for layer in removed])
            self.manage_task('remove_layers', removed)
        if added:
            self.manage_task('add_layers', added)
        logger.info(f"Layer kinds changed: {len(added)} layer(s) registered, {len(removed)} unregistered")
        return len(added), len(removed)

    def _warn_filtered_layers_left(self, layer_ids):
        """Layers of a kind just turned off keep their filter (clipped source, subset string):
        say so, since FilterMate no longer lists them to unfilter them."""
        try:
            from .adapters.qgis.coverage_layers.snapshots import registry
            derived = registry()
        except Exception:
            derived = None
        names = []
        for layer_id in layer_ids:
            layer = self.PROJECT.mapLayer(layer_id)
            if layer is None:
                continue
            try:
                subset = layer.subsetString() if hasattr(layer, 'subsetString') else ''
            except Exception:
                subset = ''
            if subset or (derived is not None and derived.get(layer_id) is not None):
                names.append(layer.name())
        if names:
            show_warning(QCoreApplication.translate(
                "FilterMateApp", "{0} layer(s) stay filtered: {1}. Turn the option back on to unfilter them.").format(
                len(names), ', '.join(names[:3]) + (' …' if len(names) > 3 else '')))

    def run(self):
        """Initialize and display the FilterMate dockwidget. Delegates to AppInitializer."""
        logger.debug("FilterMateApp.run() called")
        logger.debug(f"HEXAGONAL_AVAILABLE = {HEXAGONAL_AVAILABLE}")
        logger.debug(f"self._app_initializer = {self._app_initializer}")

        USE_APP_INITIALIZER = True
        if USE_APP_INITIALIZER and self._app_initializer is not None:
            logger.info("v4.4: Delegating application initialization to AppInitializer")
            logger.debug("Calling AppInitializer.initialize_application()")
            try:
                is_first_run = (self.dockwidget is None)
                if not is_first_run:
                    # The panel opened again: the project opened or closed meanwhile is bound (2026-11-24, the
                    # first run binds it in init_filterMate_db)
                    self.ensure_project_bound()
                success = self._app_initializer.initialize_application(is_first_run)
                logger.debug(f"AppInitializer returned {success}")
                if success:
                    # The point cloud panel reads the app from the dock (filter history,
                    # undo/redo buttons): expose it under its own name. Setting
                    # dockwidget.app here would wake vector code paths that the
                    # AppInitializer path never ran in 4.9.x (automatic add_layers from the
                    # filtering and exporting controllers, deferred Filter clicks).
                    if self.dockwidget is not None:
                        self.dockwidget.filter_mate_app = self
                    # v4.5: Ensure signal connections even after AppInitializer success
                    # This is the simplified direct connection system
                    self._connect_layer_store_signals()
                    self._connect_dockwidget_signals()
                    return
                else:
                    logger.error("AppInitializer returned False - falling back to legacy initialization")
            except Exception as e:
                logger.error(f"AppInitializer raised exception: {e}")
                logger.debug(f"AppInitializer exception details: {e}")
                import traceback
                logger.error(f"Traceback: {traceback.format_exc()}")

        # Fallback: Legacy initialization when AppInitializer not available or fails
        logger.debug("Using legacy fallback initialization")
        logger.warning("Using legacy initialization - AppInitializer not available")

        # Basic initialization: create and show dockwidget
        if self.dockwidget is None:
            try:
                # Initialize database first
                self.init_filterMate_db()

                from .filter_mate_dockwidget import FilterMateDockWidget
                self.dockwidget = FilterMateDockWidget(
                    project_layers=self.PROJECT_LAYERS,
                    plugin_dir=self.plugin_dir,
                    config_data=self.CONFIG_DATA,
                    project=self.PROJECT
                )

                # CRITICAL: Initialize UI from .ui file
                self.dockwidget.setupUi(self.dockwidget)

                # FIX 2026-04-22: back-reference for code that needs to read
                # init flags on the app (launchTaskEvent guard, exporting
                # controller's manage_task fallback). Without this, every
                # `getattr(dockwidget, 'app', None)` returns None and the
                # guards are silently bypassed.
                self.dockwidget.app = self

                logger.info("Created FilterMateDockWidget (legacy mode)")
            except Exception as e:
                logger.error(f"Failed to create dockwidget: {e}")
                import traceback
                logger.error(f"Traceback: {traceback.format_exc()}")
                traceback.print_exc()
                show_error("FilterMate", QCoreApplication.translate("FilterMateApp", "Failed to create dockwidget: {0}").format(e))
                return

        # Show the dockwidget
        try:
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dockwidget)
            self.dockwidget.show()
            logger.info("Dockwidget displayed (legacy mode)")
        except Exception as e:
            logger.error(f"Failed to show dockwidget: {e}")
            show_error("FilterMate", QCoreApplication.translate("FilterMateApp", "Failed to display dockwidget: {0}").format(e))

        # CRITICAL: Ensure signal connections are established
        # This is the simplified direct connection system (v4.5)
        self._connect_layer_store_signals()
        self._connect_dockwidget_signals()

    # ========================================
    # SIGNAL CONNECTION SYSTEM (v4.5 Simplified)
    # ========================================
    #
    # FilterMate uses a layered signal connection architecture:
    #
    # 1. LAYER STORE SIGNALS (MapLayerStore):
    #    - layersAdded -> _on_layers_added() -> manage_task('add_layers')
    #    - layersWillBeRemoved -> _on_layers_will_be_removed() -> manage_task('remove_layers')
    #    - layerRemoved -> the removal announced for that layer is over
    #    - allLayersRemoved -> manage_task('remove_all_layers')
    #    Connected via: _connect_layer_store_signals()
    #
    # 2. DOCKWIDGET SIGNALS:
    #    - launchingTask -> manage_task(task_name)
    #    - currentLayerChanged -> update_undo_redo_buttons()
    #    - settingLayerVariable -> save_variables_from_layer()
    #    - resettingLayerVariable -> remove_variables_from_layer()
    #    - settingProjectVariables -> save_project_variables()
    #    - widgetsInitialized -> _on_widgets_initialized()
    #    Connected via: _connect_dockwidget_signals()
    #
    # 3. WIDGET SIGNALS (in dockwidget):
    #    Managed by ConfigurationManager.configure_widgets()
    #    Connected/disconnected via manageSignal()
    #
    # Connection is done directly here (not via AppInitializer callbacks)
    # to ensure reliability and simplify debugging.
    # ========================================

    def _connect_layer_store_slots(self, store):
        """Connect the plugin's layer-store slots to ``store`` and remember them.

        Idempotent (2026-10-17): the slots connected before, to this store or
        another, are disconnected first. The AppInitializer connected its own
        anonymous slots (never remembered): the first project switch added
        these ones next to them, and every layer addition / removal ran twice.
        """
        self._disconnect_layer_store_slots(store)
        self._layer_store_slots = {
            'layersAdded': self._on_layers_added,
            'layersWillBeRemoved': lambda layers: self._on_layers_will_be_removed(layers),
            'layerRemoved': lambda layer_id: self._removing_layer_ids.discard(layer_id),
            'allLayersRemoved': lambda: self.manage_task('remove_all_layers'),
        }
        self._layer_store_slots_owner = store
        for signal_name, slot in self._layer_store_slots.items():
            getattr(store, signal_name).connect(slot)

    def _disconnect_layer_store_slots(self, store=None):
        """Disconnect only the slots connected by _connect_layer_store_slots.

        2026-09-14: ``store.layersAdded.disconnect()`` (no argument) removed
        EVERY receiver of the QgsMapLayerStore signal, including QgsProject's
        own forwarding to ``QgsProject.layersAdded``. From the first project
        switch on, the QgsMapLayerComboBox of the filtering tab (and anything
        else listening to the project) never learnt about new layers again:
        the combo stayed at the previous project's entries.

        Args:
            store: The store to disconnect from when the slots' own store is unknown.
        """
        owner = getattr(self, '_layer_store_slots_owner', None) or store
        for signal_name, slot in (getattr(self, '_layer_store_slots', None) or {}).items():
            try:
                getattr(owner, signal_name).disconnect(slot)
            except (TypeError, RuntimeError, AttributeError) as e:  # not connected / store deleted
                logger.debug(f"Layer store slot {signal_name} not disconnected: {e}")
        self._layer_store_slots = {}
        self._layer_store_slots_owner = None

    def _connect_layer_store_signals(self):
        """
        Connect layer store signals for layer management.

        Called once during initialization and after project changes.
        Uses flag to prevent duplicate connections.
        """
        if self._signals_connected:
            return

        if not self.MapLayerStore:
            logger.warning("Cannot connect layer store signals: MapLayerStore is None")
            return

        logger.debug("Connecting layer store signals (layersAdded, layersWillBeRemoved...)")
        self._connect_layer_store_slots(self.MapLayerStore)
        self._signals_connected = True
        logger.debug("✓ Layer store signals connected")

    def _connect_dockwidget_signals(self):
        """
        Connect dockwidget signals for task management and variable persistence.

        CRITICAL: These connections enable:
        - Task launching (filter, unfilter, export)
        - Undo/redo button state updates
        - Layer variable persistence
        - Project variable persistence

        Called once after dockwidget creation.
        """
        if self._dockwidget_signals_connected:
            return

        if not self.dockwidget:
            logger.warning("Cannot connect dockwidget signals: dockwidget is None")
            return

        logger.debug("Connecting dockwidget signals...")

        # Task launching signal - triggers filter/unfilter/export tasks
        self.dockwidget.launchingTask.connect(
            lambda task_name: self.manage_task(task_name)
        )
        # FIX 2026-01-15: Log signal connection confirmation
        logger.debug("✓ Connected launchingTask signal")

        # Current layer changed - update undo/redo buttons
        self.dockwidget.currentLayerChanged.connect(
            self.update_undo_redo_buttons
        )

        # Tab switch requests undo/redo state refresh
        self.dockwidget.undoRedoStateRequested.connect(
            self.update_undo_redo_buttons
        )

        # Layer variable signals - persist layer properties
        self.dockwidget.settingLayerVariable.connect(
            lambda layer, properties: self._safe_layer_operation(
                layer, properties, self.save_variables_from_layer
            )
        )
        self.dockwidget.resettingLayerVariable.connect(
            lambda layer, properties: self._safe_layer_operation(
                layer, properties, self.remove_variables_from_layer
            )
        )
        self.dockwidget.resettingLayerVariableOnError.connect(
            lambda layer, properties: self._safe_layer_operation(
                layer, properties, self.remove_variables_from_layer
            )
        )

        # Project variable signals - persist project-level settings
        self.dockwidget.settingProjectVariables.connect(
            self.save_project_variables
        )
        self._project_filename_slot = lambda: self.save_project_variables()
        self.PROJECT.fileNameChanged.connect(self._project_filename_slot)

        # Widget initialization signal - sync state when widgets ready
        self.dockwidget.widgetsInitialized.connect(
            self._on_widgets_initialized
        )

        self._dockwidget_signals_connected = True
        logger.debug("✓ Dockwidget signals connected")

    def _disconnect_all_signals(self):
        """
        Disconnect all signals during cleanup or project change.

        Called before plugin unload or project change to prevent
        access violations from stale signal connections.
        """
        # Disconnect layer store signals (the remembered slots, whatever the flag says)
        try:
            self._disconnect_layer_store_slots(self.MapLayerStore)
            self._signals_connected = False
            logger.debug("Layer store signals disconnected")
        except (TypeError, RuntimeError) as e:
            logger.debug(f"Could not disconnect layer store signals: {e}")

        # The project's fileNameChanged (2026-10-17: an unloaded instance saved its variables
        # into the next session's project)
        previous_slot = getattr(self, '_project_filename_slot', None)
        if previous_slot is not None and getattr(self, 'PROJECT', None) is not None:
            try:
                self.PROJECT.fileNameChanged.disconnect(previous_slot)
            except (TypeError, RuntimeError) as e:  # not connected / project deleted
                logger.debug(f"fileNameChanged slot not disconnected: {e}")
            self._project_filename_slot = None
        for said, slot in (("projectSaved", "_on_project_saved"), ("projectSaved", "_note_saved_views"),
                           ("fileNameChanged", "_on_project_named")):
            try:
                getattr(self.PROJECT, said).disconnect(getattr(self, slot))
            except (AttributeError, TypeError, RuntimeError) as e:  # not connected / project deleted
                logger.debug(f"{said} slot not disconnected: {e}")

        # Disconnect dockwidget signals
        if self._dockwidget_signals_connected and self.dockwidget:
            # The dock's own signals; one without receivers raises TypeError and must not
            # leave the next ones connected.
            for signal_name in ('launchingTask', 'currentLayerChanged', 'settingLayerVariable',
                                'resettingLayerVariable', 'resettingLayerVariableOnError',
                                'settingProjectVariables', 'widgetsInitialized'):
                try:
                    getattr(self.dockwidget, signal_name).disconnect()
                except (TypeError, RuntimeError, AttributeError) as e:
                    logger.debug(f"Could not disconnect dockwidget signal {signal_name}: {e}")
            self._dockwidget_signals_connected = False
            logger.debug("Dockwidget signals disconnected")

    def _safe_layer_operation(self, layer, properties, operation):
        """Safely execute a layer operation by deferring to Qt event loop and re-fetching layer."""
        if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
            return
        from qgis.PyQt.QtCore import QTimer
        try:
            if layer is None or sip.isdeleted(layer): return
            layer_id = layer.id()
            if not layer_id: return
        except (RuntimeError, OSError, SystemError): return
        # This ensures Qt internal state is stable and layer deletion is complete
        # (if it was going to be deleted). Using singleShot(0, ...) queues the
        # callback to run as soon as control returns to the event loop.

        def deferred_operation():
            if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
                return
            # CRASH FIX (v2.3.18): Check if QGIS is still alive before any operations
            if not is_qgis_alive():
                logger.debug("_safe_layer_operation: QGIS is shutting down, skipping")
                return

            # CRASH FIX (v2.4.13): Check if dockwidget is in the middle of a layer change
            # This prevents access violations when setLayerVariable is called during
            # _reconnect_layer_signals which can process Qt events and cause instability.
            if hasattr(self, 'dockwidget') and self.dockwidget is not None:
                if getattr(self.dockwidget, '_updating_current_layer', False):
                    logger.debug(f"_safe_layer_operation: layer change in progress, re-deferring operation for {layer_id}")
                    # Re-schedule with a small delay to allow layer change to complete
                    QTimer.singleShot(50, deferred_operation)
                    return

            # Re-fetch fresh layer reference from project in the deferred context
            fresh_layer = QgsProject.instance().mapLayer(layer_id)
            if fresh_layer is None:
                logger.debug(f"_safe_layer_operation: layer {layer_id} no longer in project, skipping")
                return

            # CRASH FIX (v2.4.13): Additional sip check before validation
            if sip.isdeleted(fresh_layer):
                logger.debug("_safe_layer_operation: fresh layer is sip deleted, skipping")
                return

            # Final validation before calling operation
            if not is_valid_layer(fresh_layer):
                logger.debug("_safe_layer_operation: fresh layer is invalid, skipping")
                return

            # Execute the operation with the fresh layer reference
            try:
                operation(fresh_layer, properties)
            except (RuntimeError, OSError, SystemError) as e:
                logger.warning(f"_safe_layer_operation: operation failed: {e}")

        QTimer.singleShot(0, deferred_operation)

    def get_spatialite_connection(self):
        """Get a Spatialite connection via DatasourceManager or fallback."""
        if self._datasource_manager:
            try:
                return self._datasource_manager.get_spatialite_connection()
            except Exception as e:
                logger.error(f"DatasourceManager connection failed: {e}, using fallback")

        # Fallback: direct connection
        try:
            from .infrastructure.utils import spatialite_connect
            return spatialite_connect(self.db_file_path)
        except Exception as e:
            logger.error(f"Spatialite connection fallback failed: {e}")
            return None

    def _stop_pending_layer_additions(self):
        """Discard queued additions before their layer objects are destroyed."""
        timer = getattr(self, '_layers_added_timer', None)
        if timer is not None:
            timer.stop()
        # 2026-10-17: the deferred add_layers of a project load too
        service = self._get_layer_lifecycle_service() if hasattr(self, '_get_layer_lifecycle_service') else None
        if service is not None and hasattr(service, 'stop_pending_project_load'):
            service.stop_pending_project_load()
        self._pending_added_layers = []
        self._add_layers_queue.clear()
        self._pending_add_layers_tasks = self._layer_recoveries = 0

    def _on_layers_will_be_removed(self, layer_ids):
        """Before QGIS deletes these layers: kept for the tasks still calling them, then unregistered.

        2026-12-29: the Layers panel removes the layers of a selection one by one. A task for each reloaded the dock and
        wrote the settings as many times, the interface held from the first to the last (1 s for 30 layers, 4.5 s for
        100). Those removed in one turn of the event loop are unregistered together, by one task.
        """
        service = self._get_task_management_service()
        if service:
            service.keep_layers_of_running_tasks(layer_ids)
        if getattr(self, '_removing_all_layers', False):  # a project being cleared announces its layers too
            return
        # PERF 2026-09-12: the plugin's own scratch layers cost no task and no reload of the dock. Read here, while they
        # are still in the project (2026-12-30: one turn later, none was recognized).
        layer_ids = [layer_id for layer_id in layer_ids if not is_filtermate_temp_layer_id(layer_id)]
        if not layer_ids:
            return
        self._removing_layer_ids.update(layer_ids)
        if not self._leaving_layer_ids:
            weak_self = weakref.ref(self)
            QTimer.singleShot(0, lambda: (s := weak_self()) and s._unregister_leaving_layers())
        self._leaving_layer_ids.extend(layer_ids)

    def _unregister_leaving_layers(self):
        """One task for the layers removed since the event loop last turned (_on_layers_will_be_removed)."""
        layer_ids, self._leaving_layer_ids = self._leaving_layer_ids, []
        if layer_ids:
            self.manage_task('remove_layers', layer_ids)

    def _handle_remove_all_layers(self):
        """Delegates to LayerLifecycleService.handle_remove_all_layers()."""
        if getattr(self, '_removing_all_layers', False):
            return
        # QGIS emits allLayersRemoved BEFORE layersWillBeRemoved. Keep this
        # guard until the next project/addition so trailing signals and queued
        # task callbacks cannot rebuild UI or start per-layer removal work.
        self._removing_all_layers = True
        self._leaving_layer_ids = []
        self._stop_pending_layer_additions()
        service = self._get_layer_lifecycle_service()
        if not service:
            logger.error("LayerLifecycleService not available, cannot handle remove all layers")
            return

        service.handle_remove_all_layers(
            # QGIS deletes the layers as soon as this slot returns: no worker may be calling one (2026-12-28). From
            # QGIS 3.34 the plugin has waited already, at aboutToBeCleared.
            cancel_tasks_callback=lambda: self._safe_cancel_all_tasks(wait=True),
            dockwidget=self.dockwidget
        )
        self.PROJECT_LAYERS.clear()
        self.project_datasources = {'postgresql': {}, 'spatialite': {}, 'ogr': {}}

    def _handle_project_initialization(self, task_name):
        """Handle project read/new project initialization. Delegates to LayerLifecycleService."""
        global ENV_VARS

        service = self._get_layer_lifecycle_service()
        if not service:
            logger.error("LayerLifecycleService not available, cannot handle project initialization")
            return

        # Handle signal reconnection logic (app-specific, not in service)
        old_layer_store = self.MapLayerStore
        new_layer_store = self.PROJECT.layerStore() if hasattr(self, 'PROJECT') and self.PROJECT else None

        if new_layer_store and self._signals_connected:
            logger.debug(f"FilterMate: Disconnecting old layer store signals for {task_name}")
            self._disconnect_layer_store_slots(old_layer_store)
            logger.debug("FilterMate: Old layer store slots disconnected")

            self.MapLayerStore = new_layer_store
            self._connect_layer_store_slots(self.MapLayerStore)
            logger.debug("FilterMate: Layer store signals reconnected to new project")
        elif new_layer_store:
            logger.debug("FilterMate: Updating MapLayerStore reference (signals not yet connected)")
            self.MapLayerStore = new_layer_store

        # Clear old PROJECT_LAYERS and reset datasources
        self.PROJECT_LAYERS = {}
        self.project_datasources = {'postgresql': {}, 'spatialite': {}, 'ogr': {}}
        self.app_postgresql_temp_schema_setted = False

        # v4.5: Sync project_datasources with DatasourceManager
        if self._datasource_manager:
            self._datasource_manager.set_project_datasources(self.project_datasources)

        # Note: favorites are loaded in init_filterMate_db() after database setup
        # to avoid duplicate loading (see line ~2105)

        service.handle_project_initialization(
            task_name=task_name,
            is_initializing=self._initializing_project,
            is_loading=self._loading_new_project,
            dockwidget=self.dockwidget,
            check_reset_flags_callback=self._check_and_reset_stale_flags,
            set_initializing_flag_callback=self._set_initializing_flag,
            set_loading_flag_callback=self._set_loading_flag,
            cancel_tasks_callback=self._safe_cancel_all_tasks,
            init_env_vars_callback=lambda: (init_env_vars(), setattr(self, 'PROJECT', ENV_VARS["PROJECT"])),
            get_project_callback=lambda: self.PROJECT,
            init_db_callback=self.init_filterMate_db,
            manage_task_callback=lambda layers: self.manage_task('add_layers', layers),
            temp_schema=self.app_postgresql_temp_schema,
            stability_constants=STABILITY_CONSTANTS,
            registered_layer_ids_callback=lambda: set((self.PROJECT_LAYERS or {}).keys())
        )

    # ========================================
    # TASK EXECUTION METHODS (v4.1)
    # ========================================

    def _execute_filter_task(self, task_name: str, task_parameters: dict):
        """Execute filter/unfilter/reset/export task (callback for TaskOrchestrator)."""
        try:
            from .filtermate_core.filter.server_filter_state import server_filter_pending
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.server_filter_state import server_filter_pending
        if server_filter_pending():
            show_warning(QCoreApplication.translate('FilterMateApp', 'A server filter is being prepared. Wait for it to finish before starting another operation.'))
            return
        if task_name in ('filter', 'unfilter', 'reset', 'export') and _api_operation_running():
            iface.messageBar().pushWarning(
                "FilterMate", QCoreApplication.translate(
                    "FilterMateApp", "A FilterMate API operation is running. Wait for it to finish."))
            return
        if _refuse_during_panel_pass(task_name):
            return
        from .core.tasks import FilterEngineTask

        logger.info(f"⚙️ _execute_filter_task CALLED: task_name={task_name}")

        if self.dockwidget is None:
            logger.error(f"❌ Cannot execute {task_name}: dockwidget is None")
            return

        # Export is independent of the exploring tab — current_layer is not
        # required (see core/export design docs and adapters/task_builder.py
        # build_export_params docstring). Only filter/unfilter/reset need it.
        is_export = task_name == 'export'
        current_layer = self.dockwidget.current_layer
        if not is_export and current_layer is None:
            logger.error(f"❌ Cannot execute {task_name}: no current_layer in exploring tab")
            try:
                iface.messageBar().pushWarning(
                    "FilterMate",
                    QCoreApplication.translate(
                        "FilterMateApp",
                        "Pick a layer in the EXPLORING tab before running '{0}'."
                    ).format(task_name),
                )
            except Exception as e:  # iface unavailable in some test/headless contexts
                logger.debug(f"messageBar unavailable: {e}")
            return

        # Get layers from task parameters first (needed for project context)
        layers = []
        layers_props = [layer_infos for layer_infos in task_parameters["task"]["layers"]]
        layers_ids = [layer_props["layer_id"] for layer_props in layers_props]
        for layer_props in layers_props:
            temp_layers = self.PROJECT.mapLayersByName(layer_props["layer_name"])
            for temp_layer in temp_layers:
                if temp_layer.id() in layers_ids:
                    layers.append(temp_layer)

        # v4.1.1: Update backend registry with project context
        # When all layers are PostgreSQL, use PostgreSQL backend even for small datasets
        if self._backend_registry is not None:
            self._backend_registry.update_project_context(layers)

        # Create task with backend registry for hexagonal architecture (v4.0.1)
        logger.info(f"📦 Creating FilterEngineTask with {len(task_parameters.get('task', {}).get('layers', []))} layers")
        # PERF 2026-09-12: span closed by FilterResultHandler.handle_task_completion
        perf_mark_start(f"task_{task_name}")
        self.appTasks[task_name] = FilterEngineTask(
            self.tasks_descriptions[task_name],
            task_name,
            task_parameters,
            backend_registry=self._backend_registry  # v4.0.1: Hexagonal DI
        )
        logger.info(f"✓ FilterEngineTask created: {self.appTasks[task_name].description()}")
        # 2026-10-17: QGIS cancels a task whose layers are being removed (only add_layers declared
        # them). A filter / unfilter / reset depends on its source layer only: a target removed
        # meanwhile is left out with a warning, the other targets are filtered (FinishedHandler).
        # An export depends on the layers it exports, not on the panel's current layer.
        self.appTasks[task_name].setDependentLayers(
            layers if is_export else ([current_layer] if current_layer is not None else [])
        )

        # Filter/unfilter/reset bookkeeping uses current_layer; skip for export
        # which has its own independent flow.
        if not is_export:
            self._save_current_layer_before_filter()
            self._set_filter_protection_flags(current_layer)
            self._show_filter_start_message(task_name, task_parameters, layers_props, layers, current_layer)

        # Connect completion handler. FilterResultHandler.handle_task_completion
        # calls source_layer.featureCount() and is filter-specific (cache clear,
        # filter history, auto-zoom) — none of which apply to export. Export
        # completion is fully handled in FilterEngineTask.finished() →
        # FinishedHandler with the 'ExportLayers' message branch.
        # 2026-10-17: the completion reads the task's own parameters (what its
        # worker wrote: backends used, subset-change token), and a task a newer
        # one replaced ends as a terminated task (see _filter_engine_task_succeeded).
        if not is_export:
            task = self.appTasks[task_name]
            generation = getattr(self.dockwidget, '_combo_protection_gen', None)
            task.taskCompleted.connect(
                lambda t=task, gen=generation, lid=self._current_layer_id_before_filter, tn=task_name,
                cl=current_layer, tp=task.task_parameters:
                    self._filter_engine_task_succeeded(t, gen, lid, tn, cl, tp)
            )
            task.taskTerminated.connect(
                lambda gen=generation, lid=self._current_layer_id_before_filter:
                    self._filter_engine_task_terminated(gen, lid)
            )

        # Cancel conflicting tasks and add to task manager
        self._cancel_conflicting_tasks()
        if not is_export:
            freeze_token = self._freeze_canvas_for_task(task_name)
            # Connected after filter_engine_task_completed: the subsets, zoom
            # and messages run first, the single refresh comes last.
            self.appTasks[task_name].taskCompleted.connect(
                lambda tok=freeze_token: self._unfreeze_canvas_after_task(tok)
            )
            self.appTasks[task_name].taskTerminated.connect(
                lambda tok=freeze_token: self._unfreeze_canvas_after_task(tok)
            )
            # 2026-12-08 (H8): Undo and Redo are greyed while the task runs (update_undo_redo_buttons), and given back
            # once it has left the task manager, whatever its end
            for ended in (self.appTasks[task_name].taskCompleted, self.appTasks[task_name].taskTerminated):
                ended.connect(lambda: QTimer.singleShot(0, self.update_undo_redo_buttons))
        hold_until_over(self.appTasks[task_name])
        QgsApplication.taskManager().addTask(self.appTasks[task_name])
        if not is_export:
            self.update_undo_redo_buttons()

    # The key of a native filter launched without the dock in appTasks; its task is a 'filter' task (same
    # description: a Filter click cancels it and back, as a second click on Filter does).
    NATIVE_FILTER_TASK = 'native_filter'

    def run_native_filter(self, task_parameters: dict, on_finished=None) -> bool:
        """Launch a native filter built without the dock (adapters/native_filter.native_filter_parameters).

        The guards of FILTERING's Filter (manage_task / _execute_filter_task): plugin unloading, layers being
        removed, an API operation or a server filter running, layers in edit mode. Never the dock's current layer,
        its combo protection, its history or its widgets: a panel launches it (design of the composite panels).

        Args:
            task_parameters: The parameters of the task.
            on_finished: Called once the task is over with ``{"status": "completed" | "failed" | "canceled" |
                "ignored", "source_layer_id", "feature_count", "refused", "task_parameters"}``.

        Returns:
            Whether the task was launched. When it was not, ``native_filter_refusal`` says why (a NOT_LAUNCHED_*
            code of adapters/native_filter/parameters.py, or choice.REFUSED_KEEPS_NOTHING).
        """
        self.native_filter_refusal = ""
        if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
            self.native_filter_refusal = NOT_LAUNCHED_CLOSING
            return False
        if _api_operation_running():
            iface.messageBar().pushWarning(
                "FilterMate", QCoreApplication.translate(
                    "FilterMateApp", "A FilterMate API operation is running. Wait for it to finish."))
            self.native_filter_refusal = NOT_LAUNCHED_BUSY
            return False
        try:
            from .filtermate_core.filter.server_filter_state import server_filter_pending
        except ImportError:
            from filtermate_core.filter.server_filter_state import server_filter_pending
        if server_filter_pending():
            show_warning(QCoreApplication.translate('FilterMateApp', 'A server filter is being prepared. Wait for it to finish before starting another operation.'))
            self.native_filter_refusal = NOT_LAUNCHED_BUSY
            return False
        source_id = (task_parameters.get("infos") or {}).get("layer_id") or ""
        source_layer = QgsProject.instance().mapLayer(source_id)
        if source_layer is None:
            logger.warning(f"run_native_filter: source layer {source_id} is not in the project")
            self.native_filter_refusal = NOT_LAUNCHED_GONE
            return False
        target_ids = [info.get("layer_id") for info in task_parameters["task"].get("layers", [])]
        edit_layers = self._edit_mode_layers(source_layer, target_ids)
        if edit_layers and not self._handle_edit_mode_before_task(edit_layers, 'filter'):
            self.native_filter_refusal = NOT_LAUNCHED_EDITS
            return False
        expression = task_parameters["task"].get("expression")
        if expression and any(layer is source_layer for layer in edit_layers):
            # Save or Discard of the edit dialog changed the source: the features read before are stale
            features = features_matching(source_layer, expression)
            if not features:
                logger.info("run_native_filter: the choice keeps nothing once the edits are saved or discarded")
                self.native_filter_refusal = REFUSED_KEEPS_NOTHING
                return False
            task_parameters = dict(task_parameters, task=with_features(task_parameters["task"], features))
        targets = [layer for layer in (QgsProject.instance().mapLayer(layer_id) for layer_id in target_ids)
                   if layer is not None]
        if self._backend_registry is not None:
            self._backend_registry.update_project_context(targets)

        from .core.tasks import FilterEngineTask
        perf_mark_start("task_native_filter")  # closed by FilterResultHandler.handle_entry_completion
        task = FilterEngineTask(self.tasks_descriptions['filter'], 'filter', task_parameters,
                                backend_registry=self._backend_registry)
        task.setDependentLayers([source_layer])  # a target removed meanwhile is left out (FinishedHandler)
        self._native_filter_gen = getattr(self, '_native_filter_gen', 0) + 1
        generation = self._native_filter_gen
        self.appTasks[self.NATIVE_FILTER_TASK] = task
        task.taskCompleted.connect(
            lambda t=task, gen=generation, src=source_layer, tp=task.task_parameters, sid=source_id:
                self._native_filter_succeeded(t, gen, src, sid, tp, on_finished))
        task.taskTerminated.connect(
            lambda t=task, sid=source_id, tp=task.task_parameters:
                self._native_filter_terminated(t, sid, tp, on_finished))
        self._cancel_conflicting_tasks()
        freeze_token = self._freeze_canvas_for_task(self.NATIVE_FILTER_TASK)
        task.taskCompleted.connect(lambda tok=freeze_token: self._unfreeze_canvas_after_task(tok))
        task.taskTerminated.connect(lambda tok=freeze_token: self._unfreeze_canvas_after_task(tok))
        hold_until_over(task)
        QgsApplication.taskManager().addTask(task)
        return True

    def _native_filter_succeeded(self, task, generation, source_layer, source_id, task_parameters, on_finished):
        """taskCompleted of a native filter launched without the dock: its results, unless it was replaced."""
        if getattr(self, '_unloading', False):
            return
        outcome = {"status": "completed", "source_layer_id": source_id, "feature_count": None,
                   "refused": list(task_parameters.get('_apply_failures') or []), "task_parameters": task_parameters}
        try:
            canceled = task.isCanceled()
        except RuntimeError:  # task deleted meanwhile
            canceled = True
        layer = self._layer_in_project(source_layer)
        if getattr(self, '_removing_all_layers', False) or (
                layer is not None and (canceled or generation != getattr(self, '_native_filter_gen', None))):
            outcome["status"] = "canceled"
        elif layer is None:  # QGIS cancels a task whose dependent layer is removed
            logger.info("Native filter: source layer removed meanwhile, results ignored")
            outcome["status"] = "ignored"
        else:
            try:
                outcome["feature_count"] = self._filter_result_handler.handle_entry_completion(layer, task_parameters)
            except Exception as e:
                logger.error(f"Native filter completion failed: {e}")
                outcome["status"] = "failed"
        self._report_native_filter(on_finished, outcome)

    def _native_filter_terminated(self, task, source_id, task_parameters, on_finished):
        """taskTerminated of a native filter launched without the dock: canceled (by QGIS, a Filter click or a
        newer launch) or failed."""
        if getattr(self, '_unloading', False):
            return
        try:
            canceled = task.isCanceled()
        except RuntimeError:
            canceled = True
        status = "canceled" if canceled else "failed"
        if canceled and not getattr(self, '_removing_all_layers', False) \
                and QgsProject.instance().mapLayer(source_id) is None:
            status = "ignored"  # QGIS canceled it: its source (a dependent layer) was removed
        self._report_native_filter(on_finished, {
            "status": status, "source_layer_id": source_id, "feature_count": None,
            "refused": list(task_parameters.get('_apply_failures') or []), "task_parameters": task_parameters})

    @staticmethod
    def _report_native_filter(on_finished, outcome):
        """Give the outcome of a native filter to its caller; an error of the caller is logged, never raised in the
        task manager's signal."""
        if on_finished is None:
            return
        try:
            on_finished(outcome)
        except Exception as e:
            logger.error(f"Native filter: the caller failed on its outcome: {e}", exc_info=True)

    def _execute_layer_task(self, task_name: str, task_parameters: dict):
        """Execute layer management task (callback for TaskOrchestrator)."""
        from .core.tasks import LayersManagementEngineTask

        self.appTasks[task_name] = LayersManagementEngineTask(
            self.tasks_descriptions[task_name],
            task_name,
            task_parameters
        )

        # Configure task based on type
        if task_name == "add_layers":
            self.appTasks[task_name].setDependentLayers([
                layer for layer in task_parameters["task"]["layers"]
            ])
            if self.dockwidget is not None:
                self.appTasks[task_name].begun.connect(
                    self.dockwidget.disconnect_widgets_signals
                )
        elif task_name == "remove_layers":
            self.appTasks[task_name].begun.connect(self.on_remove_layer_task_begun)

        # Connect signals with Qt.ConnectionType.QueuedConnection
        # The list itself is captured (filled by run() before resultingLayers is emitted):
        # the task may already be deleted when the queued slot runs.
        # 2026-10-17: a failed (or canceled) run still emits resultingLayers, whose completion
        # releases the add_layers counter, then taskTerminated released it a second time: with
        # another add_layers pending the queue started a third one meanwhile.
        delivered = {'results': False}
        # 2026-12-27: for the layers left when QGIS cancels the batch because one of them leaves the project
        # (_resume_add_layers): their ids, as a layer removed since must not be read. A removal is given ids, or the
        # layers of a kind turned off.
        layer_ids = [layer if isinstance(layer, str) else layer.id() for layer in task_parameters["task"]["layers"]]
        # 2026-11-22: the stacks of every thread are written in the log folder if this task lasts far too long (QGIS
        # froze twice while one registered an elevation raster of the agent, and the log said nothing of where).
        try:
            from .infrastructure.utils import stall_watch
            watch = stall_watch.begin(task_name)
            end_watch = lambda: stall_watch.end(watch)  # noqa: E731
        except ImportError:  # a diagnostic: never in the way of the task
            end_watch = lambda: None  # noqa: E731

        asks = getattr(self.appTasks[task_name], 'settings_to_ask', None)
        # The project the task registers for: its asks are left when another project was read or cleared meanwhile
        question = self._layer_settings_question_service() if task_name == "add_layers" else None
        generation = getattr(question, 'generation', None)

        def on_results(result_project_layers, tn=task_name, ids=self.appTasks[task_name].changed_layer_ids,
                       asks=asks, generation=generation):
            delivered['results'] = True
            if tn == "add_layers" and result_project_layers:
                self._layer_recoveries = 0
            try:
                self.layer_management_engine_task_completed(result_project_layers, tn, ids)
            finally:
                end_watch()  # after the completion: the other part of the task, on the main thread
            # 2026-11-24: settings of the project that differ from this computer's: asked once, not while unloading
            if asks and not (getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False)):
                self._ask_layer_settings(asks, generation)

        self.appTasks[task_name].resultingLayers.connect(on_results, Qt.ConnectionType.QueuedConnection)
        # 2026-10-17: savingLayerVariable / removingLayerVariable are no longer connected: their slots
        # called self.saving_layer_variable / self.removing_layer_variable, which do not exist
        # (AttributeError if ever emitted). The task applies these variables itself, in finished()
        # on the main thread (its _deferred_layer_variables).
        self.appTasks[task_name].taskTerminated.connect(
            lambda tn=task_name: (end_watch(),
                                  self._handle_layer_task_terminated(tn, results_delivered=delivered['results'],
                                                                     layer_ids=layer_ids)),
            Qt.ConnectionType.QueuedConnection
        )
        # 2026-12-27: canceled once its work was done, before the main thread heard of it, the task says it is
        # completed, without results: the add_layers counter stayed up and every later addition waited for good. A removal
        # too (2026-12-30): its layers stayed registered.
        self.appTasks[task_name].taskCompleted.connect(
            lambda tn=task_name: None if delivered['results'] else (
                end_watch(), self._handle_layer_task_terminated(tn, layer_ids=layer_ids)),
            Qt.ConnectionType.QueuedConnection
        )

        # Add to task manager
        hold_until_over(self.appTasks[task_name])
        QgsApplication.taskManager().addTask(self.appTasks[task_name])

    def _layer_settings_question_service(self):
        """LayerSettingsQuestion of this app (made at the first add_layers task), None when unavailable."""
        question = getattr(self, '_layer_settings_question', None)
        if question is None:
            try:
                from .adapters.layer_settings_question import LayerSettingsQuestion
            except ImportError as e:
                logger.warning(f"Layer settings question unavailable: {e}")
                return None
            question = self._layer_settings_question = LayerSettingsQuestion(
                lambda: self.PROJECT_LAYERS, self.save_variables_from_layer, lambda: self.dockwidget,
                lambda: self.CONFIG_DATA)
        return question

    def _ask_layer_settings(self, asks, generation=None):
        """Ask which settings of the project to apply where they differ from this computer's (LayerSettingsQuestion)."""
        question = self._layer_settings_question_service()
        if question is not None:
            question.receive(asks, generation)

    def _legacy_dispatch_task(self, task_name: str, data=None):
        """Legacy task dispatcher fallback when TaskOrchestrator unavailable."""
        logger.debug(f"_legacy_dispatch_task: {task_name}")

        # Get task parameters
        logger.info(f"🔧 Building task parameters for {task_name}...")
        task_parameters = self.get_task_parameters(task_name, data)
        if task_parameters is None:
            logger.error(f"❌ Cannot execute task {task_name}: parameters are None")
            logger.error(f"   current_layer={self.dockwidget.current_layer if self.dockwidget else None}")
            logger.error(f"   widgets_ready={self._widgets_ready}")
            logger.error(f"   dockwidget_ready={self._is_dockwidget_ready_for_filtering()}")
            return
        logger.info("✓ Task parameters built successfully")

        # Dispatch based on task type
        # E7-S1: Wrap all dispatches in try/except to prevent total failure
        try:
            if task_name in ('filter', 'unfilter', 'reset'):
                # Filter operations
                self._execute_filter_task(task_name, task_parameters)
            elif task_name in ('add_layers', 'remove_layers'):
                # Layer management operations
                self._execute_layer_task(task_name, task_parameters)
            elif task_name == 'remove_all_layers':
                self._handle_remove_all_layers()
            elif task_name in ('new_project', 'project_read'):
                self._handle_project_initialization(task_name)
            elif task_name == 'undo':
                self.handle_undo()
            elif task_name == 'redo':
                self.handle_redo()
            else:
                logger.warning(f"_legacy_dispatch_task: Unknown task {task_name}")
        except Exception as e:
            logger.error(f"_legacy_dispatch_task failed for {task_name}: {e}", exc_info=True)
            iface.messageBar().pushCritical("FilterMate", QCoreApplication.translate("FilterMateApp", "Error executing {0}: {1}").format(task_name, mask_sensitive_text(str(e))))

    def _show_degraded_mode_warning(self):
        """Show one-time warning that plugin is running in degraded mode."""
        if hasattr(self, '_degraded_mode_warning_shown'):
            return  # Already shown

        # Mark as shown
        self._degraded_mode_warning_shown = True

        # Show non-blocking warning message
        try:
            iface.messageBar().pushWarning(
                "FilterMate",
                QCoreApplication.translate("FilterMateApp",
                    "Plugin running in degraded mode (hexagonal services unavailable). "
                    "Performance may be reduced.")
            )
            logger.warning("FilterMate running in DEGRADED MODE - hexagonal services unavailable")
        except Exception as e:
            logger.debug(f"Could not show degraded mode warning: {e}")

    def _save_current_layer_before_filter(self):
        """Save current layer reference before filtering to restore after."""
        self._current_layer_before_filter = self.dockwidget.current_layer if self.dockwidget else None
        if self._current_layer_before_filter:
            try:
                self._current_layer_id_before_filter = self._current_layer_before_filter.id()
                logger.info("v4.1: 💾 Saved current_layer before filtering")
            except (RuntimeError, AttributeError):
                self._current_layer_id_before_filter = None
        else:
            self._current_layer_id_before_filter = None

    def _set_filter_protection_flags(self, current_layer):
        """Set protection flags and disconnect signals during filtering."""
        import time
        if not self.dockwidget: return
        if self._current_layer_id_before_filter: self.dockwidget._saved_layer_id_before_filter = self._current_layer_id_before_filter
        # A new task: the timers of the previous post-filter window must not unblock the combo box during it.
        self.dockwidget._combo_protection_gen = getattr(self.dockwidget, '_combo_protection_gen', 0) + 1
        self.dockwidget._end_post_filter_window = None
        # A layer picked from now on is only shown by the combo box: applied when the task is over. Still blocked
        # by the task this one cancels (a second click on Filter): a layer picked during that one counts too.
        if not (self.dockwidget.comboBox_filtering_current_layer.signalsBlocked()
                and getattr(self.dockwidget, '_combo_blocked_at', None)):
            self.dockwidget._combo_blocked_at = time.perf_counter()
        self.dockwidget._filtering_in_progress = True
        try:
            self.dockwidget.manageSignal(["FILTERING", "CURRENT_LAYER"], 'disconnect')
            self.dockwidget.comboBox_filtering_current_layer.blockSignals(True)
            self.dockwidget.manageSignal(["QGIS", "LAYER_TREE_VIEW"], 'disconnect')
        except Exception:  # nosec B110 - Signal may already be disconnected - expected during filtering protection
            pass

    def _filter_engine_task_succeeded(self, task, generation, current_layer_id_before_filter,
                                      task_name, source_layer, task_parameters):
        """taskCompleted of a filter / unfilter / reset task: its results, unless it was replaced.

        2026-10-17: a task canceled by a second click on Filter (or by QGIS, a
        layer removed) can still complete. Its completion ran as the newer
        task's: history pushed, canvas zoomed, and the combo-box protection of
        the running task released. Such a task now ends as a terminated one
        (nothing done when a newer task owns the protection).

        Args:
            task: The FilterEngineTask that completed.
            generation: ``_combo_protection_gen`` when the task was launched.
            current_layer_id_before_filter: Current layer when the task was launched.
            task_name: 'filter', 'unfilter' or 'reset'.
            source_layer: The source layer of the task.
            task_parameters: The task's own parameters.
        """
        try:
            canceled = task.isCanceled()
        except RuntimeError:  # task deleted meanwhile
            canceled = True
        replaced = (self.dockwidget is not None
                    and getattr(self.dockwidget, '_combo_protection_gen', None) != generation)
        if canceled or replaced:
            logger.info(f"Filter task '{task_name}' {'canceled' if canceled else 'replaced'}: results ignored")
            self._filter_engine_task_terminated(generation, current_layer_id_before_filter)
            return
        source_layer = self._layer_in_project(source_layer)
        if source_layer is None:
            # removed meanwhile: nothing to report on, no error either
            logger.info(f"Filter task '{task_name}': source layer removed meanwhile, results ignored")
            self._filter_engine_task_terminated(generation, current_layer_id_before_filter)
            return
        self.filter_engine_task_completed(task_name, source_layer, task_parameters)

    @staticmethod
    def _layer_in_project(layer):
        """The layer if it is still in the project (its C++ object alive), else None."""
        try:
            if layer is None or sip.isdeleted(layer):
                return None
            return QgsProject.instance().mapLayer(layer.id())
        except RuntimeError:  # deleted between the checks
            return None

    def _filter_engine_task_terminated(self, generation, current_layer_id_before_filter):
        """A filter / unfilter / reset task failed or was canceled: its protection ends as after a completed one.

        Only the completion (FilterResultHandler) undid _set_filter_protection_flags: after a failed or
        canceled task the current-layer combo box stayed blocked and the filtering flag set, the panel
        ignored every layer change. A newer task (cancel and relaunch) owns the protection: left alone.
        """
        if getattr(self, '_unloading', False) or self.dockwidget is None:
            return
        if getattr(self.dockwidget, '_combo_protection_gen', None) != generation:
            return
        if getattr(self, '_removing_all_layers', False):
            self._release_filter_protection(reconnect=False)
            return
        if self._filter_result_handler:
            self._filter_result_handler.handle_task_terminated(current_layer_id_before_filter)

    def _release_filter_protection(self, reconnect):
        """Lift _set_filter_protection_flags at once, without a post-filter window.

        For a task that ends while the project closes (no window over its layers; ``reconnect`` False: the
        teardown disconnected the panel's signals, the next project connects them) or whose completion
        failed. Else the panel kept waiting for the task: layer picks shown, never applied, and
        get_project_layers_from_app skipped the next project's layers.
        """
        if self.dockwidget is None:
            return
        self.dockwidget._filtering_in_progress = False
        try:
            self.dockwidget.comboBox_filtering_current_layer.blockSignals(False)
            if reconnect:
                self.dockwidget.manageSignal(["FILTERING", "CURRENT_LAYER"], 'connect', 'layerChanged')
        except (RuntimeError, AttributeError) as e:  # widgets deleted with the dock
            logger.debug(f"Filter protection not fully lifted: {e}")

    def _show_filter_start_message(self, task_name, task_parameters, layers_props, layers, current_layer):
        """Show informational message about filtering operation starting."""
        # Determine dominant backend from distant layers
        # PRIORITY v4.0.8: PostgreSQL > Spatialite > OGR (PostgreSQL first for performance)
        distant_types = [lp.get("layer_provider_type", "unknown") for lp in layers_props]
        provider_type = ('postgresql' if 'postgresql' in distant_types else
                        'spatialite' if 'spatialite' in distant_types else
                        distant_types[0] if distant_types else
                        task_parameters["infos"].get("layer_provider_type", "unknown"))

        # Check for forced backends
        is_fallback = False
        if forced := (getattr(self.dockwidget, 'forced_backends', {}) if self.dockwidget else {}):
            all_ids = [current_layer.id()] + [layer_item.id() for layer_item in layers]
            forced_types = set(forced.get(lid) for lid in all_ids if lid in forced)
            if len(forced_types) == 1 and None not in forced_types:
                provider_type = list(forced_types)[0]
                is_fallback = (provider_type == 'ogr')

        # Check PostgreSQL fallback, on the PostgreSQL layers of the filter. Read on the source alone, PostgreSQL
        # targets filtered from a GeoPackage were said « OGR (fallback) »: the value of a layer that is not a
        # PostgreSQL one is False (2026-12-21).
        if not is_fallback and provider_type == 'postgresql':
            is_fallback = any(
                props.get("postgresql_connection_available", True) is False
                for props in [task_parameters["infos"], *layers_props]
                if props.get("layer_provider_type") == 'postgresql')

        show_backend_info(provider_type, len(layers) + 1, operation=task_name, is_fallback=is_fallback)

    def _freeze_canvas_for_task(self, task_name):
        """Freeze the canvas for the duration of a filter/unfilter/reset task.

        PERF 2026-09-12: every setSubsetString issued by the worker (PostgreSQL
        targets are filtered there) asks the canvas for a repaint. With 17
        targets that was up to 17 renders of the whole project, each querying
        the database, while the cascade was still running. A frozen canvas
        ignores those requests; it is thawed and refreshed once when the task
        completes or terminates, or by a watchdog after
        CANVAS_FREEZE_WATCHDOG_MS. Returns the token that identifies this
        freeze (a later task's freeze supersedes it).
        """
        self._canvas_freeze_token = getattr(self, '_canvas_freeze_token', 0) + 1
        token = self._canvas_freeze_token
        try:
            canvas = iface.mapCanvas() if iface is not None else None
            if canvas is None:
                return token
            canvas.stopRendering()
            canvas.freeze(True)
            self._canvas_frozen_token = token
            # UX 2026-09-14: the canvas stays still for the whole task, so show a
            # busy cursor (arrow + spinner: the panel stays usable) until the
            # same thaw that refreshes the canvas.
            try:
                previous = getattr(self, '_busy_cursor_lease', None)
                if previous is not None:
                    previous.close()
                button_name = self.TASK_BUTTONS.get(task_name, '')
                button = getattr(self.dockwidget, button_name, None) if button_name and self.dockwidget else None
                self._busy_cursor_lease = CursorLease([self.dockwidget, button])
                self._busy_cursor_token = token
            except Exception as exc:
                logger.debug(f"Busy cursor skipped for {task_name}: {exc}")
            # The superseded task thaws with a stale token (a no-op): its button is released here.
            previous_task = getattr(self, '_busy_task_name', None)
            if previous_task is not None and previous_task != task_name:
                self._set_task_button_down(previous_task, False)
            self._set_task_button_down(task_name, True)
            app_ref = weakref.ref(self)  # the timer must not keep the app alive after unload
            QTimer.singleShot(
                CANVAS_FREEZE_WATCHDOG_MS,
                lambda tok=token, tn=task_name: (
                    app_ref() is not None and app_ref()._unfreeze_canvas_after_task(tok, watchdog_task=tn)
                )
            )
        except Exception as exc:  # headless/test contexts without a canvas
            logger.debug(f"Canvas freeze skipped for {task_name}: {exc}")
        return token

    TASK_BUTTONS = {'filter': 'pushButton_action_filter', 'unfilter': 'pushButton_action_unfilter'}

    def _set_task_button_down(self, task_name, down):
        """Show the Filter / Unfilter button pressed while its task runs.

        UX 2026-09-14: the button stays enabled (a second click cancels the
        running task and relaunches, see _cancel_conflicting_tasks), so the
        pressed look is the only cue that the task is in progress.
        """
        button_name = self.TASK_BUTTONS.get(task_name)
        self._busy_task_name = task_name if down else None
        if button_name is None or self.dockwidget is None:
            return
        try:
            button = getattr(self.dockwidget, button_name, None)
            if button is not None:
                button.setDown(bool(down))
        except Exception as exc:  # widget already deleted
            logger.debug(f"Task button state skipped: {exc}")

    def _unfreeze_canvas_after_task(self, token, watchdog_task=None):
        """Thaw the canvas frozen by _freeze_canvas_for_task, once, and refresh it."""
        if getattr(self, '_canvas_frozen_token', None) != token:
            return
        if getattr(self, '_busy_cursor_token', None) == token:
            self._busy_cursor_token = None
            try:
                lease = getattr(self, '_busy_cursor_lease', None)
                if lease is not None:
                    lease.close()
                    self._busy_cursor_lease = None
            except Exception as exc:
                logger.debug(f"Busy cursor restore failed: {exc}")
        self._set_task_button_down(getattr(self, '_busy_task_name', None), False)
        if watchdog_task is not None:
            logger.warning(
                f"Canvas thawed by the watchdog {CANVAS_FREEZE_WATCHDOG_MS} ms after the {watchdog_task} task started"
            )
        try:
            canvas = iface.mapCanvas()
            if canvas.isFrozen():
                canvas.freeze(False)
                canvas.refresh()
        except Exception as exc:
            # keep the token: the watchdog (or the next signal) tries again
            logger.warning(f"Canvas thaw failed, will retry: {exc}")
            return
        self._canvas_frozen_token = None

    def forget_filter_history(self):
        """The project closed: the steps of its vector filters go with it (audit of 2026-12-08, H1)."""
        if self._undo_redo_handler:
            self._undo_redo_handler.forget_project()
        self.update_undo_redo_buttons()

    def _filter_task_running(self) -> bool:
        """True while a Filter, Unfilter or Reset task is queued or running (audit of 2026-12-08, H8)."""
        return self._task_running('filter', 'unfilter', 'reset')

    def _task_running(self, *names) -> bool:
        """True while a task of ``tasks_descriptions`` with one of these names is queued or running."""
        running = {self.tasks_descriptions.get(name) for name in names} - {None}
        try:
            return any(task.description() in running for task in QgsApplication.taskManager().activeTasks())
        except (RuntimeError, AttributeError):
            return False

    def _cancel_conflicting_tasks(self):
        """Cancel any conflicting filter tasks that are currently running."""
        try:
            active_tasks = QgsApplication.taskManager().activeTasks()
            for active_task in active_tasks:
                key_active_task = [k for k, v in self.tasks_descriptions.items()
                                   if v == active_task.description()]
                if key_active_task and key_active_task[0] in ('filter', 'reset', 'unfilter'):
                    active_task.cancel()
        except (IndexError, KeyError, AttributeError):
            pass

    def manage_task(self, task_name, data=None):
        """
        Orchestrate FilterMate tasks via TaskOrchestrator.

        v4.1.0: Restored from before_migration with full guards and protections.
        """
        if getattr(self, '_unloading', False):
            return
        if task_name in ('filter', 'unfilter', 'reset', 'export') and _api_operation_running():
            iface.messageBar().pushWarning(
                "FilterMate", QCoreApplication.translate(
                    "FilterMateApp", "A FilterMate API operation is running. Wait for it to finish."))
            return
        if _refuse_during_panel_pass(task_name):
            return
        if task_name == 'remove_all_layers':
            self._handle_remove_all_layers()
            return
        if task_name in ('project_read', 'new_project'):
            self._removing_all_layers = False
        elif getattr(self, '_removing_all_layers', False):
            return

        logger.debug(f"manage_task: task_name={task_name}, data={data is not None}")

        if task_name not in self.tasks_descriptions:
            raise ValueError(f"Unknown task: {task_name}")

        # v4.1.0: STABILITY FIX - Check and reset stale flags before processing
        self._check_and_reset_stale_flags()

        # v4.1.0: CRITICAL - Skip layersAdded signals during project initialization
        if task_name == 'add_layers' and self._initializing_project:
            logger.debug("Skipping add_layers - project initialization in progress")
            return
        if task_name == 'add_layers':
            # The settings of the layers go under the current project: bound first when none is (2026-11-24,
            # Project > Close then a layer added)
            self.ensure_project_bound()

        # PERF 2026-09-12: "project open → panel ready" starts at the latest with
        # the first layer registration (handle_project_initialization starts it
        # earlier when it runs); it ends in LayerTaskCompletionHandler.
        if task_name == 'add_layers' and perf_elapsed_ms("project_open") is None:
            perf_mark_start("project_open")

        # v4.1.0: STABILITY FIX - Queue concurrent add_layers tasks
        if task_name == 'add_layers':
            max_queue_size = STABILITY_CONSTANTS.get('MAX_ADD_LAYERS_QUEUE', 5)
            if self._pending_add_layers_tasks > 0:
                if len(self._add_layers_queue) >= max_queue_size:
                    logger.warning(f"⚠️ STABILITY: add_layers queue full ({max_queue_size}), dropping oldest")
                    self._add_layers_queue.pop(0)
                logger.debug(f"Queueing add_layers - {self._pending_add_layers_tasks} task(s) in progress")
                self._add_layers_queue.append(data)
                return
            self._pending_add_layers_tasks += 1
            logger.debug(f"Starting add_layers (pending: {self._pending_add_layers_tasks})")

        # v4.1.0: Guard - Ensure dockwidget is initialized for most tasks
        if task_name not in ('remove_all_layers', 'project_read', 'new_project', 'add_layers'):
            if self.dockwidget is None or not hasattr(self.dockwidget, 'widgets_initialized') or not self.dockwidget.widgets_initialized:
                logger.debug(f"Task '{task_name}' called before dockwidget initialization, deferring by 500ms...")
                weak_self = weakref.ref(self)
                captured_task_name, captured_data = task_name, data

                def safe_deferred_task():
                    strong_self = weak_self()
                    if strong_self is not None:
                        strong_self.manage_task(captured_task_name, captured_data)
                QTimer.singleShot(500, safe_deferred_task)
                return

        # v4.1.0: CRITICAL - For filtering tasks, ensure widgets are ready with retry logic
        if task_name in ('filter', 'unfilter', 'reset'):
            if not hasattr(self, '_filter_retry_count'):
                self._filter_retry_count = {}

            retry_key = f"{task_name}_{id(data)}"
            retry_count = self._filter_retry_count.get(retry_key, 0)

            is_ready = self._is_dockwidget_ready_for_filtering()

            if not is_ready:
                if retry_count >= 10:  # Max 10 retries = 5 seconds
                    logger.error(f"❌ GIVING UP: Task '{task_name}' not ready after {retry_count} retries")
                    iface.messageBar().pushCritical(
                        QCoreApplication.translate("FilterMateApp", "FilterMate ERROR"),
                        QCoreApplication.translate("FilterMateApp", "Cannot execute {0}: widget initialization failed.").format(task_name)
                    )
                    self._filter_retry_count[retry_key] = 0
                    # EMERGENCY FALLBACK
                    if hasattr(self.dockwidget, 'widgets_initialized') and self.dockwidget.widgets_initialized:
                        logger.warning("⚠️ EMERGENCY: Forcing _widgets_ready = True")
                        self._widgets_ready = True
                        weak_self = weakref.ref(self)
                        captured_tn, captured_d = task_name, data

                        def safe_emergency_retry():
                            strong_self = weak_self()
                            if strong_self is not None:
                                strong_self.manage_task(captured_tn, captured_d)
                        QTimer.singleShot(100, safe_emergency_retry)
                    return

                self._filter_retry_count[retry_key] = retry_count + 1
                logger.debug(f"Task '{task_name}' deferring 500ms (attempt {retry_count + 1}/10)")
                weak_self = weakref.ref(self)
                captured_tn, captured_d = task_name, data

                def safe_filter_retry():
                    strong_self = weak_self()
                    if strong_self is not None:
                        strong_self.manage_task(captured_tn, captured_d)
                QTimer.singleShot(500, safe_filter_retry)
                return
            else:
                # Success! Reset counter
                self._filter_retry_count[retry_key] = 0

        # Sync PROJECT_LAYERS from dockwidget
        if self.dockwidget is not None:
            self.PROJECT_LAYERS = self.dockwidget.PROJECT_LAYERS
            self.CONFIG_DATA = self.dockwidget.CONFIG_DATA

        # Edit mode guard: cannot apply subset string on a layer being edited
        if task_name in ('filter', 'unfilter'):
            edit_mode_layers = self._get_edit_mode_layers_for_filter()
            if edit_mode_layers:
                if not self._handle_edit_mode_before_task(edit_mode_layers, task_name):
                    return

        # Dispatch via TaskOrchestrator or fallback
        if self._task_orchestrator:
            try:
                logger.debug(f"Using TaskOrchestrator to dispatch {task_name}")
                self._task_orchestrator.dispatch_task(task_name, data)
                return
            except Exception as e:
                logger.error(f"TaskOrchestrator failed: {e}, using fallback")

        # Fallback: legacy dispatch
        logger.debug(f"Using legacy dispatch for {task_name}")
        self._legacy_dispatch_task(task_name, data)

    def _safe_cancel_all_tasks(self, keep_exports=False, wait=False):
        """Safely cancel all tasks via TaskManagementService (``keep_exports``: F5 leaves a running export; ``wait``:
        until they have left the layers of the project)."""
        service = self._get_task_management_service()
        if service:
            service.safe_cancel_all_tasks(keep_exports=keep_exports, wait=wait)
        else:
            logger.warning("TaskManagementService unavailable - cannot cancel tasks safely")

    def _cancel_layer_tasks(self, layer_id):
        """Cancel all tasks for layer_id via TaskManagementService."""
        service = self._get_task_management_service()
        if service:
            service.cancel_layer_tasks(layer_id, self.dockwidget)
        else:
            logger.warning("TaskManagementService not available, cannot cancel layer tasks")

    def _handle_layer_task_terminated(self, task_name, results_delivered=False, layer_ids=()):
        """Handle layer management task termination (failure or cancellation) to prevent stuck UI.

        Args:
            task_name: 'add_layers' or 'remove_layers'.
            results_delivered: The task emitted resultingLayers first: its completion already
                released the add_layers counter.
            layer_ids: The ids of the layers the task was given.
        """
        if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
            return
        logger.warning(f"Layer management task '{task_name}' was terminated")

        # STABILITY FIX: Reset counters and flags on task failure using tracked flags
        if task_name == 'add_layers':
            if self._pending_add_layers_tasks > 0 and not results_delivered:
                self._pending_add_layers_tasks -= 1
                logger.debug(f"Reset add_layers counter after termination (remaining: {self._pending_add_layers_tasks})")
            if self._loading_new_project:
                logger.warning("Resetting _loading_new_project flag after task termination")
                self._set_loading_flag(False)
            if self._initializing_project:
                logger.warning("Resetting _initializing_project flag after task termination")
                self._set_initializing_flag(False)

        # Check if we still need to initialize the UI
        if self.dockwidget is None:
            return

        # STABILITY FIX: Release dockwidget busy flag
        if hasattr(self.dockwidget, '_plugin_busy'):
            self.dockwidget._plugin_busy = False

        if task_name == 'remove_layers':
            # 2026-12-30: canceled in the task list of QGIS, a removal left every layer of its group registered for good.
            # Those out of the project are forgotten here, not by another task that could be canceled as well.
            project = QgsProject.instance()
            gone = [layer_id for layer_id in layer_ids if layer_id in self.PROJECT_LAYERS
                    and (layer_id in self._removing_layer_ids or project.mapLayer(layer_id) is None)]
            if gone:
                self.layer_management_engine_task_completed(self.PROJECT_LAYERS, task_name, gone)
                return

        # If PROJECT_LAYERS is still empty, try to recover
        if len(self.PROJECT_LAYERS) == 0:
            logger.info("Task terminated with empty PROJECT_LAYERS, attempting recovery")

            # Get current vector layers from project
            current_layers = self._filter_usable_layers(list(self.PROJECT.mapLayers().values()))

            if len(current_layers) > 0:
                # 2026-12-27: an error that lasts started it again every 500 ms for ever, its message each time. After
                # MAX_RETRIES it is tried far apart: a file another program holds is let go some day, and the project
                # is registered then without F5. A batch one of whose layers left the project (QGIS canceled it) is no
                # error: not counted.
                project = QgsProject.instance()
                if all(project.mapLayer(layer_id) is not None for layer_id in layer_ids):
                    self._layer_recoveries += 1
                delay = STABILITY_CONSTANTS['LAYER_RETRY_DELAY_MS']
                if self._layer_recoveries > STABILITY_CONSTANTS['MAX_RETRIES']:
                    delay = STABILITY_CONSTANTS['LAYER_RETRY_SLOW_DELAY_MS']
                    logger.error(f"Recovery: add_layers still fails after {self._layer_recoveries - 1} retries, "
                                 f"next one in {delay // 1000} s")
                # Retry add_layers with a delay
                logger.info(f"Recovery: Retrying add_layers with {len(current_layers)} layers")
                # STABILITY FIX: Use weakref to prevent access violations
                weak_self = weakref.ref(self)

                def safe_layer_retry():
                    strong_self = weak_self()
                    if strong_self is not None:
                        # Read again (2026-12-27): no task is made with a layer destroyed since, and none when they
                        # were all registered meanwhile (F5, or the error over before a retry far apart)
                        layers = strong_self._filter_usable_layers(list(strong_self.PROJECT.mapLayers().values()))
                        if any(layer.id() not in strong_self.PROJECT_LAYERS for layer in layers):
                            strong_self.manage_task('add_layers', layers)
                QTimer.singleShot(delay, safe_layer_retry)
            else:
                logger.info("No layers available after task termination")
                if hasattr(self.dockwidget, 'backend_indicator_label') and self.dockwidget.backend_indicator_label:
                    self.dockwidget.backend_indicator_label.setText("...")
                    self.dockwidget.backend_indicator_label.setStyleSheet(  # FilterMate 5 design: waiting badge
                        "QLabel#label_backend_indicator{color:#141414;background-color:#bdbdbd;font-size:8pt;font-weight:600;padding:3px 10px;border-radius:4px;border:none;}"
                    )
        else:
            if task_name == 'add_layers' and not results_delivered:
                weak_self = weakref.ref(self)
                # Looked at now: a layer back under the same id before the delay is over (a turn of the agent undone)
                # would hide that it left
                project = QgsProject.instance()
                lost = any(project.mapLayer(layer_id) is None for layer_id in layer_ids)

                def safe_resume():
                    strong_self = weak_self()
                    if strong_self is not None:
                        strong_self._resume_add_layers(layer_ids, lost)
                QTimer.singleShot(STABILITY_CONSTANTS['LAYER_RETRY_DELAY_MS'], safe_resume)
            logger.info("Task terminated but PROJECT_LAYERS has data, refreshing UI")
            self.dockwidget.get_project_layers_from_app(self.PROJECT_LAYERS, self.PROJECT)

    def _resume_add_layers(self, layer_ids, lost=False):
        """Go on with the additions once an add_layers ended without results.

        2026-12-27: QGIS cancels the task when one of its layers leaves the project. The rest of the batch was unknown
        until F5, and the additions that waited for its end until the next one. The rest is registered again only when
        a layer left: the batch is smaller each time, so this ends, and a task that failed or was canceled by hand does
        not start again by itself.

        Args:
            layer_ids: The ids of the layers the task was given.
            lost: One of them was out of the project when the task ended (it may be back since).
        """
        if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
            return
        project = QgsProject.instance()
        left = [layer for layer in (project.mapLayer(layer_id) for layer_id in layer_ids) if layer is not None]
        if left and (lost or len(left) < len(layer_ids)):
            logger.info(f"add_layers canceled, {len(layer_ids) - len(left)} layer(s) removed: {len(left)} to register again")
            self._add_layers_queue.insert(0, left)
        if self._add_layers_queue and self._pending_add_layers_tasks == 0:  # else at the end of the one running
            self._process_add_layers_queue()

    def _process_add_layers_queue(self):
        """
        Process queued add_layers operations.

        .. deprecated:: 4.0.0
            Delegates to TaskManagementService.process_add_layers_queue()

        Processes the first queued add_layers operation from self._add_layers_queue.
        Called after a previous add_layers task completes or from safety timer.

        2026-10-17: the service is handed this queue - the one manage_task
        fills. It processed its own, always empty: layers added during an
        add_layers task were never registered.
        """
        service = self._get_task_management_service()
        if service:
            def run_queued(task_name, layers):
                # layers removed from the project while they waited are left out
                usable = self._filter_usable_layers(layers or [])
                if usable:
                    self.manage_task(task_name, usable)
                elif self._add_layers_queue:  # nothing starts, whose end would process the next ones (2026-12-27)
                    QTimer.singleShot(0, self._process_add_layers_queue)

            service.process_add_layers_queue(run_queued, queue=self._add_layers_queue)
        else:
            logger.warning("TaskManagementService not available, cannot process queue")

    def _warm_query_cache_for_layers(self):
        """Pre-warm query cache for loaded layers to reduce cold-start latency."""
        if not self.PROJECT_LAYERS: return
        try:
            from .infrastructure.cache import warm_cache_for_project
            layers_info = [{'id': lid, 'provider_type': linfo.get('layer_provider_type', 'unknown')}
                          for lid, linfo in self.PROJECT_LAYERS.items()
                          if linfo.get('layer') and is_valid_layer(linfo.get('layer'))]
            if layers_info:
                warmed = warm_cache_for_project(layers_info, ['equals', 'intersects', 'contains', 'within'])
                if warmed > 0: logger.debug(f"Pre-warmed {warmed} cache entries for {len(layers_info)} layers")
        except Exception as e: logger.debug(f"Cache warmup skipped (optional): {e}")

    def _get_edit_mode_layers_for_filter(self):
        """
        Return all layers currently in edit mode that block filtering/unfiltering.

        Checks both the source (current) layer and all target (distant) layers.
        QGIS does not allow applying setSubsetString on a layer in edit mode.

        Returns:
            list: List of QgsVectorLayer objects in edit mode (empty if none).
        """
        if not self.dockwidget:
            return []

        # The target (distant) layers from PROJECT_LAYERS[id]["filtering"]["layers_to_filter"]
        current_layer = self.dockwidget.current_layer
        distant_ids = []
        if current_layer and current_layer.id() in self.PROJECT_LAYERS:
            distant_ids = self.PROJECT_LAYERS[current_layer.id()].get("filtering", {}).get("layers_to_filter", [])
        return self._edit_mode_layers(current_layer, distant_ids)

    def _edit_mode_layers(self, source_layer, target_ids):
        """The source layer and the targets (by id) in edit mode: setSubsetString is refused on them."""
        edit_layers = []
        if source_layer and hasattr(source_layer, 'isEditable') and source_layer.isEditable():
            edit_layers.append(source_layer)
        for layer_id in target_ids:
            layer = QgsProject.instance().mapLayer(layer_id)
            if layer and hasattr(layer, 'isEditable') and layer.isEditable():
                if layer not in edit_layers:
                    edit_layers.append(layer)
        return edit_layers

    def _get_edit_mode_layer_for_filter(self):
        """
        Legacy alias: return the first layer in edit mode, or None.

        .. deprecated::
            Use _get_edit_mode_layers_for_filter() instead.
        """
        layers = self._get_edit_mode_layers_for_filter()
        return layers[0] if layers else None

    def _handle_edit_mode_before_task(self, edit_layers, task_name):
        """
        Show an interactive dialog when layers are in edit mode before filtering/unfiltering.

        Offers three choices:
        - Save changes (commitChanges) then proceed with the task.
        - Discard changes (rollBack) then proceed with the task.
        - Cancel: abort the task, leaving layers in their current state.

        Args:
            edit_layers (list): QgsVectorLayer objects currently in edit mode.
            task_name (str): 'filter' or 'unfilter', used to label the buttons.

        Returns:
            bool: True if the task can proceed, False to abort.
        """
        layer_names = '\n'.join(f'  • "{layer_item.name()}"' for layer_item in edit_layers)

        if task_name == 'filter':
            task_label = QCoreApplication.translate("FilterMateApp", "filter")
        else:
            task_label = QCoreApplication.translate("FilterMateApp", "unfilter")

        msg = QMessageBox()
        msg.setWindowTitle(QCoreApplication.translate("FilterMateApp", "FilterMate – Edit Mode Detected"))
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setText(
            QCoreApplication.translate(
                "FilterMateApp",
                "The following layer(s) are currently in edit mode:\n"
                "{0}\n\n"
                "QGIS cannot apply filters while a layer is being edited.\n"
                "What would you like to do?"
            ).format(layer_names)
        )

        commit_btn = msg.addButton(
            QCoreApplication.translate(
                "FilterMateApp",
                "Save Changes & {0}"
            ).format(task_label.capitalize()),
            QMessageBox.ButtonRole.AcceptRole
        )
        rollback_btn = msg.addButton(
            QCoreApplication.translate(
                "FilterMateApp",
                "Discard Changes & {0}"
            ).format(task_label.capitalize()),
            QMessageBox.ButtonRole.DestructiveRole
        )
        cancel_btn = msg.addButton(
            QCoreApplication.translate("FilterMateApp", "Cancel"),
            QMessageBox.ButtonRole.RejectRole
        )
        msg.setDefaultButton(cancel_btn)

        msg.exec()
        clicked = msg.clickedButton()

        if clicked == commit_btn:
            for layer in edit_layers:
                try:
                    if hasattr(layer, 'isEditable') and layer.isEditable():
                        if not layer.commitChanges():
                            show_warning(
                                QCoreApplication.translate(
                                    "FilterMateApp",
                                    "Could not save changes for layer \"{0}\". "
                                    "Operation cancelled."
                                ).format(layer.name())
                            )
                            return False
                except Exception as e:
                    logger.warning(f"commitChanges failed for '{layer.name()}': {e}")
                    show_warning(
                        QCoreApplication.translate(
                            "FilterMateApp",
                            "Could not save changes for layer \"{0}\". "
                            "Operation cancelled."
                        ).format(layer.name())
                    )
                    return False
            return True

        elif clicked == rollback_btn:
            for layer in edit_layers:
                try:
                    if hasattr(layer, 'isEditable') and layer.isEditable():
                        layer.rollBack()
                except Exception as e:
                    logger.warning(f"rollBack failed for '{layer.name()}': {e}")
            return True

        else:
            # User clicked Cancel – abort the task
            return False

    def _is_dockwidget_ready_for_filtering(self):
        """Check if dockwidget is fully ready for filtering."""
        if not self.dockwidget:
            logger.debug("Dockwidget not ready: dockwidget is None"); return False

        # Sync _widgets_ready flag if dockwidget.widgets_initialized is True
        if not self._widgets_ready and hasattr(self.dockwidget, 'widgets_initialized') and self.dockwidget.widgets_initialized:
            logger.warning("⚠️ FALLBACK: Syncing _widgets_ready flag")
            self._widgets_ready = True

        # Check readiness conditions
        if not self._widgets_ready or not getattr(self.dockwidget, 'widgets_initialized', False):
            logger.debug("Dockwidget not ready: widgets not initialized"); return False
        if hasattr(self.dockwidget, 'cbb_layers') and self.dockwidget.cbb_layers and self.dockwidget.cbb_layers.count() == 0:
            logger.debug("Dockwidget not ready: layer combobox empty"); return False
        if not self.dockwidget.current_layer:
            logger.debug("Dockwidget not ready: no current layer"); return False

        logger.debug("✓ Dockwidget ready for filtering")
        return True

    def _on_widgets_initialized(self):
        """Callback when dockwidget widgets are initialized (via widgetsInitialized signal)."""
        logger.info("✓ Received widgetsInitialized signal - dockwidget ready for operations")
        self._widgets_ready = True
        logger.debug(f"_widgets_ready set to: {self._widgets_ready}")

        # If we have PROJECT_LAYERS but UI wasn't refreshed yet, do it now
        if len(self.PROJECT_LAYERS) > 0:
            logger.debug(f"Refreshing UI with {len(self.PROJECT_LAYERS)} existing layers")
            self.dockwidget.get_project_layers_from_app(self.PROJECT_LAYERS, self.PROJECT)

        # Process any queued add_layers operations now that widgets are ready
        if self._add_layers_queue and self._pending_add_layers_tasks == 0:
            logger.info(f"Widgets ready - processing {len(self._add_layers_queue)} queued add_layers operations")
            # STABILITY FIX: Use weakref to prevent access violations
            weak_self = weakref.ref(self)

            def safe_process_queue():
                strong_self = weak_self()
                if strong_self is not None:
                    strong_self._process_add_layers_queue()
            QTimer.singleShot(100, safe_process_queue)

    def on_remove_layer_task_begun(self):
        """Called when layer removal task begins. Cleanup UI before layers are removed."""
        # 2026-11-06: first, as for a project change (layer_lifecycle_service). Cleared with its signals
        # connected, the combo ran a chain that processes events: the results of a short task landed
        # during this method, and the disconnection after them was never undone (deaf dock).
        if not self.dockwidget:
            return
        self.dockwidget.disconnect_widgets_signals()

        # CRITICAL: Clear layer combo box before layers are removed to prevent access violations
        if self.dockwidget and hasattr(self.dockwidget, 'comboBox_filtering_current_layer'):
            try:
                # Check if current layer is about to be removed
                current_layer = self.dockwidget.current_layer
                if current_layer:
                    # Clear if it's the current layer being removed
                    self.dockwidget.comboBox_filtering_current_layer.setLayer(None)
                    logger.debug("FilterMate: Cleared layer combo during remove_layers task")
            except Exception as e:
                logger.debug(f"FilterMate: Error clearing layer combo in on_remove_layer_task_begun: {e}")

        # CRITICAL: Clear QgsFeaturePickerWidget before layers are removed
        # The widget has an internal timer that can cause access violation if layer is destroyed
        if self.dockwidget and hasattr(self.dockwidget, 'mFeaturePickerWidget_exploring_single_selection'):
            try:
                self.dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
                logger.debug("FilterMate: Cleared FeaturePickerWidget during remove_layers task")
            except Exception as e:
                logger.debug(f"FilterMate: Error clearing FeaturePickerWidget in on_remove_layer_task_begun: {e}")

        # v4.1.5: Skip reset during filtering - the filter result handler already configured
        # the widget, and destroying it now would leave it unconfigured because
        # get_project_layers_from_app() early-returns while _filtering_in_progress is True.
        # Per-layer cleanup is handled by _handle_remove_layers → remove_list_widget().
        if not getattr(self.dockwidget, '_filtering_in_progress', False):
            self.dockwidget.reset_multiple_checkable_combobox()
        else:
            logger.debug("v4.1.5: Skipped reset_multiple_checkable_combobox during filtering")

    # ========================================
    # CONTROLLER DELEGATION (v3.0 MIG-025)
    # ========================================

    def _try_delegate_to_controller(self, task_name: str, data=None) -> bool:
        """
        Try to delegate task to hexagonal architecture controllers (Strangler Fig pattern).

        This method implements the progressive migration strategy:
        1. Check if hexagonal architecture is available
        2. Verify controller integration is setup
        3. Attempt delegation to appropriate controller
        4. Automatic fallback to legacy code if delegation fails

        Args:
            task_name: Name of the task ('filter', 'unfilter', 'reset')
            data: Optional task-specific data

        Returns:
            True if delegation succeeded (use hexagonal path)
            False to use legacy code path
        """
        # Check prerequisites
        if not HEXAGONAL_AVAILABLE:
            logger.debug(f"Delegation skipped for '{task_name}': hexagonal architecture not available")
            return False

        if self.dockwidget is None:
            logger.debug(f"Delegation skipped for '{task_name}': dockwidget not available")
            return False

        # Get controller integration from dockwidget
        integration = getattr(self.dockwidget, '_controller_integration', None)
        if integration is None:
            logger.debug(f"Delegation skipped for '{task_name}': controller integration is None")
            return False

        if not integration.enabled:
            logger.debug(f"Delegation skipped for '{task_name}': controller integration disabled")
            return False

        # Verify controllers are setup
        if not hasattr(integration, '_is_setup') or not integration._is_setup:
            logger.debug(f"Delegation skipped for '{task_name}': controllers not yet setup")
            return False

        try:
            # Always sync state before delegation
            integration.sync_from_dockwidget()

            # Delegate based on task type
            if task_name == 'filter':
                success = integration.delegate_execute_filter()
                if success:
                    logger.debug("✓ Filter executed via FilteringController (hexagonal)")
                    return True
                else:
                    logger.debug("FilteringController returned False, falling back to legacy")
                    return False

            elif task_name == 'unfilter':
                success = integration.delegate_execute_unfilter()
                if success:
                    logger.debug("✓ Unfilter executed via FilteringController (hexagonal)")
                    return True
                else:
                    logger.debug("Unfilter delegation returned False, falling back to legacy")
                    return False

            elif task_name == 'reset':
                success = integration.delegate_execute_reset()
                if success:
                    logger.debug("✓ Reset executed via FilteringController (hexagonal)")
                    return True
                else:
                    logger.debug("Reset delegation returned False, falling back to legacy")
                    return False

            else:
                logger.debug(f"No controller delegation available for task: {task_name}")
                return False

        except Exception as e:
            logger.warning(f"Controller delegation failed for '{task_name}': {e}", exc_info=True)
            logger.info("Falling back to legacy code path")
            return False

    def _build_layers_to_filter(self, current_layer):
        """Build list of layers to filter with validation. Delegates to LayerFilterBuilder."""
        if LayerFilterBuilder is not None:
            builder = LayerFilterBuilder(self.PROJECT_LAYERS, self.PROJECT)
            return builder.build_layers_to_filter(current_layer)

        # Minimal fallback (should not happen in normal operation)
        logger.warning("LayerFilterBuilder not available, using minimal fallback")
        layers_to_filter = []
        if current_layer.id() in self.PROJECT_LAYERS:
            raw_layers = self.PROJECT_LAYERS[current_layer.id()]["filtering"].get("layers_to_filter", [])
            for key in raw_layers:
                if key in self.PROJECT_LAYERS and self.PROJECT_LAYERS[key]["infos"].get("layer_provider_type") not in ("raster", "pointcloud"):
                    layers_to_filter.append(self.PROJECT_LAYERS[key]["infos"].copy())
        return layers_to_filter

    def _initialize_filter_history(self, current_layer, layers_to_filter, task_parameters):
        """Initialize filter history for source and associated layers.

        .. deprecated:: 4.0.0
            Delegates to UndoRedoHandler.initialize_filter_history()
        """
        if self._undo_redo_handler:
            self._undo_redo_handler.initialize_filter_history(
                current_layer, layers_to_filter, task_parameters
            )

    def _build_common_task_params(self, features, expression, layers_to_filter, include_history=False):
        """Build common task parameters for filter/unfilter/reset operations."""
        builder = self._get_task_builder()
        if builder:
            return builder.build_common_task_params(
                features=features, expression=expression, layers_to_filter=layers_to_filter,
                include_history=include_history, session_id=self.session_id,
                db_file_path=self.db_file_path, project_uuid=self.project_uuid,
                history_manager=self.history_manager if include_history else None
            )
        logger.error("TaskParameterBuilder not available - cannot build task parameters")
        return None

    def _build_layer_management_params(self, layers, reset_flag):
        """Build parameters for layer management tasks (add/remove layers)."""
        builder = self._get_task_builder()
        if builder:
            return builder.build_layer_management_params(
                layers=layers, reset_flag=reset_flag, project_layers=self.PROJECT_LAYERS,
                config_data=self.CONFIG_DATA, db_file_path=self.db_file_path,
                project_uuid=self.project_uuid, session_id=self.session_id
            )
        logger.error("TaskParameterBuilder not available - cannot build layer management parameters")
        return None

    def get_task_parameters(self, task_name, data=None):
        """Build parameter dictionary for task execution (filter/layer management)."""
        # DIAGNOSTIC 2026-01-16: ULTRA-DETAILED TRACE
        logger.info("=" * 80)
        logger.info("🔧 get_task_parameters() CALLED")
        logger.info("=" * 80)
        logger.info(f"   task_name: {task_name}")
        logger.info(f"   data: {data}")

        if task_name in [name for name in self.tasks_descriptions.keys() if "layer" not in name]:
            if self.dockwidget is None or self.dockwidget.current_layer is None:
                logger.warning("   → Returning None (dockwidget or current_layer is None)")
                return None

            current_layer = self.dockwidget.current_layer
            logger.info(f"   current_layer: {current_layer.name()}")
            builder = self._get_task_builder()
            logger.info(f"   builder: {builder is not None}")

            # v4.7: Delegate layer validation
            if builder:
                error = builder.validate_current_layer_for_task(current_layer, self.PROJECT_LAYERS)
                if error:
                    logger.warning(f"   → Returning None (layer validation error: {error})")
                    return None
            else:
                # Minimal fallback validation
                if not is_layer_source_available(current_layer):
                    return None
                if current_layer.id() not in self.PROJECT_LAYERS.keys():
                    return None

            # v4.4: Delegate UI→PROJECT_LAYERS synchronization
            if builder:
                task_parameters = builder.sync_ui_to_project_layers(current_layer)
                if task_parameters is None:
                    logger.error("sync_ui_to_project_layers returned None")
                    return None
            else:
                task_parameters = self.PROJECT_LAYERS[current_layer.id()]
            # 2026-10-17: the "task" section below is this task's, not the layer's: the
            # live PROJECT_LAYERS entry kept the last task's features, layers and options.
            task_parameters = dict(task_parameters)

            # v4.7: Delegate feature extraction and validation
            logger.info("   → Calling builder.get_and_validate_features()...")
            try:
                if builder:
                    features, expression = builder.get_and_validate_features(task_name)
                    logger.info(f"   → get_and_validate_features returned: {len(features)} features, expression='{expression}'")
                else:
                    features, expression = [], ""
                    logger.warning("   → No builder - using empty features!")
            except ValueError:
                logger.warning("   → ValueError from get_and_validate_features - returning None")
                return None  # single_selection mode with no features
            if task_name in ('filter', 'unfilter', 'reset'):
                # Build validated list of layers to filter
                layers_to_filter = self._build_layers_to_filter(current_layer)

                # 2026-12-27: without a layer to filter ticked, every filtered layer of the project was a target since
                # 2026-12-08 (5.1.4 had none): a script, or a click its menu could not take, removed filters nobody
                # had shown to the user. The other layers are chosen by a right click on Unfilter.
                if task_name in ('unfilter', 'reset') and not layers_to_filter:
                    logger.info(f"{task_name}: no layer to filter is ticked, only the source layer "
                                f"'{current_layer.name()}' is cleared, the others keep their filter")

                # v4.7: Delegate diagnostic logging
                if builder:
                    builder.log_filtering_diagnostic(current_layer, layers_to_filter)

                # Build common task parameters
                include_history = False
                task_parameters["task"] = self._build_common_task_params(
                    features, expression, layers_to_filter, include_history
                )

                # v4.7: Delegate skip_source_filter logic (it reads the task section above)
                skip_source_filter = builder.determine_skip_source_filter(
                    task_name, task_parameters, expression
                ) if builder else False

                # 2026-12-07: the one construction, shared with a filter built without the dock
                # (adapters/native_filter). 2026-10-17: the user's settings (APP.OPTIONS: parallel
                # filtering, thresholds, simplification...) ride in the task section; forced_backends
                # also at the root, where factory.py and filter_task.py read them.
                task_parameters = build_filter_task_parameters(
                    task_parameters, task_parameters["task"], config_data=self.CONFIG_DATA,
                    skip_source_filter=skip_source_filter,
                    forced_backends=getattr(self.dockwidget, 'forced_backends', None) if self.dockwidget else None)

                # Initialize filter history for 'filter' operation. 2026-12-08 (H6 of the audit of that day): an
                # unfilter too, so that Undo takes it back (Simon: Unfilter removes everything, Undo is the step back)
                if task_name in ('filter', 'unfilter'):
                    if task_name == 'unfilter' and isinstance(task_parameters.get("task"), dict):
                        task_parameters["task"]["history_label"] = "Unfilter"  # UndoRedoHandler.push_filter_to_history
                    self._initialize_filter_history(current_layer, layers_to_filter, task_parameters)

                return task_parameters

            elif task_name == 'export':
                # v4.7: Delegate export params building
                if builder:
                    export_params = builder.build_export_params(self.PROJECT_LAYERS, self.PROJECT)
                    if export_params:
                        export_params["task"]["session_id"] = self.session_id
                        # 2026-10-17: the user's settings (STREAMING_EXPORT...)
                        export_params["task"]["config_data"] = self.CONFIG_DATA
                        return {**task_parameters, **export_params}

                # Fallback if TaskParameterBuilder unavailable
                logger.warning("TaskParameterBuilder unavailable for export")
                return None

        else:
            # Layer management tasks
            if data is None:
                return None

            if task_name in ('add_layers', 'remove_layers'):
                layers = data if isinstance(data, list) else [data]
                # Safely check has_loaded_layers - default to False if dockwidget not available
                has_loaded = self.dockwidget.has_loaded_layers if self.dockwidget else False
                # 2026-11-24: init_filterMate_db puts the option back to False once the SQLite is deleted, before the
                # layers are registered: the reset of this opening is remembered there (_fresh_reload_pending)
                reset_flag = ((_get_option_value(
                    self.CONFIG_DATA.get("APP", {}).get("OPTIONS", {}).get("FRESH_RELOAD_FLAG"), False
                ) or getattr(self, '_fresh_reload_pending', False)) and not has_loaded)
                if reset_flag:
                    self._fresh_reload_pending = False  # once: the layers added later keep their settings
                return self._build_layer_management_params(layers, reset_flag)

    def _refresh_layers_and_canvas(self, source_layer):
        """Refresh source layer and canvas via LayerRefreshManager."""
        if self._layer_refresh_manager is not None:
            self._layer_refresh_manager.refresh_layer_and_canvas(source_layer)
        else:
            logger.warning("LayerRefreshManager unavailable - canvas refresh skipped")

    def _push_filter_to_history(self, source_layer, task_parameters, feature_count, provider_type, layer_count):
        """Push filter state to history via UndoRedoHandler."""
        if self._undo_redo_handler:
            self._undo_redo_handler.push_filter_to_history(
                source_layer=source_layer,
                task_parameters=task_parameters,
                feature_count=feature_count,
                provider_type=provider_type,
                layer_count=layer_count
            )
        else:
            logger.warning("UndoRedoHandler not available, history not updated")

    def update_undo_redo_buttons(self):
        """Update undo/redo button states via UndoRedoHandler.

        FIX 2026-02-18: Only enable undo/redo on filtering tab (tab 0).
        Previously, undoRedoStateRequested emitted by select_tabTools_index()
        would re-enable undo/redo buttons even on the exporting tab, overriding
        the correct disabled state set by select_tabTools_index().
        """
        if not self.dockwidget: return
        undo_btn = getattr(self.dockwidget, 'pushButton_action_undo_filter', None)
        redo_btn = getattr(self.dockwidget, 'pushButton_action_redo_filter', None)
        if not undo_btn or not redo_btn: return

        modules = getattr(self.dockwidget, '_fm_modules', None)
        if modules is not None and modules.update_actions() is True:
            return

        # AGENT open: the buttons walk the steps of the agent, whatever section is open below.
        if self.dockwidget.agent_has_focus():
            self.dockwidget.show_agent_undo_state(undo_btn, redo_btn)
            return
        # The tooltips say what the buttons would do, once their state below is set.
        self.dockwidget.refresh_undo_tips(undo_btn, redo_btn)

        # FIX 2026-02-18: Only update undo/redo on filtering tab (index 0)
        # On other tabs, these buttons must stay disabled per select_tabTools_index()
        # FILTERING in its own panel keeps its buttons whatever is open in the dock (ui/layout/section_panels.py)
        tab_index = getattr(self.dockwidget, 'tabTools_current_index', 0)
        sections = getattr(self.dockwidget, '_fm_sections', None)
        on_filtering = (getattr(sections, 'acting_key', sections.bottom_key)() == 'filtering' if sections is not None
                        else tab_index == 0)
        # FilterMate 5: a raster / point cloud source has its own history.
        integration = getattr(self.dockwidget, '_controller_integration', None)
        coverage = getattr(integration, 'coverage_controller', None) if integration is not None else None
        if not on_filtering and getattr(self.dockwidget, 'filtering_detached', False) is not True:
            undo_btn.setEnabled(False)
            redo_btn.setEnabled(False)
        elif coverage is not None and getattr(coverage, 'active_layer', None) is not None:
            undo_btn.setEnabled(coverage.can_undo())
            redo_btn.setEnabled(coverage.can_redo())
        elif self._undo_redo_handler:
            current_layer = self.dockwidget.current_layer
            if current_layer is not None and is_sip_deleted(current_layer):
                current_layer = None  # removed from the project, the dock not told yet
            # Undo / Redo also restore the layers to filter checked on screen, only when their button is on
            # (_handle_undo_redo); the dock asks again when either changes (_connect_undo_redo_state)
            targets_button = getattr(self.dockwidget, 'pushButton_checkable_filtering_layers_to_filter', None)
            layers_to_filter = (
                self.dockwidget.get_layers_to_filter()
                if current_layer and targets_button is not None and targets_button.isChecked()
                else []
            )
            self._undo_redo_handler.update_button_states(
                current_layer=current_layer, layers_to_filter=layers_to_filter,
                undo_button=undo_btn, redo_button=redo_btn
            )
        else:
            undo_btn.setEnabled(False); redo_btn.setEnabled(False)
        # Out of the focus of the agent, a button whose history has nothing to take takes the last turn of the agent
        # when it is the newest change: the rule of a click (FilterMateDockWidget.undo_walks_agent).
        show_turn = getattr(self.dockwidget, 'show_agent_turn_state', None)
        if callable(show_turn):
            show_turn(undo_btn, redo_btn)
        # A filter of a custom panel is undone from here too, when it is the newest one (HistoryController.focus)
        show_panels = getattr(self.dockwidget, 'show_panel_steps_state', None)
        if callable(show_panels):
            show_panels(undo_btn, redo_btn)
        # 2026-12-08 (H8): nothing to take while a filter runs (_handle_undo_redo refuses it)
        if self._filter_task_running():
            undo_btn.setEnabled(False)
            redo_btn.setEnabled(False)

    def _handle_undo_redo(self, is_undo: bool):
        """Handle undo/redo operation (delegates to UndoRedoHandler, with legacy fallback)."""
        try:
            from .filtermate_core.filter.server_filter_state import server_filter_pending
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.server_filter_state import server_filter_pending
        if server_filter_pending():
            show_warning(QCoreApplication.translate('FilterMateApp', 'A server filter is being prepared. Wait for it to finish before starting another operation.'))
            return
        # 2026-12-08 (H8): an Undo while a filter runs was overwritten by the filter and its step, read before it
        if self._filter_task_running():
            show_warning(QCoreApplication.translate('FilterMateApp', 'A filter is running. Wait for it to finish before Undo or Redo.'))
            return
        action_name = "undo" if is_undo else "redo"
        logger.debug(f"_handle_undo_redo: is_undo={is_undo}")

        if not self.dockwidget or not self.dockwidget.current_layer:
            logger.warning(f"FilterMate: No current layer for {action_name}")
            return

        source_layer = self.dockwidget.current_layer

        # Guard: ensure layer is usable
        if not is_layer_source_available(source_layer):
            logger.warning(f"handle_{action_name}: source layer invalid or source missing; aborting.")
            show_warning(QCoreApplication.translate("FilterMateApp", "Cannot {0}: layer invalid or source not found.").format(action_name))
            return

        # STABILITY FIX: Verify layer exists in PROJECT_LAYERS before access
        if source_layer.id() not in self.dockwidget.PROJECT_LAYERS:
            logger.warning(f"handle_{action_name}: layer {source_layer.name()} not in PROJECT_LAYERS; aborting.")
            return

        # v4.1.5: Get layers_to_filter from CURRENT UI selection, not from stored PROJECT_LAYERS
        # This allows undo to respect the current checkbox state
        button_is_checked = self.dockwidget.pushButton_checkable_filtering_layers_to_filter.isChecked()
        if button_is_checked:
            # Use current UI selection
            layers_to_filter = self.dockwidget.get_layers_to_filter()
        else:
            # Fallback to stored value (for compatibility)
            layers_to_filter = self.dockwidget.PROJECT_LAYERS.get(source_layer.id(), {}).get("filtering", {}).get("layers_to_filter", [])

        # v4.1: Set filtering protection to prevent layer change signals
        self.dockwidget._filtering_in_progress = True
        logger.debug(f"handle_{action_name} - Filtering protection enabled")

        try:
            # Try UndoRedoHandler first (v4.0 hexagonal architecture)
            if self._undo_redo_handler:
                handler_method = self._undo_redo_handler.handle_undo if is_undo else self._undo_redo_handler.handle_redo
                taken = handler_method(source_layer=source_layer, layers_to_filter=layers_to_filter, use_global=button_is_checked, dockwidget=self.dockwidget)
                self.update_undo_redo_buttons()
                # 2026-12-10: the multiple selection list of EXPLORING reloads only when asked, as after Filter and
                # Unfilter; the single selection picker follows the subset by itself
                results = getattr(self, '_filter_result_handler', None)
                if taken and results is not None:
                    results.reload_exploring_after_history_step(source_layer)
                # Friction 17: said as the panels and the agent say it, naming the layers restored only: a layer
                # left or given up has its warning (UndoRedoHandler._tell_left), the other layers of a step undone
                # on its source alone are still filtered
                if taken:
                    try:
                        names = list(dict.fromkeys(getattr(self._undo_redo_handler, 'restored_names', None) or ()))
                        if names:
                            text = ", ".join(names[:3]) + (", …" if len(names) > 3 else "")
                            show_success((QCoreApplication.translate("FilterMateApp", "Filter undone on {}") if is_undo
                                          else QCoreApplication.translate("FilterMateApp", "Filter redone on {}"))
                                         .format(text))
                    except Exception:  # the step is taken: what is said of it must not report it failed
                        logger.debug("Undo / Redo not said", exc_info=True)
            else:
                # LEGACY FALLBACK: Direct history_manager access (v2.x behavior)
                logger.warning(f"UndoRedoHandler unavailable - using legacy {action_name}")
                self._legacy_handle_undo_redo(is_undo, source_layer, layers_to_filter, button_is_checked)
        finally:
            if self.dockwidget:
                self.dockwidget._filtering_in_progress = False
                logger.debug(f"handle_{action_name} - Filtering protection disabled")

    def _legacy_handle_undo_redo(self, is_undo: bool, source_layer, layers_to_filter: list, button_is_checked: bool):
        """
        Legacy undo/redo fallback when UndoRedoHandler is unavailable.

        Extracted from before_migration/filter_mate_app.py v2.9.29 for stability.
        """
        action_name = "undo" if is_undo else "redo"
        from .adapters.undo_redo_handler import _restore_history_subset
        has_remote_layers = bool(layers_to_filter)
        use_global = button_is_checked and has_remote_layers

        if use_global:
            # Global undo/redo
            logger.info(f"FilterMate: Performing global {action_name} (legacy fallback)")
            global_state = self.history_manager.undo_global() if is_undo else self.history_manager.redo_global()

            if global_state:
                # Apply state to source layer
                if not _restore_history_subset(source_layer, global_state.source_expression):
                    if is_undo:
                        self.history_manager.redo_global()
                    else:
                        self.history_manager.undo_global()
                    self.update_undo_redo_buttons()
                    return
                self.PROJECT_LAYERS[source_layer.id()]["infos"]["is_already_subset"] = bool(global_state.source_expression)
                logger.info(f"FilterMate: Restored source layer: {global_state.source_expression[:60] if global_state.source_expression else 'no filter'}")

                # Apply state to ALL remote layers from the saved state
                restored_count = 0
                restored_layers = []
                for remote_id, (expression, _) in global_state.remote_layers.items():
                    if remote_id not in self.PROJECT_LAYERS:
                        logger.warning(f"FilterMate: Remote layer {remote_id} no longer exists, skipping")
                        continue

                    remote_layers = [layer_item for layer_item in self.PROJECT.mapLayers().values() if layer_item.id() == remote_id]
                    if remote_layers:
                        remote_layer = remote_layers[0]
                        if not is_layer_source_available(remote_layer):
                            logger.warning(f"Global {action_name}: skipping remote layer '{remote_layer.name()}' (invalid or missing source)")
                            continue
                        if not _restore_history_subset(remote_layer, expression):
                            continue
                        self.PROJECT_LAYERS[remote_id]["infos"]["is_already_subset"] = bool(expression)
                        logger.info(f"FilterMate: Restored remote layer {remote_layer.name()}: {expression[:60] if expression else 'no filter'}")
                        restored_count += 1
                        restored_layers.append(remote_layer)
                    else:
                        logger.warning(f"FilterMate: Remote layer {remote_id} not found in project")

                # Refresh ALL affected layers
                source_layer.updateExtents()
                source_layer.triggerRepaint()
                for remote_layer in restored_layers:
                    remote_layer.updateExtents()
                    remote_layer.triggerRepaint()
                self.iface.mapCanvas().refreshAllLayers()
                self.iface.mapCanvas().refresh()

                logger.info(f"FilterMate: Global {action_name} completed - restored {restored_count + 1} layers (legacy)")
            else:
                logger.info(f"FilterMate: No global {action_name} history available")
        else:
            # Source layer only undo/redo
            logger.info(f"FilterMate: Performing source layer {action_name} only (legacy fallback)")
            history = self.history_manager.get_history(source_layer.id())

            can_action = history.can_undo() if is_undo else history.can_redo() if history else False
            if history and can_action:
                state = history.undo() if is_undo else history.redo()
                if state:
                    if not _restore_history_subset(source_layer, state.expression):
                        if is_undo:
                            history.redo()
                        else:
                            history.undo()
                        self.update_undo_redo_buttons()
                        return
                    self.PROJECT_LAYERS[source_layer.id()]["infos"]["is_already_subset"] = bool(state.expression)
                    logger.info(f"FilterMate: {action_name.capitalize()} source layer to: {state.description}")
                    self._refresh_layers_and_canvas(source_layer)
            else:
                logger.info(f"FilterMate: No {action_name} history for source layer")

        # Update button states
        self.update_undo_redo_buttons()

    def handle_undo(self):
        """Handle undo (delegates to UndoRedoHandler, global mode if checkbox checked)."""
        self._handle_undo_redo(is_undo=True)

    def handle_redo(self):
        """Handle redo (delegates to UndoRedoHandler, global mode if checkbox checked)."""
        self._handle_undo_redo(is_undo=False)

    def _clear_filter_history(self, source_layer, task_parameters):
        """Clear filter history via UndoRedoHandler."""
        if self._undo_redo_handler:
            remote_layer_ids = [
                lp.get("layer_id")
                for lp in task_parameters.get("task", {}).get("layers", [])
                if lp.get("layer_id")
            ]
            self._undo_redo_handler.clear_filter_history(source_layer, remote_layer_ids)
        else:
            logger.warning("UndoRedoHandler unavailable - history not cleared")

    def _show_task_completion_message(self, task_name, source_layer, provider_type, layer_count, is_fallback=False):
        """Show success message with backend info and feature counts."""
        from .config.feedback_config import should_show_message
        from .adapters.qgis.source_capability_probe import shown_feature_count_or_none
        # 2026-10-17: a web service is counted by a server request: not on the main thread ("?").
        # 2026-11-14: a filtered GeoPackage is counted exactly, or not told (QGIS may ignore the subset).
        feature_count = shown_feature_count_or_none(source_layer)
        count_text = "?" if feature_count is None or feature_count < 0 else "{:,}".format(feature_count)
        show_success_with_backend(provider_type, task_name, layer_count, is_fallback=is_fallback)
        if should_show_message('filter_count'):
            if task_name == 'unfilter':  # 2026-12-28: the layers not ticked keep their filter
                show_info(QCoreApplication.translate(
                    "TaskCompletionMessenger", "Filter cleared for '{layer_name}': {count} features visible"
                ).format(layer_name=source_layer.name(), count=count_text))
            else:
                show_info(QCoreApplication.translate("FilterMateApp", "{0}{1} features visible in main layer").format("", count_text))

    def filter_engine_task_completed(self, task_name, source_layer, task_parameters):
        """Handle completion of filtering operations via FilterResultHandler."""
        if getattr(self, '_unloading', False):
            return
        if getattr(self, '_removing_all_layers', False):
            # A filter left running at a project change: the next project must find the panel free.
            self._release_filter_protection(reconnect=False)
            return
        if not self._filter_result_handler:
            logger.error("FilterResultHandler not available")
            iface.messageBar().pushCritical("FilterMate", QCoreApplication.translate("FilterMateApp", "Error: result handler missing"))
            return

        try:
            current_layer_id = getattr(self, '_current_layer_id_before_filter', None)
            self._filter_result_handler.handle_task_completion(
                task_name=task_name,
                source_layer=source_layer,
                task_parameters=task_parameters,
                current_layer_id_before_filter=current_layer_id
            )
        except Exception as e:
            if self._layer_in_project(source_layer) is None:
                # 2026-10-17: the source layer removed while the results were applied: no error to show
                logger.info(f"FilterResultHandler stopped, source layer removed: {e}")
            else:
                logger.error(f"FilterResultHandler failed: {e}")
                iface.messageBar().pushCritical("FilterMate", QCoreApplication.translate("FilterMateApp", "Error during filtering: {0}").format(mask_sensitive_text(str(e))))
            if self.dockwidget is not None and not callable(getattr(self.dockwidget, '_end_post_filter_window', None)):
                self._release_filter_protection(reconnect=True)  # failed before the post-filter window opened

    def apply_subset_filter(self, task_name, layer):
        """Apply or remove subset filter expression on a layer. Delegates to FilterApplicationService."""
        if self._filter_application_service:
            self._filter_application_service.apply_subset_filter(task_name, layer)
        else:
            logger.warning("FilterApplicationService not available, cannot apply subset filter")

    def save_variables_from_layer(self, layer, layer_properties=None):
        """Save layer filtering properties to QGIS variables and Spatialite database."""
        if self._variables_manager:
            self._variables_manager.save_variables_from_layer(layer, layer_properties)
        else:
            logger.warning("VariablesPersistenceManager not available, cannot save layer variables")

    def remove_variables_from_layer(self, layer, layer_properties=None):
        """Remove layer filtering properties from QGIS variables and Spatialite database."""
        if self._variables_manager:
            self._variables_manager.remove_variables_from_layer(layer, layer_properties)
        else:
            logger.warning("VariablesPersistenceManager not available, cannot remove layer variables")

    def create_spatial_index_for_layer(self, layer):
        """Create spatial index for a layer via DatasourceManager."""
        if self._datasource_manager:
            self._datasource_manager.create_spatial_index_for_layer(layer)

    def bind_current_project(self):
        """Bind FilterMate's database (favorites, layer settings) to the current project (init_filterMate_db).

        Writing its id makes a project dirty: a new project with no file nobody changed stays clean (no question to
        save an empty project). The dirty flag of a project opened from a file is left as the binding sets it: the
        favorites reconciled with its file (sync_with_project) must be saved with it.
        """
        project = self.PROJECT
        keep_clean = project is not None and not project.fileName() and not project.isDirty()
        try:
            self.init_filterMate_db()
        except Exception as e:
            logger.warning(f"FilterMate: database not bound to the current project: {e}")
        # A database that cannot be initialized is not tried again (nor its error shown again) at each favorite,
        # layer added or opening of the panel, until the project changes (unbind_project)
        self._binding_failed = not self.project_uuid
        if keep_clean and project.isDirty():
            project.setDirty(False)

    def ensure_project_bound(self) -> bool:
        """Bind the current project when none is: a project was closed since (unbind_project) and nothing bound the
        one on screen (Project > Close, a project that failed to read, the panel closed). Called by what needs the
        database of the current project: a favorite added, imported or duplicated (FavoritesService), layers
        registered (add_layers), the panel opened again.

        Returns:
            bool: whether a project is bound.
        """
        if (not self.project_uuid or not self.favorites_manager.is_bound) and not getattr(self, '_binding_failed', False):
            self.bind_current_project()
        return bool(self.project_uuid)

    def unbind_project(self):
        """The project is closed (QgsProject.cleared): nothing is written under its id any more (layer settings,
        project settings) until the next project is bound. 2026-11-24: the settings of the next project went under
        the id of the project closed."""
        if getattr(self, '_saved_file', None):  # saved under another name, and closed at once
            self._follow_in_database(closed=True)
        self._wrote = {}
        self.project_uuid = None
        if self._database_manager:
            self._database_manager.project_uuid = None
        self._binding_failed = False  # the next project is tried again
        # A fresh reload not used by this project (no layer registered) is not the next project's
        self._fresh_reload_pending = False
        if self.dockwidget is not None:
            self.dockwidget.take_export_options(None)  # nor are its lines of EXPORTING, if the next cannot be bound

    def _saved_elsewhere(self) -> bool:
        """Whether the project bound has a file, and the one on screen is saved in another (« Save as »)."""
        manager = self._database_manager
        bound = manager.bound_file if manager else None
        return bool(bound and bound.name and manager.project_file().identity != bound.identity)

    def _on_project_saved(self):
        """QgsProject.projectSaved: saved in another file than the one bound (« Save as », or a first save), the project is
        followed there on the next turn of the event loop. Not here: QGIS says it before a .qgz is on the disk, and what
        writes the project aside names it back right after (_on_project_named)."""
        manager, since = self._database_manager, self._saved_since
        self._saved_file, self._saved_since = None, {}
        if getattr(self, '_unloading', False) or not manager or not self.project_uuid or manager.bound_file is None:
            return
        saved = manager.project_file()
        if saved.identity == manager.bound_file.identity:
            manager.know_backup()
            return
        self._saved_file = (saved, self.favorites_manager.file_favorite_ids(), saved.stamp)
        self._wrote[saved.identity] = self._wrote.get(saved.identity, 0) + 1  # twice: its backup has it too
        self._saved_since = {**since, saved.identity: self._saved_file}
        self._follow_later(0, loop_level())

    def _note_saved_views(self):
        """QgsProject.projectSaved: the end of the session keeps the PostgreSQL views the file reads."""
        service = self._get_layer_lifecycle_service()
        if service:
            service.note_project_saved(self.PROJECT)

    def _on_project_named(self):
        """QgsProject.fileNameChanged: named back by what wrote it aside as QGIS said it saved, after this extension was
        told. 2026-12-26: the project saved under another name was not followed then, the file aside took its place."""
        if not self._saved_since:
            return
        manager = self._database_manager
        now, bound = manager.project_file().identity, manager.bound_file
        if not now[0]:  # closed
            return
        self._saved_file = self._saved_since.get(now, self._saved_file)
        if bound is not None and now == bound.identity:  # nor is the file aside, the project closed at once
            self._saved_file, self._saved_since = None, {}

    def _follow_later(self, delay_ms, level):
        """``level``: the event loops that ran as QGIS said it saved (loop_level). In the box another extension opens
        then, QGIS did not write a .qgz yet."""
        def follow():
            app = weak_self()
            if app is not None and loop_level() > level:
                app._follow_later(200, level)
            elif app is not None:
                app._follow_saved_file(level)
        weak_self = weakref.ref(self)
        QTimer.singleShot(delay_ms, follow)

    def _follow_saved_file(self, level=0):
        """The project was saved in another file than the one bound, a turn of the event loop ago: it is bound to it
        (_follow_in_database), with the favorites and the name Export offers. After the task that runs: what it writes
        goes under the id it was started with."""
        if not getattr(self, '_saved_file', None) or getattr(self, '_unloading', False):
            return
        if self._saved_file_written() and self._task_running('filter', 'unfilter', 'reset', 'add_layers', 'remove_layers'):
            self._follow_later(200, level)
            return
        favorite_ids = self._saved_file[1]
        followed = self._follow_in_database()
        try:
            if followed == "copied":
                self.project_uuid = self._database_manager.project_uuid
                self.favorites_manager.follow_saved_file(self.db_file_path, str(self.project_uuid), favorite_ids)
            if followed and self.dockwidget is not None:
                self.dockwidget.manage_output_name()  # the folder and the name Export offers
        except Exception as e:  # a slot of a timer: never an error dialog
            logger.warning(f"FilterMate: what the project saved in another file held did not all follow: {e}")

    def _saved_file_written(self, closed=False) -> bool:
        """Whether QGIS wrote the file it said saved, and the project is still the one of this file (``closed``: it has
        none any more). QGIS says a .qgz saved before it is on the disk, and when it cannot be. Its error may be that of
        a file written aside meanwhile."""
        saved, _favorite_ids, stamp = self._saved_file
        named = closed or self._database_manager.project_file().identity == saved.identity
        return (named  # else written aside, and named back
                and (not saved.on_disk or os.path.exists(saved.file_name))
                and (not self.PROJECT.error() or saved.written_since(stamp)))

    def _follow_in_database(self, closed=False) -> str:
        """Bind FilterMate's database to the file the project was just saved in: a copy keeps the settings of the project,
        those of its layers, its favorites and its history, and what is set from now on is its own; the first file keeps
        what it had (DatabaseManager.follow_saved_file, whose answer is returned). At once: the next turn of the event
        loop is too late for a project closed, bound again, or an extension unloaded.

        Args:
            closed: The project on screen is another one already (unbind_project).
        """
        manager, (saved, favorite_ids) = self._database_manager, self._saved_file[:2]
        written = self._saved_file_written(closed)
        self._saved_file, self._saved_since = None, {}
        if not written or not self.project_uuid:
            return ""
        first = manager.bound_file
        followed = manager.follow_saved_file(
            saved, self.dockwidget.CONFIG_DATA if self.dockwidget is not None else self.CONFIG_DATA, favorite_ids,
            self._wrote.get(saved.identity, 1))
        if followed:  # what the settings of QGIS keep for each project
            self._wrote.pop(saved.identity, None)
            question = getattr(self, '_layer_settings_question', None)
            room = getattr(getattr(self.dockwidget, '_fm_sections', None), 'room', None)
            backup = manager.backed_up  # holds the project written over
            for follows, names in ((question, (first.file_name, saved.file_name, backup.file_name if backup else "")),
                                   (room, (first, saved, backup))):
                try:
                    if follows is not None:
                        follows.follow_saved_file(*names)
                except Exception as e:  # the rest follows
                    logger.warning(f"FilterMate: {type(follows).__name__} did not follow the project saved: {e}")
        self._say_forgotten()
        return followed

    def _say_forgotten(self):
        """What FilterMate kept of a project went with its file, written over: QGIS has no backup of a .qgz, nor of a
        file saved twice since (DatabaseManager.forgotten, 2026-12-28)."""
        manager = self._database_manager
        names, manager.forgotten = manager.forgotten, ()
        if names:
            show_warning(QCoreApplication.translate(
                "FilterMateApp",
                "Another project was saved over {0}: the FilterMate settings and favorites of the project it held are gone."
            ).format(", ".join(names)))

    def _follow_saved_before(self):
        """Projects were saved under another name before FilterMate was opened: each copy starts with what FilterMate
        keeps of its first file, or with nothing when it keeps nothing of it, as when it is open (_follow_in_database).
        Once, before the project is bound."""
        copies, self.saved_before = getattr(self, 'saved_before', None), None
        if copies and self._database_manager:
            self._start_with_what_is_kept(lambda ids: self._database_manager.follow_saved_before(copies, ids))

    def _follow_backup(self):
        """The backup of a file (X.qgs~) opened by hand starts with what FilterMate keeps of the file, so that saved in
        its place it still has it. Before the project is bound."""
        if self._database_manager:
            self._start_with_what_is_kept(self._database_manager.follow_backup)

    def _start_with_what_is_kept(self, follow):
        """``follow`` (DatabaseManager), given the ids of the favorites the project on screen carries, says which files
        now have what was kept of another one: what the settings of QGIS keep for each project follows."""
        try:
            followed = follow(self.favorites_manager.file_favorite_ids())
            self._say_forgotten()
            if not followed:
                return
            question = self._layer_settings_question_service()
            if question is not None:
                question.follow_saved_files([(first.file_name, saved.file_name) for first, saved in followed])
            from .ui.layout.stack_room import copy_places
            copy_places(followed)
            room = getattr(getattr(self.dockwidget, '_fm_sections', None), 'room', None)
            if room is not None:
                room.read_again()
        except Exception as e:  # the project opens all the same
            logger.warning(f"FilterMate: what is kept of the file of a project did not follow: {e}")

    def init_filterMate_db(self):
        """Initialize FilterMate Spatialite database with required schema. Delegates to DatabaseManager."""
        if self.PROJECT is None:
            return
        if getattr(self, '_saved_file', None):  # saved under another name, and bound again at once (F5)
            self._follow_in_database()
        self._follow_saved_before()
        self._follow_backup()

        self.project_file_name = os.path.basename(self.PROJECT.absoluteFilePath())
        self.project_file_path = self.PROJECT.absolutePath()

        if not self._database_manager:
            logger.error("DatabaseManager not available, cannot initialize database")
            return

        fresh_reload = _get_option_value(
            self.CONFIG_DATA.get("APP", {}).get("OPTIONS", {}).get("FRESH_RELOAD_FLAG"), False
        )
        # The layers of this project start from the defaults: neither the SQLite (deleted) nor the project (read
        # otherwise by the registration, 2026-11-24) gives their settings. Cleared where it is used (get_task_parameters),
        # never here: a second binding (the option already put back to False) lost the reset of this opening.
        if fresh_reload:
            self._fresh_reload_pending = True
        success, self.CONFIG_DATA = self._database_manager.initialize_database(
            config_data=self.CONFIG_DATA,
            fresh_reload=fresh_reload,
            config_json_path=ENV_VARS["CONFIG_JSON_PATH"]
        )
        # Sync ENV_VARS in case initialize_database returned a new dict
        ENV_VARS["CONFIG_DATA"] = self.CONFIG_DATA

        if success:
            # Sync db_file_path and project_uuid from DatabaseManager
            self.db_file_path = self._database_manager.db_file_path
            self.project_uuid = self._database_manager.project_uuid
            if self.dockwidget is not None:
                self.dockwidget.take_export_options((self.CONFIG_DATA.get("CURRENT_PROJECT") or {}).get("EXPORTING"))

            # Configure FavoritesService with SQLite database
            # Note: set_database() already calls _load_favorites() internally, then takes the favorites of the
            # project file (the truth for a saved project, 2026-11-24)
            if hasattr(self, 'favorites_manager') and self.db_file_path and self.project_uuid:
                logger.debug("Configuring FavoritesService with database:")
                logger.debug(f"  → DB Path: {self.db_file_path}")
                logger.debug(f"  → Project UUID: {self.project_uuid}")
                self.favorites_manager.set_database(self.db_file_path, str(self.project_uuid))
                # === AUTO-MIGRATION OF ORPHAN FAVORITES ===
                # After the project file was read: before, the favorites it recovers were removed at once by a
                # project that does not list them. Read again, then written into the project.
                if self._auto_migrate_orphan_favorites():
                    self.favorites_manager.reload_from_database()
                favorites_count = self.favorites_manager.count
                logger.info(f"✓ FavoritesService configured ({favorites_count} favorites loaded)")
                if favorites_count == 0:
                    logger.debug("  → No favorites found for this project (new project or no favorites saved yet)")

                # CRITICAL FIX 2026-01-19: Sync favorites_manager to dockwidget and notify FavoritesController
                # This ensures the controller uses the correctly initialized manager with loaded favorites
                if self.dockwidget is not None:
                    self.dockwidget._favorites_service = self.favorites_manager
                    logger.debug("✓ FavoritesManager synchronized to dockwidget")

                    # Notify FavoritesController to update UI with loaded favorites
                    # Use sync_with_dockwidget_manager() which handles signal reconnection
                    controller = self.dockwidget.favorites_controller
                    if controller is not None:
                        # Use the new sync method for clean signal handling
                        controller.sync_with_dockwidget_manager()
                        logger.info(f"✓ FavoritesController synced and UI updated ({favorites_count} favorites)")
                    else:
                        logger.debug("FavoritesController not yet available - will be notified via signal")

    def _auto_migrate_orphan_favorites(self):
        """
        Remove the exact copies among the favorites of the current project (orphan favorites are no longer
        attached to it, see below).

        Called during init_filterMate_db() after database initialization.

        Returns:
            bool: whether rows of the project changed in the SQLite (copies removed).
        """
        if not self._favorites_migration_service or not self.db_file_path or not self.project_uuid:
            return False
        changed = False

        try:
            # Configure migration service with current database
            self._favorites_migration_service.set_database(self.db_file_path)
            # 2026-09-14: exact copies left by the unstable project identity of
            # earlier versions are removed even when there is no orphan left.
            if hasattr(self._favorites_migration_service, 'dedupe_project_favorites'):
                changed = bool(self._favorites_migration_service.dedupe_project_favorites(str(self.project_uuid)))
            # 2026-11-24: the orphan favorites (those of projects never saved) are no longer attached to the project
            # opened. Since #646 a project's favorites are written in its .qgz at each change, so a project saved for
            # the first time keeps them; attaching orphans only moved the favorites of an unsaved project into the
            # next project opened, then into its file shared with others. They stay in the SQLite of this computer,
            # listed nowhere (the cleanup of the ★ menu keeps them); purge_stale_projects keeps their project row.
            return changed

        except Exception as e:
            logger.warning(f"Orphan favorites migration failed (non-critical): {e}")
            return changed

    def add_project_datasource(self, layer):
        """Add PostgreSQL datasource and create temp schema via DatasourceManager."""
        if self._datasource_manager:
            self._datasource_manager.add_project_datasource(layer)

    def save_project_variables(self):
        """Save project variables to database. Delegates to DatabaseManager."""
        global ENV_VARS

        if self.dockwidget is None or getattr(self, '_unloading', False):
            return

        self.CONFIG_DATA = self.dockwidget.CONFIG_DATA

        if not self._database_manager:
            logger.warning("DatabaseManager not available, cannot save project variables")
            return

        success = self._database_manager.save_project_variables(self.CONFIG_DATA)

        if success:
            # Also save to config file - use cleaned data to avoid non-serializable objects
            # (e.g., psycopg2 connections that may be stored in CONFIG_DATA)
            config_data_clean = self._database_manager._clean_for_json(self.CONFIG_DATA)
            # Atomic, UTF-8: a crash in the middle used to leave a truncated config.json
            atomic_json_write(ENV_VARS["CONFIG_JSON_PATH"], config_data_clean, indent=4)

            # The favorites are written into the project at each change, once it was read (FavoritesService
            # .sync_with_project). Written here, at the change of file name of an opening, they were the favorites of
            # the project of before.

    def layer_management_engine_task_completed(self, result_project_layers, task_name, changed_layer_ids=None):
        """Handle layer management task completion. Delegates to LayerTaskCompletionHandler.

        ``changed_layer_ids``: the ids the task registered or unregistered (see
        LayersManagementEngineTask.changed_layer_ids); None replaces PROJECT_LAYERS
        with the result, as before.
        """
        if getattr(self, '_unloading', False) or getattr(self, '_removing_all_layers', False):
            return
        if self._layer_task_completion_handler is not None:
            try:
                # Initialize ENV_VARS before delegation
                init_env_vars()
                global ENV_VARS
                self.PROJECT = ENV_VARS["PROJECT"]

                # Delegate to handler
                try:
                    self._layer_task_completion_handler.handle_task_completion(
                        result_project_layers=result_project_layers,
                        task_name=task_name,
                        loading_new_project=self._loading_new_project,
                        changed_layer_ids=changed_layer_ids
                    )
                finally:  # forgotten first: an error of the dock after that must not leave them unknown (2026-12-30)
                    if task_name == 'remove_layers':
                        self._register_layers_back(changed_layer_ids or ())
                return
            except Exception as e:
                import traceback
                logger.warning(f"v4.7: LayerTaskCompletionHandler failed: {e}")
                logger.debug(f"v4.7: Traceback: {traceback.format_exc()}")

        # v4.7: Minimal fallback
        logger.debug("Layer task completion skipped (handler unavailable)")

    def _register_layers_back(self, layer_ids):
        """Register again the layers a removal just forgot, that are back in the project under the same id.

        2026-12-29: a turn of the agent undone brings a layer back. Handled while the removal was still at work, the
        addition found it registered, and the end of the removal then forgot it until F5. A layer whose kind was turned
        off is in the project too: the addition leaves it out (_filter_usable_layers).
        2026-12-30: one that QGIS is still removing (a slot of another extension processes events) is not back: registered
        again, it stayed known for good.
        """
        project, waiting = QgsProject.instance(), getattr(self, '_pending_added_layers', ())
        layers = [project.mapLayer(layer_id) for layer_id in layer_ids if layer_id not in self._removing_layer_ids]
        back = [layer for layer in layers if layer is not None and layer not in waiting]
        if back:
            self._on_layers_added(back)

    def _validate_layer_info(self, layer_key):
        """Validate layer structure and return layer info if valid, else None."""
        if layer_key not in self.PROJECT_LAYERS:
            logger.warning(f"Layer {layer_key} not found in PROJECT_LAYERS")
            return None

        if "infos" not in self.PROJECT_LAYERS[layer_key]:
            logger.warning(f"Layer {layer_key} missing required 'infos' in PROJECT_LAYERS")
            return None

        layer_info = self.PROJECT_LAYERS[layer_key]["infos"]
        required_keys = ["layer_provider_type", "layer_name", "layer_id"]
        missing_keys = [k for k in required_keys if k not in layer_info or layer_info[k] is None]

        if missing_keys:
            logger.warning(f"Layer {layer_key} missing required keys in infos: {missing_keys}")
            return None

        return layer_info

    def _update_datasource_for_layer(self, layer_info):
        """Update datasources via DatasourceManager."""
        if self._datasource_manager:
            self._datasource_manager.update_datasource_for_layer(layer_info)

    def _remove_datasource_for_layer(self, layer_info):
        """Remove project datasources via DatasourceManager."""
        if self._datasource_manager:
            self._datasource_manager.remove_datasource_for_layer(layer_info)

    def _layer_to_show_after_refresh(self):
        """``(layer, reason)`` for the panel after a refresh: the layer the user picked in the current-layer
        combo box while it is still the panel's layer (a refresh late after loading used to switch it back to
        QGIS' active layer), else QGIS' active layer, else the first registered layer."""
        pick = getattr(self.dockwidget, '_user_layer_pick', None)
        try:
            if pick and pick[1] in self.PROJECT_LAYERS:
                # Still the panel's layer, or still shown by the combo box (a pick the panel had not applied).
                current = getattr(self.dockwidget, 'current_layer', None)
                combo = getattr(self.dockwidget, 'comboBox_filtering_current_layer', None)
                shown = combo.currentLayer() if combo is not None else None
                for layer in (current, shown):
                    if layer is not None and layer.id() == pick[1]:
                        return layer, 'picked'
        except (RuntimeError, AttributeError):
            pass  # the panel's layer was deleted
        active = self.iface.activeLayer()
        if active and isinstance(active, get_filterable_layer_types() or (QgsVectorLayer,)) and active.id() in self.PROJECT_LAYERS:
            return active, 'active'
        if self.PROJECT_LAYERS:
            first_layer = self.PROJECT.mapLayer(list(self.PROJECT_LAYERS.keys())[0])
            if first_layer:
                return first_layer, 'first'
        return None, ''

    def _refresh_ui_with_layers(self, validate_postgres=False, show_success=False, allow_retry=False):
        """Refresh UI after layer operations (reload/project load). Consolidates 2 similar methods."""
        from qgis.PyQt.QtCore import QTimer

        if not self.dockwidget or not self.dockwidget.widgets_initialized:
            logger.debug("Cannot refresh UI: dockwidget not initialized"); return

        # Reset loading flag
        self._set_loading_flag(False)

        # Handle retry logic for reload operations
        if allow_retry and len(self.PROJECT_LAYERS) == 0:
            if not hasattr(self, '_reload_retry_count'): self._reload_retry_count = 0
            self._reload_retry_count += 1
            if self._reload_retry_count < 3:
                logger.warning(f"PROJECT_LAYERS empty, retry {self._reload_retry_count}/3")
                weak_self = weakref.ref(self)
                QTimer.singleShot(1000, lambda: (s := weak_self()) and s._refresh_ui_with_layers(validate_postgres, show_success, allow_retry))
                return
            logger.error("PROJECT_LAYERS still empty after 3 retries")
            self._reload_retry_count = 0
            if hasattr(self.dockwidget, 'backend_indicator_label') and self.dockwidget.backend_indicator_label:
                self.dockwidget.backend_indicator_label.setText("!")
                self.dockwidget.backend_indicator_label.setStyleSheet(  # FilterMate 5 design: error badge
                    "QLabel#label_backend_indicator{color:#141414;background-color:#e57373;font-size:8pt;font-weight:600;padding:3px 10px;border-radius:4px;border:none;}"
                )
                self.dockwidget.backend_indicator_label.setToolTip(QCoreApplication.translate("FilterMateApp", "Layer loading failed - click to retry"))
            return

        if len(self.PROJECT_LAYERS) == 0:
            logger.warning("Cannot refresh UI: PROJECT_LAYERS still empty"); return

        if allow_retry: self._reload_retry_count = 0
        logger.info(f"Refreshing UI with {len(self.PROJECT_LAYERS)} layers (validate_postgres={validate_postgres})")

        # Validate PostgreSQL layers if requested
        if validate_postgres: self._validate_postgres_layers_on_project_load()

        # Reconnect PROJECT signals for project load
        if validate_postgres:
            try:
                # Only the plugin's slot: a bare disconnect() would also drop
                # QGIS's own receivers of QgsProject.fileNameChanged.
                previous_slot = getattr(self, '_project_filename_slot', None)
                if previous_slot is not None:
                    try: self.PROJECT.fileNameChanged.disconnect(previous_slot)
                    except (TypeError, RuntimeError):  # not connected - expected on first project load
                        pass
                self._project_filename_slot = lambda: self.save_project_variables()
                self.PROJECT.fileNameChanged.connect(self._project_filename_slot)
                logger.debug("PROJECT signals reconnected")
            except Exception as e: logger.warning(f"Error reconnecting signals: {e}")

        # Update dockwidget with layers
        self.dockwidget.get_project_layers_from_app(self.PROJECT_LAYERS, self.PROJECT)
        self.dockwidget.has_loaded_layers = True
        if hasattr(self.dockwidget, 'set_widgets_enabled_state'): self.dockwidget.set_widgets_enabled_state(True)
        # PERF 2026-09-12: span opened by LayerLifecycleService.handle_project_initialization
        perf_mark_end("project_open", f"{len(self.PROJECT_LAYERS)} layers")
        try:
            if hasattr(self.dockwidget, 'comboBox_filtering_current_layer'):
                # v4.2: Filter to show only vector layers WITH geometry (exclude non-spatial tables)
                # HasGeometry = PointLayer | LineLayer | PolygonLayer (excludes NoGeometry tables);
                # the point cloud capability adds PointCloudLayer when the feature is enabled.
                flags = get_current_layer_combo_filters()
                self.dockwidget.comboBox_filtering_current_layer.setFilters(flags if flags is not None else QgsMapLayerProxyModel.Filter.HasGeometry)
                exclude_non_analysis_rasters(self.dockwidget.comboBox_filtering_current_layer)
        except Exception as e: logger.debug(f"ComboBox filter setup (non-critical): {e}")

        # Trigger layer change with the user's layer, else the active or first layer
        shown, reason = self._layer_to_show_after_refresh()
        if shown is not None:
            self.dockwidget.current_layer_changed(shown)
            logger.info(f"UI refreshed with {reason} layer: {shown.name()}")

        # Show success notification if requested
        if show_success and should_show_message('layer_loaded'):
            from qgis.utils import iface
            iface.messageBar().pushSuccess("FilterMate", QCoreApplication.translate("FilterMateApp", "{0} layer(s) loaded successfully").format(len(self.PROJECT_LAYERS)))

    def _force_ui_refresh_after_reload(self):
        """Force UI refresh after force_reload_layers."""
        self._refresh_ui_with_layers(validate_postgres=False, show_success=True, allow_retry=True)

    def _refresh_ui_after_project_load(self):
        """Force UI refresh after project load."""
        self._refresh_ui_with_layers(validate_postgres=True, show_success=False, allow_retry=False)

    def _validate_postgres_layers_on_project_load(self):
        """
        Validate PostgreSQL layers for orphaned materialized view references.

        Sprint 17: Delegates to LayerValidator.validate_postgres_layers_on_project_load()
        """
        if self._layer_validator:
            self._layer_validator.validate_postgres_layers_on_project_load(
                project=self.PROJECT,
                show_warning_callback=lambda t, m: iface.messageBar().pushWarning(t, m)
            )
        else:
            logger.debug("LayerValidator not available, skipping PostgreSQL validation")

    def update_datasource(self):
        """Update CONFIG_DATA with active datasource connections via DatasourceManager."""
        if self._datasource_manager:
            self.project_datasources = self._datasource_manager.get_project_datasources()
            self._datasource_manager.update_datasource()
