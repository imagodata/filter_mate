"""
Undo/Redo Handler
=================

Extracted from filter_mate_app.py (MIG-024) for God Class reduction.

Handles undo/redo operations for filter states with support for:
- Single layer undo/redo
- Global (multi-layer) undo/redo
- Combobox state protection during async operations

Author: FilterMate Team
Version: 2.8.6
"""

import time
import weakref
from typing import Optional, Dict, Callable, List

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import QCoreApplication, QTimer
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    QTimer = None

try:
    from ..infrastructure.logging import get_logger
    from ..infrastructure.signal_utils import SignalBlocker
except ImportError:
    import logging
    SignalBlocker = None

    def get_logger(name):
        return logging.getLogger(name)

try:
    from ..infrastructure.database.sql_utils import safe_set_subset_string
    from ..infrastructure.utils.validation_utils import is_layer_source_available
except ImportError:
    # Mocks for testing
    def safe_set_subset_string(layer, expr):
        if hasattr(layer, 'setSubsetString'):
            layer.setSubsetString(expr)
        return True

    def is_layer_source_available(layer):
        return layer is not None

logger = get_logger(__name__)

# Key of ``task_parameters["task"]``: what the source and the targets of a run held before it, by layer id.
BEFORE_RUN = "before_run"
# Filters over 1 MB a timer sets after the run, by layer id: written by core/tasks/finished_handler.py
DEFERRED_SUBSETS = "_deferred_subsets"


def _restore_history_subset(layer, expression, errors=None):
    """Replay provider-accepted native syntax exactly, without QGIS parsing."""
    try:
        from ..filtermate_core.domain.source_capability import classify_layer
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import classify_layer
    capability = classify_layer(layer)
    try:
        if capability.requires_server_translation:
            from .qgis.server_filter_translation import restore_server_subset
            return restore_server_subset(layer, expression)
        result = safe_set_subset_string(layer, expression)
        if not result:
            raise ValueError(QCoreApplication.translate('UndoRedoHandler', 'The provider rejected the saved filter.'))
        return True
    except ValueError as exc:
        message = QCoreApplication.translate('UndoRedoHandler', 'Could not restore the filter: {0}').format(str(exc))
        logger.warning('%s', message)
        if errors is not None:
            errors.append(message)
        try:
            from qgis.utils import iface
            if iface is not None:
                iface.messageBar().pushWarning('FilterMate', message)
        except (ImportError, AttributeError):
            pass
        return False


def _history_count(layer) -> int:
    """Feature count recorded in the history; -1 for a web service / network database (2026-10-17).

    The history is written on the main thread before and after each filter:
    QGIS counts a WFS / OGC API Features / MSSQL layer with a server request.
    """
    try:
        from .qgis.source_capability_probe import feature_count_or_none
    except ImportError:
        return layer.featureCount()
    count = feature_count_or_none(layer)
    return -1 if count is None else count


def _entry_in_scope(entry, layer_id: str, layers_to_filter: List[str]) -> bool:
    """True when Undo / Redo from layer ``layer_id`` may take ``entry`` (None: no entry).

    The stack is shared by every layer. With layers to filter, the step restores every
    layer of the entry: each must be the current layer or a layer to filter, else that
    layer would keep its filter and lose its step. Without, the entry must involve the
    current layer.
    """
    if entry is None:
        return False
    if layers_to_filter:
        return set(entry.layer_ids) <= set(layers_to_filter) | {layer_id}
    return layer_id in entry.layer_ids


def _same_subset(first: str, second: str) -> bool:
    """True when two subsets are the same text, spaces aside.

    The history holds what each layer read back after its filter, so a provider that trims or
    re-spaces the text (PostgreSQL trims it) gives it back the same: the runs of spaces are
    left out of the comparison all the same, never quotes or case, which may change the filter.
    """
    return " ".join((first or "").split()) == " ".join((second or "").split())


def _changed_since(layer, left: Optional[str], restored: str) -> bool:
    """True when ``layer`` holds neither what the step left on it nor what restoring would give it.

    Audit of 2026-12-08 (L2): a panel, the agent, a favorite or the user filtered it since the step;
    restoring it would drop their filter without a word. ``left``: what the step left on the layer
    (its expression for Undo, its previous filter for Redo), None when the entry does not know it
    (nothing to compare, the layer is restored as before). A layer with no filter has none to lose:
    Unfilter empties the layers without a step, Undo then gives them their step back, as before.
    """
    if left is None:
        return False
    current = layer.subsetString() or ""
    if not current.strip():
        return False
    return not _same_subset(current, left) and not _same_subset(current, restored)


def _panel_layer_id(dockwidget) -> Optional[str]:
    """Id of the dock's current layer (None: no layer, or a deleted one)."""
    try:
        layer = getattr(dockwidget, 'current_layer', None)
        return layer.id() if layer is not None else None
    except RuntimeError:
        return None


class UndoRedoHandler:
    """
    Handles undo/redo operations for filter states.

    Supports both single-layer and global (multi-layer) undo/redo,
    with protection mechanisms for combobox state during async operations.

    Extracted from FilterMateApp to reduce God Class complexity.
    """

    def __init__(
        self,
        history_manager,
        get_project_layers: Callable[[], Dict],
        get_project: Callable,
        get_iface: Callable,
        refresh_layers_callback: Callable,
        show_warning_callback: Optional[Callable[[str, str], None]] = None
    ):
        """
        Initialize UndoRedoHandler.

        Args:
            history_manager: HistoryManager instance for undo/redo state
            get_project_layers: Callback to get PROJECT_LAYERS dict
            get_project: Callback to get QgsProject instance
            get_iface: Callback to get QGIS iface
            refresh_layers_callback: Callback to refresh layers and canvas
            show_warning_callback: Optional callback to show warning messages
        """
        self._history_manager = history_manager
        self._get_project_layers = get_project_layers
        self._get_project = get_project
        self._get_iface = get_iface
        self._refresh_layers = refresh_layers_callback
        self._show_warning = show_warning_callback or self._default_warning
        # (undo, entry id, ((layer id, subset), ...)): the layers the last Undo / Redo left on that step, as they
        # were then. A second click on the same step, those layers unchanged, goes ahead (_forced).
        self._left_warned = None

    def _default_warning(self, title: str, message: str):
        """Default warning handler using logger."""
        logger.warning(f"{title}: {message}")

    def update_button_states(
        self,
        current_layer: Optional['QgsVectorLayer'],
        layers_to_filter: List[str],
        undo_button,
        redo_button
    ) -> None:
        """
        Update undo/redo button states based on history availability.

        Args:
            current_layer: Currently selected layer
            layers_to_filter: Layer IDs Undo / Redo also restore (the layers to filter
                when their button is on), empty for the current layer only
            undo_button: QPushButton for undo action
            redo_button: QPushButton for redo action
        """
        if not undo_button or not redo_button:
            return

        if not current_layer:
            undo_button.setEnabled(False)
            redo_button.setEnabled(False)
            return

        project_layers = self._get_project_layers()
        if current_layer.id() not in project_layers:
            logger.debug(f"update_button_states: layer {current_layer.name()} not in PROJECT_LAYERS")
            undo_button.setEnabled(False)
            redo_button.setEnabled(False)
            return

        # A click takes the last entry of the shared stack only when it is in the scope of
        # the current layer (handle_undo, handle_redo): the buttons say the same
        can_undo = _entry_in_scope(self._history_manager.peek_undo(), current_layer.id(), layers_to_filter)
        can_redo = _entry_in_scope(self._history_manager.peek_redo(), current_layer.id(), layers_to_filter)

        undo_button.setEnabled(can_undo)
        redo_button.setEnabled(can_redo)

        logger.debug(f"Updated undo/redo buttons - undo: {can_undo}, redo: {can_redo}")

    def handle_undo(
        self,
        source_layer: 'QgsVectorLayer',
        layers_to_filter: List[str],
        use_global: bool,
        dockwidget=None
    ) -> bool:
        """
        Handle undo operation with intelligent layer selection logic.

        v4.1.6: Undo behavior based on checkbox state:
        - If use_global=True AND layers_to_filter not empty: apply undo to selected layers only
        - If use_global=False: apply undo to source layer only (regardless of history)

        Args:
            source_layer: The source layer for the undo operation
            layers_to_filter: List of remote layer IDs from UI checkbox selection
            use_global: Whether pushButton_checkable_filtering_layers_to_filter is checked
            dockwidget: Optional dockwidget for combobox protection

        Returns:
            bool: True if undo was successful, False otherwise
        """
        logger.info("=== handle_undo START ===")
        logger.info(f"  source_layer: {source_layer.name() if source_layer else 'None'}")
        logger.info(f"  layers_to_filter: {layers_to_filter}")
        logger.info(f"  use_global (checkbox): {use_global}")

        if not source_layer:
            logger.warning("No current layer for undo")
            return False

        # Guard: ensure layer is usable
        if not is_layer_source_available(source_layer):
            logger.warning("handle_undo: source layer invalid or source missing")
            self._show_warning(
                "FilterMate",
                QCoreApplication.translate("UndoRedoHandler", "Cannot undo: layer invalid or source not found.")
            )
            return False

        project_layers = self._get_project_layers()

        if source_layer.id() not in project_layers:
            logger.warning(f"handle_undo: layer {source_layer.name()} not in PROJECT_LAYERS")
            return False

        # Peek at history entry

        pending_entry = self._history_manager.peek_undo()

        if not pending_entry:
            logger.info("No undo history available")
            # DEBUG: Show history state
            if hasattr(self._history_manager, '_undo_stack'):
                pass  # block was empty
            if hasattr(self._history_manager, 'total_entries'):
                pass  # block was empty
            return False

        logger.info(f"  pending_entry: {pending_entry.entry_id}")
        logger.info(f"  pending_entry.layer_count: {pending_entry.layer_count}")
        logger.info(f"  pending_entry.layer_ids: {pending_entry.layer_ids}")

        # v4.1.6: Undo behavior based on checkbox state
        if use_global and layers_to_filter:
            # Checkbox checked with layers selected: apply undo to those specific layers
            logger.info(f"v4.1.6: Checkbox checked with {len(layers_to_filter)} layers - using filtered undo")
            result = self._perform_filtered_undo(source_layer, project_layers, layers_to_filter)
        else:
            # Checkbox not checked: always undo source layer only (even if history is multi-layer)
            logger.info("v4.1.6: Checkbox not checked - using source layer undo only")
            result = self._perform_layer_undo(source_layer, project_layers)

        logger.info(f"=== handle_undo END: result={result} ===")

        # Set up combobox protection if dockwidget provided
        if dockwidget and result:
            self._setup_combobox_protection(dockwidget, source_layer, "undo")

        return result

    def handle_redo(
        self,
        source_layer: 'QgsVectorLayer',
        layers_to_filter: List[str],
        use_global: bool,
        dockwidget=None
    ) -> bool:
        """
        Handle redo operation with intelligent layer selection logic.

        The entry must be in the scope of the source layer, as for undo (_entry_in_scope).
        - With layers to filter (use_global and layers_to_filter): an entry of several layers is
          redone for every layer (global redo), as Undo restored them
        - Without: the source layer alone, as Undo restores it (2026-11-14): its part of an entry
          of several layers is redone, the rest stays to redo from the other layers

        Args:
            source_layer: The source layer for the redo operation
            layers_to_filter: List of remote layer IDs (the scope of the entry, not the redo type)
            use_global: Whether checkbox is checked (the scope of the entry, not the redo type)
            dockwidget: Optional dockwidget for combobox protection

        Returns:
            bool: True if redo was successful, False otherwise
        """
        if not source_layer:
            logger.warning("No current layer for redo")
            return False

        # Guard: ensure layer is usable
        if not is_layer_source_available(source_layer):
            logger.warning("handle_redo: source layer invalid or source missing")
            self._show_warning(
                "FilterMate",
                QCoreApplication.translate("UndoRedoHandler", "Cannot redo: layer invalid or source not found.")
            )
            return False

        project_layers = self._get_project_layers()
        if source_layer.id() not in project_layers:
            logger.warning(f"handle_redo: layer {source_layer.name()} not in PROJECT_LAYERS")
            return False

        pending_entry = self._history_manager.peek_redo()
        if not pending_entry:
            logger.info("No redo history available")
            return False
        # The stack is shared by every layer: a redo from this layer never applies the
        # entry of a layer outside its scope (another layer filtered alone)
        if not _entry_in_scope(pending_entry, source_layer.id(), layers_to_filter if use_global else []):
            logger.info(f"Next redo entry is outside the scope of layer {source_layer.name()}, nothing to redo")
            return False

        # 2026-11-14: the scope of Undo. Without layers to filter, Redo filtered again every layer of an entry of
        # several layers, those outside the scope too; it now redoes the part of the source layer alone, the rest
        # of the entry stays to redo from its other layers.
        if pending_entry.layer_count > 1 and use_global and layers_to_filter:
            logger.info(f"History entry is multi-layer ({pending_entry.layer_count} layers) - using global redo")
            result = self._perform_global_redo(source_layer, project_layers)
        else:
            logger.info("Redo of one layer (the entry's own, or the source layer's part of the entry)")
            result = self._perform_layer_redo(source_layer, project_layers)

        # Set up combobox protection if dockwidget provided
        if dockwidget and result:
            self._setup_combobox_protection(dockwidget, source_layer, "redo")

        return result

    def _perform_global_undo(
        self,
        source_layer: 'QgsVectorLayer',
        project_layers: Dict
    ) -> bool:
        """Perform global undo affecting all filtered layers.

        v4.1.4: Fixed - use QgsProject.mapLayer() instead of project_layers["layer"]
        which doesn't exist in the PROJECT_LAYERS structure.
        """
        logger.info("Performing global undo (multi-layer entry)")
        history_entry = self._history_manager.peek_undo()

        if not history_entry:
            logger.info("No global undo history available")
            return False

        # v4.1.3: Debug logging
        logger.info(f"Undo entry: {history_entry.entry_id}")
        logger.info(f"  - layer_ids: {history_entry.layer_ids}")
        logger.info(f"  - previous_filters count: {len(history_entry.previous_filters)}")
        for layer_id, prev_filter in history_entry.previous_filters:
            preview = prev_filter[:40] if prev_filter else '(empty)'
            logger.info(f"  - {layer_id}: '{preview}'")

        return self._replay_entry(source_layer, project_layers, history_entry, undo=True)

    def _perform_filtered_undo(
        self,
        source_layer: 'QgsVectorLayer',
        project_layers: Dict,
        layers_to_filter: List[str]
    ) -> bool:
        """Perform undo only for the specified layers_to_filter list.

        v4.1.5: New method - applies undo only to layers selected in the
        checkableComboBoxLayer_filtering_layers_to_filter widget.

        Args:
            source_layer: The source layer for the undo operation
            project_layers: The PROJECT_LAYERS dictionary
            layers_to_filter: List of layer IDs from the UI checkbox selection

        Returns:
            bool: True if undo was successful, False otherwise
        """
        logger.info(f"Performing filtered undo for {len(layers_to_filter)} selected layers")

        history_entry = self._history_manager.peek_undo()

        if not history_entry:
            logger.info("No filtered undo history available")
            return False

        # v4.1.5: Debug logging
        logger.info(f"Undo entry: {history_entry.entry_id}")
        logger.info(f"  - layer_ids: {history_entry.layer_ids}")

        # The stack is shared by every layer: an entry with a layer outside the selection (another
        # layer filtered alone, the source of a filter that had this one as target) stays whole.
        # Undone without that layer, it would leave it filtered and drop its undo step.
        if not _entry_in_scope(history_entry, source_layer.id(), layers_to_filter):
            logger.info("Last history entry involves layers outside the selection, nothing to undo")
            return False

        # Restore previous filters of every layer of the entry
        return self._replay_entry(source_layer, project_layers, history_entry, undo=True)

    def _perform_global_redo(
        self,
        source_layer: 'QgsVectorLayer',
        project_layers: Dict
    ) -> bool:
        """Perform global redo affecting all filtered layers.

        v4.1.4: Fixed - use QgsProject.mapLayer() instead of project_layers["layer"]
        """
        logger.info("Performing global redo")
        history_entry = self._history_manager.peek_redo()

        if not history_entry:
            logger.info("No global redo history available")
            return False

        # Apply the filter expression to all affected layers
        return self._replay_entry(source_layer, project_layers, history_entry, undo=False)

    def _replay_entry(
        self,
        source_layer: 'QgsVectorLayer',
        project_layers: Dict,
        history_entry,
        undo: bool
    ) -> bool:
        """Undo (``undo``) or redo every layer of ``history_entry``, the last entry to undo / the next to redo.

        Audit of 2026-12-08 (L2, H17): a layer changed since the step (_changed_since) is left as it is, a
        layer whose provider refuses the filter keeps the one it has: both keep their step, only the part of
        the layers restored moves in the history (HistoryService.undo_layers / redo_layers), and the user is
        told which layers were left. The entry used to move whole: those layers lost their step, the first
        ones their newer filter too. A layer no longer in the project moves with the step, as it did.
        A second click on the same step goes ahead (_forced): the layers left, unchanged since the warning,
        are restored anyway, or give their step up when their filter is refused again. Without it a layer
        left for good (a view dropped, a condition never taken back) held every older step of the stack.

        Returns:
            bool: True when no layer of the step was left
        """
        # v4.1.4: Use QgsProject.mapLayer() to get the layer object: project_layers does NOT
        # contain a "layer" key, only "infos", "exploring", "filtering"
        project = QgsProject.instance()
        if undo:
            # (layer, what to restore, what the step left on it)
            steps = [(layer_id, previous_filter, history_entry.expression_for(layer_id))
                     for layer_id, previous_filter in history_entry.previous_filters]
        else:
            # The expression this entry applied to the layer: history_entry.expression for the entry's
            # source (layer_ids[0]), whatever the current layer is, and the metadata for its targets
            steps = [(layer_id, history_entry.expression_for(layer_id) or '', history_entry.get_previous_filter(layer_id))
                     for layer_id in history_entry.layer_ids]

        forced, left_now = self._forced(undo, history_entry), {}
        restored_layers, moved, changed, failed, skipped = [], [], [], [], []
        for layer_id, expression, left in steps:
            layer = project.mapLayer(layer_id)
            if not layer:
                logger.warning(f"Layer {layer_id} not found in QgsProject")
                moved.append(layer_id)
                continue
            outcome = self._restore_one(forced, layer, expression, left, left_now)
            if outcome != "restored":
                {"changed": changed, "failed": failed, "skipped": skipped}[outcome].append(layer.name())
                if outcome == "skipped":
                    moved.append(layer_id)
                continue

            # Update project_layers tracking if layer_id exists there
            if layer_id in project_layers:
                project_layers[layer_id]["infos"]["is_already_subset"] = bool(expression)

            restored_layers.append(layer)
            moved.append(layer_id)
            expr_preview = expression[:60] if expression else 'no filter'
            logger.info(f"{'Restored' if undo else 'Redone'} layer {layer.name()}: {expr_preview}")

        # Refresh all affected layers
        self._refresh_affected_layers(source_layer, restored_layers)

        if moved:
            if undo:
                self._history_manager.undo_layers(moved)
            else:
                self._history_manager.redo_layers(moved)
        self._remember_left(undo, history_entry, left_now, [layer_id for layer_id, _expression, _left in steps])
        self._tell_left(changed, failed, undo, skipped)
        logger.info(f"{'Undo' if undo else 'Redo'} of {history_entry.entry_id} - restored {len(restored_layers)} layers, "
                    f"left {len(changed) + len(failed)}, given up {len(skipped)}")
        return not changed and not failed

    def _forced(self, undo: bool, entry) -> Dict[str, tuple]:
        """The layers the last clicks left on this very step: layer id -> (the subset it held then, "changed" or
        "failed"). Empty when the warning was about another step, or the other direction."""
        warned = self._left_warned
        if not warned or warned[0] != undo or warned[1] != entry.entry_id:
            return {}
        return dict(warned[2])

    def _remember_left(self, undo: bool, entry, left: Dict[str, tuple], tried: List[str]) -> None:
        """Keep the warnings of this step for the layers this click did not try (another layer of the step undone
        meanwhile keeps the promise of the second click), with those of this click."""
        kept = {layer_id: warned for layer_id, warned in self._forced(undo, entry).items() if layer_id not in tried}
        kept.update(left)
        self._left_warned = (undo, entry.entry_id, tuple(sorted(kept.items()))) if kept else None

    @staticmethod
    def _restore_one(forced: Dict[str, tuple], layer, expression: str, left: Optional[str], left_now: Dict[str, tuple]) -> str:
        """Restore ``layer`` to ``expression`` unless it changed since the step: "restored", "changed", "failed" (both
        left, recorded in ``left_now``), or "skipped" (its filter refused after a warning that said so: its step is
        given up). A layer warned about and unchanged since goes ahead: restored though changed, or skipped when its
        filter was already refused."""
        current = layer.subsetString() or ""
        warned = forced.get(layer.id())
        unchanged = warned is not None and warned[0] == current
        if not unchanged and _changed_since(layer, left, expression):
            logger.info(f"Layer {layer.name()} changed since this step: left as is, its step kept")
            left_now[layer.id()] = (current, "changed")
            return "changed"
        if _restore_history_subset(layer, expression):
            return "restored"
        if unchanged and warned[1] == "failed":
            logger.info(f"Layer {layer.name()} refused its filter again: its step is given up")
            return "skipped"
        left_now[layer.id()] = (current, "failed")
        return "failed"

    def _tell_left(self, changed: List[str], failed: List[str], undo: bool, skipped: List[str] = ()) -> None:
        """Name the layers an Undo / Redo left as they are (their step stays, a second click goes ahead), and those
        whose step a second click gave up."""
        parts = []
        if changed:
            parts.append(QCoreApplication.translate("UndoRedoHandler", "Changed since this step, left as is: {0}.").format(", ".join(changed)))
        if failed:
            parts.append(QCoreApplication.translate("UndoRedoHandler", "Filter not restored: {0}.").format(", ".join(failed)))
        if changed or failed:
            if undo:
                parts.append(QCoreApplication.translate("UndoRedoHandler", "Their step stays to undo."))
            else:
                parts.append(QCoreApplication.translate("UndoRedoHandler", "Their step stays to redo."))
        if changed:
            if undo:
                parts.append(QCoreApplication.translate("UndoRedoHandler", "Undo again to restore them anyway."))
            else:
                parts.append(QCoreApplication.translate("UndoRedoHandler", "Redo again to restore them anyway."))
        if failed:
            if undo:
                parts.append(QCoreApplication.translate("UndoRedoHandler", "Undo again to skip them if their filter is refused again."))
            else:
                parts.append(QCoreApplication.translate("UndoRedoHandler", "Redo again to skip them if their filter is refused again."))
        if skipped:
            parts.append(QCoreApplication.translate("UndoRedoHandler", "Filter still refused, step given up: {0}.").format(", ".join(skipped)))
        if parts:
            self._show_warning("FilterMate", " ".join(parts))

    def _perform_layer_undo(
        self,
        source_layer: 'QgsVectorLayer',
        project_layers: Dict
    ) -> bool:
        """Perform undo for source layer only.

        v4.1.3: Simplified - caller has already verified entry exists via peek.
        2026-11-14: the part of the other layers of the entry stays to undo (HistoryService.undo_layer).
        """
        logger.info("Performing source layer undo only")

        # Pop the entry (caller already verified it exists)
        previous_state = self._history_manager.peek_undo()
        if not previous_state:
            return False
        # The stack is shared by every layer: the last entry may be another layer's,
        # whose undo would clear this layer's filter and leave its own layers as they are
        if source_layer.id() not in previous_state.layer_ids:
            logger.info(f"Last history entry does not involve layer {source_layer.name()}, nothing to undo")
            return False

        # Find the previous filter for this specific layer
        previous_expression = ""
        for layer_id, expr in previous_state.previous_filters:
            if layer_id == source_layer.id():
                previous_expression = expr
                break

        left_now = {}
        outcome = self._restore_one(self._forced(True, previous_state), source_layer, previous_expression,
                                    previous_state.expression_for(source_layer.id()), left_now)
        self._remember_left(True, previous_state, left_now, [source_layer.id()])
        if outcome in ("changed", "failed"):
            self._tell_left([source_layer.name()] if outcome == "changed" else [],
                            [source_layer.name()] if outcome == "failed" else [], True)
            return False
        # Popping the whole entry left the other layers filtered, without their step
        self._history_manager.undo_layer(source_layer.id())
        if outcome == "skipped":
            self._tell_left([], [], True, [source_layer.name()])
            return True

        project_layers[source_layer.id()]["infos"]["is_already_subset"] = bool(previous_expression)
        logger.info(f"Undo source layer to: {previous_state.description}")

        # Refresh
        try:
            from ..filtermate_core.domain.source_capability import classify_layer
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify_layer
        if classify_layer(source_layer).requires_server_translation:
            self._refresh_affected_layers(source_layer, [])
        else:
            self._refresh_layers(source_layer)
        return True

    def _perform_layer_redo(
        self,
        source_layer: 'QgsVectorLayer',
        project_layers: Dict
    ) -> bool:
        """Perform redo of one layer: a single-layer entry on its own layer, or the source layer's part of an entry.

        v4.1.3: Simplified - caller has already verified entry exists via peek.
        The stack is shared by every layer: the entry holds the current layer
        (source_layer), or it is the entry of one of its layers to filter
        (handle_redo checked its scope), and the current layer must not get
        another layer's expression. 2026-11-14: of an entry of several layers,
        the source layer's part alone (HistoryService.redo_layer).
        """
        logger.info("Performing single layer redo")

        # Pop the entry (caller already verified it exists)
        next_state = self._history_manager.peek_redo()
        if not next_state:
            return False

        # For redo, we apply the expression that was recorded (the NEW expression) for that layer
        layer_id = source_layer.id() if source_layer.id() in next_state.layer_ids else next_state.layer_ids[0]
        layer = source_layer if layer_id == source_layer.id() else QgsProject.instance().mapLayer(layer_id)
        if not layer:
            logger.warning(f"Layer {layer_id} not found in QgsProject for redo")
            return False
        expression = next_state.expression_for(layer_id) or ''

        left_now = {}
        outcome = self._restore_one(self._forced(False, next_state), layer, expression,
                                    next_state.get_previous_filter(layer_id), left_now)
        self._remember_left(False, next_state, left_now, [layer_id])
        if outcome in ("changed", "failed"):
            self._tell_left([layer.name()] if outcome == "changed" else [],
                            [layer.name()] if outcome == "failed" else [], False)
            return False
        self._history_manager.redo_layer(layer_id)
        if outcome == "skipped":
            self._tell_left([], [], False, [layer.name()])
            return True
        if layer_id in project_layers:
            project_layers[layer_id]["infos"]["is_already_subset"] = bool(expression)
        logger.info(f"Redo layer {layer.name()} to: {next_state.description}")

        # Refresh
        try:
            from ..filtermate_core.domain.source_capability import classify_layer
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify_layer
        if classify_layer(layer).requires_server_translation:
            self._refresh_affected_layers(layer, [])
        else:
            self._refresh_layers(layer)
        return True

    def _restore_remote_layers(
        self,
        global_state,
        project_layers: Dict
    ) -> List:
        """Restore remote layers from global state."""
        restored_layers = []
        project = self._get_project()

        for remote_id, (expression, _) in global_state.remote_layers.items():
            if remote_id not in project_layers:
                logger.warning(f"Remote layer {remote_id} no longer exists, skipping")
                continue

            remote_layer = project.mapLayer(remote_id)
            if not remote_layer:
                logger.warning(f"Remote layer {remote_id} not found in project")
                continue

            if not is_layer_source_available(remote_layer):
                logger.warning(f"Skipping remote layer '{remote_layer.name()}' (invalid or missing source)")
                continue

            if not _restore_history_subset(remote_layer, expression):
                continue
            project_layers[remote_id]["infos"]["is_already_subset"] = bool(expression)
            expr_preview = expression[:60] if expression else 'no filter'
            logger.info(f"Restored remote layer {remote_layer.name()}: {expr_preview}")
            restored_layers.append(remote_layer)

        return restored_layers

    def _refresh_affected_layers(
        self,
        source_layer: 'QgsVectorLayer',
        remote_layers: List
    ) -> None:
        """Refresh all affected layers and canvas."""
        try:
            from ..filtermate_core.domain.source_capability import classify_layer
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify_layer
        if not classify_layer(source_layer).requires_server_translation:
            source_layer.updateExtents()
        source_layer.triggerRepaint()

        for remote_layer in remote_layers:
            if not classify_layer(remote_layer).requires_server_translation:
                remote_layer.updateExtents()
            remote_layer.triggerRepaint()

        iface = self._get_iface()
        if iface and hasattr(iface, 'mapCanvas'):
            iface.mapCanvas().refreshAllLayers()
            iface.mapCanvas().refresh()

    def _setup_combobox_protection(
        self,
        dockwidget,
        source_layer: 'QgsVectorLayer',
        operation: str
    ) -> None:
        """
        Set up combobox protection to prevent async signal interference.

        Args:
            dockwidget: The dockwidget containing the combobox
            source_layer: The layer that should remain selected
            operation: 'undo' or 'redo' for logging
        """
        if not QGIS_AVAILABLE or not QTimer:
            return

        dockwidget._filter_completed_time = time.time()

        if not source_layer:
            return

        dockwidget._saved_layer_id_before_filter = source_layer.id()
        saved_layer_id = source_layer.id()
        # A layer the user picks after this point is theirs: the checks only undo async changes.
        # ``_user_layer_pick`` = (perf_counter, layer id), recorded when a user input really changed the
        # combo's layer (ConfigurationManager._stamp_user_layer_picks).
        protection_started = time.perf_counter()

        # Create weak reference to dockwidget
        weak_dockwidget = weakref.ref(dockwidget)

        def restore_combobox_if_needed():
            """Check and restore combobox to saved layer if it was changed."""
            try:
                dw = weak_dockwidget()
                if not dw:
                    return
                # A user input not looked at yet goes first: this check and the input can fall due in one pass
                # of the event loop, the check used to put the source layer back over the pick.
                record_pending_pick = getattr(dw, '_record_pending_layer_pick', None)
                if callable(record_pending_pick):
                    record_pending_pick()
                if (getattr(dw, '_user_layer_pick', None) or (0.0, None))[0] >= protection_started:
                    return

                saved_layer = QgsProject.instance().mapLayer(saved_layer_id)
                if not saved_layer or not saved_layer.isValid():
                    return

                current_combo = dw.comboBox_filtering_current_layer.currentLayer()
                if not current_combo or current_combo.id() != saved_layer.id():
                    current_name = current_combo.name() if current_combo else "(None)"
                    logger.debug(f"DELAYED CHECK - Restoring from '{current_name}' to '{saved_layer.name()}'")
                    if _panel_layer_id(dw) not in (None, saved_layer_id):
                        # The panel moved too (an async layer change can show a raster page): back through the
                        # layer change, so that the coverage panel follows.
                        dw.current_layer_changed(saved_layer, manual_change=True)
                    with SignalBlocker(dw.comboBox_filtering_current_layer):
                        dw.comboBox_filtering_current_layer.setLayer(saved_layer)
                    dw.current_layer = saved_layer
            except Exception as e:
                logger.debug(f"Error in delayed {operation} combobox check: {e}")

        # Schedule multiple checks to catch async signal-triggered changes
        for delay in [200, 600, 1000, 1500, 2000]:
            QTimer.singleShot(delay, restore_combobox_if_needed)

        logger.info(f"handle_{operation} - Scheduled 5 delayed combobox verification checks")
        logger.info(f"handle_{operation} - 2000ms protection window enabled")

    def clear_filter_history(
        self,
        source_layer: 'QgsVectorLayer',
        remote_layer_ids: Optional[List[str]] = None
    ) -> None:
        """
        Clear filter history for source and associated layers.

        Args:
            source_layer: Source layer whose history to clear
            remote_layer_ids: Optional list of remote layer IDs
        """
        self._left_warned = None
        # Clear all history (HistoryService has a single global history)
        cleared_count = self._history_manager.clear()
        logger.info(f"Cleared {cleared_count} filter history entries")

    def push_filter_to_history(
        self,
        source_layer: 'QgsVectorLayer',
        task_parameters: Dict,
        feature_count: int,
        provider_type: str,
        layer_count: int
    ) -> None:
        """
        Push filter state to history for source and associated layers.

        Extracted from FilterMateApp._push_filter_to_history().

        Note: This method creates a SINGLE history entry for the operation.
        - For source-only filtering: creates a per-layer entry via LayerHistory
        - For multi-layer filtering: creates a global entry via push_global_state

        CRITICAL: Previous expressions must be captured from the LAST history entry
        (what was applied BEFORE this filter), not from the current layer state
        (which already has the NEW filter applied).

        This ensures undo/redo works correctly without duplicate entries.

        v4.1.3: Added detailed logging for debugging.

        Args:
            source_layer: Source layer being filtered
            task_parameters: Task parameters containing layers info
            feature_count: Number of features in filtered result
            provider_type: Backend provider type
            layer_count: Number of layers affected
        """
        self._left_warned = None  # a new step: a second click no longer answers the warning of the old one
        # Review of 2026-12-08: a filter over 1 MB is set by a timer after the run (task_completion_handler), the
        # layer still holds the one it replaces: the step held that one, and Undo found the layer changed since.
        deferred = (task_parameters.get(DEFERRED_SUBSETS) if isinstance(task_parameters, dict) else None) or {}
        filter_expression = deferred.get(source_layer.id(), source_layer.subsetString())
        # What each layer held before this run, read by initialize_filter_history and carried by the parameters of
        # the run itself: kept on the handler, the reading of a run refused after it was read (a server filter still
        # pending) was taken by the run that ended next.
        task = task_parameters.get("task") if isinstance(task_parameters, dict) else None
        before_run = (task.pop(BEFORE_RUN, None) if isinstance(task, dict) else None) or {}

        logger.info(f"push_filter_to_history: source={source_layer.name()}, expr='{filter_expression[:40] if filter_expression else '(none)'}...', layer_count={layer_count}")

        if len(filter_expression) > 60:
            description = f"Filter: {filter_expression[:60]}..."
        else:
            description = f"Filter: {filter_expression}"

        # Collect remote layers state FIRST to determine if we have multi-layer filtering
        remote_layers_info = self._collect_remote_layers_history(task_parameters, provider_type)

        logger.info(f"push_filter_to_history: remote_layers_info has {len(remote_layers_info)} entries")

        if remote_layers_info:
            # Multi-layer filtering: use push_global_state which creates a single entry
            # that captures ALL layer states for proper undo/redo

            # CRITICAL: Collect PREVIOUS expressions from last history entries
            # These are what we need to restore on undo
            previous_expressions = self._collect_previous_expressions(
                source_layer.id(), list(remote_layers_info.keys())
            )
            # 2026-11-14: what a layer held before the run is what Undo must give back. The last entry of
            # the history said otherwise for a layer changed outside the dock since (a turn of the agent,
            # a raster source, the query builder of QGIS): Undo then went past that change. Here the
            # "Pre-filter state" entry of this run already holds the same reading: kept as a guard.
            previous_expressions.update(
                {layer_id: subset for layer_id, subset in before_run.items() if layer_id in previous_expressions})

            logger.info(f"push_filter_to_history: Creating GLOBAL entry with {len(remote_layers_info) + 1} layers")
            for lid, prev_expr in previous_expressions.items():
                prev_str = prev_expr[:30] if prev_expr else "(empty)"
                logger.info(f"  - previous[{lid[:20]}...]: '{prev_str}...'")

            self._history_manager.push_global_state(
                source_layer_id=source_layer.id(),
                source_expression=filter_expression,
                source_feature_count=feature_count,
                remote_layers=remote_layers_info,
                previous_expressions=previous_expressions,  # Pass previous state!
                description=f"Global filter: {len(remote_layers_info) + 1} layers",
                metadata={"backend": provider_type, "operation": "filter"}
            )
            logger.info(f"Pushed global filter state ({len(remote_layers_info) + 1} layers)")
        else:
            # Source-only filtering: use LayerHistory.push_state for per-layer entry
            logger.info("push_filter_to_history: Creating SINGLE-LAYER entry")
            history = self._history_manager.get_or_create_history(source_layer.id())
            history.push_state(
                expression=filter_expression,
                feature_count=feature_count,
                description=description,
                metadata={"backend": provider_type, "operation": "filter", "layer_count": layer_count},
                previous_expression=before_run.get(source_layer.id())
            )

            history_pos = history._current_index + 1 if hasattr(history, '_current_index') else '?'
            history_len = len(history._states) if hasattr(history, '_states') else '?'
            logger.info(f"Pushed filter state to history for source layer (position {history_pos}/{history_len})")

    def _collect_previous_expressions(self, source_layer_id: str, remote_layer_ids: List[str]) -> Dict[str, str]:
        """
        Collect previous filter expressions for all affected layers.

        v4.1.3: Fixed to correctly retrieve per-layer expressions.

        For the FIRST filter (no history yet), we need to get current layer expressions.
        For subsequent filters, we look at the last entry's NEW expressions (what was applied).

        This is called BEFORE pushing a new history entry, so the last entry contains
        what is currently applied to the layers.

        Args:
            source_layer_id: Source layer ID
            remote_layer_ids: List of remote layer IDs

        Returns:
            Dict mapping layer_id to previous_expression
        """
        previous_expressions = {}
        project = self._get_project()

        # The source and each remote layer alike: the new source may have been a target
        # of the last entry, a remote layer its source
        for layer_id in [source_layer_id] + list(remote_layer_ids):
            layer_history = self._history_manager.get_history_for_layer(layer_id)
            # What the last entry applied to this layer is what's currently applied to it
            expression = layer_history[-1].expression_for(layer_id) if layer_history else None
            if expression is None:
                # No history - get current state from layer
                layer = project.mapLayer(layer_id) if project else None
                expression = layer.subsetString() if layer else ""
            previous_expressions[layer_id] = expression

        logger.debug(f"Collected previous expressions for {len(previous_expressions)} layers")
        return previous_expressions

    def _collect_remote_layers_history(
        self,
        task_parameters: Dict,
        provider_type: str
    ) -> Dict[str, tuple]:
        """
        Collect current filter expressions for remote layers.

        NOTE: This method no longer calls push_state() for each layer.
        The history entry is created once by push_global_state() to avoid
        duplicate entries that break undo/redo.

        v4.1.3: Added debug logging to trace remote layer collection.

        Args:
            task_parameters: Task parameters containing layers info
            provider_type: Default provider type

        Returns:
            Dict mapping layer_id to (filter_expression, feature_count) tuple
        """
        remote_layers_info = {}
        project = self._get_project()
        project_layers = self._get_project_layers()
        deferred = task_parameters.get(DEFERRED_SUBSETS) or {}

        # v4.1.3: Debug logging
        task_layers = task_parameters.get("task", {}).get("layers", [])
        logger.info(f"_collect_remote_layers_history: Found {len(task_layers)} layers in task_parameters")

        for layer_props in task_layers:
            layer_id = layer_props.get("layer_id")
            layer_name = layer_props.get("layer_name")

            logger.debug(f"  Processing layer: {layer_name} ({layer_id})")

            if not layer_id:
                logger.debug("  - Skipped: no layer_id")
                continue
            if layer_id not in project_layers:
                logger.debug("  - Skipped: not in project_layers")
                continue

            # Find the layer in the project
            assoc_layer = project.mapLayer(layer_id)
            if not assoc_layer:
                logger.debug("  - Skipped: mapLayer returned None")
                continue

            # Get current filter expression and feature count (NO push_state here!); the one a timer sets after the
            # run for a filter over 1 MB (push_filter_to_history)
            assoc_filter = deferred.get(layer_id, assoc_layer.subsetString())
            assoc_count = _history_count(assoc_layer)

            logger.info(f"  + Added remote layer {layer_name}: filter='{assoc_filter[:40] if assoc_filter else '(none)'}...'")

            # Add to remote layers info for global history
            remote_layers_info[layer_id] = (assoc_filter, assoc_count)

        logger.info(f"_collect_remote_layers_history: Collected {len(remote_layers_info)} remote layers")
        return remote_layers_info

    def initialize_filter_history(
        self,
        current_layer: 'QgsVectorLayer',
        layers_to_filter: List[Dict],
        task_parameters: Dict
    ) -> None:
        """
        Initialize filter history for source and associated layers.

        Captures the CURRENT state of all layers BEFORE filtering is applied.
        This ensures that undo will properly restore all layers to their pre-filter state.

        Extracted from FilterMateApp._initialize_filter_history() in Sprint 16.

        Args:
            current_layer: Source layer
            layers_to_filter: List of layers to be filtered
            task_parameters: Task parameters with layer info
        """
        self._left_warned = None  # a new run: a second click no longer answers the warning given before it
        project_layers = self._get_project_layers()
        project = self._get_project()
        before_run = {current_layer.id(): current_layer.subsetString() or ""}
        if isinstance(task_parameters.get("task"), dict):
            task_parameters["task"][BEFORE_RUN] = before_run

        # Initialize per-layer history for source layer if needed
        history = self._history_manager.get_or_create_history(current_layer.id())
        if len(history._states) == 0:
            current_filter = current_layer.subsetString()
            current_count = _history_count(current_layer)
            history.push_state(
                expression=current_filter,
                feature_count=current_count,
                description="Initial state (before first filter)",
                metadata={
                    "operation": "initial",
                    "backend": task_parameters["infos"].get("layer_provider_type", "unknown")
                },
                # A state, not a filter: undoing it leaves the layer as it is. Its previous filter was "",
                # so a second Undo removed a filter the dock had never set.
                previous_expression=current_filter
            )
            logger.info(f"FilterMate: Initialized history with current state for source layer {current_layer.id()}")

        # Initialize per-layer history for associated layers
        remote_layers_info = {}
        for layer_info in layers_to_filter:
            layer_id = layer_info.get("layer_id")
            if layer_id and layer_id in project_layers:
                assoc_layers = [layer_item for layer_item in project.mapLayers().values() if layer_item.id() == layer_id]
                if len(assoc_layers) == 1 and hasattr(assoc_layers[0], 'featureCount'):
                    assoc_layer = assoc_layers[0]
                    assoc_history = self._history_manager.get_or_create_history(assoc_layer.id())
                    if len(assoc_history._states) == 0:
                        assoc_filter = assoc_layer.subsetString()
                        assoc_count = _history_count(assoc_layer)
                        assoc_history.push_state(
                            expression=assoc_filter,
                            feature_count=assoc_count,
                            description="Initial state (before first filter)",
                            metadata={
                                "operation": "initial",
                                "backend": layer_info.get("layer_provider_type", "unknown")
                            },
                            previous_expression=assoc_filter  # a state, not a filter: see the source above
                        )
                        logger.info(f"FilterMate: Initialized history for associated layer {assoc_layer.name()}")

                    # Collect CURRENT state for all remote layers (for global state)
                    remote_layers_info[assoc_layer.id()] = (assoc_layer.subsetString(), _history_count(assoc_layer))
                    before_run[assoc_layer.id()] = assoc_layer.subsetString() or ""

        # ALWAYS push global state BEFORE filtering if we have remote layers
        if remote_layers_info:
            current_filter = current_layer.subsetString()
            current_count = _history_count(current_layer)
            self._history_manager.push_global_state(
                source_layer_id=current_layer.id(),
                source_expression=current_filter,
                source_feature_count=current_count,
                remote_layers=remote_layers_info,
                # A state, not a filter: undoing it leaves every layer as it is. Taken from the history, its
                # previous filters undid, at the second Undo, what was changed outside the dock.
                previous_expressions=dict(before_run),
                description=f"Pre-filter state ({len(remote_layers_info) + 1} layers)",
                metadata={
                    "operation": "pre_filter",
                    "backend": task_parameters["infos"].get("layer_provider_type", "unknown")
                }
            )
            logger.info(f"FilterMate: Captured pre-filter global state ({len(remote_layers_info) + 1} layers)")
