# -*- coding: utf-8 -*-
"""
2026-12-28 (review): a text put between parentheses is ended first (``expression_combiner.closable``).

``"pop" > 3 -- the towns``, typed in EXPLORING or in a list of a panel, or the filter a layer had, took the closing
parenthesis in its comment wherever FilterMate wrote ``(text) AND ...`` by itself: the provider refused the filter, or
a list showed nothing. The combiners were corrected on 2026-12-27; these junctions write without them.
"""
import ast
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.modules import choosers, shared_choice
from filtermate_core.domain.source_capability import extent_expression, extent_subset_in, split_extent_subset
from filtermate_core.filter.expression_combiner import closable
from tests.unit.core.modules.test_pick_several import make
from tests.unit.core.modules.test_shared_choice import pick, quoted, spatial

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
NOTED = '"stars" > 3 -- the best'
CUT = extent_expression(0, 0, 100, 50)


@pytest.mark.parametrize("text, expected", [
    (NOTED, NOTED + "\n"),
    (NOTED + "\n", NOTED + "\n"),
    ('"a" = 1 --', '"a" = 1 --\n'),
    ("\"p\" = 'C:\\' -- l'eau", "\"p\" = 'C:\\' -- l'eau\n"),
    ('"a" = 1 /* never closed', '"a" = 1 /* never closed */'),
    ('"a" = 1 /*/', '"a" = 1 /*/ */'),
    ('"a" = 1 /* closed */', '"a" = 1 /* closed */'),
    ('"a" = 1 -- x\n AND "b" = 2', '"a" = 1 -- x\n AND "b" = 2'),
    ('"a" = \'x -- y\'', '"a" = \'x -- y\''),
    ('"a -- b"', '"a -- b"'),
    ('', ''),
])
def test_what_closable_ends(text, expected):
    assert closable(text) == expected


def test_the_expression_of_a_list_of_a_panel():
    row = make(key="id", mode=choosers.CUSTOM, expression=NOTED)
    assert choosers.condition_one(row, lambda name: f'"{name}"', repr) == f"({NOTED}\n)"


def test_the_lists_a_spatial_filter_reads():
    row = spatial()
    rows = [pick(mode=choosers.CUSTOM, expression=NOTED), pick(chosen=[4]), row]
    assert shared_choice.condition(row, rows, quoted, repr) == f'(({NOTED}\n)) AND ("id" IN (4))'


def test_the_filter_of_a_local_copy_given_back_to_its_service():
    tree = ast.parse((_ROOT / "adapters" / "qgis" / "stream_copy.py").read_text(encoding="utf-8"))
    node = next(node for node in tree.body if getattr(node, "name", "") == "for_service")
    node.returns = None
    for argument in node.args.args:
        argument.annotation = None
    scope = {"rules": SimpleNamespace(KIND_FEATURES="features"), "extent_subset_in": extent_subset_in, "closable": closable}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "stream_copy.py", "exec"), scope)  # nosec B102
    record = SimpleNamespace(kind="features", subset=CUT)
    given_back = scope["for_service"](None, record, NOTED)
    assert given_back == f"({NOTED}\n) AND {CUT}"
    assert split_extent_subset(given_back)[1] == (0, 0, 100, 50)


@pytest.mark.parametrize("path", [
    "core/modules/choosers.py", "core/modules/shared_choice.py", "ui/controllers/target_counts.py",
    "ui/controllers/exploring_controller.py", "adapters/public_api/project_control.py", "adapters/qgis/stream_copy.py",
    "filtermate_core/domain/cross_filter.py",
])
def test_no_text_goes_between_parentheses_as_it_is(path):
    """``f"({text}) AND ..."``, ``f"NOT ({text})"`` and a list of ``f"({text})"`` joined by AND."""
    source = (_ROOT / path).read_text(encoding="utf-8")
    as_it_is = r"\(\{(?!closable\()[^{}]*\}\)"
    assert re.findall(rf'f"{as_it_is} (?:AND|OR|\{{)[^"]*"|f"NOT {as_it_is}|AND "\.join\(f"{as_it_is}', source) == []
