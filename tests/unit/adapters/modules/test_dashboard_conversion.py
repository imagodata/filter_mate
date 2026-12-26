"""A project of 5.1 opens with its dashboard as a custom panel: the filters as they are, the entry gone once saved."""
import importlib
import json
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
    """As a provider of SQL quotes a text (adapters.agent.agent_widgets.value_quoter): a backslash is a character."""
    return "'" + str(value).replace("'", "''") + "'" if isinstance(value, str) else repr(value)


def qgis_qv(value):
    """As QGIS quotes a text in an expression (QgsExpression.quotedValue), as the dashboard of 5.1 wrote it."""
    return qv(value.replace("\\", "\\\\") if isinstance(value, str) else value)


class FakeLayer:
    def __init__(self, layer_id, name, subset="", valid=True):
        self._id, self._name, self.subset, self.writes, self.valid = layer_id, name, subset, [], valid

    def isValid(self):
        return self.valid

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

    def mapLayersByName(self, name):
        return [layer for layer in self.layers.values() if layer.name() == name]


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
        filter_of=lambda layer: layer.subsetString() or "", quote_field=qf, value_quoter=lambda layer: qv,
        quote_value=qgis_qv))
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
    assert conversion.convert(project) is not None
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


def test_its_panel_takes_no_id_of_a_panel_gone(conversion):
    """Made as an Undo of the agent reads the panels again: another Undo may bring that panel back."""
    project = project_of_5_1(modules=[dict(model.make_module([], "A")), dict(model.make_module([{"id": "m1"}], "B"))])
    assert conversion.store.write_modules(panels(project)[:1], project)
    assert conversion.convert(project) is not None and [panel["id"] for panel in panels(project)] == ["m1", "m3"]


def test_converted_twice_it_duplicates_nothing(conversion):
    project = project_of_5_1()
    assert conversion.convert(project) is not None
    once = project.entries[MODULES]
    assert conversion.convert(project) is None  # the entry is gone: nothing to do, nothing written
    assert project.entries[MODULES] == once and len(project.writes) == 1


def test_an_entry_left_beside_its_panel_goes_alone(conversion):
    """A project converted, then saved by a version that writes its dashboard back: no second panel."""
    project = project_of_5_1()
    conversion.convert(project)
    project.entries[WIDGETS] = dumps(dashboard())
    assert conversion.convert(project) is not None
    assert len(panels(project)) == 1 and WIDGETS not in project.entries


def test_a_full_project_keeps_its_dashboard_and_says_so(conversion, caplog):
    full = [dict(model.make_module([], f"P{number}"), id=f"m{number}") for number in range(1, model.MAX_MODULES + 1)]
    project = project_of_5_1(modules=full)
    with caplog.at_level("WARNING"):
        assert conversion.convert(project) is None
    assert project.entries[WIDGETS] == dumps(dashboard()) and len(panels(project)) == model.MAX_MODULES
    assert project.removes == [] and project.writes == []
    assert "stay in the project" in caplog.text


@pytest.mark.parametrize("entries", [{}, {WIDGETS: ""}, {WIDGETS: "[]"}, {WIDGETS: "not json"}])
def test_nothing_to_convert_changes_nothing(conversion, entries):
    project = FakeProject(entries, [FakeLayer("L", "Communes")])
    assert conversion.convert(project) is None
    assert project.writes == [] and project.removes == [] and project.entries == entries


def test_a_newer_format_of_panels_is_left_alone(conversion):
    project = project_of_5_1()
    project.entries[MODULES] = '{"version": 99, "modules": []}'
    assert conversion.convert(project) is None
    assert WIDGETS in project.entries and project.writes == []


def test_a_condition_the_layer_no_longer_holds_is_let_go_as_the_dashboard_did(conversion):
    project = project_of_5_1()
    project.layers["L"].subset = USER  # unfiltered since by FILTERING: the widgets apply nothing any more
    assert conversion.convert(project) is not None
    [panel] = panels(project)
    assert panel["applied"] == {} and "applied_pick" not in panel["rows"][2]
    assert panel["rows"][0]["low"] == panel["rows"][0]["minimum"]  # the range let go of its bound
    assert panel["applied_settings"] == model.parse(model.dumps([panel]))[0][0]["applied_settings"]


def test_widgets_of_two_layers_make_a_panel_titled_dashboard(conversion):
    widgets = dashboard() + [dict(kinds.get("stat").make(dict(id="w4", kind="stat", layer_id="R", layer_name="Roads",
                                                              field=""), aggregate="count"))]
    project = project_of_5_1(parse(dumps(widgets)))
    assert conversion.convert(project) is not None
    assert panels(project)[0]["title"] == "Dashboard"


def test_a_layer_gone_keeps_its_widgets_without_claiming_its_filter(conversion):
    project = project_of_5_1()
    del project.layers["L"]
    assert conversion.convert(project) is not None
    [panel] = panels(project)
    assert panel["applied"] == {} and len(panel["rows"]) == 3 and panel["title"] == "Communes"


# --- what the review of 2026-12-13 found: only what a panel holds leaves the old entry ------------------------------

def test_widgets_this_version_cannot_read_stay_in_the_entry(conversion):
    """C1: a values widget without values, a kind unknown: they were dropped without a word, the entry removed."""
    widgets = dashboard()
    unreadable = [{"id": "w8", "kind": "values", "layer_id": "L", "field": "type", "values": [], "chosen": []},
                  {"id": "w9", "kind": "gauge", "layer_id": "L", "field": "pop"}]
    project = project_of_5_1(widgets)
    project.entries[WIDGETS] = json.dumps(json.loads(dumps(widgets)) + unreadable)
    done = conversion.convert(project)
    assert done == conversion.Conversion("Communes", 2)
    assert [row["kind"] for row in panels(project)[0]["rows"]] == ["range", "stat", "chart"]
    assert json.loads(project.entries[WIDGETS]) == unreadable  # as they were written
    assert conversion.convert(project) is None  # opened again: nothing more this version can make of them


def test_nothing_readable_changes_nothing(conversion):
    unreadable = json.dumps([{"id": "w9", "kind": "gauge", "layer_id": "L", "field": "pop"}])
    project = FakeProject({WIDGETS: unreadable}, [FakeLayer("L", "Communes")])
    assert conversion.convert(project) is None
    assert project.entries == {WIDGETS: unreadable} and project.writes == [] and project.removes == []


def test_a_layer_unavailable_at_opening_keeps_its_widgets_until_it_is_back(conversion):
    """C2: QGIS keeps a layer whose source is missing and gives its filter as empty: its widgets were taken as let go,
    the entry removed, and the conditions back with the source were held by nobody (the panel added its own to them)."""
    project = project_of_5_1()
    layer, entry = project.layers["L"], project.entries[WIDGETS]
    subset, layer.subset, layer.valid = layer.subset, "", False
    assert conversion.convert(project) is None
    assert project.entries[WIDGETS] == entry and panels(project) == [] and project.writes == []
    layer.subset, layer.valid = subset, True  # its source found again, the project opened again
    assert conversion.convert(project) == conversion.Conversion("Communes", 0)
    [panel] = panels(project)
    assert panel["applied"]["L"]["base"] == USER and panel["rows"][0]["low"] == 100
    assert pass_state.unfilter_subset(subset, panel["applied"]["L"]) == USER and WIDGETS not in project.entries


def test_the_widgets_of_an_available_layer_become_a_panel_those_of_one_unavailable_stay(conversion):
    roads = [dict(kinds.get("range").make(dict(id="w4", kind="range", layer_id="R", layer_name="Roads", field="width",
                                                title=""), minimum=0, maximum=20), low=5)]
    widgets = parse(dumps(dashboard() + roads))
    project = project_of_5_1(widgets)
    project.layers["R"] = FakeLayer("R", "Roads", "", valid=False)
    assert conversion.convert(project) == conversion.Conversion("Communes", 1)
    [panel] = panels(project)
    assert [row["layer_id"] for row in panel["rows"]] == ["L", "L", "L"] and list(panel["applied"]) == ["L"]
    assert json.loads(project.entries[WIDGETS]) == json.loads(dumps(roads))
    project.layers["R"].valid = True  # opened again with its source: the rest becomes a panel of its own
    assert conversion.convert(project) == conversion.Conversion("Roads", 0)
    assert [module["title"] for module in panels(project)] == ["Communes", "Roads"] and WIDGETS not in project.entries


def test_the_quoting_of_5_1_is_read_as_well_as_the_one_of_now(conversion):
    """C5: 5.1 quoted the values of a widget as QGIS does (a backslash doubled), whatever the provider; the dashboard
    of 2026-12-10 on, as the provider does. Either is what the panel holds, the one the layer holds."""
    values = kinds.get("values").make(dict(id="w1", kind="values", layer_id="L", layer_name="Communes", field="dir",
                                           title=""), values=["C:\\data", "plain"])
    widgets = parse(dumps([dict(values, chosen=["C:\\data"])]))
    for quote in (qgis_qv, qv):
        own = layer_conditions(widgets, "L", qf, quote)
        subset = recomposed(USER, (), own)
        project = FakeProject({WIDGETS: dumps(widgets)}, [FakeLayer("L", "Communes", subset)])
        assert conversion.convert(project) is not None
        [panel] = panels(project)
        assert panel["applied"]["L"]["conditions"] == own and panel["rows"][0]["chosen"] == ["C:\\data"]
        assert pass_state.unfilter_subset(subset, panel["applied"]["L"]) == USER


def test_a_widget_whose_layer_id_is_gone_finds_its_layer_by_its_name_as_a_panel_does(conversion):
    """C10: the row of a panel finds its layer by its name when its id is no longer one (store.layer_of); the
    conversion did not, and left the conditions of the widget on that layer held by nobody."""
    widgets = parse(dumps(dashboard(layer_id="old")))
    subset = recomposed(USER, (), layer_conditions(widgets, "old", qf, qv))
    project = FakeProject({WIDGETS: dumps(widgets)}, [FakeLayer("L", "Communes", subset)])
    assert conversion.convert(project) is not None
    [panel] = panels(project)
    assert {row["layer_id"] for row in panel["rows"]} == {"L"} and list(panel["applied"]) == ["L"]
    assert pass_state.unfilter_subset(subset, panel["applied"]["L"]) == USER


def test_a_name_two_layers_bear_finds_no_layer(conversion):
    widgets = parse(dumps(dashboard(layer_id="old")))
    project = FakeProject({WIDGETS: dumps(widgets)}, [FakeLayer("L", "Communes"), FakeLayer("M", "Communes")])
    assert conversion.convert(project) is not None
    assert panels(project)[0]["applied"] == {} and panels(project)[0]["rows"][0]["layer_id"] == "old"


def test_the_widgets_found_again_beside_their_panel_go_alone_even_once_it_stopped_applying_by_itself(conversion):
    """C4: the converted panel with its option turned off was not known any more: a second panel was made."""
    project = project_of_5_1()
    conversion.convert(project)
    store_of(conversion).write_modules(model.changed_module(panels(project), "m1", auto=False), project)
    project.entries[WIDGETS] = dumps(dashboard())
    assert conversion.convert(project) == conversion.Conversion("", 0)
    assert len(panels(project)) == 1 and WIDGETS not in project.entries


def test_a_panel_of_the_same_widgets_not_made_of_them_does_not_take_their_entry(conversion):
    """A panel applying by itself with the same rows, made by the agent while the project could take no more panel:
    it took the entry, and the conditions of the dashboard were held by nobody."""
    made = dict(model.make_module([], "Communes", auto=True), rows=[
        dict(widget, id=f"m1.w{number}") for number, widget in enumerate(dashboard(), 1)])
    project = project_of_5_1(modules=[made])
    assert conversion.convert(project) == conversion.Conversion("Communes", 0)
    assert [module["id"] for module in panels(project)] == ["m1", "m2"] and panels(project)[1]["applied"]


def test_the_panels_this_version_cannot_read_are_kept_as_they_were_written(conversion):
    """Opening a project wrote its panels as this version reads them: a panel it cannot read went with it."""
    project = project_of_5_1()
    readable = model.make_module([], "Zones")
    damaged = {"id": "m7", "title": "", "rows": "?"}
    project.entries[MODULES] = json.dumps({"version": model.VERSION, "modules": [readable, damaged]})
    assert conversion.convert(project) is not None
    stored = json.loads(project.entries[MODULES])["modules"]
    assert stored[:2] == [readable, damaged] and stored[2]["title"] == "Communes"
    assert [module["id"] for module in panels(project)] == ["m1", "m2"]


def store_of(conversion):
    return sys.modules[conversion.__name__.rsplit(".", 1)[0] + ".store"]


def test_a_refusal_that_is_not_the_limit_of_panels_does_not_say_to_delete_one(conversion, monkeypatch, caplog):
    def refused(*_args):
        raise model.ModuleError("Invalid range row m1.w1.")

    monkeypatch.setattr(conversion, "dashboard_panel", refused)
    project = project_of_5_1()
    with caplog.at_level("WARNING"):
        assert conversion.convert(project) is None
    assert "Invalid range row" in caplog.text and "deleted" not in caplog.text and WIDGETS in project.entries


def test_a_panel_the_project_does_not_keep_leaves_the_dashboard_as_it_was(conversion):
    project = project_of_5_1()
    entry = project.entries[WIDGETS]
    project.writeEntry = lambda scope, key, value: False  # refused (a project read only, say)
    assert conversion.convert(project) is None
    assert project.entries[WIDGETS] == entry and MODULES not in project.entries and project.removes == []
