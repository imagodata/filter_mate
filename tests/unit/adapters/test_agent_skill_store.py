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
        store.save(draft(store, title=f"Skill n{number}"))
    with pytest.raises(store.skills.SkillError) as full:
        store.save(draft(store))
    assert full.value.code == store.skills.TOO_MANY and len(store.skills.EXTRA) == store.skills.MAX_EXTRA


def test_a_skill_turned_off_is_neither_listed_nor_loaded_and_comes_back(store):
    made = store.save(draft(store), trusted=True)
    store.turn(made, False)
    store.refresh()
    assert store.skills.EXTRA == {} and store.OFF == {"naming": made}
    changed = store.save(draft(store, body="The year first."), made, trusted=True)  # changed while off: it stays off
    assert store.OFF == {"naming": changed} and store.skills.EXTRA == {}
    store.turn(changed, True)
    store.refresh()
    assert store.skills.EXTRA == {"naming": changed} and store.OFF == {} and json.loads(SETTINGS[store.OFF_KEY]) == []


def test_a_skill_of_the_project_turned_off_leaves_that_of_the_profile_on(store, tmp_path):
    (tmp_path / "project" / "naming").mkdir(parents=True)
    text = store.skill_files.written(draft(store), "naming")
    (tmp_path / "project" / "naming" / "SKILL.md").write_text(text, encoding="utf-8")
    store.refresh()
    theirs = store.skills.EXTRA["naming"]
    assert theirs.trust == "project"
    store.turn(theirs, False)
    mine = store.save(draft(store), trusted=True)
    assert mine.trust == "user" and mine.name == "naming"
    assert store.skills.EXTRA["naming"].trust == "user" and store.OFF["naming"] == theirs


def test_removed_goes_to_the_trash_and_a_new_one_of_that_name_is_on(store, tmp_path):
    made = store.save(draft(store), trusted=True)
    store.turn(made, False)
    store.refresh()
    assert store.remove(made) and (tmp_path / "trash" / "naming" / "SKILL.md").is_file()
    assert store.skills.EXTRA == {} and store.OFF == {}
    assert store.save(draft(store), trusted=True).name == "naming" and "naming" in store.skills.EXTRA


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
