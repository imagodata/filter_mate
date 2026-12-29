# -*- coding: utf-8 -*-
"""What a field is worth, read from a layer (adapters/modules/project_profile.py, 18/12/2026).

The photos of 7 places of tourism out of 236 were charted « (empty) 25 », the type of OpenStreetMap object and the
other tags filled the card: the share of features without a value was never read, "" and blanks were values. The
module is loaded as in test_layout_edit_guards; the layers are small stand-ins.
"""
import importlib
import types
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

project_profile = importlib.import_module(_PKG + ".adapters.modules.project_profile")
profile = importlib.import_module(_PKG + ".core.modules.profile")

MAPS = "https://www.google.com/maps/search/?api=1&query={}"
TAGS = '"cuisine"=>"pizza","opening_hours"=>"Mo-Su 11:00-23:00"'


class Fields(list):
    def lookupField(self, name):  # noqa: N802 - QGIS
        return next((index for index, field in enumerate(self) if field.name() == name), -1)

    def count(self):  # QGIS
        return len(self)


class Layer:
    """``rows``: the attributes of each feature, in the order of ``names``; ``subset``: its filter; ``read``: the
    fields whose values were read."""

    def __init__(self, names, rows, name="Tourisme", count=None):
        self._fields = Fields(types.SimpleNamespace(name=lambda name=name_: name, type=lambda: 10) for name_ in names)
        self._rows, self._name, self._count = rows, name, count
        self.subset, self.read, self.editable = "", [], False

    def isEditable(self):  # noqa: N802 - QGIS
        return self.editable

    def id(self):
        return "tourisme_1"

    def isValid(self):  # noqa: N802 - QGIS
        return True

    def subsetString(self):  # noqa: N802 - QGIS
        return self.subset

    def featureCount(self):  # noqa: N802 - QGIS
        return len(self._rows) if self._count is None else self._count

    def fields(self):
        return self._fields

    def name(self):
        return self._name

    def uniqueValues(self, index, limit):  # noqa: N802 - QGIS
        self.read.append(self._fields[index].name())
        return list(dict.fromkeys(row[index] for row in self._rows))[:limit]

    def getFeatures(self, _request):  # noqa: N802 - QGIS
        return (types.SimpleNamespace(attributes=lambda row=row: list(row)) for row in self._rows)


def test_blanks_are_no_value_and_web_addresses_and_tags_are_told():
    layer = Layer(["photo", "search", "tags"],
                  [(f"https://a.org/{n}.jpg" if n < 7 else ("" if n % 2 else "  "), MAPS.format(n), TAGS)
                   for n in range(236)])
    photo, search, tags = (dict(name=name, kind=profile.TEXT) for name in ("photo", "search", "tags"))
    for index, field in enumerate((photo, search, tags)):
        project_profile._read_values(layer, index, field)
    assert photo["distinct"] == 7 and photo["link"] and not photo["blob"]  # "" and "  " are not two values
    assert search["link"] and not search["blob"] and search["distinct"] == 236
    assert tags["blob"] and not tags["link"] and tags["distinct"] == 1


def test_the_share_of_features_without_a_value_is_read_in_one_pass(monkeypatch):
    monkeypatch.setattr(project_profile, "QgsFeatureRequest", MagicMock())  # the stand-in of QGIS is the class itself
    layer = Layer(["name", "photo"], [("Fort", "https://a.org/1.jpg" if n < 7 else ("" if n % 2 else None))
                                      for n in range(236)])
    facts = dict(fields=[dict(name="name"), dict(name="photo"), dict(name="gone")])
    project_profile._read_empties(layer, facts, deadline=10.0, clock=lambda: 0.0)
    assert facts["fields"][0]["null_share"] == 0.0
    assert facts["fields"][1]["null_share"] == pytest.approx(229 / 236)
    assert "null_share" not in facts["fields"][2]  # a field the layer does not have: nothing told
    late = dict(fields=[dict(name="name")])
    assert not project_profile._read_empties(layer, late, deadline=10.0, clock=lambda: 11.0)
    assert "null_share" not in late["fields"][0]  # the time is up: nothing, rather than a part
    # The first features only: a big layer leaves its time to the next layers
    request = project_profile.QgsFeatureRequest.return_value.setFlags.return_value.setSubsetOfAttributes.return_value
    request.setLimit.assert_called_with(project_profile.EMPTIES_SAMPLE)


def _facts(layer, _project, _protected, late):
    """What ``project_profile._facts`` tells of a layer of texts, without QGIS."""
    assert not late
    return dict(layer_id=layer.id(), name=layer.name(), geometry=profile.POINT, feature_count=layer.featureCount(),
                extent=None, span=None, filtered=bool(layer.subsetString()), remote=False, protected=False, key="",
                key_numeric=True, declared=[],
                fields=[dict(name=item.name(), kind=profile.TEXT, alias="") for item in layer.fields()])


@pytest.fixture
def read_here(monkeypatch):
    """The fields of the stand-in layers read as those of QGIS, none kept from another test."""
    monkeypatch.setattr(project_profile, "QgsFeatureRequest", MagicMock())
    monkeypatch.setattr(project_profile, "QgsVectorLayer", Layer)
    monkeypatch.setattr(project_profile, "_facts", _facts)
    monkeypatch.setattr(project_profile, "_READ", {})
    monkeypatch.setattr(duos.links, "labels", lambda _project: {})  # what the forms of the project say


class MapsLayer(Layer):
    """A layer whose ``props`` holds a map for each feature (json, hstore, an array): QGIS hands the distinct values
    as a Python set, and a dict or a list is no element of one (seen 21/12/2026, QGIS 3.44 and 4)."""

    def uniqueValues(self, index, limit):  # noqa: N802 - QGIS
        if self._fields[index].name() == "props":
            try:
                {dict(a=1)}
            except TypeError as cause:
                raise SystemError("<built-in method uniqueValues of QgsVectorLayer object> returned a result with "
                                  "an exception set") from cause
        return super().uniqueValues(index, limit)


def test_a_field_of_maps_is_technical_and_the_other_fields_are_read():
    layer = MapsLayer(["name", "props", "kind"], [(f"Fort {n}", dict(a=n), "fort" if n % 2 else "tower")
                                                  for n in range(40)])
    name, props, kind = (dict(name=name, kind=found) for name, found in (
        ("name", profile.TEXT), ("props", profile.OTHER), ("kind", profile.TEXT)))
    for index, field in enumerate((name, props, kind)):
        project_profile._read_values(layer, index, field)
    assert name["distinct"] == 40 and kind["distinct"] == 2  # the field after it is read too
    assert props["blob"] and "distinct" not in props and "values" not in props
    assert project_profile._field(props, dict(key="", declared=[], feature_count=40)).technical


def test_the_fields_of_a_layer_with_a_field_of_maps_are_told(read_here):
    layer = MapsLayer(["name", "props"], [(f"Fort {n % 4}", dict(a=n)) for n in range(40)])
    read = project_profile._read_fields(layer, project=object(), clock=lambda: 0.0)
    assert [(field.name, field.technical, field.distinct) for field in read.fields] == [
        ("name", False, 4), ("props", True, None)]
    assert project_profile.layer_flaws(layer, project=object(), clock=lambda: 0.0) == {"props": profile.TECHNICAL}


TOURISM = profile.LayerProfile("tourisme_1", "Tourisme", profile.POINT, 236, fields=(
    profile.FieldProfile("fid", profile.INTEGER, distinct=236, technical=True),
    profile.FieldProfile("osm_type", profile.TEXT, distinct=3, technical=True),
    profile.FieldProfile("name", profile.TEXT, distinct=136, null_share=0.4),
    profile.FieldProfile("tourism", profile.TEXT, distinct=10, null_share=0.5),
    profile.FieldProfile("stars", profile.INTEGER, distinct=5, minimum=1, maximum=5, null_share=0.8),
    profile.FieldProfile("photo", profile.TEXT, distinct=7, link=True, null_share=229 / 236),
    profile.FieldProfile("google_search", profile.TEXT, distinct=236, link=True, null_share=0.0),
    profile.FieldProfile("country", profile.TEXT, distinct=1, null_share=0.0),
    profile.FieldProfile("description", profile.TEXT)))  # not read in time


def test_only_a_technical_field_or_addresses_as_names_are_refused_to_the_agent(monkeypatch):
    layer = Layer([field.name for field in TOURISM.fields], [], name="Tourisme")
    monkeypatch.setattr(project_profile, "_read_fields", lambda layer, project=None: TOURISM)
    refusal, note = project_profile.field_refusal, project_profile.field_note
    assert refusal(layer, "values", "osm_type") == (
        "'osm_type' of 'Tourisme' is a technical field (an identifier, or keys and values for software): no values "
        "on it. Fields worth one: name, tourism, stars.")  # read, and of a kind the widget takes
    assert refusal(layer, "range", "fid").endswith("Fields worth one: stars.")
    assert refusal(layer, "results", "fid").endswith("Fields worth one: name, tourism.")
    assert "record" in refusal(layer, "chart", "google_search")  # where it goes
    assert refusal(layer, "values", "google_search") == "" == note(layer, "values", "google_search")
    # Empty for most features, or of one value: made as the agent asks, and said
    assert refusal(layer, "chart", "photo") == ""
    assert note(layer, "chart", "photo") == ("'photo' of 'Tourisme' is empty for most features (NULL, blank): the "
                                             "chart is made as asked; tell the user.")
    assert refusal(layer, "values", "country") == "" and "one value" in note(layer, "values", "country")
    assert refusal(layer, "chart", "tourism") == "" == note(layer, "chart", "tourism")
    assert refusal(layer, "stat", "fid") == ""  # a count reads no field


def test_a_field_that_cannot_be_told_refuses_nothing(monkeypatch):
    def failing(_layer, project=None):
        raise RuntimeError("the layer was deleted")
    monkeypatch.setattr(project_profile, "_read_fields", failing)
    layer = Layer(["fid"], [])
    assert project_profile.field_refusal(layer, "chart", "fid") == "" == project_profile.field_note(
        layer, "chart", "fid")


def test_the_fields_of_a_layer_are_read_once_until_it_changes(read_here):
    """describe_layer then each create_widget of a turn: one reading of the layer, again once its filter changed."""
    layer = Layer(["fid", "tourism", "photo"], [(n, "museum", None) for n in range(40)])
    found = project_profile.layer_flaws(layer, project=MagicMock())
    assert found == {"fid": profile.TECHNICAL, "tourism": profile.CONSTANT, "photo": profile.EMPTY}
    assert layer.read == ["fid", "tourism", "photo"]
    assert project_profile.layer_flaws(layer, project=MagicMock()) == found and len(layer.read) == 3
    layer.subset = "\"tourism\" = 'museum'"
    # Filtered, the layer is read again, and one value or none says nothing of a field there
    assert project_profile.layer_flaws(layer, project=MagicMock()) == {"fid": profile.TECHNICAL}
    assert len(layer.read) == 6


def test_a_layer_read_in_part_is_read_again(read_here):
    layer = Layer(["fid", "tourism"], [(n, "museum") for n in range(40)])
    ticks = iter([0.0, 0.0, 10.0])  # the time is up after the first field
    project_profile.layer_flaws(layer, project=MagicMock(), clock=lambda: next(ticks, 10.0))
    assert layer.read == ["fid"]
    project_profile.layer_flaws(layer, project=MagicMock())
    assert layer.read == ["fid", "fid", "tourism"]


def test_a_layer_too_big_to_read_has_its_technical_fields_told_by_their_names(read_here):
    layer = Layer(["fid", "osm_id", "commune_id", "name"], [], count=project_profile.FLAW_FEATURES + 1)
    assert project_profile.layer_flaws(layer, project=MagicMock()) == {"fid": profile.TECHNICAL,
                                                                       "osm_id": profile.TECHNICAL}
    assert layer.read == []  # commune_id may link the layer to the communes: nothing read says it is an identifier


# --- the fields worth a widget (``layer_told``, 26/12/2026) -------------------------------------------------------

duos = importlib.import_module(_PKG + ".adapters.modules.ready_duos")


def _forts(count=40):
    return Layer(["name", "kind", "state", "country"],
                 [(f"Fort {n}", ("fort", "tower", "gate", "wall")[n % 4], "open" if n % 2 else "closed", "France")
                  for n in range(count)])


def test_the_fields_worth_a_widget_are_read_with_its_flaws_in_one_reading(read_here):
    """describe_layer tells both (``avoid``, ``widget_fields``): the layer is read once for the two."""
    layer = _forts()
    assert duos.layer_told(layer, project=object()) == (
        {"country": profile.CONSTANT}, dict(name="name", categories={"kind": 4, "state": 2}))
    read = list(layer.read)
    assert project_profile.layer_flaws(layer, project=object()) == {"country": profile.CONSTANT}
    assert duos.layer_fits(layer, project=object()) == dict(name="name", categories={"kind": 4, "state": 2})
    assert layer.read == read  # the reading kept: nothing read again
    assert duos.layer_told(object()) == ({}, {}) and duos.layer_fits(object()) == {}  # what is no vector layer


def test_the_field_the_forms_of_the_project_name_a_layer_by_is_the_one_told(read_here, monkeypatch):
    """28/12/2026: a form of another layer lists the forts by their number, a name nothing here would guess."""
    layer = Layer(["name", "number"], [(f"Fort {n}", f"F{n:03}") for n in range(40)])
    assert duos.layer_told(layer, project="project")[1]["name"] == "name"
    monkeypatch.setattr(duos.links, "labels", lambda project: {layer.id(): "number"} if project == "project" else {})
    assert duos.layer_told(layer, project="project")[1]["name"] == "number"


def test_a_layer_not_read_whole_is_told_no_field_worth_a_widget(read_here, monkeypatch):
    """Review of 26/12/2026: a web service, a layer too big and one the time ran out on were told with a name or a
    date alone, as if they had neither a category nor a number; and a panel takes no row of a web service."""
    late = _forts()
    ticks = iter([0.0, 0.0, 10.0])  # the time is up after the first field
    flaws, fits = duos.layer_told(late, project=object(), clock=lambda: next(ticks, 10.0))
    assert fits == {} and late.read == ["name"]  # read once, not once for the flaws and once for the fields
    big = Layer(["fid", "name", "kind"], [], count=project_profile.FLAW_FEATURES + 1)
    assert duos.layer_told(big, project=object()) == ({"fid": profile.TECHNICAL}, {})
    monkeypatch.setattr(project_profile, "_facts", lambda *args, **more: dict(_facts(*args, **more), remote=True))
    assert duos.layer_told(_forts(), project=object())[1] == {}


def test_the_fields_of_a_filtered_layer_are_told_as_those_the_filter_left(read_here):
    """Review of 26/12/2026: under « kind = 'fort' » the kind has one value and is worth nothing; said of the layer
    without a word, the model would take it for a layer with no category."""
    layer = _forts()
    assert "read" not in duos.layer_fits(layer, project=object())
    layer.subset = "\"state\" = 'open'"
    layer._rows = [row for row in layer._rows if row[2] == "open"]
    assert duos.layer_fits(layer, project=object()) == dict(
        name="name", categories={"kind": 2}, read=duos.OF_THE_FILTERED,
        name_doubt="not proven unique: only the filtered features were read")


def test_a_field_renamed_or_a_layer_edited_is_read_again(read_here):
    """Review of 26/12/2026: the reading was kept by the count of the fields; a field renamed was told under its old
    name, which create_widget refuses. And the values typed during an edit have the same count of features."""
    layer = _forts()
    duos.layer_fits(layer, project=object())
    layer._fields[1] = types.SimpleNamespace(name=lambda: "category", type=lambda: 10)
    assert duos.layer_fits(layer, project=object())["categories"] == {"category": 4, "state": 2}
    read = len(layer.read)
    layer.editable = True
    duos.layer_fits(layer, project=object())
    assert len(layer.read) == read + 4  # read again while it is edited...
    layer.editable = False
    duos.layer_fits(layer, project=object())
    assert len(layer.read) == read + 8  # ... and once more after: what was read before the edit is not kept


def test_a_reading_is_forgotten_when_the_data_of_its_layer_changes(read_here, monkeypatch):
    monkeypatch.setattr(project_profile, "_WATCHED", set())
    layer = _forts()
    heard = []
    layer.dataChanged = layer.editingStopped = types.SimpleNamespace(connect=heard.append)
    duos.layer_fits(layer, project=object())
    duos.layer_fits(layer, project=object())
    assert len(heard) == 2 and len(layer.read) == 4  # watched once, read once
    heard[0]()
    duos.layer_fits(layer, project=object())
    assert len(layer.read) == 8


def test_an_hour_alone_is_no_date_of_a_period():
    """Review of 26/12/2026: a period on a field of hours is refused by create_widget (``holds_days``)."""
    from qgis.PyQt.QtCore import QMetaType

    def kind(which):
        return project_profile._kind(types.SimpleNamespace(type=lambda: which, isNumeric=lambda: False,
                                                           isDateOrTime=lambda: True))
    assert kind(QMetaType.Type.QTime) == profile.OTHER
    assert kind(QMetaType.Type.QDate) == kind(QMetaType.Type.QDateTime) == profile.DATE


def test_another_project_forgets_what_was_read_and_watched(read_here, monkeypatch):
    """Review of 26/12/2026: a .qgz keeps the ids of its layers; opened again, its layers are others, which nothing
    watched, and the values of the last reading were told."""
    monkeypatch.setattr(project_profile, "_WATCHED", set())
    layer = _forts()
    heard = []
    layer.dataChanged = layer.editingStopped = types.SimpleNamespace(connect=heard.append)
    duos.layer_fits(layer, project=object())
    duos.forget()
    duos.layer_fits(layer, project=object())
    assert len(layer.read) == 8 and len(heard) == 4  # read again, and watched again


def test_a_layer_removed_is_forgotten_and_watched_again_once_added(read_here, monkeypatch):
    monkeypatch.setattr(project_profile, "_WATCHED", set())
    layer = _forts()
    heard, removed = [], []
    layer.dataChanged = layer.editingStopped = types.SimpleNamespace(connect=heard.append)
    layer.willBeDeleted = types.SimpleNamespace(connect=removed.append)
    duos.layer_fits(layer, project=object())
    removed[0]()
    duos.layer_fits(layer, project=object())
    assert len(layer.read) == 8 and len(heard) == 4


def _made(monkeypatch, layer):
    store = importlib.import_module(_PKG + ".adapters.modules.store")
    monkeypatch.setattr(store, "layer_of", lambda row, project=None: layer)
    return dict(kind="chart", layer_id="L", field="use", mode="categories", shape="pie")


def _uses():
    return Layer(["name", "use", "postcode"], [(f"Site {n}", f"use {n % 14}", 83000 + n % 9) for n in range(140)])


@pytest.mark.parametrize("edited", [False, True])
def test_a_widget_made_is_told_whether_it_suits_its_field_in_one_reading(read_here, monkeypatch, edited):
    """27/12/2026: the values of a field were read first in one of the five discussions that made a pie. Its review:
    a layer being edited, whose reading is not kept, was read once for the flaw and once for the fit."""
    layer = _uses()
    layer.editable = edited
    pie = _made(monkeypatch, layer)
    read = project_profile.widget_reading(pie, project=object())
    once = list(layer.read)
    assert once and project_profile.widget_note(pie, project=object(), read=read) == ""
    said = project_profile.widget_fit(pie, read)
    assert "'use' has 14 values" in said and "shape bars" in said
    assert layer.read == once
    assert project_profile.widget_fit(dict(pie, shape="bars"), read) == ""


def test_nothing_is_read_for_a_figure(read_here, monkeypatch):
    layer = _uses()
    _made(monkeypatch, layer)
    monkeypatch.setattr(project_profile, "_kind", lambda field: profile.INTEGER)
    total = dict(kind="stat", layer_id="L", field="postcode", aggregate="sum")
    assert "reads as a code" in project_profile.widget_fit(total, project_profile.widget_reading(total))
    assert project_profile.widget_reading(dict(total, field="", aggregate="count")) is None
    assert layer.read == []


def test_a_widget_whose_layer_cannot_be_read_is_told_nothing(monkeypatch):
    store = importlib.import_module(_PKG + ".adapters.modules.store")

    def gone(row, project=None):
        raise RuntimeError("wrapped C/C++ object has been deleted")

    monkeypatch.setattr(store, "layer_of", gone)
    pie = dict(kind="chart", field="use", mode="categories", shape="pie")
    assert project_profile.widget_reading(pie) is None
    assert project_profile.widget_fit(pie, None) == ""


def test_a_layer_changed_outside_qgis_is_read_again_after_five_minutes(read_here):
    """A table modified by another program with as many features tells QGIS nothing: the reading gets old."""
    layer = Layer(["tourism"], [(n, ) for n in range(40)])
    ticks = [0.0]
    for now, reads in ((0.0, 1), (299.0, 1), (301.0, 2), (302.0, 2)):
        ticks[0] = now
        project_profile._read_fields(layer, project=object(), clock=lambda: ticks[0])
        assert len(layer.read) == reads, now


@pytest.mark.parametrize("provider, file, source, wal", [
    ("ogr", "forts.gpkg", "{}|layername=forts", ""), ("ogr", "forts.gpkg", "{}|layername=forts", "-wal"),
    ("ogr", "forts.dbf", "{folder}/forts.shp", ""), ("ogr", "FORTS.DBF", "{folder}/FORTS.SHP", ""),
    ("ogr", "forts.dbf", "{folder}/forts.SHP", ""), ("ogr", "forts.dat", "{folder}/forts.tab", ""),
    ("ogr", "forts.mid", "{folder}/forts.mif", ""),
    ("spatialite", "forts.sqlite", "{}", "")])
def test_a_file_written_outside_qgis_is_read_again_at_once(read_here, monkeypatch, tmp_path, provider, file, source, wal):
    """29/12/2026: a script that changes the values of a GeoPackage was not seen for five minutes."""
    monkeypatch.setattr(project_profile, "QgsDataSourceUri", lambda text: types.SimpleNamespace(database=lambda: text))
    held = tmp_path / file
    held.write_bytes(b"before")
    layer = Layer(["tourism"], [(n, ) for n in range(40)])
    layer.providerType, layer.source = lambda: provider, lambda: source.format(held, folder=tmp_path)

    def reads():
        project_profile._read_fields(layer, project=object(), clock=lambda: 0.0)
        return len(layer.read)
    assert (reads(), reads()) == (1, 1)
    (tmp_path / (file + "-wal")).write_bytes(b"")  # one that reads a GeoPackage may make an empty log
    assert reads() == 1
    (tmp_path / (file + wal)).write_bytes(b"and after")
    assert (reads(), reads()) == (2, 2)


@pytest.mark.parametrize("provider, source", [
    ("postgres", "dbname='gis' table=\"forts\""), ("memory", "Point?crs=EPSG:2154"),
    ("ogr", "/vsizip/forts.zip/forts.shp"), ("ogr", "")])
def test_what_no_local_file_dates_waits_for_the_five_minutes(read_here, provider, source):
    layer = Layer(["tourism"], [(n, ) for n in range(40)])
    layer.providerType, layer.source = lambda: provider, lambda: source
    assert project_profile._state(layer)[-1] is None


@pytest.mark.parametrize("provider, late", [("postgres", True), ("spatialite", False), ("ogr", False)])
def test_the_fields_of_a_layer_of_a_server_say_that_they_may_be_late(read_here, monkeypatch, provider, late):
    monkeypatch.setattr(project_profile, "QgsDataSourceUri", lambda text: types.SimpleNamespace(database=lambda: text))
    layer = _forts()
    layer.providerType, layer.source = lambda: provider, lambda: ""
    fits = duos.layer_told(layer, project=object())[1]
    assert fits and (duos.MAY_BE_LATE in fits.get("read", "")) is late


@pytest.mark.parametrize("provider", ["hana", "oracle"])
def test_a_database_layer_with_only_fields_to_avoid_says_that_they_may_be_late(read_here, provider):
    layer = Layer(["fid"], [(n, ) for n in range(40)])
    layer.providerType = lambda: provider
    flaws, fits = duos.layer_told(layer, project=object())
    assert flaws and fits == {"read": duos.MAY_BE_LATE}


def test_the_links_guessed_between_layers_are_read_again_after_five_minutes(monkeypatch):
    read = []
    monkeypatch.setattr(duos, "_GUESSED", {})
    monkeypatch.setattr(duos, "_state", lambda layer: layer.id())
    monkeypatch.setattr(duos, "_readable", lambda layer: True)
    monkeypatch.setattr(duos, "_guessing", lambda *args, **kwargs: types.SimpleNamespace(
        sure=read.append(1) or (), cut=False, reached=frozenset()))
    layers = [Layer([], [], name="A"), Layer([], [], name="B")]
    ticks = [0.0]
    for now, reads in ((0.0, 1), (299.0, 1), (301.0, 2), (302.0, 2)):
        ticks[0] = now
        duos.guessed_between(layers, project=object(), clock=lambda: ticks[0])
        assert len(read) == reads, now
    assert duos.next_retry(clock=lambda: ticks[0]) is None


# --- a name in doubt, and what a filter alone changes (28/12/2026) ------------------------------------------------


def _doubt(layer):
    return duos.layer_fits(layer, project=object()).get("name_doubt", "")


def test_a_name_each_feature_has_its_own_of_says_nothing_more(read_here):
    assert "name_doubt" not in duos.layer_fits(_forts(), project=object())


def test_a_name_that_repeats_or_is_missing_says_how_many_values_for_how_many_features(read_here):
    streets = Layer(["name", "kind"], [(f"Street {n % 300}", ("a", "b")[n % 2]) for n in range(1000)])
    assert duos.layer_fits(streets, project=object())["name"] == "name"
    assert _doubt(streets).startswith("300 values for 1000 features")
    project_profile.forget()
    blank = Layer(["name", "kind"], [(f"Fort {n}" if n else "", ("a", "b")[n % 2]) for n in range(40)])
    assert _doubt(blank).startswith("39 values for 40 features")


def test_a_name_of_a_layer_read_in_part_is_not_proven(read_here):
    """More values than are read (``MAX_ZONE_FEATURES``), a filter, or a count that is a guess."""
    many = Layer(["name"], [(f"Item {n}",) for n in range(profile.MAX_ZONE_FEATURES + 100)])
    assert _doubt(many).startswith("not proven") and str(profile.MAX_ZONE_FEATURES) in _doubt(many)
    project_profile.forget()
    filtered = _forts()
    filtered.subset = "\"state\" = 'open'"
    assert _doubt(filtered).startswith("not proven") and "filtered" in _doubt(filtered)
    project_profile.forget()
    assert _doubt(Layer(["name"], [(f"Fort {n}",) for n in range(40)], count=30)).startswith("not proven")


def test_a_filter_alone_forgets_the_reading(read_here):
    """Same features counted, same fields: the filter alone says the reading is that of another set."""
    layer = _forts()
    duos.layer_fits(layer, project=object())
    read = len(layer.read)
    layer.subset = "\"name\" LIKE 'Fort%'"
    duos.layer_fits(layer, project=object())
    assert len(layer.read) == 2 * read


def test_an_estimated_count_of_a_database_is_said_to_be_guessed(monkeypatch):
    class Uri:
        def __init__(self, source):
            self.source = source

        def useEstimatedMetadata(self):  # noqa: N802 - QGIS
            return "estimatedmetadata=true" in self.source

    monkeypatch.setattr(project_profile, "QgsDataSourceUri", Uri, raising=False)
    layer = types.SimpleNamespace(providerType=lambda: "postgres", source=lambda: "estimatedmetadata=true")
    assert project_profile._count_guessed(layer)
    layer.source = lambda: "dbname=x"
    assert not project_profile._count_guessed(layer)
    layer.providerType, layer.source = (lambda: "ogr"), (lambda: "estimatedmetadata=true")
    assert not project_profile._count_guessed(layer)
