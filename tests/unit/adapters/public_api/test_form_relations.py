# -*- coding: utf-8 -*-
"""The relations the agent adds (adapters/public_api/forms.py, ``relations`` with action add): the key is at the parent.

Review of 29/12/2026, n° 1: told of a join, the agent wrote the relation the wrong way round, a count of a year being the
parent of its town, and the panels followed it. QGIS stays mocked by the root conftest; a real one is asked by
tests/qgis_headless/check_agent_forms.py.
"""
import importlib
import sys
import types
from unittest.mock import MagicMock

import pytest

from ...core.domain.test_stable_key import _File, _Null
from ..test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

forms = importlib.import_module(_PKG + ".adapters.public_api.forms")
probe = importlib.import_module(_PKG + ".adapters.qgis.source_capability_probe")


class _Fields(list):
    at = list.__getitem__

    def lookupField(self, name):  # noqa: N802 - QGIS name
        return next((index for index, field in enumerate(self) if field.name() == name), -1)


def _layer(name, *fields):
    return types.SimpleNamespace(id=lambda: name.lower(), name=lambda: name, fields=lambda: _Fields(
        types.SimpleNamespace(name=lambda field=field: field, isNumeric=lambda: True) for field in fields))


@pytest.fixture
def project(monkeypatch):
    """Towns, and their counts of each year. ``unique``: what is known of the key of a layer."""
    layers = {name: _layer(name, *fields) for name, fields in (("Towns", ("code",)), ("Counts", ("insee",)))}
    found = types.SimpleNamespace(added=[], unique={"Towns": True, "Counts": False})
    found.manager = types.SimpleNamespace(relations=lambda: {}, addRelation=found.added.append,
                                          relation=lambda _id: types.SimpleNamespace(isValid=lambda: True))
    monkeypatch.setattr(forms, "_vector", lambda name, _role: layers[name])
    monkeypatch.setattr(forms, "_strengths", lambda: {"association": 0, "composition": 1})
    monkeypatch.setattr(forms, "_row", lambda _relation: {})
    for name in ("QgsProject", "QgsRelation"):
        monkeypatch.setattr(sys.modules["qgis.core"], name, MagicMock())
    monkeypatch.setattr(probe, "key_field_is_unique", lambda layer, name, **_more: found.unique[layer.name()])
    monkeypatch.setattr(probe, "folds_case", lambda layer: False)
    return found


def test_a_layer_whose_key_repeats_is_the_parent_of_no_relation(project):
    with pytest.raises(ValueError) as refused:
        forms._add(project.manager, "", "Counts", "insee", "Towns", "code", "association")
    assert project.added == []
    assert str(refused.value) == ("'Counts' cannot be the parent: some of its features share a value of 'insee', or have "
                                  "none. Is it the other way round, 'Towns' the parent?")
    assert forms._add(project.manager, "", "Towns", "code", "Counts", "insee", "association")["action"] == "add"
    assert len(project.added) == 1


def test_a_key_nothing_is_known_of_is_left_to_who_asks(project):
    """A web service, a layer too long to read: as before."""
    project.unique["Counts"] = None
    assert forms._add(project.manager, "", "Counts", "insee", "Towns", "code", "association")["action"] == "add"
    assert len(project.added) == 1


# --- what the refusal says, with what the layers hold (third review of 29/12/2026, E)


@pytest.fixture
def tables(monkeypatch):
    """Layers of a « code » and a name, their keys read for real: ``make`` one, ``refused`` what the tool answers."""
    layers, added = {}, []
    manager = types.SimpleNamespace(relations=lambda: {}, addRelation=added.append,
                                    relation=lambda _id: types.SimpleNamespace(isValid=lambda: True))
    monkeypatch.setattr(forms, "_vector", lambda name, _role: layers[name])
    monkeypatch.setattr(forms, "_strengths", lambda: {"association": 0, "composition": 1})
    monkeypatch.setattr(forms, "_row", lambda _relation: {})
    for name in ("QgsProject", "QgsRelation", "QgsFeatureRequest"):
        monkeypatch.setattr(sys.modules["qgis.core"], name, MagicMock())
    probe.clear_capability_cache()

    def make(name, codes, storage="GPKG", numeric=True):
        layers[name] = layer = _File(storage, [("code", numeric), ("nom", False)], [(code, "x") for code in codes])
        layer.name = lambda: name
        return layer

    def add(parent, child):
        return forms._add(manager, "", parent, "code", child, "code", "association")

    def refused(parent, child):
        with pytest.raises(ValueError) as error:
            add(parent, child)
        return str(error.value)
    yield types.SimpleNamespace(make=make, add=add, refused=refused, added=added)
    probe.clear_capability_cache()


@pytest.mark.parametrize("lines", [(1, 1, 2), (1, 2, _Null())])  # a code that repeats, one feature without
def test_two_layers_without_a_unique_key_send_no_one_from_one_refusal_to_the_other(tables, lines):
    tables.make("Lines", lines)
    tables.make("Stops", (1, 1, 2))
    for parent, child in (("Lines", "Stops"), ("Stops", "Lines")):
        assert tables.refused(parent, child) == (
            f"'{parent}' cannot be the parent: some of its features share a value of 'code', or have none. Neither can "
            f"'{child}': 'code' is no unique key there either.")
    tables.make("Zones", (1, 2, 3))
    assert tables.refused("Lines", "Zones").endswith("Is it the other way round, 'Zones' the parent?")
    assert tables.added == []


def test_two_codes_of_another_case_are_said_to_count_as_one(tables):
    """« share a value » is false for who reads the table: a Shapefile is filtered whatever the case."""
    case = "or have none (upper and lower case count as one in this file). "
    tables.make("Plots", ("ab", "cd"), "ESRI Shapefile", numeric=False)
    tables.make("Zones", ("ab", "AB"), "ESRI Shapefile", numeric=False)
    assert case in tables.refused("Zones", "Plots")
    tables.make("Zones", (1, 1), "ESRI Shapefile")
    assert case not in tables.refused("Zones", "Plots")  # a number has no case
    tables.make("Zones", ("ab", "ab"), numeric=False)
    assert case not in tables.refused("Zones", "Plots")  # nor has a GeoPackage two for one
    tables.make("Zones", ("ab", "AB"), numeric=False)
    assert tables.add("Zones", "Plots")["action"] == "add"


def test_a_table_put_right_by_another_program_is_refused_no_more(tables, monkeypatch):
    """No signal of QGIS says it: the verdict was kept for the session, and the refusal with it."""
    towns, plots = tables.make("Towns", (1, 1)), tables.make("Plots", (1, 1))
    assert "Neither can 'Plots'" in tables.refused("Towns", "Plots")
    assert (towns.scans, plots.scans) == (1, 1)  # each read once
    plots._rows[1]["code"] = 2
    assert "Is it the other way round, 'Plots' the parent?" in tables.refused("Towns", "Plots")
    plots._rows[1]["code"], towns._rows[1]["code"] = 1, 2
    with monkeypatch.context() as slow:  # too long to be read to its end: what is known of it stays
        slow.setattr(probe, "MAIN_THREAD_SECONDS", -1.0)
        slow.setattr(probe, "_CLOCK_EVERY", 1)
        tables.refused("Towns", "Plots")
    assert tables.add("Towns", "Plots")["action"] == "add" and len(tables.added) == 1
