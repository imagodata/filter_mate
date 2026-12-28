# -*- coding: utf-8 -*-
"""The links the forms and the joins of the layers say (adapters/modules/links.py), 28/12/2026.

Many projects declare no relation, but show a field as « Value relation » or join a table: the panels followed neither.
A link followed by mistake filters the wrong features without a word: what a form or a join does not prove is left
aside. QGIS stays mocked by the root conftest; the layers are stand-ins (tests/qgis_headless/check_stated_links.py
reads real ones, and counts the features kept).
"""
import importlib
import types

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

links = importlib.import_module(_PKG + ".adapters.modules.links")
Link = links.Link
PROVIDER, JOINED, VIRTUAL = 1, 2, 4  # QgsFields.FieldOrigin


class _Field:
    def __init__(self, name, alias="", day=False, origin=PROVIDER):
        self.said, self.alias, self.day, self.origin, self.form = name, alias, day, origin, ("TextEdit", {})

    def name(self):
        return self.said

    def isDateOrTime(self):  # noqa: N802 - QGIS name
        return self.day

    def editorWidgetSetup(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(type=lambda: self.form[0], config=lambda: dict(self.form[1]))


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
    def __init__(self, name, *fields, key=()):
        self.name, self.key, self.joins, self.valid = name, list(key), [], True
        self._fields = _Fields(field if isinstance(field, _Field) else _Field(field) for field in fields)

    def id(self):
        return self.name

    def isValid(self):  # noqa: N802 - QGIS name
        return self.valid

    def fields(self):
        return self._fields

    def primaryKeyAttributes(self):  # noqa: N802 - QGIS name
        return self.key

    def vectorJoins(self):  # noqa: N802 - QGIS name
        return [types.SimpleNamespace(joinLayerId=lambda one=one: one[0], joinFieldName=lambda one=one: one[1],
                                      targetFieldName=lambda one=one: one[2]) for one in self.joins]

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
    def __init__(self, *layers):
        self.layers, self.relations = {layer.name: layer for layer in layers}, {}

    def mapLayers(self):  # noqa: N802 - QGIS name
        return self.layers

    def relationManager(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(relations=lambda: self.relations)


@pytest.fixture
def world(monkeypatch):
    """Towns, plots that hold the code of their town, streets: a project that declares nothing."""
    found = types.SimpleNamespace(keys=[], asked=[])

    def discovered(_existing, layers):
        found.asked.append([layer.name for layer in layers])
        return list(found.keys)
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


def test_the_form_of_a_field_links_it_to_the_key_it_names(world):
    assert links.between(world.layers, world.project) == []
    world.plots.shows("town", world.towns)
    assert links.origins(world.layers, world.project) == {HELD: links.FORM}
    assert links.between(world.layers, world.project) == links.between(world.layers[::-1], world.project) == [HELD]
    assert links.declared(world.project) == []  # no relation is written: ``add_links`` can still write it


@pytest.mark.parametrize("field, config", [
    ("town", {"AllowMulti": True}), ("town", {"AllowMulti": "1"}), ("town", {"AllowMulti": "true"}),  # a list of keys
    ("town", {"key": 'upper("code")'}), ("town", {"key": "gone"}), ("town", {"key": ""}),
    ("town", {"key": "insee"}),  # the alias of another field
    ("town", {"key": "since"}), ("day", {}),  # a date is not written as a key
    ("town", {"key": "up"}), ("made", {}), ("stats_code", {}),  # a filter cannot name a field its source does not hold
    ("town", {"parent": "gone_layer"}), ("town", {"parent": ""}), ("town", {"parent": "plots", "key": "id"}),
    ("town", {"FilterExpression": "\"kind\" = 'town'"}),  # « 1 » of one list is not « 1 » of another
])
def test_a_form_that_does_not_prove_a_link_says_none(world, field, config):
    world.plots.shows(field, config.pop("parent", world.towns), **config)
    assert links.between(world.layers, world.project) == []


@pytest.mark.parametrize("config", [
    {"AllowMulti": "false"}, {"AllowMulti": "0"}, {"AllowMulti": None}, {"FilterExpression": None},
    {"FilterExpression": "NULL"}, {"FilterExpression": "  "}])
def test_what_a_project_of_an_older_qgis_keeps_as_a_text_is_read_as_such(world, config):
    world.plots.shows("town", world.towns, **config)
    assert links.between(world.layers, world.project) == [HELD]


def test_a_form_that_chooses_among_some_features_is_a_link_by_their_primary_key_only(world):
    world.plots.shows("town", world.towns, FilterExpression="\"dep\" = current_value('dep')")
    world.towns.key = [0, 1]  # of two fields: the code alone names several towns
    assert links.between(world.layers, world.project) == []
    world.towns.key = [0]
    assert links.between(world.layers, world.project) == [HELD]


def test_a_join_links_its_field_to_that_of_the_layer_joined(world):
    world.plots.joins = [("towns", "code", "town")]
    assert links.origins(world.layers, world.project) == {HELD: links.JOIN}
    world.plots.shows("town", world.towns)  # said by its form too: once
    assert links.origins(world.layers, world.project) == {HELD: links.FORM}


@pytest.mark.parametrize("join", [
    ("labels_moved", "id", "id"),  # the layer QGIS keeps moved labels in is none of the project
    ("towns", "gone", "town"), ("towns", "code", "gone"), ("towns", "since", "day"), ("towns", "code", "made"),
    ("towns", "up", "town"), ("plots", "id", "town")])
def test_a_join_no_filter_can_follow_says_none(world, join):
    world.plots.joins = [join]
    assert links.between(world.layers, world.project) == []


def test_a_relation_of_the_project_comes_first_and_alone_between_its_two_layers(world):
    """One link more between two layers would widen what their panels keep today: a plot of a town, or whose owner
    lives there."""
    world.plots.shows("town", world.towns)
    world.plots.shows("owner", world.towns)
    world.streets.shows("town", world.towns)
    by_street = Link("towns", "code", "streets", "town")
    assert links.between(world.layers, world.project) == [Link("towns", "code", "plots", "town"),
                                                          Link("towns", "code", "plots", "owner"), by_street]
    world.project.relations["r"] = _Relation(world.towns, world.plots, {"town": "code"})
    assert links.origins(world.layers, world.project) == {HELD: links.RELATION, by_street: links.FORM}
    assert links.between(world.layers, world.project)[0] == HELD


@pytest.mark.parametrize("pairs, polymorphic", [({"town": "code", "owner": "name"}, ""), ({"town": "code"}, "several")])
def test_a_relation_no_panel_follows_keeps_the_form_of_a_part_of_it_aside(world, pairs, polymorphic):
    world.plots.shows("town", world.towns)
    relation = _Relation(world.towns, world.plots, pairs, polymorphic)
    world.project.relations["r"] = relation
    assert links.between(world.layers, world.project) == []
    world.project.relations.clear()
    links.forget()
    world.keys.append(relation)  # the same key, in the catalogue of the database
    assert links.between(world.layers, world.project) == []


def test_a_key_of_the_database_comes_before_what_a_form_says(world):
    world.plots.shows("owner", world.towns)
    world.keys.append(_Relation(world.towns, world.plots, {"town": "code"}))
    assert links.origins(world.layers, world.project) == {HELD: links.DATABASE}


def test_two_links_that_go_both_ways_are_two_questions_and_none_is_followed(world):
    """The town of a district, the main town of each district: the towns of the district chosen would be its main one."""
    world.plots.shows("town", world.towns)
    world.towns.shows("name", world.plots, key="id")
    assert links.between(world.layers, world.project) == []


def test_the_same_two_fields_said_from_both_sides_are_one_link(world):
    world.towns.joins = [("plots", "town", "code")]
    world.plots.joins = [("towns", "code", "town")]
    one = links.between(world.layers, world.project)
    assert one == links.between(world.layers[::-1], world.project) and one == [HELD]
    world.plots.joins = []
    assert links.origins(world.layers, world.project) == {Link("plots", "town", "towns", "code"): links.JOIN}
    world.plots.shows("town", world.towns)  # a form knows which side holds the key
    assert links.origins(world.layers, world.project) == {HELD: links.FORM}


def test_the_link_of_two_layers_does_not_depend_on_the_others_asked(world):
    world.plots.shows("town", world.towns)
    world.streets.joins = [("towns", "code", "town")]
    assert links.between([world.plots, world.towns], world.project) == [HELD]
    assert links.between([world.plots, world.streets], world.project) == []
    assert links.between([world.towns], world.project) == []


def test_a_form_is_read_again_and_the_database_is_not(world):
    links.between(world.layers, world.project)
    world.plots.shows("town", world.towns)  # its properties changed: nothing in the project says it
    assert links.between(world.layers, world.project) == [HELD]
    assert world.asked == [["towns", "plots", "streets"]]


def test_a_layer_deleted_meanwhile_hides_the_link_of_no_other(world, monkeypatch):
    world.streets.shows("town", world.towns)
    gone = _Layer("gone")

    def deleted():
        raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
    monkeypatch.setattr(gone, "fields", deleted)
    monkeypatch.setattr(gone, "vectorJoins", deleted)
    assert links.between([gone, *world.layers], world.project) == [Link("towns", "code", "streets", "town")]


def test_the_links_around_a_layer_are_its_own_with_every_layer_that_can_be_read(world, monkeypatch):
    world.plots.shows("town", world.towns)
    world.streets.joins = [("towns", "code", "town")]
    by_street = Link("towns", "code", "streets", "town")
    assert links.around(world.towns, world.project) == {HELD: links.FORM, by_street: links.JOIN}
    assert links.around(world.streets, world.project) == {by_street: links.JOIN}
    world.streets.valid = False
    assert links.around(world.towns, world.project) == {HELD: links.FORM}
    # Its forms and joins with all of them, the databases of the first ones only: a catalogue is a request each
    world.streets.valid = True
    world.asked.clear()
    links.forget()
    monkeypatch.setattr(links, "MOST_ASKED", 2)
    assert links.around(world.streets, world.project) == {by_street: links.JOIN}
    assert world.asked == [["streets", "towns"]]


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


def test_a_form_that_shows_the_key_names_nothing(world):
    world.plots.shows("town", world.towns, Value="code")
    world.streets.shows("town", world.towns, Value=None)
    world.project.layers["raster"] = object()
    assert links.labels(world.project) == {}
