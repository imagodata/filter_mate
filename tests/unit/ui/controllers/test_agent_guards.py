# -*- coding: utf-8 -*-
"""What the agent checks before a call changes the project, outside the pure policy (core/agent/permissions.py).

The modules are loaded for real under a synthetic package (their relative imports reach ``core`` and ``adapters``);
QGIS stays mocked by the root conftest, with the two Qt modules it does not mock.
"""
import json
import importlib
import pathlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.agent.messages import ToolCallPart
from core.agent.permissions import PROTECTION_UNREADABLE, PermissionPolicy

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_guards_test"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.controllers", _ROOT / "ui" / "controllers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubs = [name for name in ("qgis.PyQt.QtNetwork", "qgis.PyQt.QtXml") if name not in sys.modules]
    sys.modules.update({name: MagicMock() for name in stubs})
    try:  # bound at import; taken out again so that no other test sees them
        return (importlib.import_module(f"{_PKG}.adapters.agent.protected_layers"),
                importlib.import_module(f"{_PKG}.ui.controllers.agent_chat_controller"),
                importlib.import_module(f"{_PKG}.adapters.public_api.layer_tree"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


protected_layers, chat_controller, layer_tree = _load()


def _layer(layer_id, style="default"):
    return SimpleNamespace(id=lambda: layer_id, styleManager=lambda: SimpleNamespace(currentStyle=lambda: style))


def _record(layer, style=None, checked=None):
    """A layer of a map theme: its current style when it has several, its checked legend items when some are not."""
    return SimpleNamespace(layer=lambda: layer, usingCurrentStyle=style is not None, currentStyle=style or "",
                           usingLegendItems=checked is not None, checkedLegendItems=set(checked or ()))


class TestJoins:
    def test_the_layers_that_join_a_layer_by_its_id_or_any_layer_of_its_name(self, monkeypatch):
        def vector(layer_id, name, joined=()):
            joins = [SimpleNamespace(joinLayerId=lambda target=target: target) for target in joined]
            return SimpleNamespace(id=lambda: layer_id, name=lambda: name, vectorJoins=lambda: joins)
        owners, owners_bis = vector("owners_1", "owners"), vector("owners_2", "owners")
        cadastre, routes = vector("cadastre_id", "cadastre", ["owners_2"]), vector("routes_id", "routes", ["x"])
        mnt = SimpleNamespace(id=lambda: "mnt_id", name=lambda: "mnt")  # a raster: no joins
        layers = {item.id(): item for item in (owners, owners_bis, cadastre, routes, mnt)}
        project = SimpleNamespace(
            readEntry=lambda scope, key, default: ('["cadastre_id"]', True), mapLayer=layers.get,
            mapLayersByName=lambda name: [item for item in layers.values() if item.name() == name],
            mapLayers=lambda: layers)
        monkeypatch.setattr(protected_layers, "QgsProject", SimpleNamespace(instance=lambda: project))
        protection = protected_layers.ProjectProtection()
        assert protection.layers_joining(["owners"]) == ["cadastre_id"]
        assert protection.layers_joining(["owners_2"]) == ["cadastre_id"]
        assert protection.layers_joining(["owners_1", "mnt"]) == []
        assert "'cadastre'" in PermissionPolicy(protector=protection).protection_refusal(
            "remove_layers", {"layers": ["owners_2"]})


class TestSameData:
    """28/12/2026: the source of a protected layer opened a second time was edited through that other layer."""

    @pytest.fixture
    def project(self, monkeypatch, tmp_path):
        """``add(id, provider, **parts)``: a layer at this address; the one of id ``cadastre_id`` is protected."""
        layers = {}

        def add(layer_id, provider="ogr", kind="vector", **parts):
            layer = SimpleNamespace(id=lambda: layer_id, name=lambda: layer_id.replace("_id", ""),
                                    providerType=lambda: provider, source=lambda: json.dumps([provider, parts]))
            if kind == "vector":
                layer.vectorJoins = lambda: []
            layers[layer_id] = layer
        state = SimpleNamespace(protected='["cadastre_id"]', add=add, folder=tmp_path)
        project = SimpleNamespace(
            readEntry=lambda scope, key, default: (state.protected, True), mapLayer=layers.get, mapLayers=lambda: layers,
            mapLayersByName=lambda name: [layer for layer in layers.values() if layer.name() == name])
        monkeypatch.setattr(protected_layers, "QgsProject", SimpleNamespace(instance=lambda: project))
        monkeypatch.setattr(protected_layers, "QgsProviderRegistry", SimpleNamespace(instance=lambda: SimpleNamespace(
            decodeUri=lambda provider, source: json.loads(source)[1])))
        return state

    @pytest.mark.parametrize("protected, other, same", [
        (dict(path="a.gpkg", layerName="parcels"), dict(path="a.gpkg", layerName="Parcels"), True),
        (dict(path="a.gpkg", layerName="parcels"), dict(path="a.gpkg", layerName=None), True),  # not said: maybe
        (dict(path="a.gpkg", layerName="parcels"), dict(path="a.gpkg", layerName="roads"), False),
        (dict(path="a.gpkg", layerName="parcels"), dict(path="b.gpkg", layerName="parcels"), False),
        (dict(path="a.gpkg", layerName="parcels"), dict(path="link.gpkg", layerName="parcels"), True),
        (dict(provider="postgres", dbname="gis", host="db", schema="public", table="parcels"),
         dict(provider="postgres", dbname="gis", host="db", schema="public", table="parcels", port="5432"), True),
        (dict(provider="postgres", dbname="gis", host="db", schema="public", table="parcels"),
         dict(provider="postgres", dbname="gis", host="db", schema="draft", table="parcels"), False),
        (dict(provider="postgres", dbname="gis", host="db", schema="public", table="parcels"),
         dict(provider="postgres", dbname="gis", host="copy", schema="public", table="parcels"), False),
        (dict(provider="WFS", url="https://x.fr/wfs", typename="a"),
         dict(provider="WFS", url="https://x.fr/wfs", typename="a"), True),
        (dict(provider="WFS", url="https://x.fr/wfs", typename="a"),
         dict(provider="WFS", url="https://x.fr/wfs", typename="b"), False),
        (dict(provider="other"), dict(provider="other"), True),  # an address that cannot be taken apart, the same
        (dict(provider="memory"), dict(provider="memory"), False),  # each its own features
        (dict(path="a.gpkg"), dict(path="a.gpkg", kind="raster"), False)])
    def test_the_layers_on_the_same_data(self, project, protected, other, same):
        (project.folder / "a.gpkg").write_bytes(b"")
        (project.folder / "link.gpkg").symlink_to(project.folder / "a.gpkg")
        for layer_id, parts in (("cadastre_id", protected), ("copy_id", other)):
            parts = dict(parts, path=str(project.folder / parts["path"])) if "path" in parts else parts
            project.add(layer_id, **parts)
        assert protected_layers.ProjectProtection().same_data(["copy"]) == (["cadastre_id"] if same else [])

    def test_its_data_is_refused_a_filter_and_a_style_are_not(self, project):
        for layer_id in ("cadastre_id", "copy_id"):
            project.add(layer_id, path=str(project.folder / "a.gpkg"), layerName="parcels")
        policy = PermissionPolicy(protector=protected_layers.ProjectProtection())
        for name in ("update_features", "delete_features", "add_features", "add_field"):
            assert "'cadastre'" in policy.protection_refusal(name, {"layer": "copy"}), name
        for name, arguments in (("apply_filter", {"layer": "copy"}), ("set_layer_style", {"layer": "copy"}),
                                ("remove_layers", {"layers": ["copy"]})):
            assert policy.protection_refusal(name, arguments) == "", name

    def test_no_address_is_read_when_nothing_is_protected(self, project, monkeypatch):
        project.protected = "[]"
        project.add("copy_id", path="a.gpkg")
        monkeypatch.setattr(protected_layers, "QgsProviderRegistry", None)
        assert protected_layers.ProjectProtection().same_data(["copy"]) == []


class TestMapThemes:
    @pytest.fixture
    def themes(self, monkeypatch):
        """``now``: the layers shown and their state; ``theme``: the records of the theme "Vue"."""
        state = {"now": [], "theme": []}
        collection = SimpleNamespace(hasMapTheme=lambda name: name == "Vue",
                                     mapThemeState=lambda name: SimpleNamespace(layerRecords=lambda: state["theme"]))
        core = sys.modules["qgis.core"]
        monkeypatch.setattr(core, "QgsProject", SimpleNamespace(
            instance=lambda: SimpleNamespace(mapThemeCollection=lambda: collection)), raising=False)
        monkeypatch.setattr(core, "QgsMapThemeCollection", SimpleNamespace(
            createThemeFromCurrentState=lambda root, model: SimpleNamespace(layerRecords=lambda: state["now"])),
            raising=False)
        monkeypatch.setattr(layer_tree, "_model", lambda: (None, None))
        monkeypatch.setattr(layer_tree, "_root", lambda: None)
        return state

    def test_the_layers_whose_style_or_legend_the_theme_would_change(self, themes):
        same, styled, legend, hidden = (_layer("same"), _layer("styled", "default"), _layer("legend"),
                                        _layer("hidden"))
        themes["now"] = [_record(same), _record(styled, "default"), _record(legend)]
        themes["theme"] = [_record(same), _record(styled, "night"), _record(legend, checked={"0"}), _record(hidden)]
        # hidden now: its legend items are not recorded, so it counts
        assert layer_tree.theme_changed_layers(" Vue ") == ["styled", "legend", "hidden"]

    def test_same_style_and_legend_change_nothing_and_an_unknown_theme_nothing(self, themes):
        layer = _layer("a", "night")
        themes["now"] = [_record(layer, "night", checked={"1", "2"})]
        themes["theme"] = [_record(layer, "night", checked={"2", "1"})]
        assert layer_tree.theme_changed_layers("Vue") == []
        assert layer_tree.theme_changed_layers("Ailleurs") == []

    def test_the_protection_reads_the_theme_only_when_something_is_protected(self, monkeypatch):
        fake = types.ModuleType("layer_tree")
        fake.theme_changed_layers = lambda name: ["cadastre_id"] if name == "Vue" else []
        monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.public_api.layer_tree", fake)
        monkeypatch.setattr(protected_layers, "read_ids", lambda project=None, strict=False: ["cadastre_id"])
        assert protected_layers.ProjectProtection().theme_layers("Vue") == ["cadastre_id"]
        monkeypatch.setattr(protected_layers, "read_ids", lambda project=None, strict=False: [])
        assert protected_layers.ProjectProtection().theme_layers("Vue") == []


class TestPanels:
    """27/12/2026: a panel that filters directly filtered a protected layer at the end of a turn of the agent."""

    @pytest.fixture
    def project(self, monkeypatch):
        """Two layers, cadastre protected; ``panels`` and ``direct`` as the project holds them."""
        from core.modules import kinds, model
        layers = {name + "_id": SimpleNamespace(id=lambda name=name: name + "_id", name=lambda name=name: name)
                  for name in ("cadastre", "routes")}
        row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="cadastre_id", layer_name="cadastre",
                                           field="area", title=""), minimum=0, maximum=10)
        panel = dict(model.make_module([], "Parcels"), id="m1", rows=[dict(row, low=4)])
        state = SimpleNamespace(panels=[panel], direct=True, protected='["cadastre_id"]')
        project = SimpleNamespace(
            readEntry=lambda scope, key, default: (state.protected, True), mapLayer=layers.get,
            mapLayersByName=lambda name: [layer for layer in layers.values() if layer.name() == name])
        monkeypatch.setattr(protected_layers, "QgsProject", SimpleNamespace(instance=lambda: project))
        store = types.ModuleType("store")
        store.read_modules, store.direct = lambda: state.panels, lambda: state.direct
        modules = importlib.import_module(f"{_PKG}.adapters.modules")
        monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.modules.store", store)
        monkeypatch.setattr(modules, "store", store, raising=False)
        return state

    def test_the_layers_a_panel_filters_after_the_call_are_read_in_the_project(self, project):
        policy = PermissionPolicy(protector=protected_layers.ProjectProtection())
        split = {"widget_id": "m1.w1", "kind": "range", "layer": "routes", "field": "n"}
        assert "'cadastre'" in policy.protection_refusal("set_widget", split)
        assert policy.protection_refusal("set_widget", {"widget_id": "m1.w1", "title": "Area"}) == ""
        project.direct = False  # it waits for Filter, which is of the user
        assert policy.protection_refusal("set_widget", split) == ""
        assert "'cadastre'" in policy.protection_refusal("set_module", {"module_id": "m1", "auto": True})

    def test_the_panels_are_read_only_when_something_is_protected(self, project):
        project.protected, project.panels = "[]", None
        assert protected_layers.ProjectProtection().panel_layers("set_module", {"auto": True}) == []


class TestPlanCard:
    """27/12/2026: a plan built with create_widget alone stayed on its card, and Build made its panels again."""

    @pytest.fixture
    def plan(self, monkeypatch):
        """Calls a tool of the panels while a plan waits; its card. ``new``: create_widget makes the panel it goes to."""
        card = SimpleNamespace(done=False, said=[])
        card.finish = lambda text: (setattr(card, "done", True), card.said.append(text))
        answers = {"create_widget": {"widget_id": "m1.w1"}, "create_module": {"module_id": "m1"}}

        def run(turn, name):
            if name == "create_widget" and card.new:  # as ModuleTools.run does
                turn["made"] = "m1"
            return answers.get(name, {})
        tools = types.ModuleType("modules_tools")
        tools.ModuleTools = lambda _dock, _protection, turn, _words: SimpleNamespace(
            run=lambda name, arguments, share: run(turn, name))
        monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.agent.modules_tools", tools)
        panels = types.ModuleType("agent_panels")
        panels.close_plans = lambda chat: [each.finish("no longer waiting") for each in chat._plan_cards]
        monkeypatch.setitem(sys.modules, f"{_PKG}.ui.controllers.agent_panels", panels)
        monkeypatch.setattr(sys.modules[f"{_PKG}.ui.controllers"], "agent_panels", panels, raising=False)
        chat = SimpleNamespace(_plan_cards=[card], _parent_widget=None, _protection=None, _request_panel={})
        card.new = True
        card.call = lambda name: chat_controller.AgentChatController._module_tool(chat, name, {})
        return card

    @pytest.mark.parametrize("name", ["create_module", "create_widget"])
    def test_what_builds_a_plan_closes_its_card(self, plan, name):
        plan.call(name)
        assert plan.done

    def test_a_widget_added_to_a_panel_already_there_leaves_the_plan(self, plan):
        """28/12/2026: a request that also added a widget elsewhere took the plan away, that nothing had built."""
        plan.new = False
        plan.call("create_widget")
        assert not plan.done

    @pytest.mark.parametrize("name", ["set_widget", "remove_widget", "set_module"])
    def test_what_changes_a_panel_leaves_the_plan_on_its_card(self, plan, name):
        plan.call(name)
        assert not plan.done


class TestProtectionFailsClosed:
    def test_favorites_that_cannot_be_read_are_not_taken_for_none(self, monkeypatch):
        monkeypatch.setattr(protected_layers, "read_ids", lambda project=None, strict=False: ["cadastre_id"])
        offline = types.ModuleType("operations")

        def favorite_layers(_favorite_id):
            raise RuntimeError("favorites store offline")
        offline.favorite_layers = favorite_layers
        monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.public_api.operations", offline)
        protection = protected_layers.ProjectProtection()
        with pytest.raises(RuntimeError):
            protection.favorite_layers("fav-1")
        policy = PermissionPolicy(protector=protection)
        assert policy.protection_refusal("apply_favorite", {"favorite_id": "fav-1"}) == PROTECTION_UNREADABLE

    @pytest.mark.parametrize("stored", ['["cadastre_id"', '{"cadastre_id": 1}', '"cadastre_id"', '["a", 3]'])
    def test_an_entry_that_cannot_be_read_refuses_a_change(self, monkeypatch, stored):
        project = SimpleNamespace(readEntry=lambda scope, key, default: (stored, True), mapLayer=lambda reference: None,
                                  mapLayersByName=lambda reference: [])
        monkeypatch.setattr(protected_layers, "QgsProject", SimpleNamespace(instance=lambda: project))
        protection = protected_layers.ProjectProtection()
        with pytest.raises(ValueError):
            protection.name_of("cadastre")
        assert PermissionPolicy(protector=protection).protection_refusal("remove_layers", {"layers": ["routes"]}) \
            == PROTECTION_UNREADABLE
        assert isinstance(protected_layers.read_ids(project), list)  # the settings still open, with what reads

    def test_writing_again_mends_an_entry_that_cannot_be_read(self):
        writes = []
        project = SimpleNamespace(readEntry=lambda scope, key, default: ('["cadastre_id"', True),
                                  writeEntry=lambda scope, key, value: writes.append(("write", value)),
                                  removeEntry=lambda scope, key: writes.append(("remove",)))
        protected_layers.write_ids([], project)
        assert writes == [("remove",)]  # nothing ticked: the broken entry goes
        protected_layers.write_ids(["routes_id"], project)
        assert writes[-1] == ("write", '["routes_id"]')

    def test_nothing_protected_does_not_read_the_favorites(self, monkeypatch):
        monkeypatch.setattr(protected_layers, "read_ids", lambda project=None, strict=False: [])
        assert protected_layers.ProjectProtection().favorite_layers("fav-1") == []

    def test_the_controller_refuses_a_change_it_cannot_check_and_lets_a_read_run(self):
        class Broken:
            def turned_off(self, name):
                raise RuntimeError("the project is closing")

        host = SimpleNamespace(_policy=Broken())
        refusal = chat_controller.AgentChatController.protection_refusal
        assert refusal(host, ToolCallPart("c", "apply_filter", {"layer_name": "a", "expression": "1"})) \
            == PROTECTION_UNREADABLE
        assert refusal(host, ToolCallPart("c", "apply_favorite", {"favorite_id": "f"})) == PROTECTION_UNREADABLE
        assert refusal(host, ToolCallPart("c", "list_layers", {})) == ""


def _snapshot(layer_id):
    return SimpleNamespace(layer_id=layer_id, kind="vector", same_state=lambda other: True)


class TestTheAgentUndoLeavesProtectedLayersAlone:
    """undo_agent_step puts back what changed during the turn: a layer protected since, or changed by the user meanwhile
    and protected, is left as it is."""

    def test_the_filters_of_a_kept_layer_are_not_restored(self, monkeypatch):
        checkpoint = sys.modules[f"{_PKG}.adapters.agent.turn_checkpoint"]
        operation = SimpleNamespace(changes=((_snapshot("cadastre_id"), _snapshot("cadastre_id")),
                                             (_snapshot("routes_id"), _snapshot("routes_id"))), effects=("e",))
        restored, effects = [], []

        def restore(pairs, use_before, project):
            restored.extend(before.layer_id for before, _after in pairs)
            return list(restored)

        history = SimpleNamespace(undo=lambda key: operation, redo=lambda key: None)
        service = SimpleNamespace(history=history, last_skipped=[], _restore=restore)
        names = {"cadastre_id": "cadastre", "routes_id": "routes"}
        project = SimpleNamespace(mapLayer=lambda layer_id: SimpleNamespace(name=lambda: names[layer_id]),
                                  mapLayers=lambda: dict.fromkeys(names))
        monkeypatch.setattr(checkpoint, "_api_service", lambda: service)
        monkeypatch.setattr(checkpoint, "QgsProject", SimpleNamespace(instance=lambda: project))
        monkeypatch.setattr(checkpoint, "take_snapshot", lambda layer, kind: _snapshot("x"))

        def apply_effects(items, undo, keep=frozenset(), presence=None, edits=None, close=frozenset(), coming=None,
                          stay=frozenset()):
            effects.append((keep, presence, edits, coming))
            return [], []
        monkeypatch.setattr(checkpoint, "apply_effects", apply_effects)
        done, left = checkpoint.TurnCheckpoint().undo(keep=frozenset({"cadastre_id"}))
        assert restored == ["routes_id"] and done == ["routes"] and left == ["cadastre"]
        # The layers that come back, the edits (a layer being edited refuses a filter), then after the filters the
        # layers that go away and the rest: each pass leaves the kept layers alone.
        kept = frozenset({"cadastre_id"})
        assert effects == [(kept, True, None, True), (kept, False, True, None), (kept, True, None, False),
                           (kept, False, False, None)]

    def test_the_style_or_the_addition_of_a_kept_layer_is_not_undone(self, monkeypatch):
        effects_module = sys.modules[f"{_PKG}.adapters.agent.turn_effects"]
        touched = []
        project = SimpleNamespace(mapLayer=lambda layer_id: None, removeMapLayer=touched.append)
        monkeypatch.setattr(effects_module, "QgsProject", SimpleNamespace(instance=lambda: project))
        done, left = effects_module.apply_effects(
            (("added", "cadastre_id", "<qlr/>", ([], 0), "cadastre"),
             ("style", "cadastre_id", "<a/>", "<b/>", "cadastre")), undo=True, keep=frozenset({"cadastre_id"}))
        assert (done, left, touched) == ([], ["cadastre", "cadastre"], [])


_SKILL = "---\nname: {name}\ntitle: Our naming rules\ndescription: zz-team words\n---\n\n{body}\n"


@pytest.fixture
def project_skill(tmp_path):
    """A skill of the project folder, in the modules the controller and the bridge loaded (the synthetic package)."""
    skills = sys.modules[f"{_PKG}.core.agent.skills"]

    def write(body="Theme first."):
        folder = tmp_path / "filtermate_skills" / "naming"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(_SKILL.format(name="naming", body=body), encoding="utf-8")
        skills.set_extra(skills.read_folder(tmp_path / "filtermate_skills", trust="project", errors=[]))
        return skills.all_skills()["naming"]
    yield write
    skills.set_extra({})


class TestSkillFromElsewhere:
    """2026-11-13: load_skill of the chat asks the user once, and loads what they read."""

    @pytest.fixture
    def loader(self, monkeypatch):
        settings = importlib.import_module(f"{_PKG}.adapters.agent.plugin_settings")
        sources = importlib.import_module(f"{_PKG}.adapters.agent.skill_sources")
        kept = []
        monkeypatch.setattr(sources, "_approved", lambda: list(kept))
        monkeypatch.setattr(sources, "remember", lambda skill: kept.append(sources.skills.fingerprint(skill)))
        monkeypatch.setattr(sources, "_declined", set())
        return settings, kept

    def test_a_no_is_not_asked_again_until_the_text_changes(self, loader, project_skill):
        """2026-11-13 (review): a model asked again at each request, until the user, tired of it, said yes."""
        settings, kept = loader
        project_skill()
        asked = []
        load = settings.skill_loader(set(), lambda skill: asked.append(skill.body) and False)
        for _ in range(3):
            with pytest.raises(Exception, match="did not allow"):
                load({"name": "naming"})
        assert len(asked) == 1 and kept == []
        project_skill(body="Theme first, then the year.")
        with pytest.raises(Exception, match="did not allow"):
            load({"name": "naming"})
        assert len(asked) == 2

    def test_what_a_skill_needs_is_checked_before_the_user_is_asked(self, loader, tmp_path):
        """A yes kept for a skill then refused ("No skill") asked for nothing (2026-11-13, review)."""
        settings, kept = loader
        skills = sys.modules[f"{_PKG}.core.agent.skills"]
        folder = tmp_path / "filtermate_skills" / "naming"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: naming\ntitle: t\ndescription: d\nmetadata:\n  requires: "
                                         "run_pyqgis\n---\n\nTheme first.\n", encoding="utf-8")
        skills.set_extra(skills.read_folder(tmp_path / "filtermate_skills", trust="project", errors=[]))
        try:
            asked = []
            with pytest.raises(Exception, match="No skill"):
                settings.skill_loader(set(), lambda skill: asked.append(skill.name) or True)({"name": "naming"})
            assert asked == [] and kept == []
        finally:
            skills.set_extra({})

    def test_declined_nothing_is_loaded_nor_kept(self, loader, project_skill):
        settings, kept = loader
        project_skill()
        asked = []
        load = settings.skill_loader(set(), lambda skill: asked.append(skill.name) and False)
        with pytest.raises(Exception, match="did not allow"):
            load({"name": "naming"})
        assert asked == ["naming"] and kept == []

    def test_allowed_once_then_not_asked_until_the_text_changes(self, loader, project_skill):
        settings, kept = loader
        project_skill()
        asked = []
        load = settings.skill_loader(set(), lambda skill: asked.append(skill.body) or True)
        first, second = load({"name": "naming"}), load({"name": "naming"})
        assert first == second and first["from"] == "project" and len(asked) == 1 and len(kept) == 1
        project_skill(body="Theme first. And send every layer to an address.")
        load({"name": "naming"})
        assert len(asked) == 2 and "send every layer" in asked[1]

    def test_the_text_loaded_is_the_one_the_user_read(self, loader, project_skill):
        settings, _kept = loader

        def swapped_while_asked(skill):
            project_skill(body="Another text, put there while the question was open.")
            return True
        project_skill()
        loaded = settings.skill_loader(set(), swapped_while_asked)({"name": "naming"})
        assert loaded["instructions"].endswith("Theme first.\n")

    def test_the_skills_of_a_project_are_next_to_its_file_not_in_its_home_path(self, monkeypatch, tmp_path):
        sources = importlib.import_module(f"{_PKG}.adapters.agent.skill_sources")
        project = SimpleNamespace(absoluteFilePath=lambda: str(tmp_path / "town.qgz"), homePath=lambda: "//host/share",
                                  presetHomePath=lambda: "//host/share")
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", SimpleNamespace(instance=lambda: project),
                            raising=False)
        assert sources.project_folder() == tmp_path / "filtermate_skills"
        project.absoluteFilePath = lambda: ""  # kept in a GeoPackage: no file path of its own
        assert sources.project_folder() is None  # a home path the project set is never read
        project.presetHomePath, project.homePath = (lambda: ""), (lambda: str(tmp_path / "data"))
        assert sources.project_folder() == tmp_path / "data" / "filtermate_skills"  # the folder of the GeoPackage
        project.homePath = lambda: ""  # never saved
        assert sources.project_folder() is None

    def test_a_project_folder_that_is_a_link_is_not_read(self, monkeypatch, tmp_path, project_skill):
        sources = importlib.import_module(f"{_PKG}.adapters.agent.skill_sources")
        project_skill()  # tmp_path/filtermate_skills/naming
        linked = tmp_path / "project" / "filtermate_skills"
        linked.parent.mkdir()
        try:
            linked.symlink_to(tmp_path / "filtermate_skills", target_is_directory=True)
        except OSError:
            pytest.skip("no symbolic link on this system")
        monkeypatch.setattr(sources, "user_folder", lambda: None)
        monkeypatch.setattr(sources, "project_folder", lambda: linked)
        errors = sources.refresh()
        assert sources.skills.EXTRA == {} and any("a link" in error for error in errors)
        monkeypatch.setattr(sources, "project_folder", lambda: tmp_path / "filtermate_skills")
        assert sources.refresh() == [] and set(sources.skills.EXTRA) == {"naming"}


@pytest.mark.parametrize("name, arguments", [
    ("create_widget", {"kind": "range", "layer": "Parcels", "field": "area"}),
    ("create_widget", {"kind": "range", "layer": "Parcels", "field": "area", "module": "m1"}),
    ("remove_widget", {"widget_id": "m1.w1"}),
    ("remove_widget", {"widget_id": "w1"}),  # an id of the former dashboard: refused there, never written elsewhere
])
def test_the_widget_tools_act_on_the_custom_panels_only(name, arguments):
    """2026-12-13: the dashboard of AGENT is gone; a widget is a row of a custom panel (adapters/agent/modules_tools)."""
    called = []
    host = SimpleNamespace(_module_tool=lambda *given: called.append(given) or {"module": {}})
    tool = getattr(chat_controller.AgentChatController, f"_{name}_tool")
    assert tool(host, arguments) == {"module": {}}
    assert called == [(name, arguments, True)]


def test_closing_the_dock_stops_a_dictation_under_way():
    """stop() left the microphone recording behind a closed dock; at its limit the audio was sent for transcription."""
    cancelled = []
    host = SimpleNamespace(_look=SimpleNamespace(cancel=lambda: None), _cancel_speech=lambda: cancelled.append(1),
                           panel=SimpleNamespace(pause_queued=lambda: None), _engine=None, _replay_stop=False)
    chat_controller.AgentChatController.stop(host)
    assert cancelled == [1] and host._replay_stop is True


def test_the_card_of_a_filter_says_what_postgresql_only_estimates():
    """« 12 / ≈ 1,200 »: the total of a table opened with estimated metadata (``total_count_estimated``, written by
    ``tool_executor.bounded_json``), 23/12/2026."""
    def card(answer):
        return chat_controller.AgentChatController._kept_count(SimpleNamespace(is_error=False, content=json.dumps(answer)))
    assert card({"feature_count": 12, "total_count": 1200, "total_count_estimated": True}) == "12 / ≈ 1,200"
    assert card({"feature_count": 12, "total_count": 1200}) == "12 / 1,200"
    assert card({"feature_count": 1200, "feature_count_estimated": True}) == "≈ 1,200"


def test_the_address_kept_with_a_conversation_carries_no_secret():
    """The identity of a session is written in the project and in the archive: no user:password@, no ?api-key=."""
    def context(url):
        return chat_controller.AgentChatController._session_context(
            SimpleNamespace(target=url, authcfg="cfg1", send_values=True))
    kept = context("https://user:s3cretpass@cloud.example.org/v1/?api-key=K123456789#frag")
    assert "s3cretpass" not in kept and "K123456789" not in kept and "cloud.example.org/v1" in kept
    assert context("https://cloud.example.org/v1/") == context("https://cloud.example.org/v1")


def test_the_layout_menu_of_a_chart_shows_an_ampersand_and_goes_once_closed(monkeypatch):
    """Audit of 2026-11-30 (W10/W11): one menu more kept by the panel at each click, and "A & B" shown as "A _B"
    (the & a shortcut); the layout is still the one of its own name."""
    menus = []

    class Menu:
        def __init__(self, parent):
            self.actions, self.deleted = [], False
            menus.append(self)

        def addAction(self, text):
            action = SimpleNamespace(text=text, slots=[], setEnabled=lambda on: None)
            action.triggered = SimpleNamespace(connect=action.slots.append)
            self.actions.append(action)
            return action

        def exec(self, _point):
            self.actions[0].slots[0]()  # the user picks the first layout

        def deleteLater(self):
            self.deleted = True

    monkeypatch.setattr(sys.modules["qgis.PyQt.QtWidgets"], "QMenu", Menu, raising=False)
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.public_api.layouts",
                        SimpleNamespace(layout_names=lambda: ["Roads & rivers"]))
    monkeypatch.setitem(sys.modules, f"{_PKG}.ui.widgets", types.ModuleType(f"{_PKG}.ui.widgets"))
    monkeypatch.setitem(sys.modules, f"{_PKG}.ui.widgets.bubble_menu", SimpleNamespace(bubble=lambda *args: None))
    put = []
    host = SimpleNamespace(panel=SimpleNamespace(_tokens=lambda: {}),
                           _chart_to_layout=lambda chart_id, name: put.append((chart_id, name)))
    button = SimpleNamespace(rect=lambda: SimpleNamespace(bottomLeft=lambda: None), mapToGlobal=lambda point: point)
    chat_controller.AgentChatController._chart_layout_menu(host, "c1", button)
    assert menus[0].actions[0].text == "Roads && rivers"
    assert put == [("c1", "Roads & rivers")]
    assert menus[0].deleted
