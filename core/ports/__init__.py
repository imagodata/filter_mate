"""
FilterMate Core Ports Module.

Abstract interfaces (ports) for dependency inversion.
Defines contracts that adapters must implement.

This module follows the Hexagonal Architecture pattern:
- Ports define interfaces that the core depends on
- Adapters implement these interfaces with concrete code
- The core remains decoupled from external dependencies

Ports:
- BackendPort: Interface for filter execution backends
- LayerRepositoryPort: Interface for layer data access
- FavoritesRepositoryPort: Interface for favorites persistence
- ConfigRepositoryPort: Interface for configuration storage
- HistoryRepositoryPort: Interface for history persistence
- CachePort: Interface for caching services
- IFilterMatePublicAPI: Interface for inter-plugin communication
"""
try:
    from ...filtermate_core.ports.backend_port import (  # noqa: F401
        BackendPort,
        BackendInfo,
        BackendCapability,
    )
    from ...filtermate_core.ports.repository_port import (  # noqa: F401
        RepositoryPort,
        LayerRepositoryPort,
        FavoritesRepositoryPort,
        ConfigRepositoryPort,
        HistoryRepositoryPort,
    )
    from ...filtermate_core.ports.cache_port import (  # noqa: F401
        CachePort,
        CacheStats,
        CacheEntry,
        ResultCachePort,
        GeometryCachePort,
    )
    from ...filtermate_core.ports.filter_executor_port import (  # noqa: F401
        FilterExecutorPort,
        FilterExecutionResult,
        FilterStatus,
        BackendRegistryPort,
        CancellationCallback,
        ProgressCallback,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.ports.backend_port import (  # noqa: F401
        BackendPort,
        BackendInfo,
        BackendCapability,
    )
    from filtermate_core.ports.repository_port import (  # noqa: F401
        RepositoryPort,
        LayerRepositoryPort,
        FavoritesRepositoryPort,
        ConfigRepositoryPort,
        HistoryRepositoryPort,
    )
    from filtermate_core.ports.cache_port import (  # noqa: F401
        CachePort,
        CacheStats,
        CacheEntry,
        ResultCachePort,
        GeometryCachePort,
    )
    from filtermate_core.ports.filter_executor_port import (  # noqa: F401
        FilterExecutorPort,
        FilterExecutionResult,
        FilterStatus,
        BackendRegistryPort,
        CancellationCallback,
        ProgressCallback,
    )

# Geometric Filter Port (v4.1.0 - legacy API compatibility)
try:
    from ...filtermate_core.ports.geometric_filter_port import (  # noqa: F401
        GeometricFilterPort,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.ports.geometric_filter_port import (  # noqa: F401
        GeometricFilterPort,
    )

# Backend Services Facade (EPIC-1 Phase E13)
from .backend_services import (  # noqa: F401
    BackendServices,
    get_backend_services,
    get_postgresql_available,
    PostgreSQLAvailability,
)

# Materialized View Port (v4.2 - unified MV/temp table interface)
try:
    from ...filtermate_core.ports.materialized_view_port import (  # noqa: F401
        MaterializedViewPort,
        ViewType,
        ViewInfo,
        ViewConfig,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.ports.materialized_view_port import (  # noqa: F401
        MaterializedViewPort,
        ViewType,
        ViewInfo,
        ViewConfig,
    )

# Public API Port (v4.7.0 - Sprint 1 Narractive Integration)
from .public_api_port import (  # noqa: F401
    IFilterMatePublicAPI,
)

__all__ = [
    # Backend
    'BackendPort',
    'BackendInfo',
    'BackendCapability',
    # Repositories
    'RepositoryPort',
    'LayerRepositoryPort',
    'FavoritesRepositoryPort',
    'ConfigRepositoryPort',
    'HistoryRepositoryPort',
    # Cache
    'CachePort',
    'CacheStats',
    'CacheEntry',
    'ResultCachePort',
    'GeometryCachePort',
    # Filter Executor (v4.0.1)
    'FilterExecutorPort',
    'FilterExecutionResult',
    'FilterStatus',
    'BackendRegistryPort',
    'CancellationCallback',
    'ProgressCallback',
    # Geometric Filter (v4.1.0 - legacy API)
    'GeometricFilterPort',
    # Backend Services Facade (EPIC-1 E13)
    'BackendServices',
    'get_backend_services',
    'get_postgresql_available',
    'PostgreSQLAvailability',
    # Materialized View Port (v4.2)
    'MaterializedViewPort',
    'ViewType',
    'ViewInfo',
    'ViewConfig',
    # Public API (v4.7.0 - Narractive Integration)
    'IFilterMatePublicAPI',
]
