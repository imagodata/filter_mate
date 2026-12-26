# -*- coding: utf-8 -*-
"""The card of a feature tells a web address in a few words to click, the address under the mouse (2026-12-18)."""
import pytest

from . import test_chooser_controls_qt as cards

real_qt = cards.real_qt
pytestmark = pytest.mark.unit
QtCore, QtWidgets = cards.QtCore, cards.QtWidgets
english = cards.english

MAPS = "https://www.google.com/maps/search/?api=1&query=43.1366,5.9806&a=<b>"


def _shown(control):
    return [label for label in control.findChildren(QtWidgets.QLabel, "label_record_value") if not label.isHidden()]


def test_a_web_address_is_a_short_link_to_click():
    control = cards.build("record", key="id", fields=["kind", "maps", "site"])
    control.set_record(cards.Record(7, "Café", None, [("kind", "Bar"), ("maps", MAPS), ("site", " www.cafe.fr ")],
                                    0, 1, None, None, [], None, None),
                       cards.words(maps=("Google Maps link", False)), {})
    kind, maps, site = _shown(control)
    assert kind.text() == "Bar" and kind.textFormat() == QtCore.Qt.TextFormat.PlainText
    said = QtCore.QCoreApplication.translate("AgentWidgets", "Open the link")
    assert maps.textFormat() == QtCore.Qt.TextFormat.RichText and maps.openExternalLinks()
    assert ">" + said + "</a>" in maps.text() and "google.com" not in maps.text().split(">", 1)[1]
    assert maps.toolTip() == MAPS
    # The address is escaped in the link: the « & » and the « <b> » of the address are no markup
    assert 'href="https://www.google.com/maps/search/?api=1&amp;query=43.1366,5.9806&amp;a=&lt;b&gt;"' in maps.text()
    assert maps.textInteractionFlags() & QtCore.Qt.TextInteractionFlag.LinksAccessibleByMouse
    # Without http(s)://, an address stays the text QGIS shows: nothing guesses what it opens
    assert site.text().strip() == "www.cafe.fr" and site.textFormat() == QtCore.Qt.TextFormat.PlainText


def test_a_text_that_only_holds_an_address_among_words_stays_a_text():
    control = cards.build("record", key="id", fields=["note"])
    control.set_record(cards.Record(7, "Café", None, [("note", "see https://cafe.fr for more")], 0, 1, None, None, [],
                                    None, None), {}, {})
    (note,) = _shown(control)
    assert note.text() == "see https://cafe.fr for more" and note.textFormat() == QtCore.Qt.TextFormat.PlainText


def test_the_links_of_a_card_are_reached_after_its_arrows():
    """They are made at each feature shown: the last Tab stops of the window until then."""
    window = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(window)
    control, after = cards.build("record", key="id", fields=["site", "map"]), QtWidgets.QLineEdit(window)
    column.addWidget(control)
    column.addWidget(after)
    cards._module("ui.widgets.tab_chain").chain(window, [control, after])  # as its panel does
    for key in (7, 8):
        control.set_record(cards.Record(key, "Café", None, [("site", "https://cafe.fr"), ("map", MAPS)], 0, 1, None,
                                        None, [], None, None), {}, {})
        order, widget = [], control.next
        while widget is not after:
            order.append(widget)
            widget = widget.nextInFocusChain()
        links = _shown(control)
        assert len(links) == 2 and [stop for stop in order if stop in links] == links
    window.deleteLater()
