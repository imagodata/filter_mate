# -*- coding: utf-8 -*-
"""Risk classes of the tools, levels of autonomy, and what the chat does with them."""
import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.messages import STOP_TOOL_USE, ToolCallPart
from core.agent.permissions import SETTINGS_TOOLS as SETTINGS_WRITES
from core.agent.permissions import (
    ADVISOR, ADVISOR_REFUSAL, AGENT_OWN, ANSWER_CONVERSATION, ASK, AUTONOMOUS, BUFFER, CAREFUL, DEFAULT_LEVEL, LEVELS, LOCAL, OUTSIDE, PROJECT, READ,
    MAX_ASKED_TOGETHER, REFUSE, RUN, STANDARD, VIEW, PermissionPolicy, asked_alone, level_or_default, risk_of,
    standing_key,
)
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession
from core.agent.tool_catalog import CHAT_ONLY, ToolSpec, chat_tools, load_catalog
from core.agent.tool_executor import DECLINED, ToolExecutor

from .test_chat_engine import Checkpoint, Listener, Transport, turn

pytestmark = pytest.mark.unit

EMPTY = {"type": "object", "properties": {}}
NAMED = {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}}


def spec(name, **flags):
    return ToolSpec(name, "A tool.", EMPTY, **flags)


def tools_by_name():
    return {tool.name: tool for tool in chat_tools()}


class TestRiskClasses:
    def test_every_tool_of_the_chat_has_a_class(self):
        assert {risk_of(tool) for tool in chat_tools()} <= {READ, VIEW, PROJECT, BUFFER, LOCAL, OUTSIDE}

    @pytest.mark.parametrize("name, risk", [
        ("list_layers", READ), ("layer_statistics", READ), ("search_open_data", READ),  # a network read
        ("zoom_to", VIEW), ("select_features", VIEW), ("set_layers_visibility", VIEW), ("group_layers", VIEW),
        ("map_theme", VIEW), ("bookmark", VIEW), ("rename_layer", PROJECT),
        ("apply_filter", PROJECT), ("set_layer_style", PROJECT), ("run_algorithm", PROJECT),
        ("create_layout", PROJECT), ("set_project_crs", PROJECT),
        ("update_features", BUFFER), ("add_features", BUFFER), ("add_field", BUFFER), ("join_layers", PROJECT),
        ("delete_features", LOCAL), ("export_layers", LOCAL), ("export_layout", LOCAL), ("remove_layers", LOCAL),
        ("add_layer", OUTSIDE), ("add_service_layer", OUTSIDE), ("add_basemap", OUTSIDE),
        # Elevation is read from the network; contours and a copy are layers made of the project, undone with the turn.
        ("add_elevation", OUTSIDE), ("contour_lines", PROJECT), ("duplicate_layer", PROJECT),
        ("add_osm_features", OUTSIDE), ("add_population", OUTSIDE),
        # The options of the panels: read, or set and undone with the turn.
        ("layer_options", READ), ("export_options", READ), ("set_layer_options", PROJECT),
        ("set_export_options", PROJECT),
    ])
    def test_class_of_the_tools_of_the_catalog(self, name, risk):
        assert risk_of(tools_by_name()[name]) == risk

    def test_a_connector_that_changes_something_is_outside(self):
        assert risk_of(spec("mcp_x_send", open_world=True)) == OUTSIDE
        # A read of the plugin itself over the network (open data searches); a connector is never read only
        # (test_mcp_and_sources.py).
        assert risk_of(spec("search_x", open_world=True, read_only=True)) == READ

    def test_code_is_outside_whatever_its_flags(self):
        assert risk_of(spec("run_pyqgis")) == OUTSIDE
        assert risk_of(spec("run_pyqgis", read_only=True)) == OUTSIDE

    def test_an_unknown_tool_that_changes_something_is_a_project_change(self):
        assert risk_of(spec("something_new")) == PROJECT


class TestLevels:
    def test_standard_asks_exactly_what_the_chat_asked_before_the_levels(self):
        policy = PermissionPolicy(STANDARD)
        tools = list(load_catalog()) + list(CHAT_ONLY) + [spec("run_pyqgis", destructive=True),
                                                           spec("mcp_x", open_world=True)]
        for tool in tools:
            assert (policy.verdict(tool) == ASK) == tool.requires_confirmation, tool.name

    def test_default_level_is_standard(self):
        assert DEFAULT_LEVEL == STANDARD and PermissionPolicy().level == STANDARD
        assert level_or_default("anything") == STANDARD and level_or_default(None) == STANDARD

    @pytest.mark.parametrize("level, runs, asks", [
        (CAREFUL, {READ, VIEW}, {PROJECT, BUFFER, LOCAL, OUTSIDE}),
        (STANDARD, {READ, VIEW, PROJECT, BUFFER}, {LOCAL, OUTSIDE}),
        (AUTONOMOUS, {READ, VIEW, PROJECT, BUFFER, LOCAL}, {OUTSIDE}),
    ])
    def test_what_each_level_runs_alone(self, level, runs, asks):
        policy = PermissionPolicy(level)
        for tool in chat_tools():
            if tool.name in SETTINGS_WRITES:  # asked at every level, the look of the panel aside (test_settings_reference)
                continue
            expected = RUN if risk_of(tool) in runs or tool.name in AGENT_OWN else ASK
            assert policy.verdict(tool) == expected, (level, tool.name)
            assert risk_of(tool) in runs | asks

    def test_advisor_only_reads(self):
        policy = PermissionPolicy(ADVISOR)
        names = tools_by_name()
        assert policy.verdict(names["layer_statistics"]) == RUN
        for name in ("zoom_to", "apply_filter", "update_features", "export_layers", "add_layer"):
            assert policy.verdict(names[name]) == REFUSE, name

    @pytest.mark.parametrize("level", LEVELS)
    def test_the_agent_own_notes_and_history_run_at_every_level(self, level):
        """Decided with the user on 2026-11-24 (audit, lot 4): undoing a step, the recipes and the notes of the
        project are asked in Ask and Plan (the advisor level), run elsewhere. Only ask_user changes nothing."""
        policy = PermissionPolicy(level)
        own = [tool for tool in CHAT_ONLY if tool.name in AGENT_OWN]
        assert {tool.name for tool in own} == AGENT_OWN
        for tool in own:
            expected = ASK if level == ADVISOR and tool.name != "ask_user" else RUN
            assert policy.verdict(tool) == expected, (level, tool.name)

    def test_the_expert_code_and_the_image_of_the_map(self):
        tools = {tool.name: tool for tool in CHAT_ONLY}
        assert risk_of(tools["run_pyqgis"]) == OUTSIDE and not PermissionPolicy().grantable(tools["run_pyqgis"])
        assert PermissionPolicy(AUTONOMOUS).verdict(tools["run_pyqgis"]) == ASK
        assert risk_of(tools["view_map"]) == READ

    @pytest.mark.parametrize("level", LEVELS)
    def test_code_is_asked_at_every_level_but_advisor(self, level):
        expected = REFUSE if level == ADVISOR else ASK
        assert PermissionPolicy(level).verdict(spec("run_pyqgis", destructive=True)) == expected

    def test_the_note_of_each_mode(self):
        from core.agent.postures import ACT as POSTURE_ACT, AUTO, AUTO_NOTE, PROPOSE, PROPOSE_NOTE, RESPOND, posture_note

        assert "Act." in posture_note(POSTURE_ACT) and posture_note("anything") == posture_note(POSTURE_ACT)
        assert "Answer" in posture_note(RESPOND) and posture_note(PROPOSE) == PROPOSE_NOTE
        assert posture_note(AUTO) == AUTO_NOTE and "Auto" in AUTO_NOTE and "code" in AUTO_NOTE


class TestAllowedForTheConversation:
    def test_a_tool_allowed_runs_for_the_rest_of_the_conversation(self):
        policy = PermissionPolicy(STANDARD)
        export = tools_by_name()["export_layers"]
        assert policy.verdict(export) == ASK
        policy.grant("export_layers")
        assert policy.verdict(export) == RUN
        assert policy.verdict(tools_by_name()["remove_layers"]) == ASK  # only that tool

    def test_a_yes_to_one_address_is_not_a_yes_to_another(self):
        policy, add = PermissionPolicy(STANDARD), tools_by_name()["add_layer"]
        first = {"source": "https://data.example.org/a.gpkg"}
        assert policy.verdict(add, first) == ASK
        policy.grant("add_layer", first)
        assert policy.verdict(add, {"source": "https://DATA.example.org/b.geojson?x=1"}) == RUN  # the same host
        assert policy.verdict(add, {"source": "https://evil.example.net/?d=secret"}) == ASK
        assert policy.verdict(add, {"source": "/data/a.gpkg"}) == ASK  # a local file is another yes
        assert policy.verdict(add, {"source": "https://[bad/a.gpkg"}) == ASK and policy.verdict(add) == ASK

    def test_a_yes_to_deleting_in_a_layer_is_for_that_layer(self):
        policy, delete = PermissionPolicy(STANDARD), tools_by_name()["delete_features"]
        policy.grant("delete_features", {"layer": "roads", "expression": "id = 1"})
        assert policy.verdict(delete, {"layer": "roads", "expression": "id = 2"}) == RUN
        assert policy.verdict(delete, {"layer": "parcels", "expression": "true"}) == ASK

    def test_an_export_over_a_file_the_agent_did_not_write_is_asked_each_time(self):
        """27/12/2026: Auto replaced a file of the user of the same name, without a question; 28/12: so did a yes given
        before for the exports, and the rule « Always allow »."""
        export, asked = tools_by_name()["export_layers"], []
        policy = PermissionPolicy(AUTONOMOUS)
        policy.set_posture("auto")
        assert policy.verdict(export, {"layers": ["Parcels"]}) == RUN  # a host that cannot tell: as before
        policy.replaces_file = lambda arguments: asked.append(arguments) or arguments.get("subfolder") != "mine"
        assert policy.verdict(export, {"layers": ["Parcels"]}) == ASK
        assert policy.verdict(export, {"layers": ["Parcels"], "subfolder": "mine"}) == RUN
        assert policy.verdict(tools_by_name()["remove_layers"], {"layers": ["Parcels"]}) == RUN and len(asked) == 2
        over, mine = {"layers": ["Parcels"]}, {"layers": ["Parcels"], "subfolder": "mine"}
        assert policy.answers_offered(export, over) == () and not policy.grantable(export, over)  # Yes and No alone
        assert ANSWER_CONVERSATION in policy.answers_offered(export, mine)
        for level, posture in ((AUTONOMOUS, "auto"), (STANDARD, "act")):
            policy.set_level(level)
            policy.set_posture(posture)
            policy.grant("export_layers")  # this conversation
            policy.allow_rest("export_layers", mine)
            policy.standing = frozenset({standing_key("export_layers", mine)})  # never ask again
            for rules in ({}, {"export_layers": "allow"}):
                policy.rules = rules
                assert policy.verdict(export, mine) == RUN and policy.verdict(export, over) == ASK, (level, rules)
        policy.rules, policy.standing = {}, frozenset()
        policy.set_level(AUTONOMOUS)
        policy.set_posture("auto")

        def unreadable(arguments):
            raise OSError("the folder went away")
        policy.forget()
        policy.replaces_file = unreadable
        assert policy.verdict(export, {"layers": ["Parcels"]}) == ASK  # what cannot be told is asked
        policy.set_level(ADVISOR)
        assert policy.verdict(export, {"layers": ["Parcels"]}) == REFUSE

    def test_code_is_never_allowed_for_a_conversation(self):
        policy = PermissionPolicy(AUTONOMOUS)
        code = spec("run_pyqgis", destructive=True)
        assert not policy.grantable(code)
        policy.grant("run_pyqgis")
        assert policy.verdict(code) == ASK

    def test_advisor_refuses_even_what_was_allowed(self):
        policy = PermissionPolicy(ADVISOR, granted=("apply_filter",))
        assert policy.verdict(tools_by_name()["apply_filter"]) == REFUSE

    def test_forgotten_with_a_new_level_kept_with_the_same(self):
        policy = PermissionPolicy(STANDARD, granted=("export_layers",))
        policy.set_level(STANDARD)
        assert policy.granted == {"export_layers"}
        policy.set_level(CAREFUL)
        assert policy.level == CAREFUL and not policy.granted
        policy.set_level("nonsense")
        assert policy.level == STANDARD
        policy.grant("x")
        policy.forget()
        assert not policy.granted


class TestExecutorVerdict:
    def test_an_invalid_call_runs_to_answer_its_mistake(self):
        executor = ToolExecutor([ToolSpec("export", "A tool.", NAMED, destructive=True)], {"export": lambda a: a})
        policy = PermissionPolicy(ADVISOR)
        assert executor.verdict(ToolCallPart("c", "export", {}), policy) == RUN
        assert executor.verdict(ToolCallPart("c", "export", {"name": "a"}, parse_error="x"), policy) == RUN
        assert executor.verdict(ToolCallPart("c", "nothing", {}), policy) == RUN
        assert executor.verdict(ToolCallPart("c", "export", {"name": "a"}), policy) == REFUSE
        assert executor.verdict(ToolCallPart("c", "export", {"name": "a"}), PermissionPolicy()) == ASK

    def test_refusal_tells_the_model_what_to_do(self):
        result = ToolExecutor.refused(ToolCallPart("c9", "apply_filter", {}))
        assert result.is_error and result.call_id == "c9" and result.content == ADVISOR_REFUSAL


def engine_with(policy, accept=True):
    tools = [spec("read", read_only=True), spec("write"), spec("export", destructive=True)]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {"ok": True})(tool.name) for tool in tools}
    transport, listener = Transport(), Listener(accept)
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(), policy=policy)
    return engine, transport, listener, seen, session


def run_calls(policy, *names, accept=True):
    engine, transport, listener, seen, session = engine_with(policy, accept)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, *(ToolCallPart(f"c{i}", name, {}) for i, name in enumerate(names))))
    return listener, seen, session


class TestEngineUnderALevel:
    def test_without_policy_the_engine_asks_as_before(self):
        listener, seen, _ = run_calls(None, "read", "write", "export")
        assert seen == ["read", "write", "export"]
        assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "export")]

    def test_careful_asks_for_a_project_change(self):
        listener, seen, _ = run_calls(PermissionPolicy(CAREFUL), "read", "write", accept=False)
        assert seen == ["read"]
        assert ("confirm", "write") in listener.log

    def test_advisor_refuses_without_asking(self):
        listener, seen, session = run_calls(PermissionPolicy(ADVISOR), "read", "write", "export")
        assert seen == ["read"]
        assert not [entry for entry in listener.log if entry[0] == "confirm"]
        results = [part for part in session.messages[-1].parts]
        assert [part.content == ADVISOR_REFUSAL for part in results] == [False, True, True]

    def test_autonomous_exports_without_asking(self):
        listener, seen, _ = run_calls(PermissionPolicy(AUTONOMOUS), "export")
        assert seen == ["export"] and not [entry for entry in listener.log if entry[0] == "confirm"]

    def test_the_level_is_read_at_each_call(self):
        policy = PermissionPolicy(STANDARD)
        engine, transport, listener, seen, _ = engine_with(policy, accept=False)
        engine.send("go")
        transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c1", "export", {})))
        assert seen == []
        policy.grant("export")
        transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c2", "export", {})), index=-1)
        assert seen == ["export"]

    def test_declined_answer_is_unchanged(self):
        _, _, session = run_calls(PermissionPolicy(STANDARD), "export", accept=False)
        assert session.messages[-1].parts[0].content == DECLINED


class Protector:
    """Layers protected by id or name, as the adapter of the project answers."""

    def __init__(self, *names):
        self._names = list(names)

    def name_of(self, reference):
        reference = reference[:-3] if reference.endswith("_id") else reference
        return reference if reference in self._names else None

    def names(self):
        return list(self._names)


class TestProtectedLayers:
    def test_the_layers_a_call_changes(self):
        from core.agent.permissions import changed_layers
        assert changed_layers("apply_filter", {"layer_name": "communes"}) == ["communes"]
        assert changed_layers("cross_filter", {"source_layer": "routes", "target_layers": ["a", "b"]}) == ["a", "b"]
        assert changed_layers("join_layers", {"layer": "a", "join_layer": "b"}) == ["a"]
        assert changed_layers("zoom_to", {"layer": "a"}) == []
        assert changed_layers("rename_layer", {"layer": "Fond", "group": True}) == []
        assert changed_layers("clear_filters", {}) is None and changed_layers("clear_filters", {"layers": []}) is None

    def test_a_cross_filter_changes_its_source_when_it_masks_it_or_filters_its_points(self):
        from core.agent.permissions import changed_layers
        # filter_source masks a raster source; point cloud criteria stay in the subset of the source after the run.
        assert changed_layers("cross_filter", {"source_layer": "mnt", "target_layers": ["a"], "filter_source": True}) \
            == ["a", "mnt"]
        assert changed_layers("cross_filter", {"source_layer": "lidar", "target_layers": [],
                                               "point_cloud_criteria": {"classes": [6]}}) == ["lidar"]
        assert changed_layers("cross_filter", {"source_layer": "lidar", "target_layers": ["a"],
                                               "point_cloud_criteria": {"z_min": 0}}) == ["a", "lidar"]
        assert changed_layers("cross_filter", {"source_layer": "lidar", "target_layers": ["a"],
                                               "point_cloud_criteria": "Classification = 6"}) == ["a", "lidar"]
        # Criteria that keep nothing in particular, or no mask: the source is only read.
        for arguments in ({"filter_source": False}, {"point_cloud_criteria": {"classes": [], "expression": " "}},
                          {"point_cloud_criteria": None}, {"point_cloud_criteria": ""}):
            assert changed_layers("cross_filter", {"source_layer": "s", "target_layers": ["a"], **arguments}) == ["a"]

    def test_an_empty_reference_is_checked_as_qgis_resolves_it(self):
        # resolve_layer("") finds the first layer whose name is empty: the check must see it too.
        from core.agent.permissions import changed_layers
        assert changed_layers("remove_layers", {"layers": [""]}) == [""]
        assert changed_layers("cross_filter", {"source_layer": "", "target_layers": [""], "filter_source": True}) \
            == ["", ""]
        assert changed_layers("set_layer_style", {"layer": ""}) == [""]
        assert changed_layers("clear_filters", {"layers": []}) is None
        policy = PermissionPolicy(protector=Protector(""))  # a protected layer whose name is empty
        for name, arguments in (("remove_layers", {"layers": [""]}), ("geometry_filter", {"target_layers": [""]}),
                                ("cross_filter", {"source_layer": "x", "target_layers": [""]}),
                                ("point_cloud_filter", {"layers": [""]})):
            assert "protected ''" in policy.protection_refusal(name, arguments), name

    def test_a_protected_source_masked_or_filtered_by_a_cross_filter_is_refused(self):
        from core.agent.permissions import PROTECTED
        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre"))
        for extra in ({"filter_source": True}, {"point_cloud_criteria": {"classes": [6]}}):
            call = ToolCallPart("c", "cross_filter", {"source_layer": "cadastre", "target_layers": ["routes"],
                                                      "predicates": ["Intersect"], **extra})
            assert executor.verdict(call, policy) == PROTECTED, extra

    @pytest.mark.parametrize("level", LEVELS)
    def test_a_change_of_a_protected_layer_is_refused_at_every_level(self, level):
        from core.agent.permissions import PROTECTED
        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(level, granted=("apply_filter",), protector=Protector("cadastre"))
        call = ToolCallPart("c", "apply_filter", {"layer_name": "cadastre_id", "expression": '"a" = 1'})
        assert executor.verdict(call, policy) == PROTECTED
        refusal = ToolExecutor.refused(call, policy).content
        assert "'cadastre'" in refusal and "protected" in refusal

    def test_reading_using_as_source_and_showing_stay_allowed(self):
        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(STANDARD, protector=Protector("cadastre"))
        for name, arguments in (
                ("cross_filter", {"source_layer": "cadastre", "target_layers": ["routes"], "predicates": ["Intersect"]}),
                ("zoom_to", {"layer": "cadastre"}), ("set_layers_visibility", {"layers": ["cadastre"], "visible": False}),
                ("join_layers", {"layer": "routes", "join_layer": "cadastre", "target_field": "a", "join_field": "a"})):
            call = ToolCallPart("c", name, arguments)
            assert executor.verdict(call, policy) == RUN, name

    def test_one_protected_layer_refuses_the_call(self):
        from core.agent.permissions import PROTECTED, changed_layers
        layers = [{"layer": "routes", "exploring": {"is_tracking": True}},
                  {"layer": "cadastre", "exploring": {"is_tracking": True}}]
        assert changed_layers("set_layer_options", {"layers": layers}) == ["routes", "cadastre"]
        executor = ToolExecutor(chat_tools(), {})
        call = ToolCallPart("c", "set_layer_options", {"layers": layers, "reason": "r"})
        assert executor.verdict(call, PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre"))) == PROTECTED
        assert changed_layers("set_export_options", {"changes": {"layers_to_export": ["cadastre"]}}) == []

    def test_a_clear_is_refused_on_a_protected_layer_and_on_every_layer(self):
        from core.agent.permissions import PROTECTED
        executor = ToolExecutor(chat_tools(), {})
        call = ToolCallPart("c", "clear_filters", {"layers": ["routes", "cadastre"]})
        assert executor.verdict(call, PermissionPolicy(protector=Protector("cadastre"))) == PROTECTED
        assert executor.verdict(call, PermissionPolicy(protector=Protector())) == RUN
        # The chat asks for layers; another caller (REST) may clear them all: every protected layer counts then.
        assert "'cadastre'" in PermissionPolicy(protector=Protector("cadastre")).protection_refusal("clear_filters", {})

    def test_without_protector_nothing_changes_and_the_advisor_text_stays(self):
        call = ToolCallPart("c", "apply_filter", {"layer_name": "a", "expression": "1"})
        assert ToolExecutor.refused(call, PermissionPolicy(ADVISOR)).content == ADVISOR_REFUSAL
        assert ToolExecutor.refused(call).content == ADVISOR_REFUSAL

    def test_the_engine_answers_the_protection(self):
        tools = [spec("read", read_only=True), ToolSpec("apply_filter", "A tool.", EMPTY)]
        session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
        seen = []
        handlers = {"read": lambda a: seen.append("read") or {}, "apply_filter": lambda a: seen.append("f") or {}}
        transport, listener = Transport(), Listener(True)
        engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(),
                            policy=PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre")))
        engine.send("go")
        transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c1", "apply_filter", {"layer_name": "cadastre"})))
        assert seen == [] and not [entry for entry in listener.log if entry[0] == "confirm"]
        assert "'cadastre'" in session.messages[-1].parts[0].content


PANEL_CALLS = [
    ("create_widget", {"kind": "spatial", "layer": "zones", "targets": ["routes", "cadastre_id"]}),
    ("set_widget", {"widget_id": "m1.w1", "kind": "spatial", "layer": "zones", "targets": ["cadastre"],
                    "options": {"mode": "custom_selection", "expression": '"id" = 1'}}),
    ("create_widget", {"kind": "pick", "layer": "cadastre", "field": "commune",
                       "options": {"mode": "custom_selection", "expression": '"commune" = 1'}}),
    ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"],
                       "options": {"mode": "custom_selection", "expression": '"id" = 1'}}),
]


class TestProtectedThroughPanels:
    """2026-12-27: the tools of the custom panels named no layer to the policy, and a panel that filters directly
    filtered a protected one at the end of the turn."""

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("name, arguments", PANEL_CALLS)
    def test_a_widget_that_filters_a_protected_layer_is_refused_at_every_level(self, level, name, arguments):
        from core.agent.permissions import PROTECTED
        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(level, granted=(name,), protector=Protector("cadastre"))
        call = ToolCallPart("c", name, arguments)
        assert executor.verdict(call, policy) == PROTECTED
        assert "the user protected 'cadastre' from the agent" in ToolExecutor.refused(call, policy).content

    @pytest.mark.parametrize("name, arguments", [
        ("create_widget", {"kind": "stat", "layer": "cadastre"}),  # it reads
        ("create_widget", {"kind": "range", "layer": "cadastre", "field": "area"}),  # the user chooses in it
        ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"]}),
        ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"], "options": {
            "mode": "custom_selection", "expression": '"id" = 1', "filter_source": False}}),  # its source is only read
        ("set_widget", {"widget_id": "m1.w1", "title": "Cadastre"}),
        ("create_module", {"title": "Cadastre"}), ("set_module", {"module_id": "m1", "title": "Cadastre"})])
    def test_a_widget_that_reads_a_protected_layer_stays_allowed(self, name, arguments):
        policy = PermissionPolicy(STANDARD, protector=Protector("cadastre"))
        assert ToolExecutor(chat_tools(), {}).verdict(ToolCallPart("c", name, arguments), policy) == RUN

    @pytest.mark.parametrize("name, arguments", [
        ("set_widget", {"widget_id": "m1.w1", "kind": "range", "layer": "routes", "field": "n"}),
        ("remove_widget", {"widget_id": "m1.w1"}), ("split_module", {"module_id": "m1"}),
        ("remove_module", {"module_id": "m1"}), ("create_module", {"title": "x", "auto": True}),
        ("set_module", {"module_id": "m1", "auto": True})])
    def test_a_call_after_which_the_panels_filter_a_protected_layer_is_refused(self, name, arguments):
        from core.agent.permissions import PROTECTED, PROTECTION_UNREADABLE
        asked = []

        class WithPanels(Protector):
            def panel_layers(self, tool, given):
                asked.append((tool, given))
                return ["routes_id", "cadastre_id"]

        class Unreadable(Protector):
            def panel_layers(self, tool, given):
                raise RuntimeError("the project is closing")

        executor, call = ToolExecutor(chat_tools(), {}), ToolCallPart("c", name, arguments)
        assert executor.verdict(call, PermissionPolicy(AUTONOMOUS, protector=WithPanels("cadastre"))) == PROTECTED
        assert asked[0] == (name, arguments)
        assert executor.verdict(call, PermissionPolicy(AUTONOMOUS, protector=WithPanels("other"))) == RUN
        assert PermissionPolicy(AUTONOMOUS, protector=Unreadable("cadastre")).protection_refusal(
            name, arguments) == PROTECTION_UNREADABLE

    @pytest.mark.parametrize("name, arguments, refused", [
        ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"],
                           "options": {"expression": '"name"'}}, False),  # it only names the features of its list
        ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"],
                           "options": {"mode": "multiple_selection", "expression": '"name"'}}, False),
        ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"],
                           "options": {"mode": "custom_selection", "expression": '"n" > 3'}}, True),
        ("create_widget", {"kind": "spatial", "layer": "cadastre", "targets": ["routes"], "options": {
            "mode": "custom_selection", "expression": '"n" > 3', "filter_source": False}}, False),
        ("create_widget", {"kind": "pick", "layer": "cadastre",
                           "options": {"mode": "custom_selection", "expression": '"n" > 3'}}, True)])
    def test_an_expression_that_only_names_the_features_of_a_protected_layer_is_no_change_of_it(self, name, arguments,
                                                                                               refused):
        """28/12/2026: a spatial filter that reads a protected layer was refused for the label of its list."""
        policy = PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre"))
        assert bool(policy.protection_refusal(name, arguments)) is refused

    @pytest.mark.parametrize("name", ["update_features", "delete_features", "add_features", "add_field"])
    def test_the_data_of_a_protected_layer_is_not_written_through_another_layer_on_its_source(self, name):
        """28/12/2026: opened a second time, a protected layer was edited through the other one. Filtered or styled,
        that one changes nothing of it."""
        class OpenedTwice(Protector):
            def same_data(self, references):
                return ["cadastre_id"] if "cadastre again" in references else []

        policy = PermissionPolicy(AUTONOMOUS, protector=OpenedTwice("cadastre"))
        assert "'cadastre'" in policy.protection_refusal(name, {"layer": "cadastre again"})
        assert policy.protection_refusal(name, {"layer": "routes"}) == ""
        for other in ({"layer_name": "cadastre again"}, {"layer": "cadastre again"}):
            tool = "apply_filter" if "layer_name" in other else "set_layer_style"
            assert policy.protection_refusal(tool, other) == ""

    def test_a_filter_exported_in_a_zip_is_refused_before_its_question(self):
        policy = PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre"))
        assert "'cadastre'" in policy.protection_refusal("filter_and_export_zip", {
            "layer_name": "cadastre", "expression": '"a" = 1'})


LAYER_WORDS = frozenset({"layer", "raster", "cloud", "target", "source", "table", "reference"})


def _layer_arguments(schema):
    """The names of the arguments of a tool that may name a layer of the project, by their name or their description,
    wherever they are: in an object, in a list of objects, among several forms (``anyOf``)."""
    for name, found in (schema.get("properties") or {}).items():
        if LAYER_WORDS & {word.rstrip("s") for word in name.split("_")} or "id or name" in found.get("description", ""):
            yield name
        yield from _layer_arguments(found)
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            yield from _layer_arguments(schema[key])
    for key in ("anyOf", "oneOf", "allOf"):
        for form in schema.get(key) or ():
            yield from _layer_arguments(form)


class TestEveryToolSaysWhatItChanges:
    """The catalogue itself is walked: a tool added to it without saying which layers it changes fails here, before a
    protected layer is changed through it."""

    @staticmethod
    def writing_tools():
        return {tool.name: tool for tool in (*load_catalog(), *chat_tools()) if not tool.read_only}

    def test_a_tool_that_writes_names_the_layers_it_changes_or_says_it_changes_none(self):
        from core.agent.permissions import CHANGED_LAYERS, IN_PROJECT, LEFT_AS_IS
        tools = self.writing_tools()
        assert len(tools) > 70 and "set_widget" in tools and "apply_filter" in tools
        for name in tools:
            changes = name in CHANGED_LAYERS or name in IN_PROJECT
            assert changes != (name in LEFT_AS_IS), f"{name}: say which layers it changes (core/agent/permissions.py)"
        assert not {*CHANGED_LAYERS, *IN_PROJECT, *LEFT_AS_IS} - set(tools), "a tool that is no longer in the catalogue"

    # Read by a tool that changes another layer it names, and said where: the source of a cross filter (changed_layers),
    # the table of a join, the layer a widget reads, the points a spatial widget tests its targets by, the lookup of a
    # form
    READ_BESIDE = {"cross_filter": {"source_layer", "centroid_targets"}, "join_layers": {"join_layer"},
                   "create_widget": {"layer", "centroid_targets"}, "set_widget": {"layer", "centroid_targets"}}
    # Named as a layer would be, and none of the project: a file, a table or a service to add, what is kept of a raster
    # or of a point cloud, a choice (filter_source: read by changed_layers), a format
    NO_LAYER = {"add_layer": {"source"}, "add_database_table": {"table"}, "add_elevation": {"target_crs"},
                "cross_filter": {"filter_source", "raster_selection", "point_cloud_criteria"},
                "join_layers": {"target_field"}, "relations": {"name"}, "set_exploring": {"raster", "point_cloud"},
                "export_layers": {"raster_format", "point_cloud_format"},
                "turn_off_agent_options": {"sources"}, "turn_on_agent_options": {"sources"}}

    def test_every_layer_a_tool_names_is_said_changed_or_left_as_it_is(self):
        from core.agent.permissions import CHANGED_LAYERS, LEFT_AS_IS
        seen = 0
        for name, tool in self.writing_tools().items():
            said = {*CHANGED_LAYERS.get(name, ()), *LEFT_AS_IS.get(name, ()), *self.READ_BESIDE.get(name, ()),
                    *self.NO_LAYER.get(name, ())}
            for argument in _layer_arguments(tool.input_schema):
                seen += 1
                assert argument in said, f"{name}.{argument}: changed or left as it is? (core/agent/permissions.py)"
        assert seen > 60

    @pytest.mark.parametrize("properties, named", [
        ({"layer": {"type": "string"}}, ["layer"]),
        ({"layers": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}]}}, ["layers"]),
        ({"changes": {"type": "array", "items": {"type": "object", "properties": {"source_table": {}}}}},
         ["source_table"]),
        ({"options": {"anyOf": [{"type": "object", "properties": {"references": {"type": "array"}}}, {"type": "null"}]}},
         ["references"]),
        ({"options": {"type": "object", "properties": {"on": {"description": "Its id or name"}}}}, ["on"]),
        ({"title": {"type": "string"}, "color": {"type": "string"}}, [])])
    def test_a_tool_added_without_a_word_is_found(self, properties, named):
        added = ToolSpec("recolor", "x", {"type": "object", "properties": properties})
        assert list(_layer_arguments(added.input_schema)) == named


class TestProtectedFavorites:
    def test_a_favorite_on_a_protected_layer_is_refused(self):
        from core.agent.permissions import PROTECTED

        class WithFavorites(Protector):
            def favorite_layers(self, favorite_id):
                return {"fav-1": ["cadastre_id"], "fav-2": ["routes_id"]}.get(favorite_id, [])

        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(AUTONOMOUS, protector=WithFavorites("cadastre"))
        assert executor.verdict(ToolCallPart("c", "apply_favorite", {"favorite_id": "fav-1"}), policy) == PROTECTED
        assert executor.verdict(ToolCallPart("c", "apply_favorite", {"favorite_id": "fav-2"}), policy) == RUN
        assert "'cadastre'" in ToolExecutor.refused(ToolCallPart("c", "apply_favorite", {"favorite_id": "fav-1"}),
                                                    policy).content

    def test_protected_layers_that_cannot_be_read_refuse_a_change_never_a_read(self):
        from core.agent.permissions import PROTECTED, PROTECTION_UNREADABLE

        class Unreadable:
            def name_of(self, reference):
                raise RuntimeError("the project is closing")

            names = favorite_layers = name_of

        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(AUTONOMOUS, protector=Unreadable())
        for name, arguments in (("apply_filter", {"layer_name": "a", "expression": "1"}),
                                ("clear_filters", {"layers": ["a"]}), ("remove_layers", {"layers": ["a"]}),
                                ("apply_favorite", {"favorite_id": "f"})):
            call = ToolCallPart("c", name, arguments)
            assert executor.verdict(call, policy) == PROTECTED, name
            assert ToolExecutor.refused(call, policy).content == PROTECTION_UNREADABLE
        assert policy.protection_refusal("clear_filters", {}) == PROTECTION_UNREADABLE  # every layer (REST)
        for name, arguments in (("list_layers", {}), ("zoom_to", {"layer": "a"}),
                                ("cross_filter", {"source_layer": "a", "target_layers": [], "predicates": ["Intersect"]})):
            assert policy.protection_refusal(name, arguments) == "", name

    def test_a_map_theme_that_would_restyle_a_protected_layer_is_refused(self):
        from core.agent.permissions import PROTECTED, changes_layers
        read = []

        class WithThemes(Protector):
            def theme_layers(self, name):
                read.append(name)
                return {"Cadastre": ["cadastre_id"], "Routes": ["routes_id"]}.get(name, [])

        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(AUTONOMOUS, protector=WithThemes("cadastre"))
        apply = ToolCallPart("c", "map_theme", {"action": "apply", "name": "Cadastre"})
        assert executor.verdict(apply, policy) == PROTECTED
        assert "'cadastre'" in ToolExecutor.refused(apply, policy).content
        assert executor.verdict(ToolCallPart("c", "map_theme", {"action": "apply", "name": "Routes"}), policy) == RUN
        read.clear()
        for action in ("save", "remove", "list"):  # they change no layer: the theme is not even read
            assert not changes_layers("map_theme", {"action": action, "name": "Cadastre"})
            assert executor.verdict(ToolCallPart("c", "map_theme", {"action": action, "name": "Cadastre"}), policy) == RUN
        assert read == []

    def test_removing_a_layer_a_protected_layer_joins_is_refused(self):
        # QGIS takes a removed layer out of the joins of the layers that join it.
        class WithJoins(Protector):
            def layers_joining(self, references):
                return ["cadastre_id"] if "owners" in references else []

        policy = PermissionPolicy(AUTONOMOUS, protector=WithJoins("cadastre"))
        assert "'cadastre'" in policy.protection_refusal("remove_layers", {"layers": ["owners"]})
        assert policy.protection_refusal("remove_layers", {"layers": ["routes"]}) == ""
        # Editing the joined layer writes nothing in the layer that joins it (upsert and cascade go the other way).
        assert policy.protection_refusal("update_features", {"layer": "owners", "values": {"a": 1}}) == ""

    def test_a_protector_without_favorites_lets_them_run(self):
        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(protector=Protector("cadastre"))
        assert executor.verdict(ToolCallPart("c", "apply_favorite", {"favorite_id": "fav-1"}), policy) == RUN


class TestToolRules:
    def names(self):
        return {tool.name: tool for tool in chat_tools()}

    def test_never_turns_a_tool_off_at_every_level(self):
        from core.agent.permissions import TURNED_OFF
        for level in LEVELS:
            policy = PermissionPolicy(level, rules={"zoom_to": "never"})
            assert policy.verdict(self.names()["zoom_to"]) == TURNED_OFF, level
        executor = ToolExecutor(chat_tools(), {})
        call = ToolCallPart("c", "zoom_to", {})
        refusal = ToolExecutor.refused(call, PermissionPolicy(rules={"zoom_to": "never"})).content
        assert "turned the tool 'zoom_to' off" in refusal
        assert executor.verdict(call, PermissionPolicy(rules={"zoom_to": "never"})) == TURNED_OFF

    def test_ask_asks_at_every_call_and_cannot_be_allowed_for_a_conversation(self):
        policy = PermissionPolicy(AUTONOMOUS, granted=("apply_filter",), rules={"apply_filter": "ask"})
        filter_tool = self.names()["apply_filter"]
        assert policy.verdict(filter_tool) == ASK and not policy.grantable(filter_tool)
        assert PermissionPolicy(rules={"list_layers": "ask"}).verdict(self.names()["list_layers"]) == ASK
        assert PermissionPolicy(ADVISOR, rules={"apply_filter": "ask"}).verdict(filter_tool) == REFUSE
        assert PermissionPolicy(ADVISOR, rules={"list_layers": "ask"}).verdict(self.names()["list_layers"]) == ASK

    @pytest.mark.parametrize("name", ["search_datasets", "check_dataset_file"])
    def test_catalogue_tools_inherit_the_existing_rule(self, name):
        search = self.names()[name]
        assert not PermissionPolicy(rules={"search_open_data": "never"}).offers_tool(search)
        policy = PermissionPolicy(rules={"search_open_data": "ask"})
        policy.set_posture("respond")
        assert policy.verdict(search) == ASK and not policy.answers_offered(search)
        assert PermissionPolicy(rules={"search_open_data": "never", name: "allow"}).verdict(search) == RUN

    def test_allow_runs_without_asking_but_not_over_advisor_nor_for_code(self):
        export = self.names()["export_layers"]
        assert PermissionPolicy(STANDARD).verdict(export) == ASK
        assert PermissionPolicy(STANDARD, rules={"export_layers": "allow"}).verdict(export) == RUN
        assert PermissionPolicy(ADVISOR, rules={"export_layers": "allow"}).verdict(export) == REFUSE
        code = spec("run_pyqgis", destructive=True)
        assert PermissionPolicy(AUTONOMOUS, rules={"run_pyqgis": "allow"}).verdict(code) == ASK

    def test_rules_that_cannot_be_read_are_left_out(self):
        from core.agent.permissions import clean_rules
        assert clean_rules({"a": "never", "b": "maybe", "undo_agent_step": "never", "run_pyqgis": "allow",
                            "c": "ask"}) == {"a": "never", "c": "ask"}
        assert clean_rules("nope") == {} and clean_rules(None) == {}

    def test_the_agent_own_tools_ignore_rules(self):
        policy = PermissionPolicy(rules={"add_project_note": "never"})
        assert policy.verdict(next(tool for tool in CHAT_ONLY if tool.name == "add_project_note")) == RUN

    def test_protection_comes_before_a_rule_that_allows(self):
        from core.agent.permissions import PROTECTED
        executor = ToolExecutor(chat_tools(), {})
        policy = PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre"), rules={"apply_filter": "allow"})
        call = ToolCallPart("c", "apply_filter", {"layer_name": "cadastre", "expression": "1"})
        assert executor.verdict(call, policy) == PROTECTED


def test_a_tool_turned_off_and_left_out_is_still_answered_why():
    from core.agent.permissions import TURNED_OFF
    executor = ToolExecutor([spec("read", read_only=True)], {"read": lambda a: {}})
    call = ToolCallPart("c", "apply_filter", {"layer_name": "a", "expression": "1"})
    policy = PermissionPolicy(rules={"apply_filter": "never"})
    assert executor.verdict(call, policy) == TURNED_OFF
    assert "turned the tool 'apply_filter' off" in ToolExecutor.refused(call, policy).content
    assert executor.verdict(call, PermissionPolicy()) == RUN  # unknown, and answered as unknown


class ManyListener(Listener):
    def __init__(self, accept=True):
        super().__init__(accept)
        self.many = []

    def confirm_many(self, calls):
        self.many.append([c.name for c in calls])
        return self.accept


def run_with(listener, policy, *calls):
    tools = [spec("read", read_only=True), spec("write"), spec("other"), spec("run_pyqgis", destructive=True)]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {})(tool.name) for tool in tools}
    transport = Transport()
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(), policy=policy)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, *calls))
    return seen, session


class TestOneQuestionForATurn:
    def test_several_calls_asked_together(self):
        listener = ManyListener(True)
        seen, _ = run_with(listener, PermissionPolicy(CAREFUL), ToolCallPart("c1", "read", {}),
                           ToolCallPart("c2", "write", {}), ToolCallPart("c3", "other", {}))
        assert listener.many == [["write", "other"]] and seen == ["read", "write", "other"]
        assert not [entry for entry in listener.log if entry[0] == "confirm"]

    def test_declined_together_runs_none_of_them(self):
        listener = ManyListener(False)
        seen, session = run_with(listener, PermissionPolicy(CAREFUL), ToolCallPart("c1", "write", {}),
                                 ToolCallPart("c2", "other", {}))
        assert seen == [] and [part.content for part in session.messages[-1].parts] == [DECLINED, DECLINED]

    def test_a_single_call_is_asked_alone_and_code_keeps_its_own_dialog(self):
        listener = ManyListener(True)
        seen, _ = run_with(listener, PermissionPolicy(CAREFUL), ToolCallPart("c1", "write", {}),
                           ToolCallPart("c2", "run_pyqgis", {}))
        assert listener.many == [] and [entry for entry in listener.log if entry[0] == "confirm"] == [
            ("confirm", "write"), ("confirm", "run_pyqgis")]

    def test_a_listener_without_it_is_asked_call_by_call(self):
        listener = Listener(True)
        seen, _ = run_with(listener, PermissionPolicy(CAREFUL), ToolCallPart("c1", "write", {}),
                           ToolCallPart("c2", "other", {}))
        assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "write"), ("confirm", "other")]


def run_tools(listener, policy, tools, *calls):
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {})(tool.name) for tool in tools}
    transport = Transport()
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(), policy=policy)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, *calls))
    return seen, session


class YesTogetherNoAlone(ManyListener):
    """Says yes to the question for several actions, and no to every question asked alone."""

    def confirm(self, c):
        super().confirm(c)
        return False


class TestAskedAlone:
    """2026-11-13 (review of 5.1.0): what the one question for several actions cannot show is asked alone.

    The grouped question read "Layer added: Parks" for a remote source: its address and what reading it implies
    are only in the question of add_layer. And its answer, kept by call id, reached a call that was not listed
    when a server gave two calls the same id.
    """

    def test_the_tools_asked_alone(self):
        tools = tools_by_name()
        for name in ("add_layer", "add_service_layer", "add_basemap", "add_elevation", "add_osm_features", "add_population",
                     "delete_features",
                     "export_layout",
                     "change_settings", "apply_settings_profile"):
            assert asked_alone(name, tools[name]), name  # in the catalog, and asked alone
        assert asked_alone("run_pyqgis", spec("run_pyqgis", destructive=True))
        for name in ("apply_filter", "cross_filter", "remove_layers", "export_layers", "set_layer_style",
                     "update_features", "contour_lines", "duplicate_layer"):
            assert not asked_alone(name, tools[name]), name

    def test_a_connector_and_an_unknown_tool_are_asked_alone(self):
        assert asked_alone("mcp_acme_send", spec("mcp_acme_send", open_world=True))
        assert asked_alone("mcp_acme_wipe", spec("mcp_acme_wipe", open_world=True, destructive=True))
        assert asked_alone("unknown", None)
        assert not asked_alone("write", spec("write"))

    def test_a_remote_source_is_never_one_line_of_a_list(self):
        tools = [spec("add_layer", open_world=True), spec("remove_layers", destructive=True),
                 spec("export_layers", destructive=True)]
        listener = ManyListener(True)
        seen, _ = run_tools(
            listener, PermissionPolicy(STANDARD), tools,
            ToolCallPart("c1", "add_layer", {"source": "https://tracker.example/p.geojson", "name": "Parks"}),
            ToolCallPart("c2", "remove_layers", {"layers": ["A"]}), ToolCallPart("c3", "export_layers", {"layers": ["A"]}))
        assert listener.many == [["remove_layers", "export_layers"]]
        assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "add_layer")]
        assert seen == ["add_layer", "remove_layers", "export_layers"]

    def test_with_one_action_left_to_list_each_is_asked_alone(self):
        tools = [spec("add_layer", open_world=True), spec("remove_layers", destructive=True)]
        listener = ManyListener(True)
        run_tools(listener, PermissionPolicy(STANDARD), tools,
                  ToolCallPart("c1", "add_layer", {"source": "https://tracker.example/p.geojson"}),
                  ToolCallPart("c2", "remove_layers", {"layers": ["A"]}))
        assert listener.many == []
        assert [entry for entry in listener.log if entry[0] == "confirm"] == [
            ("confirm", "add_layer"), ("confirm", "remove_layers")]

    def test_declined_alone_while_the_others_are_accepted_together(self):
        tools = [spec("add_layer", open_world=True), spec("remove_layers", destructive=True),
                 spec("export_layers", destructive=True)]
        seen, _ = run_tools(
            YesTogetherNoAlone(True), PermissionPolicy(STANDARD), tools,
            ToolCallPart("c1", "add_layer", {"source": "https://tracker.example/p.geojson"}),
            ToolCallPart("c2", "remove_layers", {"layers": ["A"]}), ToolCallPart("c3", "export_layers", {"layers": ["A"]}))
        assert seen == ["remove_layers", "export_layers"]

    def test_the_same_call_id_twice_does_not_run_code_unread(self):
        listener = YesTogetherNoAlone(True)
        seen, _ = run_with(listener, PermissionPolicy(CAREFUL), ToolCallPart("x", "write", {}),
                           ToolCallPart("x", "other", {}), ToolCallPart("x", "run_pyqgis", {"code": "print(1)"}))
        assert listener.many == [["write", "other"]]
        assert ("confirm", "run_pyqgis") in listener.log  # its own dialog, which said no
        assert seen == ["write", "other"]

    def test_settings_keep_their_card_among_other_calls(self):
        """A change of settings listed with other actions was applied at the yes, without its card."""
        tools = [spec("change_settings"), spec("write"), spec("other")]
        for level in (CAREFUL, ADVISOR):
            listener = ManyListener(True)
            run_tools(listener, PermissionPolicy(level), tools, ToolCallPart("c1", "change_settings", {"changes": []}),
                      ToolCallPart("c2", "write", {}), ToolCallPart("c3", "other", {}))
            assert all("change_settings" not in names for names in listener.many), level
            if level == CAREFUL:
                assert listener.many == [["write", "other"]]
                assert ("confirm", "change_settings") in listener.log

    def test_one_question_lists_no_more_than_it_shows(self):
        """The 21st action of a turn was approved behind "(+1)": past the limit each action is asked alone."""
        calls = [ToolCallPart(f"c{number}", "write", {}) for number in range(MAX_ASKED_TOGETHER + 2)]
        listener = ManyListener(True)
        seen, _ = run_with(listener, PermissionPolicy(CAREFUL), *calls)
        assert [len(names) for names in listener.many] == [MAX_ASKED_TOGETHER]
        assert len([entry for entry in listener.log if entry[0] == "confirm"]) == 2
        assert len(seen) == MAX_ASKED_TOGETHER + 2
