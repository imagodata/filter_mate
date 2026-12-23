"""
FilterMate UI Dialogs.

Modal dialog components for user interactions.
"""
from .favorites_manager import FavoritesManagerDialog  # noqa: F401
from .optimization_dialog import OptimizationDialog, OptimizationSettings, RecommendationDialog  # noqa: F401
from .export_group_recap_dialog import ExportGroupRecapDialog  # noqa: F401

__all__ = [
    'FavoritesManagerDialog',
    'OptimizationDialog',
    'OptimizationSettings',
    'RecommendationDialog',
    'ExportGroupRecapDialog',
]
