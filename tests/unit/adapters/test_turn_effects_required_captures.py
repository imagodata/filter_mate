# -*- coding: utf-8 -*-
"""What a call may change and an undo must put back is read before the call, or the call is refused (audit of
2026-11-30, L7 and L8): the custom panels a widget goes to, the favorites a save_favorite adds. The widgets of the
dashboard of AGENT were read too until 2026-12-13: an old turn that changed them still undoes, without them.

``turn_effects`` is loaded by path under a private package: ``core`` is the real one, QGIS and the project are
stand-ins.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_turn_effects_required_captures_test"


class Project:
    def mapLayers(self):
        return {}

    def mapLayer(self, layer_id):
        return None

    def relationManager(self):
        return types.SimpleNamespace(relations=lambda: {})

    def crs(self):
        return None


def _module(monkeypatch, name, path=None, **attrs):
    module = types.ModuleType(f"{_PKG}{name}")
    module.__path__ = [str(path)] if path else []
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


@pytest.fixture
def effects(monkeypatch):
    project = Project()
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtXml", types.SimpleNamespace(QDomDocument=object))
    _module(monkeypatch, "")
    _module(monkeypatch, ".core", _ROOT / "core")
    for name in (".adapters", ".adapters.agent", ".adapters.public_api"):
        _module(monkeypatch, name)
    _module(monkeypatch, ".adapters.public_api.project_control", crs_definition=lambda crs: "EPSG:4326",
            map_has_layer=lambda: True)
    spec = importlib.util.spec_from_file_location(f"{_PKG}.adapters.agent.turn_effects",
                                                  _ROOT / "adapters" / "agent" / "turn_effects.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    state = types.SimpleNamespace(favorites={})
    monkeypatch.setattr(module, "_favorites_by_id", lambda: state.favorites)
    monkeypatch.setattr(module, "_favorites_service", lambda: None)
    state.module = module
    state.new = lambda: module.EffectsRecorder(settings=False)
    return state


def _call(tool, **arguments):
    return types.SimpleNamespace(name=tool, arguments=arguments)


def test_the_widgets_of_the_former_dashboard_are_neither_read_nor_recorded(effects):
    """The dashboard is a custom panel since 2026-12-13: an entry left in the project is not the turn's to undo."""
    assert not hasattr(effects.module, "_widgets_text") and not hasattr(effects.new(), "keep_widgets")
    recorder = effects.new()
    recorder.before_call(_call("zoom_to"))
    assert recorder.finish() == ()


@pytest.mark.parametrize("undo", [True, False])
def test_an_old_turn_that_changed_the_dashboard_undoes_without_it(effects, undo):
    """A turn of the session made before the update (its effects in memory): the widgets effect is passed over, quietly,
    the rest of the turn is undone (and applied again) as before."""
    old = (("widgets", "", '[]', '[{"id": "w1", "kind": "stat", "layer_id": "L1"}]'),)
    assert effects.module.apply_effects(old, undo=undo) == ([], [])
    assert effects.module.apply_effects(old, undo=undo, presence=False, edits=False) == ([], [])


def test_favorites_that_cannot_be_read_refuse_save_favorite(effects):
    """Not bound (or no service): the favorite it would save could not be told from the others, nor undone."""
    effects.favorites = None
    with pytest.raises(ValueError, match="favorites"):
        effects.new().before_call(_call("save_favorite", name="mine"))


def test_favorites_not_bound_yet_are_bound_to_the_project_on_screen_first(effects, monkeypatch):
    """After Project > Close no project is bound until a favorite is written: the one about to be saved binds it. The
    call is not refused for that; the favorites are read once bound."""
    effects.favorites = None

    def bind():
        effects.favorites = {}
        return True

    monkeypatch.setattr(effects.module, "_favorites_service", lambda: types.SimpleNamespace(bind_if_needed=bind))
    recorder = effects.new()
    recorder.before_call(_call("save_favorite", name="mine"))
    favorite = types.SimpleNamespace(name="mine", to_dict=lambda: {"id": "f1", "name": "mine"})
    effects.favorites = {"f1": favorite}
    recorder.after_call()
    assert recorder.finish() == (("favorite", "", {"id": "f1", "name": "mine"}, "", "mine"),)


def test_a_favorite_saved_by_the_turn_is_recorded(effects):
    recorder = effects.new()
    recorder.before_call(_call("save_favorite", name="mine"))
    favorite = types.SimpleNamespace(name="mine", to_dict=lambda: {"id": "f1", "name": "mine"})
    effects.favorites = {"f1": favorite}
    recorder.after_call()
    assert recorder.finish() == (("favorite", "", {"id": "f1", "name": "mine"}, "", "mine"),)


@pytest.mark.parametrize("arguments", [{}, {"module": "m1"}])
def test_a_widget_asked_with_or_without_a_panel_keeps_the_panels_for_the_undo(effects, monkeypatch, arguments):
    """create_widget without module makes a row of the panel open, or a new panel: undone with the turn (PR 4)."""
    from fm_turn_effects_required_captures_test.core.modules import model
    panels = {"now": [{"id": "m1", "title": "Zones", "place": "bottom", "icon": model.DEFAULT_ICON, "rows": []}]}
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.store", read_modules=lambda project=None: list(panels["now"]),
            writable=lambda project=None: True, direct=lambda project=None: False)
    recorder = effects.new()
    before = model.dumps(panels["now"])
    recorder.before_call(_call("create_widget", kind="stat", layer="communes", **arguments))
    panels["now"] = model.with_module(panels["now"], model.make_module(panels["now"], "communes", auto=True))
    assert recorder.finish() == (("modules", "", before, model.dumps(panels["now"])),)


@pytest.mark.parametrize("after", [True, False])
def test_filter_directly_set_by_the_turn_is_recorded_after_the_panels(effects, monkeypatch, after):
    """« Filter directly » is an entry of the project beside the panels (``store.direct``): a turn that set it with
    ``auto`` keeps what it was, after the panels; a turn that left it as it was keeps nothing of it."""
    from fm_turn_effects_required_captures_test.core.modules import model
    panels = {"now": [{"id": "m1", "title": "Zones", "place": "bottom", "icon": model.DEFAULT_ICON, "rows": []}]}
    option = {"on": False}
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.store", read_modules=lambda project=None: list(panels["now"]),
            writable=lambda project=None: True, direct=lambda project=None: option["on"])
    recorder = effects.new()
    before = model.dumps(panels["now"])
    recorder.before_call(_call("set_module", module_id="m1", auto=after))
    panels["now"] = model.changed_module(panels["now"], "m1", auto=after)
    option["on"] = after
    modules = ("modules", "", before, model.dumps(panels["now"]))
    assert recorder.finish() == ((modules, ("direct", "", False, True)) if after else
                                 ((modules,) if modules[2] != modules[3] else ()))


def test_a_panel_made_without_auto_keeps_no_option(effects, monkeypatch):
    """In a project of before the option is read from the panels (``store.direct``): a call that does not ask it keeps
    nothing of it, even when the panels it makes or removes change what is read."""
    from fm_turn_effects_required_captures_test.core.modules import model
    panels = {"now": [{"id": "m1", "title": "Zones", "place": "bottom", "icon": model.DEFAULT_ICON, "rows": [],
                       "auto": True}]}
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.store", read_modules=lambda project=None: list(panels["now"]),
            writable=lambda project=None: True,
            direct=lambda project=None: any(tab.get("auto") for tab in panels["now"]))
    recorder = effects.new()
    before = model.dumps(panels["now"])
    recorder.before_call(_call("remove_module", module_id="m1"))
    panels["now"] = []
    assert recorder.finish() == (("modules", "", before, model.dumps([])),)


@pytest.mark.parametrize("now, gone, left", [
    ({}, True, False),  # as the turn made it
    ({"id": "of the copy"}, True, False),
    ({"id": "of the copy", "expression": "re-written"}, False, False),  # another one, of this name
    ({"expression": "re-written"}, False, True)])
def test_the_favorite_of_a_turn_is_undone_in_a_project_saved_as_another_since(effects, monkeypatch, now, gone, left):
    """2026-12-24: « Save as » gives other ids to the favorites; the undo found none, and said nothing."""
    made = dict.fromkeys(effects.module._FAVORITE_FIELDS, None)
    made.update(id="f1", name="mine", expression="1")
    held = {}
    favorite = types.SimpleNamespace(**{**made, **now})
    held[favorite.id] = favorite
    service = types.SimpleNamespace(
        get_favorite=held.get, remove_favorite=lambda found: held.pop(found, None) is not None,
        get_favorite_by_name=lambda name: next((item for item in held.values() if item.name == name), None))
    monkeypatch.setattr(effects.module, "_favorites_service", lambda: service)
    done, not_done = effects.module.apply_effects((("favorite", "", made, "", "mine"),), True)
    assert (held == {}) is gone and list(done) == (["mine"] if gone else []) and list(not_done) == (["mine"] if left else [])
