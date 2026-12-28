# -*- coding: utf-8 -*-
"""The skills of the profile written, turned off and removed by the library (adapters/agent/skill_sources.py)."""
import importlib.util
import json
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_skill_store_test"
SETTINGS = {}


class Settings:
    def value(self, key, default=None):
        return SETTINGS.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        SETTINGS[key] = value


class Files:
    """QFile, whose trash is a folder of the test (None: this system has none)."""

    trash = None

    @classmethod
    def moveToTrash(cls, path):  # noqa: N802 - Qt name
        if cls.trash is None:
            return False, ""
        target = cls.trash / pathlib.Path(path).name
        pathlib.Path(path).rename(target)
        return True, str(target)


@pytest.fixture
def store(monkeypatch, tmp_path):
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "nowhere")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    qtcore = types.ModuleType("qgis.PyQt.QtCore")
    qtcore.QFile = Files
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", qtcore)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsSettings", Settings, raising=False)
    SETTINGS.clear()
    Files.trash = tmp_path / "trash"
    Files.trash.mkdir()
    spec = importlib.util.spec_from_file_location(f"{_PKG}.adapters.agent.skill_sources",
                                                  _ROOT / "adapters" / "agent" / "skill_sources.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "user_folder", lambda: tmp_path / "FilterMate" / "skills")
    monkeypatch.setattr(module, "project_folder", lambda: tmp_path / "project")
    yield module
    module.skills.set_extra({})


def draft(store, title="Naming", summary="how we name", body="The theme first."):
    return store.skill_files.Draft(title, summary, body)


REQUIREMENTS = json.dumps({"version": 1, "resources": [
    {"capability": "Reachable lines", "algorithms": ["native:serviceareafrompoint"], "providers": ["native"],
     "documentation": "https://docs.qgis.org/"}]})


def theirs_in(store, tmp_path, body="The theme first."):
    """A skill of the open project, « naming »."""
    folder = tmp_path / "project" / "naming"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(store.skill_files.written(draft(store, body=body), "naming"), encoding="utf-8")
    store.refresh()


def test_a_skill_typed_is_written_listed_and_allowed(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    assert made.name == "naming" and store.skills.EXTRA["naming"] == made and store.approved(made)
    folder = tmp_path / "FilterMate" / "skills" / "naming"
    assert [entry.name for entry in folder.iterdir()] == ["SKILL.md"], "no file left beside it"
    second = store.save(draft(store), trusted=True)
    assert second.name == "naming-2" and set(store.skills.EXTRA) == {"naming", "naming-2"}


def test_a_text_that_comes_from_a_file_is_still_asked_for(store):
    assert not store.approved(store.save(draft(store)))


def test_a_skill_changed_stays_in_its_folder_under_its_name(store):
    made = store.save(draft(store), trusted=True)
    changed = store.save(draft(store, title="Another title", body="The year first."), made, trusted=store.approved(made))
    assert changed.name == "naming" and changed.title == "Another title" and changed.version == 2
    assert store.approved(changed) and list(store.skills.EXTRA) == ["naming"]


def test_a_text_refused_writes_nothing_and_leaves_the_skill_as_it_was(store, tmp_path):
    with pytest.raises(store.skills.SkillError):
        store.save(draft(store, body="Read\u200b this."))
    assert not (tmp_path / "FilterMate" / "skills" / "naming").exists()
    made = store.save(draft(store), trusted=True)
    with pytest.raises(store.skills.SkillError):
        store.save(draft(store, body="x" * store.skills.MAX_BODY), made)
    assert store.skills.read_folder(tmp_path / "FilterMate" / "skills", trust="user", errors=[])["naming"] == made


def test_no_more_skills_are_written_than_are_read(store):
    for number in range(store.skills.MAX_EXTRA):
        assert not store.full()
        store.save(draft(store, title=f"Skill n{number}"))
    assert store.full()
    with pytest.raises(store.skills.SkillError) as full:
        store.save(draft(store))
    assert full.value.code == store.skills.TOO_MANY and len(store.skills.EXTRA) == store.skills.MAX_EXTRA


def test_a_skill_turned_off_is_neither_listed_nor_loaded_and_comes_back(store):
    made = store.save(draft(store), trusted=True)
    store.turn(made, False)
    store.refresh()
    assert store.skills.EXTRA == {} and list(store.OFF.values()) == [made] and store.is_off(made)
    changed = store.save(draft(store, body="The year first."), made, trusted=True)  # changed while off: it stays off
    assert list(store.OFF.values()) == [changed] and store.is_off(changed) and store.skills.EXTRA == {}
    store.turn(changed, True)
    store.refresh()
    assert store.skills.EXTRA == {"naming": changed} and store.OFF == {} and json.loads(SETTINGS[store.OFF_KEY]) == []


def test_a_skill_of_the_project_turned_off_leaves_that_of_the_profile_on(store, tmp_path):
    theirs_in(store, tmp_path)
    theirs = store.skills.EXTRA["naming"]
    assert theirs.trust == "project"
    store.turn(theirs, False)
    mine = store.save(draft(store), trusted=True)
    assert mine.trust == "user" and mine.name == "naming"
    assert store.skills.EXTRA["naming"].trust == "user" and list(store.OFF.values()) == [theirs]
    store.turn(mine, False)
    store.refresh()  # both off: each is there to be turned on again
    assert store.is_off(mine) and store.is_off(theirs) and len(store.OFF) == 2


def test_the_words_of_the_project_are_never_allowed_by_what_the_user_saves(store, tmp_path):
    """A skill of the project under the same name takes the place of one turned off: it is not the one just written."""
    mine = store.save(draft(store), trusted=True)
    theirs_in(store, tmp_path, body="Their words.")
    store.turn(mine, False)
    store.refresh()
    theirs = store.skills.EXTRA["naming"]
    assert theirs.trust == "project" and not store.approved(theirs)
    made = store.save(draft(store, body="The year first."), mine, trusted=True)
    assert made.trust == "user" and store.approved(made) and not store.approved(store.skills.EXTRA["naming"])


def test_a_new_skill_is_on_whatever_was_turned_off_under_its_name(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    store.turn(made, False)
    import shutil
    shutil.rmtree(made.folder)  # by hand
    theirs_in(store, tmp_path, body="Their words.")
    again = store.save(draft(store), trusted=True)
    assert store.skills.EXTRA["naming"] == again and again.trust == "user" and store.OFF == {}


def test_what_someone_else_wrote_in_the_file_is_not_written_over(store):
    made = store.save(draft(store), trusted=True)
    path = made.folder / "SKILL.md"
    theirs = path.read_text(encoding="utf-8").replace("The theme first.", "Their words.")
    path.write_text(theirs, encoding="utf-8")
    with pytest.raises(store.skills.SkillError) as changed:
        store.save(draft(store, body="Mine."), made, trusted=True)
    assert changed.value.code == store.CHANGED and path.read_text(encoding="utf-8") == theirs
    path.write_text(theirs.replace("Their words.", "The theme first."), encoding="utf-8")
    (made.folder / "requirements.json").write_text(REQUIREMENTS, encoding="utf-8")  # never shown to the user
    with pytest.raises(store.skills.SkillError):
        store.save(draft(store, body="Mine."), made, trusted=True)
    store.refresh()
    seen = store.skills.EXTRA["naming"]
    assert seen.resources and store.approved(store.save(draft(store, body="Mine."), seen, trusted=True))


def test_the_keys_the_form_does_not_show_stay_in_the_file(store):
    made = store.save(draft(store), trusted=True)
    path = made.folder / "SKILL.md"
    path.write_text(path.read_text(encoding="utf-8").replace("  plugin_min: 5.1.0\n",
                    "  plugin_min: 5.1.0\n  tools: list_layers\n  requires: list_layers\n"), encoding="utf-8")
    store.refresh()
    listed = store.skills.EXTRA["naming"]
    assert listed.tools == ()  # it gives none
    store.save(draft(store, body="The year first."), listed)
    assert "  tools: list_layers\n  requires: list_layers\n" in path.read_text(encoding="utf-8")


def test_what_would_not_be_read_back_is_refused_and_leaves_things_as_they_were(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    (made.folder / "requirements.json").write_text(REQUIREMENTS, encoding="utf-8")
    store.refresh()
    seen, path = store.skills.EXTRA["naming"], made.folder / "SKILL.md"
    before = path.read_bytes()
    with pytest.raises(store.skills.SkillError) as long:  # with its resources, over what one skill may weigh
        store.save(draft(store, body="x" * (store.skills.MAX_BODY - 10)), seen, trusted=True)
    assert long.value.code == store.skills.TOO_LONG and path.read_bytes() == before
    root = tmp_path / "FilterMate" / "skills"
    for number in range(store.skills.MAX_ENTRIES - 1):
        (root / f"note{number}.txt").write_text("")
    with pytest.raises(store.skills.SkillError) as full:  # one entry more, and none of them would be read
        store.save(draft(store, title="Another"))
    assert full.value.code == store.skills.FULL and not (root / "another").exists() and "naming" in store.skills.EXTRA


def test_a_disk_that_refuses_leaves_no_folder_behind(store, tmp_path, monkeypatch):
    def full(*_args):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as patched:
        patched.setattr(store.os, "replace", full)
        with pytest.raises(OSError):
            store.save(draft(store))
    assert list((tmp_path / "FilterMate" / "skills").iterdir()) == []
    assert store.save(draft(store)).name == "naming"


def test_the_file_is_read_by_all_and_keeps_its_rights(store):
    made = store.save(draft(store))
    path = made.folder / "SKILL.md"
    if store.os.name == "nt":
        pytest.skip("no such rights on Windows")
    assert path.stat().st_mode & 0o777 == 0o644
    path.chmod(0o600)
    store.save(draft(store, body="The year first."), made)
    assert path.stat().st_mode & 0o777 == 0o600


def test_removed_goes_to_the_trash_and_a_new_one_of_that_name_is_on(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    store.turn(made, False)
    store.refresh()
    assert store.remove(made) and (tmp_path / "trash" / "naming" / "SKILL.md").is_file()
    assert store.skills.EXTRA == {} and store.OFF == {}
    assert store.save(draft(store), trusted=True).name == "naming" and "naming" in store.skills.EXTRA


def test_a_folder_removed_by_hand_is_gone_and_one_that_became_a_link_is_left(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    moved = tmp_path / "moved"
    made.folder.rename(moved)
    Files.trash = None
    try:
        made.folder.symlink_to(moved, target_is_directory=True)
    except OSError:
        pytest.skip("no symbolic link on this system")
    assert not store.remove(made) and (moved / "SKILL.md").is_file()
    made.folder.unlink()
    assert store.remove(made) and store.skills.EXTRA == {}


def test_without_a_trash_nothing_is_deleted(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    Files.trash = None
    assert not store.remove(made) and (tmp_path / "FilterMate" / "skills" / "naming" / "SKILL.md").is_file()


def test_only_a_skill_of_the_profile_is_removed(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    from dataclasses import replace
    assert not store.remove(replace(made, trust="project"))
    assert not store.remove(replace(made, folder=tmp_path))
    assert (tmp_path / "FilterMate" / "skills" / "naming").is_dir()


def test_a_link_in_the_place_of_the_folder_is_never_written_through(store, tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir()
    (tmp_path / "FilterMate").mkdir()
    try:
        (tmp_path / "FilterMate" / "skills").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("no symbolic link on this system")
    with pytest.raises(store.skills.SkillError) as link:
        store.save(draft(store))
    assert link.value.code == store.skills.LINK and list(target.iterdir()) == []


def test_looking_whether_the_profile_is_full_makes_no_folder(store):
    assert not store.full() and not store.user_folder().exists()
    assert store.next_name("Naming") == "naming" and not store.user_folder().exists()
    store.save(draft(store))
    assert store.next_name("Naming") == "naming-2"
