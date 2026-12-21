"""Unfilter puts back the subset a layer had before the panel, from what the project stored."""
import importlib
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import pytest

from core.modules import model
from core.modules.cross import fingerprint

pytestmark = pytest.mark.unit

USER = '"a" = 1'


class FakeLayer:
    def __init__(self, layer_id, subset):
        self._id, self.subset, self.writes = layer_id, subset, []

    def id(self):
        return self._id

    def name(self):
        return "Layer " + self._id

    def isEditable(self):
        return False

    def subsetString(self):
        return self.subset

    def setSubsetString(self, value):
        self.subset = value
        self.writes.append(value)
        return True


class Signal:
    def connect(self, _slot):
        pass

    disconnect = connect


class FakeProject:
    cleared, readProject = Signal(), Signal()

    def __init__(self, *layers):
        self.layers = {layer.id(): layer for layer in layers}

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)


@pytest.fixture
def runner(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    name = "fm_runner_unfilter_test"
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.agent", ".adapters.public_api",
                   ".adapters.qgis", ".adapters.qgis.coverage_layers", ".core", ".core.modules", ".core.agent",
                   ".core.services"):
        package = types.ModuleType(name + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for real in ("core.modules.model", "core.modules.apply_plan", "core.modules.cross", "core.modules.pass_state",
                 "core.agent.widgets"):
        monkeypatch.setitem(sys.modules, f"{name}.{real}", importlib.import_module(real))
    written = {}

    def filter_of(layer):  # as adapters.agent.agent_widgets.filter_of
        held = layer.subsetString() or ""
        asked, answered = written.get(layer.id(), ("", None))
        return asked if held == answered and asked else held

    widgets = types.SimpleNamespace(filter_of=filter_of, _WRITTEN=written, quote_field=str, quote_value=str)
    operations = types.SimpleNamespace(busy_reason=lambda: "")
    stubs = {".adapters.agent.agent_widgets": widgets, ".adapters.public_api.operations": operations,
             ".adapters.qgis.coverage_layers.snapshots": types.SimpleNamespace(
                 take_snapshot=lambda layer, kind: types.SimpleNamespace(
                     layer_id=layer.id(), subset=layer.subsetString(), same_state=lambda other: False),
                 restore_snapshot=MagicMock()),
             ".adapters.modules.store": types.SimpleNamespace(layer_of=MagicMock(), read_modules=MagicMock()),
             ".core.services.cross_filter_service": types.SimpleNamespace(
                 CrossFilterService=MagicMock, get_cross_filter_service=MagicMock())}
    for suffix, stub in stubs.items():
        monkeypatch.setitem(sys.modules, name + suffix, stub)
    monkeypatch.setattr(sys.modules[name + ".adapters.agent"], "agent_widgets", widgets, raising=False)
    monkeypatch.setattr(sys.modules[name + ".adapters.public_api"], "operations", operations, raising=False)
    module_name = name + ".adapters.modules.runner"
    monkeypatch.delitem(sys.modules, module_name, raising=False)
    return importlib.import_module(module_name)


def module_with(applied, rows=()):
    return dict(model.make_module([], "Zones"), id="m1", rows=list(rows), applied=applied)


def test_unfilter_after_reopening_puts_back_the_filter_of_before(runner):
    printed = f'({USER}) AND ("pop" >= 10)'
    layer = FakeLayer("L", printed)
    stored = {"L": {"print": fingerprint(printed), "conditions": ['"pop" >= 10'], "base": USER}}
    # What the project holds after a reopening: the module comes back through the model.
    reopened = model.parse(model.dumps([module_with(stored)]))[0][0]
    report = runner.unfilter(reopened, FakeProject(layer))
    assert report.error == "" and report.skipped == {}
    assert layer.writes == [USER] and layer.subset == USER
    assert report.applied == {}  # nothing of the panel is recorded any more


def test_unfilter_leaves_a_layer_changed_since_as_it_is(runner):
    layer = FakeLayer("L", '"other" = 2')
    stored = {"L": {"print": fingerprint("before"), "conditions": [], "spatial": True, "base": USER}}
    report = runner.unfilter(module_with(stored), FakeProject(layer))
    assert report.skipped == {"Layer L": "Changed since, left as is."} and layer.writes == []
    assert report.applied == {}  # nothing of it is seen there: no longer its own


def test_what_a_spatial_list_left_is_taken_out_from_under_what_another_panel_added_since(runner):
    """A layer filtered by two blocks of the panels window (20/12/2026), the first with a spatial list, the second
    with its conditions added on it since: the first is still seen filtering it (``standing``, not ``carried``), and
    its Unfilter takes out what its list left, leaves the conditions of the other and what its operator kept under
    its list. That one gone since, the list still stands and goes alone; the list gone in part, the layer is left as
    it is."""
    from core.agent.widgets import conjuncts
    spatial, other = '"fid" IN (1,2,3)', '"old" = 0'
    left = f"({USER}) AND ({spatial})"
    stored = {"L": {"print": fingerprint(left), "conditions": [], "spatial": True, "base": USER,
                    "left": [fingerprint(part) for part in conjuncts(left)]}}
    layer = FakeLayer("L", f"{left} AND ({other})")
    project = FakeProject(layer)
    assert runner.carried(module_with(stored), project) == set()
    assert runner.standing(module_with(stored), project) == {"L"}
    report = runner.unfilter(module_with(stored), project)
    assert report.error == "" and report.skipped == {} and layer.subset == f"({USER}) AND ({other})"
    assert runner.standing(module_with(stored), project) == set()
    layer.subset = f"({spatial}) AND ({other})"  # what it kept under its list, taken out since by its owner
    assert runner.standing(module_with(stored), project) == {"L"}
    report = runner.unfilter(module_with(stored), project)
    assert report.skipped == {} and layer.subset == other
    layer.subset, layer.writes = f"({USER}) AND ({other})", []  # its list gone
    assert runner.standing(module_with(stored), project) == set()
    report = runner.unfilter(module_with(stored), project)
    assert report.skipped == {"Layer L": "Changed since, left as is."} and layer.writes == [] and report.applied == {}


def _spatial(base, held):
    from core.agent.widgets import conjuncts
    return {"print": fingerprint(held), "conditions": [], "spatial": True, "base": base,
            "left": [fingerprint(part) for part in conjuncts(held)]}


def test_a_base_no_panel_holds_any_more_is_never_put_back_and_said(runner, monkeypatch):
    """Review of 20/12/2026: « Areas » replaced the old places of « Ratings » by its zone, « Ratings » filtered the new
    ones on it since. Keeping the filter of « Ratings », Unfilter of « Areas » wrote (old) AND (new): an empty layer.
    The old places are no panel's any more: the layer is left as it is, and said. Still those of « Ratings », they go
    back."""
    zone, old, new = '"fid" IN (1,2,3)', "\"rating\" IN ('old')", "\"rating\" IN ('new')"
    layer = FakeLayer("L", f"({zone}) AND ({new})")
    ratings = dict(model.make_module([], "Ratings"), id="m2",
                   applied={"L": {"print": fingerprint(layer.subset), "conditions": [new], "base": zone}})
    monkeypatch.setattr(runner, "read_modules", lambda project=None: [ratings, module_with({})])
    report = runner.unfilter(module_with({"L": _spatial(old, zone)}), FakeProject(layer))
    assert report.error == "" and report.skipped == {"Layer L": "Changed since, left as is."} and layer.writes == []
    # Its zone still stands there: « Areas » still holds it, its band names it, Unfilter of « Ratings » asks about it
    # (dropped, the zone stayed no one's: Unfilter of « Ratings » put it back alone). « Reset all » the same.
    assert report.applied == {"L": _spatial(old, zone)}
    report = runner.unfilter(module_with({"L": _spatial(old, zone)}), FakeProject(layer), rows=[])
    assert report.skipped and report.applied == {"L": _spatial(old, zone)} and layer.writes == []
    ratings["applied"] = {"L": {"print": fingerprint(old), "conditions": [old], "base": ""}}
    layer.subset = f'({zone}) AND ("x" = 1)'
    report = runner.unfilter(module_with({"L": _spatial(old, zone)}), FakeProject(layer))
    assert report.skipped == {} and layer.subset == f'({old}) AND ("x" = 1)'


def test_what_the_panels_of_the_same_click_held_goes_with_them(runner, monkeypatch):
    """The duo of a block unfiltered by « Keep »: the panel above, run again on the zone of the panel below that had
    replaced its parks, has taken them back first; below, Unfilter does not put them back (``released``)."""
    zone, park = '"fid" IN (1,2,3)', "\"kind\" = 'park'"
    layer = FakeLayer("L", f'({zone}) AND ("old" = 0)')
    monkeypatch.setattr(runner, "read_modules", lambda project=None: [])
    above = {"L": {"print": fingerprint(f"({zone}) AND ({park})"), "conditions": [park], "base": zone}}
    report = runner.unfilter(module_with({"L": _spatial(park, zone)}), FakeProject(layer), released={"m2": above})
    assert report.skipped == {} and layer.subset == '"old" = 0'
    layer.subset = zone  # as the panel above left it, nothing added: Unfilter of the bar
    report = runner.unfilter(module_with({"L": _spatial(park, zone)}), FakeProject(layer), released={"m2": above})
    assert report.skipped == {} and layer.subset == ""


T, A, U = "m2", "m3", "m4"  # the panels of one click: T above, A the spatial « — », U another


def _click(runner, project, panels, order):
    """One click unfiltering the panels ``order`` (ids of ``panels``) in that order, each told of the others as
    DuoActions.release tells them: what each one's report says, by id."""
    held = {panel["id"]: panel for panel in panels}
    return {name: runner.unfilter(held[name], project, released={other: model._copy(held[other]["applied"])
                                                                  for other in order if other != name})
            for name in order}


def _field(held, *conditions, base=""):
    return {"print": fingerprint(held), "conditions": list(conditions), "base": base}


@pytest.mark.parametrize("order", [(A, T), (T, A)])
def test_a_panel_whose_conditions_a_replace_of_the_same_click_took_off_says_nothing(runner, monkeypatch, order):
    """Review of 21/12/2026: T wrote (b = 1), the spatial « — » of A replaced it (its base: b = 1). One click unfilters
    both: A, first, no longer puts b back (T goes too), and T found its filter changed: « Left as they are: L ». What T
    wrote went with A, in this click: nothing of T is left to take back, nor to say. In either order."""
    zone, b = '"fid" IN (1,2,3)', '"b" = 1'
    layer = FakeLayer("L", zone)
    project = FakeProject(layer)
    above = dict(module_with({"L": _field(b, b)}), id=T)
    below = dict(module_with({"L": _spatial(b, zone)}), id=A)
    monkeypatch.setattr(runner, "read_modules", lambda project=None: [above, below])
    reports = _click(runner, project, [above, below], order)
    assert layer.subset == ""
    assert {name: report.skipped for name, report in reports.items()} == {A: {}, T: {}}
    assert {name: (report.error, report.applied) for name, report in reports.items()} == {A: ("", {}), T: ("", {})}


@pytest.mark.parametrize("order", [(A, T, U), (T, U, A), (U, A, T)])
def test_three_panels_of_one_click_whose_conditions_a_replace_took_off_say_nothing(runner, monkeypatch, order):
    """T and U wrote theirs, A replaced both by its zone: the three in one click leave nothing, and say nothing. U
    staying, its condition goes back, A first or last, and stays its own."""
    zone, b, c = '"fid" IN (1,2,3)', '"b" = 1', '"c" = 2'
    layer = FakeLayer("L", zone)
    project = FakeProject(layer)
    panels = [dict(module_with({"L": _field(b, b)}), id=T),
              dict(module_with({"L": _field(f"({b}) AND ({c})", c, base=b)}), id=U),
              dict(module_with({"L": _spatial(f"({b}) AND ({c})", zone)}), id=A)]
    monkeypatch.setattr(runner, "read_modules", lambda project=None: panels)
    reports = _click(runner, project, panels, order)
    assert layer.subset == "" and all(not report.skipped for report in reports.values())
    for two in ((A, T), (T, A)):
        layer.subset = zone
        reports = _click(runner, project, panels, two)
        assert layer.subset == c and all(not report.skipped for report in reports.values())


@pytest.mark.parametrize("order", [(A, T), (T, A)])
@pytest.mark.parametrize("first", [True, False])
def test_a_condition_two_panels_wrote_stays_for_the_one_out_of_the_click(runner, monkeypatch, order, first):
    """T and U both wrote (b = 1), A replaced the two by its zone. A and T unfiltered in one click: one b goes back,
    U's, whichever of T and U wrote it first (the print of T then matches the layer A leaves): T does not take it."""
    zone, b = '"fid" IN (1,2,3)', '"b" = 1'
    layer = FakeLayer("L", zone)
    project = FakeProject(layer)
    twice = f"({b}) AND ({b})"
    t_entry, u_entry = (_field(b, b), _field(twice, b, base=b)) if first else (_field(twice, b, base=b), _field(b, b))
    panels = [dict(module_with({"L": t_entry}), id=T), dict(module_with({"L": u_entry}), id=U),
              dict(module_with({"L": _spatial(twice, zone)}), id=A)]
    monkeypatch.setattr(runner, "read_modules", lambda project=None: panels)
    reports = _click(runner, project, panels, order)
    assert layer.subset == b and all(not report.skipped for report in reports.values())


@pytest.mark.parametrize("order", [(A, T), (T, A)])
def test_a_spatial_panel_a_replace_of_the_same_click_took_off_says_nothing(runner, monkeypatch, order):
    """The same with two spatial « — »: A replaced the zone of T."""
    zone, other = '"fid" IN (1,2,3)', '"fid" IN (4)'
    layer = FakeLayer("L", other)
    project = FakeProject(layer)
    panels = [dict(module_with({"L": _spatial("", zone)}), id=T),
              dict(module_with({"L": _spatial(zone, other)}), id=A)]
    monkeypatch.setattr(runner, "read_modules", lambda project=None: panels)
    reports = _click(runner, project, panels, order)
    assert layer.subset == "" and all(not report.skipped and report.applied == {} for report in reports.values())


@pytest.mark.parametrize("order", [(A, T), (T, A)])
def test_under_an_operator_each_panel_of_the_click_takes_back_its_own(runner, monkeypatch, order):
    """A added its zone to (b = 1) of T (AND): nothing was replaced, each takes back its own, as before."""
    zone, b = '"fid" IN (1,2,3)', '"b" = 1'
    layer = FakeLayer("L", f"({b}) AND ({zone})")
    project = FakeProject(layer)
    panels = [dict(module_with({"L": _field(b, b)}), id=T),
              dict(module_with({"L": _spatial(b, f"({b}) AND ({zone})")}), id=A)]
    monkeypatch.setattr(runner, "read_modules", lambda project=None: panels)
    reports = _click(runner, project, panels, order)
    assert layer.subset == "" and all(not report.skipped for report in reports.values())


@pytest.mark.parametrize("order", [(A, T), (T, A)])
def test_an_entry_of_5_1_5_replaced_in_the_same_click_says_nothing(runner, monkeypatch, order):
    """T recorded no base (5.1.5): the same. A of 5.1.5 recorded none either: what it replaced is not known, T says
    it found its filter changed, as before."""
    zone, b = '"fid" IN (1,2,3)', '"b" = 1'
    layer = FakeLayer("L", zone)
    project = FakeProject(layer)
    panels = [dict(module_with({"L": {"print": fingerprint(b), "conditions": [b]}}), id=T),
              dict(module_with({"L": _spatial(b, zone)}), id=A)]
    monkeypatch.setattr(runner, "read_modules", lambda project=None: panels)
    reports = _click(runner, project, panels, order)
    assert layer.subset == "" and all(not report.skipped for report in reports.values())
    layer.subset = zone
    panels[1]["applied"] = {"L": {"print": fingerprint(zone), "conditions": [], "spatial": True}}
    reports = _click(runner, project, panels, order)
    assert layer.subset == "" and reports[T].skipped == {"Layer L": "Changed since, left as is."}


@pytest.mark.parametrize("order", [(A, T), (T, A)])
def test_a_condition_taken_off_outside_the_click_is_still_said(runner, monkeypatch, order):
    """FILTERING replaced (b = 1) of T by its own before A replaced that: A did not take b off, T says it found its
    filter changed, as before; the filter of FILTERING goes back, A's base. A panel with no condition at all neither
    goes quietly."""
    zone, b, user = '"fid" IN (1,2,3)', '"b" = 1', '"u" = 1'
    layer = FakeLayer("L", zone)
    project = FakeProject(layer)
    panels = [dict(module_with({"L": _field(b, b)}), id=T), dict(module_with({"L": _spatial(user, zone)}), id=A)]
    monkeypatch.setattr(runner, "read_modules", lambda project=None: panels)
    reports = _click(runner, project, panels, order)
    assert layer.subset == user and reports[T].skipped == {"Layer L": "Changed since, left as is."}
    assert reports[A].skipped == {}
    layer.subset = zone
    panels[0]["applied"] = {"L": _field("before", base="")}
    reports = _click(runner, project, panels, order)
    assert reports[T].skipped == {"Layer L": "Changed since, left as is."}


def test_a_layer_changed_between_the_panels_of_the_click(runner, monkeypatch):
    """A took off its zone, and (b = 1) of T with it; something else filters the layer before T: T has nothing there
    any more and leaves it as it is, without a word. The layer filtered again with (b = 1) itself, T takes it back,
    as before."""
    zone, b = '"fid" IN (1,2,3)', '"b" = 1'
    layer = FakeLayer("L", zone)
    project = FakeProject(layer)
    above, below = dict(module_with({"L": _field(b, b)}), id=T), dict(module_with({"L": _spatial(b, zone)}), id=A)
    monkeypatch.setattr(runner, "read_modules", lambda project=None: [above, below])
    assert runner.unfilter(below, project, released={T: above["applied"]}).skipped == {} and layer.subset == ""
    layer.subset = '"o" = 1'
    report = runner.unfilter(above, project, released={A: below["applied"]})
    assert report.skipped == {} and report.applied == {} and layer.subset == '"o" = 1'
    layer.subset = b
    report = runner.unfilter(above, project, released={A: below["applied"]})
    assert report.skipped == {} and layer.subset == ""


def test_a_base_the_provider_refuses_leaves_the_layer_as_it_is(runner, monkeypatch):
    """Deleting a filtered panel unfilters it first (ModulesController): what the provider refuses there is left as it
    was, as before, and the panel goes all the same."""
    zone, park = '"fid" IN (1,2,3)', "\"kind\" = 'park'"
    layer = FakeLayer("L", f'({zone}) AND ("old" = 0)')
    layer.setSubsetString = lambda value: False
    monkeypatch.setattr(runner, "read_modules", lambda project=None: [
        {"id": "m2", "applied": {"L": {"print": fingerprint(park), "conditions": [park], "base": ""}}}])
    report = runner.unfilter(module_with({"L": _spatial(park, zone)}), FakeProject(layer))
    assert report.error == "" and report.skipped == {"Layer L": "Changed since, left as is."}
    assert layer.subset == f'({zone}) AND ("old" = 0)' and report.applied == {"L": _spatial(park, zone)}


def test_a_filter_too_long_to_cut_twice_a_second_is_not_read_standing(runner):
    """The bands read who filters twice a second: a filter longer than ``STATUS_CUTS`` (thousands of ids) is not cut
    at its ANDs there, that froze the dock."""
    zone = '"fid" IN (' + ",".join(str(index) for index in range(runner.STATUS_CUTS // 4)) + ")"
    layer = FakeLayer("L", f'({zone}) AND ("old" = 0)')
    assert len(layer.subset) > runner.STATUS_CUTS
    assert runner.standing(module_with({"L": _spatial("", zone)}), FakeProject(layer)) == set()
    layer.subset = '("fid" IN (1,2)) AND ("old" = 0)'
    assert runner.standing(module_with({"L": _spatial("", '"fid" IN (1,2)')}), FakeProject(layer)) == {"L"}


def test_unfilter_of_an_entry_of_5_1_5_still_recomposes(runner):
    printed = f'({USER}) AND ("pop" >= 10) AND ("pop" <= 20)'
    layer = FakeLayer("L", printed)
    stored = {"L": {"print": fingerprint(printed), "conditions": ['"pop" >= 10 AND "pop" <= 20']}}
    assert runner.unfilter(module_with(stored), FakeProject(layer)).error == ""
    assert layer.subset == USER
    sparse = FakeLayer("S", '"id" IN (1)')
    old = {"S": {"print": fingerprint('"id" IN (1)'), "conditions": []}}
    cross = dict(kind="cross", targets=[{"layer_id": "S"}])
    assert runner.unfilter(module_with(old, [cross]), FakeProject(sparse)).error == "" and sparse.subset == ""


def test_two_panels_on_a_raster_know_their_filter_after_the_project_is_opened_again(runner, monkeypatch):
    """A raster holds one selection: what two panels asked is crossed in it, no longer their two texts."""
    layer, held = FakeLayer("R", ""), '"@1" >= 5.0'
    monkeypatch.setattr(runner, "is_raster_layer", lambda _layer: True)
    monkeypatch.setattr(runner.layer_filter, "read", lambda _layer: held)
    monkeypatch.setattr(runner.agent_widgets, "filter_of", lambda layer: next(
        (asked for asked, answered in [runner.agent_widgets._WRITTEN.get(layer.id(), ("", ""))] if asked), held))
    first = {"R": {"print": fingerprint('"@1" >= 3'), "conditions": ['"@1" >= 3'], "base": ""}}
    second = {"R": {"print": fingerprint(held), "conditions": ['"@1" >= 5'], "base": '"@1" >= 3'}}
    panels = [module_with(first), dict(module_with(second), id="m2")]
    monkeypatch.setattr(runner, "read_modules", lambda: panels)
    assert [runner.state_of(panel, FakeProject(layer)) for panel in panels] == ["applied", "applied"]
    assert runner.agent_widgets._WRITTEN["R"] == ('("@1" >= 3) AND ("@1" >= 5)', held)
    runner.agent_widgets._WRITTEN.clear()
    monkeypatch.setattr(runner, "read_modules", lambda: panels[:1])  # another hand filtered it since
    assert runner.state_of(panels[0], FakeProject(layer)) == "changed" and not runner.agent_widgets._WRITTEN
