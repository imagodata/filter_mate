# -*- coding: utf-8 -*-
"""The card of the panels the agent proposes (propose_panels), on real Qt widgets, offscreen (2026-12-13).

One box per panel, ticked; Create gives the ranks of the panels ticked and is greyed with none; Dismiss says no; a
line written on the card leaves it open; once finished, nothing can be clicked again. Loaded as
test_agent_code_card_qt.py loads the thread, on the binding of the run (PyQt5 or PyQt6).
"""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_panels_card_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        modules = [importlib.import_module(f"{_PKG}.{name}") for name in ("ui.widgets.agent_thread",
                                                                           "ui.styles.mockup_design")]
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return (app, *modules)


_APP, thread_module, design = _load()
TEXTS = {"heading": "Panels proposed for this project", "create": "Create", "dismiss": "Dismiss"}
PROPOSALS = [("Zones", "NRO → SRO → 4 network layers.", "list of NRO → SRO, Buildings"),
             ("By code_nro", "6 layers, each filtered by its own code_nro field.", "values of code_nro (Buildings)"),
             ("Explore R&D", "R&D: number of features.", "")]


@pytest.fixture
def card():
    shown = thread_module.PanelsCard(TEXTS, PROPOSALS)
    shown.restyle(design.tokens(False), False)
    shown.resize(380, 400)
    shown.show()
    _APP.processEvents()
    yield shown
    shown.close()
    shown.deleteLater()


def _texts(card):
    return [label.text() for label in card.findChildren(QtWidgets.QLabel) if not label.isHidden()]


def _signals(card):
    heard = {"create": [], "dismiss": []}
    card.create_requested.connect(lambda ranks: heard["create"].append(ranks))
    card.dismiss_requested.connect(lambda: heard["dismiss"].append(True))
    return heard


def test_one_box_per_panel_ticked_with_its_reason_and_widgets(card):
    assert [choice.text() for choice in card.choices] == ["Zones", "By code_nro", "Explore R&&D"]  # & kept, no shortcut
    assert all(choice.isChecked() and choice.isEnabled() for choice in card.choices)
    texts = _texts(card)
    assert texts[0] == TEXTS["heading"]
    assert "6 layers, each filtered by its own code_nro field." in texts and "values of code_nro (Buildings)" in texts
    assert "" not in texts  # no empty line for a panel without widgets in words
    assert card.create_button.isEnabled() and not card.done


def test_create_gives_the_panels_ticked_and_is_greyed_with_none(card):
    heard = _signals(card)
    card.choices[1].setChecked(False)
    card.create_button.click()
    assert heard["create"] == [[0, 2]] and not card.done  # the controller finishes it
    for choice in card.choices:
        choice.setChecked(False)
    assert not card.create_button.isEnabled()
    card.create_button.click()
    assert heard["create"] == [[0, 2]]


def test_a_line_on_the_card_leaves_it_open(card):
    heard = _signals(card)
    card.say("Wait for the end of the request, then click Create again.")
    assert "Wait for the end of the request, then click Create again." in _texts(card)
    assert not card.done and card.create_button.isVisible()
    card.create_button.click()
    assert heard["create"] == [[0, 1, 2]]


def test_once_finished_nothing_can_be_clicked_again(card):
    heard = _signals(card)
    card.finish("Created: Zones, By code_nro, Explore R&D. Undoing the step takes them back.")
    assert card.done and not card.create_button.isVisible() and not card.dismiss_button.isVisible()
    assert not any(choice.isEnabled() for choice in card.choices)
    assert "Created: Zones, By code_nro, Explore R&D. Undoing the step takes them back." in _texts(card)
    card.create_button.click()
    card.dismiss_button.click()
    assert heard == {"create": [], "dismiss": []}


def test_the_card_asks_what_create_makes_of_a_pair_the_duo_first():
    """2026-12-18: panels above and below, a duo, or a single one: the choice of the user, on the card."""
    forms = [("duo", "Duo: opens && filters"), ("apart", "Top and bottom"), ("single", "Single panel")]
    shown = thread_module.PanelsCard(dict(TEXTS, forms=forms), PROPOSALS)
    shown.restyle(design.tokens(True), True)
    shown.resize(380, 400)
    shown.show()
    _APP.processEvents()
    try:
        assert [radio.text() for radio in shown.forms] == ["Duo: opens &&&& filters", "Top and bottom", "Single panel"]
        assert shown.form() == "duo" and all(radio.isVisible() for radio in shown.forms)
        assert shown.forms[-1].geometry().bottom() < shown.create_button.geometry().top()
        shown.forms[2].click()
        assert shown.form() == "single" and not shown.forms[0].isChecked()
        assert shown.chosen() == [0, 1, 2]  # the boxes of the panels are not those of the form
        shown.finish("Created.")
        assert not any(radio.isEnabled() for radio in shown.forms) and shown.form() == "single"
    finally:
        shown.close()
        shown.deleteLater()


def test_a_card_without_forms_makes_what_it_always_made(card):
    assert card.forms == [] and card.form() == ""


def test_dismiss_says_no(card):
    heard = _signals(card)
    card.dismiss_button.click()
    assert heard["dismiss"] == [True] and heard["create"] == []


def test_the_thread_keeps_a_plain_text_of_the_card():
    thread = thread_module.AgentThread(lambda: design.tokens(False), lambda: False, lambda: None)
    shown = thread.add_panels_card(TEXTS, PROPOSALS)
    assert isinstance(shown, thread_module.PanelsCard)
    plain = thread.toPlainText()
    assert "Panels proposed for this project" in plain and "   Zones: NRO → SRO → 4 network layers." in plain
    thread.deleteLater()


# --- the plan of the agent: its widgets ticked one by one (27/12/2026) ----------------------------------------------------

PLAN = [("Communes", "above FILTERING", ("a list to choose from (nom)",)),
        ("R&D", "below", ("how many are left", "bars of the use (usage)", "a range of the height, long enough to wrap "
                          "on a second line of a narrow dock (hauteur)")),
        ("Notes", "", ())]


@pytest.fixture
def plan():
    shown = thread_module.PanelsCard(dict(TEXTS, create="Build"), PLAN)
    shown.restyle(design.tokens(False), False)
    shown.resize(320, shown.heightForWidth(320))  # as the thread sets it
    shown.show()
    _APP.processEvents()
    yield shown
    shown.close()
    shown.deleteLater()


def test_each_widget_of_a_plan_is_a_line_to_tick_under_its_panel(plan):
    assert [[part.text() for part in parts] for parts in plan.parts] == [list(widgets) for _t, _w, widgets in PLAN]
    assert all(part.isChecked() and part.isEnabled() and part.isVisible() for parts in plan.parts for part in parts)
    assert plan.kept() == {0: [0], 1: [0, 1, 2]} and plan.chosen() == [0, 1, 2]  # a panel with no widget keeps nothing
    first, second = plan.choices[1], plan.parts[1][0]
    assert second.geometry().left() > first.geometry().left() and second.geometry().top() > first.geometry().bottom()
    assert plan.parts[1][2].height() > plan.parts[1][0].height(), "a long line wraps, it does not widen the dock"
    assert plan.parts[1][0].accessibleName() == "R&D: how many are left"


def test_a_widget_unticked_is_not_kept_and_its_panel_stays(plan):
    heard = _signals(plan)
    plan.parts[1][1].click()
    plan.create_button.click()
    assert heard["create"] == [[0, 1, 2]] and plan.kept() == {0: [0], 1: [0, 2]}


def test_a_panel_left_with_no_widget_is_unticked_and_ticked_again_it_takes_them_back(plan):
    plan.parts[0][0].click()
    assert not plan.choices[0].isChecked() and plan.chosen() == [1, 2] and 0 not in plan.kept()
    plan.choices[0].click()
    assert plan.kept()[0] == [0] and plan.parts[0][0].isEnabled()


def test_a_panel_unticked_greys_its_widgets_and_keeps_what_was_left_of_them(plan):
    plan.parts[1][0].click()
    plan.choices[1].click()
    assert not any(part.isEnabled() for part in plan.parts[1]) and 1 not in plan.kept()
    plan.choices[1].click()
    assert all(part.isEnabled() for part in plan.parts[1]) and plan.kept()[1] == [1, 2]


def test_a_plan_finished_freezes_its_widgets_as_they_were(plan):
    plan.parts[1][0].click()
    plan.finish("Build these panels of the plan: “Communes”.")
    assert not any(part.isEnabled() for parts in plan.parts for part in parts)
    assert [part.isChecked() for part in plan.parts[1]] == [False, True, True]


def test_the_panels_proposed_keep_their_widgets_on_one_line(card):
    assert card.parts == [[], [], []] and card.kept() == {}
