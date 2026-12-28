"""
Filter Result Handler - Phase 4.3 God Class Reduction

Handles filter task completion, result application, and UI synchronization.
Extracted from FilterMateApp.filter_engine_task_completed (~445 lines).

This handler is responsible for:
1. Post-filtering cache management and cleanup
2. Layer refresh and UI synchronization
3. Filter history management (push/clear)
4. Success message display with backend info
5. Undo/redo button state updates
6. Current layer protection and restoration
7. Combobox stability with delayed timers
8. Exploring widgets reload and state restoration

v4.3: Strangler Fig Pattern - New service with fallback to FilterMateApp legacy code.
"""

import time
from typing import Optional, Dict, Any, Tuple
from qgis.PyQt.QtCore import QCoreApplication, QTimer
from qgis.core import QgsVectorLayer, QgsProject, QgsMessageLog, Qgis
from qgis.utils import iface

from ..infrastructure.logging import get_app_logger
from ..infrastructure.signal_utils import SignalBlocker

try:
    from ..infrastructure.perf_timer import perf_mark_start, perf_mark_end
except ImportError:  # test harnesses that stub the infrastructure package
    def perf_mark_start(name):  # noqa: D103 - no-op fallback
        return None

    def perf_mark_end(name, details=None):  # noqa: D103 - no-op fallback
        return None
from ..config.feedback_config import should_show_message
from ..infrastructure.feedback import show_success_with_backend, show_info
from ..infrastructure import feedback_forms
from .qgis.feature_count import count_text

logger = get_app_logger()


def _record_pending_pick(dockwidget) -> None:
    """Look at a user input on the current-layer combo box not looked at yet (``_record_pending_layer_pick``,
    ConfigurationManager._stamp_user_layer_picks): code that puts the source layer back runs it first, as it can
    run in the same pass of the event loop as the input, before the call the input posted."""
    record_pending_pick = getattr(dockwidget, '_record_pending_layer_pick', None)
    if callable(record_pending_pick):
        record_pending_pick()


def _panel_layer_id(dockwidget) -> Optional[str]:
    """Id of the dock's current layer (None: no layer, or a deleted one)."""
    try:
        layer = getattr(dockwidget, 'current_layer', None)
        return layer.id() if layer is not None else None
    except RuntimeError:
        return None


def _feature_count_or_none(layer) -> Optional[int]:
    """``layer.featureCount()``, None for a web service / network database (2026-10-17).

    QGIS counts a WFS / OGC API Features / ArcGIS layer with a request to the
    server: this runs on the main thread after every filter.
    """
    try:
        from .qgis.source_capability_probe import shown_feature_count_or_none as feature_count_or_none
    except ImportError:
        return layer.featureCount() if layer is not None else None
    return feature_count_or_none(layer)


class FilterResultHandler:
    """
    Handles filter operation completion and result application.

    Responsibilities:
    - Cache management (Spatialite multi-step cache clearing)
    - Layer and canvas refresh
    - Filter history updates (push new state, clear on reset)
    - Success message display with backend information
    - Undo/redo button state synchronization
    - Auto-zoom to filtered extent (if tracking enabled)
    - Current layer protection and restoration
    - Combobox stability with delayed signal protection
    - Exploring widgets reload after filtering

    Uses dependency injection callbacks to avoid circular dependencies
    and enable testing without QGIS UI dependencies.
    """

    def __init__(
        self,
        # Callbacks for FilterMateApp methods
        refresh_layers_and_canvas_callback=None,
        push_filter_to_history_callback=None,
        clear_filter_history_callback=None,
        update_undo_redo_buttons_callback=None,
        # Callbacks for accessing state
        get_project_layers_callback=None,
        get_dockwidget_callback=None,
        get_iface_callback=None,
    ):
        """
        Initialize FilterResultHandler with dependency injection.

        Args:
            refresh_layers_and_canvas_callback: Callback to refresh layers and canvas
            push_filter_to_history_callback: Callback to push filter state to history
            clear_filter_history_callback: Callback to clear filter history
            update_undo_redo_buttons_callback: Callback to update undo/redo button states
            get_project_layers_callback: Callback to get PROJECT_LAYERS dict
            get_dockwidget_callback: Callback to get dockwidget instance
            get_iface_callback: Callback to get iface instance (default: qgis.utils.iface)
        """
        self._refresh_layers_and_canvas = refresh_layers_and_canvas_callback
        self._push_filter_to_history = push_filter_to_history_callback
        self._clear_filter_history = clear_filter_history_callback
        self._update_undo_redo_buttons = update_undo_redo_buttons_callback
        self._get_project_layers = get_project_layers_callback
        self._get_dockwidget = get_dockwidget_callback
        self._get_iface = get_iface_callback or (lambda: iface)

    def handle_task_completion(
        self,
        task_name: str,
        source_layer: QgsVectorLayer,
        task_parameters: Dict[str, Any],
        current_layer_id_before_filter: Optional[str] = None
    ) -> None:
        """
        Handle completion of filtering operations.

        Called when FilterEngineTask completes successfully. Applies results to layers,
        updates UI, saves layer variables, and shows success messages.

        Args:
            task_name: Name of completed task ('filter', 'unfilter', 'reset')
            source_layer: Primary layer that was filtered
            task_parameters: Original task parameters including results
            current_layer_id_before_filter: Layer ID that was active before filtering
                (for restoration after completion)

        Notes:
            - The parts that hold for any filter (canvas, count, zoom, expression cache) are also those of
              handle_entry_completion; the others are FILTERING's (history, buttons, messages, backend indicator,
              PROJECT_LAYERS sync, current layer, widgets).
            - Applies subset filters to all affected layers
            - Updates layer variables in Spatialite database
            - Refreshes dockwidget UI state
            - Shows success message with feature counts
            - Handles both single and multi-layer filtering
        """
        if task_name not in ('filter', 'unfilter', 'reset'):
            return
        # A layer picked during the task: recorded before the source layer is put back in the combo box below
        # (applied when the post-filter window opens).
        _record_pending_pick(self._get_dockwidget() if self._get_dockwidget else None)

        # Refresh layers and map canvas
        # PERF 2026-09-12: each post-filter phase is timed (⏱ post_filter_*) so a
        # slow step shows up in filtermate.log instead of an unexplained gap.
        if self._refresh_layers_and_canvas:
            perf_mark_start("post_filter_canvas")
            self._refresh_layers_and_canvas(source_layer)
            perf_mark_end("post_filter_canvas")

        # Get task metadata
        perf_mark_start("post_filter_count")
        feature_count = _feature_count_or_none(source_layer)
        perf_mark_end("post_filter_count", source_layer.name())
        provider_type = task_parameters["infos"].get("layer_provider_type", "unknown")
        layer_count = len(task_parameters.get("task", {}).get("layers", [])) + 1

        # v2.4.13: Use actual backend for success message (not just requested provider type)
        # This ensures the message reflects what backend was really used (e.g., OGR fallback)
        display_backend, is_fallback = self._determine_backend(task_parameters, provider_type)

        # Handle filter history based on task type. 2026-11-16: a filter refused on every
        # layer changed nothing, its entry would only repeat the previous state; a reset
        # refused on some layer leaves it filtered, its history is kept.
        refused = task_parameters.get('_apply_failures') or []
        nothing_applied = bool(refused) and not task_parameters.get('_apply_applied')
        perf_mark_start("post_filter_history")
        if task_name in ('filter', 'unfilter'):  # 2026-12-08 (H6): an unfilter is a step Undo takes back
            if self._push_filter_to_history and not nothing_applied:
                self._push_filter_to_history(source_layer, task_parameters,
                                             feature_count if feature_count is not None else -1,
                                             provider_type, layer_count)
        elif task_name == 'reset':
            if self._clear_filter_history and not refused:
                self._clear_filter_history(source_layer, task_parameters)
        perf_mark_end("post_filter_history")

        # Update undo/redo button states
        if self._update_undo_redo_buttons:
            self._update_undo_redo_buttons()

        # Show success message with actual backend used. 2026-11-16: not when a provider
        # refused filters (FinishedHandler noted them and showed the warning that lists
        # them): "Successfully removed filters" then contradicted it.
        if refused:
            logger.info(f"Task '{task_name}': {len(refused)} filter(s) refused, no success message")
        else:
            self._show_task_completion_message(task_name, source_layer, display_backend, layer_count, is_fallback,
                                               feature_count=feature_count)
            # 2026-11-18: after enough successful filters, the one invitation to give a review
            if task_name == 'filter':
                feedback_forms.maybe_invite(self._get_iface())

        # Update backend indicator with actual backend used
        self._update_backend_indicator(task_parameters, provider_type, display_backend, is_fallback)

        # Zoom to filtered extent (global flag or per-layer is_tracking)
        # PERF 2026-09-12: only after a filter. After an unfilter/reset the
        # union extent is the whole dataset: zooming there launched a render of
        # ~2 M GeoPackage features that the next filter then waited 84 s for.
        # Removing a filter keeps the view where the user is.
        perf_mark_start("post_filter_zoom")
        if task_name == 'filter':
            self._handle_auto_zoom(source_layer, task_parameters)
        perf_mark_end("post_filter_zoom")

        # Sync PROJECT_LAYERS between app and dockwidget
        self._sync_project_layers()

        # v2.9.19: CRITICAL - Restore EXACT same current_layer that was active BEFORE filtering
        restored_layer = self._restore_current_layer(current_layer_id_before_filter)

        # FIX 2026-02-18: Suppress tracking zoom during post-filter widget reload.
        # _handle_auto_zoom already performed the correct zoom to filtered extent.
        # Without this flag, widget reload can trigger exploring_features_changed →
        # handle_exploring_features_result → zooming_to_features with partial data
        # (often just 1 feature), overriding the correct auto-zoom.
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if dockwidget:
            dockwidget._suppress_tracking_zoom = True
        perf_mark_start("post_filter_ui")
        try:
            # v2.8.15: CRITICAL FIX - Ensure current_layer combo and exploring panel stay synchronized
            # v3.0.10: Use restored_layer directly to avoid issues if current_layer is modified by async signals
            self._refresh_ui_after_filtering(restored_layer, display_backend, current_layer_id_before_filter)
        finally:
            if dockwidget:
                dockwidget._suppress_tracking_zoom = False
            perf_mark_end("post_filter_ui")

        # v2.8.13: CRITICAL - Invalidate expression cache after filtering
        self._invalidate_expression_cache(source_layer, task_parameters)

        # PERF 2026-09-12: span opened when the task was created (FilterMateApp)
        try:
            perf_mark_end(f"task_{task_name}", f"{source_layer.name()}, {layer_count} layer(s)")
        except (RuntimeError, AttributeError):
            perf_mark_end(f"task_{task_name}")

    def handle_entry_completion(self, source_layer: QgsVectorLayer, task_parameters: Dict[str, Any]) -> Optional[int]:
        """Complete a native filter launched without the dock (FilterMateApp.run_native_filter).

        Only the parts of handle_task_completion that hold for any filter: the canvas refreshed, the zoom of
        FILTERING (auto_zoom_on_filter, is_tracking), the expression cache of the layers changed. Never FILTERING's
        history, buttons, messages, backend indicator, PROJECT_LAYERS sync, current layer or widgets: the caller
        reports its own outcome.

        Args:
            source_layer: The source layer of the filter.
            task_parameters: The task's own parameters (``_subset_change_token`` for the zoom).

        Returns:
            The features the source shows now, None when not known (a web service).
        """
        if self._refresh_layers_and_canvas:
            perf_mark_start("post_filter_canvas")
            self._refresh_layers_and_canvas(source_layer)
            perf_mark_end("post_filter_canvas")
        feature_count = _feature_count_or_none(source_layer)
        perf_mark_start("post_filter_zoom")
        self._handle_auto_zoom(source_layer, task_parameters)
        perf_mark_end("post_filter_zoom")
        self._invalidate_expression_cache(source_layer, task_parameters)
        try:
            perf_mark_end("task_native_filter", source_layer.name())
        except (RuntimeError, AttributeError):
            perf_mark_end("task_native_filter")
        return feature_count

    def handle_task_terminated(self, current_layer_id_before_filter: Optional[str] = None) -> None:
        """
        Handle a filter task that failed or was canceled.

        FilterMateApp._set_filter_protection_flags blocked the current-layer combo box, disconnected
        its handler and the layer tree link, and set the filtering flag; the completion undoes it,
        a failed or canceled task never reached it. Same post-filter window as after a completion
        (a layer picked during the task is applied at once).

        Args:
            current_layer_id_before_filter: Layer ID that was active before filtering
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return
        logger.info("Filter task terminated: ending the protection of the current layer")
        _record_pending_pick(dockwidget)
        self._reconnect_layer_tree_view_signal()
        self._schedule_delayed_reconnection(current_layer_id_before_filter)

    def _determine_backend(
        self,
        task_parameters: Dict[str, Any],
        provider_type: str
    ) -> Tuple[str, bool]:
        """
        Determine actual backend used and whether it was a fallback.

        Args:
            task_parameters: Task parameters containing actual_backends dict
            provider_type: Requested provider type

        Returns:
            Tuple of (display_backend, is_fallback)
        """
        actual_backends = task_parameters.get('actual_backends', {})

        # Determine display_backend from actual_backends dictionary
        # Priority: if any layer used 'ogr', show 'ogr' (it means fallback was used)
        if actual_backends:
            backends_used = set(actual_backends.values())
            if 'ogr' in backends_used:
                # OGR fallback was used for at least one layer
                display_backend = 'ogr'
            else:
                # Use the first backend found (they should all be the same)
                display_backend = next(iter(actual_backends.values()))
        else:
            # No actual_backends recorded, fallback to requested provider_type
            display_backend = provider_type

        # Check if OGR was used as fallback (provider requested spatialite/postgresql but got ogr)
        is_fallback = (display_backend == 'ogr' and provider_type != 'ogr')

        return display_backend, is_fallback

    def _show_task_completion_message(
        self,
        task_name: str,
        source_layer: QgsVectorLayer,
        provider_type: str,
        layer_count: int,
        is_fallback: bool,
        feature_count: Optional[int] = None
    ) -> None:
        """
        Show success message with backend info and feature counts.

        Args:
            task_name: Name of completed task ('filter', 'unfilter', 'reset')
            source_layer: Source layer with results
            provider_type: Backend provider type
            layer_count: Number of layers affected
            is_fallback: True if OGR was used as fallback
            feature_count: Count already obtained by the caller (avoids a
                second provider round-trip); computed here when omitted
        """
        if feature_count is None:
            feature_count = _feature_count_or_none(source_layer)
        show_success_with_backend(provider_type, task_name, layer_count, is_fallback=is_fallback)

        # Only show feature count if configured to do so
        if should_show_message('filter_count'):
            count_str = count_text(feature_count)
            if task_name == 'filter':
                show_info(
                    QCoreApplication.translate(
                        "FilterResultHandler",
                        "{count} features visible in main layer"
                    ).format(count=count_str)
                )
            elif task_name == 'unfilter':
                # 2026-12-28: "All filters cleared" was said while the layers not ticked keep theirs
                show_info(
                    QCoreApplication.translate(
                        "TaskCompletionMessenger",
                        "Filter cleared for '{layer_name}': {count} features visible"
                    ).format(layer_name=source_layer.name(), count=count_str)
                )
            elif task_name == 'reset':
                show_info(
                    QCoreApplication.translate(
                        "FilterResultHandler",
                        "{count} features visible in main layer"
                    ).format(count=count_str)
                )

    def _update_backend_indicator(
        self,
        task_parameters: Dict[str, Any],
        provider_type: str,
        display_backend: str,
        is_fallback: bool
    ) -> None:
        """
        Update backend indicator with actual backend used.

        v2.9.25: Pass is_fallback flag to show "Spatialite*" when OGR fallback was used.

        Args:
            task_parameters: Task parameters containing PostgreSQL connection info
            provider_type: Requested provider type
            display_backend: Actual backend used
            is_fallback: Whether OGR fallback was used
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return

        if hasattr(dockwidget, '_update_backend_indicator'):
            actual_backends = task_parameters.get('actual_backends', {})
            if actual_backends:
                # Get PostgreSQL connection status
                postgresql_conn = task_parameters.get('infos', {}).get('postgresql_connection_available')
                # v2.9.25: If fallback was used, show the original provider with fallback indicator
                if is_fallback:
                    # Show original provider type with fallback flag
                    dockwidget._update_backend_indicator(
                        provider_type, postgresql_conn,
                        actual_backend=f"{provider_type}_fallback"
                    )
                else:
                    dockwidget._update_backend_indicator(provider_type, postgresql_conn, display_backend)

    def _handle_auto_zoom(
        self,
        source_layer: QgsVectorLayer,
        task_parameters: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Zoom to the filtered extent of the source layer.

        Honours the global ``APP.OPTIONS.EXPLORATION.auto_zoom_on_filter``
        flag and the per-layer ``is_tracking`` override (the latter wins
        when the global flag is off).

        Args:
            source_layer: Primary layer that was filtered.
            task_parameters: Original task parameters; their
                ``_subset_change_token`` skips a zoom a newer subset superseded.
        """
        from .auto_zoom import auto_zoom_to_filtered, zoom_layers_for_filter

        # H1 (audit 2026-04-29): the filter task captured a subset-change
        # token at scheduling time. If a favorite has been applied between
        # then and this finished() callback, the token has advanced and
        # this zoom would clobber the canvas the user is now looking at.
        expected_token = None
        if task_parameters:
            expected_token = task_parameters.get("_subset_change_token")

        # 2026-11-24: the filtered extent of the source layer, after any filter (see
        # zoom_layers_for_filter). The extents of the targets also cost 2.2-9.8 s of
        # provider queries on the main thread (PERF 2026-09-12).
        layers = zoom_layers_for_filter(source_layer)

        project_layers = self._get_project_layers() if self._get_project_layers else {}
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        iface_obj = self._get_iface()

        auto_zoom_to_filtered(
            layers,
            project_layers,
            dockwidget=dockwidget,
            iface_obj=iface_obj,
            expected_token=expected_token,
        )

    def _sync_project_layers(self) -> None:
        """Sync PROJECT_LAYERS between FilterMateApp and dockwidget."""
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        project_layers = self._get_project_layers() if self._get_project_layers else {}

        if dockwidget and project_layers:
            dockwidget.PROJECT_LAYERS = project_layers

    def _restore_current_layer(self, current_layer_id_before_filter: Optional[str]) -> Optional[QgsVectorLayer]:
        """
        Restore the current layer that was active before filtering.

        v2.9.19: CRITICAL - The combobox must show the SAME layer before and after filtering - NEVER change

        Args:
            current_layer_id_before_filter: Layer ID that was active before filtering

        Returns:
            Restored layer or None if restoration failed
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return None

        restored_layer = None
        if current_layer_id_before_filter:
            restored_layer = QgsProject.instance().mapLayer(current_layer_id_before_filter)
            if restored_layer and restored_layer.isValid():
                dockwidget.current_layer = restored_layer
                logger.info(f"v2.9.19: ✅ Restored current_layer to '{restored_layer.name()}' (same as before filtering)")
            else:
                logger.warning(f"v2.9.19: ⚠️ Could not restore layer ID {current_layer_id_before_filter} - layer no longer exists")
                # Fallback: try to find ANY valid layer
                if hasattr(dockwidget, '_ensure_valid_current_layer'):
                    dockwidget.current_layer = dockwidget._ensure_valid_current_layer(None)
                    if dockwidget.current_layer:
                        logger.info(f"v2.9.19: ⚠️ Fallback: selected '{dockwidget.current_layer.name()}' as current_layer")
        else:
            logger.warning("v2.9.19: ⚠️ No saved current_layer to restore - searching for valid layer")
            # Fallback: ensure we have SOME valid layer if layers exist
            project_layers = self._get_project_layers() if self._get_project_layers else {}
            if not dockwidget.current_layer and len(project_layers) > 0:
                if hasattr(dockwidget, '_ensure_valid_current_layer'):
                    dockwidget.current_layer = dockwidget._ensure_valid_current_layer(None)
                    if dockwidget.current_layer:
                        logger.info(f"v2.9.19: ⚠️ Auto-selected '{dockwidget.current_layer.name()}' as current_layer")

        return restored_layer

    def _refresh_ui_after_filtering(
        self,
        restored_layer: Optional[QgsVectorLayer],
        display_backend: str,
        current_layer_id_before_filter: Optional[str]
    ) -> None:
        """
        Refresh UI components after filtering completes.

        v2.8.15: CRITICAL FIX - Ensure current_layer combo and exploring panel stay synchronized after filtering
        v2.8.16: Extended to ALL backends (not just OGR) - Spatialite/PostgreSQL can also cause combobox reset

        Args:
            restored_layer: The layer restored from before filtering
            display_backend: Backend used for the operation
            current_layer_id_before_filter: Layer ID that was active before filtering
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return

        # v3.0.10: Use restored_layer directly to avoid issues if current_layer is modified by async signals
        target_layer = restored_layer if restored_layer and restored_layer.isValid() else dockwidget.current_layer

        try:
            if not target_layer:
                logger.warning("v2.9.19: ⚠️ target_layer is None after filtering - skipping UI refresh")
                return

            # 1. Ensure combobox still shows the current layer (CRITICAL for UX)
            self._ensure_combobox_shows_correct_layer(target_layer)

            # 2. Force reload of exploring widgets to refresh feature lists after filtering
            self._reload_exploring_widgets(target_layer, display_backend)

            # 3. v2.8.16: Force explicit layer repaint to ensure canvas displays filtered features
            self._trigger_layer_repaint(target_layer, display_backend)

        except (AttributeError, RuntimeError) as e:
            logger.error(f"v2.9.19: ❌ Error refreshing UI after {display_backend} filter: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
        finally:
            # v2.9.20: CRITICAL FIX - finally OUTSIDE if block to guarantee execution
            # This ensures signal reconnection happens even if current_layer is None
            self._finalize_filtering(current_layer_id_before_filter)

    def reload_exploring_after_history_step(self, layer: QgsVectorLayer) -> None:
        """Undo and Redo of FILTERING: the lists of EXPLORING of ``layer`` follow the filter put back, as after a
        Filter or an Unfilter (2026-12-10: the multiple selection list kept the features of the filter undone).

        The tracking zoom is held during the reload, as after a filter: a list read half way must not move the map.
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if dockwidget is None or layer is None:
            return
        dockwidget._suppress_tracking_zoom = True
        whole = getattr(dockwidget, '_fm_whole', None)  # the rows ticked that this step hides are no longer chosen
        try:
            if whole is not None:
                whole.step_taken(layer)
            self._reload_exploring_widgets(layer, "undo / redo")
            if whole is not None:
                whole.let_go(layer)
        except (RuntimeError, KeyError, AttributeError):  # the step is taken: the lists are a help
            logger.debug("The rows this step hides are still chosen in EXPLORING", exc_info=True)
        finally:
            dockwidget._suppress_tracking_zoom = False

    def _ensure_combobox_shows_correct_layer(self, target_layer: QgsVectorLayer) -> None:
        """
        Ensure combobox still shows the current layer after filtering.

        v2.9.19: This should now be the EXACT same layer as before filtering

        Args:
            target_layer: Layer that should be shown in combobox
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return

        current_combo_layer = dockwidget.comboBox_filtering_current_layer.currentLayer()
        if not current_combo_layer or current_combo_layer.id() != target_layer.id():
            logger.info(f"v2.9.19: 🔄 Combobox reset detected - restoring to '{target_layer.name()}'")
            # Temporarily disconnect to prevent signal during setLayer
            if hasattr(dockwidget, 'manageSignal'):
                dockwidget.manageSignal(["FILTERING", "CURRENT_LAYER"], 'disconnect')
            dockwidget.comboBox_filtering_current_layer.setLayer(target_layer)
            # Note: Don't reconnect here - let the finally block handle it for consistency
        else:
            logger.info(f"v2.9.19: ✅ Combobox already shows correct layer '{target_layer.name()}'")

    def _reload_exploring_widgets(self, target_layer: QgsVectorLayer, display_backend: str) -> None:
        """
        Force reload of exploring widgets to refresh feature lists after filtering.

        v2.9.20: CRITICAL - ALWAYS reload exploring widgets, even if current_layer didn't change

        Args:
            target_layer: Layer to reload widgets for
            display_backend: Backend used for the operation
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        project_layers = self._get_project_layers() if self._get_project_layers else {}
        if not dockwidget or not project_layers:
            return

        try:
            if target_layer.id() not in project_layers:
                logger.warning(f"v2.9.20: ⚠️ target_layer ID {target_layer.id()} not in PROJECT_LAYERS - cannot reload exploring widgets")
                return

            layer_props = project_layers[target_layer.id()]
            logger.info(f"v2.9.20: 🔄 Reloading exploring widgets for '{target_layer.name()}' after {display_backend} filter")

            # FORCE complete reload of exploring widgets with the saved layer
            if hasattr(dockwidget, '_reload_exploration_widgets'):
                dockwidget._reload_exploration_widgets(target_layer, layer_props)

            # v2.9.28: CRITICAL FIX - Always restore groupbox UI state after filtering
            self._restore_groupbox_ui_state(layer_props)

            # v2.9.41: CRITICAL - Update button states after filtering completes
            if hasattr(dockwidget, '_update_exploring_buttons_state'):
                dockwidget._update_exploring_buttons_state()
                logger.info(f"v2.9.41: ✅ Updated exploring button states after {display_backend} filter")

            logger.info("v2.9.20: ✅ Exploring widgets reloaded successfully")
        except Exception as exploring_error:
            logger.error(f"v2.9.20: ❌ Error reloading exploring widgets: {exploring_error}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")

    def _restore_groupbox_ui_state(self, layer_props: Dict[str, Any]) -> None:
        """
        Restore groupbox UI state after filtering.

        v2.9.28: Use saved groupbox from layer_props if available, fallback to current or default

        Args:
            layer_props: Layer properties containing groupbox state
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget or not hasattr(dockwidget, '_restore_groupbox_ui_state'):
            return

        groupbox_to_restore = None
        if "current_exploring_groupbox" in layer_props.get("exploring", {}):
            groupbox_to_restore = layer_props["exploring"]["current_exploring_groupbox"]
        if not groupbox_to_restore and hasattr(dockwidget, 'current_exploring_groupbox'):
            groupbox_to_restore = dockwidget.current_exploring_groupbox
        if not groupbox_to_restore:
            groupbox_to_restore = "single_selection"  # Default fallback

        dockwidget._restore_groupbox_ui_state(groupbox_to_restore)
        logger.info(f"v2.9.28: ✅ Restored groupbox UI state for '{groupbox_to_restore}'")

    def _trigger_layer_repaint(self, target_layer: QgsVectorLayer, display_backend: str) -> None:
        """
        Force explicit layer repaint to ensure canvas displays filtered features.

        All backends may require explicit triggerRepaint() on BOTH source and current layer

        Args:
            target_layer: Layer to repaint
            display_backend: Backend used for the operation
        """
        try:
            logger.debug(f"v2.9.20: {display_backend} filter completed - triggering layer repaint")
            if target_layer.isValid():
                target_layer.triggerRepaint()
            # Force canvas refresh with stopRendering first to prevent conflicts
            iface_obj = self._get_iface()
            canvas = iface_obj.mapCanvas()
            canvas.stopRendering()
            canvas.refresh()
            logger.info("v2.9.20: ✅ Canvas repaint completed")
        except Exception as repaint_error:
            logger.error(f"v2.9.20: ❌ Error triggering layer repaint: {repaint_error}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")

    def _finalize_filtering(self, current_layer_id_before_filter: Optional[str]) -> None:
        """
        Finalize filtering operation with signal reconnection and protection.

        v3.0.12: CRITICAL - Set time-based protection BEFORE reconnecting signals
        v3.0.19: CRITICAL FIX - Keep combobox signals BLOCKED during entire 5s protection window

        Args:
            current_layer_id_before_filter: Layer ID that was active before filtering
        """
        logger.info("🔄 _finalize_filtering CALLED")
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            logger.warning("❌ _finalize_filtering: dockwidget is None")
            return

        try:
            # v3.0.12: Set time-based protection BEFORE reconnecting signals
            dockwidget._filter_completed_time = time.time()
            if current_layer_id_before_filter:
                dockwidget._saved_layer_id_before_filter = current_layer_id_before_filter
                logger.info(f"v3.0.12: ⏱️ Initial protection set for layer '{current_layer_id_before_filter[:8]}...'")

            # v2.9.26: CRITICAL - Ensure combobox shows correct layer BEFORE reconnecting signal
            self._force_combobox_restoration(current_layer_id_before_filter)

            # v3.0.19: CRITICAL - Keep combobox signals BLOCKED during 5s protection
            logger.debug("v3.0.19: ⏳ Keeping current_layer signal DISCONNECTED during 5s protection")

            # v2.9.27: Reconnect LAYER_TREE_VIEW signal (if legend link enabled)
            self._reconnect_layer_tree_view_signal()

            # v2.9.24: CRITICAL FIX - Force reconnect ACTION signals
            logger.info("📡 About to call _force_reconnect_action_signals()")
            self._force_reconnect_action_signals()

            # FIX 2026-02-18: Reconnect toolbox signal and sync button states
            # The toolBox_tabTools.currentChanged signal may have been disconnected
            # during filtering (e.g., via disconnect_widgets_signals from add_layers).
            # Without this, switching tabs won't update action button enabled states.
            self._reconnect_toolbox_signal()

            # v3.0.11: CRITICAL FIX - Force reconnect EXPLORING signals
            self._force_reconnect_exploring_signals()

            # v2.9.20: FORCE invalidation of exploring cache after filtering
            self._invalidate_exploring_cache()

            # v3.0.12: Final combobox protection BEFORE resetting filtering flag
            self._final_combobox_protection(current_layer_id_before_filter)

            # v3.0.12: Update protection time AFTER restoring combobox
            dockwidget._filter_completed_time = time.time()
            if current_layer_id_before_filter:
                dockwidget._saved_layer_id_before_filter = current_layer_id_before_filter
            logger.info("v3.0.12: ⏱️ Updated 2000ms protection window AFTER combobox restoration")

            # v3.0.19: Schedule combobox signal reconnection AFTER protection expires
            self._schedule_delayed_reconnection(current_layer_id_before_filter)

        except Exception as reconnect_error:
            logger.error(f"v2.9.20: ❌ Failed to reconnect signals: {reconnect_error}")
            # v2.9.25: Reset flag even on error
            if dockwidget:
                dockwidget._filtering_in_progress = False

    def _force_combobox_restoration(self, current_layer_id_before_filter: Optional[str]) -> None:
        """
        Force combobox to show correct layer before reconnecting signals.

        Args:
            current_layer_id_before_filter: Layer ID to restore
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget or not current_layer_id_before_filter:
            return

        restored_layer = QgsProject.instance().mapLayer(current_layer_id_before_filter)
        current_combo_layer = dockwidget.comboBox_filtering_current_layer.currentLayer()
        combo_name = current_combo_layer.name() if current_combo_layer else "(None)"
        restored_name = restored_layer.name() if restored_layer else "(None)"

        # v3.0.16: DEBUG - Log current combobox state
        QgsMessageLog.logMessage(
            f"v3.0.16: 🔍 Combobox state: current='{combo_name}', should_be='{restored_name}'",
            "FilterMate", Qgis.MessageLevel.Info
        )

        if restored_layer and restored_layer.isValid():
            if not current_combo_layer or current_combo_layer.id() != restored_layer.id():
                # KEEP SIGNALS BLOCKED - don't unblock yet!
                dockwidget.comboBox_filtering_current_layer.setLayer(restored_layer)
                QgsMessageLog.logMessage(
                    f"v3.0.19: ✅ FORCED combobox to '{restored_layer.name()}' (signals STAY BLOCKED)",
                    "FilterMate", Qgis.MessageLevel.Info
                )
                logger.info(f"v3.0.19: ✅ FINALLY - Forced combobox to '{restored_layer.name()}' (signals blocked)")

            # v3.0.10: Also ensure current_layer is set correctly
            if dockwidget.current_layer is None or dockwidget.current_layer.id() != restored_layer.id():
                dockwidget.current_layer = restored_layer
                logger.info(f"v3.0.10: ✅ FINALLY - Ensured current_layer is '{restored_layer.name()}'")

    def _reconnect_layer_tree_view_signal(self) -> None:
        """Reconnect LAYER_TREE_VIEW signal if legend link option is enabled."""
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return

        if hasattr(dockwidget, 'project_props'):
            link_enabled = dockwidget.project_props.get("OPTIONS", {}).get("LAYERS", {}).get(
                "LINK_LEGEND_LAYERS_AND_CURRENT_LAYER_FLAG", False
            )
            if link_enabled and hasattr(dockwidget, 'manageSignal'):
                try:
                    dockwidget.manageSignal(["QGIS", "LAYER_TREE_VIEW"], 'connect')
                    logger.debug("v2.9.27: ✅ FINALLY - Reconnected LAYER_TREE_VIEW signal after filtering")
                except Exception as e:
                    logger.debug(f"Could not reconnect LAYER_TREE_VIEW signal: {e}")

    def _force_reconnect_action_signals(self) -> None:
        """Force reconnect ACTION signals after filtering."""
        logger.info("🔄 _force_reconnect_action_signals CALLED in filter_result_handler")
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if dockwidget and hasattr(dockwidget, 'force_reconnect_action_signals'):
            logger.info("   -> Delegating to dockwidget.force_reconnect_action_signals()")
            dockwidget.force_reconnect_action_signals()
        else:
            logger.warning(f"   -> FAILED: dockwidget={dockwidget}, has_method={hasattr(dockwidget, 'force_reconnect_action_signals') if dockwidget else False}")

    def _force_reconnect_exploring_signals(self) -> None:
        """Force reconnect EXPLORING signals after filtering."""
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if dockwidget and hasattr(dockwidget, 'force_reconnect_exploring_signals'):
            dockwidget.force_reconnect_exploring_signals()

    def _reconnect_toolbox_signal(self) -> None:
        """FIX 2026-02-18: Reconnect toolBox_tabTools.currentChanged and sync button states.

        After filtering, the toolbox signal may have been disconnected (e.g., by
        disconnect_widgets_signals from add_layers task). Without this signal,
        switching between filtering/exporting/exploring tabs won't update
        action button enabled/disabled states.

        Also calls select_tabTools_index() to synchronize button states with
        the current tab, ensuring correct enabled/disabled states.
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return

        # Reconnect toolbox signal
        toolbox = getattr(dockwidget, 'toolBox_tabTools', None)
        if toolbox and hasattr(dockwidget, 'select_tabTools_index'):
            try:
                try:
                    toolbox.currentChanged.disconnect(dockwidget.select_tabTools_index)
                except (TypeError, RuntimeError):
                    pass  # Not connected - expected
                toolbox.currentChanged.connect(dockwidget.select_tabTools_index)
                logger.debug("FIX 2026-02-18: ✓ Reconnected toolBox_tabTools.currentChanged")
            except Exception as e:
                logger.warning(f"FIX 2026-02-18: Could not reconnect toolbox signal: {e}")

        # Sync button states with current tab
        if hasattr(dockwidget, 'select_tabTools_index'):
            try:
                dockwidget.select_tabTools_index()
                logger.debug("FIX 2026-02-18: ✓ Synced action button states with current tab")
            except Exception as e:
                logger.warning(f"FIX 2026-02-18: Could not sync tab button states: {e}")

    def _invalidate_exploring_cache(self) -> None:
        """Invalidate exploring cache after filtering to show fresh features."""
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if dockwidget and hasattr(dockwidget, 'invalidate_exploring_cache') and dockwidget.current_layer:
            dockwidget.invalidate_exploring_cache(dockwidget.current_layer.id())
            logger.info(f"v2.9.20: ✅ Invalidated exploring cache for '{dockwidget.current_layer.name()}'")

    def _final_combobox_protection(self, current_layer_id_before_filter: Optional[str]) -> None:
        """
        Final combobox protection before resetting filtering flag.

        v3.0.12: Ensures combobox shows saved layer BEFORE allowing signals through

        Args:
            current_layer_id_before_filter: Layer ID to restore
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget or not current_layer_id_before_filter:
            return

        final_layer = QgsProject.instance().mapLayer(current_layer_id_before_filter)
        if final_layer and final_layer.isValid():
            current_combo = dockwidget.comboBox_filtering_current_layer.currentLayer()
            if not current_combo or current_combo.id() != final_layer.id():
                # Block and restore combobox to correct layer
                with SignalBlocker(dockwidget.comboBox_filtering_current_layer):
                    dockwidget.comboBox_filtering_current_layer.setLayer(final_layer)
                # Also update current_layer reference in dockwidget
                dockwidget.current_layer = final_layer
                logger.info(f"v3.0.12: ✅ FINAL - Restored combobox to '{final_layer.name()}' BEFORE signal unlock")

    def _schedule_delayed_reconnection(self, current_layer_id_before_filter: Optional[str]) -> None:
        """
        Schedule delayed combobox checks and signal reconnection.

        v3.0.19: Keep signals BLOCKED during entire 5s protection window
        v4.1.4 FIX 2026-01-17: ALWAYS reset _filtering_in_progress, even if layer ID is None

        Args:
            current_layer_id_before_filter: Layer ID to monitor and restore
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget:
            return

        # FIX 2026-01-17: If no layer ID to restore, still schedule the flag reset
        # This ensures undo/redo/unfilter buttons work after filtering
        if not current_layer_id_before_filter:
            logger.warning("v4.1.4: ⚠️ No layer ID to restore, scheduling immediate flag reset")

            def reset_flag_only():
                try:
                    if dockwidget:
                        dockwidget._filtering_in_progress = False
                        logger.info("v4.1.4: ✅ Reset _filtering_in_progress (no layer restoration needed)")
                except Exception as e:
                    logger.error(f"v4.1.4: Error resetting flag: {e}")
            QTimer.singleShot(100, reset_flag_only)
            return

        saved_layer_id = current_layer_id_before_filter
        # One generation per window: a timer of an earlier window (or of a window ended early by
        # a user pick) does nothing, not even during the next task.
        generation = getattr(dockwidget, '_combo_protection_gen', 0) + 1
        dockwidget._combo_protection_gen = generation
        protection_started = time.perf_counter()
        # Picks count from the task's start (FilterMateApp._set_filter_protection_flags): the combo
        # box was blocked during the task, a layer picked then was shown but never applied.
        picks_since = min(protection_started, getattr(dockwidget, '_combo_blocked_at', None) or protection_started)

        def window_current():
            return getattr(dockwidget, '_combo_protection_gen', None) == generation

        def user_picked():
            """A layer other than the source picked during the task or in this window."""
            picked_at, picked_id = getattr(dockwidget, '_user_layer_pick', None) or (0.0, None)
            return picked_at >= picks_since and picked_id not in (None, saved_layer_id)

        def restore_combobox_if_needed():
            """Check and restore combobox to saved layer if it was changed."""
            try:
                if not dockwidget or not window_current():
                    return
                # This check and a user input can fall due in one pass of the event loop: it used to put the
                # source layer back over the pick (which now ends the window).
                _record_pending_pick(dockwidget)
                if not window_current() or user_picked():
                    return
                saved_layer = QgsProject.instance().mapLayer(saved_layer_id)
                if saved_layer and saved_layer.isValid():
                    current_combo = dockwidget.comboBox_filtering_current_layer.currentLayer()
                    current_name = current_combo.name() if current_combo else "(None)"
                    # v3.0.16: Log every check to QGIS MessageLog
                    QgsMessageLog.logMessage(
                        f"v3.0.19: 🔄 DELAYED CHECK - combobox='{current_name}', expected='{saved_layer.name()}'",
                        "FilterMate", Qgis.MessageLevel.Info
                    )
                    if not current_combo or current_combo.id() != saved_layer.id():
                        logger.info(f"v3.0.19: 🔧 DELAYED CHECK - Combobox was changed, restoring to '{saved_layer.name()}'")
                        QgsMessageLog.logMessage(
                            f"v3.0.19: 🔧 RESTORING combobox from '{current_name}' to '{saved_layer.name()}'",
                            "FilterMate", Qgis.MessageLevel.Warning
                        )
                        if _panel_layer_id(dockwidget) not in (None, saved_layer_id):
                            # The panel moved too (an undo in the window lets async layer changes through, a
                            # raster page can show): back through the layer change, so that the coverage panel
                            # follows. Ignored while the filtering flag is set.
                            dockwidget.current_layer_changed(saved_layer, manual_change=True)
                        # Keep signals blocked during restore
                        dockwidget.comboBox_filtering_current_layer.setLayer(saved_layer)
                        dockwidget.current_layer = saved_layer
            except Exception as e:
                logger.debug(f"v3.0.19: Error in delayed combobox check: {e}")

        def unblock_and_reconnect_combobox():
            """Unblock combobox signals and reconnect handler AFTER protection window.

            Also called at once when the user picks a layer in the window
            (ConfigurationManager._stamp_user_layer_picks via ``_end_post_filter_window``).
            """
            try:
                if not dockwidget or not window_current():
                    return
                dockwidget._combo_protection_gen = generation + 1  # this window is over
                dockwidget._end_post_filter_window = None
                # Unblock Qt internal signals
                dockwidget.comboBox_filtering_current_layer.blockSignals(False)
                # Reconnect our handler
                if hasattr(dockwidget, 'manageSignal'):
                    dockwidget.manageSignal(["FILTERING", "CURRENT_LAYER"], 'connect', 'layerChanged')

                # FIX 2026-02-18: Reconnect toolbox signal + sync button states
                # Ensures tab switching properly updates action buttons after filtering
                self._reconnect_toolbox_signal()

                # v3.0.19: CRITICAL FIX - Reset _filtering_in_progress HERE, not earlier
                dockwidget._filtering_in_progress = False

                apply_user_pick()

                logger.debug("v3.0.19: ✅ Unblocked combobox, reconnected handler, and reset filtering flag after protection")
                QgsMessageLog.logMessage(
                    "v3.0.19: ✅ Combobox protection ENDED - signals reconnected, filtering flag reset",
                    "FilterMate", Qgis.MessageLevel.Info
                )
            except RuntimeError as e:
                # The dock went away before this deferred call (QGIS closing, FilterMate turned off): nothing is left
                # to unblock, and it is no error (seen in a bench on 28/12/2026). Any other RuntimeError is one.
                if 'has been deleted' in str(e):
                    logger.debug(f"Combobox protection: the dock is gone: {e}")
                else:
                    logger.error(f"v3.0.19: Error reconnecting combobox: {e}")
            except Exception as e:
                logger.error(f"v3.0.19: Error reconnecting combobox: {e}")

        def apply_user_pick():
            """The layer the user picked during the task or in this window (signals blocked: never processed)
            becomes current."""
            try:
                picked_at, picked_id = getattr(dockwidget, '_user_layer_pick', None) or (0.0, None)
                if picked_at < picks_since or not picked_id:
                    return
                app = getattr(dockwidget, 'app', None)
                if app is not None and (getattr(app, '_initializing_project', False)
                                        or getattr(app, '_loading_new_project', False)):
                    return
                picked = QgsProject.instance().mapLayer(picked_id)
                current = getattr(dockwidget, 'current_layer', None)
                if picked is None or picked_id not in getattr(dockwidget, 'PROJECT_LAYERS', {}):
                    return
                if current is not None and current.id() == picked_id:
                    return
                logger.info(f"Applying the layer picked during the post-filter window: '{picked.name()}'")
                shown = dockwidget.comboBox_filtering_current_layer.currentLayer()
                if shown is None or shown.id() != picked_id:
                    dockwidget.comboBox_filtering_current_layer.setLayer(picked)  # signals connected: applies it
                else:
                    dockwidget.current_layer_changed(picked, manual_change=True)
            except (RuntimeError, AttributeError) as e:
                logger.debug(f"Layer picked during the post-filter window not applied: {e}")

        dockwidget._end_post_filter_window = unblock_and_reconnect_combobox
        if user_picked():  # during the task: applied now, not put back
            unblock_and_reconnect_combobox()
            return

        # Schedule checks during protection window (signals still blocked)
        # v4.1.3: Reduced delays for faster response time
        for delay in [100, 300, 500, 800, 1000]:
            QTimer.singleShot(delay, restore_combobox_if_needed)

        # v4.1.3: Reduced protection window from 5s to 1.5s for faster user interaction
        # Unblock and reconnect AFTER protection window
        QTimer.singleShot(1500, unblock_and_reconnect_combobox)

        logger.info("v4.1.3: 📋 Scheduled 5 delayed checks + signal reconnection at 1.5s")

    def _invalidate_expression_cache(self, source_layer: QgsVectorLayer, task_parameters: Dict[str, Any]) -> None:
        """
        Invalidate expression cache after filtering.

        v2.8.13: CRITICAL - When a layer's subsetString changes, cached expression results become stale.

        Args:
            source_layer: Source layer whose cache to invalidate
            task_parameters: Task parameters containing affected layers list
        """
        dockwidget = self._get_dockwidget() if self._get_dockwidget else None
        if not dockwidget or not hasattr(dockwidget, 'invalidate_expression_cache'):
            return

        # Invalidate cache for all layers that were filtered
        affected_layer_ids = []
        if source_layer:
            affected_layer_ids.append(source_layer.id())

        # Also include all distant layers from task_parameters
        # FIX v2.9.24: distant_layers contains dicts with 'layer_id', not layer objects
        distant_layers = task_parameters.get("task", {}).get("layers", [])
        for dl in distant_layers:
            if isinstance(dl, dict) and 'layer_id' in dl:
                affected_layer_ids.append(dl['layer_id'])

        for layer_id in affected_layer_ids:
            dockwidget.invalidate_expression_cache(layer_id)
            logger.debug(f"v2.8.13: Invalidated expression cache for layer {layer_id}")
