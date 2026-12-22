# -*- coding: utf-8 -*-
"""The page « Add panels » of « + » (ui/widgets/ready_duos_page.py, PR 3 of the simplified creation of 22/12/2026): its
title, the number of panels on its button, and no « Build one by hand » (the menu of « + » has « Empty panel… »). The
whole way in a real QGIS is tests/qgis_headless/check_ready_duos.py."""
import importlib

import pytest

from .test_module_tab_qt import PKG, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
DUOS = [("Lieux", "Choice", "Type"), ("Note", "Comparison", "Note")]


@pytest.fixture
def page(real_qt):  # noqa: F811
    module = importlib.import_module(PKG + ".ui.widgets.ready_duos_page")
    controller = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    host = QtWidgets.QWidget()
    host.resize(380, 700)
    row = QtWidgets.QWidget(host)
    row.setFixedHeight(30)
    made = module.ReadyDuosPage(host, row)
    made.set_forms(controller.forms())
    host.show()
    yield made
    host.close()
    host.deleteLater()


def offers():
    return [("Lieux, in 2 duos", "Keys", DUOS, ""),
            ("Arrêts", "Guessed link", [("Arrêts", "Choice", "Quartier")], "Arrêts.quartier → Quartiers.nom",
             [("Arrêts", "Choice", "Ligne")]),
            ("Arbres", "Around", [("Arbres", "Choice", "Distance")], "", (), "FILTERING filters the layers you tick")]


def test_the_page_is_add_panels_without_build_by_hand(page):
    page.open_page(agent=True)
    title = page.findChild(QtWidgets.QLabel, "label_ready_duos_title")
    assert title.text() == "Add panels"
    assert page.findChild(QtWidgets.QPushButton, "pushButton_ready_duos_hand") is None
    assert not hasattr(page, "hand") and not hasattr(page, "by_hand")
    other = page.findChild(QtWidgets.QLabel, "label_ready_duos_other")
    assert other is not None and other.text() == "Something else?" and not other.isHidden()
    assert not page.agent.isHidden()
    page.close_page()
    page.open_page(agent=False)  # the agent turned off: nothing else is offered, nor the words that ask
    assert page.agent.isHidden() and other.isHidden()


def test_the_button_says_how_many_panels_it_adds(page):
    asked = []

    def counter(rank, confirmed, form):
        asked.append((rank, confirmed, form))
        return {0: 4 if form != "single" else 2, 1: 2 if confirmed else 1, 2: 1 if form == "above" else 2}[rank]
    page.counter = counter
    page.open_page(agent=True)
    page.set_offers(offers())
    assert page.add.text() == "Add 4 panels" and asked[-1] == (0, False, "duo")
    single = next(radio for radio in page.forms if radio.property("fm_form") == "single")
    single.click()
    assert page.add.text() == "Add 2 panels" and asked[-1][2] == "single"
    page.cards[1].radio.setChecked(True)
    assert page.add.text() == "Add the panel"  # one: not « Add 1 panels »
    page.cards[1].confirm.setChecked(True)
    assert page.add.text() == "Add 2 panels" and asked[-1] == (1, True, "single")
    page.cards[2].radio.setChecked(True)
    above = next(radio for radio in page.forms if radio.property("fm_form") == "above")
    above.click()
    assert page.add.text() == "Add the panel" and asked[-1] == (2, False, "above")
    page.counter = lambda rank, confirmed, form: 0  # nothing to tell: the word alone
    page._can_add()
    assert page.add.text() == "Add"
    page.counter = None
    page._can_add()
    assert page.add.text() == "Add"
