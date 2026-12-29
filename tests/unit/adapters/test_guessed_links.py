# -*- coding: utf-8 -*-
"""The links guessed between the layers of a project (adapters/modules/ready_duos.py ``guesses``), 18/12/2026.

« + » offers them, the map of the relations draws them dotted (the mockup of 16/12/2026). ``guesses`` is what
``offers`` worked out by itself before: the links two fields tell by their values, then those their names tell and
their values hold, one between two layers, while the time lasts. The map asks at each turn of its timer: the values of
its layers are read again only when one of them changes, never through a filter, a network or a big layer, and a
link is read again on its values before it is written. What the time leaves unread is read the next time, and the map
comes back to it by itself, less and less often (reviews of 29/12/2026). QGIS stays mocked by the root conftest; the
profile of the
project and the values of its layers are stand-ins (tests/qgis_headless/check_relations_guess.py reads real ones).
"""
import importlib
import types

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

adapter = importlib.import_module(_PKG + ".adapters.modules.ready_duos")
probe = importlib.import_module(_PKG + ".adapters.qgis.source_capability_probe")
Link = importlib.import_module(_PKG + ".core.modules.facets").Link
read_values = adapter._Proofs.holds  # ``project`` stands in for it: the values as the layers give them
read_keys = adapter._keys  # and for this: the unique key of each layer

SURE = [Link("districts", "name", "stops", "district")]  # by their values
NAMED = [Link("districts", "id", "places", "district_id"), Link("districts", "id", "places", "quarter_id"),
         Link("lines", "id", "stops", "line_id"), Link("districts", "id", "trees", "district_id")]
HOLDING = {NAMED[1], NAMED[2], NAMED[3]}  # what the values of the layers say


class _Field:
    def __init__(self, name, kind="String"):
        self._name, self._kind = name, kind

    def name(self):
        return self._name

    def typeName(self):  # noqa: N802 - QGIS name
        return self._kind


class _Fields(list):
    def indexFromName(self, name):  # noqa: N802 - QGIS name
        return next((index for index, field in enumerate(self) if field.name() == name), -1)

    def fieldOrigin(self, _index):  # noqa: N802 - QGIS name
        return 1  # its source


class _Layer:
    """A layer of a few fields: ``values`` by field, ``count`` features, ``subset`` its filter."""

    def __init__(self, layer_id, values=None, count=40, remote=False):
        self._id, self.values, self.count, self.subset, self.remote = layer_id, dict(values or {}), count, "", remote
        self.read, self.edited = [], False  # the fields whose values were read; an edit not saved

    def id(self):
        return self._id

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def isModified(self):  # noqa: N802 - QGIS name
        return self.edited

    def source(self):
        return f"/data/{self._id}.gpkg"

    def featureCount(self):  # noqa: N802 - QGIS name
        return self.count

    def fields(self):
        return _Fields(_Field(name) for name in self.values or {"id": ()})

    def uniqueValues(self, index, limit=-1):  # noqa: N802 - QGIS name
        name = list(self.values)[index]
        self.read.append(name)
        return set(sorted(self.values[name], key=str)[:limit if limit >= 0 else None])


@pytest.fixture
def project(monkeypatch):
    """A project of five layers: what is read of it, and how many times. ``takes``: the seconds the values of a link
    take, on the clock ``clock``."""
    seen = types.SimpleNamespace(profiles=[], declared=[], offered=[], held=[], known=[], now=100.0, takes=0.0)
    seen.clock = lambda: seen.now
    layers = {name: _Layer(name) for name in ("districts", "places", "stops", "lines", "trees")}
    qgis = types.SimpleNamespace(mapLayer=layers.get)

    def read_project(project, budget, only=None):
        seen.profiles.append((None if only is None else sorted(only), budget))
        return types.SimpleNamespace(layers=[types.SimpleNamespace(layer_id=name, remote=False, protected=False, key="")
                                             for name in layers if only is None or name in only])

    def guessed(profiles, known, keys):
        """As core/modules/ready_duos.py: between the layers read, not two layers a link joins already."""
        seen.known.append(list(known))
        read, linked = {profile.layer_id for profile in profiles}, {frozenset((link.parent, link.child))
                                                                    for link in known}

        def free(link):
            return {link.parent, link.child} <= read and frozenset((link.parent, link.child)) not in linked
        return [link for link in SURE if free(link)], [link for link in NAMED if free(link)]

    def holds(proofs, link):
        def read():
            seen.held.append(link)
            seen.now += seen.takes
            return link in HOLDING
        return proofs._kept(link, (link.parent, link.child), read)
    monkeypatch.setattr(adapter, "read_project", read_project)
    monkeypatch.setattr(adapter, "_keys", lambda found, deadline, clock, most=None: ({}, set()))
    monkeypatch.setattr(adapter._Proofs, "holds", holds)
    monkeypatch.setattr(adapter, "_hints", lambda layer, form: None)
    monkeypatch.setattr(adapter.links, "labels", lambda _project: {})
    monkeypatch.setattr(adapter.ready_duos, "guessed", guessed)
    monkeypatch.setattr(adapter.links, "between", lambda found, _project=None: list(seen.declared))
    monkeypatch.setattr(adapter.ready_duos, "offers", lambda *args, **kwargs: seen.offered.append(kwargs["guesses"]))
    monkeypatch.setattr(probe, "capability_for_layer", lambda layer: types.SimpleNamespace(is_remote=layer.remote))
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: None if layer.remote else layer.count)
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
    assert seen.offered == [found]
    assert seen.profiles == [(None, adapter.BUDGET)] * 2  # every layer of the project, each time


def test_the_values_are_read_while_the_time_lasts(project):
    qgis, layers, seen = project
    seen.takes = adapter.BUDGET * 0.6
    assert adapter.guesses(qgis, clock=seen.clock) == [SURE[0], NAMED[1]]
    assert seen.held == NAMED[:2]
    # The next time goes on from there: what was read is not read again while its layers stay as they are
    assert adapter.guesses(qgis, clock=seen.clock) == [SURE[0], NAMED[1], NAMED[2], NAMED[3]]
    assert seen.held == NAMED
    layers["places"].count += 1
    adapter.guesses(qgis, clock=seen.clock)
    assert seen.held == [*NAMED, *NAMED[:2]]
    seen.now += adapter.READ_MAX_AGE + 1  # a table of a server can change without QGIS knowing
    adapter.guesses(qgis, clock=seen.clock)
    assert len(seen.held) == 8


def test_the_small_layers_are_read_first(project):
    qgis, layers, seen = project
    layers["trees"].count, layers["places"].count = 5, 500
    adapter.guesses(qgis)
    assert seen.held == [NAMED[3], NAMED[2], NAMED[0], NAMED[1]]


def test_the_map_goes_on_reading_what_the_time_cut(project):
    """Review of 29/12/2026, n° 2: a reading cut was kept five minutes as if it were whole."""
    qgis, layers, seen = project
    drawn = list(layers.values())
    seen.takes = adapter.OPENED * 0.6
    assert adapter.guessed_between(drawn, qgis, seen.clock) == (SURE[0], NAMED[1])
    assert adapter.next_retry(seen.clock) == adapter.RETRY
    seen.now += adapter.RETRY - 1
    assert adapter.guessed_between(drawn, qgis, seen.clock) == (SURE[0], NAMED[1]) and len(seen.profiles) == 1
    seen.now += 2
    assert adapter.guessed_between(drawn, qgis, seen.clock) == (SURE[0], NAMED[1], NAMED[2], NAMED[3])
    assert seen.held == NAMED and adapter.next_retry(seen.clock) is None


def test_a_reading_the_time_always_cuts_ends_all_the_same(project):
    """A slow server: what the first readings proved is as good as read now for the one that goes on from them."""
    qgis, layers, seen = project
    seen.takes = adapter.READ_MAX_AGE * 0.6  # one link a time, and the proof of the first is old before the last one
    for turn in range(1, len(NAMED) + 1):
        found = adapter.guesses(qgis, clock=seen.clock)
        assert seen.held == NAMED[:turn]
    assert found == [SURE[0], NAMED[1], NAMED[2], NAMED[3]]


@pytest.mark.parametrize("left", [("districts", "stops"), ("districts",), ()])
def test_layers_the_map_draws_no_more_ask_for_no_other_turn(project, left):
    """Their guesses cut were asked for again and again, though nothing read them. Third review of 29/12/2026, A: the
    more so once one layer was left, or none."""
    qgis, layers, seen = project
    seen.takes = adapter.OPENED * 2
    adapter.guessed_between(list(layers.values()), qgis, seen.clock)
    assert adapter.next_retry(seen.clock) is not None
    read = len(seen.profiles)
    adapter.guessed_between([layers[name] for name in left], qgis, seen.clock)
    assert adapter.next_retry(seen.clock) is None and len(seen.profiles) == read + (len(left) > 1)


@pytest.mark.parametrize("failing", [False, True])
def test_a_reading_left_again_waits_twice_as_long(project, monkeypatch, caplog, failing):
    """Third review of 29/12/2026, F: the whole reading was made again every ten seconds, for as long as a slow server
    left a link unread. Fourth review, n° 6: then every 160 s, though it learnt nothing more."""
    qgis, layers, seen = project
    left, reached = [True], [frozenset()]

    def reading(*_args, **_more):
        seen.profiles.append(1)
        if failing and left[0]:
            raise TypeError("a provider that answers nothing a layer should")
        return types.SimpleNamespace(sure=(SURE[0],), cut=left[0], reached=reached[0])
    monkeypatch.setattr(adapter, "_guessing", reading)
    drawn = [layers["districts"], layers["stops"]]

    def waits(turns):
        """The seconds the map waits after each of its readings, whatever the turns it makes meanwhile."""
        found = []
        for _turn in range(turns):
            adapter.guessed_between(drawn, qgis, seen.clock)
            found.append(adapter.next_retry(seen.clock))
            if found[-1] is None:
                break
            read = len(seen.profiles)
            seen.now += found[-1] - 1
            adapter.guessed_between(drawn, qgis, seen.clock)
            assert len(seen.profiles) == read
            seen.now += 1
        return found
    longest = [10.0, 20.0, 40.0, 80.0, 160.0]
    assert waits(5) == longest
    assert adapter.RETRY_MOST < adapter.READ_MAX_AGE  # what was proved is still kept at the next reading
    if not failing:
        for step in range(3):  # one key more, or one link, at each reading
            reached[0] |= {step}
            assert waits(1) == [160.0]
    assert waits(1) == [None]  # nothing more: its last one
    read, seen.now = len(seen.profiles), seen.now + adapter.READ_MAX_AGE * 10
    assert adapter.guessed_between(drawn, qgis, seen.clock) == (() if failing else (SURE[0],))
    assert len(seen.profiles) == read and adapter.next_retry(seen.clock) is None
    adapter.guessed_between(drawn[:1], qgis, seen.clock)  # one panel less, then as it was: read again
    assert waits(7) == [*longest, None]
    layers["stops"].count += 1  # another reading: it has waited for nothing yet
    assert waits(2) == [10.0, 20.0]
    left[0] = False
    adapter.guessed_between(drawn, qgis, seen.clock)
    assert adapter.next_retry(seen.clock) is None
    left[0] = True
    seen.now += adapter.READ_MAX_AGE
    assert waits(2) == [10.0, 20.0]  # read whole meanwhile


def test_the_map_reads_again_what_an_edit_saved_changed(project):
    """Third review of 29/12/2026, J: a value edited, then saved, changes neither the count nor the fields: « + » read
    it again, the map kept for five minutes what it had guessed."""
    qgis, layers, seen = project
    drawn = [layers["districts"], layers["stops"]]
    adapter.guessed_between(drawn, qgis)
    probe.forget_keys("trees", saved=True)  # not drawn
    adapter.guessed_between(drawn, qgis)
    assert len(seen.profiles) == 1
    probe.forget_keys("stops", saved=True)  # adapters/qgis/key_verdicts.py
    adapter.guessed_between(drawn, qgis)
    assert len(seen.profiles) == 2


def test_layers_read_anew_take_no_link_off_the_map(project):
    """Fourth review of 29/12/2026, n° 1: an Undo of FilterMate and a refresh of the map have each layer say that its data
    changed. The map read them all again, and drew the links it had one after the other, over a minute."""
    qgis, layers, seen = project
    drawn, seen.takes = list(layers.values()), adapter.OPENED * 1.2  # one link a reading

    def reloaded():
        for name in layers:
            probe.forget_keys(name)  # adapters/qgis/key_verdicts.py
    waits = []
    while not waits or waits[-1] is not None:
        found = adapter.guessed_between(drawn, qgis, seen.clock)
        waits.append(adapter.next_retry(seen.clock))
        if len(waits) == 2:  # a reading waits for its turn: it is not made sooner, nor put off
            read = len(seen.profiles)
            for _second in range(5):
                seen.now += 1
                reloaded()
                assert adapter.guessed_between(drawn, qgis, seen.clock) == found and len(seen.profiles) == read
            assert adapter.next_retry(seen.clock) == waits[-1] - 5
            seen.now -= 5
        seen.now += waits[-1] or 0
    assert waits[:3] == [10.0, 20.0, 40.0] and found == (SURE[0], NAMED[1], NAMED[2], NAMED[3])
    read = len(seen.profiles)
    for _second in range(60):  # a layer that refreshes itself each second
        seen.now += 1
        reloaded()
        assert adapter.guessed_between(drawn, qgis, seen.clock) == found
    assert len(seen.profiles) == read and adapter.next_retry(seen.clock) is None
    # « + » reads its values again: what it offers is no older than what QGIS shows
    held = len(seen.held)
    adapter.guesses(qgis, clock=lambda: seen.now)
    assert len(seen.held) > held


def test_the_map_comes_back_to_the_keys_the_time_left(project, monkeypatch):
    """Third review of 29/12/2026, G: without its key, a layer has no link guessed by the names, and the reading was
    kept five minutes as if it were whole."""
    qgis, layers, seen = project
    proved = {}

    def stable_key(layer, scan=True):
        if scan and layer.id() not in proved:  # what is proved is kept (``key_field_is_unique``)
            seen.now += adapter.OPENED * 0.8
            proved[layer.id()] = layer.id() != "stops"
        found = proved.get(layer.id(), False)
        return types.SimpleNamespace(is_field=found, name="id")
    monkeypatch.setattr(probe, "stable_key_for_layer", stable_key)
    monkeypatch.setattr(adapter, "_keys", read_keys)
    drawn = [layers["districts"], layers["places"], layers["stops"], layers["lines"]]
    for read, waits in ((["districts", "places"], 10.0), (["districts", "places", "stops", "lines"], None)):
        adapter.guessed_between(drawn, qgis, seen.clock)
        assert list(proved) == read and adapter.next_retry(seen.clock) == waits
        seen.now += adapter.RETRY
    # The time is up, but no other reading would do better: the key of the lines is known, and the stops are too many for
    # theirs to be read as the map opens
    for name in ("districts", "places", "stops"):
        del proved[name]
    layers["stops"].count = 50000
    adapter.guessed_between(drawn, qgis, seen.clock)
    assert list(proved) == ["lines", "districts", "places"] and adapter.next_retry(seen.clock) is None


def test_a_key_never_read_to_its_end_does_not_bring_the_map_back_for_ever(project, monkeypatch):
    """Fourth review of 29/12/2026, n° 6: nothing is kept of a key the second it has does not end (``key_field_is_unique``).
    It took the time of the next ones at each reading, every 160 s for as long as the map showed."""
    qgis, layers, seen = project
    looked, ends = [], {"districts"}

    def stable_key(layer, scan=True):
        if scan:
            looked.append(layer.id())
            seen.now += 0.0 if layer.id() in ends else probe.MAIN_THREAD_SECONDS
        return types.SimpleNamespace(is_field=scan and layer.id() in ends, name="id")
    monkeypatch.setattr(probe, "stable_key_for_layer", stable_key)
    monkeypatch.setattr(adapter, "_keys", read_keys)
    drawn, waits = [layers["districts"], layers["places"], layers["stops"]], []
    for _turn in range(6):
        adapter.guessed_between(drawn, qgis, seen.clock)
        waits.append(adapter.next_retry(seen.clock))
        seen.now += waits[-1] or 3600
    assert waits == [10.0, 20.0, 40.0, 80.0, 160.0, None] and "stops" not in looked
    adapter.guessed_between(drawn, qgis, seen.clock)
    assert looked == ["districts", "places"] * 6
    layers["places"].count += 1  # a layer changes: read again
    drawn.append(layers["lines"])
    waits = []
    for turn in range(7):
        if turn == 5:
            ends.add("places")  # a key more, once the wait is the longest: it goes on
        adapter.guessed_between(drawn, qgis, seen.clock)
        waits.append(adapter.next_retry(seen.clock))
        seen.now += waits[-1] or 3600
    assert waits == [10.0, 20.0, 40.0, 80.0, 160.0, 160.0, None] and looked[-1] == "stops"


def test_a_slow_server_is_read_to_its_last_link(project, monkeypatch):
    """The other side of it: one link a reading is something learnt, however many there are."""
    qgis, layers, seen = project
    named = [Link("districts", "id", "places", f"field_{rank}") for rank in range(8)]  # none holds: each one is tried
    monkeypatch.setattr(adapter.ready_duos, "guessed", lambda *_args: ([], named))
    seen.takes, waits = adapter.OPENED * 2, []
    for _turn in named:
        adapter.guessed_between([layers["districts"], layers["places"]], qgis, seen.clock)
        waits.append(adapter.next_retry(seen.clock))
        seen.now += waits[-1] or 0
    assert seen.held == named and waits == [10.0, 20.0, 40.0, 80.0, 160.0, 160.0, 160.0, None]


def test_a_layer_being_edited_has_no_link_guessed_nor_confirmed(project):
    """Review of 29/12/2026, n° 4: with an edit not saved, QGIS gives the values of before with those of now."""
    qgis, layers, seen = project
    districts, stops = layers["districts"], layers["stops"]
    districts.count, districts.values = 3, {"name": ("Port", "Gare", "Lac")}
    stops.values = {"district": ("Port", "Gare")}
    drawn = [districts, stops]
    for layer in drawn:
        assert adapter.guesses(qgis, ["districts", "stops"]) == [SURE[0]] and adapter.still_holds(SURE[0], qgis)
        assert adapter.guessed_between(drawn, qgis) == (SURE[0],)
        layer.edited = True
        assert adapter.guesses(qgis, ["districts", "stops"]) == [] and not adapter.still_holds(SURE[0], qgis)
        assert adapter.guessed_between(drawn, qgis) == ()
        layer.edited = False


def test_the_links_guessed_between_some_layers_read_those_only(project):
    qgis, _layers, seen = project
    assert adapter.guesses(qgis, ["stops", "lines"]) == [NAMED[2]]
    assert seen.profiles == [(["lines", "stops"], adapter.BUDGET)]


def test_a_filtered_layer_has_no_link_guessed_its_values_are_those_its_filter_leaves(project):
    qgis, layers, seen = project
    layers["districts"].subset = '"id" <= 4'  # a field unique in what it leaves may repeat in the layer
    assert adapter.guesses(qgis) == [NAMED[2]]
    adapter.offers(qgis, modules=[])
    assert seen.offered == [[NAMED[2]]]  # « + » writes none of its links either


def test_the_map_reads_its_layers_once_while_none_of_them_changes(project):
    qgis, layers, seen = project
    drawn = [layers["districts"], layers["places"], layers["stops"]]
    first = adapter.guessed_between(drawn, qgis)
    assert first == (SURE[0], NAMED[1]) and seen.profiles == [(["districts", "places", "stops"], adapter.OPENED)]
    assert adapter.guessed_between(list(reversed(drawn)), qgis) == first and len(seen.profiles) == 1  # each turn
    # A link between two of them, whether it is there or not: a relation added or taken back reads nothing again
    assert seen.known == [[]]
    seen.declared.append(SURE[0])
    assert adapter.guessed_between(drawn, qgis) == first and len(seen.profiles) == 1
    seen.declared.clear()
    layers["stops"].subset = '"line" = \'A\''  # filtered: its values are those of the filter, it is not read
    assert adapter.guessed_between(drawn, qgis) == (NAMED[1],)
    assert seen.profiles[-1] == (["districts", "places"], adapter.OPENED)
    layers["stops"].subset = ""  # as it was: guessed again, not read again
    assert adapter.guessed_between(drawn, qgis) == first and len(seen.profiles) == 2
    layers["places"].count = 41  # a feature added
    adapter.guessed_between(drawn, qgis)
    assert len(seen.profiles) == 3
    layers["places"].values = {"id": (), "district_id": ()}  # a field added
    adapter.guessed_between(drawn, qgis)
    assert len(seen.profiles) == 4
    assert adapter.guessed_between(drawn[:2], qgis) == (NAMED[1],) and len(seen.profiles) == 5  # other layers
    era = adapter.era()
    adapter.forget()  # another project: its layers may bear the same ids
    adapter.guessed_between(drawn, qgis)
    assert len(seen.profiles) == 6 and adapter.era() == era + 1


def test_a_big_layer_or_one_behind_a_network_is_not_read_when_the_map_opens(project):
    qgis, layers, seen = project
    layers["places"].count = adapter.MOST_VALUES + 1
    layers["stops"].remote = True
    assert adapter.guessed_between([layers["districts"], layers["places"], layers["stops"]], qgis) == ()
    assert seen.profiles == []  # one layer left: nothing to guess, nothing read
    layers["lines"].count = 0
    adapter.guessed_between([layers["districts"], layers["lines"], layers["trees"]], qgis)
    assert seen.profiles == [(["districts", "trees"], adapter.OPENED)]


def test_the_layers_read_for_the_map_are_bounded(project):
    qgis, layers, seen = project
    for count in range(adapter.links.MOST_SETS + 5):
        adapter.guessed_between([layers["districts"], _Layer(f"other{count}")], qgis)
    assert len(adapter._GUESSED) == adapter.links.MOST_SETS


def test_layers_whose_guesses_failed_are_drawn_without_them_for_a_while(project, monkeypatch, caplog):
    qgis, layers, seen = project
    now, failing, passing = [100.0], [True], adapter.ready_duos.guessed

    def flaky(profiles, known, keys):
        if failing[0]:
            raise TypeError("a provider that answers nothing a layer should")
        return passing(profiles, known, keys)
    monkeypatch.setattr(adapter.ready_duos, "guessed", flaky)
    drawn = [layers["districts"], layers["stops"]]
    assert adapter.guessed_between(drawn, qgis, lambda: now[0]) == ()
    now[0] += adapter.RETRY - 1
    assert adapter.guessed_between(drawn, qgis, lambda: now[0]) == ()
    assert len(seen.profiles) == 1 and "were not guessed" in caplog.text  # not at each turn of the map
    failing[0] = False  # what failed passes now
    now[0] += 2
    assert adapter.guessed_between(drawn, qgis, lambda: now[0]) == (SURE[0],) and len(seen.profiles) == 2
    now[0] += adapter.RETRY * 10
    assert adapter.guessed_between(drawn, qgis, lambda: now[0]) == (SURE[0],) and len(seen.profiles) == 2  # kept


def test_a_link_is_read_again_on_its_values_before_it_is_written(project):
    qgis, layers, seen = project
    districts, stops = layers["districts"], layers["stops"]
    districts.count, districts.values = 3, {"name": ("Port", "Gare", "Lac")}
    stops.values = {"district": ("Port", "Gare", None)}
    assert adapter.still_holds(SURE[0], qgis)
    assert districts.read == ["name"] and stops.read == ["district"]
    adapter.guessed_between([districts, stops], qgis)
    stops.values = {"district": ("Port", "Plage")}  # a stop edited since it was guessed
    assert not adapter.still_holds(SURE[0], qgis)
    assert not adapter._GUESSED  # read again at the next turn of the map
    stops.values = {"district": ("Port", "Port")}  # one value: it tells nothing
    assert not adapter.still_holds(SURE[0], qgis)
    stops.values = {"district": ("Port", "Gare")}
    districts.values = {"name": ("Port", "Gare", None)}  # a district without a name: no key
    assert not adapter.still_holds(SURE[0], qgis)
    districts.count, districts.values = 4, {"name": ("Port", "Gare", "Lac")}  # two districts of one name
    assert not adapter.still_holds(SURE[0], qgis)
    districts.count = 3
    assert adapter.still_holds(SURE[0], qgis)
    districts.subset = '"id" < 3'  # filtered meanwhile: its values cannot say it
    assert not adapter.still_holds(SURE[0], qgis)
    districts.subset = ""
    assert not adapter.still_holds(Link("districts", "gone", "stops", "district"), qgis)
    assert not adapter.still_holds(Link("districts", "name", "nowhere", "district"), qgis)


@pytest.mark.parametrize("long", ["districts", "stops"])
def test_values_are_read_no_further_than_the_limit_whatever_the_count_says(project, monkeypatch, long):
    """The planner of PostgreSQL guesses how many features a view holds: a few told for millions, and every value was
    read on the main thread. Past the limit, nothing is guessed nor confirmed: what was read is not all."""
    qgis, layers, _seen = project
    monkeypatch.setattr(adapter, "MOST_VALUES", 3)
    monkeypatch.setattr(adapter._Proofs, "holds", read_values)
    districts, stops = layers["districts"], layers["stops"]
    districts.values, stops.values = {"name": ("A", "B", "C")}, {"district": ("A", "B")}
    districts.count = stops.count = 3

    def holds():
        adapter.forget()
        return adapter._Proofs(qgis, lambda: 0.0, adapter.BUDGET).holds(SURE[0])
    assert holds() and adapter.still_holds(SURE[0], qgis)
    read = []
    more = tuple("ABCDEFGH")
    layers[long].values = {name: more for name in layers[long].values}
    unique = _Layer.uniqueValues
    monkeypatch.setattr(_Layer, "uniqueValues", lambda self, *args: read.append(len(unique(self, *args))) or unique(
        self, *args))
    # A key not read to its end may be one: it is left unread, where a value of the child is no longer one of three
    assert holds() is (None if long == "districts" else False) and not adapter.still_holds(SURE[0], qgis)
    assert max(read) == 4


def test_a_link_plus_offers_between_layers_the_map_does_not_read_can_be_confirmed(project):
    """« + » guesses by the values of layers of up to ``MAX_STAT_FEATURES`` features, the map of ``MOST_VALUES``."""
    qgis, layers, _seen = project
    layers["districts"].count, layers["districts"].values = 3, {"name": ("Port", "Gare", "Lac")}
    layers["stops"].count, layers["stops"].values = adapter.MOST_VALUES + 1, {"district": ("Port", "Gare")}
    assert adapter.still_holds(SURE[0], qgis)
    layers["stops"].count = adapter.MAX_STAT_FEATURES + 1
    assert not adapter.still_holds(SURE[0], qgis)


def test_a_relation_is_taken_back_only_as_it_was_added():
    relations = {}

    class _Relation:
        def __init__(self, parent, child, pairs):
            self.parent, self.child, self.pairs = parent, child, pairs

        def isValid(self):  # noqa: N802 - QGIS name
            return self.parent is not None

        def referencedLayerId(self):  # noqa: N802 - QGIS name
            return self.parent

        def referencingLayerId(self):  # noqa: N802 - QGIS name
            return self.child

        def fieldPairs(self):  # noqa: N802 - QGIS name
            return self.pairs
    manager = types.SimpleNamespace(relation=lambda name: relations.get(name, _Relation(None, None, {})))
    qgis = types.SimpleNamespace(relationManager=lambda: manager)
    link, made = SURE[0], ["filtermate_districts_stops_district"]
    relations[made[0]] = _Relation("districts", "stops", {"district": "name"})
    assert adapter.still_added(link, made, qgis)
    relations[made[0]] = _Relation("districts", "stops", {"district": "name", "line": "line"})  # a field pair more
    assert not adapter.still_added(link, made, qgis)
    relations[made[0]] = _Relation("lines", "stops", {"district": "name"})  # written again, to another layer
    assert not adapter.still_added(link, made, qgis)
    del relations[made[0]]  # removed by the user
    assert not adapter.still_added(link, made, qgis) and not adapter.still_added(link, [], qgis)
