# -*- coding: utf-8 -*-
"""
2026-12-26: the backup QGIS keeps beside a .qgs (X.qgs~), opened by hand with FilterMate open.

It was a project never seen. Saved as X.qgs, to put it back, it took the place of what FilterMate kept of X: nothing
was left of the settings of the layers, the history, the favorites made here, the lines ticked in EXPORTING. And a
project written over by mistake had lost them at once, though QGIS keeps it in the backup.

``DatabaseManager.follow_backup``: the backup starts with what is kept of its file. ``follow_saved_file``: what is kept
of a project written over goes to the backup, that holds it.

The files are real ones, written as QGIS does (the backup has the time of the file). ``desk.later()`` is a minute.
"""
import importlib
import os
import random
import shutil
from types import SimpleNamespace

import pytest

from tests.unit.adapters.test_database_manager_saved_as import (  # noqa: F401 - computer, qgis, known: fixtures
    DATABASE, Computer, computer, goes_through, held_by_name, known, qgis)
from tests.unit.adapters.test_database_manager_unsaved_project import Project

pytestmark = pytest.mark.unit

TIMES = 60  # of the test at random
NOTHING = (None, [], [])
CLOCKS = (("fm_projects", "_updated_at"), ("fm_project_layers_properties", "_updated_at"),
          ("fm_subset_history", "_updated_at"), ("fm_favorites", "updated_at"))


def _layer(name):
    found = SimpleNamespace(name=lambda: name, isValid=lambda: True, wkbType=None)
    if name == "tiles":  # vector tiles have none
        del found.wkbType
    return found


class Desk:
    """QGIS with FilterMate open: what FilterMateApp asks of the database as projects are opened and saved."""

    def __init__(self, computer, folder):  # noqa: F811 - the fixture
        self.computer, self.folder = computer, folder
        self.holds = {}  # {file: the layers of the project in it}
        self.computer.opens("")
        self.manager, self.layers = computer.manager, ()

    def path(self, name):
        return f"{self.folder}/{name}"

    def _project(self, path, layers):
        self.manager._project = project = Project(path)
        project.mapLayers = lambda: {one: _layer(one) for one in layers}
        self.layers = layers

    def reads(self, name, layers=None, favorite_ids=()):
        """What it has once bound; ``layers``: a file put there, that QGIS did not write now."""
        if layers is not None:
            self.holds[name] = layers
            (self.folder / name).write_text(" ".join(layers))
        self.manager._project_uuid = None  # unbind_project
        self._project(self.path(name) if name else "", self.holds.get(name, ()))
        self.followed = self.manager.follow_backup(favorite_ids)
        self.computer.config = {"CURRENT_PROJECT": {}}
        _ok, self.computer.config = self.manager.initialize_database(self.computer.config)
        return self.now()

    def now(self):
        return self.computer.held(self.manager.project_uuid)

    def new(self, *layers):
        self.reads("")
        self._project("", layers)

    def saves(self, name, favorite_ids=()):
        file, backup = self.folder / name, self.folder / f"{name}~"
        if name.endswith(".qgs") and file.exists():
            shutil.copy2(file, backup)
            self.holds[f"{name}~"] = self.holds[name]
        file.write_text(" ".join(self.layers))
        self.holds[name] = self.layers
        return self.computer.saves_as(self.path(name), favorite_ids=favorite_ids)

    def sets(self, value):
        """An option of the project, a setting and a step of the filters of each of its layers."""
        layers = self.layers
        self.computer.sets(value, layers[0])
        for one in layers[1:]:
            self.computer.sql("INSERT INTO fm_project_layers_properties VALUES (?, datetime(), ?, ?, 'filtering', 'buffer', ?)",
                              (f"v2-{value}-{one}", self.manager.project_uuid, one, value))

    def favorites(self):
        return self.computer.favorites(self.manager.project_uuid)

    def later(self, seconds=60):
        for table, column in CLOCKS:
            self.computer.sql(f"UPDATE {table} SET {column} = datetime({column}, ?)", (f"-{seconds} seconds",))
        for file in self.folder.iterdir():
            found = file.stat()
            os.utime(file, (found.st_atime, found.st_mtime - seconds))

    def left_behind(self):
        """What is kept of a project that is no more: nothing."""
        return [row for table, column in (("fm_favorites", "project_uuid"), ("fm_subset_history", "fk_project"),
                                          ("fm_project_layers_properties", "fk_project"))
                for row in self.computer.sql(
                    f"SELECT * FROM {table} WHERE {column} NOT IN (SELECT project_id FROM fm_projects)")]

    def names(self):
        return [name for name in (one.rsplit("/", 1)[-1] for one in self.computer.projects()) if name]


@pytest.fixture
def desk(computer, tmp_path):  # noqa: F811 - the fixture
    folder = tmp_path / "work"
    folder.mkdir()
    return Desk(computer, folder)


@pytest.fixture
def town(desk):
    """town.qgs, saved twice, FilterMate open, then set since: its backup is a project of before."""
    desk.reads("town.qgs", ("roads",))
    desk.sets("before")
    desk.saves("town.qgs")
    desk.later()
    desk.sets("kept")
    desk.computer.favorite("f1", "Near the river", used=3)
    desk.later()
    return desk


KEPT = ("kept", ["kept"], ["before", "kept"])


def test_a_backup_put_back_by_hand_leaves_the_file_what_filtermate_keeps_of_it(town):
    assert town.reads("town.qgs~") == KEPT and town.favorites() == [("Near the river", 3)]
    assert town.computer.config["CURRENT_PROJECT"]["EXPORTING"] == {"HAS_STYLES_TO_EXPORT": "kept"}
    town.later()
    assert town.saves("town.qgs") == "copied"
    assert town.now() == KEPT and town.favorites() == [("Near the river", 3)]
    town.new("x")
    assert town.reads("town.qgs") == KEPT and town.names() == ["town.qgs", "town.qgs~"] and town.left_behind() == []


def test_what_is_set_in_the_backup_goes_with_it(town):
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.saves("town.qgs")
    assert town.now()[:2] == ("in the backup", ["in the backup"])


def test_a_backup_looked_at_changes_nothing_of_the_file(town):
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.computer.favorite("f2", "To look at")
    assert town.reads("town.qgs") == KEPT and town.favorites() == [("Near the river", 3)]


def test_what_it_was_given_is_its_own_until_qgis_writes_another_one(town):
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.reads("town.qgs")
    town.later()
    assert town.reads("town.qgs~")[0] == "in the backup" and not town.followed
    town.reads("town.qgs")
    town.later()
    town.saves("town.qgs")
    town.later()
    assert town.reads("town.qgs~") == KEPT and town.followed
    assert town.names() == ["town.qgs", "town.qgs~"] and town.left_behind() == []


def test_bound_again_it_keeps_what_it_has(town):
    """F5, the file saved again since by another QGIS."""
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.later()
    os.utime(town.folder / "town.qgs")
    assert town.manager.follow_backup() == [] and town.now()[0] == "in the backup"


def test_saved_elsewhere_the_backup_is_a_copy_with_what_is_kept(town):
    town.reads("town.qgs~")
    town.saves("other.qgz")
    assert town.now() == KEPT and town.reads("town.qgs") == KEPT


def test_a_file_that_is_no_more_leaves_what_is_kept_to_its_backup(town):
    (town.folder / "town.qgs").unlink()
    assert town.reads("town.qgs~") == KEPT
    town.sets("in the backup")
    town.later()
    assert town.reads("town.qgs~")[0] == "in the backup"
    town.saves("town.qgs")
    assert town.now()[0] == "in the backup"


def test_a_backup_of_a_file_filtermate_never_saw_is_a_project_never_seen(desk):
    desk.reads("other.qgs", ("roads",))
    desk.sets("of another")
    assert desk.reads("town.qgs~", ("roads",)) == NOTHING and not desk.followed
    desk.sets("in the backup")
    assert desk.saves("town.qgs") == "copied" and desk.now()[0] == "in the backup"


@pytest.mark.parametrize("name", ("town.qgz~", "town~", "town.qgz", "town.qgs.bak"))
def test_another_name_is_no_backup(town, name):
    """QGIS keeps none of a .qgz."""
    town.reads("town.qgz", ("roads",))
    town.sets("of the .qgz")
    assert town.reads("other.qgz", ("roads",)) == NOTHING
    if name != "town.qgz":
        assert town.reads(name, ("roads",)) == NOTHING
    assert not town.followed


def test_a_favorite_the_backup_does_not_carry_was_not_removed_elsewhere(town):
    """What is remembered of the file is what the backup holds: a favorite saved since is one made here
    (project_favorites.reconcile)."""
    town.computer.favorite("f2", "Saved since")
    town.computer.sql("INSERT INTO fm_favorites_project_files VALUES (?, '[\"f1\", \"f2\"]', datetime())",
                      (town.manager.project_uuid,))
    town.reads("town.qgs~", favorite_ids=["f1"])
    assert [row[0] for row in town.favorites()] == ["Near the river", "Saved since"]
    assert town.computer.sql("SELECT file_ids FROM fm_favorites_project_files WHERE project_uuid = ?",
                             (town.manager.project_uuid,)) == [('["f1"]',)]


# --- Written over ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("first", ("", "other.qgz"))
def test_a_project_written_over_by_mistake_then_put_back_keeps_all(town, first):
    if first:
        town.reads(first, ("rivers",))
    else:
        town.new("rivers")
    town.sets("of the other one")
    town.saves("town.qgs")
    assert town.manager.backed_up.name == "town.qgs~" and town.now()[0] == "of the other one"
    town.sets("set since")
    town.later()
    assert town.reads("town.qgs~") == KEPT and town.favorites() == [("Near the river", 3)]
    town.saves("town.qgs")
    assert town.now() == KEPT and town.favorites() == [("Near the river", 3)]
    assert town.reads("town.qgs~")[0] == "set since", "and the other one is in the backup now"


def test_a_project_written_over_by_one_with_its_layers_is_its_backup_all_the_same(town):
    """The same layers and one more, at the same second or later: nothing else tells the two."""
    town.reads("other.qgz", ("roads", "rivers"))
    town.sets("of the other one")
    town.saves("town.qgs")
    assert town.reads("town.qgs~") == KEPT
    town.reads("town.qgs")
    town.later()
    assert town.reads("town.qgs~") == KEPT


def test_written_over_twice_the_backup_is_the_one_between(town):
    town.new("rivers")
    town.sets("of the other one")
    town.saves("town.qgs")
    town.later()
    town.saves("town.qgs")
    town.later()
    assert town.reads("town.qgs~")[0] == "of the other one"


@pytest.mark.parametrize("name", ("town.qgz", "new.qgs"))
def test_with_no_backup_what_is_kept_of_a_project_written_over_goes(desk, name):
    """QGIS keeps none of a .qgz; and a file that was not there has none, though FilterMate knew one of its name."""
    (desk.folder / "town.qgz~").write_text("kept aside by the user")
    known_id = desk.reads(name, ("roads",)) and desk.manager.project_uuid
    desk.sets("kept")
    desk.computer.favorite("f1", "Near the river")
    (desk.folder / name).unlink()
    desk.new("rivers")
    desk.saves(name)
    assert desk.manager.backed_up is None and desk.names() == [name]
    assert desk.computer.favorites(known_id) == []


def test_a_file_filtermate_never_saw_written_over_takes_nothing_of_its_backup(desk):
    desk.reads("town.qgs~", ("roads",))
    desk.sets("in the backup")
    desk.reads("town.qgs", ("lakes",))
    desk.computer.sql("DELETE FROM fm_projects WHERE project_id = ?", (desk.manager.project_uuid,))
    desk.new("rivers")
    desk.saves("town.qgs")
    assert desk.manager.backed_up is None and desk.names() == ["town.qgs", "town.qgs~"]


def test_nothing_is_said_to_be_in_a_backup_by_the_next_save(town):
    town.new("rivers")
    town.saves("town.qgs")
    assert town.manager.backed_up
    town.saves("other.qgs")
    assert town.manager.backed_up is None
    town.saves("other.qgs")
    assert town.manager.follow_saved_file(town.manager.project_file(), {}) == "" and town.manager.backed_up is None


# --- Another project in the file ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("layers, kept", (
    (("rivers",), []), ((), []),
    (("roads", "rivers"), ["roads"]),
    (("roads",), ["lakes", "roads"]), (("roads", "lakes", "rivers"), ["lakes", "roads"]),  # a layer less, or more
    (("roads", "tiles"), ["lakes", "roads"])))  # FilterMate keeps nothing of vector tiles: they tell nothing
def test_only_what_is_of_its_layers_is_taken_of_another_project(desk, layers, kept):
    """The file was written over in another QGIS, or before FilterMate knew it: its row is that of the other project."""
    desk.reads("town.qgs", ("roads", "lakes"))
    desk.sets("kept")
    for column in ("layer_id", "layer_name"):
        desk.computer.sql(f"ALTER TABLE fm_favorites ADD COLUMN {column} TEXT")
    for one in ("roads", "lakes"):
        desk.computer.sql("INSERT INTO fm_favorites VALUES (?, ?, ?, 0, datetime(), ?, ?)",
                          (one, desk.manager.project_uuid, one, one, one))
    desk.later()
    assert desk.reads("town.qgs~", layers)[1] == ["kept"] * len(kept) and bool(desk.followed) is bool(kept)
    assert sorted(row[0] for row in desk.computer.sql(
        "SELECT layer_id FROM fm_project_layers_properties WHERE fk_project = ?", (desk.manager.project_uuid,))) == kept
    assert [row[0] for row in desk.favorites()] == kept


def test_what_is_its_own_stays_when_the_file_is_another_project(desk):
    desk.reads("town.qgs~", ("roads", "rivers"))
    desk.sets("in the backup")
    desk.later()
    desk.reads("town.qgs", ("roads", "lakes"))
    desk.sets("of another")
    assert desk.reads("town.qgs~")[0] == "in the backup" and not desk.followed


# --- What may go wrong ------------------------------------------------------------------------------------------------

def test_a_database_that_refuses_leaves_all_as_it_was(town):
    town.reads("town.qgs~")
    town.sets("of long ago")
    town.later()
    os.utime(town.folder / "town.qgs")
    before = town.computer.all_rows()
    town.manager._project_uuid = None
    town.computer.sql("CREATE TRIGGER refuses BEFORE DELETE ON fm_projects BEGIN SELECT RAISE(ABORT, 'locked'); END")
    assert town.manager.follow_backup() == [] and town.computer.all_rows() == before
    town.computer.sql("DROP TRIGGER refuses")
    assert town.manager.follow_backup() != [] and town.computer.all_rows() != before


def test_written_over_a_database_that_refuses_leaves_all_as_it_was(town):
    town.new("rivers")
    before = town.computer.all_rows()
    town.computer.sql("CREATE TRIGGER refuses BEFORE UPDATE ON fm_projects WHEN new.project_name LIKE '%~' "
                      "BEGIN SELECT RAISE(ABORT, 'locked'); END")
    assert town.saves("town.qgs") == "" and town.manager.backed_up is None
    assert {**town.computer.all_rows(), "fm_projects": 0} == {**before, "fm_projects": 0}


def test_a_database_not_made_yet_is_left(town, tmp_path):
    town.reads("town.qgs~")
    town.manager._project_uuid, town.manager._db_file_path = None, str(tmp_path / "none.sqlite")
    town.manager.get_connection = lambda: pytest.fail("it would make one")
    assert town.manager.follow_backup() == []
    town.manager._db_file_path, town.manager.get_connection = town.computer.path, lambda: None
    assert town.manager.follow_backup() == []


# --- Written over before FilterMate is opened ----------------------------------------------------------------------------

@pytest.mark.parametrize("steps, backup", (
    (("/work/a.qgz", "save /work/p.qgs"), ["of p", "of p"]),
    (("new", "save /work/p.qgs"), ["of p", "of p"]),
    (("/work/a.qgz", "save /work/p.qgs", "save /work/p.qgs"), []),  # it holds a.qgz too
    (("/work/a.qgz", "save /work/p.qgs", "/work/c.qgz", "save /work/p.qgs"), [])))
def test_written_over_before_filtermate_is_opened_the_backup_has_what_was_kept_too(computer, qgis, known, steps, backup):  # noqa: F811
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known("/work/p.qgs")
    goes_through(qgis, steps)
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgs~") == backup


@pytest.mark.parametrize("made, held", (
    ({}, True), ({"wrote": frozenset({(7, 1)})}, True), ({"wrote": frozenset({(5, 1)})}, False), ({"first": None}, False)))
def test_the_backup_of_a_file_written_once_holds_what_was_there_before(computer, monkeypatch, made, held):  # noqa: F811
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    monkeypatch.setattr(identity, "_stamp", lambda saved: (5 * 10 ** 9 + 3, 1, 1) if saved.name == "p.qgs~" else ())
    place, other = (identity.project_file(Project(f"/work/{name}.qgs")) for name in "po")
    copies = [identity.SavedCopy(**{"first": other, "saved": place, **made}),
              identity.SavedCopy(None, other, wrote=frozenset({(5, 1)}))]  # of another file: it says nothing
    found = identity.backup_from_before(place, copies)
    assert (found is not None and found.identity == ("p.qgs~", "/work")) is held
    assert identity.backup_from_before(other, []) is None  # it has none


def test_a_backup_known_and_copied_too_is_left(computer, qgis, known):  # noqa: F811
    """p.qgs~ is one of the files gone through: it has what these copies say."""
    known("/work/a.qgz", "of a")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs~", "save /work/p.qgs"))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgs~") == held_by_name(computer, "/work/p.qgs") == ["of a", "of a"]


def test_a_backup_written_then_read_leaves_its_file_what_is_kept_of_it(computer, qgis, known):  # noqa: F811
    """Saved as p.qgs~ by the user, it is a file as any other: p.qgs is not concerned."""
    known("/work/a.qgz", "of a")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs~", "/work/p.qgs~", "save /work/d.qgz"))
    qgis.opens()
    assert [held_by_name(computer, f"/work/{name}") for name in ("p.qgs~", "d.qgz", "p.qgs")] == [
        ["of a", "of a"], ["of a", "of a"], ["of p", "of p"]]


def test_written_over_unknown_its_backup_is_not_said_to_have_anything(computer, qgis, known):  # noqa: F811
    known("/work/a.qgz", "of a")
    qgis.disk["/work/p.qgs"] = 1
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs"))
    copies, computer.manager._bound_file = qgis.watch.stop(), None
    assert [saved.name for _first, saved in computer.manager.follow_saved_before(copies)] == ["p.qgs"]


@pytest.mark.parametrize("own", (False, True))
@pytest.mark.parametrize("then", ("save /work/d.qgz", "save /work/a.qgz"))
def test_a_backup_saved_elsewhere_before_filtermate_is_opened_is_a_copy_of_its_file(computer, qgis, known, own, then):  # noqa: F811
    """As with FilterMate open; what is its own, given since, first."""
    known("/work/a.qgz", "of a")
    if own:
        known("/work/p.qgs~", "of the backup")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/p.qgs~", then))
    qgis.opens()
    assert held_by_name(computer, then[5:]) == ["of the backup" if own else "of p"] * 2
    assert held_by_name(computer, "/work/p.qgs") == ["of p", "of p"]


def test_nor_what_the_backup_had_of_another_time(computer, qgis, known, monkeypatch):  # noqa: F811
    """p.qgs saved since: its backup is another one. It has layers of p.qgs and others: what is of them is taken when
    nothing is its own."""
    known("/work/p.qgs~", "of long ago")
    known("/work/p.qgs")
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    stamp, far = identity._stamp, 10 ** 10  # p.qgs written after whatever is in the database
    monkeypatch.setattr(identity, "_stamp", lambda saved: (
        far * 10 ** 9, 1, 1) if saved.name == "p.qgs" else stamp(saved))
    goes_through(qgis, ("/work/p.qgs~", "save /work/d.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/d.qgz") == ["of p", "of p"]


# --- At random --------------------------------------------------------------------------------------------------------

def test_whatever_is_done_each_file_has_what_was_set_in_the_project_it_holds(tmp_path, monkeypatch):
    """Projects opened, set, saved in place and over each other, backups opened, set, put back, saved elsewhere. A file
    has the settings last set in it, or in the one it is a copy of. A backup has its own while QGIS writes no other one,
    then those of its file when it is the same project."""
    dice = random.Random(26)
    for time in range(TIMES):
        (tmp_path / str(time)).mkdir()
        desk = Desk(Computer(str(tmp_path / f"{time}.sqlite"), monkeypatch), tmp_path / str(time))
        files, steps = ("a.qgz", "c.qgs", "p.qgs"), []
        said, since, written, shown = {}, {}, {}, ""  # {file: what was set last}, {backup: when}, {file: when}, on screen
        for name in files:
            desk.reads(name, (name[0],))
            desk.sets(f"{name[0]} 0")
            said[name], written[name], shown = f"{name[0]} 0", 0, name
        for step in range(1, dice.randint(5, 13)):
            desk.later()
            word, name = dice.choice(("read", "backup", "backup", "set", "save", "over", "over")), dice.choice(files)
            backup = name + "~"
            if word == "backup" and backup not in desk.holds:
                continue
            steps.append((word, name))
            if word == "set":
                said[shown], since[shown] = f"{desk.layers[0]} {step}", step
                desk.sets(said[shown])
                desk.computer.favorite(f"{time} {step}", said[shown])
            elif word == "read":
                shown = name
                assert desk.reads(name)[0] == said[name], (steps, name)
            elif word == "backup":
                same = desk.holds[backup] == desk.holds[name]
                if same and since.get(backup, -1) < written[name]:
                    said[backup] = said[name]
                shown, since[backup] = backup, step
                assert desk.reads(backup)[0] == said.get(backup), (steps, backup)
            else:
                target = shown.rstrip("~") if word == "save" else name
                value, over = said.get(shown), said[target]
                desk.saves(target)
                if target != shown and target.endswith(".qgs"):
                    said[target + "~"], since[target + "~"] = over, step
                shown, said[target], written[target] = target, value, step
                assert desk.now()[0] == value, (steps, target)
        for name in files:
            assert desk.reads(name)[0] == said[name], (steps, name)
        assert desk.left_behind() == [], steps
