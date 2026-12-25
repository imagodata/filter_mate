"""
Action Bar Manager for FilterMate.

Handles action bar positioning and layout management.
Extracted from filter_mate_dockwidget.py (lines 4039-4604).

Story: MIG-064
Phase: 6 - God Class DockWidget Migration
"""

from typing import TYPE_CHECKING, Optional, Dict, Any, List
import logging

from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt

from .base_manager import LayoutManagerBase
from .section_bars import ACTION_ORDER, SECTIONS_POSITION, SectionBars, trim_for_agent

if TYPE_CHECKING:
    from filter_mate_dockwidget import FilterMateDockWidget

logger = logging.getLogger(__name__)


def even_action_spacing(layout: Optional[QtWidgets.QLayout]) -> None:
    """One growing gap, the same, between each two buttons of a horizontal action bar.

    The bar of the .ui spreads its buttons with a spacer between each two; a button added by the code (Compare after
    Unfilter, QFieldCloud after Export) came without one and stayed stuck to its neighbor while the other gaps grew with
    the width of the dock. Called again after a button is added or removed. A button hidden takes no gap.
    """
    if not isinstance(layout, QtWidgets.QHBoxLayout):
        return
    from .main_action import arrange, has_main
    if has_main(layout):  # the bar of the row of tabs: its main button apart, the others at the right
        arrange(layout)
        return
    for index in reversed(range(layout.count())):
        item = layout.itemAt(index)
        if item is not None and item.spacerItem() is not None:
            layout.takeAt(index)
    first = True
    index = 0
    while index < layout.count():
        widget = layout.itemAt(index).widget()
        if widget is not None and not widget.isHidden():
            if not first:
                layout.insertSpacerItem(index, QtWidgets.QSpacerItem(
                    4, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum))
                index += 1
            first = False
        index += 1


class ActionBarManager(LayoutManagerBase):
    """
    Manages action bar positioning and layout.

    The action bar contains the main filter/export action buttons.
    It can be positioned at: top, bottom, left, or right of the toolset, or split between the
    sections ('sections': each section shows its own buttons, see section_bars.py).

    Extracted methods from dockwidget (14 methods, lines 4039-4604):
    - _setup_action_bar_layout()
    - _get_action_bar_position()
    - _get_action_bar_vertical_alignment()
    - _apply_action_bar_position()
    - _adjust_header_for_side_position()
    - _restore_header_from_wrapper()
    - _clear_action_bar_layout()
    - _create_horizontal_action_layout()
    - _create_vertical_action_layout()
    - _apply_action_bar_size_constraints()
    - _reposition_action_bar_in_main_layout()
    - _create_horizontal_wrapper_for_side_action_bar()
    - _restore_side_action_bar_layout()
    - _restore_original_layout()

    Attributes:
        _position: Current action bar position ('top', 'bottom', 'left', 'right')
        _config: Current configuration from UIConfig

    Example:
        manager = ActionBarManager(dockwidget)
        manager.setup()

        # Change position:
        manager.set_position('left')
    """

    # Valid positions
    VALID_POSITIONS = ('top', 'bottom', 'left', 'right', SECTIONS_POSITION)

    def __init__(self, dockwidget: 'FilterMateDockWidget') -> None:
        """
        Initialize the ActionBarManager.

        Args:
            dockwidget: The main FilterMate dockwidget instance
        """
        super().__init__(dockwidget)
        self._position: str = 'bottom'
        self._alignment: str = 'top'
        self._config: Dict[str, Any] = {}
        self._ui_config = None  # Lazy-loaded

        # State tracking
        self._side_action_bar_active: bool = False
        self._side_action_wrapper: Optional[QtWidgets.QWidget] = None
        self._vertical_action_spacer: Optional[QtWidgets.QSpacerItem] = None
        self._header_wrapper: Optional[QtWidgets.QWidget] = None
        self._header_spacer: Optional[QtWidgets.QWidget] = None
        # The bars of the sections that carry their own buttons; None while the one bar holds them all.
        self._section_bars: Optional[SectionBars] = None
        self._main: Any = None  # the written button of the bar, with the row of tabs (ui/layout/main_action.py)

    def _bar_position(self) -> str:
        """Where the one bar goes. With 'sections' it stays at the bottom, for the buttons no section takes."""
        return 'bottom' if self._position == SECTIONS_POSITION else self._position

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

    def setup(self) -> None:
        """
        Setup action bar layout based on configuration.
        """
        if not hasattr(self.dockwidget, 'frame_actions'):
            self._initialized = True
            logger.debug("ActionBarManager: No frame_actions found, skipping setup")
            return

        # Get configured position
        self._position = self._read_position_from_config()
        self._alignment = self._read_alignment_from_config()

        logger.info(f"ActionBarManager: Setting up with position={self._position}")

        # Initialize tracking attributes on dockwidget for compatibility
        self.dockwidget._side_action_bar_active = False
        self.dockwidget._side_action_bar_position = None
        self.dockwidget._side_action_bar_alignment = None
        self.dockwidget._vertical_action_spacer = None
        self.dockwidget._side_action_wrapper = None

        # Apply the position
        success = self.apply()
        if not success:
            logger.warning("ActionBarManager: apply() failed during setup")

        self._initialized = True
        logger.debug("ActionBarManager setup complete")

    def apply(self) -> bool:
        """
        Apply action bar configuration based on current position.

        Returns:
            bool: True if configuration was applied successfully, False otherwise
        """
        if not hasattr(self.dockwidget, 'frame_actions'):
            logger.warning("ActionBarManager: No frame_actions found")
            return False

        try:
            if self._position in ('left', 'right'):
                self.apply_position()
            else:
                # For top/bottom, use the default horizontal layout with its size constraints.
                if self._position == 'top':
                    # The .ui puts the bar at the bottom: 'top' was applied by a live change only, and came back
                    # at the bottom after a restart while the setting still said top (2026-11-17, review).
                    self.reposition_in_main_layout()
                self.apply_size_constraints()
                self.dockwidget.frame_actions.show()
                self.dockwidget._current_action_bar_position = self._position
                logger.info(f"ActionBarManager: Using '{self._position}' position")
                self.sync_sections()
            return True
        except Exception as e:
            logger.error(f"ActionBarManager: Error applying configuration: {e}", exc_info=True)
            return False

    def get_position(self) -> str:
        """
        Get current action bar position.

        Returns:
            Position string: 'top', 'bottom', 'left', or 'right'
        """
        return self._position

    def set_position(self, position: str) -> None:
        """
        Set action bar position.

        Args:
            position: One of 'top', 'bottom', 'left', 'right'

        Raises:
            ValueError: If position is invalid
        """
        if position not in self.VALID_POSITIONS:
            raise ValueError(f"Invalid position: {position}. Must be one of {self.VALID_POSITIONS}")

        self._position = position
        self.apply_position()
        logger.debug(f"ActionBarManager: Position set to {position}")

    def set_vertical_alignment(self, alignment: str) -> None:
        """Where a bar on a side (left / right) stands: beside the stacks, from their top (``top``), or in the row
        at the bottom of the dock (``bottom``). Applied at once when the bar is on a side; kept for the next time
        it goes there otherwise. (The CONFIGURATION tree called this method before it existed: the setting raised
        an error and waited for a restart.)"""
        if alignment not in ('top', 'bottom'):
            raise ValueError(f"Invalid alignment: {alignment}. Must be 'top' or 'bottom'")
        if alignment == self._alignment:
            return
        self._alignment = alignment
        if self._position in ('left', 'right'):
            self.apply_position()
        logger.debug(f"ActionBarManager: Alignment set to {alignment}")

    def _read_position_from_config(self) -> str:
        """
        Get action bar position from configuration.

        Returns:
            str: Position value ('top', 'bottom', 'left', 'right')
        """
        try:
            if hasattr(self.dockwidget, 'CONFIG_DATA'):
                position_config = self.dockwidget.CONFIG_DATA.get('APP', {}).get('DOCKWIDGET', {}).get('ACTION_BAR_POSITION', {})
                if isinstance(position_config, dict):
                    return position_config.get('value', 'top')
                return position_config if position_config else 'top'
        except (KeyError, TypeError, AttributeError):
            pass
        return 'top'

    def _read_alignment_from_config(self) -> str:
        """
        Get action bar vertical alignment from configuration.

        Returns:
            str: Alignment value ('top', 'bottom')
        """
        try:
            if hasattr(self.dockwidget, 'CONFIG_DATA'):
                alignment_config = self.dockwidget.CONFIG_DATA.get('APP', {}).get('DOCKWIDGET', {}).get('ACTION_BAR_VERTICAL_ALIGNMENT', {})
                if isinstance(alignment_config, dict):
                    return alignment_config.get('value', 'top')
                return alignment_config if alignment_config else 'top'
        except (KeyError, TypeError, AttributeError):
            pass
        return 'top'

    def apply_position(self) -> None:
        """
        Apply action bar position dynamically.

        Reorganizes the layout to place the action bar at the specified position.
        """
        if not hasattr(self.dockwidget, 'frame_actions'):
            return

        logger.info(f"ActionBarManager: Applying position={self._position}")

        # First, restore from any previous side action bar setup
        if self._side_action_bar_active:
            self.restore_side_action_bar_layout()

        # The buttons a section stops carrying leave its bar before the one bar is rebuilt with them
        if self._section_bars is not None:
            self._section_bars.prepare(self._position, self._detached_sections(), self._off_sections())

        # Get the action buttons of the one bar
        action_buttons = self._get_action_buttons()

        # Step 1: Clear old layout
        self.clear_layout()

        # Step 2: Create new layout based on position
        is_horizontal = self._bar_position() in ('top', 'bottom')
        if is_horizontal:
            self.create_horizontal_layout(action_buttons)
        else:
            self.create_vertical_layout(action_buttons)

        # Step 3: Apply size constraints
        self.apply_size_constraints()

        # Step 4: Reposition in main layout
        self.reposition_in_main_layout()

        # Step 5: Adjust header for side positions
        self.adjust_header_for_side_position()

        # Store current position
        self.dockwidget._current_action_bar_position = self._position

        # Step 6: The sections that carry their own buttons take them
        self.sync_sections(prepared=True)

    def _detached_sections(self) -> tuple:
        """The sections shown in their own panel (ui/layout/section_panels.py): they carry their buttons."""
        panels = getattr(self.dockwidget, '_fm_panels', None)
        try:
            return tuple(panels.detached()) if panels is not None else ()
        except Exception:  # a dock half built, or going away
            return ()

    def _off_sections(self) -> tuple:
        """The sections turned off (``APP.OPTIONS.<NAME>.enabled``, ui/layout/dock_chrome.py): they carry no button."""
        sections = getattr(self.dockwidget, '_fm_sections', None)
        shown = getattr(sections, 'section_shown', None)
        if not callable(shown):
            return ()
        try:
            return tuple(key for key in ('filtering', 'exporting', 'configuration') if shown(key) is False)
        except Exception:  # a dock half built, or going away
            return ()

    def sync_sections(self, prepared: bool = False) -> None:
        """The buttons under their section, as the position and the sections in their own panel ask.

        Nothing is built while the one bar holds every button. Called again when the open section changes, when a
        button comes late (QFieldCloud, Compare) and when a section leaves the dock or comes back.
        """
        self.sync_agent_trim()  # given back before the rows are filled, taken out again once they are
        try:
            detached = self._detached_sections()
            if self._section_bars is None:
                if self._position != SECTIONS_POSITION and not detached:
                    return
                self._section_bars = SectionBars(self.dockwidget, self)
                prepared = False
            if not prepared:
                self._section_bars.prepare(self._position, detached, self._off_sections())
            self._section_bars.settle()
            self.sync_main(again=True)
        except RuntimeError:  # the dock is going away (a section opened or folded while the plugin unloads)
            logger.debug("ActionBarManager: the buttons of the sections were not placed", exc_info=True)
        except Exception as e:
            logger.error(f"ActionBarManager: Error placing the buttons of the sections: {e}", exc_info=True)
        finally:
            self.sync_agent_trim()

    def sync_agent_trim(self) -> bool:
        """Filter and Unfilter are not shown while AGENT has the whole dock (``trim_for_agent``). Not when the bar that
        carries them went with its section to a panel of its own: AGENT does not stand over that one. True when a button
        changed."""
        try:
            sections = getattr(self.dockwidget, '_fm_sections', None)
            view = getattr(sections, 'view', None)
            under = getattr(view, 'under_agent', None)
            away = bool(under()) if callable(under) else False
            if away and self._section_bars is not None:
                away = self._section_bars.filter_owner() not in self._detached_sections()
            return trim_for_agent(self.dockwidget, away, self._off_sections())
        except RuntimeError:  # the dock is going away
            logger.debug("ActionBarManager: the buttons of AGENT were not trimmed", exc_info=True)
            return False

    def sync_main(self, again: bool = False) -> None:
        """Filter written and in colour, or Export while EXPORTING is open, with the row of tabs. ``again``: the
        sizes or the icons of the buttons were just set anew."""
        if self.sync_agent_trim() and self._section_bars is not None and not again:
            self.sync_sections()  # the rows of the sections are spaced for the buttons they show: said again
            return
        try:
            if self._main is None:
                from .main_action import MainAction
                self._main = MainAction(self)
            self._main.sync(again)
        except RuntimeError:  # the dock is going away
            logger.debug("ActionBarManager: the main button was not dressed", exc_info=True)

    def section_bars(self) -> Optional[SectionBars]:
        """The bars of the sections, None while the one bar holds every button."""
        return self._section_bars

    def horizontal_bar_margins(self) -> tuple:
        """``(left, top, right, bottom)`` of a horizontal bar, from the display profile."""
        UIConfig = self._get_ui_config()
        margins = (UIConfig.get_config('layout', 'margins_actions') if UIConfig else None) or {}
        if isinstance(margins, dict):
            return (margins.get('left', 8), margins.get('top', 8), margins.get('right', 8), margins.get('bottom', 16))
        return (8, 8, 8, 16)

    def horizontal_bar_height(self) -> int:
        """The height of a horizontal bar: it hugs its buttons."""
        UIConfig = self._get_ui_config()
        margins = (UIConfig.get_config('layout', 'margins_actions') if UIConfig else None) or {}
        v_margins = (margins.get('top', 2) + margins.get('bottom', 2)) if isinstance(margins, dict) else 4
        return self._get_button_height() + v_margins + 1  # + the 1 px top border of the stylesheets

    def _get_action_buttons(self, every: bool = False) -> List[QtWidgets.QPushButton]:
        """The action buttons of the one bar; ``every`` adds those a section carries (section_bars.py)."""
        lent = self._section_bars.lent() if self._section_bars is not None and not every else ()
        buttons = []
        for name in ACTION_ORDER:
            if name not in lent and getattr(self.dockwidget, name, None) is not None:
                buttons.append(getattr(self.dockwidget, name))
        return buttons

    def _get_button_height(self) -> int:
        """Get action button height from config or use fallback."""
        UIConfig = self._get_ui_config()
        if UIConfig and hasattr(UIConfig, 'get_button_height'):
            return UIConfig.get_button_height("action_button")
        return 34  # Fallback matches COMPACT profile

    def _get_icon_size(self) -> int:
        """Get action button icon size from config or use fallback."""
        UIConfig = self._get_ui_config()
        if UIConfig and hasattr(UIConfig, 'get_icon_size'):
            return UIConfig.get_icon_size("action_button")
        return 22  # Fallback matches COMPACT profile

    def _apply_uniform_button_sizes(self, button_height: int) -> None:
        """Enforce uniform square size and icon size on all action buttons."""
        from qgis.PyQt.QtCore import QSize

        icon_size = self._get_icon_size()
        btn_size = QSize(button_height, button_height)
        ico_size = QSize(icon_size, icon_size)

        for btn in self._get_action_buttons(every=True):
            btn.setFixedSize(btn_size)
            btn.setIconSize(ico_size)
        self.sync_main(again=True)

    def clear_layout(self) -> None:
        """
        Clear the existing action bar layout completely.
        """
        old_layout = self.dockwidget.frame_actions.layout()
        if old_layout is not None:
            # Remove all items from the layout
            while old_layout.count():
                item = old_layout.takeAt(0)
                widget = item.widget()
                if widget:
                    widget.setParent(None)
            # Delete the layout
            temp_widget = QtWidgets.QWidget()
            temp_widget.setLayout(old_layout)
            temp_widget.deleteLater()

    def create_horizontal_layout(self, action_buttons: List[QtWidgets.QPushButton]) -> None:
        """
        Create horizontal layout for action bar (top/bottom position).

        Uses a centered layout with uniform fixed spacing between buttons.
        Buttons are grouped together in the center of the action bar,
        not spread apart with expanding spacers.

        Args:
            action_buttons: List of QPushButton widgets to add
        """
        new_layout = QtWidgets.QHBoxLayout(self.dockwidget.frame_actions)
        new_layout.setContentsMargins(*self.horizontal_bar_margins())

        # The buttons spread over the bar with the same gap between each two, as the bar of the .ui and the bars
        # of the sections: grouped in the centre, the bar looked another way after its place was changed and put
        # back, and yet another once a section left the dock (2026-11-17, review).
        new_layout.setSpacing(0)

        for btn in action_buttons:
            btn.setParent(self.dockwidget.frame_actions)
            # Fixed size policy so buttons don't stretch
            btn.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            new_layout.addWidget(btn)

        even_action_spacing(new_layout)

        logger.debug("ActionBarManager: Created horizontal layout")

    def create_vertical_layout(self, action_buttons: List[QtWidgets.QPushButton]) -> None:
        """
        Create vertical layout for action bar (left/right position).

        Args:
            action_buttons: List of QPushButton widgets to add
        """
        new_layout = QtWidgets.QVBoxLayout(self.dockwidget.frame_actions)
        UIConfig = self._get_ui_config()
        margins = (UIConfig.get_config('layout', 'margins_actions') if UIConfig else None) or {}
        if isinstance(margins, dict):
            m = margins.get('left', 4)
            new_layout.setContentsMargins(m, m, m, m)
        else:
            new_layout.setContentsMargins(4, 4, 4, 4)
        new_layout.setSpacing(12)

        for btn in action_buttons:
            btn.setParent(self.dockwidget.frame_actions)
            new_layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)

        # Add stretch at end to push buttons to top
        new_layout.addStretch(1)

        logger.debug("ActionBarManager: Created vertical layout")

    def apply_size_constraints(self) -> None:
        """
        Apply appropriate size constraints to frame_actions based on position.

        Also enforces uniform button dimensions so all action buttons
        are the same square size with the same icon size.
        """
        frame = self.dockwidget.frame_actions
        button_height = self._get_button_height()

        # Enforce uniform button dimensions
        self._apply_uniform_button_sizes(button_height)

        side = self._bar_position() not in ('top', 'bottom')
        if bool(frame.property('fm_side')) != side:  # on a side, the buttons stand alone, without a band behind them
            frame.setProperty('fm_side', 'true' if side else None)
            frame.style().unpolish(frame)
            frame.style().polish(frame)
        if not side:
            # Horizontal mode: the frame hugs the buttons (button height + vertical layout margins)
            frame_height = self.horizontal_bar_height()
            frame_max = frame_height
            frame.setMinimumHeight(frame_height)
            frame.setMaximumHeight(frame_max)
            frame.setMinimumWidth(0)
            frame.setMaximumWidth(16777215)
            frame.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Preferred
            )
        else:
            # Vertical mode
            frame_width = int(button_height * 1.3)
            frame.setMinimumWidth(frame_width)
            frame.setMaximumWidth(frame_width)
            frame.setMinimumHeight(0)
            frame.setMaximumHeight(16777215)
            frame.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed,
                QtWidgets.QSizePolicy.Policy.Expanding
            )

        logger.debug(f"ActionBarManager: Applied size constraints for {self._position}")

    def reposition_in_main_layout(self) -> None:
        """
        Reposition the action bar frame in the main layout.
        """
        frame = self.dockwidget.frame_actions
        container = self.dockwidget.horizontalLayout_actions_container

        # Remove from container if present
        if container.indexOf(frame) >= 0:
            container.removeWidget(frame)
        # And from the main column, where 'top' put it. Left there, a side position counted it when it looked for
        # the place of the stacks: the bar then moved to the wrapper, and the wrapper went in one row too low,
        # under the row of the bottom. From then on 'bottom' and 'sections' showed the buttons above the stacks,
        # until a restart (2026-11-17, found by the bench that tries every position from every other one).
        main = self.dockwidget.verticalLayout_main
        if main.indexOf(frame) >= 0:
            main.removeWidget(frame)

        frame.setParent(self.dockwidget.dockWidgetContents)

        position = self._bar_position()
        if position == 'top':
            self.dockwidget.verticalLayout_main.insertWidget(0, frame)
            logger.info("ActionBarManager: Positioned at TOP")
        elif position == 'bottom':
            container.addWidget(frame)
            logger.info("ActionBarManager: Positioned at BOTTOM")
        elif position in ('left', 'right'):
            self._create_side_wrapper()
            logger.info(f"ActionBarManager: Positioned at {self._position.upper()}")

    def _create_side_wrapper(self) -> None:
        """
        Create wrapper for side (left/right) action bar positioning.
        """
        button_height = self._get_button_height()
        spacer_width = int(button_height * 1.3)

        # Remove from container
        container = self.dockwidget.horizontalLayout_actions_container
        if container.indexOf(self.dockwidget.frame_actions) >= 0:
            container.removeWidget(self.dockwidget.frame_actions)

        self.dockwidget.frame_actions.setParent(self.dockwidget.dockWidgetContents)
        from .stacked_headers import in_place
        splitter = self.dockwidget.main_splitter
        if splitter is not None:
            splitter = in_place(splitter)  # the area that holds it, with the headers stacked

        if self._alignment == 'top' and splitter is not None:
            parent_layout = self.dockwidget.verticalLayout_main
            splitter_idx = parent_layout.indexOf(splitter)

            if splitter_idx >= 0:
                parent_layout.removeWidget(splitter)

                # Create wrapper
                self._side_action_wrapper = QtWidgets.QWidget(self.dockwidget.dockWidgetContents)
                self._side_action_wrapper.setObjectName("side_action_wrapper")
                wrapper_layout = QtWidgets.QHBoxLayout(self._side_action_wrapper)
                wrapper_layout.setContentsMargins(0, 0, 0, 0)
                wrapper_layout.setSpacing(0)

                if self._position == 'left':
                    wrapper_layout.addWidget(self.dockwidget.frame_actions, 0)
                    wrapper_layout.addWidget(splitter, 1)
                else:
                    wrapper_layout.addWidget(splitter, 1)
                    wrapper_layout.addWidget(self.dockwidget.frame_actions, 0)

                parent_layout.insertWidget(splitter_idx, self._side_action_wrapper)

                # Add spacer to actions container
                self._vertical_action_spacer = QtWidgets.QSpacerItem(
                    spacer_width, 0,
                    QtWidgets.QSizePolicy.Policy.Fixed,
                    QtWidgets.QSizePolicy.Policy.Minimum
                )
                if self._position == 'left':
                    container.insertSpacerItem(0, self._vertical_action_spacer)  # insertItem: no /Transfer/ in PyQt5 5.15.6
                else:
                    container.addItem(self._vertical_action_spacer)
        else:
            # Bottom alignment
            if self._position == 'left':
                container.insertWidget(0, self.dockwidget.frame_actions)
            else:
                container.addWidget(self.dockwidget.frame_actions)

        # Update state on dockwidget
        self._side_action_bar_active = True
        self.dockwidget._side_action_bar_active = True
        self.dockwidget._side_action_bar_position = self._position
        self.dockwidget._side_action_bar_alignment = self._alignment
        self.dockwidget._side_action_wrapper = self._side_action_wrapper
        self.dockwidget._vertical_action_spacer = self._vertical_action_spacer

    def adjust_header_for_side_position(self) -> None:
        """
        Adjust header layout when action bar is in side position.
        """
        if not hasattr(self.dockwidget, 'frame_header') or not self.dockwidget.frame_header:
            return

        button_height = self._get_button_height()
        spacer_width = int(button_height * 1.3)

        if self._position in ('left', 'right'):
            if self._header_wrapper:
                return  # Already wrapped

            parent_layout = getattr(self.dockwidget, 'verticalLayout_8', None)
            if not parent_layout:
                return

            header_idx = parent_layout.indexOf(self.dockwidget.frame_header)
            if header_idx < 0:
                return

            parent_layout.removeWidget(self.dockwidget.frame_header)

            self._header_wrapper = QtWidgets.QWidget(self.dockwidget.dockWidgetContents)
            self._header_wrapper.setObjectName("header_wrapper")
            wrapper_layout = QtWidgets.QHBoxLayout(self._header_wrapper)
            wrapper_layout.setContentsMargins(0, 0, 0, 0)
            wrapper_layout.setSpacing(0)

            self._header_spacer = QtWidgets.QWidget(self._header_wrapper)
            self._header_spacer.setFixedWidth(spacer_width)
            self._header_spacer.setObjectName("header_spacer")

            if self._position == 'left':
                wrapper_layout.addWidget(self._header_spacer, 0)
                wrapper_layout.addWidget(self.dockwidget.frame_header, 1)
            else:
                wrapper_layout.addWidget(self.dockwidget.frame_header, 1)
                wrapper_layout.addWidget(self._header_spacer, 0)

            parent_layout.insertWidget(header_idx, self._header_wrapper)
            logger.debug(f"ActionBarManager: Header wrapped for {self._position} position")
        else:
            self.restore_header_from_wrapper()

    def restore_header_from_wrapper(self) -> None:
        """
        Restore header from wrapper when switching away from side position.
        """
        if not self._header_wrapper:
            return

        if not hasattr(self.dockwidget, 'frame_header') or not self.dockwidget.frame_header:
            return

        parent_layout = getattr(self.dockwidget, 'verticalLayout_8', None)
        if not parent_layout:
            return

        wrapper_idx = parent_layout.indexOf(self._header_wrapper)
        if wrapper_idx < 0:
            return

        wrapper_layout = self._header_wrapper.layout()
        if wrapper_layout:
            wrapper_layout.removeWidget(self.dockwidget.frame_header)

        parent_layout.removeWidget(self._header_wrapper)

        self.dockwidget.frame_header.setParent(self.dockwidget.dockWidgetContents)
        parent_layout.insertWidget(wrapper_idx, self.dockwidget.frame_header)

        if self._header_spacer:
            self._header_spacer.deleteLater()
            self._header_spacer = None

        self._header_wrapper.deleteLater()
        self._header_wrapper = None

        logger.debug("ActionBarManager: Header restored from wrapper")

    def restore_side_action_bar_layout(self) -> None:
        """
        Restore layout when switching away from side position.
        """
        if self._side_action_wrapper:
            splitter = self.dockwidget.main_splitter
            if splitter is not None:
                from .stacked_headers import in_place
                splitter = in_place(splitter)
                wrapper_layout = self._side_action_wrapper.layout()
                if wrapper_layout:
                    wrapper_layout.removeWidget(splitter)
                    splitter.setParent(self.dockwidget.dockWidgetContents)

                parent_layout = self.dockwidget.verticalLayout_main
                wrapper_idx = parent_layout.indexOf(self._side_action_wrapper)

                if wrapper_idx >= 0:
                    parent_layout.removeWidget(self._side_action_wrapper)
                    parent_layout.insertWidget(wrapper_idx, splitter)

            self._side_action_wrapper.deleteLater()
            self._side_action_wrapper = None
            self.dockwidget._side_action_wrapper = None

        self.restore_header_from_wrapper()

        if self._vertical_action_spacer:
            container = self.dockwidget.horizontalLayout_actions_container
            idx = container.indexOf(self._vertical_action_spacer)
            if idx >= 0:
                container.takeAt(idx)
            self._vertical_action_spacer = None
            self.dockwidget._vertical_action_spacer = None

        self._side_action_bar_active = False
        self.dockwidget._side_action_bar_active = False

        logger.debug("ActionBarManager: Side action bar layout restored")

    def restore_original_layout(self) -> None:
        """
        Restore original layout before action bar modifications.
        """
        self.restore_side_action_bar_layout()
        self.restore_header_from_wrapper()

        # Move frame_actions back to container
        container = self.dockwidget.horizontalLayout_actions_container
        frame = self.dockwidget.frame_actions

        # Remove from any current parent layout
        if hasattr(self.dockwidget, 'verticalLayout_main'):
            idx = self.dockwidget.verticalLayout_main.indexOf(frame)
            if idx >= 0:
                self.dockwidget.verticalLayout_main.removeWidget(frame)

        frame.setParent(self.dockwidget.dockWidgetContents)
        container.addWidget(frame)

        self._position = 'bottom'
        self.dockwidget._current_action_bar_position = 'bottom'

        logger.debug("ActionBarManager: Original layout restored")
