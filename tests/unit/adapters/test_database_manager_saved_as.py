# -*- coding: utf-8 -*-
"""
2026-12-24: « Save as » binds the copy, with a row of its own (DatabaseManager.follow_saved_file).

The row of the first file stayed bound until the project was opened again: the lines ticked in EXPORTING were kept
nowhere, the settings of the layers went to the first file, and the copy opened as a project never seen. The row of
the first file is not touched; a row the written-over file had goes; a first save gives its name to the row the
project has. A project stored in a database is one like another, named by its URI.

The connection commits each statement by itself, as the one of the plugin does (sqlite_connect).
"""
import importlib
import json
import os
import random
import sqlite3
import sys
from types import SimpleNamespace
import weakref

import pytest

from tests.unit.adapters.test_database_manager_unsaved_project import DATABASE, Project, Variables
from tests.unit.adapters.test_purge_stale_projects import _DDL, _load_database_manager

pytestmark = pytest.mark.unit

_FAVORITES = """
CREATE TABLE fm_favorites (id TEXT PRIMARY KEY, project_uuid TEXT NOT NULL, name TEXT, use_count INTEGER,
    updated_at TEXT);
CREATE TABLE fm_favorites_project_files (project_uuid TEXT PRIMARY KEY, file_ids TEXT, updated_at TEXT);
"""


class Computer:
    """The database of a computer, and the project open on it."""

    def __init__(self, path, monkeypatch, favorites=_FAVORITES):
        self.module, self.path = _load_database_manager(), path
        monkeypatch.setattr(self.module, "QgsExpressionContextUtils", Variables)
        conn = sqlite3.connect(path)
        conn.executescript(_DDL + favorites)
        conn.close()
        self.config = {"CURRENT_PROJECT": {}}

    def sql(self, query, values=()):
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                return conn.execute(query, values).fetchall()
        finally:
            conn.close()

    def opens(self, path, variables=None):
        manager = self.manager = self.module.DatabaseManager.__new__(self.module.DatabaseManager)
        manager._project, manager._project_uuid, manager._bound_file = Project(path, variables), None, None
        manager._db_file_path = self.path
        manager.get_connection = lambda: sqlite3.connect(self.path, isolation_level=None)
        manager._ensure_db_directory = manager._create_db_file = lambda *_: True
        _ok, self.config = manager.initialize_database(self.config)
        return manager

    def saves_as(self, path, told=True, favorite_ids=(), times=1):
        """What QGIS says of a save under another name (3.28 does not), then what FilterMateApp does."""
        self.manager._project.path = path
        if told:
            self.manager.save_project_variables(self.config)  # fileNameChanged
        return self.manager.follow_saved_file(self.manager.project_file(), self.config, favorite_ids, times)

    def favorite(self, favorite_id, name, used=0):
        self.sql("INSERT INTO fm_favorites VALUES (?, ?, ?, ?, datetime('now', 'localtime'))", (favorite_id, self.manager.project_uuid, name, used))

    def favorites(self, uuid):
        return self.sql("SELECT name, use_count FROM fm_favorites WHERE project_uuid = ? ORDER BY name", (uuid,))

    def sets(self, value, layer="roads"):
        """An option of the project, a setting of a layer and a step of its filters, under what is bound."""
        bound = self.manager.project_uuid
        self.config["CURRENT_PROJECT"] = {"EXPORTING": {"HAS_STYLES_TO_EXPORT": value}}
        self.manager.save_project_variables(self.config)
        self.sql("DELETE FROM fm_project_layers_properties WHERE fk_project = ?", (bound,))
        self.sql("INSERT INTO fm_project_layers_properties VALUES (?, datetime(), ?, ?, 'filtering', 'buffer', ?)",
                 (f"v2-{value}", bound, layer, value))
        self.sql("INSERT INTO fm_subset_history VALUES (?, datetime(), ?, ?, '', 1, ?)", (value, bound, layer, value))

    def held(self, uuid):
        """(the option, the settings of the layers, the steps of the filters) of a project."""
        return (json.loads(self.sql("SELECT project_settings FROM fm_projects WHERE project_id = ?", (uuid,))[0][0])
                .get("EXPORTING", {}).get("HAS_STYLES_TO_EXPORT"),
                [row[0] for row in self.sql("SELECT meta_value FROM fm_project_layers_properties WHERE fk_project = ?",
                                            (uuid,))],
                [row[0] for row in self.sql("SELECT subset_string FROM fm_subset_history WHERE fk_project = ? "
                                            "ORDER BY rowid", (uuid,))])

    def name_of(self, path):
        return importlib.import_module(self.module.__name__.rsplit(".", 1)[0] + ".project_identity").project_file(
            Project(path)).name

    def projects(self):
        return sorted(f"{folder}/{name}" if folder.startswith("/") else name for name, folder in
                      self.sql("SELECT project_name, project_path FROM fm_projects"))

    def all_rows(self):
        return {table: sorted(self.sql(f"SELECT * FROM {table}")) for table in (
            "fm_projects", "fm_project_layers_properties", "fm_favorites", "fm_favorites_project_files")}


@pytest.fixture
def computer(tmp_path, monkeypatch):
    return Computer(str(tmp_path / "fm.sqlite"), monkeypatch)


def test_the_copy_has_a_row_of_its_own_with_what_the_project_held(computer):
    first = computer.opens("/work/a.qgz").project_uuid
    computer.sets("one")
    assert computer.saves_as("/work/b.qgz") == "copied"
    copy = computer.manager.project_uuid
    assert copy != first and computer.held(copy) == computer.held(first) == ("one", ["one"], ["one"])
    assert computer.manager.bound_file.identity == ("b.qgz", "/work")
    assert computer.projects() == ["/work/a.qgz", "/work/b.qgz"]


def test_what_is_set_in_the_copy_is_the_copys(computer):
    first = computer.opens("/work/a.qgz").project_uuid
    computer.sets("one")
    computer.saves_as("/work/b.qgz")
    computer.sets("two")
    copy = computer.manager.project_uuid
    assert computer.held(first) == ("one", ["one"], ["one"])
    assert computer.held(copy) == ("two", ["two"], ["one", "two"])
    assert computer.opens("/work/b.qgz").project_uuid == copy  # opened again
    assert computer.config["CURRENT_PROJECT"]["EXPORTING"] == {"HAS_STYLES_TO_EXPORT": "two"}
    assert computer.opens("/work/a.qgz").project_uuid == first


def test_an_option_not_stored_yet_goes_to_the_copy(computer):
    """The settings of the project as they are now, not as the first file has them."""
    first = computer.opens("/work/a.qgz").project_uuid
    computer.config["CURRENT_PROJECT"] = {"EXPORTING": {"HAS_STYLES_TO_EXPORT": "now"}}
    computer.saves_as("/work/b.qgz")
    assert computer.held(computer.manager.project_uuid)[0] == "now" and computer.held(first)[0] is None


def test_the_head_of_an_id_is_kept(computer):
    """It says how the value is written (ROW_AS_IS); the ids of before have none."""
    computer.opens("/work/a.qgz")
    computer.sets("one")
    computer.sql("INSERT INTO fm_project_layers_properties VALUES ('old', '2020-01-01', ?, 'roads', 'infos', 'k', 'v')",
                 (computer.manager.project_uuid,))
    computer.saves_as("/work/b.qgz")
    rows = dict(computer.sql("SELECT meta_value, id FROM fm_project_layers_properties WHERE fk_project = ?",
                             (computer.manager.project_uuid,)))
    assert rows["one"].startswith("v2-") and not rows["v"].startswith("v2-") and rows["v"] != "old"


def test_the_copy_has_the_favorites_and_their_usage(computer):
    """Written here, not when the favorites are read again: the project may be closed at once."""
    first = computer.opens("/work/a.qgz").project_uuid
    computer.favorite("f1", "used", 3)
    computer.favorite("f2", "never saved in a file")
    computer.saves_as("/work/b.qgz", favorite_ids=["f1"])
    copy = computer.manager.project_uuid
    assert computer.favorites(copy) == computer.favorites(first) == [("never saved in a file", 0), ("used", 3)]
    own = computer.module.own_id(copy, "f1")
    assert computer.sql("SELECT name FROM fm_favorites WHERE id = ?", (own,)) == [("used",)]
    assert computer.sql("SELECT project_uuid, file_ids FROM fm_favorites_project_files") == [(copy, '["f1"]')]


def test_favorites_without_an_id_do_not_stop_the_copy(computer):
    computer.opens("/work/a.qgz")
    computer.favorite(None, "one")
    computer.favorite(None, "two")
    assert computer.saves_as("/work/b.qgz") == "copied"
    assert computer.favorites(computer.manager.project_uuid) == [("one", 0), ("two", 0)]


def test_a_first_save_qgis_could_not_do_names_nothing(computer):
    """The name was given before the file was written: another project written there later took the row."""
    own = computer.opens("").project_uuid
    computer.sets("one")
    computer.manager._project.path = "/work/x.qgz"
    computer.manager.save_project_variables(computer.config)  # fileNameChanged, then QGIS cannot write
    assert computer.opens("/work/x.qgz").project_uuid != own


def test_a_database_without_favorites_yet(tmp_path, monkeypatch):
    """FavoritesManager makes their tables, later than the others."""
    computer = Computer(str(tmp_path / "fm.sqlite"), monkeypatch, favorites="")
    computer.opens("/work/a.qgz")
    computer.sets("one")
    assert computer.saves_as("/work/b.qgz") == "copied"
    assert computer.held(computer.manager.project_uuid) == ("one", ["one"], ["one"])


@pytest.mark.parametrize("place", ("/work/b.qgz", DATABASE + "town"))
def test_saved_over_a_project_known_its_row_goes(computer, place):
    old = computer.opens(place).project_uuid
    computer.sets("of the project written over")
    computer.favorite("f1", "gone")
    computer.sql("INSERT INTO fm_favorites_project_files VALUES (?, '[]', '')", (old,))
    computer.opens("/work/a.qgz")
    computer.favorite("f2", "kept")
    computer.sets("one")
    computer.saves_as(place)
    copy = computer.manager.project_uuid
    assert len(computer.projects()) == 2 and computer.favorites(old) == [] and computer.favorites(copy) == [("kept", 0)]
    assert computer.manager.forgotten == (computer.name_of(place),)  # to be said (2026-12-28)
    assert computer.sql("SELECT project_uuid FROM fm_favorites_project_files") == [(copy,)]
    assert computer.opens(place).project_uuid == copy and computer.held(copy)[0] == "one"


@pytest.mark.parametrize("told", (True, False))
@pytest.mark.parametrize("place", ("/work/new.qgz", DATABASE + "town"))
def test_a_first_save_names_the_row_the_project_has(computer, place, told):
    """QGIS 3.28 does not say that the name changed (fileNameChanged): the row was named by the next option set, or
    never. Over a project known: its row was found first at the next opening."""
    computer.opens(place)
    computer.sets("of the project written over")
    own = computer.opens("").project_uuid
    computer.sets("one")
    assert computer.saves_as(place, told) == "named"
    assert computer.manager.project_uuid == own and len(computer.projects()) == 1
    assert computer.opens(place).project_uuid == own and computer.held(own)[0] == "one"


def test_the_rows_of_the_projects_never_saved_are_left(computer):
    unsaved = computer.opens("").project_uuid
    computer.opens("/work/a.qgz")
    computer.saves_as(DATABASE + "town")
    computer.saves_as("/work/b.qgz")
    assert computer.sql("SELECT COUNT(*) FROM fm_projects WHERE project_id = ?", (unsaved,)) == [(1,)]


def test_from_a_file_to_a_database_to_another_and_back(computer):
    """Each is found again without a second save, and nothing is written into the project."""
    uuids = [computer.opens("/work/a.qgz").project_uuid]
    computer.sets("0")
    places = ["/work/a.qgz", DATABASE + "town", DATABASE + "village", "/work/c.qgz"]
    for number, place in enumerate(places[1:], 1):
        computer.saves_as(place)
        assert computer.manager._project.variables == {}
        uuids.append(computer.manager.project_uuid)
        computer.sets(str(number))
    assert len(set(uuids)) == 4
    for number, place in enumerate(places):
        assert computer.opens(place).project_uuid == uuids[number]
        assert computer.config["CURRENT_PROJECT"]["EXPORTING"] == {"HAS_STYLES_TO_EXPORT": str(number)}


def test_a_project_of_a_database_known_by_its_variable_is_named(computer):
    """Before 2026-12-24 its row had no name, and the variable in the project was the only way to it."""
    computer.sql("INSERT INTO fm_projects VALUES ('before', '', '', '', '', '{}')")
    variables = {"filterMate_db_project_uuid": "before"}
    assert computer.opens(DATABASE + "town", variables).project_uuid == "before" and computer.projects() == ["town"]
    assert computer.opens(DATABASE + "town").project_uuid == "before"
    # A copy made with QGIS alone carries the variable of the first
    assert computer.opens(DATABASE + "copy", variables).project_uuid != "before"


def test_a_file_is_not_known_by_the_variable_it_carries(computer):
    """It may be the one of an unsaved project of this computer, a template made from it for example."""
    computer.sql("INSERT INTO fm_projects VALUES ('unsaved', '', '', '', '', '{}')")
    assert computer.opens("/work/a.qgz", {"filterMate_db_project_uuid": "unsaved"}).project_uuid != "unsaved"


def test_nothing_to_follow(computer):
    manager = computer.opens("/work/a.qgz")
    place = computer.module.ProjectFile
    before = computer.all_rows()
    assert manager.follow_saved_file(manager.project_file(), computer.config) == ""  # Ctrl+S
    assert manager.follow_saved_file(place("", ""), computer.config) == ""
    manager._project_uuid = None  # a project closed since
    assert manager.follow_saved_file(place("b.qgz", "/work", "/work/b.qgz", True), computer.config) == ""
    assert computer.all_rows() == before


def test_a_database_that_refuses_leaves_all_as_it_was(computer):
    """The project written over has lost its rows by then: all of it is undone."""
    computer.opens("/work/b.qgz")
    computer.sets("of b")
    computer.favorite("f1", "of b")
    first = computer.opens("/work/a.qgz").project_uuid
    computer.sets("one")
    computer.favorite("f2", "of a")
    computer.sql("CREATE TRIGGER refuses BEFORE INSERT ON fm_favorites BEGIN SELECT RAISE(ABORT, 'full'); END")
    before = computer.all_rows()
    assert computer.saves_as("/work/b.qgz") == ""
    assert computer.manager.project_uuid == first and computer.manager.bound_file.name == "a.qgz"
    assert computer.all_rows() == before


# --- saved under another name before FilterMate is opened ------------------------------------------------------------

class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


@pytest.fixture
def qgis(computer, monkeypatch):
    return qgis_of(computer, monkeypatch)


def qgis_of(computer, monkeypatch):
    """QGIS with FilterMate not opened yet: what it says of its project, and what FilterMate then opens on. A click of
    the user is a turn of the event loop: ``saves`` ends with one, but for ``turned=False``."""
    project = Project("")
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    disk = project.disk = {}  # how many times each one was written, in a file or a database
    monkeypatch.setattr(identity, "_stamp", lambda saved: (
        disk[saved.file_name] * 10 ** 9, 1, 1) if saved.file_name in disk else ())
    beside = project.beside = set()  # the translations beside the projects
    exists = os.path.exists
    monkeypatch.setattr(identity.os.path, "exists", lambda path: path in beside or exists(path))
    project.cleared, project.readProject, project.projectSaved = Signal(), Signal(), Signal()
    project.fileNameChanged = Signal()
    project.said, project.turns = "", []  # QgsProject.error(): of the last write or reading, closing keeps it
    project.error, project.dirty = lambda: project.said, False
    project.isDirty = lambda: project.dirty
    project.layers = ("roads",)

    def layer(name):
        found = SimpleNamespace(name=lambda: name, isValid=lambda: name != "lost", wkbType=None)
        if name == "tiles":
            del found.wkbType  # vector tiles have none
        return found
    project.mapLayers = lambda: {name: layer(name) for name in project.layers}

    project.later = lambda callback, _delay=0: project.turns.append(callback)
    project.level = 0  # how many boxes are open, each with an event loop of its own
    monkeypatch.setattr(identity, "loop_level", lambda: project.level)

    def turn(boxes=0):
        waiting, project.turns[:] = list(project.turns), []
        project.level += boxes
        for callback in waiting:
            callback()
        project.level -= boxes

    def named(path):
        project.path = path
        project.fileNameChanged.emit()

    def news():
        project.dirty = False
        named("")
        project.cleared.emit()

    def reads(path, turned=True):
        news()
        project.said = ""  # as it reads the file, then it clears the project again
        news()
        project.path = path
        project.readProject.emit()
        project.fileNameChanged.emit()
        if turned:
            turn()

    def saves(path, written=True, turned=True, meanwhile=False, told=True, error="Unable to save"):
        """QGIS says a .qgz, or a project stored in a database, saved before it is, and when it cannot be. ``meanwhile``:
        something asks the user a question as it says so, or it asks for a password: the event loop turns. ``told``:
        whether it says the name changes (QgsProject.write(path) does since 4.0)."""
        at_once, times = path.endswith((".qgs", ".qgs~")), disk.get(path, 0) + 1
        if path != project.path:
            named(path) if told else setattr(project, "path", path)
        project.said = ""
        if written and at_once:
            if path in disk:
                disk[path + "~"] = disk[path]  # its backup, of the time of the file
            disk[path] = times
        if written or not at_once:
            project.dirty = False
            project.projectSaved.emit()
        if meanwhile:
            turn()
        if not written:
            project.said = error
        elif not at_once:
            disk[path] = times
        if turned:
            turn()

    def opens(favorite_ids=()):
        """``FilterMateApp._follow_saved_before``, then the project bound. Whether that on screen is followed."""
        copies = project.watch.stop()
        manager = computer.module.DatabaseManager.__new__(computer.module.DatabaseManager)
        manager._project, manager._project_uuid, manager._bound_file = Project(project.path), None, None
        manager._db_file_path, manager.get_connection = computer.path, lambda: sqlite3.connect(
            computer.path, isolation_level=None)
        followed = [saved.identity for _first, saved in manager.follow_saved_before(copies, favorite_ids)]
        assert manager._project_uuid is None and manager.bound_file is None  # bound as any project, after this
        project.forgotten = manager.forgotten
        return manager.project_file().identity in followed, computer.opens(project.path).project_uuid

    project.reads, project.saves, project.opens, project.named, project.news = reads, saves, opens, named, news
    project.turn = turn
    project.watch = identity.SavedBeforeOpening(project, project.later)
    return project


def test_a_copy_made_before_filtermate_is_opened_starts_with_what_the_first_file_had(computer, qgis):
    """2026-12-25: it opened as a project never seen, no line of EXPORTING ticked."""
    first = computer.opens("/work/a.qgz").project_uuid
    computer.sets("one")
    computer.favorite("f1", "Near the river", used=4)
    computer.config = {"CURRENT_PROJECT": {"EXPORTING": {"HAS_STYLES_TO_EXPORT": "of another project"}}}
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    followed, copy = qgis.opens(["f1"])
    assert followed and copy != first
    assert computer.held(copy) == computer.held(first) == ("one", ["one"], ["one"])
    assert computer.favorites(copy) == computer.favorites(first) == [("Near the river", 4)]
    assert computer.projects() == ["/work/a.qgz", "/work/b.qgz"]
    assert computer.config["CURRENT_PROJECT"]["EXPORTING"]["HAS_STYLES_TO_EXPORT"] == "one"


def test_a_copy_made_before_of_a_copy_is_one_of_the_first_file(computer, qgis):
    computer.opens("/work/a.qgz")
    computer.sets("one")
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    qgis.saves("/work/c.qgz")
    assert computer.held(qgis.opens()[1])[0] == "one"
    assert computer.projects() == ["/work/a.qgz", "/work/b.qgz", "/work/c.qgz"]
    assert computer.held(computer.opens("/work/b.qgz").project_uuid)[0] == "one"  # the one between is a copy too


def goes_through(qgis, steps):
    for step in steps:
        word, _space, path = step.partition(" ")
        if step == "new":  # and a layer is added
            qgis.news()
            qgis.dirty = True
        elif word == "save":
            qgis.saves(path)
        elif word == "aside":  # written by another extension, which names the project back at once
            back = qgis.path
            qgis.saves(path, turned=False)
            qgis.named(back)
            qgis.turn()
        elif word == "refused":
            qgis.saves(path, written=False)
        elif word == "translated":  # QgsProject::readProjectFile, a_fr.qm beside a.qgs
            place, other = path.split()
            qgis.beside.add(other.replace(".qgs", ".qm"))
            qgis.reads(place, turned=False)
            qgis.saves(other)
        elif word == "name":
            qgis.named(path)
        elif word == "changed":  # by someone else
            qgis.disk[path] += 1
        else:
            qgis.reads(step)


@pytest.mark.parametrize("steps, found", (
    (("/work/a.qgz",), ()),  # read, not saved
    (("/work/a.qgz", "save /work/a.qgz"), ()),
    (("/work/a.qgz", "aside /tmp/aside.qgz", "save /work/a.qgz"), ()),
    (("/work/a.qgz", "aside /tmp/aside.qgs", "/work/c.qgz"), ()),
    (("/work/a.qgz", "save /work/b.qgz", "/work/a.qgz"), ("a > b",)),  # read again since: the other one is a copy
    (("/work/a.qgz", "save /work/b.qgz", "/work/c.qgz"), ("a > b",)),  # another one is on screen
    (("/work/a.qgz", "save /work/b.qgz", "/work/c.qgz", "save /work/a.qgz"), ("a > b", "c > a")),  # in their order
    (("/work/a.qgz", "save /work/b.qgz", "/work/b.qgz", "save /work/a.qgz"), ("a > b", "b > a")),  # back over the first one
    (("/work/a.qgz", "new", "save /work/b.qgz"), (" > b",)),  # another project, new, saved for the first time
    (("/work/a.qgz", "name ", "save /work/b.qgz"), (" > b",)),  # a template: read under its name, which QGIS takes off
    (("/work/a.qgz", "save /work/b.qgz", "new", "save /work/b.qgz"), ("a > b", " > b")),  # the copy written over by a new one
    (("new", "save /work/a.qgz", "save /work/b.qgz"), (" > a", " > b")),
    (("new", "save /work/a.qgz", "/work/a.qgz", "save /work/b.qgz"), (" > a", "a > b")),
    (("new", "save /work/a.qgz"), (" > a",)),
    (("/work/a.qgs", "refused /work/b.qgz"), ()),
    (("/work/a.qgs", "refused /work/b.qgz", "aside /tmp/aside.qgz"), ()),  # QGIS has no error to say any more
    (("/work/a.qgs", "refused /work/b.qgz", "save /work/c.qgz"), ("a > c",)),
    (("/work/a.qgs~", "name /work/a.qgs", "save /work/a.qgs"), ()),  # a.qgs could not be read: QGIS opens its backup
    (("/work/a.qgs~", "save /work/a.qgs", "save /work/b.qgs"), ("a > b",)),  # by hand
    (("/work/a.qgs", "save /work/a_fr.qgs"), ("a > a",)),
    (("translated /work/a.qgs /work/a_fr.qgs", "save /work/b.qgs"), ("a > a", "a > b")),
    (("translated /work/a.qgs /work/b.qgs",), ("a > b",))))  # a script
def test_which_files_were_saved_under_another_name(qgis, steps, found):
    goes_through(qgis, steps)
    assert tuple(f"{copy.first.name[:1]} > {copy.saved.name[:1]}" for copy in qgis.watch.stop() if copy.kept) == found
    assert [len(signal.slots) for signal in (
        qgis.cleared, qgis.readProject, qgis.projectSaved, qgis.fileNameChanged)] == [0, 0, 0, 0]
    assert qgis.watch.stop() == []  # asked again: nothing to let go


@pytest.mark.parametrize("place", ("/work/b.qgz", "/work/b.qgs", DATABASE + "town"))
@pytest.mark.parametrize("before", ((), ("/work/unseen.qgz",)))
@pytest.mark.parametrize("since", ((), ("read",), ("/work/c.qgz", "read")))  # "read": the file written over
def test_a_project_never_seen_saved_over_one_known_starts_with_nothing(computer, qgis, place, before, since):
    """2026-12-26: it was given the settings, the favorites and the filters of the project written over."""
    computer.opens("").project_uuid  # another project never saved: its row has no name either
    computer.sets("of one never saved")
    known = computer.opens(place).project_uuid
    computer.sets("of b")
    computer.favorite("f1", "of b")
    qgis.disk["/work/b.qgz"] = qgis.disk["/work/b.qgs"] = 1
    qgis.layers = ("rivers", "lakes") if before else ("roads",)  # a new one may have the layers of its template
    goes_through(qgis, (*before, f"save {place}", *(place if step == "read" else step for step in since)))
    computer.config = {"CURRENT_PROJECT": {}}
    _followed, now = qgis.opens()
    assert now != known and computer.held(now) == (None, [], []) and computer.favorites(now) == []
    if place.endswith(".qgs"):  # what was kept is that of its backup, which holds it
        assert computer.held(known) == ("of b", ["of b"], ["of b"]) and computer.favorites(known) == [("of b", 0)]
        assert computer.projects()[1:] == ["/work/b.qgs", "/work/b.qgs~"] and qgis.forgotten == ()
    else:
        assert computer.favorites(known) == [] and len(computer.projects()) == 2
        assert qgis.forgotten == (computer.name_of(place),)  # to be said (2026-12-28)


def test_a_project_known_written_over_and_left_starts_with_nothing_too(computer, qgis):
    """FilterMate is opened on another project, then on that one."""
    known = computer.opens("/work/b.qgz").project_uuid
    computer.sets("of b")
    computer.opens("/work/c.qgz")
    computer.sets("of c")
    goes_through(qgis, ("save /work/b.qgz", "/work/c.qgz"))
    followed, c = qgis.opens()
    assert not followed and computer.held(c)[0] == "of c"  # that on screen is no copy
    b = computer.opens("/work/b.qgz").project_uuid
    assert b != known and computer.held(b)[1:] == ([], [])


@pytest.mark.parametrize("place", ("/work/b.qgz", DATABASE + "town"))
def test_a_copy_left_before_filtermate_is_opened_is_one_all_the_same(computer, qgis, place):
    """2026-12-26: only that of the project on screen was one."""
    first = computer.opens("/work/a.qgz").project_uuid
    computer.sets("of a")
    computer.favorite("f1", "Near the river", used=4)
    goes_through(qgis, ("/work/a.qgz", f"save {place}", "/work/c.qgz"))
    qgis.opens(["of c"])
    copy = computer.opens(place).project_uuid
    assert copy != first and computer.held(copy) == computer.held(first) == ("of a", ["of a"], ["of a"])
    assert computer.favorites(copy) == [("Near the river", 4)]


def test_each_copy_has_what_its_first_file_held_then(computer, qgis):
    """The first file of one is written over by another project after."""
    for path in ("/work/a.qgz", "/work/c.qgz"):
        computer.opens(path)
        computer.sets(path[6])
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz", "/work/c.qgz", "save /work/a.qgz"))
    assert computer.held(qgis.opens()[1])[0] == "c"
    assert computer.held(computer.opens("/work/b.qgz").project_uuid)[0] == "a"


@pytest.mark.parametrize("steps, held", (
    # A copy of a file written over after: what that one held, not what was written there
    (("/work/a.qgz", "save /work/b.qgz", "/work/c.qgz", "save /work/a.qgz", "/work/b.qgz", "save /work/d.qgz"),
     {"a": "c", "b": "a", "c": "c", "d": "a"}),
    # Two projects that change places
    (("/work/a.qgz", "save /work/x.qgz", "/work/b.qgz", "save /work/a.qgz", "/work/x.qgz", "save /work/b.qgz"),
     {"a": "b", "b": "a", "x": "a", "c": "c"}),
    # Written over by a new one once it was copied
    (("/work/a.qgz", "save /work/b.qgz", "new", "save /work/a.qgz"), {"a": None, "b": "a", "c": "c"})))
def test_the_first_file_of_a_copy_may_be_written_over_since(computer, qgis, steps, held):
    """Review of 26/12/2026: followed one after the other, a copy had the settings of a project it has nothing of."""
    for name in "abc":
        computer.opens(f"/work/{name}.qgz")
        computer.sets(name)
        computer.favorite("f" + name, "of " + name)
        qgis.disk[f"/work/{name}.qgz"] = 1
    goes_through(qgis, steps)
    qgis.opens()
    for name, value in held.items():
        now = computer.opens(f"/work/{name}.qgz").project_uuid
        assert (computer.held(now)[1:], computer.favorites(now)) == (
            (([value], [value]), [("of " + value, 0)]) if value else (([], []), [])), name


@pytest.fixture
def known(computer, qgis):
    """``known(place)``: a project FilterMate knows, on the disk; ``known.stays()``: with all that was kept of it."""
    def knows(place, value="of p"):
        found = computer.opens(place).project_uuid
        computer.sets(value)
        computer.favorite("f " + value, value, 3)
        qgis.disk[place] = 1
        knows.uuid, knows.value = found, value
        return found

    def stays():
        qgis.opens()
        assert computer.held(knows.uuid) == (knows.value, [knows.value], [knows.value])
        assert computer.favorites(knows.uuid) == [(knows.value, 3)]
        return True

    knows.stays = stays
    return knows


@pytest.mark.parametrize("other, place, steps", (
    (None, "/work/p.qgs", ("/work/p.qgs~", "name /work/p.qgs", "save /work/p.qgs")),  # its backup: QGIS opens it when
    ("/work/p.qgs~", "/work/p.qgs", ("/work/p.qgs~", "name /work/p.qgs", "save /work/p.qgs")),  # it cannot read it
    (None, "/work/p.qgs", ("/work/p.qgs~", "save /work/p.qgs")),  # or the user does
    ("/work/p.qgs~", "/work/p.qgs", ("/work/p.qgs~", "save /work/p.qgs")),
    (None, "/work/p.qgs", ("/work/a_copy.qgs", "save /work/p.qgs")),  # kept by the user
    (None, "/work/p_fr.qgs", ("translated /work/p.qgs /work/p_fr.qgs",)),
    ("/work/p.qgs", "/work/p_fr.qgs", ("translated /work/p.qgs /work/p_fr.qgs",))))
def test_what_is_kept_of_a_project_brought_back_stays(computer, qgis, known, other, place, steps):
    """Review of 26/12/2026: read under another name, which FilterMate knows or not, it is the project of the file."""
    if other:
        known(other, "of the other name")
    known(place)
    goes_through(qgis, steps)
    assert known.stays()


def test_the_same_file_by_another_path_is_no_copy(computer, qgis, known, tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    (real / "p.qgz").write_text("a project")
    link.symlink_to(real)
    known(f"{link}/p.qgz", "of the link")
    known(f"{real}/p.qgz")
    qgis.reads(f"{link}/p.qgz")
    qgis.saves(f"{real}/p.qgz")
    assert known.stays()
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    one, other = (identity.ProjectFile("p.qgz", "", str(place), True) for place in (real / "p.qgz", real / "q.qgz"))
    assert not identity._same_place(one, other)  # not there
    (real / "q.qgz").write_text("a project")
    assert not identity._same_place(one, other)


# --- What the second review of 26/12/2026 went through -----------------------------------------------------------------

PLACES = ("/work/p.qgz", "/work/p.qgs", DATABASE + "town")


def held_by_name(computer, place):
    """What a project has once it is opened with FilterMate: the settings of its layers, its favorites."""
    computer.config = {"CURRENT_PROJECT": {}}
    found = computer.opens(place).project_uuid
    return computer.held(found)[1] + [name for name, _used in computer.favorites(found)]


def slot_that_writes_aside(qgis, aside="/tmp/aside.qgz", first=False, box="", **how):
    """An extension that keeps a copy of the project each time QGIS says it saved, and names it back. ``first``: loaded
    before FilterMate, it is told first. ``box``: it says so in a message box, « before » it names it back or « after »."""
    busy = []

    def slot():
        if not busy:
            busy.append(1)
            back = qgis.path
            qgis.saves(aside, turned=False, **how)
            if box == "before":
                qgis.turn(boxes=1)
            qgis.named(back)
            if box == "after":
                qgis.turn(boxes=1)
            busy.clear()
    qgis.projectSaved.slots.insert(0 if first else len(qgis.projectSaved.slots), slot)


@pytest.mark.parametrize("source_known", (True, False))
@pytest.mark.parametrize("source", ("/work/town.qgs", "/work/town.v2.qgs", "/work/town.qgz"))
@pytest.mark.parametrize("turned", (False, True))
def test_a_translation_never_takes_the_place_of_what_is_kept_of_it(computer, qgis, known, source, source_known, turned):
    """town.v2.qgs is translated as town_fr.qgs: up to the first dot. Another extension may run the event loop."""
    if source_known:
        known(source, "of the source")
    known("/work/town_fr.qgs")
    qgis.beside.add("/work/town_fr.qm")
    for _session in range(2):
        qgis.reads(source, turned=turned)
        qgis.saves("/work/town_fr.qgs")
    assert known.stays()


@pytest.mark.parametrize("then, place", (((), "/work/town_fr.qgs"), (("save /work/d.qgz",), "/work/d.qgz")))
def test_translated_for_the_first_time_it_has_what_is_kept_of_the_project(computer, qgis, known, then, place):
    known("/work/town.qgs")
    goes_through(qgis, ("translated /work/town.qgs /work/town_fr.qgs", *then))
    qgis.opens()
    assert held_by_name(computer, place) == ["of p", "of p"]


def test_a_copy_of_the_translated_project_is_one_of_it_not_of_its_source(computer, qgis, known):
    known("/work/town.qgs", "of the source")
    known("/work/town_fr.qgs")
    goes_through(qgis, ("translated /work/town.qgs /work/town_fr.qgs", "save /work/d.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/d.qgz") == ["of p", "of p"]


def test_with_no_translation_beside_it_is_a_copy(computer, qgis, known):
    """By a script, in the same turn of the event loop."""
    known("/work/town.qgs", "of the source")
    known("/work/town_v2.qgs")
    qgis.reads("/work/town.qgs", turned=False)
    qgis.saves("/work/town_v2.qgs")
    qgis.opens()
    assert held_by_name(computer, "/work/town_v2.qgs") == ["of the source", "of the source"]


@pytest.mark.parametrize("aside_known", (True, False))
@pytest.mark.parametrize("beside", ((), ("/work/p_backup.qm",)))
def test_a_copy_written_as_the_project_opens_changes_nothing(computer, qgis, known, aside_known, beside):
    if aside_known:
        known("/work/p_backup.qgs", "of the backup")
    known("/work/p.qgs")
    qgis.beside.update(beside)
    qgis.reads("/work/p.qgs", turned=False)
    qgis.saves("/work/p_backup.qgs", turned=False)
    qgis.named("/work/p.qgs")
    qgis.turn()
    qgis.saves("/work/p.qgs")
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", "/work/p.qgs", DATABASE + "town"))
@pytest.mark.parametrize("place_known", (True, False))
@pytest.mark.parametrize("left", (True, False))
def test_an_extension_may_write_aside_each_time_qgis_saves(computer, qgis, known, place, place_known, left):
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    if place_known:
        known(place)
    slot_that_writes_aside(qgis)
    goes_through(qgis, ("/work/a.qgz", f"save {place}", *(("/work/c.qgz",) if left else ())))
    qgis.opens()
    assert held_by_name(computer, place) == ["of a", "of a"]
    assert not computer.sql("SELECT 1 FROM fm_projects WHERE project_name = 'aside.qgz'")


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("then", ((), ("read",)))
def test_nor_does_it_hide_that_qgis_could_not_save(computer, qgis, known, place, then):
    known("/work/a.qgz", "of a")
    known(place)
    slot_that_writes_aside(qgis)
    goes_through(qgis, ("/work/a.qgz", f"refused {place}", *(place for _step in then)))
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
def test_written_then_refused_it_holds_what_was_written(computer, qgis, known, place):
    known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, ("/work/a.qgz", f"save {place}", f"refused {place}"))
    qgis.opens()
    assert held_by_name(computer, place) == ["of a", "of a"]


@pytest.mark.parametrize("first", ("/work/a.qgz", "new"))
@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
def test_refused_as_the_event_loop_turned_then_written_by_a_colleague(computer, qgis, known, first, place):
    known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, (first,))
    qgis.saves(place, written=False, meanwhile=True)
    qgis.disk[place] += 1
    qgis.reads(place)
    assert known.stays()


def test_refused_then_a_script_saves_elsewhere_without_a_word(computer, qgis, known):
    """Up to QGIS 3.40, QgsProject.write(path) does not say the name changed."""
    known("/work/a.qgz", "of a")
    known(DATABASE + "town")
    qgis.reads("/work/a.qgz")
    qgis.saves(DATABASE + "town", written=False, meanwhile=True)
    qgis.path, qgis.said = "/work/z.qgz", ""
    qgis.projectSaved.emit()
    qgis.disk["/work/z.qgz"] = 1
    qgis.turn()
    assert known.stays()


@pytest.mark.parametrize("then, place", (((), "real/p.qgz"), (("save /work/d.qgz",), "/work/d.qgz")))
def test_the_same_file_by_another_path_has_what_is_kept_of_it(computer, qgis, known, tmp_path, then, place):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    (real / "p.qgz").write_text("a project")
    link.symlink_to(real)
    known(f"{link}/p.qgz")
    goes_through(qgis, (f"{link}/p.qgz", f"save {real}/p.qgz", *then))
    qgis.opens()
    assert held_by_name(computer, str(tmp_path / place)) == ["of p", "of p"]


@pytest.mark.parametrize("place", ("/work/b.qgz", "/work/b.qgs", DATABASE + "town"))
def test_what_is_set_in_another_window_stays_when_the_copy_is_saved_again_here(computer, qgis, known, monkeypatch, place):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    now = identity.time.time()
    clock = iter((now - 3600, now + 60, now + 120))
    monkeypatch.setattr(identity, "time", SimpleNamespace(time=lambda: next(clock)))  # its own: logging reads time.time
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", f"save {place}"))  # an hour ago
    known(place)  # opened with FilterMate in the other window, and saved there
    qgis.disk[place] = 5
    qgis.saves(place)  # here, a minute after
    assert known.stays()


def test_a_copy_of_a_copy_someone_else_wrote_since_is_one_all_the_same(computer, qgis, known):
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz"))
    qgis.disk["/work/b.qgz"] += 1
    goes_through(qgis, ("/work/b.qgz", "save /work/c.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/b.qgz") == held_by_name(computer, "/work/c.qgz") == ["of a", "of a"]


@pytest.mark.parametrize("what", ("INSERT INTO fm_subset_history VALUES ('n', datetime('now', '+1 hour'), ?, 'roads', '', 2, 'x')",
                                  "INSERT INTO fm_favorites VALUES ('n', ?, 'x', 0, datetime('now', 'localtime', '+1 hour'))"))
def test_a_filter_or_a_favorite_of_another_window_is_enough_for_all_to_stay(computer, qgis, known, what):
    known("/work/a.qgz", "of a")
    b = known("/work/b.qgz", "of b")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz"))
    computer.sql(what, (b,))
    assert qgis.opens()[1] == b


def test_the_favorites_of_an_older_database_do_not_stop_the_copies(computer, qgis, known):
    """They did not say when they were made."""
    computer.sql("ALTER TABLE fm_favorites DROP COLUMN updated_at")
    for name in "ab":
        computer.opens(f"/work/{name}.qgz")
        computer.sets("of " + name)
        qgis.disk[f"/work/{name}.qgz"] = 1
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/b.qgz") == ["of a"]


def test_a_project_of_a_database_put_back_by_a_colleague_keeps_what_is_kept_of_it(computer, qgis, known):
    known(DATABASE + "town")
    goes_through(qgis, ("new", f"save {DATABASE}town", "new"))
    qgis.disk[DATABASE + "town"] += 1
    qgis.reads(DATABASE + "town")
    assert known.stays()


@pytest.mark.parametrize("other_known", (True, False))
def test_a_project_of_a_database_by_another_uri_is_no_copy(computer, qgis, known, other_known):
    other = "postgresql://me@LOCALHOST?sslmode=disable&dbname=sig&schema=public&project=town"
    if other_known:
        known(other, "of the other one")
    known(DATABASE + "town")
    goes_through(qgis, (other, f"save {DATABASE}town"))
    assert known.stays()


def test_settings_that_cannot_be_read_do_not_stop_the_other_copies(computer, qgis, known):
    known("/work/a.qgz", "of a")
    computer.sql("UPDATE fm_projects SET project_settings = '{broken'")
    known("/work/p.qgz")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz", "new", "save /work/p.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgz") == []
    assert [row[0] for row in computer.sql("SELECT project_settings FROM fm_projects WHERE project_name = 'b.qgz'")] \
        == ["{broken"]


def test_another_project_put_in_place_of_a_copy_has_nothing_of_it(computer, qgis, known):
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz"))
    qgis.disk["/work/b.qgz"] += 1
    qgis.layers = ("rivers", "lakes")
    qgis.reads("/work/b.qgz")
    qgis.opens()
    assert held_by_name(computer, "/work/b.qgz") == []


@pytest.mark.parametrize("said", (False, True))
def test_a_project_made_again_under_the_name_of_a_file_qgis_cannot_read_keeps_what_is_kept(computer, qgis, known, said):
    """QGIS gives the file's name to an empty project: without a word, or since 4.0 with the error."""
    known("/work/p.qgz")
    not_read(qgis, "/work/p.qgz", said)
    qgis.layers = ("rivers",)
    qgis.saves("/work/p.qgz")
    assert known.stays()


def not_read(qgis, path, said=True):
    """QgisApp closes the project on screen, then cannot read the file."""
    qgis.news()
    qgis.said = "Unable to open"
    if said:
        qgis.named(path)
    else:
        qgis.path = path
    qgis.turn()


@pytest.mark.parametrize("said", (False, True))
@pytest.mark.parametrize("then", (
    "the same window", "new", "refused", "refused, then changed", "refused.qgs", "refused twice, then new"))
def test_an_older_error_does_not_make_a_new_project_that_of_the_file(computer, qgis, known, said, then):
    """Third review of 26/12/2026: QGIS keeps its last error until it reads or writes again."""
    known("/work/broken.qgz", "of the one not read")
    known("/work/p.qgz")
    if "refused" in then:
        qgis.dirty = True
        goes_through(qgis, ("refused /locked/x" + (".qgs" if ".qgs" in then else ".qgz"),))
        qgis.dirty = qgis.dirty or "changed" in then  # QGIS says it is not to be saved any more, though it could not be
        if "new" in then:
            goes_through(qgis, ("refused /locked/x.qgz", "new"))
    else:
        not_read(qgis, "/work/broken.qgz", said)
        if then == "new":
            qgis.news()
        qgis.dirty = True
    goes_through(qgis, ("save /work/p.qgz", "save /work/q.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgz") == held_by_name(computer, "/work/q.qgz") == []


def test_a_project_read_from_a_temporary_copy_and_named_back(computer, qgis, known):
    """As QFieldSync does when it exports."""
    known("/work/a.qgz")
    qgis.reads("/work/a.qgz")
    qgis.saves("/tmp/x/a.qgs", turned=False)
    qgis.named("/work/a.qgz")
    qgis.saves("/work/export/a_qfield.qgs", turned=False)
    qgis.reads("/tmp/x/a.qgs", turned=False)
    qgis.named("/work/a.qgz")
    qgis.turn()
    qgis.saves("/work/a.qgz")
    assert known.stays()


def test_a_script_that_writes_many_projects_does_not_freeze_the_opening(computer, qgis, known):
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", *(f"save /work/towns/{number}.qgz" for number in range(30)), "/work/towns/0.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/towns/0.qgz") == ["of a", "of a"]  # that on screen first, then the last ones
    names = {row[0] for row in computer.sql("SELECT project_name FROM fm_projects")}
    assert names == {"a.qgz", "0.qgz", *(f"{number}.qgz" for number in range(11, 30))}


# --- The four limits left on 26/12/2026 ------------------------------------------------------------------------------

@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("aside", ("/locked/aside.qgz", "/locked/aside.qgs"))
@pytest.mark.parametrize("first", (True, False))
@pytest.mark.parametrize("told", (True, False))
@pytest.mark.parametrize("closed", (True, False))
@pytest.mark.parametrize("box", ("", "before", "after"))
@pytest.mark.parametrize("written", (True, False))
def test_a_file_an_extension_writes_aside_does_not_hide_the_copy(
        computer, qgis, known, place, aside, first, told, closed, box, written):
    """QgsProject.error() is that of the file aside once QGIS went on, and wrote the project."""
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known(place)
    slot_that_writes_aside(qgis, aside, first, box, written=written, told=told)
    goes_through(qgis, ("/work/a.qgz", f"save {place}", *(("/work/c.qgz",) if closed else ())))
    qgis.opens()
    assert held_by_name(computer, place) == ["of a", "of a"]
    assert computer.projects() == sorted(["/work/a.qgz", "/work/c.qgz", place if place[0] == "/" else "town", *(
        ("/work/p.qgs~",) if place.endswith(".qgs") else ())])


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("aside", ("/locked/aside.qgz", "/locked/aside.qgs"))
@pytest.mark.parametrize("first", (True, False))
@pytest.mark.parametrize("told", (True, False))
@pytest.mark.parametrize("error", ("Unable to save", "Unable to save to the storage"))
@pytest.mark.parametrize("meanwhile", (True, False))
@pytest.mark.parametrize("box", ("", "before", "after"))
def test_nor_does_it_make_one_of_a_project_qgis_could_not_save_either(
        computer, qgis, known, place, aside, first, told, error, meanwhile, box):
    """Be it said in the same words. What a colleague writes there after is his."""
    known("/work/a.qgz", "of a")
    known(place)
    slot_that_writes_aside(qgis, aside, first, box, written=False, told=told)
    qgis.reads("/work/a.qgz")
    qgis.saves(place, written=False, error=error, meanwhile=meanwhile)
    qgis.disk[place] += 1
    qgis.reads(place)
    assert known.stays()


def test_a_storage_that_does_not_say_when_it_was_written_with_an_error_aside_is_not_known_to_be(
        computer, qgis, known, monkeypatch):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    stamp, place = identity._stamp, "cloud://server/town"
    monkeypatch.setattr(identity, "_stamp", lambda saved: identity.UNTOLD if saved.file_name == place else stamp(saved))
    known("/work/a.qgz", "of a")
    known(place)
    slot_that_writes_aside(qgis, "/locked/aside.qgz", written=False)
    goes_through(qgis, ("/work/a.qgz", f"save {place}"))
    assert known.stays()


BACKUPS = (  # what is done with p.qgs, then the project its backup is
    (("new", "save /work/p.qgs"), "p"),
    (("new", "save /work/p.qgs", "save /work/p.qgs"), None),
    (("new", "save /work/p.qgs", "/work/p.qgs", "save /work/p.qgs"), None),
    (("/work/a.qgz", "save /work/p.qgs"), "p"),
    (("/work/a.qgz", "save /work/p.qgs", "save /work/p.qgs"), "a"),
    (("/work/a.qgz", "save /work/p.qgs", "new", "save /work/p.qgs"), "a"),
    (("new", "save /work/p.qgs", "/work/a.qgz", "save /work/p.qgs"), None),
    (("new", "save /work/p.qgs", "/work/a.qgz", "save /work/p.qgs", "save /work/p.qgs"), "a"),
    (("/work/a.qgz", "save /work/p.qgs", "new", "save /work/a.qgz", "save /work/p.qgs"), "a"),  # another one since
    (("/work/a.qgz", "save /work/p.qgs", "/work/p.qgs~", "save /work/p.qgs", "/work/c.qgz", "save /work/p.qgs"), "p"))


@pytest.mark.parametrize("steps, held", BACKUPS)
@pytest.mark.parametrize("then", (
    ("name /work/p.qgs", "save /work/p.qgs"), ("save /work/p.qgs",),
    ("name /work/p.qgs", "save /work/p.qgs", "save /work/d.qgz", "/work/a.qgz"),
    ("name /work/p.qgs", "save /work/d.qgz"), ("name /work/p.qgs",), ("name /work/p.qgs", "/work/c.qgz"),
    ("name /work/p.qgs", "refused /work/p.qgs", "/work/c.qgz")))
def test_the_backup_of_a_file_is_the_project_it_held_before_the_last_save(computer, qgis, known, steps, held, then):
    """A new project saved twice over p.qgs, its backup had the settings of the p.qgs of before. Looked at and not saved
    in its place, it takes nothing off the file."""
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known("/work/p.qgs")
    goes_through(qgis, steps)
    qgis.disk["/work/p.qgs"] += 1  # QGIS cannot read it any more
    goes_through(qgis, ("/work/p.qgs~", *then))
    if held == "p" or "save /work/p.qgs" not in then:
        assert known.stays()
    else:
        qgis.opens()
        assert held_by_name(computer, "/work/p.qgs") == (["of a", "of a"] if held else [])
    if "save /work/d.qgz" in then:
        assert held_by_name(computer, "/work/d.qgz") == ([f"of {held}"] * 2 if held else [])


@pytest.mark.parametrize("named", ((), ("name /work/p.qgs",)))
@pytest.mark.parametrize("repaired", (("/work/p.qgs~", "save /work/p.qgs"), ("changed /work/p.qgs", "/work/p.qgs",
                                                                         "save /work/p.qgs")))
def test_written_over_and_repaired_twice_it_keeps_what_is_kept_of_it(computer, qgis, known, repaired, named):
    """Review of 26/12/2026: an error at the second backup, then p.qgs had the settings of c."""
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs", *repaired))
    goes_through(qgis, ("/work/c.qgz", "save /work/p.qgs", "/work/p.qgs~", *named, "save /work/p.qgs"))
    assert known.stays()


@pytest.mark.parametrize("before, held", (((), "of a"), (("/work/c.qgz", "save /work/a.qgz"), "of c")))
def test_a_backup_saved_back_on_its_first_file_is_the_project_it_was_then(
        computer, qgis, known, monkeypatch, before, held):
    """A new project was saved there meanwhile."""
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    monkeypatch.setattr(identity, "_same_place", lambda one, other: one.file_name == other.file_name)
    for name in ("a.qgz", "c.qgz", "p.qgs"):
        known(f"/work/{name}", f"of {name[0]}")
    goes_through(qgis, (*before, "/work/a.qgz", "save /work/p.qgs", "new", "save /work/a.qgz", "save /work/p.qgs",
                        "/work/p.qgs~", "save /work/a.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/a.qgz") == [held, held] and held_by_name(computer, "/work/p.qgs") == []


@pytest.mark.parametrize("before", (
    ("translated /work/town.qgs /work/p.qgs",), ("/work/p_old.qgz", "save /work/p.qgs"), ("/other/p.qgs", "save /work/p.qgs")))
@pytest.mark.parametrize("then", ("save /work/p.qgs", "save /work/d.qgz"))
def test_a_backup_is_what_was_kept_there_not_what_it_came_from(computer, qgis, known, monkeypatch, before, then):
    """Second review of 26/12/2026: p.qgs written as the translation of another one, from a copy kept aside or by another
    path is p.qgs all the same. Its backup had the settings of the other file, and its own were gone."""
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    monkeypatch.setattr(identity.SavedBeforeOpening, "_is_itself", lambda _self, now: now.name == "p.qgs" and
                        "old" not in before[0] and _self._first.name in ("town.qgs", "p.qgs"))
    for name in ("town.qgs", "c.qgz"):
        known(f"/work/{name}", f"of {name.partition('.')[0]}")
    known("/other/p.qgs", "of the other path")
    known("/work/p.qgs")
    goes_through(qgis, (*before, "/work/c.qgz", "save /work/p.qgs", "/work/p.qgs~", then))
    if "p.qgs" in then:
        assert known.stays()
    else:
        qgis.opens()
        assert held_by_name(computer, "/work/d.qgz") == ["of p", "of p"]
        assert held_by_name(computer, "/work/p.qgs") == ["of c", "of c"]


def test_a_backup_of_another_time_is_the_project_that_was_there_first(computer, qgis, known):
    """Put there by the user, or by a computer that does not keep the time of a file."""
    known("/work/p.qgs")
    goes_through(qgis, ("new", "save /work/p.qgs", "save /work/p.qgs"))
    qgis.disk["/work/p.qgs~"] = 40
    goes_through(qgis, ("/work/p.qgs~", "name /work/p.qgs", "save /work/p.qgs"))
    assert known.stays()


def test_what_a_backup_has_of_its_file(tmp_path, computer):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    place, backup = (identity.ProjectFile(name, str(tmp_path), str(tmp_path / name), True) for name in ("p.qgs", "p.qgs~"))
    for one in (place, backup):
        (tmp_path / one.name).write_text("a project")
    os.utime(place.file_name, ns=(5, 1_700_000_000_987_654_321))
    os.utime(backup.file_name, (5, 1_700_000_000))  # as QGIS does
    assert identity._as_backed_up(identity._stamp(place)) == identity._as_backed_up(identity._stamp(backup)) == (
        1_700_000_000, 9)
    assert identity._as_backed_up(()) == identity._as_backed_up(identity.UNTOLD) == ()


def test_the_loops_that_run_one_in_the_other(computer, monkeypatch):
    """A project of the command line may be saved, as its translation, before the event loop of QGIS runs."""
    name = computer.module.__name__.rsplit(".", 1)[0] + ".project_identity"
    core, identity = SimpleNamespace(), importlib.import_module(name)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", core)
    for level, found in ((0, 1), (1, 1), (2, 2)):
        thread = SimpleNamespace(loopLevel=lambda level=level: level)
        core.QThread = SimpleNamespace(currentThread=lambda thread=thread: thread)
        assert identity.loop_level() == found


def test_nothing_is_waited_for_once_what_was_saved_is_known(qgis, known):
    known("/work/a.qgz", "of a")
    qgis.reads("/work/a.qgz")
    qgis.level = 0
    qgis.saves("/work/b.qgz", turned=False)
    qgis.turn(boxes=1)
    assert len(qgis.turns) == 1  # the box is open: once more a little later
    qgis.news()  # closed
    qgis.turn(boxes=1)
    assert qgis.turns == []


def test_whether_a_project_was_written_since_qgis_said_so(tmp_path, computer, monkeypatch):
    """A .qgz and a project in a database are said saved before they are; a .qgs once it is."""
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    plain, packed = (identity.ProjectFile(name, str(tmp_path), str(tmp_path / name), True) for name in ("p.qgs", "P.QGZ"))
    assert plain.written_since(plain.stamp) and not packed.written_since(packed.stamp)
    (tmp_path / "P.QGZ").write_text("a project")
    before = packed.stamp
    assert packed.written_since(()) and not packed.written_since(before)
    (tmp_path / "P.QGZ").write_text("another project")
    assert packed.written_since(before)
    (tmp_path / "P.QGZ").unlink()
    assert not packed.written_since(before)
    town = identity.ProjectFile("town", "a base", DATABASE + "town")
    for now, written in (((2,), True), ((1,), False), ((), False), (identity.UNTOLD, False)):
        monkeypatch.setattr(identity, "_stamp", lambda _saved, now=now: now)
        assert town.written_since((1,)) is written


_FAVORITES_OF_LAYERS = """
CREATE TABLE fm_favorites (id TEXT PRIMARY KEY, project_uuid TEXT NOT NULL, name TEXT, use_count INTEGER,
    updated_at TEXT, layer_id TEXT, layer_name TEXT);
CREATE TABLE fm_favorites_project_files (project_uuid TEXT PRIMARY KEY, file_ids TEXT, updated_at TEXT);
"""


@pytest.mark.parametrize("exported", (["rivers"], ["roads", "rivers"], []))
@pytest.mark.parametrize("then", ((), ("/work/p.qgz", "save /work/d.qgz"),
                                  ("/work/p.qgz", "save /work/d.qgz", "/work/p.qgz")))
@pytest.mark.parametrize("first, layers", (
    ("/work/b.qgz", ("roads", "trees")), ("/work/b.qgz", ("roads", "trees", "rivers")), ("/work/b.qgz", ("trees",)),
    ("/work/b.qgz", ("roads",)), ("/work/b.qgz", ("roads", "tiles", "lost")),
    ("/work/a.qgz", ("roads", "trees")), ("new", ("roads", "trees"))))
def test_of_a_project_with_a_layer_in_common_only_what_is_of_its_layers_stays(
        tmp_path, monkeypatch, first, layers, then, exported):
    """A project FilterMate never saw, saved over one it knows: the same one kept aside, or another made from it. With
    all of its layers, or no other, it is the same one: before a layer was added, say. FilterMate keeps nothing of
    vector tiles, nor of a layer QGIS cannot read: they are no other."""
    computer = Computer(str(tmp_path / "fm.sqlite"), monkeypatch, _FAVORITES_OF_LAYERS)
    qgis = qgis_of(computer, monkeypatch)
    computer.opens("/work/a.qgz")
    place = computer.opens("/work/p.qgz").project_uuid
    computer.config["CURRENT_PROJECT"] = {"EXPORTING": {
        "HAS_STYLES_TO_EXPORT": True, "STYLES_TO_EXPORT": "SLD", "LAYERS_TO_EXPORT": exported}, "OPTIONS": {"kept": 1}}
    computer.manager.save_project_variables(computer.config)
    for layer in ("roads", "rivers"):
        computer.sql("INSERT INTO fm_project_layers_properties VALUES (?, datetime(), ?, ?, 'filtering', 'buffer', ?)",
                     (f"v2-{layer}", place, layer, layer))
        computer.sql("INSERT INTO fm_subset_history VALUES (?, datetime(), ?, ?, '', 1, ?)", (layer, place, layer, layer))
    for name, layer, called in (("by its id", "roads", "Roads"), ("by its name", "trees_before", "trees"),
                                ("of another", "rivers", "Rivers"), ("of no layer", None, None)):
        computer.sql("INSERT INTO fm_favorites VALUES (?, ?, ?, 1, datetime('now', 'localtime'), ?, ?)",
                     (name, place, name, layer, called))
    qgis.disk.update({"/work/a.qgz": 1, "/work/b.qgz": 1, "/work/p.qgz": 1})
    goes_through(qgis, (first,))
    qgis.layers = layers
    goes_through(qgis, ("save /work/p.qgz", *then))
    qgis.opens()

    def kept(path):
        found = computer.opens(path).project_uuid
        options, settings, steps = computer.held(found)
        assert settings == steps
        return options, settings, [name for name, _used in computer.favorites(found)], found

    for path in ("/work/p.qgz", *(("/work/d.qgz",) if then else ())):
        options, settings, favorites, found = kept(path)
        if first == "/work/b.qgz" and "roads" in layers:
            whole, exporting = "trees" not in layers or "rivers" in layers, computer.config["CURRENT_PROJECT"]["EXPORTING"]
            assert sorted(settings) == (["rivers", "roads"] if whole else ["roads"])
            assert favorites == ["by its id", "by its name", *(["of another"] if whole else []), "of no layer"]
            assert options is (whole or "roads" in exported) and exporting["STYLES_TO_EXPORT"] == "SLD"
            assert exporting["LAYERS_TO_EXPORT"] == [one for one in exported if whole or one == "roads"]
            assert computer.config["CURRENT_PROJECT"]["OPTIONS"] == {"kept": 1}
            assert (found == place) is (path == "/work/p.qgz")
        else:  # another one, that has none of its layers, is known, or is new
            assert (settings, favorites) == ([], []) and found != place


def test_a_copy_made_before_the_other_project_was_saved_there_has_all_of_it(computer, qgis, known):
    """The project on screen is gone through first."""
    place = known("/work/p.qgz")
    computer.sql("INSERT INTO fm_project_layers_properties VALUES ('v2-more', datetime(), ?, 'rivers', 'filtering', "
                 "'buffer', 'of the rivers')", (place,))
    goes_through(qgis, ("/work/p.qgz", "save /work/d.qgz", "/work/b.qgz"))
    qgis.layers = ("roads", "trees")
    qgis.saves("/work/p.qgz")
    qgis.opens()
    assert sorted(computer.held(computer.opens("/work/d.qgz").project_uuid)[1]) == ["of p", "of the rivers"]
    assert computer.held(place)[1] == ["of p"]


# --- and the third one -----------------------------------------------------------------------------------------------

TIMES = 60


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("first", ("/work/a.qgz", "new"))
@pytest.mark.parametrize("repair", ("p_old", "colleague", "another project, then p_old"))
def test_written_over_by_mistake_then_repaired_it_keeps_what_is_kept_of_it(computer, qgis, known, place, first, repair):
    known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, (first, f"save {place}", *(("new", f"save {place}") if "another" in repair else ())))
    if repair == "colleague":
        goes_through(qgis, ("new", f"save {place}"))
        qgis.disk[place] += 1
        qgis.reads(place)
    else:  # a copy FilterMate never saw, with its layers
        goes_through(qgis, ("/work/p_old.qgz", f"save {place}"))
    assert known.stays()


def test_a_translation_written_over_by_mistake_then_made_again_keeps_what_is_kept_of_it(computer, qgis, known):
    known("/work/town_fr.qgs")
    goes_through(qgis, ("new", "save /work/town_fr.qgs", "translated /work/town.qgs /work/town_fr.qgs"))
    assert known.stays()


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("first, held", (("/work/a.qgz", ["of a", "of a"]), ("new", [])))
@pytest.mark.parametrize("then", ((), ("save /work/d.qgz",)))
def test_a_copy_opened_again_and_saved_is_still_one(computer, qgis, known, place, first, held, then):
    """Ctrl+S: nobody else wrote it."""
    known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, (first, f"save {place}", place, f"save {place}", *then))
    qgis.opens()
    assert held_by_name(computer, place) == held
    assert not then or held_by_name(computer, "/work/d.qgz") == held


def test_a_copy_saved_back_on_its_first_file_leaves_it_as_it_was(computer, qgis, known):
    known("/work/a.qgz", "of a")
    known("/work/p.qgz")
    goes_through(qgis, ("/work/p.qgz", "save /work/a.qgz", "/work/a.qgz", "save /work/a.qgz", "save /work/p.qgz"))
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("first", ("/work/a.qgz", "new"))
@pytest.mark.parametrize("meanwhile", (True, False))
def test_refused_then_saved_elsewhere_it_is_not_waited_for_any_more(computer, qgis, known, place, first, meanwhile):
    """What a colleague writes there after is no save of this window."""
    known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, (first,))
    qgis.saves(place, written=False, meanwhile=meanwhile, turned=False)
    qgis.saves("/work/c.qgz")
    qgis.disk[place] += 1
    qgis.reads(place)
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("first", ("/work/a.qgz", "new"))
def test_refused_then_written_by_a_colleague_then_saved_elsewhere(computer, qgis, known, place, first):
    """The other save clears the error that said it was refused."""
    known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, (first,))
    qgis.saves(place, written=False, meanwhile=True, turned=False)
    qgis.disk[place] += 1
    goes_through(qgis, ("save /work/c.qgz", place))
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("place_known", (True, False))
@pytest.mark.parametrize("then", ("save /work/c.qgz", "refused /work/c.qgz"))
def test_written_as_the_event_loop_turned_then_saved_elsewhere_it_is_a_copy(
        computer, qgis, known, place, place_known, then):
    known("/work/a.qgz", "of a")
    if place_known:
        known(place)
    qgis.reads("/work/a.qgz")
    qgis.saves(place, meanwhile=True, turned=False)
    goes_through(qgis, (then,))
    qgis.opens()
    assert held_by_name(computer, place) == ["of a", "of a"]


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("closed", (True, False, "said once, before QGIS 4.0"))
def test_filtermate_opened_as_qgis_still_writes_leaves_what_is_kept(computer, qgis, known, place, closed):
    """By a click while the event loop turns: whether it will be written is not known. Nor once the project is closed:
    what a colleague writes there after is his."""
    known("/work/a.qgz", "of a")
    known(place)
    qgis.reads("/work/a.qgz")
    qgis.named(place)
    qgis.projectSaved.emit()
    qgis.turn()
    if closed:
        if closed is True:
            qgis.news()
        else:
            qgis.path = ""
            qgis.cleared.emit()
        qgis.disk[place] += 1
        qgis.reads(place)
    assert known.stays()


def test_saved_twice_in_the_second_a_database_tells_then_elsewhere_it_is_not_waited_for(computer, qgis, known):
    """What a colleague writes there after is no save of this window."""
    town = DATABASE + "town"
    known("/work/a.qgz", "of a")
    known(town)
    goes_through(qgis, ("/work/a.qgz", f"save {town}"))
    qgis.saves(town, written=False, turned=False)  # written, with the same date
    qgis.said = ""
    qgis.turn()
    qgis.saves("/work/c.qgz")
    qgis.disk[town] += 1
    qgis.news()
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
def test_filtermate_opened_as_qgis_still_writes_has_nothing_to_give(computer, qgis, known, place):
    """The file there may be a project FilterMate never saw."""
    known("/work/a.qgz", "of a")
    qgis.disk[place] = 1
    qgis.reads("/work/a.qgz")
    qgis.named(place)
    qgis.projectSaved.emit()
    qgis.opens()
    assert held_by_name(computer, place) == []


def test_a_backup_saved_in_its_place_by_a_script_is_the_project(computer, qgis, known):
    """Up to QGIS 3.40, QgsProject.write(path) does not say the name changed."""
    known("/work/p.qgs~", "of the backup")
    known("/work/p.qgs")
    qgis.reads("/work/p.qgs~")
    qgis.path = "/work/p.qgs"
    qgis.disk["/work/p.qgs"] += 1
    qgis.projectSaved.emit()
    qgis.turn()
    assert known.stays()


@pytest.mark.parametrize("then", ((), ("/work/c.qgz",)))
def test_a_copy_written_aside_that_the_user_opens_is_one_of_his_own(computer, qgis, known, then):
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", "aside /work/aside.qgz", "/work/aside.qgz", *then))
    qgis.opens()
    assert held_by_name(computer, "/work/aside.qgz") == ["of a", "of a"]


@pytest.mark.parametrize("said", (False, True))
def test_a_new_project_saved_over_a_file_qgis_could_not_read_has_nothing_of_it(computer, qgis, known, said):
    known("/work/p.qgz")
    not_read(qgis, "/work/p.qgz", said)
    qgis.news()  # « New project »: it is not that of the file any more
    qgis.dirty = True
    goes_through(qgis, ("save /work/p.qgz",))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgz") == []


@pytest.mark.parametrize("place_known", (True, False))
def test_a_storage_that_does_not_say_when_it_was_written(computer, qgis, known, monkeypatch, place_known):
    """Someone else may have written there: what is kept of it stays."""
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    stamp, place = identity._stamp, "cloud://server/town"
    monkeypatch.setattr(identity, "_stamp", lambda saved: identity.UNTOLD if saved.file_name == place else stamp(saved))
    known("/work/a.qgz", "of a")
    if place_known:
        known(place)
    goes_through(qgis, ("/work/a.qgz", f"save {place}"))
    qgis.opens()
    assert held_by_name(computer, place) == (["of p", "of p"] if place_known else ["of a", "of a"])


def test_the_favorites_the_file_on_screen_holds_are_not_those_of_another_copy(computer, qgis, known):
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz", "save /work/c.qgz"))
    qgis.opens(["f of c"])
    held = dict(computer.sql("SELECT project_name, file_ids FROM fm_favorites_project_files "
                             "JOIN fm_projects ON project_id = project_uuid"))
    assert held == {"b.qgz": "[]", "c.qgz": '["f of c"]'}


@pytest.mark.parametrize("place, back", (("/work/p.qgz", "colleague"), ("/work/p.qgs", "colleague"),
                                         ("/work/p.qgs", "backup")))
def test_what_was_copied_before_it_was_put_back_is_still_a_copy(computer, qgis, known, place, back):
    known("/work/a.qgz", "of a")
    p = known(place)
    goes_through(qgis, ("/work/a.qgz", f"save {place}", place, "save /work/y.qgz"))
    if back == "backup":
        goes_through(qgis, (place + "~", f"name {place}", f"save {place}"))
    else:
        qgis.disk[place] += 1
        qgis.reads(place)
    assert qgis.opens()[1] == p and held_by_name(computer, place) == ["of p", "of p"]
    assert held_by_name(computer, "/work/y.qgz") == ["of a", "of a"]


def test_the_projects_of_a_storage_nothing_is_known_of_are_not_one(computer):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    one, other = (identity.ProjectFile(name, uri, uri) for name, uri in (
        ("1", "cloud://server/projects?id=1"), ("2", "cloud://server/projects?id=2")))
    assert not identity._same_place(one, other) and identity._same_place(one, one)
    assert not identity._same_place(one, other._replace(on_disk=True)) and not identity._same_place(
        identity.ProjectFile("", ""), identity.ProjectFile("", ""))


@pytest.mark.parametrize("place", PLACES)
def test_whatever_is_done_each_file_has_what_is_kept_of_the_project_it_holds(computer, qgis, place):
    """At random: the files are known by their project, « p_old » is one of p FilterMate never saw, « y » another."""
    dice = random.Random(26)
    places = {"a": "/work/a.qgz", "p": place, "p_old": "/work/p_old.qgz", "y": "/work/y.qgz", "q": "/work/q.qgz"}
    words = [f"read {name}" for name in places] + ["new", "save", "save"] + [
        f"save {name}" for name in ("a", "p", "p", "q")] + ["refused p", "refused q", "back p", "back a"]
    if place.endswith(".qgs"):
        words += ["backup p", "backup p"]
    for _time in range(TIMES):
        steps = [dice.choice(words) for _step in range(dice.randint(3, 6))]
        for table in ("fm_projects", "fm_project_layers_properties", "fm_subset_history"):
            computer.sql(f"DELETE FROM {table}")
        computer.sql("DROP TABLE IF EXISTS fm_backups")  # the times start again
        qgis.watch.stop()
        qgis.news()
        qgis.disk.clear()
        qgis.said, qgis.layers = "", ("new",)
        for name in "ap":
            computer.opens(places[name])
            computer.sets(name, name)
        holds = {"a": "a", "p": "p", "p_old": "p_old", "y": "y"}
        qgis.disk.update(dict.fromkeys((places[name] for name in holds), 1))
        qgis.watch = type(qgis.watch)(qgis, qgis.later)
        project, backup = "new", None  # the project on screen, and what the backup of p.qgs holds
        for step in steps:
            word, _space, name = step.partition(" ")
            name = name or next((name for name in places if places[name] == qgis.path), "")
            if word == "new":
                project, qgis.layers = "new", ("new",)
                qgis.news()
                qgis.dirty = True
            elif word == "backup" and backup:  # opened by hand
                project = backup
                qgis.layers = (project[:1] if project != "new" else project,)
                qgis.reads(places["p"] + "~")
                qgis.saves(places["p"])
                backup, holds["p"] = holds["p"], project
            elif word == "backup" or not name or word == "read" and name not in holds:
                continue
            elif word == "read":
                project = holds[name]
                qgis.layers = (project[:1] if project != "new" else project,)
                qgis.reads(places[name])
            elif word == "back" and holds[name] != name:
                holds[name] = name
                qgis.disk[places[name]] += 1
            elif word in ("save", "refused"):
                qgis.saves(places[name], word == "save")
                if word == "save":
                    if name == "p":
                        backup = holds["p"]
                    holds[name] = project
        qgis.opens()
        for name, held in holds.items():
            found = computer.sql(
                "SELECT meta_value FROM fm_project_layers_properties JOIN fm_projects ON fk_project = project_id "
                "WHERE project_name = ? AND meta_value != ''", (computer.name_of(places[name]),))
            found = [row[0] for row in found]
            if held == "p_old" and name != "p" and found:  # it is p: once brought back there, it has its settings
                held = "p"
            expected = {"a": ["a"], "p": ["p"], "p_old": ["p"] if name == "p" else []}.get(held, [])
            assert found == expected, (steps, name, held)


@pytest.mark.parametrize("box", ("", "before", "after"))
@pytest.mark.parametrize("written", (True, False))
@pytest.mark.parametrize("told_first", (True, False, None))
def test_whatever_is_done_with_backups_and_files_aside_too(computer, qgis, told_first, written, box):
    """At random too, with an extension that writes aside, backups looked at, files put back."""
    dice = random.Random(repr((told_first, written, box)))
    places = {"a": "/work/a.qgz", "c": "/work/c.qgs", "p": "/work/p.qgs", "d": "/work/d.qgs"}
    if told_first is not None:
        slot_that_writes_aside(qgis, "/tmp/aside.qgz", told_first, box, written=written)
    for _time in range(TIMES // 2):
        for table in ("fm_projects", "fm_project_layers_properties", "fm_subset_history"):
            computer.sql(f"DELETE FROM {table}")
        computer.sql("DROP TABLE IF EXISTS fm_backups")  # the times start again
        qgis.watch.stop()
        qgis.news()
        qgis.disk.clear()
        qgis.said, qgis.layers = "", ("new",)
        for name in "acp":
            computer.opens(places[name])
            computer.sets(name, name)
        holds, backups, shown, on_screen = {name: name for name in "acp"}, {}, "new", ""
        qgis.disk.update({places[name]: 1 for name in holds})
        qgis.watch, steps = type(qgis.watch)(qgis, qgis.later), []
        for _step in range(dice.randint(3, 9)):
            word = dice.choice(("read", "read", "save", "save", "save", "again", "refused", "new", "back", "backup",
                                "backup", "look", "by hand"))
            name = on_screen if word == "again" else dice.choice("acpppd")
            if (word == "read" and name not in holds or word in ("backup", "look", "by hand") and name not in backups
                    or word == "again" and not name or word == "back" and name == "d"):
                continue
            steps.append((word, name))
            if word == "new":
                shown, on_screen, qgis.layers = "new", "", ("new",)
                qgis.news()
                qgis.dirty = True
            elif word == "back":
                holds[name] = name
                qgis.disk[places[name]] += 1
            elif word == "refused":
                qgis.saves(places[name], False)
                on_screen = name
            else:
                if word in ("read", "backup", "look", "by hand"):
                    shown, on_screen = (holds if word == "read" else backups)[name], name
                    qgis.layers = (shown,)
                    qgis.reads(places[name] + ("~" if word != "read" else ""))
                    if word == "by hand":  # its name stays; the next save says where it goes
                        on_screen = ""
                    else:
                        qgis.named(places[name])
                if word in ("save", "again", "backup"):
                    if places[name].endswith(".qgs") and name in holds:
                        backups[name] = holds[name]
                    qgis.saves(places[name])
                    holds[name], on_screen = shown, name
        qgis.opens()
        for name, held in holds.items():
            found = [row[0] for row in computer.sql(
                "SELECT meta_value FROM fm_project_layers_properties JOIN fm_projects ON fk_project = project_id "
                "WHERE project_name = ? AND meta_value != ''", (computer.name_of(places[name]),))]
            assert found == ([held] if held != "new" else []), (steps, name, held)
        for name, held in backups.items():  # opened by hand then: what is kept of the project it holds, or nothing
            manager = computer.manager
            manager._project, manager._project_uuid, qgis.layers = Project(places[name] + "~"), None, (held,)
            manager._project.mapLayers = qgis.mapLayers
            manager.follow_backup()
            found = computer.held(computer.opens(places[name] + "~").project_uuid)[1]
            assert found in ([held], []), (steps, name + "~", held)


@pytest.mark.parametrize("known_first", (False, True))
@pytest.mark.parametrize("place", ("/work/p.qgz", "/work/p.qgs"))
def test_a_file_someone_else_wrote_since_keeps_what_is_kept_of_it(computer, qgis, known, place, known_first):
    """Written over by mistake, then put back by the user, or saved by a colleague."""
    if known_first:
        known("/work/a.qgz", "of a")
    known(place)
    goes_through(qgis, ("/work/a.qgz" if known_first else "new", f"save {place}", "new"))
    qgis.disk[place] += 1
    qgis.reads(place)
    assert known.stays()


def test_a_copy_someone_else_wrote_since_is_one_when_nothing_is_kept_of_it(computer, qgis, known):
    known("/work/a.qgz", "of a")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz"))
    qgis.disk["/work/b.qgz"] += 1
    qgis.reads("/work/b.qgz")
    followed, copy = qgis.opens()
    assert followed and computer.held(copy)[0] == "of a"


@pytest.mark.parametrize("known_first", (False, True))
@pytest.mark.parametrize("since", ("changed", "aside /tmp/aside.qgz", "aside /tmp/aside.qgs"))
def test_a_refused_save_leaves_what_is_kept_whatever_comes_after(computer, qgis, known, known_first, since):
    if known_first:
        known("/work/a.qgz", "of a")
    known("/work/p.qgz")
    goes_through(qgis, ("/work/a.qgz", "refused /work/p.qgz"))
    if since == "changed":  # by the colleague who had it open
        qgis.disk["/work/p.qgz"] += 1
        qgis.reads("/work/p.qgz")
    else:
        goes_through(qgis, (since,))
        assert qgis.path == "/work/p.qgz"
    assert known.stays()


@pytest.mark.parametrize("first", ("/work/a.qgz", "new"))
@pytest.mark.parametrize("place", ("/work/p.qgz", DATABASE + "town"))
@pytest.mark.parametrize("read", (True, False))
def test_the_event_loop_may_turn_as_qgis_writes(computer, qgis, known, first, place, read):
    """QGIS asks for a password, or another extension something as it says the project saved: not written yet."""
    known(place)
    goes_through(qgis, (first,))
    qgis.saves(place, written=False, meanwhile=True)
    if read:
        qgis.reads(place)
    assert known.stays()


@pytest.mark.parametrize("place", ("/work/p.qgz", "/work/p.qgs", DATABASE + "town"))
@pytest.mark.parametrize("meanwhile", (False, True))
def test_a_project_saved_as_qgis_asks_before_it_opens_another(computer, qgis, known, place, meanwhile):
    """QgisApp::openProject: « Save? », then the other one is read in the same turn of the event loop."""
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known(place)
    for first, held in (("new", []), ("/work/a.qgz", ["of a"])):
        goes_through(qgis, (first,))
        qgis.saves(place, turned=False, meanwhile=meanwhile)
        qgis.reads("/work/c.qgz")
        watch, qgis.watch = qgis.watch, None
        copies = watch.stop()
        manager = computer.manager
        manager._bound_file = None
        written = [saved.name for _first, saved in manager.follow_saved_before(copies)]
        assert written == [copies[0].saved.name, *(("p.qgs~",) if place.endswith(".qgs") else ())]  # its backup
        assert computer.held(computer.opens(place).project_uuid)[1] == held
        identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
        qgis.watch = identity.SavedBeforeOpening(qgis, qgis.later)


@pytest.mark.parametrize("layers, stays", ((("roads", "rivers"), True), (("rivers",), False), ((), False)))
def test_a_project_never_seen_and_the_one_it_was_written_over_may_be_one(computer, qgis, known, layers, stays):
    """A layer of both says so."""
    p = known("/work/p.qgz")
    qgis.layers = layers
    goes_through(qgis, ("/work/unseen.qgz", "save /work/p.qgz"))
    _followed, now = qgis.opens()
    assert (now == p) is stays


def test_with_no_layer_to_tell_what_is_kept_stays(computer, qgis, known):
    p = known("/work/p.qgz")
    computer.sql("DELETE FROM fm_project_layers_properties")
    qgis.layers = ("rivers",)
    goes_through(qgis, ("/work/unseen.qgz", "save /work/p.qgz"))
    assert qgis.opens()[1] == p


def test_a_copy_that_is_no_more_is_left(computer, qgis):
    computer.opens("/work/a.qgz")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz", "/work/c.qgz"))
    del qgis.disk["/work/b.qgz"]
    qgis.opens()
    assert computer.projects() == ["/work/a.qgz", "/work/c.qgz"]


@pytest.mark.parametrize("since", (
    ("save /tmp/aside.qgz", "name /work/b.qgz"),  # written aside by another extension, and named back a while after
    ("aside /tmp/aside.qgz",),
    ("/work/b.qgz",),  # « Revert »
    ("/work/c.qgz", "/work/b.qgz"),  # another project meanwhile
    ("/work/b.qgz", "save /work/b.qgz")))
def test_a_copy_stays_one_whatever_is_done_before_filtermate_is_opened(computer, qgis, since):
    computer.opens("/work/a.qgz")
    computer.sets("one")
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    goes_through(qgis, since)
    followed, copy = qgis.opens()
    assert followed and computer.held(copy)[0] == "one"


def test_a_save_qgis_could_not_do_over_a_known_project_leaves_it_its_settings(computer, qgis):
    """25/12/2026 (second review): said saved, not written, then opened: it is the project that was there."""
    computer.opens("/work/b.qgz")
    computer.sets("of b")
    computer.opens("/work/a.qgz")
    computer.sets("of a")
    qgis.disk["/work/b.qgz"] = 1
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz", written=False)
    qgis.reads("/work/b.qgz")
    followed, b = qgis.opens()
    assert not followed and computer.held(b)[0] == "of b"


def test_a_copy_written_over_by_another_project_is_a_copy_of_that_one(computer, qgis):
    for path in ("/work/a.qgz", "/work/c.qgz"):
        computer.opens(path)
        computer.sets(path[6])
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    qgis.reads("/work/c.qgz")
    qgis.saves("/work/b.qgz")
    assert computer.held(qgis.opens()[1])[0] == "c"


@pytest.mark.parametrize("steps, held", (
    ((True, False), "of a"),  # written, then not a second time: it holds the copy all the same
    ((False, True), "of a"),
    ((False, False), "of b")))
def test_the_file_holds_the_copy_once_written(computer, qgis, steps, held):
    computer.opens("/work/b.qgz")
    computer.sets("of b")
    computer.opens("/work/a.qgz")
    computer.sets("of a")
    qgis.disk["/work/b.qgz"] = 1
    qgis.reads("/work/a.qgz")
    for written in steps:
        qgis.saves("/work/b.qgz", written)
    qgis.reads("/work/b.qgz")
    assert computer.held(qgis.opens()[1])[0] == held


@pytest.mark.parametrize("place", ("/work/b.qgz", "/work/b.qgs", DATABASE + "town"))
@pytest.mark.parametrize("known", (False, True))
@pytest.mark.parametrize("written", (True, False))
def test_read_again_it_is_a_copy_when_qgis_could_write_it(computer, qgis, place, known, written):
    """2026-12-26: a project stored in a database, read again, was one never seen. QGIS says why it could not be written."""
    if known:
        computer.opens(place)
        computer.sets("of b")
        qgis.disk[place] = 1
    computer.opens("/work/a.qgz")
    computer.sets("of a")
    qgis.reads("/work/a.qgz")
    if place.endswith(".qgs") and not written:
        return  # QGIS does not say it saved
    qgis.saves(place, written)
    if known or written:
        qgis.reads(place)
    computer.config = {"CURRENT_PROJECT": {}}
    held = computer.held(qgis.opens()[1])[0]
    if known or written:
        assert held == ("of a" if written else "of b")


def test_an_extension_unloaded_hears_nothing(qgis):
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz", turned=False)
    (copy,) = qgis.watch.stop()
    assert copy.after and copy.kept  # written by now, though the event loop did not turn
    qgis.turn()
    assert qgis.watch.stop() == []
    identity = type(qgis.watch).__init__.__globals__
    watch = qgis.watch = identity["SavedBeforeOpening"](qgis, qgis.later)
    qgis.saves("/work/c.qgz", turned=False)
    watch.stop()
    gone, qgis.watch, watch = weakref.ref(watch), None, None
    assert qgis.turns and gone() is None  # with the extension, whatever it waited for
    qgis.turn()


def test_a_project_stored_in_a_database_and_still_on_screen_is_a_copy(computer, qgis):
    computer.opens("/work/a.qgz")
    computer.sets("one")
    qgis.reads("/work/a.qgz")
    qgis.saves(DATABASE + "town")
    assert computer.held(qgis.opens()[1])[0] == "one"


@pytest.mark.parametrize("table, column", (
    ("fm_projects", "project_id"), ("fm_project_layers_properties", "fk_project")))
@pytest.mark.parametrize("seconds, held", ((60, "of b"), (0, "of a"), (-60, "of a")))
@pytest.mark.parametrize("first", ("/work/a.qgz", ""))
def test_what_the_copy_was_given_since_in_another_window_stays(computer, qgis, table, column, seconds, held, first):
    b = computer.opens("/work/b.qgz").project_uuid
    computer.sets("of b")
    computer.opens("/work/a.qgz")
    computer.sets("of a")
    computer.sql("UPDATE fm_projects SET _updated_at = '2020-01-01 00:00:00'")
    computer.sql("UPDATE fm_project_layers_properties SET _updated_at = '2020-01-01 00:00:00'")
    qgis.reads(first)
    qgis.saves("/work/b.qgz")
    since = int(qgis.watch._copies[-1].since)
    computer.sql(f"UPDATE {table} SET _updated_at = datetime(?, 'unixepoch') WHERE {column} = ?", (since + seconds, b))
    computer.config = {"CURRENT_PROJECT": {}}
    followed, now = qgis.opens()
    held = None if held == "of a" and not first else held  # a new one has nothing
    assert computer.held(now)[0] == held and followed == (held != "of b")


def test_a_copy_saved_again_is_one_since_its_first_save(computer, qgis, monkeypatch):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    clock = iter((100.0, 200.0, 300.0))
    monkeypatch.setattr(identity, "time", SimpleNamespace(time=lambda: next(clock)))  # its own: logging reads time.time
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz", written=False)
    qgis.saves("/work/b.qgz")
    qgis.saves("/work/b.qgz")
    (copy,) = qgis.watch.stop()
    assert copy.since == 200.0 and copy.after  # the first one written


def test_a_project_of_a_database_is_told_from_the_one_written_over_it(computer, monkeypatch):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    saved, stored = identity.ProjectFile("town", "", DATABASE + "town"), {}

    class Storage:
        def readProjectStorageMetadata(self, uri):
            return uri in stored, SimpleNamespace(lastModified=SimpleNamespace(toMSecsSinceEpoch=lambda: stored[uri]))

    registry = SimpleNamespace(projectStorageFromUri=lambda uri: Storage() if uri.startswith("postgresql:") else None)
    core = SimpleNamespace(QgsApplication=SimpleNamespace(projectStorageRegistry=lambda: registry))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    assert identity._stamp(saved) == ()
    stored[saved.file_name] = 5
    assert identity._stamp(saved) == (5,)
    assert identity._stamp(saved._replace(file_name="other:town")) == identity.UNTOLD  # one that does not say


def test_a_file_is_told_from_the_one_written_over_it(computer, tmp_path):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    path = tmp_path / "b.qgz"
    saved = identity.ProjectFile("b.qgz", str(tmp_path), str(path), True)
    assert identity._stamp(saved) == ()
    path.write_text("one")
    first = identity._stamp(saved)
    assert first == identity._stamp(saved) != ()
    path.write_text("another")
    assert identity._stamp(saved) not in ((), first)


@pytest.mark.parametrize("ids", ("not json", '{"f1": 1}', "3", "", None))
def test_ids_that_cannot_be_read_do_not_stop_the_copy(computer, qgis, ids):
    first = computer.opens("/work/a.qgz").project_uuid
    computer.sets("one")
    computer.sql("INSERT INTO fm_favorites_project_files VALUES (?, ?, datetime())", (first, ids))
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    followed, copy = qgis.opens(["f1"])
    assert followed and computer.held(copy)[0] == "one"
    ((known,),) = computer.sql("SELECT file_ids FROM fm_favorites_project_files WHERE project_uuid = ?", (copy,))
    assert known == '["f1"]'


def test_a_favorite_removed_on_another_computer_does_not_come_back_with_the_copy(computer, qgis):
    """The first file, opened here, would lose it: the copy does too."""
    first = computer.opens("/work/a.qgz").project_uuid
    computer.favorite("f1", "Near the river")
    computer.favorite("f2", "Removed there since")
    computer.favorite("f3", "Made here, not saved")
    computer.sql("INSERT INTO fm_favorites_project_files VALUES (?, ?, datetime())", (first, '["f1", "f2"]'))
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    _followed, copy = qgis.opens(["f1"])
    ((known,),) = computer.sql("SELECT file_ids FROM fm_favorites_project_files WHERE project_uuid = ?", (copy,))
    favorites = importlib.import_module(computer.module.__name__.rsplit(".adapters", 1)[0] + ".core.domain.project_favorites")
    local = [{"id": row[0], "name": row[1]} for row in computer.sql(
        "SELECT id, name FROM fm_favorites WHERE project_uuid = ? ORDER BY rowid", (copy,))]
    stored, had = favorites.with_own_ids(copy, local, [{"id": "f1", "name": "Near the river"}], json.loads(known))
    assert [row["name"] for row in favorites.reconcile(local, stored, True, had)] == [
        "Near the river", "Made here, not saved"]


def test_a_first_file_filtermate_never_opened_gives_nothing(computer, qgis):
    computer.opens("/work/other.qgz")
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    followed, copy = qgis.opens()
    assert followed and computer.projects() == ["/work/b.qgz", "/work/other.qgz"] and computer.held(copy)[1:] == ([], [])


def test_a_database_that_refuses_leaves_the_project_written_over_as_it_was(computer, qgis):
    computer.opens("/work/b.qgz")
    computer.sets("of b")
    computer.sql("CREATE TRIGGER refuses BEFORE DELETE ON fm_projects BEGIN SELECT RAISE(ABORT, 'locked'); END")
    before = computer.all_rows()
    qgis.saves("/work/b.qgz")
    (copy,) = qgis.watch.stop()
    manager = computer.manager
    manager._bound_file = None
    assert not manager.follow_saved_before([copy]) and computer.all_rows() == before


def test_a_database_not_made_yet_or_a_project_bound_is_left(computer, qgis, tmp_path):
    manager = computer.opens("/work/a.qgz")
    goes_through(qgis, ("/work/a.qgz", "save /work/b.qgz"))
    copies = qgis.watch.stop()
    assert copies and not manager.follow_saved_before(copies) and manager.project_uuid  # bound already
    manager._bound_file = None
    assert not manager.follow_saved_before([])
    computer.sql("ALTER TABLE fm_projects RENAME TO of_another_time")
    assert not manager.follow_saved_before(copies)
    computer.sql("ALTER TABLE of_another_time RENAME TO fm_projects")
    manager._db_file_path = str(tmp_path / "none.sqlite")
    assert not manager.follow_saved_before(copies) and not (tmp_path / "none.sqlite").exists()
    manager._db_file_path = computer.path
    assert manager.follow_saved_before(copies) == [(copy.first, copy.saved) for copy in copies]
