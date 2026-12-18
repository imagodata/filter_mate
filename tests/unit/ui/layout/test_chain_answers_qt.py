"""The entry of the list of the row, « Choose the upper and the lower panels separately » (Simon, 18/12/2026): it opens or
closes the chain of the splitter, and never links the panels in view; the chain does."""
import pytest

from .test_panels_apart_qt import A, B, C, D, dock, linking, loaded  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit


def entry(view):
    menu = view.row.more_menu()
    found = next((action for action in menu.actions() if action.objectName() == "action_duo_chain"), None)
    return menu, found


def test_the_entry_is_checked_with_the_two_rows_and_puts_them_together_without_linking(dock, linking):  # noqa: F811 - fixtures
    dock.sections.set_duos({A: B, C: D})
    dock.open(A, D)  # two panels in view, of two duos: the chain would link them
    assert dock.view.apart and dock.view.to_link() == (A, D)
    menu, action = entry(dock.view)
    assert action.text() == "Choose the upper and the lower panels separately" and action.isChecked()
    action.trigger()
    menu.deleteLater()
    dock.settle()
    assert not dock.view.apart and linking.asked == []  # one row again, no duo written
    assert dock.sections._mates == {A: B, B: A, C: D, D: C}


def test_the_entry_parts_the_halves_and_links_nothing(dock, linking):  # noqa: F811 - fixtures
    dock.sections.set_duos({A: B})
    dock.open(A, B)
    dock.view.set_apart(False)
    dock.settle()
    menu, action = entry(dock.view)
    assert not action.isChecked()
    action.trigger()
    menu.deleteLater()
    dock.settle()
    assert dock.view.apart and linking.asked == [] and dock.shown() == (A, B)


def test_the_chain_still_links_what_shows(dock, linking):  # noqa: F811 - fixtures
    dock.sections.set_duos({A: B, C: D})
    dock.open(A, D)
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [(A, D)] and dock.shown() == (A, D)
