# -*- coding: utf-8 -*-
"""The cards of EXPORTING with the real layout editor (review of 24/12/2026): its rows go and come back when a project
that arranged them opens, when an ordinary one follows, and when the panel that held one of them is deleted."""
import importlib
import types

import pytest

from .test_module_tab_qt import PKG, QtWidgets, _APP, host, layout_editor, model, real_qt  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit
ARRANGED = {"exporting": ["exporting.zip", "exporting.layers", "exporting.projection", "exporting.styles",
                          "exporting.format", "exporting.folder"]}


def settled():
    for _turn in range(8):
        _APP.processEvents()


@pytest.fixture
def duo(layout_editor):  # noqa: F811
    """What ``NativeDuo`` does of EXPORTING, over the real editor: refreshed by the rails, as in the dock."""
    editor, controller, _state, _project, dock, entries = layout_editor
    native_duo = importlib.import_module(PKG + ".ui.layout.native_duo")
    native_exporting = importlib.import_module(PKG + ".ui.layout.native_exporting")
    row = editor.rows["exporting.layers"]
    field = QtWidgets.QComboBox(row.control)
    row.control.layout().addWidget(field)
    fake = types.SimpleNamespace(
        cards=True, joined=False, _busy=False, _synced=False, _lent_placed=(), exported=field, _dock=dock,
        filtering=types.SimpleNamespace(holder=lambda: None), _band_to_come=lambda: False, _sync_export=lambda: None,
        exporting=native_exporting.ExportingCards(dock, editor, field), _editor=lambda: editor)
    fake.lent_rows = lambda: native_duo.NativeDuo.lent_rows(fake)

    def refresh():
        if fake._busy:
            return
        fake._busy = True
        try:
            fake._synced = False
            native_duo.NativeDuo._place_export(fake)
            native_duo.NativeDuo._place_lent(fake)
        finally:
            fake._busy = False
    dock._fm_native = fake
    dock._fm_sections.refresh_rails = refresh
    editor.session_changed.connect(refresh)
    refresh()
    settled()
    return types.SimpleNamespace(editor=editor, controller=controller, entries=entries, fake=fake, refresh=refresh)


def in_the_page(duo):
    """The rows and the cards the page of EXPORTING shows, from the top."""
    column = duo.editor.hosts["exporting"].values
    shown = [column.itemAt(place).widget() for place in range(column.count())]
    return [getattr(widget, "title", lambda: "")() or next(
        (name for name, row in duo.editor.rows.items() if row.holder is widget), widget.objectName())
        for widget in shown if widget is not None and not widget.isHidden()]


def as_cards(duo):
    return duo.fake.exporting.on and in_the_page(duo) == ["exporting.layers", "Format", "Destination"] and all(
        duo.editor.rows[name].holder.isHidden() and duo.editor.rows[name].button.isHidden()
        for name in duo.fake.exporting.lent())


def as_rows(duo, order):
    return not duo.fake.exporting.on and in_the_page(duo) == order and not any(
        duo.editor.rows[name].holder.isHidden() or duo.editor.rows[name].button.isHidden() for name in order)


def open_project(duo, rows=None):
    """Another project, with the layout ``rows`` or with none."""
    duo.editor.before_project_change()
    duo.entries.clear()
    if rows is not None:
        layout = importlib.import_module(PKG + ".core.modules.panel_layout").empty()
        layout["rows"] = rows
        importlib.import_module(PKG + ".ui.controllers.layout_editor").layout_store.write(layout, duo.editor.project)
    duo.editor.project_reloaded()
    settled()


def test_the_settings_of_an_export_stay_there_from_one_project_to_another(duo):
    assert as_cards(duo), in_the_page(duo)
    open_project(duo, ARRANGED)
    assert as_rows(duo, ARRANGED["exporting"]), in_the_page(duo)  # only « Layers to export » was left
    open_project(duo)
    assert as_cards(duo), in_the_page(duo)  # five empty rows, the cards nowhere
    open_project(duo, ARRANGED)
    open_project(duo, ARRANGED)
    assert as_rows(duo, ARRANGED["exporting"]), in_the_page(duo)


def test_a_row_lent_to_a_panel_comes_home_as_a_card_when_the_panel_goes(duo):
    editor = duo.editor
    panel = next(key for key in editor.hosts if key.startswith("module_"))
    assert editor.begin_panel("exporting")
    settled()
    assert not duo.fake.exporting.on
    assert editor.move_row("exporting.zip", panel, 0) is not False
    editor.finish()
    settled()
    assert not duo.fake.exporting.on and "exporting.zip" not in in_the_page(duo)
    duo.controller.delete(panel[len("module_"):])
    settled()
    assert as_cards(duo), in_the_page(duo)


def test_an_editor_that_cannot_place_now_is_asked_again(duo):
    """``sync`` says whether it placed the rows: what it could not is not taken for done."""
    editor, fake = duo.editor, duo.fake
    editor._project_changing = True
    assert editor.sync() is False
    fake.cards = False
    duo.refresh()
    assert not fake.exporting.on and fake._lent_placed is None
    editor._project_changing = False
    duo.refresh()
    settled()
    assert fake._lent_placed == () and len([name for name in in_the_page(duo) if name.startswith("exporting.")]) == 6
