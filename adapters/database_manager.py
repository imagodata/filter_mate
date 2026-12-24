# -*- coding: utf-8 -*-
"""
Database Manager for FilterMate v3.0

Manages Spatialite database operations including initialization, schema migration,
and project configuration storage.

Extracted from filter_mate_app.py as part of MIG-024 (God Class reduction).

Author: FilterMate Team
Date: January 2026
"""
import os
import json
import uuid
import logging
from typing import Optional, Dict, Any, Tuple

from qgis.PyQt.QtCore import QCoreApplication

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsVectorLayer,
    QgsVectorFileWriter,
    QgsExpressionContextUtils,
    QgsProject
)

from ..core.domain.export_lines import none_ticked
from ..infrastructure.utils.task_utils import sqlite_connect
from ..infrastructure.feedback import show_error
from ..infrastructure.logging.redaction import mask_uri_secrets, scrub_secrets_in_place

logger = logging.getLogger('FilterMate.DatabaseManager')


STALE_PROJECT_MAX_AGE_DAYS = 30


def scrub_saved_project_secrets(cursor) -> int:
    """Mask the connection passwords an older version saved in ``fm_projects.project_settings``.

    A PostgreSQL layer without authcfg was once saved, URI and password included, as
    ``ACTIVE_POSTGRESQL``. Each affected row is rewritten once, masked; nothing is
    logged but the count.

    Args:
        cursor: Open sqlite3 cursor on the FilterMate database

    Returns:
        int: Number of values corrected
    """
    cursor.execute(
        "SELECT project_id, project_settings FROM fm_projects "
        "WHERE project_settings LIKE '%password%' OR project_settings LIKE '%://%' "
        "OR project_settings LIKE '%ACTIVE_POSTGRESQL%'")
    corrected = 0
    for project_id, raw in cursor.fetchall():
        try:
            settings = json.loads(raw)
        except (TypeError, ValueError):
            continue
        count = scrub_secrets_in_place(settings)
        if count:
            cursor.execute("UPDATE fm_projects SET project_settings = ? WHERE project_id = ?",
                           (json.dumps(settings), project_id))
            corrected += count
    return corrected


def purge_stale_projects(cursor, keep_project_uuid: Optional[str] = None,
                         max_age_days: int = STALE_PROJECT_MAX_AGE_DAYS) -> int:
    """
    Delete FilterMate rows of unsaved projects not touched for ``max_age_days``.

    An unsaved QGIS project has neither name nor path in ``fm_projects``. Its
    row is reached only by the session that created it (its id is in the
    project, ``_load_or_create_project``; 2026-11-24, no row of another unsaved
    project is reused any more), so it is unreachable garbage once it is old
    enough. Saved projects (non-empty path or name), the session's current
    project and the rows that still have favorites (orphan favorites, kept
    countable: deleting their row hid them even from
    ``count_orphan_favorites``) are never touched. The deletion runs inside a
    SAVEPOINT: on any error it is rolled back as a whole and the error
    re-raised.

    Args:
        cursor: Open sqlite3 cursor on the FilterMate database
        keep_project_uuid: UUID of the session's current project, always kept
        max_age_days: Age threshold in days

    Returns:
        int: Number of project rows deleted
    """
    params = [str(int(max_age_days))]
    keep_clause = ""
    if keep_project_uuid:
        keep_clause = " AND project_id != ?"
        params.append(str(keep_project_uuid))

    cursor.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'fm_favorites'")
    if cursor.fetchone()[0]:
        keep_clause += " AND project_id NOT IN (SELECT project_uuid FROM fm_favorites WHERE project_uuid IS NOT NULL)"

    cursor.execute(
        "SELECT project_id FROM fm_projects "  # nosec B608 - keep_clause holds literals and a ? placeholder, values bound via params
        "WHERE (project_path IS NULL OR project_path = '') "
        "AND (project_name IS NULL OR project_name = '') "
        "AND datetime(_updated_at) < datetime('now', '-' || ? || ' days')"
        + keep_clause,
        params
    )
    stale_ids = [row[0] for row in cursor.fetchall()]
    if not stale_ids:
        return 0

    cursor.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'fm_favorites_project_files'")
    has_project_files = bool(cursor.fetchone()[0])
    cursor.execute("SAVEPOINT fm_purge_stale_projects")
    try:
        for chunk_start in range(0, len(stale_ids), 200):
            chunk = stale_ids[chunk_start:chunk_start + 200]
            placeholders = ",".join("?" * len(chunk))
            cursor.execute(f"DELETE FROM fm_project_layers_properties WHERE fk_project IN ({placeholders})", chunk)  # nosec B608 - placeholders only
            cursor.execute(f"DELETE FROM fm_subset_history WHERE fk_project IN ({placeholders})", chunk)  # nosec B608 - placeholders only
            if has_project_files:  # the favorite ids their file had (FavoritesManager.remember_file_ids)
                cursor.execute(f"DELETE FROM fm_favorites_project_files WHERE project_uuid IN ({placeholders})", chunk)  # nosec B608 - placeholders only
            cursor.execute(f"DELETE FROM fm_projects WHERE project_id IN ({placeholders})", chunk)  # nosec B608 - placeholders only
    except Exception:
        cursor.execute("ROLLBACK TO SAVEPOINT fm_purge_stale_projects")
        cursor.execute("RELEASE SAVEPOINT fm_purge_stale_projects")
        raise
    cursor.execute("RELEASE SAVEPOINT fm_purge_stale_projects")
    return len(stale_ids)


class DatabaseManager:
    """
    Manages FilterMate's Spatialite database.

    Responsibilities:
    - Database file creation and initialization
    - Schema management and migrations
    - Project configuration storage
    - Connection management

    This class centralizes all Spatialite database operations that were
    previously scattered in FilterMateApp.
    """

    # Database schema version for migrations
    SCHEMA_VERSION = "1.6"

    def __init__(self, config_directory: str, project: QgsProject):
        """
        Initialize the database manager.

        Args:
            config_directory: Path to FilterMate configuration directory
            project: QGIS project instance
        """
        self._config_directory = config_directory
        self._project = project
        self._db_name = 'filterMate_db.sqlite'
        self._db_file_path = os.path.normpath(
            os.path.join(config_directory, self._db_name)
        )
        self._project_uuid: Optional[str] = None

    @property
    def db_file_path(self) -> str:
        """Get the database file path."""
        return self._db_file_path

    @property
    def project_uuid(self) -> Optional[str]:
        """Get the current project UUID."""
        return self._project_uuid

    @project_uuid.setter
    def project_uuid(self, value: str) -> None:
        """Set the project UUID."""
        self._project_uuid = value

    def _clean_for_json(self, obj: Any) -> Any:
        """
        Recursively clean an object for JSON serialization.

        Removes non-serializable objects like database connections. The result
        is written to config.json and to the project database, so
        ``ACTIVE_POSTGRESQL`` (a live connection at run time) is never kept
        whatever it holds - a URI there would carry the layer's password - and
        a password in the URI form (password=, scheme://user:x@host) in any other string is masked.

        Args:
            obj: Object to clean

        Returns:
            JSON-serializable version of the object
        """
        if obj is None:
            return None
        elif isinstance(obj, str):
            return mask_uri_secrets(obj)
        elif isinstance(obj, (int, float, bool)):
            return obj
        elif isinstance(obj, dict):
            cleaned = {}
            for key, value in obj.items():
                # Skip connection objects (psycopg2, sqlite3, etc.)
                if key == 'ACTIVE_POSTGRESQL':
                    cleaned[key] = None if value else value  # never persisted: not a connection, not a URI
                elif hasattr(value, 'cursor') and callable(getattr(value, 'cursor', None)):
                    cleaned[key] = None  # Replace connection with None
                else:
                    cleaned[key] = self._clean_for_json(value)
            return cleaned
        elif isinstance(obj, (list, tuple)):
            return [self._clean_for_json(item) for item in obj]
        else:
            # Try to convert to string for unknown types
            try:
                json.dumps(obj)
                return obj
            except (TypeError, ValueError):
                return None

    def get_connection(self):
        """
        Get a SQLite connection with proper error handling.

        Note: Uses sqlite_connect (not spatialite_connect) because
        the FilterMate configuration database doesn't need spatial functions.

        Returns:
            Connection object or None if connection fails
        """
        if not os.path.exists(self._db_file_path):
            logger.error(f"Database file does not exist: {self._db_file_path}")
            show_error(QCoreApplication.translate("DatabaseManager", "Database file does not exist: {0}").format(self._db_file_path))
            return None

        try:
            conn = sqlite_connect(self._db_file_path)
            return conn
        except Exception as error:
            error_msg = QCoreApplication.translate("DatabaseManager", "Failed to connect to database {0}: {1}").format(self._db_file_path, error)
            logger.error(error_msg)
            show_error(error_msg)
            return None

    def _ensure_db_directory(self) -> bool:
        """
        Ensure database directory exists, create if missing.

        Returns:
            bool: True if directory exists or was created, False on error
        """
        db_dir = os.path.dirname(self._db_file_path)
        if not os.path.exists(db_dir):
            try:
                os.makedirs(db_dir, exist_ok=True)
                logger.info(f"Created database directory: {db_dir}")
                return True
            except OSError as error:
                error_msg = QCoreApplication.translate("DatabaseManager", "Could not create database directory {0}: {1}").format(db_dir, error)
                logger.error(error_msg)
                show_error(error_msg)
                return False
        return True

    def _create_db_file(self, crs: QgsCoordinateReferenceSystem) -> bool:
        """
        Create SQLite database file if it doesn't exist.

        Note: Uses standard SQLite (not Spatialite) because the FilterMate
        configuration database doesn't need spatial functions.

        Args:
            crs: QgsCoordinateReferenceSystem for database creation

        Returns:
            bool: True if file exists or was created, False on error
        """
        if os.path.exists(self._db_file_path):
            return True

        memory_uri = (
            'NoGeometry?field=plugin_name:string(255,0)'
            '&field=_created_at:date(0,0)'
            '&field=_updated_at:date(0,0)'
            '&field=_version:string(255,0)'
        )
        layer_name = 'filterMate_db'
        layer = QgsVectorLayer(memory_uri, layer_name, "memory")

        try:
            save_options = QgsVectorFileWriter.SaveVectorOptions()
            save_options.driverName = "SQLite"
            save_options.fileEncoding = "utf-8"
            # Don't require Spatialite - use standard SQLite
            save_options.datasourceOptions = ["SQLITE_MAX_LENGTH=100000000"]

            writer = QgsVectorFileWriter.create(
                self._db_file_path,
                layer.fields(),
                layer.wkbType(),
                crs,
                QgsCoordinateTransformContext(),
                save_options
            )

            if writer.hasError() != QgsVectorFileWriter.WriterError.NoError:
                logger.error(f"Error creating database file: {writer.errorMessage()}")
                return False

            del writer  # Ensure file is closed
            return True
        except Exception as error:
            error_msg = QCoreApplication.translate("DatabaseManager", "Failed to create database file {0}: {1}").format(self._db_file_path, error)
            logger.error(error_msg)
            show_error(error_msg)
            return False

    def _initialize_schema(self, cursor, project_settings: Dict[str, Any]) -> None:
        """
        Initialize database schema with fresh tables and project entry.

        Args:
            cursor: Database cursor
            project_settings: Project configuration dictionary
        """
        project_file_name = os.path.basename(self._project.absoluteFilePath())
        project_file_path = self._project.absolutePath()

        cursor.execute("""
            INSERT INTO filterMate_db VALUES(
                1, 'FilterMate', datetime(), datetime(), ?
            );
        """, (self.SCHEMA_VERSION,))

        cursor.execute("""
            CREATE TABLE fm_projects (
                project_id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                _created_at DATETIME NOT NULL,
                _updated_at DATETIME NOT NULL,
                project_name VARYING CHARACTER(255) NOT NULL,
                project_path VARYING CHARACTER(255) NOT NULL,
                project_settings TEXT NOT NULL
            );
        """)

        cursor.execute("""
            CREATE TABLE fm_subset_history (
                id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                _updated_at DATETIME NOT NULL,
                fk_project VARYING CHARACTER(255) NOT NULL,
                layer_id VARYING CHARACTER(255) NOT NULL,
                layer_source_id VARYING CHARACTER(255) NOT NULL,
                seq_order INTEGER NOT NULL,
                subset_string TEXT NOT NULL,
                FOREIGN KEY (fk_project) REFERENCES fm_projects(project_id)
            );
        """)

        cursor.execute("""
            CREATE TABLE fm_project_layers_properties (
                id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                _updated_at DATETIME NOT NULL,
                fk_project VARYING CHARACTER(255) NOT NULL,
                layer_id VARYING CHARACTER(255) NOT NULL,
                meta_type VARYING CHARACTER(255) NOT NULL,
                meta_key VARYING CHARACTER(255) NOT NULL,
                meta_value TEXT NOT NULL,
                FOREIGN KEY (fk_project) REFERENCES fm_projects(project_id),
                CONSTRAINT property_unicity
                UNIQUE(fk_project, layer_id, meta_type, meta_key) ON CONFLICT REPLACE
            );
        """)

        # Create indexes for better query performance
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_layer_properties_lookup
            ON fm_project_layers_properties(fk_project, layer_id, meta_type);
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_layer_properties_by_project
            ON fm_project_layers_properties(fk_project);
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_subset_history_by_project
            ON fm_subset_history(fk_project, layer_id);
        """)

        logger.info("✓ Created database indexes for optimized queries")

        self._project_uuid = str(uuid.uuid4())

        # FIX 2026-01-19: Use parameterized query
        cursor.execute("""
            INSERT INTO fm_projects VALUES(
                ?, datetime(), datetime(),
                ?, ?, ?
            );
        """, (
            self._project_uuid,
            project_file_name,
            project_file_path,
            json.dumps(project_settings)
        ))

        # Set the project UUID for newly initialized database
        self._keep_uuid_in_project()

    def _keep_uuid_in_project(self) -> None:
        """Write the id into the project when it has no file, the only case where it is read back
        (_load_or_create_project). 2026-11-24: written into every project, it marked a .qgz modified at its opening
        on another computer (each computer writes its own id), panel open or closed."""
        if not os.path.basename(self._project.absoluteFilePath()) or not self._project.absolutePath():
            QgsExpressionContextUtils.setProjectVariable(
                self._project, 'filterMate_db_project_uuid', self._project_uuid
            )

    def _migrate_schema_if_needed(self, cursor) -> bool:
        """
        Migrate database schema if needed (add fm_subset_history table for v1.6+).

        Args:
            cursor: Database cursor

        Returns:
            bool: True if subset history table exists
        """
        cursor.execute("""
            SELECT count(*) FROM sqlite_master
            WHERE type='table' AND name='fm_subset_history';
        """)
        subset_history_exists = cursor.fetchone()[0] > 0

        if not subset_history_exists:
            logger.info("Migrating database: creating fm_subset_history table")
            cursor.execute("""
                CREATE TABLE fm_subset_history (
                    id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                    _updated_at DATETIME NOT NULL,
                    fk_project VARYING CHARACTER(255) NOT NULL,
                    layer_id VARYING CHARACTER(255) NOT NULL,
                    layer_source_id VARYING CHARACTER(255) NOT NULL,
                    seq_order INTEGER NOT NULL,
                    subset_string TEXT NOT NULL,
                    FOREIGN KEY (fk_project) REFERENCES fm_projects(project_id)
                );
            """)
            logger.debug("Migration completed: fm_subset_history table created")

        return subset_history_exists

    @staticmethod
    def _without_export_lines(project_settings: Dict[str, Any], config_data: Dict[str, Any]) -> Dict[str, Any]:
        """A project FilterMate never saw starts from the settings of the one before, but for its lines of EXPORTING: none
        is ticked (2026-12-24: the lines of a project are ticked when it opens, and Export writes those)."""
        exporting = project_settings.get("EXPORTING")
        if not isinstance(exporting, dict):
            return project_settings
        config_data["CURRENT_PROJECT"] = dict(project_settings, EXPORTING=none_ticked(exporting))
        return config_data["CURRENT_PROJECT"]

    def _load_or_create_project(
        self,
        cursor,
        project_settings: Dict[str, Any],
        config_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Load existing project from database or create new entry.

        Args:
            cursor: Database cursor
            project_settings: Project configuration dictionary
            config_data: Main configuration dictionary to update

        Returns:
            Updated config_data with CURRENT_PROJECT loaded
        """
        project_file_name = os.path.basename(self._project.absoluteFilePath())
        project_file_path = self._project.absolutePath()

        # FIX 2026-01-19: Check if project is actually saved (has a name)
        # Unsaved projects have empty name/path which causes orphan favorites
        is_unsaved_project = not project_file_name or project_file_name == '' or not project_file_path

        if is_unsaved_project:
            logger.warning("⚠️ Project is not saved yet (no filename). Favorites may become orphaned.")
            logger.warning("   Save the project to ensure favorites persist correctly.")

        if is_unsaved_project:
            # 2026-11-24: a project with no file has an id of its own, the one it was given in this session (its
            # variable, which QgsProject.clear() empties), never the row of another unsaved project. The most recent
            # such row was reused before: every new project was bound to it, and its first "Save as" took the
            # favorites and settings of all the unsaved sessions before it into its .qgz.
            own_uuid = (self._project.customVariables() or {}).get('filterMate_db_project_uuid')
            cursor.execute("""
                SELECT * FROM fm_projects
                WHERE project_id = ?
                  AND (project_name = '' OR project_name IS NULL)
                  AND (project_path = '' OR project_path IS NULL)
                LIMIT 1;
            """, (str(own_uuid or ''),))
        else:
            # FIX 2026-01-19: Use parameterized queries to avoid SQL injection
            # and handle special characters (apostrophes, etc.) in paths
            cursor.execute("""
                SELECT * FROM fm_projects
                WHERE project_name = ? AND project_path = ?
                LIMIT 1;
            """, (project_file_name, project_file_path))

        results = cursor.fetchall()

        logger.debug(f"Looking for project: name='{project_file_name}', path='{project_file_path}'")
        logger.debug(f"Found {len(results)} matching project(s) in database")

        if len(results) == 1:
            result = results[0]
            project_settings_str = result[-1].replace("''", "'")
            self._project_uuid = result[0]
            logger.info(f"✓ Found existing project in database: UUID={self._project_uuid[:8]}...")
            config_data["CURRENT_PROJECT"] = json.loads(project_settings_str)
            # 2026-11-24: a project in use is not stale (purge_stale_projects): a project stored in a database, found
            # by its variable, was purged 30 days after its creation, opened every day or not
            cursor.execute("UPDATE fm_projects SET _updated_at = datetime() WHERE project_id = ?",
                           (self._project_uuid,))
            self._keep_uuid_in_project()
        else:
            self._project_uuid = str(uuid.uuid4())
            logger.info(f"Creating new project entry in database: UUID={self._project_uuid[:8]}...")
            project_settings = self._without_export_lines(project_settings, config_data)
            # FIX 2026-01-19: Use parameterized query for INSERT as well
            cursor.execute("""
                INSERT INTO fm_projects VALUES(
                    ?, datetime(), datetime(),
                    ?, ?, ?
                );
            """, (
                self._project_uuid,
                project_file_name,
                project_file_path,
                json.dumps(project_settings)
            ))
            self._keep_uuid_in_project()

        return config_data

    def initialize_database(
        self,
        config_data: Dict[str, Any],
        fresh_reload: bool = False,
        config_json_path: Optional[str] = None
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Initialize FilterMate Spatialite database with required schema.

        Creates database file and tables if they don't exist. Sets up schema for
        storing project configurations, layer properties, and datasource information.

        Args:
            config_data: Main configuration dictionary
            fresh_reload: If True, delete and recreate database
            config_json_path: Path to config.json for updating fresh_reload flag

        Returns:
            Tuple of (success, updated_config_data)
        """
        if self._project is None:
            return False, config_data

        # Ensure database directory exists
        if not self._ensure_db_directory():
            return False, config_data

        logger.debug(f"Database file path: {self._db_file_path}")

        # Handle fresh reload
        if fresh_reload:
            try:
                os.remove(self._db_file_path)
                flag = config_data["APP"]["OPTIONS"]["FRESH_RELOAD_FLAG"]
                if isinstance(flag, dict) and 'value' in flag:
                    flag['value'] = False
                else:
                    config_data["APP"]["OPTIONS"]["FRESH_RELOAD_FLAG"] = False
                if config_json_path:
                    from ..infrastructure.utils.atomic_io import atomic_json_write
                    atomic_json_write(config_json_path, config_data, indent=4)
            except OSError as error:
                logger.error(f"Failed to remove database file: {error}")

        project_settings = config_data.get("CURRENT_PROJECT", {})

        # Create database file if missing
        crs = QgsCoordinateReferenceSystem("epsg:4326")
        if not self._create_db_file(crs):
            return False, config_data

        try:
            conn = self.get_connection()
            if conn is None:
                error_msg = QCoreApplication.translate("DatabaseManager", "Cannot initialize FilterMate database: connection failed")
                logger.error(error_msg)
                show_error(error_msg)
                return False, config_data
        except Exception as e:
            error_msg = QCoreApplication.translate("DatabaseManager", "Critical error connecting to database: {0}").format(str(e))
            logger.error(error_msg)
            show_error(error_msg)
            return False, config_data

        try:
            with conn:
                cur = conn.cursor()
                cur.execute("PRAGMA foreign_keys = ON;")

                # Check if database is already initialized
                cur.execute("""
                    SELECT count(*) FROM sqlite_master
                    WHERE type='table' AND name='fm_projects';
                """)
                tables_exist = cur.fetchone()[0] > 0

                if not tables_exist:
                    # Initialize fresh schema
                    self._initialize_schema(cur, self._without_export_lines(project_settings, config_data))
                    conn.commit()
                else:
                    # Database already initialized - migrate if needed
                    self._migrate_schema_if_needed(cur)

                    # Load or create project entry
                    config_data = self._load_or_create_project(
                        cur, project_settings, config_data
                    )
                    conn.commit()

                    # PERF 2026-09-12: drop stale entries of never-saved projects.
                    # Every session on an unsaved project creates a new UUID that
                    # can never be matched again; a real profile accumulated 75 of
                    # them (31 MB) in a few weeks.
                    try:
                        purged = purge_stale_projects(cur, keep_project_uuid=self._project_uuid)
                        if purged:
                            conn.commit()
                            logger.info(f"Purged {purged} stale unsaved project(s) from FilterMate database")
                    except Exception as purge_err:
                        logger.debug(f"Stale project purge skipped: {purge_err}")

                    # Passwords an older version saved with the project settings: mask them once
                    try:
                        scrubbed = scrub_saved_project_secrets(cur)
                        if scrubbed:
                            conn.commit()
                            logger.info(f"Masked {scrubbed} saved connection password(s) in the FilterMate database")
                    except Exception as scrub_err:
                        logger.debug(f"Saved password masking skipped: {scrub_err}")

            return True, config_data

        except Exception as e:
            error_msg = QCoreApplication.translate("DatabaseManager", "Error during database initialization: {0}").format(str(e))
            logger.error(error_msg)
            show_error(error_msg)
            return False, config_data
        finally:
            if conn:
                try:
                    cur.close()
                    conn.close()
                except Exception as e:
                    logger.debug(f"Error closing database connection: {e}")

    def save_project_variables(
        self,
        config_data: Dict[str, Any],
        project_name: Optional[str] = None
    ) -> bool:
        """
        Save project variables to database.

        Args:
            config_data: Configuration data to save
            project_name: Optional new project name

        Returns:
            bool: True if save successful
        """
        if not self._project_uuid:
            return False  # 2026-11-24: no project bound (one closed since): no row is written
        conn = None
        cur = None
        try:
            conn = self.get_connection()
            if conn is None:
                return False
            cur = conn.cursor()

            project_file_name = project_name or os.path.basename(
                self._project.absoluteFilePath()
            )
            project_file_path = self._project.absolutePath()
            # 2026-09-14: this UPDATE used to copy whatever QgsProject held at
            # that moment into the row of the session's UUID. fileNameChanged
            # fires with the NEXT project's name before the UUID is switched,
            # and the closed project has none: rows were renamed to another
            # project or emptied, could never be matched again, and every open
            # created a new row and re-migrated the "orphan" favorites (31
            # unnamed rows, five copies of one favorite in the live database).
            cur.execute(
                "SELECT project_name, project_path FROM fm_projects WHERE project_id = ?",
                (str(self._project_uuid),)
            )
            stored = cur.fetchone()
            stored_name = (stored[0] or '') if stored else ''
            stored_path = (stored[1] or '') if stored else ''
            if stored_name and (project_file_name != stored_name or project_file_path != stored_path):
                logger.debug(
                    f"save_project_variables: QGIS project is '{project_file_name}' but the row of "
                    f"{str(self._project_uuid)[:8]} belongs to '{stored_name}' - not saved"
                )
                return False
            project_file_name = project_file_name or stored_name
            project_file_path = project_file_path or stored_path
            project_settings = config_data.get("CURRENT_PROJECT", {})

            # Clean non-serializable objects (e.g., psycopg2 connections) before JSON serialization
            project_settings_clean = self._clean_for_json(project_settings)

            cur.execute(
                """UPDATE fm_projects SET
                   _updated_at = datetime(),
                   project_name = ?,
                   project_path = ?,
                   project_settings = ?
                   WHERE project_id = ?""",
                (project_file_name, project_file_path,
                 json.dumps(project_settings_clean), str(self._project_uuid))
            )
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to save project variables: {e}")
            return False
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()

    def save_layer_property(
        self,
        layer_id: str,
        key_group: str,
        key: str,
        value: Any
    ) -> bool:
        """
        Save a single layer property to the database.

        Args:
            layer_id: Layer ID
            key_group: Property group (e.g., 'filtering', 'exploring')
            key: Property key
            value: Property value

        Returns:
            bool: True if save successful
        """
        if not self._project_uuid:
            logger.warning("Cannot save layer property: no project UUID")
            return False

        conn = None
        cur = None
        try:
            conn = self.get_connection()
            if conn is None:
                return False
            cur = conn.cursor()

            property_id = str(uuid.uuid4())
            value_json = json.dumps(value).replace("'", "''") if not isinstance(value, str) else value

            cur.execute("""
                INSERT OR REPLACE INTO fm_project_layers_properties
                (id, _updated_at, fk_project, layer_id, meta_type, meta_key, meta_value)
                VALUES (?, datetime(), ?, ?, ?, ?, ?)
            """, (property_id, str(self._project_uuid), layer_id, key_group, key, value_json))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Failed to save layer property: {e}")
            return False
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()
