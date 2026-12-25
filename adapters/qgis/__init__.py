"""
FilterMate QGIS Adapters.

QGIS-specific implementations for tasks, signals, and layer management.

Submodules:
    - geometry_preparation: Geometry preparation for spatial filtering
    - tasks: Async task implementations
    - signals: QGIS signal handlers
"""


from .geometry_preparation import (  # noqa: F401
    GeometryPreparationAdapter,
    GeometryPreparationConfig,
    GeometryPreparationResult,
    create_geometry_preparation_adapter,
)


__all__ = [
    # Filter optimizer
    # Geometry preparation
    'GeometryPreparationAdapter',
    'GeometryPreparationConfig',
    'GeometryPreparationResult',
    'create_geometry_preparation_adapter',
    # Source feature resolver
]
