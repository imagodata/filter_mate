"""« Duo undone: Undo » in the upper panel when the chain makes a duo that undoes another one (Simon, 18/12/2026), and
the line that offers it (ui/widgets/undo_line.py), with real Qt controls."""
import importlib
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import PKG, QtWidgets, model  # noqa: F401
from .test_module_tab_qt import host, layout_editor, real_qt  # noqa: F401 - fixtures
from .test_panel_duos_qt import three  # noqa: F401 - fixture

pytestmark = pytest.mark.unit
lines = importlib.import_module(PKG + ".ui.widgets.undo_line")
_APP = QtWidgets.QApplication.instance()


def settle():
    for _turn in range(4):
        _APP.processEvents()


def wait(ms):
    deadline = importlib.import_module("time").monotonic() + ms / 1000
    while importlib.import_module("time").monotonic() < deadline:
        _APP.processEvents()
        importlib.import_module("time").sleep(0.01)
    settle()


@pytest.fixture
def page():
    made = QtWidgets.QWidget()
    made.resize(320, 400)
    made.show()
    settle()
    yield made
    made.close()
    made.deleteLater()
    settle()


# --- the line ---------------------------------------------------------------------------------------------------------

def test_the_line_stands_over_the_foot_of_its_host_and_undo_takes_it_away(page):
    asked = []
    line = lines.offer_undo(page, "Duo undone: “A” and “B”.", lambda: asked.append(True) or "")
    settle()
    assert line.isVisible() and line.text() == "Duo undone: “A” and “B”." and line.button.text() == "Undo"
    assert line.geometry().bottom() <= page.height() and page.height() - line.geometry().bottom() <= 10
    assert line.width() >= page.width() - 2 * lines.MARGIN - 1
    assert lines.shown_line(page) is line
    line.button.click()
    settle()
    assert asked == [True] and lines.shown_line(page) is None and not line.offers()


def test_a_refusal_is_said_in_the_line_without_undo(page):
    line = lines.offer_undo(page, "Done.", lambda: "Nothing to undo.")
    line.button.click()
    settle()
    assert line.text() == "Nothing to undo." and not line.button.isVisible() and line.isVisible()
    line.button.click()  # used: never called twice
    assert line.text() == "Nothing to undo."


def test_a_refusal_for_now_keeps_undo_and_its_time(page):
    asked = []

    def undo():
        asked.append(True)
        return lines.Later("Wait for filtering to finish.") if len(asked) == 1 else ""
    line = lines.offer_undo(page, "Done.", undo, seconds=0.6)
    wait(350)
    line.button.click()
    settle()
    assert line.text() == "Wait for filtering to finish." and line.button.isVisible() and line.offers()
    wait(350)
    assert line.offers()  # its time started again at the click
    line.button.click()
    settle()
    assert asked == [True, True] and not line.offers() and lines.shown_line(page) is None


def test_an_error_in_undo_is_said_and_not_raised(page):
    def fails():
        raise RuntimeError("boom")
    line = lines.offer_undo(page, "Done.", fails)
    line.button.click()
    settle()
    assert line.text() == "It could not be undone." and line.isVisible()


def test_a_new_offer_takes_the_place_of_the_last_one(page):
    first = lines.offer_undo(page, "First.", lambda: "")
    second = lines.offer_undo(page, "Second.", lambda: "")
    settle()
    assert not first.offers() and lines.shown_line(page) is second


def test_the_line_goes_by_itself_by_its_cross_and_with_its_host(page):
    line = lines.offer_undo(page, "Soon gone.", lambda: "", seconds=0.05)
    wait(300)
    assert not line.offers()
    crossed = lines.offer_undo(page, "Closed.", lambda: "")
    crossed.close_button.click()
    assert not crossed.offers()
    back = lines.offer_undo(page, "Laid out again.", lambda: "")
    page.hide()
    page.show()
    wait(lines.HIDDEN_MS + 100)
    assert back.offers()  # hidden and shown again at once: the line stays
    hidden = lines.offer_undo(page, "Hidden.", lambda: "")
    page.hide()
    wait(lines.HIDDEN_MS + 100)
    assert not hidden.offers()


def test_the_line_follows_the_width_of_its_host(page):
    line = lines.offer_undo(page, "A sentence long enough to wrap on two lines when the panel is narrow.", lambda: "")
    page.resize(200, 400)
    settle()
    assert line.width() == 200 - 2 * lines.MARGIN and line.geometry().bottom() < 400


def test_a_page_that_scrolls_keeps_the_line_at_the_foot_of_what_shows():
    """A panel of the upper stack scrolls in an area of its own (dock_chrome._wrap_top): the line stays in sight."""
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    tall = QtWidgets.QWidget()
    tall.setMinimumHeight(1200)
    area.setWidget(tall)
    area.resize(320, 300)
    area.show()
    settle()
    try:
        line = lines.offer_undo(tall, "Duo undone.", lambda: "")
        settle()
        viewport = area.viewport().height()
        assert 0 <= line.y() + tall.y() and line.geometry().bottom() + tall.y() <= viewport
        assert viewport - (line.geometry().bottom() + tall.y()) <= 10
        area.verticalScrollBar().setValue(500)  # scrolled: the line follows the foot of the area
        settle()
        assert tall.y() < 0 and line.geometry().bottom() + tall.y() <= viewport
        assert viewport - (line.geometry().bottom() + tall.y()) <= 10
        area.resize(320, 420)
        settle()
        viewport = area.viewport().height()
        assert viewport - (line.geometry().bottom() + tall.y()) <= 10
    finally:
        area.close()
        area.deleteLater()
        settle()


def test_the_line_stands_over_the_foot_of_the_panel_never_under_it(page):
    footer = QtWidgets.QWidget(page)
    footer.setObjectName(importlib.import_module(PKG + ".ui.widgets.panel_footer").FOOTER_NAME)
    footer.setGeometry(0, 360, 320, 40)
    footer.show()
    settle()
    line = lines.offer_undo(page, "Duo undone.", lambda: "")
    settle()
    assert line.geometry().bottom() < footer.y()
    footer.raise_()  # the foot raises itself as it says its state: the two never overlap
    footer.setGeometry(0, 340, 320, 60)
    settle()
    assert line.geometry().bottom() < footer.y()
    footer.hide()
    settle()
    assert page.height() - line.geometry().bottom() <= 10


def test_the_line_leaves_the_margin_of_actions_free(page):
    """The buttons of the margin float over the panel (ActionMargin): the line starts right of them."""
    actions = QtWidgets.QWidget(page)
    actions.setObjectName(lines.ACTIONS_NAME)
    actions.setGeometry(0, 0, 40, 400)
    actions.show()
    settle()
    line = lines.offer_undo(page, "Duo undone.", lambda: "")
    settle()
    assert line.x() > actions.geometry().right() and line.geometry().right() >= page.width() - lines.MARGIN - 1
    actions.hide()  # a lower panel, or a panel being edited: no margin, the whole width
    settle()
    assert line.x() == lines.MARGIN and line.width() == page.width() - 2 * lines.MARGIN


# --- the chain --------------------------------------------------------------------------------------------------------

def test_a_duo_the_chain_undoes_is_said_in_the_panel_above_and_undo_gives_it_back(three):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    titles = {module["id"]: module["title"] for module in state.data}
    assert ctrl.link("module_m3", "module_m2") is True
    assert model.duos(state.data) == {"m3": "m2"}
    line = lines.shown_line(ctrl.tab("m3"))
    assert line is not None and line.text() == f"Duo undone: “{titles['m3']}” and “{titles['m1']}”."
    line.button.click()
    settle()
    assert model.duos(state.data) == {"m3": "m1"} and not line.offers()


def test_undo_parts_the_halves_the_chain_joined(three):  # noqa: F811 - fixtures
    """Each half had its row: the chain joined them when it linked; Undo gives the two rows back (Simon, 20/12/2026)."""
    ctrl, state, dock = three
    asked = []
    view = dock._fm_sections.view = types.SimpleNamespace(apart=True, set_apart=lambda apart: asked.append(apart))
    ctrl.set_mate("m3", "m1")
    assert ctrl.link("module_m3", "module_m2") is True
    view.apart = False  # what DuoView.pull does once the link is made
    lines.shown_line(ctrl.tab("m3")).button.click()
    settle()
    assert model.duos(state.data) == {"m3": "m1"} and asked == [True]


def test_undo_leaves_one_row_when_the_halves_were_joined_already(three):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    asked = []
    view = dock._fm_sections.view = types.SimpleNamespace(apart=False, set_apart=lambda apart: asked.append(apart))
    ctrl.set_mate("m3", "m1")
    ctrl.link("module_m3", "module_m2")
    lines.shown_line(ctrl.tab("m3")).button.click()
    settle()
    assert model.duos(state.data) == {"m3": "m1"} and asked == [] and not view.apart


def test_undo_is_refused_once_the_duos_changed(three):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    ctrl.link("module_m3", "module_m2")
    line = lines.shown_line(ctrl.tab("m3"))
    ctrl.set_mate("m3", "")
    line.button.click()
    settle()
    assert line.text() == "Nothing to undo: the duos changed since." and model.duos(state.data) == {}


def test_undo_is_refused_once_a_panel_of_the_duo_is_gone(three):  # noqa: F811 - fixtures
    """A panel removed and another one made in its place, under the id it freed: the duo of then is not given to it."""
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    ctrl.link("module_m3", "module_m2")
    line = lines.shown_line(ctrl.tab("m3"))
    ctrl.delete("m1")
    ctrl.create("Made since", source_id="m2")
    assert "m1" in {module["id"] for module in state.data}
    line.button.click()
    settle()
    assert line.text() == "Nothing to undo: the duos changed since." and model.duos(state.data) == {"m3": "m2"}


def test_undo_keeps_a_zone_that_only_the_duo_of_now_reads(three, monkeypatch):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    ctrl.link("module_m3", "module_m2")
    line = lines.shown_line(ctrl.tab("m3"))
    monkeypatch.setattr(ctrl, "_zone_left", lambda *_args: ("Above", "Second"))
    line.button.click()
    settle()
    assert line.text() == "Not linked: “Above” would lose its zone, which “Second” reads."
    assert model.duos(state.data) == {"m3": "m2"}


def test_undo_says_so_when_nothing_could_be_written(three, monkeypatch):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    ctrl.link("module_m3", "module_m2")
    line = lines.shown_line(ctrl.tab("m3"))
    monkeypatch.setattr(ctrl, "save", lambda _modules: None)  # the project loads or closes
    line.button.click()
    settle()
    assert line.text() == "It could not be undone." and line.button.isHidden() and model.duos(state.data) == {"m3": "m2"}


def test_a_line_that_cannot_show_leaves_the_link_made(three, monkeypatch):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller")
    monkeypatch.setattr(controller, "offer_link_undo", Mock(side_effect=RuntimeError("tab deleted")))
    assert ctrl.link("module_m3", "module_m2") is True and model.duos(state.data) == {"m3": "m2"}


def test_undo_waits_for_a_panel_at_work(three, monkeypatch):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    ctrl.link("module_m3", "module_m2")
    line = lines.shown_line(ctrl.tab("m3"))
    monkeypatch.setattr(ctrl, "working", lambda: True)
    line.button.click()
    settle()
    assert line.text() == "Wait for filtering to finish." and model.duos(state.data) == {"m3": "m2"}
    assert line.offers() and not line.button.isHidden()  # a refusal for now: « Undo » stays
    monkeypatch.setattr(ctrl, "working", lambda: False)
    line.button.click()
    settle()
    assert model.duos(state.data) == {"m3": "m1"} and not line.offers()


def test_a_link_that_undoes_nothing_says_nothing(three):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    assert ctrl.link("module_m3", "module_m1") is True
    assert lines.shown_line(ctrl.tab("m3")) is None


def test_a_link_refused_offers_nothing(three, monkeypatch):  # noqa: F811 - fixtures
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    monkeypatch.setattr(ctrl, "save", Mock(side_effect=model.ModuleError("Wait for the panel.")))
    assert ctrl.link("module_m3", "module_m2") is False
    assert lines.shown_line(ctrl.tab("m3")) is None
