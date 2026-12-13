"""A project of 5.1 opens with its dashboard as a custom panel: the filters as they are, the entry gone once saved."""
import importlib
from pathlib import Path
import sys
import types

import pytest

from core.agent.widgets import dumps, layer_conditions, parse, recomposed
from core.modules import kinds, model, pass_state
from core.modules.cross import fingerprint

pytestmark = pytest.mark.unit

USER = '"dept" = 31'
WIDGETS = ("FilterMateAgent", "widgets")
MODULES = ("FilterMate", "modules")


def qf(name):
    return '"' + name.replace('"', '""') + '"'


def qv(value):
    return "'" + str(value).replace("'", "''") + "'" if isinstance(value, str) else repr(value)


class FakeLayer:
    def __init__(self, layer_id, name, subset=""):
        self._id, self._name, self.subset, self.writes = layer_id, name, subset, []

    def id(self):
        return self._id

    def name(self):
        return self._name

    def subsetString(self):
        return self.subset

    def setSubsetString(self, value):
        self.writes.append(value)
        self.subset = value
        return True


class FakeProject:
    def __init__(self, entries=None, layers=()):
        self.entries, self.layers = dict(entries or {}), {layer.id(): layer for layer in layers}
        self.writes, self.removes = [], []

    def readEntry(self, scope, key, default=""):
        return self.entries.get((scope, key), default), (scope, key) in self.entries

    def writeEntry(self, scope, key, value):
        self.entries[scope, key] = value
        self.writes.append((scope, key))
        return True

    def removeEntry(self, scope, key):
        self.entries.pop((scope, key), None)
        self.removes.append((scope, key))
        return True

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)


@pytest.fixture
def conversion(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    name = "fm_dashboard_conversion_test"
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.agent", ".core", ".core.modules", ".core.agent"):
        package = types.ModuleType(name + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for real in ("core.agent.widgets", "core.modules.model", "core.modules.cross", "core.modules.dashboard"):
        monkeypatch.setitem(sys.modules, f"{name}.{real}", importlib.import_module(real))
    # As adapters.agent.agent_widgets: the words of a filter are its text, quoted as QGIS quotes them
    monkeypatch.setitem(sys.modules, name + ".adapters.agent.agent_widgets", types.SimpleNamespace(
        filter_of=lambda layer: layer.subsetString() or "", quote_field=qf, value_quoter=lambda layer: qv))
    for module_name in (name + ".adapters.modules.store", name + ".adapters.modules.dashboard"):
        monkeypatch.delitem(sys.modules, module_name, raising=False)
    store = importlib.import_module(name + ".adapters.modules.store")
    module = importlib.import_module(name + ".adapters.modules.dashboard")
    monkeypatch.setattr(store, "QgsVectorLayer", FakeLayer)
    monkeypatch.setattr(module, "QgsVectorLayer", FakeLayer)
    monkeypatch.setattr(module, "QCoreApplication", types.SimpleNamespace(translate=lambda _context, text: text))
    return module


def dashboard(layer_id="L", layer_name="Communes"):
    """Three widgets of 5.1, one of which filters (a range); a chart whose choice filters too."""
    population = dict(kinds.get("range").make(dict(id="w1", kind="range", layer_id=layer_id, layer_name=layer_name,
                                                   field="pop", title="Population"), minimum=0, maximum=1000),
                      low=100)
    count = kinds.get("stat").make(dict(id="w2", kind="stat", layer_id=layer_id, layer_name=layer_name, field=""),
                                   aggregate="count")
    kind = dict(kinds.get("chart").make(dict(id="w3", kind="chart", layer_id=layer_id, layer_name=layer_name,
                                             field="type"), numeric=False), applied_pick={"values": ["urban"]})
    return parse(dumps([population, count, kind]))


def project_of_5_1(widgets=None, modules=()):
    """The layer filtered by the user, then by the widgets of the dashboard, as 5.1 saved it."""
    widgets = dashboard() if widgets is None else widgets
    subset = recomposed(USER, (), layer_conditions(widgets, "L", qf, qv))
    entries = {WIDGETS: dumps(widgets)}
    if modules:
        entries[MODULES] = model.dumps(list(modules))
    return FakeProject(entries, [FakeLayer("L", "Communes", subset)])


def panels(project):
    return model.parse(project.entries.get(MODULES, ""))[0]


def test_a_project_of_5_1_opens_with_an_equivalent_panel_and_the_same_filter(conversion):
    project = project_of_5_1()
    layer, subset = project.layers["L"], project.layers["L"].subset
    assert conversion.convert(project) is True
    [panel] = panels(project)
    assert panel["title"] == "Communes" and panel["auto"] is True
    assert [row["kind"] for row in panel["rows"]] == ["range", "stat", "chart"]
    assert panel["rows"][2]["applied_pick"] == dashboard()[2]["applied_pick"]  # the same key (PR 3)
    assert layer.writes == [] and layer.subset == subset  # nothing written on the layer
    assert WIDGETS not in project.entries and project.removes == [WIDGETS]
    # It reads applied: its own conditions are those the layer holds, its next pass replaces them (none twice)
    entry = panel["applied"]["L"]
    assert entry["print"] == fingerprint(subset) and entry["base"] == USER
    assert pass_state.starting_point(subset, entry) == (USER, (), False)


def test_converted_twice_it_duplicates_nothing(conversion):
    project = project_of_5_1()
    assert conversion.convert(project) is True
    once = project.entries[MODULES]
    assert conversion.convert(project) is False  # the entry is gone: nothing to do, nothing written
    assert project.entries[MODULES] == once and len(project.writes) == 1


def test_an_entry_left_beside_its_panel_goes_alone(conversion):
    """A project converted, then saved by a version that writes its dashboard back: no second panel."""
    project = project_of_5_1()
    conversion.convert(project)
    project.entries[WIDGETS] = dumps(dashboard())
    assert conversion.convert(project) is True
    assert len(panels(project)) == 1 and WIDGETS not in project.entries


def test_a_full_project_keeps_its_dashboard_and_says_so(conversion, caplog):
    full = [dict(model.make_module([], f"P{number}"), id=f"m{number}") for number in range(1, model.MAX_MODULES + 1)]
    project = project_of_5_1(modules=full)
    with caplog.at_level("WARNING"):
        assert conversion.convert(project) is False
    assert project.entries[WIDGETS] == dumps(dashboard()) and len(panels(project)) == model.MAX_MODULES
    assert project.removes == [] and project.writes == []
    assert "stay in the project" in caplog.text


@pytest.mark.parametrize("entries", [{}, {WIDGETS: ""}, {WIDGETS: "[]"}, {WIDGETS: "not json"}])
def test_nothing_to_convert_changes_nothing(conversion, entries):
    project = FakeProject(entries, [FakeLayer("L", "Communes")])
    assert conversion.convert(project) is False
    assert project.writes == [] and project.removes == [] and project.entries == entries


def test_a_newer_format_of_panels_is_left_alone(conversion):
    project = project_of_5_1()
    project.entries[MODULES] = '{"version": 99, "modules": []}'
    assert conversion.convert(project) is False
    assert WIDGETS in project.entries and project.writes == []


def test_a_condition_the_layer_no_longer_holds_is_let_go_as_the_dashboard_did(conversion):
    project = project_of_5_1()
    project.layers["L"].subset = USER  # unfiltered since by FILTERING: the widgets apply nothing any more
    assert conversion.convert(project) is True
    [panel] = panels(project)
    assert panel["applied"] == {} and "applied_pick" not in panel["rows"][2]
    assert panel["rows"][0]["low"] == panel["rows"][0]["minimum"]  # the range let go of its bound
    assert panel["applied_settings"] == model.parse(model.dumps([panel]))[0][0]["applied_settings"]


def test_widgets_of_two_layers_make_a_panel_titled_dashboard(conversion):
    widgets = dashboard() + [dict(kinds.get("stat").make(dict(id="w4", kind="stat", layer_id="R", layer_name="Roads",
                                                              field=""), aggregate="count"))]
    project = project_of_5_1(parse(dumps(widgets)))
    assert conversion.convert(project) is True
    assert panels(project)[0]["title"] == "Dashboard"


def test_a_layer_gone_keeps_its_widgets_without_claiming_its_filter(conversion):
    project = project_of_5_1()
    del project.layers["L"]
    assert conversion.convert(project) is True
    [panel] = panels(project)
    assert panel["applied"] == {} and len(panel["rows"]) == 3 and panel["title"] == "Communes"
