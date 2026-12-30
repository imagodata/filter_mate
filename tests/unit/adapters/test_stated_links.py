# -*- coding: utf-8 -*-
"""The links the forms and the joins of the layers say (adapters/modules/links.py ``stated``), 28/12/2026.

Many projects declare no relation, but show a field as « Value relation » or join a table. Neither proves a link: a key
that repeats, a join that takes the first of ten rows. Followed by themselves, they changed what the panels of a
project keep without a word (review of 28/12/2026): they are proposed first, once their values prove them, and followed
when the user adds one. What proves them, and what the agent is told of a join, was reviewed again on 29/12/2026. QGIS
stays mocked by the root conftest; the layers are stand-ins that hold their rows
(tests/qgis_headless/check_stated_links.py reads real ones, and counts the features kept).
"""
import importlib
import types

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

links = importlib.import_module(_PKG + ".adapters.modules.links")
adapter = importlib.import_module(_PKG + ".adapters.modules.ready_duos")
probe = importlib.import_module(_PKG + ".adapters.qgis.source_capability_probe")
profile = importlib.import_module(_PKG + ".core.modules.profile")
ready = importlib.import_module(_PKG + ".core.modules.ready_duos")
Link = links.Link
PROVIDER, JOINED, VIRTUAL = 1, 2, 4  # QgsFields.FieldOrigin


class _Field:
    def __init__(self, name, alias="", day=False, origin=PROVIDER):
        self.said, self.alias, self.day, self.origin, self.form = name, alias, day, origin, ("TextEdit", {})

    def name(self):
        return self.said

    def typeName(self):  # noqa: N802 - QGIS name
        return "String"

    def isDateOrTime(self):  # noqa: N802 - QGIS name
        return self.day

    def editorWidgetSetup(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(type=lambda: self.form[0], config=lambda: dict(self.form[1]))


class _Null:
    """What the form of an older project keeps for a key left empty: the NULL of PyQt."""

    def __str__(self):
        return "NULL"


class _Fields(list):
    at = list.__getitem__

    def indexFromName(self, name):  # noqa: N802 - QGIS name
        return next((index for index, field in enumerate(self) if field.said == name), -1)

    def lookupField(self, name):  # noqa: N802 - QGIS name
        """As QGIS: whatever its case, then by its alias."""
        return next((index for said in ("said", "alias") for index, field in enumerate(self)
                     if getattr(field, said).lower() == name.lower()), -1)

    def fieldOrigin(self, index):  # noqa: N802 - QGIS name
        return self[index].origin


class _Layer:
    """``holds``: the values of each of its fields, in the order of its features."""

    def __init__(self, name, *fields):
        self.name, self.joins, self.valid, self.rows, self.read = name, [], True, [], []
        self.subset, self.remote, self.edited = "", False, False
        self._fields = _Fields(field if isinstance(field, _Field) else _Field(field) for field in fields)

    def id(self):
        return self.name

    def isValid(self):  # noqa: N802 - QGIS name
        return self.valid

    def fields(self):
        return self._fields

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def source(self):
        return f"/data/{self.name}.gpkg"

    def featureCount(self):  # noqa: N802 - QGIS name
        return len(self.rows)

    def uniqueValues(self, index, limit=-1):  # noqa: N802 - QGIS name
        self.read.append(self._fields[index].said)
        found = list(dict.fromkeys(row.get(self._fields[index].said) for row in self.rows))
        return set(found[:limit] if limit >= 0 else found)

    def isModified(self):  # noqa: N802 - QGIS name
        return self.edited

    def getFeatures(self, _request=None):  # noqa: N802 - QGIS name
        return (types.SimpleNamespace(attributes=lambda row=row: [row.get(field.said) for field in self._fields])
                for row in self.rows)

    def vectorJoins(self):  # noqa: N802 - QGIS name
        return [types.SimpleNamespace(joinLayerId=lambda one=one: one[0], joinFieldName=lambda one=one: one[1],
                                      targetFieldName=lambda one=one: one[2]) for one in self.joins]

    def holds(self, **columns):
        self.rows = [dict(zip(columns, values)) for values in zip(*columns.values())]

    def shows(self, field, parent, key="code", **config):
        """The form of ``field``: « Value relation » on ``parent``."""
        self._fields[self._fields.indexFromName(field)].form = ("ValueRelation", dict(
            {"Layer": parent if isinstance(parent, str) else parent.name, "Key": key, "Value": "name",
             "AllowMulti": False, "FilterExpression": ""}, **config))


class _Relation:
    def __init__(self, parent, child, pairs, polymorphic=""):
        self.parent, self.child, self.pairs, self.polymorphic = parent, child, pairs, polymorphic

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def polymorphicRelationId(self):  # noqa: N802 - QGIS name
        return self.polymorphic

    def fieldPairs(self):  # noqa: N802 - QGIS name
        return self.pairs

    def referencedLayer(self):  # noqa: N802 - QGIS name
        return self.parent

    def referencingLayer(self):  # noqa: N802 - QGIS name
        return self.child

    def referencedLayerId(self):  # noqa: N802 - QGIS name
        return self.parent.name

    def referencingLayerId(self):  # noqa: N802 - QGIS name
        return self.child.name


class _Project:
    """``called``: the names its layers bear when they are not their ids."""

    def __init__(self, *layers):
        self.layers, self.relations, self.called = {layer.name: layer for layer in layers}, {}, {}

    def mapLayers(self):  # noqa: N802 - QGIS name
        return self.layers

    def mapLayer(self, layer_id):  # noqa: N802 - QGIS name
        return self.layers.get(layer_id)

    def mapLayersByName(self, name):  # noqa: N802 - QGIS name
        return [layer for layer in self.layers.values() if self.called.get(layer.name, layer.name) == name]

    def relationManager(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(relations=lambda: self.relations)


@pytest.fixture
def world(monkeypatch):
    """Towns, plots that hold the code of their town, streets: a project that declares nothing. ``keys``: those of its
    database, said as QGIS does, when both their layers are asked; ``asked``: the layers its catalogue was asked of."""
    found = types.SimpleNamespace(keys=[], asked=[])

    def discovered(_existing, layers):
        names = [layer.name for layer in layers]
        found.asked.append(names)
        return [key for key in found.keys if {key.parent.name, key.child.name} <= set(names)]
    monkeypatch.setattr(links, "QgsRelationManager", types.SimpleNamespace(discoverRelations=discovered))
    monkeypatch.setattr(links, "QgsVectorLayer", _Layer)
    found.towns = _Layer("towns", "code", "name", _Field("since", day=True), _Field("label", alias="insee"),
                         _Field("up", origin=VIRTUAL))
    found.plots = _Layer("plots", "id", "town", "owner", _Field("day", day=True), _Field("made", origin=VIRTUAL),
                         _Field("stats_code", origin=JOINED))
    found.streets = _Layer("streets", "id", "town")
    found.layers = [found.towns, found.plots, found.streets]
    found.project = _Project(*found.layers)
    links.forget()
    yield found
    links.forget()


HELD = Link("towns", "code", "plots", "town")
BY_STREET = Link("towns", "code", "streets", "town")


def _form(world):
    world.plots.shows("town", world.towns)


def _join(world):
    world.plots.joins = [("towns", "code", "town")]


def _both(world):
    _form(world)
    world.streets.joins = [("towns", "code", "town")]


SAYS = pytest.mark.parametrize("say", [_form, _join, _both])


# --- what the panels follow: nothing a form or a join says


@SAYS
def test_the_panels_follow_nothing_a_form_or_a_join_says(world, say):
    say(world)
    assert links.stated(world.layers, world.project)[HELD] == (links.JOIN if say is _join else links.FORM)
    assert links.between(world.layers, world.project) == [] and links.origins(world.layers, world.project) == {}
    world.project.relations["r"] = _Relation(world.towns, world.streets, {"town": "code"})
    world.keys.append(_Relation(world.streets, world.plots, {"owner": "id"}))
    links.forget()
    assert links.origins(world.layers, world.project) == {
        BY_STREET: links.RELATION, Link("streets", "id", "plots", "owner"): links.DATABASE}


def test_a_key_the_project_and_its_database_both_declare_is_the_relation_of_the_project(world):
    relation = _Relation(world.towns, world.plots, {"town": "code"})
    world.keys.append(relation)
    assert links.origins(world.layers, world.project) == {HELD: links.DATABASE}
    world.project.relations["r"] = relation
    assert links.origins(world.layers, world.project) == {HELD: links.RELATION}
    assert links.between([world.towns], world.project) == links.between([world.towns, world.streets], world.project) == []


@pytest.fixture
def panels(world):
    """What the panels read of the rows of the layers (adapters/modules/facets.py ``read``), by the links followed."""
    facets = importlib.import_module(_PKG + ".adapters.modules.facets")
    world.towns.holds(code="AB", name=("Centre", "Gare"))
    world.plots.holds(id=(10, 11, 12), town="AAB", owner="xyx")
    world.streets.holds(id=(20, 21), town="AB")

    class Tables:
        """``shown``: the features the filters of each layer leave, by its name."""

        def __init__(self, shown):
            self.left = shown

        def table(self, layer, parts, columns, stamp, most=None):
            table = facets.Table("", stamp)
            table.ids = frozenset(range(len(layer.rows)))
            table.columns = {column: {key: row.get(column[1]) for key, row in enumerate(layer.rows)} for column in columns}
            return table

        def shown(self, layer, stamp):
            return frozenset(self.left.get(layer.name, range(len(layer.rows))))

    def reading(tabs, applied=False, **shown):
        by_id = {layer.name: layer for layer in world.layers}
        return facets.read(tabs[:1], by_id.get, lambda layers: links.between(layers, world.project), Tables(shown),
                           lambda key: 0, lambda row: applied, lambda row, pick: False, tabs[1:])
    return types.SimpleNamespace(read=reading, Panel=facets.Panel)


def _pick(**more):
    return dict(id="p", kind="pick", layer_id="towns", layer_name="towns", field="name", key="code", chosen=["A"],
                name="Centre", title="", on=True, **more)


def _count(layer):
    return dict(id="s_" + layer, kind="stat", layer_id=layer, layer_name=layer, field="", aggregate="count", title="",
                scope="", data_expression="", on=True)


def _owner(*chosen):
    return dict(id="v", kind="values", layer_id="plots", layer_name="plots", field="owner", values=["x", "y"],
                chosen=list(chosen), title="", on=True)


@SAYS
def test_the_panels_of_a_project_of_before_keep_what_they_kept(world, panels, say):
    """Review of 28/12/2026, n° 2: two panels without a duo, then a project saved with its filter: the figures, what
    is selected and what Filter writes, with and without a form or a join."""
    one, two = panels.Panel("one", [_pick()], {}, {}), panels.Panel("two", [_owner("x"), _count("plots")], {}, {})
    idle = panels.Panel("two", [_owner("x", "y"), _count("plots")], {}, {})
    saved = panels.Panel("m", [_pick(), _count("plots"), _count("streets")], {},
                         {"towns": {"conditions": ["\"code\" IN ('A')"]}})

    def told():
        apart = [panels.read(tabs) for tabs in ([one, two], [one, idle], [two, one], [idle, one])]
        opened = panels.read([saved], applied=True, towns=(0,))
        return ([(read.links(tab), read.chosen("plots"), read.chosen("streets"), read.chosen("towns"))
                 for read, tab in zip(apart, ("one", "one", "two", "two"))],
                [read.figure("two", _count("plots")).value for read in apart[2:]],
                [opened.figure("m", _count(name)).value for name in ("plots", "streets")], opened.links("m"),
                opened.chosen("plots"))
    before = told()
    assert before[1:] == ([2, 3], [3, 2], [], None) and [row[0] for row in before[0]] == [[]] * 4
    say(world)
    assert told() == before
    # The same project once the user added the link: what the review saw without asking for it
    world.project.relations["r"] = _Relation(world.towns, world.plots, {"town": "code"})
    after = told()
    assert after != before and after[2] == [2, 2]


def test_a_second_way_a_form_says_narrows_nothing(world, panels):
    """Review of 28/12/2026, n° 3: a visit also holds the district of its agent; one of another district vanished."""
    core = importlib.import_module(_PKG + ".core.modules.facets")
    districts, places, visits = _Layer("districts", "id"), _Layer("places", "id", "district"), _Layer(
        "visits", "id", "place", "agent_district")
    districts.holds(id=(1, 2))
    places.holds(id=(10, 11), district=(1, 2))
    visits.holds(id=(100, 101, 102), place=(10, 10, 11), agent_district=(1, 2, 1))
    layers = {layer.name: layer for layer in (districts, places, visits)}
    project = _Project(*layers.values())
    project.relations = {"a": _Relation(districts, places, {"district": "id"}),
                         "b": _Relation(places, visits, {"place": "id"})}

    def kept():
        return core.Facets(
            {name: frozenset(row["id"] for row in layer.rows) for name, layer in layers.items()},
            links.between(layers.values(), project),
            lambda name, field: {row["id"]: row[field] for row in layers[name].rows},
            [core.Criterion("w", "districts", frozenset((1,)))], "places").kept("visits")
    assert kept() == {100, 101}
    visits.shows("agent_district", districts, key="id")
    assert links.stated(layers.values(), project) and kept() == {100, 101}


# --- what a form or a join says


def test_the_form_of_a_field_says_the_key_it_names(world):
    assert links.stated(world.layers, world.project) == {}
    _form(world)
    assert links.stated(world.layers, world.project) == links.stated(world.layers[::-1], world.project) == {
        HELD: links.FORM}
    # Between the layers asked only, read again at each call: nothing of the project says that a form changed
    assert links.stated([world.plots, world.streets], world.project) == {}
    world.plots.fields()[1].form = ("TextEdit", {})
    assert links.stated(world.layers, world.project) == {} and world.asked == []


@pytest.mark.parametrize("field, config", [
    ("town", {"AllowMulti": True}), ("town", {"AllowMulti": "1"}), ("town", {"AllowMulti": "true"}),  # a list of keys
    ("town", {"key": 'upper("code")'}), ("town", {"key": "gone"}), ("town", {"key": ""}), ("town", {"key": None}),
    ("town", {"key": "insee"}),  # the alias of another field
    ("town", {"key": "since"}), ("day", {}),  # a date is not written as a key
    ("town", {"key": "up"}), ("made", {}), ("stats_code", {}),  # a filter cannot name a field its source does not hold
    ("town", {"parent": "gone_layer"}), ("town", {"parent": ""}), ("town", {"parent": "plots", "key": "id"}),
])
def test_a_form_no_filter_can_follow_says_none(world, field, config):
    world.plots.shows(field, config.pop("parent", world.towns), **config)
    assert links.stated(world.layers, world.project) == {}


@pytest.mark.parametrize("config", [
    {"AllowMulti": "false"}, {"AllowMulti": "0"}, {"AllowMulti": None}, {"AllowMulti": _Null()},
    {"FilterExpression": "\"kind\" = 'town'"}])
def test_what_a_project_of_an_older_qgis_keeps_as_a_text_is_read_as_such(world, config):
    """A form that lists some of the features only says a link too: the values of the whole layer prove it."""
    world.plots.shows("town", world.towns, **config)
    assert links.stated(world.layers, world.project) == {HELD: links.FORM}


def test_a_layer_whose_id_is_gone_is_found_by_its_name_when_one_bears_it(world):
    """Review of 28/12/2026, n° 9: taken away and added again, a layer has another id, and QGIS finds it by its name."""
    world.project.called = {"towns": "Communes"}
    world.plots.shows("town", "communes_of_yesterday", LayerName="Communes")
    assert links.stated(world.layers, world.project) == {HELD: links.FORM}
    assert links.stated([world.plots, world.streets], world.project) == {}
    world.project.called["streets"] = "Communes"  # which of the two, nothing says
    world.streets.shows("id", world.streets, key="code")
    assert links.stated(world.layers, world.project) == {}
    world.plots.shows("town", "towns", LayerName="Elsewhere")  # the id says it, whatever the name
    assert links.stated(world.layers, world.project) == {HELD: links.FORM}


def test_a_join_links_its_field_to_that_of_the_layer_joined(world):
    _join(world)
    assert links.stated(world.layers, world.project) == {HELD: links.JOIN}
    _form(world)  # said by its form too: once
    assert links.stated(world.layers, world.project) == {HELD: links.FORM}


@pytest.mark.parametrize("join", [
    ("labels_moved", "id", "id"),  # the layer QGIS keeps moved labels in is none of the project
    ("towns", "gone", "town"), ("towns", "code", "gone"), ("towns", "since", "day"), ("towns", "code", "made"),
    ("towns", "up", "town"), ("plots", "id", "town")])
def test_a_join_no_filter_can_follow_says_none(world, join):
    world.plots.joins = [join]
    assert links.stated(world.layers, world.project) == {}


def test_two_layers_joined_to_each_other_by_the_same_two_fields_say_both_ways(world):
    """Each as its author wrote it: which of the two holds, their values say."""
    world.towns.joins = [("plots", "town", "code")]
    _join(world)
    assert links.stated(world.layers, world.project) == links.stated(world.layers[::-1], world.project) == {
        HELD: links.JOIN, links.reverse(HELD): links.JOIN}
    world.plots.joins = []
    assert links.stated(world.layers, world.project) == {links.reverse(HELD): links.JOIN}


def test_a_layer_deleted_meanwhile_hides_the_link_of_no_other(world, monkeypatch):
    world.streets.shows("town", world.towns)
    gone = _Layer("gone")

    def deleted():
        raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
    monkeypatch.setattr(gone, "fields", deleted)
    monkeypatch.setattr(gone, "vectorJoins", deleted)
    assert links.stated([gone, *world.layers], world.project) == {BY_STREET: links.FORM}


# --- their proof, on the values (adapters/modules/ready_duos.py): what « + » and the map of the relations offer


def _profile(layer):
    """What project_profile reads of a stand-in: enough for ``ready_duos.guessed`` to guess by itself."""
    def field(name):
        values = [row.get(name) for row in layer.rows]
        kind = profile.INTEGER if values and all(isinstance(value, int) for value in values) else profile.TEXT
        return profile.FieldProfile(name, kind, values=tuple(dict.fromkeys(values)), distinct=len(
            {value for value in values if not adapter._empty(value)}))
    return profile.LayerProfile(layer.name, layer.name, profile.NONE, len(layer.rows), remote=layer.remote,
                                fields=tuple(field(item.said) for item in layer.fields()))


@pytest.fixture
def proven(world, monkeypatch):
    """The same project, its values read for real by the proof; a link guessed by the names (« streets », « towns »)."""
    def read_project(project, budget, only=None):
        return profile.ProjectProfile(tuple(_profile(layer) for name, layer in project.layers.items()
                                            if only is None or name in only))
    monkeypatch.setattr(adapter, "read_project", read_project)
    monkeypatch.setattr(adapter, "_keys", lambda found, deadline, clock, most=None: ({}, set()))
    monkeypatch.setattr(probe, "capability_for_layer", lambda layer: types.SimpleNamespace(is_remote=layer.remote))
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: None if layer.remote else layer.featureCount())
    world.towns.holds(code=(1, 2, 3), name=("Centre", "Gare", "Port"))
    world.plots.holds(id=(10, 11, 12, 13), town=(1, 1, 2, None), owner=("Port", "Gare", "Port", "Gare"))
    world.streets.holds(id=(20, 21), town=(3, 1))
    adapter.forget()
    yield world
    adapter.forget()


GUESS = Link("towns", "name", "plots", "owner")  # what the values alone say of the towns and the plots


@SAYS
def test_what_a_form_or_a_join_says_is_offered_first_once_its_values_prove_it(proven, say):
    assert adapter.guesses(proven.project) == [GUESS]
    say(proven)
    # One link between two layers: the guess gives way. The small layers are read first
    expected = [BY_STREET, HELD] if say is _both else [HELD]
    assert adapter.guesses(proven.project) == expected
    assert adapter.guessed_between(proven.layers, proven.project) == tuple(expected)
    offer = next(offer for offer in adapter.offers(proven.project, modules=[]) if HELD in offer.links)
    assert (offer.kind, offer.reason()) == (ready.GUESSED, "Linked by a {}: town".format("join" if say is _join else "form"))
    assert offer.made() != offer.made(confirmed=True)  # to confirm, as any link guessed
    assert links.between(proven.layers, proven.project) == []  # proposed is not followed
    assert all(adapter.still_holds(link, proven.project) for link in expected)


@pytest.mark.parametrize("say", [_form, _join])
@pytest.mark.parametrize("codes, held", [
    ((1, 2, 2), (1, 1, 2, None)),  # a key that repeats
    ((1, 2, None), (1, 1, 2, None)), (("A", "B", ""), ("A", "A", "B", "")), (("A", "B", " "), "ABBA"),  # a town without
    ((1, 2, 3), (1, 1, 9, None)),  # a value that is no town
    ((1001, 1002, 1003), ("01001", "01001", "01002", None)),
    ((1, 2, 3), (1, 1, 1, None)), ((1, 2, 3), (None,) * 4)])  # one value or none: it tells nothing
def test_what_the_values_do_not_prove_is_never_offered_and_hides_no_guess(proven, say, codes, held):
    """Review of 28/12/2026, n° 1, 7 and 11."""
    proven.towns.holds(code=codes, name=("Centre", "Gare", "Port"))
    proven.plots.holds(id=(10, 11, 12, 13), town=held, owner=("Port", "Gare", "Port", "Gare"))
    say(proven)
    assert HELD in links.stated(proven.layers, proven.project) and not adapter.still_holds(HELD, proven.project)
    assert adapter.guesses(proven.project) == [GUESS]
    assert adapter.guessed_between(proven.layers, proven.project) == (GUESS,)
    assert [offer.links for offer in adapter.offers(proven.project, modules=[]) if offer.links] == [(GUESS,)]


def test_a_join_is_tried_both_ways_and_a_form_as_it_says(proven):
    """Review of 28/12/2026, n° 6: a town joined to its ten counts, of which QGIS takes the first."""
    counts = _Layer("counts", "id", "insee", "year")
    counts.holds(id=(1, 2, 3, 4), insee=(1, 1, 2, 3), year=(2019, 2024, 2024, 2024))
    proven.project.layers["counts"] = counts
    proven.towns.joins = [("counts", "insee", "code")]
    right = Link("towns", "code", "counts", "insee")
    assert links.stated([proven.towns, counts], proven.project) == {links.reverse(right): links.JOIN}
    assert adapter.guesses(proven.project, ["towns", "counts"]) == [right]
    counts.holds(id=(1, 2, 3), insee=(1, 2, 3), year=(2024,) * 3)  # one count each: the way its author wrote it
    assert adapter.guesses(proven.project, ["towns", "counts"]) == [links.reverse(right)]
    counts.holds(id=(1, 2, 3, 4), insee=(1, 1, 2, 3), year=(2019, 2024, 2024, 2024))
    proven.towns.joins = []
    proven.towns.shows("code", counts, key="insee")
    assert adapter.guesses(proven.project, ["towns", "counts"]) == []


def test_of_a_join_with_missing_rows_the_layer_that_has_them_all_is_the_parent(proven):
    """Decided on 29/12/2026: towns joined to a table of counts where some are missing were offered nothing (third
    review, K)."""
    counts = _Layer("counts", "id", "insee")
    proven.project.layers["counts"] = counts
    proven.towns.joins = [("counts", "insee", "code")]
    right, asked = Link("towns", "code", "counts", "insee"), ["towns", "counts"]
    for insee, offered in (((1, 2), [right]), ((3, 1, None, None, ""), [right]),
                           ((1, 2, 3), [links.reverse(right)]),  # none is missing: the way its author wrote it
                           ((1, 2, 3, 9), [links.reverse(right)]),  # a town is missing: the counts have them all
                           ((1, 2, 9), []),  # each misses one of the other
                           ((1,), []), ((1, None), [])):  # one alone tells nothing
        counts.holds(id=range(len(insee)), insee=insee)
        adapter.forget()
        assert adapter.guesses(proven.project, asked) == offered, insee
        assert all(adapter.still_holds(link, proven.project) for link in offered)
    counts.holds(id=(1, 2), insee=(1, 2))
    for codes in ((1, 2, 2), (1, 2, None), (1, 2, "")):  # a town whose code repeats or is missing is no parent
        proven.towns.holds(code=codes, name="abc")
        adapter.forget()
        assert right not in adapter.guesses(proven.project, asked), codes


def test_one_value_of_no_parent_turns_a_join_over_when_there_is_one_row_for_one(proven):
    """Review of 29/12/2026, n° 6: a plot in no town, a plot a town. Its values are those of the towns joined to their
    counts, seen from the other side: decided with them, to be offered all the same."""
    proven.towns.holds(code=(1, 2), name=("Centre", "Gare"))
    proven.plots.holds(id=(10, 11, 12), town=(1, 2, 9), owner="xyz")
    _join(proven)
    assert adapter.guesses(proven.project) == [links.reverse(HELD)]
    assert adapter.guessed_between(proven.layers, proven.project) == (links.reverse(HELD),)
    assert links.between(proven.layers, proven.project) == []  # to confirm, as any link guessed
    proven.plots.holds(id=(10, 11, 12, 13), town=(1, 2, 2, 9), owner="xyzt")  # several plots a town: no parent
    adapter.forget()
    assert adapter.guesses(proven.project) == []


def test_the_values_are_compared_as_the_panels_compare_them(proven):
    """Review of 29/12/2026, n° 7: a whole number kept as a real, an empty text, hid links the panels would follow."""
    core = importlib.import_module(_PKG + ".core.modules.facets")
    _form(proven)
    for codes, held, true in (((1, 2, 3), (1.0, 1.0, 2.0, None), True), ((1.0, 2.0, 3.0), (1, 1, 2, None), True),
                              ((1, 2, 3), ("1", "1", "2", ""), True), (("A", "B", "C"), ("A", "A", "B", " "), True),
                              ((1, 2, 3), (1.5, 1.0, 2.0, None), False), ((1, 2, 3), ("01", "01", "02", ""), False)):
        proven.towns.holds(code=codes, name=("Centre", "Gare", "Port"))
        proven.plots.holds(id=(10, 11, 12, 13), town=held, owner="xxyy")
        adapter.forget()
        assert (HELD in adapter.guesses(proven.project)) is adapter.still_holds(HELD, proven.project) is true, held
        column = dict(zip((10, 11, 12, 13), held))
        assert (core.holding(column, codes) == {key for key, value in column.items() if value not in (
            None, "", " ")}) is true


def test_two_codes_the_filter_of_a_file_takes_for_one_are_no_key(proven, monkeypatch):
    """Review of 29/12/2026, n° 10: OGR SQL (a Shapefile) finds « ab » and « AB » equal."""
    proven.towns.holds(code=("ab", "AB", "cd"), name=("Centre", "Gare", "Port"))
    proven.plots.holds(id=(10, 11, 12, 13), town=("ab", "AB", "cd", None), owner="xxyy")
    for says in (lambda: None, lambda: _form(proven)):  # guessed by the values alone, then said
        says()
        monkeypatch.setattr(probe, "folds_case", lambda layer: False)
        adapter.forget()
        assert adapter.guesses(proven.project) == [HELD] and adapter.still_holds(HELD, proven.project)
        monkeypatch.setattr(probe, "folds_case", lambda layer: layer is proven.towns)
        adapter.forget()
        assert adapter.guesses(proven.project) == [] and not adapter.still_holds(HELD, proven.project)
    monkeypatch.setattr(probe, "folds_case", lambda layer: layer is proven.plots)  # the parent alone is to have a key
    adapter.forget()
    assert adapter.guesses(proven.project) == [HELD]


def _of(layer, count):
    """``layer`` of ``count`` features, more than the rows it holds."""
    layer.featureCount = lambda: count


def test_plus_guesses_in_a_file_as_far_as_a_click_reads(proven, monkeypatch):
    """Third review of 29/12/2026, D: 50 towns and 150 000 plots of a Shapefile were offered nothing, for the proof
    that « ab » and « AB » are two stopped at the layers of the map. In a GeoPackage they were."""
    monkeypatch.setattr(probe, "folds_case", lambda layer: layer is proven.towns)
    _of(proven.plots, adapter.MOST_VALUES + 1)
    assert adapter.guesses(proven.project) == [GUESS] and adapter.still_holds(GUESS, proven.project)
    _of(proven.plots, adapter.MAX_STAT_FEATURES + 1)
    assert adapter.guesses(proven.project) == [] and not adapter.still_holds(GUESS, proven.project)


@pytest.mark.parametrize("big, parent", [("plots", False), ("towns", True)])
def test_no_guess_takes_the_place_of_a_link_said_and_too_big_to_be_read(proven, monkeypatch, big, parent):
    """Third review of 29/12/2026, H: not read was taken for false, and what the values alone guessed stood in the
    place of what the form says."""
    _form(proven)
    layer = proven.project.layers[big]
    if not parent:
        _of(layer, adapter.MOST_VALUES + 1)  # read, as a click reads it
        assert adapter.guesses(proven.project) == [HELD] and adapter.still_holds(HELD, proven.project)
    _of(layer, adapter.MAX_STAT_FEATURES + 1)
    read = adapter._guessing(proven.project, lambda: 0.0)
    assert (read.sure, read.cut) == ([], False)  # and no other reading would do better
    monkeypatch.setattr(proven.plots, "rows", [dict(row, town=9) for row in proven.plots.rows])
    del layer.featureCount
    adapter.forget()
    assert adapter.guesses(proven.project) == [GUESS]  # read, and false: the guess may stand


def test_a_key_of_too_many_values_is_neither_proved_nor_refuted(proven, monkeypatch):
    """Third review of 29/12/2026, H: the same for a parent whose values are not read to the end. One that repeats a
    few of them is still no key, however many features it has: its join is tried the other way."""
    _form(proven)
    monkeypatch.setattr(adapter, "MOST_VALUES", 2)
    assert adapter.guesses(proven.project) == []
    monkeypatch.setattr(adapter, "MOST_VALUES", 3)
    adapter.forget()
    assert adapter.guesses(proven.project) == [HELD]
    counts = _Layer("counts", "insee")
    counts.holds(insee=(1, 1, 2, 2, 3))
    proven.project.layers = {"towns": proven.towns, "counts": counts}
    proven.towns.joins = [("counts", "insee", "code")]
    assert adapter.guesses(proven.project) == [Link("towns", "code", "counts", "insee")]


def test_the_agent_asks_for_the_layer_named_and_for_what_no_click_confirms(proven, monkeypatch):
    """Third review of 29/12/2026, B and C: what core/modules/ready_duos.py does of it is read in its own tests."""
    asked = []
    monkeypatch.setattr(ready, "offers", lambda *_args, **more: asked.append((more["named"], more["unconfirmed"])))
    adapter.offers(proven.project, modules=[])
    adapter.offers(proven.project, "towns", modules=[], named=True, unconfirmed=False)
    assert asked == [(False, True), (True, False)]


def test_what_one_reading_finds_too_big_another_still_reads(proven):
    """The map reads smaller layers than « + »: what it leaves is not kept as said."""
    def holds(most):
        proofs = adapter._Proofs(proven.project, lambda: 0.0, 1.0, most)
        return proofs.holds(HELD), proofs.cut
    assert holds(len(proven.plots.rows) - 1) == (None, False) and not adapter._PROVED
    assert holds(len(proven.plots.rows)) == (True, False)


def test_the_proof_reads_the_field_the_form_names(proven):
    """Review of 29/12/2026, n° 11: the first field of the same letters, or of that alias, was read for it."""
    towns = _Layer("towns", "CODE", "code", "name")
    towns.holds(CODE=(1, 2, 3), code=(1, 1, 2), name=("Centre", "Gare", "Port"))
    proven.project.layers["towns"] = towns
    _form(proven)
    proven.plots.holds(id=(10, 11, 12, 13), town=(1, 1, 2, None), owner="xxyy")
    assert links.stated(proven.project.layers.values(), proven.project) == {HELD: links.FORM}
    assert HELD not in adapter.guesses(proven.project) and not adapter.still_holds(HELD, proven.project)
    assert set(towns.read) == {"code"}


def test_a_layer_being_edited_proves_nothing(proven):
    """Review of 29/12/2026, n° 4: a key made to repeat, not saved, was proven unique by the values of before."""
    _form(proven)
    for layer in (proven.towns, proven.plots):
        assert adapter.guesses(proven.project) == [HELD] and adapter.still_holds(HELD, proven.project)
        layer.edited = True
        assert adapter.guesses(proven.project) == [] and not adapter.still_holds(HELD, proven.project)
        assert adapter.guessed_between(proven.layers, proven.project) == ()
        layer.edited = False


def test_a_link_an_edit_repaired_is_offered_at_once(proven):
    """What was read is kept while the data stay: a value saved, or read anew, makes it old whatever the count."""
    _form(proven)
    proven.towns.holds(code=(1, 2, 2), name=("Centre", "Gare", "Port"))
    assert HELD not in adapter.guesses(proven.project)
    proven.towns.holds(code=(1, 2, 3), name=("Centre", "Gare", "Port"))
    probe.forget_keys("towns")
    assert HELD in adapter.guesses(proven.project)


def test_the_map_and_plus_say_the_same_of_an_edit_saved(proven):
    """Third review of 29/12/2026, J."""
    _form(proven)
    for codes, link in (((1, 2, 2), GUESS), ((1, 2, 3), HELD), ((1, 2, 2), GUESS)):
        proven.towns.holds(code=codes, name=("Centre", "Gare", "Port"))
        probe.forget_keys("towns", saved=True)
        assert adapter.guesses(proven.project) == [link]
        assert adapter.guessed_between(proven.layers, proven.project) == (link,)


@pytest.mark.parametrize("changed", ["towns", "plots"])
def test_a_link_a_click_refuses_is_offered_no_more(proven, changed):
    """A value another program changed: no signal says it, and « + » offers what it proved before. The click reads it
    again; its refusal is to forget the proof, or « + » would offer the link once more, to be refused again."""
    _form(proven)
    assert adapter.guesses(proven.project) == [HELD]
    if changed == "towns":
        proven.towns.holds(code=(1, 1, 2), name=("Centre", "Gare", "Port"))
    else:
        proven.plots.holds(id=(10, 11, 12, 13), town=(7, 8, 9, None), owner="xxyy")
    assert adapter.guesses(proven.project) == [HELD] and not adapter.still_holds(HELD, proven.project)
    assert HELD not in adapter.guesses(proven.project)


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_the_time_the_database_takes_is_taken_from_no_form(proven, monkeypatch):
    """Review of 29/12/2026, n° 2: the first reading of the catalogue of a server left none, and the map kept what the
    values alone guessed in the place of what the form says."""
    _form(proven)
    clock, between = _Clock(), links.between

    def slow(layers, project=None):
        clock.now += adapter.BUDGET + 0.1
        return between(layers, project)
    monkeypatch.setattr(links, "between", slow)
    assert adapter.guesses(proven.project, clock=clock) == [HELD]
    assert adapter.guessed_between(proven.layers, proven.project, clock) == (HELD,)


def _slowed(monkeypatch, clock, seconds):
    unique = _Layer.uniqueValues

    def slow(self, index, limit=-1):
        clock.now += seconds
        return unique(self, index, limit)
    monkeypatch.setattr(_Layer, "uniqueValues", slow)


def test_no_guess_takes_the_place_of_a_link_said_and_not_read_yet(proven, monkeypatch):
    _form(proven)
    proven.streets.shows("town", proven.towns)
    clock = _Clock()
    _slowed(monkeypatch, clock, adapter.BUDGET * 0.6)
    assert adapter.guesses(proven.project, clock=clock) == [BY_STREET]  # neither HELD nor GUESS
    assert adapter.guesses(proven.project, clock=clock) == [BY_STREET, HELD]


def test_plus_goes_on_reading_from_one_opening_to_the_next(proven, monkeypatch):
    """Review of 29/12/2026, n° 2: each opening proved the same first lists again, and stopped there."""
    lists = [_Layer(f"a{rank}_list", "code") for rank in range(6)]
    cables = _Layer("b_cables", *(f"kind{rank}" for rank in range(6)))
    cables.holds(**{f"kind{rank}": (1, 2) for rank in range(6)})
    for rank, one in enumerate(lists):
        one.holds(code=(1, 2))
        cables.shows(f"kind{rank}", one)
    _form(proven)
    proven.project.layers = {layer.name: layer for layer in (*lists, cables, *proven.layers)}
    monkeypatch.setattr(ready, "guessed", lambda *_a, **_k: ([], []))
    clock = _Clock()
    _slowed(monkeypatch, clock, 0.2)
    found = [adapter.guesses(proven.project, clock=clock) for _opening in range(3)]
    assert len(found[0]) < len(found[1]) == 7 and found[1] == found[2] and HELD in found[1]
    assert all(one.read == ["code"] for one in lists)  # each once


def test_the_key_several_forms_name_is_read_once(proven):
    """Review of 29/12/2026, n° 2."""
    _form(proven)
    proven.streets.shows("town", proven.towns)
    assert adapter.guesses(proven.project) == [BY_STREET, HELD] and proven.towns.read == ["code"]
    proven.towns.holds(code=(1, 1, 3), name=("Centre", "Gare", "Port"))
    adapter.forget()
    proven.towns.read.clear()
    proven.streets.read.clear()
    assert adapter.guesses(proven.project) == [GUESS]
    assert proven.towns.read.count("code") == 1 and proven.streets.read == []  # one that repeats too


def test_the_fields_a_join_brings_prove_no_link_with_the_layer_joined(proven):
    """A code of two lists, joined: its key repeats, and « codes_id », that the join brings, was guessed to be one."""
    codes = _Layer("codes", "id", "code")
    codes.holds(id=("a", "b", "c", "d"), code=("1", "2", "1", "2"))
    cables = _Layer("cables", "id", "state", _Field("codes_id", origin=JOINED))
    cables.holds(id=(1, 2, 3, 4, 5), state=("1", "2", "1", "2", "1"), codes_id=("a", "b", "a", "b", "a"))
    proven.project.layers.update(codes=codes, cables=cables)
    cables.joins = [("codes", "code", "state")]
    assert links.stated([codes, cables], proven.project) == {Link("codes", "code", "cables", "state"): links.JOIN}
    assert adapter.guesses(proven.project, ["codes", "cables"]) == []
    cables.fields()[2].origin = PROVIDER  # the same values in a field of its own do
    assert adapter.guesses(proven.project, ["codes", "cables"]) == [Link("codes", "id", "cables", "codes_id")]


def test_of_two_layers_the_first_link_that_holds_is_the_one_offered(proven):
    proven.plots.shows("owner", proven.towns, key="code")  # the names of the towns are none of their codes
    _join(proven)
    assert list(links.stated(proven.layers, proven.project).values()) == [links.FORM, links.JOIN]
    assert adapter.guesses(proven.project) == [HELD]
    proven.plots.shows("owner", proven.towns, key="name")
    assert adapter.guesses(proven.project) == [GUESS]  # the form, before the join


def test_a_link_the_project_declares_leaves_no_other_to_offer_between_its_layers(proven):
    _form(proven)
    proven.plots.read.clear()
    proven.project.relations["r"] = _Relation(proven.towns, proven.plots, {"town": "code"})
    assert adapter.guesses(proven.project) == [] and proven.plots.read == []  # nor is any value read for it
    offers = adapter.offers(proven.project, modules=[])
    assert offers and not any(offer.links for offer in offers)


def test_a_layer_filtered_remote_or_empty_proves_nothing(proven):
    _form(proven)
    proven.towns.subset = '"code" < 3'  # a field unique in what a filter leaves may repeat in the layer
    assert adapter.guesses(proven.project) == [] == list(adapter.guessed_between(proven.layers, proven.project))
    proven.towns.subset, proven.towns.remote = "", True
    assert adapter.guesses(proven.project) == [] == list(adapter.guessed_between(proven.layers, proven.project))
    proven.towns.remote, rows, proven.towns.rows = False, proven.towns.rows, []
    assert adapter.guesses(proven.project) == []
    proven.towns.rows = rows
    assert adapter.guesses(proven.project) == [HELD]


def test_the_map_reads_the_values_again_when_a_form_or_a_join_changes(proven):
    assert adapter.guessed_between(proven.layers, proven.project) == (GUESS,)
    _form(proven)
    assert adapter.guessed_between(proven.layers, proven.project) == (HELD,)
    proven.plots.read.clear()
    assert adapter.guessed_between(proven.layers, proven.project) == (HELD,) and proven.plots.read == []
    proven.plots.fields()[1].form = ("TextEdit", {})
    assert adapter.guessed_between(proven.layers, proven.project) == (GUESS,)


def test_a_field_of_lists_breaks_nothing_and_the_time_bounds_the_reading(proven, monkeypatch):
    _both(proven)
    unique = _Layer.uniqueValues

    def listed(self, index, limit=-1):
        if self.fields()[index].said == "town" and self is proven.plots:
            raise TypeError("unhashable type: 'list'")
        return unique(self, index, limit)
    monkeypatch.setattr(_Layer, "uniqueValues", listed)
    assert adapter.guesses(proven.project) == [BY_STREET, GUESS] and not adapter.still_holds(HELD, proven.project)
    monkeypatch.setattr(_Layer, "uniqueValues", unique)
    adapter.forget()
    clock = _Clock()
    _slowed(monkeypatch, clock, adapter.BUDGET * 0.6)
    assert adapter.guesses(proven.project, clock=clock) == [BY_STREET]  # the time is up after the first one


# --- what the agent is told, without a request to a database


@SAYS
def test_the_agent_is_told_the_links_followed_then_those_only_said(world, say):
    say(world)
    said = links.stated(world.layers, world.project)
    assert links.told(world.layers, world.project) == said
    by_owner = Link("towns", "name", "plots", "owner")
    world.project.relations["r"] = _Relation(world.towns, world.plots, {"owner": "name"})
    # What a form says of two layers a relation joins is not offered: it is not told either
    assert links.told(world.layers, world.project) == {
        by_owner: links.RELATION, **{link: origin for link, origin in said.items() if link == BY_STREET}}


def test_the_same_two_fields_said_both_ways_are_told_once(world):
    """Review of 29/12/2026, n° 13: a form and the join the other way round, two layers joined to each other."""
    world.towns.joins = [("plots", "town", "code")]
    _join(world)
    assert links.told(world.layers, world.project) == {HELD: links.JOIN}
    _form(world)
    world.plots.joins = []
    assert links.told(world.layers, world.project) == links.around(world.plots, world.project) == {HELD: links.FORM}


def test_a_relation_of_a_layer_with_itself_is_not_told_as_followed(world):
    """Review of 29/12/2026, n° 13: the panels follow none (core/modules/facets.py)."""
    core = importlib.import_module(_PKG + ".core.modules.facets")
    world.project.relations["r"] = _Relation(world.plots, world.plots, {"owner": "id"})
    assert links.told(world.layers, world.project) == links.around(world.plots, world.project) == {}
    link = Link("plots", "id", "plots", "owner")
    assert core.Facets({"plots": frozenset((1,))}, [link], lambda *_a: {}, [], "plots").links == ()


def test_the_agent_asks_no_catalogue_of_a_database(world):
    """Review of 28/12/2026, n° 5: a request for each set of layers, while the user waits for the answer."""
    world.keys.append(_Relation(world.towns, world.plots, {"town": "code"}))
    world.streets.shows("town", world.towns)
    added = _Layer("result", "id")

    def agent():
        world.asked.clear()
        found = links.told(world.layers, world.project)
        assert links.around(world.plots, world.project) == {
            link: origin for link, origin in found.items() if "plots" in (link.parent, link.child)}
        world.project.layers["result"] = added
        assert links.told([*world.layers, added], world.project) == found  # a layer added, then taken away
        del world.project.layers["result"]
        links.told(world.layers[:2], world.project)
        assert world.asked == []
        return found
    assert agent() == {BY_STREET: links.FORM}
    links.between(world.layers, world.project)  # a panel, « + » or the map of the relations read them
    assert len(world.asked) == 1
    assert agent() == {HELD: links.DATABASE, BY_STREET: links.FORM}
    assert links.told(world.layers[1:], world.project) == {}  # of the layers there only
    links.between([*world.layers, added], world.project)
    assert len(world.asked) == 1 and agent()[HELD] == links.DATABASE
    links.forget()  # another project: its layers may bear the same ids
    assert agent() == {BY_STREET: links.FORM}


def test_the_links_around_a_layer_are_its_own_with_every_layer_that_can_be_read(world):
    _both(world)
    assert links.around(world.towns, world.project) == {HELD: links.FORM, BY_STREET: links.JOIN}
    assert links.around(world.streets, world.project) == {BY_STREET: links.JOIN}
    world.streets.valid = False
    world.project.layers["raster"] = object()
    assert links.around(world.towns, world.project) == {HELD: links.FORM}


# --- the field the forms name the features of a layer by


def test_the_forms_of_the_other_layers_say_what_names_the_features_of_one(world):
    assert links.labels(world.project) == {}
    world.plots.shows("town", world.towns, Value="label")
    assert links.labels(world.project) == {"towns": "label"}
    world.streets.shows("town", world.towns)  # one form each: the first by its name, whatever the order of the layers
    world.project.layers = dict(reversed(list(world.project.layers.items())))
    assert links.labels(world.project) == {"towns": "label"}
    world.plots.shows("owner", world.towns, AllowMulti=True)  # no link, but a name all the same: most of them
    assert links.labels(world.project) == {"towns": "name"}


def test_a_layer_found_by_its_name_is_named_by_its_forms_too(world):
    """Review of 29/12/2026, n° 13: its link was found again, not the field that names its features."""
    world.project.called = {"towns": "Communes"}
    world.plots.shows("town", "communes_of_yesterday", LayerName="Communes", Value="label")
    assert links.stated(world.layers, world.project) == {HELD: links.FORM}
    assert links.labels(world.project) == {"towns": "label"}
    world.project.called["streets"] = "Communes"  # which of the two, nothing says
    assert not {"towns", "streets"} & set(links.labels(world.project))


def test_a_form_that_shows_the_key_names_nothing(world):
    world.plots.shows("town", world.towns, Value="code")
    world.streets.shows("town", world.towns, Value=None)
    world.plots.shows("owner", world.towns, Value=_Null())
    world.project.layers["raster"] = object()
    assert links.labels(world.project) == {}
