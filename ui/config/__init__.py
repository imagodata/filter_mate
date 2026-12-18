"""
FilterMate UI Configuration.

UI configuration utilities (display profiles, spacers, dimensions, etc.).

This module provides centralized UI configuration for FilterMate,
including responsive sizing, spacing, and theme settings.
"""

from typing import Any, Dict, Optional  # noqa: F401
from enum import Enum  # noqa: F401


class DisplayProfile(Enum):
    """Display profile enumeration for responsive UI sizing."""
    NORMAL = "normal"
    COMPACT = "compact"
    EXPANDED = "expanded"
    HIDPI = "hidpi"  # For backward compatibility with before_migration


class UIConfig:
    """
    Centralized UI configuration manager.

    Provides static methods to get/set UI configuration values
    for responsive sizing, spacing, and layout management.
    """

    # Current active profile - Use Enum for proper comparisons
    # v4.0.1 FIX #3: Restored COMPACT as default (NORMAL was causing -12% usable space on laptops)
    # AppInitializer._initialize_ui_profile() will upgrade to NORMAL for large screens (≥2560x1440)
    _active_profile: DisplayProfile = DisplayProfile.COMPACT

    # Default configuration values by profile
    # MIGRATED FROM before_migration/modules/ui_config.py - Full configuration restored
    _PROFILE_CONFIGS: Dict[str, Dict[str, Any]] = {
        DisplayProfile.NORMAL.value: {
            'dockwidget': {
                'min_width': 380,
                'min_height': 600,
                'preferred_width': 480,
                'preferred_height': 850,
                'max_width': 600,
                'responsive_breakpoints': {
                    'small': {'width': 350, 'height': 500},
                    'medium': {'width': 450, 'height': 700},
                    'large': {'width': 550, 'height': 900},
                },
            },
            'splitter': {
                'handle_width': 8,
                'handle_margin': 50,
                'collapsible': False,
                'opaque_resize': True,
                'exploring_stretch': 1,
                'toolset_stretch': 1,
                'min_exploring_height': 120,
                'min_toolset_height': 200,
                'initial_exploring_ratio': 0.50,
                'initial_toolset_ratio': 0.50,
            },
            'frame_exploring': {
                'min_height': 120,
                'base_height': 260,
                'max_height': 16777215,  # no cap: the splitter gives EXPLORING the room the user asks for
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Minimum',
                'preferred_height': 280,
                'stretch_factor': 2,
            },
            'frame_toolset': {
                'min_height': 200,
                'max_height': 16777215,
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Expanding',
                'preferred_height': 550,
                'stretch_factor': 5,
            },
            'frame_filtering': {
                'min_height': 260,
                'preferred_height': 400,
            },
            'widget_keys': {
                'min_width': 32,  # the buttons, without a band behind them
                'max_width': 32,
                'base_width': 32,
                'padding': 0,
                'border_radius': 8,
            },
            'groupbox': {
                'min_width': 250,  # Prevent overlap when splitter is resized
                'content_margins': {'top': 6, 'right': 8, 'bottom': 6, 'left': 8},
                'min_height': 40,
                'padding': 4,
                'title_padding': 4,
                'border_radius': 6,
            },
            'combobox': {
                'height': 20,
                'min_height': 20,
                'max_height': 20,
                'padding': {'top': 2, 'right': 8, 'bottom': 2, 'left': 8},
                'item_height': 20,
                'icon_size': 16,
            },
            'input': {
                'height': 20,
                'min_height': 20,
                'max_height': 20,
                'padding': {'top': 2, 'right': 8, 'bottom': 2, 'left': 8},
                'border_radius': 4,
            },
            'button': {
                'height': 52,
                'min_width': 140,
                'icon_size': 28,
                'padding': {'top': 10, 'right': 16, 'bottom': 10, 'left': 16},
                'border_radius': 10,
            },
            'action_button': {
                'height': 36,
                'min_width': 36,
                'icon_size': 24,
                'padding': {'top': 5, 'right': 8, 'bottom': 5, 'left': 8},
                'border_radius': 6,
            },
            'tool_button': {
                'height': 38,
                'min_width': 38,
                'icon_size': 26,
                'padding': {'top': 3, 'right': 3, 'bottom': 3, 'left': 3},
                'border_radius': 5,
            },
            'key_button': {
                'width': 32,
                'height': 32,
                'min_size': 32,
                'max_size': 32,
                'icon_size': 18,
                'spacing': 4,
            },
            'property_override_button': {
                'size': 22,
            },
            'header': {
                'height': 36,
                'min_height': 32,
                'padding': {'top': 8, 'right': 12, 'bottom': 8, 'left': 12},
                'title_font_size': 13,
                'indicator_font_size': 10,
            },
            'layout': {
                'spacing_main': 2,
                'spacing_section': 3,
                'spacing_content': 3,
                'spacing_buttons': 4,
                'spacing_frame': 4,
                'margins_main': 4,
                'margins_section': 4,
                'margins_content': 4,
                'margins_frame': {'left': 4, 'top': 4, 'right': 4, 'bottom': 6},
                'margins_actions': {'left': 4, 'top': 7, 'right': 4, 'bottom': 7},
            },
            'spacer': {
                'default_size': 4,
                'section_main': 6,
                'section_exploring': 4,
                'section_filtering': 4,
                'section_exporting': 4,
                'section_config': 8,
                'after_actions': 8,
            },
            'label': {
                'font_size': 15,
                'line_height': 24,
                'padding': 8,
            },
            'tree': {
                'item_height': 40,
                'indent': 28,
                'icon_size': 21,
            },
            'list': {
                'min_height': 225,
                'item_height': 36,
                'icon_size': 21,
            },
            'tab': {
                'height': 42,
                'padding': {'top': 6, 'right': 15, 'bottom': 6, 'left': 15},
                'font_size': 14,
            },
            'scrollbar': {
                'width': 6,
                'handle_min_height': 20,
            },
            'spacing': {
                'small': 6,
                'medium': 12,
                'large': 20,
                'extra_large': 30,
            },
            'margins': {
                'tight': {'top': 6, 'right': 6, 'bottom': 6, 'left': 6},
                'normal': {'top': 12, 'right': 12, 'bottom': 12, 'left': 12},
                'loose': {'top': 20, 'right': 20, 'bottom': 20, 'left': 20},
            },
            'icon_scaling': {
                'small': 24,
                'medium': 28,
                'large': 32,
            },
            'action_frame': {
                'min_height': 48,
                'max_height': 52,
                'padding': 4,
            },
        },
        DisplayProfile.COMPACT.value: {
            'dockwidget': {
                'min_width': 280,
                'min_height': 320,
                'preferred_width': 350,
                'preferred_height': 550,
                'max_width': 450,
            },
            'splitter': {
                'handle_width': 4,
                'handle_margin': 30,
                'collapsible': True,
                'opaque_resize': True,
                'exploring_stretch': 1,
                'toolset_stretch': 1,
                'min_exploring_height': 80,
                'min_toolset_height': 150,
                'initial_exploring_ratio': 0.35,
                'initial_toolset_ratio': 0.65,
            },
            'frame_exploring': {
                'min_height': 80,
                'base_height': 150,
                'max_height': 16777215,  # no cap: the splitter gives EXPLORING the room the user asks for
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Minimum',
                'preferred_height': 150,
            },
            'frame_toolset': {
                'min_height': 150,
                'max_height': 16777215,
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Expanding',
                'preferred_height': 350,
            },
            'frame_filtering': {
                'min_height': 120,
                'preferred_height': 250,
            },
            'widget_keys': {
                'min_width': 32,  # the buttons, without a band behind them
                'max_width': 32,
                'base_width': 32,
                'padding': 0,
                'border_radius': 5,
            },
            'groupbox': {
                'min_width': 200,  # Prevent overlap when splitter is resized (compact mode)
                'content_margins': {'top': 4, 'right': 6, 'bottom': 4, 'left': 6},
                'min_height': 60,
                'padding': 4,
                'title_padding': 4,
                'border_radius': 5,
            },
            'combobox': {
                'height': 20,
                'min_height': 20,
                'max_height': 20,
                'padding': {'top': 5, 'right': 9, 'bottom': 5, 'left': 9},
                'item_height': 36,
                'icon_size': 24,
            },
            'input': {
                'height': 20,
                'min_height': 20,
                'max_height': 20,
                'padding': {'top': 2, 'right': 8, 'bottom': 2, 'left': 8},
                'border_radius': 4,
            },
            'button': {
                'height': 42,
                'min_width': 110,
                'icon_size': 24,
                'padding': {'top': 8, 'right': 14, 'bottom': 8, 'left': 14},
                'border_radius': 8,
            },
            'action_button': {
                'height': 34,
                'min_width': 34,
                'icon_size': 22,
                'padding': {'top': 6, 'right': 8, 'bottom': 6, 'left': 8},
                'border_radius': 6,
            },
            'tool_button': {
                'height': 36,
                'min_width': 36,
                'icon_size': 24,
                'padding': {'top': 4, 'right': 4, 'bottom': 4, 'left': 4},
                'border_radius': 5,
            },
            'key_button': {
                'width': 32,
                'height': 32,
                'min_size': 32,
                'max_size': 32,
                'icon_size': 18,
                'spacing': 1,
            },
            'property_override_button': {
                'size': 18,
            },
            'header': {
                'height': 28,
                'min_height': 24,
                'padding': {'top': 4, 'right': 8, 'bottom': 4, 'left': 8},
                'title_font_size': 11,
                'indicator_font_size': 8,
            },
            'layout': {
                'spacing_main': 2,
                'spacing_section': 3,
                'spacing_content': 3,
                'spacing_buttons': 4,
                'spacing_frame': 4,
                'margins_main': 2,
                'margins_section': 2,
                'margins_content': 2,
                'margins_frame': {'left': 2, 'top': 2, 'right': 2, 'bottom': 4},
                'margins_actions': {'left': 2, 'top': 7, 'right': 2, 'bottom': 7},
            },
            'spacer': {
                'default_size': 4,
                'section_main': 6,
                'section_exploring': 3,
                'section_filtering': 4,
                'section_exporting': 4,
                'section_config': 8,
                'after_actions': 8,
            },
            'label': {
                'font_size': 14,
                'line_height': 21,
                'padding': 6,
            },
            'tree': {
                'item_height': 36,
                'indent': 24,
                'icon_size': 21,
            },
            'list': {
                'min_height': 225,
                'item_height': 36,
                'icon_size': 21,
            },
            'tab': {
                'height': 42,
                'padding': {'top': 6, 'right': 15, 'bottom': 6, 'left': 15},
                'font_size': 14,
            },
            'scrollbar': {
                'width': 4,
                'handle_min_height': 20,
            },
            'spacing': {
                'small': 6,
                'medium': 12,
                'large': 20,
                'extra_large': 30,
            },
            'margins': {
                'tight': {'top': 6, 'right': 6, 'bottom': 6, 'left': 6},
                'normal': {'top': 12, 'right': 12, 'bottom': 12, 'left': 12},
                'loose': {'top': 20, 'right': 20, 'bottom': 20, 'left': 20},
            },
            'action_frame': {
                'min_height': 42,
                'max_height': 46,
                'padding': 3,
            },
        },
        DisplayProfile.EXPANDED.value: {
            'dockwidget': {
                'min_width': 400,
                'min_height': 550,
                'preferred_width': 520,
                'preferred_height': 900,
                'max_width': 700,
            },
            'splitter': {
                'handle_width': 10,
                'handle_margin': 60,
                'collapsible': False,
                'opaque_resize': True,
                'exploring_stretch': 2,
                'toolset_stretch': 3,
                'min_exploring_height': 140,
                'min_toolset_height': 240,
                'initial_exploring_ratio': 0.45,
                'initial_toolset_ratio': 0.55,
            },
            'frame_exploring': {
                'min_height': 140,
                'base_height': 320,
                'max_height': 16777215,  # no cap: the splitter gives EXPLORING the room the user asks for
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Minimum',
                'preferred_height': 350,
                'stretch_factor': 3,
            },
            'frame_toolset': {
                'min_height': 240,
                'max_height': 16777215,
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Expanding',
                'preferred_height': 650,
                'stretch_factor': 5,
            },
            'frame_filtering': {
                'min_height': 320,
                'preferred_height': 480,
            },
            'widget_keys': {
                'min_width': 32,  # the buttons, without a band behind them
                'max_width': 32,
                'base_width': 32,
                'padding': 0,
                'border_radius': 10,
            },
            'combobox': {
                'height': 48,
                'min_height': 44,
                'max_height': 52,
                'padding': {'top': 8, 'right': 16, 'bottom': 8, 'left': 16},
                'item_height': 48,
                'icon_size': 30,
            },
            'input': {
                'height': 48,
                'min_height': 44,
                'max_height': 52,
                'padding': {'top': 10, 'right': 16, 'bottom': 10, 'left': 16},
                'border_radius': 10,
            },
            'button': {
                'height': 60,
                'min_width': 160,
                'icon_size': 32,
                'padding': {'top': 12, 'right': 20, 'bottom': 12, 'left': 20},
                'border_radius': 12,
            },
            'action_button': {
                'height': 44,
                'min_width': 44,
                'icon_size': 28,
                'padding': {'top': 6, 'right': 10, 'bottom': 6, 'left': 10},
                'border_radius': 8,
            },
            'tool_button': {
                'height': 46,
                'min_width': 46,
                'icon_size': 30,
                'padding': {'top': 4, 'right': 4, 'bottom': 4, 'left': 4},
                'border_radius': 6,
            },
            'key_button': {
                'width': 32,
                'height': 32,
                'min_size': 32,
                'max_size': 32,
                'icon_size': 18,
                'spacing': 2,
            },
            'property_override_button': {
                'size': 26,
            },
            'header': {
                'height': 44,
                'min_height': 40,
                'padding': {'top': 10, 'right': 16, 'bottom': 10, 'left': 16},
                'title_font_size': 15,
                'indicator_font_size': 12,
            },
            'layout': {
                'spacing_main': 3,
                'spacing_section': 4,
                'spacing_content': 4,
                'spacing_buttons': 5,
                'spacing_frame': 5,
                'margins_main': 5,
                'margins_section': 5,
                'margins_content': 5,
                'margins_frame': {'left': 5, 'top': 5, 'right': 5, 'bottom': 7},
                'margins_actions': {'left': 5, 'top': 7, 'right': 5, 'bottom': 7},
            },
            'groupbox': {
                'min_height': 50,
                'padding': 5,
                'title_padding': 5,
                'border_radius': 8,
            },
            'spacer': {
                'default_size': 5,
                'section_main': 7,
                'section_exploring': 5,
                'section_filtering': 5,
                'section_exporting': 5,
                'section_config': 10,
                'after_actions': 10,
            },
            'label': {
                'font_size': 17,
                'line_height': 28,
                'padding': 10,
            },
            'tree': {
                'item_height': 48,
                'indent': 32,
                'icon_size': 24,
            },
            'list': {
                'min_height': 280,
                'item_height': 44,
                'icon_size': 24,
            },
            'tab': {
                'height': 50,
                'padding': {'top': 8, 'right': 18, 'bottom': 8, 'left': 18},
                'font_size': 16,
            },
            'scrollbar': {
                'width': 8,
                'handle_min_height': 24,
            },
            'spacing': {
                'small': 8,
                'medium': 16,
                'large': 24,
                'extra_large': 36,
            },
            'margins': {
                'tight': {'top': 8, 'right': 8, 'bottom': 8, 'left': 8},
                'normal': {'top': 16, 'right': 16, 'bottom': 16, 'left': 16},
                'loose': {'top': 24, 'right': 24, 'bottom': 24, 'left': 24},
            },
            'icon_scaling': {
                'small': 28,
                'medium': 32,
                'large': 40,
            },
            'action_frame': {
                'min_height': 58,
                'max_height': 62,
                'padding': 5,
            },
        },
        # HIDPI profile for high DPI displays (4K, Retina, Win 150%/200% scaling)
        # Triggered when devicePixelRatio >= 1.5 OR logicalDotsPerInch > 120
        #
        # IMPORTANT: Qt auto-scales pixel values by devicePixelRatio at render
        # time, so HIDPI must NOT pre-amplify sizes — that would double-scale
        # ("logical px × profile multiplier × DPR multiplier"), producing huge
        # buttons on 4K screens. HIDPI keeps NORMAL-equivalent values for
        # buttons/widget_keys/dockwidget; only combobox/input get a modest bump
        # (28px vs NORMAL's 20px) for legibility on dense filter panels, since
        # 20px renders too cramped at high DPI even after Qt's DPR scaling.
        DisplayProfile.HIDPI.value: {
            'dockwidget': {
                'min_width': 380,
                'min_height': 600,
                'preferred_width': 480,
                'preferred_height': 850,
                'max_width': 600,
            },
            'splitter': {
                'handle_width': 8,
                'handle_margin': 50,
                'collapsible': False,
                'opaque_resize': True,
                'exploring_stretch': 1,
                'toolset_stretch': 1,
                'min_exploring_height': 120,
                'min_toolset_height': 200,
                'initial_exploring_ratio': 0.50,
                'initial_toolset_ratio': 0.50,
            },
            'frame_exploring': {
                'min_height': 120,
                'base_height': 260,
                'max_height': 16777215,  # no cap: the splitter gives EXPLORING the room the user asks for
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Minimum',
                'preferred_height': 280,
                'stretch_factor': 2,
            },
            'frame_toolset': {
                'min_height': 200,
                'max_height': 16777215,
                'size_policy_h': 'Preferred',
                'size_policy_v': 'Expanding',
                'preferred_height': 550,
                'stretch_factor': 5,
            },
            'frame_filtering': {
                'min_height': 260,
                'preferred_height': 400,
            },
            'widget_keys': {
                'min_width': 32,  # the buttons, without a band behind them
                'max_width': 32,
                'base_width': 32,
                'padding': 0,
                'border_radius': 8,
            },
            # combobox/input bumped to 28px (vs NORMAL=20) for HDPI legibility.
            # Both must stay equal — the QSS substitutes them in the same
            # selector group used for QComboBox/QLineEdit/QSpinBox.
            'combobox': {
                'height': 28,
                'min_height': 28,
                'max_height': 28,
                'padding': {'top': 4, 'right': 10, 'bottom': 4, 'left': 10},
                'item_height': 28,
                'icon_size': 18,
            },
            'input': {
                'height': 28,
                'min_height': 28,
                'max_height': 28,
                'padding': {'top': 4, 'right': 10, 'bottom': 4, 'left': 10},
                'border_radius': 5,
            },
            'button': {
                'height': 52,
                'min_width': 140,
                'icon_size': 28,
                'padding': {'top': 10, 'right': 16, 'bottom': 10, 'left': 16},
                'border_radius': 10,
            },
            'action_button': {
                'height': 36,
                'min_width': 36,
                'icon_size': 24,
                'padding': {'top': 5, 'right': 8, 'bottom': 5, 'left': 8},
                'border_radius': 6,
            },
            'tool_button': {
                'height': 38,
                'min_width': 38,
                'icon_size': 26,
                'padding': {'top': 3, 'right': 3, 'bottom': 3, 'left': 3},
                'border_radius': 5,
            },
            'key_button': {
                'width': 32,
                'height': 32,
                'min_size': 32,
                'max_size': 32,
                'icon_size': 18,
                'spacing': 4,
            },
            'property_override_button': {
                'size': 22,
            },
            'header': {
                'height': 36,
                'min_height': 32,
                'padding': {'top': 8, 'right': 12, 'bottom': 8, 'left': 12},
                'title_font_size': 13,
                'indicator_font_size': 10,
            },
            'layout': {
                'spacing_main': 2,
                'spacing_section': 3,
                'spacing_content': 3,
                'spacing_buttons': 4,
                'spacing_frame': 4,
                'margins_main': 4,
                'margins_section': 4,
                'margins_content': 4,
                'margins_frame': {'left': 4, 'top': 4, 'right': 4, 'bottom': 6},
                'margins_actions': {'left': 4, 'top': 7, 'right': 4, 'bottom': 7},
            },
            'groupbox': {
                'min_width': 250,
                'content_margins': {'top': 6, 'right': 8, 'bottom': 6, 'left': 8},
                'min_height': 40,
                'padding': 4,
                'title_padding': 4,
                'border_radius': 6,
            },
            'spacer': {
                'default_size': 4,
                'section_main': 6,
                'section_exploring': 4,
                'section_filtering': 4,
                'section_exporting': 4,
                'section_config': 8,
                'after_actions': 8,
            },
            'label': {
                'font_size': 15,
                'line_height': 24,
                'padding': 8,
            },
            'tree': {
                'item_height': 40,
                'indent': 28,
                'icon_size': 21,
            },
            'list': {
                'min_height': 225,
                'item_height': 36,
                'icon_size': 21,
            },
            'tab': {
                'height': 42,
                'padding': {'top': 6, 'right': 15, 'bottom': 6, 'left': 15},
                'font_size': 14,
            },
            'scrollbar': {
                'width': 6,
                'handle_min_height': 20,
            },
            'spacing': {
                'small': 6,
                'medium': 12,
                'large': 20,
                'extra_large': 30,
            },
            'margins': {
                'tight': {'top': 6, 'right': 6, 'bottom': 6, 'left': 6},
                'normal': {'top': 12, 'right': 12, 'bottom': 12, 'left': 12},
                'loose': {'top': 20, 'right': 20, 'bottom': 20, 'left': 20},
            },
            'icon_scaling': {
                'small': 24,
                'medium': 28,
                'large': 32,
            },
            'action_frame': {
                'min_height': 48,
                'max_height': 52,
                'padding': 4,
            },
        },
    }

    @classmethod
    def set_profile(cls, profile) -> None:
        """
        Set the active display profile.

        Args:
            profile: DisplayProfile enum value or string name (NORMAL, COMPACT, EXPANDED)
        """
        if isinstance(profile, DisplayProfile):
            cls._active_profile = profile
        elif isinstance(profile, str):
            profile_lower = profile.lower()
            for p in DisplayProfile:
                if p.value == profile_lower:
                    cls._active_profile = p
                    return
            cls._active_profile = DisplayProfile.NORMAL
        else:
            cls._active_profile = DisplayProfile.NORMAL

    @classmethod
    def get_profile(cls) -> DisplayProfile:
        """
        Get the current active display profile as Enum.

        Returns:
            DisplayProfile: Active profile enum
        """
        return cls._active_profile

    @classmethod
    def get_active_profile(cls) -> DisplayProfile:
        """
        Get the current active profile.

        Returns:
            DisplayProfile: Active profile enum
        """
        return cls._active_profile

    @classmethod
    def get_profile_name(cls) -> str:
        """
        Get the human-readable name of the current active profile.

        Returns:
            str: Active profile name (e.g., 'normal', 'compact', 'expanded')
        """
        if isinstance(cls._active_profile, DisplayProfile):
            return cls._active_profile.value
        return str(cls._active_profile)

    @classmethod
    def get_config(cls, *keys) -> Any:
        """
        Get configuration value for the active profile.

        Args:
            *keys: Nested keys to access (e.g., 'splitter', 'handle_width')
                   Can also be used as (component, key) for backward compatibility

        Returns:
            Configuration value or None if not found
        """
        # Get profile value string for dict lookup
        profile_name = cls._active_profile.value if isinstance(cls._active_profile, DisplayProfile) else cls._active_profile
        profile_config = cls._PROFILE_CONFIGS.get(profile_name, {})

        if not keys:
            return profile_config

        # Navigate through nested keys
        value = profile_config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return None

        return value

    @classmethod
    def get_button_height(cls, button_type: str = "button") -> int:
        """
        Get button height for current profile.

        Args:
            button_type: 'button', 'action_button', 'tool_button', or 'key_button'

        Returns:
            Height in pixels
        """
        config = cls.get_config(button_type)
        if config and isinstance(config, dict):
            return config.get('height', 28)
        return 28

    @classmethod
    def get_icon_size(cls, button_type: str = "button") -> int:
        """
        Get icon size for current profile.

        Args:
            button_type: 'button', 'action_button', 'tool_button', or 'key_button'

        Returns:
            Icon size in pixels
        """
        config = cls.get_config(button_type)
        if config and isinstance(config, dict):
            return config.get('icon_size', 18)
        # Fallback based on button type
        fallbacks = {'action_button': 20, 'tool_button': 22, 'key_button': 16, 'button': 18}
        return fallbacks.get(button_type, 18)

    @classmethod
    def get_padding_string(cls, component: str) -> str:
        """
        Get CSS padding string for a component.

        Args:
            component: Component name ('button', 'action_button', etc.)

        Returns:
            str: CSS padding value (e.g., '4px 8px')
        """
        # Default paddings
        paddings = {
            'button': '4px 8px',
            'action_button': '4px 12px',
            'key_button': '2px 4px',
            'combobox': '4px 8px',
            'frame': '6px',
        }
        return paddings.get(component, '4px')

    @classmethod
    def current_screen(cls):
        """The screen of the QGIS window, else the primary one (None when there is no screen)."""
        from qgis.PyQt.QtWidgets import QApplication
        try:
            from qgis.utils import iface
            screen = iface.mainWindow().screen()
            if screen:
                return screen
        except (ImportError, AttributeError, RuntimeError):  # no iface, or QWidget.screen() before Qt 5.14
            pass
        return QApplication.primaryScreen()

    @classmethod
    def profile_for_screen(cls, screen) -> DisplayProfile:
        """Profile for a screen.

        - COMPACT: usable logical height < 800 px, whatever the scaling (a 1080p
          laptop at 150 % reports 1280x720 logical px: Qt scales logical px by the
          devicePixelRatio at render time, so only the logical room decides the
          heights), or logical resolution < 1920x1080 (laptops, tablets)
        - HIDPI: devicePixelRatio >= 1.5 or logicalDotsPerInch > 120 (4K, Retina,
          Windows 125/150/200 % scaling)
        - NORMAL: standard desktop screens, and no screen at all
        """
        if not screen:
            return DisplayProfile.NORMAL
        geometry = screen.geometry()
        # The dock lives in the available area (taskbar excluded): HIDPI / NORMAL impose
        # a 600 px dock minimum height.
        try:
            available_height = screen.availableGeometry().height()
        except (AttributeError, RuntimeError):
            available_height = geometry.height()
        dpr = float(screen.devicePixelRatio() or 1.0)
        try:
            dpi = float(screen.logicalDotsPerInch() or 96.0)
        except (AttributeError, RuntimeError):
            dpi = 96.0
        if available_height < 800:
            return DisplayProfile.COMPACT
        if dpr >= 1.5 or dpi > 120.0:
            return DisplayProfile.HIDPI
        if geometry.width() < 1920 or geometry.height() < 1080:
            return DisplayProfile.COMPACT
        return DisplayProfile.NORMAL

    @classmethod
    def detect_profile_from_screen(cls) -> DisplayProfile:
        """Profile for the screen QGIS is on."""
        return cls.profile_for_screen(cls.current_screen())

    @classmethod
    def resolve_profile(cls, setting=None) -> DisplayProfile:
        """Profile for the UI_PROFILE setting: its value (a {'value': ...} entry or a string), or detected.

        'auto', and anything that is not a profile name, detect from the screen.
        """
        value = setting.get('value') if isinstance(setting, dict) else setting
        if isinstance(value, str):
            for profile in DisplayProfile:
                if profile.value == value.strip().lower():
                    return profile
        return cls.detect_profile_from_screen()


# Import ui_elements for centralized spacer/layout references
from .ui_elements import (  # noqa: F401
    SPACERS,
    LAYOUTS,
    ALL_SPACERS,
    ALL_LAYOUTS,
    get_spacers_by_section,
    get_layouts_by_section,
    get_spacer_size,
    get_layout_spacing,
    get_section_names,
    find_element_section,
)

__all__ = [
    'UIConfig',
    'DisplayProfile',
    # UI Elements
    'SPACERS',
    'LAYOUTS',
    'ALL_SPACERS',
    'ALL_LAYOUTS',
    'get_spacers_by_section',
    'get_layouts_by_section',
    'get_spacer_size',
    'get_layout_spacing',
    'get_section_names',
    'find_element_section',
]
