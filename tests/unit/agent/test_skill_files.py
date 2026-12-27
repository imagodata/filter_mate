# -*- coding: utf-8 -*-
"""A skill of the user written by the form of the library, and what the form reads of a file (core/agent/skill_files.py)."""
import time
from dataclasses import replace
from pathlib import Path

import pytest

from core.agent import skill_files as sf
from core.agent import skills

pytestmark = pytest.mark.unit
FOLDER = Path("/profile/skills/any")
DRAFT = sf.Draft("Nommage : nos règles", "how this team names its layers", "# Naming\n\nThe theme comes first.\n---\nThen the year.")


@pytest.mark.parametrize("title, name", [
    ("Suivi des zones humides", "suivi-des-zones-humides"),
    ("Œuvres d'art & ponts", "oeuvres-d-art-ponts"),
    ("2024 : bilan", "bilan"),
    ("湿地の調査", "my-skill"),
    ("", "my-skill"),
    ("Cartography", "cartography-2"),  # a skill of FilterMate has it
    ("Connector Notion", "my-connector-notion"),
    ("Connector", "my-connector"),  # a second one would be connector-2, a name kept
    ("AUX", "my-aux"),  # a device of Windows: no folder of that name there
    ("Com1", "my-com1"),
    ("Un titre vraiment très long qui dépasse largement la place d'un nom de dossier", "un-titre-vraiment-tres-long-qui-depa"),
])
def test_the_name_of_the_folder_comes_from_the_title(title, name):
    assert sf.name_for(title) == name and skills.NAME.fullmatch(name)


def test_a_name_already_there_takes_a_number_whatever_its_case():
    assert sf.name_for("Naming", ["Naming", "naming-2"]) == "naming-3"


def test_what_is_written_is_read_back_as_it_was_typed():
    skill = sf.checked(sf.written(DRAFT, "naming"), FOLDER)
    assert (skill.name, skill.title, skill.summary) == ("naming", DRAFT.title, DRAFT.summary)
    assert skill.body.strip() == DRAFT.body and skill.version == 1 and skill.trust == "user"


def test_a_line_break_in_a_field_cannot_write_a_line_of_the_header():
    skill = sf.checked(sf.written(sf.Draft("Naming\nrequires: x", "when\n---\nname: other", "Do it."), "naming"), FOLDER)
    assert skill.name == "naming" and skill.title == "Naming requires: x" and skill.requires == ()


def test_a_skill_changed_keeps_the_keys_the_form_does_not_show():
    base = skills.Skill("naming", "Old", "old", "Old.", version=4, plugin_min="5.2.0", tools=("list_layers",),
                        requires=("run_pyqgis",), trust="user")
    changed = replace(sf.of(base), title=DRAFT.title, summary=DRAFT.summary, body=DRAFT.body)
    skill = sf.checked(sf.written(changed, "naming"), FOLDER)
    assert (skill.version, skill.plugin_min, skill.tools, skill.requires) == (5, "5.2.0", ("list_layers",), ("run_pyqgis",))


@pytest.mark.parametrize("change, code", [
    (dict(body="x" * skills.MAX_BODY), skills.TOO_LONG),
    (dict(body="é" * skills.MAX_FILE), skills.TOO_BIG),
    (dict(body="Read\u200b this."), skills.HIDDEN),
    (dict(body="Read \ud83d this."), skills.HIDDEN),  # half of an emoji
    (dict(body="  \n "), skills.HEADER),
    (dict(title=""), skills.HEADER),
    (dict(summary="s" * (skills.MAX_DESCRIPTION + 1)), skills.HEADER),
])
def test_what_the_agent_would_leave_out_is_refused_before_it_is_written(change, code):
    values = dict(title="Naming", summary="when", body="Do it.")
    values.update(change)
    with pytest.raises(skills.SkillError) as refused:
        sf.checked(sf.written(sf.Draft(**values), "naming"), FOLDER)
    assert refused.value.code == code


@pytest.mark.parametrize("text, name, expected", [
    # a skill of FilterMate
    ("---\nname: naming\ntitle: Our names\ndescription: how we name\nmetadata:\n  version: 3\n---\n\nDo it.\n", "",
     sf.Draft("Our names", "how we name", "Do it.")),
    # a skill of another tool: no title, keys FilterMate does not know, a description on several lines
    ("---\nname: pdf-tools\ndescription: >-\n  Use it when\n  a PDF comes.\nlicense: MIT\nallowed-tools: Bash\n---\n# PDF tools\n\nRead it.", "",
     sf.Draft("PDF tools", "Use it when a PDF comes.", "# PDF tools\n\nRead it.")),
    ("\ufeff---\r\nname: field-notes\r\ndescription: \"quoted: yes\"\r\n---\r\nJust do it.", "",
     sf.Draft("Field notes", "quoted: yes", "Just do it.")),
    # a page of notes
    ("Order the layers, then name them.", "my_notes", sf.Draft("My notes", "", "Order the layers, then name them.")),
    ("## Steps ##\nOne.", "x", sf.Draft("Steps", "", "## Steps ##\nOne.")),
    ("---\nno end of a header", "odd", sf.Draft("Odd", "", "---\nno end of a header")),
    ("", "", sf.Draft()),
    # what FilterMate says of a skill and the form does not show
    ("---\nname: naming\ntitle: Ours\ndescription: when\nmetadata:\n  version: 3\n  plugin_min: 5.2.0\n"
     "  tools: list_layers\n  requires: run_pyqgis\n---\nDo it.", "",
     sf.Draft("Ours", "when", "Do it.", plugin_min="5.2.0", tools=("list_layers",), requires=("run_pyqgis",))),
    # a description of several paragraphs, with a comment and a list beside it
    ("---\nname: x-tool\n# theirs\ndescription: |2-\n  First.\n\n  Second.\ntags:\n- a\n- b\n---\nDo it.", "",
     sf.Draft("X tool", "First. Second.", "Do it.")),
    # quotes: around the whole value only, and those inside as YAML writes them
    ("---\nname: x-tool\ndescription: \"naming\" and \"renaming\"\n---\nDo it.", "",
     sf.Draft("X tool", '"naming" and "renaming"', "Do it.")),
    ("---\nname: x-tool\ndescription: 'it''s\n  here'\n---\nDo it.", "", sf.Draft("X tool", "it's here", "Do it.")),
    ("---\nname: x-tool\ntitle: \"Names: ours\"\ndescription: \"when\"\n---\nDo it.", "",
     sf.Draft("Names: ours", "when", "Do it.")),
    # two rules in a page of notes are no header: nothing between them is lost
    ("---\nRemember the bridge.\n---\nThen the road.", "notes",
     sf.Draft("Notes", "", "---\nRemember the bridge.\n---\nThen the road.")),
    ("---\nNote: the bridge.\n---\nThen the road.", "notes",
     sf.Draft("Notes", "", "---\nNote: the bridge.\n---\nThen the road.")),
    ("---\nname: x\nRemember the bridge.\n---\nThen the road.", "notes",
     sf.Draft("Notes", "", "---\nname: x\nRemember the bridge.\n---\nThen the road.")),
    # keys written otherwise, and a list closed at the start of a line: the header is read all the same
    ("---\ntitle: Ours\ndate created: 2024-01-01\n\u00e9tiquettes: a\nallowed-tools: [\n  Bash\n]\ndescription: when\n---\nDo it.",
     "", sf.Draft("Ours", "when", "Do it.")),
    # a heading is not looked for in code, and keeps its own #
    ("```\n# a comment\n```\n## Read C#\nDo it.", "x", sf.Draft("Read C#", "", "```\n# a comment\n```\n## Read C#\nDo it.")),
])
def test_a_file_fills_the_form_whatever_its_header(text, name, expected):
    assert sf.draft(text, name) == expected


def test_the_built_in_skills_go_through_the_form_unchanged():
    for name, skill in skills.SKILLS.items():
        found = sf.draft((skills.SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8"))
        assert (found.title, found.summary, found.body) == (skill.title, skill.summary, skill.body.strip()), name


def test_a_long_line_is_read_at_once():
    started = time.monotonic()
    for text in ("# a" + " #" * 30000 + "x", "# a" + " " * 60000 + "x", "---\nname: x\ndescription: " + '"' * 60000 + "\n---\n"):
        sf.draft(text, "x")
    assert time.monotonic() - started < 1
