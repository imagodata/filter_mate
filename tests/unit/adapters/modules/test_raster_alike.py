# -*- coding: utf-8 -*-
"""The objects of an orthophoto like the one clicked (adapters/modules/raster_alike.py), and what it takes of the
similar objects of EXPLORING (adapters/qgis/coverage_layers/segmentation.py), on fakes of QGIS."""
import importlib.util
import pathlib
import random
import re
import sys
import types

import pytest

np = pytest.importorskip("numpy")

pytestmark = pytest.mark.unit


def _fakes():
    if "fm_coverage_fakes" not in sys.modules:
        path = pathlib.Path(__file__).resolve().parents[1] / "qgis" / "coverage_fakes.py"
        spec = importlib.util.spec_from_file_location("fm_coverage_fakes", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules["fm_coverage_fakes"] = module
        spec.loader.exec_module(module)
    return sys.modules["fm_coverage_fakes"]


fk = _fakes()
fk.load("adapters.qgis.python_dependencies")  # model_state() asks it; loaded here for its real QgsTask base
segmentation = fk.load("segmentation")
raster_adapter = fk.load("raster_adapter")
zoned_selection = fk.load("zoned_selection")
criteria = fk.load("filtermate_core.domain.raster_filter_criteria")
alike = fk.load("adapters.modules.raster_alike")
raster_object = sys.modules[fk.PACKAGE + ".adapters.modules.raster_object"]
similar_objects = sys.modules[fk.PACKAGE + ".core.modules.similar_objects"]


# --- the object laid on the pixels of its window -----------------------------------------------------------------


def ray_cast(rings, x, y):
    """Whether ``(x, y)`` is inside ``rings`` by the even-odd rule: the reference of the mask."""
    odd = False
    for ring in rings:
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                odd = not odd
    return odd


def square(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


class TestObjectMask:
    def window(self):
        return segmentation.SegmentationWindow(0.0, 8.0, 1.0, 8)  # x 0..8, y 0..8, the first row at y 8

    def test_the_pixels_of_a_square(self):
        mask = alike.object_mask([square(2.0, 2.0, 5.0, 5.0)], self.window())
        expected = np.zeros((8, 8), dtype=bool)
        expected[3:6, 2:5] = True  # rows from y 5 down to y 2
        assert mask.dtype == bool and mask.shape == (8, 8) and (mask == expected).all()

    def test_a_hole_is_left_out_whichever_way_it_turns(self):
        for hole in (square(3.0, 3.0, 5.0, 5.0), square(3.0, 3.0, 5.0, 5.0)[::-1]):
            mask = alike.object_mask([square(1.0, 1.0, 7.0, 7.0), hole], self.window())
            assert mask[1:7, 1:7].sum() == 36 - 4 and not mask[3:5, 3:5].any()

    def test_the_part_past_the_window_is_cut(self):
        mask = alike.object_mask([square(-3.0, -3.0, 2.0, 10.0)], self.window())
        assert mask[:, :2].all() and not mask[:, 2:].any()

    def test_beside_the_window_nothing(self):
        assert not alike.object_mask([square(20.0, 20.0, 30.0, 30.0)], self.window()).any()
        assert not alike.object_mask([square(-30.0, 2.0, -20.0, 5.0)], self.window()).any()

    def test_a_centre_on_a_side_is_in_on_the_left_and_the_top_only(self):
        mask = alike.object_mask([square(1.5, 1.5, 3.5, 3.5)], segmentation.SegmentationWindow(0.0, 5.0, 1.0, 5))
        # centres at 0.5, 1.5... of the pixels, sides on those of the columns 1 and 3 and of the rows 1 and 3
        assert [list(map(int, row)) for row in mask] == [[0] * 5, [0, 1, 1, 0, 0], [0, 1, 1, 0, 0], [0] * 5, [0] * 5]

    def test_as_a_ray_cast_on_any_polygon(self):
        rng = random.Random(5)
        window = segmentation.SegmentationWindow(100.0, 132.0, 0.5, 64)
        for _attempt in range(6):
            rings = []
            for _part in range(rng.randint(1, 3)):
                cx, cy = rng.uniform(98.0, 134.0), rng.uniform(98.0, 134.0)
                count = rng.randint(3, 14)
                angles = sorted(rng.uniform(0, 2 * np.pi) for _ in range(count))
                rings.append([(cx + r * np.cos(a), cy + r * np.sin(a))
                              for a, r in ((a, rng.uniform(1.0, 12.0)) for a in angles)])
            mask = alike.object_mask(rings, window)
            expected = np.array([[ray_cast(rings, *window.to_map(column + 0.5, row + 0.5)) for column in range(64)]
                                 for row in range(64)])
            assert expected.any() and not expected.all() and (mask == expected).all()

    def test_the_rings_of_a_multipolygon(self):
        hole = [fk.FakePoint(x, y) for x, y in square(3, 3, 4, 4)]
        part = types.SimpleNamespace(isEmpty=lambda: False,
                                     asPolygon=lambda: [[fk.FakePoint(x, y) for x, y in square(1, 1, 5, 5)], hole])
        empty = types.SimpleNamespace(isEmpty=lambda: True, asPolygon=lambda: [])
        shape = types.SimpleNamespace(isMultipart=lambda: True, asGeometryCollection=lambda: [part, empty, part])
        rings = alike._rings(shape)
        assert len(rings) == 4 and rings[1] == square(3.0, 3.0, 4.0, 4.0)


# --- the objects found, as the card holds them -------------------------------------------------------------------


class TestRanked:
    def test_the_most_alike_first_those_without_a_score_last(self):
        features = {"a": np.array([0.0, 1.0]), "b": np.array([1.0, 0.0]), "c": None, "d": np.array([0.6, 0.8])}
        ranked = alike.ranked(["a", "b", "c", "d"], features, np.array([1.0, 0.0]))
        assert [wkt for wkt, _score in ranked] == ["b", "d", "a", "c"]
        assert [score for _wkt, score in ranked] == [pytest.approx(1.0), pytest.approx(0.6), pytest.approx(0.0), None]

    def test_equals_stay_in_the_order_of_the_search(self):
        same = np.array([0.8, 0.6])
        ranked = alike.ranked(["far", "near", "nearer"], {"far": same, "near": same, "nearer": same},
                              np.array([1.0, 0.0]))
        assert [wkt for wkt, _score in ranked] == ["far", "near", "nearer"]

    def test_without_the_features_of_the_clicked_object_none_is_scored(self):
        ranked = alike.ranked(["a", "b"], {"a": np.array([1.0, 0.0]), "b": None}, None)
        assert ranked == [("a", None), ("b", None)]

    def test_a_cosine_rounded_past_one_is_one(self):
        (_wkt, score), = alike.ranked(["a"], {"a": np.array([1.0 + 1e-7, 0.0])}, np.array([1.0, 0.0]))
        assert score == 1.0  # similar_objects drops a score past 1


class TestDescribed:
    @pytest.fixture
    def zones(self, monkeypatch):
        asked = []

        def zone_text(shape, crs, layer, context=None):
            asked.append((shape, crs, layer))
            return ("", None) if shape == "beside" else (f"POLYGON(({shape}))", 2.0 * len(asked))

        monkeypatch.setattr(zoned_selection, "zone_text", zone_text)
        return asked

    def test_each_as_a_zone_of_the_layer_in_its_order(self, zones):
        layer = types.SimpleNamespace(crs=lambda: "EPSG:2154")
        found = alike._described(layer, [("a", 0.9), ("beside", 0.8), ("b", None)])
        assert found == [{"wkt": "POLYGON((a))", "area": 2.0, "score": 0.9},
                         {"wkt": "POLYGON((b))", "area": 6.0, "score": None}]
        assert zones[0] == ("a", "EPSG:2154", layer)  # in the CRS of the layer: not moved

    def test_at_most_what_the_card_keeps_and_no_more_measured(self, zones):
        layer = types.SimpleNamespace(crs=lambda: "EPSG:2154")
        objects = ((str(index), None) for index in range(100))
        found = alike._described(layer, objects)
        assert len(found) == similar_objects.MAX_FOUND == len(zones)
        assert next(objects) == (str(similar_objects.MAX_FOUND), None)  # the others are not even read


# --- the window SAM encoded last ---------------------------------------------------------------------------------


class TestHeldWindow:
    KEY = ("/data/ortho.tif", "gdal", "<style/>", 7)
    WINDOW = segmentation.SegmentationWindow(94.0, 106.0, 0.5, 16)  # x 94..102, y 98..106

    @pytest.fixture(autouse=True)
    def held(self, monkeypatch):
        monkeypatch.setattr(raster_object, "_encoded", (self.KEY, self.WINDOW, "encoding"))

    def test_the_object_inside_it_at_its_scale(self):
        assert alike._held(self.KEY, 0.5, (98.0, 98.0, 102.0, 102.0)) == (self.WINDOW, "encoding")

    def test_another_source_style_or_model_is_another_picture(self):
        for key in (("/data/other.tif",) + self.KEY[1:], self.KEY[:2] + ("<other/>", 7), self.KEY[:3] + (8,)):
            assert alike._held(key, 0.5, (98.0, 98.0, 102.0, 102.0)) is None

    def test_another_scale(self):
        assert alike._held(self.KEY, 1.0, (98.0, 98.0, 102.0, 102.0)) is None

    def test_an_object_past_the_window(self):
        assert alike._held(self.KEY, 0.5, (98.0, 98.0, 102.5, 102.0)) is None
        assert alike._held(self.KEY, 0.5, (93.0, 99.0, 100.0, 100.0)) is None

    def test_nothing_held(self, monkeypatch):
        monkeypatch.setattr(raster_object, "_encoded", None)
        assert alike._held(self.KEY, 0.5, (98.0, 98.0, 102.0, 102.0)) is None


# --- the search with SAM -----------------------------------------------------------------------------------------


class Shape:
    """A polygon of one ring read from its WKT (QgsGeometry), as the task reads the clicked object."""

    def __init__(self, wkt):
        numbers = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", wkt)]
        self.wkt, self.ring = wkt, list(zip(numbers[::2], numbers[1::2]))

    fromWkt = staticmethod(lambda wkt: Shape(wkt))  # noqa: N815 - QGIS name

    def isEmpty(self):  # noqa: N802 - QGIS name
        return not self.ring

    def isMultipart(self):  # noqa: N802 - QGIS name
        return False

    def asPolygon(self):  # noqa: N802 - QGIS name
        return [[fk.FakePoint(x, y) for x, y in self.ring]]

    def boundingBox(self):  # noqa: N802 - QGIS name
        xs, ys = [x for x, _y in self.ring], [y for _x, y in self.ring]
        return fk.FakeRectangle(min(xs), min(ys), max(xs), max(ys))

    def pointOnSurface(self):  # noqa: N802 - QGIS name
        centre = self.boundingBox().center()
        return types.SimpleNamespace(asPoint=lambda: centre)


class Ortho:
    """An orthophoto of 400 m with pixels of 50 cm."""

    def extent(self):
        return fk.FakeRectangle(0.0, 0.0, 400.0, 400.0)

    def width(self):
        return 800

    def height(self):
        return 800

    def source(self):
        return "/data/ortho.tif"

    def providerType(self):  # noqa: N802 - QGIS name
        return "gdal"

    def crs(self):
        return fk.FakeCrs("EPSG:2154")


REFERENCE = "POLYGON((98 98,102 98,102 102,98 102,98 98))"  # 4 m: 8 pixels of 50 cm


def embedding(rows, columns):
    """A SAM embedding of a window of 16 pixels whose coarse map (4 x 4) points along its channel 0 on these cells,
    along its channel 1 elsewhere."""
    coarse = np.zeros((1, 3, 4, 4), dtype=np.float32)
    coarse[0, 1] = 1.0
    coarse[0, :, rows, columns] = 0.0
    coarse[0, 0, rows, columns] = 1.0
    return {"image_embeddings.0": np.zeros((1, 2, 8, 8), dtype=np.float32), "image_embeddings.1": coarse}


class TestAlikeTask:
    @pytest.fixture
    def world(self, monkeypatch):
        """A raster read as it is, a model of 16 pixels, the colour patches and the drawing recorded."""
        fk.install(monkeypatch, segmentation)
        package = sys.modules[fk.PACKAGE + ".adapters.modules"]
        rows = types.SimpleNamespace(_base_layer=lambda layer: layer if layer.source() else None)
        monkeypatch.setitem(sys.modules, package.__name__ + ".raster_rows", rows)
        monkeypatch.setattr(package, "raster_rows", rows, raising=False)
        monkeypatch.setattr(alike, "QgsGeometry", Shape)
        monkeypatch.setattr(raster_object, "_style_key", lambda layer: "<style/>")
        monkeypatch.setattr(raster_object, "_encoded", None)
        said = types.SimpleNamespace(drawn=[], searched=[], features=[], zones=[], done=[])
        sam = types.SimpleNamespace(input_size=16, embed=lambda rgb: said.drawn.append(rgb) or said.encoding)
        said.sam, said.layer = sam, Ortho()
        monkeypatch.setattr(alike, "raster_look", lambda layer, alpha: {"renderer": "look", "alpha": alpha})
        monkeypatch.setattr(raster_object, "_like", lambda base, layer, x, y: ("like", x, y))
        monkeypatch.setattr(alike, "similar_candidate_points",
                            lambda base, criterion, shape, visible: [(150.0, 150.0), (160.0, 150.0)])
        monkeypatch.setattr(segmentation, "open_drawing", lambda source, key, look: said.drawn.append(look) or "pipe")
        monkeypatch.setattr(alike, "render_drawing", lambda pipe, window, canceled: said.drawn.append(window) or "image")
        monkeypatch.setattr(alike, "image_to_rgb", lambda image: "rgb")

        def peaks(encoding, window, features, visible, shape):
            said.features.append((window, features, visible, shape.wkt))
            return [(170.0, 150.0)]

        def search(task, pipe):
            said.searched.append((pipe, list(task.points)))
            task.wkts = ["far", "near"]
            task.features = {"far": np.array([0.6, 0.8, 0.0]), "near": np.array([1.0, 0.0, 0.0])}
            return True

        def zone_text(shape, crs, layer, context=None):
            said.zones.append(shape.wkt)
            return f"zone {shape.wkt}", 4.0

        monkeypatch.setattr(alike, "feature_candidate_points", peaks)
        monkeypatch.setattr(segmentation.SimilarObjectsTask, "_search", search)
        monkeypatch.setattr(zoned_selection, "zone_text", zone_text)
        return said

    def task(self, world, side=8.0):
        return alike.AlikeTask(world.layer, REFERENCE, [100.0, 100.0], "in view", side, world.sam,
                               lambda task, ok: world.done.append((task, ok)))

    def test_the_settings_of_the_card(self, world):
        task = self.task(world)
        assert task.appearance_min == pytest.approx(similar_objects.LEAST / 100.0) == pytest.approx(0.6)
        assert (task.ratio, task.shape) == ((0.5, 2.0), True)
        assert task.points == [(150.0, 150.0), (160.0, 150.0)]  # the colour patches, read on the main thread
        assert task.reference_wkt == REFERENCE and task.raster == (0.0, 0.0, 400.0, 400.0)

    def test_a_window_around_the_object_drawn_and_encoded_then_kept(self, world):
        world.encoding = embedding(slice(1, 3), slice(1, 3))
        task = self.task(world)
        assert task.click_window is None and task.window == segmentation.SegmentationWindow(96.0, 104.0, 0.5, 16)
        assert task.run()
        assert world.drawn == [{"renderer": "look", "alpha": None}, task.window, "rgb"]  # opened once, drawn, encoded
        assert task.click_window == task.window and task.click_embedding is world.encoding and task.encoded == 1
        assert task.reference_features == pytest.approx([1.0, 0.0, 0.0])  # the object on the cells of its middle
        assert world.features == [(task.window, task.reference_features, "in view", REFERENCE)]
        assert world.searched == [("pipe", [(150.0, 150.0), (160.0, 150.0), (170.0, 150.0)])]
        window, encoding = task.window, task.click_embedding
        task.finished(True)
        assert raster_object._encoded == (("/data/ortho.tif", "gdal", "<style/>", id(world.sam)), window, encoding)
        assert world.done == [(task, True)]
        assert task.found == [{"wkt": "zone near", "area": 4.0, "score": pytest.approx(1.0)},
                              {"wkt": "zone far", "area": 4.0, "score": pytest.approx(0.6)}]
        assert task.click_embedding is None and task.model is None  # some ten megabytes, held by _encoded only

    def test_the_window_of_the_click_serves_again(self, world, monkeypatch):
        held = segmentation.SegmentationWindow(94.0, 106.0, 0.5, 16)  # the object on the cells of its bottom right
        encoding = embedding(slice(2, 4), slice(2, 4))
        key = ("/data/ortho.tif", "gdal", "<style/>", id(world.sam))
        monkeypatch.setattr(raster_object, "_encoded", (key, held, encoding))
        task = self.task(world)
        assert task.click_window is held and task.click_embedding is encoding
        assert task.run() and world.drawn == [{"renderer": "look", "alpha": None}]  # nothing drawn nor encoded
        assert task.reference_features == pytest.approx([1.0, 0.0, 0.0]) and task.encoded == 0
        task.finished(True)
        assert raster_object._encoded == (key, held, encoding)

    def test_a_window_that_does_not_fit_is_drawn_again(self, world, monkeypatch):
        world.encoding = embedding(slice(1, 3), slice(1, 3))
        key = ("/data/ortho.tif", "gdal", "<style/>", id(world.sam))
        for held in (segmentation.SegmentationWindow(99.0, 106.0, 0.5, 16),  # the object past its left side
                     segmentation.SegmentationWindow(90.0, 110.0, 1.25, 16)):  # the map zoomed out since
            monkeypatch.setattr(raster_object, "_encoded", (key, held, "old"))
            task = self.task(world)
            assert task.click_embedding is None and task.run() and task.click_embedding is world.encoding

    def test_a_large_object_gets_a_coarser_window_that_holds_it(self, world):
        large = "POLYGON((94 94,106 94,106 106,94 106,94 94))"  # 12 m: more than the 8 m of the map in view
        task = alike.AlikeTask(world.layer, large, None, "in view", 8.0, world.sam, None)
        assert task.window.cell == pytest.approx(12.0 / segmentation.PROMPT_BOX_FILL / 16)
        assert task.window.contains(94.0, 94.0) and task.window.contains(106.0, 106.0)
        assert self.task(world).window.cell == 0.5  # the object of 4 m: the scale of the map in view

    def test_a_search_stopped_ends_at_once_and_keeps_nothing(self, world):
        task = self.task(world)
        task.stopped = True
        assert task.run() is False and world.drawn == []
        task.click_encoded, task.click_embedding = True, "encoding"  # as if stopped once encoded
        task.finished(False)
        assert raster_object._encoded is None and world.done == [(task, False)] and task.found == []

    def test_a_failure_is_told(self, world, monkeypatch):
        world.encoding = embedding(slice(1, 3), slice(1, 3))
        monkeypatch.setattr(segmentation, "open_drawing", lambda source, key, look: None)
        task = self.task(world)
        assert task.run() is False and task.failure == "the layer could not be opened" and not task.damaged

    def test_the_objects_measured_in_a_layer_gone_are_a_failure(self, world, monkeypatch):
        world.encoding = embedding(slice(1, 3), slice(1, 3))

        def gone(shape, crs, layer, context=None):
            raise RuntimeError("wrapped C/C++ object of type QgsRasterLayer has been deleted")

        monkeypatch.setattr(zoned_selection, "zone_text", gone)
        task = self.task(world)
        assert task.run()
        task.finished(True)
        assert world.done == [(task, False)] and "deleted" in task.failure and task.found == []

    def test_a_raster_or_an_object_that_cannot_be_read(self, world):
        with pytest.raises(ValueError):
            alike.AlikeTask(world.layer, "POLYGON EMPTY", None, "in view", 8.0, world.sam, None)
        unread = Ortho()
        unread.source = lambda: ""
        with pytest.raises(RuntimeError):
            alike.AlikeTask(unread, REFERENCE, None, "in view", 8.0, world.sam, None)

    def test_the_colour_is_read_where_the_object_was_clicked_else_inside_it(self, world, monkeypatch):
        asked = []
        monkeypatch.setattr(alike, "similar_candidate_points",
                            lambda base, criterion, shape, visible: asked.append(criterion) or [])
        self.task(world)
        alike.AlikeTask(world.layer, REFERENCE, None, "in view", 8.0, world.sam, None)
        assert asked == [("like", 100.0, 100.0), ("like", 100.0, 100.0)]
        monkeypatch.setattr(raster_object, "_like", lambda *args: 1 / 0)
        assert self.task(world).points == []  # a raster that cannot be read: the features of SAM still propose places

    def test_started_in_the_queue_of_qgis(self, world, monkeypatch):
        added = []
        manager = types.SimpleNamespace(addTask=added.append)
        monkeypatch.setattr(alike, "QgsApplication", types.SimpleNamespace(taskManager=lambda: manager))
        task = alike.start(world.layer, REFERENCE, [100.0, 100.0], "in view", 8.0, world.sam, None)
        assert added == [task] and isinstance(task, segmentation.SimilarObjectsTask)
        assert not hasattr(task, "cards") and not hasattr(task, "reference") and not hasattr(task, "raster_id")


# --- the search by the colour ------------------------------------------------------------------------------------


class Patch:
    """A patch of pixels (QgsGeometry): its area, its perimeter, a point inside it."""

    def __init__(self, name, area, perimeter, x=0.0, y=0.0):
        self.name, self._area, self._perimeter, self.point = name, area, perimeter, fk.FakePoint(x, y)

    def area(self):
        return self._area

    def length(self):
        return self._perimeter

    def pointOnSurface(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(asPoint=lambda: self.point)

    def __repr__(self):
        return self.name


class TestColourSearch:
    @pytest.fixture
    def world(self, monkeypatch):
        """The roofs of the bench: A clicked (20 x 25 m), B like it, C too small, a strip too long."""
        package = sys.modules[fk.PACKAGE + ".adapters.modules"]
        rows = types.SimpleNamespace(_base_layer=lambda layer: layer)
        monkeypatch.setitem(sys.modules, package.__name__ + ".raster_rows", rows)
        monkeypatch.setattr(package, "raster_rows", rows, raising=False)
        reference = Patch("A", 500.0, 90.0, 22.75, 79.75)
        monkeypatch.setattr(alike, "QgsGeometry", types.SimpleNamespace(
            fromWkt=lambda wkt: types.SimpleNamespace(isEmpty=lambda: not wkt, area=reference.area,
                                                      length=reference.length,
                                                      pointOnSurface=reference.pointOnSurface)))
        monkeypatch.setattr(raster_object, "_like", lambda base, layer, x, y: criteria.RasterSelection(
            band=1, minimum=1.0, maximum=1.0))
        said = types.SimpleNamespace(patches=[], asked=[], outlined=[])

        def patches(layer, criterion, shape, visible, low, high, limit):
            said.asked.append((criterion.seeds, visible, low, high))
            return [part for part in said.patches if low <= part.area() <= high][:limit]

        def outline(base, selection):
            said.outlined.append(selection.seeds)
            part = next(part for part in said.patches if (part.point.x(), part.point.y()) == selection.seeds[0])
            whole = Patch(part.name + "+", part.area() + 1.0, part.length(), part.point.x(), part.point.y())
            return types.SimpleNamespace(geometry=types.SimpleNamespace(isEmpty=lambda: False, **{
                name: getattr(whole, name) for name in ("area", "length", "pointOnSurface")}, name=whole.name),
                truncated=part.name == "cut")

        monkeypatch.setattr(segmentation, "similar_patches", patches)
        monkeypatch.setattr(raster_adapter, "layer_object_geometry", outline)
        monkeypatch.setattr(zoned_selection, "zone_text", lambda shape, crs, layer, context=None: (shape.name, 500.0))
        said.layer = types.SimpleNamespace(crs=lambda: "EPSG:2154")
        return said

    def test_the_roofs_like_the_one_clicked_outlined_as_it_was(self, world):
        world.patches = [Patch("B", 499.0, 90.0, 67.5, 40.0), Patch("C", 224.0, 60.0, 17.5, 32.5),
                         Patch("strip", 399.0, 208.0, 50.0, 15.0)]
        found = alike.colour_search(world.layer, "POLYGON((A))", [22.75, 79.75], "whole photo")
        assert found == [{"wkt": "B+", "area": 500.0, "score": None}]
        assert world.asked == [((), "whole photo", 250.0, 1000.0)]  # half to twice its area
        assert world.outlined == [((67.5, 40.0),)]  # only B is read again, from inside it

    def test_none_in_view(self, world):
        assert alike.colour_search(world.layer, "POLYGON((A))", [22.75, 79.75], "corner") == []

    def test_an_object_cut_at_the_pixels_read_is_left_out(self, world):
        world.patches = [Patch("cut", 500.0, 90.0, 1.0, 1.0), Patch("B", 499.0, 90.0, 67.5, 40.0)]
        assert [item["wkt"] for item in alike.colour_search(world.layer, "POLYGON((A))", None, "view")] == ["B+"]

    def test_no_value_under_the_click(self, world, monkeypatch):
        monkeypatch.setattr(raster_object, "_like", lambda base, layer, x, y: None)
        world.patches = [Patch("B", 499.0, 90.0, 67.5, 40.0)]
        assert alike.colour_search(world.layer, "POLYGON((A))", [22.75, 79.75], "view") == []
        assert alike.colour_search(world.layer, "", [22.75, 79.75], "view") == []


# --- what segmentation.py gives the search -----------------------------------------------------------------------


class Part:
    """A colour patch of the visible map (QgsGeometry)."""

    def __init__(self, area, x, y, touches=False):
        self._area, self.point, self.touches = area, fk.FakePoint(x, y), touches

    def area(self):
        return self._area

    def intersects(self, _other):
        return self.touches

    def pointOnSurface(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(asPoint=lambda: self.point)


def points_before(parts, reference, limit):
    """similar_candidate_points before its patches were taken out of it (032ed6659), on the patches read."""
    inside = reference.pointOnSurface().asPoint()
    points = []
    low = reference.area() * max(segmentation.CANDIDATE_RATIO[0], segmentation.CANDIDATE_MIN_SHARE)
    high = reference.area() * segmentation.CANDIDATE_RATIO[1]
    for part in parts:
        if not low <= part.area() <= high or part.intersects(reference):
            continue
        point = part.pointOnSurface().asPoint()
        points.append(((point.x() - inside.x()) ** 2 + (point.y() - inside.y()) ** 2, (point.x(), point.y())))
    points.sort()
    return [point for _distance, point in points[:limit]]


class TestSimilarPatches:
    @pytest.fixture
    def read(self, monkeypatch):
        fk.install(monkeypatch, segmentation)
        held = types.SimpleNamespace(parts=[], reads=[])

        def selection_geometry(provider, selection, window, width, height, crs_wkt, **kwargs):
            held.reads.append((selection.seeds, kwargs.get("opening")))
            return types.SimpleNamespace(geometry="patches")

        monkeypatch.setattr(raster_adapter, "selection_geometry", selection_geometry)
        monkeypatch.setattr(raster_adapter, "geometry_parts", lambda geometry: list(held.parts))
        held.layer = types.SimpleNamespace(extent=lambda: fk.FakeRectangle(0.0, 0.0, 100.0, 100.0),
                                           width=lambda: 200, height=lambda: 200, dataProvider=lambda: "provider",
                                           crs=lambda: types.SimpleNamespace(toWkt=lambda: ""))
        held.reference = Part(100.0, 50.0, 50.0)
        held.criterion = criteria.RasterSelection(band=1, minimum=1.0, maximum=1.0, seeds=((50.0, 50.0),))
        return held

    def test_the_candidates_as_before(self, read):
        rng = random.Random(3)
        for _attempt in range(10):
            read.parts = [Part(rng.choice([1.0, 5.0, 40.0, 100.0, 1999.0, 2000.0, 2001.0, 5000.0]),
                               50.0 + rng.choice([-1, 1]) * rng.randint(0, 6), 50.0 + rng.randint(-6, 6),
                               touches=rng.random() < 0.2) for _ in range(60)]  # equal distances, other points
            for limit in (5, 120):
                got = segmentation.similar_candidate_points(read.layer, read.criterion, read.reference,
                                                            fk.FakeRectangle(0.0, 0.0, 100.0, 100.0), limit)
                assert got == points_before(read.parts, read.reference, limit)
        assert read.reads[-1] == ((), 1)  # the patches cut at their bridges, read without the seeds

    def test_the_patches_themselves_nearest_first_within_the_areas_given(self, read):
        near, far, small, large, on = (Part(50.0, 52.0, 50.0), Part(50.0, 80.0, 50.0), Part(9.0, 51.0, 50.0),
                                       Part(301.0, 51.0, 51.0), Part(60.0, 50.0, 51.0, touches=True))
        read.parts = [far, small, near, large, on]
        visible = fk.FakeRectangle(0.0, 0.0, 100.0, 100.0)
        assert segmentation.similar_patches(read.layer, read.criterion, read.reference, visible, 10.0, 300.0) == [
            near, far]
        assert segmentation.similar_patches(read.layer, read.criterion, read.reference, visible, 10.0, 300.0, 1) == [
            near]

    def test_beside_the_view_nothing_is_read(self, read):
        visible = fk.FakeRectangle(200.0, 200.0, 300.0, 300.0)
        assert segmentation.similar_patches(read.layer, read.criterion, read.reference, visible, 0.0, 1e9) == []
        assert read.reads == []


class TestAppearanceThreshold:
    @staticmethod
    def task(cls, reference):
        task = object.__new__(cls)
        task.reference_features = np.asarray(reference)
        return task

    def test_a_search_sets_its_own_least_cosine(self):
        features = np.array([0.65, np.sqrt(1 - 0.65 ** 2)])  # a cosine of 0.65 with the clicked object
        exploring = self.task(segmentation.SimilarObjectsTask, [1.0, 0.0])
        assert exploring.appearance_min == segmentation.SIMILAR_APPEARANCE_MIN
        assert not exploring._looks_alike(None, None, features)  # EXPLORING keeps its 0.68
        assert self.task(alike.AlikeTask, [1.0, 0.0])._looks_alike(None, None, features)  # the card shows from 0.60
        exploring.appearance_min = 0.6
        assert exploring._looks_alike(None, None, features)

    def test_the_search_of_exploring_still_tells_why_it_failed(self, monkeypatch):
        monkeypatch.setattr(segmentation, "open_drawing", lambda source, key, look: "pipe")

        def broken(task, pipe):
            raise ValueError("GEOS")

        monkeypatch.setattr(segmentation.SimilarObjectsTask, "_search", broken)
        task = segmentation.SimilarObjectsTask("/data/ortho.tif", "gdal", "renderer",
                                               types.SimpleNamespace(toWkt=lambda: ""), object(), (0.0, 0.0, 8.0, 8.0),
                                               1.0, [(1.0, 1.0)], "POLYGON EMPTY", (0.5, 2.0), False, None)
        assert task.run() is False and task.error == "GEOS" and task.look is None
