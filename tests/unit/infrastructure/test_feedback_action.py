# -*- coding: utf-8 -*-
"""A warning of the message bar with one button that acts (the layout that could not be saved: Retry)."""
from unittest.mock import MagicMock

from infrastructure import feedback


def fake_iface():
    iface = MagicMock()
    item = MagicMock()
    iface.messageBar.return_value.createMessage.return_value = item
    return iface, item


def test_the_warning_holds_one_button_that_calls_back_once():
    iface, item = fake_iface()
    calls = []
    shown = feedback.show_warning_with_action("Not saved.", "Retry", lambda: calls.append(1), iface=iface)
    bar = iface.messageBar.return_value
    assert shown is item
    bar.createMessage.assert_called_once_with("FilterMate", "Not saved.")
    assert bar.pushWidget.call_count == 1 and bar.pushWidget.call_args[0][0] is item
    button = item.layout.return_value.addWidget.call_args[0][0]
    clicked = button.clicked.connect.call_args[0][0]
    clicked()
    assert calls == [1]


def test_without_qgis_window_nothing_is_shown(monkeypatch):
    import sys
    monkeypatch.setattr(sys.modules["qgis.utils"], "iface", None, raising=False)
    assert feedback.show_warning_with_action("Not saved.", "Retry", lambda: None) is None
