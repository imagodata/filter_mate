# -*- coding: utf-8 -*-
"""The links guessed between the layers of a project (adapters/modules/ready_duos.py ``guesses``), 18/12/2026.

« + » offers them, the map of the relations draws them dotted (the mockup of 16/12/2026). ``guesses`` is what
``offers`` worked out by itself before: the links two fields tell by their values, then those their names tell and
their values hold, one between two layers, while the time lasts. The map asks at each turn of its timer: their values
are read once for the same layers and the same links between them. QGIS stays mocked by the root conftest; the
profile of the project and the values of its layers are stand-ins (tests/qgis_headless/check_relations_guess.py reads
real ones).
"""
import importlib
import types

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

adapter = importlib.import_module(_PKG + ".adapters.modules.ready_duos")
Link = importlib.import_module(_PKG + ".core.modules.facets").Link

SURE = [Link("districts", "name", "stops", "district")]  # by their values
NAMED = [Link("districts", "id", "places", "district_id"), Link("districts", "id", "places", "quarter_id"),
         Link("lines", "id", "stops", "line_id"), Link("districts", "id", "trees", "district_id")]
HOLDING = {NAMED[1], NAMED[2], NAMED[3]}  # what the values of the layers say


class _Layer:
    def __init__(self, layer_id):
        self._id = layer_id

    def id(self):
        return self._id


@pytest.fixture
def project(monkeypatch):
    """A project of five layers: what is read of it, and how many times."""
    seen = types.SimpleNamespace(profiles=[], declared=[], offered=[], held=[])
    layers = {name: _Layer(name) for name in ("districts", "places", "stops", "lines", "trees")}
    qgis = types.SimpleNamespace(mapLayer=layers.get)

    def read_project(project, only=None):
        seen.profiles.append(None if only is None else sorted(only))
        return types.SimpleNamespace(layers=[types.SimpleNamespace(layer_id=name, remote=False, protected=False, key="")
                                             for name in layers if only is None or name in only])

    def guessed(profiles, known, keys):
        """As core/modules/ready_duos.py: between the layers read, not two layers a link joins already."""
        read, linked = {profile.layer_id for profile in profiles}, {frozenset((link.parent, link.child))
                                                                    for link in known}

        def free(link):
            return {link.parent, link.child} <= read and frozenset((link.parent, link.child)) not in linked
        return [link for link in SURE if free(link)], [link for link in NAMED if free(link)]

    def holds(link, _project):
        seen.held.append(link)
        return link in HOLDING
    monkeypatch.setattr(adapter, "read_project", read_project)
    monkeypatch.setattr(adapter, "_keys", lambda found, deadline, clock: {})
    monkeypatch.setattr(adapter, "_holds", holds)
    monkeypatch.setattr(adapter, "_hints", lambda layer: None)
    monkeypatch.setattr(adapter.ready_duos, "guessed", guessed)
    monkeypatch.setattr(adapter.links, "between", lambda found, _project=None: list(seen.declared))
    monkeypatch.setattr(adapter.ready_duos, "offers", lambda *args, **kwargs: seen.offered.append(kwargs["guesses"]))
    adapter.forget()
    yield qgis, layers, seen
    adapter.forget()


def test_the_links_guessed_are_those_offers_hands_to_the_duos(project):
    qgis, _layers, seen = project
    found = adapter.guesses(qgis)
    # By their values first, then by their names where the values hold: one between two layers
    assert found == [SURE[0], NAMED[1], NAMED[2], NAMED[3]]
    assert seen.held == NAMED  # the second field of the places is read: the first did not hold
    adapter.offers(qgis, modules=[])
    assert seen.offered == [found] and seen.profiles == [None, None]  # every layer of the project, each time


def test_the_values_are_read_while_the_time_lasts(project):
    qgis, _layers, seen = project
    ticks = iter([0.0, 0.0, 0.0, adapter.BUDGET + 1, adapter.BUDGET + 1, adapter.BUDGET + 1])
    assert adapter.guesses(qgis, clock=lambda: next(ticks)) == [SURE[0], NAMED[1]]
    assert seen.held == NAMED[:2]


def test_the_links_guessed_between_some_layers_read_those_only(project):
    qgis, _layers, seen = project
    assert adapter.guesses(qgis, ["stops", "lines"]) == [NAMED[2]]
    assert seen.profiles == [["lines", "stops"]]


def test_the_map_reads_their_values_once_for_the_same_layers_and_links(project):
    qgis, layers, seen = project
    drawn = [layers["districts"], layers["places"], layers["stops"]]
    first = adapter.guessed_between(drawn, qgis)
    assert first == (SURE[0], NAMED[1]) and seen.profiles == [["districts", "places", "stops"]]
    assert adapter.guessed_between(list(reversed(drawn)), qgis) == first and len(seen.profiles) == 1  # each turn
    seen.declared.append(SURE[0])  # confirmed: another link between them, read again
    assert adapter.guessed_between(drawn, qgis) == (NAMED[1],) and len(seen.profiles) == 2
    seen.declared.clear()  # taken back: as it was, not read again
    assert adapter.guessed_between(drawn, qgis) == first and len(seen.profiles) == 2
    assert adapter.guessed_between(drawn[:2], qgis) == (NAMED[1],) and len(seen.profiles) == 3  # other layers
    adapter.forget()  # another project: its layers may bear the same ids
    adapter.guessed_between(drawn, qgis)
    assert len(seen.profiles) == 4


def test_the_layers_read_for_the_map_are_bounded(project):
    qgis, layers, seen = project
    for count in range(adapter.links.MOST_SETS + 5):
        adapter.guessed_between([layers["districts"], _Layer(f"other{count}")], qgis)
    assert len(adapter._GUESSED) == adapter.links.MOST_SETS


def test_layers_that_cannot_be_guessed_are_drawn_without_and_not_read_again(project, monkeypatch, caplog):
    qgis, layers, seen = project

    def broken(profiles, known, keys):
        raise TypeError("a provider that answers nothing a layer should")
    monkeypatch.setattr(adapter.ready_duos, "guessed", broken)
    drawn = [layers["districts"], layers["stops"]]
    assert adapter.guessed_between(drawn, qgis) == () and adapter.guessed_between(drawn, qgis) == ()
    assert len(seen.profiles) == 1 and "were not guessed" in caplog.text  # not at each turn of the map
