# -*- coding: utf-8 -*-
"""
Favorites Migration Service for FilterMate.

Handles automatic migration of orphan favorites and database maintenance.

Author: FilterMate Team
Date: January 2026
"""

import json
import os
import logging
from typing import Optional, Dict, List, Tuple, Any
from datetime import datetime

try:
    from ...filtermate_core.domain.schema_constants import GLOBAL_PROJECT_UUID
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.schema_constants import GLOBAL_PROJECT_UUID

logger = logging.getLogger('FilterMate.FavoritesMigration')


def _canon(value: Any) -> Any:
    """One form for a JSON column in a dedupe key: NULL, "", {} and [] are the same absence, key order is not a
    difference, and what is not JSON compares as text."""
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    if not text.strip() or text.strip() in ("{}", "[]", "null"):
        return None
    try:
        return json.dumps(json.loads(text), sort_keys=True)
    except ValueError:
        return text


def _dedupe_key(name: Any, expression: Any, layer_name: Any, spatial: Any = None, remote: Any = None) -> Tuple:
    """Two favorites are the same copy when name, expression, layer AND what they filter with match: two that only
    differ by buffer lost one, and the deletion went into the .qgz (audit of 2026-11-24)."""
    return (name, expression, layer_name, _canon(spatial), _canon(remote))


def _favorite_columns(cursor: Any) -> List[str]:
    """The columns fm_favorites has here: older databases lack spatial_config and remote_layers."""
    return [row[1] for row in cursor.execute("PRAGMA table_info(fm_favorites)")]


class FavoritesMigrationService:
    """
    Service for managing favorites migrations and cleanup.

    Provides:
    - Automatic orphan favorites migration on project load
    - Database cleanup for unused projects
    - Statistics and reporting
    """

    def __init__(self, db_path: Optional[str] = None):
        """
        Initialize FavoritesMigrationService.

        Args:
            db_path: Path to FilterMate SQLite database
        """
        self._db_path = db_path

    def set_database(self, db_path: str) -> None:
        """Set the database path."""
        self._db_path = db_path

    # ─────────────────────────────────────────────────────────────────
    # Orphan Migration
    # ─────────────────────────────────────────────────────────────────

    def count_orphan_favorites(self) -> int:
        """
        Count favorites associated with orphan projects.

        Returns:
            Number of orphan favorites
        """
        if not self._db_path or not self._favorites_table_exists():
            return 0

        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()

            # Find favorites in orphan projects (empty name/path)
            cursor.execute("""
                SELECT COUNT(*) FROM fm_favorites f
                JOIN fm_projects p ON f.project_uuid = p.project_id
                WHERE (p.project_name = '' OR p.project_name IS NULL)
                  AND (p.project_path = '' OR p.project_path IS NULL)
            """)

            count = cursor.fetchone()[0]
            conn.close()

            return count

        except Exception as e:
            logger.error(f"Error counting orphan favorites: {e}")
            return 0

    def get_orphan_favorites_details(self) -> List[Dict[str, Any]]:
        """
        Get details of orphan favorites.

        Returns:
            List of dicts with favorite details
        """
        if not self._db_path:
            return []

        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            cursor.execute("""
                SELECT f.id, f.name, f.expression, f.created_at, p.project_id
                FROM fm_favorites f
                JOIN fm_projects p ON f.project_uuid = p.project_id
                WHERE (p.project_name = '' OR p.project_name IS NULL)
                  AND (p.project_path = '' OR p.project_path IS NULL)
                ORDER BY f.created_at DESC
            """)

            results = []
            for row in cursor.fetchall():
                results.append({
                    'id': row['id'],
                    'name': row['name'],
                    'expression': row['expression'][:50] + '...' if len(row['expression']) > 50 else row['expression'],
                    'created_at': row['created_at'],
                    'orphan_project_uuid': row['project_id']
                })

            conn.close()
            return results

        except Exception as e:
            logger.error(f"Error getting orphan favorites details: {e}")
            return []

    def migrate_orphan_favorites(
        self,
        target_project_uuid: str,
        source_project_uuid: Optional[str] = None
    ) -> Tuple[int, List[str]]:
        """
        Migrate orphan favorites to a target project.

        Args:
            target_project_uuid: UUID of the target project
            source_project_uuid: Optional specific orphan project UUID to migrate
                                (if None, migrates all orphans)

        Returns:
            Tuple of (migrated_count, list of migrated favorite names)
        """
        if not self._db_path or not target_project_uuid:
            return 0, []

        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()

            columns = _favorite_columns(cursor)
            extra_here = ", f.spatial_config, f.remote_layers" \
                if "spatial_config" in columns and "remote_layers" in columns else ""
            # Get orphan favorites (only fixed column names are interpolated: no user input in the text)
            if source_project_uuid:
                cursor.execute(
                    "SELECT f.id, f.name, f.expression, f.layer_name" + extra_here +  # nosec B608 - fixed columns; values are bound
                    """ FROM fm_favorites f
                    WHERE f.project_uuid = ?
                """, (source_project_uuid,))  # nosec B608 - fixed columns only
            else:
                # Not the target itself: a project never saved has the shape of an orphan, and its own favorites
                # were found identical to themselves and deleted (review of 2026-11-24).
                cursor.execute(
                    "SELECT f.id, f.name, f.expression, f.layer_name" + extra_here +  # nosec B608 - fixed columns; values are bound
                    """ FROM fm_favorites f
                    JOIN fm_projects p ON f.project_uuid = p.project_id
                    WHERE (p.project_name = '' OR p.project_name IS NULL)
                      AND (p.project_path = '' OR p.project_path IS NULL)
                      AND f.project_uuid != ?
                """, (target_project_uuid,))  # nosec B608 - fixed columns only
            favorites_to_migrate = cursor.fetchall()

            if not favorites_to_migrate:
                conn.close()
                logger.info("No orphan favorites to migrate")
                return 0, []

            # 2026-09-14: every project open that created a new project row
            # migrated the previous copies again and the .qgz backup restore
            # added one more (five identical "YONNE" favorites in the live
            # database). An orphan identical to a favorite already in the target, or to one migrated in this
            # batch, is dropped instead of moved (name, expression, layer AND buffer since the audit of
            # 2026-11-24: two favorites that only differed by buffer lost one).
            columns = _favorite_columns(cursor)
            extra = ", spatial_config, remote_layers" if "spatial_config" in columns and "remote_layers" in columns \
                else ""
            cursor.execute(
                "SELECT name, expression, layer_name" + extra + " FROM fm_favorites WHERE project_uuid = ?",  # nosec B608 - fixed columns; UUID bound
                (target_project_uuid,)
            )  # nosec B608 - fixed columns only
            present = {_dedupe_key(*row) for row in cursor.fetchall()}
            favorite_ids, favorite_names, duplicate_ids = [], [], []
            for row in favorites_to_migrate:
                fav_id, name, expression, layer_name = row[0], row[1], row[2], row[3]
                key = _dedupe_key(name, expression, layer_name, *row[4:6]) if extra else _dedupe_key(
                    name, expression, layer_name)
                if key in present:
                    duplicate_ids.append(fav_id)
                    continue
                present.add(key)
                favorite_ids.append(fav_id)
                favorite_names.append(name)

            if favorite_ids:
                placeholders = ','.join('?' * len(favorite_ids))
                cursor.execute(f"""
                    UPDATE fm_favorites
                    SET project_uuid = ?, updated_at = ?
                    WHERE id IN ({placeholders})
                """, [target_project_uuid, datetime.now().isoformat()] + favorite_ids)  # nosec B608 - placeholders are '?' only
            if duplicate_ids:
                placeholders = ','.join('?' * len(duplicate_ids))
                cursor.execute(
                    f"DELETE FROM fm_favorites WHERE id IN ({placeholders})",  # nosec B608 - placeholders only
                    duplicate_ids
                )
                logger.info(f"Dropped {len(duplicate_ids)} orphan favorite(s) identical to an existing one")

            conn.commit()
            conn.close()

            logger.info(f"✓ Migrated {len(favorite_names)} orphan favorites to project {target_project_uuid[:8]}...")
            for name in favorite_names:
                logger.info(f"  → Migrated: {name}")

            return len(favorite_names), favorite_names

        except Exception as e:
            logger.error(f"Error migrating orphan favorites: {e}")
            return 0, []

    def auto_migrate_on_project_load(self, project_uuid: str) -> Tuple[int, List[str]]:
        """
        Automatically migrate orphan favorites when a project is loaded.

        This is the main entry point called during project initialization.

        Args:
            project_uuid: UUID of the current project

        Returns:
            Tuple of (migrated_count, migrated_names)
        """
        if not self._favorites_table_exists():
            return 0, []  # new profile: the favorites table is created later, nothing to migrate
        # 2026-09-14: the unstable project identity of earlier versions left
        # exact copies of a favorite inside one project (five "YONNE" in a
        # real profile); drop them once, keeping the most used / oldest copy.
        self.dedupe_project_favorites(project_uuid)
        orphan_count = self.count_orphan_favorites()
        if orphan_count == 0:
            return 0, []
        logger.info(f"🔄 Found {orphan_count} orphan favorite(s) - auto-migrating to current project")
        return self.migrate_orphan_favorites(project_uuid)

    def _favorites_table_exists(self) -> bool:
        """False on a new profile: FavoritesService creates fm_favorites after this service first runs."""
        import os
        if not self._db_path or not os.path.isfile(self._db_path):  # connect() would create an empty file
            return False
        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            try:
                row = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fm_favorites'").fetchone()
            finally:
                conn.close()
            return row is not None
        except Exception as e:
            logger.debug(f"Favorites table not checked: {e}")
            return False

    def dedupe_project_favorites(self, project_uuid: str) -> int:
        """Delete the exact copies (same name, expression, layer, buffer and remote layers) of a favorite
        within ``project_uuid``, keeping the most used, then the oldest one.

        Returns:
            Number of deleted copies
        """
        if not self._db_path or not project_uuid or not self._favorites_table_exists():
            return 0
        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()
            columns = _favorite_columns(cursor)
            extra = ", spatial_config, remote_layers" if "spatial_config" in columns and "remote_layers" in columns \
                else ""
            cursor.execute(
                "SELECT id, name, expression, layer_name" + extra +  # nosec B608 - fixed columns; UUID bound
                """ FROM fm_favorites
                   WHERE project_uuid = ?
                   ORDER BY use_count DESC, created_at ASC, id ASC""",
                (project_uuid,)
            )  # nosec B608 - fixed columns only
            seen, duplicates = set(), []
            for row in cursor.fetchall():
                key = _dedupe_key(row[1], row[2], row[3], *row[4:6]) if extra else _dedupe_key(
                    row[1], row[2], row[3])
                if key in seen:
                    duplicates.append(row[0])
                else:
                    seen.add(key)
            if duplicates:
                placeholders = ','.join('?' * len(duplicates))
                cursor.execute(
                    f"DELETE FROM fm_favorites WHERE id IN ({placeholders})",  # nosec B608 - placeholders only
                    duplicates
                )
                conn.commit()
                logger.info(f"Dropped {len(duplicates)} duplicate favorite(s) of project {project_uuid[:8]}...")
            conn.close()
            return len(duplicates)
        except Exception as e:
            logger.error(f"Error deduplicating favorites: {e}")
            return 0

    # ─────────────────────────────────────────────────────────────────
    # Global Favorites
    # ─────────────────────────────────────────────────────────────────

    def get_global_favorites_count(self) -> int:
        """Get count of global favorites."""
        if not self._db_path:
            return 0

        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()

            cursor.execute(
                "SELECT COUNT(*) FROM fm_favorites WHERE project_uuid = ?",
                (GLOBAL_PROJECT_UUID,)
            )

            count = cursor.fetchone()[0]
            conn.close()
            return count

        except Exception as e:
            logger.error(f"Error counting global favorites: {e}")
            return 0

    # ─────────────────────────────────────────────────────────────────
    # Cleanup
    # ─────────────────────────────────────────────────────────────────

    def cleanup_orphan_projects(self, keep_with_favorites: bool = True,
                                current_project_uuid: Optional[str] = None) -> Tuple[int, List[str]]:
        """
        Clean up orphan project entries.

        Args:
            keep_with_favorites: If True, don't delete projects that have favorites
            current_project_uuid: The project FilterMate is bound to: a project with no file yet is not an orphan
                (2026-11-24: its row went, and its settings were written under an id no row had)

        Returns:
            Tuple of (deleted_count, deleted_project_uuids)
        """
        if not self._db_path:
            return 0, []

        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()

            # Find orphan projects (empty name/path)
            if keep_with_favorites:
                cursor.execute("""
                    SELECT p.project_id FROM fm_projects p
                    LEFT JOIN fm_favorites f ON p.project_id = f.project_uuid
                    WHERE (p.project_name = '' OR p.project_name IS NULL)
                      AND (p.project_path = '' OR p.project_path IS NULL)
                      AND f.id IS NULL
                      AND p.project_id != ? AND p.project_id != ?
                """, (GLOBAL_PROJECT_UUID, str(current_project_uuid or '')))
            else:
                cursor.execute("""
                    SELECT project_id FROM fm_projects
                    WHERE (project_name = '' OR project_name IS NULL)
                      AND (project_path = '' OR project_path IS NULL)
                      AND project_id != ? AND project_id != ?
                """, (GLOBAL_PROJECT_UUID, str(current_project_uuid or '')))

            orphan_ids = [row[0] for row in cursor.fetchall()]

            if not orphan_ids:
                conn.close()
                return 0, []

            # Delete orphan projects
            placeholders = ','.join('?' * len(orphan_ids))
            cursor.execute(f"DELETE FROM fm_projects WHERE project_id IN ({placeholders})", orphan_ids)  # nosec B608

            conn.commit()
            conn.close()

            logger.info(f"✓ Cleaned up {len(orphan_ids)} orphan project(s)")
            return len(orphan_ids), orphan_ids

        except Exception as e:
            logger.error(f"Error cleaning up orphan projects: {e}")
            return 0, []

    # ─────────────────────────────────────────────────────────────────
    # Statistics
    # ─────────────────────────────────────────────────────────────────

    def get_database_statistics(self) -> Dict[str, Any]:
        """
        Get database statistics.

        Returns:
            Dict with database statistics
        """
        if not self._db_path:
            return {'error': 'No database configured'}

        try:
            import sqlite3
            conn = sqlite3.connect(self._db_path)
            cursor = conn.cursor()

            # Total projects
            cursor.execute("SELECT COUNT(*) FROM fm_projects")
            total_projects = cursor.fetchone()[0]

            # Total favorites
            cursor.execute("SELECT COUNT(*) FROM fm_favorites")
            total_favorites = cursor.fetchone()[0]

            # Orphan projects (no name/path)
            cursor.execute("""
                SELECT COUNT(*) FROM fm_projects
                WHERE (project_name = '' OR project_name IS NULL)
                  AND (project_path = '' OR project_path IS NULL)
            """)
            orphan_projects = cursor.fetchone()[0]

            # Orphan favorites
            orphan_favorites = self.count_orphan_favorites()

            # Global favorites
            global_favorites = self.get_global_favorites_count()

            # Favorites per project (top 5)
            cursor.execute("""
                SELECT p.project_name, COUNT(f.id) as fav_count
                FROM fm_projects p
                LEFT JOIN fm_favorites f ON p.project_id = f.project_uuid
                WHERE p.project_name != '' AND p.project_name IS NOT NULL
                GROUP BY p.project_id
                ORDER BY fav_count DESC
                LIMIT 5
            """)
            top_projects = [{'name': row[0], 'favorites': row[1]} for row in cursor.fetchall()]

            conn.close()

            return {
                'total_projects': total_projects,
                'total_favorites': total_favorites,
                'orphan_projects': orphan_projects,
                'orphan_favorites': orphan_favorites,
                'global_favorites': global_favorites,
                'top_projects': top_projects,
                'database_path': self._db_path,
                'database_size_kb': os.path.getsize(self._db_path) / 1024 if os.path.exists(self._db_path) else 0
            }

        except Exception as e:
            logger.error(f"Error getting database statistics: {e}")
            return {'error': str(e)}
