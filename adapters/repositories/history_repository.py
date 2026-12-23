"""
FilterMate History Repository

Centralized data access for filter history operations.
Eliminates SQL duplication across backends (PostgreSQL, Spatialite, OGR).

EPIC-1 Phase E4-S9: History Repository Pattern

This module provides a single source of truth for history-related SQL operations:
- Insert/delete/select from fm_subset_history table
- Consistent error handling and logging
- Support for both Spatialite and PostgreSQL connections

Author: FilterMate Team
Created: January 2026
"""

import logging
import threading
import uuid
from contextlib import contextmanager
from typing import Iterator, Optional, Tuple, List
from dataclasses import dataclass

logger = logging.getLogger('FilterMate.Adapters.Repositories.History')

# 2026-11-18: the ids of the history rows a filter task inserts while it runs, per thread (its run() and the
# workers of its parallel filtering). A task canceled by a second click takes back exactly these rows
# (core/tasks/history_snapshot.discard_history_rows), never those of the task that replaced it.
_recorded_inserts = threading.local()


@contextmanager
def recording_history_inserts(ids: List[str]) -> Iterator[List[str]]:
    """Inside the block, the id of each history row this thread inserts is appended to ``ids``."""
    previous = getattr(_recorded_inserts, 'ids', None)
    _recorded_inserts.ids = ids
    try:
        yield ids
    finally:
        _recorded_inserts.ids = previous


def recorded_history_inserts() -> Optional[List[str]]:
    """The list the inserts of this thread are recorded in; None outside recording_history_inserts()."""
    return getattr(_recorded_inserts, 'ids', None)


def note_history_insert(entry_id: Optional[str]) -> None:
    """Record the id of a history row just inserted by this thread (see recording_history_inserts)."""
    ids = getattr(_recorded_inserts, 'ids', None)
    if ids is not None and entry_id:
        ids.append(entry_id)


@dataclass
class HistoryEntry:
    """
    Represents a filter history entry.

    Attributes:
        id: Unique identifier (UUID)
        timestamp: Creation timestamp
        project_uuid: Project UUID
        layer_id: QGIS layer ID
        source_layer_id: Source layer ID (for filtered layers)
        seq_order: Sequence order for undo/redo
        subset_string: The SQL subset string
    """
    id: str
    timestamp: str
    project_uuid: str
    layer_id: str
    source_layer_id: str
    seq_order: int
    subset_string: str

    @classmethod
    def from_row(cls, row: tuple) -> 'HistoryEntry':
        """Create HistoryEntry from database row."""
        return cls(
            id=row[0],
            timestamp=row[1],
            project_uuid=row[2],
            layer_id=row[3],
            source_layer_id=row[4] if len(row) > 4 else '',
            seq_order=row[5] if len(row) > 5 else 0,
            subset_string=row[-1]  # Last column is always subset_string
        )


def _mark(connection) -> str:
    """The placeholder of the driver of ``connection``: ``?`` (sqlite3, where the table lives), ``%s`` (psycopg2)."""
    return '%s' if type(connection).__module__.split('.')[0].startswith('psycopg') else '?'


class HistoryRepository:
    """
    Repository for filter history operations.

    Provides centralized data access for fm_subset_history table,
    replacing duplicated SQL across backends.

    Every value is bound, never written in the SQL: the id of a layer is whatever its project file says (2026-12-23),
    not a UUID FilterMate made. Reset deleted by that id on a connection that could load extensions.

    Usage:
        repo = HistoryRepository(connection, cursor)
        repo.insert(project_uuid, layer_id, subset_string, seq_order)
        last_entry = repo.get_last_entry(project_uuid, layer_id)
        repo.delete_for_layer(project_uuid, layer_id)
    """

    def __init__(self, connection, cursor=None):
        """
        Initialize HistoryRepository.

        Args:
            connection: Database connection (sqlite3 or psycopg2)
            cursor: Optional database cursor (created if not provided)
        """
        self._conn = connection
        self._cursor = cursor if cursor else connection.cursor()
        self._is_external_cursor = cursor is not None
        self._mark = _mark(connection)

    def insert(
        self,
        project_uuid: str,
        layer_id: str,
        subset_string: str,
        seq_order: int,
        source_layer_id: str = ''
    ) -> Optional[str]:
        """
        Insert a new history entry.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID
            subset_string: SQL subset string
            seq_order: Sequence order
            source_layer_id: Optional source layer ID

        Returns:
            str: The generated entry UUID, or None on failure
        """
        entry_id = str(uuid.uuid4())
        m = self._mark

        try:
            self._cursor.execute(
                f"""INSERT INTO fm_subset_history
                    VALUES({m}, datetime(), {m}, {m}, {m}, {m}, {m});""",  # nosec B608 - placeholders only
                (entry_id, str(project_uuid), str(layer_id), str(source_layer_id), int(seq_order),
                 str(subset_string) if subset_string else '')
            )
            self._conn.commit()
            note_history_insert(entry_id)
            logger.debug(f"Inserted history entry {entry_id} for layer {layer_id}")
            return entry_id

        except Exception as e:
            logger.error(f"Failed to insert history entry: {e}")
            return None

    def delete_for_layer(
        self,
        project_uuid: str,
        layer_id: str
    ) -> int:
        """
        Delete all history entries for a layer.

        Used by reset action to clear filter history.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID

        Returns:
            int: Number of deleted rows
        """
        try:
            self._cursor.execute(
                f"""DELETE FROM fm_subset_history
                    WHERE fk_project = {self._mark} AND layer_id = {self._mark};""",  # nosec B608 - placeholders only
                (str(project_uuid), str(layer_id))
            )
            self._conn.commit()
            deleted = self._cursor.rowcount
            logger.debug(f"Deleted {deleted} history entries for layer {layer_id}")
            return deleted

        except Exception as e:
            logger.error(f"Failed to delete history for layer {layer_id}: {e}")
            return 0

    def delete_entry(
        self,
        project_uuid: str,
        layer_id: str,
        entry_id: str
    ) -> bool:
        """
        Delete a specific history entry.

        Used by unfilter action to remove the last entry.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID
            entry_id: Specific entry UUID to delete

        Returns:
            bool: True if deleted successfully
        """
        try:
            self._cursor.execute(
                f"""DELETE FROM fm_subset_history
                    WHERE fk_project = {self._mark}
                      AND layer_id = {self._mark}
                      AND id = {self._mark};""",  # nosec B608 - placeholders only
                (str(project_uuid), str(layer_id), str(entry_id))
            )
            self._conn.commit()
            deleted = self._cursor.rowcount > 0
            if deleted:
                logger.debug(f"Deleted history entry {entry_id}")
            return deleted

        except Exception as e:
            logger.error(f"Failed to delete history entry {entry_id}: {e}")
            return False

    def get_last_entry(
        self,
        project_uuid: str,
        layer_id: str
    ) -> Optional[HistoryEntry]:
        """
        Get the most recent history entry for a layer.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID

        Returns:
            HistoryEntry or None if no history exists
        """
        try:
            self._cursor.execute(
                f"""SELECT * FROM fm_subset_history
                    WHERE fk_project = {self._mark} AND layer_id = {self._mark}
                    ORDER BY seq_order DESC LIMIT 1;""",  # nosec B608 - placeholders only
                (str(project_uuid), str(layer_id))
            )
            row = self._cursor.fetchone()

            if row:
                return HistoryEntry.from_row(row)
            return None

        except Exception as e:
            logger.error(f"Failed to get last history entry: {e}")
            return None

    def get_last_subset_info(
        self,
        project_uuid: str,
        layer_id: str
    ) -> Tuple[Optional[str], int, Optional[str]]:
        """
        Get the last subset ID, sequence order, and subset string.

        Convenience method for common pattern used in filter actions.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID

        Returns:
            Tuple of (last_subset_id, last_seq_order, subset_string)
        """
        entry = self.get_last_entry(project_uuid, layer_id)

        if entry:
            return entry.id, entry.seq_order, entry.subset_string
        return None, 0, None

    def get_history(
        self,
        project_uuid: str,
        layer_id: str,
        limit: int = 100
    ) -> List[HistoryEntry]:
        """
        Get history entries for a layer.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID
            limit: Maximum number of entries to return

        Returns:
            List of HistoryEntry, ordered by seq_order DESC
        """
        try:
            self._cursor.execute(
                f"""SELECT * FROM fm_subset_history
                    WHERE fk_project = {self._mark} AND layer_id = {self._mark}
                    ORDER BY seq_order DESC LIMIT {self._mark};""",  # nosec B608 - placeholders only
                (str(project_uuid), str(layer_id), int(limit))
            )
            rows = self._cursor.fetchall()
            return [HistoryEntry.from_row(row) for row in rows]

        except Exception as e:
            logger.error(f"Failed to get history: {e}")
            return []

    def get_entry_count(
        self,
        project_uuid: str,
        layer_id: str
    ) -> int:
        """
        Get the number of history entries for a layer.

        Args:
            project_uuid: Project UUID
            layer_id: QGIS layer ID

        Returns:
            int: Number of history entries
        """
        try:
            self._cursor.execute(
                f"""SELECT COUNT(*) FROM fm_subset_history
                    WHERE fk_project = {self._mark} AND layer_id = {self._mark};""",  # nosec B608 - placeholders only
                (str(project_uuid), str(layer_id))
            )
            result = self._cursor.fetchone()
            return result[0] if result else 0

        except Exception as e:
            logger.error(f"Failed to get entry count: {e}")
            return 0

    def close(self):
        """Close cursor if it was created internally."""
        if not self._is_external_cursor and self._cursor:
            try:
                self._cursor.close()
            except Exception:  # nosec B110 - cursor close best-effort during cleanup
                pass


def create_history_repository(connection, cursor=None) -> HistoryRepository:
    """
    Factory function to create a HistoryRepository.

    Args:
        connection: Database connection
        cursor: Optional cursor

    Returns:
        HistoryRepository instance
    """
    return HistoryRepository(connection, cursor)
