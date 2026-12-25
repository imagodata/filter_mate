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
import sqlite3

import pytest

from tests.unit.adapters.test_database_manager_unsaved_project import DATABASE, Project, Variables
from tests.unit.adapters.test_purge_stale_projects import _DDL, _load_database_manager

pytestmark = pytest.mark.unit

_FAVORITES = """
CREATE TABLE fm_favorites (id TEXT PRIMARY KEY, project_uuid TEXT NOT NULL, name TEXT, use_count INTEGER);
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

    def saves_as(self, path, told=True, favorite_ids=()):
        """What QGIS says of a save under another name (3.28 does not), then what FilterMateApp does."""
        self.manager._project.path = path
        if told:
            self.manager.save_project_variables(self.config)  # fileNameChanged
        return self.manager.follow_saved_file(self.manager.project_file(), self.config, favorite_ids)

    def favorite(self, favorite_id, name, used=0):
        self.sql("INSERT INTO fm_favorites VALUES (?, ?, ?, ?)", (favorite_id, self.manager.project_uuid, name, used))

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
    """QGIS with FilterMate not opened yet: what it says of its project, and what FilterMate then opens on."""
    project = Project("")
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    disk = project.disk = {}  # how many times each file was written
    monkeypatch.setattr(identity, "_on_disk_now", lambda saved: (disk[saved.file_name],) if saved.file_name in disk
                        else ())
    project.cleared, project.readProject, project.projectSaved = Signal(), Signal(), Signal()
    project.fileNameChanged = Signal()

    def named(path):
        project.path = path
        project.fileNameChanged.emit()

    def reads(path):
        project.path = ""
        project.cleared.emit()
        project.path = path
        project.readProject.emit()

    def saves(path, written=True):
        """QGIS says a .qgz saved before it is on the disk, and when it cannot be."""
        zipped, times = path.endswith(".qgz"), disk.get(path, 0) + 1
        if written and not zipped:
            disk[path] = times
        named(path)
        project.projectSaved.emit()
        if written and zipped:
            disk[path] = times

    def opens(favorite_ids=()):
        """``FilterMateApp._follow_saved_before``, then the project bound."""
        before = project.watch.stop()
        manager = computer.module.DatabaseManager.__new__(computer.module.DatabaseManager)
        manager._project, manager._project_uuid, manager._bound_file = Project(project.path), None, None
        manager._db_file_path, manager.get_connection = computer.path, lambda: sqlite3.connect(
            computer.path, isolation_level=None)
        followed = manager.follow_saved_before(*before, favorite_ids) if before else None
        assert manager._project_uuid is None and manager.bound_file is None  # bound as any project, after this
        return followed, computer.opens(project.path).project_uuid

    project.reads, project.saves, project.opens, project.named = reads, saves, opens, named
    project.watch = identity.SavedBeforeOpening(project)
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
    assert computer.held(qgis.opens()[1])[0] == "one" and computer.projects() == ["/work/a.qgz", "/work/c.qgz"]


@pytest.mark.parametrize("steps", (
    ("/work/a.qgz",),  # read, not saved
    ("/work/a.qgz", "save /work/a.qgz"),
    ("/work/a.qgz", "save /tmp/aside.qgz", "save /work/a.qgz"),  # written aside, named back
    ("/work/a.qgz", "save /work/b.qgz", "/work/a.qgz"),  # read again since
    ("/work/a.qgz", "new", "save /work/b.qgz"),  # another project, new, saved for the first time
    ("/work/a.qgz", "name ", "save /work/b.qgz"),  # a template: read under its name, which QGIS takes off
    ("/work/a.qgz", "save /work/b.qgz", "new", "save /work/b.qgz"),  # the copy written over by a new project
    ("", "save /work/a.qgz", "save /work/b.qgz"),  # nothing was known of it under its first name either
    ("/work/a.qgz", "save /work/b.qgz", "/work/c.qgz"),  # another one is on screen
    ("", "save /work/a.qgz")))  # saved for the first time
def test_a_project_that_is_no_copy_opens_as_it_is(qgis, steps):
    for step in steps:
        if step == "new":  # QGIS says nothing else of a new project
            qgis.path = ""
            qgis.cleared.emit()
        elif step.startswith("save "):
            qgis.saves(step[5:])
        elif step.startswith("name "):
            qgis.named(step[5:])
        else:
            qgis.reads(step)
    assert qgis.watch.stop() is None
    assert [len(signal.slots) for signal in (
        qgis.cleared, qgis.readProject, qgis.projectSaved, qgis.fileNameChanged)] == [0, 0, 0, 0]
    assert qgis.watch.stop() is None  # asked again: nothing to let go


@pytest.mark.parametrize("since", (
    ("save /tmp/aside.qgz", "name /work/b.qgz"),  # written aside by another extension, and named back
    ("/work/b.qgz",),  # « Revert »
    ("/work/c.qgz", "/work/b.qgz"),  # another project meanwhile
    ("/work/b.qgz", "save /work/b.qgz")))
def test_a_copy_stays_one_whatever_is_done_before_filtermate_is_opened(computer, qgis, since):
    computer.opens("/work/a.qgz")
    computer.sets("one")
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    for step in since:
        {"save": qgis.saves, "name": qgis.named}[step[:4]](step[5:]) if " " in step else qgis.reads(step)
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
    assert followed is None and computer.held(b)[0] == "of b"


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


@pytest.mark.parametrize("place, copied", (("/work/b.qgs", True), (DATABASE + "town", False)))
def test_read_again_a_qgs_is_a_copy_and_a_project_of_a_database_one_never_seen(computer, qgis, place, copied):
    """A .qgs is written when QGIS says so; of a project stored in a database, nothing says it was."""
    computer.opens("/work/a.qgz")
    computer.sets("one")
    qgis.reads("/work/a.qgz")
    qgis.saves(place)
    qgis.reads(place)
    assert (computer.held(qgis.opens()[1])[0] == "one") is copied


def test_a_project_stored_in_a_database_and_still_on_screen_is_a_copy(computer, qgis):
    computer.opens("/work/a.qgz")
    computer.sets("one")
    qgis.reads("/work/a.qgz")
    qgis.saves(DATABASE + "town")
    assert computer.held(qgis.opens()[1])[0] == "one"


@pytest.mark.parametrize("table, column", (
    ("fm_projects", "project_id"), ("fm_project_layers_properties", "fk_project")))
@pytest.mark.parametrize("seconds, held", ((60, "of b"), (0, "of a"), (-60, "of a")))
def test_what_the_copy_was_given_since_in_another_window_stays(computer, qgis, table, column, seconds, held):
    b = computer.opens("/work/b.qgz").project_uuid
    computer.sets("of b")
    computer.opens("/work/a.qgz")
    computer.sets("of a")
    computer.sql("UPDATE fm_projects SET _updated_at = '2020-01-01 00:00:00'")
    computer.sql("UPDATE fm_project_layers_properties SET _updated_at = '2020-01-01 00:00:00'")
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz")
    since = int(qgis.watch._copies[("b.qgz", "/work")].since)
    computer.sql(f"UPDATE {table} SET _updated_at = datetime(?, 'unixepoch') WHERE {column} = ?", (since + seconds, b))
    followed, now = qgis.opens()
    assert computer.held(now)[0] == held and followed == (held == "of a")


def test_a_copy_saved_again_is_one_since_its_first_save(computer, qgis, monkeypatch):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    clock = iter((100.0, 200.0, 300.0))
    monkeypatch.setattr(identity.time, "time", lambda: next(clock))
    qgis.reads("/work/a.qgz")
    qgis.saves("/work/b.qgz", written=False)
    qgis.saves("/work/b.qgz")
    qgis.saves("/work/b.qgz")
    assert qgis.watch.stop()[2] == 200.0  # the first one written


def test_a_file_is_told_from_the_one_written_over_it(computer, tmp_path):
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    path = tmp_path / "b.qgz"
    saved = identity.ProjectFile("b.qgz", str(tmp_path), str(path), True)
    assert identity._on_disk_now(saved) == ()
    path.write_text("one")
    first = identity._on_disk_now(saved)
    assert first == identity._on_disk_now(saved) != ()
    path.write_text("another")
    assert identity._on_disk_now(saved) not in ((), first)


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
    followed, _copy = qgis.opens()
    assert followed is False and computer.projects() == ["/work/b.qgz", "/work/other.qgz"]


def test_a_database_not_made_yet_or_a_project_bound_is_left(computer, tmp_path):
    manager = computer.opens("/work/a.qgz")
    a, b = manager.bound_file, manager.bound_file._replace(name="b.qgz")
    assert not manager.follow_saved_before(a, b) and manager.project_uuid  # bound already
    manager._bound_file = None
    computer.sql("DROP TABLE fm_projects")
    assert not manager.follow_saved_before(a, b)
    manager._db_file_path = str(tmp_path / "none.sqlite")
    assert not manager.follow_saved_before(a, b) and not (tmp_path / "none.sqlite").exists()
