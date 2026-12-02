# -*- coding: utf-8 -*-
"""The section registry stays usable without Qt and preserves the plugin's sections."""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_section_registry_test"
for _name, _path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.layout", _ROOT / "ui/layout")):
    _package = types.ModuleType(_PKG + _name)
    _package.__path__ = [str(_path)]
    sys.modules[_PKG + _name] = _package
reg = importlib.import_module(f"{_PKG}.ui.layout.section_registry")


@pytest.fixture
def registry():
    return reg.SectionRegistry(reg.PLUGIN_SECTIONS)


def custom(key="module_m1", stack="bottom"):
    return reg.Section(key, "Zones", "filter_multi.png", stack, custom=True)


def test_the_five_plugin_sections_in_their_order(registry):
    assert registry.keys() == ("agent", "exploring", "filtering", "exporting", "configuration")
    assert registry.keys(stack="top") == ("agent", "exploring")
    assert registry.keys(stack="bottom") == ("filtering", "exporting", "configuration")
    assert registry.get("filtering").title == "FILTERING"
    assert registry.get("unknown") is None


def test_custom_sections_follow_the_plugin_in_each_stack(registry):
    registry.add(custom())
    registry.add(custom("module_m2", "top"))
    assert registry.keys(stack="bottom") == ("filtering", "exporting", "configuration", "module_m1")
    assert registry.keys(stack="top") == ("agent", "exploring", "module_m2")
    assert registry.keys(custom=True) == ("module_m1", "module_m2")
    assert registry.keys(custom=False) == tuple(s.key for s in reg.PLUGIN_SECTIONS)


def test_plugin_sections_cannot_be_removed_changed_or_reordered(registry):
    for section in reg.PLUGIN_SECTIONS:
        with pytest.raises(ValueError):
            registry.remove(section.key)
        with pytest.raises(ValueError):
            registry.change(section.key, title="X")
    registry.reorder(["configuration", "agent"])
    assert registry.keys() == tuple(s.key for s in reg.PLUGIN_SECTIONS)


def test_a_key_is_added_once_and_invalid_stacks_are_refused(registry):
    registry.add(custom())
    with pytest.raises(ValueError):
        registry.add(custom(stack="top"))
    with pytest.raises(ValueError):
        registry.add(custom("bad", "left"))
    with pytest.raises(ValueError):
        registry.change("module_m1", stack="left")
    assert registry.get("module_m1").stack == "bottom"


def test_changes_replace_only_the_requested_fields(registry):
    registry.add(custom())
    registry.change("module_m1", title="Chantiers", stack="top", icon="layers.png")
    assert registry.get("module_m1") == reg.Section("module_m1", "Chantiers", "layers.png", "top", custom=True)
    assert registry.keys(stack="bottom") == ("filtering", "exporting", "configuration")
    registry.remove("module_m1")
    registry.remove("module_m1")
    assert registry.keys(custom=True) == ()


def test_reorder_changes_only_custom_sections_and_keeps_unmentioned_ones(registry):
    for key in ("module_m1", "module_m2", "module_m3"):
        registry.add(custom(key))
    registry.reorder(["module_m3", "agent", "module_m3", "unknown", "module_m1"])
    assert registry.keys(custom=True) == ("module_m3", "module_m1", "module_m2")
    assert registry.keys()[:5] == tuple(s.key for s in reg.PLUGIN_SECTIONS)


def test_key_and_field_views_follow_add_change_remove(registry):
    bottom = reg.KeysView("bottom", registry=registry)
    titles = reg.FieldView("title", registry=registry)
    icons = reg.FieldView("icon", registry=registry)
    assert bottom == ("filtering", "exporting", "configuration")
    assert ("filtering", "exporting", "configuration") == bottom
    assert bottom[0] == "filtering" and len(bottom) == 3
    assert bottom[1:] == ("exporting", "configuration")
    assert bottom + ("x",) == ("filtering", "exporting", "configuration", "x")
    assert ("x",) + bottom == ("x", "filtering", "exporting", "configuration")
    registry.add(custom())
    assert "module_m1" in bottom and bottom[-1] == "module_m1"
    assert titles["module_m1"] == "Zones" and icons["module_m1"] == "filter_multi.png"
    registry.change("module_m1", title="New title", stack="top")
    assert "module_m1" not in bottom and titles["module_m1"] == "New title"
    registry.remove("module_m1")
    assert "module_m1" not in titles and titles.get("module_m1", "fallback") == "fallback"
    with pytest.raises(KeyError):
        titles["module_m1"]


def test_an_empty_registry_is_used_instead_of_the_default():
    registry = reg.SectionRegistry(())
    keys, titles = reg.KeysView(registry=registry), reg.FieldView("title", registry=registry)
    assert len(keys) == len(titles) == 0
    registry.add(custom())
    assert keys == ("module_m1",) and dict(titles) == {"module_m1": "Zones"}
