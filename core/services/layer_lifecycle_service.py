# -*- coding: utf-8 -*-
"""
Layer Lifecycle Service for FilterMate v4.0

Manages the complete lifecycle of layers within FilterMate:
- Layer validation and filtering
- Project initialization and cleanup
- Layer addition/removal handling
- PostgreSQL session cleanup

This service extracts layer management logic from the FilterMateApp god class,
providing a clean separation of concerns following hexagonal architecture principles.

Author: FilterMate Team
Date: January 2026
"""
from typing import List, Dict, Optional, Any, Callable
from dataclasses import dataclass
import logging
import inspect
import weakref
import time

try:
    from qgis.core import QgsVectorLayer, QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QTimer
    from qgis.utils import iface
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    QgsVectorLayer = Any
    QgsProject = Any

try:
    from ...infrastructure.perf_timer import perf_mark_start
except ImportError:  # test harnesses that stub the infrastructure package
    def perf_mark_start(name):  # noqa: D103 - no-op fallback
        return None

logger = logging.getLogger('FilterMate.LayerLifecycleService')

# How long the end of a session may go on opening connections to drop its PostgreSQL views: QGIS is quitting, and a
# server that no longer answers (a VPN closed) holds its window for the time of each attempt.
SESSION_CLEANUP_SECONDS = 5


def _hold_callback(callback):
    """Return a zero-argument resolver that yields ``callback`` when a deferred
    QTimer fires, or None once its owner is gone.

    A bound method is held through ``weakref.WeakMethod`` so the owner (the
    app) decides the lifetime. Anything else (the ``lambda layers:
    app.manage_task('add_layers', layers)`` passed by FilterMateApp) is held
    strongly: it only exists in the caller's frame, so a plain
    ``weakref.ref()`` to it was already dead when the timer fired. That is why
    opening another project with the panel open never registered the new
    layers (2026-09-14: ``_loading_new_project`` stayed True, empty combo box,
    Filter button disabled) and why the PostgreSQL retries never ran.
    """
    if inspect.ismethod(callback):
        return weakref.WeakMethod(callback)
    return lambda: callback


@dataclass
class LayerLifecycleConfig:
    """Configuration for layer lifecycle operations."""
    postgresql_temp_schema: str = "public"
    auto_cleanup_enabled: bool = True
    signal_debounce_ms: int = 100
    ui_refresh_delay_ms: int = 300
    postgresql_extra_delay_ms: int = 1500
    project_load_delay_ms: int = 2500
    max_postgresql_retries: int = 3


class LayerLifecycleService:
    """
    Service for managing layer lifecycle operations.

    Responsibilities:
    - Filter usable layers from project
    - Handle layer addition with PostgreSQL retry logic
    - Manage project initialization and cleanup
    - Clean up PostgreSQL session resources
    - Force layer reload

    This service is stateless - all state is passed through method parameters
    or maintained by the app orchestrator (FilterMateApp).
    """

    def __init__(self, config: Optional[LayerLifecycleConfig] = None):
        """
        Initialize the layer lifecycle service.

        Args:
            config: Optional configuration for lifecycle operations
        """
        self.config = config or LayerLifecycleConfig()
        self._last_layer_change_timestamp = 0

    def filter_usable_layers(
        self,
        layers: List[QgsVectorLayer],
        postgresql_available: bool = False
    ) -> List[QgsVectorLayer]:
        """
        Return only layers that are valid filterable layers with available sources.

        Filterable layers are vector layers and, when the point cloud feature
        is enabled on a supported QGIS, point cloud layers.

        Args:
            layers: List of layers to filter
            postgresql_available: Whether PostgreSQL backend is available

        Returns:
            List of usable layers

        Notes:
            - Uses is_valid_layer() from object_safety module
            - More permissive with PostgreSQL layers (connection may be initializing)
        """
        from ...infrastructure.utils import is_sip_deleted, is_layer_valid as is_valid_layer, is_layer_source_available
        try:
            from ...infrastructure.utils import is_filtermate_temp_layer
        except ImportError:  # stubbed package in some test suites
            def is_filtermate_temp_layer(_layer):  # noqa: D103 - no-op fallback
                return False
        try:
            from ...adapters.qgis.point_cloud_capability import get_filterable_layer_types, is_unsupported_raster
            filterable_types = get_filterable_layer_types() or (QgsVectorLayer,)
        except ImportError:  # capability module absent (stubbed package or older tree)
            filterable_types = (QgsVectorLayer,)

            def is_unsupported_raster(_layer):  # noqa: D103 - vector only: no raster to exclude
                return False

        try:
            input_count = len(layers or [])
            usable = []
            filtered_reasons = []

            logger.info(f"filter_usable_layers: Processing {input_count} layers (POSTGRESQL_AVAILABLE={postgresql_available})")

            for layer_item in (layers or []):
                # CRITICAL: Check if C++ object was deleted before any access
                if is_sip_deleted(layer_item):
                    filtered_reasons.append("unknown: C++ object deleted")
                    continue

                if not isinstance(layer_item, filterable_types):
                    try:
                        name = layer_item.name() if hasattr(layer_item, 'name') else 'unknown'
                    except RuntimeError:
                        name = 'unknown'
                    filtered_reasons.append(f"{name}: not a filterable layer")
                    continue

                # Rendered services support colour picking; only unsupported raster
                # providers are omitted from layer registration.
                if is_unsupported_raster(layer_item):
                    filtered_reasons.append(f"{layer_item.name()}: unsupported raster provider")
                    continue

                # PERF 2026-09-12: the plugin's own scratch layers never enter PROJECT_LAYERS
                if is_filtermate_temp_layer(layer_item) is True:
                    filtered_reasons.append(f"{layer_item.name()}: FilterMate temporary layer")
                    continue

                is_postgres = layer_item.providerType() == 'postgres'

                # Use object_safety module for comprehensive validation
                if not is_valid_layer(layer_item):
                    try:
                        name = layer_item.name()
                        is_valid_qgis = layer_item.isValid()
                    except RuntimeError:
                        name = 'unknown'
                        is_valid_qgis = False
                    reason = f"{name}: invalid layer (isValid={is_valid_qgis}, C++ object may be deleted)"
                    if is_postgres:
                        reason += " [PostgreSQL]"
                        logger.warning(f"PostgreSQL layer '{name}' failed is_valid_layer check (isValid={is_valid_qgis})")
                    filtered_reasons.append(reason)
                    continue

                # For PostgreSQL: if layer is valid, include it even if source check fails
                # The connection may be initializing and will work shortly
                if is_postgres:
                    logger.info(f"PostgreSQL layer '{layer_item.name()}': including despite any source availability issues (will retry connection later)")
                    usable.append(layer_item)
                elif not is_layer_source_available(layer_item, require_psycopg2=False):
                    reason = f"{layer_item.name()}: source not available (provider={layer_item.providerType()})"
                    filtered_reasons.append(reason)
                    continue
                else:
                    usable.append(layer_item)

            if filtered_reasons and input_count != len(usable):
                logger.info(f"filter_usable_layers: {input_count} input layers -> {len(usable)} usable layers. Filtered: {len(filtered_reasons)}")
                # Group filtered reasons by type for cleaner logging
                reason_types = {}
                for reason in filtered_reasons:
                    reason_key = reason.split(':')[1].strip() if ':' in reason else reason
                    if reason_key not in reason_types:
                        reason_types[reason_key] = []
                    layer_name = reason.split(':')[0] if ':' in reason else 'unknown'
                    reason_types[reason_key].append(layer_name)

                for reason_type, layers_list in reason_types.items():
                    logger.info(f"  Filtered ({reason_type}): {len(layers_list)} layer(s) - {', '.join(layers_list[:5])}{'...' if len(layers_list) > 5 else ''}")
            else:
                logger.info(f"filter_usable_layers: All {input_count} layers are usable")

            return usable
        except Exception as e:
            logger.error(f"filter_usable_layers error: {e}", exc_info=True)
            return []

    def handle_layers_added(
        self,
        layers: List[QgsVectorLayer],
        postgresql_available: bool,
        add_layers_callback: Callable,
        stability_constants: Dict[str, int]
    ) -> None:
        """
        Handle layersAdded signal: ignore broken/invalid layers.

        Args:
            layers: Layers that were added
            postgresql_available: Whether PostgreSQL is available
            add_layers_callback: Callback to trigger add_layers task
            stability_constants: Timing constants for debouncing

        Notes:
            - Debounces rapid layer additions
            - Validates all layers before adding
            - Retries PostgreSQL layers that may not be immediately valid
        """
        from ...infrastructure.utils import is_sip_deleted, validate_and_cleanup_postgres_layers
        from ...infrastructure.feedback import show_warning

        # STABILITY: Debounce rapid layer additions
        current_time = time.time() * 1000
        debounce_ms = stability_constants.get('SIGNAL_DEBOUNCE_MS', 100)
        if current_time - self._last_layer_change_timestamp < debounce_ms:
            logger.debug(f"Debouncing layersAdded signal (elapsed: {current_time - self._last_layer_change_timestamp:.0f}ms < {debounce_ms}ms)")
            # Queue for later processing
            QTimer.singleShot(debounce_ms, lambda: self.handle_layers_added(
                layers, postgresql_available, add_layers_callback, stability_constants
            ))
            return
        self._last_layer_change_timestamp = current_time

        # Identify PostgreSQL layers
        all_postgres = [layer_item for layer_item in layers if isinstance(layer_item, QgsVectorLayer) and layer_item.providerType() == 'postgres']

        # Warn if PostgreSQL layers without psycopg2
        if all_postgres and not postgresql_available:
            layer_names = ', '.join([layer_item.name() for layer_item in all_postgres[:3]])
            if len(all_postgres) > 3:
                layer_names += " (+{0} more)".format(len(all_postgres) - 3)

            show_warning(
                QCoreApplication.translate(
                    "LayerLifecycleService",
                    "PostgreSQL layers detected ({0}) but psycopg2 is not installed. "
                    "The plugin cannot use these layers. "
                    "Install psycopg2 to enable PostgreSQL support."
                ).format(layer_names)
            )
            logger.warning(f"FilterMate: Cannot use {len(all_postgres)} PostgreSQL layer(s) - psycopg2 not available")

        filtered = self.filter_usable_layers(layers, postgresql_available)

        # Identify PostgreSQL layers that failed validation (may be initializing)
        postgres_pending = [layer_item for layer_item in all_postgres
                          if layer_item.id() not in [f.id() for f in filtered]
                          and not is_sip_deleted(layer_item)]

        if not filtered and not postgres_pending:
            logger.info("FilterMate: Ignoring layersAdded (no usable layers)")
            return

        # Validate PostgreSQL layers for orphaned MV references BEFORE adding them
        postgres_to_validate = [layer_item for layer_item in filtered if layer_item.providerType() == 'postgres']
        if postgres_to_validate:
            try:
                cleaned = validate_and_cleanup_postgres_layers(postgres_to_validate)
                if cleaned:
                    logger.info(f"Cleared orphaned MV references from {len(cleaned)} layer(s) during add")
            except Exception as e:
                logger.debug(f"Error validating PostgreSQL layers during add: {e}")

        if filtered:
            add_layers_callback(filtered)

        # Schedule retry for PostgreSQL layers that may become valid
        if postgres_pending:
            self._schedule_postgresql_retry(
                postgres_pending,
                add_layers_callback,
                stability_constants
            )

    def _schedule_postgresql_retry(
        self,
        pending_layers: List[QgsVectorLayer],
        add_layers_callback: Callable,
        stability_constants: Dict[str, int],
        retry_attempt: int = 1
    ) -> None:
        """Schedule retry for PostgreSQL layers that may become valid."""
        from ...infrastructure.utils import is_sip_deleted

        logger.info(f"FilterMate: {len(pending_layers)} PostgreSQL layers pending - scheduling retry #{retry_attempt}")

        def retry_postgres():
            now_valid = []
            still_pending = []
            for layer in pending_layers:
                try:
                    if is_sip_deleted(layer):
                        continue
                    if layer.isValid():
                        now_valid.append(layer)
                        logger.info(f"PostgreSQL layer '{layer.name()}' is now valid (retry #{retry_attempt})")
                    else:
                        still_pending.append(layer)
                except (RuntimeError, AttributeError):
                    pass

            if now_valid:
                logger.info(f"FilterMate: Adding {len(now_valid)} PostgreSQL layers after retry #{retry_attempt}")
                add_layers_callback(now_valid)

            # Schedule another retry if layers still pending
            if still_pending and retry_attempt < self.config.max_postgresql_retries:
                self._schedule_postgresql_retry(
                    still_pending,
                    add_layers_callback,
                    stability_constants,
                    retry_attempt + 1
                )

        # Retry after PostgreSQL connection establishment delay
        delay = stability_constants.get('POSTGRESQL_EXTRA_DELAY_MS', 1500) * retry_attempt
        QTimer.singleShot(delay, retry_postgres)

    @staticmethod
    def _texts_naming_tables(project) -> List[str]:
        """The texts of ``project`` that may name a view or a buffer table: the sources and subsets of its layers, and
        the entries of FilterMate (the favorites it carries)."""
        texts = [project.readEntry(scope, key, "")[0]
                 for scope in ("FilterMate", "FilterMateAgent") for key in project.entryList(scope, "")]
        for layer in project.mapLayers().values():
            try:
                texts += [layer.source(), layer.subsetString() if hasattr(layer, 'subsetString') else '']
            except RuntimeError:  # a layer being removed
                continue
        return [text for text in texts if text]

    @staticmethod
    def _server_of(source_uri):
        """The server a source is read from: several databases and users of one server that does not answer are
        asked once at the end of the session."""
        try:
            return (source_uri.service(), source_uri.host(), source_uri.port())
        except AttributeError:
            return source_uri

    def note_project_saved(self, project) -> None:
        """The project was just saved: the views and buffer tables it reads now are kept at the end of the session, even
        if it no longer reads them then (the file may have been copied, or be open on another computer)."""
        from ...infrastructure.database.temp_objects import pg_note_saved_texts
        pg_note_saved_texts(self._texts_naming_tables(project))

    def cleanup_postgresql_session_views(
        self,
        session_id: str,
        temp_schema: str,
        db_file_path: Optional[str],
        postgresql_available: bool
    ) -> None:
        """
        Drop the materialized views and buffer tables of this session that nothing reads.

        Args:
            session_id: Session ID for materialized view isolation
            temp_schema: PostgreSQL schema for temporary objects
            db_file_path: FilterMate's database, whose favorites may read a view
            postgresql_available: Whether PostgreSQL backend is available

        Notes:
            - Called during cleanup() when plugin is unloaded: no undo history is left
            - Kept: what a layer of the open project, a project saved during the session or a
              favorite names; everything when the favorites cannot be read
            - 2026-12-27: the connection was looked for in the project's layers, but QGIS closes the
              project before it unloads the plugins (and PROJECT_LAYERS holds no layer object):
              nothing was ever dropped. The filter tasks note their databases; without any, no
              connection is opened
            - Uses circuit breaker pattern for stability
        """
        if not postgresql_available:
            return

        if not session_id:
            return

        from ...infrastructure.database.temp_objects import (
            PG_TEMP_SCHEMAS, favorites_texts, pg_drop_session_views, pg_saved_texts, pg_session_databases
        )
        databases = pg_session_databases()
        if not databases:
            return

        from ...infrastructure.resilience import get_postgresql_breaker, CircuitOpenError
        from ...infrastructure.utils import get_connexion_from_uri

        # Check circuit breaker before attempting PostgreSQL operations
        pg_breaker = get_postgresql_breaker()
        if pg_breaker.is_open:
            logger.debug("Skipping PostgreSQL cleanup - circuit breaker is OPEN")
            return

        try:
            favorites = favorites_texts(db_file_path)
            if favorites is None:
                logger.info(f"Views of session {session_id} kept: the favorites that may read them were not read")
                return
            in_use = [*favorites, *pg_saved_texts(), *self._texts_naming_tables(QgsProject.instance())]

            # QGIS is quitting, its window frozen meanwhile: one attempt for each server, none for one that did not
            # answer, and no new one once the time given is over. What is not reached keeps its views.
            deadline, unreachable = time.monotonic() + SESSION_CLEANUP_SECONDS, set()
            for (source_uri, authcfg_id), names in databases:
                server = self._server_of(source_uri)
                if server in unreachable:
                    continue
                if time.monotonic() > deadline:
                    logger.info(f"Views of session {session_id} left where {SESSION_CLEANUP_SECONDS} s were not enough")
                    break
                connexion = None
                try:
                    connexion = get_connexion_from_uri(source_uri, authcfg_id, connect_timeout=3, max_attempts=1)
                    if not connexion:
                        unreachable.add(server)
                        logger.debug("No PostgreSQL connection available for session cleanup")
                        continue

                    with connexion.cursor() as cursor:
                        # An object someone holds (a backup of the database) is left, not waited for
                        cursor.execute("SET lock_timeout = 200")
                        cursor.execute("SET statement_timeout = 5000")
                        connexion.commit()

                        # This session's materialized views (fm_temp_mv_<session>_*, legacy mv_<session>_*, and those
                        # its tasks noted) in the temp schema and the one of earlier versions (infrastructure.constants).
                        # Names are checked and dropped by the shared guards: exact prefixes, quoted
                        # identifiers, no CASCADE (the indexes go with their view).
                        schemas = [temp_schema] + [s for s in PG_TEMP_SCHEMAS if s != temp_schema]
                        dropped_views = pg_drop_session_views(connexion, cursor, schemas, session_id, names=names,
                                                              exclude_referenced_by=in_use)
                        if dropped_views:
                            logger.info(f"Cleaned up {len(dropped_views)} materialized view(s) for session {session_id}")

                        # 2026-10-17: the buffer tables of the dynamic buffers sit
                        # in the schema of their source table, not in temp_schema.
                        from ...adapters.backends.postgresql.cleanup import drop_session_buffer_tables
                        dropped_tables = drop_session_buffer_tables(cursor, session_id, exclude_referenced_by=in_use)
                        connexion.commit()
                        if dropped_tables:
                            logger.info(f"Cleaned up {len(dropped_tables)} buffer table(s) for session {session_id}")

                    # Record success for circuit breaker
                    pg_breaker.record_success()
                except CircuitOpenError:
                    raise
                except Exception as e:  # this database only: the next ones are still cleaned
                    pg_breaker.record_failure()
                    logger.debug(f"Error during PostgreSQL session cleanup of one database: {e}")
                finally:
                    if connexion:
                        try:
                            connexion.close()
                        except Exception:  # nosec B110 - best-effort close, non-fatal
                            pass

        except CircuitOpenError:
            logger.debug("PostgreSQL cleanup skipped - circuit breaker tripped")
        except Exception as e:
            # Record failure for circuit breaker
            pg_breaker.record_failure()
            logger.debug(f"Error during PostgreSQL session cleanup: {e}")

    def cleanup_orphaned_filtermate_views(
        self,
        project_layers: Dict[str, Any],
        postgresql_available: bool,
        include_public_schema: bool = True
    ) -> int:
        """
        Clean up orphaned FilterMate views from crashed sessions.

        This method cleans views in the temp schema(s) and the public schema
        that are no longer associated with an active session.

        Args:
            project_layers: Dictionary of project layers (to get connection)
            postgresql_available: Whether PostgreSQL is available
            include_public_schema: Also clean views in public schema

        Returns:
            Number of views cleaned
        """
        if not postgresql_available:
            return 0

        from ...infrastructure.utils import get_datasource_connexion_from_layer

        # Find a PostgreSQL connection
        connexion = None
        for layer_id, layer_info in project_layers.items():
            layer = layer_info.get('layer')
            if layer and layer.isValid() and layer.providerType() == 'postgres':
                connexion, _ = get_datasource_connexion_from_layer(layer)
                if connexion:
                    break

        if not connexion:
            return 0

        cleaned_count = 0

        try:
            from ...adapters.backends.postgresql.cleanup import (
                PostgreSQLCleanupService
            )

            # 2026-10-17: the one temp schema; the legacy one is cleaned too
            service = PostgreSQLCleanupService()
            count, views = service.cleanup_all_filtermate_objects(
                connexion,
                include_public_schema=include_public_schema,
                dry_run=False
            )

            cleaned_count = count
            if count > 0:
                logger.info(
                    f"Cleaned {count} orphaned FilterMate objects: "
                    f"{', '.join(views[:5])}{'...' if len(views) > 5 else ''}"
                )

        except Exception as e:
            logger.debug(f"Error cleaning orphaned views: {e}")
        finally:
            try:
                connexion.close()
            except Exception:  # nosec B110 - best-effort close, non-fatal
                pass

        return cleaned_count

    def cleanup(
        self,
        session_id: str,
        temp_schema: str,
        project_layers: Dict[str, Any],
        dockwidget: Any,
        auto_cleanup_enabled: bool,
        postgresql_available: bool,
        db_file_path: Optional[str] = None
    ) -> None:
        """
        Clean up plugin resources on unload or reload.

        Safely removes widgets, clears data structures, and prevents memory leaks.
        Called when plugin is disabled or QGIS is closing.

        Args:
            session_id: Session ID for PostgreSQL cleanup
            temp_schema: PostgreSQL temp schema
            project_layers: Dictionary of layers to cleanup
            dockwidget: Reference to dockwidget for UI cleanup
            auto_cleanup_enabled: Whether to drop the session's views now: the setting
                APP.OPTIONS.POSTGRESQL_DROP_SESSION_VIEWS_ON_CLOSE (off by default), unless the session switched it off
            postgresql_available: Whether PostgreSQL is available
            db_file_path: FilterMate's database (its favorites may read a view of the session)

        Cleanup steps:
            1. Clean up PostgreSQL materialized views for this session
            2. Clear list_widgets from multiple selection widget
            3. Reset async tasks
            4. Clear PROJECT_LAYERS dictionary
            5. Clear datasource connections
        """
        # Clean up PostgreSQL materialized views for this session (if auto-cleanup is enabled)
        if auto_cleanup_enabled:
            self.cleanup_postgresql_session_views(
                session_id=session_id,
                temp_schema=temp_schema,
                db_file_path=db_file_path,
                postgresql_available=postgresql_available
            )
        else:
            logger.debug("PostgreSQL session views left on the server: their cleanup at close is off")

        if dockwidget is not None:
            # Clean all list_widgets to avoid KeyError
            if hasattr(dockwidget, 'widgets'):
                try:
                    multiple_selection_widget = dockwidget.widgets.get("EXPLORING", {}).get("MULTIPLE_SELECTION_FEATURES", {}).get("WIDGET")
                    if multiple_selection_widget and hasattr(multiple_selection_widget, 'list_widgets'):
                        # Clean all list_widgets
                        multiple_selection_widget.list_widgets.clear()
                        # Reset tasks
                        if hasattr(multiple_selection_widget, 'tasks'):
                            multiple_selection_widget.tasks.clear()
                except (KeyError, AttributeError, RuntimeError):
                    # Widgets may already be deleted
                    pass

            # Clean PROJECT_LAYERS
            if hasattr(dockwidget, 'PROJECT_LAYERS'):
                dockwidget.PROJECT_LAYERS.clear()

        logger.info("Layer lifecycle cleanup completed")

    def force_reload_layers(
        self,
        cancel_tasks_callback: Callable,
        reset_flags_callback: Callable,
        init_db_callback: Callable,
        manage_task_callback: Callable,
        project_layers: Dict[str, Any],
        dockwidget: Any,
        stability_constants: Dict[str, int]
    ) -> None:
        """
        Force a complete reload of all layers in the current project.

        This method is useful when the dockwidget gets out of sync with the
        current project, or when switching projects doesn't properly reload layers.

        Args:
            cancel_tasks_callback: Callback to cancel all tasks
            reset_flags_callback: Callback to reset state flags
            init_db_callback: Callback to reinitialize database
            manage_task_callback: Callback to manage add_layers task (layer_list)
            project_layers: Dictionary to be cleared
            dockwidget: Reference to dockwidget for UI updates
            stability_constants: Timing constants dictionary

        Workflow:
            1. Cancel all pending tasks
            2. Reset all state flags
            3. Clear PROJECT_LAYERS
            4. Reinitialize the database
            5. Reload all vector layers from current project
        """
        logger.info("FilterMate: Force reload layers requested")

        # 1. Reset all protection flags immediately
        reset_flags_callback()

        # 2. Cancel all pending tasks
        cancel_tasks_callback()

        # 3. Clear PROJECT_LAYERS
        project_layers.clear()

        # 4. Reset dockwidget state
        if dockwidget:
            dockwidget.current_layer = None
            dockwidget.has_loaded_layers = False
            dockwidget.PROJECT_LAYERS = {}
            dockwidget._plugin_busy = False
            dockwidget._updating_layers = False

            # Reset combobox to no selection (do NOT call clear() - it breaks the proxy model sync)
            try:
                if hasattr(dockwidget, 'comboBox_filtering_current_layer'):
                    dockwidget.comboBox_filtering_current_layer.setLayer(None)
                    # CRITICAL: Do NOT call clear() on QgsMapLayerComboBox!
                    # It uses QgsMapLayerProxyModel which auto-syncs with project layers.
                    # Calling clear() breaks this synchronization and the combobox stays empty.
            except Exception as e:
                logger.debug(f"Error resetting layer combobox during reload: {e}")

            # CRITICAL: Clear QgsFeaturePickerWidget to prevent access violation
            # The widget has an internal timer that triggers scheduledReload which
            # creates QgsVectorLayerFeatureSource - if the layer is invalid/destroyed,
            # this causes a Windows fatal exception (access violation).
            try:
                if hasattr(dockwidget, 'mFeaturePickerWidget_exploring_single_selection'):
                    dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
            except Exception as e:
                logger.debug(f"Error resetting FeaturePickerWidget during reload: {e}")

            # Update indicator to show reloading state
            if hasattr(dockwidget, 'backend_indicator_label') and dockwidget.backend_indicator_label:
                dockwidget.backend_indicator_label.setText("⟳")
                dockwidget.backend_indicator_label.setStyleSheet(  # FilterMate 5 design: waiting badge
                    "QLabel#label_backend_indicator{color:#141414;background-color:#bdbdbd;font-size:8pt;"
                    "font-weight:600;padding:3px 10px;border-radius:4px;border:none;}")

        # 5. Reinitialize database
        try:
            init_db_callback()
        except Exception as e:
            logger.error(f"Error reinitializing database during reload: {e}")

        # 6. Get all current vector layers and add them
        project = QgsProject.instance()
        current_layers = self.filter_usable_layers(
            list(project.mapLayers().values()),
            postgresql_available=True  # Assume PostgreSQL may be available
        )

        if current_layers:
            logger.info(f"FilterMate: Reloading {len(current_layers)} layers")

            # Check if any PostgreSQL layers - need longer delay
            has_postgres = any(
                layer.providerType() == 'postgres'
                for layer in current_layers
            )
            delay = stability_constants.get('UI_REFRESH_DELAY_MS', 300)
            if has_postgres:
                delay += stability_constants.get('POSTGRESQL_EXTRA_DELAY_MS', 1500)

            # The callback must survive until the timer fires (see _hold_callback)
            resolve_callback = _hold_callback(manage_task_callback)

            def safe_add_layers():
                strong_callback = resolve_callback()
                if strong_callback is not None and callable(strong_callback):
                    strong_callback(current_layers)

            QTimer.singleShot(delay, safe_add_layers)
        else:
            logger.info("FilterMate: No usable layers to reload")

    def handle_remove_all_layers(
        self,
        cancel_tasks_callback: Callable,
        dockwidget: Any
    ) -> None:
        """
        Handle remove all layers event.

        Safely cleans up all layer state when all layers are removed from project.
        STABILITY FIX: Properly resets current_layer and has_loaded_layers to prevent
        crashes when accessing invalid layer references.

        Args:
            cancel_tasks_callback: Callback to cancel tasks
            dockwidget: Reference to dockwidget for UI cleanup
        """
        cancel_tasks_callback()

        # CRITICAL: Check if dockwidget exists before accessing its methods
        if dockwidget is not None:
            # Reset once for the entire project, before QGIS destroys layers.
            # Disconnect widget callbacks first: setLayer(None) otherwise emits
            # changes that can rebuild selectors against the outgoing project.
            dockwidget.disconnect_widgets_signals()
            dockwidget._signals_connected = False
            dockwidget.current_layer = None
            dockwidget.has_loaded_layers = False
            dockwidget._plugin_busy = False
            dockwidget._updating_layers = False
            dockwidget.PROJECT_LAYERS.clear()
            # A layer picked before its registration, in the outgoing project: reopening that project
            # (same layer ids) would jump to it.
            dockwidget._awaited_vector_pick = None
            picker = getattr(dockwidget, 'checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection', None)
            if picker is not None:
                try:
                    previous = picker.blockSignals(True)
                    try:
                        picker.reset()
                    finally:
                        picker.blockSignals(previous)
                except RuntimeError:
                    pass  # Qt may already have destroyed the widget on unload.

            # CRITICAL: Reset layer combo box to prevent access violations
            # NOTE: Do NOT call clear() - it breaks the proxy model synchronization
            try:
                if hasattr(dockwidget, 'comboBox_filtering_current_layer'):
                    dockwidget.comboBox_filtering_current_layer.setLayer(None)
                    logger.debug("FilterMate: Layer combo reset during remove_all_layers")
            except Exception as e:
                logger.debug(f"FilterMate: Error resetting layer combo during remove_all_layers: {e}")

            # CRITICAL: Reset QgsFeaturePickerWidget to prevent access violation
            # The widget has an internal timer that triggers scheduledReload
            try:
                if hasattr(dockwidget, 'mFeaturePickerWidget_exploring_single_selection'):
                    dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
                    logger.debug("FilterMate: FeaturePickerWidget reset during remove_all_layers")
            except Exception as e:
                logger.debug(f"FilterMate: Error resetting FeaturePickerWidget during remove_all_layers: {e}")

            # STABILITY FIX: Disconnect LAYER_TREE_VIEW signal to prevent callbacks to invalid layers
            try:
                if hasattr(iface, 'layerTreeView') and iface.layerTreeView():
                    iface.layerTreeView().currentLayerChanged.disconnect(dockwidget.on_layerTreeView_currentLayerChanged)
                    dockwidget._layer_tree_view_signal_connected = False
                    logger.debug("FilterMate: Disconnected layerTreeView signal during remove_all_layers")
            except Exception as e:
                logger.debug(f"FilterMate: Error disconnecting layerTreeView signal during remove_all_layers: {e}")

        logger.info("Handle remove all layers completed")

    def stop_pending_project_load(self) -> None:
        """Cancel the deferred add_layers of handle_project_initialization (unload, project change).

        The loading flag the load raised is lowered (2026-10-17 review: it stayed up, and the
        panel waited for a registration that would never come).
        """
        self._project_load_generation = getattr(self, '_project_load_generation', 0) + 1
        lower_flag = self.__dict__.pop('_project_load_flag_callback', None)
        if lower_flag is not None:
            try:
                lower_flag(False)
            except Exception as exc:  # catch-all safety net: app torn down
                logger.debug(f"Loading flag not lowered: {exc}")

    def handle_project_initialization(
        self,
        task_name: str,
        is_initializing: bool,
        is_loading: bool,
        dockwidget: Any,
        check_reset_flags_callback: Callable,
        set_initializing_flag_callback: Callable,
        set_loading_flag_callback: Callable,
        cancel_tasks_callback: Callable,
        init_env_vars_callback: Callable,
        get_project_callback: Callable,
        init_db_callback: Callable,
        manage_task_callback: Callable,
        temp_schema: str,
        stability_constants: Dict[str, int],
        registered_layer_ids_callback: Optional[Callable[[], set]] = None
    ) -> None:
        """
        Handle project read/new project initialization.

        Args:
            task_name: 'project_read' or 'new_project'
            is_initializing: Current initializing flag state
            is_loading: Current loading flag state
            dockwidget: Reference to dockwidget
            check_reset_flags_callback: Callback to check/reset stale flags
            set_initializing_flag_callback: Callback to set initializing flag
            set_loading_flag_callback: Callback to set loading flag
            cancel_tasks_callback: Callback to cancel tasks
            init_env_vars_callback: Callback to init environment variables
            get_project_callback: Callback to get current project
            init_db_callback: Callback to initialize database
            manage_task_callback: Callback to manage add_layers task
            temp_schema: PostgreSQL temp schema
            stability_constants: Timing constants dictionary
        """
        logger.debug(f"_handle_project_initialization called with task_name={task_name}")

        # PERF 2026-09-12: "project open → panel enabled" latency; the span is
        # closed by FilterMateApp._refresh_ui_with_layers.
        perf_mark_start("project_open")

        # STABILITY FIX: Check and reset stale flags that might block operations
        check_reset_flags_callback()

        # CRITICAL: Skip if already initializing to prevent recursive calls
        if is_initializing:
            logger.debug(f"Skipping {task_name} - already initializing project")
            return

        # CRITICAL: Skip if currently loading a new project (add_layers in progress)
        if is_loading:
            logger.debug(f"Skipping {task_name} - already loading new project")
            return

        # CRITICAL: Skip if dockwidget doesn't exist yet - run() handles initial setup
        if dockwidget is None:
            logger.debug(f"Skipping {task_name} - dockwidget not created yet (run() will handle)")
            return

        # Use timestamp-tracked flag setter
        set_initializing_flag_callback(True)

        # CRITICAL: Reset layer combo box before project change to prevent access violations
        # NOTE: Do NOT call clear() - it breaks the proxy model synchronization
        if dockwidget is not None:
            try:
                if hasattr(dockwidget, 'comboBox_filtering_current_layer'):
                    dockwidget.comboBox_filtering_current_layer.setLayer(None)
                    logger.debug(f"FilterMate: Layer combo reset before {task_name}")
            except Exception as e:
                logger.debug(f"FilterMate: Error resetting layer combo before {task_name}: {e}")

            # CRITICAL: Reset QgsFeaturePickerWidget to prevent access violation
            try:
                if hasattr(dockwidget, 'mFeaturePickerWidget_exploring_single_selection'):
                    dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
                    logger.debug(f"FilterMate: FeaturePickerWidget reset before {task_name}")
            except Exception as e:
                logger.debug(f"FilterMate: Error resetting FeaturePickerWidget before {task_name}: {e}")

        # STABILITY FIX: Set dockwidget busy flag to prevent concurrent layer changes
        if dockwidget is not None:
            dockwidget._plugin_busy = True

        try:
            # Verify project is valid
            project = QgsProject.instance()
            if not project:
                logger.warning(f"Project not available for {task_name}, skipping")
                return

            # Callback to reset temp schema flag and cancel tasks
            cancel_tasks_callback()

            # Callback to init environment variables
            init_env_vars_callback()

            # Get project from callback
            current_project = get_project_callback()

            # Verify project is still valid after init
            if not current_project:
                logger.warning(f"Project became invalid during {task_name}, skipping")
                set_loading_flag_callback(False)
                return

            # Initialize database
            try:
                init_db_callback()
            except Exception as e:
                logger.error(f"Error initializing database during {task_name}: {e}")

            # Use timestamp-tracked flag setter for loading
            set_loading_flag_callback(True)

            # Get all vector layers
            all_layers = list(current_project.mapLayers().values())
            usable_layers = self.filter_usable_layers(all_layers, postgresql_available=True)

            if usable_layers:
                logger.info(f"FilterMate: {task_name} - loading {len(usable_layers)} layers")

                # Schedule add_layers with delay for project load
                delay = stability_constants.get('PROJECT_LOAD_DELAY_MS', 2500)

                # The callback must survive until the timer fires (see _hold_callback)
                resolve_callback = _hold_callback(manage_task_callback)
                # 2026-10-17: ids, looked up again when the timer fires. The layer objects
                # captured here could be removed (deleted) during the delay; and a newer
                # project load or stop_pending_project_load() cancels this one.
                usable_ids = []
                for layer in usable_layers:
                    try:
                        usable_ids.append(layer.id())
                    except RuntimeError:  # deleted meanwhile
                        continue
                generation = self._project_load_generation = getattr(self, '_project_load_generation', 0) + 1
                self._project_load_flag_callback = set_loading_flag_callback  # lowered if canceled

                def safe_add_layers():
                    if getattr(self, '_project_load_generation', None) != generation:
                        return  # canceled or superseded
                    self.__dict__.pop('_project_load_flag_callback', None)  # the load runs: its flag is its own
                    strong_callback = resolve_callback()
                    if strong_callback is None or not callable(strong_callback):
                        return
                    try:
                        live_layers = [current_project.mapLayer(layer_id) for layer_id in usable_ids]
                    except RuntimeError:  # project deleted (QGIS closing)
                        return
                    # 2026-09-14: the layersAdded debounce of the project read
                    # usually registers the layers before this timer fires;
                    # registering them a second time cost a second
                    # LayersManagementEngineTask and UI rebuild per switch.
                    pending = [layer for layer in live_layers if layer is not None]
                    if registered_layer_ids_callback is not None:
                        try:
                            registered = set(registered_layer_ids_callback() or ())
                        except Exception as exc:  # callback on a torn-down app
                            logger.debug(f"registered layers unavailable: {exc}")
                            registered = set()
                        if registered:
                            pending = [layer for layer in pending if layer.id() not in registered]
                    if not pending:
                        logger.info(f"FilterMate: {task_name} - all {len(usable_layers)} layers already registered "
                                    "or removed meanwhile")
                        set_loading_flag_callback(False)
                        return
                    strong_callback(pending)

                QTimer.singleShot(delay, safe_add_layers)
            else:
                logger.info(f"FilterMate: {task_name} - no usable layers found")
                set_loading_flag_callback(False)
        finally:
            set_initializing_flag_callback(False)
            if dockwidget is not None:
                dockwidget._plugin_busy = False

    def schedule_postgres_layer_retry(
        self,
        pending_layers: List[QgsVectorLayer],
        project_layers: dict,
        manage_task_callback: Callable,
        stability_constants: dict,
        max_retries: int = 3
    ) -> None:
        """
        Schedule retry for PostgreSQL layers that may become valid after connection is established.

        Sprint 17: Extracted from FilterMateApp._on_layers_added() to reduce God Class.

        PostgreSQL layers may not be immediately valid due to connection timing.
        This method schedules retries with increasing delays to handle this case.

        Args:
            pending_layers: List of PostgreSQL layers that failed initial validation
            project_layers: PROJECT_LAYERS dict to check if layer was already added
            manage_task_callback: Callback to trigger add_layers task
            stability_constants: Dict with POSTGRESQL_EXTRA_DELAY_MS
            max_retries: Maximum number of retry attempts
        """
        from ...infrastructure.utils import is_sip_deleted

        if not pending_layers:
            return

        logger.info(f"FilterMate: {len(pending_layers)} PostgreSQL layers pending - scheduling retry")

        # The callback must survive until the timer fires (see _hold_callback)
        resolve_callback = _hold_callback(manage_task_callback)
        captured_pending = list(pending_layers)
        captured_project_layers = project_layers
        delay_ms = stability_constants.get('POSTGRESQL_EXTRA_DELAY_MS', 1500)

        def retry_postgres(retry_attempt: int = 1):
            callback = resolve_callback()
            if callback is None:
                return

            now_valid = []
            still_pending = []

            for layer in captured_pending:
                try:
                    if is_sip_deleted(layer):
                        continue
                    if layer.isValid() and layer.id() not in captured_project_layers:
                        now_valid.append(layer)
                        logger.info(f"PostgreSQL layer '{layer.name()}' is now valid (retry #{retry_attempt})")
                    elif not layer.isValid():
                        still_pending.append(layer)
                except (RuntimeError, AttributeError):
                    pass

            if now_valid:
                logger.info(f"FilterMate: Adding {len(now_valid)} PostgreSQL layers after retry #{retry_attempt}")
                callback(now_valid)

            # Schedule a second retry if layers are still pending
            if still_pending and retry_attempt < max_retries:
                logger.info(f"FilterMate: {len(still_pending)} PostgreSQL layers still not valid - scheduling retry #{retry_attempt + 1}")
                QTimer.singleShot(
                    delay_ms * retry_attempt,
                    lambda: retry_postgres(retry_attempt + 1)
                )

        # Retry after PostgreSQL connection establishment delay
        QTimer.singleShot(delay_ms, retry_postgres)

    def validate_and_cleanup_postgres_layers_on_add(
        self,
        layers: List[QgsVectorLayer]
    ) -> List[str]:
        """
        Validate PostgreSQL layers for orphaned MV references BEFORE adding them.

        Sprint 17: Extracted from FilterMateApp._on_layers_added() to reduce God Class.

        This fixes "relation does not exist" errors when layers with stale filters are added.

        Args:
            layers: List of layers being added

        Returns:
            List of layer names that were cleaned
        """
        try:
            from ...infrastructure.utils import validate_and_cleanup_postgres_layers
        except ImportError:
            logger.debug("validate_and_cleanup_postgres_layers not available")
            return []

        postgres_to_validate = [layer_item for layer_item in layers if layer_item.providerType() == 'postgres']
        if not postgres_to_validate:
            return []

        try:
            cleaned = validate_and_cleanup_postgres_layers(postgres_to_validate)
            if cleaned:
                logger.info(f"Cleared orphaned MV references from {len(cleaned)} layer(s) during add")
            return cleaned or []
        except Exception as e:
            logger.debug(f"Error validating PostgreSQL layers during add: {e}")
            return []
