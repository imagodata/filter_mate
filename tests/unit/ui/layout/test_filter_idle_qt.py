# -*- coding: utf-8 -*-
"""Filter takes its colour back when the project gets a layer to filter (DuoView, ui/layout/main_action.py): asked once
for all the layers of a project that opens."""
import types

from . import test_panels_apart_qt as apart

loaded, dock = apart.loaded, apart.dock  # pytest finds its fixtures in this module's names


def test_the_main_button_is_read_again_once_when_the_layers_move(dock, monkeypatch):
    read = []
    monkeypatch.setattr(dock.sections._dock, "_action_bar_manager",
                        types.SimpleNamespace(sync_main=lambda: read.append(1)), raising=False)
    dock.settle()
    read.clear()
    for _layer in range(3):
        dock.view._layers_moved([object()])
    assert read == []
    dock.settle()
    assert read == [1]


def test_nothing_is_read_while_the_sections_are_listed_another_way(dock):
    dock.sections.set_headers("rails")
    dock.settle()
    dock.view._layers_moved([object()])
    assert not dock.view._layers_timer.isActive()
    dock.sections.set_headers("rail")
