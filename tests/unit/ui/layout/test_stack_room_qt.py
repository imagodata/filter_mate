"""Where the handle goes for a pair of panels, and what is kept of a handle dragged (ui/layout/stack_room.py), with a
real splitter."""
import importlib
import json
import sys
import types

import pytest

from ..widgets import test_module_tab_qt as support
from ..widgets.test_module_tab_qt import _APP, PKG, QtCore, QtGui, QtWidgets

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


def file(name):
    return types.SimpleNamespace(place=name)


def kept(made, name):
    """What the settings keep for the project saved in ``name``: the heights given above in ``dragged``."""
    pairs = json.loads(made.settings.get(made.module.KEPT_KEY, "{}")).get(made.module._key(name), {})
    return {pair: round(share * made.room()) for pair, share in pairs.items()}


def dragged(made, above, below, height):
    opened(made, above, below)
    made.moved([height, made.room() - height])


@pytest.fixture
def saved(room):
    """A project saved in a.qgz, a handle dragged in it."""
    made = room()
    made.project["key"] = made.module._key("a.qgz")
    dragged(made, "module_a", "module_d", 400)
    return made


def test_the_places_of_a_project_not_saved_yet_are_its_own_once_it_is(room):
    made = room()
    made.project["key"] = ""
    dragged(made, "module_a", "module_d", 400)
    made._write()
    assert made.module.KEPT_KEY not in made.settings
    made.project["key"] = made.module._key("a.qgz")  # said by QGIS before the file is written
    assert made.kept(("module_a", "module_d")) is not None
    made.follow_saved_file(file(""), file("a.qgz"))
    assert made.kept(("module_a", "module_d")) is not None and kept(made, "a.qgz") == {"module_a|module_d": 400}


def test_a_project_saved_as_another_keeps_its_places_and_each_has_its_own(saved):
    """2026-12-25: they stayed with the first file, and the copy opened as the panels place it."""
    placed = saved.sizes()
    saved.project["key"] = saved.module._key("b.qgz")
    assert saved.sizes() == placed, "nothing moves while the file is written"
    saved.follow_saved_file(file("a.qgz"), file("b.qgz"))
    assert saved.sizes() == placed
    dragged(saved, "module_a", "module_d", 300)
    dragged(saved, "module_a", "module_b", 350)
    saved._write()
    assert kept(saved, "a.qgz") == {"module_a|module_d": 400}
    assert kept(saved, "b.qgz") == {"module_a|module_d": 300, "module_a|module_b": 350}


def test_a_file_qgis_could_not_write_leaves_the_places_with_the_first(saved):
    """The project keeps the name of that file, and it is not followed there."""
    saved.project["key"] = saved.module._key("b.qgz")
    dragged(saved, "module_a", "module_b", 350)
    saved._write()
    assert kept(saved, "a.qgz") == {"module_a|module_d": 400, "module_a|module_b": 350} and kept(saved, "b.qgz") == {}


@pytest.mark.parametrize("first", ("a.qgz", ""))
@pytest.mark.parametrize("places", (True, False))
def test_the_places_of_a_project_written_over_go(room, first, places):
    """Its panels have the ids of those of the project written there: m1, m2."""
    made = room()
    made.project["key"] = made.module._key("b.qgz")
    dragged(made, "module_a", "module_b", 350)
    made.project_changed()
    made.project["key"] = made.module._key(first)
    if places:
        dragged(made, "module_a", "module_d", 400)
    made.kept(("module_a", "module_d"))
    made.follow_saved_file(file(first), file("b.qgz"))
    assert kept(made, "b.qgz") == ({"module_a|module_d": 400} if places else {})
    assert made.kept(("module_a", "module_b")) is None


@pytest.mark.parametrize("read_first", (False, True))
def test_a_project_closed_at_once_leaves_its_places_to_the_copy_alone(saved, read_first):
    """Followed when it is closed (FilterMateApp.unbind_project), before or after the panels let it go."""
    if read_first:
        saved.project_changed()
        saved.project["key"] = saved.module._key("c.qgz")
        assert saved.kept(("module_a", "module_d")) is None
    saved.follow_saved_file(file("a.qgz"), file("b.qgz"))
    if not read_first:
        saved.project_changed()
        saved.project["key"] = saved.module._key("c.qgz")
    dragged(saved, "module_a", "module_d", 300)
    saved._write()
    assert [kept(saved, name).get("module_a|module_d") for name in ("a.qgz", "b.qgz", "c.qgz")] == [400, 400, 300]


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


def test_a_panel_made_by_hand_is_placed_by_what_its_session_shows(room):
    """Audit of 21/12/2026: a panel made by hand opens, and its session 70 ms later. The handle was placed for the
    panel as it opened, before the band of its criteria and the bar of the session were there, and the session froze
    it: 48 px for the panel, all of them under the bar. Who opens the session of a panel just made says so
    (``opens_edited``): it is placed by what it shows while it is followed; later in the session, a widget that comes
    leaves the handle where it is."""
    made = room()
    editor = types.SimpleNamespace(editing=False)
    made.sections._dock._fm_layout_editor = editor
    assert opened(made, "module_a", "module_d")[0] == 120 + 40
    made.again()  # the band of its criteria comes, and FILTERING takes its place under it: asked again, as in QGIS
    editor.editing = True  # its session opens
    made.opens_edited()
    made.sections._pages["module_a"].asked = 206  # with the bar of the session over its rows
    made._again()  # what a LayoutRequest of one of the two panels asks for, a moment later
    assert made.sections.placed == 1 and made.sizes()[0] == 206 + 40
    made._opened = 0.0  # later in the session: the pair opened more than five seconds ago
    made.sections._pages["module_a"].asked = 500  # a widget added in the session, its form unfolded
    made.changed("module_a", False)
    made._again()
    assert made.sections.placed == 1 and made.sizes()[0] == 206 + 40
    editor.editing = False  # Done: placed by what the panel keeps
    made.sections._pages["module_a"].asked = 300
    made.again()
    made._again()
    assert made.sections.placed == 2 and made.sizes()[0] == 300 + 40


def test_a_session_opened_on_a_panel_just_opened_leaves_the_handle(room):
    """Review of 21/12/2026: a tab clicked, then its pencil a second later. The rows unfold to be edited, which is
    not what the panel needs: the handle stays, as when the pencil comes later. So does it for a pair that opens
    during a session (another tab clicked)."""
    made = room()
    editor = types.SimpleNamespace(editing=False)
    made.sections._dock._fm_layout_editor = editor
    assert opened(made, "module_a", "module_d")[0] == 120 + 40
    editor.editing = True  # the pencil, within the five seconds the pair is followed
    made.sections._pages["module_a"].asked = 500  # its rows unfolded
    made._again()
    assert made.sections.placed == 0 and made.sizes()[0] == 120 + 40
    made.changed("module_a", False)  # a widget added at once
    made._again()
    assert made.sections.placed == 0 and made.sizes()[0] == 120 + 40


def test_the_places_of_a_project_go_to_the_file_it_was_saved_in_before_the_dock_is_there(saved):
    """Saved under another name before FilterMate was opened (FilterMateApp._follow_saved_before)."""
    saved._write()
    saved.module.copy_places([(file("a.qgz"), file("b.qgz"))])
    assert kept(saved, "b.qgz") == kept(saved, "a.qgz") == {"module_a|module_d": 400}
    saved.module.copy_places([(file("c.qgz"), file("b.qgz"))])  # nothing to give: those of the file written over go
    assert kept(saved, "b.qgz") == {} and kept(saved, "a.qgz") == {"module_a|module_d": 400}
    saved.module.copy_places([(file("a.qgz"), file("b.qgz")), (file("c.qgz"), file("a.qgz")),  # a.qgz written over
                              (file("a.qgz"), file("d.qgz")), (types.SimpleNamespace(place=""), file("c.qgz"))])
    assert [kept(saved, name) for name in ("a.qgz", "b.qgz", "c.qgz", "d.qgz")] == [
        {}, {"module_a|module_d": 400}, {}, {"module_a|module_d": 400}]


def test_the_places_of_a_project_written_over_go_to_its_backup(saved):
    """And each has those of the other when it is the backup that is put back."""
    saved._write()
    saved.module.copy_places([(file("a.qgz"), file("b.qgs"))])
    dragged(saved, "module_a", "module_d", 300)
    saved.follow_saved_file(file("a.qgz"), file("b.qgs"), file("b.qgs~"))
    assert [kept(saved, name).get("module_a|module_d") for name in ("a.qgz", "b.qgs", "b.qgs~")] == [300, 300, 400]
    saved.project_changed()
    saved.project["key"] = saved.module._key("b.qgs~")
    assert saved.kept(("module_a", "module_d")) is not None
    saved.follow_saved_file(file("b.qgs~"), file("b.qgs"), file("b.qgs~"))
    assert [kept(saved, name).get("module_a|module_d") for name in ("b.qgs", "b.qgs~")] == [400, 300]


def test_places_copied_while_the_dock_is_there_are_read_again(saved):
    saved._write()
    saved.project_changed()
    saved.project["key"] = saved.module._key("b.qgs~")
    assert saved.kept(("module_a", "module_d")) is None
    saved.module.copy_places([(file("a.qgz"), file("b.qgs~"))])
    saved.read_again()
    assert saved.kept(("module_a", "module_d")) is not None


def test_a_handle_that_is_off_offers_no_drag(room):
    made = room()
    opened(made, "module_a", "module_d")
    handle = made._splitter.handle(1)
    asked = QtGui.QHelpEvent(QtCore.QEvent.Type.ToolTip, QtCore.QPoint(5, 2), QtCore.QPoint(5, 2))
    assert not made.eventFilter(handle, asked)
    handle.setEnabled(False)
    assert made.eventFilter(handle, asked)
    fitted = []
    made.fit = lambda: fitted.append(True)
    twice = types.SimpleNamespace(type=lambda: QtCore.QEvent.Type.MouseButtonDblClick,
                                  button=lambda: QtCore.Qt.MouseButton.LeftButton)
    assert made.eventFilter(handle, twice) and fitted == []  # what a filter hears of a widget that is off
    handle.setEnabled(True)
    assert made.eventFilter(handle, twice) and fitted == [True]
