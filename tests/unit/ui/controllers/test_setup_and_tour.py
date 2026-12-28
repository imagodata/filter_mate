# -*- coding: utf-8 -*-
"""
The setup and the tour in the AGENT thread, with no model (ui/controllers/setup_wizard.py, welcome_tour.py): what
Apply moves besides the settings, what the link puts back, and what the tour tells.

Both controllers are loaded by path under a private package: ``core`` is the real one, the thread, the settings and
the panels of the sections are stand-ins.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_setup_and_tour_test"
DETACHABLE = ("agent", "filtering", "exporting", "configuration")


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeCard:
    def __init__(self, lines=()):
        self.answered, self.declined = FakeSignal(), FakeSignal()
        self.apply_requested, self.cancel_requested = FakeSignal(), FakeSignal()
        self.lines, self.done, self.accepted = list(lines), False, None

    def finish(self, accepted):
        if not self.done:
            self.done, self.accepted = True, accepted


class FakePanel:
    """The thread: what was said, in order."""

    def __init__(self):
        self.said, self.links, self.cards, self.questions = [], {}, [], []

    def add_note(self, text):
        self.said.append(("note", text))

    def add_text(self, text):
        self.said.append(("text", text))

    def end_answer(self):
        self.said.append(("end", ""))

    def add_link(self, label, on_click):
        self.said.append(("link", label))
        self.links[label] = on_click

    def add_settings_card(self, texts, lines, reason, offer=False):
        self.cards.append(FakeCard(lines))
        return self.cards[-1]

    def add_question_card(self, texts, questions, free_other=True):
        self.questions.append(list(questions))
        self.cards.append(FakeCard())
        return self.cards[-1]


# What "Separate panels" gives: AGENT in its own panel, the sections of the lower stack together.
TAKEN_OUT = (("agent",), ("filtering", "exporting", "configuration"))


class FakePanels:
    """The sections that can go to panels of QGIS (ui/layout/section_panels.SectionPanels): the panels with their
    sections, and what is kept for the next time: the panels of now, and each section that was apart and is turned
    off (not ``present``)."""

    def __init__(self, apart=(), present=DETACHABLE, groups=None):
        self.panels = [list(group) for group in groups] if groups is not None else [[key] for key in apart]
        self.present = list(present)
        self.kept = [tuple(group) for group in self.panels]

    def detached(self):
        return tuple(key for key in DETACHABLE + tuple(self.windowed) if any(key in group for group in self.panels))

    def groups(self):
        return tuple(tuple(group) for group in self.panels)

    def kept_apart(self):
        return tuple(self.kept)

    def keep_apart(self, groups):
        self.kept = [(group,) if isinstance(group, str) else tuple(group) for group in groups]

    def _remember(self):
        apart = set(self.detached())
        absent = [key for group in self.kept for key in group if key not in apart and key not in self.present]
        self.kept = [tuple(group) for group in self.panels] + [(key,) for key in absent]

    def can_detach(self, key):
        return key in self.present and key not in self.detached()

    def detach(self, key, remember=True):
        if not self.can_detach(key):
            return False
        self.panels.append([key])
        if remember:
            self._remember()
        return True

    def attach(self, key, remember=True):
        if key not in self.detached():
            return False
        self.panels = [group for group in ([name for name in group if name != key] for group in self.panels) if group]
        if remember:
            self._remember()
        return True

    def detach_all(self):
        """AGENT in its own panel, the lower sections together (open_smart)."""
        left = []
        for key in DETACHABLE:
            if not self.can_detach(key):
                continue
            lower = next((group for group in self.panels if key != "agent" and group != ["agent"]), None)
            if lower is not None:
                lower.append(key)
            else:
                self.panels.append([key])
            left.append(key)
        self._remember()
        return left

    def attach_all(self, remember=True, window=True):
        for key in self.detached():
            if window or not self.in_window(key):
                self.attach(key, remember)
        if remember:
            self.kept = []

    windowed = ()  # the panels of the panels window (a group of ``panels`` too, as SectionPanels.detached says)

    def in_window(self, key):
        return key in self.windowed

    def arrange(self, groups, remember=True):
        before = self.groups()
        self.panels = [group for group in ([key for key in group if key in self.present] for group in groups) if group]
        if remember:
            self._remember()
        return self.groups() != before

    def section_turned(self, key, on):
        """What the dock does when a setting turns a section off or on (dock_chrome.apply_section_options)."""
        if on and key not in self.present:
            self.present.append(key)
            if any(key in group for group in self.kept):
                self.detach(key, remember=False)
        elif not on and key in self.present:
            self.attach(key, remember=False)  # back in the dock, kept as apart for the day it returns
            self.present.remove(key)


def _module(monkeypatch, name, **attrs):
    module = types.ModuleType(f"{_PKG}{name}")
    module.__path__ = []
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


def _load(monkeypatch, name, rel):
    spec = importlib.util.spec_from_file_location(f"{_PKG}.{name}", _ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def world(monkeypatch):
    """The two controllers, with the settings of config.default.json in a store of the test."""
    qtcore = types.ModuleType("qgis.PyQt.QtCore")
    qtcore.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", qtcore)
    _module(monkeypatch, "")
    core = types.ModuleType(f"{_PKG}.core")
    core.__path__ = [str(_ROOT / "core")]  # pure Python: the real modules
    monkeypatch.setitem(sys.modules, core.__name__, core)
    for name in (".adapters", ".adapters.agent", ".ui", ".ui.controllers", ".ui.layout"):
        _module(monkeypatch, name)
    _module(monkeypatch, ".ui.layout.section_panels", DETACHABLE=DETACHABLE)
    _load(monkeypatch, "ui.layout.layout_preset", "ui/layout/layout_preset.py")  # where the sections are
    reference = importlib.import_module(f"{_PKG}.core.agent.settings_reference")
    state = types.SimpleNamespace(config={}, ready=False, applied=[], fail=False, on_apply=lambda values: None,
                                  account=dict(has_key=False, has_consent=False, model=""))

    def rows():
        return reference.read_settings(state.config)

    def apply_values(values):
        if state.fail:
            raise RuntimeError("the configuration was put back as it was")
        state.applied.append(dict(values))
        state.on_apply(values)
        for path, value in values.items():
            node = state.config
            *parents, leaf = path.split(".")
            for part in parents:
                node = node.setdefault(part, {})
            node[leaf] = value
        return list(values)

    _module(monkeypatch, ".adapters.agent.plugin_settings", settings_rows=rows, apply_values=apply_values,
            current_values=lambda paths: {row.path: row.value for row in rows() if row.path in set(paths)})
    _module(monkeypatch, ".adapters.agent.settings",
            load_settings=lambda: types.SimpleNamespace(ready=state.ready, **state.account))
    _load(monkeypatch, "ui.controllers.agent_error_texts", "ui/controllers/agent_error_texts.py")
    state.tour = _load(monkeypatch, "ui.controllers.welcome_tour", "ui/controllers/welcome_tour.py")
    _load(monkeypatch, "ui.controllers.exploring_tool_choice", "ui/controllers/exploring_tool_choice.py")
    state.setup = _load(monkeypatch, "ui.controllers.setup_wizard", "ui/controllers/setup_wizard.py")
    state.wizard = importlib.import_module(f"{_PKG}.core.agent.setup_wizard")
    return state


@pytest.fixture
def chat(world):
    """The AgentChatController, as much of it as the setup and the tour use."""
    panel = FakePanel()
    dock = types.SimpleNamespace(_fm_panels=FakePanels(), _fm_sections=types.SimpleNamespace(
        section_shown=lambda key: True, top_rail=object(), headers="rail"))
    chat = types.SimpleNamespace(panel=panel, _parent_widget=dock, _settings_cards=[], busy=False, status=[],
                                 shown=[], started=[], opened=[])
    chat.chat_busy = lambda: chat.busy
    chat._say = lambda text, error=False: chat.status.append(text)
    chat._lines_of = lambda rows, left_out=(): [f"{row['path']}: {row['before']} → {row['after']}" for row in rows]
    chat._show_agent = lambda: chat.shown.append("agent")
    chat._show_agent_soon = chat._show_agent  # the controller waits for Qt to lay the panels out
    chat.start_setup = lambda: chat.started.append("setup") or True
    chat.start_model_setup = lambda: True
    chat.open_settings = lambda tab="": chat.opened.append(tab) or True
    chat.show_tour = lambda: world.tour.WelcomeTour(chat).show()
    return chat


def _answer(world, chat, untick=(), pick=(), tick=(), more=True):
    """Answer the card that waits as it is ticked, but for ``untick`` and ``tick`` (labels) and ``pick`` ((header,
    label)); ``more``: « More settings » on the card of the layout, so that every question is asked."""
    setup = chat.wizard
    questions = chat.panel.questions[-1]
    chosen = []
    pick = [*pick, ("Next", "More settings")] if more else pick
    for question in questions:
        labels = [option.label for option in question.options
                  if (option.selected or option.label in tick) and option.label not in untick]
        for header, label in pick:
            if question.header == header:
                labels = [label]
        chosen.append((labels, ""))
    setup._card.answered.emit(chosen)


def _run(world, chat, untick=(), pick=(), tick=()):
    """The setup from its first card to the card of the changes; that card, None when nothing is to change."""
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    while chat.wizard.running:
        _answer(world, chat, untick, pick, tick)
    cards = [card for card in chat.panel.cards if card.lines]  # the cards of questions have no line
    return cards[-1] if cards else None


# --- the setup: the layout, by name (Classic, Hybrid, Separate panels: 23/12/2026) ------------------------------------

AB = "APP.DOCKWIDGET.ACTION_BAR_POSITION"
SIZING = "APP.DOCKWIDGET.PANEL_SIZING"
TO_PANELS = "Sections: in panels of QGIS (applied at once)"


def _layout_question(world, chat):
    """The setup started and answered as ticked up to the layout: its question."""
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    _answer(world, chat)  # the sections
    _answer(world, chat)  # the data
    return chat.panel.questions[-1]


def test_the_layout_is_asked_by_name_ticked_as_it_is(world, chat):
    layout = _layout_question(world, chat)
    assert [question.header for question in layout] == ["Layout", "Next"]
    assert [(option.label, option.selected) for option in layout[0].options] == [
        ("Classic", True), ("Hybrid", False), ("Separate panels", False)]  # nothing apart: no "Keep my layout"
    assert [option.drawing for option in layout[0].options] == ["classic", "hybrid", "panels"]  # as « + » draws its forms
    assert layout[0].options[0].description.startswith("The default: one panel")
    assert "in its margin" in layout[0].options[1].description


def test_three_cards_then_the_changes_unless_more_settings_is_ticked(world, chat):
    """Six cards in a row were too long for a first launch (audit of 23/12/2026, A5)."""
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    while chat.wizard.running:
        _answer(world, chat, pick=[("Layout", "Hybrid")], more=False)
    assert [[question.header for question in card] for card in chat.panel.questions] == [
        ["Sections"], ["Data", "Size"], ["Layout", "Next"]]
    assert [card.lines for card in chat.panel.cards if card.lines] == [[f"{AB}: bottom → sections"]]
    then = chat.panel.questions[-1][1]
    assert [(option.label, option.selected) for option in then.options] == [
        ("See the changes", True), ("More settings", False)]


def test_a_layout_of_its_own_is_kept_ticked_and_changes_nothing(world, chat):
    """The bar at the top, a value no layout has: « Keep my layout », ticked; answered so, nothing changes."""
    world.config = {"APP": {"DOCKWIDGET": {"ACTION_BAR_POSITION": "top"}}}
    layout = _layout_question(world, chat)[0]
    assert [(option.label, option.selected) for option in layout.options] == [
        ("Classic", False), ("Hybrid", False), ("Separate panels", False), ("Keep my layout", True)]
    assert layout.options[-1].drawing == ""  # a layout of the user's own is none of the three
    while chat.wizard.running:
        _answer(world, chat)
    assert [card for card in chat.panel.cards if card.lines] == [] and world.applied == []


def test_classic_puts_the_bar_back_under_the_sections(world, chat):
    world.config = {"APP": {"DOCKWIDGET": {"ACTION_BAR_POSITION": "top"}}}
    card = _run(world, chat, pick=[("Layout", "Classic")])
    assert card.lines == [f"{AB}: top → bottom"]
    card.apply_requested.emit()
    assert world.applied == [{AB: "bottom"}]


def test_answering_as_ticked_changes_nothing_and_moves_nothing(world, chat):
    assert _run(world, chat) is None
    assert ("note", "Nothing to change: FilterMate already works this way.") in chat.panel.said
    assert chat._parent_widget._fm_panels.detached() == () and world.applied == []
    assert ("link", "How FilterMate works") in chat.panel.said  # the setup ends on how it works, either way


def test_apply_moves_the_sections_and_the_link_puts_them_back(world, chat):
    panels = chat._parent_widget._fm_panels
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    assert card.lines == [f"{AB}: bottom → sections", TO_PANELS]  # each section with its own buttons
    assert panels.detached() == ()  # nothing moves until Apply

    card.apply_requested.emit()
    assert card.done and card.accepted is True
    assert panels.detached() == DETACHABLE and world.applied == [{AB: "sections"}]
    assert chat.shown == ["agent"]  # AGENT moved too: its thread comes forward
    assert any(kind == "note" and "to group them" in text for kind, text in chat.panel.said)

    assert chat.wizard.revert() is True
    assert panels.detached() == () and world.applied[-1] == {AB: "bottom"}
    assert chat.wizard.revert() is False  # put back once


def test_a_link_that_failed_is_not_marked_as_done(world, chat):
    """Put back failed ("Nothing changed"): the change stayed set, and the link said it was put back already."""
    card = _run(world, chat, pick=[("Layout", "Hybrid")])
    card.apply_requested.emit()
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "sections"}
    world.fail = True
    assert chat.wizard.revert() is False
    assert ("note", "Nothing changed: the settings could not be applied.") in chat.panel.said
    chat.panel.said.clear()
    world.fail = False
    assert chat.wizard.revert() is True  # the same link, tried again
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "bottom"}
    assert ("note", "These settings were already put back.") not in chat.panel.said
    assert chat.wizard.revert() is False  # put back once


def test_the_link_puts_back_the_sections_that_were_apart_only(world, chat):
    panels = chat._parent_widget._fm_panels = FakePanels(apart=("filtering",))
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    _answer(world, chat)
    _answer(world, chat)
    layout = chat.panel.questions[-1][0]
    assert [option.label for option in layout.options if option.selected] == ["Keep my layout"]
    while chat.wizard.running:
        _answer(world, chat, pick=[("Layout", "Classic")])
    card = [card for card in chat.panel.cards if card.lines][-1]
    assert card.lines == ["Sections: all back in the FilterMate panel (applied at once)"]
    card.apply_requested.emit()
    assert panels.detached() == ()
    assert chat.wizard.revert() is True
    assert panels.detached() == ("filtering",)


def test_the_link_puts_the_panels_back_with_the_sections_they_shared(world, chat):
    """A panel holds several sections: the link gives each one its panel again, not a panel of its own."""
    together = (("agent",), ("exporting", "filtering"))
    panels = chat._parent_widget._fm_panels = FakePanels(groups=together)
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    while chat.wizard.running:
        _answer(world, chat, pick=[("Layout", "Classic")])
    card = [card for card in chat.panel.cards if card.lines][-1]
    card.apply_requested.emit()
    assert panels.groups() == () and panels.kept_apart() == ()
    assert chat.wizard.revert() is True
    assert panels.groups() == together and panels.kept_apart() == together


def test_every_section_taken_out_shares_two_panels(world, chat):
    panels = chat._parent_widget._fm_panels
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    card.apply_requested.emit()
    assert panels.groups() == TAKEN_OUT  # AGENT in its own panel, the lower sections together


def test_settings_and_sections_go_on_one_card_and_come_back_together(world, chat):
    panels = chat._parent_widget._fm_panels
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    assert len(card.lines) == 2 and card.lines[0].startswith(world.wizard.ACTION_BAR)
    card.apply_requested.emit()
    assert world.applied == [{world.wizard.ACTION_BAR: "sections"}] and panels.detached() == DETACHABLE
    assert chat.wizard.revert() is True
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "bottom"} and panels.detached() == ()


def test_a_setting_changed_since_does_not_keep_the_sections_from_moving(world, chat):
    """The row is left as it is (and said); the sections still go where Apply was asked to put them."""
    panels = chat._parent_widget._fm_panels
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    world.config.setdefault("APP", {}).setdefault("DOCKWIDGET", {})["ACTION_BAR_POSITION"] = "left"  # meanwhile
    card.apply_requested.emit()
    assert card.accepted is True and panels.detached() == DETACHABLE and world.applied == []
    assert ("note", "Some of these settings changed since: they are left as they are.") in chat.panel.said


def test_nothing_applied_and_nothing_moved_closes_the_card_as_not_applied(world, chat):
    card = _run(world, chat, pick=[("Layout", "Hybrid")])
    world.config.setdefault("APP", {}).setdefault("DOCKWIDGET", {})["ACTION_BAR_POSITION"] = "left"
    card.apply_requested.emit()
    assert card.accepted is False and chat.wizard.revert() is False
    assert ("link", "Put my settings back as they were") not in chat.panel.said


def test_apply_waits_for_the_end_of_a_request(world, chat):
    panels = chat._parent_widget._fm_panels
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    chat.busy = True
    card.apply_requested.emit()
    assert not card.done and panels.detached() == () and "Wait" in chat.status[-1]


def test_each_link_puts_back_its_own_apply(world, chat):
    """2026-11-16, review: the link of a first setup put back what a second one had set, and the second did nothing."""
    first = _run(world, chat, pick=[("Layout", "Hybrid")])
    first.apply_requested.emit()
    first_link = chat.panel.links["Put my settings back as they were"]
    second = _run(world, chat, pick=[("Layout", "Classic")])
    second.apply_requested.emit()
    second_link = chat.panel.links["Put my settings back as they were"]
    assert world.applied == [{world.wizard.ACTION_BAR: "sections"}, {world.wizard.ACTION_BAR: "bottom"}]

    first_link()  # sections -> bottom was asked back, but the setting is "bottom" already: left as it is, and said
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "bottom"}
    assert ("note", "Some of these settings changed since: they are left as they are.") in chat.panel.said
    second_link()
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "sections"}  # what the second Apply had found
    second_link()
    assert chat.panel.said[-1] == ("note", "These settings were already put back.")
    assert len(world.applied) == 3


def test_the_link_comes_back_in_the_thread_of_another_project(world, chat):
    card = _run(world, chat, pick=[("Layout", "Hybrid")])
    card.apply_requested.emit()
    chat.panel.said.clear()
    chat.panel.links.clear()
    chat.wizard.forget()  # another project: the thread was emptied
    chat.wizard.offer_back_again()
    assert chat.panel.said == [("link", "Put my settings back as they were")]
    chat.panel.links["Put my settings back as they were"]()
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "bottom"}
    chat.panel.said.clear()
    chat.wizard.offer_back_again()
    assert chat.panel.said == []  # put back: nothing left to offer


def _follow_filtering(world, chat):
    """The panels follow FILTERING turned on or off by a setting, as the dock does."""
    panels = chat._parent_widget._fm_panels
    world.on_apply = lambda values: (panels.section_turned("filtering", values[world.wizard.FILTERING_ON])
                                     if world.wizard.FILTERING_ON in values else None)
    return panels


def test_the_link_puts_back_a_section_that_apply_turned_off_and_merged(world, chat):
    """2026-11-16, review: FILTERING alone in its panel, turned off and merged by one Apply. Where the sections
    were was read after the setting had brought FILTERING back: the link then left it in the dock."""
    chat._parent_widget._fm_panels = FakePanels(apart=("filtering",))
    panels = _follow_filtering(world, chat)
    card = _run(world, chat, untick=("FILTERING",), pick=[("Layout", "Classic")])
    card.apply_requested.emit()
    assert card.accepted is True and panels.detached() == () and panels.kept_apart() == ()

    assert chat.wizard.revert() is True
    assert world.config["APP"]["OPTIONS"]["FILTERING"]["enabled"] is True
    assert panels.detached() == ("filtering",) and panels.kept_apart() == (("filtering",),)


def test_the_link_does_not_leave_a_section_kept_as_apart(world, chat):
    """2026-11-16, review: FILTERING off and nothing apart; the setup turns it on with every section out of
    FilterMate; the link turns it off again. It stayed kept as apart: alone in a panel the day it was turned on."""
    world.config = {"APP": {"OPTIONS": {"FILTERING": {"enabled": False}}}}
    chat._parent_widget._fm_panels = FakePanels(present=[key for key in DETACHABLE if key != "filtering"])
    panels = _follow_filtering(world, chat)
    card = _run(world, chat, tick=("FILTERING",), pick=[("Layout", "Separate panels")])
    card.apply_requested.emit()
    assert panels.detached() == DETACHABLE and panels.kept_apart() == TAKEN_OUT

    assert chat.wizard.revert() is True
    assert panels.detached() == () and panels.kept_apart() == ()
    panels.section_turned("filtering", True)  # turned on another day: in the dock, as before the setup
    assert panels.detached() == ()


def test_settings_that_cannot_be_applied_move_nothing(world, chat):
    """The card read "Applied." under "Nothing changed: the settings could not be applied."."""
    panels = chat._parent_widget._fm_panels
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    world.fail = True
    card.apply_requested.emit()
    assert card.accepted is False and panels.detached() == ()
    assert ("note", "Nothing changed: the settings could not be applied.") in chat.panel.said
    assert ("link", "Put my settings back as they were") not in chat.panel.said


def test_one_link_comes_back_after_several_setups(world, chat):
    for name in ("Hybrid", "Classic"):
        _run(world, chat, pick=[("Layout", name)]).apply_requested.emit()
    chat.panel.said.clear()
    chat.wizard.forget()
    chat.wizard.offer_back_again()
    assert chat.panel.said == [("link", "Put my settings back as they were")]  # the last setup's
    chat.panel.links["Put my settings back as they were"]()
    assert world.applied[-1] == {world.wizard.ACTION_BAR: "sections"}


def test_a_panel_without_sections_to_move_offers_the_layouts_in_the_dock(world, chat):
    chat._parent_widget._fm_panels = None
    layout = _layout_question(world, chat)
    assert [question.header for question in layout] == ["Layout", "Next"]
    assert [option.label for option in layout[0].options] == ["Classic", "Hybrid"]


# --- the tour ----------------------------------------------------------------------------------------------------------


def _opened(chat, modules=("m1",)):
    """What the buttons of the tour open, in the order asked."""
    dock, opened = chat._parent_widget, []
    dock._fm_sections.open_section = lambda key, by_user=False: opened.append((key, by_user)) or True
    dock._fm_modules = types.SimpleNamespace(modules=lambda: list(modules), add_panels=lambda: opened.append("duos"),
                                             ready=types.SimpleNamespace(showing=lambda: "duos" in opened))
    dock._fm_panels.show_all_in_window = lambda: opened.append("window")
    dock._fm_panels.window_holds_all = lambda: False
    return opened


def test_the_tour_is_five_sentences_each_with_the_button_that_opens_what_it_says(world, chat):
    opened = _opened(chat)
    world.ready = True
    assert world.tour.WelcomeTour(chat).show() is True
    said = [entry for entry in chat.panel.said if entry[0] != "end"]
    assert [kind for kind, _text in said] == ["text"] + ["text", "link"] * 5
    assert [text[:6] for kind, text in said[1:] if kind == "text"] == [f"**{n}.**" for n in range(1, 6)]
    assert sum(len(text) for _kind, text in said) < 1100  # nine views of the thread before (audit of 23/12/2026, A6)
    links = [text for kind, text in said if kind == "link"]
    assert links == ["Open EXPLORING + FILTERING", "See the ready duos", "Open all panels in the panels window",
                     "Open EXPORTING", "Set up FilterMate"]
    for label in links + ["See the ready duos"]:  # clicked again, the page of the duos stays
        chat.panel.links[label]()
    assert opened == [("exploring", True), ("filtering", True), "duos", "window", ("exporting", True)]
    assert chat.started == ["setup"]


def test_a_button_that_cannot_open_breaks_nothing(world, chat):
    """The dock of the fixture has neither pages nor a panels window: it is logged, the thread stays as it is."""
    _opened(chat)
    world.tour.WelcomeTour(chat).show()
    del chat._parent_widget._fm_sections.open_section
    del chat._parent_widget._fm_panels.show_all_in_window
    chat._parent_widget._fm_modules.ready = None
    for label in ("Open EXPORTING", "See the ready duos", "Open all panels in the panels window"):
        assert chat.panel.links[label]() is False


def test_what_went_since_the_tour_was_told_is_said_or_made_again(world, chat):
    """EXPORTING turned off after, every panel deleted: the buttons did nothing and said nothing (24/12/2026)."""
    opened = _opened(chat)
    world.tour.WelcomeTour(chat).show()
    sections = chat._parent_widget._fm_sections
    sections.open_section = lambda key, by_user=False: False
    sections.section_shown = lambda key: key != "exporting"
    said = len(chat.panel.said)
    assert chat.panel.links["Open EXPORTING"]() is False
    assert [text for kind, text in chat.panel.said[said:] if kind == "text"] == [
        "Turned off in your settings: EXPORTING. Set up FilterMate brings a section back."]
    assert chat.panel.links["Open EXPLORING + FILTERING"]() is False and len(chat.panel.said) == said + 2  # not turned off
    chat._parent_widget._fm_panels.window_holds_all = lambda: None  # no panel can be there
    assert chat.panel.links["Open all panels in the panels window"]() is True
    assert opened == ["duos"]  # the page that makes some


def test_without_a_panel_the_window_is_told_and_not_opened(world, chat):
    _opened(chat, modules=())
    world.tour.WelcomeTour(chat).show()
    assert any(text.startswith("**3.** The panels window") for kind, text in chat.panel.said if kind == "text")
    assert "Open all panels in the panels window" not in chat.panel.links and "See the ready duos" in chat.panel.links
    chat.panel.links["Connect to FilterMate Cloud"]()
    assert chat.opened == ["connect"]


def test_the_panels_window_is_no_arrangement_of_the_setup(world, chat):
    """Its panels are not "apart" for the layout question."""
    panels = chat._parent_widget._fm_panels = FakePanels(groups=[["module_m1"]])
    panels.windowed = ("module_m1",)
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    _answer(world, chat)  # the sections
    _answer(world, chat)  # the data
    layout = chat.panel.questions[-1]
    assert [option.label for option in layout[0].options if option.selected] == ["Classic"]
    assert len(layout[0].options) == 3  # nothing apart but the window: "Keep my layout" is not a choice


def test_the_tour_names_a_section_turned_off(world, chat):
    chat._parent_widget._fm_sections.section_shown = lambda key: key != "filtering"
    world.tour.WelcomeTour(chat).show()
    texts = [text for kind, text in chat.panel.said if kind == "text"]
    assert not any(text.startswith("FILTERING ") for text in texts)
    assert any(text.startswith("Turned off in your settings: FILTERING.") for text in texts)


def test_the_headers_stacked_go_with_any_layout_chosen(world, chat):
    """The headers one above the other are no layout: Hybrid puts the row of tabs back."""
    world.config = {"APP": {"DOCKWIDGET": {"SECTION_HEADERS": "stacked"}}}
    card = _run(world, chat, pick=[("Layout", "Hybrid")])
    assert card.lines == [f"{AB}: bottom → sections", f"{world.wizard.SECTION_HEADERS}: stacked → rail"]
    card.apply_requested.emit()
    assert chat.wizard.revert() is True
    assert world.applied[-1] == {AB: "bottom", world.wizard.SECTION_HEADERS: "stacked"}


# --- the setup: the tools of the EXPLORING rail ------------------------------------------------------------------------


def _tools_card(chat):
    return next(questions for questions in chat.panel.questions if questions[0].header == "Vector tools")


def test_the_tools_are_asked_one_card_a_kind_with_the_buttons_shown_ticked(world, chat):
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    for _step in range(4):  # the sections, the data, the layout, the look: the tools come next
        _answer(world, chat)
    questions = chat.panel.questions[-1]
    assert [question.header for question in questions] == ["Vector tools", "Raster tools", "Cloud tools", "Project"]
    assert all(question.multi_select for question in questions)
    vector = questions[0]
    assert [option.label for option in vector.options] == [
        "Zoom to the selected features", "Keep the map selection and the widgets in sync",
        "Identify the selected features", "Follow the features on the map",
        "Link the single and multiple selections"]  # Reset is in More tools: a project pins it, not the setup
    assert [{option.label for option in question.options if not option.selected} for question in questions[:3]] == [
        set(), {"Similar objects"}, {"Zone"}]
    assert "right-click" in vector.question.lower()


def test_a_kind_of_data_turned_off_is_not_asked(world, chat):
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    _answer(world, chat)
    _answer(world, chat, untick=("Rasters (images, DEMs)", "Point clouds (LiDAR)"))
    for _step in range(2):  # the layout, the look
        _answer(world, chat)
    assert [question.header for question in chat.panel.questions[-1]] == ["Vector tools", "Project"]


def test_answering_the_tools_as_ticked_changes_nothing(world, chat):
    world.config.setdefault("APP", {}).setdefault("DOCKWIDGET", {})["EXPLORING_TOOLS"] = {
        "vector_hidden": {"value": "reset,  Zoom"}, "raster_hidden": {"value": "nothing"}}
    # a setting hand-written in another order, with a name no button has: the same buttons, nothing to write
    card = _run(world, chat)
    assert card is None and world.applied == []


def test_unticking_a_tool_is_a_change_and_the_link_puts_it_back(world, chat):
    card = _run(world, chat, untick=("Identify the selected features", "Value pipette"))
    vector = world.wizard.TOOL_SETTINGS["vector"]
    cloud = world.wizard.TOOL_SETTINGS["point_cloud"]
    assert card.lines == [f"{vector}: reset → identify, reset", f"{cloud}: zone, reset → value_pipette, zone, reset"]
    card.apply_requested.emit()
    assert world.applied == [{vector: "identify, reset", cloud: "value_pipette, zone, reset"}]
    assert chat.wizard.revert() is True
    assert world.applied[-1] == {vector: "reset", cloud: "zone, reset"}


def test_the_tour_waits_for_the_end_of_a_request(world, chat):
    chat.busy = True
    assert world.tour.WelcomeTour(chat).show() is False
    assert chat.panel.said == [] and "Wait" in chat.status[-1]


def test_a_model_connected_is_not_offered_by_the_tour(world, chat):
    world.ready = True
    world.tour.WelcomeTour(chat).show()
    assert ("link", "Connect to FilterMate Cloud") not in chat.panel.said


@pytest.mark.parametrize("consent, words", ((False, "Agree to send your data to FilterMate Cloud to use the agent."),
                                            (True, "Choose a model in the agent settings to use the agent.")))
def test_the_tour_and_the_setup_do_not_ask_to_connect_who_is_connected(world, chat, consent, words):
    """Both read « Connect to FilterMate Cloud » with the account there and only the consent, or the model, missing."""
    world.account = dict(has_key=True, has_consent=consent, model="")
    world.tour.WelcomeTour(chat).show()
    chat.panel.links.pop(words)()
    assert _run(world, chat) is None
    chat.panel.links[words]()
    assert "Connect to FilterMate Cloud" not in chat.panel.links and chat.opened == ["connect", "connect"]


# --- the setup: what is new since 5.1.1 (heights of the panels, the answers kept for a project, the zoom) ------------


def test_the_project_question_says_what_it_remembers_and_is_ticked_as_it_is(world, chat):
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    for _step in range(4):
        _answer(world, chat)
    project = chat.panel.questions[-1][-1]
    assert project.header == "Project" and project.multi_select
    assert [(option.label, option.selected) for option in project.options] == [
        ('Remember "Do not ask again for this project"', True)]
    assert "each opening" in project.options[0].description


def test_unticking_the_remembered_answers_is_a_change_and_the_link_puts_it_back(world, chat):
    card = _run(world, chat, untick=('Remember "Do not ask again for this project"',))
    assert len(card.lines) == 1 and world.wizard.REMEMBER_ANSWERS in card.lines[0]
    card.apply_requested.emit()
    assert world.applied == [{world.wizard.REMEMBER_ANSWERS: False}]
    assert chat.wizard.revert() is True
    assert world.applied[-1] == {world.wizard.REMEMBER_ANSWERS: True}


def test_separate_panels_sizes_the_panels_again_and_the_link_puts_it_back(world, chat):
    """Hybrid with the heights left as set (no part of a layout in the dock): Separate panels has FilterMate size
    its panels."""
    world.config = {"APP": {"DOCKWIDGET": {"ACTION_BAR_POSITION": "sections", "PANEL_SIZING": "manual"}}}
    assert [option.label for option in _layout_question(world, chat)[0].options if option.selected] == ["Hybrid"]
    card = _run(world, chat, pick=[("Layout", "Separate panels")])
    assert card.lines == [f"{SIZING}: manual → auto", TO_PANELS]
    card.apply_requested.emit()
    assert world.applied == [{SIZING: "auto"}] and chat._parent_widget._fm_panels.detached() == DETACHABLE
    assert chat.wizard.revert() is True
    assert world.applied[-1] == {SIZING: "manual"} and chat._parent_widget._fm_panels.detached() == ()


def test_the_zoom_after_a_filter_names_the_layer_it_goes_to(world, chat):
    chat.wizard = world.setup.SetupWizard(chat)
    chat.wizard.start()
    while chat.wizard.running and not any(question.header == "Filtering" for question in chat.panel.questions[-1]):
        _answer(world, chat)
    after = next(question for question in chat.panel.questions[-1] if question.header == "Filtering")
    zoom = next(option for option in after.options if option.label == "Zoom to what is kept")
    assert "source layer" in zoom.description and zoom.selected


def test_what_is_new_is_a_list_with_the_sections_in_bold(world):
    text = world.tour.whats_new()
    assert text.count("<li ") == 7 and text.count("<b>CONFIGURATION</b>") == 1 and "FilterMate Cloud account" in text
    # Who used a key or Ollama reads that it is over, not only that an account works (audit of 27/12/2026)
    assert "An API key of your own and Ollama no longer work with <b>AGENT</b>: the account takes their place." in text
    assert "<b>EXPORTING</b>" in text and "{" not in text


def test_what_is_new_says_nothing_of_agent_when_it_is_turned_off(world):
    text = world.tour.whats_new(agent=False)
    assert text.count("<li ") == 5 and "AGENT" not in text and "Cloud" not in text and "Set up" not in text
    assert "Ollama" not in text
    assert "<b>CONFIGURATION</b> starts with the language" in text  # its first page is there without AGENT


def test_what_is_new_does_not_tell_of_what_this_dock_does_not_show(world):
    rails = world.tour.whats_new(tabs=False)
    assert rails.count("<li ") == 5 and "row" not in rails and "ready duo" not in rails  # nor the « + » of that row
    assert "EXPORTING" not in world.tour.whats_new(exporting=False)


def test_a_translation_of_what_is_new_cannot_write_tags(world, monkeypatch):
    monkeypatch.setattr(world.tour, "_tr", lambda text: "a <i>b</i> & c")
    text = world.tour.whats_new()
    assert "<i>" not in text and "a &lt;i&gt;b&lt;/i&gt; &amp; c" in text
