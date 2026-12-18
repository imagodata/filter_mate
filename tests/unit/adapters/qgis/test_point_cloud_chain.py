# -*- coding: utf-8 -*-
"""Terrain, buildings and trees of a point cloud: the pipeline asked from PDAL, the way chosen, what is found.

PDAL is not run and GDAL is not needed: the grids are given. In QGIS, with both, on a cloud made for it:
tests/qgis_headless/check_point_cloud_chain.py. On real tiles: scripts/lidar_chain/.
"""
import importlib.util
import pathlib
import sys

import pytest

np = pytest.importorskip("numpy")

pytestmark = pytest.mark.unit


def _fakes():
    if "fm_coverage_fakes" not in sys.modules:
        spec = importlib.util.spec_from_file_location("fm_coverage_fakes", pathlib.Path(__file__).with_name("coverage_fakes.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["fm_coverage_fakes"] = module
        spec.loader.exec_module(module)
    return sys.modules["fm_coverage_fakes"]


fk = _fakes()
chain = fk.load("point_cloud_chain")
terrain = fk.load("point_cloud_terrain")
pdal_cli = fk.load("pdal_cli")

BOUNDS = (1000.0, 2000.0, 1040.0, 2030.0)


class TestGrid:
    def test_covers_the_area_on_the_multiples_of_a_cell(self):
        grid = chain.plan_grid((1000.2, 2000.0, 1009.9, 2004.6))
        assert (grid.left, grid.bottom, grid.columns, grid.rows) == (1000.0, 2000.0, 20, 10)
        assert grid.transform == (1000.0, 0.5, 0.0, 2005.0, 0.0, -0.5) and grid.bounds == (1000.0, 2000.0, 1010.0, 2005.0)

    @pytest.mark.parametrize("bounds, reason", [
        ((0, 0, 0, 10), 'area'), ((0, 0, float('nan'), 10), 'area'), ((0, 0, float('inf'), 10), 'area'),
        ((0, 0, 3000, 1500), 'too_large')])
    def test_an_area_it_does_not_read(self, bounds, reason):
        with pytest.raises(chain.ChainError) as error:
            chain.plan_grid(bounds)
        assert error.value.reason == reason

    def test_a_tile_of_two_kilometres_is_read_whole(self):
        assert chain.plan_grid((0, 0, 2000, 2000)).columns == 4000


class TestPipeline:
    def _stages(self, classes, source='/data/tile.copc.laz'):
        return chain.stages(source, chain.plan_grid(BOUNDS), '/out', classes)

    def test_with_classes_nothing_is_classified_again(self):
        stages = self._stages(True)
        assert [stage['type'] for stage in stages[:2]] == ['readers.copc', 'filters.expression']
        assert 'threads' not in stages[0] and stages[0]['bounds']
        assert 'ReturnNumber > 0' in stages[1]['expression'] and 'Classification != 7' in stages[1]['expression']
        assert not [stage for stage in stages if stage['type'] in ('filters.smrf', 'filters.assign')]
        assert {pathlib.PurePath(stage['filename']).stem for stage in stages[2:]} == {
            'ground', 'top', 'points', 'several', 'ground_points', 'building', 'vegetation'}

    def test_without_classes_those_of_the_file_are_erased_first(self):
        stages = self._stages(False)
        assert [stage['type'] for stage in stages[1:4]] == ['filters.expression', 'filters.assign', 'filters.smrf']
        assert stages[1]['expression'] == 'ReturnNumber > 0'  # the noise of the file is not known either
        assert stages[2]['value'] == 'Classification = 0'
        assert {key: stages[3][key] for key in terrain.SMRF} == terrain.SMRF  # the settings measured
        assert {pathlib.PurePath(stage['filename']).stem for stage in stages[4:]} == {'ground', 'top', 'points', 'several'}

    def test_every_grid_is_the_same(self):
        grids = [stage for stage in self._stages(True) if stage['type'] == 'writers.gdal']
        assert {(s['origin_x'], s['origin_y'], s['width'], s['height'], s['resolution']) for s in grids} == {
            (1000.0, 2000.0, 80, 60, 0.5)}
        assert all(s['binmode'] for s in grids)  # the points of a cell only, as measured


def _grids(shape=(60, 80), classes=True, ground_points=1000, building=False, vegetation=False):
    """A plain at 100 m, four points a cell; a block of 8 m, a ball 7 m high."""
    top = np.full(shape, 100.0, dtype=np.float32)
    several, points = np.zeros(shape, dtype=np.uint32), np.full(shape, 4, dtype=np.uint32)
    roof = np.zeros(shape, dtype=bool)
    roof[10:34, 10:40] = True
    top[roof] = 108.0
    rows, columns = np.indices(shape)
    distance = np.hypot(rows - 45, columns - 60) * 0.5
    crown = distance < 3
    rng = np.random.default_rng(1)
    top[crown] = (105 + 2 * np.sqrt(1 - (distance[crown] / 3) ** 2) + rng.normal(0, 0.5, int(crown.sum()))).astype(np.float32)
    several[crown] = 3
    ground = np.where(roof | crown, np.nan, 100.0).astype(np.float32)
    grids = {'ground': ground, 'top': top, 'points': points, 'several': several}
    if classes:
        grids['ground_points'] = np.zeros(shape, dtype=np.uint32)
        grids['ground_points'].ravel()[:ground_points] = 4
        grids['building'] = np.where(roof & building, 4, 0).astype(np.uint32)
        grids['vegetation'] = np.where(crown & vegetation, top, np.nan).astype(np.float32)
    return grids, roof, crown


def _labels(mask):
    """Number of the patch of each cell of ``mask``, cells joined by their sides."""
    mask = np.asarray(mask, dtype=bool)
    labels, number = np.zeros(mask.shape, dtype=np.int32), 0
    for start in zip(*np.nonzero(mask)):
        if labels[start]:
            continue
        number += 1
        labels[start], queue = number, [start]
        while queue:
            row, column = queue.pop()
            for place in ((row - 1, column), (row + 1, column), (row, column - 1), (row, column + 1)):
                if 0 <= place[0] < mask.shape[0] and 0 <= place[1] < mask.shape[1] and mask[place] and not labels[place]:
                    labels[place] = number
                    queue.append(place)
    return labels


@pytest.fixture
def reads(monkeypatch):
    """The reads asked, each answered by the grids of ``given``; patches and holes without GDAL."""
    asked, given = [], {}

    def patches(mask, fill=False):
        if fill:  # what the outside does not reach by the sides
            outside = _labels(~np.pad(np.asarray(mask, dtype=bool), 1))
            mask = (outside != outside[0, 0])[1:-1, 1:-1]
        return _labels(mask)

    def filled(values):
        return np.where(np.isfinite(values), values, np.float32(np.nanmean(values)))

    def run(source, grid, classes, is_canceled):
        asked.append(classes)
        return given[classes]

    monkeypatch.setattr(terrain, 'patches', patches)
    monkeypatch.setattr(terrain, 'filled', filled)
    monkeypatch.setattr(chain, '_run', run)
    return asked, given


class TestWay:
    def test_the_classes_when_the_file_has_its_ground(self, reads):
        asked, given = reads
        given[True], roof, crown = _grids(building=True, vegetation=True)
        result = chain.compute('/data/tile.laz', BOUNDS)
        assert asked == [True]
        assert result.ground_from_classes and result.buildings_from_classes and result.trees_from_classes
        assert ((result.buildings > 0) == roof).all() and len(np.unique(result.trees[crown])) <= 2
        assert result.trees[45, 60] and not result.trees[~crown].any()

    def test_found_again_when_it_has_not(self, reads):
        asked, given = reads
        given[True], roof, crown = _grids(ground_points=0)
        given[False] = _grids(classes=False)[0]
        result = chain.compute('/data/tile.laz', BOUNDS)
        assert asked == [True, False]
        assert not (result.ground_from_classes or result.buildings_from_classes or result.trees_from_classes)
        assert (result.buildings > 0)[roof].mean() > 0.9 and not (result.buildings > 0)[~roof].any()
        assert result.trees[45, 60] and not result.trees[roof].any()  # a roof is no tree

    def test_the_file_only(self, reads):
        asked, given = reads
        given[True] = _grids(ground_points=0)[0]
        with pytest.raises(chain.ChainError) as error:
            chain.compute('/data/tile.laz', BOUNDS, chain.FROM_CLASSES)
        assert error.value.reason == 'no_ground' and asked == [True]

    def test_not_the_classes(self, reads):
        asked, given = reads
        given[False] = _grids(classes=False)[0]
        chain.compute('/data/tile.laz', BOUNDS, chain.WITHOUT_CLASSES)
        assert asked == [False]

    def test_a_ground_alone_leaves_the_rest_to_the_shapes(self, reads):
        asked, given = reads
        given[True], roof, _crown = _grids()
        result = chain.compute('/data/tile.laz', BOUNDS)
        assert asked == [True] and result.ground_from_classes
        assert not result.buildings_from_classes and not result.trees_from_classes
        assert (result.buildings > 0)[roof].mean() > 0.9 and result.trees[45, 60]

    def test_what_is_not_asked_is_not_looked_for(self, reads):
        _asked, given = reads
        given[True] = _grids(building=True, vegetation=True)[0]
        result = chain.compute('/data/tile.laz', BOUNDS, want_buildings=False, want_trees=False)
        assert result.buildings is None and result.trees is None and float(np.nanmax(result.height)) == 8.0

    @pytest.mark.parametrize("way, asked_for", [(chain.AUTO, [True]), (chain.WITHOUT_CLASSES, [False])])
    def test_canceled(self, reads, way, asked_for):
        asked, given = reads
        given[True] = given[False] = None
        assert chain.compute('/data/tile.laz', BOUNDS, way).canceled and asked == asked_for

    def test_canceled_between_two_steps(self, reads):
        _asked, given = reads
        given[True] = _grids(building=True, vegetation=True)[0]
        result = chain.compute('/data/tile.laz', BOUNDS, is_canceled=lambda: True)
        assert result.canceled and result.buildings is None

    def test_a_cloud_without_pulses(self, reads):
        _asked, given = reads
        given[True] = _grids()[0]
        given[True]['points'][:] = 0
        with pytest.raises(chain.ChainError) as error:
            chain.compute('/data/photo.laz', BOUNDS)
        assert error.value.reason == 'empty'

    def test_too_many_points_for_the_memory(self, reads):
        asked, _given = reads
        with pytest.raises(chain.ChainError) as error:
            chain.compute('/data/tile.laz', BOUNDS, chain.WITHOUT_CLASSES, expected_points=7e7)
        assert error.value.reason == 'too_many_points' and not asked

    def test_no_pulse_came_back_twice(self, reads):
        _asked, given = reads
        given[False] = _grids(classes=False)[0]
        given[False]['several'][:] = 0
        result = chain.compute('/data/tile.laz', BOUNDS, chain.WITHOUT_CLASSES)
        assert result.single_return and not result.trees.any()

    def test_the_least_building_and_tree(self, reads):
        _asked, given = reads
        given[True] = _grids(building=True, vegetation=True)[0]
        result = chain.compute('/data/tile.laz', BOUNDS, least_building=500.0, least_tree=20.0)
        assert not result.buildings.any() and not result.trees.any()


class TestTerrainPastThePoints:
    def test_is_unknown(self, reads):
        _asked, given = reads
        grids = _grids(shape=(60, 400))[0]
        for name in ('points', 'several'):
            grids[name][:, 100:] = 0
        grids['ground'][:, 100:] = grids['top'][:, 100:] = np.nan
        given[True] = grids
        result = chain.compute('/data/tile.laz', BOUNDS)
        edge = 100 + chain.REACH_CELLS
        assert np.isfinite(result.ground[:, :edge - 1]).all() and np.isnan(result.ground[:, edge + 1:]).all()


class TestRun:
    def test_the_folder_goes_and_the_reason_is_a_word(self, monkeypatch, tmp_path):
        folders = []

        def run(stages, timeout, is_canceled):
            folders.append(pathlib.Path(stages[-1]['filename']).parent)
            return False, 'readers.las: /home/someone/tile.laz'
        monkeypatch.setattr(pdal_cli, 'run_pipeline', run)
        with pytest.raises(chain.ChainError) as error:
            chain._run('/data/tile.laz', chain.plan_grid(BOUNDS), True, None)
        assert error.value.reason == 'pdal' and folders and not folders[0].exists()

    def test_canceled_is_no_error(self, monkeypatch):
        monkeypatch.setattr(pdal_cli, 'run_pipeline', lambda stages, timeout, is_canceled: (False, 'canceled'))
        assert chain._run('/data/tile.laz', chain.plan_grid(BOUNDS), True, lambda: True) is None

    def test_a_format_pdal_does_not_read(self):
        with pytest.raises(chain.ChainError) as error:
            chain._run('/data/tiles.vpc', chain.plan_grid(BOUNDS), True, None)
        assert error.value.reason == 'format'


class TestObjects:
    def test_plain_numbers_the_highest_first(self, monkeypatch):
        """QGIS 3.28 refuses a feature that holds a number of numpy, without an error."""
        labels, height = np.zeros((4, 6), dtype=np.int32), np.zeros((4, 6), dtype=np.float32)
        labels[0, :3], labels[2:, 2:4], labels[3, 5] = 1, 2, 3
        height[labels == 1], height[labels == 2], height[labels == 3] = 5, 9, np.nan
        height[2, 2] = 12
        monkeypatch.setattr(terrain, 'patch_polygons', lambda labels, transform: [(1, b'a'), (2, b'b'), (2, b'c'), (3, b'd')])
        found = chain.objects(labels, height, chain.plan_grid((0, 0, 3, 2)))
        assert [item[:3] for item in found[:2]] == [([b'b', b'c'], 1.0, 12.0), ([b'a'], 0.75, 5.0)]
        assert found[0][3] == 9.0 and found[2][2] != found[2][2]  # one without a height comes last
        assert {type(number) for item in found for number in item[1:]} == {float}


class TestRoughness:
    def test_a_plane_is_smooth_whatever_its_slope(self):
        rows, columns = np.indices((30, 30), dtype=float)
        surface = 100000.0 + 0.8 * rows + 0.3 * columns
        rough = terrain.roughness(surface, np.ones((30, 30), dtype=bool))
        assert np.nanmax(rough) < 1e-3 and np.isfinite(rough[2:-2, 2:-2]).all()

    def test_a_window_half_empty_says_nothing(self):
        surface = np.full((20, 20), np.nan)
        surface[:, :3] = 1.0
        assert np.isnan(terrain.roughness(surface, np.ones((20, 20), dtype=bool))[:, 4]).all()


class TestCrowns:
    def test_two_summits_far_apart_are_two_trees_and_near_ones_one(self):
        rows, columns = np.indices((60, 120))

        def ball(column, high):
            return np.clip(high - np.hypot(rows - 30, columns - column) * 0.5, 0, None)
        far = np.maximum(ball(30, 10), ball(85, 9))
        near = np.maximum(ball(30, 10), ball(34, 9.5))
        assert len(np.unique(terrain.trees(far, far > 0, 0.5))) == 3  # 0, and two trees
        assert len(np.unique(terrain.trees(near, near > 0, 0.5))) == 2

    def test_nothing_wooded(self):
        assert not terrain.trees(np.full((10, 10), np.nan), np.zeros((10, 10), dtype=bool), 0.5).any()

    def test_everything_wooded(self):
        rows, columns = np.indices((20, 20))
        high = 10 - np.hypot(rows - 10, columns - 10) * 0.2
        assert set(np.unique(terrain.trees(high, np.ones((20, 20), dtype=bool), 0.5))) == {1}
