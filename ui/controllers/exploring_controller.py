"""
FilterMate Exploring Controller.

Controller for the Exploring tab, managing layer selection, field selection,
feature listing, and spatial navigation (flash, zoom, identify).
"""
from typing import Optional, List, Dict, Any, Tuple
import logging

try:
    from qgis.core import (
        QgsCoordinateTransform,
        QgsVectorLayer,
        QgsProject,
        QgsFeature,
        QgsFeatureRequest,
        QgsGeometry,
        QgsRectangle,
        QgsExpression
    )
    from qgis.PyQt.QtCore import pyqtSignal, QObject, QTimer
    from qgis.PyQt.QtGui import QColor
    from qgis.utils import iface
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    pyqtSignal = None
    QObject = object
    QColor = None

from .base_controller import BaseController
from ..widgets.custom_widgets import apply_feature_picker_fetch_limit, clear_feature_picker_feature
from ...infrastructure.signal_utils import SignalBlocker
from .mixins.layer_selection_mixin import LayerSelectionMixin
from .selection_modes import group_for_count, select_quietly

try:
    from ...infrastructure.feedback import show_warning
except ImportError:
    def show_warning(message, title="FilterMate"):
        """Fallback show_warning (infrastructure.feedback signature)."""

logger = logging.getLogger(__name__)


def _with_layer_context(request, layer):
    """The request with the global, project and layer variables of ``layer``.

    2026-11-12: a request filtered by an expression has no context of its own:
    a custom selection "id" > @seuil read every variable as NULL and selected
    nothing, while the filter task (which evaluates in that context) filtered.
    The context is the filter task's (adapters.backends.source_refusal.with_layer_context).
    """
    try:
        from ...adapters.backends.source_refusal import with_layer_context
        with_layer_context(request, layer)
    except Exception:  # nosec B110 - no context: the request evaluates without variables, as before
        pass
    return request


# _remote_zoom_request: nothing narrows the zoom, use the provider extent.
WHOLE_LAYER = object()
MOST_LINKS_KNOWN = 4  # answers of a long file kept for the link of the two lists: it is made again at each gesture


class ExploringController(BaseController, LayerSelectionMixin):
    """
    Controller for the Exploring tab.

    Manages:
    - Layer selection and field selection
    - Feature list population with caching
    - Spatial navigation (flash, zoom, identify)
    - Multiple feature selection

    The exploring tab allows users to browse layer data and
    navigate to specific features on the map.
    """

    def __init__(
        self,
        dockwidget,
        filter_service=None,
        signal_manager=None,
        features_cache=None
    ):
        """
        Initialize the ExploringController.

        Args:
            dockwidget: Parent dockwidget for UI access
            filter_service: Filter service for business logic
            signal_manager: Centralized signal manager
            features_cache: Optional pre-configured features cache
        """
        super().__init__(dockwidget, filter_service, signal_manager)

        # State
        self._current_layer: Optional[QgsVectorLayer] = None
        self._current_field: Optional[str] = None
        self._selected_features: List[str] = []
        self._current_groupbox_mode: str = "single_selection"  # v3.1 STORY-2.3

        # Cache for feature values - use dockwidget's cache to avoid desync
        # FIX 2026-01-15: Unified cache - always use dw._exploring_cache
        # The controller does NOT maintain its own cache to prevent regression bugs
        self._features_cache = features_cache  # Optional override for testing only

        self._link_reads: Any = None  # what reads a long file for the link of the two lists (``_link_read``)
        self._link_known: Dict[tuple, Any] = {}  # {what was asked: the answer}, the last ones

    # === BaseController Implementation ===

    def setup(self) -> None:
        """Initialize the controller.

        The dock owns the EXPLORING widgets and their signals; the controller
        follows its current layer (ControllerIntegration._on_current_layer_changed
        calls set_layer). Wiring a layer combo here would run the dock's layer
        change twice, and its vector-only filter would hide raster / point
        cloud layers (FilterMate 5).
        """
        logger.debug("ExploringController setup complete (widgets and signals owned by the dock)")

    @staticmethod
    def _keep_line_empty(picker) -> None:
        """The line of the list of one feature empty while none is chosen, « Type a name » in grey, where QGIS
        wrote « NULL » (audit of 23/12/2026, A9; ui/widgets/null_line.py). Whatever goes wrong, the list works."""
        try:
            from qgis.PyQt.QtCore import QCoreApplication
            from ..widgets.null_line import keep_empty
            said = QCoreApplication.translate("AgentWidgets", "Type a name")
            keep_empty(picker, said if isinstance(said, str) else "")
        except Exception:  # noqa: BLE001 - a line that reads « NULL » is no reason for the list to fail
            logger.debug("The empty line of the list of one feature was not set", exc_info=True)

    def teardown(self) -> None:
        """Clean up exploring controller."""
        logger.debug("Tearing down ExploringController")
        self._cancel_remote_reads()
        self._disconnect_all_signals()
        if self._features_cache:
            # ExploringFeaturesCache has invalidate_all(), no clear(): the AttributeError
            # stopped the teardown here (2026-10-17, "Controller 'exploring' teardown failed")
            clear = getattr(self._features_cache, 'invalidate_all', None) or getattr(self._features_cache, 'clear')
            clear()
        self._current_layer = None
        self._current_field = None
        self._selected_features.clear()
        logger.debug("ExploringController teardown complete")

    def on_tab_activated(self) -> None:
        """Called when exploring tab becomes active."""
        super().on_tab_activated()
        self._refresh_layer_combo()

    def on_tab_deactivated(self) -> None:
        """Called when switching away from exploring tab."""
        super().on_tab_deactivated()

    # === LayerSelectionMixin Implementation ===

    def get_current_layer(self) -> Optional[QgsVectorLayer]:
        """Get currently selected layer."""
        return self._current_layer

    # === Layer Selection ===

    def _get_layer_combo(self):
        """Get the layer combo box widget from dockwidget."""
        # Try different attribute names that might exist in dockwidget
        for attr in [
            'mMapLayerComboBox_for_exploring',
            'exploring_layer_combo',
            'layerComboBox'
        ]:
            if hasattr(self.dockwidget, attr):
                return getattr(self.dockwidget, attr)
        return None

    def _refresh_layer_combo(self) -> None:
        """Refresh the layer combo box."""
        combo = self._get_layer_combo()
        if combo and hasattr(combo, 'setCurrentLayer'):
            # Refresh by triggering a change event
            current = combo.currentLayer()
            if current != self._current_layer:
                self._on_layer_changed(current)

    def set_layer(self, layer: Optional[QgsVectorLayer]) -> None:
        """
        Set the current layer programmatically.

        Args:
            layer: Layer to set as current

        FIX 2026-01-15 v7: Invalidate previous layer cache when switching layers.
        This prevents stale data from being used when switching back to a layer.
        """
        if not self.is_layer_valid(layer):
            layer = None

        # FIX 2026-01-15 v7: Invalidate cache for OLD layer when switching
        # This ensures fresh data is loaded when returning to this layer
        old_layer = self._current_layer
        # 2026-09-14: after a project switch the previous layer's C++ object is
        # gone; comparing it raised "wrapped C/C++ object of type QgsVectorLayer
        # has been deleted" up to the QGIS error dialog. Nothing to invalidate
        # then: the cache entry of a deleted layer can never be reached again.
        if old_layer is not None and not self.is_layer_valid(old_layer):
            old_layer = None
        if old_layer and old_layer != layer:
            dw = getattr(self, '_dockwidget', None) or getattr(self, 'dockwidget', None)
            if dw and hasattr(dw, '_exploring_cache'):
                try:
                    dw._exploring_cache.invalidate_layer(old_layer.id())
                    logger.debug(f"set_layer: Invalidated cache for old layer {old_layer.name()}")
                except Exception as e:
                    logger.debug(f"set_layer: Could not invalidate old layer cache: {e}")

        if self._current_layer is not layer:
            self._cancel_remote_reads()
        self._current_layer = layer
        self._current_field = None

        if layer:
            self._populate_field_combo(layer)
        else:
            self._clear_field_combo()
            self._clear_features_list()

    def _on_layer_changed(self, layer: Optional[QgsVectorLayer]) -> None:
        """
        Handle layer selection change.

        Args:
            layer: Newly selected layer
        """
        logger.debug(f"Layer changed: {layer.name() if layer else 'None'}")
        self.set_layer(layer)

    # === Field Selection ===

    def _setup_field_combo(self) -> None:
        """Configure the field selection combo box."""
        combo = self._get_field_combo()
        if combo is None:
            logger.warning("Field combo box not found in dockwidget")
            return

    def _get_field_combo(self):
        """Get the field combo box widget from dockwidget."""
        for attr in [
            'mFieldComboBox_for_exploring',
            'exploring_field_combo',
            'fieldComboBox'
        ]:
            if hasattr(self.dockwidget, attr):
                return getattr(self.dockwidget, attr)
        return None

    def _populate_field_combo(self, layer: QgsVectorLayer) -> None:
        """
        Populate field combo with layer fields.

        Args:
            layer: Layer to get fields from
        """
        combo = self._get_field_combo()
        if combo is None:
            return

        if hasattr(combo, 'setLayer'):
            combo.setLayer(layer)
        else:
            # Manual population
            if hasattr(combo, 'clear'):
                combo.clear()
            fields = self.get_layer_fields(layer)
            for field in fields:
                if hasattr(combo, 'addItem'):
                    combo.addItem(field['name'])

    def _clear_field_combo(self) -> None:
        """Clear the field combo box."""
        combo = self._get_field_combo()
        if combo and hasattr(combo, 'clear'):
            combo.clear()

    def set_field(self, field_name: str) -> None:
        """
        Set the current field programmatically.

        Args:
            field_name: Name of the field to select
        """
        slot = getattr(self, '_values_query', None)
        if slot is not None:
            slot.cancel()
        self._current_field = field_name
        self._populate_features_list()

    def _on_field_changed(self, field_name: str) -> None:
        """
        Handle field selection change.

        Args:
            field_name: Newly selected field name
        """
        logger.debug(f"Field changed: {field_name}")
        self.set_field(field_name)

    def get_current_field(self) -> Optional[str]:
        """Get currently selected field name."""
        return self._current_field

    # === Features List ===

    def _setup_features_list(self) -> None:
        """Configure the features list widget."""
        pass  # Widget setup done in dockwidget

    def _populate_features_list(self) -> None:
        """
        Populate features list with unique values.

        Uses cache for performance on repeated access.
        """
        if not self._current_layer or not self._current_field:
            self._clear_features_list()
            return

        layer_id = self._current_layer.id()
        field = self._current_field

        # Check cache first
        if self._features_cache and hasattr(self._features_cache, 'set'):
            cached = self._features_cache.get(layer_id, field)
            if cached:
                logger.debug(f"Using cached values for {layer_id}:{field}")
                self._update_features_widget(cached)
                return

        # Fetch unique values
        values = self._get_unique_values()

        # Cache the values
        if self._features_cache and hasattr(self._features_cache, 'set') and values:
            self._features_cache.set(layer_id, field, values)

        self._update_features_widget(values)

    def _get_unique_values(self) -> List[str]:
        """
        Get unique values locally, or deliver a bounded service read asynchronously.

        Returns:
            Local values as strings, or an empty pending list for a service read.
            Service results are delivered through _update_features_widget.
        """
        if not self._current_layer or not self._current_field:
            return []

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self._current_layer):
            self._queue_unique_values()
            return []

        try:
            field_index = self._current_layer.fields().indexFromName(self._current_field)
            if field_index < 0:
                return []

            unique_values = self._current_layer.uniqueValues(field_index)

            # Convert to sorted string list
            return sorted([str(v) for v in unique_values if v is not None])
        except Exception as e:
            logger.error(f"Error getting unique values: {e}")
            return []

    def _update_features_widget(self, values: List[str]) -> None:
        """
        Update the features list widget with values.

        Args:
            values: List of feature values to display
        """
        # Implementation depends on dockwidget structure
        # This would update the checkable combo or list widget

    def _clear_features_list(self) -> None:
        """Clear the features list widget."""
        self._selected_features.clear()

    def _cancel_remote_reads(self):
        """Invalidate deliveries on a layer switch or controller teardown."""
        self._remote_selection_result = None
        self._remote_selection_pending = None
        self._remote_selection_waiting = False
        # The watched layer may be gone (a project switch, a removed layer): its signals are never touched.
        # Disconnecting them read freed memory if it was (#341). Deleting their receiver lets Qt drop the
        # connections, whether the layer is still there or not.
        receiver = getattr(self, '_remote_cache_receiver', None)
        self._remote_cache_receiver = None
        self._remote_cache_layer = None
        if receiver is not None:
            try:
                receiver.deleteLater()
            except RuntimeError:  # already gone with the application
                pass
        for name in ('_values_query', '_zoom_query', '_selection_query', '_canvas_selection_query'):
            slot = getattr(self, name, None)
            if slot is not None:
                slot.cancel()
        linking = getattr(self, '_link_reads', None)
        if linking is not None:
            linking.forget()
        # The reads of the dock hold the same lease of the wait cursor (_remote_loading) and deliver to its
        # current layer only: once it changed they would keep the cursor up for nothing (30 to 120 s on a slow
        # service), and the provider busy.
        dock_reads = getattr(getattr(self, '_dockwidget', None), '__dict__', {})
        for name, slot in list(dock_reads.items()):
            if name in ('_debounced_feature_query', '_remote_expression_query') or name.startswith('_extent_query_'):
                slot.cancel()

    def _remote_loading(self, loading):
        """Expose a translated loading state in the dock."""
        setter = getattr(self._dockwidget, '_set_expression_loading_state', None)
        count = getattr(self, '_remote_loading_count', 0)
        count = count + 1 if loading else max(0, count - 1)
        self._remote_loading_count = count
        if setter is not None and (count == 1 if loading else count == 0):
            setter(count > 0)

    def _read_mode(self, layer, request, title):
        """How ``request`` is read: 'task' (worker), 'now' (GUI thread) or None (refused, shown).

        A worker cannot evaluate an expression or virtual field that reaches
        project objects (adapters.qgis.async_query.read_refusal). A web
        service is then refused; another source that cannot count cheaply
        (network database, remote file) is read the way it was before 5.1.
        """
        from ...adapters.qgis.async_query import SYNTAX, read_refusal, refusal_message
        from ...adapters.qgis.source_capability_probe import capability_for_layer
        reason = read_refusal(layer, request)
        if reason is None:
            return 'task'
        capability = capability_for_layer(layer)
        if reason == SYNTAX or (capability is not None and capability.is_remote_service):
            # An invalid expression matches nothing anywhere: no read at all.
            show_warning(refusal_message(reason), title)
            return None
        return 'now'

    def _queue_unique_values(self):
        """Read a bounded set of values with provider cancellation."""
        from ...adapters.qgis.async_query import read_now, submit_query
        from ..widgets.custom_widgets import feature_picker_limit
        layer, field = self._current_layer, self._current_field
        index = layer.fields().indexFromName(field)
        if index < 0:
            return
        limit = max(1, feature_picker_limit() or 1000)
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
        request.setSubsetOfAttributes([index])

        from ...adapters.qgis.async_query import collect_unique_values

        def compute(task):
            return collect_unique_values(task, request, index, limit)

        def deliver(result):
            if self._current_layer is not layer or self._current_field != field:
                return
            values, partial = result
            self._update_features_widget(values)
            if partial:
                show_warning(self._dockwidget.tr(
                    "Only a limited set of values is shown. Refine the search to find other values."),
                    self._dockwidget.tr("Values"))

        mode = self._read_mode(layer, request, self._dockwidget.tr("Values"))
        if mode == 'now':
            done, result = read_now(layer, compute)
            if done:
                deliver(result)
        elif mode == 'task':
            submit_query(self, '_values_query', layer, self._dockwidget.tr("Loading values…"),
                         compute, deliver, self._remote_loading)

    def _invalidate_remote_selection_cache(self, *args):
        """A reload or edit invalidates an otherwise identical completed selection."""
        self._remote_selection_result = None

    def _remote_single_fid(self, layer):
        """Feature id the single selection designates: the saved canvas pick while selecting, else the picker's."""
        dw = self._dockwidget
        widget = dw.widgets.get('EXPLORING', {}).get('SINGLE_SELECTION_FEATURES', {}).get('WIDGET')
        feature = widget.feature() if widget else None
        fid = feature.id() if feature and feature.isValid() else None
        saved = getattr(dw, '_last_single_selection_fid', None)
        same_layer = layer is not None and getattr(dw, '_last_single_selection_layer_id', None) == layer.id()
        props = dw.PROJECT_LAYERS.get(layer.id(), {}).get('exploring', {}) if layer is not None else {}
        button = getattr(dw, 'pushButton_checkable_exploring_selecting', None)
        selecting = props.get('is_selecting', False) or (button is not None and button.isChecked())
        if same_layer and saved is not None and (selecting or fid is None):
            fid = saved
        return fid

    def _remote_ui_revision(self):
        """Read only widget state to reject a response even before a debounce fires.

        The single selection is its designated feature id: the debounced pick
        that saves the same id is no new selection (it would otherwise
        replace an identical read and drop the filter waiting for it).
        """
        dw = self._dockwidget
        widgets = dw.widgets.get('EXPLORING', {})
        mode = dw.current_exploring_groupbox
        if mode == 'custom_selection':
            widget = widgets.get('CUSTOM_SELECTION_EXPRESSION', {}).get('WIDGET')
            state = widget.expression() if widget else ''
        elif mode == 'multiple_selection':
            widget = widgets.get('MULTIPLE_SELECTION_FEATURES', {}).get('WIDGET')
            state = tuple(item[1] for item in widget.checkedItems()) if widget else ()
        else:
            state = self._remote_single_fid(self._current_layer or dw.current_layer)
        return mode, state

    def _empty_remote_selection(self, expression, refused=False):
        """Cancel a superseded read when the new expression needs no replacement task."""
        slot = getattr(self, '_selection_query', None)
        if slot is not None:
            slot.cancel()
        self._remote_selection_result = None
        self._remote_selection_pending = None
        self._remote_selection_waiting = False
        self._remote_selection_refused = refused
        return [], expression

    def _remote_selection_plan(self, layer, input=None, custom_expression=None, zoom=False):
        """The request of an EXPLORING selection, built from its input or the widgets, without reading.

        Returns ``(request, expression)``:

        - ``request`` None, ``expression`` a string: nothing to read. No feature
          picked or checked, an empty custom expression or one that is no
          filter (a field name...): as for a local layer, the source is not
          filtered by it (TaskParameterBuilder.determine_skip_source_filter).
        - both None: the selection is refused, the warning is shown.

        Rows are read by the key of the list (``_remote_row_key``), or by
        feature id without a key field. A web service gets at most
        ``key_list_limit`` keys; its Filter also needs a stable key
        (``remote_filter_refused``). Another source keeps its key lists as
        before 5.1: no bound but the IN-list size of its SQL (Oracle),
        ``$id IN (...)`` without a key field. A zoom request (``zoom``) reads
        geometry only.
        """
        from ...adapters.qgis.source_capability_probe import capability_for_layer
        try:
            from ...filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, format_key_literal
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, format_key_literal
        from ...infrastructure.utils import should_skip_expression_for_filtering
        dw = self._dockwidget
        request = QgsFeatureRequest()
        if zoom:
            request.setNoAttributes()
        if input is None and custom_expression is None:
            widgets = dw.widgets.get('EXPLORING', {})
            mode = dw.current_exploring_groupbox
            if mode == 'custom_selection':
                widget = widgets.get('CUSTOM_SELECTION_EXPRESSION', {}).get('WIDGET')
                custom_expression = widget.expression() if widget else ''
            elif mode == 'multiple_selection':
                widget = widgets.get('MULTIPLE_SELECTION_FEATURES', {}).get('WIDGET')
                input = list(widget.checkedItems()) if widget else []
            else:
                fid = self._remote_single_fid(layer)
                return (None, '') if fid is None else (request.setFilterFids([fid]), '')
        if custom_expression is not None:
            expression = custom_expression.strip()
            if should_skip_expression_for_filtering(expression)[0]:
                return None, expression
            return _with_layer_context(request.setFilterExpression(expression), layer), expression
        if isinstance(input, QgsFeature):
            # The same request as the picker's own: one read for a pick and a Filter click.
            return request.setFilterFids([input.id()]), ''
        values = [item[1] for item in input or [] if isinstance(item, (list, tuple)) and len(item) > 1]
        if not values:
            return None, ''
        capability = capability_for_layer(layer)
        service = capability is not None and capability.is_remote_service
        limit = capability.key_list_limit if service else None
        if limit is not None and len(values) > limit:
            show_warning(dw.tr("The service selection exceeds the key limit. Refine the selection."),
                         dw.tr("Selection"))
            return None, None
        name = self._remote_row_key(layer)
        if name is not None:
            numeric = layer.fields().field(name).isNumeric()
            literals = [format_key_literal(value, numeric, QGIS_EXPRESSION) for value in values]
            chunk = (capability.in_list_max if capability is not None else None) or len(literals)
            column = QgsExpression.quotedColumnRef(name)
            lists = ['{} IN ({})'.format(column, ', '.join(literals[start:start + chunk]))
                     for start in range(0, len(literals), chunk)]
            expression = lists[0] if len(lists) == 1 else '(' + ' OR '.join(lists) + ')'
            return request.setFilterExpression(expression), expression
        # Rows keyed by feature id (custom_widgets: '$id' without a key field). On a service the
        # read features give the key list of the filter (_remote_features), when it has a key.
        try:
            ids = [int(value) for value in values]
        except (TypeError, ValueError):
            show_warning(dw.tr("This service has no stable key for the selection."), dw.tr("Selection"))
            return None, None
        expression = '' if service else '$id IN ({})'.format(', '.join(str(fid) for fid in ids))
        return request.setFilterFids(ids), expression

    def remote_filter_refused(self, read=False):
        """Whether the Filter of the current selection of a web service is refused (and said so).

        Its server filter is a list of stable keys:

        - a multiple selection must be keyed by the stable key, or by a name
          trusted as unique on a service when the provider declares no key
          (filtermate_core.domain.stable_key; an older project's registered "id"), or
          by feature ids when the service has a stable key (the list is then
          built from the read features); a list keyed by another field (a
          key stored by an older project) could keep other features; no
          checked row may have a NULL key (the list shows it as text);
        - a single selection needs a stable key field;
        - ``read``: once the selection is read, none of its features may
          have a NULL key (``"id" IN (NULL)`` keeps nothing).

        Reading, zooming and identifying the selection stay possible. Called
        by launchTaskEvent before the read and after it (``read``).
        """
        from ...adapters.qgis.source_capability_probe import capability_for_layer, stable_key_for_layer
        try:
            from ...filtermate_core.domain.stable_key import NAMED, key_candidates
            from ...filtermate_core.filter.pk_formatter import is_null_value
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.stable_key import NAMED, key_candidates
            from filtermate_core.filter.pk_formatter import is_null_value
        dw = self._dockwidget
        layer = dw.current_layer
        mode = dw.current_exploring_groupbox
        if layer is None or mode not in ('multiple_selection', 'single_selection'):
            return False
        capability = capability_for_layer(layer)
        if capability is None or not capability.is_remote_service:
            return False
        key = stable_key_for_layer(layer, scan=False)
        name = key.name
        if mode == 'multiple_selection':
            widget = dw.widgets.get('EXPLORING', {}).get('MULTIPLE_SELECTION_FEATURES', {}).get('WIDGET')
            checked = widget.checkedItems() if widget is not None else []
            if not checked:
                return False
            row_key = self._remote_row_key(layer)
            names = [field.name() for field in layer.fields()]
            if row_key is None:
                keyed = key.is_field
            else:
                name = row_key
                keyed = key.is_field and (
                    row_key == key.name or (key.origin == NAMED and row_key in key_candidates(names, local=False)))
            # custom_widgets._row_from_feature lists a NULL key as text ('NULL', or 'None' with PyQt6).
            keyed = keyed and not any(is_null_value(item[1]) or str(item[1]) in ('NULL', 'None')
                                      for item in checked if len(item) > 1)
        else:
            if self._remote_single_fid(layer) is None:
                return False
            keyed = key.is_field
        if keyed and read:
            cached = getattr(self, '_remote_selection_result', None)
            for feature in (cached[1] if cached is not None else []):
                try:
                    value = feature[name]
                except (KeyError, IndexError):
                    value = None
                if is_null_value(value):
                    keyed = False
                    break
        if not keyed:
            show_warning(dw.tr("This service has no stable key for the selection."), dw.tr("Selection"))
        return not keyed

    def remote_filter_blocked(self):
        """Whether a filter built outside launchTaskEvent must stop on this service selection.

        The task builder runs after get_current_features (a filter replayed
        by the application): the selection is refused, still loading (its
        empty result would filter on every feature) or not sendable.
        """
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        layer = self._dockwidget.current_layer
        if layer is None or counts_cheaply(layer):
            return False
        if getattr(self, '_remote_selection_refused', False) or getattr(self, '_remote_selection_waiting', False):
            return True
        return self.remote_filter_refused(read=True)

    def _remote_row_key(self, layer):
        """The field the multiple selection rows are keyed by, None for feature ids.

        The list's own identifier (custom_widgets: the layer's registered key,
        or the stable key), not one recomputed here: the checked values are
        values of that field.
        """
        from ...adapters.qgis.source_capability_probe import stable_key_for_layer
        widget = self._dockwidget.widgets.get('EXPLORING', {}).get('MULTIPLE_SELECTION_FEATURES', {}).get('WIDGET')
        rows = getattr(widget, 'list_widgets', {}).get(layer.id()) if widget is not None else None
        if rows is not None:
            name = rows.getIdentifierFieldName()
        else:
            key = stable_key_for_layer(layer, scan=False)
            name = key.name if key.is_field else None
        return name if isinstance(name, str) and name and layer.fields().indexOf(name) >= 0 else None

    def _remote_features(self, input=None, custom_expression=None):
        """Return cached selection data or schedule its cancellable read."""
        from ...adapters.qgis.async_query import _watcher, read_now, submit_query
        from ...adapters.qgis.source_capability_probe import stable_key_for_layer
        try:
            from ...filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, format_key_literal
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, format_key_literal
        dw = self._dockwidget
        layer = dw.current_layer
        if self._current_layer is not layer:
            self.set_layer(layer)
        if getattr(self, '_remote_cache_layer', None) is not layer:
            # To a receiver of the binding, deleted by _cancel_remote_reads (every layer change runs it), and
            # with the controller at the latest.
            self._remote_cache_layer = layer
            self._remote_cache_receiver = receiver = _watcher(self._invalidate_remote_selection_cache)
            receiver.setParent(self)
            for signal_name in ('dataChanged', 'geometryChanged', 'willBeDeleted'):
                getattr(layer, signal_name).connect(receiver.changed)
        self._remote_selection_refused = False
        self._remote_selection_waiting = False
        request, expression = self._remote_selection_plan(layer, input, custom_expression)
        if expression is None:
            return self._empty_remote_selection('', refused=True)
        if request is None:
            return self._empty_remote_selection(expression)
        mode = self._read_mode(layer, request, dw.tr("Selection"))
        if mode is None:
            return self._empty_remote_selection('', refused=True)
        filter_expression = request.filterExpression()
        filter_text = filter_expression.expression() if filter_expression is not None else ''
        # with the values of the variables it reads (2026-11-13: a selection on @seuil outlived its change)
        from ...adapters.backends.source_refusal import variable_values
        signature = (layer.id(), layer.source(), layer.subsetString(), dw.current_exploring_groupbox,
                     filter_text, variable_values(filter_text, layer),
                     request.filterFid(), tuple(sorted(request.filterFids())))
        ui_revision = self._remote_ui_revision()
        signature += (ui_revision,)
        cached = getattr(self, '_remote_selection_result', None)
        if cached is not None and cached[0] == signature:
            return cached[1], cached[2]
        slot = getattr(self, '_selection_query', None)
        if slot is not None and slot.task is not None and getattr(self, '_remote_selection_pending', None) == signature:
            self._remote_selection_waiting = True
            return [], expression
        key = stable_key_for_layer(layer, scan=False)
        key_name = key.name if key.is_field else None
        numeric = layer.fields().field(key_name).isNumeric() if key_name else False

        def compute(task):
            features = list(task.features(request))
            result_expression = expression
            if not result_expression and key_name and features:
                literals = ', '.join(format_key_literal(feature[key_name], numeric, QGIS_EXPRESSION) for feature in features)
                result_expression = '{} IN ({})'.format(QgsExpression.quotedColumnRef(key_name), literals)
            return features, result_expression

        if mode == 'now':
            done, result = read_now(layer, compute)
            if not done:
                return self._empty_remote_selection('', refused=True)
            features, result_expression = result
            self._empty_remote_selection(result_expression)
            self._remote_selection_result = (signature, features, result_expression)
            return features, result_expression

        # Asked for while the view is held (after a Filter, an Undo or a Redo), the answer does not move it either
        held = getattr(dw, '_suppress_tracking_zoom', False)

        def deliver(result):
            if self._remote_ui_revision() != ui_revision:
                return
            if dw.current_layer is not layer or dw.current_exploring_groupbox != signature[3]:
                return
            features, result_expression = result
            self._remote_selection_result = (signature, features, result_expression)
            self._remote_selection_pending = None
            props = dw.PROJECT_LAYERS.get(layer.id())
            if props is not None:
                still = getattr(dw, '_suppress_tracking_zoom', False)
                dw._suppress_tracking_zoom = still or held
                try:
                    self.handle_exploring_features_result(features, result_expression, props, True)
                finally:
                    dw._suppress_tracking_zoom = still

        self._remote_selection_pending = signature
        self._remote_selection_waiting = True
        submit_query(self, '_selection_query', layer, dw.tr("Loading selected values…"),
                     compute, deliver, self._remote_loading)
        return [], expression

    def _remote_zoom_request(self, features=None, expression=None):
        """Geometry request of a zoom, built from UI state without reading the provider.

        Returns None after a refusal (shown), WHOLE_LAYER when nothing narrows
        the zoom (no selection, an empty custom expression or a field name):
        the provider extent, as known, instead of reading every feature.
        """
        layer = self._current_layer or self._dockwidget.current_layer
        if features and not expression:
            return QgsFeatureRequest().setNoAttributes().setFilterFids([feature.id() for feature in features])
        request, selection = self._remote_selection_plan(layer, custom_expression=expression or None, zoom=True)
        if selection is None:
            return None
        return WHOLE_LAYER if request is None else request

    def _zoom_canvas_to(self, extent, crs, scale_factor):
        """Zoom the canvas to ``extent`` (layer CRS), on the GUI thread."""
        dw = self._dockwidget
        canvas = dw.iface.mapCanvas()
        target_crs = canvas.mapSettings().destinationCrs()
        if crs != target_crs:
            transform = QgsCoordinateTransform(crs, target_crs, QgsProject.instance())
            try:
                extent = transform.transformBoundingBox(extent)
            except Exception as exc:  # QgsCsException: a world-wide extent in a national CRS
                logger.warning(f"Zoom extent not transformable to the canvas CRS: {exc}")
                return
        if extent.width() == 0 or extent.height() == 0:
            extent.grow(canvas.mapUnitsPerPixel() * 25)
        extent.scale(scale_factor)
        from ...adapters.qgis.navigation import navigate_extent
        navigate_extent(canvas, extent, feature_margin=True)
        canvas.refresh()

    def _queue_remote_zoom(self, request, scale_factor=1.1):
        """Compute extent in a worker, then transform and zoom on the GUI thread."""
        from ...adapters.qgis.async_query import collect_extent, read_now, submit_query
        layer = self._current_layer or self._dockwidget.current_layer
        if layer is None:
            return False
        slot = getattr(self, '_zoom_query', None)
        if request is None:
            if slot is not None:
                slot.cancel()
            return False
        dw = self._dockwidget
        crs = layer.crs()
        if request is WHOLE_LAYER:
            from ...adapters.qgis.source_capability_probe import capability_for_layer
            capability = capability_for_layer(layer)
            if capability is not None and capability.is_remote_service and not layer.subsetString():
                # The extent of the unfiltered service (capabilities, collection metadata): no
                # feature is downloaded. Not layer.extent(): after a subset change it asks the
                # provider for a feature count.
                extent = QgsRectangle(layer.dataProvider().extent())
                if not extent.isNull() and not extent.isEmpty():
                    if slot is not None:
                        slot.cancel()
                    self._zoom_canvas_to(extent, crs, scale_factor)
                    return True
            # A filtered service (its subset bounds the read) or another source (a network
            # database computes its extent with a query): geometries read in the task.
            request = QgsFeatureRequest().setNoAttributes()
        mode_read = self._read_mode(layer, request, dw.tr("Zoom"))
        if mode_read is None:
            if slot is not None:
                slot.cancel()
            return False
        mode = dw.current_exploring_groupbox
        custom = dw.widgets.get('EXPLORING', {}).get('CUSTOM_SELECTION_EXPRESSION', {}).get('WIDGET')
        expression = custom.expression() if custom and mode == 'custom_selection' else None
        multiple = dw.widgets.get('EXPLORING', {}).get('MULTIPLE_SELECTION_FEATURES', {}).get('WIDGET')
        checked = multiple.checkedItems() if multiple and mode == 'multiple_selection' else None
        ui_revision = self._remote_ui_revision()
        selected = list(layer.selectedFeatureIds())

        def deliver(extent):
            if self._remote_ui_revision() != ui_revision:
                return
            if self._current_layer is not layer or dw.current_layer is not layer:
                return
            if dw.current_exploring_groupbox != mode:
                return
            if expression is not None and custom.expression() != expression:
                return
            if checked is not None and multiple.checkedItems() != checked:
                return
            if list(layer.selectedFeatureIds()) != selected:
                return
            if extent is None:
                show_warning(dw.tr("No feature with geometry matches the selection."), dw.tr("Zoom"))
                return
            self._zoom_canvas_to(extent, crs, scale_factor)

        if mode_read == 'now':
            if slot is not None:
                slot.cancel()
            done, extent = read_now(layer, lambda task: collect_extent(task, request))
            if done:
                deliver(extent)
            return done
        submit_query(self, '_zoom_query', layer, dw.tr("Loading zoom extent…"),
                     lambda task: collect_extent(task, request), deliver, self._remote_loading)
        return True

    def identify_remote_selection(self):
        """Flash the EXPLORING selection of a service with the geometries already read.

        QgsMapCanvas.flashFeatureIds would read the features again on the GUI
        thread. A selection still loading is flashed when its read delivers.
        """
        dw = self._dockwidget
        layer = dw.current_layer
        token = object()
        self._pending_identify = token
        features, _ = self._remote_features()
        if self._remote_selection_refused:
            return False
        slot = getattr(self, '_selection_query', None)
        if self._remote_selection_waiting and slot is not None and slot.task is not None:
            signature = self._remote_selection_pending
            generation = slot.generation

            def settled():
                if not slot.accepts(generation):
                    return  # replaced or cancelled: a result in the cache came from another read, maybe much later

                def check():
                    try:
                        cached = self._remote_selection_result
                        if (getattr(self, '_pending_identify', None) is token and dw.current_layer is layer
                                and cached is not None and cached[0] == signature):
                            self.identify_remote_selection()
                    except RuntimeError:
                        return
                QTimer.singleShot(0, check)

            # From finished() of the read, never a Python function connected to its signals (see
            # async_query.submit_query). A read that ends without its result fails the check: nothing flashes;
            # nor does one replaced meanwhile.
            slot.task.when_settled(settled)
            return True
        self._pending_identify = None
        geometries = [QgsGeometry(feature.geometry()) for feature in features
                      if feature.hasGeometry() and not feature.geometry().isEmpty()]
        if not geometries:
            show_warning(dw.tr("Selected features have no geometry.") if features else
                         dw.tr("No feature selected. Select a feature from the dropdown list."),
                         "FilterMate - Identify")
            return False
        dw.iface.mapCanvas().flashGeometries(geometries, layer.crs(), QColor(235, 49, 42, 255),
                                             QColor(237, 97, 62, 25), 6, 400)
        return True

    # === Spatial Navigation ===

    def _setup_action_buttons(self) -> None:
        """Configure flash/zoom/identify action buttons."""
        pass  # Button setup done in dockwidget

    def flash_feature(self, feature_id: int, duration_ms: int = 500) -> bool:
        """
        Flash a feature on the map.

        Args:
            feature_id: ID of the feature to flash
            duration_ms: Flash duration in milliseconds

        Returns:
            True if successful, False otherwise
        """
        if not QGIS_AVAILABLE or not self._current_layer:
            return False

        try:
            feature = self._get_feature_by_id(feature_id)
            if feature and feature.hasGeometry():
                canvas = iface.mapCanvas()
                canvas.flashGeometries(
                    [feature.geometry()],
                    self._current_layer.crs(),
                    flashes=3,
                    duration=duration_ms
                )
                return True
        except Exception as e:
            logger.error(f"Error flashing feature {feature_id}: {e}")

        return False

    def flash_features(
        self,
        feature_ids: List[int],
        start_color: Optional[Tuple[int, int, int, int]] = None,
        end_color: Optional[Tuple[int, int, int, int]] = None,
        flashes: int = 6,
        duration_ms: int = 400
    ) -> bool:
        """
        Flash multiple features on the map canvas.

        v3.1 Vague 2: Delegated from dockwidget exploring_identify_clicked.

        Args:
            feature_ids: List of feature IDs to flash
            start_color: RGBA tuple for start color (default: red)
            end_color: RGBA tuple for end color (default: orange fade)
            flashes: Number of flash pulses
            duration_ms: Total duration in milliseconds

        Returns:
            True if successful, False otherwise
        """
        if not QGIS_AVAILABLE or not self._current_layer:
            return False

        if not feature_ids:
            return False

        try:
            # Default colors matching legacy implementation
            if start_color is None:
                start_color = (235, 49, 42, 255)
            if end_color is None:
                end_color = (237, 97, 62, 25)

            canvas = iface.mapCanvas()
            canvas.flashFeatureIds(
                self._current_layer,
                feature_ids,
                startColor=QColor(*start_color),
                endColor=QColor(*end_color),
                flashes=flashes,
                duration=duration_ms
            )
            return True
        except Exception as e:
            logger.error(f"Error flashing {len(feature_ids)} features: {e}")
            return False

    def zoom_to_feature(self, feature_id: int, scale_factor: float = 1.5) -> bool:
        """
        Zoom map to a feature.

        Args:
            feature_id: ID of the feature to zoom to
            scale_factor: Factor to scale the extent (> 1 adds padding)

        Returns:
            True if successful, False otherwise
        """
        if not QGIS_AVAILABLE or not self._current_layer:
            return False

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self._current_layer):
            return self._queue_remote_zoom(QgsFeatureRequest().setFilterFid(feature_id).setNoAttributes(), scale_factor)

        try:
            feature = self._get_feature_by_id(feature_id)
            if feature and feature.hasGeometry():
                canvas = iface.mapCanvas()
                extent = feature.geometry().boundingBox()

                # Add padding
                extent.scale(scale_factor)

                # Transform to canvas CRS if needed
                if self._current_layer.crs() != canvas.mapSettings().destinationCrs():
                    transform = QgsCoordinateTransform(
                        self._current_layer.crs(),
                        canvas.mapSettings().destinationCrs(),
                        QgsProject.instance()
                    )
                    extent = transform.transformBoundingBox(extent)

                canvas.setExtent(extent)
                canvas.refresh()
                return True
        except Exception as e:
            logger.error(f"Error zooming to feature {feature_id}: {e}")

        return False

    def zoom_to_features(self, features: list, scale_factor: float = 1.1) -> bool:
        """
        Zoom map to a list of features.

        Args:
            features: List of QgsFeature objects to zoom to
            scale_factor: Factor to scale the extent (> 1 adds padding)

        Returns:
            True if successful, False otherwise
        """
        if not QGIS_AVAILABLE or not features:
            return False

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self._current_layer):
            return self._queue_remote_zoom(self._remote_zoom_request(features), scale_factor)

        try:
            # Calculate combined extent
            combined_extent = QgsRectangle()
            for feature in features:
                if feature and feature.hasGeometry():
                    if combined_extent.isNull():
                        combined_extent = feature.geometry().boundingBox()
                    else:
                        combined_extent.combineExtentWith(feature.geometry().boundingBox())

            if combined_extent.isNull():
                return False

            canvas = iface.mapCanvas()

            # Add padding
            combined_extent.scale(scale_factor)

            # Transform to canvas CRS if needed
            if self._current_layer and self._current_layer.crs() != canvas.mapSettings().destinationCrs():
                transform = QgsCoordinateTransform(
                    self._current_layer.crs(),
                    canvas.mapSettings().destinationCrs(),
                    QgsProject.instance()
                )
                combined_extent = transform.transformBoundingBox(combined_extent)

            canvas.setExtent(combined_extent)
            canvas.refresh()
            return True
        except Exception as e:
            logger.error(f"Error zooming to features: {e}")

        return False

    def identify_feature(self, feature_id: int) -> bool:
        """
        Show identify results for a feature.

        Args:
            feature_id: ID of the feature to identify

        Returns:
            True if successful, False otherwise
        """
        if not QGIS_AVAILABLE or not self._current_layer:
            return False

        try:
            feature = self._get_feature_by_id(feature_id)
            if feature:
                # Open identify dialog or show attributes
                iface.openFeatureForm(self._current_layer, feature)
                return True
        except Exception as e:
            logger.error(f"Error identifying feature {feature_id}: {e}")

        return False

    def zoom_to_selected(self) -> bool:
        """
        Zoom to all selected features.

        Returns:
            True if successful, False otherwise
        """
        if not QGIS_AVAILABLE or not self._current_layer:
            return False

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self._current_layer):
            return self._queue_remote_zoom(QgsFeatureRequest().setFilterFids(self._current_layer.selectedFeatureIds()).setNoAttributes(), 1.5)

        try:
            selected_ids = self._current_layer.selectedFeatureIds()
            if not selected_ids:
                return False

            # Calculate combined extent
            combined_extent = QgsRectangle()
            for fid in selected_ids:
                feature = self._get_feature_by_id(fid)
                if feature and feature.hasGeometry():
                    if combined_extent.isNull():
                        combined_extent = feature.geometry().boundingBox()
                    else:
                        combined_extent.combineExtentWith(feature.geometry().boundingBox())

            if not combined_extent.isNull():
                canvas = iface.mapCanvas()
                combined_extent.scale(1.5)
                canvas.setExtent(combined_extent)
                canvas.refresh()
                return True
        except Exception as e:
            logger.error(f"Error zooming to selected: {e}")

        return False

    def _get_feature_by_id(self, feature_id: int) -> Optional[QgsFeature]:
        """
        Get feature by ID.

        Args:
            feature_id: Feature ID

        Returns:
            Feature if found, None otherwise
        """
        if not self._current_layer:
            return None

        try:
            request = QgsFeatureRequest().setFilterFid(feature_id)
            for feature in self._current_layer.getFeatures(request):
                return feature
        except Exception as e:
            logger.error(f"Error getting feature {feature_id}: {e}")

        return None

    # === Multiple Selection ===

    def get_selected_features(self) -> List[str]:
        """
        Get list of selected feature values.

        Returns:
            List of selected feature values
        """
        return list(self._selected_features)

    def set_selected_features(self, values: List[str]) -> None:
        """
        Set selected features programmatically.

        Args:
            values: List of feature values to select
        """
        self._selected_features = list(values)

    def on_selection_changed(self, selected_values: List[str]) -> None:
        """
        Handle feature selection change.

        Args:
            selected_values: List of newly selected values
        """
        self._selected_features = list(selected_values)
        logger.debug(f"Selection changed: {len(selected_values)} features selected")

    def clear_selection(self) -> None:
        """
        Clear the current selection.

        v3.1 Phase 6 (STORY-2.3): Also clears QGIS layer selection.
        """
        self._selected_features.clear()

        # v3.1: Also clear QGIS layer selection
        # FIX 2026-03-17: Block selectionChanged during programmatic deselection
        if self._current_layer and self.is_layer_valid(self._current_layer):
            try:
                with SignalBlocker(self._current_layer):
                    self._current_layer.removeSelection()
                logger.debug("ExploringController: Cleared layer selection")
            except Exception as e:
                logger.warning(f"ExploringController: Failed to clear layer selection: {e}")

    # === Groupbox Mode Management (v3.1 STORY-2.3) ===

    def get_groupbox_mode(self) -> str:
        """
        Get current exploring groupbox mode.

        Returns:
            Current mode: 'single_selection', 'multiple_selection', or 'custom_selection'
        """
        return self._current_groupbox_mode

    def set_groupbox_mode(self, mode: str) -> bool:
        """
        Set current exploring groupbox mode.

        This method tracks the groupbox state in the controller for better
        separation of concerns. The UI still handles the actual widget states.

        Args:
            mode: 'single_selection', 'multiple_selection', or 'custom_selection'

        Returns:
            True if mode was set, False if invalid mode
        """
        valid_modes = ('single_selection', 'multiple_selection', 'custom_selection')
        if mode not in valid_modes:
            logger.warning(f"ExploringController: Invalid groupbox mode '{mode}'")
            return False

        old_mode = self._current_groupbox_mode
        if old_mode != mode:
            # Invalidate cache for old mode when switching
            if self._features_cache and self._current_layer:
                layer_id = self._current_layer.id()
                self._features_cache.invalidate(layer_id, old_mode)
                logger.debug(f"ExploringController: Groupbox mode changed {old_mode} -> {mode}, cache invalidated")

            self._current_groupbox_mode = mode

        return True

    def configure_groupbox(self, mode: str, layer: 'QgsVectorLayer' = None,
                           layer_props: Dict[str, Any] = None) -> bool:
        """
        Configure exploring groupbox for the specified mode.

        v4.0 Sprint 5: Full migration from dockwidget._configure_*_groupbox methods.

        This method handles:
        - Setting the current groupbox mode
        - Configuring widgets for the mode
        - Setting layer on expression widgets
        - Managing signal connections

        Args:
            mode: 'single_selection', 'multiple_selection', or 'custom_selection'
            layer: Optional layer to configure widgets for
            layer_props: Optional layer properties dict

        Returns:
            True if configuration succeeded, False otherwise
        """
        if not self.set_groupbox_mode(mode):
            return False

        target_layer = layer or self._current_layer
        if not target_layer:
            logger.debug(f"ExploringController.configure_groupbox: No layer for mode {mode}")
            return False

        try:
            dw = self._dockwidget
            if not dw or not hasattr(dw, 'widgets') or not dw.widgets:
                return False

            exploring_widgets = dw.widgets.get("EXPLORING", {})
            if not exploring_widgets:
                return False

            # Map mode to widget keys
            mode_config = {
                'single_selection': {
                    'features_widget': 'SINGLE_SELECTION_FEATURES',
                    'expression_widget': 'SINGLE_SELECTION_EXPRESSION',
                    'expression_key': 'single_selection_expression'
                },
                'multiple_selection': {
                    'features_widget': 'MULTIPLE_SELECTION_FEATURES',
                    'expression_widget': 'MULTIPLE_SELECTION_EXPRESSION',
                    'expression_key': 'multiple_selection_expression'
                },
                'custom_selection': {
                    'features_widget': None,
                    'expression_widget': 'CUSTOM_SELECTION_EXPRESSION',
                    'expression_key': 'custom_selection_expression'
                }
            }

            config = mode_config.get(mode)
            if not config:
                return False

            # Configure expression widget
            expr_key = config['expression_widget']
            if expr_key and expr_key in exploring_widgets:
                expr_widget = exploring_widgets[expr_key].get("WIDGET")
                if expr_widget:
                    expr_widget.setEnabled(True)
                    try:
                        expr_widget.setLayer(target_layer)
                        # FIX 2026-01-16: Set default field after setLayer to avoid empty combobox
                        # Get saved expression from layer_props or fallback to first field
                        expr_prop_key = config['expression_key']
                        saved_expr = ""
                        if layer_props:
                            saved_expr = layer_props.get("exploring", {}).get(expr_prop_key, "")
                        if not saved_expr:
                            # Fallback: use first field of layer
                            fields = target_layer.fields()
                            if fields.count() > 0:
                                saved_expr = fields[0].name()
                        if saved_expr:
                            # Use setField for simple field names, setExpression for complex expressions
                            from qgis.core import QgsExpression
                            if QgsExpression(saved_expr).isField():
                                expr_widget.setField(saved_expr)
                            else:
                                expr_widget.setExpression(saved_expr)
                            logger.debug(f"Set {expr_key} widget field to '{saved_expr}'")
                    except (AttributeError, RuntimeError) as e:
                        logger.warning(f"Could not set layer on {expr_key}: {e}")

            # Configure features widget (single/multiple selection only)
            feat_key = config['features_widget']
            if feat_key and feat_key in exploring_widgets:
                feat_widget = exploring_widgets[feat_key].get("WIDGET")
                if feat_widget:
                    feat_widget.setEnabled(True)
                    try:
                        # FIX 2026-01-18 v13: Skip setLayer for multiple_selection during QGIS sync
                        # setLayer calls setDisplayExpression which rebuilds the list and clears checked items
                        # The _sync_multiple_selection_from_qgis will handle widget population
                        is_syncing = getattr(dw, '_syncing_from_qgis', False)
                        if mode == 'single_selection':
                            apply_feature_picker_fetch_limit(feat_widget)
                            feat_widget.setLayer(target_layer)
                            if layer_props:
                                expr = layer_props.get("exploring", {}).get(config['expression_key'], "")
                                if expr:
                                    feat_widget.setDisplayExpression(expr)
                            feat_widget.setAllowNull(True)
                            self._keep_line_empty(feat_widget)
                        elif mode == 'multiple_selection' and layer_props:
                            if is_syncing:
                                # During QGIS sync, only set layer if list widget doesn't exist
                                layer_id = target_layer.id() if target_layer else None
                                if layer_id and (not hasattr(feat_widget, 'list_widgets') or layer_id not in feat_widget.list_widgets):
                                    logger.debug("configure_groupbox: Creating list_widgets during sync")
                                    feat_widget.setLayer(target_layer, layer_props, skip_task=True, preserve_checked=True)
                                else:
                                    logger.debug("configure_groupbox: Skipping setLayer during QGIS sync (list exists)")
                            else:
                                feat_widget.setLayer(target_layer, layer_props)
                    except (AttributeError, RuntimeError) as e:
                        logger.warning(f"Could not configure {feat_key}: {e}")

            logger.debug(f"ExploringController: Configured groupbox for mode '{mode}'")
            return True

        except Exception as e:
            logger.error(f"ExploringController.configure_groupbox error: {e}")
            return False

    # === Signal Connections ===

    def _connect_signals(self) -> None:
        """Connect all controller signals."""
        # Layer combo change
        layer_combo = self._get_layer_combo()
        if layer_combo:
            self._connect_signal(
                layer_combo, 'layerChanged',
                self._on_layer_changed,
                'exploring'
            )

        # Field combo change
        field_combo = self._get_field_combo()
        if field_combo:
            self._connect_signal(
                field_combo, 'fieldChanged',
                self._on_field_changed,
                'exploring'
            )

    # === Selection Tool Activation ===

    def activate_selection_tool(self, layer: QgsVectorLayer = None) -> bool:
        """
        Prepare the active layer for selection without changing the map tool.

        Kept for callers of the legacy delegate. Drawing tools are chosen explicitly
        from the EXPLORING menu, never by enabling selection synchronisation.

        Args:
            layer: Optional layer to set as active. If None, uses current layer.

        Returns:
            True if the selection layer was prepared successfully, False otherwise
        """
        if not QGIS_AVAILABLE:
            return False

        target_layer = layer or self._current_layer

        try:
            # Set active layer in LayerTreeView
            if target_layer:
                iface.setActiveLayer(target_layer)
                logger.debug(f"ExploringController: Active layer set to {target_layer.name()}")

            return True
        except Exception as e:
            logger.warning(f"ExploringController: Failed to prepare selection layer: {e}")
            return False

    def select_layer_features(self, feature_ids: List[int] = None, layer: QgsVectorLayer = None) -> bool:
        """
        Select features on a layer using QGIS selection.

        Args:
            feature_ids: List of feature IDs to select. If None, clears selection.
            layer: Optional layer to use. If None, uses current layer.

        Returns:
            True if selection succeeded, False otherwise
        """
        target_layer = layer or self._current_layer
        if not target_layer:
            logger.debug("ExploringController: No layer available for selection")
            return False

        try:
            # Clear existing selection first
            target_layer.removeSelection()

            # Select new features
            if feature_ids and len(feature_ids) > 0:
                target_layer.select(feature_ids)
                logger.debug(f"ExploringController: Selected {len(feature_ids)} features on {target_layer.name()}")

            return True
        except Exception as e:
            logger.warning(f"ExploringController: Failed to select features: {e}")
            return False

    # === Layer Expression Management ===

    def reset_layer_expressions(self, layer_props: Dict[str, Any]) -> None:
        """
        Reset exploring expressions to primary_key_name when switching layers.

        v4.0 Sprint 1: Migrated from dockwidget._reset_layer_expressions.

        Prevents KeyError when field names from previous layer don't exist in new layer.

        Args:
            layer_props: Layer properties dict with infos and exploring sections
        """
        current_layer = getattr(self.dockwidget, 'current_layer', None)
        if not current_layer:
            logger.warning("reset_layer_expressions: No current layer")
            return

        primary_key = layer_props.get("infos", {}).get("primary_key_name", "")
        try:
            layer_fields = [field.name() for field in current_layer.fields()]
        except Exception as e:
            logger.warning(f"reset_layer_expressions: Cannot get fields: {e}")
            return

        logger.debug(
            f"reset_layer_expressions: layer='{current_layer.name()}', "
            f"primary_key='{primary_key}'"
        )

        # Ensure primary_key is valid, fallback to first field
        fallback_field = primary_key
        if primary_key and primary_key not in layer_fields:
            if layer_fields:
                fallback_field = layer_fields[0]
                logger.warning(
                    f"Primary key '{primary_key}' not found, "
                    f"using fallback '{fallback_field}'"
                )
            else:
                logger.error(f"Layer '{current_layer.name()}' has no fields")
                return

        exploring = layer_props.get("exploring", {})

        # Reset single_selection_expression
        single_expr = exploring.get("single_selection_expression", "")
        if not self._is_valid_field_expression(single_expr, layer_fields):
            logger.info(f"Resetting single_selection_expression to '{fallback_field}'")
            exploring["single_selection_expression"] = fallback_field

        # Reset multiple_selection_expression
        multiple_expr = exploring.get("multiple_selection_expression", "")
        if not self._is_valid_field_expression(multiple_expr, layer_fields):
            logger.info(f"Resetting multiple_selection_expression to '{fallback_field}'")
            exploring["multiple_selection_expression"] = fallback_field

        # Reset custom_selection_expression if it's an invalid field
        custom_expr = exploring.get("custom_selection_expression", "")
        if custom_expr:
            try:
                from qgis.core import QgsExpression
                qgs_expr = QgsExpression(custom_expr)
                if qgs_expr.isField() and not self._is_valid_field_expression(custom_expr, layer_fields):
                    logger.info(f"Resetting custom_selection_expression to '{fallback_field}'")
                    exploring["custom_selection_expression"] = fallback_field
            except Exception:  # nosec B110 - best-effort expression validation; leaves current value untouched on failure
                pass
        elif not custom_expr:
            exploring["custom_selection_expression"] = fallback_field

    def _is_valid_field_expression(self, expr: str, fields: List[str]) -> bool:
        """
        Check if expression is a valid field name for a layer.

        Args:
            expr: Field expression to check
            fields: List of valid field names

        Returns:
            True if expression is a valid field
        """
        if not expr:
            return False
        # Normalize by removing quotes
        normalized = expr.strip().strip('"')
        return normalized in fields or expr in fields

    # === Cache Management ===

    def clear_cache(self) -> None:
        """Clear the features cache."""
        if self._features_cache:
            self._features_cache.clear()

    def get_cache_stats(self) -> Dict[str, Any]:
        """
        Get cache statistics.

        Returns:
            Dictionary with cache statistics
        """
        if self._features_cache:
            return self._features_cache.get_stats()
        return {}

    # === Zoom & Navigation ===

    def _compute_zoom_extent_for_mode(self):
        """
        Compute the appropriate zoom extent based on the current exploring mode.

        For single selection: zoom to the selected feature's bounding box
        For multiple selection: zoom to the combined extent of selected features
        For custom selection: zoom to the combined extent of features matching the expression

        Returns:
            QgsRectangle: The computed extent, or None if no features found
        """
        if not self._dockwidget.widgets_initialized or self._dockwidget.current_layer is None:
            return None

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self._dockwidget.current_layer):
            self.zooming_to_features([])
            return None

        try:
            from qgis.core import QgsRectangle, QgsExpression, QgsFeatureRequest

            extent = QgsRectangle()
            features_found = 0

            if self._dockwidget.current_exploring_groupbox == "single_selection":
                # Single selection: get the feature from the picker widget
                # FIX 2026-01-22: Prefer _last_single_selection_fid over widget.feature()
                # When layer has a filter (subsetString), widget.feature() may return wrong feature
                feature = None
                saved_fid = getattr(self._dockwidget, '_last_single_selection_fid', None)
                saved_layer_id = getattr(self._dockwidget, '_last_single_selection_layer_id', None)

                # First try to use saved FID from canvas selection (authoritative source)
                if saved_fid is not None and saved_layer_id == self._dockwidget.current_layer.id():
                    try:
                        feature = self._choice_layer().getFeature(saved_fid)
                        if not feature or not feature.isValid():
                            feature = None
                            logger.debug(f"_compute_zoom_extent_for_mode: saved FID {saved_fid} not found, falling back to widget")
                    except Exception:
                        feature = None

                # Fallback to widget.feature()
                if feature is None:
                    feature_picker = self._dockwidget.widgets.get("EXPLORING", {}).get("SINGLE_SELECTION_FEATURES", {}).get("WIDGET")
                    if feature_picker:
                        feature = feature_picker.feature()

                if feature and feature.isValid():
                    # Reload feature to ensure geometry is available
                    try:
                        reloaded = self._choice_layer().getFeature(feature.id())
                        if reloaded.isValid() and reloaded.hasGeometry() and not reloaded.geometry().isEmpty():
                            extent = reloaded.geometry().boundingBox()
                            features_found = 1
                            logger.debug("_compute_zoom_extent_for_mode: Single feature extent computed")
                    except Exception as e:
                        logger.warning(f"_compute_zoom_extent_for_mode: Error reloading single feature: {e}")

            elif self._dockwidget.current_exploring_groupbox == "multiple_selection":
                # Multiple selection: get checked items and compute combined extent
                combo = self._dockwidget.widgets.get("EXPLORING", {}).get("MULTIPLE_SELECTION_FEATURES", {}).get("WIDGET")
                if combo:
                    checked_items = combo.checkedItems()
                    if checked_items:
                        # PERFORMANCE FIX v2.6.5: Limit number of items to process
                        MAX_ITEMS_FOR_EXTENT = 500  # Beyond this, use layer extent
                        if len(checked_items) > MAX_ITEMS_FOR_EXTENT:
                            logger.debug(f"_compute_zoom_extent_for_mode: Too many items ({len(checked_items)}), using layer extent")
                            return self._dockwidget.get_filtered_layer_extent(self._dockwidget.current_layer)

                        # Try to get features by their IDs
                        layer_props = self._dockwidget.PROJECT_LAYERS.get(self._dockwidget.current_layer.id(), {})
                        pk_name = layer_props.get("infos", {}).get("primary_key_name")
                        pk_is_numeric = layer_props.get("infos", {}).get("primary_key_is_numeric", True)

                        # Collect PK values first, then issue ONE query with IN (...)
                        # instead of up to 500 per-item getFeatures calls.
                        pk_values = []
                        for item in checked_items:
                            if isinstance(item, (list, tuple)) and len(item) > 1:
                                pk_values.append(item[1])

                        # 2026-10-17: a key that is no field of the layer ('$id', a legacy
                        # 'fid') is the feature id: '"fid" IN (...)' matched nothing.
                        layer = self._dockwidget.current_layer
                        request = None
                        if pk_name and pk_values and layer.fields().indexOf(pk_name) < 0:
                            fids = []
                            for value in pk_values:
                                try:
                                    fids.append(int(value))
                                except (TypeError, ValueError):
                                    continue
                            request = QgsFeatureRequest().setFilterFids(fids)
                        elif pk_name and pk_values:
                            # QGIS expression literals (backslashes escaped), one shared formatter
                            from ...adapters.native_filter.choice import key_expression
                            qgs_expr = QgsExpression(key_expression(pk_name, pk_values, pk_is_numeric))
                            if qgs_expr.isValid():
                                request = QgsFeatureRequest(qgs_expr)
                        if request is not None:
                            try:
                                for feat in layer.getFeatures(request):
                                    if feat.hasGeometry() and not feat.geometry().isEmpty():
                                        if extent.isEmpty():
                                            extent = feat.geometry().boundingBox()
                                        else:
                                            extent.combineExtentWith(feat.geometry().boundingBox())
                                        features_found += 1
                            except Exception as e:
                                logger.debug(f"_compute_zoom_extent_for_mode: Error iterating batch: {e}")

            elif self._dockwidget.current_exploring_groupbox == "custom_selection":
                # Custom selection: get expression and fetch matching features
                expr_widget = self._dockwidget.widgets.get("EXPLORING", {}).get("CUSTOM_SELECTION_EXPRESSION", {}).get("WIDGET")
                if expr_widget:
                    expression = expr_widget.expression()
                    if expression:
                        qgs_expr = QgsExpression(expression)
                        # Only process if it's a filter expression (not just a field name)
                        if qgs_expr.isValid() and not qgs_expr.isField():
                            try:
                                request = QgsFeatureRequest(qgs_expr)
                                # PERFORMANCE FIX: Limit features processed for extent calculation
                                MAX_EXTENT_FEATURES = 5000  # Enough for good extent, prevents freeze
                                for feat in self._choice_layer().getFeatures(request):
                                    if feat.hasGeometry() and not feat.geometry().isEmpty():
                                        if extent.isEmpty():
                                            extent = feat.geometry().boundingBox()
                                        else:
                                            extent.combineExtentWith(feat.geometry().boundingBox())
                                        features_found += 1
                                        # Safety limit to prevent UI freeze
                                        if features_found >= MAX_EXTENT_FEATURES:
                                            logger.debug(f"_compute_zoom_extent_for_mode: Stopped at {MAX_EXTENT_FEATURES} features for extent")
                                            break
                            except Exception as e:
                                logger.warning(f"_compute_zoom_extent_for_mode: Error fetching custom features: {e}")

            if features_found > 0 and not extent.isEmpty():
                # Add small padding (10% of extent size, minimum 10 units)
                width_padding = max(extent.width() * 0.1, 10)
                height_padding = max(extent.height() * 0.1, 10)
                extent.grow(max(width_padding, height_padding))
                logger.debug(f"_compute_zoom_extent_for_mode: Computed extent from {features_found} features for mode '{self._dockwidget.current_exploring_groupbox}'")
                return extent
            else:
                # Fallback to filtered layer extent
                logger.debug(f"_compute_zoom_extent_for_mode: No features found for mode '{self._dockwidget.current_exploring_groupbox}', using filtered layer extent")
                return self._dockwidget.get_filtered_layer_extent(self._dockwidget.current_layer)

        except Exception as e:
            logger.warning(f"_compute_zoom_extent_for_mode error: {e}")
            return self._dockwidget.get_filtered_layer_extent(self._dockwidget.current_layer)

    def zooming_to_features(self, features, expression=None):
        """
        Zoom to provided features on the map canvas.

        Migrated from dockwidget - v4.0 Sprint 2 (controller architecture).
        """
        if not self._dockwidget.widgets_initialized or self._dockwidget.current_layer is None:
            return

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self._dockwidget.current_layer):
            if self._current_layer is not self._dockwidget.current_layer:
                self.set_layer(self._dockwidget.current_layer)
            return self._queue_remote_zoom(self._remote_zoom_request(features, expression))

        # v3.0.14: CRITICAL - Use centralized deletion check with full protection
        if self._dockwidget._is_layer_truly_deleted(self._dockwidget.current_layer):
            logger.debug("zooming_to_features: current_layer C++ object truly deleted")
            self._dockwidget.current_layer = None
            return

        # Import required QGIS modules
        from qgis.core import (
            QgsGeometry, QgsCoordinateTransform,
            QgsProject,
            QgsExpression, QgsFeatureRequest
        )
        from ...core.geometry.crs_utils import is_geographic_crs, get_optimal_metric_crs

        # DIAGNOSTIC: Log incoming features
        logger.info("🔍 zooming_to_features DIAGNOSTIC:")
        logger.info(f"   features count: {len(features) if features else 0}")
        logger.info(f"   expression: '{expression}'")
        if features and len(features) > 0:
            for i, f in enumerate(features[:3]):
                has_geom = f.hasGeometry() if hasattr(f, 'hasGeometry') else 'N/A'
                fid = f.id() if hasattr(f, 'id') else 'N/A'
                logger.info(f"   feature[{i}]: id={fid}, hasGeometry={has_geom}")
                if has_geom and f.hasGeometry():
                    geom = f.geometry()
                    logger.info(f"      geometry: type={geom.type()}, isEmpty={geom.isEmpty()}")

        # IMPROVED: If features list is empty but we have an expression, try to fetch features
        if (not features or not isinstance(features, list) or len(features) == 0) and expression:
            logger.debug(f"zooming_to_features: Empty features list, trying to fetch from expression: {expression}")
            try:
                qgs_expr = QgsExpression(expression)
                if qgs_expr.isValid():
                    request = QgsFeatureRequest(qgs_expr)
                    # PERFORMANCE FIX: Limit features fetched for zoom
                    request.setLimit(5000)  # Enough for zoom extent calculation
                    features = list(self._choice_layer().getFeatures(request))
                    logger.debug(f"zooming_to_features: Fetched {len(features)} features from expression")
            except Exception as e:
                logger.warning(f"zooming_to_features: Failed to fetch features from expression: {e}")

        # Safety check: ensure features is a list
        if not features or not isinstance(features, list) or len(features) == 0:
            # IMPROVED: Zoom to extent based on current exploring mode
            logger.debug("zooming_to_features: No features provided, computing extent based on mode")
            extent = self._compute_zoom_extent_for_mode()
            if extent and not extent.isEmpty():
                self._dockwidget.iface.mapCanvas().zoomToFeatureExtent(extent)
            else:
                logger.debug("zooming_to_features: Empty extent, using canvas refresh")
                self._dockwidget.iface.mapCanvas().refresh()
            return

        # CRITICAL FIX: For features without geometry, try to reload from layer
        features_with_geometry = []
        for feature in features:
            if feature.hasGeometry() and not feature.geometry().isEmpty():
                features_with_geometry.append(feature)
            else:
                # Try to reload feature with geometry from layer
                try:
                    reloaded = self._choice_layer().getFeature(feature.id())
                    if reloaded.isValid() and reloaded.hasGeometry() and not reloaded.geometry().isEmpty():
                        features_with_geometry.append(reloaded)
                        logger.debug(f"Reloaded feature {feature.id()} with geometry for zoom")
                    else:
                        logger.warning(f"Could not reload feature {feature.id()} with valid geometry")
                except Exception as e:
                    logger.warning(f"Error reloading feature {feature.id()}: {e}")

        logger.info(f"   features_with_geometry count: {len(features_with_geometry)}")

        if len(features_with_geometry) == 0:
            # IMPROVED: Zoom to extent based on current exploring mode
            logger.debug("zooming_to_features: No features have geometry, computing extent based on mode")
            extent = self._compute_zoom_extent_for_mode()
            if extent and not extent.isEmpty():
                self._dockwidget.iface.mapCanvas().zoomToFeatureExtent(extent)
            return

        if len(features_with_geometry) == 1:
            feature = features_with_geometry[0]
            # CRITICAL: Create a copy to avoid modifying the original geometry
            geom = QgsGeometry(feature.geometry())

            # Get CRS information
            layer_crs = self._dockwidget.current_layer.crs()
            canvas_crs = self._dockwidget.iface.mapCanvas().mapSettings().destinationCrs()

            # CRS detection via crs_utils
            is_geographic = is_geographic_crs(layer_crs)

            # CRITICAL: For geographic coordinates, switch to a metric CRS for buffer calculations
            # This ensures accurate buffer distances in meters instead of imprecise degrees
            if is_geographic:
                # Use optimal metric CRS (UTM or Web Mercator)
                metric_crs = get_optimal_metric_crs(
                    geometry=QgsGeometry.fromRect(geom.boundingBox()),
                    source_crs=layer_crs,
                )
                work_crs = metric_crs
                logger.debug(f"FilterMate: Using optimal metric CRS {metric_crs.authid()} for zoom buffer")

                to_metric = QgsCoordinateTransform(layer_crs, work_crs, QgsProject.instance())
                geom.transform(to_metric)
            else:
                # Already in projected coordinates, use layer CRS
                work_crs = layer_crs

            if str(feature.geometry().type()) == 'GeometryType.Point':
                # Points need a buffer since they have no bounding box
                # Configurable via APP.OPTIONS.EXPLORATION.point_buffer_distance_m
                try:
                    from ...config.config import ENV_VARS, _get_option_value
                    _exp_cfg = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('OPTIONS', {}).get('EXPLORATION', {})
                    buffer_distance = _get_option_value(_exp_cfg.get('point_buffer_distance_m'), 50)
                except (ImportError, AttributeError, TypeError):
                    buffer_distance = 50
                box = geom.buffer(buffer_distance, 5).boundingBox()
            else:
                # IMPROVED: For polygons/lines, zoom to the actual feature bounding box
                # with a small percentage-based padding for better visibility
                box = geom.boundingBox()
                if not box.isEmpty():
                    # Add 10% padding based on feature size (minimum 5 meters)
                    width_padding = max(box.width() * 0.1, 5)
                    height_padding = max(box.height() * 0.1, 5)
                    box.grow(max(width_padding, height_padding))
                else:
                    # Fallback for empty bounding box
                    box.grow(10)

            # Transform box to canvas CRS if needed
            if work_crs != canvas_crs:
                transform = QgsCoordinateTransform(work_crs, canvas_crs, QgsProject.instance())
                box = transform.transformBoundingBox(box)

            self._dockwidget.iface.mapCanvas().zoomToFeatureExtent(box)
        else:
            self._dockwidget.iface.mapCanvas().zoomToFeatureIds(self._dockwidget.current_layer, [feature.id() for feature in features_with_geometry])

        self._dockwidget.iface.mapCanvas().refresh()

    def _zoom_to_many(self, layer, ids) -> None:
        """``zoomToFeatureIds`` of the canvas, which reads each of them: a task finds the extent they take."""
        from ...adapters.modules.long_reads import geopackage, read_in
        from ...adapters.qgis.async_query import extent_of, submit_query
        dw, file = self._dockwidget, geopackage(layer)
        request = QgsFeatureRequest().setFilterFids(ids).setNoAttributes()

        def deliver(extent):
            if extent is None or dw.current_layer is not layer or layer.selectedFeatureIds() != ids:
                return
            canvas = dw.iface.mapCanvas()
            if extent.isEmpty():
                canvas.zoomToFeatureIds(layer, ids)
            else:
                canvas.zoomToFeatureExtent(canvas.mapSettings().layerExtentToOutputExtent(layer, extent))
            canvas.refresh()
        submit_query(self, '_zoom_query', layer, dw.tr("Loading zoom extent…"),
                     lambda task: read_in(task, request, extent_of, file), deliver, self._remote_loading, quiet=True)

    def _choice_layer(self):
        """The layer what is chosen is read from: the active one, or a copy of it without its filter while « Add »
        offers what that filter hides (ui/controllers/whole_choices.py)."""
        from .whole_choices import choice_layer
        return choice_layer(self._dockwidget, self._dockwidget.current_layer)

    def get_current_features(self, use_cache: bool = True):
        """
        Get the currently selected features based on the active exploring groupbox.

        v3.1 Sprint 6: Migrated from dockwidget to controller.

        This method retrieves features from the appropriate widget (single selection,
        multiple selection, or custom expression) and caches them for subsequent
        operations like flash, zoom, and identify.

        Args:
            use_cache: If True, return cached features if available (default: True).
                       Set to False to force refresh from widgets.

        Returns:
            tuple: (features, expression) where features is a list of QgsFeature
                   and expression is the QGIS expression string used for selection.
        """
        dw = self._dockwidget

        if not dw.widgets_initialized or dw.current_layer is None:
            logger.debug("get_current_features: widgets not initialized or no current layer")
            return [], ''

        # Use centralized deletion check
        if dw._is_layer_truly_deleted(dw.current_layer):
            logger.debug("get_current_features: current_layer C++ object truly deleted")
            dw.current_layer = None
            return [], ''

        layer_id = dw.current_layer.id()
        groupbox_type = dw.current_exploring_groupbox

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(dw.current_layer):
            return self._remote_features()

        # CACHE CHECK
        if use_cache and hasattr(dw, '_exploring_cache') and groupbox_type:
            cached = dw._exploring_cache.get(layer_id, groupbox_type)
            if cached:
                # Validate cache for custom_selection
                if groupbox_type == "custom_selection":
                    current_expr = dw.widgets["EXPLORING"]["CUSTOM_SELECTION_EXPRESSION"]["WIDGET"].expression()
                    cached_expr = cached.get('expression', '')
                    if current_expr != cached_expr:
                        logger.debug("get_current_features: CACHE STALE for custom_selection")
                        dw._exploring_cache.invalidate(layer_id, groupbox_type)
                    else:
                        logger.debug(f"get_current_features: CACHE HIT for {layer_id[:8]}.../{groupbox_type}")
                        return cached['features'], cached['expression'] or ''
                else:
                    logger.debug(f"get_current_features: CACHE HIT for {layer_id[:8]}.../{groupbox_type}")
                    return cached['features'], cached['expression'] or ''

        features = []
        expression = ''

        logger.debug(f"get_current_features: groupbox='{groupbox_type}', layer='{dw.current_layer.name()}', use_cache={use_cache}")

        if groupbox_type == "single_selection":
            features, expression = self._get_single_selection_features()
            logger.debug(f"  → single_selection returned {len(features)} features")
        elif groupbox_type == "multiple_selection":
            features, expression = self._get_multiple_selection_features()
        elif groupbox_type == "custom_selection":
            features, expression = self._get_custom_selection_features()
        else:
            logger.warning(f"get_current_features: Unknown groupbox '{groupbox_type}'")

        # Cache update
        if features and hasattr(dw, '_exploring_cache') and groupbox_type:
            dw._exploring_cache.put(layer_id, groupbox_type, features, expression)
            logger.debug(f"get_current_features: Cached {len(features)} features")

        return features, expression

    def _get_single_selection_features(self):
        """
        Handle single selection feature retrieval with recovery logic.

        FIX 2026-01-22: Prefer saved FID over widget.feature() when is_selecting is active.
        When user selects from canvas with IS_SELECTING active, the saved FID is authoritative.
        widget.feature() may return wrong feature if layer has a filter (subsetString)
        that excludes the actually selected feature.

        Strategy order:
        1. If is_selecting AND saved FID available → use saved FID (authoritative from canvas)
        2. Otherwise try widget.feature() (normal picker interaction)
        3. If widget feature invalid, try saved FID recovery
        4. Only if still invalid AND groupbox != single_selection, try QGIS canvas
        5. Return empty only if no feature available

        CRITICAL: Always reload feature from layer to ensure geometry is present.
        QgsFeaturePickerWidget.feature() often returns features without geometry.
        """
        dw = self._dockwidget
        widget = dw.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]

        # FIX 2026-01-22: Check if is_selecting is active - if so, saved FID is authoritative
        layer_props = dw.PROJECT_LAYERS.get(dw.current_layer.id(), {}) if dw.current_layer else {}
        is_selecting = layer_props.get("exploring", {}).get("is_selecting", False)
        # Also check button state (more reliable)
        btn_selecting = getattr(dw, 'pushButton_checkable_exploring_selecting', None)
        if btn_selecting:
            is_selecting = is_selecting or btn_selecting.isChecked()

        saved_fid = getattr(dw, '_last_single_selection_fid', None)
        saved_layer_id = getattr(dw, '_last_single_selection_layer_id', None)

        input_feature = None

        # FIX 2026-01-22: When is_selecting active AND saved FID matches current layer, use it first
        # This is the authoritative source from canvas selection
        if is_selecting and saved_fid is not None and dw.current_layer and saved_layer_id == dw.current_layer.id():
            try:
                input_feature = self._choice_layer().getFeature(saved_fid)
                if input_feature and input_feature.isValid():
                    logger.debug(f"_get_single_selection_features: Using saved FID {saved_fid} (is_selecting=True)")
                else:
                    input_feature = None
                    logger.debug(f"_get_single_selection_features: Saved FID {saved_fid} not found, falling back to widget")
            except Exception as e:
                logger.debug(f"_get_single_selection_features: Error loading saved FID: {e}")
                input_feature = None

        # If no feature from saved FID, use widget.feature()
        if input_feature is None:
            input_feature = widget.feature()

        logger.debug(f"_get_single_selection_features: input_feature = {input_feature}")
        logger.debug(f"  widget.layer() = {widget.layer().name() if widget.layer() else 'None'}")
        logger.debug(f"  current_exploring_groupbox = {dw.current_exploring_groupbox}")
        logger.debug(f"  is_selecting = {is_selecting}, saved_fid = {saved_fid}")

        # FIX v8: For single_selection mode, widget feature picker is THE source
        # Don't fall back to QGIS canvas - the picker IS the source
        is_single_selection_mode = (dw.current_exploring_groupbox == "single_selection")

        # Check if feature is valid
        if input_feature is None or (hasattr(input_feature, 'isValid') and not input_feature.isValid()):
            logger.debug("  Feature is None or invalid, trying recovery...")

            # Strategy 1: Try recovery from saved FID (always try this first)
            if (hasattr(dw, '_last_single_selection_fid')
                and dw._last_single_selection_fid is not None
                    and dw.current_layer.id() == getattr(dw, '_last_single_selection_layer_id', None)):
                try:
                    recovered = self._choice_layer().getFeature(dw._last_single_selection_fid)
                    if recovered.isValid() and recovered.hasGeometry():
                        logger.info(f"SINGLE_SELECTION: Recovered feature id={dw._last_single_selection_fid}")  # nosec B608
                        input_feature = recovered
                except Exception as e:
                    logger.warning(f"SINGLE_SELECTION: Recovery from saved FID failed: {e}")  # nosec B608

            # Strategy 2: Try QGIS canvas selection ONLY if NOT in single_selection mode
            # FIX v8: In single_selection mode, the feature picker IS the source of truth
            if (input_feature is None or not input_feature.isValid()) and not is_single_selection_mode:
                qgis_selected = dw.current_layer.selectedFeatures()
                if len(qgis_selected) == 1:
                    input_feature = qgis_selected[0]
                    dw._last_single_selection_fid = input_feature.id()
                    dw._last_single_selection_layer_id = dw.current_layer.id()
                    logger.info(f"SINGLE_SELECTION: Using QGIS selection feature id={input_feature.id()}")  # nosec B608
                elif len(qgis_selected) > 1:
                    # Multiple selected - use multiple selection mode
                    features, expression = self.get_exploring_features(qgis_selected, True)
                    dw._last_multiple_selection_fids = self._keys_of(qgis_selected)
                    dw._last_multiple_selection_layer_id = dw.current_layer.id()
                    return features, expression

            # FIX v8: If still no feature and in single_selection mode, return empty
            # This is intentional - user needs to select a feature in the picker
            if input_feature is None or not input_feature.isValid():
                logger.debug(f"SINGLE_SELECTION: No feature available (single_mode={is_single_selection_mode})")  # nosec B608
                return [], ''

        # CRITICAL FIX v6: Always reload feature from layer to ensure geometry
        if input_feature and input_feature.isValid():
            try:
                fid = input_feature.id()
                reloaded = self._choice_layer().getFeature(fid)
                if reloaded.isValid() and reloaded.hasGeometry():
                    logger.info(f"SINGLE_SELECTION: Reloaded feature id={fid} with geometry")  # nosec B608
                    # Save FID for future recovery
                    dw._last_single_selection_fid = fid
                    dw._last_single_selection_layer_id = dw.current_layer.id()
                    return [reloaded], ""
                else:
                    # FIX 2026-01-16: Feature has no geometry - construct ID-based expression directly
                    logger.warning(f"SINGLE_SELECTION: Reloaded feature {fid} has no geometry - using ID expression")  # nosec B608
                    dw._last_single_selection_fid = fid
                    dw._last_single_selection_layer_id = dw.current_layer.id()

                    # Get layer properties to find primary key
                    layer_props = dw.PROJECT_LAYERS.get(dw.current_layer.id(), {})
                    pk_name = layer_props.get("infos", {}).get("primary_key_name")

                    if pk_name:
                        # Try to get primary key value from feature
                        try:
                            pk_value = reloaded.attribute(pk_name)
                            # Quote string values (2026-10-17: quotes doubled by the key formatter)
                            from ...adapters.native_filter.choice import key_expression
                            expression = key_expression(pk_name, [pk_value], not isinstance(pk_value, str), single=True)
                            logger.info(f"SINGLE_SELECTION: Using PK expression: {expression}")  # nosec B608
                            return [reloaded], expression
                        except Exception as e:
                            logger.warning(f"Could not get PK value: {e}")

                    # Fallback to $id
                    from ...adapters.native_filter.choice import key_expression
                    expression = key_expression(None, [fid], True, single=True)
                    logger.info(f"SINGLE_SELECTION: Using $id fallback: {expression}")  # nosec B608
                    return [reloaded], expression
            except Exception as e:
                logger.warning(f"SINGLE_SELECTION: Could not reload feature: {e}")  # nosec B608

        # FIX 2026-01-15 v7: If we reach here, input_feature is invalid - return empty
        # This aligns with before_migration behavior that returned [], '' on invalid input
        if input_feature is None or not input_feature.isValid():
            logger.warning("SINGLE_SELECTION: No valid feature available - returning empty")  # nosec B608
            return [], ''

        logger.info(f"SINGLE_SELECTION valid feature: id={input_feature.id() if input_feature else 'None'}")  # nosec B608
        return self.get_exploring_features(input_feature, True)

    def _keys_of(self, features) -> list:
        """What the list of several features knows ``features`` by: their key, or their id in QGIS without one.

        Taken on the map as nothing was ticked, they were kept by their id in QGIS, then read by their key: the next
        Filter started from other features, on a layer where the two differ (26/12/2026)."""
        layer = self._dockwidget.current_layer
        name = self._dockwidget.PROJECT_LAYERS.get(layer.id(), {}).get("infos", {}).get("primary_key_name")
        index = layer.fields().indexOf(name) if name else -1
        keys = [feature.attribute(index) if index >= 0 else feature.id() for feature in features]
        return [key if isinstance(key, (int, float)) else str(key) for key in keys]  # as its rows (_row_from_feature)

    def _get_multiple_selection_features(self):
        """
        Handle multiple selection feature retrieval with recovery logic.

        FIX 2026-01-15 v7: Aligned with before_migration behavior:
        - Returns [], '' if no items found after all recovery attempts
        - Saves FIDs for future recovery
        """
        dw = self._dockwidget
        widget = dw.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]
        input_items = widget.checkedItems()

        logger.debug(f"MULTIPLE_SELECTION: widget.checkedItems() = {len(input_items) if input_items else 0}")  # nosec B608

        # Try recovery if no items
        if not input_items or len(input_items) == 0:
            if (hasattr(dw, '_last_multiple_selection_fids')
                and dw._last_multiple_selection_fids
                    and dw.current_layer.id() == getattr(dw, '_last_multiple_selection_layer_id', None)):
                try:
                    input_items = [[str(fid), fid, None, None] for fid in dw._last_multiple_selection_fids]
                    logger.info(f"MULTIPLE_SELECTION: Recovered {len(input_items)} items from saved FIDs")  # nosec B608
                except Exception as e:
                    logger.warning(f"MULTIPLE_SELECTION: Recovery failed: {e}")  # nosec B608
                    input_items = []

        # Try QGIS canvas selection as fallback
        if not input_items or len(input_items) == 0:
            qgis_selected = dw.current_layer.selectedFeatures()
            if len(qgis_selected) > 0:
                logger.info(f"MULTIPLE_SELECTION: Using {len(qgis_selected)} features from QGIS canvas")  # nosec B608
                features, expression = self.get_exploring_features(qgis_selected, True)
                dw._last_multiple_selection_fids = self._keys_of(qgis_selected)
                dw._last_multiple_selection_layer_id = dw.current_layer.id()
                return features, expression
            else:
                # FIX 2026-01-15 v7: Return empty if no items after all recovery attempts
                logger.debug("MULTIPLE_SELECTION: No items selected anywhere - returning empty")
                return [], ''

        # Save FIDs for future recovery (from before_migration pattern)
        if input_items and len(input_items) > 0:
            try:
                checked_fids = [item[1] for item in input_items if len(item) > 1]
                if checked_fids:
                    dw._last_multiple_selection_fids = checked_fids
                    dw._last_multiple_selection_layer_id = dw.current_layer.id()
            except (IndexError, TypeError):
                pass

        logger.debug(f"MULTIPLE_SELECTION: {len(input_items) if input_items else 0} checked items")  # nosec B608
        return self.get_exploring_features(input_items, True)

    def _get_custom_selection_features(self):
        """Handle custom expression feature retrieval."""
        dw = self._dockwidget
        from qgis.core import QgsExpression

        expression = dw.widgets["EXPLORING"]["CUSTOM_SELECTION_EXPRESSION"]["WIDGET"].expression()
        logger.info(f"CUSTOM_SELECTION expression: '{expression}'")  # nosec B608

        if not expression or not expression.strip():
            logger.warning("CUSTOM_SELECTION: Empty expression!")
            return [], ''

        # Validate expression
        qgs_expr = QgsExpression(expression)
        if qgs_expr.hasParserError():
            logger.warning(f"CUSTOM_SELECTION: Expression parse error: {qgs_expr.parserErrorString()}")  # nosec B608

        # Save expression to layer_props
        if dw.current_layer.id() in dw.PROJECT_LAYERS:
            dw.PROJECT_LAYERS[dw.current_layer.id()]["exploring"]["custom_selection_expression"] = expression

        # Process expression
        features, expression = dw.exploring_custom_selection()
        logger.info(f"CUSTOM_SELECTION: {len(features)} features")  # nosec B608

        return features, expression

    def get_exploring_features(self, input, identify_by_primary_key_name=False, custom_expression=None):
        """
        Transform input (QgsFeature, list of tuples, or custom expression) into features and expression.

        CRITICAL v4.1 (Jour 2): Adds feature reload protection to prevent C++ crashes when
        features are deleted between UI operations (especially for PostgreSQL layers >1000 features).

        PHASE 2 (v4.1.0-beta.2): Added exploring cache integration for improved performance.

        Args:
            input: QgsFeature, list of tuples [(display_val, pk_val), ...], or None
            identify_by_primary_key_name: If True, build expression from primary key
            custom_expression: Optional custom expression string

        Returns:
            tuple: (features list, expression string or None)
        """
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if self._dockwidget.current_layer is not None and not counts_cheaply(self._dockwidget.current_layer):
            return self._remote_features(input, custom_expression)

        # === PHASE 2: CACHE INTEGRATION ===
        # Try cache for custom expressions (most common case for repeated queries)
        if custom_expression is not None and custom_expression.strip():
            # FIX 2026-01-22: Skip non-filter expressions (field names, COALESCE, etc.)
            from ...infrastructure.utils import should_skip_expression_for_filtering

            should_skip, reason = should_skip_expression_for_filtering(custom_expression)
            if should_skip:
                logger.debug(f"get_exploring_features: Skipping non-filter expression - {reason}")
                return [], custom_expression.strip()

        # === END CACHE INTEGRATION ===

        features = []
        expression = None

        try:
            # Get layer properties - CRITICAL for all operations
            layer_props = self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]
        except (KeyError, AttributeError) as e:
            logger.error(f"Cannot get layer properties: {e}")
            return features, expression

        # CUSTOM EXPRESSION PATH
        if custom_expression is not None and custom_expression.strip():
            expression = custom_expression.strip()
            # Reload all features matching the custom expression
            try:
                from ...adapters.native_filter.choice import features_matching
                features = features_matching(self._choice_layer(), expression)
                logger.debug(f"Custom expression matched {len(features)} features")
            except Exception as e:
                logger.warning(f"Error evaluating custom expression '{expression}': {e}")
            return features, expression

        # SINGLE FEATURE INPUT PATH
        if isinstance(input, QgsFeature):
            if identify_by_primary_key_name is True:
                pk_name = layer_props["infos"].get("primary_key_name")

                if pk_name is None:
                    # FALLBACK: Use $id when no primary key available
                    feature_id = input.id()
                    from ...adapters.native_filter.choice import key_expression
                    expression = key_expression(None, [feature_id], True, single=True)
                    logger.debug(f"No primary_key_name, using $id fallback: {expression}")

                    # Reload feature from layer by ID for geometry
                    try:
                        reloaded_feature = self._choice_layer().getFeature(feature_id)
                        if reloaded_feature.isValid() and reloaded_feature.hasGeometry():
                            features = [reloaded_feature]
                            logger.debug(f"Reloaded feature {feature_id} with geometry")
                        else:
                            features = [input]
                            logger.warning(f"Could not reload feature {feature_id} with geometry")
                    except Exception as e:
                        logger.debug(f"Could not reload feature: {e}")
                        features = [input]
                    return features, expression

                # === CRITICAL FIX v4.1 (Jour 2): RELOAD FEATURE PROTECTION ===
                # BEFORE accessing input.attribute(), check if C++ object is still valid
                # This prevents crashes when features are deleted between UI operations
                try:
                    # Try to access feature ID first - will raise if C++ object deleted
                    _ = input.id()

                    # Preemptive reload for PostgreSQL layers with many features (high risk)
                    layer = self._dockwidget.current_layer
                    layer_feature_count = layer.featureCount() if layer.providerType() == 'postgres' else -1
                    if layer_feature_count > 1000:
                        # Always reload from database to get fresh C++ object
                        logger.debug(f"Proactive reload for PostgreSQL layer with {layer_feature_count} features")
                        reloaded = layer.getFeature(input.id())
                        if reloaded.isValid():
                            input = reloaded
                            logger.debug(f"Proactively reloaded feature {input.id()} from PostgreSQL")
                except (RuntimeError, AttributeError) as e:
                    # C++ object deleted - must reload from layer
                    logger.warning(f"Feature C++ object deleted, reloading from layer: {e}")
                    try:
                        reloaded = self._choice_layer().getFeature(input.id())
                        if reloaded.isValid():
                            input = reloaded
                            logger.info(f"Successfully reloaded deleted feature {input.id()}")
                        else:
                            logger.error(f"Could not reload feature {input.id()} - invalid")
                            return features, None
                    except Exception as reload_err:
                        logger.error(f"Fatal: Could not reload deleted feature: {reload_err}")
                        return features, None
                # === END RELOAD PROTECTION ===

                # Try to get the primary key value using multiple methods
                pk_value = None
                try:
                    # First try with attribute() method - NOW SAFE after reload protection
                    pk_value = input.attribute(pk_name)
                except (KeyError, IndexError):
                    try:
                        # Fallback to field index
                        fields = input.fields()
                        idx = fields.indexFromName(pk_name)
                        if idx >= 0:
                            pk_value = input.attributes()[idx]
                    except (AttributeError, IndexError, KeyError) as e:
                        logger.warning(f"Could not get primary key value for feature: {type(e).__name__}: {e}")
                        logger.debug(f"pk_name: {pk_name}, feature fields: {[f.name() for f in input.fields()]}")

                if pk_value is not None:
                    pk_is_numeric = layer_props["infos"].get("primary_key_is_numeric", False)
                    provider_type = layer_props["infos"].get("layer_provider_type", "")

                    # CRITICAL FIX: Field names must be quoted for QgsExpression to work
                    # This applies to ALL providers (PostgreSQL, OGR, Spatialite)
                    # UUID FIX v4.0: Convert pk_value to string explicitly for non-numeric types
                    # Note: filter_task.py handles qualified names for PostgreSQL subsetString separately
                    # 2026-10-17: the shared key formatter (QGIS expression literal, never a raw text value)
                    from ...adapters.native_filter.choice import key_expression
                    expression = key_expression(pk_name, [pk_value], pk_is_numeric is True, single=True)
                    logger.debug(f"Generated expression for {provider_type}: {expression}")

                    # CRITICAL: Also reload feature to ensure geometry is available for zoom
                    try:
                        reloaded_feature = self._choice_layer().getFeature(input.id())
                        if reloaded_feature.isValid() and reloaded_feature.hasGeometry():
                            features = [reloaded_feature]
                            logger.debug(f"Reloaded feature {input.id()} with geometry")
                        else:
                            features = [input]
                    except Exception as e:
                        logger.debug(f"Could not reload feature: {e}")
                        features = [input]
                else:
                    # UNIVERSAL FALLBACK: If we can't get the primary key value, use $id
                    feature_id = input.id()

                    # Use $id as universal fallback - works for all providers
                    from ...adapters.native_filter.choice import key_expression
                    expression = key_expression(None, [feature_id], True, single=True)
                    logger.debug(f"pk_value not found, using universal $id fallback: {expression}")

                    # Reload feature from layer by ID for geometry
                    try:
                        reloaded_feature = self._choice_layer().getFeature(input.id())
                        if reloaded_feature.isValid() and reloaded_feature.hasGeometry():
                            features = [reloaded_feature]
                        else:
                            features = [input]
                    except (RuntimeError, KeyError, AttributeError) as e:
                        features = [input]
                        logger.debug(f"Error reloading feature: {e}")
                    logger.debug(f"Could not access primary key '{pk_name}' in feature. "
                                f"Available fields: {[f.name() for f in input.fields()]}. Using $id fallback.")
            else:
                # CRITICAL: Reload feature from layer to ensure geometry is loaded
                # QgsFeaturePickerWidget.featureChanged may emit features without geometry
                try:
                    reloaded_feature = self._choice_layer().getFeature(input.id())
                    if reloaded_feature.isValid() and reloaded_feature.hasGeometry():
                        features = [reloaded_feature]
                        logger.debug(f"Reloaded feature {input.id()} with geometry for tracking")
                    else:
                        features = [input]
                except Exception as e:
                    logger.debug(f"Could not reload feature {input.id()}: {e}")
                    features = [input]

        # MULTIPLE FEATURES INPUT PATH (list of tuples)
        elif isinstance(input, list):
            if len(input) == 0 and custom_expression is None:
                return features, expression

            if identify_by_primary_key_name is True:
                # FALLBACK FIX: Safely get primary key with fallback to feature ID ($id)
                pk_name = layer_props["infos"].get("primary_key_name")
                pk_is_numeric = layer_props["infos"].get("primary_key_is_numeric", True)
                provider_type = layer_props["infos"].get("layer_provider_type", "")
                # 2026-10-17: a key that is no field of the layer is the QGIS feature id
                # (filtermate_core.domain.stable_key: 'fid' of a Shapefile / web layer without a unique key)
                try:
                    if pk_name and self._dockwidget.current_layer.fields().indexOf(pk_name) < 0:
                        pk_name = None
                except (RuntimeError, AttributeError):
                    pass

                if pk_name is None:
                    # FALLBACK: Use feature IDs directly when no primary key is available
                    # input format from CustomCheckableFeatureComboBox: [(display_value, pk_value, ...), ...]
                    # When pk_name is None, feat[1] may be the feature id
                    logger.debug("No primary_key_name available for list input, using $id fallback")
                    try:
                        # Try to extract feature IDs from input
                        # Format depends on how the list was built
                        feature_ids = []
                        for feat in input:
                            if isinstance(feat, (list, tuple)) and len(feat) > 1:
                                # Assume feat[1] contains an ID-like value
                                feature_ids.append(str(feat[1]))
                            elif isinstance(feat, QgsFeature):
                                feature_ids.append(str(feat.id()))

                        if feature_ids:
                            from ...adapters.native_filter.choice import key_expression
                            expression = key_expression(None, feature_ids, True)
                            logger.debug(f"Generated $id fallback expression: {expression}")
                    except Exception as e:
                        logger.warning(f"Could not generate fallback expression for list: {e}")
                        # Return features directly without expression if we can't build one
                        for feat in input:
                            if isinstance(feat, QgsFeature):
                                features.append(feat)
                        return features, None
                else:
                    # CRITICAL FIX: Field names must be quoted for QgsExpression to work
                    # Build IN expression for multiple features
                    pk_values_list = []
                    for feat in input:
                        try:
                            if isinstance(feat, (list, tuple)) and len(feat) > 1:
                                pk_value = feat[1]  # Extract pk_value from tuple
                            elif isinstance(feat, QgsFeature):
                                pk_value = feat.attribute(pk_name)
                            else:
                                continue
                            pk_values_list.append(pk_value)
                        except (KeyError, IndexError, AttributeError) as e:
                            logger.debug(f"Could not extract pk_value from feature: {e}")
                            continue

                    if pk_values_list:
                        # 2026-10-17: the key-list bounds of the source (filtermate_core.domain.source_capability):
                        # a web service gets at most key_list_limit keys (the expression becomes its
                        # subset), Oracle IN lists hold at most 1000 literals.
                        try:
                            from ...filtermate_core.domain.source_capability import classify_layer
                        except ImportError:  # loaded outside the plugin package (unit tests)
                            from filtermate_core.domain.source_capability import classify_layer
                        capability = classify_layer(self._dockwidget.current_layer)
                        limit = capability.key_list_limit if capability.is_remote_service else None
                        if limit and len(pk_values_list) > limit:
                            from ...infrastructure.feedback import show_warning
                            from qgis.PyQt.QtCore import QCoreApplication
                            show_warning(QCoreApplication.translate(
                                "ExploringController",
                                "{0} features selected, more than the {1} a web service can be sent: "
                                "narrow the selection or use an attribute filter."
                            ).format(len(pk_values_list), limit))
                            return features, None
                        # The values formatted by the shared key formatter (2026-10-17), the lists bounded
                        from ...adapters.native_filter.choice import key_expression
                        expression = key_expression(pk_name, pk_values_list, bool(pk_is_numeric),
                                                    in_list_max=capability.in_list_max)
                        logger.debug(f"Generated IN expression for {len(pk_values_list)} features")
                    else:
                        logger.warning("Could not build expression from list - no valid pk_values")
                        return features, None

                # Reload all matching features from layer
                if expression:
                    try:
                        from ...adapters.native_filter.choice import features_matching
                        features = features_matching(self._choice_layer(), expression, pk_name,
                                                     feature_ids if pk_name is None else pk_values_list)
                        logger.debug(f"Reloaded {len(features)} features from expression")
                    except Exception as e:
                        logger.warning(f"Could not reload features from expression: {e}")
            else:
                # Direct feature list without expression
                for feat in input:
                    if isinstance(feat, QgsFeature):
                        features.append(feat)

        # === PHASE 2: CACHE STORAGE ===
        # Cache custom expression results for future reuse
        # === END CACHE STORAGE ===

        return features, expression

    def get_exploring_features_async(
        self,
        expression: str,
        on_complete: callable,
        on_error: callable = None
    ):
        """
        Asynchronously evaluate expression for large layers.

        PERFORMANCE (v4.1.0-beta.2 restoration): Prevents UI freeze on >10k features.
        Uses ExpressionEvaluationTask (QgsTask) for background processing.

        Args:
            expression: QGIS expression to evaluate
            on_complete: Callback(features: List) when done
            on_error: Callback(error: str) on failure (optional)

        Example:
            >>> def handle_result(features):
            ...     print(f"Got {len(features)} features")
            >>>
            >>> controller.get_exploring_features_async(
            ...     expression='"population" > 10000',
            ...     on_complete=handle_result
            ... )
        """
        from ...core.tasks import get_expression_manager

        if not self.current_layer:
            logger.warning("Async evaluation: No current layer")
            if on_error:
                on_error("No current layer")
            return

        def _on_complete_wrapper(features, _expression, _layer_id):
            logger.info(f"Async evaluation complete: {len(features)} features")
            on_complete(features)

        def _on_error_wrapper(error_msg, _layer_id):
            logger.error(f"Async evaluation failed: {error_msg}")
            if on_error:
                on_error(error_msg)

        get_expression_manager().evaluate(
            layer=self.current_layer,
            expression=expression,
            on_complete=_on_complete_wrapper,
            on_error=_on_error_wrapper,
            description=f"Evaluating expression ({len(expression)} chars)",
        )
        logger.info(f"Async evaluation started for layer {self.current_layer.name()}")

    def single_selection_emptied(self):
        """The single picker shows the empty row of its list: the feature that was chosen there no longer is.

        2026-12-08: the feature saved to survive a reload of the widgets was kept, and read as the choice
        of an empty picker by zoom, identify, filter and the reload that follows a filter.

        The empty choice is handled as any other (the selection of the map follows it) only when a feature
        was chosen: QGIS selects the empty row by itself when it first reads a list, which is no gesture.
        """
        dw = self._dockwidget
        layer = dw.current_layer
        if layer is None:
            return []
        chosen = (getattr(dw, '_last_single_selection_fid', None) is not None
                  and getattr(dw, '_last_single_selection_layer_id', None) == layer.id())
        if chosen:
            dw._last_single_selection_fid = None
            dw._last_single_selection_layer_id = None
        cache = getattr(dw, '_exploring_cache', None)
        if cache is not None:  # here too: exploring_features_changed drops an empty choice after a sync
            cache.invalidate(layer.id(), 'single_selection')
        if not chosen or dw.current_exploring_groupbox != 'single_selection':
            return []
        return self.exploring_features_changed([])

    def exploring_features_changed(self, input=[], identify_by_primary_key_name=False, custom_expression=None, preserve_filter_if_empty=False):
        """
        Handle feature selection changes in exploration widgets.

        NOTE: This function no longer automatically applies or clears layer filters.
        Filters are only applied via pushbutton actions (Filter, Unfilter, Reset).
        This function only handles feature selection, tracking (zoom), and expression storage.

        Args:
            input: Features or feature list to process
            identify_by_primary_key_name: Use primary key for identification
            custom_expression: Custom filter expression
            preserve_filter_if_empty: DEPRECATED - no longer needed since filters aren't auto-applied
        """
        # FIX 2026-01-18 v10: Enhanced logging to trace the issue
        input_info = f"type={type(input).__name__}, len={len(input) if hasattr(input, '__len__') else 'N/A'}"
        logger.info(f"🎯 exploring_features_changed CALLED: {input_info}, syncing={getattr(self._dockwidget, '_syncing_from_qgis', False)}")

        # FIX 2026-01-18 v5: Skip if we're syncing from QGIS canvas selection
        # This prevents feedback loops where QGIS selection → widget sync → exploring_features_changed
        # → which could reset or interfere with the sync operation
        if getattr(self._dockwidget, '_syncing_from_qgis', False):
            logger.info("exploring_features_changed: SKIPPED (syncing from QGIS)")
            return []

        # FIX 2026-01-19: Skip if we're already configuring a groupbox (prevent recursion)
        # This prevents the feedback loop where:
        # click checkbox → _emit_checked_items_update → exploring_features_changed
        # → handle_exploring_features_result → _configure_multiple_selection_groupbox → exploring_features_changed
        if getattr(self._dockwidget, '_configuring_groupbox', False):
            logger.debug("exploring_features_changed: SKIPPED (_configuring_groupbox=True)")
            return []

        # 2026-12-26: a feature alone comes from the list of one feature, which chooses only while its group is in use.
        # Any property changed connects its signal here, without the delay that knew it (2026-11-22,
        # _execute_debounced_feature_change): read again as the ticked rows change, it took their place on the map.
        if (isinstance(input, QgsFeature)
                and self._dockwidget.current_exploring_groupbox in ('multiple_selection', 'custom_selection')):
            return []

        # FIX 2026-01-18 v14: Check sync protection timestamp
        # After QGIS sync completes, there's a protection window to prevent immediate signals from clearing the list
        import time
        sync_protection_until = getattr(self._dockwidget, '_sync_protection_until', 0)
        if sync_protection_until > time.time():
            # During protection window, only skip if input is empty (would clear the selection)
            if not input or (hasattr(input, '__len__') and len(input) == 0):
                logger.info(f"exploring_features_changed: SKIPPED empty input during sync protection (until {sync_protection_until:.2f}, now {time.time():.2f})")
                return []
            else:
                logger.info(f"exploring_features_changed: Processing non-empty input during sync protection ({len(input) if hasattr(input, '__len__') else 'N/A'} items)")

        if self._dockwidget.widgets_initialized is True and self._dockwidget.current_layer is not None and isinstance(self._dockwidget.current_layer, QgsVectorLayer):

            # CACHE INVALIDATION: Selection is changing, invalidate cache for current groupbox
            # This ensures that subsequent flash/zoom operations use fresh data
            if hasattr(self._dockwidget, '_exploring_cache') and self._dockwidget.current_exploring_groupbox:
                layer_id = self._dockwidget.current_layer.id()
                self._dockwidget._exploring_cache.invalidate(layer_id, self._dockwidget.current_exploring_groupbox)
                logger.debug(f"exploring_features_changed: Invalidated cache for {layer_id[:8]}.../{self._dockwidget.current_exploring_groupbox}")

            # v2.9.20: Save FID for single_selection mode to allow recovery after layer refresh
            # This is critical because QgsFeaturePickerWidget can lose its selection after
            # layer operations (filter/unfilter), causing FALLBACK MODE to use all features
            if self._dockwidget.current_exploring_groupbox == "single_selection" and isinstance(input, QgsFeature):
                if input.isValid() and input.id() is not None:
                    self._dockwidget._last_single_selection_fid = input.id()
                    self._dockwidget._last_single_selection_layer_id = self._dockwidget.current_layer.id()
                    logger.debug(f"exploring_features_changed: Saved single_selection FID={input.id()} for layer {self._dockwidget.current_layer.name()}")

            # v2.9.29: Save FIDs for multiple_selection mode to allow recovery after layer refresh
            # This is critical for multi-step additive filtering where the widget is refreshed
            # after the first filter, causing checked items to be lost.
            elif self._dockwidget.current_exploring_groupbox == "multiple_selection" and isinstance(input, list):
                if len(input) > 0:
                    # Input is list of [[display, pk, ...], ...] from updatingCheckedItemList signal
                    try:
                        # Extract PK values (index 1) from input items
                        checked_fids = [item[1] for item in input if len(item) > 1]
                        if checked_fids:
                            self._dockwidget._last_multiple_selection_fids = checked_fids
                            self._dockwidget._last_multiple_selection_layer_id = self._dockwidget.current_layer.id()
                            logger.debug(f"exploring_features_changed: Saved {len(checked_fids)} multiple_selection FIDs for layer {self._dockwidget.current_layer.name()}")
                    except (IndexError, TypeError) as e:
                        logger.debug(f"exploring_features_changed: Could not extract FIDs from input: {e}")
                else:
                    # 2026-12-08: an empty list is the user's: the last row unticked, De-select All.
                    # The widget never announces the lists it empties itself (reload, sync from the
                    # map, setCheckedFeatureIds without signal), and the empty lists of a sync are
                    # dropped above. Kept, the saved ids were read as the choice of an empty list:
                    # zoom, identify and filter went to the unticked features, the reload ticked them again.
                    self._dockwidget._last_multiple_selection_fids = None
                    self._dockwidget._last_multiple_selection_layer_id = None
                    logger.debug("exploring_features_changed: Cleared the saved multiple_selection FIDs (list emptied)")

            # Update buffer validation when source features/layer changes
            try:
                self._dockwidget._update_buffer_validation()
            except Exception as e:
                logger.debug(f"Could not update buffer validation: {e}")

            # v3.0.14: CRITICAL - Use centralized deletion check with full protection
            if self._dockwidget._is_layer_truly_deleted(self._dockwidget.current_layer):
                logger.debug("exploring_features_changed: current_layer C++ object truly deleted")
                self._dockwidget.current_layer = None
                return []

            # Guard: Check if current_layer is in PROJECT_LAYERS
            if self._dockwidget.current_layer.id() not in self._dockwidget.PROJECT_LAYERS:
                logger.warning(f"exploring_features_changed: Layer {self._dockwidget.current_layer.name()} not in PROJECT_LAYERS")
                return []

            layer_props = self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]
            from ...adapters.qgis.source_capability_probe import counts_cheaply
            if not counts_cheaply(self._dockwidget.current_layer):
                cached_features, cached_expression = self._remote_features(input, custom_expression)
                # A read in progress delivers itself; a refused selection leaves the current one
                # untouched. A final result, even empty, is handled as for a local layer.
                if self._remote_selection_waiting or self._remote_selection_refused:
                    return []
                return self.handle_exploring_features_result(
                    cached_features, cached_expression, layer_props, identify_by_primary_key_name)
            features, expression = self.get_exploring_features(input, identify_by_primary_key_name, custom_expression)

            # PERFORMANCE (v2.5.10): Handle async evaluation for large layers with custom expressions
            # When get_exploring_features returns empty features but valid expression for large layers,
            # it means we should use async evaluation to prevent UI freeze
            if (len(features) == 0 and expression is not None
                and custom_expression is not None
                    and self._dockwidget.should_use_async_expression(custom_expression)):

                logger.info("exploring_features_changed: Using async evaluation for large layer")

                # Define callback to continue processing after async evaluation
                def _on_async_complete(async_features, async_expression, layer_id):
                    """Process features after async evaluation completes."""
                    if layer_id != self._dockwidget.current_layer.id():
                        logger.debug("Async evaluation completed for different layer, ignoring")
                        return

                    # v3.1 Sprint 8: Use controller method instead of dockwidget
                    self.handle_exploring_features_result(
                        async_features,
                        async_expression,
                        layer_props,
                        identify_by_primary_key_name
                    )

                def _on_async_error(error_msg, layer_id):
                    """Handle async evaluation errors."""
                    show_warning(
                        self._dockwidget.tr("Error evaluating expression: {0}").format(error_msg),
                        self._dockwidget.tr("Expression Evaluation")
                    )

                # Start async evaluation
                self._dockwidget.get_exploring_features_async(
                    expression=expression,
                    on_complete=_on_async_complete,
                    on_error=_on_async_error
                )

                # Store expression even though features aren't loaded yet
                if expression:
                    layer_props["filtering"]["current_filter_expression"] = expression

                return []  # Features will be processed in callback

            # Normal synchronous flow for smaller layers or non-custom expressions
            # Process results directly
            return self.handle_exploring_features_result(
                features, expression, layer_props, identify_by_primary_key_name
            )

        return []

    def handle_exploring_features_result(
        self,
        features,
        expression,
        layer_props,
        identify_by_primary_key_name=False
    ):
        """
        Handle the result of get_exploring_features (sync or async).

        v3.1 Sprint 8: Migrated from dockwidget._handle_exploring_features_result.
        FIX 2026-01-15 v5: Added auto-switch groupbox based on feature count.

        This method processes the features and expression returned by get_exploring_features,
        handling selection, tracking, and expression storage.

        Args:
            features: List of QgsFeature objects
            expression: Filter expression string
            layer_props: Layer properties dict from PROJECT_LAYERS
            identify_by_primary_key_name: Whether primary key was used

        Returns:
            List of features processed
        """
        dw = self._dockwidget

        if not dw.widgets_initialized or dw.current_layer is None:
            return []

        # FIX 2026-01-15 v5: Auto-switch groupbox based on feature count when is_selecting is active
        # This ensures the correct groupbox is shown when user selects from widgets
        feature_count = len(features)
        current_groupbox = dw.current_exploring_groupbox
        self._note_selection_for_strip(feature_count, current_groupbox)
        is_selecting_from_button = dw.pushButton_checkable_exploring_selecting.isChecked() if hasattr(dw, 'pushButton_checkable_exploring_selecting') else False

        if not getattr(dw, '_syncing_from_qgis', False):
            target = group_for_count(current_groupbox, feature_count)
            if target != current_groupbox:
                logger.info(f"handle_exploring_features_result: {feature_count} features from the widgets, "
                            f"{current_groupbox} -> {target}")
                held, dw._configuring_groupbox = getattr(dw, '_configuring_groupbox', False), True
                try:  # the group opens for these features: it does not announce what was ticked there before
                    dw._force_exploring_groupbox_exclusive(target)
                    self._configure_groupbox(target)
                except Exception as e:
                    logger.warning(f"Auto-switch to {target} failed: {e}")
                finally:
                    dw._configuring_groupbox = held

        # Link widgets if is_linking is enabled
        if layer_props.get("exploring", {}).get("is_linking", False):
            single_widget = dw.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
            multiple_widget = dw.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]

            with SignalBlocker(single_widget, multiple_widget):
                self.exploring_link_widgets()

        # Store expression for filter task
        if expression is not None and expression != '':
            layer_props["filtering"]["current_filter_expression"] = expression
            logger.debug(f"handle_exploring_features_result: Stored expression: {expression[:60]}...")

        if len(features) == 0:
            logger.debug("handle_exploring_features_result: No features to process")
            # Clear selection if is_selecting is active
            if layer_props.get("exploring", {}).get("is_selecting", False) and self._has_the_map():
                if not getattr(dw, '_syncing_from_qgis', False):
                    dw.current_layer.removeSelection()  # announced: the canvas draws the layer again
            return []

        # Sync QGIS selection when is_selecting is active
        # FIX v4: Trust BUTTON state over PROJECT_LAYERS to handle desync
        is_selecting_from_props = layer_props.get("exploring", {}).get("is_selecting", False)
        is_selecting = is_selecting_from_props or is_selecting_from_button

        if is_selecting and self._has_the_map():
            if not getattr(dw, '_syncing_from_qgis', False):
                # FIX 2026-01-19 v4: Block selectionChanged signal during our selection update
                # This prevents feedback loop where select() triggers selectionChanged
                # which then resets the checkboxes via _sync_widgets_from_qgis_selection
                try:
                    select_quietly(dw.current_layer, [f.id() for f in features])
                    logger.debug(f"handle_exploring_features_result: Synced QGIS selection ({len(features)} features)")
                except Exception as e:
                    logger.warning(f"handle_exploring_features_result: Error syncing selection: {e}")

        # FIX v4: Zoom if is_tracking is active - trust BUTTON state over PROJECT_LAYERS
        is_tracking_from_props = layer_props.get("exploring", {}).get("is_tracking", False)
        is_tracking_from_button = dw.pushButton_checkable_exploring_tracking.isChecked() if hasattr(dw, 'pushButton_checkable_exploring_tracking') else False
        is_tracking = is_tracking_from_props or is_tracking_from_button

        if is_tracking:
            # FIX 2026-02-18: Skip tracking zoom during post-filter widget reload.
            # _handle_auto_zoom already zoomed to the correct filtered extent.
            # Without this guard, widget reload triggers exploring_features_changed with
            # partial data (often 1 feature), overriding the correct auto-zoom.
            if getattr(dw, '_suppress_tracking_zoom', False):
                logger.info(f"handle_exploring_features_result: SKIPPED tracking zoom ({len(features)} features) - post-filter auto-zoom already done")
            else:
                logger.info(f"handle_exploring_features_result: TRACKING {len(features)} features (props={is_tracking_from_props}, btn={is_tracking_from_button})")
                self.zooming_to_features(features)

        # Update button states
        dw._update_exploring_buttons_state()

        return features

    def _has_the_map(self):
        """Whether EXPLORING may change what is selected on the map (ui/layout/native_duo.py, ``selects``)."""
        native = getattr(self._dockwidget, '_fm_native', None)
        return native is None or bool(native.selects() and not native.expression_selects())

    def _note_selection_for_strip(self, feature_count, groupbox):
        """FilterMate 5: tell the selection strip above FILTERING how many features EXPLORING hands over."""
        integration = getattr(self._dockwidget, '_controller_integration', None)
        coverage = getattr(integration, 'coverage_controller', None) if integration is not None else None
        if coverage is None:
            return
        try:
            coverage.note_exploring_selection(self._dockwidget.current_layer.id(), groupbox or '', feature_count)
        except Exception as e:
            logger.debug(f"selection strip not updated: {e}")

    def _multiple_filter(self, multiple_widget):
        """The filter expression the multiple selection list of the current layer holds ('' without one)."""
        layer = self._dockwidget.current_layer
        lists = getattr(multiple_widget, 'list_widgets', {}) or {}
        if layer is None or layer.id() not in lists:
            return ''
        try:
            return lists[layer.id()].getFilterExpression() or ''
        except (RuntimeError, AttributeError):
            return ''

    def _expression_of_rows(self, multiple_widget, rows):
        """``(expression, how many)``: what keeps the list of one feature to ``rows`` of the other list, and how many
        of them the filter of the layer lets it offer (2 stands for more). 0 when that is not known, None while a task
        reads it (``_link_read``).

        Nothing is read of a web service here: ``get_exploring_features`` reads one in a task, whose answer is taken for
        the choice made in the group in use. With several rows ticked, « One » closed again as it opened."""
        from ...adapters.modules.long_reads import long_file
        from ...adapters.native_filter.choice import keys_let_through, let_through_apart
        from ...adapters.qgis.source_capability_probe import capability_for_layer, counts_cheaply
        layer = self._dockwidget.current_layer
        if counts_cheaply(layer):
            try:
                read = self._choice_layer()
                infos, keys = self._dockwidget.PROJECT_LAYERS[layer.id()]["infos"], [row[1] for row in rows]
                if long_file(read) is None:
                    return keys_let_through(read, infos, keys)
                expression, count = let_through_apart(read, infos, keys)
                return expression, self._link_read(read, ("shown", expression), lambda task: count(task.features), 0)
            except Exception as error:
                logger.warning(f"exploring_link_widgets: the rows could not be read: {error}")
                return None, 0
        capability = capability_for_layer(layer)
        limit = capability.key_list_limit if capability is not None and capability.is_remote_service else None
        offered = multiple_widget.letThrough(rows)
        if not offered or (limit is not None and len(rows) > limit):
            return None, 0
        _request, expression = self._remote_selection_plan(layer, rows)
        return (expression, offered) if expression else (None, 0)

    def _chosen_apart(self, rows):
        """Whether the feature kept as the choice of « One » is none of ``rows``, ticked in the other list; None while a
        task reads it (``_link_read``). Of a web service, nothing is read: it is the one « One » shows, or it is not
        known."""
        from ...adapters.modules.long_reads import long_file
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        dw = self._dockwidget
        layer, kept = dw.current_layer, getattr(dw, '_last_single_selection_fid', None)
        if kept is None or getattr(dw, '_last_single_selection_layer_id', None) != layer.id():
            return False
        key = layer.fields().indexOf(dw.PROJECT_LAYERS[layer.id()]["infos"].get("primary_key_name") or "")
        ticked = tuple(str(row[1]) for row in rows)

        def apart(feature):
            if feature is None or not feature.isValid() or feature.id() != kept:
                return False
            return str(feature.attribute(key) if key >= 0 else kept) not in ticked
        if not counts_cheaply(layer):
            return apart(dw.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"].feature())
        read = self._choice_layer()
        if long_file(read) is None:
            return apart(read.getFeature(kept))
        request = QgsFeatureRequest().setFilterFid(kept)
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        request.setSubsetOfAttributes([key] if key >= 0 else [])
        return self._link_read(read, ("apart", kept, key, ticked),
                               lambda task: apart(next(task.features(request), None)), False)

    def _link_read(self, layer, asked, compute, unread):
        """What ``compute(task)`` reads of ``layer``, a ``long_file``, for the link of the two lists, in a task: after each
        filter QGIS opens it again, then goes through it to find one feature, 1.3 s in a row on the thread of the
        interface for 300,000 places of a GeoJSON (2026-12-29).

        Args:
            asked: What it depends on, besides ``layer`` as it is now.
            unread: What stands for it when it could not be read.

        Returns:
            None while it is being read: the lists are linked again once it is over (``_link_again``).
        """
        from ...adapters.modules.long_reads import LongReads, Unread, Waits, long_file, opening
        edits = layer.undoStack()
        asked = (layer.id(), layer.subsetString() or "", long_file(layer), edits.index(), edits.count(), *asked)
        if asked in self._link_known:
            return self._link_known[asked]
        if self._link_reads is None:
            self._link_reads = LongReads(self._link_again)

        def read(task):
            with opening(task):
                return compute(task)
        try:
            found = self._link_reads.read(asked, layer, read)
        except Waits:
            return None
        except Unread:
            return unread
        self._link_reads.settle()
        while len(self._link_known) >= MOST_LINKS_KNOWN:
            del self._link_known[next(iter(self._link_known))]
        self._link_known[asked] = found
        return found

    def _link_again(self):
        """A reading of the link is over: the lists follow what it says, « Several » too (``WholeChoices.follow``)."""
        from .whole_choices import whole_choices
        whole = whole_choices(self._dockwidget)
        if whole is not None:
            whole.schedule()

    def exploring_link_widgets(self, expression=None, change_source=None):
        """
        Link single and multiple selection widgets based on IS_LINKING state.

        Args:
            expression: Optional filter expression to apply to single selection widget
            change_source: Optional source of the change ("single_selection", "multiple_selection")
                          Used for bidirectional display expression synchronization
        """
        if self._dockwidget.widgets_initialized and self._dockwidget.current_layer is not None:

            # CRITICAL: Verify layer exists in PROJECT_LAYERS before access
            if self._dockwidget.current_layer.id() not in self._dockwidget.PROJECT_LAYERS:
                logger.debug(f"exploring_link_widgets: Layer {self._dockwidget.current_layer.name()} not in PROJECT_LAYERS")
                return

            layer_props = self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]
            custom_filter = None

            # Ensure is_linking property exists (backward compatibility)
            if "is_linking" not in layer_props["exploring"]:
                from ...config.config import _get_option_value
                default_is_linking = _get_option_value(
                    self._dockwidget.project_props.get("OPTIONS", {}).get("LAYERS", {}).get("DEFAULT_IS_LINKING"), True)
                layer_props["exploring"]["is_linking"] = default_is_linking

            # Helper function to set filter expression only if it changed
            def _safe_set_single_filter(new_filter):
                """Set filter expression on single selection widget only if changed."""
                single_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
                current_filter = single_widget.filterExpression() if hasattr(single_widget, 'filterExpression') else ''
                new_filter = new_filter or ''
                current_filter = current_filter or ''
                if new_filter.strip() != current_filter.strip():
                    logger.debug(f"exploring_link_widgets: Updating single selection filter: '{current_filter[:30]}' -> '{new_filter[:30]}'")
                    single_widget.setFilterExpression(new_filter)
                    return True
                return False

            if layer_props["exploring"]["is_linking"]:
                # 2026-11-24, asked: a custom expression entered filters both lists, whatever group is in use, and
                # the features checked in the multiple list are all the single list shows, within that expression.
                # A field alone is what the custom expression holds by default: no filter then. An expression being
                # typed that does not parse leaves the lists as they are.
                multiple_widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]
                custom_text = (layer_props["exploring"].get("custom_selection_expression") or "").strip()
                custom_expression = QgsExpression(custom_text)
                custom_invalid = bool(custom_text) and not custom_expression.isValid()
                if custom_text and not custom_invalid and not custom_expression.isField():
                    custom_filter = custom_text
                if custom_filter is not None:
                    multiple_widget.setFilterExpression(custom_filter, layer_props)
                elif not custom_invalid and self._multiple_filter(multiple_widget):
                    multiple_widget.setFilterExpression('', layer_props)

                try:
                    from ...filtermate_core.filter.expression_combiner import closable
                except ImportError:  # loaded outside the plugin package (unit tests)
                    from filtermate_core.filter.expression_combiner import closable

                def _within_custom(other):
                    return f"({closable(custom_filter)}) AND ({closable(other)})" if custom_filter is not None else other

                checked = multiple_widget.stillTicked()
                if expression is not None:
                    _safe_set_single_filter(_within_custom(expression) if expression else custom_filter)
                elif checked is not False:
                    checked_expression, offered = self._expression_of_rows(multiple_widget, checked)
                    if offered is None:
                        pass  # « One » is left as it is until the task has read them
                    elif not offered or (
                            offered == 1 and self._dockwidget.current_exploring_groupbox == "single_selection"):
                        # 2026-12-16: one feature clicked on the map is checked in the multiple list too: the single
                        # list went down to that feature, and no other one could be chosen in it.
                        # 2026-12-26: nor is it left empty when the filter of the layer hides all those checked.
                        _safe_set_single_filter(custom_filter)
                    else:
                        # 2026-12-26: the last gesture is the choice. A feature chosen in « One » while the ones ticked
                        # were hidden stays, with the list it was chosen in; others ticked since take its place: kept,
                        # it was selected on the map and used by Filter while « One » showed one of these.
                        apart = self._chosen_apart(checked)
                        if apart is not None and (
                                not apart or self._dockwidget.current_exploring_groupbox != "single_selection"):
                            _safe_set_single_filter(_within_custom(checked_expression))
                            if apart:
                                self._dockwidget._last_single_selection_fid = None
                                self._dockwidget._last_single_selection_layer_id = None
                elif custom_filter is not None:
                    _safe_set_single_filter(custom_filter)
                elif not custom_invalid and multiple_widget.currentVisibleFeatures() is not False:
                    visible_expression, offered = self._expression_of_rows(
                        multiple_widget, multiple_widget.currentVisibleFeatures())
                    if offered is not None:
                        _safe_set_single_filter(visible_expression if offered else '')
                elif not custom_invalid:
                    _safe_set_single_filter('')

                # BIDIRECTIONAL DISPLAY EXPRESSION SYNCHRONIZATION
                # FIX 2026-01-18: Enhanced linking to always sync when is_linking is checked
                multiple_display_expression = layer_props["exploring"]["multiple_selection_expression"]
                if QgsExpression(multiple_display_expression).isField():
                    multiple_display_expression = multiple_display_expression.replace('"', '')

                single_display_expression = layer_props["exploring"]["single_selection_expression"]
                if QgsExpression(single_display_expression).isField():
                    single_display_expression = single_display_expression.replace('"', '')

                # FIX 2026-01-18: When change_source is provided, ALWAYS propagate the change
                # This ensures user's manual field changes are synchronized across pickers
                if change_source:
                    logger.info(f"exploring_link_widgets: User-initiated sync from {change_source}")
                    # Reset the flag to prevent loops but allow this sync to proceed
                    self._dockwidget._last_expression_change_source = None

                    if change_source == "single_selection":
                        if single_display_expression != multiple_display_expression:
                            if QgsExpression(single_display_expression).isValid():
                                logger.info(f"🔗 SYNC: single -> multiple | '{single_display_expression}'")
                                self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]["exploring"]["multiple_selection_expression"] = single_display_expression
                                # Block signals to prevent recursion
                                with SignalBlocker(self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_EXPRESSION"]["WIDGET"]):
                                    self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_EXPRESSION"]["WIDGET"].setExpression(single_display_expression)
                                # FIX 2026-01-19 v4: ALWAYS preserve_checked to prevent auto-uncheck
                                # The user's checkbox selections should NEVER be lost due to expression sync
                                self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"].setDisplayExpression(single_display_expression, preserve_checked=True)

                    elif change_source == "multiple_selection":
                        if multiple_display_expression != single_display_expression:
                            if QgsExpression(multiple_display_expression).isValid():
                                logger.info(f"🔗 SYNC: multiple -> single | '{multiple_display_expression}'")
                                self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]["exploring"]["single_selection_expression"] = multiple_display_expression
                                # Block signals to prevent recursion
                                with SignalBlocker(self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_EXPRESSION"]["WIDGET"]):
                                    self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_EXPRESSION"]["WIDGET"].setExpression(multiple_display_expression)
                                # FIX 2026-01-18: Also update the single picker's display expression
                                single_picker = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
                                single_picker.setDisplayExpression(multiple_display_expression)
                                # Force rebuild of single picker by setting layer again
                                single_picker.setLayer(self._dockwidget.current_layer)

                # LEGACY BEHAVIOR: Only sync on INITIAL linking activation when expressions differ
                # FIX 2026-01-18 v6: Don't override user's explicit field choice
                # The swap logic should only apply when:
                # 1. is_linking is being activated (not already active)
                # 2. One picker has PK and the other has a descriptive field
                # 3. User hasn't explicitly chosen the current fields
                #
                # Since we can't easily detect "initial activation", we now only sync
                # when change_source is provided (user explicitly changed a field).
                # Without change_source, we preserve both pickers' current expressions.
                else:
                    # No change_source means this is a programmatic call (groupbox switch, etc.)
                    # Preserve user's field choices - don't override
                    logger.debug("exploring_link_widgets: No change_source, preserving current expressions")
                    logger.debug(f"  single='{single_display_expression}', multiple='{multiple_display_expression}'")
            else:
                # When is_linking is False, only clear filter expressions if not already empty
                single_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
                multiple_widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]

                current_single_filter = single_widget.filterExpression() if hasattr(single_widget, 'filterExpression') else ''
                if current_single_filter and current_single_filter.strip() != '':
                    logger.debug("exploring_link_widgets: is_linking=False, clearing single selection filter")
                    single_widget.setFilterExpression('')

                if self._dockwidget.current_layer is not None and hasattr(multiple_widget, 'list_widgets') and self._dockwidget.current_layer.id() in multiple_widget.list_widgets:
                    current_multiple_filter = multiple_widget.list_widgets[self._dockwidget.current_layer.id()].getFilterExpression()
                    if current_multiple_filter and current_multiple_filter.strip() != '':
                        logger.debug("exploring_link_widgets: is_linking=False, clearing multiple selection filter")
                        multiple_widget.setFilterExpression('', layer_props)

    def exploring_source_params_changed(self, expression=None, groupbox_override=None, change_source=None):
        """
        Handle changes to source parameters for exploring features.

        Args:
            expression: Optional expression to use
            groupbox_override: Optional groupbox to target instead of current_exploring_groupbox
            change_source: Optional source of the change for bidirectional sync
        """
        # FIX 2026-01-18 v5: Skip if we're syncing from QGIS canvas selection
        if getattr(self._dockwidget, '_syncing_from_qgis', False):
            logger.debug("exploring_source_params_changed: SKIPPED (syncing from QGIS)")
            return

        if self._dockwidget.widgets_initialized is True and self._dockwidget.current_layer is not None:

            logger.debug(f"exploring_source_params_changed called with expression={expression}, groupbox_override={groupbox_override}, change_source={change_source}")

            if self._dockwidget.current_layer.id() not in self._dockwidget.PROJECT_LAYERS:
                logger.warning(f"exploring_source_params_changed: layer {self._dockwidget.current_layer.name()} not in PROJECT_LAYERS")
                return

            layer_props = self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]
            target_groupbox = groupbox_override if groupbox_override is not None else self._dockwidget.current_exploring_groupbox
            logger.debug(f"target_groupbox={target_groupbox}")

            if target_groupbox == "single_selection":
                expression_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_EXPRESSION"]["WIDGET"]
                expression = expression_widget.expression()
                logger.debug(f"single_selection expression from widget: {expression}")

                if expression is not None and expression.strip() != '' and QgsExpression(expression).isValid():
                    current_expression = layer_props["exploring"]["single_selection_expression"]
                    if current_expression == expression:
                        logger.debug("single_selection: Expression unchanged, skipping setDisplayExpression")
                    else:
                        # v4.0 UUID FIX: Save user-selected field for this layer (persisted to SQLite)
                        self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]["exploring"]["single_selection_expression"] = expression

                        # Persist to SQLite if this is a user-initiated change (not auto-init)
                        if change_source and 'field' in change_source.lower():
                            logger.debug(f"Persisting single_selection field '{expression}' to SQLite for layer {self._dockwidget.current_layer.name()}")
                            from ...infrastructure.utils import is_layer_valid
                            if is_layer_valid(self._dockwidget.current_layer):
                                self._dockwidget.settingLayerVariable.emit(
                                    self._dockwidget.current_layer,
                                    [("exploring", "single_selection_expression")]
                                )

                        try:
                            picker_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
                            # FIX 2026-01-15 v4: Save current feature to restore after rebuild
                            current_feature = picker_widget.feature()
                            current_fid = current_feature.id() if (current_feature and current_feature.isValid()) else None

                            # Set display expression
                            picker_widget.setDisplayExpression(expression)
                            # CRITICAL: For QgsFeaturePickerWidget, must call setLayer() to force rebuild
                            picker_widget.setLayer(self._dockwidget.current_layer)

                            # Restore feature if possible
                            if current_fid is not None:
                                try:
                                    picker_widget.setFeature(current_fid)
                                except (RuntimeError, KeyError, ValueError):
                                    pass  # Feature may not exist anymore

                            picker_widget.update()
                            logger.debug("single_selection: Updated display expression with layer rebuild")
                        except Exception as e:
                            logger.warning(f"single_selection: Could not force widget refresh: {e}")

                        self.exploring_link_widgets(change_source=change_source)
                        self._dockwidget.invalidate_expression_cache(self._dockwidget.current_layer.id())
                elif expression is not None and expression.strip() != '':
                    logger.debug(f"single_selection: Expression '{expression}' is not valid, skipping update")

            elif target_groupbox == "multiple_selection":
                expression_widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_EXPRESSION"]["WIDGET"]
                expression = expression_widget.expression()

                if expression is not None and expression.strip() != '' and QgsExpression(expression).isValid():
                    current_expression = layer_props["exploring"]["multiple_selection_expression"]
                    # 2026-12-26: one field is kept as name and said as "name": the list, read again, lost the first
                    # text typed there. What it is shown by counts too: the project may hold another one already
                    # (_refresh_feature_pickers_for_field_change writes it before this debounced call).
                    picker_widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]
                    listed = getattr(picker_widget, 'list_widgets', {}).get(self._dockwidget.current_layer.id())
                    shown_by = listed.getDisplayExpression() if listed is not None else current_expression
                    is_field = QgsExpression(expression).isField()
                    kept, listed_by, said = (str(text).replace('"', '') if is_field else text
                                             for text in (current_expression, shown_by, expression))
                    if kept == said == listed_by:
                        logger.debug("multiple_selection: Expression unchanged, skipping setDisplayExpression")
                    else:
                        # v4.0 UUID FIX: Save user-selected field for this layer (persisted to SQLite)
                        self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]["exploring"]["multiple_selection_expression"] = expression

                        # Persist to SQLite if this is a user-initiated change (not auto-init)
                        if change_source and 'field' in change_source.lower():
                            logger.debug(f"Persisting multiple_selection field '{expression}' to SQLite for layer {self._dockwidget.current_layer.name()}")
                            from ...infrastructure.utils import is_layer_valid
                            if is_layer_valid(self._dockwidget.current_layer):
                                self._dockwidget.settingLayerVariable.emit(
                                    self._dockwidget.current_layer,
                                    [("exploring", "multiple_selection_expression")]
                                )
                        logger.debug(f"Calling setDisplayExpression with: {expression}")

                        try:
                            picker_widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]

                            # FIX 2026-01-15 v4: Save checked items before rebuild
                            saved_checked_fids = None
                            layer_id = self._dockwidget.current_layer.id()
                            if hasattr(picker_widget, 'list_widgets') and layer_id in picker_widget.list_widgets:
                                try:
                                    picker_widget.bringRows()
                                    saved_checked_fids = picker_widget.list_widgets[layer_id].getSelectedFeaturesList()
                                except (KeyError, RuntimeError, AttributeError):
                                    pass  # Widget may not be ready yet

                            # FIX 2026-01-19 v4: Use preserve_checked=True for multiple_selection
                            picker_widget.setDisplayExpression(expression, preserve_checked=True)
                            # FIX v4: Call setLayer with layer_props to force full rebuild
                            picker_widget.setLayer(self._dockwidget.current_layer, layer_props, skip_task=True, preserve_checked=True)

                            # Restore checked items
                            if saved_checked_fids and hasattr(picker_widget, 'list_widgets') and layer_id in picker_widget.list_widgets:
                                try:
                                    picker_widget.list_widgets[layer_id].setSelectedFeaturesList(saved_checked_fids)
                                except (KeyError, RuntimeError, AttributeError):
                                    pass  # Restore may fail if widget changed

                            picker_widget.update()
                            logger.debug("multiple_selection: Updated display expression with layer rebuild")
                        except Exception as e:
                            logger.warning(f"multiple_selection: Could not force widget refresh: {e}")

                        self.exploring_link_widgets(change_source=change_source)
                        self._dockwidget.invalidate_expression_cache(self._dockwidget.current_layer.id())
                elif expression is not None and expression.strip() != '':
                    logger.debug(f"multiple_selection: Expression '{expression}' is not valid, skipping update")

            elif target_groupbox == "custom_selection":
                expression = self._dockwidget.widgets["EXPLORING"]["CUSTOM_SELECTION_EXPRESSION"]["WIDGET"].expression()
                if expression is not None:
                    current_expression = layer_props["exploring"]["custom_selection_expression"]
                    # With linking on, the lists follow the custom expression at once (2026-11-24): they were
                    # filtered only at the next change of group or layer. The expression is often stored already
                    # (_refresh_feature_pickers_for_field_change writes it before this debounced call).
                    if layer_props["exploring"].get("is_linking", False):
                        layer_props["exploring"]["custom_selection_expression"] = expression
                        self.exploring_link_widgets()
                    if current_expression != expression:
                        self._dockwidget.PROJECT_LAYERS[self._dockwidget.current_layer.id()]["exploring"]["custom_selection_expression"] = expression
                        self._dockwidget.invalidate_expression_cache(self._dockwidget.current_layer.id())

                        if hasattr(self._dockwidget, '_exploring_cache'):
                            self._dockwidget._exploring_cache.invalidate(self._dockwidget.current_layer.id(), "custom_selection")
                            logger.debug("custom_selection: Invalidated exploring cache")

                        logger.debug("custom_selection: Expression stored, skipping immediate feature evaluation")
                        self._dockwidget._update_buffer_validation()
                        self._dockwidget._update_exploring_buttons_state()
                        return

            self._dockwidget.get_current_features()
            self._dockwidget._update_buffer_validation()

    def _reload_exploration_widgets(self, layer, layer_props):
        """
        Force reload of ALL exploration widgets with new layer data.

        Args:
            layer: The validated layer to use for widget updates
            layer_props: Layer properties dictionary
        """
        logger.info(f"=== ExploringController._reload_exploration_widgets ENTRY === layer: {layer.name() if layer else 'None'}, widgets_initialized: {self._dockwidget.widgets_initialized}")
        if not self._dockwidget.widgets_initialized:
            logger.warning("_reload_exploration_widgets: widgets not initialized, skipping")
            return

        logger.info(f"=== _reload_exploration_widgets called for layer: {layer.name() if layer else 'None'} ===")

        from qgis.core import QgsExpression
        from ...infrastructure.utils import get_best_display_field, is_layer_valid

        try:
            # Disconnect feature picker signals before updating widgets
            # NOTE 2026-01-15: Do NOT disconnect EXPRESSION signals here - they are managed
            # by _setup_expression_widget_direct_connections() which handles idempotent reconnection
            self._dockwidget.manageSignal(["EXPLORING", "SINGLE_SELECTION_FEATURES"], 'disconnect')
            self._dockwidget.manageSignal(["EXPLORING", "MULTIPLE_SELECTION_FEATURES"], 'disconnect')
            # REMOVED: Expression widget signals - managed separately (FIX-005)
            # self._dockwidget.manageSignal(["EXPLORING","SINGLE_SELECTION_EXPRESSION"], 'disconnect')
            # self._dockwidget.manageSignal(["EXPLORING","MULTIPLE_SELECTION_EXPRESSION"], 'disconnect')
            # self._dockwidget.manageSignal(["EXPLORING","CUSTOM_SELECTION_EXPRESSION"], 'disconnect')

            # v4.0 SMART FIELD SELECTION: Upgrade primary-key-only expressions to better fields
            # Priority: 1) User's custom field (if set), 2) Best available field, 3) Primary key
            # 2026-11-06 (R5): never index layer_props directly here — a KeyError
            # mid-reload left the picker on the previous layer with signals half
            # reconnected. Missing keys fall through to the fallbacks below.
            expressions_updated = False
            exploring = layer_props.setdefault("exploring", {})
            single_expr = exploring.get("single_selection_expression", "")
            multiple_expr = exploring.get("multiple_selection_expression", "")
            custom_expr = exploring.get("custom_selection_expression", "")

            def _remember_expression(key, value):
                """Store a resolved display expression, here and in PROJECT_LAYERS."""
                exploring[key] = value
                try:
                    entry = self._dockwidget.PROJECT_LAYERS.get(layer.id())
                except (AttributeError, RuntimeError):
                    entry = None
                if entry is not None:
                    entry.setdefault("exploring", {})[key] = value

            # Get primary key to detect default (unset) expressions
            primary_key = layer_props.get("infos", {}).get("primary_key_name", "")
            logger.debug(f"Layer '{layer.name()}' expressions: single={single_expr}, multiple={multiple_expr}, custom={custom_expr}, pk={primary_key}")

            # Check if expressions are just the primary key (default from layer_management_task)
            # If so, try to upgrade to a better descriptive field
            should_upgrade_single = (single_expr == primary_key or not single_expr)
            should_upgrade_multiple = (multiple_expr == primary_key or not multiple_expr)
            should_upgrade_custom = (custom_expr == primary_key or not custom_expr)

            if should_upgrade_single or should_upgrade_multiple or should_upgrade_custom:
                # Get best available field (name, label, etc.)
                best_field = get_best_display_field(layer)
                logger.debug(f"Best field detected for layer '{layer.name()}': '{best_field}'")

                # FIX v4.0 + v4.1 Simon 2026-01-16: Comboboxes CANNOT be empty - must ALWAYS have a value
                # Garantir qu'il y a toujours un champ par défaut, même si get_best_display_field retourne vide
                if not best_field:
                    fields = layer.fields()
                    # Essayer de trouver le premier champ non-PK
                    best_field = None
                    for field in fields:
                        if field.name() != primary_key:
                            best_field = field.name()
                            break

                    # Si tous les champs sont PK ou aucun champ, utiliser le premier champ ou PK
                    if not best_field:
                        if fields.count() > 0:
                            best_field = fields[0].name()
                        elif primary_key:
                            best_field = primary_key
                        else:
                            best_field = "$id"  # Fallback absolu

                    logger.info(f"Forced fallback field '{best_field}' for layer '{layer.name()}' (get_best_display_field returned empty)")

                # TOUJOURS mettre à jour les expressions, même si best_field == primary_key
                # Ceci garantit que les combobox ne soient JAMAIS vides
                if best_field:
                    if should_upgrade_single:
                        _remember_expression("single_selection_expression", best_field)
                        expressions_updated = True
                        logger.info(f"✨ Set single_selection to '{best_field}' for layer '{layer.name()}'")
                    if should_upgrade_multiple:
                        _remember_expression("multiple_selection_expression", best_field)
                        expressions_updated = True
                        logger.info(f"✨ Set multiple_selection to '{best_field}' for layer '{layer.name()}'")
                    if should_upgrade_custom:
                        _remember_expression("custom_selection_expression", best_field)
                        expressions_updated = True
                        logger.info(f"✨ Set custom_selection to '{best_field}' for layer '{layer.name()}'")

                    # Persist upgraded field to SQLite for future sessions
                    if expressions_updated:
                        logger.debug(f"Persisting field '{best_field}' to SQLite for layer {layer.name()}")
                        if is_layer_valid(layer):
                            properties_to_save = []
                            if should_upgrade_single:
                                properties_to_save.append(("exploring", "single_selection_expression"))
                            if should_upgrade_multiple:
                                properties_to_save.append(("exploring", "multiple_selection_expression"))
                            if should_upgrade_custom:
                                properties_to_save.append(("exploring", "custom_selection_expression"))
                            self._dockwidget.settingLayerVariable.emit(layer, properties_to_save)
                        else:
                            logger.debug("_reload_exploration_widgets: layer became invalid, skipping signal emit")
                else:
                    logger.error(f"CRITICAL: No field could be determined for layer '{layer.name()}' - comboboxes may be empty!")
            else:
                # Expressions already customized (not equal to primary key)
                logger.debug(f"Using user-customized expressions for layer '{layer.name()}': single={single_expr}, multiple={multiple_expr}")

            # Update expressions after potential auto-initialization
            single_expr = exploring.get("single_selection_expression", "")
            multiple_expr = exploring.get("multiple_selection_expression", "")
            custom_expr = exploring.get("custom_selection_expression", "")

            # FIX v4.1 Simon 2026-01-16: GARANTIR que les expressions ne sont JAMAIS vides
            # Fallback absolu si une expression est vide (dernier rempart avant les widgets)
            if not single_expr:
                fields = layer.fields()
                if fields.count() > 0:
                    single_expr = fields[0].name()
                    _remember_expression("single_selection_expression", single_expr)
                    logger.warning(f"Emergency fallback: Set single_selection to first field '{single_expr}'")
                else:
                    single_expr = "$id"
                    logger.error(f"CRITICAL: Layer '{layer.name()}' has no fields, using $id")

            if not multiple_expr:
                fields = layer.fields()
                if fields.count() > 0:
                    multiple_expr = fields[0].name()
                    _remember_expression("multiple_selection_expression", multiple_expr)
                    logger.warning(f"Emergency fallback: Set multiple_selection to first field '{multiple_expr}'")
                else:
                    multiple_expr = "$id"
                    logger.error(f"CRITICAL: Layer '{layer.name()}' has no fields, using $id")

            if not custom_expr:
                fields = layer.fields()
                if fields.count() > 0:
                    custom_expr = fields[0].name()
                    _remember_expression("custom_selection_expression", custom_expr)
                    logger.warning(f"Emergency fallback: Set custom_selection to first field '{custom_expr}'")
                else:
                    custom_expr = "$id"
                    logger.error(f"CRITICAL: Layer '{layer.name()}' has no fields, using $id")

            logger.info(f"FINAL expressions for layer '{layer.name()}': single={single_expr}, multiple={multiple_expr}, custom={custom_expr}")

            # Single selection widget
            if "SINGLE_SELECTION_FEATURES" in self._dockwidget.widgets.get("EXPLORING", {}):
                saved_fid = None
                saved_layer_id = None
                picker_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]

                current_feature = picker_widget.feature() if picker_widget else None
                if current_feature and current_feature.isValid() and current_feature.id() is not None:
                    saved_fid = current_feature.id()
                    # 2026-11-06: the feature survives setLayer(None): when a subset change
                    # has detached the picker, the connection still names its layer.
                    source_layer = picker_widget.layer() or getattr(self._dockwidget, '_feature_picker_layer_connection', None)
                    if source_layer:
                        try:
                            saved_layer_id = source_layer.id()
                        except RuntimeError:  # layer deleted
                            pass
                    logger.debug(f"_reload_exploration_widgets: Saved current feature FID={saved_fid} from widget")
                elif hasattr(self._dockwidget, '_last_single_selection_fid') and self._dockwidget._last_single_selection_fid is not None:
                    saved_fid = self._dockwidget._last_single_selection_fid
                    saved_layer_id = getattr(self._dockwidget, '_last_single_selection_layer_id', None)
                    logger.debug(f"_reload_exploration_widgets: Using saved _last_single_selection_fid={saved_fid}")

                picker_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
                picker_widget.setLayer(None)
                # 2026-11-06: drop the filter of the previous layer. exploring_link_widgets
                # puts one on the picker (built from that layer's multiple selection,
                # e.g. '"pk_a" IN (...)'); it is a property of the widget, setLayer()
                # does not clear it, so the new layer was fetched through it and the
                # picker showed no feature. The link logic re-applies one if relevant.
                if hasattr(picker_widget, 'setFilterExpression'):
                    picker_widget.setFilterExpression('')
                apply_feature_picker_fetch_limit(picker_widget)
                picker_widget.setLayer(layer)
                # FIX 2026-01-19: Connect willBeDeleted to prevent crash on layer deletion
                if hasattr(self._dockwidget, '_connect_feature_picker_layer_deletion'):
                    self._dockwidget._connect_feature_picker_layer_deletion(layer)
                picker_widget.setDisplayExpression(single_expr)
                picker_widget.setFetchGeometry(True)
                picker_widget.setShowBrowserButtons(True)
                picker_widget.setAllowNull(True)
                self._keep_line_empty(picker_widget)
                # FIX 2026-01-15: Force visual refresh to display features
                picker_widget.update()
                picker_widget.repaint()

                if saved_fid is not None and layer is not None:
                    if saved_layer_id == layer.id():
                        logger.info(f"_reload_exploration_widgets: Restoring feature FID={saved_fid} after widget refresh")
                        try:
                            self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"].setFeature(saved_fid)
                            self._dockwidget._last_single_selection_fid = saved_fid
                            self._dockwidget._last_single_selection_layer_id = layer.id()
                        except Exception as e:
                            logger.warning(f"_reload_exploration_widgets: Failed to restore feature FID={saved_fid}: {e}")
                    else:
                        logger.debug("_reload_exploration_widgets: Layer changed, not restoring FID")
                        # 2026-11-06: not restoring is not enough, the picker kept the id:
                        # the feature with that id on this layer appeared selected.
                        clear_feature_picker_feature(picker_widget)

            # Multiple selection widget
            if "MULTIPLE_SELECTION_FEATURES" in self._dockwidget.widgets.get("EXPLORING", {}):
                saved_checked_fids = []
                saved_multi_layer_id = None
                multi_widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]

                if multi_widget and hasattr(multi_widget, 'checkedItems'):
                    try:
                        checked_items = multi_widget.checkedItems()
                        if checked_items:
                            saved_checked_fids = [item[1] for item in checked_items if len(item) > 1]
                            if multi_widget.layer:
                                saved_multi_layer_id = multi_widget.layer.id()
                            logger.info(f"_reload_exploration_widgets: Saved {len(saved_checked_fids)} checked items FIDs")
                    except Exception as e:
                        logger.debug(f"_reload_exploration_widgets: Could not save checked items: {e}")

                if not saved_checked_fids:
                    if hasattr(self._dockwidget, '_last_multiple_selection_fids') and self._dockwidget._last_multiple_selection_fids:
                        saved_checked_fids = self._dockwidget._last_multiple_selection_fids
                        saved_multi_layer_id = getattr(self._dockwidget, '_last_multiple_selection_layer_id', None)
                        logger.info(f"_reload_exploration_widgets: Using backup fids: {len(saved_checked_fids)}")

                self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"].setLayer(layer, layer_props, skip_task=True, preserve_checked=True)
                # FIX 2026-01-18 v8: Use preserve_checked=True since setLayer already preserves
                self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"].setDisplayExpression(multiple_expr, preserve_checked=True)

                if saved_checked_fids and layer is not None:
                    if saved_multi_layer_id is None or saved_multi_layer_id == layer.id():
                        logger.info(f"_reload_exploration_widgets: Restoring {len(saved_checked_fids)} checked items")
                        try:
                            if hasattr(multi_widget, 'list_widgets') and layer.id() in multi_widget.list_widgets:
                                list_widget_wrapper = multi_widget.list_widgets[layer.id()]
                                restored_selection = [[str(fid), fid, True] for fid in saved_checked_fids]
                                list_widget_wrapper.setSelectedFeaturesList(restored_selection)
                                logger.info(f"_reload_exploration_widgets: Restored {len(saved_checked_fids)} checked items")

                            self._dockwidget._last_multiple_selection_fids = saved_checked_fids
                            self._dockwidget._last_multiple_selection_layer_id = layer.id()
                        except Exception as e:
                            logger.warning(f"_reload_exploration_widgets: Failed to restore checked items: {e}")

            # Field expression widgets
            # FIX 2026-01-15 + 2026-01-16: Use setField() for simple field names to properly select in combobox
            # Use setExpression() only for complex expressions. This fixes empty combobox issue.
            # FIX v4.1 Simon: Never pass empty string to setField() - always use first field as fallback
            if "SINGLE_SELECTION_EXPRESSION" in self._dockwidget.widgets.get("EXPLORING", {}):
                logger.info(f"Setting SINGLE_SELECTION_EXPRESSION widget: layer={layer.name()}, expression='{single_expr}'")  # nosec B608
                widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_EXPRESSION"]["WIDGET"]
                widget.setLayer(layer)
                # Use setField for simple field names, setExpression for complex expressions
                if single_expr and not QgsExpression(single_expr).isField():
                    widget.setExpression(single_expr)
                else:
                    # Ne JAMAIS passer une chaîne vide à setField - la sécurité ci-dessus garantit que single_expr n'est jamais vide
                    widget.setField(single_expr)
                logger.info(f"Widget expression after set: '{widget.expression()}'")

            if "MULTIPLE_SELECTION_EXPRESSION" in self._dockwidget.widgets.get("EXPLORING", {}):
                logger.info(f"Setting MULTIPLE_SELECTION_EXPRESSION widget: layer={layer.name()}, expression='{multiple_expr}'")  # nosec B608
                widget = self._dockwidget.widgets["EXPLORING"]["MULTIPLE_SELECTION_EXPRESSION"]["WIDGET"]
                widget.setLayer(layer)
                # Use setField for simple field names, setExpression for complex expressions
                if multiple_expr and not QgsExpression(multiple_expr).isField():
                    widget.setExpression(multiple_expr)
                else:
                    # Ne JAMAIS passer une chaîne vide à setField
                    widget.setField(multiple_expr)
                logger.info(f"Widget expression after set: '{widget.expression()}'")

            if "CUSTOM_SELECTION_EXPRESSION" in self._dockwidget.widgets.get("EXPLORING", {}):
                logger.info(f"Setting CUSTOM_SELECTION_EXPRESSION widget: layer={layer.name()}, expression='{custom_expr}'")  # nosec B608
                widget = self._dockwidget.widgets["EXPLORING"]["CUSTOM_SELECTION_EXPRESSION"]["WIDGET"]
                widget.setLayer(layer)
                # Use setField for simple field names, setExpression for complex expressions
                if custom_expr and not QgsExpression(custom_expr).isField():
                    widget.setExpression(custom_expr)
                else:
                    # Ne JAMAIS passer une chaîne vide à setField
                    widget.setField(custom_expr)
                logger.info(f"Widget expression after set: '{widget.expression()}'")

            # Reconnect signals
            self._dockwidget.manageSignal(["EXPLORING", "SINGLE_SELECTION_FEATURES"], 'connect', 'featureChanged')
            self._dockwidget.manageSignal(["EXPLORING", "MULTIPLE_SELECTION_FEATURES"], 'connect', 'updatingCheckedItemList')
            self._dockwidget.manageSignal(["EXPLORING", "MULTIPLE_SELECTION_FEATURES"], 'connect', 'filteringCheckedItemList')
            # FIX 2026-01-14: MUST reconnect fieldChanged signals after widget layer update
            # These signals are CRITICAL for expression widget synchronization when layer changes
            self._dockwidget.manageSignal(["EXPLORING", "SINGLE_SELECTION_EXPRESSION"], 'connect', 'fieldChanged')
            self._dockwidget.manageSignal(["EXPLORING", "MULTIPLE_SELECTION_EXPRESSION"], 'connect', 'fieldChanged')
            self._dockwidget.manageSignal(["EXPLORING", "CUSTOM_SELECTION_EXPRESSION"], 'connect', 'fieldChanged')

            # FIX 2026-01-15: manageSignal doesn't work for IDENTIFY/ZOOM/RESET - connect them directly
            # Reconnect after widget layer updates to ensure they remain functional
            for btn_name, btn_widget, handler in [
                ("IDENTIFY", self._dockwidget.pushButton_exploring_identify, self._dockwidget.exploring_identify_clicked),
                ("ZOOM", self._dockwidget.pushButton_exploring_zoom, self._dockwidget.exploring_zoom_clicked),
                ("RESET", self._dockwidget.pushButton_exploring_reset_layer_properties, lambda: self._dockwidget.resetLayerVariableEvent())
            ]:
                try:
                    btn_widget.clicked.disconnect(handler)
                except TypeError:
                    pass  # Not connected
                btn_widget.clicked.connect(handler)
                logger.debug(f"✓ Reconnected {btn_name} button")

            # DEBUG logging
            picker_widget = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
            logger.debug("_reload_exploration_widgets complete:")
            logger.debug(f"  layer: {layer.name() if layer else 'None'}")
            logger.debug(f"  single_expr: {single_expr}")
            logger.debug(f"  picker layer: {picker_widget.layer().name() if picker_widget.layer() else 'None'}")
            logger.info(f"✓ Exploration widgets reloaded for layer {layer.name()}")

            # FIX 2026-01-15 (FIX-003b): CRITICAL - Ensure layer signals reconnected after reload
            # Widgets reload breaks selectionChanged connection - self-heal it
            if hasattr(self._dockwidget, '_ensure_layer_signals_connected'):
                self._dockwidget._ensure_layer_signals_connected(layer)
            else:
                logger.warning("_ensure_layer_signals_connected not available - signal may be lost!")

            # FIX 2026-01-15 (FIX-004): CRITICAL - Reconnect expression widget signals after reload
            # fieldChanged signals are lost during widget reload - reconnect them
            if hasattr(self._dockwidget, '_setup_expression_widget_direct_connections'):
                self._dockwidget._setup_expression_widget_direct_connections()
                logger.debug("✓ Reconnected expression widget fieldChanged signals")
            else:
                logger.warning("_setup_expression_widget_direct_connections not available!")

        except (AttributeError, KeyError, RuntimeError) as e:
            error_type = type(e).__name__
            error_details = str(e)
            logger.warning(f"Error in _reload_exploration_widgets: {error_type}: {error_details}")
            logger.debug(f"Layer: {layer.name() if layer else 'None'}, widgets_initialized: {self._dockwidget.widgets_initialized}")

            if isinstance(e, KeyError):
                logger.debug(f"Missing key: {error_details}")

    # === Layer Selection Synchronization (v3.1 Sprint 7) ===

    def handle_layer_selection_changed(self, selected, deselected, clear_and_select) -> bool:
        """
        Handle QGIS layer selection change event.

        v3.1 Sprint 7: Migrated from dockwidget.on_layer_selection_changed.
        Synchronizes QGIS selection with FilterMate widgets when is_selecting is active.
        If is_tracking is active, zooms to selected features.

        FIX 2026-01-15 v5: Ensure selectionChanged signal stays connected for IS_TRACKING.

        Args:
            selected: List of added feature IDs, not given by the dock (``on_layer_selection_changed``)
            deselected: List of removed feature IDs, not given either
            clear_and_select: Boolean indicating if selection was cleared

        Returns:
            True if handled successfully, False otherwise
        """
        # FIX v10: DEBUG - Entry point confirmation
        logger.info("🎯 ExploringController.handle_layer_selection_changed ENTERED")

        try:
            # FIX 2026-01-19 v3: Skip if selection was triggered by widget checkbox click
            # Use counter instead of boolean because removeSelection() and select() each emit signal
            skip_count = getattr(self._dockwidget, '_skip_selection_changed_count', 0)
            if skip_count > 0:
                self._dockwidget._skip_selection_changed_count = skip_count - 1
                logger.debug(f"🔓 handle_layer_selection_changed: SKIPPING (widget-initiated, remaining={skip_count - 1})")
                return True

            # Also check the old boolean flag for backwards compatibility
            if getattr(self._dockwidget, '_updating_qgis_selection_from_widget', False):
                logger.debug("🔓 handle_layer_selection_changed: SKIPPING (selection from widget flag) - resetting flag")
                self._dockwidget._updating_qgis_selection_from_widget = False
                return True

            # FIX v5: Self-healing - ensure signal stays connected
            if self._dockwidget.current_layer and not self._dockwidget.current_layer_selection_connection:
                # once (2026-10-17): every previous connection removed first
                if self._dockwidget._ensure_layer_signals_connected(self._dockwidget.current_layer):
                    logger.debug("handle_layer_selection_changed: Re-connected selectionChanged (self-healing)")
            # Check recursion prevention flag
            if getattr(self._dockwidget, '_syncing_from_qgis', False):
                logger.debug("handle_layer_selection_changed: Skipping (sync in progress)")
                return True

            # Block during filtering operations
            if getattr(self._dockwidget, '_filtering_in_progress', False):
                logger.debug("handle_layer_selection_changed: Skipping (filtering in progress)")
                return True

            if not self._dockwidget.widgets_initialized or not self._dockwidget.current_layer:
                return False

            layer_props = self._dockwidget.PROJECT_LAYERS.get(self._dockwidget.current_layer.id())
            if not layer_props:
                logger.error("handle_layer_selection_changed: No layer_props for layer!")
                return False

            is_selecting = layer_props.get("exploring", {}).get("is_selecting", False)
            is_tracking = layer_props.get("exploring", {}).get("is_tracking", False)

            # Check button states vs stored state (CRITICAL for debugging desync)
            btn_selecting = self._dockwidget.pushButton_checkable_exploring_selecting
            btn_tracking = self._dockwidget.pushButton_checkable_exploring_tracking
            selecting_button_checked = btn_selecting.isChecked()
            tracking_button_checked = btn_tracking.isChecked()

            # DIAGNOSTIC LOGGING v4 (PERF 2026-09-12: debug level — this ran on
            # every canvas selection change, six lines and a file flush each)
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("=" * 60)
                logger.debug("handle_layer_selection_changed TRIGGERED")
                logger.debug(f"  Layer: {self._dockwidget.current_layer.name()}")
                logger.debug(f"  Selected: {self._dockwidget.current_layer.selectedFeatureCount()}")
                logger.debug(f"  is_selecting (PROJECT_LAYERS): {is_selecting}, Button: {selecting_button_checked}")
                logger.debug(f"  is_tracking (PROJECT_LAYERS): {is_tracking}, Button: {tracking_button_checked}")
                logger.debug(f"  Current groupbox: {self._dockwidget.current_exploring_groupbox}")

            # FIX v4: Detect and CORRECT mismatch for is_selecting
            if selecting_button_checked != is_selecting:
                logger.warning(f"  ⚠️ IS_SELECTING mismatch! Button={selecting_button_checked} PROJECT_LAYERS={is_selecting}")  # nosec B608
                layer_id = self._dockwidget.current_layer.id()
                if layer_id in self._dockwidget.PROJECT_LAYERS:
                    self._dockwidget.PROJECT_LAYERS[layer_id]["exploring"]["is_selecting"] = selecting_button_checked
                    is_selecting = selecting_button_checked
                    logger.info(f"  ✅ Corrected is_selecting to {is_selecting}")

            # FIX v4: Detect and CORRECT mismatch for is_tracking
            if tracking_button_checked != is_tracking:
                logger.warning(f"  ⚠️ IS_TRACKING mismatch! Button={tracking_button_checked} PROJECT_LAYERS={is_tracking}")
                layer_id = self._dockwidget.current_layer.id()
                if layer_id in self._dockwidget.PROJECT_LAYERS:
                    self._dockwidget.PROJECT_LAYERS[layer_id]["exploring"]["is_tracking"] = tracking_button_checked
                    is_tracking = tracking_button_checked
                    logger.info(f"  ✅ Corrected is_tracking to {is_tracking}")

            logger.info("=" * 60)

            # FIX v4: Sync widgets if BUTTON is checked (trust button state over PROJECT_LAYERS)
            should_sync = selecting_button_checked or is_selecting

            if should_sync:
                logger.info(f"📍 Syncing widgets (button={selecting_button_checked}, stored={is_selecting})")
                self._sync_widgets_from_qgis_selection()
            else:
                logger.debug(f"Skipping sync: button={selecting_button_checked}, stored={is_selecting}")

            # FIX v4: Zoom to selection when is_tracking is active (trust BUTTON state)
            # This ensures tracking works even when PROJECT_LAYERS is desynchronized
            if is_tracking or tracking_button_checked:
                selected_ids = self._dockwidget.current_layer.selectedFeatureIds()
                if len(selected_ids) > 0:
                    from ...adapters.qgis.source_capability_probe import counts_cheaply
                    from ..widgets.custom_widgets import ROWS_AT_ONCE
                    if not counts_cheaply(self._dockwidget.current_layer):
                        self.zoom_to_selected()
                    elif len(selected_ids) > ROWS_AT_ONCE:
                        self._zoom_to_many(self._dockwidget.current_layer, selected_ids)
                    else:
                        request = QgsFeatureRequest().setFilterFids(selected_ids)
                        features = list(self._dockwidget.current_layer.getFeatures(request))
                        self.zooming_to_features(features)

            return True

        except Exception as e:
            logger.warning(f"Error in handle_layer_selection_changed: {type(e).__name__}: {e}")
            return False

    def _configure_groupbox(self, groupbox: str) -> None:
        """Configure the dock group made active by a count of features."""
        dw = self._dockwidget
        configure = {'single_selection': dw._configure_single_selection_groupbox,
                     'multiple_selection': dw._configure_multiple_selection_groupbox,
                     'custom_selection': dw._configure_custom_selection_groupbox}.get(groupbox)
        if configure is not None:
            configure()

    def _sync_widgets_from_qgis_selection(self, selected_features=None, group=None) -> None:
        """
        Synchronize single and multiple selection widgets with QGIS selection.

        v3.1 Sprint 7: Migrated from dockwidget._sync_widgets_from_qgis_selection.
        Opens Multiple if Single is active and several features are selected, or ``group`` when it is given (what
        was chosen in a widget of a panel is not left behind a custom expression).
        """
        try:
            logger.info("🔄 _sync_widgets_from_qgis_selection CALLED")

            if not self._dockwidget.current_layer or not self._dockwidget.widgets_initialized:
                logger.warning("  ⚠️ Aborting: layer or widgets not initialized")
                return

            if selected_features is None:
                from ...adapters.qgis.source_capability_probe import counts_cheaply
                layer = self._dockwidget.current_layer
                if not counts_cheaply(layer):
                    from ...adapters.qgis.async_query import read_now, submit_query
                    ids = list(layer.selectedFeatureIds())
                    request = QgsFeatureRequest().setFilterFids(ids)

                    def deliver(features):
                        if self._dockwidget.current_layer is layer and list(layer.selectedFeatureIds()) == ids:
                            self._sync_widgets_from_qgis_selection(features, group)

                    mode = self._read_mode(layer, request, self._dockwidget.tr("Selection"))
                    if mode == 'now':
                        done, features = read_now(layer, lambda task: list(task.features(request)))
                        if done:
                            deliver(features)
                    elif mode == 'task':
                        submit_query(self, '_canvas_selection_query', layer,
                                     self._dockwidget.tr("Loading selected values…"),
                                     lambda task: list(task.features(request)), deliver, self._remote_loading)
                    return
                from ..widgets.custom_widgets import ROWS_AT_ONCE
                many = layer.selectedFeatureCount() > ROWS_AT_ONCE
                # « One » shows the first of them, « Several » has them read without holding QGIS (tickSelected). Two are
                # enough to tell what the filter of the layer shows of them: none, and nothing moves, or a single one
                selected_features = list(layer.getSelectedFeatures(QgsFeatureRequest().setLimit(2))) if many \
                    else layer.selectedFeatures()
                selected_count = layer.selectedFeatureCount() if many and len(selected_features) == 2 \
                    else len(selected_features)
            else:
                selected_count = len(selected_features)
            logger.info(f"  📊 Selected features count: {selected_count}")

            layer_props = self._dockwidget.PROJECT_LAYERS.get(self._dockwidget.current_layer.id())
            if not layer_props:
                logger.warning("  ⚠️ Aborting: No layer_props found")
                return

            current_groupbox = self._dockwidget.current_exploring_groupbox
            logger.info(f"  📦 Current groupbox: {current_groupbox}")

            # FIX 2026-01-18 v5: Keep _syncing_from_qgis=True for the ENTIRE sync process
            # Previously it was reset to False after groupbox switch but before widget sync,
            # causing the updatingCheckedItemList signal to trigger exploring_features_changed
            # which reset the checked items
            self._dockwidget._syncing_from_qgis = True
            try:
                target = group or group_for_count(current_groupbox, selected_count)
                # Reconfiguring the active group can clear the multiple picker's checks.
                if target != current_groupbox:
                    logger.info(f"  🔀 {selected_count} features from the map: {current_groupbox} -> {target}")
                    self._dockwidget._force_exploring_groupbox_exclusive(target)
                    self._configure_groupbox(target)

                if group:
                    self._forget_choice(empty=not selected_count)

                # Sync both widgets (still under _syncing_from_qgis protection)
                logger.info("  🔧 Syncing single selection widget...")
                self._sync_single_selection_from_qgis(selected_features, selected_count)
                logger.info("  🔧 Syncing multiple selection widget...")
                self._sync_multiple_selection_from_qgis(selected_features, selected_count)

                logger.info("  ✅ _sync_widgets_from_qgis_selection COMPLETED")
            finally:
                # FIX 2026-01-18 v14: Use QTimer to delay resetting _syncing_from_qgis
                # This prevents immediate signal triggering after reconnection
                # The delay allows any pending Qt events to be processed while still protected
                import time

                # Set protection timestamp - any exploring_features_changed calls within 500ms will be skipped
                self._dockwidget._sync_protection_until = time.time() + 0.5
                logger.debug(f"  ⏱️ Set sync protection until {self._dockwidget._sync_protection_until}")

                # Reset _syncing_from_qgis AFTER all sync operations are complete
                self._dockwidget._syncing_from_qgis = False

                # FIX 2026-01-18 v11: Reconnect signals that were skipped during sync
                # This must be done AFTER _syncing_from_qgis is reset to avoid immediate triggering
                try:
                    self._dockwidget.manageSignal(["EXPLORING", "MULTIPLE_SELECTION_FEATURES"], 'connect')
                    logger.debug("  🔌 Reconnected MULTIPLE_SELECTION_FEATURES signals")
                except Exception as conn_err:
                    logger.debug(f"  Could not reconnect signals: {conn_err}")

        except Exception as e:
            logger.warning(f"Error in _sync_widgets_from_qgis_selection: {type(e).__name__}: {e}")

    def _forget_choice(self, empty: bool) -> None:
        """What EXPLORING held of the layer is replaced by a choice made in a widget of a panel: neither what was read
        for the choice before, nor, once nothing is chosen (``empty``), what it keeps to find a lost choice again."""
        dw = self._dockwidget
        cache, layer_id = getattr(dw, '_exploring_cache', None), dw.current_layer.id()
        if cache is not None:
            for name in ('single_selection', 'multiple_selection', 'custom_selection'):
                cache.invalidate(layer_id, name)
        if not empty:
            return
        dw._last_single_selection_fid = dw._last_multiple_selection_fids = None
        picker = dw.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]
        with SignalBlocker(picker):
            picker.deselect_all('De-select All')
        dw._update_exploring_buttons_state()

    def forget_ticks(self, gone) -> None:
        """The rows ``gone`` of the list of several features are no longer chosen: Undo or Redo hid them, and the list
        let them go (ui/controllers/whole_choices.py, ``let_go``). While « Several » is in use, what is selected on
        the map follows, without a zoom; else it is the choice of another group, and « One » alone is linked again."""
        dw = self._dockwidget
        layer, several = dw.current_layer, dw.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]
        left = [row[1] for row in several.currentSelectedFeatures() or [] if str(row[1]) not in gone]
        several.setCheckedFeatureIds(left, emit_signal=False)
        if getattr(dw, '_last_multiple_selection_layer_id', None) == layer.id():
            kept = [fid for fid in dw._last_multiple_selection_fids or [] if str(fid) not in gone]
            dw._last_multiple_selection_fids = kept or None
        cache = getattr(dw, '_exploring_cache', None)
        if cache is not None:
            cache.invalidate(layer.id(), 'multiple_selection')
        if dw.current_exploring_groupbox != 'multiple_selection':
            self.exploring_link_widgets()  # now: the follower of the lists does it a moment later
            return
        still, dw._suppress_tracking_zoom = getattr(dw, '_suppress_tracking_zoom', False), True
        try:
            self.exploring_features_changed(several.checkedItems(), True)
        finally:
            dw._suppress_tracking_zoom = still

    def _sync_single_selection_from_qgis(self, selected_features, selected_count) -> None:
        """
        Sync single selection widget with QGIS selection.

        v3.1 Sprint 7: Migrated from dockwidget._sync_single_selection_from_qgis.
        FIX 2026-01-15 v6: Also save FID for recovery and update button states.
        """
        try:
            if selected_count < 1:
                return

            feature = selected_features[0]
            feature_id = feature.id()

            feature_picker = self._dockwidget.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"]
            current_feature = feature_picker.feature()

            # Skip if already showing this feature
            if current_feature and current_feature.isValid() and current_feature.id() == feature_id:
                logger.debug(f"_sync_single: Already showing feature {feature_id}")
                return

            logger.info(f"Syncing single selection to feature ID {feature_id}")

            # FIX 2026-01-18 v5: Don't reset _syncing_from_qgis here - it's managed at parent level
            # in _sync_widgets_from_qgis_selection to protect the entire sync process
            feature_picker.setFeature(feature_id)

            # FIX 2026-01-15 v6: Save FID for recovery
            self._dockwidget._last_single_selection_fid = feature_id
            self._dockwidget._last_single_selection_layer_id = self._dockwidget.current_layer.id()

            # FIX 2026-01-15: Force visual refresh
            feature_picker.update()
            feature_picker.repaint()

            # FIX 2026-01-15 v6: Update button states after sync
            self._dockwidget._update_exploring_buttons_state()

            logger.info(f"  ✓ Single selection synced to feature {feature_id}")

        except Exception as e:
            logger.warning(f"Error in _sync_single_selection_from_qgis: {type(e).__name__}: {e}")

    def _sync_multiple_selection_from_qgis(self, selected_features, selected_count) -> None:
        """
        Sync multiple selection widget with QGIS selection.

        FIX 2026-01-18: Use setCheckedFeatureIds() to properly update visual checkboxes.
        Previous implementation only stored data without updating UI.

        FIX 2026-01-18 v2: Ensure list is populated before trying to check items.
        FIX 2026-01-18 v3: Always ensure expression is valid before calling setDisplayExpression.
        """
        logger.info(f"_sync_multiple_selection_from_qgis: Syncing {selected_count} features to widget")

        try:
            if selected_count == 0:
                return

            # Get the multiple selection widget
            multi_widget = self._dockwidget.widgets.get("EXPLORING", {}).get("MULTIPLE_SELECTION_FEATURES", {}).get("WIDGET")
            if not multi_widget:
                logger.warning("_sync_multiple_selection_from_qgis: Multiple selection widget not found")
                return

            # FIX 2026-01-18 v9: Block signals during sync to prevent feedback loops
            # The updatingCheckedItemList signal can be emitted by various widget operations
            # and trigger exploring_features_changed which resets the selection
            with SignalBlocker(multi_widget):
                # Get primary key field for proper ID extraction
                layer_props = self._dockwidget.PROJECT_LAYERS.get(self._dockwidget.current_layer.id(), {})
                pk_name = layer_props.get("infos", {}).get("primary_key_name")

                # 2026-12-26: the filter changed since, by Unfilter or a panel: a feature it left out had no row to tick
                # Many are read by a task, and the rows of the list with them (tickSelected)
                many = selected_count > len(selected_features)
                follow_filter = getattr(multi_widget, 'follow_filter', None)
                if callable(follow_filter) and not many:
                    follow_filter()

                # FIX 2026-01-18 v12: Check if list widget exists AND has items before deciding to rebuild
                layer_id = self._dockwidget.current_layer.id()
                list_needs_rebuild = False

                if not hasattr(multi_widget, 'list_widgets') or layer_id not in multi_widget.list_widgets:
                    list_needs_rebuild = True
                    logger.info("  📋 List widget missing")
                elif multi_widget.list_widgets[layer_id].count() == 0:
                    list_needs_rebuild = True
                    logger.info("  📋 List is empty")
                else:
                    logger.info(f"  📋 List already populated with {multi_widget.list_widgets[layer_id].count()} items - skipping rebuild")

                # Only rebuild list if necessary - don't clear an existing populated list!
                if list_needs_rebuild:
                    logger.info("  📋 Building list...")
                    # Get display expression - ENSURE we have a valid expression
                    display_expr = layer_props.get("exploring", {}).get("multiple_selection_expression", "")

                    # FIX 2026-01-18 v3: If display_expr is empty, use fallback
                    if not display_expr or display_expr.strip() == '':
                        if pk_name:
                            display_expr = pk_name
                        else:
                            # Use first field as absolute fallback
                            fields = self._dockwidget.current_layer.fields()
                            if fields.count() > 0:
                                display_expr = fields[0].name()
                            else:
                                display_expr = "$id"  # Ultimate fallback
                        logger.debug(f"  Using fallback display expression: '{display_expr}'")

                    # First ensure the list widget structure exists
                    if not hasattr(multi_widget, 'list_widgets') or layer_id not in multi_widget.list_widgets:
                        multi_widget.setLayer(self._dockwidget.current_layer, layer_props, skip_task=True, preserve_checked=False)

                    # Now populate with the expression
                    multi_widget.setDisplayExpression(display_expr, skip_task=False, preserve_checked=False)

                    if hasattr(multi_widget, 'list_widgets') and layer_id in multi_widget.list_widgets:
                        logger.info(f"  ✓ List populated with {multi_widget.list_widgets[layer_id].count()} items")

                if many:
                    self._tick_what_is_selected(multi_widget)
                    return

                # Build the selection list from selected features
                feature_ids = []
                for f in selected_features:
                    if f and f.isValid():
                        # Try to get the primary key value for proper matching
                        if pk_name and pk_name in [field.name() for field in f.fields()]:
                            try:
                                pk_value = f[pk_name]
                                feature_ids.append(pk_value)
                            except (KeyError, IndexError):
                                feature_ids.append(f.id())
                        else:
                            feature_ids.append(f.id())

                if not feature_ids:
                    return

                # Store FIDs for recovery
                self._dockwidget._last_multiple_selection_fids = feature_ids
                self._dockwidget._last_multiple_selection_layer_id = self._dockwidget.current_layer.id()

                # Update the widget's checked items using the NEW method
                # FIX 2026-01-18 v5: Don't reset _syncing_from_qgis here - it's managed at parent level
                # in _sync_widgets_from_qgis_selection to protect the entire sync process
                # FIX 2026-01-18: Use setCheckedFeatureIds with emit_signal=False to prevent feedback loop
                if hasattr(multi_widget, 'setCheckedFeatureIds'):
                    checked_count = multi_widget.setCheckedFeatureIds(feature_ids, emit_signal=False)
                    logger.info(f"  ✓ Synced {checked_count}/{len(feature_ids)} features to multiple selection widget (no signal)")
                elif hasattr(multi_widget, 'list_widgets') and self._dockwidget.current_layer.id() in multi_widget.list_widgets:
                    # Fallback: use list_widgets with new setCheckedByFeatureIds method
                    list_widget = multi_widget.list_widgets[self._dockwidget.current_layer.id()]
                    if hasattr(list_widget, 'setCheckedByFeatureIds'):
                        checked_count = list_widget.setCheckedByFeatureIds(feature_ids, multi_widget)
                        logger.info(f"  ✓ Synced {checked_count}/{len(feature_ids)} features via list_widget.setCheckedByFeatureIds")
                    else:
                        # Last resort fallback (old behavior - won't update UI)
                        selection_data = [[str(fid), fid, True] for fid in feature_ids]
                        list_widget.setSelectedFeaturesList(selection_data)
                        logger.warning("  ⚠️ Used old setSelectedFeaturesList (UI may not update)")

                # Update button states after sync
                self._dockwidget._update_exploring_buttons_state()

        except Exception as e:
            logger.warning(f"_sync_multiple_selection_from_qgis error: {type(e).__name__}: {e}")

    def _tick_what_is_selected(self, picker) -> None:
        """Too many features are selected on the map to be read at once: « Several » ticks them as they come."""
        dw = self._dockwidget
        layer, cache = dw.current_layer, getattr(dw, '_exploring_cache', None)
        if cache is not None:
            cache.invalidate(layer.id(), 'multiple_selection')  # Filter reads the ones to come

        def ticked(keys):
            if dw.current_layer is layer:
                dw._last_multiple_selection_fids, dw._last_multiple_selection_layer_id = keys, layer.id()
                dw._update_exploring_buttons_state()
                dw.refresh_selection_strip()
        picker.tickSelected(ticked)

    # === Utility ===

    def __repr__(self) -> str:
        """String representation for debugging."""
        layer_name = self._current_layer.name() if self._current_layer else 'None'
        return (
            "<ExploringController "
            f"layer={layer_name} "
            f"field={self._current_field} "
            f"selected={len(self._selected_features)}>"
        )
