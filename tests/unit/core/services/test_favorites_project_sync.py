# -*- coding: utf-8 -*-
"""The favorites of a saved project travel with its .qgz: FavoritesService.sync_with_project and the copy written at
each change (2026-11-24).

Two computers are two SQLite files; the project is a stand-in that keeps its entries as QgsProject does. Measured in
QGIS 3.44 before: a favorite added on computer A reached computer B one session late, and never when B had favorites
of its own (tests/qgis_headless/check_favorites_travel.py).
"""
import contextlib
import json
import sqlite3

import pytest

from core.domain import project_favorites
from core.domain.favorites_manager import FavoritesManager, FilterFavorite
from core.services import favorites_service as service_module
from core.services.favorites_service import FavoritesService
from tests.unit.adapters.test_purge_stale_projects import _DDL, _load_database_manager

pytestmark = pytest.mark.unit

PROJECT_UUID = "11111111-2222-3333-4444-555555555555"


class Project:
    """The entries of a QgsProject, and whether writing one made it dirty."""

    def __init__(self, entries=None, file=""):
        self.entries = dict(entries or {})
        self.writes = 0
        self.file, self.dirty = file, False

    def fileName(self):  # noqa: N802 - the QGIS name
        return self.file

    def isDirty(self):  # noqa: N802 - the QGIS name
        return self.dirty

    def setDirty(self, dirty=True):  # noqa: N802 - the QGIS name
        self.dirty = dirty

    def readEntry(self, scope, key, default=""):  # noqa: N802 - the QGIS name
        found = (scope, key) in self.entries
        return self.entries.get((scope, key), default), found

    def writeEntry(self, scope, key, value):  # noqa: N802 - the QGIS name
        self.entries[(scope, key)] = value
        self.writes += 1
        self.dirty = True
        return True

    def favorites(self):
        text, _ = self.readEntry(project_favorites.SCOPE, project_favorites.KEY)
        return sorted(row["name"] for row in json.loads(text)["favorites"]) if text else None


def computer(tmp_path, name, project, project_uuid=PROJECT_UUID):
    """FilterMate on a computer of its own, the project opened."""
    service = FavoritesService(FavoritesManager())
    service._project = staticmethod(lambda _project: project)
    service.set_database(str(tmp_path / f"{name}.sqlite"), project_uuid)
    return service


def add(service, name):
    favorite_id = service.add_favorite(name, f'"rank" < {len(name)}', layer_name="parcelles")
    service._mirror_to_project()  # favorites_changed calls it in QGIS (the signal is a stand-in here)
    return favorite_id


def names(service):
    return sorted(favorite.name for favorite in service.get_all_favorites())


def test_a_favorite_added_on_one_computer_is_on_the_other_at_the_next_opening(tmp_path):
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    assert project.favorites() == ["fav_A1"]  # in the project before Ctrl+S, not at the next opening
    b = computer(tmp_path, "b", project)
    assert names(b) == ["fav_A1"]


def test_a_computer_with_favorites_of_its_own_gets_those_of_the_project(tmp_path):
    """Before, the backup was read only when the computer had no favorite of the project."""
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    b = computer(tmp_path, "b", project)
    add(b, "fav_B1")
    a = computer(tmp_path, "a", project)
    assert names(a) == ["fav_A1", "fav_B1"]


def test_a_favorite_removed_on_one_computer_is_removed_on_the_other(tmp_path):
    """Option 1 of 2026-11-24: the project is the truth, no copy comes back."""
    project = Project()
    a = computer(tmp_path, "a", project)
    first = add(a, "fav_A1")
    add(a, "fav_A2")
    a._on_project_saved()  # Ctrl+S: QgsProject.projectSaved
    b = computer(tmp_path, "b", project)
    b.remove_favorite(next(f.id for f in b.get_all_favorites() if f.name == "fav_A1"))
    b._mirror_to_project()
    b._on_project_saved()
    a = computer(tmp_path, "a", project)
    assert names(a) == ["fav_A2"] and first not in [f.id for f in a.get_all_favorites()]


def test_every_favorite_removed_is_said_to_the_other_computers(tmp_path):
    project = Project()
    a = computer(tmp_path, "a", project)
    favorite_id = add(a, "fav_A1")
    a._on_project_saved()
    b = computer(tmp_path, "b", project)
    a.remove_favorite(favorite_id)
    a._mirror_to_project()
    a._on_project_saved()
    assert project.favorites() == []
    b = computer(tmp_path, "b", project)
    assert names(b) == []


def test_the_same_favorite_keeps_its_id_from_computer_to_computer(tmp_path):
    project = Project()
    a = computer(tmp_path, "a", project)
    favorite_id = add(a, "fav_A1")
    b = computer(tmp_path, "b", project)
    assert [f.id for f in b.get_all_favorites()] == [favorite_id]


def test_opening_an_unchanged_project_leaves_it_clean(tmp_path):
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    writes = project.writes
    computer(tmp_path, "b", project)
    computer(tmp_path, "a", project)
    assert project.writes == writes


def test_applying_a_favorite_does_not_change_the_project(tmp_path):
    """The usage belongs to each computer: counting a use must not make the project dirty."""
    project = Project()
    a = computer(tmp_path, "a", project)
    favorite_id = add(a, "fav_A1")
    writes = project.writes
    a.mark_favorite_used(favorite_id)
    a._mirror_to_project()
    assert project.writes == writes


def test_a_project_that_never_had_favorites_keeps_no_entry(tmp_path):
    project = Project()
    computer(tmp_path, "a", project)
    assert project.entries == {}


def test_the_backup_of_before_is_merged_once_without_copies(tmp_path):
    """A project saved by an earlier FilterMate carries a backup one session late: merged with the computer's."""
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    add(a, "fav_A2")
    legacy = {"version": "1.0", "backup_type": "project_file",
              "favorites": [{"id": "old-id", "name": "fav_A1", "expression": "x", "updated_at": "2020-01-01"},
                            {"id": "other-id", "name": "fav_old", "expression": "y"}]}
    project.entries[(project_favorites.SCOPE, project_favorites.KEY)] = json.dumps(legacy)
    a = computer(tmp_path, "a", project)
    assert names(a) == ["fav_A1", "fav_A2", "fav_old"]
    assert json.loads(project.entries[(project_favorites.SCOPE, project_favorites.KEY)])["authoritative"] is True


def test_nothing_is_written_into_a_project_before_it_was_read(tmp_path):
    """The favorites of the project of before must never land in the one being opened."""
    project = Project()
    service = FavoritesService(FavoritesManager())
    service._project = staticmethod(lambda _project: project)
    service._favorites_manager.set_database(str(tmp_path / "a.sqlite"), PROJECT_UUID)
    service.add_favorite("fav", "TRUE")
    service._mirror_to_project()
    assert project.entries == {}


def test_the_menu_actions_still_answer(tmp_path):
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    assert a.save_to_project_file() is True
    assert a.restore_from_project_file() == 1


def test_a_favorite_made_here_and_not_saved_stays_at_the_next_opening(tmp_path):
    """Review of 2026-11-24: QGIS closed without saving, or a project on a share this computer cannot write; the
    favorites made here were removed at the next opening."""
    on_disk = Project()
    a = computer(tmp_path, "a", on_disk)
    add(a, "fav_A1")
    a._on_project_saved()
    saved = dict(on_disk.entries)
    add(a, "made, not saved")
    reopened = Project(saved)  # the file as it was saved
    a = computer(tmp_path, "a", reopened)
    assert names(a) == ["fav_A1", "made, not saved"]


def test_a_favorite_made_elsewhere_before_the_update_is_not_lost(tmp_path):
    """Review of 2026-11-24 (C3): a favorite of computer B that the file never had is not taken for one removed."""
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    a._on_project_saved()
    b = computer(tmp_path, "b", project)
    b._favorites_manager.add_favorite(FilterFavorite(name="fav_B2", expression="TRUE"))  # before the update
    b = computer(tmp_path, "b", project)
    assert names(b) == ["fav_A1", "fav_B2"]


def test_a_copy_of_the_project_leaves_the_favorites_of_the_original(tmp_path):
    """Review of 2026-11-24 (C2): a copy opened on the same computer took the rows of the original."""
    original = Project()
    a = computer(tmp_path, "a", original, project_uuid="original-uuid")
    add(a, "fav_A1")
    copy = Project(original.entries)
    c = computer(tmp_path, "a", copy, project_uuid="copy-uuid")
    assert names(c) == ["fav_A1"]
    original_without_entry = Project()  # its file never saved with the favorites
    a = computer(tmp_path, "a", original_without_entry, project_uuid="original-uuid")
    assert names(a) == ["fav_A1"]


def test_nothing_is_written_into_the_next_project_before_it_was_read(tmp_path):
    """Review of 2026-11-24 (C1): set_database comes later than QGIS reading the next project; a change between the
    two wrote the favorites of the first one into it."""
    first, second = Project(), Project()
    current = {"project": first}
    service = FavoritesService(FavoritesManager())
    service._project = staticmethod(lambda _project: current["project"])
    service.set_database(str(tmp_path / "a.sqlite"), PROJECT_UUID)
    add(service, "fav of the first")
    current["project"] = second
    service._forget_synced_project()  # QgsProject.cleared / readProject
    add(service, "made meanwhile")
    assert second.entries == {}


def rows(tmp_path, name):
    """(project id, favorite name) of every favorite in the SQLite of a computer."""
    conn = sqlite3.connect(str(tmp_path / f"{name}.sqlite"))
    try:
        return sorted(conn.execute("SELECT project_uuid, name FROM fm_favorites").fetchall())
    finally:
        conn.close()


def test_a_project_closed_leaves_no_favorite_of_it(tmp_path):
    """2026-11-24, seen by Simon: a project closed (QgsProject.cleared) kept its favorites listed (★ 3 on an empty
    project), and a favorite added then went to the closed project, then into its .qgz at its next opening."""
    project = Project()
    a = computer(tmp_path, "a", project)
    add(a, "fav_A1")
    a._on_project_cleared()  # QgsProject.cleared
    assert names(a) == [] and not a.is_bound
    # no project could be bound (no callback): refused, nothing written under any id
    assert a.add_favorite("made with no project", "TRUE") is None
    assert a.import_global_to_project("any") is None
    assert rows(tmp_path, "a") == [(PROJECT_UUID, "fav_A1")]
    a = computer(tmp_path, "a", project)  # the project opened again
    assert names(a) == ["fav_A1"]


def test_a_favorite_made_after_closing_goes_to_the_project_on_screen(tmp_path):
    """Project > Close, then a favorite made: the service binds the project on screen first (the app's
    ensure_project_bound), and the favorite is that project's, not the closed one's."""
    closed, on_screen = Project(), Project()
    a = computer(tmp_path, "a", closed)
    add(a, "fav_A1")
    a._on_project_cleared()
    other_uuid = "99999999-2222-3333-4444-555555555555"

    def bind():
        a._project = staticmethod(lambda _project: on_screen)
        a.set_database(str(tmp_path / "a.sqlite"), other_uuid)

    a.set_bind_callback(bind)
    assert add(a, "made after closing") is not None
    assert rows(tmp_path, "a") == sorted([(PROJECT_UUID, "fav_A1"), (other_uuid, "made after closing")])
    assert closed.favorites() == ["fav_A1"] and on_screen.favorites() == ["made after closing"]


def test_an_import_while_nothing_can_be_bound_writes_nothing(tmp_path):
    a = computer(tmp_path, "a", Project())
    a._on_project_cleared()
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps({"favorites": [{"name": "imported", "expression": "TRUE"}]}), encoding="utf-8")
    a.set_bind_callback(lambda: None)  # binds nothing
    result = a.import_favorites(str(bundle))
    assert not result.success and rows(tmp_path, "a") == []


def test_the_manager_refuses_a_favorite_with_no_project():
    """FavoritesManager: no row without a project (before, the NOT NULL constraint refused it, by luck)."""
    from filtermate_core.domain.exceptions import FavoritesNotInitialized
    manager = FavoritesManager()
    manager._initialized = True
    with pytest.raises(FavoritesNotInitialized):
        manager.add_favorite(FilterFavorite(name="x", expression="TRUE"))


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)


def test_the_project_no_longer_calls_an_unloaded_service(monkeypatch):
    """FilterMateApp.cleanup → teardown: the project kept calling the service of an unloaded plugin, whose
    favorites_changed reached the widgets of the panel unloaded at the next project closed."""
    import sys
    import types
    project = types.SimpleNamespace(cleared=_Signal(), readProject=_Signal(), projectSaved=_Signal())
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(instance=lambda: project))
    service = FavoritesService(FavoritesManager())
    service.set_bind_callback(lambda: None)
    assert [len(signal.slots) for signal in (project.cleared, project.readProject, project.projectSaved)] == [1, 1, 1]
    service.teardown()
    assert [len(signal.slots) for signal in (project.cleared, project.readProject, project.projectSaved)] == [0, 0, 0]
    assert service._bind_project is None
    service.teardown()  # twice: nothing to disconnect, no error


def test_a_copy_closed_without_saving_syncs_cleanly_at_the_next_opening(tmp_path):
    """Audit 2026-11-24 #1: a copy opened then closed without saving failed the next sync (UNIQUE constraint
    failed: fm_favorites.id) and never healed: the favorites added later never reached the .qgz, only the log
    said it."""
    original = Project()
    a = computer(tmp_path, "a", original, project_uuid="original-uuid")
    add(a, "fav_A1")
    a._on_project_saved()
    saved = dict(original.entries)
    copy = Project(saved)  # Save As, opened on the same computer
    c = computer(tmp_path, "a", copy, project_uuid="copy-uuid")
    assert names(c) == ["fav_A1"]
    reopened = Project(saved)  # closed without saving: the file still carries the original ids
    c._project = staticmethod(lambda _project: reopened)
    c.set_database(str(tmp_path / "a.sqlite"), "copy-uuid")
    assert names(c) == ["fav_A1"]  # one row, not the stored one plus its derived double
    assert c._synced_project_uuid == "copy-uuid"
    add(c, "fav_C2")
    assert reopened.favorites() == ["fav_A1", "fav_C2"]


def test_an_unsaved_favorite_survives_a_second_binding_before_any_save(tmp_path):
    """Audit 2026-11-24 #2: F5 binds the project again; the sync then remembered the mirrored-but-unsaved ids as
    the file's, so a favorite made here was dropped as 'removed elsewhere' at the next opening."""
    on_disk = Project()
    a = computer(tmp_path, "a", on_disk)
    add(a, "fav_A1")
    a._on_project_saved()
    saved = dict(on_disk.entries)
    add(a, "made, not saved")
    a.set_database(str(tmp_path / "a.sqlite"), PROJECT_UUID)  # F5: the project is bound again
    a._on_project_cleared()  # closed without saving
    reopened = Project(saved)  # the file as it was saved
    a._project = staticmethod(lambda _project: reopened)
    a.set_database(str(tmp_path / "a.sqlite"), PROJECT_UUID)
    assert names(a) == ["fav_A1", "made, not saved"]


def _project_rows(db_path):
    """fm_projects as the application holds them: the unsaved session without a name, the saved project."""
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS fm_projects (project_id TEXT PRIMARY KEY, _created_at TEXT,"
                 " _updated_at TEXT, project_name TEXT, project_path TEXT, project_settings TEXT)")
    conn.execute("INSERT OR REPLACE INTO fm_projects VALUES ('unsaved-uuid', '', '', '', '', '{}')")
    conn.execute("INSERT OR REPLACE INTO fm_projects VALUES ('uuid-p', '', '', 'p.qgz', '/tmp', '{}')")
    conn.commit()
    conn.close()


def test_orphans_relisted_adopted_and_deleted(tmp_path):
    """Audit of 2026-11-24, decided with the user: favorites of a session without a saved project stay in the
    SQLite, listed nowhere. They are relisted (not purged): adopted they travel, deleted they go."""
    unsaved = Project()
    a = computer(tmp_path, "a", unsaved, project_uuid="unsaved-uuid")
    add(a, "made with no project file")
    _project_rows(str(tmp_path / "a.sqlite"))
    on_disk = Project()
    p = computer(tmp_path, "a", on_disk, project_uuid="uuid-p")
    add(p, "fav_P1")
    p._on_project_saved()
    orphans = p.get_orphan_favorites()
    assert [favorite.name for favorite in orphans] == ["made with no project file"]
    assert names(p) == ["fav_P1"]  # the project list holds none of it
    assert p.adopt_orphan_favorite("no-such-id") is None
    assert p.delete_orphan_favorite("no-such-id") is False
    assert p.adopt_orphan_favorite(orphans[0].id) == orphans[0].id
    assert names(p) == ["fav_P1", "made with no project file"]
    assert on_disk.favorites() == ["fav_P1", "made with no project file"]
    assert p.get_orphan_favorites() == []
    add(a, "doomed")
    [doomed] = [favorite for favorite in p.get_orphan_favorites() if favorite.name == "doomed"]
    assert p.delete_orphan_favorite(doomed.id) is True
    assert [favorite.name for favorite in p.get_orphan_favorites()] == []


def test_own_unsaved_project_is_not_an_orphan(tmp_path):
    """The rows of the unsaved project on screen are its favorites, not orphans."""
    unsaved = Project()
    a = computer(tmp_path, "a", unsaved, project_uuid="unsaved-uuid")
    add(a, "mine, not saved yet")
    _project_rows(str(tmp_path / "a.sqlite"))
    assert a.get_orphan_favorites() == []
    assert names(a) == ["mine, not saved yet"]


def test_an_unsaved_edit_of_a_copy_does_not_break_the_next_sync(tmp_path):
    """The stored row and the edited local one derive the same id: the sync keeps the saved version of the file
    instead of failing on UNIQUE constraint failed: fm_favorites.id."""
    original = Project()
    a = computer(tmp_path, "a", original, project_uuid="original-uuid")
    add(a, "fav_A1")
    a._on_project_saved()
    saved = dict(original.entries)
    copy = Project(saved)
    c = computer(tmp_path, "a", copy, project_uuid="copy-uuid")
    [favorite] = c.get_all_favorites()
    c._favorites_manager.update_favorite(favorite.id, expression='"rank" < 99')
    c._mirror_to_project()
    reopened = Project(saved)  # closed without saving the edit
    c._project = staticmethod(lambda _project: reopened)
    c.set_database(str(tmp_path / "a.sqlite"), "copy-uuid")
    assert c._synced_project_uuid == "copy-uuid"
    [kept] = c.get_all_favorites()
    assert (kept.name, kept.expression) == ("fav_A1", '"rank" < 6')


def test_a_read_only_project_is_neither_written_nor_dirtied(monkeypatch, tmp_path):
    """2026-11-24: opening a read-only project marked it modified for favorites, and a change reverted silently."""
    monkeypatch.setattr(service_module, "_file_writable", lambda path: False)
    project = Project()
    project.fileName = lambda: "/projects/shared.qgz"  # noqa: E731 - the QGIS name on the stand-in
    a = computer(tmp_path, "a", project)
    a.sync_with_project()
    assert a.project_read_only
    writes = project.writes
    favorite_id = add(a, "fav_RO1")
    assert names(a) == ["fav_RO1"] and favorite_id  # the session has it
    assert project.writes == writes and project.favorites() is None  # the file does not


def test_a_writable_project_still_takes_the_mirror(monkeypatch, tmp_path):
    monkeypatch.setattr(service_module, "_file_writable", lambda path: True)
    project = Project()
    project.fileName = lambda: "/projects/mine.qgz"  # noqa: E731 - the QGIS name on the stand-in
    a = computer(tmp_path, "a", project)
    a.sync_with_project()
    assert not a.project_read_only
    add(a, "fav_W1")
    assert project.favorites() == ["fav_W1"]


class SavedAs:
    """A computer whose project is saved in a.qgz, then as b.qgz: what QGIS and FilterMateApp do, and what the files
    hold. The rows of the copy are the ones DatabaseManager.follow_saved_file writes."""

    def __init__(self, tmp_path, name="a", files=None):
        self.db, self.name, self.tmp_path = str(tmp_path / f"{name}.sqlite"), name, tmp_path
        with contextlib.closing(sqlite3.connect(self.db)) as conn:
            conn.executescript(_DDL)
        self.files = {} if files is None else files
        self.service = self.project = self.bound = None

    def uuid(self, file):
        return f"{self.name}:{file}"

    def opens(self, file, dirty=False):
        self.project, self.bound = Project(self.files.get(file), file), file
        self.project.dirty = dirty
        self.service = FavoritesService(FavoritesManager())
        self.service._project = staticmethod(lambda _project: self.project)
        self.service.set_saved_elsewhere_callback(lambda: self.project.file != self.bound)
        self.service.set_database(self.db, self.uuid(file))
        return self

    def saves(self, file=None, meanwhile=lambda: None):
        self.project.file, self.project.dirty = file or self.project.file, False
        self.files[self.project.file] = dict(self.project.entries)
        self.service._on_project_saved()
        if self.project.file == self.bound:
            return
        ids = self.service.file_favorite_ids()
        meanwhile()  # a task that runs is waited for
        with contextlib.closing(sqlite3.connect(self.db)) as conn, conn:
            _load_database_manager().copy_project_rows(conn.cursor(), self.uuid(self.bound),
                                                       self.uuid(self.project.file), ids)
        self.bound = self.project.file
        self.service.follow_saved_file(self.db, self.uuid(self.bound), ids)

    def bound_again(self):
        """F5 (force_reload_layers): the project on screen is bound a second time."""
        self.service.set_database(self.db, self.uuid(self.bound))

    def removes(self, name):
        self.service.remove_favorite(next(f.id for f in self.service.get_all_favorites() if f.name == name))
        self.service._mirror_to_project()

    def usage(self):
        return {favorite.name: favorite.use_count for favorite in self.service.get_all_favorites()}


@pytest.fixture
def saved_as(tmp_path, monkeypatch):
    """Two favorites in a.qgz, one used, then a third made, then « Save as » b.qgz."""
    monkeypatch.setattr(service_module, "_file_writable", bool)
    monkeypatch.setattr(FavoritesService, "project_file_read_only", staticmethod(lambda _project: False))
    here = SavedAs(tmp_path).opens("/work/a.qgz")
    here.service.mark_favorite_used(add(here.service, "used"))
    add(here.service, "kept")
    here.saves()
    add(here.service, "made after")
    here.saves("/work/b.qgz")
    return here


def test_a_project_saved_as_another_keeps_its_favorites_and_their_usage(saved_as):
    assert saved_as.usage() == {"kept": 0, "made after": 0, "used": 1}
    assert not saved_as.project.dirty  # just saved, with these favorites in its file


def test_what_is_made_in_the_copy_is_the_copys(saved_as):
    """2026-12-24: the first file stayed bound until the project was opened again, and took them."""
    add(saved_as.service, "of the copy")
    assert saved_as.project.dirty and "of the copy" in saved_as.project.favorites()
    saved_as.saves()
    saved_as.opens("/work/a.qgz")  # « made after » was made in a.qgz, and never saved there
    assert names(saved_as.service) == ["kept", "made after", "used"]
    saved_as.opens("/work/b.qgz")
    assert names(saved_as.service) == ["kept", "made after", "of the copy", "used"] and not saved_as.project.dirty


def test_a_favorite_removed_from_the_copy_stays_in_the_first_file(saved_as):
    saved_as.removes("kept")
    saved_as.saves()
    assert names(saved_as.opens("/work/b.qgz").service) == ["made after", "used"]
    assert names(saved_as.opens("/work/a.qgz").service) == ["kept", "made after", "used"]


def test_the_copy_opened_again_untouched_keeps_the_usage_and_is_not_modified(saved_as):
    """Its file still holds the ids of the first one: the rows of this computer are matched with them."""
    for _opening in range(2):
        saved_as.opens("/work/b.qgz")
        assert saved_as.usage() == {"kept": 0, "made after": 0, "used": 1} and not saved_as.project.dirty


def test_a_project_changed_before_its_favorites_are_read_stays_so(saved_as):
    """A layer repaired at the opening, for example: only what the favorites did is taken back."""
    assert saved_as.opens("/work/b.qgz", dirty=True).project.dirty


@pytest.mark.parametrize("opened_between", (False, True))
@pytest.mark.parametrize("bound_again", (False, True))
def test_a_favorite_removed_from_the_copy_on_another_computer_does_not_come_back(saved_as, tmp_path, opened_between,
                                                                                 bound_again):
    """The file has the ids of the first one, this computer its own: read as made here and never saved, it came back.
    Bound twice, the ids of the file were forgotten."""
    if opened_between:
        saved_as.opens("/work/b.qgz")
    if bound_again:
        saved_as.bound_again()
    there = SavedAs(tmp_path, "there", saved_as.files).opens("/work/b.qgz")
    there.removes("kept")
    there.saves()
    assert names(saved_as.opens("/work/b.qgz").service) == ["made after", "used"]
    assert saved_as.usage() == {"made after": 0, "used": 1}


def test_the_usage_stays_when_another_computer_saves_the_copy(saved_as, tmp_path):
    """The computer that saves a copy writes its own ids into it, and those of this one are other ones."""
    there = SavedAs(tmp_path, "there", saved_as.files)
    there.opens("/work/a.qgz")
    there.opens("/work/b.qgz")  # after a.qgz: under ids of its own
    for _use in range(2):
        there.service.mark_favorite_used(next(f.id for f in there.service.get_all_favorites() if f.name == "kept"))
    add(saved_as.service, "one more")
    saved_as.saves()
    there.opens("/work/b.qgz")
    assert there.usage() == {"kept": 2, "made after": 0, "one more": 0, "used": 0}
    there.saves()
    saved_as.opens("/work/b.qgz")
    assert saved_as.usage() == {"kept": 0, "made after": 0, "one more": 0, "used": 1}


def test_a_favorite_made_while_the_copy_waits_to_be_followed_is_not_in_its_file(saved_as):
    """Closed without a save: said to be in the file, it passed for one removed on another computer."""
    saved_as.saves("/work/c.qgz", meanwhile=lambda: add(saved_as.service, "meanwhile"))
    assert "meanwhile" in names(saved_as.service)
    saved_as.opens("/work/c.qgz")
    assert names(saved_as.service) == ["kept", "made after", "meanwhile", "used"] and saved_as.project.dirty


def test_two_favorites_of_one_id_in_the_file_leave_it_to_save(tmp_path, monkeypatch):
    """One of them is left out: the next save writes the file without it, and says so."""
    monkeypatch.setattr(FavoritesService, "project_file_read_only", staticmethod(lambda _project: False))
    rows = [{"id": "same", "name": name, "expression": "1", "layer_name": "x"} for name in ("one", "two")]
    here = SavedAs(tmp_path)
    here.files["/work/a.qgz"] = {(project_favorites.SCOPE, project_favorites.KEY): project_favorites.project_payload(rows)}
    here.opens("/work/a.qgz")
    assert names(here.service) == ["one"] and here.project.dirty


def test_a_favorite_changed_in_the_copy_on_another_computer_is_changed_here(saved_as, tmp_path):
    there = SavedAs(tmp_path, "there", saved_as.files).opens("/work/b.qgz")
    favorite = next(f for f in there.service.get_all_favorites() if f.name == "used")
    there.service.update_favorite(favorite.id, name="renamed")
    there.service._mirror_to_project()
    there.saves()
    saved_as.opens("/work/b.qgz")
    assert saved_as.usage() == {"kept": 0, "made after": 0, "renamed": 1}


def test_what_was_saved_elsewhere_is_not_what_the_first_file_holds(saved_as):
    """« made after » is not in a.qgz: said to be, its absence there would have removed it here."""
    saved_as.opens("/work/a.qgz")
    held = {f.name: f.id for f in saved_as.service.get_all_favorites()}
    saved_as.saves("/work/c.qgz")
    saved_as.opens("/work/a.qgz")
    assert held["made after"] not in saved_as.service._favorites_manager.known_file_ids()
    assert names(saved_as.service) == ["kept", "made after", "used"]


def test_a_favorite_the_file_of_the_copy_does_not_hold_leaves_it_to_save(tmp_path, monkeypatch):
    """Made in a read-only file (nothing is written into it), then « Save as »: the copy is not as its file says."""
    monkeypatch.setattr(FavoritesService, "project_file_read_only", staticmethod(lambda p: p.file == "/work/a.qgz"))
    here = SavedAs(tmp_path).opens("/work/a.qgz")
    add(here.service, "not in the file")
    assert here.project.favorites() is None
    here.saves("/work/b.qgz")
    assert names(here.service) == here.project.favorites() == ["not in the file"] and here.project.dirty


def test_unloaded_the_app_is_not_asked_any_more(saved_as):
    asked = []
    saved_as.service.set_saved_elsewhere_callback(lambda: asked.append(1))
    saved_as.service.teardown()
    saved_as.service._on_project_saved()
    assert asked == []
