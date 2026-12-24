# -*- coding: utf-8 -*-
"""The buffer type applies as soon as a buffer is active (2026-10-17).

In FilterMate 5 the buffer type switch is hidden (merged into the buffer
value row); ``has_buffer_type`` stayed False after a layer change and a
Flat / Square buffer came out Round (story 2, Muret noise).
"""
import re
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parents[4]


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


buffer_builder = _load("fm_test_source_subset_buffer_builder", "filtermate_core/services/source_subset_buffer_builder.py")


def _load_mockup():
    """ui/layout/mockup_layout.py with its sibling packages (as tests/unit/ui/layout/test_mockup_layout.py)."""
    import importlib
    package_name = "fm_test_buffer_type_pkg"
    for name, path in (("", PLUGIN_ROOT), (".ui", PLUGIN_ROOT / "ui"), (".ui.layout", PLUGIN_ROOT / "ui" / "layout"),
                       (".ui.styles", PLUGIN_ROOT / "ui" / "styles")):
        package = types.ModuleType(package_name + name)
        package.__path__ = [str(path)]
        sys.modules[package_name + name] = package
    return importlib.import_module(f"{package_name}.ui.layout.mockup_layout")


mockup = _load_mockup()


def _extract(**filtering):
    return buffer_builder.SourceSubsetBufferBuilder()._extract_buffer_type(filtering)


@pytest.mark.parametrize("filtering, expected_type, expected_segments", [
    # the hidden switch left False, a buffer active: the panel's type applies
    ({"has_buffer_value": True, "has_buffer_type": False, "buffer_type": "Flat", "buffer_segments": 8}, 1, 8),
    ({"has_buffer_value": True, "has_buffer_type": False, "buffer_type": "Square"}, 2, 8),
    ({"has_buffer_value": True, "has_buffer_type": True, "buffer_type": "Flat"}, 1, 8),
    # older layers / favorites with the switch on: unchanged
    ({"has_buffer_value": False, "has_buffer_type": True, "buffer_type": "Flat"}, 1, 8),
    # the segments an older layer saved are its own
    ({"has_buffer_value": True, "has_buffer_type": True, "buffer_type": "Round", "buffer_segments": 5}, 0, 5),
    # no buffer at all: default Round, 8 segments (5 until 24/12/2026: a round buffer missed 2 trees of 40)
    ({"has_buffer_value": False, "has_buffer_type": False, "buffer_type": "Flat"}, 0, 8),
])
def test_buffer_type_applies_with_an_active_buffer(filtering, expected_type, expected_segments):
    result = _extract(**filtering)
    assert result == {"type": expected_type, "segments": expected_segments}


_FIVE = re.compile(r"quad_segs=5\b|segments['\"]?\s*(:\s*int\s*)?[=,:]\s*5\b|segments\s+or\s+5\b|else\s+5\b")


def test_no_buffer_is_born_with_five_segments():
    """8 segments per quarter circle wherever a buffer is drawn without the panel saying how many, as GEOS and
    PostGIS do: with 5, a round buffer kept 38 trees of 40 (16/12/2026; audit of 23/12/2026, B3)."""
    found = []
    sources = [PLUGIN_ROOT / "filter_mate_dockwidget.py", PLUGIN_ROOT / "filter_mate_app.py"]
    for folder in ("adapters", "core", "filtermate_core", "infrastructure", "ui"):
        sources.extend(sorted((PLUGIN_ROOT / folder).rglob("*.py")))
    for path in sources:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "segment" in line.lower() and _FIVE.search(line):
                found.append(f"{path.relative_to(PLUGIN_ROOT).as_posix()}:{number}: {line.strip()}")
    assert not found, "\n".join(found)
    form = (PLUGIN_ROOT / "filter_mate_dockwidget_base.ui").read_text(encoding="utf-8")
    spin = form[form.index('name="mQgsSpinBox_filtering_buffer_segments"'):]
    spin = spin[:spin.index("</widget>")]
    assert re.search(r'<property name="value">\s*<number>8</number>', spin)
    new_layer = (PLUGIN_ROOT / "core" / "tasks" / "layer_management_task.py").read_text(encoding="utf-8")
    assert '"buffer_segments":8,' in new_layer


def test_the_dock_writes_the_end_of_a_buffer_by_a_signal_of_its_own():
    """The signal manager connects the slot of the dock only where the signal has no listener yet
    (``isSignalConnected``). The row of the buffer and the cards of the duo listen to ``currentIndexChanged``: moved
    there, the write of the end was never connected and the layer kept « Round » under a combo that said « Square »
    (bench ``check_native_duo``, 24/12/2026). And it is the key of the entry that is written, not its word."""
    declared = (PLUGIN_ROOT / "ui" / "managers" / "configuration_manager.py").read_text(encoding="utf-8")
    block = declared.split('"BUFFER_TYPE": {', 1)[1].split('"BUFFER_SEGMENTS": {', 1)[0]
    assert '"currentTextChanged"' in block and '"currentIndexChanged"' not in block
    assert "combo_keys.chosen_key(d.comboBox_filtering_buffer_type)" in block
    for path, listened in (("ui/layout/mockup_layout.py", "combo.currentIndexChanged.connect(type_changed)"),
                           ("ui/layout/native_filtering.py", "self._of(ENDS).currentIndexChanged.connect(")):
        source = (PLUGIN_ROOT / path).read_text(encoding="utf-8")
        assert listened in source, path
        assert "currentTextChanged.connect(type_changed)" not in source


def test_the_task_hands_the_end_cap_to_the_backends():
    source = (PLUGIN_ROOT / "core" / "tasks" / "filter_task.py").read_text(encoding="utf-8")
    assert "self.task_parameters['buffer_endcap_style'] = BUFFER_ENDCAP_STYLES.get(self.param_buffer_type, 'round')" in source
    assert "self.task_parameters['buffer_segments'] = self.param_buffer_segments" in source
    assert "BUFFER_ENDCAP_STYLES = {0: 'round', 1: 'flat', 2: 'square'}" in source


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


class _Button:
    def __init__(self, checked=False):
        self.checked = checked
        self.toggled = _Signal()

    def isChecked(self):
        return self.checked

    def setChecked(self, value):
        if value != self.checked:
            self.checked = value
            self.toggled.emit(value)


class _Combo:
    def __init__(self):
        self.currentIndexChanged = _Signal()


class _Spin:
    def __init__(self):
        self.valueChanged = _Signal()


def _linked(value_checked=False, type_checked=False):
    value, kind, combo, segments = _Button(value_checked), _Button(type_checked), _Combo(), _Spin()
    mockup.link_buffer_type_to_value(value, kind, combo, segments)
    return value, kind, combo, segments


def test_type_switch_follows_the_value_switch():
    value, kind, _, _ = _linked()
    value.setChecked(True)
    assert kind.isChecked()
    value.setChecked(False)
    assert not kind.isChecked()


def test_changing_the_type_with_an_active_buffer_turns_the_type_switch_on():
    value, kind, combo, segments = _linked(value_checked=True, type_checked=False)
    combo.currentIndexChanged.emit(1)  # Flat
    assert kind.isChecked()
    kind.checked = False
    segments.valueChanged.emit(8)
    assert kind.isChecked()


def test_changing_the_type_without_a_buffer_leaves_it_off():
    _, kind, combo, _ = _linked(value_checked=False, type_checked=False)
    combo.currentIndexChanged.emit(2)
    assert not kind.isChecked()
