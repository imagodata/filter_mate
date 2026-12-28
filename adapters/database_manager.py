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
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from qgis.PyQt.QtCore import QCoreApplication

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsVectorLayer,
    QgsVectorFileWriter,
    QgsExpressionContextUtils,
    QgsProject
)

from .project_identity import Layers, ProjectFile, SavedCopy, layers_of, project_file
from ..core.domain.export_lines import none_ticked
from ..core.domain.project_favorites import own_id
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

    cursor.execute("SAVEPOINT fm_purge_stale_projects")
    try:
        delete_projects(cursor, stale_ids)
    except Exception:
        cursor.execute("ROLLBACK TO SAVEPOINT fm_purge_stale_projects")
        cursor.execute("RELEASE SAVEPOINT fm_purge_stale_projects")
        raise
    cursor.execute("RELEASE SAVEPOINT fm_purge_stale_projects")
    return len(stale_ids)


Kept = Tuple[ProjectFile, list, Union[Layers, SavedCopy, None]]  # DatabaseManager.follow_saved_before
NOWHERE = ProjectFile("", "")  # what the settings of QGIS keep of it: nothing
MOST_COPIES = 20  # followed at the opening of FilterMate: a script may have written a project per town


def _favorite_tables(cursor) -> set:
    """The tables of the favorites this database has: FavoritesManager makes them, not DatabaseManager."""
    cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                   "AND name IN ('fm_favorites', 'fm_favorites_project_files')")
    return {row[0] for row in cursor.fetchall()}


def _favorite_ids(text: Any) -> list:
    """The ids of a row of fm_favorites_project_files; none of a row that cannot be read."""
    try:
        ids = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return [one for one in ids if isinstance(one, str)] if isinstance(ids, list) else []


def delete_projects(cursor, project_ids, with_favorites: bool = False) -> None:
    """Delete the rows of ``project_ids``: the settings of their layers, the history of their filters, the favorite ids
    their file had, the projects themselves; their favorites too when asked (the purge never has any to delete)."""
    tables = [("fm_project_layers_properties", "fk_project"), ("fm_subset_history", "fk_project")]
    tables += [(name, "project_uuid") for name in sorted(_favorite_tables(cursor))
               if with_favorites or name != "fm_favorites"]
    for start in range(0, len(project_ids), 200):
        chunk = project_ids[start:start + 200]
        placeholders = ",".join("?" * len(chunk))
        for table, column in [*tables, ("fm_projects", "project_id")]:
            cursor.execute(f"DELETE FROM {table} WHERE {column} IN ({placeholders})", chunk)  # nosec B608 - fixed names, placeholders only


def _rows_of(cursor, identity) -> list:
    """``(id, settings)`` of the projects kept under a name and a folder (ProjectFile.identity); none for a project
    never saved: every one of them has the same."""
    if not identity[0]:
        return []
    return cursor.execute("SELECT project_id, project_settings FROM fm_projects WHERE project_name = ? "
                          "AND project_path = ?", identity).fetchall()


def _known_version(cursor, backup: ProjectFile) -> Tuple[Any, ...]:
    """The version (ProjectFile.version) of the backup of a file that what is kept under its name is of, be it nothing."""
    if not cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fm_backups'").fetchone():
        return ()
    return cursor.execute("SELECT time, size FROM fm_backups WHERE name = ? AND folder = ?",
                          backup.identity).fetchone() or ()


def _know_version(cursor, backup: ProjectFile) -> None:
    """What is kept under the name of ``backup`` now, be it nothing, is of what this file holds."""
    cursor.execute("CREATE TABLE IF NOT EXISTS fm_backups (name TEXT NOT NULL, folder TEXT NOT NULL, "
                   "time INTEGER NOT NULL, size INTEGER NOT NULL, PRIMARY KEY (name, folder))")
    cursor.execute("INSERT OR REPLACE INTO fm_backups VALUES (?, ?, ?, ?)",
                   (*backup.identity, *(backup.version or (0, 0))))


def _backup_from_before(cursor, saved: ProjectFile, times: int) -> Optional[ProjectFile]:
    """The backup of ``saved``, when QGIS put there what the file held before a project took its place. None when it
    keeps none; when the project was saved there more than once (``times``): the backup holds what was there since; and
    when it is still the version known: the file was not there, QGIS wrote no other one."""
    backup = saved.backup
    if backup is None or times > 1 or not backup.version:
        return None
    return None if _known_version(cursor, backup) == backup.version else backup


def _write_over(cursor, saved: ProjectFile, project_ids, times: int) -> Optional[ProjectFile]:
    """Another project is in the file ``saved``, over the one kept under ``project_ids``, none when it was never seen
    here. QGIS keeps what the file held in its backup: they are the ones of the backup from now on, in place of what it
    had. Else they go.

    Returns:
        The backup, None when it does not hold the project written over.
    """
    backup = _backup_from_before(cursor, saved, times)
    if backup is None:
        delete_projects(cursor, project_ids, with_favorites=True)
        return None
    delete_projects(cursor, [row[0] for row in _rows_of(cursor, backup.identity)], with_favorites=True)
    cursor.executemany("UPDATE fm_projects SET _updated_at = datetime(), project_name = ?, project_path = ? "
                       "WHERE project_id = ?", [(*backup.identity, one) for one in project_ids])
    _know_version(cursor, backup)
    return backup


def _layers_known(cursor, rows) -> Set[str]:
    """The ids of the layers of which something is kept in these projects (``_rows_of``)."""
    marks = ",".join("?" * len(rows))
    return {row[0] for row in cursor.execute(
        f"SELECT DISTINCT layer_id FROM fm_project_layers_properties WHERE fk_project IN ({marks})",  # nosec B608 - placeholders only
        [row[0] for row in rows])}


def _in_common(known: Set[str], held: Union[Layers, SavedCopy]) -> str:
    """What a project of which the layers ``known`` are kept has in common with one that has the layers ``held``. A layer
    is the same by its id.

    - "all": the layers of the one are all in the other, or none is known. The same project, before or after a layer
      was added.
    - "some": another project, made from the same one.
    - "none".
    """
    if known <= held.layers:
        return "all"
    if not known & held.layers:
        return "none"
    return "all" if held.vectors <= known else "some"


def copy_project_rows(cursor, source: str, target: str, favorite_ids=()) -> None:
    """Copy what project ``source`` has to project ``target``, each row under an id of its own: the settings of its
    layers, the history of its filters, its favorites (``own_id``: the one its file would give them).

    Args:
        cursor: Open sqlite3 cursor on the FilterMate database.
        source: Id of the project copied.
        target: Id of the copy.
        favorite_ids: The ids of the favorites the file of the copy holds.
    """
    for table, columns in (("fm_project_layers_properties", "layer_id, meta_type, meta_key, meta_value"),
                           ("fm_subset_history", "layer_id, layer_source_id, seq_order, subset_string")):
        # The head of an id says how its value is written (variables_manager.ROW_AS_IS)
        cursor.execute(
            f"INSERT INTO {table} (id, _updated_at, fk_project, {columns}) "  # nosec B608 - fixed names, values bound
            "SELECT CASE WHEN id LIKE 'v2-%' THEN 'v2-' ELSE '' END || lower(hex(randomblob(16))), _updated_at, ?, "
            f"{columns} FROM {table} WHERE fk_project = ?", (target, source))
    present = _favorite_tables(cursor)
    if "fm_favorites" in present:
        cursor.execute("SELECT * FROM fm_favorites WHERE project_uuid = ?", (source,))
        rows, columns = cursor.fetchall(), [column[0] for column in cursor.description]
        marks = ",".join("?" * len(columns))
        for row in rows:
            copied = dict(zip(columns, row), project_uuid=target)
            copied["id"] = own_id(target, copied["id"]) if copied["id"] else str(uuid.uuid4())
            cursor.execute(f"INSERT INTO fm_favorites ({','.join(columns)}) VALUES ({marks})",  # nosec B608 - the columns of the table, placeholders
                           list(copied.values()))
    if "fm_favorites_project_files" in present:
        cursor.execute("INSERT INTO fm_favorites_project_files (project_uuid, file_ids, updated_at) "
                       "VALUES (?, ?, datetime())", (target, json.dumps(sorted(set(favorite_ids)))))


def keep_only(cursor, project_id: str, layers, names) -> None:
    """Take off a project what is kept of layers it does not have: their settings, the history of their filters, their
    favorites. The lines of EXPORTING stay ticked when a layer to export is there, else none does, as in a project
    never seen.

    Args:
        cursor: Open sqlite3 cursor on the FilterMate database.
        project_id: Id of the project.
        layers: The ids of its layers.
        names: Their names: a favorite is one of a layer of its name too, its layer added again.
    """
    for table in ("fm_project_layers_properties", "fm_subset_history"):
        cursor.execute(f"SELECT DISTINCT layer_id FROM {table} WHERE fk_project = ?", (project_id,))  # nosec B608 - fixed names, values bound
        cursor.executemany(f"DELETE FROM {table} WHERE fk_project = ? AND layer_id = ?",  # nosec B608 - fixed names, values bound
                           [(project_id, one) for one, in cursor.fetchall() if one not in layers])
    if "fm_favorites" in _favorite_tables(cursor):
        cursor.execute("SELECT * FROM fm_favorites WHERE project_uuid = ?", (project_id,))
        columns = [column[0] for column in cursor.description]
        favorites = [dict(zip(columns, row)) for row in cursor.fetchall()]
        cursor.executemany("DELETE FROM fm_favorites WHERE id = ?", [
            (one["id"],) for one in favorites if (one.get("layer_id") or one.get("layer_name"))
            and one.get("layer_id") not in layers and one.get("layer_name") not in names])
    for (text,) in cursor.execute("SELECT project_settings FROM fm_projects WHERE project_id = ?", (project_id,)).fetchall():
        try:
            settings = json.loads(text or "{}")
        except ValueError:
            continue
        if isinstance(settings, dict) and isinstance(settings.get("EXPORTING"), dict):
            exporting = settings["EXPORTING"]
            there = [one for one in exporting.get("LAYERS_TO_EXPORT") or () if one in layers]
            settings["EXPORTING"] = dict(exporting, LAYERS_TO_EXPORT=there) if there else none_ticked(exporting)
            cursor.execute("UPDATE fm_projects SET project_settings = ? WHERE project_id = ?",
                           (json.dumps(settings), project_id))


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

    forgotten: Tuple[str, ...] = ()  # the files written over whose settings went with them, not said yet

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
        self._bound_file: Optional[ProjectFile] = None
        self.backed_up: Optional[ProjectFile] = None  # follow_saved_file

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
        project_file_name, project_file_path = project_file(self._project).identity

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

    @property
    def bound_file(self) -> Optional[ProjectFile]:
        """Where the project bound is saved; its name is empty for one never saved. None before any is bound."""
        return self._bound_file

    def project_file(self) -> ProjectFile:
        """Where the project on screen is saved."""
        return project_file(self._project)

    def follow_saved_file(self, saved: ProjectFile, config_data: Dict[str, Any], favorite_ids=(), times: int = 1) -> str:
        """The project was saved: its row is the one of the file it was saved in.

        - Saved for the first time: its row takes the name of the file (QGIS 3.28 says nothing when the name changes).
        - « Save as »: the copy has a row of its own, with the settings of the project as they are now, those of its
          layers, the history of its filters, its favorites with their usage. The row of the first file stays as it is.
          2026-12-24: that row stayed bound until the project was opened again; what was set meanwhile went to the first
          file or nowhere, and the copy opened as a project never seen.

        A row the file had before is that of a project written over. QGIS keeps it in the backup of the file: the row is
        that of the backup from now on (``_write_over``, ``follow_backup``). With no backup it goes. 2026-12-26: it
        always did, and a file written over by mistake, then put back, had lost its settings.

        Args:
            saved: ``project_file()`` when QGIS saved the project.
            config_data: The configuration, with the settings of the project (CURRENT_PROJECT).
            favorite_ids: The ids of the favorites the file holds (FavoritesManager.known_file_ids).
            times: How many times QGIS wrote this project in this file before it is followed there.

        Returns:
            str: "named" (the same row), "copied" (another one: ``project_uuid`` changed), "" when nothing was done.
            ``backed_up`` then says which file holds the project written over.
        """
        first, self.backed_up = self._bound_file, None
        if not self._project_uuid or first is None or not saved.name or saved.identity == first.identity:
            return ""
        bound = str(self._project_uuid)
        copied = str(uuid.uuid4()) if first.name else ""
        conn = self.get_connection()
        if conn is None:
            return ""
        try:
            settings = json.dumps(self._clean_for_json(config_data.get("CURRENT_PROJECT", {})))
            with conn:
                cur = conn.cursor()
                cur.execute("BEGIN IMMEDIATE")  # all or nothing: this connection commits each statement by itself
                cur.execute("SELECT project_id FROM fm_projects WHERE project_name = ? AND project_path = ? "
                            "AND project_id != ?", (*saved.identity, bound))
                written_over = [row[0] for row in cur.fetchall()]
                if copied:
                    cur.execute("INSERT INTO fm_projects VALUES (?, datetime(), datetime(), ?, ?, ?)",
                                (copied, *saved.identity, settings))
                    copy_project_rows(cur, bound, copied, favorite_ids)
                else:
                    cur.execute("UPDATE fm_projects SET _updated_at = datetime(), project_name = ?, project_path = ?, "
                                "project_settings = ? WHERE project_id = ?", (*saved.identity, settings, bound))
                backed_up = _write_over(cur, saved, written_over, times)  # the row ``bound`` may go: copied above
                if saved.backup_of is not None:
                    _know_version(cur, saved)
        except Exception as e:
            logger.error(f"The project saved in another file keeps the row of the first one: {e}")
            return ""
        finally:
            conn.close()
        self._bound_file, self.backed_up = saved, backed_up
        if written_over and backed_up is None:
            self.forgotten += (saved.name,)
        if not copied:
            return "named"
        self._project_uuid = copied
        logger.info(f"✓ Project saved as another file: UUID={copied[:8]}... (was {bound[:8]}...)")
        return "copied"

    def follow_saved_before(self, copies: List[SavedCopy], favorite_ids=()) -> List[Tuple[ProjectFile, ProjectFile]]:
        """« Save as » made before FilterMate was opened (SavedBeforeOpening): each file has the row it would have had
        with FilterMate open, a copy of that of the file it comes from as it was kept (``follow_saved_file``). Before
        the project is bound: ``initialize_database`` finds that row. The copies are gone through in their order, then
        written at once: a file may be copied, then written over, and two may have changed places.

        Args:
            copies: ``SavedBeforeOpening.stop()``.
            favorite_ids: The ids of the favorites the file of the project on screen holds.

        Returns:
            ``(first, saved)`` for each file that has now what was kept of ``first``, or nothing when nothing was, the
            backup of a file written over among them (``follow_saved_file``). The others are left as they were, but for
            what is of layers their project does not have (``_kept_there``).
        """
        if self._bound_file is not None or not copies or not os.path.exists(self._db_file_path):
            return []
        conn, on_screen = self.get_connection(), self.project_file().identity
        if conn is None:
            return []
        followed, written_over, own, forgotten = [], [], [], ()
        try:
            with conn:
                cur = conn.cursor()
                cur.execute("BEGIN IMMEDIATE")  # all or nothing: this connection commits each statement by itself
                # Under what name, the rows, and the copy whose layers alone it is of (None: all of it)
                rows = {copy.saved.identity: (copy.saved, _rows_of(cur, copy.saved.identity), None) for copy in copies}
                of_file = []
                for copy in copies:
                    if copy.first is not None and copy.first.identity not in rows:
                        found = rows[copy.first.identity] = self._kept_of(cur, copy.first, copy, copy.read)
                        if found[0] is not copy.first:
                            of_file.append(found[1])  # what is kept of a file, for its backup
                held, last = dict(rows), {}  # what is kept of the project each file holds, as the copies are made
                made = {}  # and of the one each copy wrote there
                for copy in copies:
                    place = copy.saved.identity
                    source = made.get(copy.like) or (rows if copy.former else held)[
                        place if copy.first is None else copy.first.identity]
                    held[place] = made[copy] = self._kept_there(cur, copy, rows[place], source)
                    last.pop(place, None)
                    last[place] = copy
                kept = [copy for place, copy in last.items() if copy.kept and held[place] is not rows[place]]
                for copy in sorted(reversed(kept), key=lambda one: one.saved.identity != on_screen)[:MOST_COPIES]:
                    place = copy.saved.identity
                    first, source, part = held[place]
                    times = sum(len(one.wrote) for one in copies if one.saved.identity == place)
                    if source is rows[place][1] and source and _backup_from_before(cur, copy.saved, times) is None:
                        own.append((source, part))
                        continue
                    for bound, settings in source[:1]:
                        copied = str(uuid.uuid4())
                        cur.execute("INSERT INTO fm_projects VALUES (?, datetime(), datetime(), ?, ?, ?)",
                                    (copied, *place, settings))
                        ids = favorite_ids if place == on_screen else ()  # and those the file had, not its backup
                        copy_project_rows(cur, bound, copied, ids if any(source is one for one in of_file)
                                          else self._ids_in_file(cur, bound, ids))
                        if part is not None:
                            keep_only(cur, copied, part.layers, part.names)
                    if copy.saved.backup_of is not None and copy.first is not None:
                        _know_version(cur, copy.saved)
                    written_over.append((copy.saved, [row[0] for row in rows[place][1]], times))
                    followed.append((first, copy.saved))
                for source, part in own:  # once copied from
                    for bound, _settings in source:
                        keep_only(cur, bound, part.layers, part.names)
                for saved, over, times in written_over:
                    backup = _write_over(cur, saved, over, times)
                    if backup is not None:
                        followed.append((saved, backup))
                    elif over:
                        forgotten += (saved.name,)
        except Exception as e:  # a database not made yet, or of another time: projects never seen, as before
            logger.warning(f"The projects saved before FilterMate was opened are not followed: {e}")
            return []
        finally:
            conn.close()
        self.forgotten += forgotten
        return followed

    def follow_backup(self, favorite_ids=()) -> List[Tuple[ProjectFile, ProjectFile]]:
        """The backup QGIS keeps beside a .qgs (X.qgs~) is opened by hand: it starts with what is kept of its file, as
        it has it when QGIS opens it in place of a file it cannot read. Before the project is bound, as
        ``follow_saved_before``. 2026-12-26: it was a project never seen; saved as X.qgs, to put it back, it took the place
        of the settings FilterMate kept of X.

        Args:
            favorite_ids: The ids of the favorites the backup holds.

        Returns:
            ``[(file, backup)]``, empty when the backup is left as it was. ``NOWHERE`` in place of the file: the backup
            has no more what it had, and is not the project of the file.
        """
        saved = self.project_file()
        if saved.backup_of is None or not os.path.exists(self._db_file_path):
            return []
        if self._project_uuid and self._bound_file is not None and self._bound_file.identity == saved.identity:
            return []  # bound again (F5)
        conn = self.get_connection()
        if conn is None:
            return []
        try:
            with conn:
                cur = conn.cursor()
                cur.execute("BEGIN IMMEDIATE")  # all or nothing: this connection commits each statement by itself
                own = _rows_of(cur, saved.identity)
                first, kept, part = self._kept_of(cur, saved, layers_of(self._project), saved.version)
                _know_version(cur, saved)
                if first is saved and kept == own:
                    return []
                for source, settings in kept[:1]:
                    copied = str(uuid.uuid4())
                    cur.execute("INSERT INTO fm_projects VALUES (?, datetime(), datetime(), ?, ?, ?)",
                                (copied, *saved.identity, settings))
                    copy_project_rows(cur, source, copied, favorite_ids)
                    if part is not None:
                        keep_only(cur, copied, part.layers, part.names)
                delete_projects(cur, [row[0] for row in own], with_favorites=True)
        except Exception as e:  # a database not made yet, or of another time: a project never seen, as before
            logger.warning(f"The backup of a project starts with nothing of it: {e}")
            return []
        finally:
            conn.close()
        return [(first if kept and part is None else NOWHERE, saved)]

    def know_backup(self) -> None:
        """The project bound was saved in its own file. When that is the backup of a file, opened by hand, what is kept
        under its name is of what it holds now (``_know_version``)."""
        saved = self._bound_file
        conn = self.get_connection() if self._project_uuid and saved is not None and saved.backup_of is not None else None
        if conn is None:
            return
        try:
            with conn:
                _know_version(conn.cursor(), saved)
        except Exception as e:  # read again, it may start with what is kept of the file
            logger.warning(f"The backup of a project was saved, which is not noted: {e}")
        finally:
            conn.close()

    @staticmethod
    def _kept_of(cur, place: ProjectFile, held: Union[Layers, SavedCopy], version) -> Kept:
        """What is kept of the project of a file, which has the layers ``held``: under its name. For the backup of a file
        (X.qgs~), whose ``version`` was read, that is so:

        - when it is the version known (``_know_version``);
        - when the user saved the backup itself since, with FilterMate not opened: it is later than the file, and what it
          held is in a backup of its own (X.qgs~~): the version known, or a later one, when they have a layer in common;
        - when no layer of the project of the file is known, and those of this one are.

        Else QGIS wrote another one since, as it saved the file: it is the project of the file, or what is of their layers
        when it has others by now. No clock but that of the files is read: that of a disk of the network may be ahead.
        """
        own, file = (place, _rows_of(cur, place.identity), None), place.backup_of
        if file is None:
            return own
        known, kept = _known_version(cur, place), _rows_of(cur, file.identity)
        if version and known == version:
            return own
        layers, its = _layers_known(cur, kept), _in_common(_layers_known(cur, own[1]), held)
        aside = place._replace(file_name=f"{place.file_name}~").version
        by_the_user = aside == known or its != "none" and aside[:1] >= known[:1]
        if known and by_the_user and version[:1] > file.version[:1]:
            return own
        if own[1] and its == "all" and not layers:
            return own
        shared = _in_common(layers, held) if kept else "none"
        return (place, [], None) if shared == "none" else (file, kept, held if shared == "some" else None)

    @staticmethod
    def _kept_there(cur, copy: SavedCopy, own: Kept, source: Kept) -> Kept:
        """What is kept of the project the file of ``copy`` holds now: ``source``, that of the first file, which takes
        the place of ``own``, what is kept under its name. ``own`` stays when it may still be that of the file:

        - the same project under another name, or a file someone else wrote since (``SavedCopy``);
        - set since, in another window of QGIS;
        - a project FilterMate never opened under its name, that has the layers of it, or some of them and no other: a
          file kept aside, brought back. With others too, it is another project made from the same one. A layer is the
          same by its id: what is of the layers it has stays (26/12/2026: all of it did).
        """
        written_over = own[1]
        if not written_over:
            return source if copy.first is not None or not copy.itself else own
        if copy.itself or copy.first is None:
            return own
        ids = [row[0] for row in written_over]
        marks = ",".join("?" * len(ids))
        utc, local = "datetime(?, 'unixepoch')", "datetime(?, 'unixepoch', 'localtime')"
        tables = [("fm_projects", "project_id", "_updated_at", utc), ("fm_subset_history", "fk_project", "_updated_at", utc),
                  ("fm_project_layers_properties", "fk_project", "_updated_at", utc)]
        if "updated_at" in {row[1] for row in cur.execute("PRAGMA table_info(fm_favorites)")}:  # not in an older database
            tables.append(("fm_favorites", "project_uuid", "updated_at", local))  # the clock of FavoritesManager
        for table, column, when, since in tables:
            if cur.execute(f"SELECT 1 FROM {table} WHERE {column} IN ({marks}) AND datetime({when}) > {since} LIMIT 1",  # nosec B608 - fixed names, placeholders only
                           (*ids, int(copy.since))).fetchone():
                return own
        first, known, _part = source
        if known or not first.name:
            return source
        shared = _in_common(_layers_known(cur, written_over), copy)
        return own if shared == "all" else source if shared == "none" else (*own[:2], copy)

    @staticmethod
    def _ids_in_file(cur, project_id: str, favorite_ids) -> Set[str]:
        """The ids of the favorites the file of a copy holds: ``favorite_ids``, and those the first file had when it was
        last seen here. One it has no more was removed on another computer, and goes from the copy too
        (project_favorites.reconcile)."""
        if "fm_favorites_project_files" not in _favorite_tables(cur):
            return set(favorite_ids)
        had = cur.execute("SELECT file_ids FROM fm_favorites_project_files WHERE project_uuid = ?",
                          (project_id,)).fetchone()
        return {*favorite_ids, *(_favorite_ids(had[0]) if had else ())}

    def _keep_uuid_in_project(self) -> None:
        """Write the id into the project when it was never saved, the only case where it is read back
        (_load_or_create_project). 2026-11-24: written into every project, it marked a .qgz modified at its opening
        on another computer (each computer writes its own id), panel open or closed."""
        if not project_file(self._project).name:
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
        saved = project_file(self._project)
        project_file_name, project_file_path = saved.identity

        # FIX 2026-01-19: Check if project is actually saved (has a name)
        # Unsaved projects have empty name/path which causes orphan favorites
        is_unsaved_project = not project_file_name
        own_uuid = str((self._project.customVariables() or {}).get('filterMate_db_project_uuid') or '')
        row_never_named = """
                SELECT * FROM fm_projects
                WHERE project_id = ?
                  AND (project_name = '' OR project_name IS NULL)
                  AND (project_path = '' OR project_path IS NULL)
                LIMIT 1;
            """

        if is_unsaved_project:
            logger.warning("⚠️ Project is not saved yet (no filename). Favorites may become orphaned.")
            logger.warning("   Save the project to ensure favorites persist correctly.")

        if is_unsaved_project:
            # 2026-11-24: a project with no file has an id of its own, the one it was given in this session (its
            # variable, which QgsProject.clear() empties), never the row of another unsaved project. The most recent
            # such row was reused before: every new project was bound to it, and its first "Save as" took the
            # favorites and settings of all the unsaved sessions before it into its .qgz.
            cursor.execute(row_never_named, (own_uuid,))
        else:
            # FIX 2026-01-19: Use parameterized queries to avoid SQL injection
            # and handle special characters (apostrophes, etc.) in paths
            cursor.execute("""
                SELECT * FROM fm_projects
                WHERE project_name = ? AND project_path = ?
                LIMIT 1;
            """, (project_file_name, project_file_path))

        results = cursor.fetchall()
        if not results and not is_unsaved_project and not saved.on_disk:
            # A project stored in a database, before 2026-12-24: its row had no name, and it is named below
            cursor.execute(row_never_named, (own_uuid,))
            results = cursor.fetchall()

        logger.debug(f"Looking for project: name='{project_file_name}', path='{project_file_path}'")
        logger.debug(f"Found {len(results)} matching project(s) in database")

        if len(results) == 1:
            result = results[0]
            self._project_uuid = result[0]
            logger.info(f"✓ Found existing project in database: UUID={self._project_uuid[:8]}...")
            # 2026-12-27: as stored. Its quotes were only ever doubled in the text of an INSERT: undoing it here
            # turned the '' of a setting into '
            config_data["CURRENT_PROJECT"] = json.loads(result[-1])
            # 2026-11-24: a project in use is not stale (purge_stale_projects)
            cursor.execute("UPDATE fm_projects SET _updated_at = datetime(), project_name = ?, project_path = ? "
                           "WHERE project_id = ?", (project_file_name, project_file_path, self._project_uuid))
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

            self._bound_file = self.project_file()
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

    def save_project_variables(self, config_data: Dict[str, Any]) -> bool:
        """
        Save project variables to database, in the row bound. Its name does not change here (follow_saved_file).

        Args:
            config_data: Configuration data to save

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

            project_file_name, project_file_path = project_file(self._project).identity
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
            project_settings = config_data.get("CURRENT_PROJECT", {})

            # Clean non-serializable objects (e.g., psycopg2 connections) before JSON serialization
            project_settings_clean = self._clean_for_json(project_settings)

            # The row of a project never saved is named once QGIS wrote its file (follow_saved_file). 2026-12-24: named
            # here, when the name changes, it kept the name of a file QGIS could not write.
            cur.execute("UPDATE fm_projects SET _updated_at = datetime(), project_settings = ? WHERE project_id = ?",
                        (json.dumps(project_settings_clean), str(self._project_uuid)))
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
