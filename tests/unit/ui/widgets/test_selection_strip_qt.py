"""The band of the duo EXPLORING + FILTERING with real Qt controls (ui/widgets/selection_strip.py): the three looks of
the band of the panels and their link (chosen by the user on 18/12/2026). Which look, which link: ui/layout/native_duo.py
(tests/unit/ui/widgets/test_check_field_qt.py); in QGIS: tests/qgis_headless/check_native_duo.py."""
import importlib

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, QtGui, QtWidgets

real_qt = support.real_qt  # the real Qt classes while a test runs
pytestmark = pytest.mark.unit


def settled():
    for _turn in range(6):
        _APP.processEvents()


def module_of(strip):
    """The module the strip was made from (the fixture may have loaded it again)."""
    return importlib.import_module(type(strip).__module__)


@pytest.fixture
def strip(monkeypatch):
    drawn = []

    def icon(key, dark, color=None):  # QtSvg is not among the bindings of these tests
        drawn.append(key)
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtGui.QColor(color or "#000000"))  # the arrow of the form is drawn without a colour
        return QtGui.QIcon(pixmap)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.styles.mockup_design"), "render_icon", icon)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.widgets.criteria_band"), "selection_color",
                        lambda: QtGui.QColor("#ff00ff"))
    module = importlib.import_module(PKG + ".ui.widgets.selection_strip")
    if not isinstance(module.SelectionStrip, type) or not issubclass(module.SelectionStrip, QtWidgets.QFrame):
        module = importlib.reload(module)  # loaded by another test without the real Qt
    made = module.SelectionStrip()
    made.drawn = drawn
    made.resize(320, 40)
    made.show()
    made.set_joined(True)
    settled()
    yield made
    made.close()
    made.deleteLater()


def test_the_band_of_the_duo_takes_the_three_looks_of_the_band_of_the_panels(strip):
    strip.set_content("vector", "Centre", "27 matching")
    assert strip.state() == "" and strip._line.layout().contentsMargins().left() == 12
    strip.set_state("rest")
    assert strip.state() == "rest" and strip._sign.isHidden() and strip.styleSheet() == ""
    assert strip._line.layout().contentsMargins().left() == 9, "its edge of 4 px: the text where it was"
    strip.set_state("chosen")
    assert strip.state() == "chosen" and not strip._sign.isHidden() and not strip._sign.pixmap().isNull()
    assert "QFrame#frame_selection_strip" in strip.styleSheet() and "#ff00ff" in strip.styleSheet(), \
        "the selection colour of the project"
    strip.set_state("kept")
    assert strip.state() == "kept" and strip.styleSheet() == "" and not strip._sign.isHidden()
    signs = lambda: [key for key in strip.drawn if key != "fold"]  # noqa: E731 - the arrow of the form is drawn too
    assert signs() == ["select", "filter"], "the colour is never alone: the sign of the selection, the funnel"
    strip.set_state("kept")
    assert signs() == ["select", "filter"], "said again at each look of the dock: drawn once"
    strip.set_state("")
    assert strip.state() == "" and strip._sign.isHidden() and strip._line.layout().contentsMargins().left() == 12


def test_its_link_says_what_it_does_and_tells_which(strip):
    asked = []
    strip.linked.connect(asked.append)
    strip.set_link("clear")
    assert strip.link().isVisible() and strip.link().text() == "Clear" and "EXPLORING" in strip.link().toolTip()
    strip.link().click()
    strip.set_link("unfilter")
    assert strip.link().text() == "Unfilter" and "filter" in strip.link().accessibleName()
    strip.link().click()
    assert asked == ["clear", "unfilter"]
    assert "layers to filter" in strip.link().toolTip()
    strip.set_link("unfilter", "shops")  # alone: it frees the source layer only, and says which
    assert strip.link().text() == "Unfilter" and strip.link().toolTip() == "Remove the filter of shops"
    assert strip.link().accessibleName() == strip.link().toolTip()
    strip.set_link("unfilter")
    assert "layers to filter" in strip.link().toolTip()
    strip.set_link("")
    assert strip.link().isHidden()


def test_alone_at_the_foot_of_exploring_it_has_its_look_of_before(strip):
    strip.set_state("kept")
    strip.set_link("unfilter")
    strip.set_joined(False)
    assert strip.state() == "" and strip.link().isHidden() and strip._sign.isHidden()


def test_the_choice_named_leaves_its_room_to_the_sign_and_the_link(strip):
    strip.resize(420, 40)
    strip.set_content("vector", "Centre, Nord, Port, Gare, Plage, Marché, Église, Moulin", "162 matching")
    settled()
    alone = strip._caption.fontMetrics().horizontalAdvance(strip._caption.text())
    strip.set_state("chosen")
    strip.set_link("clear")
    settled()
    assert strip._caption.fontMetrics().horizontalAdvance(strip._caption.text()) < alone
    assert strip.caption() == "Centre, Nord, Port, Gare, Plage, Marché, Église, Moulin", "whole in its tooltip"


def test_the_features_chosen_are_labels_with_a_cross(strip):
    """« Mêmes règles » (chosen by the user on 18/12/2026): the features chosen one by one as the criteria of the band
    of the panels; those without room counted, named in the tooltip."""
    dropped = []
    strip.dropped.connect(dropped.append)
    strip.resize(420, 40)
    strip.set_content("vector", "Centre, Port", "27 matching")
    strip.set_chips(["Centre", "Port"])
    settled()
    assert [chip.text() for chip in strip.chips()] == ["Centre  ×", "Port  ×"] and strip._caption.isHidden()
    assert strip.chips()[1].toolTip() == "Take back: Port"
    strip.chips()[1].click()
    assert dropped == [1]
    names = ["Centre", "Port", "Gare", "Sainte-Anne", "Plateau", "Université"]
    strip.set_chips(names)
    settled()
    shown = [str(chip.property("fm_text")) for chip in strip.chips()]
    assert shown and shown == names[:len(shown)] and len(shown) < len(names)
    assert strip._more.text() == f"+{len(names) - len(shown)}" and "Université" in strip._more.toolTip()
    strip.set_chips([])
    assert not strip._chips and not strip._caption.isHidden() and strip._chips_box.isHidden()


def test_the_room_kept_for_the_others_is_their_count_not_more(strip):
    """A short name stays whole when the line holds it and « +1 »: the room kept is the count said, not « +99 »."""
    strip.set_content("vector", "Centre, Port", "27 matching")
    strip.set_chips(["Centre", "Port"])
    chip = strip._chips[0]
    chip.ensurePolished()
    metrics = chip.fontMetrics()
    whole = metrics.horizontalAdvance("Centre") + 2 + metrics.horizontalAdvance("  ×") + 20
    strip._more.ensurePolished()
    gap = strip._chips_box.layout().spacing()
    strip._fit_chips(whole + strip._more.fontMetrics().horizontalAdvance("+1") + gap)
    assert chip.text() == "Centre  ×" and strip._more.text() == "+1"


def test_without_room_for_a_label_the_names_are_said_in_words_and_what_is_kept_stays_whole(strip):
    strip.set_link("clear")
    strip.set_content("vector", "Centre, Port", "43 matching")
    strip.set_chips(["Centre", "Port"])
    strip.resize(200, 40)
    settled()
    assert strip.chips() == [] and not strip._caption.isHidden() and strip._chips_box.isHidden()
    strip.resize(420, 40)
    settled()
    assert strip.chips() and strip.chips()[0].text() == "Centre  ×" and strip._caption.isHidden()


def test_what_is_kept_is_never_cut_in_the_middle_of_a_word(strip):
    """« → 28 concernées » was read « → 28 co…rnées » at 327 px (audit of 23/12/2026, B2): the figure stays, the
    word that has no room goes whole, and the tooltip says both."""
    value = strip._value
    metrics = value.fontMetrics()
    whole = "28 concernées"
    assert value.shortened(whole, metrics.horizontalAdvance(whole)) == whole
    assert value.shortened(whole, metrics.horizontalAdvance(whole) - 2) == "28 …"
    assert value.shortened("89.0 k points", metrics.horizontalAdvance("89.0 k points") - 2) == "89.0 k …"
    # A figure is never parted from its unit, a range from its end: nothing rather than « 89.0 … », read 89
    assert value.shortened("89.0 k points", metrics.horizontalAdvance("89.0 k …") - 2) == "…"
    assert value.shortened("200 – 260 · 38.9 %", metrics.horizontalAdvance("200 – 260 · 38.9 %") - 2) == "200 – 260 …"
    alone = value.shortened("Agglomération", metrics.horizontalAdvance("Agglomération") - 6)
    assert alone.endswith("…") and alone.startswith("Agglo")  # one word alone: its end gives way, not its middle
    strip.set_link("clear")
    strip.set_state("chosen")
    strip.set_content("vector", "Centre", whole)
    strip.set_chips(["Centre"])
    seen = set()
    for width in range(420, 286, -6):  # the widths a narrow dock goes through: whole, or its figure and « … »
        strip.resize(width, 40)
        settled()
        assert value.text() in (whole, "28 …"), (width, value.text())
        assert value.toolTip() == whole
        seen.add(value.text())
        if value.text() != whole:  # the name of the choice keeps its letters while the word of the count goes
            assert strip.chips() or strip._caption.text()[:1] == "C", (width, strip._caption.text())
    assert seen == {whole, "28 …"}


def test_a_label_gives_back_its_key_and_a_double_click_is_one_cross(strip, monkeypatch):
    dropped = []
    strip.dropped.connect(dropped.append)
    strip.resize(420, 40)
    strip.set_content("vector", "Centre, Port", "27 matching")
    strip.set_chips(["Centre", "Port"], [11, 12])
    settled()
    assert [strip.chip_key(0), strip.chip_key(1), strip.chip_key(5)] == [11, 12, None]
    clock = [100.0]
    monkeypatch.setattr(module_of(strip).time, "monotonic", lambda: clock[0])
    strip.chips()[0].click()
    strip.chips()[0].click()  # the second click of a double click: the next label may be under the pointer
    clock[0] += 5
    strip.chips()[1].click()
    assert dropped == [0, 1]
    strip.set_chips(["Centre", "Port"], [11])  # keys that do not match the names: none
    assert strip.chip_key(0) is None


def test_a_long_choice_makes_the_labels_the_band_can_show_and_counts_the_others(strip):
    strip.resize(420, 40)
    strip.set_content("vector", "", "27 matching")
    names = [f"Rue {index}" for index in range(300)]
    strip.set_chips(names)
    settled()
    assert len(strip._chips) == module_of(strip).CHIPS_MADE
    shown = strip.chips()
    assert strip._more.text() == f"+{300 - len(shown)}"
    lines = strip._more.toolTip().split("\n")
    assert len(lines) == module_of(strip).TIP_LINES + 1 and lines[-1] == "…"


def test_the_keyboard_goes_through_the_labels_then_the_link(strip):
    strip.set_content("vector", "Centre, Port", "27 matching")
    strip.set_link("clear")
    strip.set_chips(["Centre", "Port"])
    first, second = strip._chips
    assert first.nextInFocusChain() is second and second.nextInFocusChain() is strip.link()


def test_alone_at_the_foot_of_exploring_labels_with_the_looks_only(strip):
    """With the looks of the band (« Mêmes règles »), alone too; with its look of before (a raster, a cloud, the dock
    without its panels), none."""
    strip.set_chips(["Centre"])
    strip.set_joined(False)
    assert not strip._chips and not strip._caption.isHidden()
    strip.set_chips(["Centre"])  # asked with the look of before: none
    assert not strip._chips and not strip._caption.isHidden()
    strip.resize(320, 40)
    strip.set_state("chosen")
    strip.set_link("clear")
    strip.set_content("vector", "Centre", "")
    strip.set_chips(["Centre"])
    settled()
    assert [chip.text() for chip in strip.chips()] == ["Centre  ×"] and strip._caption.isHidden()
    assert strip._fold.isHidden() and not strip.link().isHidden()
