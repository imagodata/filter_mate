# -*- coding: utf-8 -*-
"""The checks of the code the agent shows on a card, and the tool that carries it, without QGIS (2026-12-01)."""
import re

import pytest

from core.agent.code_checks import KINDS, MAX_CODE, NAME_PATTERN, code_problem, model_outline, reserved_name
from core.agent.families import CORE
from core.agent.tool_catalog import FAMILY_OUTSIDE, chat_tools, family_of

pytestmark = pytest.mark.unit

ALGORITHM_CLASS = '''from qgis.core import QgsProcessingAlgorithm


class Buffer10(QgsProcessingAlgorithm):
    def name(self):
        return "buffer10"

    def createInstance(self):
        return Buffer10()

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        return {}
'''

ALG_DECORATED = '''from qgis.processing import alg


@alg(name="hello", label="Hello", group="demo", group_label="Demo")
@alg.input(type=alg.SOURCE, name="INPUT", label="Input")
def hello(instance, parameters, context, feedback, inputs):
    return {}
'''


def test_a_syntax_error_names_its_line():
    assert code_problem("pyqgis", "x = 1\ny = (\n").startswith("line 2:")


def test_code_that_compiles_is_fine_and_never_runs():
    assert code_problem("pyqgis", "import os\nraise SystemExit(1)\n") == ""
    # what the parser lets through and the compiler refuses
    assert code_problem("pyqgis", "return 1\n").startswith("line 1:")


def test_a_processing_script_needs_an_algorithm_class_or_alg():
    assert "QgsProcessingAlgorithm" in code_problem("processing_script", "print('hi')\n")
    assert code_problem("processing_script", ALGORITHM_CLASS) == ""
    assert code_problem("processing_script", ALG_DECORATED) == ""
    dotted = ALGORITHM_CLASS.replace("(QgsProcessingAlgorithm)", "(core.QgsProcessingAlgorithm)")
    assert code_problem("processing_script", dotted) == ""


def test_a_class_missing_process_algorithm_is_named():
    problem = code_problem("processing_script", ALGORITHM_CLASS.replace("def processAlgorithm", "def other"))
    assert "processAlgorithm" in problem and "Buffer10" in problem


def test_a_processing_script_that_does_not_compile_says_the_line():
    assert code_problem("processing_script", ALGORITHM_CLASS + "\nx = (\n").startswith("line ")


def test_too_long_code_is_refused():
    assert "60000" in code_problem("pyqgis", "x = 1\n" * 12_000).replace(",", "").replace(" ", "")
    assert code_problem("pyqgis", "x" * MAX_CODE) == ""


def test_empty_code_and_an_unknown_kind_are_refused():
    assert code_problem("pyqgis", "  \n") and code_problem("processing_script", "")
    assert code_problem("shell", "ls") and code_problem("pyqgis", "x\0 = 1")


def test_a_model_has_no_code_to_check():
    assert code_problem("model", "") == ""


def test_the_outline_of_a_model_reads_its_definition():
    outline = dict(model_outline({"name": "m", "inputs": [{"name": "zone", "step": "b", "parameter": "INPUT"}],
                                  "steps": [{"id": "b", "algorithm_id": "native:buffer", "parameters": {}}],
                                  "outputs": [{"name": "out", "step": "b", "output": "OUTPUT"}]}))
    assert outline["Steps"] == ["b: native:buffer"] and outline["Inputs"] == ["zone"] and outline["Outputs"] == ["out"]


def test_the_outline_leaves_out_what_is_not_well_formed():
    assert model_outline("nope") == [("Inputs", []), ("Steps", []), ("Outputs", [])]
    outline = dict(model_outline({"inputs": "x", "steps": [1, {"id": "a", "algorithm_id": "native:buffer"}],
                                  "outputs": [None]}))
    assert outline == {"Inputs": [], "Steps": ["a: native:buffer"], "Outputs": []}


def test_show_code_is_read_only_chat_only_and_offered_outside_core():
    spec = next(tool for tool in chat_tools() if tool.name == "show_code")
    assert spec.read_only and spec.chat_only and "show_code" not in CORE
    assert spec.input_schema["properties"]["kind"]["enum"] == list(KINDS)
    assert family_of("show_code") == FAMILY_OUTSIDE
    assert spec.summary == "A script or a model as a card to install or save"


def test_the_schema_of_show_code_takes_what_the_checks_expect():
    schema = next(tool for tool in chat_tools() if tool.name == "show_code").input_schema
    assert schema["required"] == ["kind", "name", "summary"] and schema["additionalProperties"] is False
    assert set(schema["properties"]) == {"kind", "name", "summary", "code", "definition"}
    assert schema["properties"]["name"]["pattern"] == NAME_PATTERN
    assert schema["properties"]["summary"]["maxLength"] == 200 and schema["properties"]["code"]["maxLength"] == 60000
    assert re.fullmatch(NAME_PATTERN, "a" * 80) and not re.fullmatch(NAME_PATTERN, "a" * 81)
    assert not re.fullmatch(NAME_PATTERN, "1abc") and not re.fullmatch(NAME_PATTERN, "a-b")


def test_an_alg_function_needs_alg_itself_not_only_its_helpers():
    assert code_problem("processing_script", ALG_DECORATED.replace('@alg(name="hello", label="Hello", group="demo", '
                                                                   'group_label="Demo")\n', "")) != ""
    assert code_problem("processing_script", "@alg\ndef f():\n    pass\n") == ""


def test_a_warning_of_the_code_is_not_ours_to_print(recwarn):
    code = 'import re\nre.compile("\\d+")\n'  # the text holds a plain string with an invalid escape: "\d+"
    assert "\\d" in code
    assert code_problem("pyqgis", code) == ""
    assert code_problem("processing_script", code + ALGORITHM_CLASS) == ""
    assert len(recwarn) == 0


@pytest.mark.parametrize("character", ["\u202a", "\u202b", "\u202c", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068",
                                       "\u2069", "\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u2060", "\ufeff",
                                       "\u061c"])
@pytest.mark.parametrize("kind", ["pyqgis", "processing_script"])
def test_a_character_that_makes_code_read_otherwise_than_it_runs_is_refused_with_its_line(kind, character):
    """"Trojan Source": a bidirectional control or a character of no width shows the code otherwise than it runs."""
    code = ALGORITHM_CLASS.replace('return "buffer10"', f'return "buffer10{character}"')
    problem = code_problem(kind, code)
    assert problem.startswith("line 6: U+%04X" % ord(character)), problem


def test_a_hidden_character_in_a_comment_is_refused_too():
    assert code_problem("pyqgis", "x = 1\n# admin\u202e \u2066\n").startswith("line 2: U+202E")


def test_plain_unicode_is_fine():
    assert code_problem("pyqgis", "nom = 'Bâtiments — île de Ré'  # é, ü, ß, 東京\n") == ""


@pytest.mark.parametrize("name", ["CON", "con", "Prn", "AUX", "nul", "COM1", "com9", "LPT1", "lpt9", "COM0", "LPT0"])
def test_the_names_windows_keeps_for_its_devices(name):
    assert re.fullmatch(NAME_PATTERN, name) and reserved_name(name)


@pytest.mark.parametrize("name", ["console", "CON1", "com10", "lpt", "nul_points", "buffered", "auxiliary"])
def test_other_names_are_not_reserved(name):
    assert not reserved_name(name)
