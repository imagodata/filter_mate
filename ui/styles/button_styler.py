"""
Button Styler for FilterMate.

Manages button styling, states, and theme integration.
Extracted from filter_mate_dockwidget.py (lines 1041-1153, 6166-6245).

Story: MIG-068
Phase: 6 - God Class DockWidget Migration
"""

from typing import TYPE_CHECKING, List
import logging
import re

from qgis.PyQt.QtWidgets import QPushButton, QToolButton, QAbstractButton, QSizePolicy, QWidget
from qgis.PyQt.QtCore import Qt, QSize

from .base_styler import StylerBase

if TYPE_CHECKING:
    from filter_mate_dockwidget import FilterMateDockWidget

logger = logging.getLogger(__name__)

RAIL_CHIP = "pushButton_rail_section"  # the chips of ui/widgets/section_rail.py: sized by their rail, not here
# The actions beside the chips: the height of their rail
RAIL_ACTIONS = ("pushButton_module_create", "pushButton_rail_more", "pushButton_duo_list", "pushButton_duo_create")
HALF_BUTTONS = "pushButton_half_"  # those of the line above each half (ui/widgets/half_header.py): its height


class ButtonStyler(StylerBase):
    """
    Manages button styling for FilterMate dockwidget.

    Handles:
    - Checkable button harmonization
    - Button configuration (size, cursor, tooltip)
    - Style application (CSS)
    - State updates (enabled/disabled, checked)

    Extracted methods from filter_mate_dockwidget.py:
    - _harmonize_checkable_pushbuttons() (lines 1041-1100)
    - _configure_pushbuttons() (lines 1102-1153)
    - _apply_button_styles() (lines 6166-6200)
    - _update_button_states() (lines 6202-6245)

    Attributes:
        _styled_buttons: List of styled buttons for tracking
        _current_theme: Current theme name ('default', 'dark', 'light')
        _ui_config: Lazy-loaded UIConfig reference

    Example:
        styler = ButtonStyler(dockwidget)
        styler.setup()

        # On theme change:
        styler.on_theme_changed('dark')
    """

    # Deprecated: use UIConfig.get_button_height() / UIConfig.get_icon_size() instead
    BUTTON_HEIGHTS = {
        'compact': {'standard': 24, 'action': 28, 'tool': 22},
        'normal': {'standard': 28, 'action': 36, 'tool': 26},
    }
    ICON_SIZES = {
        'compact': {'standard': 16, 'action': 20, 'tool': 14},
        'normal': {'standard': 20, 'action': 24, 'tool': 18},
    }

    # Maps local button type names to UIConfig button_type keys
    _UICONFIG_TYPE_MAP = {
        'standard': 'button',
        'action': 'action_button',
        'tool': 'tool_button',
    }

    def __init__(self, dockwidget: 'FilterMateDockWidget') -> None:
        """
        Initialize ButtonStyler.

        Args:
            dockwidget: Parent FilterMateDockWidget instance
        """
        super().__init__(dockwidget)
        self._styled_buttons: List[QAbstractButton] = []
        self._current_theme: str = 'default'
        self._ui_config = None
        self._profile: str = 'normal'

    def _get_ui_config(self):
        """Lazy load UIConfig to avoid circular imports."""
        if self._ui_config is None:
            try:
                from ...ui.config import UIConfig
                self._ui_config = UIConfig
            except ImportError:
                try:
                    from ui.config import UIConfig
                    self._ui_config = UIConfig
                except ImportError:
                    self._ui_config = None
        return self._ui_config

    def _get_profile(self) -> str:
        """Get current UI profile."""
        UIConfig = self._get_ui_config()
        if UIConfig:
            return UIConfig.get_active_profile() or 'normal'
        return self._profile

    def _get_height(self, button_type: str = 'standard') -> int:
        """Get button height from UIConfig, falling back to class dicts."""
        UIConfig = self._get_ui_config()
        uiconfig_type = self._UICONFIG_TYPE_MAP.get(button_type, 'button')
        if UIConfig and hasattr(UIConfig, 'get_button_height'):
            return UIConfig.get_button_height(uiconfig_type)
        profile = self._get_profile()
        return self.BUTTON_HEIGHTS.get(profile, self.BUTTON_HEIGHTS['normal']).get(button_type, 28)

    def _get_icon(self, button_type: str = 'standard') -> int:
        """Get icon size from UIConfig, falling back to class dicts."""
        UIConfig = self._get_ui_config()
        uiconfig_type = self._UICONFIG_TYPE_MAP.get(button_type, 'button')
        if UIConfig and hasattr(UIConfig, 'get_icon_size'):
            return UIConfig.get_icon_size(uiconfig_type)
        profile = self._get_profile()
        return self.ICON_SIZES.get(profile, self.ICON_SIZES['normal']).get(button_type, 18)

    def setup(self) -> None:
        """
        Initial setup of button styling.

        Called during dockwidget initialization.
        """
        self._detect_theme()
        tm = getattr(self.dockwidget, '_theme_manager', None)
        if tm is not None:
            tm.add_theme_changed_callback(self.on_theme_changed)
        success = self.apply()
        if not success:
            logger.warning("ButtonStyler: Initial setup failed - some buttons may be unstyled")
        self._initialized = True
        logger.debug(f"ButtonStyler setup complete (success={success})")

    def apply(self) -> bool:
        """
        Apply button styling to all buttons.

        Main entry point for button styling.
        Orchestrates all styling operations.

        Returns:
            bool: True if all styling applied successfully, False otherwise
        """
        try:
            self._configure_pushbuttons()
            self._harmonize_checkable_pushbuttons()
            self._apply_button_styles()
            self._update_button_states()
            logger.debug("ButtonStyler: Applied all button styles")
            return True
        except Exception as e:
            logger.error(f"ButtonStyler: Error applying styles: {e}", exc_info=True)
            return False

    def on_theme_changed(self, theme: str) -> None:
        """
        Handle theme change event.

        Args:
            theme: New theme name ('default', 'dark', 'light')
        """
        self._current_theme = theme
        success = self.apply()
        if success:
            logger.info(f"ButtonStyler: Theme changed to '{theme}'")
        else:
            logger.warning(f"ButtonStyler: Theme change to '{theme}' had errors")

    def is_dark_theme(self) -> bool:
        """Check if current theme is dark."""
        return self._current_theme == 'dark'

    def _detect_theme(self) -> None:
        """Detect theme from dockwidget or QGIS."""
        try:
            if getattr(self.dockwidget, '_theme_manager', None) is not None:
                self._current_theme = self.dockwidget._theme_manager.current_theme
            elif hasattr(self.dockwidget, 'theme_manager'):
                self._current_theme = self.dockwidget.theme_manager.current_theme
            elif hasattr(self.dockwidget, '_current_theme'):
                self._current_theme = self.dockwidget._current_theme
        except Exception:
            self._current_theme = 'default'

    def _configure_pushbuttons(self) -> None:
        """
        Configure all pushbuttons in the dockwidget.

        Sets up:
        - Size policies (expanding horizontally, fixed vertically)
        - Cursor styles (pointing hand)
        - Minimum heights based on profile

        Note: Key sidebar buttons (in widget_exploring_keys, widget_filtering_keys,
        widget_exporting_keys) are excluded because DimensionsManager handles their
        Fixed/Fixed square sizing independently.

        Extracted from filter_mate_dockwidget.py lines 1102-1153.
        """
        # Collect key sidebar containers to exclude their children
        key_containers = []
        for name in ('widget_exploring_keys', 'widget_filtering_keys', 'widget_exporting_keys'):
            if hasattr(self.dockwidget, name):
                key_containers.append(getattr(self.dockwidget, name))
        key_containers.extend(self.dockwidget.findChildren(QWidget, 'widget_module_keys'))

        from ..cursors import set_cursor_intent

        # Find all QPushButtons
        for button in self.dockwidget.findChildren(QPushButton):
            # Skip key sidebar buttons - their sizing is managed by DimensionsManager
            if any(container.isAncestorOf(button) for container in key_containers):
                continue
            if self._sizes_itself(button):
                if button.objectName() in RAIL_ACTIONS:
                    set_cursor_intent(button, Qt.CursorShape.PointingHandCursor)  # a button like the others
                continue  # the chips of the rails and the buttons of the title bar size themselves

            # Set cursor to pointing hand
            set_cursor_intent(button, Qt.CursorShape.PointingHandCursor)

            # Set size policy: expand horizontally, fixed vertically
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed
            )

            # Set minimum height based on button type
            if self._is_action_button(button):
                button.setMinimumHeight(self._get_height('action'))
            else:
                button.setMinimumHeight(self._get_height('standard'))

        # Configure QToolButtons similarly
        for button in self.dockwidget.findChildren(QToolButton):
            set_cursor_intent(button, Qt.CursorShape.PointingHandCursor)
            if button.objectName() == 'collapseButton' or type(button).__name__ == 'QgsGroupBoxCollapseButton':
                continue  # group arrows: sized with the title band (ui/layout/mockup_layout.py)
            button.setMinimumHeight(self._get_height('tool'))

    def _sizes_itself(self, button: QPushButton) -> bool:
        """Whether ``button`` keeps the size its owner gave it.

        The chips of the rails of sections and the actions beside them are sized by their rail
        (ui/widgets/section_rail.py). A button of the title bar of the dock has the height of the title: the
        minimum height of a standard button made the layout button twice as high as the float and close
        buttons beside it, and the creation button higher than its rail.
        """
        if (button.objectName() == RAIL_CHIP or button.objectName() in RAIL_ACTIONS
                or button.objectName().startswith(HALF_BUTTONS)):
            return True
        bar = getattr(self.dockwidget, "_fm_title_bar", None)
        try:
            return bar is not None and bar.isAncestorOf(button)
        except (RuntimeError, TypeError):  # the bar deleted with its dock
            return False

    def _harmonize_checkable_pushbuttons(self) -> None:
        """
        Harmonize styling of checkable pushbuttons.

        Ensures consistent appearance for all checkable buttons:
        - Same checked/unchecked styling
        - Consistent icon placement
        - Uniform size policy

        Extracted from filter_mate_dockwidget.py lines 1041-1100.
        """
        icon_size = self._get_icon('standard')

        for button in self.dockwidget.findChildren(QPushButton):
            if button.isCheckable() and not self._sizes_itself(button):
                # Set icon size
                button.setIconSize(QSize(icon_size, icon_size))

                # Ensure flat appearance when not checked
                if not button.isChecked():
                    button.setFlat(True)

                # Track for later updates
                if button not in self._styled_buttons:
                    self._styled_buttons.append(button)

    def _apply_button_styles(self) -> None:
        """
        Apply CSS styles to buttons.

        Applies theme-appropriate styles including:
        - Background colors
        - Border styles
        - Hover effects
        - Pressed effects

        Extracted from filter_mate_dockwidget.py lines 6166-6200.

        v4.0.3: Checkable buttons in widget_filtering_keys and widget_exporting_keys
        are styled by default.qss - don't override with inline styles.
        """
        # Get action buttons if they exist
        action_buttons = self._get_action_buttons()

        for button in action_buttons:
            if button:
                self._apply_action_button_style(button)

        # v4.0.3: Skip inline stylesheet for checkable buttons
        # Let default.qss handle widget_filtering_keys/widget_exporting_keys styles
        # This ensures harmonization between FILTERING and EXPORTING tabs

    def _update_button_states(self) -> None:
        """
        Update visual states of buttons.

        Synchronizes button visual states with their logical states:
        - Checked state styling
        - Enabled/disabled styling
        - Flat mode based on check state

        Extracted from filter_mate_dockwidget.py lines 6202-6245.
        """
        for button in self._styled_buttons:
            if not button:
                continue

            # Update flat state based on checked state
            if button.isCheckable():
                button.setFlat(not button.isChecked())

            # Update enabled state visual
            if not button.isEnabled():
                button.setStyleSheet(self._theme_colors_only(self._get_disabled_style()))

    def _get_action_buttons(self) -> List[QPushButton]:
        """Get list of action buttons from dockwidget."""
        buttons = []
        action_button_names = [
            'btn_filtering', 'btn_exploring', 'btn_exporting',
            'btn_filter', 'btn_explore', 'btn_export',
            'btn_undo', 'btn_redo', 'btn_reset', 'btn_clear'
        ]

        for name in action_button_names:
            if hasattr(self.dockwidget, name):
                btn = getattr(self.dockwidget, name)
                if btn:
                    buttons.append(btn)

        return buttons

    def _is_action_button(self, button: QPushButton) -> bool:
        """Check if button is an action button."""
        action_names = ['filter', 'explore', 'export', 'undo', 'redo', 'reset', 'clear']
        obj_name = button.objectName().lower() if button.objectName() else ''
        # pushButton_action_about matched none of the names: it took the standard height (42 px), taller
        # than the action bar.
        return obj_name.startswith('pushbutton_action_') or any(name in obj_name for name in action_names)

    def _apply_action_button_style(self, button: QPushButton) -> None:
        """
        Apply styling to an action button.

        Args:
            button: Action button to style
        """
        button.setMinimumHeight(self._get_height('action'))
        action_icon = self._get_icon('action')
        button.setIconSize(QSize(action_icon, action_icon))

        # Apply theme-specific styling
        if self._follows_qgis_theme():
            # Keep the existing button geometry and states; replace colors only.
            button.setStyleSheet(self._theme_colors_only(self._get_light_action_button_style()))
        elif self.is_dark_theme():
            button.setStyleSheet(self._get_dark_action_button_style())
        else:
            button.setStyleSheet(self._get_light_action_button_style())

        if button not in self._styled_buttons:
            self._styled_buttons.append(button)

    def _follows_qgis_theme(self) -> bool:
        tm = getattr(self.dockwidget, '_theme_manager', None)
        return tm is not None and tm.follows_qgis_theme

    def _theme_colors_only(self, stylesheet: str) -> str:
        """Adapt inline colors without changing padding, borders, icons or sizing."""
        if not self._follows_qgis_theme():
            return stylesheet
        colors = self.dockwidget._theme_manager.get_colors()
        replacements = {
            '#f8f9fa': colors['color_bg_0'], '#212529': colors['color_font_0'],
            '#dee2e6': colors['color_2'], '#e9ecef': colors['color_1'],
            '#adb5bd': colors['color_font_2'], '#0d6efd': colors['color_accent'],
            '#ffffff': colors['color_selected_text'], '#2d2d2d': colors['color_bg_0'],
            '#666666': colors['color_font_2'], '#444444': colors['color_2'],
        }
        return re.sub(r'#[0-9a-fA-F]{6}',
                      lambda match: replacements.get(match.group().lower(), match.group()), stylesheet)

    def _get_dark_action_button_style(self) -> str:
        """
        Get CSS for action buttons in dark theme.

        Returns:
            CSS stylesheet string
        """
        return """
            QPushButton {
                background-color: #3d3d3d;
                color: #ffffff;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 4px 12px;
            }
            QPushButton:hover {
                background-color: #4d4d4d;
                border-color: #666666;
            }
            QPushButton:pressed {
                background-color: #2d2d2d;
            }
            QPushButton:checked {
                background-color: #0d6efd;
                border-color: #0d6efd;
            }
            QPushButton:disabled {
                background-color: #2d2d2d;
                color: #666666;
            }
        """

    def _get_light_action_button_style(self) -> str:
        """
        Get CSS for action buttons in light theme.

        Returns:
            CSS stylesheet string
        """
        return """
            QPushButton {
                background-color: #f8f9fa;
                color: #212529;
                border: 1px solid #dee2e6;
                border-radius: 4px;
                padding: 4px 12px;
            }
            QPushButton:hover {
                background-color: #e9ecef;
                border-color: #adb5bd;
            }
            QPushButton:pressed {
                background-color: #dee2e6;
            }
            QPushButton:checked {
                background-color: #0d6efd;
                color: #ffffff;
                border-color: #0d6efd;
            }
            QPushButton:disabled {
                background-color: #e9ecef;
                color: #adb5bd;
            }
        """

    def _get_checkable_button_style(self) -> str:
        """Get CSS for checkable buttons based on theme."""
        if self.is_dark_theme():
            return """
                QPushButton {
                    background-color: transparent;
                    color: #cccccc;
                    border: none;
                    padding: 4px 8px;
                }
                QPushButton:hover {
                    background-color: #3d3d3d;
                }
            """
        else:
            return """
                QPushButton {
                    background-color: transparent;
                    color: #333333;
                    border: none;
                    padding: 4px 8px;
                }
                QPushButton:hover {
                    background-color: #e9ecef;
                }
            """

    def _get_disabled_style(self) -> str:
        """Get CSS for disabled buttons."""
        if self.is_dark_theme():
            return """
                QPushButton:disabled {
                    background-color: #2d2d2d;
                    color: #666666;
                    border-color: #444444;
                }
            """
        else:
            return """
                QPushButton:disabled {
                    background-color: #e9ecef;
                    color: #adb5bd;
                    border-color: #dee2e6;
                }
            """

    def style_action_buttons(self) -> None:
        """
        Style the main action buttons explicitly.

        Call this to force-apply styling to action buttons.
        """
        for button in self._get_action_buttons():
            if button:
                self._apply_action_button_style(button)

    def refresh_button_states(self) -> None:
        """Refresh visual states of all tracked buttons."""
        self._update_button_states()

    def teardown(self) -> None:
        """Clean up resources."""
        tm = getattr(self.dockwidget, '_theme_manager', None)
        if tm is not None:
            tm.remove_theme_changed_callback(self.on_theme_changed)
        self._styled_buttons.clear()
        super().teardown()
