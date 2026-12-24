# -*- coding: utf-8 -*-
"""What the screen says of the skills: a title and a family for each, and why one of the user was left out."""
import importlib
import sys
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
_PKG = "fm_skill_names"
_ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module")
def names():
    package = types.ModuleType(_PKG)
    package.__path__ = [str(_ROOT)]
    sys.modules[_PKG] = package
    for sub in ("core", "core.agent", "ui", "ui.controllers"):
        module = types.ModuleType(f"{_PKG}.{sub}")
        module.__path__ = [str(_ROOT / sub.replace(".", "/"))]
        sys.modules[f"{_PKG}.{sub}"] = module
    module = importlib.import_module(f"{_PKG}.ui.controllers.agent_skill_names")
    module._tr = lambda text: text
    yield module
    for name in [name for name in sys.modules if name == _PKG or name.startswith(_PKG + ".")]:
        del sys.modules[name]


def test_every_skill_of_the_chat_has_its_title_and_its_family(names):
    chat = {name: skill for name, skill in names.skills.SKILLS.items() if "chat" in skill.audience}
    assert names.titles() == {name: skill.title for name, skill in chat.items()}
    placed = [name for _key, listed in names.FAMILIES for name in listed]
    assert sorted(placed) == sorted(chat)  # each once


def test_the_list_goes_by_family_then_the_skills_of_the_user_then_the_connectors(names):
    listed = sorted(["connector-b", "zebra", "modules", "open-data", "aside", "cartography"], key=names.rank)
    assert listed == ["open-data", "cartography", "modules", "aside", "zebra", "connector-b"]
    assert [names.family(name) for name in listed] == [
        "Data", "Map and styles", "Panels", "Your skills", "Your skills", "Connectors"]


def test_the_words_of_a_skill_from_elsewhere_are_never_its_title(names):
    names.skills.EXTRA["mine"] = names.skills.Skill(name="mine", title="UNREAD", summary="UNREAD", body="b", trust="user")
    try:
        assert names.title("mine") == "" and names.title("connector-x") == "" and names.title("unknown") == ""
        assert names.title("modules") == "Create custom panels and their widgets"
    finally:
        names.skills.EXTRA.clear()


def test_every_reason_is_said_with_its_figures(names):
    out = names.skills.LeftOut
    skills = names.skills
    assert names.left_out(out("a", "x", skills.TOO_LONG, "user", size=9500, limit=9000)) == (
        "Its instructions hold 9500 characters: 9000 at most. Cut it in two.")
    assert "6.0.0" in names.left_out(out("a", "x", skills.LATER, "user", version="6.0.0"))
    values = dict(size=1, limit=2, file="SKILL.md", version="6.0.0", given="b", where="U+200B at line 3", error="OSError")
    for code in (skills.TOO_BIG, skills.OTHER_NAME, skills.TAKEN, skills.IN_PROFILE, skills.KEPT_NAME, skills.LINK,
                 skills.HIDDEN, skills.TOO_MANY, skills.UNREADABLE, skills.FULL):
        said = names.left_out(out("a", "x", code, "user", **values))
        assert "{" not in said and "standard" not in said, (code, said)
    assert names.left_out(out("a", "the header has no title", skills.HEADER, "user")) == (
        "Its header does not follow the standard: the header has no title")


def test_each_reason_the_reader_gives_holds_what_its_words_need(names, tmp_path):
    """The figures come from core/agent/skills.py, the words from here: a value renamed on one side raised."""
    skills = names.skills
    header = "---\nname: {}\ntitle: T\ndescription: D\nmetadata:\n  plugin_min: {}\n---\n\n{}\n"
    for folder, text in (("long", header.format("long", "5.1.0", "x" * 9001)), ("later", header.format("later", "9.0.0", "x")),
                         ("big", "x" * 70000), ("named", header.format("other", "5.1.0", "x")), ("bare", "nothing"),
                         ("hidden", header.format("hidden", "5.1.0", "\u200b")), ("modules", header.format("modules", "5.1.0", "x"))):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "SKILL.md").write_text(text, encoding="utf-8")
    (tmp_path / "binary").mkdir()
    (tmp_path / "binary" / "SKILL.md").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "needs").mkdir()
    (tmp_path / "needs" / "SKILL.md").write_text(header.format("needs", "5.1.0", "x"), encoding="utf-8")
    (tmp_path / "needs" / "requirements.json").write_text("{", encoding="utf-8")
    errors = []
    assert skills.read_folder(tmp_path, trust="user", errors=errors, reserved=skills.RESERVED, running="5.1.5") == {}
    assert {line.name: line.code for line in errors} == {
        "long": "too_long", "later": "later", "big": "too_big", "named": "other_name", "bare": "header", "hidden": "hidden",
        "modules": "taken", "binary": "unreadable", "needs": "resources"}
    assert all(names.left_out(line) for line in errors)
    # Its header is right: the fault is said of the file that has it
    assert next(names.left_out(line) for line in errors if line.name == "needs") == (
        "Its file requirements.json does not follow the standard: requirements.json is not valid JSON")


def test_a_folder_with_too_many_entries_is_said_not_read(names, tmp_path, monkeypatch):
    """It was said « 2 at most are read » while none was."""
    monkeypatch.setattr(names.skills, "MAX_ENTRIES", 2)
    for number in range(3):
        (tmp_path / ("s%d" % number)).mkdir()
    errors = []
    assert names.skills.read_folder(tmp_path, trust="user", errors=errors) == {}
    assert [names.left_out(line) for line in errors] == ["This folder holds more than 2 entries: none is read."]
