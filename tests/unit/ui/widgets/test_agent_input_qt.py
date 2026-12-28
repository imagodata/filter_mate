# -*- coding: utf-8 -*-
"""The line to ask of the AGENT panel (2026-11-24), on real Qt widgets (PyQt5, offscreen): several lines that grow,
Enter sends and Shift+Enter goes to the line, "@" offers the layers, and a request sent while the agent works waits
in view and goes when the request under way ends.
"""
import importlib
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_input_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock(), "qgis.PyQt.QtXml": MagicMock()}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return app, importlib.import_module(f"{_PKG}.ui.widgets.agent_panel")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, panel_module = _load()


from PyQt5 import QtTest  # noqa: E402

Qt = QtCore.Qt


def _run(ms=50):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def _panel():
    panel = panel_module.AgentPanel()
    panel.set_followup_mode("queue")  # these cases exercise explicit follow-up queuing
    panel.set_ready(True, "Claude")
    panel.resize(380, 600)
    panel.show()
    _run()
    return panel


def test_enter_sends_and_shift_enter_goes_to_the_line():
    panel = _panel()
    sent = []
    panel.send_requested.connect(sent.append)
    QtTest.QTest.keyClicks(panel.input, "garde les communes")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return, Qt.ShiftModifier)
    QtTest.QTest.keyClicks(panel.input, "et les routes")
    assert panel.input.text() == "garde les communes\net les routes" and sent == []
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    assert sent == ["garde les communes\net les routes"]


def test_the_line_grows_with_its_lines_up_to_five():
    panel = _panel()
    one = panel.input.height()
    panel.input.setText("a\nb\nc")
    _run()
    three = panel.input.height()
    panel.input.setText("\n".join("x" * 12))
    _run()
    many = panel.input.height()
    assert one == panel_module.INPUT_HEIGHT and three > one and many > three
    panel.input.setText("\n".join("x" * 40))
    _run()
    assert panel.input.height() == many  # five lines at most, then it scrolls
    panel.input.clear()
    _run()
    assert panel.input.height() == one


def test_the_arrows_give_the_previous_requests_from_the_first_line():
    panel = _panel()
    panel.input.remember("premier")
    panel.input.remember("second")
    QtTest.QTest.keyClicks(panel.input, "brouillon")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Up)
    assert panel.input.text() == "second"
    QtTest.QTest.keyClick(panel.input, Qt.Key_Up)
    assert panel.input.text() == "premier"
    QtTest.QTest.keyClick(panel.input, Qt.Key_Down)
    QtTest.QTest.keyClick(panel.input, Qt.Key_Down)
    assert panel.input.text() == "brouillon"
    panel.input.setText("ligne 1\nligne 2")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Up)  # from the second line: up a line, not the history
    assert panel.input.text() == "ligne 1\nligne 2"


def test_at_offers_the_layers_and_writes_the_name():
    panel = _panel()
    panel.input.layer_rows = lambda: [("communes_1", "communes", ""), ("troncon_2", "troncon_de_route", ""),
                                      ("batiment_3", "batiment", "")]
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, "filtre @tron")
    _run()
    completer = panel.input.completer
    assert completer.popup().isVisible() and completer.currentCompletion() == "troncon_de_route"
    # QCompleter can display its first completion without selecting a current popup row.
    completer.activated[QtCore.QModelIndex].emit(completer.popup().model().index(0, 0))
    assert panel.input.text() == "filtre troncon_de_route"
    QtTest.QTest.keyClicks(panel.input, " email@x")  # an "@" inside a word offers nothing
    _run()
    assert not completer.popup().isVisible()


def test_slash_suggests_available_skills_and_keeps_the_request_editable():
    panel = _panel()
    panel.input.skill_rows = lambda: [('/brainstorm — compare solutions', 'brainstorm'),
                                     ('/designer — maps and layouts', 'designer')]
    sent = []
    panel.send_requested.connect(sent.append)
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, '/des')
    _run()
    completer = panel.input.completer
    assert completer.popup().isVisible() and completer.completionCount() == 1
    assert 'maps and layouts' in completer.currentCompletion()
    completer.activated[QtCore.QModelIndex].emit(completer.popup().model().index(0, 0))
    assert panel.input.text() == '/designer ' and not sent
    completer.popup().hide()
    QtTest.QTest.keyClicks(panel.input, 'a map')
    assert not completer.popup().isVisible()
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    assert sent == ['/designer a map']
    panel.close()


def test_slash_completion_preserves_text_after_the_cursor_and_does_not_intercept_paths():
    panel = _panel()
    panel.input.skill_rows = lambda: [('/brainstorm — compare solutions', 'brainstorm')]
    panel.input.setText('/bra\nKeep my detailed request')
    cursor = panel.input.textCursor()
    cursor.setPosition(4)
    panel.input.setTextCursor(cursor)
    panel.input._offer_names()
    completer = panel.input.completer
    completer.activated[QtCore.QModelIndex].emit(completer.popup().model().index(0, 0))
    assert panel.input.text() == '/brainstorm\nKeep my detailed request'
    panel.input.setText('/tmp/data.geojson')
    panel.input._offer_names()
    assert not completer.popup().isVisible()
    panel.input.setText('use /brainstorm')
    panel.input._offer_names()
    assert not completer.popup().isVisible()
    panel.close()


@pytest.mark.parametrize('key', [Qt.Key_Return, Qt.Key_Tab])
def test_slash_keyboard_accepts_the_first_suggestion_without_sending(key):
    panel = _panel()
    panel.input.skill_rows = lambda: [('/brainstorm — compare solutions', 'brainstorm')]
    sent, stops = [], []
    panel.send_requested.connect(sent.append)
    panel.stop_requested.connect(lambda: stops.append(True))
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, '/bra')
    _run()
    QtTest.QTest.keyClick(panel.input, key)
    _run()
    assert panel.input.text() == '/brainstorm ' and not sent
    panel.input.setText('/')
    panel.input._offer_names()
    QtTest.QTest.keyClick(panel.input, Qt.Key_Escape)
    assert not panel.input.completer.popup().isVisible() and not stops
    panel.close()


def _labels(completer):
    model = completer.completionModel()
    return [(model.index(row, 0).data(), bool(model.index(row, 0).flags() & Qt.ItemIsEnabled))
            for row in range(model.rowCount())]


def test_a_lone_slash_lists_the_skills_under_their_families_and_never_chooses_a_heading():
    panel = _panel()
    panel.input.commands = ()
    panel.input.skill_rows = lambda: [('/open-data — Bring data in', 'open-data'), ('/datasets — Find datasets', 'datasets'),
                                     ('/styles — Compose a style', 'styles')]
    panel.input.skill_family = lambda name: "Map" if name == "styles" else "Data"
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, '/')
    _run()
    completer = panel.input.completer
    assert _labels(completer) == [("Data", False), ('/open-data — Bring data in', True), ('/datasets — Find datasets', True),
                                  ("Map", False), ('/styles — Compose a style', True)]
    assert completer.popup().currentIndex().data() == '/open-data — Bring data in'
    for _step in range(2):  # past the heading of the second family
        QtTest.QTest.keyClick(completer.popup(), Qt.Key_Down)
    assert completer.popup().currentIndex().data() == '/styles — Compose a style'
    panel.input._insert_row(completer.completionModel().index(0, 0))
    assert panel.input.text() == '/'  # a heading is no skill
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    assert panel.input.text() == '/styles '
    panel.close()


def test_the_arrows_and_the_pages_of_the_list_never_stop_on_a_heading_nor_on_nothing():
    """Second review of the lot: Down on the last skill chose nothing, then the heading at the top, and Return then
    inserted the first skill."""
    panel = _panel()
    panel.input.commands = ()
    names = ['a%02d' % number for number in range(40)]
    panel.input.skill_rows = lambda: [('/%s — Skill' % name, name) for name in names]
    panel.input.skill_family = lambda name: "Family %d" % (names.index(name) // 5)
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, '/')
    _run()
    popup = panel.input.completer.popup()

    def chosen(key):
        QtTest.QTest.keyClick(popup, key)
        return popup.currentIndex().data()

    assert chosen(Qt.Key_Up) == '/a39 — Skill' and chosen(Qt.Key_Down) == '/a00 — Skill'
    seen = [chosen(Qt.Key_Down) for _ in range(39)]
    assert seen == ['/%s — Skill' % name for name in names[1:]]
    page = panel.input.MOST_SKILLS - 1
    assert chosen(Qt.Key_PageUp) == '/%s — Skill' % names[39 - page]
    assert [chosen(Qt.Key_PageUp) for _ in range(6)][-1] == '/a00 — Skill'
    assert [chosen(Qt.Key_PageDown) for _ in range(6)][-1] == '/a39 — Skill'
    QtTest.QTest.keyClick(popup, Qt.Key_Return)
    assert panel.input.text() == '/a39 '
    panel.close()


def test_letters_after_the_slash_find_a_word_of_a_title_without_headings():
    panel = _panel()
    panel.input.commands = ()
    panel.input.skill_rows = lambda: [('/designer — Coordonner les styles', 'designer'), ('/styles — Composer', 'styles'),
                                     ('/asset-maintenance — Équipements', 'asset-maintenance')]
    panel.input.skill_family = lambda name: "Famille"
    panel.input.setFocus()
    for typed, found in (('/sty', ['/styles — Composer', '/designer — Coordonner les styles']),
                         ('/equ', ['/asset-maintenance — Équipements'])):
        panel.input.setText('')
        QtTest.QTest.keyClicks(panel.input, typed)
        _run()
        assert _labels(panel.input.completer) == [(label, True) for label in found]
    QtTest.QTest.keyClick(panel.input, Qt.Key_Tab)
    assert panel.input.text() == '/asset-maintenance '
    panel.close()


def test_at_offers_homonyms_apart_and_writes_the_id():
    panel = _panel()
    panel.input.layer_rows = lambda: [("id_est", "communes", "Est"), ("id_ouest", "communes", "Ouest")]
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, "voir @com")
    _run()
    completer = panel.input.completer
    assert completer.popup().isVisible() and completer.currentCompletion() == "communes (Est)"
    completer.activated[QtCore.QModelIndex].emit(completer.popup().model().index(1, 0))
    assert panel.input.text() == "voir id_ouest"


def test_a_request_sent_while_working_waits_in_view_then_goes():
    panel = _panel()
    sent = []
    panel.queued_send_requested.connect(lambda text, posture: sent.append((text, posture)))
    panel.set_working(True)
    panel.input.setText("et les bâtiments")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    assert sent == [] and panel.queued == "et les bâtiments" and panel.input.text() == ""
    assert panel.queue_row.isVisibleTo(panel) and "Next: et les bâtiments" in panel.queue_label.toolTip() + panel.queue_label._full
    panel.set_working(False)
    _run()
    assert sent == [("et les bâtiments", "act")] and panel.queued == "" and not panel.queue_row.isVisibleTo(panel)
    assert panel.input.text() == ""  # dispatch carries the posture without replacing the user's next draft


def test_a_request_waiting_can_be_taken_back():
    panel = _panel()
    sent = []
    panel.send_requested.connect(sent.append)
    panel.set_working(True)
    panel.input.setText("plus tard")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    panel.queue_cancel.click()
    assert panel.queued == "" and panel.input.text() == "plus tard" and not panel.queue_row.isVisibleTo(panel)
    panel.set_working(False)
    _run()
    assert sent == []


def test_a_new_conversation_drops_the_request_waiting():
    panel = _panel()
    sent = []
    panel.send_requested.connect(sent.append)
    panel.set_working(True)
    panel.input.setText("oubliée")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    panel.clear_thread()
    panel.set_working(False)
    _run()
    assert sent == [] and panel.queued == ""


def test_stop_keeps_the_request_waiting_without_sending_it():
    panel = _panel()
    sent, stops = [], []
    panel.send_requested.connect(sent.append)
    panel.stop_requested.connect(lambda: stops.append(True))
    panel.set_working(True)
    panel.input.setText("la suivante")
    QtTest.QTest.keyClick(panel.input, Qt.Key_Return)
    QtTest.QTest.keyClick(panel.input, Qt.Key_Escape)
    assert stops == [True]
    panel.set_working(False)
    _run()
    assert sent == [] and panel.queued == "la suivante" and panel.queue_row.isVisibleTo(panel)
    panel.input.setText("longue question")  # the stopped request came back in the line
    panel.cancel_queued()
    assert panel.input.text() == "longue question\nla suivante" and panel.queued == ""


def _custom_panels():
    bati = [{"id": "m1.w1", "kind": "number", "title": "Batiments"}, {"id": "m1.w2", "kind": "number", "title": "Étages"},
            {"id": "m1.w3", "kind": "map_choice", "title": "Choix sur la carte"}]
    return [{"id": "m1", "title": "Bâti", "rows": bati},
            {"id": "m2", "title": "Réseau d'eau", "rows": [{"id": "m2.w1", "kind": "number", "title": "Étages"}]}]


def _shown(panel):
    model = panel.input.completer.completionModel()
    return [model.index(row, 0).data() for row in range(model.rowCount())]


def _at(panel, words):
    panel.input.clear()
    panel.input.setFocus()
    QtTest.QTest.keyClicks(panel.input, words)
    _run()
    return _shown(panel) if panel.input.completer.popup().isVisible() else []


def _choose(panel, label):
    popup = panel.input.completer.popup()
    row = _shown(panel).index(label)
    panel.input.completer.activated[QtCore.QModelIndex].emit(popup.model().index(row, 0))


def test_at_offers_the_layers_then_the_panels_then_their_widgets():
    panel = _panel()
    panel.input.layer_rows = lambda: [("batiment_1", "batiment", ""), ("routes_2", "routes", "")]
    panel.panel_source = _custom_panels
    assert _at(panel, "vois @") == ["batiment", "routes", "Bâti (m1)", "Réseau d'eau (m2)", "Batiments — Bâti (m1.w1)",
                                    "Étages — Bâti (m1.w2)", "Étages — Réseau d'eau (m2.w1)"]
    panel.close()


def test_at_finds_a_panel_by_its_title_whatever_its_accents_and_leaves_the_layers_as_they_were():
    panel = _panel()
    panel.input.layer_rows = lambda: [("batiment_1", "batiment", ""), ("routes_2", "routes", "")]
    panel.panel_source = _custom_panels
    assert _at(panel, "@bat") == ["batiment", "Bâti (m1)", "Batiments — Bâti (m1.w1)"]
    assert _at(panel, "@ETAG") == ["Étages — Bâti (m1.w2)", "Étages — Réseau d'eau (m2.w1)"]
    assert _at(panel, "@eau") == ["Réseau d'eau (m2)"]  # a word of the title, not the panel a widget belongs to
    assert _at(panel, "@rout") == ["routes"]
    assert _at(panel, "@m1") == []  # the title is searched, not the id
    panel.close()


def test_at_writes_the_title_and_the_id_of_a_panel_or_of_a_widget():
    panel = _panel()
    panel.panel_source = _custom_panels  # a project with no layer
    _at(panel, "coupe @bat")
    _choose(panel, "Bâti (m1)")
    assert panel.input.text() == "coupe “Bâti” (m1) "
    _at(panel, "@eta")
    _choose(panel, "Étages — Réseau d'eau (m2.w1)")
    assert panel.input.text() == "“Étages” (m2.w1) "
    panel.input.setText("garde  et le reste")
    cursor = panel.input.textCursor()
    cursor.setPosition(6)
    panel.input.setTextCursor(cursor)
    QtTest.QTest.keyClicks(panel.input, "@bati")  # QtTest types ASCII only
    _run()
    _choose(panel, "Bâti (m1)")
    assert panel.input.text() == "garde “Bâti” (m1) et le reste"  # one space, the one that was there
    panel.close()


def test_at_writes_a_panel_as_the_dock_names_it_and_a_widget_by_its_id():
    """The controller gives the word of the dock for a panel (``panel_written``): the tools of a panel come with it."""
    panel = _panel()
    panel.panel_source = _custom_panels
    panel.input.panel_written = lambda title, panel_id: "Panneau « {} » ({})".format(title, panel_id)
    _at(panel, "coupe @bat")
    _choose(panel, "Bâti (m1)")
    assert panel.input.text() == "coupe Panneau « Bâti » (m1) "
    _at(panel, "@eta")
    _choose(panel, "Étages — Réseau d'eau (m2.w1)")
    assert panel.input.text() == "“Étages” (m2.w1) "
    panel.close()


def test_the_panels_are_read_when_the_list_opens_not_at_each_letter():
    panel = _panel()
    read = []
    panel.panel_source = lambda: read.append(1) or _custom_panels()
    _at(panel, "@batim")
    assert len(read) == 1
    QtTest.QTest.keyClicks(panel.input, "zzz @")  # another "@": read again
    _run()
    assert len(read) == 2
    panel.close()


def test_a_project_without_panels_offers_the_layers_alone():
    panel = _panel()
    panel.input.layer_rows = lambda: [("batiment_1", "batiment", "")]
    panel.panel_source = lambda: []
    assert _at(panel, "@") == ["batiment"]

    def closing():
        raise RuntimeError("a project closing")

    panel.panel_source = closing
    assert _at(panel, "@bat") == ["batiment"]
    panel.close()
