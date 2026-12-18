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


class Layer:
    """``rows``: the attributes of each feature, in the order of ``names``."""

    def __init__(self, names, rows, name="Tourisme"):
        self._fields = Fields(types.SimpleNamespace(name=lambda name=name_: name) for name_ in names)
        self._rows, self._name = rows, name

    def fields(self):
        return self._fields

    def name(self):
        return self._name

    def uniqueValues(self, index, limit):  # noqa: N802 - QGIS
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
    project_profile._read_empties(layer, late, deadline=10.0, clock=lambda: 11.0)
    assert "null_share" not in late["fields"][0]  # the time is up: nothing, rather than a part


def test_a_field_worth_nothing_is_refused_to_the_agent_with_the_fields_worth_one(monkeypatch):
    layer = Layer(["fid", "osm_type", "name", "tourism", "photo", "google_search"], [], name="Tourisme")
    flaws = {"fid": profile.TECHNICAL, "osm_type": profile.TECHNICAL, "photo": profile.EMPTY,
             "google_search": profile.LINK}
    monkeypatch.setattr(project_profile, "layer_flaws", lambda layer, project=None: flaws)
    said = project_profile.field_refusal(layer, "chart", "photo")
    assert said == ("'photo' of 'Tourisme' is empty for most features (NULL, blank): no chart on it. "
                    "Fields worth one: name, tourism.")
    assert "record" in project_profile.field_refusal(layer, "chart", "google_search")  # where it goes
    assert "technical" in project_profile.field_refusal(layer, "values", "osm_type")
    assert project_profile.field_refusal(layer, "chart", "tourism") == ""
    assert project_profile.field_refusal(layer, "stat", "fid") == ""  # a count reads no field
