"""What the edit mode says and shows (audit of 2026-12-08, lot 5: frictions 7, 8, 11 to 13, M8)."""
import importlib
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtWidgets, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit


def _said(monkeypatch, name):
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, name, lambda words, *_rest, **_kw: said.append(words) or QtWidgets.QWidget())
    return said


def _move_first_row_down(editor, host="filtering"):
    names = list(editor.positions()[host])
    assert editor.move_row(names[0], host, 1)


def test_undo_and_redo_of_the_session_stay_in_place_greyed(layout_editor):
    """Friction 12: hidden then shown, they moved the other buttons at the first change."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    for button in (editor.undo_button, editor.redo_button):
        assert not button.isHidden() and not button.isEnabled()
    _move_first_row_down(editor)
    assert editor.undo_button.isEnabled() and not editor.redo_button.isEnabled()
    assert not editor.redo_button.isHidden()


def test_the_question_of_discard_names_the_panels(layout_editor):
    """Friction 11: it said "this panel" for a session of every panel too."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    assert editor.discard_question() == "Discard the changes made to FILTERING?"
    assert editor.move_row(editor.positions()["filtering"][0], "module_m1", 0)
    assert editor.discard_question() == "Discard the changes made to FILTERING, Zones?"
    assert editor.widen()
    assert editor.discard_question() == "Discard the changes made to every panel?"


def test_a_session_left_for_another_panel_says_its_changes_are_kept(layout_editor, monkeypatch):
    """Friction 8: opening the session of another panel ended this one without a word."""
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    assert editor.begin_panel("module_m1")
    assert said == ["Editing of FILTERING ended: its changes are kept."]


def test_a_session_left_without_a_change_says_nothing(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    assert editor.begin_panel("module_m1")
    assert editor.finish()
    assert said == []


def test_done_says_nothing(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    assert editor.finish() and said == []


def test_a_session_ended_by_the_dock_hidden_says_its_changes_are_kept(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    dock.hide()
    editor._end_if_hidden()
    assert not editor.editing and said == ["Editing of FILTERING ended: its changes are kept."]


def test_the_inspector_says_how_to_move_and_remove_a_row(layout_editor):
    """Friction 7: the row buttons are hidden in a session; the right click and Alt+arrows were said nowhere."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert "right-click" in editor.selection.text().lower() and "alt" in editor.selection.text().lower()


def test_a_filtered_panel_deleted_in_another_session_says_how(layout_editor):
    """Friction 13: the refusal said to unfilter it, while Unfilter is held back by that same session."""
    editor, ctrl, state, project, dock, entries = layout_editor
    stamp = {"L": {"print": "x", "conditions": ['"n" > 1']}}
    ctrl.save([dict(module, applied=stamp) for module in ctrl.modules()])
    assert editor.begin_panel("filtering")
    with pytest.raises(model.ModuleError) as refused:
        ctrl.delete("m1")
    assert str(refused.value) == "Finish editing the layout (Done), then delete this filtered panel."


def test_a_retry_that_fails_says_so_again(layout_editor, monkeypatch):
    """M8: a Retry that failed said nothing."""
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = _said(monkeypatch, "show_warning_with_action")
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(project, "writeEntry", lambda *_args: False)
    _move_first_row_down(editor)
    assert editor.finish() and len(shown) == 1
    # the message bar keeps its item when Retry is clicked (infrastructure/feedback leaves it there)
    assert not editor.retry_clicked()
    assert len(shown) == 2


def test_a_retry_that_works_gives_the_bar_its_name_back(layout_editor, monkeypatch):
    """M8: the bar of the session kept the error after a Retry that worked."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _said(monkeypatch, "show_warning_with_action")
    write = project.writeEntry
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(project, "writeEntry", lambda *_args: False)
    _move_first_row_down(editor)
    assert editor.mode_label.text() == "The panel layout could not be saved in this project."
    monkeypatch.setattr(project, "writeEntry", write)
    assert editor.retry_clicked()
    assert editor.mode_label.text() == "EDIT LAYOUT · FILTERING"


def test_the_name_of_the_session_never_runs_under_its_buttons(layout_editor):
    """« MODIFIER LA DISPOSITION » took three lines and touched « ⋯ » at 394 px (audit of 23/12/2026, B7): in a bar
    too narrow for its longest word, a pencil stands for it and the tooltip says it whole."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    whole = "EDIT LAYOUT · FILTERING"
    row = editor.toolbar.layout()
    buttons = sum(row.itemAt(index).widget().sizeHint().width() + row.spacing() for index in range(row.count())
                  if row.itemAt(index).widget() is not editor.mode_label and not row.itemAt(index).widget().isHidden())
    margins = row.contentsMargins().left() + row.contentsMargins().right()
    longest = editor.mode_label.fontMetrics().horizontalAdvance("LAYOUT")
    editor._say_mode(buttons + margins + longest + 400)
    assert editor.mode_label.text() == whole
    editor._say_mode(buttons + margins + longest - 4)  # no room for « LAYOUT »
    assert editor.mode_label.text() == importlib.import_module(PKG + ".ui.controllers.layout_editor").MODE_MARK
    assert editor.mode_label.toolTip() == whole and editor.mode_label.accessibleName() == whole
    editor._say_mode(buttons + margins + longest + 400)  # wider again: its name is back
    assert editor.mode_label.text() == whole


def test_the_busy_check_does_not_read_the_project_every_time(layout_editor, monkeypatch):
    """M8: Discard read the project entry every 500 ms to know whether it could be written."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    reads = Mock(side_effect=project.readEntry)
    monkeypatch.setattr(project, "readEntry", reads)
    for _ in range(5):
        editor._refresh_discard()
    assert reads.call_count == 0 and editor.abandon_button.isEnabled()


def test_discard_of_the_chip_greyed_says_why(layout_editor):
    """M8: the Discard entry of the menu was greyed without a reason."""
    editor, ctrl, state, project, dock, entries = layout_editor
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    holder = types.SimpleNamespace(_dock=dock, groups=lambda: [], _present=lambda: (), _home={},
                                   can_detach=lambda _key: False, detach=None, detach_all=None, group=None,
                                   attach=None, attach_all=None,
                                   _panel_command_possible=section_panels.SectionPanels._panel_command_possible)
    assert editor.begin_panel("module_m1")
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        menu = section_panels.SectionPanels.build_menu(holder, "module_m1", dock)
        actions = {action.objectName(): action for action in menu.actions()}
        assert not actions["action_section_edit_discard"].isEnabled()
        assert actions["action_section_edit_discard"].toolTip().startswith("Wait for the current operation")
        assert menu.toolTipsVisible()
    finally:
        ctrl._feedback = None


def test_a_session_ended_by_the_cross_of_the_dock_says_its_changes_are_kept(layout_editor, monkeypatch):
    """Review: the cross closes the dock before it is hidden, and the Close ended the session without a word."""
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    dock.close()
    assert not editor.editing and said == ["Editing of FILTERING ended: its changes are kept."]


def test_a_session_ended_by_its_section_turned_off_says_its_changes_are_kept(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    monkeypatch.setattr(editor, "_hidden_hosts", lambda: ["filtering"])
    editor.sync()
    assert not editor.editing and said == ["Editing of FILTERING ended: its changes are kept."]


def test_a_session_that_could_not_save_does_not_say_its_changes_are_kept(layout_editor, monkeypatch):
    """Review: "kept" then "could not be saved" one after the other."""
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    warned = _said(monkeypatch, "show_warning_with_action")
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(project, "writeEntry", lambda *_args: False)
    _move_first_row_down(editor)
    assert editor.begin_panel("module_m1")
    assert said == [] and warned == ["The panel layout could not be saved in this project."]


def test_a_panel_created_during_a_session_says_the_changes_are_kept(layout_editor, monkeypatch):
    """Review: creating a panel ends the session of another one, as editing another panel does."""
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    assert editor.may_edit() and editor.finish(say=True)
    assert said == ["Editing of FILTERING ended: its changes are kept."]


def test_done_clicked_says_nothing_whatever_the_signal_carries(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = _said(monkeypatch, "show_success")
    assert editor.begin_panel("filtering")
    _move_first_row_down(editor)
    editor.finish_button.clicked.emit(True)
    assert not editor.editing and said == []
