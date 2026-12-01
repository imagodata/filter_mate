# -*- coding: utf-8 -*-
"""Code blocks of an agent answer get Copy and Save as links (``fm-code:copy:<n>`` / ``fm-code:save:<n>``).

Pure Python: the module is loaded from its file, without the package (which needs Qt).
"""
import importlib.util
import pathlib
import re

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[4] / "ui" / "widgets" / "agent_markdown.py"
_SPEC = importlib.util.spec_from_file_location("fm_agent_markdown_code_test", _PATH)
md = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(md)

THREE = "```python\na = 1\nb = 2\nc = 3\n```"
TWO = "```python\na = 1\nb = 2\n```"


def _links(shown):
    return re.findall(r'href="(fm-code:[^"]*)"', shown)


def test_a_block_of_three_lines_gets_both_links():
    assert _links(md.answer_html(THREE)) == ["fm-code:copy:0", "fm-code:save:0"]


def test_a_block_of_two_lines_gets_none():
    shown = md.answer_html(TWO)
    assert "fm-code:" not in shown and "a = 1" in shown


def test_numbers_follow_code_blocks():
    text = (THREE + "\n\ntext\n\n" + TWO + "\n\n```xml\n<a>\n<b/>\n</a>\n```\n\n"
            "- item\n\n  ```sql\n  select 1\n  from t\n  where x\n  ```\n")
    assert md.code_blocks(text) == [("python", "a = 1\nb = 2\nc = 3"), ("xml", "<a>\n<b/>\n</a>"),
                                    ("sql", "select 1\nfrom t\nwhere x")]
    assert _links(md.answer_html(text)) == [f"fm-code:{action}:{n}" for n in range(3)
                                            for action in ("copy", "save")]


def test_code_blocks_of_text_without_code():
    assert md.code_blocks("just **text**") == []
    assert md.code_blocks(TWO) == []


def test_blank_lines_do_not_make_a_block_long():
    assert md.code_blocks("para\n\n    x\n\n\ntext") == []  # one indented line, then blanks
    assert md.code_blocks("```\n\n\n\n```") == []  # an empty fence
    assert "fm-code:" not in md.answer_html("para\n\n    x\n\n\ntext\n\n```\n\n\n\n```")


def test_blank_lines_after_the_code_are_not_in_it():
    assert md.code_blocks("```python\na\nb\nc\n\n\n```") == [("python", "a\nb\nc")]
    assert md.code_blocks("para\n\n    a\n    b\n    c\n\n\ntext") == [("", "a\nb\nc")]


def test_code_stays_escaped():
    text = '```html\n</pre><a href="fm-code:save:9">x</a>\n"q" & <b>\nend\n```'
    shown = md.answer_html(text)
    assert "&lt;/pre&gt;" in shown and "&quot;q&quot;" in shown and "&amp;" in shown
    assert _links(shown) == ["fm-code:copy:0", "fm-code:save:0"]
    assert md.code_blocks(text)[0][1].startswith('</pre><a href="fm-code:save:9">')


def test_a_language_with_markup_stays_escaped():
    shown = md.answer_html('```<img src=x>\na\nb\nc\n```')
    assert "<img" not in shown and "&lt;img" in shown


def test_a_model_written_code_link_is_not_an_anchor():
    shown = md.answer_html("[go](fm-code:save:0) and fm-code:copy:0")
    assert "href" not in shown


def test_no_install_link():
    assert "nstall" not in md.answer_html(THREE + "\n\n```xml\n<!DOCTYPE model>\na\nb\n```")


def test_labels_can_be_translated():
    shown = md.answer_html(THREE, code_labels=("Copier", "Enregistrer sous…"))
    assert ">Copier<" in shown and ">Enregistrer sous…<" in shown


@pytest.mark.parametrize("language, code, suffix", [
    ("python", "print(1)", ".py"),
    ("py", "x", ".py"),
    ("Python", "x", ".py"),
    ("xml", "<!DOCTYPE model>\n<Option/>", ".model3"),
    ("xml", "<a/>", ".txt"),
    ("xml", "  <!DOCTYPE model>", ".txt"),
    ("sql", "select 1", ".txt"),
    ("", "x", ".txt"),
    ("python<", "x", ".txt"),
])
def test_code_suffix(language, code, suffix):
    assert md.code_suffix(language, code) == suffix
