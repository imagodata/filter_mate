# -*- coding: utf-8 -*-
"""Under the page of « + », a click on AGENT or EXPORTING in the row shows it (DuoView.choose): the page hides what is
open, its button is not checked, and the click took the panels back instead (18/12/2026)."""
from . import test_panels_apart_qt as apart

# The dock of the halves chosen separately (pytest finds its fixtures in this module's names).
loaded, dock = apart.loaded, apart.dock


def opened(dock):
    return dock.view._open_keys()


def test_agent_clicked_under_the_page_of_plus_shows_agent(dock):
    dock.view.set_apart(False)
    dock.settle()
    dock.open("agent")
    assert opened(dock)[0] == "agent"
    dock.view.row.set_creating(True)  # the page of « + » over AGENT
    dock.view.choose("agent")
    dock.settle()
    assert opened(dock)[0] == "agent"
    dock.view.row.set_creating(False)
    dock.view.choose("agent")  # AGENT in front: a click takes the panels back, as before
    dock.settle()
    assert opened(dock)[0] != "agent"


def test_exporting_clicked_under_the_page_of_plus_shows_exporting(dock):
    dock.view.set_apart(False)
    dock.settle()
    dock.open("exporting")
    assert opened(dock)[1] == "exporting"
    dock.view.row.set_creating(True)
    dock.view.choose("exporting")
    dock.settle()
    assert opened(dock)[1] == "exporting"
    dock.view.row.set_creating(False)
    dock.view.choose("exporting")
    dock.settle()
    assert opened(dock)[1] != "exporting"
