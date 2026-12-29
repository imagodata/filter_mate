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
    """Towns, and their counts of each year. ``unique``: what is known of the key of a layer, ``asked`` of it."""
    layers = {name: _layer(name, *fields) for name, fields in (("Towns", ("code",)), ("Counts", ("insee",)))}
    found = types.SimpleNamespace(added=[], asked=[], unique={"Towns": True, "Counts": False})
    found.manager = types.SimpleNamespace(relations=lambda: {}, addRelation=found.added.append,
                                          relation=lambda _id: types.SimpleNamespace(isValid=lambda: True))
    monkeypatch.setattr(forms, "_vector", lambda name, _role: layers[name])
    monkeypatch.setattr(forms, "_strengths", lambda: {"association": 0, "composition": 1})
    monkeypatch.setattr(forms, "_row", lambda _relation: {})
    for name in ("QgsProject", "QgsRelation"):
        monkeypatch.setattr(sys.modules["qgis.core"], name, MagicMock())
    monkeypatch.setattr(probe, "key_field_is_unique", lambda layer, name: found.asked.append(
        (layer.name(), name)) or found.unique[layer.name()])
    return found


def test_a_layer_whose_key_repeats_is_the_parent_of_no_relation(project):
    with pytest.raises(ValueError) as refused:
        forms._add(project.manager, "", "Counts", "insee", "Towns", "code", "association")
    assert project.added == [] and project.asked == [("Counts", "insee")]
    told = str(refused.value)
    assert "'Counts' cannot be the parent" in told and "'insee'" in told and "other way round, 'Towns' the parent" in told
    assert forms._add(project.manager, "", "Towns", "code", "Counts", "insee", "association")["action"] == "add"
    assert len(project.added) == 1


def test_a_key_nothing_is_known_of_is_left_to_who_asks(project):
    """A web service, a layer too long to read: as before."""
    project.unique["Counts"] = None
    assert forms._add(project.manager, "", "Counts", "insee", "Towns", "code", "association")["action"] == "add"
    assert len(project.added) == 1
