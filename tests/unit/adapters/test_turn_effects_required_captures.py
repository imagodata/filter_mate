# -*- coding: utf-8 -*-
"""What a call may change and an undo must put back is read before the call, or the call is refused (audit of
2026-11-30, L7 and L8): the widgets of the project, the favorites a save_favorite adds.

``turn_effects`` is loaded by path under a private package: ``core`` is the real one, QGIS and the project are
stand-ins.
"""
import copy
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
    state = types.SimpleNamespace(widgets='[]', favorites={})
    monkeypatch.setattr(module, "_widgets_text", lambda project: state.widgets)
    monkeypatch.setattr(module, "_favorites_by_id", lambda: state.favorites)
    monkeypatch.setattr(module, "_favorites_service", lambda: None)
    state.module = module
    state.new = lambda: module.EffectsRecorder(settings=False)
    return state


def _call(tool, **arguments):
    return types.SimpleNamespace(name=tool, arguments=arguments)


def test_widgets_that_cannot_be_read_refuse_the_call(effects):
    """Read again at the next call, they would be what this one already made of them: its change never undone."""
    effects.widgets = None
    with pytest.raises(ValueError, match="widgets"):
        effects.new().before_call(_call("zoom_to"))


def test_the_widgets_read_before_a_filter_let_run_stay_the_turns(effects):
    """A filter runs though its capture failed (turn_checkpoint): what it read before it is kept."""
    recorder = effects.new()
    attempt = copy.deepcopy(recorder)
    attempt._widgets = '["before the filter"]'  # read, then another capture of the same call failed
    recorder.keep_widgets(attempt)
    effects.widgets = '["the filter let one go"]'
    recorder.before_call(_call("zoom_to"))
    assert recorder.finish() == (("widgets", "", '["before the filter"]', '["the filter let one go"]'),)


def test_widgets_not_read_before_a_filter_let_run_are_never_read_later(effects):
    recorder = effects.new()
    recorder.keep_widgets(copy.deepcopy(recorder))  # the filter's capture could not read them
    effects.widgets = '["the filter let one go"]'
    recorder.before_call(_call("zoom_to"))  # neither refused nor read now: they would be the filter's
    effects.widgets = '["moved again"]'
    assert recorder.finish() == ()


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
            writable=lambda project=None: True)
    recorder = effects.new()
    before = model.dumps(panels["now"])
    recorder.before_call(_call("create_widget", kind="stat", layer="communes", **arguments))
    panels["now"] = model.with_module(panels["now"], model.make_module(panels["now"], "communes", auto=True))
    assert recorder.finish() == (("modules", "", before, model.dumps(panels["now"])),)
