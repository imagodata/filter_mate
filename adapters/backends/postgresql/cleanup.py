# -*- coding: utf-8 -*-
"""
FilterMate PostgreSQL Cleanup Service - ARCH-010

Centralized PostgreSQL resource cleanup, consolidating logic from:
- filter_mate_app.py:402 (_cleanup_postgresql_session_views)
- filter_mate_dockwidget.py:3216 (_cleanup_postgresql_session_views)
- filter_mate_dockwidget.py:3292 (_cleanup_postgresql_schema_if_empty)

Part of Phase 1 Architecture Refactoring.

Features:
- Session view cleanup
- Orphaned view cleanup
- Schema management
- Circuit breaker integration
- Comprehensive logging

Author: FilterMate Team
Date: January 2025
"""

import logging
from typing import Optional, List, Tuple
from datetime import datetime

from ....infrastructure.database.sql_utils import sanitize_sql_identifier
from ....infrastructure.constants import DEFAULT_TEMP_SCHEMA, LEGACY_TEMP_SCHEMAS
from ....infrastructure.database.temp_objects import (
    is_filtermate_pg_temp_object,
    pg_drop_filtermate_schema,
    pg_drop_temp_objects,
    pg_find_temp_objects,
    pg_is_named,
    pg_quote_ident,
)

logger = logging.getLogger('FilterMate.Cleanup.PostgreSQL')

# Pre-computed buffer tables of the dynamic buffers (infrastructure.constants.
# TABLE_PREFIX_BUFFER). They live in the schema of their source table, not in
# the temp schema: see PostgreSQLExpressionBuilder._buffer_table_name.
BUFFER_TABLE_PREFIX = "fm_temp_buf_"


try:
    from ....filtermate_core.sql.postgresql.naming import session_token  # noqa: F401  (moved to the host-free core)
except ImportError:  # imported from the repository root (tests)
    from filtermate_core.sql.postgresql.naming import session_token  # noqa: F401


def _like_prefix(prefix: str) -> str:
    """LIKE pattern (``ESCAPE '!'``) matching names that start with ``prefix`` (``_`` and ``%`` literal).

    '!' rather than a backslash: no dependency on standard_conforming_strings.
    """
    escaped = prefix.replace('!', '!!').replace('_', '!_').replace('%', '!%')
    return escaped + '%'


def drop_session_buffer_tables(cursor, session_id, exclude_referenced_by=()) -> List[str]:
    """Drop the buffer tables of ``session_id`` in every schema; returns ``schema.table`` names.

    2026-10-17: the buffer tables are created in the schema of the source
    table (QGIS cannot see the temp schema from the layer connection), and
    the session cleanup only looked in the temp schema and ``public``.

    Only names FilterMate generates are dropped (``fm_temp_buf_<session>_<hash>``,
    checked again with ``is_filtermate_pg_temp_object``), quoted as they are, never with
    CASCADE; a table that cannot be dropped is left (each drop runs in a savepoint, so a
    refusal does not abort the caller's transaction). The caller commits. A table named by one
    of ``exclude_referenced_by`` (subset strings and other texts in use) stays.
    """
    cursor.execute(
        "SELECT schemaname, tablename FROM pg_tables WHERE tablename LIKE %s ESCAPE '!'",
        (_like_prefix(f"{BUFFER_TABLE_PREFIX}{session_token(session_id)}_"),),
    )
    dropped = []
    for schema, table in cursor.fetchall():
        if not is_filtermate_pg_temp_object('table', schema, table) or pg_is_named(table, exclude_referenced_by):
            continue
        cursor.execute("SAVEPOINT fm_drop_buffer_table")
        try:
            cursor.execute(f'DROP TABLE {pg_quote_ident(schema)}.{pg_quote_ident(table)}')  # nosec B608 - quoted
            cursor.execute("RELEASE SAVEPOINT fm_drop_buffer_table")
            dropped.append(f"{schema}.{table}")
        except Exception as e:
            logger.warning(f"Buffer table {schema}.{table} left in place: {e}")
            cursor.execute("ROLLBACK TO SAVEPOINT fm_drop_buffer_table")
    return dropped


class PostgreSQLCleanupService:
    """
    Centralized PostgreSQL resource cleanup.

    Consolidates cleanup logic for FilterMate session materialized views,
    indexes, and temporary schema management.

    Features:
    - Session view cleanup with proper error handling
    - Orphaned view detection and cleanup
    - Schema management (create/drop the temp schema)
    - Circuit breaker integration for stability
    - Comprehensive logging and metrics

    Usage:
        service = PostgreSQLCleanupService(
            session_id="abc123",
            schema="filter_mate_temp"
        )

        # Clean current session views
        count = service.cleanup_session_views(connexion)

        # Clean orphaned views from crashed sessions
        orphaned = service.cleanup_orphaned_views(connexion, max_age_hours=24)

        # Drop schema if empty
        dropped = service.cleanup_schema_if_empty(connexion)
    """

    # Default schema name for FilterMate temp objects (2026-10-17: the one
    # schema of infrastructure.constants, was 'filtermate_temp')
    DEFAULT_SCHEMA = DEFAULT_TEMP_SCHEMA

    # Materialized view prefix patterns (unified fm_temp_* prefix)
    MV_PREFIX = "fm_temp_mv_"
    SESSION_VIEW_PATTERN = "fm_temp_mv_{session_id}_%"

    def __init__(
        self,
        session_id: Optional[str] = None,
        schema: str = DEFAULT_SCHEMA,
        circuit_breaker=None
    ):
        """
        Initialize the cleanup service.

        Args:
            session_id: Current session identifier (used for cleanup targeting)
            schema: PostgreSQL schema name for temp objects
            circuit_breaker: Optional circuit breaker for PostgreSQL stability
        """
        self._session_id = session_id
        self._schema = schema
        self._circuit_breaker = circuit_breaker
        self._metrics = {
            'views_cleaned': 0,
            'indexes_cleaned': 0,
            'errors': 0,
            'last_cleanup': None
        }

        logger.debug(
            "PostgreSQLCleanupService initialized: "
            f"session={session_id[:8] if session_id else 'None'}, schema={schema}"
        )

    @property
    def session_id(self) -> Optional[str]:
        """Get current session ID."""
        return self._session_id

    @session_id.setter
    def session_id(self, value: str):
        """Set session ID."""
        self._session_id = value

    @property
    def schema(self) -> str:
        """Get schema name."""
        return self._schema

    @property
    def metrics(self) -> dict:
        """Get cleanup metrics."""
        return self._metrics.copy()

    def _check_circuit_breaker(self) -> bool:
        """
        Check if circuit breaker allows operation.

        Returns:
            True if operation should proceed, False if circuit is open
        """
        if self._circuit_breaker is None:
            return True

        if hasattr(self._circuit_breaker, 'is_open') and self._circuit_breaker.is_open:
            logger.debug("[PostgreSQL] PostgreSQL cleanup skipped - circuit breaker is OPEN")
            return False

        return True

    def _record_success(self):
        """Record successful operation for circuit breaker."""
        if self._circuit_breaker and hasattr(self._circuit_breaker, 'record_success'):
            self._circuit_breaker.record_success()

    def _record_failure(self):
        """Record failed operation for circuit breaker."""
        if self._circuit_breaker and hasattr(self._circuit_breaker, 'record_failure'):
            self._circuit_breaker.record_failure()
        self._metrics['errors'] += 1

    def cleanup_session_views(
        self,
        connexion,
        session_id: Optional[str] = None
    ) -> Tuple[int, List[str]]:
        """
        Clean up all materialized views for a session.

        Drops all materialized views and indexes prefixed with the session_id
        to prevent accumulation of orphaned views in the database.

        Args:
            connexion: Active PostgreSQL connection (psycopg2)
            session_id: Session ID to clean (defaults to instance session_id)

        Returns:
            Tuple of (count of views cleaned, list of view names)

        Raises:
            ValueError: If no session_id provided and none set on instance
        """
        target_session = session_id or self._session_id

        if not target_session:
            raise ValueError("No session_id provided for cleanup")

        if not self._check_circuit_breaker():
            return (0, [])

        cleaned_views = []

        try:
            cursor = connexion.cursor()

            # Find all materialized views for this session
            pattern = _like_prefix(f"{self.MV_PREFIX}{target_session}_")
            cursor.execute("""
                SELECT matviewname
                FROM pg_matviews
                WHERE schemaname = %s AND matviewname LIKE %s ESCAPE '!'
            """, (self._schema, pattern))

            views = [row[0] for row in cursor.fetchall()]

            safe_schema = sanitize_sql_identifier(self._schema)
            for view_name in views:
                try:
                    # Drop associated index first
                    # Handle both new (fm_temp_mv_) and legacy (mv_) prefixes
                    if view_name.startswith('fm_temp_mv_'):
                        index_name = sanitize_sql_identifier(f"{self._schema}_{view_name[11:]}_cluster")  # Remove 'fm_temp_mv_' prefix
                    else:
                        index_name = sanitize_sql_identifier(f"{self._schema}_{view_name[3:]}_cluster")  # Remove 'mv_' prefix (legacy)
                    cursor.execute(f'DROP INDEX IF EXISTS "{index_name}" CASCADE;')
                    self._metrics['indexes_cleaned'] += 1

                    # Drop the materialized view
                    safe_view = sanitize_sql_identifier(view_name)
                    cursor.execute(
                        f'DROP MATERIALIZED VIEW IF EXISTS "{safe_schema}"."{safe_view}" CASCADE;'
                    )
                    cleaned_views.append(view_name)
                    self._metrics['views_cleaned'] += 1

                    logger.debug(f"[PostgreSQL] Dropped MV: {view_name}")

                except Exception as e:
                    logger.warning(f"[PostgreSQL] Error dropping view {view_name}: {e}")
                    self._metrics['errors'] += 1

            connexion.commit()

            if cleaned_views:
                logger.info(
                    f"Cleaned up {len(cleaned_views)} materialized view(s) "
                    f"for session {target_session[:8]}"
                )

            self._metrics['last_cleanup'] = datetime.now().isoformat()
            self._record_success()

            return (len(cleaned_views), cleaned_views)

        except Exception as e:
            logger.error(f"[PostgreSQL] Error during session cleanup: {e}")
            self._record_failure()
            raise

    def cleanup_orphaned_views(
        self,
        connexion,
        max_age_hours: int = 24,
        known_sessions: Optional[List[str]] = None
    ) -> Tuple[int, List[str]]:
        """
        Clean up old orphaned views not cleaned by their sessions.

        Identifies views that appear to be from crashed or unclean shutdowns
        and removes them based on age heuristics.

        Args:
            connexion: Active PostgreSQL connection
            max_age_hours: Max age before considering a view orphaned
            known_sessions: List of active session IDs to preserve

        Returns:
            Tuple of (count of orphaned views cleaned, list of view names)
        """
        if not self._check_circuit_breaker():
            return (0, [])

        orphaned_views = []
        known_sessions = known_sessions or []

        # Include current session in known sessions
        if self._session_id and self._session_id not in known_sessions:
            known_sessions.append(self._session_id)

        try:
            cursor = connexion.cursor()

            # Get all FilterMate materialized views
            cursor.execute("""
                SELECT matviewname
                FROM pg_matviews
                WHERE schemaname = %s AND matviewname LIKE %s ESCAPE '!'
            """, (self._schema, _like_prefix(self.MV_PREFIX)))

            all_views = [row[0] for row in cursor.fetchall()]

            # Filter to views not belonging to known sessions
            for view_name in all_views:
                # Extract session ID from view name
                # New format: fm_temp_mv_{session_id}_{...}
                # Legacy format: mv_{session_id}_{...}
                if view_name.startswith('fm_temp_mv_'):
                    parts = view_name[11:].split('_', 1)  # After 'fm_temp_mv_'
                else:
                    parts = view_name[3:].split('_', 1)  # After 'mv_' (legacy)

                if len(parts) >= 1 and len(parts[0]) >= 6:  # Session IDs are typically 6-8 chars
                    view_session = parts[0]
                    if view_session not in known_sessions:
                        orphaned_views.append(view_name)

            # Clean orphaned views
            cleaned = []
            safe_schema = sanitize_sql_identifier(self._schema)
            for view_name in orphaned_views:
                try:
                    safe_view = sanitize_sql_identifier(view_name)
                    cursor.execute(
                        f'DROP MATERIALIZED VIEW IF EXISTS "{safe_schema}"."{safe_view}" CASCADE;'
                    )
                    cleaned.append(view_name)
                    self._metrics['views_cleaned'] += 1
                    logger.debug(f"[PostgreSQL] Dropped orphaned MV: {view_name}")
                except Exception as e:
                    logger.warning(f"[PostgreSQL] Error dropping orphaned view {view_name}: {e}")
                    self._metrics['errors'] += 1

            connexion.commit()

            if cleaned:
                logger.info(f"[PostgreSQL] Cleaned up {len(cleaned)} orphaned materialized view(s)")

            self._record_success()
            return (len(cleaned), cleaned)

        except Exception as e:
            logger.error(f"[PostgreSQL] Error during orphaned view cleanup: {e}")
            self._record_failure()
            raise

    def cleanup_schema_if_empty(
        self,
        connexion,
        force: bool = False
    ) -> bool:
        """
        Drop the filtermate schema if empty or forced.

        Checks for existing materialized views from other sessions before
        dropping. Use force=True to drop even if other sessions' views exist.

        Args:
            connexion: Active PostgreSQL connection
            force: If True, drop schema even if views exist

        Returns:
            True if schema was dropped, False otherwise
        """
        if not self._check_circuit_breaker():
            return False

        try:
            cursor = connexion.cursor()

            # Check if schema exists
            cursor.execute("""
                SELECT COUNT(*)
                FROM information_schema.schemata
                WHERE schema_name = %s
            """, (self._schema,))

            if cursor.fetchone()[0] == 0:
                logger.debug(f"[PostgreSQL] Schema '{self._schema}' does not exist")
                return False

            # Check for existing views
            cursor.execute("""
                SELECT matviewname
                FROM pg_matviews
                WHERE schemaname = %s
            """, (self._schema,))

            existing_views = [row[0] for row in cursor.fetchall()]

            if existing_views and not force:
                # Separate our views from other sessions
                our_views = []
                other_views = []

                for view_name in existing_views:
                    if self._session_id and view_name.startswith(f"{self.MV_PREFIX}{self._session_id}_"):
                        our_views.append(view_name)
                    else:
                        other_views.append(view_name)

                if other_views:
                    logger.info(
                        f"Schema '{self._schema}' has {len(other_views)} view(s) "
                        "from other sessions - not dropping"
                    )
                    return False

            # Drop the schema: FilterMate's own schemas only, and only when everything in
            # them is FilterMate's (emptied object by object, no CASCADE)
            result = pg_drop_filtermate_schema(connexion, self._schema)
            if result['status'] in ('dropped', 'absent'):
                logger.info(f"[PostgreSQL] Dropped schema '{self._schema}'")
                self._record_success()
                return True
            if result['status'] == 'error':
                self._record_failure()
            else:
                logger.info(
                    f"[PostgreSQL] Schema '{self._schema}' not dropped ({result['status']}"
                    f"{': ' + ', '.join(result['foreign'][:5]) if result['foreign'] else ''})"
                )
            return False

        except Exception as e:
            logger.error(f"[PostgreSQL] Error dropping schema: {e}")
            self._record_failure()
            return False

    def ensure_schema_exists(self, connexion) -> bool:
        """
        Ensure the filtermate temp schema exists.

        Args:
            connexion: Active PostgreSQL connection

        Returns:
            True if schema exists or was created, False on error
        """
        if not self._check_circuit_breaker():
            return False

        try:
            cursor = connexion.cursor()
            safe_schema = sanitize_sql_identifier(self._schema)
            cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{safe_schema}";')
            connexion.commit()

            logger.debug(f"[PostgreSQL] Ensured schema '{self._schema}' exists")
            self._record_success()
            return True

        except Exception as e:
            logger.error(f"[PostgreSQL] Error creating schema: {e}")
            self._record_failure()
            return False

    def get_session_view_count(self, connexion) -> int:
        """
        Get count of materialized views for current session.

        Args:
            connexion: Active PostgreSQL connection

        Returns:
            Number of views for this session
        """
        if not self._session_id:
            return 0

        try:
            cursor = connexion.cursor()
            pattern = _like_prefix(f"{self.MV_PREFIX}{self._session_id}_")

            cursor.execute("""
                SELECT COUNT(*)
                FROM pg_matviews
                WHERE schemaname = %s AND matviewname LIKE %s ESCAPE '!'
            """, (self._schema, pattern))

            return cursor.fetchone()[0]

        except Exception as e:
            logger.debug(f"[PostgreSQL] Error counting session views: {e}")
            return 0

    def get_all_filtermate_views(self, connexion) -> List[dict]:
        """
        List all FilterMate views in database with metadata.

        Args:
            connexion: Active PostgreSQL connection

        Returns:
            List of dicts with keys: name, session_id, schema
        """
        views = []

        try:
            cursor = connexion.cursor()

            cursor.execute("""
                SELECT matviewname
                FROM pg_matviews
                WHERE schemaname = %s AND matviewname LIKE %s ESCAPE '!'
            """, (self._schema, _like_prefix(self.MV_PREFIX)))

            for (view_name,) in cursor.fetchall():
                # Extract session ID from view name
                parts = view_name.split('_')
                session = parts[1] if len(parts) >= 2 else 'unknown'

                views.append({
                    'name': view_name,
                    'session_id': session,
                    'schema': self._schema
                })

            return views

        except Exception as e:
            logger.debug(f"[PostgreSQL] Error listing views: {e}")
            return []

    def cleanup_all_filtermate_objects(
        self,
        connexion,
        include_public_schema: bool = True,
        dry_run: bool = False
    ) -> Tuple[int, List[str]]:
        """
        Clean ALL FilterMate objects across all schemas (nuclear option).

        This method cleans up:
        - All filtermate_mv_* views in the temp schema (and the legacy filtermate_temp)
        - All filtermate_mv_* views in public schema (if include_public_schema=True)
        - All fm_temp_* objects
        - The temp schema(s) themselves

        Use this for complete cleanup after crashes or before uninstall.

        Args:
            connexion: Active PostgreSQL connection
            include_public_schema: Also clean views from public schema
            dry_run: If True, only list objects without deleting

        Returns:
            Tuple of (count of objects cleaned, list of object names)
        """
        cleaned_objects = []
        # 2026-10-17: also the temp schema of earlier versions (leftovers)
        schemas_to_check = [self._schema] + [s for s in LEGACY_TEMP_SCHEMAS if s != self._schema]
        temp_schemas = list(schemas_to_check)

        if include_public_schema:
            schemas_to_check.append('public')

        try:
            cursor = connexion.cursor()

            # FilterMate's objects only: exact prefixes (see temp_objects), in the schemas
            # asked for. No CASCADE; the legacy prefixes count in FilterMate's schemas only.
            # 2026-10-17: buffer tables live in the schema of their source table, whichever it is.
            found = [o for o in pg_find_temp_objects(cursor)
                     if o[1] in schemas_to_check or (o[0] == 'table' and o[2].startswith(BUFFER_TABLE_PREFIX))]

            if dry_run:
                for kind, schema, name in found:
                    full_name = f'"{schema}"."{name}"'
                    cleaned_objects.append(
                        f"[DRY RUN] Would drop {'MV' if kind == 'matview' else 'TABLE'}: {full_name}")
                    logger.info(f"[DRY RUN] Would drop: {full_name}")
            else:
                for kind, schema, name in pg_drop_temp_objects(connexion, cursor, found):
                    full_name = f'"{schema}"."{name}"'
                    if kind == 'matview':
                        cleaned_objects.append(f"MV: {full_name}")
                        self._metrics['views_cleaned'] += 1
                    else:
                        cleaned_objects.append(f"TABLE: {full_name}")
                    logger.debug(f"Dropped {kind}: {full_name}")
                if len(cleaned_objects) < len(found):
                    self._metrics['errors'] += len(found) - len(cleaned_objects)

                # Drop the temp schema(s) (current and earlier versions') when nothing but
                # FilterMate objects was in them: no CASCADE
                for temp_schema in temp_schemas:
                    if pg_drop_filtermate_schema(connexion, temp_schema)['status'] == 'dropped':
                        cleaned_objects.append(f"SCHEMA: {temp_schema}")
                        logger.info(f"Dropped schema: {temp_schema}")

            action = "Would clean" if dry_run else "Cleaned"
            logger.info(f"[PostgreSQL] {action} {len(cleaned_objects)} FilterMate objects")

            self._metrics['last_cleanup'] = datetime.now().isoformat()
            return (len(cleaned_objects), cleaned_objects)

        except Exception as e:
            logger.error(f"[PostgreSQL] Error during full cleanup: {e}")
            raise

    def cleanup_src_sel_views(
        self,
        connexion,
        dry_run: bool = False
    ) -> Tuple[int, List[str]]:
        """
        Clean filtermate_mv_src_sel_* views specifically.

        These are source selection views that can accumulate in the
        temp schema and cause dependency issues.

        Args:
            connexion: Active PostgreSQL connection
            dry_run: If True, only list without deleting

        Returns:
            Tuple of (count cleaned, list of view names)
        """
        cleaned = []
        pattern = _like_prefix('filtermate_mv_src_sel_')

        try:
            cursor = connexion.cursor()

            # Find in the temp schema
            cursor.execute("""
                SELECT matviewname
                FROM pg_matviews
                WHERE schemaname = %s AND matviewname LIKE %s ESCAPE '!'
                ORDER BY matviewname
            """, (self._schema, pattern))

            views = [row[0] for row in cursor.fetchall()]

            logger.info(f"Found {len(views)} src_sel views to clean")

            safe_schema = sanitize_sql_identifier(self._schema)
            for view_name in views:
                safe_view = sanitize_sql_identifier(view_name)
                full_name = f'"{safe_schema}"."{safe_view}"'

                if dry_run:
                    cleaned.append(f"[DRY RUN] {view_name}")
                else:
                    try:
                        cursor.execute(
                            f'DROP MATERIALIZED VIEW IF EXISTS {full_name} CASCADE;'
                        )
                        cleaned.append(view_name)
                        logger.debug(f"Dropped src_sel view: {view_name}")
                    except Exception as e:
                        logger.warning(f"Error dropping {view_name}: {e}")

            if not dry_run:
                connexion.commit()

            return (len(cleaned), cleaned)

        except Exception as e:
            logger.error(f"Error cleaning src_sel views: {e}")
            return (0, [])


# Factory function for easy instantiation

def create_cleanup_service(
    session_id: Optional[str] = None,
    schema: str = PostgreSQLCleanupService.DEFAULT_SCHEMA,
    use_circuit_breaker: bool = True
) -> PostgreSQLCleanupService:
    """
    Create a PostgreSQLCleanupService instance.

    Args:
        session_id: Session ID for cleanup targeting
        schema: Schema name for temp objects
        use_circuit_breaker: Whether to use circuit breaker

    Returns:
        Configured PostgreSQLCleanupService instance
    """
    circuit_breaker = None

    if use_circuit_breaker:
        try:
            from ....infrastructure.resilience import get_postgresql_breaker
            circuit_breaker = get_postgresql_breaker()
        except ImportError:
            logger.debug("[PostgreSQL] Circuit breaker not available")

    return PostgreSQLCleanupService(
        session_id=session_id,
        schema=schema,
        circuit_breaker=circuit_breaker
    )
