"""Where the handle goes for a pair of panels, and what is kept of a handle dragged (ui/layout/stack_room.py), with a
real splitter."""
import importlib
import json
import sys
import types

import pytest

from ..widgets import test_module_tab_qt as support
from ..widgets.test_module_tab_qt import _APP, PKG, QtCore, QtWidgets

real_qt = support.real_qt
pytestmark = pytest.mark.unit


class Page(QtWidgets.QWidget):
    """A panel that asks for a height."""

    def __init__(self, height, more=0):
        super().__init__()
        self.asked, self.more = height, more

    def natural_height(self):
        return self.asked

    def more_height(self):
        return self.more


class Native(QtWidgets.QWidget):
    def sizeHint(self):  # noqa: N802 - Qt name
        return QtCore.QSize(200, 300)


class Sections(QtCore.QObject):
    def __init__(self, pages, tabs):
        super().__init__()
        self._splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.top, below = QtWidgets.QWidget(), QtWidgets.QWidget()
        for stack in (self.top, below):
            self._splitter.addWidget(stack)
        self._splitter.resize(300, 800)
        self._splitter.show()
        self._pages, self.open, self._dock = dict(pages), (None, None), types.SimpleNamespace()
        self._tabs = tabs
        self.placed = 0

    def _has_tabs(self):
        return self._tabs

    def _open_in_stack(self, key):
        return key == self.open[0]

    def bottom_key(self):
        return self.open[1]

    def _is_custom(self, key):
        return key.startswith("module_")

    def chrome_height(self, above):
        return 40 if above else 30

    def _share_room(self):
        self.placed += 1


@pytest.fixture
def room(monkeypatch):
    """``make(tabs)``: the room of a dock with four panels and the sections of FilterMate; ``room.settings``: what
    QGIS keeps."""
    dock_chrome = types.ModuleType(PKG + ".ui.layout.dock_chrome")
    dock_chrome.TOP_KEYS, dock_chrome._tr = ("agent", "exploring", "module_a", "module_c"), lambda text: text
    monkeypatch.setitem(sys.modules, dock_chrome.__name__, dock_chrome)
    module = importlib.import_module(PKG + ".ui.layout.stack_room")
    stored, made, project = {}, [], {"key": "p1"}

    class Settings:
        def value(self, name, default=None):
            return stored.get(name, default)

        def setValue(self, name, value):  # noqa: N802 - Qt name
            stored[name] = value
            stored["writes"] = stored.get("writes", 0) + 1
    monkeypatch.setattr(module, "QSettings", Settings)
    monkeypatch.setattr(module, "_project_key", lambda: project["key"])

    def make(tabs=True):
        pages = {"agent": Native(), "exploring": Native(), "module_a": Page(120), "module_c": Page(900),
                 "filtering": Native(), "module_b": Page(200, more=400), "module_d": Page(700)}
        sections = Sections(pages, tabs)
        found = module.StackRoom(sections)
        made.append(found)
        found.sections, found.settings, found.project, found.module = sections, stored, project, module
        return found
    yield make
    for found in made:
        found._release()
        found._writer.stop()
        found._sections._splitter.close()


def opened(room, above, below):
    room.sections.open = (above, below)
    return room.sizes()


def test_a_short_panel_takes_what_it_asks_for_and_the_other_one_the_rest(room):
    made = room()
    above, below = opened(made, "module_a", "module_d")
    assert above == 120 + 40 and above + below == made.room()


def test_what_is_left_goes_to_the_panel_that_shows_more_with_it(room):
    made = room()
    above, below = opened(made, "module_a", "module_b")
    assert below >= 200 + 30 + 400 and above >= 160


def test_agent_keeps_the_room_of_a_conversation_over_a_long_panel(room):
    made = room()
    above, _below = opened(made, "agent", "module_d")
    assert above >= round(made.room() * made.module.AGENT_PART) - 1


def test_a_handle_dragged_is_kept_for_its_pair_and_a_double_click_gives_it_back(room):
    made = room()
    placed = opened(made, "module_a", "module_d")
    made._splitter.setSizes([400, made.room() - 400])
    assert made.moved([400, made.room() - 400]) and made.sizes()[0] == pytest.approx(400, abs=1)
    assert opened(made, "module_a", "module_b")[0] != 400, "another pair has its own place"
    assert opened(made, "module_a", "module_d")[0] == pytest.approx(400, abs=1)
    made.fit()
    assert made.sections.placed == 1 and made.sizes() == placed


def test_the_settings_are_written_once_for_a_drag(room):
    made = room()
    opened(made, "module_a", "module_d")
    for height in range(300, 400, 10):
        made.moved([height, made.room() - height])
    assert "writes" not in made.settings
    made._write()
    assert made.settings["writes"] == 1
    assert list(json.loads(made.settings[made.module.KEPT_KEY])["p1"]) == ["module_a|module_d"]


def test_a_panel_made_later_does_not_take_the_place_of_one_deleted(room):
    made = room()
    opened(made, "module_a", "module_d")
    made.moved([400, made.room() - 400])
    made.forget(iter(["module_d"]))
    assert made.kept(("module_a", "module_d")) is None
    made._write()
    assert "p1" not in json.loads(made.settings[made.module.KEPT_KEY])


def test_another_project_has_its_own_places(room):
    made = room()
    opened(made, "module_a", "module_d")
    made.moved([400, made.room() - 400])
    made.project_changed()
    made.project["key"] = "p2"
    assert made.kept(("module_a", "module_d")) is None
    made.project_changed()
    made.project["key"] = "p1"
    assert made.kept(("module_a", "module_d")) == pytest.approx(400 / made.room(), abs=.001)


def test_the_places_of_a_project_not_saved_yet_are_its_own_once_it_is(room):
    made = room()
    made.project["key"] = ""
    opened(made, "module_a", "module_d")
    made.moved([400, made.room() - 400])
    made._write()
    assert made.module.KEPT_KEY not in made.settings
    made.project["key"] = "p3"
    assert made.kept(("module_a", "module_d")) is not None
    made._write()
    assert "p3" in json.loads(made.settings[made.module.KEPT_KEY])


def test_settings_that_are_not_ours_are_read_as_none(room):
    made = room()
    for text in ("", "[]", "nothing", '{"p1": 3}', '{"p1": {"module_a|module_d": "x"}}', '{"p1": {"a|b": 7}}'):
        made.settings[made.module.KEPT_KEY] = text
        made._stored = None
        assert made.kept(("module_a", "module_d")) is None


def test_the_sections_of_filtermate_are_placed_by_what_they_hold_with_the_tabs_only(room):
    assert opened(room(tabs=False), "exploring", "filtering") is None, "the share of the dock says it, as in 5.1.1"
    made = room()
    sizes = opened(made, "exploring", "filtering")
    assert sizes is not None and sizes[1] >= 300 + 30
    assert made.moved([500, 300]) is False and made.sizes() is None, "dragged: the share of the dock keeps it"
    made.fit()
    assert made.sizes() == sizes
