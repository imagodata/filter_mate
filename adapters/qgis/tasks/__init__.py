# -*- coding: utf-8 -*-
"""
FilterMate QGIS Tasks module.

Phase 4 Task Refactoring - ARCH-046/047

Provides focused, single-responsibility task classes
for async operations in QGIS.

Task Categories:
- BaseTask: Abstract base for all tasks
- SpatialTask: Spatial filter operations
- LayerTask: Layer management operations
- MultiStepTask: Multi-step progressive filtering
- ProgressHandler: Centralized progress reporting

Note: Export operations live in core/tasks/export_handler.py and are
driven by FilterEngineTask(task_action='export'). The standalone
ExportTask/BatchExportTask wrappers were removed (unused, missing
hardening from ad54833b/f769f134). So was FilterTask (2026-12-28: unused,
it listed ids of QGIS as values of a field "fid").
"""

from .base_task import (  # noqa: F401
    BaseFilterMateTask,
    TaskResult,
    TaskStatus,
)

from .progress_handler import (  # noqa: F401
    ProgressHandler,
    ProgressAggregator,
    ProgressEvent,
    ProgressPhase,
)

__all__ = [
    # Base
    'BaseFilterMateTask',
    'TaskResult',
    'TaskStatus',
    # Spatial
    # Layer
    # Multi-step (MIG-023)
    # Progress (MIG-023)
    'ProgressHandler',
    'ProgressAggregator',
    'ProgressEvent',
    'ProgressPhase',
]
