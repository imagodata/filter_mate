# -*- coding: utf-8 -*-
"""
Infrastructure Database Package

Database utilities and connection management for FilterMate.

Exports:
    - create_prepared_statements: Factory for prepared statement managers
    - PreparedStatementManager: Base class for prepared statements
    - PostgreSQLPreparedStatements: PostgreSQL implementation
    - SpatialitePreparedStatements: Spatialite implementation
    - NullPreparedStatements: Null object pattern implementation
    - Connection Pool: PostgreSQL connection pooling (v4.0.4)
"""

from .prepared_statements import (  # noqa: F401
    PreparedStatementManager,
    PostgreSQLPreparedStatements,
    SpatialitePreparedStatements,
    NullPreparedStatements,
    create_prepared_statements,
)

from .connection_pool import (  # noqa: F401
    # Main API
    get_pool_manager,
    get_pooled_connection_from_layer,
    release_pooled_connection,
    pooled_connection_from_layer,
    cleanup_pools,
    # Classes
    PostgreSQLConnectionPool,
    PostgreSQLPoolManager,
    PoolStats,
    # Legacy compatibility
    get_pool,
    register_pool,
    unregister_pool,
)

from .postgresql_support import (  # noqa: F401
    psycopg2,
    PSYCOPG2_AVAILABLE,
    POSTGRESQL_AVAILABLE,
)


from .sql_utils import (  # noqa: F401
    sanitize_sql_identifier,
    safe_set_subset_string,
    create_temp_spatialite_table,
    format_pk_values_for_sql,
)

__all__ = [
    # Prepared Statements
    'PreparedStatementManager',
    'PostgreSQLPreparedStatements',
    'SpatialitePreparedStatements',
    'NullPreparedStatements',
    'create_prepared_statements',
    # Connection Pool
    'get_pool_manager',
    'get_pooled_connection_from_layer',
    'release_pooled_connection',
    'pooled_connection_from_layer',
    'cleanup_pools',
    'PostgreSQLConnectionPool',
    'PostgreSQLPoolManager',
    'PoolStats',
    'get_pool',
    'register_pool',
    'unregister_pool',
    # PostgreSQL Support
    'psycopg2',
    'PSYCOPG2_AVAILABLE',
    'POSTGRESQL_AVAILABLE',
    # Style Filter Fixer (v4.8.3)
    # SQL Utils (v4.3.8 - centralized)
    'sanitize_sql_identifier',
    'safe_set_subset_string',
    'create_temp_spatialite_table',
    'format_pk_values_for_sql',
]
