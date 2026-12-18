"""A panel of many widgets proposes its split while it is edited; made, the split is a step Undo takes back."""
import sys

import pytest

from .test_module_tab_qt import BINDING, PKG, QtCore, QtWidgets, host, layout_editor, real_qt  # noqa: F401 - fixtures
from .test_widget_edit_lock_qt import FieldList, widget_dialogs  # noqa: F401 - fixture
from .test_panel_inline_edit_qt import inline_panel  # noqa: F401 - fixture

pytestmark = pytest.mark.unit


def _row(number, kind, field="depth", **options):
    kinds = sys.modules[PKG + ".core.modules.kinds"]
    base = dict(id=f"m1.w{number}", kind=kind, layer_id="Zones", layer_name="Zones", title=f"{kind} {number}",
                field=field)
    if kind == "range":
        options = dict(minimum=0, maximum=10, **options)
    if kind == "values":
        options = dict(values=["A", "B"], **options)
    return kinds.get(kind).make(base, **options)


@pytest.fixture
def long_panel(inline_panel):
    editor, ctrl, state = inline_panel[0], inline_panel[1], inline_panel[2]
    state.data[0]["rows"] = [_row(1, "values", "name"), _row(2, "range"), _row(3, "stat"), _row(4, "stat"),
                             _row(5, "chart"), _row(6, "chart", "name"), _row(7, "chart", shape="pie")]
    ctrl._sync(ctrl.modules())
    return editor, ctrl, state


def _shape(ctrl):
    return [(module["id"], module["title"], [row["kind"] for row in module["rows"]]) for module in ctrl.modules()]


def test_a_panel_a_dock_shows_whole_proposes_nothing(inline_panel):
    editor, ctrl = inline_panel[0], inline_panel[1]
    model = sys.modules[PKG + ".core.modules.model"]
    tab = ctrl.tab("m1")
    assert ctrl.split_proposal("m1") is None
    assert editor.begin_panel("module_m1")
    assert tab.split_button.isHidden()
    with pytest.raises(model.ModuleError, match="nothing to split"):
        ctrl.split("m1")
    assert len(ctrl.modules()[0]["rows"]) == 2


def test_a_long_panel_says_its_split_while_it_is_edited_only(long_panel):
    editor, ctrl, _state = long_panel
    tab = ctrl.tab("m1")
    found = ctrl.split_proposal("m1")
    assert found is not None and [len(part.rows) for part in found.parts] == [2, 5]
    assert tab.split_button.isHidden()  # a panel in use says nothing of its length
    assert editor.begin_panel("module_m1")
    assert not tab.split_button.isHidden()
    assert "7" in tab.split_button.text() and "2" in tab.split_button.text()
    assert tab.split_button.toolTip()
    editor.finish()
    assert tab.split_button.isHidden()


def test_the_split_is_asked_first_and_made_as_a_step_undo_takes_back(long_panel):
    editor, ctrl, _state = long_panel
    before = _shape(ctrl)
    title = before[0][1]
    assert editor.begin_panel("module_m1")
    ctrl.tab("m1").split_button.click()
    menu = ctrl._menus[-1]
    label = menu.findChild(QtWidgets.QLabel)
    assert title in label.text() and "5 widget" in label.text() and "2 widget" in label.text()
    assert _shape(ctrl) == before  # asked, not made
    menu.findChild(QtWidgets.QPushButton, "pushButton_module_confirm").click()
    after = _shape(ctrl)
    assert [(module[0], module[2]) for module in after[:2]] == [
        ("m1", ["values", "range"]), (after[1][0], ["stat", "stat", "chart", "chart", "chart"])]
    assert after[1][1].endswith("figures") and len(after) == len(before) + 1
    new_id = after[1][0]
    assert ctrl.tab(new_id) is not None and ctrl.split_proposal("m1") is None
    assert editor.editing and editor.editing_host is None  # every panel: the widgets moved are in two of them
    editor.undo()
    assert _shape(ctrl) == before and ctrl.tab(new_id) is None
    editor.redo()
    assert _shape(ctrl) == after
    editor.abandon()
    assert _shape(ctrl) == before


def test_a_split_keeps_the_choices_of_the_widgets_it_moves(long_panel):
    editor, ctrl, state = long_panel
    state.data[0]["rows"][0]["chosen"] = ["A"]
    ctrl._sync(ctrl.modules())
    created = ctrl.split("m1", parts=[{"title": "Depth", "widgets": ["m1.w1", "m1.w2"]}])
    assert len(created) == 1
    moved = next(module for module in ctrl.modules() if module["id"] == created[0])
    assert moved["title"] == "Depth" and [row["kind"] for row in moved["rows"]] == ["values", "range"]
    assert moved["rows"][0]["chosen"] == ["A"]
    assert [row["kind"] for row in ctrl.modules()[0]["rows"]] == ["stat", "stat", "chart", "chart", "chart"]
    editor.finish()
    assert len(ctrl.modules()) == len(state.data) and not editor.editing


def test_the_split_is_proposed_after_the_project_is_read_again(long_panel):
    """Nothing is proposed while a project is read: said once it is (review of 2026-12-14)."""
    editor, ctrl, _state = long_panel
    ctrl.reload()
    tab = ctrl.tab("m1")
    assert editor.begin_panel("module_m1")
    assert not tab.split_button.isHidden() and "7" in tab.split_button.text()


def test_a_split_that_cannot_be_made_opens_no_session(long_panel):
    editor, ctrl, state = long_panel
    model = sys.modules[PKG + ".core.modules.model"]
    for number in range(2, model.MAX_MODULES):  # seven panels: room for one more
        state.data.append(dict(id=f"m{number}", title=f"P{number}", place="bottom", icon=model.DEFAULT_ICON, rows=[],
                               applied={}))
    ctrl._sync(ctrl.modules())
    before = _shape(ctrl)
    with pytest.raises(model.ModuleError, match="at most"):
        ctrl.split("m1", parts=[{"title": "A", "widgets": ["m1.w1"]}, {"title": "B", "widgets": ["m1.w2"]}])
    assert not editor.editing and _shape(ctrl) == before


def test_another_split_than_the_one_shown_is_not_made(long_panel):
    editor, ctrl, _state = long_panel
    model = sys.modules[PKG + ".core.modules.model"]
    split = sys.modules[PKG + ".core.modules.split"]
    shown = ctrl.split_proposal("m1")
    other = split.Split(split.HALVES, shown.parts)
    before = _shape(ctrl)
    with pytest.raises(model.ModuleError, match="changed"):
        ctrl.split("m1", shown=other)
    assert not editor.editing and _shape(ctrl) == before
    assert len(ctrl.split("m1", shown=shown)) == 1


def test_the_passes_a_split_asks_wait_for_the_end_of_the_session(long_panel):
    """Dropped while the panels were edited, they left the condition of a widget moved away with the panel it came
    from: a filter nobody could take back (review of 2026-12-14)."""
    editor, ctrl, state = long_panel
    state.data[0]["auto"] = True
    state.data[0]["rows"][0]["chosen"] = ["A"]
    state.data[0]["applied"] = {"Zones": {"print": "0" * 16, "conditions": ["\"name\" IN ('A')"]}}
    state.data[0]["applied_settings"] = "0" * 16
    ctrl._sync(ctrl.modules())
    created = ctrl.split("m1", parts=[{"title": "Names", "widgets": ["m1.w1"]}])
    asked = {"m1", created[0]}
    assert editor.editing and not ctrl._auto and set(ctrl._deferred) == asked
    ran = []
    ctrl.run = lambda module_id, command, auto=False, lot=None: ran.append((module_id, command, auto))
    ctrl._auto_apply()  # the pause of a pass ends while the session lasts
    assert not ran and set(ctrl._deferred) == asked
    editor.finish()
    assert not editor.editing and not ctrl._deferred and set(ctrl._auto) == asked
    ctrl._auto_apply()
    assert [call[0] for call in ran] == ["m1", created[0]] and all(call[1:] == ("filter", True) for call in ran)


def test_a_split_taken_back_asks_no_pass(long_panel):
    """A value of a session is saved, never applied by itself: only a split that stands asks its passes."""
    editor, ctrl, state = long_panel
    state.data[0]["auto"] = True
    state.data[0]["rows"][0]["chosen"] = ["A"]
    ctrl._sync(ctrl.modules())
    ctrl.split("m1", parts=[{"title": "Names", "widgets": ["m1.w1"]}])
    assert ctrl._deferred
    editor.abandon()
    assert not editor.editing and not ctrl._deferred and not ctrl._auto
