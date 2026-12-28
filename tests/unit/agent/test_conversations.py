"""Archive persistence and project identities without Qt or QGIS."""
import sqlite3
import time

import pytest

from core.agent.conversations import ConversationStore
from core.agent.transcript import entry

pytestmark = pytest.mark.unit


def test_restart_preserves_multiple_conversations_and_the_empty_active_one(tmp_path):
    path = tmp_path / 'profile' / 'conversations.sqlite3'
    store = ConversationStore(path)
    project = store.project('original-path')
    first = store.start(project, '/original.qgz')
    store.save(first, project, [entry('user', 'Bonjour'), entry('text', 'Réponse')], session='context')
    second = store.start(project)
    assert first != second
    reopened = ConversationStore(path)
    assert reopened.project('original-path') == project
    assert reopened.head(project)['id'] == second
    assert reopened.head(project)['transcript'] == []
    assert reopened.get(first)['session'] == 'context'
    assert [row['title'] for row in reopened.list()] == ['Bonjour']


def test_save_as_follows_a_stable_identity_and_does_not_merge_unsaved_projects(tmp_path):
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    first, other = store.project(), store.project()
    assert first != other
    conversation = store.start(first)
    store.save(conversation, first, [entry('user', 'Unsaved')])
    store.alias('saved-path', first)
    assert store.project('saved-path') == first
    assert store.head(other) is None
    with pytest.raises(ValueError):
        store.save(conversation, other, [entry('user', 'Wrong project')])
    assert store.get(conversation)['transcript'][0]['text'] == 'Unsaved'


def test_saving_transcript_keeps_the_model_session_and_permissions_are_not_stored(tmp_path):
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    project = store.project('p')
    conversation = store.start(project)
    store.save(conversation, project, [entry('user', 'Question')], session='old context')
    store.save(conversation, project, [entry('user', 'Question'), entry('text', 'Answer')])
    assert store.get(conversation)['session'] == 'old context'
    assert set(store.get(conversation)) == {
        'id', 'project', 'path', 'title', 'created', 'updated', 'transcript', 'session'}
    store.save(conversation, project, [entry('user', 'Question')], session='')
    assert store.get(conversation)['session'] == ''


def test_empty_restarts_do_not_evict_real_history_and_retention_keeps_the_active_head(tmp_path, monkeypatch):
    from core.agent import conversations
    monkeypatch.setattr(conversations, 'MAX_CONVERSATIONS', 3)
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    project = store.project('p')
    first = store.start(project)
    store.save(first, project, [entry('user', 'First')])
    empty = store.start(project)
    for _ in range(10):
        assert store.start(project) == empty
    assert store.get(first) is not None
    for number in range(3):
        item = store.start(project)
        store.save(item, project, [entry('user', str(number))])
    assert len(store.list()) == 3
    assert store.get(first) is None
    assert store.head(project)['id'] == item


def test_failed_update_is_atomic(tmp_path):
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    project = store.project('p')
    identifier = store.start(project)
    store.save(identifier, project, [entry('user', 'Kept')], session='kept')
    with pytest.raises(ValueError):
        store.save(identifier, project, [entry('user', 'Broken')], session='x' * 1_000_001)
    assert store.head(project)['transcript'][0]['text'] == 'Kept'
    assert store.get(identifier)['session'] == 'kept'


def _filled(tmp_path, count=12):
    """An archive of ``count`` conversations of two projects, each with words of its own, saved more than once."""
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    kept = []
    for number in range(count):
        project = store.project(f'p{number % 2}')
        item = store.start(project, f'/p/{number % 2}.qgz')
        said = [entry('user', f'secret-{number}-asked'), entry('text', f'secret-{number}-answered ' + 'x' * 3900)]
        for session in (f'secret-{number}-first ' + 'y' * 90_000, f'secret-{number}-read ' + 'z' * 40_000):
            store.save(item, project, said, session=session)
        kept.append(item)
    return store, kept


def test_a_conversation_deleted_leaves_the_file_and_the_others_stay(tmp_path):
    store, kept = _filled(tmp_path)
    head = store.head(store.project('p1'))['id']
    assert b'secret-4-' in store.path.read_bytes()
    assert store.delete(kept[4]) == []  # not the current one of its project: the settings of QGIS hold another
    assert store.get(kept[4]) is None and len(store.list()) == 11
    held = store.path.read_bytes()
    assert b'secret-4-' not in held and b'secret-5-asked' in held
    assert store.head(store.project('p1'))['id'] == head
    assert store.delete(kept[4]) == []


def test_the_conversation_a_project_was_on_can_be_deleted(tmp_path):
    store, kept = _filled(tmp_path)
    project = store.project('p1')
    assert store.head(project)['id'] == kept[11]
    assert store.delete(kept[11]) == ['p1']  # what the settings of QGIS hold under this alias is the caller's
    assert store.head(project) is None and store.project('p1') == project
    assert store.start(project) not in kept


def test_every_conversation_deleted_leaves_none_of_its_words(tmp_path):
    store, kept = _filled(tmp_path)
    size = store.path.stat().st_size
    store.delete_all()
    assert store.list() == [] and store.head(store.project('p0')) is None
    assert b'secret-' not in store.path.read_bytes() and store.path.stat().st_size < size / 10
    assert store.has_alias('p0')  # else the slots of before 5.2 would be imported again


def _said(store, identifier):
    kept = store.get(identifier)
    return kept and [item['text'] for item in kept['transcript']]


def test_a_conversation_deleted_is_not_written_again(tmp_path):
    """By another QGIS of the same profile, which still has it open (review of 28/12/2026)."""
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    assert store.save('one', 'p', [entry('user', 'secret')], alias='A') == 'p'
    assert store.save('two', 'p', [entry('user', 'secret too')], alias='A') == 'p'
    store.delete('one')
    other = ConversationStore(store.path)
    assert other.deleted('one') and not other.deleted('two')
    assert other.save('one', 'p', [entry('user', 'secret'), entry('user', 'next')], alias='A') == ''
    store.delete_all()
    assert other.save('two', 'p', [entry('user', 'secret too')], alias='A') == '' and other.list() == []
    assert b'secret' not in store.path.read_bytes()


def test_a_file_is_written_again_at_the_next_opening_when_it_could_not_be_after_a_deletion(tmp_path, monkeypatch):
    """No room for the copy VACUUM makes: the words deleted were left in the free pages of the file, for good."""
    store, kept = _filled(tmp_path)
    real = ConversationStore._db

    def full(self):
        monkeypatch.setattr(ConversationStore, '_db', real)
        raise sqlite3.OperationalError('database or disk is full')
    rewrite = ConversationStore._rewrite

    def without_room(self):
        monkeypatch.setattr(ConversationStore, '_db', full)
        rewrite(self)
    monkeypatch.setattr(ConversationStore, '_rewrite', without_room)
    store.delete(kept[4])
    assert store.get(kept[4]) is None and not store.rewritten
    monkeypatch.setattr(ConversationStore, '_rewrite', rewrite)
    size = store.path.stat().st_size
    again = ConversationStore(store.path)
    assert again.rewritten and store.path.stat().st_size < size and b'secret-4-' not in store.path.read_bytes()
    monkeypatch.setattr(ConversationStore, '_rewrite', lambda self: pytest.fail('written again for nothing'))
    ConversationStore(store.path)


def test_a_file_gives_its_identity_to_what_is_saved_in_it(tmp_path):
    """The first save takes that of the unsaved project; over a file that has its own, that one stays."""
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    store.save('a', 'unsaved', [entry('user', 'Of a')])
    assert store.save('a', 'unsaved', [entry('user', 'Of a')], alias='A') == 'unsaved' == store.project('A')
    store.save('b', 'another', [entry('user', 'Of b')])
    store.save('b2', 'another', [entry('user', 'Of b too')])
    assert store.save('b2', 'another', [entry('user', 'Of b too')], alias='A') == 'unsaved'
    assert store.project('A') == 'unsaved' and store.head('unsaved')['id'] == 'b2'
    assert {item['project'] for item in store.list()} == {'unsaved'}  # all of them are opened from the file
    store.save('c', 'third', [entry('user', 'Of c')])
    store.adopt('A', 'third')  # saved with an empty thread: the current one of the file stays
    assert store.head('unsaved')['id'] == 'b2' and store.get('c')['project'] == 'unsaved'
    store.save('d', 'fourth', [entry('user', 'Of d')], alias='D')
    assert store.save('d', 'fourth', [entry('user', 'Of d')], alias='A') == 'fourth'  # that of another file never moves


def test_save_as_gives_each_file_its_identity_even_those_5_1_4_put_together(tmp_path):
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    store.save('a', 'p', [entry('user', 'Before')], alias='A')
    store.alias('B', 'p')  # what 5.1.4 did
    assert store.save('b', 'new', [entry('user', 'Before')], alias='B', copy_of='a') == 'new' == store.project('B')
    assert store.project('A') == 'p' and store.head('p')['id'] == 'a' and store.head('new')['id'] == 'b'
    store.save('c', 'q', [entry('user', 'Of c')], alias='C')
    assert store.save('c2', 'new', [entry('user', 'Before')], alias='C', copy_of='a') == 'q'  # C has its own


def test_a_copy_nothing_was_said_in_takes_the_place_of_no_conversation(tmp_path, monkeypatch):
    from core.agent import conversations
    monkeypatch.setattr(conversations, 'MAX_CONVERSATIONS', 3)
    monkeypatch.setattr(conversations, 'MAX_COPIES', 2)
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    store.save('other', 'o', [entry('user', 'Precious')], alias='O', path='/p/o.qgz')
    store.save('v1', 'p1', [entry('user', 'v')], alias='V1', path='/p/v1.qgz')
    for number in range(2, 9):
        store.save(f'v{number}', f'p{number}', [entry('user', 'v')], alias=f'V{number}', copy_of=f'v{number - 1}',
                   path=f'/p/v{number}.qgz')
    assert {item['id'] for item in store.list()} == {'other', 'v1', 'v7', 'v8'}
    assert store.copies('v1') == ['/p/v8.qgz', '/p/v7.qgz'] and set(store.copies('v8')) == {'/p/v1.qgz', '/p/v7.qgz'}
    assert store.copies('other') == []
    store.save('v7', 'p7', [entry('user', 'v'), entry('user', 'said in it')], alias='V7')
    store.save('v8', 'p8', [entry('user', 'v'), entry('user', 'said in it')], alias='V8')
    assert {item['id'] for item in store.list()} == {'v1', 'v7', 'v8'}  # they count now: the three latest


def test_what_was_kept_elsewhere_does_not_replace_what_was_saved_since(tmp_path):
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    before = time.time() - 60
    store.save('a', 'p', [entry('user', 'One'), entry('user', 'Two')], alias='A')
    assert store.save('a', 'p', [entry('user', 'One')], alias='A', at=before) == 'p'
    assert _said(store, 'a') == ['One', 'Two']
    store.save('b', 'p', [entry('user', 'Said then')], alias='A', at=before)
    assert store.get('b')['updated'] == before  # in its place in the History


def test_the_password_of_a_project_in_a_database_is_not_kept(tmp_path):
    address = 'postgresql://gis:hunter2@db:5432?dbname=x&schema=y&project=z'
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    store.save('a', 'p', [entry('user', 'Of the database')], path=address)
    store.save('b', 'q', [entry('user', 'Of a file')], path='/home/jean@corp/a.qgz')
    shown = 'postgresql://db:5432?dbname=x&schema=y&project=z'
    assert store.get('a')['path'] == shown and store.get('b')['path'] == '/home/jean@corp/a.qgz'
    with sqlite3.connect(str(store.path)) as db:
        db.execute('UPDATE conversations SET path=? WHERE id=?', (address, 'a'))  # by a version before
    db.close()
    assert ConversationStore(store.path).get('a')['path'] == shown and b'hunter2' not in store.path.read_bytes()


def test_half_an_emoji_does_not_keep_a_conversation_out_of_the_archive(tmp_path):
    """A model can stream a lone surrogate: SQLite refused the text, and the conversation was never kept."""
    store = ConversationStore(tmp_path / 'archive.sqlite3')
    store.save('a', 'p', [entry('user', 'cut \ud83d')], session='told \ud83d')
    assert _said(store, 'a') == ['cut ?'] and store.get('a')['session'] == 'told ?'
