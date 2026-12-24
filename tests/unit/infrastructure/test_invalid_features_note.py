# -*- coding: utf-8 -*-
"""Once, a note that Processing skips the features with an invalid geometry: in the place of the question that
stopped the start of QGIS at each session, read another setting and turned it off (2026-12-24)."""
import sys
import types
from pathlib import Path

import pytest

from infrastructure import invalid_features_note as note

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]


class FakeSettings:
    """QgsSettings stores strings once read back from disk."""

    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - QgsSettings API
        self.values[key] = value


class FakeItem:
    def __init__(self, title, text):
        self.title, self.text, self.widgets = title, text, []

    def layout(self):
        return types.SimpleNamespace(addWidget=self.widgets.append)

    def dismiss(self):  # QgsMessageBarItem: a slot of Qt, the item out of its bar
        pass


class FakeBar:
    def __init__(self):
        self.pushed, self.popped = [], []

    def createMessage(self, title, text):  # noqa: N802 - QgsMessageBar API
        return FakeItem(title, text)

    def pushWidget(self, item, level, duration):  # noqa: N802
        self.pushed.append((item, level, duration))

    def popWidget(self, item):  # noqa: N802
        self.popped.append(item)


class FakeIface:
    def __init__(self):
        self.bar, self.options = FakeBar(), []

    def messageBar(self):  # noqa: N802 - QgisInterface API
        return self.bar

    def mainWindow(self):  # noqa: N802
        return "main"

    def showOptionsDialog(self, *args):  # noqa: N802
        self.options.append(args)


class FakeButton:
    made = []

    def __init__(self, text=""):
        self.text, self.name, self.slots = text, "", []
        self.clicked = types.SimpleNamespace(connect=lambda slot, *how: self.slots.append((slot, how)))
        FakeButton.made.append(self)

    def setObjectName(self, name):  # noqa: N802 - Qt API
        self.name = name


@pytest.fixture
def processing(monkeypatch):
    """Processing as the note reads it: ``set(value)`` is what its option is set to; None, its default."""
    held = {"value": None}
    config = types.SimpleNamespace(FILTER_INVALID_GEOMETRIES="FILTER_INVALID_GEOMETRIES",
                                   getSetting=lambda name: held["value"] if name == "FILTER_INVALID_GEOMETRIES" else 9)
    module = types.ModuleType("processing.core.ProcessingConfig")
    module.ProcessingConfig = config
    for name in ("processing", "processing.core"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "processing.core.ProcessingConfig", module)
    monkeypatch.setattr(note, "_tr", lambda text: text)
    monkeypatch.setattr(note, "option_label", lambda: "Invalid features filtering")
    FakeButton.made = []
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtWidgets"], "QPushButton", FakeButton, raising=False)
    return lambda value: held.__setitem__("value", value)


@pytest.mark.parametrize("value, told", [(1, True), ("1", True), (0, False), (2, False), ("2", False), (None, False),
                                         ("skip", False), (True, False), (1.0, False), (object(), False)])
def test_only_skip_is_worth_a_note(processing, value, told):
    processing(value)
    assert note.skips() is told


def test_without_processing_nothing_is_skipped_whatever_its_settings_keep(monkeypatch, processing):
    # The contexts of FilterMate are those of Processing (dataobjects.createContext): not loaded, or its options
    # not read yet (None), none of them skips. The note said « skips » of what the settings kept (review, 24/12)
    kept = {"Processing/Configuration/FILTER_INVALID_GEOMETRIES": "1"}
    for loaded in (True, False):
        if not loaded:
            monkeypatch.setitem(sys.modules, "processing.core.ProcessingConfig", None)  # its import fails
        processing(None)
        iface, settings = FakeIface(), FakeSettings(kept)
        assert note.skips() is False
        assert note.maybe_note(iface, settings) is False and iface.bar.pushed == [] and settings.values == kept


def test_the_note_is_shown_once_and_writes_no_setting_of_qgis(processing):
    processing(1)
    iface, settings = FakeIface(), FakeSettings({"qgis/digitizing/validate_geometries": 2})
    assert note.maybe_note(iface, settings) is True
    (item, _level, duration), = iface.bar.pushed
    assert item.title == "FilterMate" and "« Invalid features filtering »" in item.text
    assert item.text.startswith("Features with an invalid geometry are left out") and duration == 0  # until read
    assert settings.values == {"qgis/digitizing/validate_geometries": 2, note.SEEN_KEY: True}  # nothing else written
    assert note.maybe_note(iface, settings) is False and len(iface.bar.pushed) == 1  # never again
    again = FakeSettings({note.SEEN_KEY: "true"})  # as read back from disk at the next session
    assert note.maybe_note(FakeIface(), again) is False


def test_its_button_opens_the_options_of_processing_and_closes_it(processing):
    processing("1")
    iface = FakeIface()
    assert note.maybe_note(iface, FakeSettings())
    (item, _level, _duration), = iface.bar.pushed
    (button,) = FakeButton.made
    assert item.widgets == [button] and button.name == "pushButton_filtermate_processing_options"
    (clicked, how), (closes, queued) = button.slots
    clicked(False)
    assert iface.options == [("main", note.OPTIONS_PAGE)] and how == ()
    # read, the note goes by the slot of its item, queued: after the click, never inside it
    from qgis.PyQt.QtCore import Qt
    assert closes == item.dismiss and queued == (Qt.ConnectionType.QueuedConnection,) and iface.bar.popped == []


def test_the_slot_of_its_button_holds_neither_its_item_nor_the_bar(processing):
    """In QGIS (check_invalid_features_note, 24/12/2026): the slot held the item to close it; the item keeps its
    button and the button its slot, a cycle nothing of Python held once the note was pushed. The garbage collector
    emptied the slot, the button stayed in the bar, and QGIS died at the click."""
    processing(1)
    iface = FakeIface()
    assert note.maybe_note(iface, FakeSettings())
    (item, _level, _duration), = iface.bar.pushed
    (button,) = FakeButton.made
    (clicked, _how), _closes = button.slots
    held = [cell.cell_contents for cell in clicked.__closure__ or ()]
    assert held == [iface]  # what opens the options, nothing of the note
    kept = (list(held) + list(vars(clicked).values()) + list(clicked.__defaults__ or ())
            + list((clicked.__kwdefaults__ or {}).values()))  # a default of an argument holds as a cell does
    assert not any(value is item or value is iface.bar or value is button for value in kept)


def test_an_item_without_the_slot_that_closes_it_is_still_shown(processing):
    processing(1)

    class Bar(FakeBar):
        def createMessage(self, title, text):  # noqa: N802 - QgsMessageBar API
            item = FakeItem(title, text)
            return types.SimpleNamespace(title=title, text=text, widgets=item.widgets, layout=item.layout)
    iface = FakeIface()
    iface.bar = Bar()
    assert note.maybe_note(iface, FakeSettings()) is True and len(iface.bar.pushed) == 1
    (button,) = FakeButton.made
    assert len(button.slots) == 1  # its cross closes it


@pytest.mark.parametrize("value", [None, 0, 2])
def test_nothing_is_said_of_the_default_nor_of_no_filtering(processing, value):
    """The default stops the algorithm and says so; « Do not filter » keeps the features: nothing silent."""
    processing(value)
    iface, settings = FakeIface(), FakeSettings()
    assert note.maybe_note(iface, settings) is False
    assert iface.bar.pushed == [] and settings.values == {}  # not seen: said the day the option is set to skip


def test_a_bar_that_is_gone_says_nothing_and_the_note_is_still_due(processing):
    processing(1)
    iface, settings = FakeIface(), FakeSettings()
    iface.messageBar = lambda: (_ for _ in ()).throw(RuntimeError("wrapped C/C++ object has been deleted"))
    assert note.maybe_note(iface, settings) is False and settings.values == {}
    iface = FakeIface()
    assert note.maybe_note(iface, settings) is True  # at the next opening


def test_the_options_open_whatever_the_signature(processing):
    class Old(FakeIface):
        def showOptionsDialog(self, *args):  # noqa: N802
            if args:
                raise TypeError("showOptionsDialog() takes no arguments")
            self.options.append(args)
    old = Old()
    note.open_options(old)
    assert old.options == [()]
    note.open_options(types.SimpleNamespace(mainWindow=lambda: None))  # nothing to open: no error


def test_a_translation_that_lost_the_name_of_the_option_is_said_in_english(processing, monkeypatch):
    monkeypatch.setattr(note, "_tr", lambda text: "Traitement ignore les entités invalides.")
    assert note.message() == note.MESSAGE.format(option="Invalid features filtering")
    monkeypatch.setattr(note, "_tr", lambda text: "Option « {option} » : entités ignorées.")
    assert note.message() == "Option « Invalid features filtering » : entités ignorées."
    asked = []
    monkeypatch.setattr(note, "_tr", lambda text: asked.append(text) or text)
    note.message()
    assert asked == [note.MESSAGE]  # the sentence the catalogues hold is the one said without them


def test_the_plugin_asks_nothing_at_the_start_of_qgis_any_more():
    source = (ROOT / "filter_mate.py").read_text(encoding="utf-8")
    assert "validate_geometries" not in source and "_check_geometry_validation_settings" not in source
    start = source.index("    def initGui(self):")
    init_gui = source[start:source.index("\n    def ", start + 10)]
    assert "_note_invalid_features" not in init_gui  # not while QGIS starts: when the panel opens
    run = source[source.index("    def run(self):"):]  # the last method of the plugin
    assert run.count("self._note_invalid_features()") == 1
    first, again = run.split("                else:\n", 1)
    assert "_note_invalid_features" in first and "_note_invalid_features" not in again  # its first opening only
    start = source.index("    def _note_invalid_features(self):")
    body = source[start:source.index("\n    def ", start + 10)]
    assert "QMessageBox" not in body and "setValue" not in body
