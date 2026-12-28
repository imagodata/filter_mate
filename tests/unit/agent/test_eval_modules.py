"""Panel evaluations must build the requested panel, rather than only name its tools."""
import copy
import importlib.util
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("panel_eval_bench", ROOT / "scripts" / "agent_eval.py")
    module = importlib.util.module_from_spec(spec)
    original = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = original
    return module


def panel_setup():
    return {"modules": [{"id": "m1", "title": "Zones", "place": "bottom", "rows": []}],
            "filters": {"communes": '"dept" = \'31\''}}


def test_panel_creation_changes_the_project_and_returns_its_id(bench):
    project = bench.SimulatedProject()
    result = project.handlers()["create_module"]({"title": "Zones", "layout": "groups"})
    assert result["module"]["id"] == "m1" and result["module"]["layout"] == "groups"
    assert not bench.project_problem({"modules": [{"id": "m1", "title": "Zones", "rows": []}]}, project)


def test_widgets_go_to_their_panel_and_return_the_new_row_even_when_inserted_first(bench):
    setup = panel_setup()
    project = bench.SimulatedProject(setup)
    handlers = project.handlers()
    handlers["create_widget"]({"module": "zones", "kind": "range", "layer": "communes", "field": "population"})
    made = handlers["create_widget"]({"module": "m1", "kind": "stat", "layer": "communes_a1", "position": 0})
    assert made["widget"]["id"] == "m1.w2"
    assert [row["id"] for row in made["module"]["rows"]] == ["m1.w2", "m1.w1"]
    assert not bench.project_problem({"modules": [{"rows": [
        {"id": "m1.w2", "kind": "stat", "aggregate": "count"},
        {"id": "m1.w1", "kind": "range", "field": "population", "minimum": 120, "maximum": 498003}]}],
        "filters": setup["filters"]}, project)
    assert setup == panel_setup()  # a run must not change the setup or the following run


def test_a_widget_without_a_panel_goes_to_a_new_one_named_after_its_layer_that_applies_by_itself(bench):
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    args = {"kind": "stat", "layer": "communes"}
    made = handlers["create_widget"](args)
    assert made["widget"]["id"] == "m2.w1" and made["module"]["title"] == "communes"
    assert project.custom_panels.modules[-1]["auto"] is True
    assert handlers["create_widget"](dict(args, module="m1"))["widget"]["id"] == "m1.w1"
    handlers["remove_widget"]({"widget_id": "m1.w1"})
    assert not bench.project_problem({"modules": [{"rows": []}, {"rows": [{"id": "m2.w1"}]}]}, project)
    with pytest.raises(bench.ToolFailure, match="m1.w1"):  # a bare id names no panel
        handlers["remove_widget"]({"widget_id": "w1"})


@pytest.mark.parametrize("arguments", [
    {"module": "missing", "kind": "stat", "layer": "communes"},
    {"module": "m1", "kind": "range", "layer": "communes", "field": "nom"},
    {"module": "m1", "kind": "range", "layer": "communes", "field": "missing"},
    {"module": "m1", "kind": "stat", "layer": "mnt"},
    {"module": "m1", "kind": "spatial", "layer": "communes", "targets": ["routes"]},
    {"module": "m1", "kind": "cross", "layer": "communes", "targets": ["routes"]},  # its name until 21/12/2026
])
def test_invalid_widget_calls_fail_without_changing_the_project(bench, arguments):
    project = bench.SimulatedProject(panel_setup())
    before = copy.deepcopy(project.custom_panels.modules)
    with pytest.raises(bench.ToolFailure):
        project.handlers()["create_widget"](arguments)
    assert project.custom_panels.modules == before
    assert project.filters == panel_setup()["filters"]


def test_rename_and_remove_use_the_panels_that_really_exist(bench):
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    changed = handlers["set_module"]({"module_id": "Zones", "title": "Network", "place": "top"})
    assert changed["module"]["title"] == "Network" and changed["module"]["place"] == "top"
    with pytest.raises(bench.ToolFailure):
        handlers["remove_module"]({"module_id": "m9"})
    assert handlers["remove_module"]({"module_id": "m1"}) == {"modules": []}
    assert project.filters == panel_setup()["filters"]


def test_set_module_links_a_panel_as_the_tool_does(bench):
    """Review of 21/12/2026: ``duo`` went to ``model.changed_module``, which does not take it, and the bench stopped
    on a TypeError no scenario could catch."""
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    above = handlers["set_module"]({"module_id": "Zones", "place": "top", "duo": "FILTERING"})["module"]
    assert (above["place"], above["duo"]) == ("top", "filtering")
    assert "duo" not in handlers["set_module"]({"module_id": "Zones", "duo": ""})["module"]
    with pytest.raises(bench.ToolFailure):
        handlers["set_module"]({"module_id": "Zones", "duo": "m9"})


def test_set_module_takes_the_dashboard_page_and_the_margin_as_the_tool_does(bench):
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    call = {"module_id": "m1", "dashboard": {"on": True, "map": True, "tiles": {"m1": {"wide": 6}}}, "margin": {"zoom": False}}
    assert handlers["set_module"](call)["dashboard"] == {"panels": ["m1"], "map": True, "tiles": {"m1": {"wide": 6}}}
    assert project.custom_panels.modules[0]["margin"] == {"zoom": False}
    assert handlers["set_module"]({"module_id": "m1", "dashboard": {"on": False}})["dashboard"]["panels"] == []
    for wrong in ({"dashboard": {"size": 3}}, {"dashboard": {"tiles": {"m9": {"wide": 6}}}}, {"margin": {"lasso": True}},
                  {"dashboard": {"use": "Meeting"}, "title": "Lost"}, {"dashboard": {"forget": "Meeting"}}):
        with pytest.raises(bench.ToolFailure):
            handlers["set_module"](dict(wrong, module_id="m1"))
    assert project.custom_panels.modules[0]["title"] == "Zones"  # refused before anything changes


def test_set_module_keeps_the_page_under_a_name_and_the_margin_with_both_panels_of_a_duo(bench):
    """Review of 27/12/2026: the stand-in took a page nobody kept, passed ``save`` over and hid the button of one panel."""
    setup = panel_setup()
    setup["modules"][0]["duo"] = "m2"
    setup["modules"].append({"id": "m2", "title": "Choose", "place": "top", "rows": []})
    project = bench.SimulatedProject(setup)
    handlers = project.handlers()

    def page(**asked):
        return handlers["set_module"]({"module_id": "m1", "dashboard": asked})["dashboard"]

    assert page(on=True, save="Meeting")["saved"] == ["Meeting"]
    assert page(on=False)["panels"] == [] and page(use="meeting")["panels"] == ["m1"]
    assert page(rename={"Meeting": "Committee"})["saved"] == ["Committee"]
    assert handlers["describe_module"]({"module_id": "m1"})["dashboard"] == {"saved": ["Committee"]}
    assert "saved" not in page(forget="Committee") and page(show="relations")["show"] == "relations"
    handlers["set_module"]({"module_id": "m1", "margin": {"zoom": False}})
    handlers["set_module"]({"module_id": "m2", "margin": {"flash": False}})
    assert [panel["margin"] for panel in project.custom_panels.modules] == [{"zoom": False, "flash": False}] * 2
    handlers["set_module"]({"module_id": "m1", "margin": {}})
    assert not any(panel.get("margin") for panel in project.custom_panels.modules)


def test_partial_panel_assertions_still_require_the_exact_rows_and_order(bench):
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    for kind in ("stat", "chart"):
        handlers["create_widget"]({"module": "m1", "kind": kind, "layer": "communes", "field": "population"})
    expected = [{"rows": [{"kind": "stat"}, {"kind": "chart"}]}]
    assert not bench.project_problem({"modules": expected}, project)
    assert bench.project_problem({"modules": [{"rows": list(reversed(expected[0]["rows"]))}]}, project)
    assert bench.project_problem({"modules": [{"rows": [{"kind": "stat"}]}]}, project)
    assert bench.project_problem({"modules": [{"missing": None}]}, project)


def test_spatial_options_and_targets_survive_the_real_model(bench):
    case = next(case for case in bench.load_cases() if case["id"] == "panel_nested_zones")
    project = bench.SimulatedProject(case["setup"])
    handlers = project.handlers()
    for step in bench.expected_script(case):
        handlers[step["tool"]](step["args"])
    first, second, _range = project.custom_panels.modules[0]["rows"]
    assert first["kind"] == second["kind"] == "spatial"
    assert first["expression"] == second["expression"] == '"nom"'
    assert first["settings"]["geometric_predicates"] == ["Intersect"] and first["settings"]["buffer_value"] == 0
    assert second["settings"]["geometric_predicates"] == ["Are within"] and second["settings"]["buffer_value"] == 250
    assert second["targets"] == [{"layer_id": "cables_c3", "layer_name": "cables", "centroid": True}]
    before = copy.deepcopy(project.custom_panels.modules)
    for extra in ({"targets": ["POP"]}, {"centroid_targets": ["MRO"]}):
        arguments = dict(module="m1", kind="spatial", layer="POP", targets=["cables"])
        arguments.update(extra)
        with pytest.raises(bench.ToolFailure):
            handlers["create_widget"](arguments)
        assert project.custom_panels.modules == before


def test_the_bench_places_a_panel_as_the_tool_does(bench):
    """Above FILTERING by default, an empty place or duo being none given; a duo as asked; and a panel there opens on
    its own, where it stands, with the first widget that filters other layers by itself (core/modules/roles.py; it
    was moved to the bottom until 21/12/2026, or kept FILTERING when it was put there on purpose)."""
    case = next(case for case in bench.load_cases() if case["id"] == "panel_nested_zones")
    project = bench.SimulatedProject(case["setup"])
    handlers = project.handlers()
    default = handlers["create_module"]({"title": "Network", "place": "", "duo": ""})["module"]
    assert (default["place"], default["duo"]) == ("top", "filtering")
    alone = handlers["create_module"]({"title": "Alone", "place": "top"})["module"]
    assert alone["place"] == "top" and "duo" not in alone
    asked = handlers["create_module"]({"title": "Types", "duo": "FILTERING"})["module"]
    assert (asked["place"], asked["duo"]) == ("top", "filtering")
    below = handlers["create_module"]({"title": "Below", "duo": alone["id"]})["module"]
    assert (below["place"], below["duo"]) == ("bottom", alone["id"])
    zones = dict(kind="spatial", layer="POP", targets=["cables"])
    for there in (default, asked):  # made there by default, or on purpose: the same
        alone = handlers["create_widget"](dict(zones, module=there["id"]))["module"]
        assert alone["place"] == "top" and "duo" not in alone
    first = handlers["create_widget"](zones)["module"]
    assert first["place"] == "top" and "duo" not in first
    kept = {panel["id"]: panel.get("duo") for panel in project.custom_panels.modules}
    assert [kept[name] for name in (default["id"], asked["id"], first["id"])] == ["filtering"] * 3, "the link stays"


def test_two_filtering_widgets_of_one_field_are_rejected(bench):
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    handlers["create_widget"]({"module": "m1", "kind": "range", "layer": "communes", "field": "POPULATION"})
    with pytest.raises(bench.ToolFailure, match="already filters"):
        handlers["create_widget"]({"module": "m1", "kind": "values", "layer": "communes_a1", "field": "population"})
    assert len(project.custom_panels.modules[0]["rows"]) == 1


def test_removing_an_applied_panel_is_left_to_the_qgis_bench(bench):
    setup = panel_setup()
    setup["modules"][0]["applied"] = {"communes_a1": {"print": "before", "conditions": ['"population" > 1000']}}
    project = bench.SimulatedProject(setup)
    with pytest.raises(bench.ToolFailure, match="QGIS bench"):
        project.handlers()["remove_module"]({"module_id": "m1"})
    assert len(project.custom_panels.modules) == 1 and project.filters == setup["filters"]


@pytest.mark.parametrize("families", [False, True])
def test_panel_skill_cases_run_without_tool_errors_and_check_the_result(bench, families):
    cases = [case for case in bench.load_cases() if case.get("skill") == "modules"]
    assert cases and all("modules" in case.get("project_after", {}) for case in cases)
    for case in cases:
        provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
        result = bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(case)), families=families)
        assert result["passed"] and not result["tool_errors"], (case["id"], result)


def test_a_case_cannot_pass_when_the_panel_tool_only_pretends_to_create_it(bench, monkeypatch):
    original = bench.SimulatedProject.handlers

    def broken(project):
        return dict(original(project), create_module=lambda args: {"module": {"id": "m1"}})

    monkeypatch.setattr(bench.SimulatedProject, "handlers", broken)
    case = next(case for case in bench.load_cases() if case["id"] == "spatial_tab")
    result = bench.run_case(case, bench.AnthropicProvider(bench.ProviderConfig("scripted")),
                            bench.ScriptedTransport(bench.expected_script(case)))
    assert not result["passed"] and "modules" in result["reason"]


def test_existing_panels_are_sent_with_the_request_as_in_the_chat(bench):
    case = next(case for case in bench.load_cases() if case["id"] == "rename_tab")
    case = dict(case, sent_contains=["Zones", "m1", "modules"])
    result = bench.run_case(case, bench.AnthropicProvider(bench.ProviderConfig("scripted")),
                            bench.ScriptedTransport(bench.expected_script(case)))
    assert result["passed"], result


@pytest.mark.parametrize("families", [False, True])
def test_panel_design_cases_run_without_tool_errors_and_check_the_result(bench, families):
    cases = [case for case in bench.load_cases() if case.get("skill") == "panel-design"]
    assert cases and all("modules" in case.get("project_after", {}) for case in cases)
    for case in cases:
        provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
        result = bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(case)), families=families)
        assert result["passed"] and not result["tool_errors"], (case["id"], result)


def test_a_split_moves_the_widgets_on_the_bench_as_the_tool_does(bench):
    case = next(case for case in bench.load_cases() if case["id"] == "panel_split_proposed")
    project = bench.SimulatedProject(case["setup"])
    handlers = project.handlers()
    small = bench.SimulatedProject({"modules": [dict(case["setup"]["modules"][0],
                                                     rows=case["setup"]["modules"][0]["rows"][:4])]})
    with pytest.raises(bench.ToolFailure, match="holds 4 widgets"):
        small.handlers()["split_module"]({"module_id": "m1"})
    answer = handlers["split_module"]({"module_id": "Explore"})
    assert (answer["created"], answer["how"]) == (["m2"], "layers")
    assert [panel["title"] for panel in project.custom_panels.modules] == ["Explore", "routes"]
    with pytest.raises(bench.ToolFailure, match="m1.w9"):
        handlers["split_module"]({"module_id": "m1", "parts": [{"title": "Charts", "widgets": ["m1.w9"]}]})
    assert setup_unchanged(case)


def setup_unchanged(case):
    """A run must not change the setup of its case, or the following run."""
    return [row["id"] for row in case["setup"]["modules"][0]["rows"]] == [f"m1.w{n}" for n in range(1, 9)]


def test_a_widget_made_by_the_bench_shows_its_name_as_one_made_by_the_agent(bench):
    project = bench.SimulatedProject(panel_setup())
    handlers = project.handlers()
    for kind in ("range", "chart"):
        handlers["create_widget"]({"module": "m1", "kind": kind, "layer": "communes", "field": "population"})
    handlers["create_widget"]({"module": "m1", "kind": "stat", "layer": "communes"})
    handlers["create_widget"]({"module": "m1", "kind": "chart", "layer": "communes", "field": "population",
                               "show_title": False})
    stored = project.custom_panels.modules[0]["rows"]
    assert [row["show_title"] for row in stored] == [True, True, False, False]  # as rows.create_row
