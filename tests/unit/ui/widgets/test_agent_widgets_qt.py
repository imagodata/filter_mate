# -*- coding: utf-8 -*-
"""
The range control of the custom panels and the thread of the AGENT section, on real Qt widgets (PyQt5, offscreen).

Loaded under a private package with ``qgis.PyQt`` pointing at PyQt5 for the import only (the root conftest mocks Qt
for the other tests). Skipped without PyQt5 (the CI test job has none).
"""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui, sip  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_widgets_qt_test"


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
                           (".ui.styles", _ROOT / "ui" / "styles"), (".ui.layout", _ROOT / "ui" / "layout"),
                           # its __init__ loads the panels of EXPLORING: the histogram alone
                           (".ui.widgets.coverage_panels", _ROOT / "ui" / "widgets" / "coverage_panels")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        modules = [importlib.import_module(f"{_PKG}.{name}")
                   for name in ("ui.widgets.row_controls", "ui.widgets.agent_thread", "core.agent.widgets",
                                "ui.layout.action_bar_manager", "ui.widgets.coverage_panels.histogram_widget")]
        importlib.import_module(f"{_PKG}.ui.widgets.layout_icons")  # the card of the setup asks for it when it is drawn
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return (app, *modules)


_APP, controls_module, thread_module, model, action_bar_module, histogram_module = _load()
Qt = QtCore.Qt


def _run(ms=150):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def _quote(name):
    return '"' + name + '"'


def _range(minimum, maximum, **changes):
    widget = model.make([], model.RANGE, "L1", "communes", "", field="f", minimum=minimum, maximum=maximum)
    widget.update(changes)
    return widget


def _moved(widget, **values):
    """The state the control emits once its bounds are moved as ``values`` says, in that order."""
    card = controls_module.build(widget, None)
    emitted = []
    card.changed.connect(emitted.append)
    for name, value in values.items():
        box = getattr(card, name)
        box.setValue({"bottom": box.minimum(), "top": box.maximum()}.get(value, value))
    card.flush()
    card.deleteLater()
    return emitted[-1]


class TestRange:
    def test_the_bound_not_moved_keeps_its_value_and_writes_no_condition(self):
        state = _moved(_range(0.125, 10.006), high=5.0)
        assert (state["low"], state["high"]) == (0.125, 5.0)
        assert model.condition(state, _quote, repr) == '"f" <= 5.0'

    def test_small_numbers_are_not_rounded_to_zero(self):
        state = _moved(_range(0.001, 0.005), high=0.003)
        assert model.condition(state, _quote, repr) == '"f" <= 0.003'

    def test_a_bound_at_an_end_keeps_the_feature_of_that_end(self):
        state = _moved(_range(0.125, 10.006), high="bottom")
        assert model.condition(state, _quote, repr) == '"f" <= 0.125'
        state = _moved(_range(0.125, 10.006), low="top")
        assert model.condition(state, _quote, repr) == '"f" >= 10.006'

    def test_a_bound_dragged_past_the_other_one_takes_it_along(self):
        state = _moved(_range(0.0, 10.0), high=3.0, low=7.0)
        assert (state["low"], state["high"]) == (7.0, 7.0)

    def test_a_bound_saved_rounded_at_an_end_by_5_1_stays_at_the_end(self):
        stored = model.parse(model.dumps([_range(0.125, 0.9, low=0.13)]))[0]  # 3 decimals now: shown 0.130
        assert model.condition(_moved(stored, high=0.5), _quote, repr) == '"f" <= 0.5'

    def test_whole_numbers_for_an_integer_field(self):
        widget = model.make([], model.RANGE, "L1", "communes", "", field="n", minimum=3, maximum=17, integer=True)
        assert model.condition(_moved(widget, low=5), _quote, repr) == '"n" >= 5'


def _shown_card(widget, bars=None, width=380):
    """A range control in a holder as wide as a narrow dock, its bars set, laid out."""
    holder = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(holder)
    card = controls_module.build(widget, holder)
    layout.addWidget(card)
    layout.addStretch(1)
    holder.resize(width, 400)
    holder.show()
    if bars is not None:
        card.set_bars(bars)
    _run(30)
    return holder, card


def _drop(histogram, start, end):
    """A handle grabbed at abscissa ``start`` of the histogram and dropped at ``end`` (pixels of the widget)."""
    from PyQt5 import QtTest
    y = histogram.height() // 2
    QtTest.QTest.mousePress(histogram, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(start, y))
    QtTest.QTest.mouseRelease(histogram, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(end, y))


def _value_at(histogram, x, minimum, maximum, places):
    """The value a handle dropped at ``x`` takes, as the histogram computes it."""
    width = histogram.width() - 12  # the plot keeps 6 px on each side for the handles
    return histogram_module.snap(histogram_module.value_at(x - 6, width, minimum, maximum), places, minimum, maximum)


class TestRangeHistogram:
    BARS = {"counts": [1] * 24, "unknown": [], "outside": 0, "empty": 0}

    def test_a_handle_dropped_moves_the_bound_and_its_box_then_filters_after_the_pause(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"), self.BARS)
        emitted = []
        card.changed.connect(emitted.append)
        histogram = card.histogram
        assert histogram.isVisible()
        target = 6 + int(0.4 * (histogram.width() - 12))
        expected = _value_at(histogram, target, 0.0, 100.0, 2)
        _drop(histogram, 6, target)
        assert card.widget["low"] == expected and card.low.value() == expected and card.widget["high"] == 100.0
        assert emitted == []  # not before the pause
        _run(controls_module.APPLY_DELAY_MS + 100)
        assert len(emitted) == 1 and emitted[0]["low"] == expected
        assert model.condition(emitted[0], _quote, repr) == f'"f" >= {expected!r}'
        holder.deleteLater()

    def test_a_box_moves_its_handle_and_nothing_is_applied_twice(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"), self.BARS)
        emitted = []
        card.changed.connect(emitted.append)
        card.high.setValue(40.0)
        assert card.histogram.range() == (None, 40.0)
        card.low.setValue(60.0)  # past the other one: both bounds on it
        assert card.histogram.range() == (60.0, 60.0)
        _run(controls_module.APPLY_DELAY_MS + 100)
        assert len(emitted) == 1 and (emitted[0]["low"], emitted[0]["high"]) == (60.0, 60.0)
        holder.deleteLater()

    def test_a_handle_dropped_at_an_end_is_the_end_of_the_field_itself(self):
        holder, card = _shown_card(dict(_range(0.125, 10.006, low=5.0, high=6.0), id="w1"), self.BARS)
        histogram = card.histogram
        _drop(histogram, 6 + int(0.5 * (histogram.width() - 12)), 0)  # the low handle to the left end
        _drop(histogram, 6 + int(0.6 * (histogram.width() - 12)), histogram.width())  # the high one to the right end
        state = card.widget
        assert (state["low"], state["high"]) == (0.125, 10.006) and model.condition(state, _quote, repr) == ""
        assert card.low.value() == card.low.minimum()  # shown rounded, the state exact
        holder.deleteLater()

    def test_the_handles_of_an_integer_field_stop_on_whole_numbers(self):
        widget = model.make([], model.RANGE, "L1", "communes", "", field="n", minimum=3, maximum=17, integer=True)
        holder, card = _shown_card(dict(widget, id="w1"), self.BARS)
        histogram = card.histogram
        _drop(histogram, 6, 6 + int(0.37 * (histogram.width() - 12)))
        low = card.widget["low"]
        assert low == int(low) and 3 < low < 17 and model.condition(card.widget, _quote, repr) == f'"n" >= {int(low)}'
        holder.deleteLater()

    def test_without_bars_the_boxes_alone(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"))
        assert not card.histogram.isVisible() and card.low.isVisible()
        card.set_bars(self.BARS)
        assert card.histogram.isVisible()
        card.set_bars(None)  # too many features, a web service: no histogram, no empty frame
        assert not card.histogram.isVisible()
        holder.deleteLater()

    def test_a_handle_held_while_its_card_goes_is_applied(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"), self.BARS)
        emitted = []
        card.changed.connect(emitted.append)
        from PyQt5 import QtTest
        histogram = card.histogram
        y = histogram.height() // 2
        target = 6 + int(0.7 * (histogram.width() - 12))
        QtTest.QTest.mousePress(histogram, Qt.LeftButton, Qt.NoModifier, QtCore.QPoint(target, y))  # not released
        assert card.flush() and emitted[-1]["high"] == _value_at(histogram, target, 0.0, 100.0, 2)
        assert not card.flush()  # once
        holder.deleteLater()

    def test_the_histogram_does_not_widen_the_card_and_keeps_its_height(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"))
        without = (card.minimumSizeHint().width(), card.sizeHint().width())
        card.set_bars(self.BARS)
        _run(30)
        assert (card.minimumSizeHint().width(), card.sizeHint().width()) == without
        assert card.histogram.height() == controls_module.RANGE_HISTOGRAM_HEIGHT
        assert card.histogram.width() > 300  # as wide as the card in a dock of 380 px
        holder.deleteLater()

    @pytest.mark.parametrize("minimum, maximum, side", [(0.0234, 0.1234, "high"), (0.0236, 0.1236, "low")])
    def test_a_handle_dropped_near_an_end_shown_as_that_end_is_the_end_itself(self, minimum, maximum, side):
        holder, card = _shown_card(dict(_range(minimum, maximum), id="w1"), self.BARS)
        histogram, box = card.histogram, getattr(card, side)
        places = model.decimals(card.widget)
        right = histogram.width() - 6
        start, target = (6, 8) if side == "low" else (right, right - 2)  # 2 px from the end
        value = _value_at(histogram, target, minimum, maximum, places)
        end = box.minimum() if side == "low" else box.maximum()
        assert value not in (minimum, maximum) and value == end  # the box shows it as its end
        _drop(histogram, start, target)
        assert card.widget[side] == (minimum if side == "low" else maximum)
        assert model.condition(card.widget, _quote, repr) == "" and histogram.range() == (None, None)
        state = card.flush() and card.applied
        assert model.parse(model.dumps([state]))[0] == state  # kept as dropped once saved and read again
        holder.deleteLater()

    def test_settled_a_card_writes_what_its_pause_holds_and_leaves_what_is_typed_or_held(self):
        """What a turn of the agent asks before it photographs the panels: « 15 » of the « 1500 » being typed is no
        choice yet, nor is a handle still held (review of the rests of #171)."""
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"), self.BARS)
        emitted = []
        card.changed.connect(emitted.append)
        assert not card.settle() and emitted == []  # nothing waits
        card.high.setValue(60.0)
        assert card.settle() and [row["high"] for row in emitted] == [60.0] and not card._timer.isActive()
        card.low.lineEdit().setText("40")  # typed, Enter not pressed
        from PyQt5 import QtTest
        histogram = card.histogram
        at = QtCore.QPoint(6 + int(0.8 * (histogram.width() - 12)), histogram.height() // 2)
        QtTest.QTest.mousePress(histogram, Qt.LeftButton, Qt.NoModifier, at)  # not released
        assert not card.settle() and len(emitted) == 1 and card.low.lineEdit().text() == "40"
        assert card.flush() and emitted[-1]["low"] == 40.0 and emitted[-1]["high"] != 60.0  # before a Filter, both
        holder.deleteLater()

    def test_a_value_typed_without_enter_is_kept_when_a_handle_is_dropped(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"), self.BARS)
        histogram = card.histogram
        card.low.lineEdit().setText("40")  # typed, Enter not pressed
        target = 6 + int(0.8 * (histogram.width() - 12))
        _drop(histogram, histogram.width() - 6, target)
        assert card.widget["low"] == 40.0 and card.widget["high"] == _value_at(histogram, target, 0.0, 100.0, 2)
        assert histogram.range() == (40.0, card.widget["high"])
        holder.deleteLater()

    def test_a_handle_dropped_past_a_value_typed_drags_it_along(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"), self.BARS)
        histogram = card.histogram
        card.low.lineEdit().setText("80")
        target = 6 + int(0.5 * (histogram.width() - 12))
        _drop(histogram, histogram.width() - 6, target)  # the high handle to 50, under the 80 typed
        assert card.widget["low"] == card.widget["high"] == _value_at(histogram, target, 0.0, 100.0, 2)
        holder.deleteLater()

    def test_the_bars_a_filter_hid_are_hatched_and_what_is_left_out_is_said(self):
        holder, card = _shown_card(dict(_range(0.0, 100.0), id="w1"))
        unknown = [index < 12 for index in range(24)]
        card.set_bars(dict(self.BARS, unknown=unknown, outside=12, empty=3))
        assert card.histogram._unknown == unknown
        assert card.note.isVisible() and card.note.text() == "12 outside the range · 3 without value"
        card.set_bars(self.BARS)
        assert not card.note.isVisible() and card.histogram._unknown == []
        holder.deleteLater()

    def test_hatched_bins_are_drawn(self):
        histogram = histogram_module.RangeHistogramWidget()
        histogram.resize(250, 80)
        histogram.set_histogram([0] * 24, 0.0, 10.0)
        plain = histogram.grab().toImage()
        histogram.set_unknown([True] * 24)
        hatched = histogram.grab().toImage()
        row = 40
        assert any(plain.pixel(x, row) != hatched.pixel(x, row) for x in range(10, 240))
        histogram.deleteLater()

    def test_a_range_with_one_value_has_no_histogram_and_emits_nothing(self):
        widget = dict(_range(0.0, 1.0), id="w1", minimum=5.0, maximum=5.0, low=5.0, high=5.0)
        holder, card = _shown_card(widget, self.BARS)
        emitted = []
        card.changed.connect(emitted.append)
        _run(controls_module.APPLY_DELAY_MS + 100)
        assert emitted == [] and card.histogram is None and not card.flush()
        holder.deleteLater()


def _select_all(label):
    """Select the whole text a label shows: an answer is rich text, its ``text()`` is the markup."""
    document = QtGui.QTextDocument()
    if label.textFormat() == QtCore.Qt.TextFormat.RichText:
        document.setHtml(label.text())
    else:
        document.setPlainText(label.text())
    label.setSelection(0, len(document.toPlainText()))


@pytest.fixture
def thread():
    from_tokens = importlib.import_module(f"{_PKG}.ui.styles.mockup_design").tokens
    widget = thread_module.AgentThread(lambda: from_tokens(False), lambda: False, lambda: None)
    widget.resize(400, 600)
    widget.show()
    yield widget
    if not sip.isdeleted(widget):
        widget.deleteLater()


class TestThread:
    def test_fragments_are_drawn_together_and_the_end_at_once(self, thread):
        text = "Les routes **roads** dont `type` vaut primary.\n- un\n- deux\n" * 20
        thread.add_text(text[:1])
        label = thread._answer.widget
        drawn = []
        set_text = label.setText
        label.setText = lambda shown: (drawn.append(shown), set_text(shown))
        for start in range(1, len(text), 3):
            thread.add_text(text[start:start + 3])
        assert drawn == [] and thread.toPlainText() == text  # nothing drawn yet, nothing lost
        _run(thread_module.ANSWER_DELAY_MS + 100)
        assert len(drawn) == 1
        thread.add_text("Fin.")
        thread.end_answer()
        # Drawn from its Markdown (2026-11-24): bold and list as tags of our own, no mark left.
        assert len(drawn) == 2 and "<b>roads</b>" in drawn[-1] and "<li>deux</li>" in drawn[-1]
        assert "**" not in drawn[-1] and "Fin." in drawn[-1]

    def test_an_answer_escapes_the_model_and_links_the_layers(self, thread):
        clicked = []
        thread.layer_names = lambda: ["communes", "batiments"]
        thread.on_layer = clicked.append
        thread.add_text('Gardé sur communes <img src="file:///x.png"> et `batiments`.')
        thread.end_answer()
        label = thread._items[-1].widget
        assert label.textFormat() == QtCore.Qt.TextFormat.RichText
        assert "<img" not in label.text() and "&lt;img" in label.text()
        assert 'href="layer:0"' in label.text() and 'href="layer:1"' in label.text()
        label.linkActivated.emit("layer:1")
        label.linkActivated.emit("https://evil.example")  # never a link of ours: nothing happens
        assert clicked == ["batiments"]
        assert thread.toPlainText().endswith('`batiments`.')  # the transcription keeps what the model wrote

    def test_the_code_links_of_an_answer_call_on_code(self, thread):
        calls = []
        thread.on_code = lambda action, language, code: calls.append((action, language, code))
        thread.add_text("```python\na = 1\nb = 2\nc = 3\n```\n\nand\n\n```sql\nselect 1\nfrom t\nwhere x\n```")
        thread.end_answer()
        label = thread._items[-1].widget
        assert 'href="fm-code:copy:0"' in label.text() and 'href="fm-code:save:1"' in label.text()
        label.linkActivated.emit("fm-code:copy:0")
        label.linkActivated.emit("fm-code:save:1")
        for forged in ("fm-code:save:2", "fm-code:save:-1", "fm-code:run:0", "fm-code:copy:0x"):
            label.linkActivated.emit(forged)  # not a block of the answer, not an action of ours: nothing happens
        assert calls == [("copy", "python", "a = 1\nb = 2\nc = 3"), ("save", "sql", "select 1\nfrom t\nwhere x")]
        label.linkHovered.emit("fm-code:save:1")
        assert label.toolTip()

    def test_a_confirm_card_answers_once_then_freezes(self, thread):
        options = [{"key": key, "title": title, "note": "note " + key} for key, title in (
            (thread_module.ANSWER_REST, "Allow the rest of this request"),
            (thread_module.ANSWER_CONVERSATION, "Allow for this conversation"),
            (thread_module.ANSWER_ALWAYS, "Never ask again"))]
        texts = {"chip": "Permission", "heading": "The agent asks", "yes": "Yes", "no": "No", "more": "Yes, and…",
                 "options": options, "allowed": "Allowed", "allowed_rest": "Allowed for the rest of this request",
                 "allowed_always": "Allowed for this conversation", "allowed_standing": "Allowed, and never asked again",
                 "refused": "Refused"}
        card = thread.add_confirm_card(texts, "Export communes?", True)
        answers = []
        card.answered.connect(answers.append)
        _run()  # a widget added to a shown layout is shown at the next turn of the event loop
        assert card.options == thread_module.CONFIRM_OPTIONS
        assert card.more_button is not None and card.more_button.isVisibleTo(thread)
        assert not card.options_frame.isVisibleTo(thread)  # the options wait for "Yes, and…"
        card.more_button.click()
        assert card.options_frame.isVisibleTo(thread)
        card.option_buttons[thread_module.ANSWER_CONVERSATION].click()
        card.no_button.click()  # gone, and the card answered already
        card.option_buttons[thread_module.ANSWER_ALWAYS].click()
        assert answers == ["conversation"] and card.done and card.answer == "conversation"
        assert card.result.text() == "Allowed for this conversation"
        assert not any(button.isVisibleTo(thread) for button in (card.yes_button, card.no_button, card.more_button,
                                                                  *card.option_buttons.values()))
        assert "Export communes?" in thread.toPlainText() and "Allowed for this conversation" in thread.toPlainText()
        plain = thread.add_confirm_card(texts | {"options": []}, "Remove?", False)
        assert plain.more_button is None and plain.options == ()
        plain.finish("no")  # Stop: the controller closes it
        assert plain.done and plain.result.text() == "Refused" and "Remove?\n   Refused" in thread.toPlainText()

    def test_a_long_question_is_whole_in_a_zone_that_scrolls(self, thread):
        """27/12/2026: an expression of 500 000 characters is approved on this card: read whole, the buttons in view."""
        from PyQt5 import QtTest
        long = '"id" IN (' + ", ".join(str(number) for number in range(4000)) + ") OR true"
        card = thread.add_confirm_card(_CONFIRM, long, True)
        card.restyle(importlib.import_module(f"{_PKG}.ui.styles.mockup_design").tokens(True), True)
        _run()
        assert isinstance(card.body, thread_module.LongText) and card.body.toPlainText() == long
        assert card.body.isReadOnly() and card.body.verticalScrollBar().maximum() > 0
        assert card.body.horizontalScrollBar().maximum() == 0  # wrapped, no end off to the right
        assert card.height() < 500 and card.yes_button.isVisibleTo(thread)
        card.body.setFocus()
        QtTest.QTest.keyClick(card.body, Qt.Key_Escape)
        assert card.answer == thread_module.ANSWER_NO  # the keys of the card, from its text too
        short = thread.add_confirm_card(_CONFIRM, "Filter?", True)
        assert not isinstance(short.body, thread_module.LongText) and short.body.text() == "Filter?"

    def test_a_long_answer_is_drawn_less_often(self, thread):
        thread.add_text("x" * 12000)
        assert thread._answer_timer.interval() == 12000 // thread_module.ANSWER_CHARS_PER_MS > 2 * thread_module.ANSWER_DELAY_MS

    def test_following_the_end_of_a_thread_deleted_meanwhile_raises_nothing(self, thread, monkeypatch):
        raised = []
        monkeypatch.setattr(sys, "excepthook", lambda *error: raised.append(error))
        thread.add_text("Une réponse")
        thread._follow_end()
        sip.delete(thread)  # the plugin unloaded while an answer was being written
        _run(thread_module.ANSWER_DELAY_MS + 100)
        assert raised == []

    def test_an_expression_in_a_tooltip_is_not_read_as_html(self, thread):
        thread.add_card("Filtre", True, '<b>"type"</b> = \'a\'\n  b', "1 / 2")
        label = thread._items[-1].widget.findChild(thread_module.ElidedLabel)
        assert label.toolTip() == ('<p style="white-space: pre-wrap;">&lt;b&gt;&quot;type&quot;&lt;/b&gt; = '
                                   '&#x27;a&#x27;\n  b</p>')
        assert thread_module.plain_tooltip("") == ""


_TEXTS = {"other": "Other", "answer": "Answer", "no_answer": "No answer", "close": "Close without answering"}


def _questions():
    questions_module = importlib.import_module(f"{_PKG}.core.agent.questions")
    return questions_module.parse_questions([
        {"question": "Which roads?", "header": "Roads",
         "options": [{"label": "Main only (Recommended)"}, {"label": "All"}]},
        {"question": "Which extras?", "header": "Extras", "multi_select": True,
         "options": [{"label": "Labels"}, {"label": "Zoom"}]}])


class TestQuestionCard:
    def test_answer_needs_each_question_then_freezes_with_the_choices(self, thread):
        card = thread.add_question_card(_TEXTS, _questions())
        answered = []
        card.answered.connect(answered.append)
        assert not card.answer_button.isEnabled()
        main = card._groups[0][0][0][0]
        main.click()
        assert not card.answer_button.isEnabled()  # the second question has no answer yet
        labels = card._groups[1][0][0][0]
        labels.click()
        assert card.answer_button.isEnabled()
        card.answer_button.click()
        assert answered == [[(["Main only (Recommended)"], ""), (["Labels"], "")]]
        assert card.done and not card.answer_button.isVisible()
        assert "Roads: Main only (Recommended)" in card.result.text()
        plain = thread.toPlainText()
        assert "? Which roads?" in plain and "Extras: Labels" in plain
        main.click()  # frozen: a click changes nothing, and nothing is emitted again
        assert len(answered) == 1 and card.selections()[0] == (["Main only (Recommended)"], "")

    def test_a_long_detail_is_whole_under_its_choice(self, thread):
        """The questions asked together (confirm_each): what each action does, whole, under its Yes."""
        questions = importlib.import_module(f"{_PKG}.core.agent.questions")
        long = "x" * 3000 + " the end"
        card = thread.add_question_card(_TEXTS, [questions.Question("1/2", "Filter roads", (
            questions.Option("Yes", long), questions.Option("No"))), questions.Question("2/2", "Filter rivers", (
                questions.Option("Yes", "short"), questions.Option("No")))], free_other=False)
        _run()
        first, second = card._muted
        assert isinstance(first, thread_module.LongText) and first.toPlainText() == long
        assert second.text() == "short"
        choices = [button for button, _label in card._groups[0][0]]
        assert first.mapTo(card, QtCore.QPoint(0, 0)).x() > choices[0].x()  # still under the text of its choice
        assert card.height() < 600

    def test_the_recommended_choice_is_said_in_the_language_of_the_user(self, thread):
        """26/12/2026: the model ends it with « (Recommended) », in English; the card said it so in every language."""
        card = thread.add_question_card(dict(_TEXTS, recommended="{} (recommandé)"), _questions())
        main = card._groups[0][0][0][0]
        assert main.text().replace("\n", " ") == "Main only (recommandé)"
        answered = []
        card.answered.connect(answered.append)
        main.click()
        card._groups[1][0][0][0].click()
        card.answer_button.click()
        assert answered[0][0] == (["Main only (Recommended)"], "")  # the model reads its own label
        assert "Roads: Main only (recommandé)" in card.result.text() and "(Recommended)" not in card.result.text()

    def test_what_was_chosen_is_joined_as_the_language_writes_it(self, thread, monkeypatch):
        """« Sections: FILTERING » in a French dock (seen on 25/12/2026): the colon is the one of the catalogue."""
        monkeypatch.setattr(thread_module, "labelled", lambda label, text: f"{label}\u00a0: {text}")
        card = thread.add_question_card(_TEXTS, _questions())
        card._groups[0][0][0][0].click()
        for button, _label in card._groups[1][0]:
            button.click()
        card.answer_button.click()
        said = ["Roads\u00a0: Main only (Recommended)", "Extras\u00a0: Labels, Zoom"]
        assert card.summary_lines() == said == card.result.text().split("\n")

    def test_other_needs_its_text_and_gives_it_as_the_answer(self, thread):
        card = thread.add_question_card(_TEXTS, _questions()[:1])
        answered = []
        card.answered.connect(answered.append)
        _buttons, other, field = card._groups[0]
        other.click()
        assert field.isEnabled() and not card.answer_button.isEnabled()
        field.setText("the forest tracks")
        assert card.answer_button.isEnabled()
        field.returnPressed.emit()
        assert answered == [[([], "the forest tracks")]]

    def test_a_choice_with_a_drawing_shows_it_beside_its_label(self, thread):
        """The layouts of the setup (audit of 23/12/2026, A5): drawn, in the colours of the theme."""
        questions_module = sys.modules[type(_questions()[0]).__module__]
        layout = questions_module.Question("Layout", "Where?", (
            questions_module.Option("Classic", "One bar", True, "classic"), questions_module.Option("Keep my layout")))
        card = thread.add_question_card(_TEXTS, [layout], free_other=False)
        (classic, _label), (kept, _other_label) = card._groups[0][0]
        assert not classic.icon().isNull() and classic.iconSize().width() == 28 and kept.icon().isNull()
        assert classic.heightForWidth(300) >= classic.iconSize().height()

    def test_closing_the_card_declines(self, thread):
        card = thread.add_question_card(_TEXTS, _questions()[:1])
        declined = []
        card.declined.connect(lambda: declined.append(True))
        card.close_button.click()
        assert declined == [True] and card.done and card.result.text() == "No answer"
        assert "No answer" in thread.toPlainText()


class TestWidth:
    """The thread as wide as its frame, whatever it holds (no horizontal scroll bar: a wider content was cut)."""

    PATH = r"C:\\Users\\Simon\\Documents\\FilterMate\\exports\\layouts\\Ciliwung_buildings_within_100_m_landscape_A4.pdf"

    def test_a_long_word_wraps_and_the_thread_keeps_its_width(self, thread):
        thread.add_card("Layout exported", True, "pdf", "")
        thread.add_text("Exported to " + self.PATH)
        thread.end_answer()
        _run()
        assert thread.widget().width() <= thread.viewport().width()
        label = thread._items[-1].widget
        assert label.width() <= thread.viewport().width() and label.minimumSizeHint().width() < 300
        assert thread.toPlainText().endswith(self.PATH)  # the transcription keeps the word as it was

    def test_a_copy_of_the_long_word_is_the_word(self, thread):
        thread.add_text(self.PATH)
        thread.end_answer()
        label = thread._items[-1].widget
        _select_all(label)
        assert thread_module.ZWSP in label.selectedText()
        QtWidgets.QApplication.clipboard().setText(label.selectedText())
        _run(50)
        assert QtWidgets.QApplication.clipboard().text() == self.PATH

    def test_a_copy_over_several_lines_is_cleaned_too(self, thread):
        """A QLabel gives its breaks as U+2029 in selectedText() and as \\n on the clipboard: they must still match.
        (An answer is rich text since 2026-11-24: two paragraphs are copied one line apart, not two.)"""
        text = f"Exported to\n{self.PATH}\nand to\n{self.PATH}"
        thread.add_text(text)
        thread.end_answer()
        label = thread._items[-1].widget
        _select_all(label)
        selected = label.selectedText()
        assert thread_module.ZWSP in selected and ("\u2029" in selected or "\u2028" in selected)
        QtWidgets.QApplication.clipboard().setText(selected.replace("\u2029", "\n").replace("\u2028", "\n"))
        _run(50)
        assert QtWidgets.QApplication.clipboard().text() == text

    def test_a_copy_of_a_french_text_with_no_break_spaces_is_cleaned(self, thread):
        """Qt copies a no-break space as a space, selectedText() keeps it: 'Chemin\\u00a0: C:\\...' never matched."""
        from PyQt5 import QtTest
        text = f"Chemin\u00a0: {self.PATH}"
        thread.add_text(text)
        thread.end_answer()
        thread.show()
        label = thread._items[-1].widget
        _select_all(label)
        assert "\u00a0" in label.selectedText() and thread_module.ZWSP in label.selectedText()
        QtWidgets.QApplication.clipboard().clear()
        label.setFocus()
        QtTest.QTest.keyClick(label, Qt.Key_C, Qt.ControlModifier)  # a real copy
        _run(50)
        assert QtWidgets.QApplication.clipboard().text() == f"Chemin : {self.PATH}"

    def test_a_text_of_another_origin_keeps_its_zwsp(self, thread):
        thread.add_text(self.PATH)
        thread.end_answer()
        label = thread._items[-1].widget
        label.setSelection(0, 5)
        other = "a\u200bb\nc"
        QtWidgets.QApplication.clipboard().setText(other)
        _run(50)
        assert QtWidgets.QApplication.clipboard().text() == other

    def test_a_long_link_is_cut_with_an_ellipsis_and_keeps_its_text_in_its_tooltip(self, thread):
        label = "Open the settings of the exports of the layouts in the tab of the configuration, section Layouts"
        thread.add_link(label, lambda: None)
        _run()
        button = thread.widget().findChild(QtWidgets.QPushButton, "pushButton_agent_link")
        assert thread.widget().width() <= thread.viewport().width()
        assert button.width() < button.sizeHint().width() and button.text().endswith("…")
        assert label in button.toolTip()

    def test_a_short_link_shows_its_whole_text(self, thread):
        thread.add_link("Open the settings", lambda: None)
        _run()
        button = thread.widget().findChild(QtWidgets.QPushButton, "pushButton_agent_link")
        assert button.text() == "Open the settings"

    def test_a_short_word_is_left_as_it_is(self):
        assert thread_module.breakable("Les bâtiments à moins de 100 m") == "Les bâtiments à moins de 100 m"


class TestActionBarSpacing:
    def test_the_same_gap_between_each_two_buttons_with_a_button_added_or_removed(self):
        bar = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        buttons = []
        for index in range(5):  # as in the .ui: a spacer between each two
            button = QtWidgets.QPushButton(bar)
            button.setFixedSize(34, 34)
            buttons.append(button)
            layout.addWidget(button)
            if index < 4:
                layout.addItem(QtWidgets.QSpacerItem(4, 20, QtWidgets.QSizePolicy.Expanding,
                                                     QtWidgets.QSizePolicy.Minimum))
        added = QtWidgets.QPushButton(bar)  # Compare, after the third one, without a spacer
        added.setFixedSize(34, 34)
        layout.insertWidget(layout.indexOf(buttons[2]) + 1, added)
        action_bar_module.even_action_spacing(layout)
        bar.show()

        def gaps():
            _run(30)
            shown = sorted((b for b in bar.findChildren(QtWidgets.QPushButton) if b.isVisible()), key=lambda b: b.x())
            return [after.x() - before.x() - 34 for before, after in zip(shown, shown[1:])]

        for width in (560, 360):
            bar.resize(width, 40)
            measured = gaps()
            assert len(measured) == 5 and max(measured) - min(measured) <= 1, measured
        added.setParent(None)
        action_bar_module.even_action_spacing(layout)
        measured = gaps()
        assert len(measured) == 4 and max(measured) - min(measured) <= 1, measured
        bar.deleteLater()


_CONFIRM = {"chip": "Permission", "heading": "The agent asks", "yes": "Yes", "no": "No", "always": "Yes for this conversation",
            "always_tip": "tip", "allowed": "Allowed", "allowed_always": "Allowed for this conversation", "refused": "Refused"}


def _fill(thread, paragraphs=80):
    """A thread of several screens, as after a long first request; the view is at its end."""
    for number in range(paragraphs):
        thread.add_text(f"Paragraphe {number} de la réponse, assez longue pour passer à la ligne dans un fil étroit.\n\n")
        thread.end_answer()
    _run(100)
    # Its height fitted, then its view settled: timers of 0 ms one after the other, each started by the one before.
    # When the first turn of the loop takes longer than the loop (a slow machine, a long run), it stops between them.
    for _turn in range(200):
        if not (thread._fit_timer.isActive() or thread._end_timer.isActive()):
            break
        _run(10)


def _whole(thread, widget):
    """Top and bottom of ``widget`` inside the visible area of the thread, and the height of that area."""
    top = widget.mapTo(thread.viewport(), QtCore.QPoint(0, 0)).y()
    return top, top + widget.height(), thread.viewport().height()


def _in_view(thread, widget):
    top, bottom, height = _whole(thread, widget)
    return top >= 0 and bottom <= height


class TestView:
    """Where the view of the thread is when something is added (2026-11-29: a card that waits for the user was
    added below the edge of the view, and the agent read as working while nobody had been asked)."""

    def test_a_permission_card_is_brought_into_view_from_wherever_the_view_is(self, thread):
        _fill(thread)
        bar = thread.verticalScrollBar()
        assert bar.maximum() > 2 * thread.viewport().height()
        for value in (bar.maximum(), bar.maximum() - 60, bar.maximum() // 2, 0):
            bar.setValue(value)
            card = thread.add_confirm_card(_CONFIRM, "Filter communes where the population is over 3000?", True)
            _run(100)
            assert _in_view(thread, card), (value, _whole(thread, card))
            card.finish("no")
            _run(50)

    def test_an_ask_user_card_is_brought_into_view_too(self, thread):
        _fill(thread)
        thread.verticalScrollBar().setValue(0)
        card = thread.add_question_card(_TEXTS, _questions())
        _run(100)
        assert _in_view(thread, card), _whole(thread, card)

    def test_a_card_taller_than_the_area_shows_its_top(self, thread):
        _fill(thread)
        thread.resize(400, 90)
        _run(100)
        card = thread.add_question_card(_TEXTS, _questions())
        _run(100)
        top, _bottom, height = _whole(thread, card)
        assert card.height() > height and 0 <= top < height

    def test_the_card_is_in_view_once_the_height_of_the_thread_is_fitted(self, thread):
        # Wrapped text takes its height at the next turn of the loop: a view settled before that misses the card.
        _fill(thread)
        thread.verticalScrollBar().setValue(0)
        card = thread.add_confirm_card(_CONFIRM, "Une longue question " * 40, True)
        _run(0)
        _run(100)
        assert _in_view(thread, card), _whole(thread, card)

    def test_text_a_step_or_a_note_arriving_leave_a_user_who_went_up_where_they_are(self, thread):
        _fill(thread)
        bar = thread.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        kept = bar.value()
        thread.add_text("Encore du texte qui arrive.\n\n")
        thread.end_answer()
        thread.add_step("une étape")
        thread.add_note("une note")
        _run(thread_module.ANSWER_DELAY_MS + 150)
        assert bar.value() == kept

    def test_a_view_at_the_end_follows_what_arrives(self, thread):
        _fill(thread)
        bar = thread.verticalScrollBar()
        assert bar.value() >= bar.maximum() - 4
        thread.add_text("Encore du texte qui arrive. " * 30)
        thread.add_step("une étape")
        _run(thread_module.ANSWER_DELAY_MS + 150)
        assert bar.value() >= bar.maximum() - 4 and bar.maximum() > 0

    def test_a_request_just_sent_brings_the_thread_to_its_end(self, thread):
        _fill(thread)
        bar = thread.verticalScrollBar()
        bar.setValue(0)
        thread.add_user("Et maintenant, les routes ?")
        _run(100)
        assert bar.value() >= bar.maximum() - 4

    def test_a_user_who_scrolls_keeps_the_view_the_card_no_longer_pulls_it(self, thread):
        _fill(thread)
        card = thread.add_confirm_card(_CONFIRM, "Filter?", True)
        _run(100)
        assert _in_view(thread, card)
        bar = thread.verticalScrollBar()
        point = QtCore.QPointF(50, 50)
        wheel = QtGui.QWheelEvent(point, point, QtCore.QPoint(0, 0), QtCore.QPoint(0, 120), QtCore.Qt.NoButton,
                                  QtCore.Qt.NoModifier, QtCore.Qt.NoScrollPhase, False)  # a turn of the wheel, up
        QtWidgets.QApplication.sendEvent(thread.viewport(), wheel)
        kept = bar.value()
        assert kept < bar.maximum() - 4
        thread.set_hint("Thinking…")
        thread.add_step("une étape")
        _run(100)
        assert bar.value() == kept

    def test_after_the_answer_the_view_follows_again(self, thread):
        _fill(thread)
        thread.verticalScrollBar().setValue(0)
        card = thread.add_confirm_card(_CONFIRM, "Filter?", True)
        _run(100)
        card.finish("yes")
        thread.add_step("une étape")
        thread.add_text("Fait. " * 200)
        thread.end_answer()
        _run(100)
        bar = thread.verticalScrollBar()
        assert bar.value() >= bar.maximum() - 4

    def test_a_hidden_thread_is_not_scrolled_the_card_is_brought_when_it_shows(self, thread):
        _fill(thread)
        bar = thread.verticalScrollBar()
        bar.setValue(0)
        thread.hide()
        card = thread.add_confirm_card(_CONFIRM, "Filter?", True)
        _run(100)
        assert bar.value() == 0
        thread.show()
        _run(150)
        assert _in_view(thread, card), _whole(thread, card)


# --- the grammar of the thread (docs/AGENT_THREAD_GRAMMAR.md, ui/widgets/thread_style.py) ---------------------------

_PROPOSALS = {"heading": "Suggestions", "note": "Nothing changes until you click one.", "dismiss": "Hide the suggestions"}


class TestGrammar:
    @pytest.mark.parametrize("dark", [False, True])
    def test_every_text_and_button_of_the_grammar_is_readable_in_both_themes(self, dark):
        from_tokens = importlib.import_module(f"{_PKG}.ui.styles.mockup_design").tokens
        palette, style = from_tokens(dark), thread_module.look_of
        background = {style.HOLD: palette["fm_list"], style.DONE: palette["fm_group"], style.OFFER: palette["fm_list"],
                      style.ERROR: style.error_colors(palette, dark)[0]}
        for level, ground in background.items():
            assert style.contrast(palette["fm_text"], ground) >= 7
            assert style.contrast(palette["fm_text_muted"], ground) >= 4.5, level
            assert style.contrast(palette["fm_accent"], ground) >= 4.5, level
        for ground in (palette["fm_list"], palette["fm_bg"]):  # the line of a dashed frame, of a neutral button
            assert style.contrast(style.edge(palette), ground) >= 3
        assert style.contrast(palette["fm_accent_text"], palette["fm_accent"]) >= 4.5  # the text of a primary button
        assert style.contrast(style.error_colors(palette, dark)[2], style.error_colors(palette, dark)[0]) >= 7
        assert style.contrast(style.done_color(palette), palette["fm_group"]) >= 4.5

    def test_no_color_is_written_in_a_sheet_that_the_theme_did_not_give(self):
        import re
        from_tokens = importlib.import_module(f"{_PKG}.ui.styles.mockup_design").tokens
        style = thread_module.look_of
        for dark in (False, True):
            palette = from_tokens(dark)
            allowed = {value.lower() for value in palette.values() if value.startswith("#")}
            sheets = [style.frame(level, "x", palette, dark) for level in (style.HOLD, style.DONE, style.OFFER)]
            sheets += [style.text(kind, palette, dark) for kind in ("kind", "title", "body", "consequence")]
            sheets += [style.button(role, palette, dark) for role in (style.PRIMARY, style.LINK, style.REFUSE)]
            for sheet in sheets:  # only the colors of the palette, and the white of nothing
                for color in re.findall(r"#[0-9a-fA-F]{6}\b", sheet):
                    derived = {style.mix(palette["fm_accent"], palette["fm_text"], 0.12), style.edge(palette)}
                    assert color.lower() in allowed or color.lower() in derived, color

    def test_the_mix_of_two_colors(self):
        style = thread_module.look_of
        assert style.mix("#000000", "#ffffff", 0.5) == "#808080" and style.mix("#102030", "#102030", 0.7) == "#102030"

    def test_the_spacing_is_the_one_of_the_dock(self):
        mockup = importlib.import_module(f"{_PKG}.ui.styles.mockup_design")
        style = thread_module.look_of
        assert (style.GAP, style.INSET, style.BLOCK) == (mockup.SPACING["fm_gap"], mockup.SPACING["fm_inset"],
                                                         mockup.SPACING["fm_block"])


class TestProposals:
    def _items(self, clicked):
        return [("Put the layers in order", lambda: clicked.append("order")),
                ("Label communes", lambda: clicked.append("labels"))]

    def test_one_strip_with_a_button_each_that_applies_nothing_by_itself(self, thread):
        clicked = []
        strip = thread.add_proposals(_PROPOSALS, self._items(clicked))
        _run()
        assert [button.text() for button in strip.buttons] == ["Put the layers in order", "Label communes"]
        assert clicked == [] and strip.note.text() == _PROPOSALS["note"] and not strip.folded
        strip.buttons[1].click()
        assert clicked == ["labels"]
        assert thread._items[-1].kind == "proposals" and "Put the layers in order" in thread.toPlainText()

    def test_it_can_be_folded_with_its_count_and_hidden_with_a_gesture(self, thread):
        strip = thread.add_proposals(_PROPOSALS, self._items([]))
        _run()
        open_height = strip.height()
        strip.toggle.click()
        _run()
        assert strip.folded and strip.height() < open_height and "· 2" in strip.toggle.text()
        assert not strip.body.isVisibleTo(strip)
        strip.toggle.click()
        assert not strip.folded
        assert strip.dismiss.accessibleName() == "Hide the suggestions" and strip.toggle.accessibleName() == "Suggestions"
        strip.dismiss.click()
        _run()
        assert not any(item.kind == "proposals" for item in thread._items) and "Suggestions" not in thread.toPlainText()

    def test_the_next_request_folds_them(self, thread):
        strip = thread.add_proposals(_PROPOSALS, self._items([]))
        thread.add_user("Et maintenant les routes")
        assert strip.folded

    def test_a_view_at_the_end_follows_the_strip_and_the_end_of_the_answer_stays_in_view(self, thread):
        thread.add_user("Une question")
        thread.add_text("Un long paragraphe de réponse qui passe à la ligne. " * 120)
        thread.end_answer()
        _run(thread_module.ANSWER_DELAY_MS + 200)
        strip = thread.add_proposals(_PROPOSALS, self._items([]))
        _run(200)
        bar = thread.verticalScrollBar()
        assert not strip.folded and bar.value() >= bar.maximum() - 4
        answer = next(item.widget for item in thread._items if item.kind == "text")
        bottom = answer.mapTo(thread.widget(), QtCore.QPoint(0, answer.height())).y()
        assert bar.value() < bottom <= bar.value() + thread.viewport().height()

    def test_in_a_thread_too_short_for_it_the_strip_arrives_folded(self, thread):
        thread.resize(400, 200)
        _run()
        assert thread.add_proposals(_PROPOSALS, self._items([])).folded

    def test_folding_it_gives_its_room_back(self, thread):
        _fill(thread)
        strip = thread.add_proposals(_PROPOSALS, self._items([]))
        _run(150)
        open_height = thread.widget().minimumHeight()
        strip.toggle.click()
        _run(150)
        assert thread.widget().minimumHeight() < open_height
        assert strip.toggle.accessibleName() == "Suggestions \u00b7 2"

    def test_a_reader_who_went_up_keeps_the_view(self, thread):
        _fill(thread)
        bar = thread.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        kept = bar.value()
        thread.add_proposals(_PROPOSALS, self._items([]))
        _run(150)
        assert bar.value() == kept


class TestChangeCardAndSteps:
    def test_undo_sits_on_the_last_card_of_the_step_and_compare_on_each(self, thread):
        thread.add_user("deux filtres")
        first = thread.add_card("Filter on communes: population > 10", True, "population > 10", "9 / 12")
        second = thread.add_card("Filter on batiments", True, "intersects", "40 / 60")
        for card in (first, second):
            card.compare_key = ("step", card._title_text)
            card.set_compare(True)
        thread.set_compare_possible(True)
        thread.set_undo_possible(True)
        _run()
        assert first.undo_button.isHidden() and not second.undo_button.isHidden()
        assert not first.compare_button.isHidden() and not second.compare_button.isHidden()
        assert second.undo_button.accessibleDescription() == "Filter on batiments"

    def test_an_expression_the_title_already_says_is_not_said_twice(self, thread):
        said = thread.add_card("Filter on communes: population > 10000", True, '"population" > 10000', "9 / 12")
        other = thread.add_card("Filter on batiments by communes", True, "intersects", "40 / 60")
        failed = thread.add_card("Filter on roads: nature = 'x'", False, "nature = 'x'", "")
        assert said._detail is None and other._detail is not None and failed._detail is not None
        assert "population" in thread.toPlainText()  # the text of the thread keeps it

    def test_the_title_has_the_width_of_the_card_the_actions_sit_under_it(self, thread):
        card = thread.add_card("Filter on communes: population > 10000", True, "", "9 / 12")
        card.compare_key = "k"
        card.set_compare(True)
        thread.set_compare_possible(True)
        thread.set_undo_possible(True)
        _run()
        assert card.compare_button.geometry().top() > card._title.geometry().bottom() - 2 or \
            card.compare_button.mapTo(card, QtCore.QPoint(0, 0)).y() > card._title.mapTo(card, QtCore.QPoint(0, 0)).y()

    def test_a_long_step_wraps_under_its_words_not_under_its_mark(self, thread):
        thread.add_step("Download the layer of the buildings of the whole department, in all its parts " * 2)
        _run()
        item = thread._items[-1]
        assert item.label.x() > item.mark.x() and item.label.height() > item.mark.height()

    def test_an_error_holds_its_two_ways_out_in_the_card(self, thread):
        calls = []
        thread.add_error("FilterMate Cloud could not be reached.", "Check your connection.", "Send it again",
                         lambda: calls.append("again"), "Open the settings", lambda: calls.append("settings"))
        card = thread.findChild(QtWidgets.QFrame, "frame_agent_error")
        again = card.findChild(QtWidgets.QPushButton, "pushButton_agent_error_action")
        second = card.findChild(QtWidgets.QPushButton, "pushButton_agent_error_second")
        again.click()
        second.click()
        assert calls == ["again", "settings"] and second.isFlat()
        assert thread.findChild(QtWidgets.QPushButton, "pushButton_agent_link") is None


class TestUndoCard:
    def test_when_the_last_card_is_undone_the_one_before_carries_the_undo(self, thread):
        thread.add_user("deux filtres")
        first = thread.add_card("Filter on communes", True, "", "")
        second = thread.add_card("Filter on batiments", True, "", "")
        second.set_undone(True)  # the history undid the later card only
        assert thread.set_undo_possible(True) is True
        assert not first.undo_button.isHidden() and second.undo_button.isHidden()
        first.set_undone(True)
        assert thread.set_undo_possible(True) is False

    def test_an_expression_is_said_again_when_the_title_goes_on_with_another_value(self):
        same = thread_module._same_words
        assert same("Filter on communes: population > 10000", '"population" > 10000')
        assert not same("Filter on roads: id = 12", '"id" = 1')
        assert not same("Filter on roads: nom = 'Paris'", "\"nom\" = 'paris'")


@pytest.mark.parametrize("text, ctrl, alt, meta, mac, typed", [
    ("a", False, False, False, False, True),
    ("@", True, True, False, False, True),    # AltGr on Windows is Ctrl+Alt: @ { [ € \ start a request too
    ("{", True, True, False, False, True),
    ("@", False, True, False, True, True),    # Option on macOS types a character
    ("a", False, True, False, False, False),  # Alt+letter elsewhere: a mnemonic
    ("c", True, False, False, False, False),  # Ctrl+C
    ("c", True, False, False, True, False),   # Cmd+C (Qt names it Control on macOS)
    ("a", False, False, True, False, False),
    ("", False, False, False, False, False), ("\r", False, False, False, False, False),
    ("\x03", True, False, False, False, False),
])
def test_what_a_key_types_on_a_card_goes_back_to_the_line(text, ctrl, alt, meta, mac, typed):
    """A card that took the focus sends the letters back to the line being written (#723); a character typed with
    AltGr was dropped as a shortcut (audit of 2026-11-30)."""
    assert thread_module.types_a_character(text, ctrl, alt, meta, mac) is typed


class TestSelectionAndCards:
    """A card does not take the focus from an answer with text selected in it; the clipboard is read only when a
    label of the thread has a selection (audit of 2026-11-30, W13 and W17)."""

    def _card_over(self, thread, label, monkeypatch):
        card = thread.add_confirm_card(_CONFIRM, "Filter?", True)
        _run()
        monkeypatch.setattr(thread_module.QApplication, "focusWidget", staticmethod(lambda: label))
        return card

    def test_a_card_does_not_take_the_focus_from_a_label_with_a_selection(self, thread, monkeypatch):
        thread.add_text("The roads are filtered.")
        thread.end_answer()
        label = thread._items[-1].widget
        _select_all(label)
        card = self._card_over(thread, label, monkeypatch)
        card.take_focus()
        assert card._previous_focus is None and not card.no_button.hasFocus()  # the Ctrl+C is the label's

    def test_a_long_question_read_gives_way_to_the_next_card(self, thread, monkeypatch):
        """28/12/2026: the text of a question answered kept the focus, and the next card never took it."""
        read = thread.add_confirm_card(_CONFIRM, "x " * thread_module.LONG_TEXT, True)
        card = self._card_over(thread, read.body, monkeypatch)
        card.take_focus()
        assert card._previous_focus is read.body
        read.body.selectAll()
        other = self._card_over(thread, read.body, monkeypatch)
        other.take_focus()
        assert other._previous_focus is None  # the Ctrl+C is for the text

    def test_the_focus_in_the_text_of_a_card_goes_back_with_its_answer(self, thread, monkeypatch):
        card = thread.add_confirm_card(_CONFIRM, "x " * thread_module.LONG_TEXT, True)
        before = QtWidgets.QLineEdit(thread)
        given = []
        monkeypatch.setattr(before, "setFocus", lambda *_reason: given.append(before))
        card._previous_focus = before
        monkeypatch.setattr(card.body, "hasFocus", lambda: True)  # a click in the text, then Esc or Ctrl+Enter
        card.finish(thread_module.ANSWER_ONCE)
        assert given == [before]

    def test_a_label_without_a_selection_still_gives_way(self, thread, monkeypatch):
        thread.add_text("The roads are filtered.")
        thread.end_answer()
        label = thread._items[-1].widget
        card = self._card_over(thread, label, monkeypatch)
        card.take_focus()
        assert card._previous_focus is label

    def test_the_clipboard_is_not_read_when_nothing_of_the_thread_is_selected(self, thread, monkeypatch):
        thread.add_text("A path " + TestWidth.PATH)
        thread.end_answer()
        reads = []
        clipboard = QtWidgets.QApplication.clipboard()
        monkeypatch.setattr(type(clipboard), "text", lambda self, *args: reads.append(1) or "a​b")
        thread._clean_clipboard()  # a copy made in another window
        assert reads == []
        _select_all(thread._items[-1].widget)
        thread._clean_clipboard()
        assert reads == [1]
