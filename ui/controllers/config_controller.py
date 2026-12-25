"""
Configuration Controller for FilterMate.

Manages the Settings tab and configuration operations.
Extracted from filter_mate_dockwidget.py (lines 5074-5777).

Story: MIG-070
Phase: 6 - God Class DockWidget Migration
"""

from typing import TYPE_CHECKING, Any, Dict, Optional, List
import logging
import json

from qgis.PyQt.QtCore import pyqtSignal, Qt, QTimer

from .base_controller import BaseController

if TYPE_CHECKING:
    from filter_mate_dockwidget import FilterMateDockWidget
    from ...filtermate_core.services.filter_service import FilterService
    from ...adapters.qgis.signals.signal_manager import SignalManager

logger = logging.getLogger(__name__)


class ConfigController(BaseController):
    """
    Controller for configuration management.

    Handles:
    - Theme changes (dark/light mode)
    - UI profile changes (compact/normal/auto)
    - Action bar position/alignment
    - Export settings (style, format)
    - Configuration persistence (save/load/cancel)

    Signals:
        config_changed: Emitted when any configuration value changes (key, value)
        theme_changed: Emitted when theme changes (theme_name)
        profile_changed: Emitted when UI profile changes (profile_name)

    Extracted methods from filter_mate_dockwidget.py:
    - data_changed_configuration_model() (lines 5286-5320)
    - _apply_theme_change() (lines 5323-5368)
    - _apply_ui_profile_change() (lines 5370-5428)
    - _apply_action_bar_position_change() (lines 5430-5497)
    - _apply_export_style_change() (lines 5499-5539)
    - _apply_export_format_change() (lines 5541-5582)
    - apply_pending_config_changes() (lines 5584-5625)
    - cancel_pending_config_changes() (lines 5627-5675)

    Example:
        controller = ConfigController(dockwidget)
        controller.setup()

        # React to config changes
        controller.config_changed.connect(on_config_changed)
        controller.theme_changed.connect(on_theme_changed)

        # Apply or cancel pending changes
        controller.apply_pending_config_changes()
        controller.cancel_pending_config_changes()
    """

    # Qt Signals
    config_changed = pyqtSignal(str, object)  # key, value
    theme_changed = pyqtSignal(str)  # theme name
    profile_changed = pyqtSignal(str)  # profile name

    def __init__(
        self,
        dockwidget: 'FilterMateDockWidget',
        filter_service: Optional['FilterService'] = None,
        signal_manager: Optional['SignalManager'] = None
    ) -> None:
        """
        Initialize the configuration controller.

        Args:
            dockwidget: Parent FilterMateDockWidget instance
            filter_service: Optional filter service for business logic
            signal_manager: Optional centralized signal manager
        """
        super().__init__(dockwidget, filter_service, signal_manager)
        self._pending_changes: List[Dict[str, Any]] = []
        self._changes_pending: bool = False
        self._initialized: bool = False

    @property
    def pending_changes(self) -> List[Dict[str, Any]]:
        """Get list of pending configuration changes."""
        return self._pending_changes

    @property
    def has_pending_changes(self) -> bool:
        """Check if there are pending changes."""
        return self._changes_pending and len(self._pending_changes) > 0

    def setup(self) -> None:
        """
        Initialize configuration controller.

        Called once during dockwidget initialization.
        Connects signals and initializes state.
        """
        logger.debug("ConfigController.setup() called")
        self._initialized = True

    def teardown(self) -> None:
        """
        Clean up the controller.

        Called when dockwidget is closing.
        """
        self._disconnect_all_signals()
        self._pending_changes.clear()
        self._changes_pending = False
        logger.debug("ConfigController.teardown() completed")

    def on_tab_activated(self) -> None:
        """Called when Settings tab becomes active."""
        super().on_tab_activated()
        logger.debug("ConfigController tab activated")

    def on_tab_deactivated(self) -> None:
        """Called when switching away from Settings tab."""
        super().on_tab_deactivated()
        logger.debug("ConfigController tab deactivated")

    # === Configuration Change Tracking ===

    def data_changed_configuration_model(self, input_data: Any = None) -> None:
        """
        Apply configuration changes immediately (live, no OK/Cancel).

        Called when user edits a value in the configuration tree view.
        LANGUAGE is handled by ConfigModelManager._try_live_language_change.

        Args:
            input_data: The QStandardItem that was changed
        """
        if not self._initialized:
            return

        if input_data is None:
            return

        try:
            index = input_data.index()
            if not index.isValid():
                return
            # Use item's own model (not config_view.model which may be a proxy)
            source_model = index.model()
            if not source_model or not hasattr(source_model, 'itemFromIndex'):
                return
            item_key = source_model.itemFromIndex(
                index.siblingAtColumn(0)
            )

            # Build path to changed item
            items_keys_values_path = []
            while item_key is not None:
                items_keys_values_path.append(item_key.data(Qt.ItemDataRole.DisplayRole))
                item_key = item_key.parent()

            items_keys_values_path.reverse()

            change = {
                'path': items_keys_values_path,
                'index': index,
                'item': input_data
            }

            logger.info(
                f"Configuration change (live): {' → '.join(items_keys_values_path)}"
            )

            # LANGUAGE save is handled by ConfigModelManager._try_live_language_change
            if 'LANGUAGE' in items_keys_values_path:
                return

            # Compared after the save: the tree shows translated section names
            layer_kinds_before = self._layer_kind_flags()
            target_options_before = self._target_option_flags()

            # Apply the change handler
            changes_summary: List[str] = []

            if 'ICONS' in items_keys_values_path:
                self._apply_icon_change(change, changes_summary)

            self._apply_theme_change(change, changes_summary)
            self._apply_ui_profile_change(change, changes_summary)
            self._apply_action_bar_position_change(change, changes_summary)
            self._apply_export_style_change(change, changes_summary)
            self._apply_export_format_change(change, changes_summary)

            # Save immediately
            self._save_configuration()
            self._apply_layer_kinds_change(layer_kinds_before, changes_summary)
            self._apply_target_options_change(target_options_before, changes_summary)
            self._apply_sections_change(items_keys_values_path, changes_summary)
            self._apply_exploring_tools_change(items_keys_values_path, changes_summary)
            self._apply_margin_tools_change(items_keys_values_path, changes_summary)
            self._apply_layout_preset_change(items_keys_values_path, changes_summary)

            if changes_summary:
                logger.info(f"Applied live: {', '.join(changes_summary)}")

            if hasattr(self.dockwidget, 'refresh_ui_responsiveness_params'):
                self.dockwidget.refresh_ui_responsiveness_params()

            key = items_keys_values_path[-1] if items_keys_values_path else ''
            self.config_changed.emit(key, None)

        except Exception as e:
            logger.error(f"Error applying configuration change: {e}")

    # === The layout by name (APP.DOCKWIDGET.LAYOUT_PRESET) ===

    def _apply_layout_preset_change(self, path, changes_summary: List[str]) -> None:
        """A layout chosen in the tree, or by the agent, is put in place once this edit is over; after any other
        change the name follows what there is (a setting of the layout, a section turned on or off:
        ui/layout/layout_preset.py). The panel naming the layout itself changes nothing more."""
        from ..layout import layout_preset
        dock = self.dockwidget
        if 'LAYOUT_PRESET' in (path or ()):
            if layout_preset.naming():
                return
            name = layout_preset.chosen(getattr(dock, 'CONFIG_DATA', None))
            layout_preset.put_soon(dock, name)
            changes_summary.append(f"layout ({name})")
            return
        layout_preset.refresh_soon(dock)

    # === Sections (FILTERING / EXPORTING) ===

    def _apply_sections_change(self, _path, changes_summary: List[str]) -> None:
        """APP.OPTIONS.FILTERING / EXPORTING ``enabled`` switched: the section shown or hidden at once. Read from
        the saved configuration (the tree may show translated names): nothing happens when no section changed."""
        apply_options = getattr(self.dockwidget, 'apply_section_options', None)
        if callable(apply_options):
            changed = apply_options()
            if changed:
                changes_summary.append(f"sections ({', '.join(changed)})")
                if [what for what in changed if what != 'height']:
                    # Not for SECTION_HEIGHT alone: the rows need the same height spread or not, the sizes stay.
                    self._resize_section_panels()

    def _resize_section_panels(self) -> None:
        """What the dock and the panels of its sections show changed: they are sized again
        (APP.DOCKWIDGET.PANEL_SIZING, ui/layout/section_panels.py)."""
        panels = getattr(self.dockwidget, '_fm_panels', None)
        if panels is not None:
            try:
                panels.resize_soon()
            except Exception as e:  # the dock went away: nothing to size
                logger.debug(f"Section panels not sized: {e}")

    # === The tools of the EXPLORING rail ===

    def _apply_exploring_tools_change(self, path, changes_summary: List[str]) -> None:
        """APP.DOCKWIDGET.EXPLORING_TOOLS edited (the tree, the agent, the setup, the menu of the rail): the rail of the
        layer shown is laid out again at once. The tree shows translated names, so the section is told by the
        name of the setting (``*_hidden``)."""
        if not any(isinstance(part, str) and part.endswith('_hidden') and not part.endswith('_margin_hidden')
                   for part in path or ()):
            return
        apply_tools = getattr(self.dockwidget, 'apply_exploring_tools', None)
        if callable(apply_tools):
            apply_tools()
            changes_summary.append("EXPLORING tools")

    # === The buttons of the margin of the panels ===

    def _apply_margin_tools_change(self, path, changes_summary: List[str]) -> None:
        """APP.DOCKWIDGET.MARGIN_TOOLS edited (the tree, the agent, the right-click of a margin): the margins of the
        panels open say it at once. The tree shows translated names, so the section is told by the name of the setting
        (``*_margin_hidden``)."""
        if not any(isinstance(part, str) and part.endswith('_margin_hidden') for part in path or ()):
            return
        apply_margins = getattr(self.dockwidget, 'apply_margin_tools', None)
        if callable(apply_margins):
            apply_margins()
            changes_summary.append("margin buttons")

    # === Layer kinds (raster / point cloud) ===

    @staticmethod
    def _layer_kind_flags() -> Optional[tuple]:
        """``(point clouds, rasters)`` usable now (option on and QGIS able to filter them); None when unreadable."""
        try:
            from ...adapters.qgis.point_cloud_capability import get_point_cloud_layer_type, get_raster_layer_type
            return get_point_cloud_layer_type() is not None, get_raster_layer_type() is not None
        except Exception as e:
            logger.debug(f"Layer kind flags unreadable: {e}")
            return None

    def _apply_layer_kinds_change(self, before: Optional[tuple], changes_summary: List[str]) -> None:
        """APP.OPTIONS.POINT_CLOUD / RASTER ``enabled`` switched: register or unregister those layers
        (FilterMateApp.apply_layer_kind_options), once the editor has committed the value."""
        after = self._layer_kind_flags()
        if before is None or after is None or after == before:
            return
        # FilterMateApp sets dock.filter_mate_app (dock.app only in its legacy mode).
        app = getattr(self.dockwidget, 'filter_mate_app', None) or getattr(self.dockwidget, 'app', None)
        apply_options = getattr(app, 'apply_layer_kind_options', None)
        if callable(apply_options):
            QTimer.singleShot(0, apply_options)
            changes_summary.append(f"layer kinds (point clouds={after[0]}, rasters={after[1]})")

    @staticmethod
    def _target_option_flags() -> Optional[tuple]:
        """``(rasters, point clouds)`` listed as targets of a vector source (CROSS_FILTER); None when unreadable."""
        try:
            from ...adapters.qgis.point_cloud_capability import (
                is_vector_source_point_cloud_targets_enabled, is_vector_source_raster_targets_enabled)
            return is_vector_source_raster_targets_enabled(), is_vector_source_point_cloud_targets_enabled()
        except Exception as e:
            logger.debug(f"Target options unreadable: {e}")
            return None

    def _apply_target_options_change(self, before: Optional[tuple], changes_summary: List[str]) -> None:
        """CROSS_FILTER ``vector_source_raster_targets`` / ``vector_source_point_cloud_targets`` switched:
        fill the FILTERING targets list again, each listed layer kept as it is on screen (PropertyController)."""
        after = self._target_option_flags()
        if before is None or after is None or after == before:
            return
        integration = getattr(self.dockwidget, '_controller_integration', None)
        properties = getattr(integration, 'property_controller', None)
        if properties is not None:
            QTimer.singleShot(0, properties.refill_layers_to_filter)
            changes_summary.append(f"targets of a vector source (rasters={after[0]}, point clouds={after[1]})")

    # === Immediate (Live Preview) Changes ===

    def _apply_immediate_changes(self, change: Dict[str, Any]) -> None:
        """Apply changes that should take effect immediately (live preview).

        Language and theme changes are applied as soon as the user selects
        a new value, without waiting for OK. This gives instant feedback.
        OK persists the change to disk; Cancel reverts it.
        """
        path = change['path']
        changes_summary: List[str] = []
        try:
            if 'LANGUAGE' in path:
                self._apply_language_change(change, changes_summary)
            elif 'ACTIVE_THEME' in path:
                self._apply_theme_change(change, changes_summary)
        except Exception as e:
            logger.warning(f"_apply_immediate_changes failed: {e}")

    # === Apply Configuration Changes ===

    def apply_pending_config_changes(self) -> bool:
        """
        Apply all pending configuration changes when OK button is clicked.

        Applies each change handler, then saves once at the end.

        Returns:
            True if changes were applied successfully, False otherwise
        """
        if not self.has_pending_changes:
            logger.info("No pending configuration changes to apply")
            return True

        logger.info(
            f"Applying {len(self._pending_changes)} pending configuration change(s)"
        )

        changes_summary: List[str] = []

        try:
            for change in self._pending_changes:
                items_keys_values_path = change['path']

                # Handle ICONS changes
                if 'ICONS' in items_keys_values_path:
                    self._apply_icon_change(change, changes_summary)

                # Apply specialized change handlers
                self._apply_theme_change(change, changes_summary)
                self._apply_ui_profile_change(change, changes_summary)
                self._apply_action_bar_position_change(change, changes_summary)
                self._apply_export_style_change(change, changes_summary)
                self._apply_export_format_change(change, changes_summary)
                self._apply_language_change(change, changes_summary)

            # Save once after all changes are applied
            self._save_configuration()

            # Clear pending changes
            self._pending_changes.clear()
            self._changes_pending = False
            self._update_buttonbox_state(enabled=False)

            # Refresh runtime UI params (debounce timers, etc.)
            if hasattr(self.dockwidget, 'refresh_ui_responsiveness_params'):
                self.dockwidget.refresh_ui_responsiveness_params()

            if changes_summary:
                logger.info(f"Applied changes: {', '.join(changes_summary)}")

            return True

        except Exception as e:
            logger.error(f"Error applying configuration changes: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False

    def cancel_pending_config_changes(self) -> None:
        """
        Cancel pending configuration changes when Cancel button is clicked.

        Reloads configuration from file to revert changes in tree view.
        If language was previewed, reverts the translator to the saved locale.
        """
        if not self.has_pending_changes:
            logger.info("No pending configuration changes to cancel")
            return

        logger.info(
            f"Cancelling {len(self._pending_changes)} pending configuration change(s)"
        )

        # Check if language was among the pending changes
        had_language_change = any(
            'LANGUAGE' in c.get('path', []) for c in self._pending_changes
        )

        try:
            # Disconnect signal BEFORE replacing model to avoid stale references
            if hasattr(self.dockwidget, '_config_model_manager'):
                self.dockwidget._config_model_manager.disconnect_config_model_signal()

            # Reload configuration from file (replaces model)
            self._reload_configuration()

            # Reconnect signal to the NEW model
            if hasattr(self.dockwidget, '_config_model_manager'):
                self.dockwidget._config_model_manager.connect_config_model_signal()

            # Revert language translator if it was previewed
            if had_language_change:
                try:
                    saved_locale = (self.dockwidget.CONFIG_DATA
                                    .get('APP', {})
                                    .get('DOCKWIDGET', {})
                                    .get('LANGUAGE', {})
                                    .get('value', 'auto'))
                    from qgis.utils import plugins
                    from ...core.domain.plugin_package import PLUGIN_PACKAGE
                    plugin = plugins.get(PLUGIN_PACKAGE)
                    if plugin and hasattr(plugin, 'reload_translator'):
                        plugin.reload_translator(saved_locale)
                        if hasattr(plugin, 'retranslate_actions'):
                            plugin.retranslate_actions()
                        if hasattr(self.dockwidget, 'retranslate_all_ui'):
                            self.dockwidget.retranslate_all_ui()
                        logger.info(f"Language reverted to saved: {saved_locale}")
                except Exception as e:
                    logger.warning(f"Could not revert language: {e}")

            # Clear pending changes
            self._pending_changes.clear()
            self._changes_pending = False
            self._update_buttonbox_state(enabled=False)

            logger.info("Configuration changes cancelled successfully")

        except Exception as e:
            logger.error(f"Error cancelling configuration changes: {e}")
            self._show_error(self.tr("Error cancelling changes: {0}").format(str(e)))

    # === Specialized Change Handlers ===

    def _apply_theme_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply ACTIVE_THEME configuration change.

        Detects theme from config change and applies it using StyleLoader.
        Supports 'auto', 'default', 'dark', and 'light' themes.

        Args:
            change: Change dictionary with 'path', 'index', 'item'
            changes_summary: List to append change description to
        """
        items_keys_values_path = change['path']
        index = change['index']

        if 'ACTIVE_THEME' not in items_keys_values_path:
            return

        try:
            value_item = self.dockwidget.config_view.model.itemFromIndex(
                index.siblingAtColumn(1)
            )
            value_data = value_item.data(Qt.ItemDataRole.UserRole)

            # Handle ChoicesType format (dict with 'value' and 'choices')
            if isinstance(value_data, dict) and 'value' in value_data:
                new_theme_value = value_data['value']
            else:
                new_theme_value = value_item.data(Qt.ItemDataRole.DisplayRole) if value_item else None

            if new_theme_value:
                logger.info(f"ACTIVE_THEME changed to: {new_theme_value}")

                # Through the theme manager: it re-applies the stylesheet and notifies the icon manager,
                # the button styler and the CONFIGURATION view ('default' means auto there).
                manager = getattr(self.dockwidget, '_theme_manager', None)
                if manager is not None:
                    manager.set_theme(new_theme_value)
                else:
                    try:
                        from ..styles import StyleLoader  # "from ui.styles" failed inside the plugin package
                    except ImportError:
                        logger.warning("StyleLoader not available")
                        return
                    StyleLoader.set_theme_from_config(
                        self.dockwidget.dockWidgetContents,
                        self.dockwidget.CONFIG_DATA,
                        None if new_theme_value == 'auto' else new_theme_value
                    )
                    if hasattr(self.dockwidget, '_refresh_config_view_theme'):
                        self.dockwidget._refresh_config_view_theme()

                # 2026-11-12: a new stylesheet gives the section headers of the QToolBox their size hint again
                # (42 px instead of 34): the dimensions of the profile are applied again, as a profile change does.
                if hasattr(self.dockwidget, 'apply_dynamic_dimensions'):
                    self.dockwidget.apply_dynamic_dimensions()

                changes_summary.append(f"Theme: {new_theme_value}")
                self.theme_changed.emit(new_theme_value)

        except Exception as e:
            logger.error(f"Error applying ACTIVE_THEME change: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def _apply_ui_profile_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply UI_PROFILE configuration change.

        Updates UIConfig with new profile (auto/compact/normal/hidpi) and
        re-applies dynamic dimensions.

        Args:
            change: Change dictionary with 'path', 'index', 'item'
            changes_summary: List to append change description to
        """
        items_keys_values_path = change['path']
        index = change['index']

        if 'UI_PROFILE' not in items_keys_values_path:
            return

        try:
            value_item = self.dockwidget.config_view.model.itemFromIndex(
                index.siblingAtColumn(1)
            )
            value_data = value_item.data(Qt.ItemDataRole.UserRole)

            # Handle ChoicesType format
            if isinstance(value_data, dict) and 'value' in value_data:
                new_profile_value = value_data['value']
            else:
                new_profile_value = value_item.data(Qt.ItemDataRole.DisplayRole) if value_item else None

            if new_profile_value:
                logger.info(f"UI_PROFILE changed to: {new_profile_value}")

                # 2026-11-06: was `from ui.config import ...`, which fails in QGIS (the plugin root is
                # not on sys.path), and detect_optimal_profile() did not exist: this setting did nothing.
                from ..config import UIConfig

                profile = UIConfig.resolve_profile(new_profile_value)
                UIConfig.set_profile(profile)
                logger.info(f"Switched to {profile.name} profile")

                # Re-apply dynamic dimensions with new profile
                if hasattr(self.dockwidget, 'apply_dynamic_dimensions'):
                    self.dockwidget.apply_dynamic_dimensions()
                # ...and its splitter settings (handle, least heights): the sizes they impose are part of the profile.
                splitter_manager = getattr(self.dockwidget, '_splitter_manager', None)
                if splitter_manager:
                    splitter_manager.apply()
                # The buttons and their bars at the sizes of the new profile: set at startup and when the bar
                # moves only, they kept the sizes of the older profile until a restart (2026-11-17, review).
                bar_manager = getattr(self.dockwidget, '_action_bar_manager', None)
                if bar_manager is not None:
                    bar_manager.apply_size_constraints()
                    bar_manager.sync_sections()
                # The splitter just sized the stacks for the profile: they fit their open sections again.
                refit = getattr(self.dockwidget, '_refit_sections_after_dimensions', None)
                if callable(refit):
                    refit()
                self._resize_section_panels()  # rows, headers and buttons at the heights of the new profile

                profile_display = UIConfig.get_profile_name().upper()
                logger.info(f"UI profile changed to {profile_display} mode")

                changes_summary.append(f"Profile: {new_profile_value}")
                self.profile_changed.emit(new_profile_value)

        except Exception as e:
            logger.error(f"Error applying UI_PROFILE change: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def _apply_action_bar_position_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply ACTION_BAR_POSITION or ACTION_BAR_VERTICAL_ALIGNMENT change.

        Updates the action bar layout position/alignment dynamically.

        Args:
            change: Change dictionary with 'path', 'index', 'item'
            changes_summary: List to append change description to
        """
        items_keys_values_path = change['path']
        index = change['index']

        is_position_change = (
            'ACTION_BAR_POSITION' in items_keys_values_path
            and 'VERTICAL' not in items_keys_values_path
        )
        is_alignment_change = 'ACTION_BAR_VERTICAL_ALIGNMENT' in items_keys_values_path

        if not is_position_change and not is_alignment_change:
            return

        try:
            value_item = self.dockwidget.config_view.model.itemFromIndex(
                index.siblingAtColumn(1)
            )
            value_data = value_item.data(Qt.ItemDataRole.UserRole)

            # Handle ChoicesType format
            if isinstance(value_data, dict) and 'value' in value_data:
                new_value = value_data['value']
            else:
                new_value = value_item.data(Qt.ItemDataRole.DisplayRole) if value_item else None

            if new_value:
                if is_position_change:
                    logger.info(f"ACTION_BAR_POSITION changed to: {new_value}")
                    if hasattr(self.dockwidget, '_action_bar_manager'):
                        self.dockwidget._action_bar_manager.set_position(new_value)
                        self._resize_section_panels()  # the buttons under each section, or back in one bar
                    changes_summary.append(f"Action bar: {new_value}")
                elif is_alignment_change:
                    logger.info(f"ACTION_BAR_VERTICAL_ALIGNMENT changed to: {new_value}")
                    if hasattr(self.dockwidget, '_action_bar_manager'):
                        self.dockwidget._action_bar_manager.set_vertical_alignment(new_value)
                    changes_summary.append(f"Action bar alignment: {new_value}")

        except Exception as e:
            logger.error(f"Error applying action bar change: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def _apply_export_style_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply STYLES_TO_EXPORT configuration change.

        Updates the export style combobox with new value.

        Args:
            change: Change dictionary with 'path', 'index', 'item'
            changes_summary: List to append change description to
        """
        items_keys_values_path = change['path']
        index = change['index']

        if 'STYLES_TO_EXPORT' not in items_keys_values_path:
            return

        try:
            value_item = self.dockwidget.config_view.model.itemFromIndex(
                index.siblingAtColumn(1)
            )
            value_data = value_item.data(Qt.ItemDataRole.UserRole)

            # Handle ChoicesType format
            if isinstance(value_data, dict) and 'value' in value_data:
                new_style_value = value_data['value']
            else:
                new_style_value = value_item.data(Qt.ItemDataRole.DisplayRole) if value_item else None

            widgets = getattr(self.dockwidget, 'widgets', {})
            if new_style_value and 'STYLES_TO_EXPORT' in widgets.get('EXPORTING', {}):
                logger.info(f"STYLES_TO_EXPORT changed to: {new_style_value}")

                style_combo = widgets["EXPORTING"]["STYLES_TO_EXPORT"]["WIDGET"]
                index_to_set = style_combo.findText(new_style_value)
                if index_to_set >= 0:
                    style_combo.setCurrentIndex(index_to_set)
                    logger.info(f"Export style updated to: {new_style_value}")
                    changes_summary.append(f"Style: {new_style_value}")

        except Exception as e:
            logger.error(f"Error applying STYLES_TO_EXPORT change: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def _apply_export_format_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply DATATYPE_TO_EXPORT configuration change.

        Updates the export format combobox with new value.

        Args:
            change: Change dictionary with 'path', 'index', 'item'
            changes_summary: List to append change description to
        """
        items_keys_values_path = change['path']
        index = change['index']

        if 'DATATYPE_TO_EXPORT' not in items_keys_values_path:
            return

        try:
            value_item = self.dockwidget.config_view.model.itemFromIndex(
                index.siblingAtColumn(1)
            )
            value_data = value_item.data(Qt.ItemDataRole.UserRole)

            # Handle ChoicesType format
            if isinstance(value_data, dict) and 'value' in value_data:
                new_format_value = value_data['value']
            else:
                new_format_value = value_item.data(Qt.ItemDataRole.DisplayRole) if value_item else None

            widgets = getattr(self.dockwidget, 'widgets', {})
            if new_format_value and 'DATATYPE_TO_EXPORT' in widgets.get('EXPORTING', {}):
                logger.info(f"DATATYPE_TO_EXPORT changed to: {new_format_value}")

                format_combo = widgets["EXPORTING"]["DATATYPE_TO_EXPORT"]["WIDGET"]
                index_to_set = format_combo.findText(new_format_value)
                if index_to_set >= 0:
                    format_combo.setCurrentIndex(index_to_set)
                    logger.info(f"Export format updated to: {new_format_value}")
                    changes_summary.append(f"Format: {new_format_value}")

        except Exception as e:
            logger.error(f"Error applying DATATYPE_TO_EXPORT change: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def _apply_language_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply LANGUAGE configuration change.

        Reloads the Qt translator with the new locale so that all tr() calls
        return text in the selected language without restarting QGIS.
        Reads the value directly from the changed item (robust, no index navigation).
        """
        if 'LANGUAGE' not in change['path']:
            return

        logger.info(f"_apply_language_change: path={change['path']}")

        try:
            # Read value directly from the changed item (most robust approach)
            item = change['item']
            new_locale = None

            # Try UserRole first (ChoicesType stores dict with 'value' key)
            value_data = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(value_data, dict) and 'value' in value_data:
                new_locale = value_data['value']
            elif isinstance(value_data, str):
                new_locale = value_data

            # Fallback: try reading from sibling column via index
            if not new_locale:
                index = change.get('index')
                if index and index.isValid():
                    sibling = index.siblingAtColumn(1)
                    if sibling.isValid():
                        model = self.dockwidget.config_view.model
                        sibling_item = model.itemFromIndex(sibling)
                        if sibling_item:
                            sib_data = sibling_item.data(Qt.ItemDataRole.UserRole)
                            if isinstance(sib_data, dict) and 'value' in sib_data:
                                new_locale = sib_data['value']

            if not new_locale:
                logger.warning("_apply_language_change: could not extract locale from item")
                return

            logger.info(f"LANGUAGE changed to: {new_locale}")

            from qgis.utils import plugins
            from ...core.domain.plugin_package import PLUGIN_PACKAGE
            plugin = plugins.get(PLUGIN_PACKAGE)
            if not plugin or not hasattr(plugin, 'reload_translator'):
                logger.error("_apply_language_change: plugin not found or missing reload_translator")
                return

            plugin.reload_translator(new_locale)

            if hasattr(plugin, 'retranslate_actions'):
                plugin.retranslate_actions()
            if self.dockwidget and hasattr(self.dockwidget, 'retranslate_all_ui'):
                self.dockwidget.retranslate_all_ui()

            # Patch CONFIG_DATA directly so the value persists even if
            # serialize() fails (psycopg2.connection in CURRENT_PROJECT)
            lang_node = (self.dockwidget.CONFIG_DATA
                         .get('APP', {})
                         .get('DOCKWIDGET', {})
                         .get('LANGUAGE'))
            if isinstance(lang_node, dict):
                lang_node['value'] = new_locale

            changes_summary.append(f"Language: {new_locale}")
            logger.info(f"_apply_language_change: complete ({new_locale})")

        except Exception as e:
            logger.error(f"Error applying LANGUAGE change: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def _apply_icon_change(
        self,
        change: Dict[str, Any],
        changes_summary: List[str]
    ) -> None:
        """
        Apply ICONS configuration change.

        Args:
            change: Change dictionary with 'path', 'index', 'item'
            changes_summary: List to append change description to
        """
        items_keys_values_path = change['path']

        try:
            if hasattr(self.dockwidget, 'set_widget_icon'):
                self.dockwidget.set_widget_icon(items_keys_values_path)
                changes_summary.append(
                    f"Icon: {' → '.join(items_keys_values_path[-2:])}"
                )
        except Exception as e:
            logger.error(f"Error applying icon change: {e}")

    # === Configuration Persistence ===

    def _save_configuration(self) -> bool:
        """
        Save current configuration to file.

        Returns:
            True if save successful, False otherwise
        """
        try:
            if hasattr(self.dockwidget, 'save_configuration_model'):
                self.dockwidget.save_configuration_model()
                return True
            return False
        except Exception as e:
            logger.error(f"Error saving configuration: {e}")
            return False

    def _reload_configuration(self) -> bool:
        """
        Reload configuration from file to revert changes.

        Returns:
            True if reload successful, False otherwise
        """
        try:
            from ...config.config import ENV_VARS
            from ..widgets.tree_view import JsonModel

            config_json_path = ENV_VARS.get(
                'CONFIG_JSON_PATH',
                self.dockwidget.plugin_dir + '/config/config.json'
            )

            with open(config_json_path, 'r', encoding='utf-8') as infile:
                self.dockwidget.CONFIG_DATA = json.load(infile)
            # Sync ENV_VARS so all code reading from it sees reverted values
            ENV_VARS["CONFIG_DATA"] = self.dockwidget.CONFIG_DATA

            # Recreate model with original data
            self.dockwidget.config_model = JsonModel(
                data=self.dockwidget.CONFIG_DATA,
                editable_keys=False,
                editable_values=True,
                plugin_dir=self.dockwidget.plugin_dir
            )

            # Update view
            if hasattr(self.dockwidget, 'config_view') and self.dockwidget.config_view is not None:
                self.dockwidget.config_view.setModel(self.dockwidget.config_model)
                self.dockwidget.config_view.model = self.dockwidget.config_model

            self._apply_sections_change(None, [])  # FILTERING / EXPORTING as the configuration put back says
            self._apply_layout_preset_change(None, [])  # the layout named as the settings put back make it
            return True

        except Exception as e:
            logger.error(f"Error reloading configuration: {e}")
            return False

    def get_current_config(self) -> Dict[str, Any]:
        """
        Get the current configuration data.

        Returns:
            Configuration dictionary
        """
        if hasattr(self.dockwidget, 'CONFIG_DATA'):
            return self.dockwidget.CONFIG_DATA
        return {}

    def set_config_value(self, key: str, value: Any) -> bool:
        """
        Set a configuration value programmatically.

        Args:
            key: Configuration key
            value: New value

        Returns:
            True if set successfully, False otherwise
        """
        try:
            if hasattr(self.dockwidget, 'CONFIG_DATA'):
                self.dockwidget.CONFIG_DATA[key] = value
                self.config_changed.emit(key, value)
                return True
            return False
        except Exception as e:
            logger.error(f"Error setting config value: {e}")
            return False

    # === Helper Methods ===

    def clear_pending_changes(self) -> None:
        """Clear all pending changes and disable OK/Cancel buttons.

        Used when a live change (e.g. language) saves and rebuilds the config
        tree immediately, making any stored pending references stale.
        """
        self._pending_changes.clear()
        self._changes_pending = False
        self._update_buttonbox_state(enabled=False)
        logger.debug("Pending config changes cleared (live change applied)")

    def _update_buttonbox_state(self, enabled: bool) -> None:
        """
        Update the OK/Cancel button box state.

        Args:
            enabled: True to enable buttons, False to disable
        """
        if hasattr(self.dockwidget, 'buttonBox'):
            self.dockwidget.buttonBox.setEnabled(enabled)
            logger.debug(f"Configuration buttons {'enabled' if enabled else 'disabled'}")

    def _show_error(self, message: str) -> None:
        """
        Show error message to user.

        Args:
            message: Error message to display
        """
        logger.error(f"UI Error: {message}")
        try:
            from ...infrastructure.feedback import show_error
            show_error(message, "FilterMate")
        except ImportError:
            pass

    def __repr__(self) -> str:
        """String representation for debugging."""
        return (
            "<ConfigController "
            f"pending={len(self._pending_changes)} "
            f"active={self._is_active}>"
        )
