"""Local conversation archive. No project writes, tool replay or permission storage."""
from __future__ import annotations

import logging
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .providers.base import without_credentials
from .transcript import from_json, to_json

logger = logging.getLogger("FilterMate.agent")
MAX_CONVERSATIONS = 200
MAX_COPIES = 50  # those of « Save as » nothing was said in since, beside the others
WAIT_SECONDS = 2  # for another QGIS that writes: an error after that


def shown_path(path):
    """The path of a project as it is kept and shown: the address of one kept in a database without its password. The
    path of a file is left as it is, it may hold an @."""
    return without_credentials(path) if '://' in path else path


def _written(text):
    """As SQLite takes it: a model can stream half an emoji (a lone surrogate), and the conversation was never kept."""
    return text.encode('utf-8', 'replace').decode('utf-8')


class ConversationStore:
    def __init__(self, path):
        self.path = Path(path)
        self.rewritten = True  # False: words deleted may still be in the file (_rewrite)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self._db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS projects (alias TEXT PRIMARY KEY, project TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, path TEXT NOT NULL,
                    title TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    transcript TEXT NOT NULL, session TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS heads (project TEXT PRIMARY KEY, conversation TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS copies (
                    conversation TEXT PRIMARY KEY, origin TEXT NOT NULL, same INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS deleted (conversation TEXT PRIMARY KEY);
                CREATE INDEX IF NOT EXISTS conversation_updated ON conversations(updated);
            ''')
            for row in db.execute("SELECT id, path FROM conversations WHERE path LIKE '%://%@%'").fetchall():
                if shown_path(row['path']) != row['path']:  # kept with its password by a version before
                    db.execute('UPDATE conversations SET path=? WHERE id=?', (shown_path(row['path']), row['id']))
                    db.execute('PRAGMA user_version=1')
            left_to_rewrite = db.execute('PRAGMA user_version').fetchone()[0]
        os.chmod(self.path, 0o600)
        if left_to_rewrite:
            self._rewrite()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(str(self.path), timeout=WAIT_SECONDS)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def project(self, alias=''):
        """A saved path aliases a stable identity; each unsaved project gets its own identity."""
        with self._db() as db:
            row = db.execute('SELECT project FROM projects WHERE alias=?', (alias,)).fetchone() if alias else None
            if row:
                return row['project']
            project = uuid.uuid4().hex
            if alias:
                db.execute('INSERT INTO projects VALUES (?, ?)', (alias, project))
            return project

    def alias(self, alias, project):
        if alias:
            with self._db() as db:
                db.execute('INSERT OR REPLACE INTO projects VALUES (?, ?)', (alias, project))

    def has_alias(self, alias):
        with self._db() as db:
            return db.execute('SELECT 1 FROM projects WHERE alias=?', (alias,)).fetchone() is not None

    def head(self, project):
        with self._db() as db:
            row = db.execute('SELECT conversation FROM heads WHERE project=?', (project,)).fetchone()
        return self.get(row['conversation']) if row else None

    def start(self, project, path=''):
        previous = self.head(project)
        if previous and not previous['transcript'] and not previous['session']:
            return previous['id']  # repeated clicks on an empty thread must not evict real conversations
        identifier = uuid.uuid4().hex
        self.save(identifier, project, [], path=path)
        return identifier

    def save(self, identifier, project, transcript, session=None, path='', alias='', copy_of='', at=None):
        """Atomically checkpoint the thread and active pointer. None preserves the saved model session.

        ``alias``: the file of the project, whose identity goes before ``project`` (``_project_of``). ``copy_of``: the
        conversation of the file left that « Save as » copies into this one. ``at``: when it was said, for one kept
        elsewhere until now; what was saved since is not replaced.

        Returns:
            The identity of the project it is kept in; empty when the user deleted it: it is never written again.
        """
        text = _written(to_json(transcript))
        title = next((entry['text'] for entry in from_json(text) if entry['kind'] == 'user'), '')
        title = ' '.join(title.split())[:160]
        now = at or time.time()
        with self._db() as db:
            if db.execute('SELECT 1 FROM deleted WHERE conversation=?', (identifier,)).fetchone():
                return ''
            old = db.execute('SELECT project, session, title, updated, transcript FROM conversations WHERE id=?',
                             (identifier,)).fetchone()
            if old and not alias and old['project'] != project:
                raise ValueError('a conversation cannot move to another project')
            left = db.execute('SELECT project FROM conversations WHERE id=?', (copy_of,)).fetchone()
            project = self._project_of(db, alias, project, old['project'] if old else '', left['project'] if left else '')
            if old and at and old['updated'] > at:
                return project
            if copy_of and not old:
                db.execute('INSERT OR REPLACE INTO copies VALUES (?, COALESCE((SELECT origin FROM copies WHERE '
                           'conversation=?), ?), 1)', (identifier, copy_of, copy_of))
            elif old and from_json(old['transcript']) != from_json(text):
                db.execute('UPDATE copies SET same=0 WHERE conversation=?', (identifier,))
            kept_session = _written(str(session)) if session is not None else old['session'] if old else ''
            title = old['title'] or title if old else title
            if len(kept_session) > 1_000_000:
                raise ValueError('model session exceeds the archive limit')
            db.execute('''INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET path=excluded.path, title=excluded.title,
                updated=excluded.updated, transcript=excluded.transcript, session=excluded.session''',
                       (identifier, project, shown_path(path), title, now, now, text, kept_session))
            db.execute('INSERT OR REPLACE INTO heads VALUES (?, ?)', (project, identifier))
            # Keep the most recent conversations, including the newly opened empty one. A copy nothing was said in since
            # takes the place of none: a project saved as v1, v2, v3… would push those of the others out.
            for copied, kept in ((0, MAX_CONVERSATIONS), (1, MAX_COPIES)):
                db.execute("DELETE FROM conversations WHERE title<>'' AND id IN (SELECT id FROM conversations WHERE "
                           "title<>'' AND (id IN (SELECT conversation FROM copies WHERE same))=? "
                           "ORDER BY updated DESC LIMIT -1 OFFSET ?)", (copied, kept))
            db.execute('DELETE FROM copies WHERE conversation NOT IN (SELECT id FROM conversations)')
            db.execute('DELETE FROM heads WHERE conversation NOT IN (SELECT id FROM conversations)')
            db.execute("DELETE FROM conversations WHERE title='' AND id NOT IN (SELECT conversation FROM heads)")
        return project

    @staticmethod
    def _project_of(db, alias, project, held, left=''):
        """The identity of the file ``alias`` for a conversation kept in ``held`` until now, or in none.

        A file not known yet takes ``held``, that of the project saved for the first time, else ``project``. One that has
        its own keeps it: what was said before the first save, in a project without a file, goes there. ``left``: that of
        the file « Save as » leaves, which 5.1.4 gave to both files: the new one gets ``project`` instead."""
        if not alias:
            return project
        row = db.execute('SELECT project FROM projects WHERE alias=?', (alias,)).fetchone()
        known = row['project'] if row else ''
        own = project if known == left and not held else known or held or project
        if own != known:
            db.execute('INSERT OR REPLACE INTO projects VALUES (?, ?)', (alias, own))
        if held and held != own:
            if db.execute('SELECT 1 FROM projects WHERE project=?', (held,)).fetchone():
                return held  # it belongs to another file, which keeps it
            db.execute('UPDATE conversations SET project=? WHERE project=?', (own, held))
            db.execute('DELETE FROM heads WHERE project=?', (held,))
        return own

    def adopt(self, alias, project):
        """The file ``alias``, saved for the first time, takes what was said in ``project``, which had none."""
        with self._db() as db:
            self._project_of(db, alias, project, project)

    def deleted(self, identifier):
        """Whether the user deleted it, from this QGIS or another."""
        with self._db() as db:
            return db.execute('SELECT 1 FROM deleted WHERE conversation=?', (identifier,)).fetchone() is not None

    def copies(self, identifier):
        """The paths of the projects that hold a copy of it (« Save as »), or that it is a copy of."""
        with self._db() as db:
            return [row['path'] for row in db.execute(
                'SELECT path FROM conversations LEFT JOIN copies ON conversation=id WHERE id<>? AND COALESCE(origin, id)='
                'COALESCE((SELECT origin FROM copies WHERE conversation=?), ?) ORDER BY updated DESC',
                (identifier, identifier, identifier))]

    def delete(self, identifier):
        """Delete a conversation for good. Returns the aliases of the project whose current one it was: the settings of
        QGIS keep copies under them (``conversation_store.delete``)."""
        with self._db() as db:
            db.execute('PRAGMA secure_delete=ON')
            aliases = [row['alias'] for row in db.execute(
                'SELECT alias FROM projects WHERE project IN (SELECT project FROM heads WHERE conversation=?)',
                (identifier,))]
            db.execute('INSERT OR IGNORE INTO deleted VALUES (?)', (identifier,))
            db.execute('DELETE FROM conversations WHERE id=?', (identifier,))
            db.execute('DELETE FROM copies WHERE conversation=?', (identifier,))
            db.execute('DELETE FROM heads WHERE conversation=?', (identifier,))
            db.execute('PRAGMA user_version=1')
        self._rewrite()
        return aliases

    def delete_all(self):
        """Delete every conversation for good. The aliases stay: they say what was imported (``has_alias``)."""
        with self._db() as db:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('INSERT OR IGNORE INTO deleted SELECT id FROM conversations')
            db.execute('DELETE FROM conversations')
            db.execute('DELETE FROM copies')
            db.execute('DELETE FROM heads')
            db.execute('PRAGMA user_version=1')
        self._rewrite()

    def _rewrite(self):
        """Write the file again without its free pages. A row deleted leaves its words in them, and so did every save of
        a conversation before; ``secure_delete`` clears the pages it frees, not all that was moved. About a second for
        200 conversations as long as they can be (60 MB). Until it is done, ``user_version`` is 1: tried again with the
        next one deleted, and when the archive is opened."""
        try:
            with self._db() as db:
                db.execute('VACUUM')
                db.execute('PRAGMA user_version=0')
            self.rewritten = True
        except sqlite3.Error:  # another QGIS reads it, or no room for the copy
            self.rewritten = False
            logger.warning('Agent: the archive of the conversations could not be written again', exc_info=True)

    def get(self, identifier):
        with self._db() as db:
            row = db.execute('SELECT * FROM conversations WHERE id=?', (identifier,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result['transcript'] = from_json(result['transcript'])
        return result

    def list(self):
        with self._db() as db:
            rows = db.execute('SELECT id, project, path, title, created, updated FROM conversations '
                              "WHERE title<>'' ORDER BY updated DESC").fetchall()
        return [dict(row) for row in rows]
