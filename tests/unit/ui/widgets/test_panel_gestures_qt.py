"""The gestures of one who replays a panel all day: the zone before or after, a name typed then Enter, the map on
the result, everything reset in one step, the last choice found again at the reopening."""
import importlib
import sys
import types

import pytest

from . import test_module_tab_qt as support
from . import test_spatial_row_qt as spatial_support
from .test_module_tab_qt import _APP, PKG, QtCore, QtGui, QtWidgets, model
from .test_panels_accessibility_qt import _framed
from .test_spatial_row_qt import FakeFeature, FakeLayer, NullFeature, QTest, collected, make_row, settle

# The fixtures of the panels and of the spatial row (pytest finds them in this module's names).
real_qt, host, passes, layout_editor = support.real_qt, support.host, support.passes, support.layout_editor
world = spatial_support.world

pytestmark = pytest.mark.unit
# The names the list shows, by feature id: by name, the list is not in the order of the ids.
NAMES = {1: "Zone 12 bis", 2: "Zone 12", 3: "Zone 13", 4: "Old zone 12", 5: "Zone 14", 6: "Zone 15", 7: "Zone 16",
         8: "Zone 17", 9: "Zone 18", 10: "Zone 19", 11: "Zone 20", 12: "Zone 21"}
SHOWN = [4, 2, 1, 3, 5, 6, 7, 8, 9, 10, 11, 12]  # the order of the list: by name
DELAY = 400  # the pause of the controls of a panel (APPLY_DELAY_MS)


def _row_module():
    return importlib.import_module(PKG + ".ui.widgets.spatial_row")


class ClearableLine(QtWidgets.QLineEdit):
    """As QgsFilterLineEdit: its button empties the text, which is no edit of the user's."""

    cleared = QtCore.pyqtSignal()

    def press_clear(self):
        self.setText("")
        self.cleared.emit()


class ListedPicker(QtWidgets.QWidget):
    """As QgsFeaturePickerWidget: the features of its layer listed by name under its empty entry, the list searched
    by the text typed (contains, any case) with its first entry chosen and said at each key, and in a popup of a
    completer. As QGIS', it lists ``limit`` features at most: one set beyond them is an extra entry at the top, and a
    list read again without it moves to its first entry, which it says."""

    featureChanged = QtCore.pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layer, self.display, self.null, self.fid, self.search, self.loading = None, None, False, None, "", False
        self.limit, self.extra = None, None
        self.edit = ClearableLine(self)
        self.combo = QtWidgets.QComboBox(self)
        self.items = QtGui.QStandardItemModel(self.combo)
        self.combo.setModel(self.items)
        completer = QtWidgets.QCompleter(self.items, self)
        completer.setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        completer.setWidget(self.edit)
        self.completer = completer
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.edit)
        layout.addWidget(self.combo)
        self.setFocusProxy(self.edit)
        self.edit.textEdited.connect(self._searched)
        self.combo.activated.connect(self._activated)
        # What SpatialRow reads of QgsFeaturePickerModel (SpatialRow._picker_model is replaced by it in these tests)
        self.typed_model = types.SimpleNamespace(isLoading=lambda: self.loading, filterValue=lambda: self.search,
                                                 setFilterValue=self.set_search)

    def setAllowNull(self, allowed):  # noqa: N802 - QGIS name
        self.null = allowed

    def setDisplayExpression(self, expression):  # noqa: N802 - QGIS name
        self.display = expression

    def setLayer(self, layer):  # noqa: N802 - QGIS name
        self.layer = layer
        self._fill()

    def setFeature(self, fid):  # noqa: N802 - QGIS name
        self.fid = fid
        self.extra = fid if fid is not None and fid not in self._listed() else None
        self._fill()
        self.edit.setText(NAMES.get(fid, "") if fid is not None else "")
        self.featureChanged.emit(FakeFeature(fid) if fid is not None else NullFeature(None))

    def feature(self):
        return FakeFeature(self.fid) if self.fid is not None else NullFeature(None)

    def shown(self):
        role = _row_module().FEATURE_ID_ROLE
        return [self.items.item(number).data(role) for number in range(self.items.rowCount())]

    def set_search(self, text):
        self.search, self.extra = text, None
        self._fill()
        if self.fid is not None and self.fid not in self.shown():  # read again without it: on its first entry
            self.fid = next((fid for fid in self.shown() if fid != _row_module().FID_NULL), None)
            self.edit.setText(NAMES.get(self.fid, ""))
            self._show()
            self.featureChanged.emit(self.feature())

    def _listed(self):
        ids = [feature.id() for feature in self.layer.getFeatures()] if self.layer is not None else []
        found = [fid for fid in sorted(ids, key=NAMES.get) if self.search.casefold() in NAMES[fid].casefold()]
        return found if self.limit is None else found[:self.limit]

    def choose_in_list(self, fid):
        """What the user does: click an entry of the popup of the list."""
        self.combo.setCurrentIndex(self.shown().index(fid))
        self.combo.activated.emit(self.combo.currentIndex())

    def _fill(self):
        module = _row_module()
        self.items.clear()
        if self.null:
            empty = QtGui.QStandardItem("NULL")
            empty.setData(module.FID_NULL, module.FEATURE_ID_ROLE)
            self.items.appendRow(empty)
        for fid in ([self.extra] if self.extra is not None else []) + self._listed():
            item = QtGui.QStandardItem(NAMES[fid])
            item.setData(fid, module.FEATURE_ID_ROLE)
            self.items.appendRow(item)
        self._show()

    def _show(self):
        shown = self.shown()
        self.combo.setCurrentIndex(shown.index(self.fid) if self.fid in shown else (0 if shown else -1))

    def _searched(self, text):
        self.search, self.extra = text, None
        self._fill()
        first = next((fid for fid in self.shown() if fid != _row_module().FID_NULL), None)
        self.fid = first
        self._show()
        self.featureChanged.emit(FakeFeature(first) if first is not None else NullFeature(None))
        if text:
            self.completer.setCompletionPrefix(text)
            self.completer.complete()

    def _activated(self, index):
        fid = self.shown()[index]
        self.fid = None if fid == _row_module().FID_NULL else fid
        self.featureChanged.emit(self.feature())


@pytest.fixture
def listed(world, monkeypatch):
    """The spatial row on a picker that lists, searches and orders as QGIS' does."""
    monkeypatch.setattr(world.module, "QgsFeaturePickerWidget", ListedPicker)
    monkeypatch.setattr(world.module, "clear_feature_picker_feature", lambda picker: picker.setFeature(None))
    monkeypatch.setattr(world.module.SpatialRow, "_picker_model",
                        lambda self: getattr(self.control, "typed_model", None))
    world.names.update(NAMES)
    return world


def single(world, chosen):
    control = world.build(make_row("single_selection", chosen=list(chosen)))
    settle()  # the buttons read the list after it is filled
    return control


def typed(control, text):
    """The user types ``text`` in the picker, over the name it shows (selected first, as with Ctrl+A)."""
    QTest.keyClick(control.control.edit, QtCore.Qt.Key.Key_A, QtCore.Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(control.control.edit, text)


def press(control, key, widget=None, modifier=QtCore.Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(widget if widget is not None else control.control.edit, key, modifier)
    settle()


# --- Previous and next -----------------------------------------------------------------------------------------


def test_previous_and_next_go_through_the_list_as_it_is_shown_and_stop_at_its_ends(listed):
    control = single(listed, [2])  # « Zone 12 »: the second of the list by name, the second id too
    sent = collected(control)
    assert control.control.shown()[1:] == SHOWN  # under the empty entry
    assert control.previous.isEnabled() and control.next.isEnabled()
    for name, step in (("pushButton_spatial_previous", -1), ("pushButton_spatial_next", 1)):
        button = control.findChild(QtWidgets.QPushButton, name)
        assert button is (control.previous if step < 0 else control.next)
        assert button.toolTip() and button.accessibleName() and button.focusPolicy() == QtCore.Qt.FocusPolicy.TabFocus
    control.next.click()
    assert control.widget["chosen"] == [1] and control.control.fid == 1  # the next by name, not by id
    assert sent == []  # said after the pause of the controls
    control.previous.click()
    control.previous.click()
    settle()
    assert control.widget["chosen"] == [4] and not control.previous.isEnabled() and control.next.isEnabled()
    assert control.step(-1) is False and control.widget["chosen"] == [4]  # no walking round to the last
    assert control.flush() and [row["chosen"] for row in sent] == [[4]]
    for _ in SHOWN:
        control.step(1)
    settle()
    assert control.widget["chosen"] == [12] and not control.next.isEnabled() and control.previous.isEnabled()


def test_the_arrows_are_framed_while_the_keyboard_is_on_them(listed):
    control = single(listed, [2])
    control.show()
    control.activateWindow()
    settle()
    for button in (control.previous, control.next):
        control.control.edit.setFocus()
        assert not _framed(button)
        button.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
        assert _framed(button)
        QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
        assert not _framed(button)


def test_steps_close_together_are_said_once_the_last_one_after_the_pause(listed):
    control = single(listed, [2])
    sent = collected(control)
    control.next.click()
    control.next.click()
    control.next.click()
    assert sent == []
    QTest.qWait(DELAY + 150)
    assert [row["chosen"] for row in sent] == [[5]]  # 2 → 1 → 3 → 5: one change, the last one
    control.next.click()
    control.previous.click()  # back where the panel stands: nothing to say
    QTest.qWait(DELAY + 150)
    assert len(sent) == 1


def test_nothing_chosen_next_takes_the_first_and_previous_the_last(listed):
    control = single(listed, [])
    assert control.control.fid is None and control.next.isEnabled() and control.previous.isEnabled()
    control.next.click()
    assert control.widget["chosen"] == [SHOWN[0]]
    other = single(listed, [])
    other.previous.click()
    assert other.widget["chosen"] == [SHOWN[-1]]


def test_up_and_down_at_the_picker_step_and_stop_at_the_ends(listed):
    control = single(listed, [3])
    sent = collected(control)
    press(control, QtCore.Qt.Key.Key_Down, control.control.combo)
    assert control.widget["chosen"] == [5]
    press(control, QtCore.Qt.Key.Key_Up)  # at the text of the picker as well
    press(control, QtCore.Qt.Key.Key_Up)
    assert control.widget["chosen"] == [1]
    for _ in SHOWN:
        press(control, QtCore.Qt.Key.Key_Up, control.control.combo)
    assert control.widget["chosen"] == [4] and control.control.combo.currentIndex() == 1  # the combo did not move
    press(control, QtCore.Qt.Key.Key_Down, control.control.combo, QtCore.Qt.KeyboardModifier.ControlModifier)
    assert control.widget["chosen"] == [4]  # a key with a modifier is not a step
    control.flush()
    assert [row["chosen"] for row in sent] == [[4]]


def test_the_steps_keep_to_the_stage_the_filter_above_imposes(listed):
    control = single(listed, [2])
    control.set_stage('"id" < 4')  # the source as the step before this filter left it: features 1 to 3
    settle()
    assert control.control.shown()[1:] == [2, 1, 3]
    assert not control.previous.isEnabled()
    control.next.click()
    control.next.click()
    settle()
    assert control.widget["chosen"] == [3] and not control.next.isEnabled()


def test_a_step_while_a_name_is_typed_forgets_it_and_goes_from_the_choice(listed):
    control = single(listed, [3])
    sent = collected(control)
    typed(control, "zone 1")  # the list searched: « Old zone 12 », « Zone 12 », … « Zone 19 »
    settle()
    assert sent == [] and control.widget["chosen"] == [3]  # what the picker shows while typing is no choice
    assert control.control.fid == 4  # the picker on the first that contains it
    press(control, QtCore.Qt.Key.Key_Down)
    # Never a step in the list searched: from the choice, by name, the name typed forgotten
    assert control.widget["chosen"] == [5] and not control._typed
    assert control.control.search == "" and control.control.edit.text() == NAMES[5]
    assert control.control.shown()[1:] == SHOWN


def test_a_picker_of_several_features_or_an_expression_has_no_steps(listed):
    for mode in ("multiple_selection", "custom_selection"):
        control = listed.build(make_row(mode, expression='"id" < 4'))
        assert control.previous is None and control.findChild(QtWidgets.QPushButton, "pushButton_spatial_next") is None
        assert control.step(1) is False


# --- A name typed, then Enter ----------------------------------------------------------------------------------


@pytest.mark.parametrize("text, chosen", [("zone 13", 3), ("ZONE 12", 2), ("zone 1", 2), ("ld zo", 4)])
def test_enter_chooses_the_equal_name_then_the_one_it_starts_then_the_one_it_is_in(listed, text, chosen):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, text)
    press(control, QtCore.Qt.Key.Key_Return)
    assert [row["chosen"] for row in sent] == [[chosen]]  # at once: no pause after Enter
    assert control.control.fid == chosen and control.control.search == ""  # the list whole again
    assert control.control.edit.text() == NAMES[chosen] and not control._typed  # its name, not what was typed


def test_enter_then_next_goes_to_the_zone_after_in_the_whole_list(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "zone 12")
    press(control, QtCore.Qt.Key.Key_Enter)
    control.next.click()
    assert control.flush() and [row["chosen"] for row in sent] == [[2], [1]]


def test_enter_leaves_out_the_end_the_list_completed_the_name_with(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "Zone 1")
    control.control.edit.setText("Zone 14")  # the list completed it: « 4 » selected, not typed
    control.control.edit.setSelection(6, 1)
    press(control, QtCore.Qt.Key.Key_Return)
    assert sent[-1]["chosen"] == [2]  # « Zone 1 »: the first that starts with it


def test_enter_does_not_wait_for_the_list_qgis_reads(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "zone 13")
    control.control.loading = True  # the list of the name typed is being read: Enter reads the layer
    press(control, QtCore.Qt.Key.Key_Return)
    assert [row["chosen"] for row in sent] == [[3]] and control.control.fid == 3


def test_a_name_typed_and_left_unfinished_chooses_nothing(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "zone 1")
    assert control.flush() is False  # Filter clicked, or the field left: an exact name only
    assert sent == [] and control.control.fid == 5 and control.control.search == ""
    assert control.control.edit.text() == NAMES[5]  # the name of the choice the pass filters, not the fragment
    typed(control, "zone 13")
    assert control.flush() is True and sent[-1]["chosen"] == [3]
    typed(control, "nowhere")
    press(control, QtCore.Qt.Key.Key_Return)
    assert len(sent) == 1 and control.control.fid == 3  # no feature of that name: the choice stays


def test_escape_forgets_the_name_typed(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "zone 13")
    press(control, QtCore.Qt.Key.Key_Escape)
    assert sent == [] and control.control.fid == 5 and control.control.edit.text() == NAMES[5]
    press(control, QtCore.Qt.Key.Key_Return)  # nothing typed: the picker's own Enter
    assert sent == []


def test_the_name_erased_by_the_button_of_the_field_is_no_feature_chosen(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "zo")
    control.control.edit.press_clear()
    assert [row["chosen"] for row in sent] == [[]]


def test_an_entry_clicked_in_the_list_while_typing_is_chosen(listed):
    control = single(listed, [5])
    sent = collected(control)
    typed(control, "zone 2")
    control.control.choose_in_list(12)
    settle()
    assert [row["chosen"] for row in sent] == [[12]] and control.control.search == ""


def popup_of(control):
    """The popup of the completer of the picker, open: where Qt sends the keys while it is."""
    QTest.qWaitForWindowExposed(control.window()) if control.isVisible() else None
    popup = QtWidgets.QApplication.activePopupWidget()
    assert popup is control.control.completer.popup() and popup.isVisible()
    return popup


def typed_in_view(listed, chosen, text):
    """A row in a window, the focus in its field, ``text`` typed over the name it shows: the popup is open."""
    control = single(listed, chosen)
    control.show()
    control.activateWindow()
    control.control.edit.setFocus()
    settle()
    typed(control, text)
    settle()
    return control, collected(control)


def test_enter_at_the_popup_chooses_what_the_name_typed_names_not_what_qcombobox_finds(listed):
    control, sent = typed_in_view(listed, [7], "bis")
    popup = popup_of(control)
    QTest.keyClick(popup, QtCore.Qt.Key.Key_Return)
    settle()
    assert [row["chosen"] for row in sent] == [[1]] and not popup.isVisible()  # « Zone 12 bis »: it contains it
    assert control.control.edit.text() == NAMES[1] and not control._typed and control.control.search == ""


def test_enter_at_the_popup_on_an_entry_the_user_moved_to_chooses_it(listed):
    control, sent = typed_in_view(listed, [7], "zone 1")
    popup = popup_of(control)
    for _ in range(3):  # the completer moves in its popup: no step
        QTest.keyClick(popup, QtCore.Qt.Key.Key_Down)
    entry = popup.currentIndex().data(_row_module().FEATURE_ID_ROLE)
    # Not « Zone 12 », what the name typed names: the entry moved to, whatever the name typed
    assert sent == [] and control.widget["chosen"] == [7] and entry not in (None, 7, 2)
    QTest.keyClick(popup, QtCore.Qt.Key.Key_Return)
    settle()
    assert [row["chosen"] for row in sent] == [[entry]] and control.control.edit.text() == NAMES[entry]


def test_escape_at_the_popup_forgets_the_name_typed_and_leaving_the_field_chooses_nothing(listed):
    control, sent = typed_in_view(listed, [7], "zone 13")
    popup = popup_of(control)
    QTest.keyClick(popup, QtCore.Qt.Key.Key_Escape)
    settle()
    assert not popup.isVisible() and not control._typed and control.control.edit.text() == NAMES[7]
    other = QtWidgets.QLineEdit(control)
    other.show()
    other.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
    settle()
    assert sent == [] and control.widget["chosen"] == [7]


def test_escape_in_the_list_of_the_picker_forgets_the_name_typed(listed):
    control, sent = typed_in_view(listed, [7], "zone 13")
    popup_of(control).hide()
    combo = control.control.combo
    combo.showPopup()  # Alt+Down: the list of the picker, over the name typed
    settle()
    assert control._typed and combo.view().isVisible()
    QTest.keyClick(combo.view(), QtCore.Qt.Key.Key_Escape)
    settle()
    assert not control._typed and not combo.view().isVisible() and control.control.edit.text() == NAMES[7]
    assert sent == [] and control.widget["chosen"] == [7] and control.control.search == ""


def test_an_entry_clicked_in_the_popup_is_chosen_by_its_id(listed):
    listed.names[9] = NAMES[9] = "Zone 17"  # two features of one name: the one clicked
    try:
        control, sent = typed_in_view(listed, [3], "zone 17")
        popup = popup_of(control)
        rows = [popup.model().index(n, 0) for n in range(popup.model().rowCount())]
        second = next(index for index in rows if index.data(_row_module().FEATURE_ID_ROLE) == 9)
        QTest.mouseClick(popup.viewport(), QtCore.Qt.MouseButton.LeftButton,
                         QtCore.Qt.KeyboardModifier.NoModifier, popup.visualRect(second).center())
        settle()
        assert [row["chosen"] for row in sent] == [[9]] and control.control.fid == 9
    finally:
        NAMES[9] = "Zone 18"


def test_the_name_of_the_choice_typed_again_keeps_it_among_homonyms(listed):
    listed.names[9] = NAMES[9] = "Zone 17"  # 8 and 9 bear one name
    try:
        control = single(listed, [9])
        sent = collected(control)
        typed(control, "Zone 17")
        press(control, QtCore.Qt.Key.Key_Return)
        assert sent == [] and control.widget["chosen"] == [9] and control.control.fid == 9
        typed(control, "zone 17")
        assert control.flush() is False and control.widget["chosen"] == [9]
        control.step(-1)
        assert control.widget["chosen"] == [8]  # by name, then by id
    finally:
        NAMES[9] = "Zone 18"


def test_backspace_or_delete_that_erase_nothing_begin_no_name(listed):
    control = single(listed, [5])
    edit = control.control.edit
    edit.setFocus()
    edit.setCursorPosition(0)
    press(control, QtCore.Qt.Key.Key_Backspace)
    assert not control._typed and edit.text() == NAMES[5]
    edit.setCursorPosition(len(edit.text()))
    press(control, QtCore.Qt.Key.Key_Delete)
    assert not control._typed
    press(control, QtCore.Qt.Key.Key_Backspace)  # this one erases
    assert control._typed


def test_the_button_of_the_field_clicked_without_typing_chooses_nothing(listed):
    control = single(listed, [5])
    sent = collected(control)
    control.control.edit.press_clear()  # the program: no user's hand on it
    assert sent == [] and control.widget["chosen"] == [5]
    QTest.mouseClick(control.control.edit, QtCore.Qt.MouseButton.LeftButton)
    control.control.edit.press_clear()  # the user clicks its button
    assert [row["chosen"] for row in sent] == [[]] and control.control.fid is None
    assert control.control.edit.text() == "NULL"


def test_steps_reach_every_feature_beyond_the_list_the_picker_holds(listed):
    control = single(listed, [3])  # « Zone 13 »: the fourth by name, beyond a list of three
    control.control.limit = 3
    control.control.set_search("")
    settle()
    assert control.control.fid == 3 and control.control.shown()[1] == 3  # an extra entry at its top
    assert control.previous.isEnabled() and control.next.isEnabled()
    reached = [3]
    while control.step(1):
        settle()
        reached.append(control.widget["chosen"][0])
        assert control.control.fid == reached[-1] and control.control.edit.text() == NAMES[reached[-1]]
    assert reached == SHOWN[3:] and not control.next.isEnabled() and control.previous.isEnabled()


def test_enter_on_a_feature_beyond_the_list_keeps_the_picker_on_it_after_it_reads_its_list_again(listed):
    control = single(listed, [5])
    control.control.limit = 3
    sent = collected(control)
    typed(control, "zone 21")
    press(control, QtCore.Qt.Key.Key_Return)  # the list read again without it: QGIS moves to its first entry
    settle()
    assert [row["chosen"] for row in sent] == [[12]] and control.control.fid == 12
    assert control.control.edit.text() == "Zone 21" and control.control.search == ""
    assert not control.next.isEnabled()
    control.step(-1)
    assert control.widget["chosen"] == [11]  # from it, not from the entry QGIS moved to


def test_a_step_is_not_lost_while_the_picker_holds_its_choice_alone(listed):
    control = single(listed, [5])
    control.control.limit = 0  # reading its list again after a pass: the choice alone
    control.control.set_search("")
    settle()
    assert control.control.shown()[1:] == [5] and control.previous.isEnabled() and control.next.isEnabled()
    control.next.click()
    assert control.widget["chosen"] == [6]


# --- In a panel ------------------------------------------------------------------------------------------------


def spatial_panel(world, passes, auto=False, zoom=False, chosen=(2,)):
    """The panel of ``passes`` with a spatial filter of one feature (``m1.w3``), applying by itself or not."""
    ctrl, state = passes.ctrl, passes.state
    world.layers["L"] = FakeLayer("Zones", "L")
    state.data[0]["rows"].append(make_row("single_selection", id="m1.w3", layer_id="L", chosen=list(chosen)))
    state.data[0].update({"auto": True} if auto else {}, **({"zoom": True} if zoom else {}))
    ctrl.reload()
    settle()
    # The layers of these tests count no feature: no target is large enough to wait for a click on Filter.
    ctrl._slow_targets = lambda module: []
    return ctrl, ctrl.tab("m1").control("m1.w3")


def test_steps_in_a_panel_that_applies_by_itself_run_one_pass_with_the_last_one(listed, request):
    panel = request.getfixturevalue("passes")
    ctrl, control = spatial_panel(listed, panel, auto=True)
    control.next.click()
    control.next.click()
    control.next.click()
    _APP.processEvents()
    assert not panel.made  # the pause of the steps
    QTest.qWait(DELAY + 150)
    _APP.processEvents()
    (run,) = panel.made
    assert next(row for row in run.module["rows"] if row["id"] == "m1.w3")["chosen"] == [5]


def test_steps_in_a_panel_that_does_not_apply_by_itself_wait_for_filter(listed, request):
    panel = request.getfixturevalue("passes")
    ctrl, control = spatial_panel(listed, panel)
    control.next.click()
    QTest.qWait(DELAY + 150)
    _APP.processEvents()
    assert not panel.made
    assert next(row for row in panel.state.data[0]["rows"] if row["id"] == "m1.w3")["chosen"] == [1]


def test_enter_in_a_panel_that_applies_by_itself_runs_the_pass(listed, request):
    panel = request.getfixturevalue("passes")
    ctrl, control = spatial_panel(listed, panel, auto=True)
    typed(control, "zone 13")
    settle()
    assert not panel.made  # typing runs nothing
    press(control, QtCore.Qt.Key.Key_Return)
    _APP.processEvents()
    (run,) = panel.made
    assert next(row for row in run.module["rows"] if row["id"] == "m1.w3")["chosen"] == [3]


# --- Zoom to the result ----------------------------------------------------------------------------------------


@pytest.fixture
def zooms(monkeypatch):
    """The rows « Zoom to the result » was asked for."""
    asked = []
    fake = types.ModuleType(PKG + ".adapters.modules.result_zoom")
    fake.zoom_to_choice = lambda row, project=None: asked.append(row) or True
    monkeypatch.setitem(sys.modules, fake.__name__, fake)
    return asked


APPLIED = {"L": {"print": "p", "conditions": ["n > 1"], "base": ""}}


def test_a_pass_that_changed_the_layers_zooms_to_the_choice_of_the_last_spatial_filter(listed, request, zooms):
    panel = request.getfixturevalue("passes")
    ctrl, control = spatial_panel(listed, panel, zoom=True)
    ctrl.run("m1", "filter", confirmed=True)
    panel.made[0].finish(applied=APPLIED, done={"L": "Zones"})
    assert [row["id"] for row in zooms] == ["m1.w3"] and zooms[0]["chosen"] == [2]


def test_the_zoom_after_a_pass_goes_to_what_the_list_chose_in_the_quotes_of_qgis(listed, request, zooms, monkeypatch):
    """A filter that reads the list of its layer chooses by an expression (core/modules/shared_choice.py): the map
    goes to the features it selects, so its values are quoted as QGIS reads them, not as a field name."""
    panel = request.getfixturevalue("passes")
    ctrl, _control = spatial_panel(listed, panel, zoom=True)
    widgets = importlib.import_module(PKG + ".adapters.agent.agent_widgets")
    monkeypatch.setattr(widgets, "quote_field", lambda name: f'"{name}"')
    monkeypatch.setattr(widgets, "quote_value", lambda value: f"'{value}'")
    panel.state.data[0]["rows"].append(dict(
        id="m1.w4", kind="values", layer_id="L", layer_name="Zones", title="Types", field="type", on=True,
        icon="filter.png", show_title=False, values=["a", "b"], chosen=["a"]))
    ctrl.reload()
    settle()
    ctrl._slow_targets = lambda module: []
    ctrl.run("m1", "filter", confirmed=True)
    panel.made[0].finish(applied=APPLIED, done={"L": "Zones"})
    (row,) = zooms
    assert row["id"] == "m1.w3" and row["mode"] == "custom_selection" and row["chosen"] == []
    assert row["expression"] == "\"type\" IN ('a')"


def test_no_zoom_without_the_option_without_a_change_or_without_a_spatial_filter(listed, request, zooms, monkeypatch):
    panel = request.getfixturevalue("passes")
    ctrl, control = spatial_panel(listed, panel)
    ctrl.run("m1", "filter", confirmed=True)
    panel.made[0].finish(applied=APPLIED, done={"L": "Zones"})  # the option is off
    ctrl.save(model.changed_module(ctrl.modules(), "m1", zoom=True))
    ctrl.run("m1", "filter", confirmed=True)
    panel.made[1].finish(applied=APPLIED, done={})  # a pass that changed nothing
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    for command in ("undo", "redo"):
        monkeypatch.setattr(runner, command, lambda module_id, project=None: runner.RunReport(
            applied=APPLIED, stages=None, done={"L": "Zones"}))
        ctrl.run("m1", command)
    monkeypatch.setattr(runner, "unfilter", lambda module, **_asked: runner.RunReport(
        applied={}, done={"L": "Zones"}))
    ctrl.run("m1", "unfilter")
    ctrl.run("m1", "reset")
    assert zooms == []
    rows = [row for row in ctrl.modules()[0]["rows"] if row["id"] != "m1.w3"]
    ctrl.save(model.with_module(ctrl.modules(), dict(ctrl.modules()[0], rows=rows)))
    ctrl.run("m1", "filter", confirmed=True)
    panel.made[-1].finish(applied=APPLIED, done={"L": "Zones"})  # no spatial filter
    assert zooms == []


def test_to_follow_the_choice_is_an_option_of_the_menu_of_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    action = next(action for action in editor.panel_menu().actions()
                  if action.objectName() == "action_layout_panel_zoom")
    assert action.isCheckable() and not action.isChecked() and action.text() == "Follow the choice"
    action.trigger()
    assert state.data[0]["zoom"] is True and "auto" not in state.data[0] and editor.is_editing("module_m1")
    action = next(action for action in editor.panel_menu().actions()
                  if action.objectName() == "action_layout_panel_zoom")
    assert action.isChecked()
    action.trigger()
    assert "zoom" not in state.data[0]


# --- Reset all -------------------------------------------------------------------------------------------------


def choose(tab, low):
    control = tab.control("m1.w2")
    control.low.setValue(low)
    control.flush()


def steps(monkeypatch):
    """The runner's Unfilter, Undo and Redo of the panel, on a history of their own: what « Reset all » hands back."""
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    asked, history = [], []

    def unfilter(module, project=None, rows=None, picks=None, **_asked):
        asked.append(rows)
        history.append((model._copy(module["applied"]), model._copy(module["rows"]), model._copy(rows),
                        model._copy(picks or {})))
        return runner.RunReport(applied={}, rows=rows, choices=rows is not None, done={"L": "Layer"},
                                picks=None if rows is None else {})

    def undo(module_id, project=None):
        applied, before, _after, picks = history[-1]
        return runner.RunReport(applied=applied, stages=None, rows=before, choices=True, done={"L": "Layer"},
                                picks=picks)

    def redo(module_id, project=None):
        _applied, _before, after, _picks = history[-1]
        return runner.RunReport(applied={}, stages=None, rows=after, choices=True, done={"L": "Layer"}, picks={})

    for name, step in (("unfilter", unfilter), ("undo", undo), ("redo", redo)):
        monkeypatch.setattr(runner, name, step)
    return asked


def test_reset_all_takes_back_the_layers_and_the_choices_in_one_step_that_undo_takes_back(passes, monkeypatch):
    ctrl, state, tab = passes.ctrl, passes.state, passes.ctrl.tab("m1")
    asked = steps(monkeypatch)
    assert tab.reset_button.isHidden()  # nothing to take back
    assert tab.reset_button.toolTip() and tab.reset_button.accessibleName() == "Reset all"
    choose(tab, 5)
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied=APPLIED, done={"L": "Layer"})
    choose(tab, 7)  # a choice not applied yet: Undo hands it back as well
    assert not tab.reset_button.isHidden()

    tab.reset_button.click()

    assert len(asked) == 1 and asked[0][1]["low"] == 0  # one Unfilter, given the rows as they stand at rest
    assert state.data[0]["applied"] == {} and state.data[0]["rows"][1]["low"] == 0
    assert tab.control("m1.w2").low.value() == 0 and tab.reset_button.isHidden()
    ctrl.run("m1", "undo")
    assert state.data[0]["applied"] == APPLIED and state.data[0]["rows"][1]["low"] == 7
    assert tab.control("m1.w2").low.value() == 7
    ctrl.run("m1", "redo")
    assert state.data[0]["rows"][1]["low"] == 0
    _APP.processEvents()
    assert len(passes.made) == 1  # no pass of its own


def test_reset_all_in_a_panel_that_applies_by_itself_runs_no_pass(passes, monkeypatch):
    ctrl, state, tab = passes.ctrl, passes.state, passes.ctrl.tab("m1")
    ctrl.set_direct(True)  # « Filter directly » of the dock
    steps(monkeypatch)
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied=APPLIED, done={"L": "Layer"})
    _APP.processEvents()
    tab.reset_button.click()
    _APP.processEvents()
    ctrl.run("m1", "undo")
    _APP.processEvents()
    assert len(passes.made) == 1 and state.data[0]["rows"][1]["low"] == 5


def test_reset_all_right_after_a_choice_drops_the_pass_the_choice_asked(passes, monkeypatch):
    ctrl, state, tab = passes.ctrl, passes.state, passes.ctrl.tab("m1")
    ctrl.set_direct(True)  # « Filter directly » of the dock
    steps(monkeypatch)
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied=APPLIED, done={"L": "Layer"})
    _APP.processEvents()
    choose(tab, 7)  # its pass is asked, not started yet
    tab.reset_button.click()
    QTest.qWait(DELAY + 150)
    _APP.processEvents()
    assert len(passes.made) == 1 and state.data[0]["rows"][1]["low"] == 0


@pytest.mark.parametrize("command", ["unfilter", "reset"])
def test_after_reset_all_or_unfilter_the_sources_are_read_as_they_are(passes, monkeypatch, command):
    ctrl, tab = passes.ctrl, passes.ctrl.tab("m1")
    steps(monkeypatch)
    choose(tab, 5)
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied=APPLIED, done={"L": "Layer"})
    handed = []
    monkeypatch.setattr(ctrl, "_hand_stages", lambda module_id, stages: handed.append(stages))
    monkeypatch.setattr(ctrl, "_set_notes", lambda module_id, replaced: handed.append(replaced))
    ctrl.run("m1", command)
    # None: worked out from what the panel still holds (a layer changed since keeps its filter), no stage of a pass
    assert handed == [None, None]


def test_reset_all_is_not_unfilter(passes, monkeypatch):
    ctrl, state, tab = passes.ctrl, passes.state, passes.ctrl.tab("m1")
    asked = steps(monkeypatch)
    choose(tab, 5)
    ctrl.run("m1", "unfilter")
    assert asked == [None] and state.data[0]["rows"][1]["low"] == 5  # Unfilter keeps the choices


def test_reset_all_is_not_offered_for_the_choice_of_a_row_turned_off(passes):
    ctrl, state = passes.ctrl, passes.state
    assert state.data[0]["rows"][1]["id"] == "m1.w2"
    state.data[0]["rows"][1].update(low=5, on=False)  # a row turned off chooses nothing
    ctrl.reload()
    ctrl.refresh_status()
    assert ctrl.tab("m1").reset_button.isHidden()
    state.data[0]["rows"][1]["on"] = True
    ctrl.reload()
    ctrl.refresh_status()
    assert not ctrl.tab("m1").reset_button.isHidden()


def test_reset_all_takes_back_the_choice_of_a_spatial_filter(listed, request, monkeypatch):
    panel = request.getfixturevalue("passes")
    ctrl, control = spatial_panel(listed, panel, chosen=(3,))
    steps(monkeypatch)
    ctrl.tab("m1").reset_button.click()
    assert next(row for row in panel.state.data[0]["rows"] if row["id"] == "m1.w3")["chosen"] == []
    control = ctrl.tab("m1").control("m1.w3")
    assert control.widget["chosen"] == [] and control.control.fid is None
    ctrl.run("m1", "undo")
    control = ctrl.tab("m1").control("m1.w3")
    assert control.widget["chosen"] == [3] and control.control.fid == 3


# --- The last choice found again at the reopening --------------------------------------------------------------


@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("held, stands, pending, said", [
    (True, False, False, "Filter applied"), (False, False, False, "no longer carry"),
    # A spatial filter under the conditions another panel added since: applied, as the bands say (20/12/2026)
    (False, True, False, "Filter applied"), (True, False, True, "Changes to apply")])
def test_a_reopened_panel_shows_its_last_choice_and_its_state_and_writes_and_runs_nothing(
        listed, request, monkeypatch, auto, held, stands, pending, said):
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied" if held else "changed")
    monkeypatch.setattr(runner, "standing", lambda module, project=None: set(module["applied"]) if stands else set())
    listed.layers["L"] = FakeLayer("Zones", "L")
    stored = model.parse(model.dumps([dict(state.data[0], applied=APPLIED, **({"auto": True} if auto else {}),
                                           rows=state.data[0]["rows"] + [make_row(
                                               "single_selection", id="m1.w3", layer_id="L", chosen=[3])])]))[0]
    fingerprint = importlib.import_module(PKG + ".core.modules.apply_plan").settings
    stored[0]["rows"][1]["low"] = 6  # the choice the last pass applied
    stored[0]["applied_settings"] = fingerprint(stored[0])
    stored[0]["rows"][1]["low"] = 4  # the choice shown at the reopening
    if not pending:  # applied by the last pass; else chosen after it and saved, « to apply again »
        stored[0]["applied_settings"] = fingerprint(stored[0])
    state.data = stored
    writes = state.writes

    ctrl.reload()  # what the project gives back when it is opened again
    ctrl.section_opened("module_m1")
    QTest.qWait(DELAY + 150)
    _APP.processEvents()

    tab = ctrl.tab("m1")
    assert tab.control("m1.w2").low.value() == 4 and tab.control("m1.w3").control.fid == 3
    assert said in tab._status.text()
    assert state.writes == writes and not panel.made


# --- A layer read from a database ------------------------------------------------------------------------------


def test_a_database_layer_is_not_read_as_the_panel_opens_and_goes_through_fewer_features(listed, monkeypatch):
    module = listed.module
    read = []
    ordered = module.ordered_features
    monkeypatch.setattr(module, "ordered_features", lambda *args: read.append(1) or ordered(*args))
    layer = listed.layers["Z"]
    layer.providerType = lambda: "postgres"
    assert module.order_limits(layer) == (-1, module.MAX_ORDERED_DATABASE)
    assert module.order_limits(listed.layers["Roads"]) == (module.EAGER_ORDERED, module.MAX_ORDERED)

    control = single(listed, [2])
    assert read == []  # nothing asked of the server for the buttons: both are on until the first step
    assert control.previous.isEnabled() and control.next.isEnabled()
    assert control.step(1) and read == [1] and control.widget["chosen"] == [1]  # read at the first step, once
    settle()
    assert control.step(1) and read == [1]

    monkeypatch.setattr(module, "MAX_ORDERED_DATABASE", 5)  # more features than a database layer goes through
    control = single(listed, [2])
    assert not control.previous.isEnabled() and not control.next.isEnabled() and read == [1]
    assert "5" in control.next.toolTip() and control.step(1) is False and read == [1]


def test_a_database_layer_that_holds_more_than_it_says_is_read_no_further_than_the_limit(listed, monkeypatch):
    """The planner of PostgreSQL guesses how many features a view holds: 3 told for 12, and all of them were read by
    name, on the main thread. The reading stops at the limit, and the picker is that of a layer too large."""
    module, layer, read = listed.module, listed.layers["Z"], []
    ordered = module.ordered_features
    monkeypatch.setattr(module, "ordered_features", lambda *args: read.append(args[2]) or ordered(*args))
    monkeypatch.setattr(module, "MAX_ORDERED_DATABASE", 5)
    layer.providerType, layer.featureCount = lambda: "postgres", lambda: 3
    control = single(listed, [2])
    assert control.next.isEnabled() and read == []
    assert control.step(1) is False and read == [5] and control.widget["chosen"] == [2]
    assert not control.next.isEnabled() and not control.previous.isEnabled() and "5" in control.next.toolTip()
    assert control.step(1) is False and read == [5], "not read again"


@pytest.mark.parametrize("told, steps", [(None, True), (1_000_000, False)])
def test_a_database_layer_guessed_too_large_is_gone_through(listed, monkeypatch, told, steps):
    """A million guessed by the planner of PostgreSQL for a filter that keeps 12 features: the buttons were off, and
    the picker said the layer has more than 50 000. A guess is not known; the ``reltuples`` of a table is."""
    counts = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    monkeypatch.setattr(counts, "estimated_count", lambda _layer: True)
    monkeypatch.setattr(counts, "told_count", lambda _layer: told)
    layer = listed.layers["Z"]
    layer.providerType, layer.featureCount = lambda: "postgres", lambda: 1_000_000
    control = single(listed, [2])
    assert control.next.isEnabled() is steps and control.previous.isEnabled() is steps
    assert control.step(1) is steps
