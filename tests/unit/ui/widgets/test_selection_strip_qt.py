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


def test_alone_at_the_foot_of_exploring_no_label(strip):
    strip.set_chips(["Centre"])
    strip.set_joined(False)
    assert not strip._chips and not strip._caption.isHidden()
