"""Tile filter composition preserves style rules, bounds payloads and keeps undo state."""
import importlib.util
import pathlib
import sys

import pytest

_PATH = pathlib.Path(__file__).resolve().parents[4] / 'adapters/qgis/coverage_layers/vector_tile_filters.py'


def load():
    spec = importlib.util.spec_from_file_location('fm_tile_filters_test', _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rule_filter_cannot_be_widened_by_or():
    module = load()
    assert module.rule_expression('"kind" = \'road\'', '"height" > 3 OR "height" < 0') == (
        '("kind" = \'road\'\n) AND ("height" > 3 OR "height" < 0\n)')


def test_rule_comment_does_not_swallow_added_filter():
    module = load()
    assert '\n) AND (' in module.rule_expression('TRUE -- original rule', 'FALSE')


def test_empty_filter_keeps_original_rule():
    assert load().rule_expression('"kind" = 1', '') == '"kind" = 1'


@pytest.mark.parametrize('previous, operator, expected', [
    ('', 'AND NOT', 'NOT (intersects($geometry, x)\n)'),   # 2026-11-12: it applied the selection
    ('', 'AND', 'intersects($geometry, x)'),
    ('', None, 'intersects($geometry, x)'),
    ('"kind" = 1', 'AND NOT', '("kind" = 1\n) AND NOT (intersects($geometry, x)\n)'),
    ('"kind" = 1', None, 'intersects($geometry, x)'),
])
def test_tile_filter_combination(previous, operator, expected):
    assert load().combined_tile_filter(previous, 'intersects($geometry, x)', operator) == expected


def test_and_not_nothing_keeps_the_previous_tile_filter():
    """2026-11-12 (review): an empty expression became TRUE, and (previous) AND NOT (TRUE) hid everything."""
    assert load().combined_tile_filter('"kind" = 1', '', 'AND NOT') == '"kind" = 1'


def test_vertex_budget_refuses_instead_of_changing_geometry():
    class Shape:
        def constGet(self): return self
        def nCoordinates(self): return 20001
    with pytest.raises(ValueError, match='vertex budget'):
        load().bounded_wkt(Shape())


def test_tile_snapshot_style_is_part_of_history():
    root = _PATH.parents[3]
    spec = importlib.util.spec_from_file_location('fm_tile_snapshot_test', root / 'filtermate_core/domain/filter_state.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    first = module.LayerSnapshot('id', 'vector_tile', renderer_xml='<renderer/>')
    second = module.LayerSnapshot('id', 'vector_tile', renderer_xml='<renderer filter="false"/>')
    assert not first.same_state(second)
    assert module.LayerSnapshot.from_dict(second.to_dict()) == second


def _snapshots():
    spec = importlib.util.spec_from_file_location('fm_tile_fakes', pathlib.Path(__file__).with_name('coverage_fakes.py'))
    fake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fake)
    return fake.load('snapshots'), fake.load('filtermate_core.domain.filter_state').LayerSnapshot


def test_portable_tile_favorite_drops_connection_credentials():
    snapshots, Snapshot = _snapshots()
    state = Snapshot('id', 'vector_tile', source='https://user:password@example.test/{z}?token=secret',
                     provider='xyzvectortiles', derived=True, renderer_xml='<style/>', original_renderer_xml='<base/>')
    portable = snapshots.portable_snapshot(state)
    assert portable.source == portable.provider == ''
    assert portable.renderer_xml == '<style/>'
    assert 'secret' not in str(portable.to_dict())


def test_unfilter_of_bounded_hag_recovers_full_cloud():
    snapshots, Snapshot = _snapshots()
    state = Snapshot('id', 'point_cloud', source='/cache/clipped.copc.laz', provider='copc', derived=True,
                     original_source='/cache/enriched.copc.laz', original_provider='copc',
                     enriched_source='https://example.test/full.copc.laz', enriched_provider='copc',
                     geometry_wkt='POLYGON((0 0,1 0,1 1,0 0))', bounded_enrichment=True)
    base = snapshots.base_snapshot(state)
    assert base.source == 'https://example.test/full.copc.laz'
    assert not base.derived and not base.bounded_enrichment


def test_large_tile_project_backup_is_compact_and_lossless():
    snapshots, Snapshot = _snapshots()

    class Layer:
        value = None
        def setCustomProperty(self, key, value): self.value = value
        def customProperty(self, key): return self.value

    layer = Layer()
    xml = '<renderer>' + '<rule filter="TRUE"/>' * 10000 + '</renderer>'
    state = Snapshot('tile', 'vector_tile', renderer_xml=xml, original_renderer_xml=xml)
    snapshots.DerivedSourceRegistry().record(state, layer)
    assert len(layer.value) < len(xml) // 10
    restored = snapshots._snapshot_of(snapshots._stored_state(layer))
    assert restored == state
    layer.value = 'zlib:invalid!'
    assert snapshots._stored_state(layer) is None


def test_manual_symbology_edit_does_not_make_display_filter_permanent():
    module = load()
    original = '"kind" IS NOT NULL -- user rule'
    added = '"kind" = \'keep\''
    assert module.strip_filter(module.rule_expression(original, added), added) == original
    assert module.strip_filter(added, added) == ''
    assert module.strip_filter('user edited filter', added) == 'user edited filter'
