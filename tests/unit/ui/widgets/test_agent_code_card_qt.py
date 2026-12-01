# -*- coding: utf-8 -*-
"""
The code card of the AGENT thread, on real Qt widgets (PyQt5, offscreen): its buttons by kind, a long script folded,
a model drawn as its outline, the state after an install, the colors of both themes.

Loaded the way test_agent_widgets_qt.py loads the thread. Skipped without PyQt5 (the CI test job has none).
"""
import importlib
import os
import pathlib
import sys
import time
import types

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_code_card_qt_test"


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
        modules = [importlib.import_module(f"{_PKG}.{name}") for name in ("ui.widgets.agent_code",
                                                                           "ui.widgets.agent_thread",
                                                                           "ui.styles.mockup_design")]
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return (app, *modules)


_APP, code_module, thread_module, design = _load()
Button = QtWidgets.QPushButton
Label = QtWidgets.QLabel

OUTLINE = [("Inputs", ["zone"]), ("Steps", ["buffer: native:buffer"]), ("Outputs", ["out"])]
SCRIPT = "from qgis.core import QgsProject\nprint(QgsProject.instance().count())\n"


def _card(kind="processing_script", code=SCRIPT, outline=(), install=True, dark=False, summary="Counts the layers."):
    card = code_module.CodeCard("count_layers", kind, summary, code, outline, design.tokens(dark), dark, None,
                                (lambda: None) if install else None, lambda: None, lambda: None)
    card.resize(400, 300)
    card.show()
    return card


def _buttons(card):
    return {button.objectName().rsplit("_", 1)[-1]: button for button in card.findChildren(Button)}


def _shown(card):
    return {name for name, button in _buttons(card).items() if not button.isHidden()}


def _texts(card):
    return " ".join(label.text() for label in card.findChildren(Label) if not label.isHidden())


class TestButtons:
    def test_a_processing_script_installs_saves_and_copies(self):
        card = _card("processing_script")
        assert _shown(card) == {"install", "save", "copy"}
        assert _buttons(card)["install"].text() == "Install in the toolbox"

    def test_a_model_installs_saves_and_copies(self):
        assert _shown(_card("model", "", OUTLINE)) == {"install", "save", "copy"}

    def test_a_pyqgis_script_has_no_install_button(self):
        assert _shown(_card("pyqgis", install=False)) == {"save", "copy"}

    def test_no_processing_no_install_button(self):
        assert "install" not in _shown(_card("processing_script", install=False))

    def test_the_buttons_call_their_callbacks(self):
        calls = []
        card = code_module.CodeCard("t", "model", "", "", OUTLINE, design.tokens(False), False, None,
                                    lambda: calls.append("install"), lambda: calls.append("save"),
                                    lambda: calls.append("copy"))
        for name in ("install", "save", "copy"):
            _buttons(card)[name].click()
        assert calls == ["install", "save", "copy"]

    def test_the_title_the_kind_and_what_it_does_are_shown(self):
        text = _texts(_card("processing_script"))
        assert "count_layers" in text and "Processing script" in text and "Counts the layers." in text
        assert "PyQGIS script" in _texts(_card("pyqgis", install=False))
        assert "Processing model" in _texts(_card("model", "", OUTLINE))


class _FontOfQt512(QtGui.QFont):
    """QFont of Qt 5.12 (some builds of QGIS 3.22): no setFamilies, which came with Qt 5.13."""

    def __getattribute__(self, name):
        if name == "setFamilies":
            raise AttributeError(name)
        return super().__getattribute__(name)


def test_the_card_draws_with_the_qfont_of_qt_5_12(monkeypatch):
    monkeypatch.setattr(code_module, "QFont", _FontOfQt512)
    card = _card()
    font = card.code_view.font()
    assert font.styleHint() == QtGui.QFont.StyleHint.Monospace
    assert card.code_view.toPlainText() == SCRIPT.rstrip("\n")


class TestCode:
    def test_a_short_script_is_shown_whole_and_read_only(self):
        card = _card()
        assert card.code_view.toPlainText() == SCRIPT.rstrip("\n")
        assert card.code_view.isReadOnly()
        assert "fold" not in _shown(card)

    def test_a_long_script_is_folded(self):
        lines = [("x%04d = 1" % index).ljust(39) for index in range(1376)]  # 60,000 characters in all
        lines[3] = "y = '" + "a" * 4994 + "'"  # one line of 5,000 characters, among the first ones shown
        code = "\n".join(lines)
        assert len(code) >= 60000 and max(map(len, lines)) == 5000
        started = time.monotonic()
        card = _card(code=code)
        assert time.monotonic() - started < 1
        assert card.code_view.blockCount() == code_module.FOLD_LINES
        button = _buttons(card)["fold"]
        assert not button.isHidden() and "1376" in button.text()
        button.click()
        assert card.code_view.blockCount() == 1376
        assert "1376" not in button.text()
        button.click()
        assert card.code_view.blockCount() == code_module.FOLD_LINES

    def test_a_script_of_the_fold_limit_is_not_folded(self):
        card = _card(code="\n".join("a = 1" for _ in range(code_module.FOLD_LINES)))
        assert "fold" not in _shown(card) and card.code_view.blockCount() == code_module.FOLD_LINES

    def test_the_code_is_highlighted(self):
        card = _card(code="def run():\n    return 'a'  # note\n")
        first = card.code_view.document().firstBlock()
        assert first.layout().formats()  # def is a keyword
        assert len(first.next().layout().formats()) >= 3  # return, the string, the comment

    def test_a_triple_quoted_string_goes_over_lines(self):
        card = _card(code='x = """a\nb\nc"""\ny = 1\n')
        middle = card.code_view.document().findBlockByNumber(1)
        formats = middle.layout().formats()
        assert len(formats) == 1 and formats[0].length == 1  # the whole line is the string


class TestKind:
    def test_a_script_always_has_its_code_view_even_empty(self):
        for kind in ("pyqgis", "processing_script"):
            assert _card(kind, code="", install=False).code_view is not None

    def test_a_model_never_has_a_code_view_even_given_code_or_no_outline(self):
        assert _card("model", code=SCRIPT, outline=OUTLINE).code_view is None
        assert _card("model", code=SCRIPT).code_view is None
        assert _card("model", code="").code_view is None

    def test_a_script_shows_no_outline(self):
        assert "native:buffer" not in _texts(_card("processing_script", outline=OUTLINE))


class TestModel:
    def test_a_model_shows_its_outline_and_no_code_view(self):
        card = _card("model", "", OUTLINE)
        text = _texts(card)
        assert "native:buffer" in text and "zone" in text and "out" in text
        assert card.code_view is None
        assert "fold" not in _shown(card)


class TestState:
    def test_installed_replaces_the_install_button_by_its_text(self):
        card = _card("processing_script")
        card.set_installed("Installed: Scripts / count_layers")
        assert "install" not in _shown(card)
        assert "Installed: Scripts / count_layers" in _texts(card)

    def test_failed_says_why_and_keeps_the_install_button(self):
        card = _card("processing_script")
        card.set_failed("It did not load.")
        assert "It did not load." in _texts(card)
        assert "install" in _shown(card)

    def test_a_new_state_replaces_the_old_one(self):
        card = _card("processing_script")
        card.set_failed("It did not load.")
        card.set_installed("Installed: x")
        assert "It did not load." not in _texts(card) and "Installed: x" in _texts(card)


class TestLook:
    @pytest.mark.parametrize("dark", [False, True])
    def test_restyle_takes_the_palette(self, dark):
        card = _card(dark=not dark)
        card.restyle(design.tokens(dark), dark)
        palette = design.tokens(dark)
        assert palette["fm_group"] in card.styleSheet()
        assert palette["fm_field"] in card.code_view.styleSheet()

    @pytest.mark.parametrize("dark", [False, True])
    def test_every_color_of_the_code_reads_on_its_background(self, dark):
        palette, style = design.tokens(dark), thread_module.look_of
        for color in code_module.syntax_colors(dark).values():
            assert style.contrast(color, palette["fm_field"]) >= 4.5

    def test_the_card_has_its_object_names(self):
        card = _card()
        assert card.objectName() == "frame_agent_code"
        assert card.code_view.objectName() == "plainTextEdit_agent_code"


class TestThread:
    def test_add_code_puts_a_card_in_the_thread_and_a_line_in_its_transcript(self):
        thread = thread_module.AgentThread(lambda: design.tokens(False), lambda: False, lambda: None)
        thread.resize(400, 600)
        thread.show()
        card = thread.add_code("count_layers", "processing_script", "Counts.", SCRIPT, (), lambda: None,
                               lambda: None, lambda: None)
        assert isinstance(card, code_module.CodeCard)
        assert "</> count_layers (Processing script)" in thread.toPlainText()
        thread.deleteLater()
