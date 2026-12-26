# -*- coding: utf-8 -*-
"""
2026-12-26: the backup QGIS keeps beside a .qgs (X.qgs~), opened by hand with FilterMate open.

It was a project never seen. Saved as X.qgs, to put it back, it took the place of what FilterMate kept of X: nothing
was left of the settings of the layers, the history, the favorites made here, the lines ticked in EXPORTING. And a
project written over by mistake had lost them at once, though QGIS keeps it in the backup.

``DatabaseManager.follow_backup``: the backup starts with what is kept of its file. ``follow_saved_file``: what is kept
of a project written over goes to the backup, that holds it.

What is kept under the name of a backup is of one version of it, noted (fm_backups): its time and its size, those of
the file QGIS put there. Review of the same day: told from the clock and from the layers alone, a project never seen
here had, in its backup, the settings of the one written over it.

The files are real ones, written as QGIS does (the backup has the time of the file), by the clock of the desk alone.
``desk.later()`` is a minute.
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
AHEAD, BEHIND = 4 * 10 ** 9, 10 ** 9  # the clock of the disk (a share of the network), far from that of the computer


def _layer(name):
    found = SimpleNamespace(name=lambda: name, isValid=lambda: True, wkbType=None)
    if name == "tiles":  # vector tiles have none
        del found.wkbType
    return found


class Desk:
    """QGIS with FilterMate open: what FilterMateApp asks of the database as projects are opened and saved."""

    def __init__(self, computer, folder, clock=AHEAD):  # noqa: F811 - the fixture
        self.computer, self.folder, self.clock = computer, folder, clock
        self.holds = {}  # {file: the layers of the project in it}
        self.wrote = {}  # as FilterMateApp
        self.computer.opens("")
        self.manager, self.layers = computer.manager, ()

    def path(self, name):
        return f"{self.folder}/{name}"

    def _project(self, path, layers):
        self.manager._project = project = Project(path)
        project.mapLayers = lambda: {one: _layer(one) for one in layers}
        self.layers = layers

    def puts(self, name, layers):
        """A file someone else wrote."""
        self.holds[name] = tuple(layers)
        (self.folder / name).write_text(" ".join(layers))
        self.touches(name)

    def touches(self, name):
        os.utime(self.folder / name, (self.clock, self.clock))

    def reads(self, name, layers=None, favorite_ids=()):
        """What it has once bound; ``layers``: a file put there, that QGIS did not write now."""
        if layers is not None:
            self.puts(name, layers)
        self.manager._project_uuid, self.wrote = None, {}  # unbind_project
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

    def alone(self, name, layers):
        """A project saved by QGIS, FilterMate not opened."""
        file = self.folder / name
        if name.endswith((".qgs", ".qgs~")) and file.exists():
            shutil.copy2(file, self.folder / f"{name}~")
            self.holds[f"{name}~"] = self.holds[name]
        self.puts(name, layers)

    def writes(self, name):
        """What QGIS does of a save, and FilterMateApp as it is told."""
        self.alone(name, self.layers)
        self.manager._project.path = self.path(name)
        if self.manager.project_file().identity == self.manager.bound_file.identity:
            self.manager.know_backup()
        else:
            self.wrote[name] = self.wrote.get(name, 0) + 1

    def follows(self, name, favorite_ids=()):
        followed = self.computer.saves_as(self.path(name), favorite_ids=favorite_ids, times=self.wrote.get(name, 1))
        if followed:
            self.wrote.pop(name, None)
        return followed

    def saves(self, name, favorite_ids=()):
        self.writes(name)
        return self.follows(name, favorite_ids)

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
        self.clock += seconds

    def left_behind(self):
        """What is kept of a project that is no more: nothing."""
        return [row for table, column in (("fm_favorites", "project_uuid"), ("fm_subset_history", "fk_project"),
                                          ("fm_project_layers_properties", "fk_project"))
                for row in self.computer.sql(
                    f"SELECT * FROM {table} WHERE {column} NOT IN (SELECT project_id FROM fm_projects)")]

    def names(self):
        return [name for name in (one.rsplit("/", 1)[-1] for one in self.computer.projects()) if name]


@pytest.fixture(params=(AHEAD, BEHIND), ids=("ahead", "behind"))
def desk(computer, tmp_path, request):  # noqa: F811 - the fixture
    folder = tmp_path / "work"
    folder.mkdir()
    return Desk(computer, folder, request.param)


@pytest.fixture
def town(desk):
    """town.qgs, saved twice, FilterMate open, then set since: its backup is a project of before."""
    desk.reads("town.qgs", ("roads",))
    desk.sets("before")
    desk.later()
    desk.saves("town.qgs")
    desk.later()
    desk.sets("kept")
    desk.computer.favorite("f1", "Near the river", used=3)
    desk.later()
    return desk


KEPT = ("kept", ["kept"], ["before", "kept"])


def said(followed):
    return [(first.name, saved.name) for first, saved in followed]


def test_a_backup_put_back_by_hand_leaves_the_file_what_filtermate_keeps_of_it(town):
    assert town.reads("town.qgs~") == KEPT and town.favorites() == [("Near the river", 3)]
    assert said(town.followed) == [("town.qgs", "town.qgs~")]  # its answers and its places too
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


def test_read_again_at_once_it_has_what_the_other_window_saved(town):
    """town.qgs~ closed and opened again, town.qgs saved meanwhile by another window of QGIS."""
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.later()
    shutil.copy2(town.folder / "town.qgs", town.folder / "town.qgs~")
    town.touches("town.qgs")
    assert town.reads("town.qgs~") == KEPT


def test_saved_twice_in_a_second_its_size_says_nothing_of_who_wrote_it(town):
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.reads("town.qgs")
    town.later()
    for layers in (("roads", "rivers"), ("roads",)):
        town._project(town.path("town.qgs"), layers)
        town.saves("town.qgs")
    assert town.reads("town.qgs~") == KEPT


def test_bound_again_it_keeps_what_it_has(town):
    """F5, the file saved again since by another QGIS."""
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.later()
    shutil.copy2(town.folder / "town.qgs", town.folder / "town.qgs~")
    town.touches("town.qgs")
    assert town.manager.follow_backup() == [] and town.now()[0] == "in the backup"


def test_saved_elsewhere_the_backup_is_a_copy_with_what_is_kept(town):
    town.reads("town.qgs~")
    town.saves("other.qgz")
    assert town.now() == KEPT and town.reads("town.qgs") == KEPT


def test_a_backup_written_again_keeps_its_own_when_nothing_is_kept_of_its_file(desk):
    """town.qgs, saved by someone else, was never opened here: what was set in the backup is of the same project."""
    desk.reads("town.qgs~", ("roads",))
    desk.sets("in the backup")
    desk.later()
    desk.puts("town.qgs~", ("roads", "lakes"))
    desk.later()
    desk.puts("town.qgs", ("roads", "lakes"))
    assert desk.reads("town.qgs~")[0] == "in the backup" and not desk.followed
    desk.later()
    desk.puts("town.qgs~", ("rivers",))
    desk.later()
    desk.puts("town.qgs", ("rivers",))
    assert desk.reads("town.qgs~") == NOTHING and desk.followed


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


def test_a_project_never_seen_written_over_takes_the_place_of_what_the_backup_had(desk):
    """town.qgs~ was opened by hand, town.qgs never: it is town.qgs~ now, what was set in the former one is not of it."""
    desk.reads("town.qgs~", ("roads",))
    desk.sets("in the backup")
    desk.later()
    desk.puts("town.qgs", ("lakes",))
    desk.new("rivers")
    desk.saves("town.qgs")
    assert desk.manager.backed_up.name == "town.qgs~" and desk.names() == ["town.qgs"]
    assert desk.reads("town.qgs~") == NOTHING and desk.left_behind() == []


def test_nothing_is_said_to_be_in_a_backup_by_the_next_save(town):
    town.new("rivers")
    town.saves("town.qgs")
    assert town.manager.backed_up
    town.saves("other.qgs")
    assert town.manager.backed_up is None
    town.saves("other.qgs")
    assert town.manager.follow_saved_file(town.manager.project_file(), {}) == "" and town.manager.backed_up is None


@pytest.mark.parametrize("shared", (("roads", "lakes"), ("roads",), ()))
def test_a_project_never_seen_written_over_has_nothing_of_the_other_one_in_its_backup(desk, shared):
    """town.qgs comes from another computer. The project saved over it was made from it, or not."""
    desk.puts("town.qgs", ("roads", "lakes"))
    desk.reads("other.qgz", (*shared, "rivers"))
    desk.sets("of the other one")
    desk.computer.favorite("f1", "Of the other one")
    desk.later()
    desk.saves("town.qgs")
    assert desk.manager.backed_up.name == "town.qgs~"  # its answers and its places go too
    desk.later()
    assert desk.reads("town.qgs~") == NOTHING and desk.favorites() == [] and not desk.followed
    desk.saves("town.qgs")
    assert desk.now() == NOTHING and desk.reads("town.qgs~")[0] == "of the other one"


@pytest.mark.parametrize("after, kept", ((("rivers", "roads"), {"roads"}), (("rivers",), set())))
def test_the_backup_of_a_project_whose_layers_changed_has_nothing_of_the_one_before(town, after, kept):
    """Another project saved over town.qgs, then one of its layers replaced and saved in place: the backup is this one."""
    town.reads("other.qgz", ("lakes", "roads"))
    town.sets("of the other one")
    town.saves("town.qgs")
    town.later()
    town.computer.sql("DELETE FROM fm_project_layers_properties WHERE layer_id = 'lakes'")
    town._project(town.path("town.qgs"), after)
    town.sets("after")
    town.saves("town.qgs")
    town.later()
    assert set(town.reads("town.qgs~")[1]) == ({"after"} if kept else set()) and town.holds["town.qgs~"] == ("lakes", "roads")
    assert {row[0] for row in town.computer.sql("SELECT layer_id FROM fm_project_layers_properties WHERE fk_project = ?",
                                                (town.manager.project_uuid,))} == kept


@pytest.mark.parametrize("written", (2, 3))
@pytest.mark.parametrize("refused", (False, True))
def test_saved_twice_before_it_is_followed_the_backup_is_not_the_project_written_over(town, written, refused):
    """A task runs, or the database is busy, as the user saves again: town.qgs~ holds the other project by then."""
    town.reads("other.qgz", ("roads", "rivers"))
    town.sets("of the other one")
    for _time in range(written):
        town.later()
        town.writes("town.qgs")
        if refused:
            get, town.manager.get_connection = town.manager.get_connection, lambda: None
            assert town.follows("town.qgs") == ""
            town.manager.get_connection = get
    assert town.follows("town.qgs") == "copied" and town.manager.backed_up is None
    town.later()
    assert town.reads("town.qgs~")[0] == "of the other one" and town.names() == ["other.qgz", "town.qgs", "town.qgs~"]


# --- The file is no more -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seen", (True, False))
def test_a_project_saved_where_the_file_is_no_more_leaves_the_backup_its_own(desk, seen):
    """QGIS writes no backup then: town.qgs~ is the one of before, with what was set in it."""
    desk.reads("town.qgs", ("roads",))
    desk.sets("kept")
    desk.later()
    desk.saves("town.qgs")
    if not seen:
        desk.computer.sql("DELETE FROM fm_projects WHERE project_name = 'town.qgs'")
    (desk.folder / "town.qgs").unlink()
    desk.reads("town.qgs~")
    desk.sets("in the backup")
    desk.computer.favorite("f1", "Of the backup")
    desk.later()
    desk.new("rivers")
    desk.sets("of the other one")
    desk.saves("town.qgs")
    assert desk.manager.backed_up is None
    desk.later()
    assert desk.reads("town.qgs~")[0] == "in the backup" and desk.favorites() == [("Of the backup", 0)]
    assert desk.reads("town.qgs")[0] == "of the other one"


def test_a_backup_never_opened_has_the_project_of_the_file_that_is_no_more(town):
    """Nothing is noted of it: it is the project written under the name of its file since, all the same."""
    (town.folder / "town.qgs").unlink()
    town.new("rivers")
    town.saves("town.qgs")
    assert town.manager.backed_up.name == "town.qgs~" and town.reads("town.qgs~") == KEPT


def test_deleted_since_qgis_wrote_its_backup_the_file_still_says_what_this_one_has(town):
    """What is under its name is of the project written over, not of the one that has taken its place there."""
    town.reads("other.qgz", ("roads", "rivers"))
    town.sets("of the other one")
    town.saves("town.qgs")
    town.later()
    town.saves("town.qgs")
    (town.folder / "town.qgs").unlink()
    assert town.reads("town.qgs~")[0] == "of the other one"


# --- Written by the user, or by something else ----------------------------------------------------------------------------

def test_a_file_touched_by_something_else_leaves_the_backup_its_own(town):
    """git, a folder kept on a server: town.qgs has another time, its backup is the same."""
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.later()
    town.touches("town.qgs")
    assert town.reads("town.qgs~")[0] == "in the backup" and not town.followed


@pytest.mark.parametrize("by_another_name", (True, False))
def test_a_backup_the_user_saved_has_its_own(town, by_another_name):
    """Then town.qgs, deleted, is another project: QGIS wrote no backup."""
    if by_another_name:
        town.reads("other.qgz", ("roads", "rivers"))
    else:
        town.reads("town.qgs~")
    town.sets("in the backup")
    town.later()
    town.saves("town.qgs~")
    town.later()
    (town.folder / "town.qgs").unlink()
    town.new("lakes")
    town.saves("town.qgs")
    assert town.reads("town.qgs~")[0] == "in the backup"


@pytest.mark.parametrize("deleted", (False, True))
@pytest.mark.parametrize("times", (1, 2))
@pytest.mark.parametrize("layers", (("roads",), ("roads", "rivers")))
def test_so_has_one_saved_with_filtermate_not_opened(town, deleted, times, layers):
    town.reads("town.qgs~")
    town.sets("in the backup")
    if deleted:
        (town.folder / "town.qgs").unlink()
    for _time in range(times):
        town.later()
        town.alone("town.qgs~", layers)
    assert town.reads("town.qgs~")[0] == "in the backup" and not town.followed
    if not deleted:
        town.later()
        town.touches("town.qgs")  # noted as it was read
        assert town.reads("town.qgs~")[0] == "in the backup"


def test_so_has_one_a_layer_of_which_was_replaced(desk):
    desk.puts("town.qgs", ("roads",))
    desk.reads("town.qgs~", ("roads", "lakes"))
    desk.sets("in the backup")
    desk.later()
    desk.alone("town.qgs~", ("roads", "rivers"))
    assert desk.reads("town.qgs~")[0] == "in the backup"


def test_so_has_one_whose_layers_were_all_replaced(desk):
    """And not saved: what it held is the version known, there is no doubt about whose it is."""
    desk.puts("town.qgs", ("roads",))
    desk.reads("town.qgs")
    desk.sets("in the file")
    desk.reads("town.qgs~", ("roads", "lakes"))
    desk._project(desk.path("town.qgs~"), ("rivers",))
    desk.computer.sql("DELETE FROM fm_project_layers_properties WHERE fk_project = ?", (desk.manager.project_uuid,))
    desk.sets("in the backup")
    desk.later()
    desk.alone("town.qgs~", ("roads", "lakes"))
    assert desk.reads("town.qgs~")[0] == "in the backup"


@pytest.mark.parametrize("saved", ((("roads",),), (("roads", "rivers"), ("roads",))))  # once, or twice in a second
def test_saved_so_then_written_again_by_qgis_it_is_the_project_of_its_file(town, saved):
    town.reads("town.qgs~")
    town.sets("in the backup")
    town.later()
    town.alone("town.qgs~", ("roads",))
    town.later()
    for layers in saved:
        town.alone("town.qgs", layers)
    assert town.reads("town.qgs~") == KEPT


def test_a_backup_of_the_backup_of_long_ago_says_nothing_of_who_wrote_it(town):
    """town.qgs~~ is there since the user saved town.qgs~; QGIS wrote town.qgs~ since, and town.qgs is no more."""
    town.reads("town.qgs~")
    town.later()
    town.saves("town.qgs~")
    town.sets("in the backup")
    town.reads("town.qgs")
    town.later()
    town.saves("town.qgs")
    (town.folder / "town.qgs").unlink()
    assert town.reads("town.qgs~") == KEPT


def test_saved_so_the_backup_of_a_project_never_seen_has_nothing_of_the_other_one(desk):
    desk.puts("town.qgs", ("roads",))
    desk.reads("other.qgz", ("roads", "rivers"))
    desk.sets("of the other one")
    desk.later()
    desk.saves("town.qgs")
    desk.later()
    desk.alone("town.qgs~", ("roads",))
    assert desk.reads("town.qgs~") == NOTHING


def test_saved_so_it_has_nothing_of_a_project_with_none_of_its_layers(town):
    """What is under its name is of the project written over, and QGIS wrote another one since: the user saved this one."""
    town.new("rivers")
    town.sets("of the other one")
    town.saves("town.qgs")
    town.later()
    town.saves("town.qgs")
    town.later()
    town.alone("town.qgs~", ("rivers",))
    assert town.reads("town.qgs~")[0] == "of the other one"


def test_a_file_older_than_its_backup_put_back_by_the_user(town):
    """town.qgs taken from an archive, with its time: town.qgs~ is still the project saved there twice."""
    town.reads("other.qgz", ("roads", "rivers"))
    town.sets("of the other one")
    for _time in range(2):
        town.later()
        town.saves("town.qgs")
    town.clock -= 10 ** 6
    town.puts("town.qgs", ("roads",))
    assert town.reads("town.qgs~")[0] == "of the other one"


@pytest.mark.parametrize("seen", (True, False))
def test_a_file_of_which_no_layer_is_known_leaves_the_backup_its_own(desk, seen):
    """town.qgs was opened with the panel closed: it is bound, no layer is registered. Saved, its backup is another one."""
    desk.puts("town.qgs", ("roads",))
    desk.reads("town.qgs~", ("roads",))
    desk.sets("in the backup")
    desk.computer.favorite("f1", "Of the backup")
    desk.later()
    if seen:
        desk.reads("town.qgs")
        desk.saves("town.qgs")
    else:
        desk.alone("town.qgs", ("roads",))
    desk.later()
    desk.touches("town.qgs")
    assert desk.reads("town.qgs~")[0] == "in the backup" and desk.favorites() == [("Of the backup", 0)]


def test_a_backup_that_cannot_be_noted_as_it_is_saved_is_saved_all_the_same(town):
    town.manager.know_backup()  # town.qgs is no backup
    assert town.computer.sql("SELECT 1 FROM sqlite_master WHERE name = 'fm_backups'") == []
    town.reads("town.qgs~")
    get, noted = town.manager.get_connection, town.computer.sql("SELECT * FROM fm_backups")
    town.later()
    town.touches("town.qgs~")
    town.manager.get_connection = lambda: None
    town.manager.know_backup()
    town.manager.get_connection = get
    town.computer.sql("CREATE TRIGGER refuses BEFORE INSERT ON fm_backups BEGIN SELECT RAISE(ABORT, 'locked'); END")
    town.manager.know_backup()
    assert town.computer.sql("SELECT * FROM fm_backups") == noted
    town.computer.sql("DROP TRIGGER refuses")
    town.manager.know_backup()
    assert len(noted) == 1 and town.computer.sql("SELECT * FROM fm_backups") != noted


def test_a_file_with_no_layer_to_know_gives_its_backup_what_it_has(desk):
    """Images alone: FilterMate keeps nothing of them, but the favorites and the lines of EXPORTING."""
    desk.reads("town.qgs", ())
    desk.computer.favorite("f1", "Near the river")
    desk.later()
    desk.saves("town.qgs")
    assert desk.reads("town.qgs~") == NOTHING and desk.favorites() == [("Near the river", 0)]


def test_a_backup_that_is_no_more_is_given_nothing(town):
    town.reads("town.qgs~")
    for name in ("town.qgs", "town.qgs~"):
        (town.folder / name).unlink()
    town.new("rivers")
    town.saves("town.qgs")
    assert town.manager.backed_up is None


def test_what_an_older_filtermate_kept_of_a_backup_stays_when_nothing_is_of_its_file(desk):
    """Opened by hand, it was a project of its own, and its version was not noted."""
    desk.puts("town.qgs", ("roads",))
    desk.later()
    desk.puts("town.qgs~", ("roads",))
    os.utime(desk.folder / "town.qgs~", (1, 1))
    follow, desk.manager.follow_backup = desk.manager.follow_backup, lambda _ids: []
    desk.reads("town.qgs~")
    desk.sets("in the backup")
    desk.manager.follow_backup = follow
    assert desk.reads("town.qgs~")[0] == "in the backup" and not desk.followed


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
    assert desk.reads("town.qgs~", layers)[1] == ["kept"] * len(kept)
    # Its answers and its places are those of town.qgs when it is the same project, else those of none
    assert said(desk.followed) == ([] if not kept else [("town.qgs" if len(kept) == 2 else "", "town.qgs~")])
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
    town.reads("town.qgs")
    town.later()
    town.saves("town.qgs")
    before, town.manager._project_uuid = town.computer.all_rows(), None
    town._project(town.path("town.qgs~"), ("roads",))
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


def notes(computer, name, *version):  # noqa: F811
    """What is noted of a backup: which version what is kept under its name is of."""
    computer.sql("CREATE TABLE IF NOT EXISTS fm_backups (name TEXT NOT NULL, folder TEXT NOT NULL, time INTEGER NOT NULL, "
                 "size INTEGER NOT NULL, PRIMARY KEY (name, folder))")
    if version:
        computer.sql("INSERT OR REPLACE INTO fm_backups VALUES (?, '/work', ?, ?)", (name, *version))
    return computer.sql("SELECT time, size FROM fm_backups WHERE name = ?", (name,))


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


def test_a_backup_qgis_did_not_write_keeps_what_is_its_own(computer, qgis, known):  # noqa: F811
    """p.qgs was not on the disk any more: nothing went to its backup, which is still the one known."""
    known("/work/p.qgs~", "of the backup")
    known("/work/p.qgs")
    known("/work/a.qgz", "of a")
    notes(computer, "p.qgs~", 1, 1)
    del qgis.disk["/work/p.qgs"]
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs"))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgs~") == ["of the backup"] * 2
    assert held_by_name(computer, "/work/p.qgs") == ["of a", "of a"]


def test_a_backup_read_before_filtermate_is_opened_leaves_its_file_what_is_of_its_layers(computer, qgis, known):  # noqa: F811
    """p.qgs~ has a layer p.qgs has no more, and one of it. Saved elsewhere, the copy has what is of both; p.qgs all."""
    p = known("/work/p.qgs")
    computer.sql("INSERT INTO fm_project_layers_properties VALUES ('v2-lakes', datetime(), ?, 'lakes', 'filtering', 'buffer', 'of p')", (p,))
    goes_through(qgis, ("/work/p.qgs", "save /work/p.qgs"))
    qgis.layers = ("roads", "rivers")
    goes_through(qgis, ("/work/p.qgs~", "save /work/y.qgz"))
    qgis.opens()
    assert held_by_name(computer, "/work/y.qgz") == ["of p", "of p"]
    assert held_by_name(computer, "/work/p.qgs") == ["of p", "of p", "of p"]


def test_a_favorite_saved_after_the_backup_was_not_removed_elsewhere(computer, qgis, known):  # noqa: F811
    """The backup carries f1 alone: f2, saved in p.qgs since, is one its copy lacks, not one removed on another computer."""
    p = known("/work/p.qgs")
    computer.sql("INSERT INTO fm_favorites_project_files VALUES (?, '[\"f1\", \"f2\"]', datetime())", (p,))
    goes_through(qgis, ("/work/p.qgs", "save /work/p.qgs", "/work/p.qgs~", "save /work/y.qgz"))
    _followed, copy = qgis.opens(["f1"])
    assert computer.sql("SELECT file_ids FROM fm_favorites_project_files WHERE project_uuid = ?", (copy,)) == [('["f1"]',)]
    assert computer.sql("SELECT file_ids FROM fm_favorites_project_files WHERE project_uuid = ?", (p,)) == [('["f1", "f2"]',)]


def test_reduced_to_the_layers_of_the_project_written_over_it_the_backup_has_them_all(computer, qgis, known):  # noqa: F811
    """A project never seen, that has one of its layers: what is of this one stays under p.qgs (_kept_there)."""
    p = known("/work/p.qgs")
    computer.sql("INSERT INTO fm_project_layers_properties VALUES ('v2-lakes', datetime(), ?, 'lakes', 'filtering', 'buffer', 'of p')", (p,))
    qgis.layers = ("roads", "rivers")
    goes_through(qgis, ("/work/never seen.qgz", "save /work/p.qgs"))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgs") == ["of p"] * 2  # a layer, a favorite
    assert held_by_name(computer, "/work/p.qgs~") == ["of p"] * 3


def test_a_backup_on_screen_as_filtermate_starts_to_listen_is_the_version_known(computer, qgis, known):  # noqa: F811
    known("/work/p.qgs~", "of the backup")
    known("/work/p.qgs")
    notes(computer, "p.qgs~", 1, 1)
    qgis.watch.stop()
    qgis.path = "/work/p.qgs~"
    qgis.watch = type(qgis.watch)(qgis, qgis.later)
    qgis.saves("/work/d.qgz")
    qgis.opens()
    assert held_by_name(computer, "/work/d.qgz") == ["of the backup"] * 2


@pytest.mark.parametrize("steps, last", ((("/work/p.qgs", "/work/c.qgz"), "of c"), ((), "of a")))  # read again, or not
def test_a_file_someone_else_wrote_between_two_copies_is_what_its_backup_holds(computer, qgis, known, steps, last):  # noqa: F811
    """What was kept of p.qgs, written over before, is of neither."""
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs", "changed /work/p.qgs", *steps, "save /work/p.qgs"))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgs~") == [] and held_by_name(computer, "/work/p.qgs") == [last, last]


def test_a_project_in_a_database_has_no_version_to_read(computer, monkeypatch):  # noqa: F811
    """It may be far away, and no backup is made of it."""
    identity = importlib.import_module(computer.module.__name__.rsplit(".", 1)[0] + ".project_identity")
    monkeypatch.setattr(identity, "_stamp", lambda _saved: pytest.fail("read"))
    place = identity.project_file(Project(DATABASE + "town"))
    assert place.version == () and place.backup is None and place.backup_of is None


def test_a_backup_saved_by_the_user_is_the_version_known(computer, qgis, known):  # noqa: F811
    """Then p.qgs, deleted, is another project: QGIS writes no backup, and what is of p.qgs~ stays."""
    known("/work/a.qgz", "of a")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs~"))
    qgis.opens()
    assert notes(computer, "p.qgs~") == [(qgis.disk["/work/p.qgs~"], 1)]


@pytest.mark.parametrize("steps, backup", (
    (("save /work/p.qgs~", "save /work/p.qgs"), "of p"),  # QGIS wrote p.qgs~ again as it saved p.qgs
    (("save /work/p.qgs", "/work/c.qgz", "save /work/p.qgs~"), "of c")))  # the user did
def test_a_backup_the_user_saved_too_has_what_was_written_there_last(computer, qgis, known, steps, backup):  # noqa: F811
    known("/work/a.qgz", "of a")
    known("/work/c.qgz", "of c")
    known("/work/p.qgs")
    qgis.disk["/work/p.qgs"] = 5
    goes_through(qgis, ("/work/a.qgz", *steps))
    qgis.opens()
    assert held_by_name(computer, "/work/p.qgs~") == [backup] * 2
    assert held_by_name(computer, "/work/p.qgs") == ["of a", "of a"]


def test_a_backup_written_then_read_leaves_its_file_what_is_kept_of_it(computer, qgis, known):  # noqa: F811
    """Saved as p.qgs~ by the user, it is a file as any other: p.qgs is not concerned."""
    known("/work/a.qgz", "of a")
    known("/work/p.qgs")
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs~", "/work/p.qgs~", "save /work/d.qgz"))
    qgis.opens()
    assert [held_by_name(computer, f"/work/{name}") for name in ("p.qgs~", "d.qgz", "p.qgs")] == [
        ["of a", "of a"], ["of a", "of a"], ["of p", "of p"]]


def test_written_over_unknown_its_backup_has_nothing_any_more(computer, qgis, known):  # noqa: F811
    known("/work/a.qgz", "of a")
    known("/work/p.qgs~", "of the backup")
    qgis.disk["/work/p.qgs"] = 1
    goes_through(qgis, ("/work/a.qgz", "save /work/p.qgs"))
    copies, computer.manager._bound_file = qgis.watch.stop(), None
    assert [saved.name for _first, saved in computer.manager.follow_saved_before(copies)] == ["p.qgs", "p.qgs~"]
    assert held_by_name(computer, "/work/p.qgs~") == []


@pytest.mark.parametrize("own, held", (
    (None, "of p"),
    ((1, 1), "of the backup"),  # the one known
    ((7, 1), "of p"), ((), "of p")))  # QGIS wrote another one since, or an older FilterMate noted nothing
@pytest.mark.parametrize("then", ("save /work/d.qgz", "save /work/a.qgz"))
def test_a_backup_saved_elsewhere_before_filtermate_is_opened_is_a_copy_of_its_file(computer, qgis, known, own, held, then):  # noqa: F811
    """As with FilterMate open; what is its own, given since, first."""
    known("/work/a.qgz", "of a")
    if own is not None:
        known("/work/p.qgs~", "of the backup")
    known("/work/p.qgs")
    if own:
        notes(computer, "p.qgs~", *own)
    qgis.disk["/work/p.qgs~"] = 1
    goes_through(qgis, ("/work/p.qgs~", then))
    qgis.opens()
    assert held_by_name(computer, then[5:]) == [held] * 2 and held_by_name(computer, "/work/p.qgs") == ["of p", "of p"]


# --- At random --------------------------------------------------------------------------------------------------------

def _of_layers(kept, own, layers):
    """What a backup of these layers has of ``kept`` (an option, {layer: value}), that of its file, else of its own."""
    def is_all(one):
        return set(layers) <= set(one[1]) or set(one[1]) <= set(layers)  # the same project, a layer more or less

    if not kept or not kept[1]:
        return own if own and own[1] and is_all(own) else kept
    if not set(kept[1]) & set(layers):
        return None
    return kept if is_all(kept) else (False, {one: value for one, value in kept[1].items() if one in layers})  # no line ticked


@pytest.mark.parametrize("clock", (AHEAD, BEHIND))
def test_whatever_is_done_each_file_has_what_was_set_in_the_project_it_holds(tmp_path, monkeypatch, clock):
    """Projects opened, set, their layers replaced, saved in place, over each other and as a backup, twice before they are
    followed; files never seen, deleted, touched by something else; backups opened, set, put back, saved elsewhere.

    A file has the settings last set in it, or in the one it is a copy of. A backup has its own while QGIS writes no
    other one: those of the project written over; else those of its file, for the layers it has. And whatever is
    expected, no file has what was set in a project that is not in it: a value says in which one it was."""
    dice = random.Random(repr(clock))
    for time in range(TIMES):
        (tmp_path / str(time)).mkdir()
        desk = Desk(Computer(str(tmp_path / f"{time}.sqlite"), monkeypatch), tmp_path / str(time), clock)
        files, steps = ("a.qgz", "c.qgs", "p.qgs"), []
        # {file: (option, {layer: value})}; {file: the project in it}; the backups to start with what is kept of their file
        said, born, due = {}, {}, set()
        for name in files:
            born[name] = name[0]
            desk.puts(name, (name[0], "shared"))
            if dice.random() < 0.7:
                desk.reads(name)
                desk.sets(f"{name[0]} 0")
                said[name] = f"{name[0]} 0", dict.fromkeys(desk.layers, f"{name[0]} 0")

        def reads(name):
            layers = desk.holds[name]
            if name in due:
                due.discard(name)
                said[name] = _of_layers(said.get(name[:-1]), said.get(name), layers)
            option = desk.reads(name)[0]
            found = dict(desk.computer.sql("SELECT layer_id, meta_value FROM fm_project_layers_properties WHERE fk_project = ?",
                                           (desk.manager.project_uuid,)))
            assert all(value.split()[0] == born[name] for value in (*found.values(), option or born[name])), (steps, name)
            kept = said.get(name) or (None, {})
            assert (option, found) == kept, (steps, name)

        def opens(name, step):
            """FilterMate keeps something of each layer of a project it opens (insert_properties_to_spatialite)."""
            reads(name)
            if not (said.get(name) or (None, {}))[1]:
                desk.sets(f"{born[name]} {step}")
                said[name] = f"{born[name]} {step}", dict.fromkeys(desk.layers, f"{born[name]} {step}")

        shown = dice.choice(files)
        opens(shown, 0)
        for step in range(1, dice.randint(6, 16)):
            desk.later()
            word, name = dice.choice(("read", "backup", "backup", "set", "layers", "save", "over", "over", "twice", "delete",
                                      "touch", "as backup", "new", "alone", "backup alone")), dice.choice(files)
            backup, there = name + "~", {one.name for one in desk.folder.iterdir()}
            if (word in ("backup", "backup alone") and backup not in there
                    or word in ("read", "touch", "delete", "alone") and name not in there
                    or word == "backup alone" and backup in due  # nothing tells it from the one known before
                    or word == "delete" and dice.random() < 0.5 or word == "as backup" and not name.endswith(".qgs")):
                continue
            steps.append((word, name))
            if word in ("set", "layers"):
                if word == "layers" or not desk.layers:
                    desk._project(desk.path(shown) if shown else "", tuple(dice.sample(
                        (born[shown], f"{born[shown]}{step}", "shared"), dice.randint(1, 3))))
                value = f"{born[shown]} {step}"
                desk.sets(value)
                said[shown] = value, dict.fromkeys(desk.layers, value)
            elif word == "new":
                shown, born[""] = "", f"n{step}"
                desk.new(born[""], "shared")
                desk.sets(f"{born['']} {step}")
                said[""] = f"{born['']} {step}", dict.fromkeys(desk.layers, f"{born['']} {step}")
            elif word in ("read", "backup"):
                shown = name if word == "read" else backup
                opens(shown, step)
            elif word == "touch":
                desk.touches(name)
            elif word in ("alone", "backup alone"):  # another session of QGIS, FilterMate not opened
                shown = name if word == "alone" else backup
                if word == "alone" and name.endswith(".qgs"):
                    born[backup] = born[name]
                    due.add(backup)
                desk.alone(shown, desk.holds[shown])
                opens(shown, step)
            elif word == "delete":
                (desk.folder / name).unlink()
            else:
                target = {"save": shown or name, "as backup": backup}.get(word, name)
                its, value = born[shown], said.get(shown)  # its own backup may be the one on screen
                for _again in range(2 if word == "twice" and target != shown else 1):
                    desk.later()
                    aside, held = target + "~", target if (desk.folder / target).exists() else ""
                    if target.endswith(".qgs"):
                        if held:
                            born[aside] = born[target]
                            due.add(aside)
                    desk.writes(target)
                    if target != shown:
                        born[target] = its
                if target != shown:
                    assert desk.follows(target) in ("copied", "named"), steps
                    if target.endswith(".qgs") and aside in due and word != "twice":  # of the project written over
                        due.discard(aside)
                        said[aside] = said.get(target)
                    said[target] = value
                due.discard(target)
                shown = target
        for name in sorted(one.name for one in desk.folder.iterdir() if not one.name.endswith("~~")):
            reads(name)
        assert desk.left_behind() == [], steps
        if desk.computer.sql("SELECT 1 FROM sqlite_master WHERE name = 'fm_backups'"):
            assert all(name.endswith(".qgs~") for name, in desk.computer.sql("SELECT name FROM fm_backups")), steps
