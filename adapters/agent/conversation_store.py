"""QGIS profile location for the local, bounded conversation archive, and what the settings of QGIS hold beside it: the
conversations it could not take yet, and which one the copies of each project (``transcript_store``, ``session_store``)
are of."""
import hashlib
import json
import time
from pathlib import Path

from ...core.agent.conversations import MAX_CONVERSATIONS, ConversationStore, shown_path
from ...core.agent.transcript import from_json, to_json

_ASIDE = 'filter_mate/agent/aside/'
_COPIED = 'filter_mate/agent/copied'


def open_store():
    """The archive of this profile. Raises OSError or sqlite3.Error when it does not answer."""
    from qgis.core import QgsApplication
    directory = QgsApplication.qgisSettingsDirPath()
    if not isinstance(directory, str) or not directory:
        raise OSError('no profile folder')
    store = ConversationStore(Path(directory) / 'filter_mate' / 'agent-conversations.sqlite3')
    put_back(store)  # first: what is aside knows its conversation, the copies below may not
    _migrate(store)
    return store


def _read(settings, name, empty):
    try:
        value = json.loads(str(settings.value(name, '') or 'null'))
    except ValueError:
        return empty
    return value if isinstance(value, type(empty)) else empty


def _aside(settings):
    """The names of what is aside. No index beside it, as the other stores have: that of another QGIS would replace it,
    and what this one put aside would never be given back."""
    settings.beginGroup(_ASIDE.rstrip('/'))
    try:
        return settings.childKeys()
    finally:
        settings.endGroup()


def _oldest_first(settings, names):
    entries = [entry for entry in (_read(settings, _ASIDE + name, {}) for name in names) if entry]
    return sorted(entries, key=lambda entry: entry['at'])


def set_aside(entry):
    """Keep in the settings of QGIS what the archive could not take, as ``ConversationStore.save`` gets it:
    ``put_back`` gives it over once the archive answers, in this session of QGIS or another one."""
    from qgis.core import QgsSettings
    settings = QgsSettings()
    identifier = entry['identifier']
    before = _read(settings, _ASIDE + identifier, {})
    kept = dict(entry, transcript=to_json(entry['transcript']), path=shown_path(entry['path']), at=time.time())
    if kept['session'] is None:
        kept['session'] = before.get('session')
    kept['copy_of'] = kept['copy_of'] or before.get('copy_of', '')
    settings.setValue(_ASIDE + identifier, json.dumps(kept, ensure_ascii=False))
    names = _aside(settings)
    if len(names) > MAX_CONVERSATIONS:  # as many as the archive keeps
        settings.remove(_ASIDE + _oldest_first(settings, names)[0]['identifier'])


def put_back(store):
    """What was set aside goes to the archive, the oldest first; raises as the archive does when it does not answer."""
    from qgis.core import QgsSettings
    settings = QgsSettings()
    for entry in _oldest_first(settings, _aside(settings)):
        if not store.save(**dict(entry, transcript=from_json(entry['transcript']))):
            _forget(entry['alias'], entry['identifier'])  # deleted meanwhile, from another QGIS
        settings.remove(_ASIDE + entry['identifier'])


def remember(key, identifier, told):
    """The copies kept for the project ``key`` are of the conversation ``identifier``; ``told``: the model was told
    something in it, which ``session_store`` holds."""
    from qgis.core import QgsSettings
    from .transcript_store import MAX_PROJECTS
    settings = QgsSettings()
    known = _read(settings, _COPIED, {})
    known.pop(key, None)
    if key and identifier:
        known[key] = [identifier, bool(told)]
    settings.setValue(_COPIED, json.dumps(dict(list(known.items())[-MAX_PROJECTS:])))


def copied(key):
    """The conversation the copies kept for the project ``key`` are of. Empty when it is not known, or when a part of it
    is no longer among them: written again from them, that part would be lost in the archive."""
    from qgis.core import QgsSettings
    from . import session_store, transcript_store
    identifier, told = _read(QgsSettings(), _COPIED, {}).get(key) or ('', False)
    return identifier if transcript_store.load(key) and (session_store.load(key) or not told) else ''


def _forget(key, identifier=''):
    """Take the copies of the project ``key`` out of the settings, unless they are of another conversation."""
    from qgis.core import QgsSettings
    from . import session_store, transcript_store
    if key and _read(QgsSettings(), _COPIED, {}).get(key, [identifier])[0] == identifier:
        transcript_store.save(key, [])
        session_store.save(key, '')
        remember(key, '', False)


def delete(store, identifier=''):
    """Delete a conversation for good, or every one without ``identifier``: from the archive, then what the settings of
    QGIS hold of it, which would come back when its project opens."""
    from qgis.core import QgsSettings
    from . import session_store, transcript_store
    settings = QgsSettings()
    if identifier:
        of_it = [key for key, (held, _told) in _read(settings, _COPIED, {}).items() if held == identifier]
        for key in {*store.delete(identifier), *of_it}:
            _forget(key, identifier)
        settings.remove(_ASIDE + identifier)
    else:
        store.delete_all()
        transcript_store.clear()
        session_store.clear()
        for name in (_ASIDE.rstrip('/'), _COPIED):
            settings.remove(name)


def _migrate(store):
    """Import the old per-project slots once; never resurrect an intentionally emptied conversation."""
    from qgis.core import QgsSettings
    from . import request_log_store, session_store, transcript_store
    paths = {}
    for item in request_log_store.load():
        path = item.get('path')
        if path:
            paths[hashlib.blake2b(path.encode('utf-8'), digest_size=10).hexdigest()] = path
    for key in transcript_store._index(QgsSettings()):
        if store.has_alias(key):
            continue
        transcript = transcript_store.load(key)
        if not transcript:
            continue
        project = store.project(key)
        identifier = store.start(project, paths.get(key, ''))
        store.save(identifier, project, transcript, session_store.load(key), paths.get(key, ''))
