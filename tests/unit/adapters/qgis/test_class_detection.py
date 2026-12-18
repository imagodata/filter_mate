# -*- coding: utf-8 -*-
"""The detector by class: tiles, what lies past the raster, the mosaic of IGN, the classes of the model."""
import importlib.util
import pathlib
import sys
import types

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
detection = fk.load("class_detection")
flair = fk.load("flair_model")


class Model:
    """The red band is the class."""
    input_size = 512

    def classify(self, rgb):
        assert rgb.shape == (512, 512, 3)
        return rgb[:, :, 0].copy()


def reader(classes, grid):
    """Draws ``classes`` (one cell a pixel) in any window, black past it, as the renderer of QGIS does."""
    def read(x_min, y_max, cell, size):
        column, row = round((x_min - grid.left) / cell), round((grid.top - y_max) / cell)
        image = np.zeros((size, size, 3), dtype=np.uint8)
        r0, c0 = max(0, row), max(0, column)
        part = classes[r0:row + size, c0:column + size]
        image[r0 - row:r0 - row + part.shape[0], c0 - column:c0 - column + part.shape[1], 0] = part
        return image
    return read


class TestGrid:
    def test_from_the_top_left_corner(self):
        grid = detection.plan_grid((1000.0, 2000.0, 1100.0, 2050.0), 0.2)
        assert (grid.columns, grid.rows, grid.left, grid.top) == (500, 250, 1000.0, 2050.0)
        assert grid.geotransform == (1000.0, 0.2, 0.0, 2050.0, 0.0, -0.2)

    def test_the_tiles_cover_it(self):
        grid = detection.DetectionGrid(0.0, 0.0, 0.2, 800, 400)
        tiles = list(grid.tiles(512))
        assert tiles == [(0, 0), (0, 384), (0, 768), (384, 0), (384, 384), (384, 768)] and grid.count(512) == 6

    @pytest.mark.parametrize("bounds", [(0, 0, 0, 10), (0, 0, float("inf"), 10), (float("nan"), 0, 1, 1), (0, 0, 1e5, 1e5)])
    def test_an_area_that_cannot_be_read(self, bounds):
        with pytest.raises(ValueError):
            detection.plan_grid(bounds, 0.2)


class TestClassify:
    @pytest.mark.parametrize("shape", [(700, 900), (384, 384), (30, 5)])
    def test_every_cell_gets_its_class(self, shape):
        classes = np.random.default_rng(0).integers(0, 15, shape).astype(np.uint8)
        grid = detection.DetectionGrid(500.0, 900.0, 0.2, shape[1], shape[0])
        done = []
        result = detection.classify(Model(), reader(classes, grid), grid, 0.2, progress=done.append)
        assert (result.classes == classes).all() and result.tiles == grid.count(512)
        assert done[-1] == 100.0 and not result.failed and not result.canceled

    def test_a_tile_that_fails_loses_its_cells_only(self):
        classes = np.full((384, 768), 3, dtype=np.uint8)
        grid = detection.DetectionGrid(0.0, 0.0, 0.2, 768, 384)
        draw, calls = reader(classes, grid), []

        def read(*args):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError("the layer could not be drawn")
            return draw(*args)

        result = detection.classify(Model(), read, grid, 0.2)
        assert (result.failed, result.tiles, result.error) == (1, 2, "the layer could not be drawn")
        assert (result.classes[:, :384] == detection.NOT_READ).all() and (result.classes[:, 384:] == 3).all()

    def test_canceled(self):
        grid = detection.DetectionGrid(0.0, 0.0, 0.2, 768, 384)
        assert detection.classify(Model(), lambda *a: pytest.fail("read"), grid, 0.2, is_canceled=lambda: True).canceled


class TestFillOutside:
    def test_the_mirror_of_the_raster(self):
        image = np.zeros((6, 6, 3), dtype=np.uint8)
        image[2:, 2:, 0] = np.arange(16).reshape(4, 4) + 1
        filled = detection.fill_outside(image, -2, -2, 100, 100)
        assert (filled[2:, 2:] == image[2:, 2:]).all()
        assert filled[0, 0, 0] == image[4, 4, 0] and filled[1, 2, 0] == image[3, 2, 0]

    def test_inside_nothing_changes(self):
        image = np.ones((6, 6, 3), dtype=np.uint8)
        assert detection.fill_outside(image, 10, 10, 100, 100) is image


class TestMosaic:
    """Blocks of 16 pixels of 20 cm: 1 ha is 977 of them."""

    @staticmethod
    def _photo(rng, blocks):
        return rng.integers(60, 120, (blocks * 16, blocks * 16, 3)).astype(np.uint8)

    @staticmethod
    def _read(image):
        return detection.plain_share(image)

    def test_the_mosaic_is_found_and_not_the_photo(self):
        rng = np.random.default_rng(1)
        image = self._photo(rng, 80)
        cells = rng.integers(20, 110, (25, 25, 3)).astype(np.uint8)
        image[:800, :800] = np.repeat(np.repeat(cells, 32, 0), 32, 1)
        hidden = detection.hidden_cells(*self._read(image), 3.2)
        assert hidden[:49, :49].all() and not hidden[53:, :].any() and not hidden[:, 53:].any()

    def test_a_calm_water_is_kept(self):
        image = self._photo(np.random.default_rng(2), 80)
        image[:960, :960] = (40, 60, 70)
        image[:960, :960, 2] += (np.arange(960) // 120).astype(np.uint8)  # a slow change of colour
        assert not detection.hidden_cells(*self._read(image), 3.2).any()

    def test_a_small_mosaic_is_no_site(self):
        rng = np.random.default_rng(3)
        image = self._photo(rng, 80)
        image[:256, :256] = np.repeat(np.repeat(rng.integers(20, 110, (8, 8, 3)).astype(np.uint8), 32, 0), 32, 1)
        assert not detection.hidden_cells(*self._read(image), 3.2).any()

    def test_the_run_draws_nothing_there(self):
        rng = np.random.default_rng(4)
        image = self._photo(rng, 80)
        cells = rng.integers(20, 110, (30, 30, 3)).astype(np.uint8)
        image[:960, :960] = np.repeat(np.repeat(cells, 32, 0), 32, 1)
        grid = detection.DetectionGrid(0.0, 0.0, 0.2, 1280, 1280)

        def read(x_min, y_max, cell, size):
            column, row = round(x_min / cell), round(-y_max / cell)
            out = np.zeros((size, size, 3), dtype=np.uint8)
            r0, c0 = max(0, row), max(0, column)
            part = image[r0:row + size, c0:column + size]
            out[r0 - row:r0 - row + part.shape[0], c0 - column:c0 - column + part.shape[1]] = part
            return out

        result = detection.classify(Model(), read, grid, 0.2)
        assert (result.classes[:900, :900] == detection.NOT_READ).all() and (result.classes[1040:, :] != detection.NOT_READ).all()
        assert 0.5 < result.hidden_share < 0.65
        assert detection.classify(Model(), read, grid, 0.2, look_for_hidden=False).hidden_share == 0.0


    def test_a_service_of_large_pixels_is_no_hidden_site(self):
        rng = np.random.default_rng(5)
        image = np.repeat(np.repeat(rng.integers(20, 200, (160, 160, 3)).astype(np.uint8), 8, 0), 8, 1)  # 1.6 m
        grid = detection.DetectionGrid(0.0, 0.0, 0.2, 1280, 1280)
        read = pixels(image)
        known = detection.classify(Model(), read, grid, 0.2)
        assert known.hidden_share > 0.95 and not known.coarse  # pixels known to be small: a site
        service = detection.classify(Model(), read, grid, 0.2, fine=False)
        assert service.coarse and service.hidden_share == 0.0 and (service.classes != detection.NOT_READ).all()


def pixels(image):
    """Draws ``image`` (one cell a pixel, its corner at 0, 0), nothing past it."""
    def read(x_min, y_max, cell, size):
        column, row = round(x_min / cell), round(-y_max / cell)
        out = np.zeros((size, size, image.shape[2]), dtype=np.uint8)
        r0, c0 = max(0, row), max(0, column)
        part = image[r0:row + size, c0:column + size]
        out[r0 - row:r0 - row + part.shape[0], c0 - column:c0 - column + part.shape[1]] = part
        return out
    return read


class TestWhatIsRead:
    def test_no_class_where_there_is_no_data(self):
        image = np.full((500, 900, 4), 255, dtype=np.uint8)
        image[:, :, 0] = 3
        image[:, 400:] = 0
        grid, seen = detection.DetectionGrid(0.0, 0.0, 0.2, 900, 500), []
        model = types.SimpleNamespace(input_size=512, classify=lambda rgb: seen.append(1) or rgb[:, :, 0].copy())
        result = detection.classify(model, pixels(image), grid, 0.2)
        assert (result.classes[:, :400] == 3).all() and (result.classes[:, 400:] == detection.NOT_READ).all()
        assert len(seen) == 4 and result.failed == 0  # a tile without data is not given to the model

    def test_the_edge_of_a_view_sees_the_raster_past_it(self):
        image = np.random.default_rng(6).integers(0, 15, (900, 900, 3)).astype(np.uint8)
        grid = detection.DetectionGrid(40.0, -40.0, 0.2, 300, 300)  # cells 200 to 500 of the raster
        cells = detection.raster_cells(grid, (0.0, -180.0, 180.0, 0.0))
        assert cells == (-200, -200, 700, 700)
        seen = []
        model = types.SimpleNamespace(input_size=512, classify=lambda rgb: seen.append(rgb.copy()) or rgb[:, :, 0].copy())
        detection.classify(model, pixels(image), grid, 0.2, raster=cells)
        assert (seen[0] == image[136:648, 136:648]).all()

    def test_a_model_that_does_not_load_stops_the_run(self):
        calls = []

        def refuse(_rgb):
            calls.append(1)
            raise flair.ModelLoadError("no")
        grid = detection.DetectionGrid(0.0, 0.0, 0.2, 900, 900)
        with pytest.raises(flair.ModelLoadError):
            detection.classify(types.SimpleNamespace(input_size=512, classify=refuse),
                               pixels(np.ones((900, 900, 3), dtype=np.uint8)), grid, 0.2)
        assert len(calls) == 1


class TestModel:
    def test_the_classes_never_trained_never_win(self, monkeypatch):
        logits = np.zeros((1, 19, 4, 4), dtype=np.float32)
        logits[0, 17] = 9.0
        logits[0, 2, 0, 0] = 1.0
        provider = flair.FlairProvider("/nowhere")
        provider._network = types.SimpleNamespace(run=lambda names, feeds: [logits])
        found = provider.classify(np.zeros((4, 4, 3), dtype=np.uint8))
        assert found.dtype == np.uint8 and found[0, 0] == 2 and found.max() == 2

    def test_the_names(self):
        assert flair.parse_classes(["swimming_pool", "building", "building"]) == (2, 0)
        with pytest.raises(ValueError, match="unknown class 'car'"):
            flair.parse_classes(["car"])

    def test_a_file_cut_short_is_not_installed(self, tmp_path):
        assert not flair.is_installed(str(tmp_path))
        (tmp_path / flair.MODEL_FILE).write_bytes(b"part")
        assert not flair.is_installed(str(tmp_path))


class TestDownload:
    """The file comes over HTTPS, and takes its name only when its SHA-256 matches."""

    CONTENT = b"flair" * 1000

    @pytest.fixture
    def hosted(self, monkeypatch):
        import hashlib
        import io
        sam = fk.load("sam_model")
        asked = []

        def open_url(url, proxy=None, timeout=60.0):
            asked.append((url, proxy))
            return io.BytesIO(self.CONTENT)

        monkeypatch.setattr(sam, "open_url", open_url)
        monkeypatch.setattr(flair, "BASE_URL", "https://models.example/flair/")
        monkeypatch.setattr(flair, "SIZE", len(self.CONTENT))
        monkeypatch.setattr(flair, "SHA256", hashlib.sha256(self.CONTENT).hexdigest())
        return asked

    def test_it_is_installed(self, hosted, tmp_path):
        seen = []
        flair.download(str(tmp_path / "models"), lambda: False, seen.append, "http://proxy:3128")
        assert hosted == [("https://models.example/flair/" + flair.MODEL_FILE, "http://proxy:3128")]
        assert flair.is_installed(str(tmp_path / "models")) and seen[-1] == 100.0

    def test_another_file_is_refused(self, hosted, tmp_path, monkeypatch):
        monkeypatch.setattr(flair, "SHA256", "0" * 64)
        with pytest.raises(fk.load("sam_model").ChecksumError):
            flair.download(str(tmp_path), lambda: False)
        assert list(tmp_path.iterdir()) == []

    def test_a_cancel_leaves_nothing(self, hosted, tmp_path):
        with pytest.raises(fk.load("sam_model").Canceled):
            flair.download(str(tmp_path), lambda: True)
        assert list(tmp_path.iterdir()) == []

    def test_hosted_nowhere(self, tmp_path, monkeypatch):
        monkeypatch.setattr(flair, "BASE_URL", "")
        with pytest.raises(ValueError):
            flair.download(str(tmp_path / "models"), lambda: False)
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.parametrize("missing, url, expected", [
        ("", "https://models.example/", (True, 0)), ("model", "https://models.example/", (False, 125)),
        ("model", "", (False, 0)), ("runtime", "https://models.example/", (False, 0))])
    def test_what_the_panel_offers(self, monkeypatch, missing, url, expected):
        monkeypatch.setattr(detection, "missing_reason", lambda: missing)
        monkeypatch.setattr(flair, "BASE_URL", url)
        assert detection.panel_readiness() == expected

    def test_the_address_is_empty_or_an_https_folder(self):
        assert flair.BASE_URL == "" or (flair.BASE_URL.startswith("https://") and flair.BASE_URL.endswith("/"))
