# -*- coding: utf-8 -*-
"""A project read with a white selection colour takes the default one of QGIS (adapters/qgis/selection_colour.py)."""
import importlib.util
import pathlib

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "selection_colour.py"
YELLOW, WHITE = (255, 255, 0, 255), (255, 255, 255, 255)


class Colour:
    def __init__(self, *parts):
        self.parts = parts

    red, green, blue, alpha = (lambda self, n=n: self.parts[n] for n in range(4))


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)


class Project:
    def __init__(self, colour, dirty=False):
        self.colour, self.dirty, self.entries, self.readProject = Colour(*colour), dirty, {}, Signal()

    def selectionColor(self):  # noqa: N802
        return self.colour

    def setSelectionColor(self, colour):  # noqa: N802
        self.colour, self.dirty = colour, True

    def readBoolEntry(self, scope, key, default):  # noqa: N802
        return self.entries.get((scope, key), default), (scope, key) in self.entries

    def writeEntry(self, scope, key, value):  # noqa: N802
        self.entries[(scope, key)], self.dirty = value, True
        return True

    def isDirty(self):  # noqa: N802
        return self.dirty

    def setDirty(self, dirty):  # noqa: N802
        self.dirty = dirty


class Canvas:
    colour = None

    def setSelectionColor(self, colour):  # noqa: N802
        self.colour = colour

    def refresh(self):
        pass


@pytest.fixture
def module(monkeypatch):
    spec = importlib.util.spec_from_file_location("fm_selection_colour", _PATH)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    monkeypatch.setattr(loaded, "default_colour", lambda: Colour(*YELLOW))
    return loaded


@pytest.mark.parametrize("dirty", [False, True])
def test_white_becomes_the_default_of_qgis_without_a_change_to_save(module, dirty):
    project, canvas = Project(WHITE, dirty), Canvas()
    assert module.restore(project, canvas) is True
    assert project.colour.parts == canvas.colour.parts == YELLOW and project.dirty is dirty


@pytest.mark.parametrize("colour", [YELLOW, (237, 97, 62, 75), (255, 255, 255, 120)])
def test_any_other_colour_is_the_choice_of_the_project(module, colour):
    project = Project(colour)
    assert module.restore(project) is False and project.colour.parts == colour and not project.entries


def test_a_white_chosen_after_that_stays(module):
    project = Project(WHITE)
    module.restore(project)
    project.colour = Colour(*WHITE)
    assert module.restore(project) is False and project.colour.parts == WHITE


def test_a_white_default_is_left(module, monkeypatch):
    monkeypatch.setattr(module, "default_colour", lambda: Colour(*WHITE))
    project = Project(WHITE)
    assert module.restore(project) is False and not project.entries


def test_the_project_open_and_the_next_ones_until_closed(module):
    project = Project(WHITE)
    watch = module.SelectionColour(project, Canvas())
    assert project.colour.parts == YELLOW
    project.colour, project.entries = Colour(*WHITE), {}  # another one is read
    project.readProject.slots[0](None)
    assert project.colour.parts == YELLOW
    watch.close()
    assert project.readProject.slots == []
