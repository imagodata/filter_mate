"""A predicate in the words of the user, in a panel and in the editor of its widget (spatial_row.predicate_word):
« Intersect » was read in English in a duo made by « + » (2026-12-18). What a row keeps stays its label of the
catalog."""
import importlib
import types

import pytest

from .test_module_tab_qt import PKG, QtCore, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture
from .test_spatial_row_qt import make_row

pytestmark = pytest.mark.unit
CATALOG = ["Intersect", "Contain", "Disjoint", "Equal", "Touch", "Overlap", "Are within", "Cross"]
FRENCH = {"Intersect": "Intersecte", "Contain": "Contient", "Disjoint": "Disjoint de", "Equal": "Égal à",
          "Touch": "Touche", "Overlap": "Chevauche", "Are within": "Sont dans", "Cross": "Croise"}


@pytest.fixture
def spatial(monkeypatch):
    """ui/widgets/spatial_row.py with the words of the panels in French, and those of FILTERING left as they are."""
    module = importlib.import_module(PKG + ".ui.widgets.spatial_row")
    plain = module.QCoreApplication

    class Translated:
        instance = staticmethod(plain.instance)

        @staticmethod
        def translate(context, text, *_more):
            return FRENCH[text] if context == "Modules" and text in FRENCH else text
    monkeypatch.setattr(module, "QCoreApplication", Translated)
    return module


def test_every_predicate_of_the_catalog_has_a_word_of_the_panels(spatial):
    assert [spatial.predicate_word(name) for name in CATALOG] == [FRENCH[name] for name in CATALOG]
    assert set(CATALOG) | {"BBOX"} == set(spatial.PREDICATE_LABELS)  # a predicate added there needs its word here


def test_a_name_without_a_word_is_said_as_it_is(spatial):
    assert spatial.predicate_word("BBOX") == "BBOX" and spatial.predicate_word("Elsewhere") == "Elsewhere"


def test_the_summary_of_a_spatial_filter_says_its_predicates_in_the_language_of_the_user(spatial):
    settings = dict(make_row()["settings"], geometric_predicates=["Are within", "Intersect"])
    row = make_row(settings=settings)
    assert spatial.summary_text(row) == "Roads, Plots · Intersecte, Sont dans"
    assert row["settings"]["geometric_predicates"] == ["Are within", "Intersect"]  # what FILTERING and the filter read


def test_without_a_translation_the_words_are_those_of_filtering():
    module = importlib.import_module(PKG + ".ui.widgets.spatial_row")
    assert [module.predicate_word(name) for name in CATALOG] == CATALOG


def test_the_editor_lists_them_in_the_language_of_the_user_and_keeps_their_labels(spatial, monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    monkeypatch.setattr(editor_module, "QgsVectorLayer", object)
    monkeypatch.setattr(editor_module, "predicate_word", spatial.predicate_word)
    editor = editor_module.WidgetEditor(project=types.SimpleNamespace(mapLayers=lambda: {}))
    items = [editor.predicates.item(number) for number in range(editor.predicates.count())]
    assert [item.text() for item in items] == [FRENCH[name] for name in CATALOG] + ["BBOX"]
    assert [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in items] == CATALOG + ["BBOX"]
    editor.close()


# --- the list of FILTERING: its names kept, its words shown (ui/widgets/shown_words.py) ------------------------------

class _Checkable(QtWidgets.QComboBox):
    """A ``QgsCheckableComboBox`` as far as its words go: a list of boxes, and a field QGIS writes the names in."""

    def __init__(self, names):
        super().__init__()
        self.setEditable(True)
        self.addItems(names)
        self.resize(260, 28)
        self.checked, self.default = [], ""

    def checkedItems(self):
        return list(self.checked)

    def defaultText(self):
        return self.default

    def separator(self):
        return ", "

    def check(self, *names):
        """As QGIS: the names of the boxes checked written in the field, the default one for none."""
        self.checked = list(names)
        self.setEditText(", ".join(names) or self.default)


@pytest.fixture
def relations(real_qt, spatial):  # noqa: F811
    words = importlib.import_module(PKG + ".ui.widgets.shown_words")
    listed = _Checkable(CATALOG)
    listed.default = "Intersect"
    listed.setEditText("Intersect")
    listed.show()
    shown = words.ShownWords(listed, spatial.predicate_word)
    for _turn in range(4):
        QtWidgets.QApplication.processEvents()
    yield types.SimpleNamespace(listed=listed, shown=shown, module=words)
    listed.close()
    listed.deleteLater()


def test_the_list_of_filtering_says_its_relations_in_the_language_of_the_user(relations):
    """« Intersect » in the band above FILTERING, « Intersecte » in the band of a duo of panels (18 and 20/12/2026)."""
    listed = relations.listed
    assert listed.lineEdit().text() == "Intersecte", "the one it means with no box checked"
    listed.check("Touch", "Are within")
    assert listed.lineEdit().text() == "Touche, Sont dans"
    assert listed.checkedItems() == ["Touch", "Are within"], "what everything reads stays the names"
    assert [listed.itemText(row) for row in range(listed.count())] == CATALOG
    listed.check()
    assert listed.lineEdit().text() == "Intersecte"


def test_the_lines_of_the_list_are_drawn_with_the_words(relations):
    delegate = relations.listed.view().itemDelegate()
    assert isinstance(delegate, relations.module._Words)
    assert [delegate.displayText(name, QtCore.QLocale()) for name in ("Intersect", "Cross", "BBOX")] \
        == ["Intersecte", "Croise", "BBOX"]


def test_words_without_room_are_cut_as_the_names_were(relations):
    listed = relations.listed
    listed.resize(90, 28)
    for _turn in range(4):
        QtWidgets.QApplication.processEvents()
    listed.check("Intersect", "Are within", "Overlap")
    assert listed.lineEdit().text().endswith("…") and listed.lineEdit().text().startswith("Inter")
    assert listed.checkedItems() == ["Intersect", "Are within", "Overlap"]
