"""The language setting offers every catalogue the plugin ships (audit of 23/12/2026, A10: twelve of the 34 were only
reached by the language of QGIS)."""
import ast
import json
from pathlib import Path

from core.agent import setup_wizard

ROOT = Path(__file__).resolve().parents[2]
SETTING = json.loads((ROOT / "config" / "config.default.json").read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"][
    "LANGUAGE"]
CATALOGUES = {path.stem[len("FilterMate_"):] for path in (ROOT / "i18n").glob("FilterMate_*.ts")}


def _names():
    tree = ast.parse((ROOT / "ui" / "controllers" / "setup_wizard.py").read_text(encoding="utf-8"))
    return next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                and node.targets[0].id == "LANGUAGE_NAMES")


def test_every_catalogue_can_be_chosen_and_nothing_else():
    choices = SETTING["choices"]
    assert choices[0] == "auto" and len(set(choices)) == len(choices)
    assert set(choices[1:]) == CATALOGUES and len(CATALOGUES) >= 34


def test_each_choice_has_its_name_beside_it():
    # The tree shows « fr (Français) »: the names are in the order of the codes, « auto » has none (datatypes.py)
    labels = SETTING["available_translations"]
    assert [label.split(" (")[0] for label in labels] == SETTING["choices"][1:]
    assert all(label.endswith(")") and len(label.split(" (")[1]) > 2 for label in labels)


def test_the_guided_setup_names_every_language_and_offers_a_few():
    assert set(_names()) == CATALOGUES
    assert setup_wizard.LANGUAGES[0] == "auto" and set(setup_wizard.LANGUAGES[1:]) < CATALOGUES
    assert len(setup_wizard.LANGUAGES) <= 8  # a card, not a list
