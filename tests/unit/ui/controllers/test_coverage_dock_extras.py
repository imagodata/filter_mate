# -*- coding: utf-8 -*-
"""
FilterMate 5 dock additions (mockup): layer card, kind tools and source
geometry line - the pure text builders of ``coverage_dock_extras`` and the
zone statistics of the raster panel.

Loaded by path under a private synthetic package, like the coverage widget
tests: the real domain modules are used, Qt / QGIS resolve to the root mocks.
"""
import importlib
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_cov_extras_test"


def _load_modules():
    for name, path in (
        ("", _ROOT),
        (".core", _ROOT / "core"),
        (".core.domain", _ROOT / "core" / "domain"),
        (".ui", _ROOT / "ui"),
        (".ui.controllers", _ROOT / "ui" / "controllers"),
        (".ui.widgets", _ROOT / "ui" / "widgets"),
        (".ui.widgets.coverage_panels", _ROOT / "ui" / "widgets" / "coverage_panels"),
    ):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        package.__package__ = _PKG + name
        sys.modules[_PKG + name] = package
    return (
        importlib.import_module(f"{_PKG}.ui.controllers.coverage_dock_extras"),
        importlib.import_module(f"{_PKG}.ui.widgets.coverage_panels.raster_exploring_panel"),
    )


extras, raster = _load_modules()


class TestNumbers:
    def test_trailing_zeros_are_dropped(self):
        assert extras.format_number(1.0) == "1"
        assert extras.format_number(0.5) == "0.5"
        assert extras.format_number(141.84) == "141.84"
        assert extras.format_number(-99999.0, 3) == "-99999"

    def test_rounding_to_zero_has_no_sign(self):
        assert extras.format_number(-0.001) == "0"

    def test_invalid_values_give_an_empty_text(self):
        assert extras.format_number(None) == ""
        assert extras.format_number(float("nan")) == ""
        assert extras.format_number("abc") == ""


class TestPixelSize:
    def test_square_pixel(self):
        assert extras.pixel_size_text(1.0, 1.0, "m") == "1 m"

    def test_rectangular_pixel(self):
        assert extras.pixel_size_text(0.5, 0.25, "m") == "0.5 × 0.25 m"
        assert extras.pixel_size_text(0.125, 0.125, "m") == "0.125 m"

    def test_geographic_pixel_keeps_six_decimals(self):
        assert extras.pixel_size_text(0.000278, 0.000278, "°") == "0.000278 °"

    def test_unknown_size(self):
        assert extras.pixel_size_text(0.0, 1.0, "m") == ""
        assert extras.pixel_size_text(None, 1.0) == ""

    def test_no_unit(self):
        assert extras.pixel_size_text(5.0, 5.0) == "5"


class TestRasterCard:
    def test_single_band_dtm(self):
        text = extras.raster_card_text([("Float32", -99999.0)], 1.0, 1.0, "m")
        assert text == "1 band · Float32 · 1 m · NoData -99999"

    def test_rgb_without_nodata(self):
        text = extras.raster_card_text([("Byte", None)] * 3, 0.2, 0.2, "m")
        assert text == "3 bands · Byte · 0.2 m"

    def test_mixed_data_types(self):
        text = extras.raster_card_text([("Byte", None), ("Float32", None)], 1.0, 1.0)
        assert text == "2 bands · Byte / Float32 · 1"

    def test_translation_function_is_used(self):
        text = extras.raster_card_text([("Byte", None)], 1.0, 1.0, "m", translate=lambda t: t.replace("band", "bande"))
        assert text.startswith("1 bande")


class TestPointCloudCard:
    def test_count_and_elevation(self):
        assert extras.point_cloud_card_text(38_400_000, (141.8, 318.7)) == "38.4 M points · Z 141.8 → 318.7"

    def test_unknown_count(self):
        assert extras.point_cloud_card_text(-1, (0.0, 12.5)) == "Z 0 → 12.5"

    def test_nothing_known(self):
        assert extras.point_cloud_card_text(None, None) == ""


class TestTools:
    def test_raster_rail_adds_the_pipette_the_detector_the_style_link_and_more(self):
        # Zoom, preview and reset are the shared buttons; the pipette and the object detector are the two
        # tools of the PIPETTE group, the style link the tool of VALUE RANGE; zone statistics live in
        # the "more" menu (seven buttons, like the point cloud rail).
        assert extras.tools_for("raster") == ["pushButton_checkable_exploring_raster_pipette",
                                              "pushButton_checkable_exploring_raster_detector",
                                              "pushButton_checkable_exploring_raster_similar",
                                              "pushButton_checkable_exploring_raster_link",
                                              "pushButton_exploring_raster_more"]

    def test_the_three_pipette_targets_have_a_button(self):
        assert set(extras.CoverageDockExtras.PIPETTE_BUTTONS) == {"similar", "object", "similar_objects"}
        assert extras.ICON_SIMILAR.strip().startswith("<")

    def test_point_cloud_rail_adds_the_detector_the_value_pipette_the_zone_and_more(self):
        # 2026-10-18: Identify is the class pipette and the object detector the other tool of CLASSES; the value
        # pipette and the zone are the tools of ATTRIBUTES; profile and 3D view are in the "more" menu.
        assert extras.tools_for("point_cloud") == ["pushButton_checkable_exploring_point_cloud_object",
                                                   "pushButton_checkable_exploring_point_cloud_value_pipette",
                                                   "pushButton_checkable_exploring_point_cloud_zone",
                                                   "pushButton_exploring_point_cloud_more"]

    def test_vector_rail_adds_only_more_to_the_shared_controls(self):
        assert extras.tools_for("vector") == ["pushButton_exploring_vector_more"]
        assert set(extras.ZONE_COLORS) == {"raster", "point_cloud"}

    def test_the_rails_have_about_the_same_size(self):
        shared_raster = 3  # zoom, preview, reset (Identify hidden)
        shared_point_cloud = 4  # identify (class pipette), zoom, preview, reset
        shared_vector = 6  # identify, zoom, select, track, link, reset
        raster = shared_raster + len(extras.tools_for("raster"))
        point_cloud = shared_point_cloud + len(extras.tools_for("point_cloud"))
        vector = shared_vector + len(extras.tools_for("vector"))
        assert raster == 8 and point_cloud == 8 and vector == 7

    def test_detector_has_its_own_icon(self):
        assert extras.ICON_DETECTOR.strip().startswith("<") and extras.ICON_DETECTOR != extras.ICON_PIPETTE

    def test_the_vector_menu_runs_the_qgis_selection_tools(self):
        assert [key for key, _names in extras.VECTOR_SELECT_TOOLS] == ["rectangle", "polygon", "freehand", "radius"]
        for _key, names in extras.VECTOR_SELECT_TOOLS:
            assert all(name.startswith("mActionSelect") for name in names)

    def test_names_match_the_dock_style_selectors(self):
        for kind in ("raster", "point_cloud", "vector"):
            for name in extras.tools_for(kind):
                assert name.startswith(("pushButton_exploring_", "pushButton_checkable_exploring_"))

    def test_every_tool_has_an_icon(self):
        assert all(body.strip().startswith("<") for body in (extras.ICON_ZONE,
                                                            extras.ICON_PIPETTE, extras.ICON_PROFILE, extras.ICON_3D,
                                                            extras.ICON_VALUE_PIPETTE, extras.ICON_PC_ZONE, extras.ICON_MORE))


class TestZone:
    def test_pixel_estimate(self):
        assert extras.zone_pixel_estimate(100.0, 50.0, 1.0, 1.0) == 5000
        assert extras.zone_pixel_estimate(100.0, 50.0, 0.0, 1.0) is None

    def test_statistics_text(self):
        text = raster.format_zone_statistics(198.4, 251.07, 221.3, 12450, 3)
        assert text == "min 198.400 · max 251.070 · mean 221.300 · 12450 px"

    def test_integer_band_mean_keeps_one_decimal(self):
        assert raster.format_zone_statistics(2.0, 9.0, 4.25, None, 0) == "min 2 · max 9 · mean 4.2"

    def test_empty_zone(self):
        assert raster.format_zone_statistics(None, None, None, 0, 3) == ""


def test_svg_document_carries_the_color():
    document = extras._svg_document(extras.ICON_3D, "#e0e0e0")
    assert 'stroke="#e0e0e0"' in document and document.endswith("</svg>")


def test_3d_action_tries_the_qgis_4_name_first():
    assert extras.ACTION_NEW_3D_VIEW[0] == "mActionNew3DMapCanvas"
    assert "mActionNew3DMapView" in extras.ACTION_NEW_3D_VIEW
    assert extras.ACTION_ELEVATION_PROFILE == ("mActionElevationProfile",)


def test_float32_nodata_is_short():
    text = extras.raster_card_text([("Float32", -3.4028234663852886e38)], 1.0, 1.0, "m")
    assert text.endswith("NoData -3.40282e+38")


def test_nan_nodata_is_left_out():
    assert "NoData" not in extras.raster_card_text([("Float32", float("nan"))], 1.0, 1.0, "m")


class TestVectorCard:
    def test_geometry_and_count(self):
        assert extras.vector_card_text("Line", 12438) == "Line · 12 438 features"

    def test_unknown_count(self):
        assert extras.vector_card_text("Polygon", -1) == "Polygon"
        assert extras.vector_card_text("", None) == ""

    def test_card_html_escapes_and_colors(self):
        html = extras.card_html("a<b", "Vector", "Line", "#6fb1f0", square=False)
        assert "a&lt;b" in html and "#6fb1f0" in html and "●" in html and "Vector · Line" in html
        assert "■" in extras.card_html("mnt", "Raster", "", "#f0b35a", square=True)


# ---------------------------------------------------------------------------
# Dock additions with a fake controller (audit fixes)
# ---------------------------------------------------------------------------

class FakeLayer:
    def __init__(self, layer_id, provider="ogr", subset="", source=None):
        self._id, self._provider, self._subset = layer_id, provider, subset
        self._source = source or f"/data/{layer_id}.tif"
        self.counted = 0

    def id(self):
        return self._id

    def name(self):
        return self._id

    def source(self):
        return self._source

    def providerType(self):
        return self._provider

    def subsetString(self):
        return self._subset

    def featureCount(self):
        self.counted += 1
        return 12

    def geometryType(self):
        return 0


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)


class FakeButton:
    """Checkable button: ``setChecked`` runs the toggled slot like Qt."""

    def __init__(self, slot):
        self.checked, self.slot = False, slot

    def isChecked(self):
        return self.checked

    def setChecked(self, checked):
        if checked != self.checked:
            self.checked = checked
            self.slot(checked)

    def setVisible(self, _visible):
        pass

    def setParent(self, _parent):
        pass

    def deleteLater(self):
        pass


class FakePanel:
    def __init__(self):
        self.selectionChanged = FakeSignal()
        self.displayChanged = FakeSignal()

    def selection(self):
        return None

    def _data_bounds(self):
        return 0.0, 10.0

    def current_band(self):
        return 1

    def display_bands(self):
        return None

    def current_derivative(self):
        return types.SimpleNamespace(is_terrain=False, value="value")


class FakeController:
    def __init__(self, layers):
        self.layers = layers
        self.active_layer = None
        self._raster_panel = FakePanel()
        self.dockwidget = types.SimpleNamespace()
        self.based = []

    def _map_layer(self, layer_id):
        return self.layers.get(layer_id)

    def _iface(self):
        return None

    def _base_raster(self, layer):
        self.based.append(layer.source())
        return layer


@pytest.fixture
def dock_extras(monkeypatch):
    """A CoverageDockExtras on a fake controller; the raster adapter is a recording stub."""
    for name in (".adapters", ".adapters.qgis", ".adapters.qgis.coverage_layers"):
        package = types.ModuleType(_PKG + name)
        package.__path__ = []
        monkeypatch.setitem(sys.modules, _PKG + name, package)
    adapter = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.raster_adapter")
    adapter.calls = []
    adapter.link_range_to_style = lambda layer, band, low, high: adapter.calls.append(("link", layer.id())) or True
    adapter.unlink_range_from_style = lambda layer: adapter.calls.append(("unlink", layer.id())) or True
    adapter.forget_linked_styles = lambda ids=None: adapter.calls.append(("forget", ids))
    adapter.unlink_all_styles = lambda project=None: adapter.calls.append(("unlink_all",)) or 0
    adapter.identify_values = lambda layer, point: {1: 3.0}
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    monkeypatch.setattr(extras.CoverageDockExtras, "_refresh_icons", lambda self: None)
    monkeypatch.setattr(extras.CoverageDockExtras, "_set_kind_icons", lambda self, kind: None)
    layers = {lid: FakeLayer(lid) for lid in ("r1", "r2")}
    controller = FakeController(layers)
    dock = extras.CoverageDockExtras(controller)
    link = FakeButton(dock._on_link_toggled)
    dock._tools = {"pushButton_checkable_exploring_raster_link": link}
    return types.SimpleNamespace(dock=dock, controller=controller, adapter=adapter, layers=layers, link=link)


class FakeDockButton(FakeButton):
    """A dock button with an enabled state and a tooltip."""

    def __init__(self, slot=lambda checked: None, tip="Link"):
        super().__init__(slot)
        self.enabled, self.tip, self.blocked = True, tip, False

    def blockSignals(self, block):
        self.blocked = block

    def setChecked(self, checked):
        if checked != self.checked:
            self.checked = checked
            if not self.blocked:
                self.slot(checked)

    def setEnabled(self, enabled):
        self.enabled = enabled

    def isEnabled(self):
        return self.enabled

    def setToolTip(self, tip):
        self.tip = tip

    def toolTip(self):
        return self.tip


class TestVectorToolsFollowTheGroup:
    """R1 on the vector rail: Link belongs to the single / multiple selections."""

    def _dock(self, dock_extras):
        dock = dock_extras.dock
        dock.tr = lambda text, *_args: text  # the QObject stub of the tests has no translation
        link = FakeDockButton(tip="Link the single and multiple selections")
        dock.dockwidget.pushButton_checkable_exploring_linking_widgets = link
        dock.dockwidget.pushButton_checkable_exploring_selecting = FakeDockButton()
        return dock, link

    def test_custom_selection_disables_link_and_keeps_its_check(self, dock_extras):
        dock, link = self._dock(dock_extras)
        link.checked = True
        dock.sync_vector_tools("custom_selection")
        assert not link.isEnabled() and link.isChecked()
        assert "single and multiple" in link.toolTip() and "active group" in link.toolTip()

    def test_single_and_multiple_give_the_tools_back_with_their_tooltip(self, dock_extras):
        dock, link = self._dock(dock_extras)
        dock.sync_vector_tools("custom_selection")
        dock.sync_vector_tools("multiple_selection")
        assert link.isEnabled() and link.toolTip() == "Link the single and multiple selections"
        dock.sync_vector_tools("single_selection")
        assert link.isEnabled()


class TestRangeLinkedToStyle:
    """Constat 4: the style is given back to the raster that was linked, never to the next one."""

    def _link_r1(self, env):
        env.controller.active_layer = env.layers["r1"]
        env.dock.show_for(env.layers["r1"], "raster")
        env.link.setChecked(True)
        assert ("link", "r1") in env.adapter.calls

    def test_a_colour_selection_keeps_the_stretch(self, dock_extras):
        env = dock_extras
        env.controller._raster_panel.selection = lambda: types.SimpleNamespace(mode=types.SimpleNamespace(value="expression"))
        env.controller.active_layer = env.layers["r1"]
        env.dock.show_for(env.layers["r1"], "raster")
        env.link.setChecked(True)
        assert not [c for c in env.adapter.calls if c[0] == "link"]

    def test_an_empty_pipette_keeps_the_stretch(self, dock_extras):
        env = dock_extras
        env.controller._raster_panel.active_mode = lambda: types.SimpleNamespace(value="pipette")
        env.controller.active_layer = env.layers["r1"]
        env.dock.show_for(env.layers["r1"], "raster")
        env.link.setChecked(True)
        assert not [c for c in env.adapter.calls if c[0] == "link"]

    def test_switching_raster_unlinks_the_outgoing_one(self, dock_extras):
        self._link_r1(dock_extras)
        dock_extras.controller.active_layer = dock_extras.layers["r2"]  # the controller moves first
        dock_extras.dock.show_for(dock_extras.layers["r2"], "raster")
        assert [c for c in dock_extras.adapter.calls if c[0] == "unlink"] == [("unlink", "r1")]
        assert not dock_extras.link.isChecked()

    def test_switching_to_a_vector_unlinks_the_raster(self, dock_extras):
        self._link_r1(dock_extras)
        dock_extras.controller.active_layer = None  # deactivated before show_vector
        dock_extras.dock.show_vector(None)
        assert [c for c in dock_extras.adapter.calls if c[0] == "unlink"] == [("unlink", "r1")]

    def test_removed_layer_style_is_forgotten_not_restored(self, dock_extras):
        self._link_r1(dock_extras)
        dock_extras.dock.forget_layers(["r1"])
        assert ("forget", ["r1"]) in dock_extras.adapter.calls
        assert not [c for c in dock_extras.adapter.calls if c[0] == "unlink"]
        assert not dock_extras.link.isChecked()

    def test_removed_layer_card_is_hidden(self, dock_extras):
        shown = []
        dock_extras.dock._card = types.SimpleNamespace(setVisible=shown.append)
        dock_extras.dock.show_vector(None)  # the raster shown was removed: no vector layer to describe yet
        assert shown == [False]

    def test_vector_rail_buttons_are_built_without_a_raster_shown_first(self, dock_extras, monkeypatch):
        dock = dock_extras.dock
        dock._tools = {}
        more = types.SimpleNamespace(visible=False, setVisible=lambda visible: setattr(more, "visible", visible))

        def build():
            dock._tools = {"pushButton_exploring_vector_more": more}

        monkeypatch.setattr(dock, "_build_tools", build)
        dock.show_vector(None)
        assert more.visible is True

    def test_closed_project_forgets_every_style(self, dock_extras):
        self._link_r1(dock_extras)
        dock_extras.dock.forget_layers(None)
        assert ("forget", None) in dock_extras.adapter.calls and dock_extras.dock._linked_layer_id is None

    def test_teardown_gives_every_style_back(self, dock_extras):
        self._link_r1(dock_extras)
        dock_extras.controller.active_layer = None  # the controller deactivates before the additions
        dock_extras.dock.teardown()
        assert ("unlink", "r1") in dock_extras.adapter.calls and ("unlink_all",) in dock_extras.adapter.calls


class TestVectorCardCount:
    """Constat 13: no count(*) on the main thread for a database / web layer or a filtered one."""

    def test_cheap_counts(self):
        assert extras.feature_count_is_cheap("ogr", "")
        assert not extras.feature_count_is_cheap("ogr", '"zone" = 3')
        assert not extras.feature_count_is_cheap("postgres", "")
        assert not extras.feature_count_is_cheap("wfs", "")

    def test_web_providers_are_matched_whatever_their_case(self):
        """QGIS names them 'WFS' and 'OAPIF': the lower-case list used to let them count on the main thread."""
        for provider in ("WFS", "OAPIF", "oapif", "ArcGISFeatureServer", "sensorthings", "MSSQL"):
            assert not extras.feature_count_is_cheap(provider, ""), provider

    def test_card_counts_local_unfiltered_layers_only(self, dock_extras, monkeypatch):
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsWkbTypes",
                            types.SimpleNamespace(geometryDisplayString=lambda geometry_type: "Polygon"), raising=False)
        dock_extras.dock.tr = lambda text: text
        layers = (FakeLayer("pg", "postgres"), FakeLayer("gpkg", "ogr", subset='EXISTS (SELECT 1)'), FakeLayer("shp"))
        texts = [dock_extras.dock._vector_meta(layer) for layer in layers]
        assert [layer.counted for layer in layers] == [0, 0, 1]
        assert texts == ["Polygon", "Polygon", "Polygon · 12 features"]


class TestPointCloudObjectDetector:
    """2026-10-18: the object detector of CLASSES shares the class picker; its button follows the picker mode."""

    def _rail(self, env):
        calls = []
        env.controller._on_object_pick_toggled = lambda on: calls.append(("detector", on))
        env.controller._on_class_pick_toggled = lambda on, mode="class": calls.append(("picker", on))
        identify = FakeDockButton()
        identify.setDown = lambda down: setattr(identify, "down", down)
        identify.isCheckable = lambda: False
        identify.down = False
        env.controller.dockwidget = types.SimpleNamespace(pushButton_exploring_identify=identify)
        detector = FakeDockButton(env.dock._on_pc_object_toggled)
        value = FakeDockButton(env.dock._on_value_pipette_toggled)
        env.controller._on_value_pick_toggled = lambda on: calls.append(("value", on))
        env.dock._tools[extras.PC_OBJECT_BUTTON] = detector
        env.dock._tools["pushButton_checkable_exploring_point_cloud_value_pipette"] = value
        return identify, detector, value, calls

    def test_button_puts_the_detector_on(self, dock_extras):
        _identify, detector, _value, calls = self._rail(dock_extras)
        detector.setChecked(True)
        detector.setChecked(False)
        assert calls == [("detector", True), ("detector", False)]

    @pytest.mark.parametrize("mode, down", [("class", (True, False, False)), ("value", (False, False, True)),
                                            ("object", (False, True, False)), ("similar", (False, True, False))])
    def test_one_button_down_for_the_picker_mode(self, dock_extras, mode, down):
        identify, detector, value, calls = self._rail(dock_extras)
        dock_extras.dock.set_class_pipette_checked(True, mode)
        assert (identify.down, detector.isChecked(), value.isChecked()) == down
        assert calls == []  # signals blocked: the picker is not toggled back
        dock_extras.dock.set_class_pipette_checked(False, mode)
        assert (identify.down, detector.isChecked(), value.isChecked()) == (False, False, False)

    def test_leaving_the_layer_takes_the_detector_off(self, dock_extras):
        _identify, detector, _value, calls = self._rail(dock_extras)
        detector.setChecked(True)
        dock_extras.dock.leave()
        assert calls == [("detector", True), ("detector", False)] and not detector.isChecked()

    def test_detector_follows_the_classes_of_the_layer(self, dock_extras, monkeypatch):
        identify, detector, _value, _calls = self._rail(dock_extras)
        dock_extras.dock.tr = lambda text, *_args: text
        detector.tip = "Object detector: click the map"
        adapter = types.ModuleType(f"{_PKG}.adapters.qgis.point_cloud_layer_adapter")
        adapter.may_have_classes = lambda layer: False
        monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
        dock_extras.dock._class_pipette_tip = "Class pipette"
        dock_extras.dock._class_pipette_enabled(FakeLayer("p1"))
        assert not detector.isEnabled() and "no Classification" in detector.toolTip()
        adapter.may_have_classes = lambda layer: True
        dock_extras.dock._class_pipette_enabled(FakeLayer("p1"))
        assert detector.isEnabled() and detector.toolTip() == "Object detector: click the map"

    def test_detector_without_the_identify_button_is_released_on_a_cloud_without_classes(self, dock_extras,
                                                                                         monkeypatch):
        _identify, detector, _value, calls = self._rail(dock_extras)
        dock_extras.controller.dockwidget = types.SimpleNamespace()  # no Identify button
        dock_extras.dock.tr = lambda text, *_args: text
        adapter = types.ModuleType(f"{_PKG}.adapters.qgis.point_cloud_layer_adapter")
        adapter.may_have_classes = lambda layer: False
        monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
        detector.setChecked(True)
        dock_extras.dock._class_pipette_enabled(FakeLayer("p1"))
        assert not detector.isEnabled() and not detector.isChecked()
        assert calls == [("detector", True), ("detector", False)]  # the picker left the map


class TestZoneToolHandOver:
    """2026-11-12: a tool of the panels that takes over another one inherits the tool that one replaced, so no tool
    of the plugin is ever given back (closing the dock gave SAM the map, or left no tool at all)."""

    class Canvas:
        def __init__(self, tool):
            self.tool = tool

        def mapTool(self):
            return self.tool

        def setMapTool(self, tool):
            self.tool = tool

        def unsetMapTool(self, tool):
            if self.tool is tool:
                self.tool = None

    def _env(self, dock_extras, on_map):
        canvas = self.Canvas(on_map)
        controller = dock_extras.controller
        controller._iface = lambda: types.SimpleNamespace(mapCanvas=lambda: canvas)
        controller._pixel_tool = controller._class_tool = None
        controller._previous_map_tool = controller._previous_class_map_tool = None
        controller._segmentation = None
        zone = types.SimpleNamespace(set_shape=lambda shape: None, set_color=lambda color: None)
        dock_extras.dock._pc_zone_tool = zone
        return canvas, controller, zone

    def test_zone_over_sam_takes_the_tool_sam_replaced(self, dock_extras):
        sam_tool = object()
        canvas, controller, zone = self._env(dock_extras, sam_tool)
        controller._segmentation = types.SimpleNamespace(tool=sam_tool, _previous_tool="pan")
        dock_extras.dock._start_pc_zone_tool()
        assert canvas.mapTool() is zone
        assert dock_extras.dock._pc_zone_previous_tool == "pan" and controller._segmentation._previous_tool is None
        dock_extras.dock._stop_pc_zone_tool()
        assert canvas.mapTool() == "pan"  # never SAM back on the map

    def test_class_pipette_over_zone_takes_the_tool_zone_replaced(self, dock_extras):
        class_tool = object()
        canvas, controller, zone = self._env(dock_extras, class_tool)
        dock_extras.dock._pc_zone_previous_tool = "pan"
        controller._class_tool, controller._previous_class_map_tool = class_tool, zone  # CLASSES after Zone
        dock_extras.dock._on_pc_zone_tool_deactivated()
        assert controller._previous_class_map_tool == "pan"

    def test_sam_over_zone_takes_the_tool_zone_replaced(self, dock_extras):
        sam_tool = object()
        canvas, controller, zone = self._env(dock_extras, sam_tool)
        dock_extras.dock._pc_zone_previous_tool = "pan"
        controller._segmentation = types.SimpleNamespace(tool=sam_tool, _previous_tool=zone)
        dock_extras.dock._on_pc_zone_tool_deactivated()
        assert controller._segmentation._previous_tool == "pan"


class TestClassPipette:
    def _pipette(self, env):
        calls = []
        env.controller._on_class_pick_toggled = calls.append
        pipette = FakeButton(env.dock._on_class_pipette_toggled)
        env.dock._tools["pushButton_checkable_exploring_point_cloud_pipette"] = pipette
        return pipette, calls

    def test_button_drives_the_class_picker(self, dock_extras):
        pipette, calls = self._pipette(dock_extras)
        pipette.setChecked(True)
        pipette.setChecked(False)
        assert calls == [True, False]

    def test_leaving_the_layer_takes_the_picker_off_the_map(self, dock_extras):
        pipette, calls = self._pipette(dock_extras)
        pipette.setChecked(True)
        dock_extras.dock.leave()
        assert calls == [True, False] and not pipette.isChecked()


# ---------------------------------------------------------------------------
# Selection strip between EXPLORING and FILTERING
# ---------------------------------------------------------------------------

class FakeStrip:
    def __init__(self):
        self.content = None

    def set_content(self, kind, caption, value, tooltip=""):
        self.content = (kind, caption, value)


class FakeHost:
    def __init__(self):
        self.visible = None

    def setVisible(self, visible):
        self.visible = visible


class FakeFeature:
    def __init__(self, valid):
        self.valid = valid

    def isValid(self):
        return self.valid


def _widget(**methods):
    return types.SimpleNamespace(**{name: (lambda value=value: value) for name, value in methods.items()})


@pytest.fixture
def strip_env(dock_extras, monkeypatch):
    env = dock_extras
    monkeypatch.setattr(extras.CoverageDockExtras, "tr", lambda self, text: text, raising=False)
    env.dock._strip, env.dock._strip_host = FakeStrip(), FakeHost()
    env.controller.dockwidget = types.SimpleNamespace(
        current_layer=FakeLayer("v1"), current_exploring_groupbox="multiple_selection",
        widgets={"EXPLORING": {
            "SINGLE_SELECTION_FEATURES": {"WIDGET": _widget(feature=FakeFeature(True))},
            "MULTIPLE_SELECTION_FEATURES": {"WIDGET": _widget(tickedRows=[["a"], ["b"], ["c"]], awaitsTicks=False)},
            "CUSTOM_SELECTION_EXPRESSION": {"WIDGET": _widget(expression='"type" = 2')},
        }})
    return env


class TestSelectionStrip:
    def test_multiple_selection_counts_the_checked_features(self, strip_env):
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content == ("vector", "Selection → source geometry", "3 feature(s)")
        assert strip_env.dock._strip_host.visible is True

    @pytest.mark.parametrize("group, checked, value", [
        ("multiple_selection", [], "2 hidden by the filter"), ("multiple_selection", [["a"]], "1 feature(s)"),
        ("custom_selection", [], "expression")])
    def test_what_the_filter_hides_of_the_choice_is_said(self, strip_env, group, checked, value):
        """With EXPLORING in rows: « no feature selected », while Filter started from them."""
        dw = strip_env.controller.dockwidget
        dw.current_exploring_groupbox = group
        dw.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"] = _widget(tickedRows=checked, awaitsTicks=False)
        choice = types.SimpleNamespace(said_hidden=lambda: "2 hidden by the filter")
        dw._fm_native = types.SimpleNamespace(cards=False, sync=lambda: None, beside=lambda: True, choice=choice)
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == value

    def test_single_selection_reads_its_picker(self, strip_env):
        dw = strip_env.controller.dockwidget
        dw.current_exploring_groupbox = "single_selection"
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == "1 feature(s)"
        dw.widgets["EXPLORING"]["SINGLE_SELECTION_FEATURES"]["WIDGET"] = _widget(feature=FakeFeature(False))
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == "no feature selected"

    def test_custom_selection_uses_the_last_evaluation(self, strip_env):
        dw = strip_env.controller.dockwidget
        dw.current_exploring_groupbox = "custom_selection"
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == "expression"
        strip_env.dock.note_vector_selection("v1", "custom_selection", 42)
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == "42 feature(s)"

    def test_removed_layer_forgets_its_counts(self, strip_env, monkeypatch):
        strip_env.dock.note_vector_selection("v1", "custom_selection", 42)
        strip_env.dock.forget_layers(["v1"])
        assert strip_env.dock._vector_counts == {}

    def test_no_current_layer_hides_the_strip(self, strip_env):
        strip_env.controller.dockwidget.current_layer = None
        strip_env.dock._update_strip()
        assert strip_env.dock._strip_host.visible is False

    def test_raster_strip_follows_the_panel(self, strip_env):
        panel = strip_env.controller._raster_panel
        panel.selection = lambda: types.SimpleNamespace(mode=types.SimpleNamespace(value="range"), minimum=200.0,
                                                        maximum=260.0, derivative=None)
        panel.kept_ratio = lambda: 0.389
        strip_env.dock._strip_kind = "raster"
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content == ("raster", "Selection → source geometry", "200 – 260 · 38.9 %")

    def test_point_cloud_strip_counts_the_checked_classes(self, strip_env):
        strip_env.controller._pc_panel = types.SimpleNamespace(
            class_point_counts=lambda: (18_900_000, 38_400_000), point_counts=lambda: (None, 38_400_000),
            expression=lambda: "Classification IN (2, 6)", hag_settings=lambda: None)
        strip_env.dock._strip_kind = "point_cloud"
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content == ("point_cloud", "Kept points", "18.9 M / 38.4 M (49.2 %)")

    def test_point_cloud_strip_shows_the_detected_objects(self, strip_env):
        strip_env.controller._pc_panel = types.SimpleNamespace(
            class_point_counts=lambda: (None, None), point_counts=lambda: (None, 38_400_000),
            expression=lambda: "Classification = 6 AND X >= 1 AND X <= 2 AND Y >= 3 AND Y <= 4",
            hag_settings=lambda: None, detected_objects=lambda: (3, 1250.0, False))
        strip_env.dock._strip_kind = "point_cloud"
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == "3 object(s) · 1250 m²"

    def test_point_cloud_strip_shows_uncounted_criteria(self, strip_env):
        strip_env.controller._pc_panel = types.SimpleNamespace(
            class_point_counts=lambda: (None, None), point_counts=lambda: (None, 38_400_000),
            expression=lambda: "Z >= 200", hag_settings=lambda: None)
        strip_env.dock._strip_kind = "point_cloud"
        strip_env.dock._update_strip()
        assert strip_env.dock._strip.content[2] == "Z >= 200"


def test_removed_raster_gives_the_strip_back_to_the_vector_colours(strip_env):
    dock = strip_env.dock
    dock._layer_id, dock._strip_kind = "r1", "raster"
    dock.forget_layers(["r1"])
    assert dock._strip_kind == "vector"


# --- The tools the user shows on the rail (APP.DOCKWIDGET.EXPLORING_TOOLS) --------------------------------------------


class RailButton:
    """A button of the rail: shown or hidden, checkable or not, running its slot like Qt."""

    def __init__(self, checkable=True, slot=lambda checked: None):
        self.visible, self.checkable, self.checked, self.slot, self.blocked = True, checkable, False, slot, False

    def blockSignals(self, block):
        self.blocked = block

    def setVisible(self, visible):
        self.visible = bool(visible)

    def isHidden(self):
        return not self.visible

    def setEnabled(self, enabled):
        self.enabled = bool(enabled)

    def setToolTip(self, text):
        self.tooltip = text

    def isCheckable(self):
        return self.checkable

    def isChecked(self):
        return self.checked

    def setChecked(self, checked):
        if checked != self.checked:
            self.checked = checked
            if not self.blocked:
                self.slot(checked)


def _config(**hidden):
    return {"APP": {"DOCKWIDGET": {"EXPLORING_TOOLS": {f"{kind}_hidden": {"value": text} for kind, text in hidden.items()}}}}


@pytest.fixture
def rail(dock_extras):
    """The rail of the dock as the three kinds of layer show it: every button of the table, on the dock or in the
    tools of the additions, all shown."""
    from fm_cov_extras_test.ui.controllers.exploring_tool_choice import BUTTONS, LAYOUT_BUTTONS
    dock = dock_extras.dock
    dock.tr = lambda text: text
    dock.dockwidget.CONFIG_DATA = _config()
    names = {name for table in LAYOUT_BUTTONS.values() for name in table.values()}
    buttons = {name: RailButton() for name in sorted(names)}
    shared = {name for name in names if name in (
        "pushButton_exploring_zoom", "pushButton_checkable_exploring_selecting", "pushButton_exploring_identify",
        "pushButton_checkable_exploring_tracking", "pushButton_checkable_exploring_linking_widgets",
        "pushButton_exploring_reset_layer_properties")}
    for name in shared:
        setattr(dock.dockwidget, name, buttons[name])
    dock._tools = {name: button for name, button in buttons.items() if name not in shared}
    return types.SimpleNamespace(dock=dock, buttons=buttons, table=BUTTONS, controller=dock_extras.controller)


def _hidden_keys(rail, kind):
    return {key for key, name in rail.table[kind].items() if key != "reset" and not rail.buttons[name].visible}


class TestToolChoiceTable:
    def test_the_table_has_the_names_of_the_core_for_every_kind(self):
        from fm_cov_extras_test.core.domain import exploring_tools
        from fm_cov_extras_test.ui.controllers.exploring_tool_choice import BUTTONS
        assert set(BUTTONS) == set(exploring_tools.KINDS)
        for kind in exploring_tools.KINDS:
            assert tuple(BUTTONS[kind]) == exploring_tools.tools_of(kind)

    def test_the_buttons_of_a_kind_are_those_its_rail_shows(self):
        """The rail of a kind: the shared dock buttons it keeps and the tools of RAIL_TOOLS, nothing else."""
        from fm_cov_extras_test.ui.controllers.exploring_tool_choice import BUTTONS
        shared = {"pushButton_exploring_zoom", "pushButton_checkable_exploring_selecting", "pushButton_exploring_reset_layer_properties"}
        for kind, names in (("vector", {"pushButton_exploring_identify", *extras.VECTOR_ONLY_BUTTONS}),
                            ("raster", set()), ("point_cloud", {"pushButton_exploring_identify"})):
            assert set(BUTTONS[kind].values()) == shared | names | set(extras.tools_for(kind))

    def test_the_object_names_are_those_of_the_additions(self):
        from fm_cov_extras_test.ui.controllers.exploring_tool_choice import BUTTONS
        assert "zone" not in BUTTONS["vector"]
        assert BUTTONS["point_cloud"]["object"] == extras.PC_OBJECT_BUTTON
        assert BUTTONS["vector"]["link"] == extras.VECTOR_LINK_BUTTON
        assert BUTTONS["vector"]["sync"] == extras.VECTOR_SELECT_BUTTON

    def test_every_name_has_a_label(self, monkeypatch):
        from fm_cov_extras_test.core.domain import exploring_tools
        from fm_cov_extras_test.ui.controllers import exploring_tool_choice
        from fm_cov_extras_test.ui.controllers.exploring_tool_choice import labels
        monkeypatch.setattr(exploring_tool_choice, "QCoreApplication",
                            types.SimpleNamespace(translate=lambda context, text: text))
        for kind in exploring_tools.KINDS:
            words = labels(kind)
            assert set(words) == set(exploring_tools.tools_of(kind))
            assert len(set(words.values())) == len(words)  # a card tells its choices apart by their label


class TestApplyToolChoice:
    @pytest.mark.parametrize("kind", ["vector", "raster", "point_cloud"])
    def test_only_one_more_button_is_visible_and_reset_is_in_its_menu(self, rail, kind):
        rail.dock._rail_kind = kind
        rail.dock.apply_tool_choice()
        assert rail.buttons[rail.table[kind]['more']].visible
        assert not rail.buttons[rail.table[kind]['reset']].visible

    def test_nothing_hidden_by_default_shows_every_button(self, rail):
        for kind in ("vector", "raster", "point_cloud"):
            rail.dock._rail_kind = kind
            rail.dock.apply_tool_choice()
            assert _hidden_keys(rail, kind) == set()

    @pytest.mark.parametrize("kind, shortcut", [("vector", "polygon"), ("raster", "zone"), ("point_cloud", "profile")])
    def test_only_project_pins_show_optional_shortcuts(self, rail, kind, shortcut):
        from fm_cov_extras_test.ui.controllers.exploring_tool_choice import LAYOUT_BUTTONS, SHORTCUTS
        rail.dock._rail_kind = kind
        pin = rail.buttons[LAYOUT_BUTTONS[kind][shortcut]]
        rail.dock.apply_tool_choice()
        assert all(rail.buttons[name].isHidden() for name in SHORTCUTS[kind].values())
        rail.dock.dockwidget._fm_layout_editor = types.SimpleNamespace(
            exploring_hidden=lambda _kind: frozenset(), exploring_shortcuts=lambda _kind: (shortcut, "reset"))
        rail.dock.apply_tool_choice()
        assert not pin.isHidden() and not rail.buttons[rail.table[kind]["reset"]].isHidden()
        assert rail.buttons[rail.table[kind]["more"]].visible

    def test_the_rail_is_not_driven_while_the_layout_of_exploring_is_edited(self, rail):
        """Its buttons are the handles of the session: enabled, and a driver must not run them."""
        rail.dock._rail_kind = "vector"
        rail.dock.apply_tool_choice()
        for button in rail.buttons.values():
            button.isEnabled = lambda: True
        assert rail.dock.tool_states()["zoom"][0] == "press"
        editing = []
        rail.dock.dockwidget._fm_layout_editor = types.SimpleNamespace(
            exploring_hidden=lambda _kind: None, exploring_shortcuts=lambda _kind: (),
            is_editing=lambda host: bool(editing) and host == "exploring")
        assert rail.dock.tool_states()["zoom"][0] == "press"
        editing.append(True)
        states = rail.dock.tool_states()
        assert states and all(state == "unavailable" and why for state, why in states.values()), states
        assert rail.dock.click_tool("zoom") is False
        rail.dock.dockwidget.isVisible = lambda: False  # a session nobody sees holds nothing
        assert rail.dock.tool_states()["zoom"][0] == "press"

    @pytest.mark.parametrize("kind, text, hidden", [
        ("vector", "zoom, identify", {"zoom", "identify"}),
        ("raster", "pipette; similar", {"pipette", "similar"}),
        ("point_cloud", "Value-Pipette, object", {"value_pipette", "object"}),
    ])
    def test_the_buttons_of_the_setting_are_hidden_and_the_others_stay(self, rail, kind, text, hidden):
        rail.dock.dockwidget.CONFIG_DATA = _config(**{kind: text})
        rail.dock._rail_kind = kind
        rail.dock.apply_tool_choice()
        assert _hidden_keys(rail, kind) == hidden

    def test_the_more_button_is_never_hidden(self, rail):
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="more, zoom")
        rail.dock._rail_kind = "vector"
        rail.dock.apply_tool_choice()
        assert _hidden_keys(rail, "vector") == {"zoom"}

    def test_local_copy_stays_contextual_and_can_be_hidden_by_the_project(self, rail):
        button = rail.buttons[extras.STREAM_COPY_BUTTON]
        rail.dock.apply_tool_choice()
        assert button.isHidden()
        rail.dock._stream_copy_state = 'copy'
        rail.dock.apply_tool_choice()
        assert not button.isHidden()
        rail.dock.dockwidget._fm_layout_editor = types.SimpleNamespace(
            exploring_hidden=lambda _kind: frozenset({"stream_copy"}), exploring_shortcuts=lambda _kind: ())
        rail.dock.apply_tool_choice()
        assert button.isHidden()

    def test_a_setting_that_cannot_be_read_hides_nothing(self, rail):
        for config in ({}, None, {"APP": 3}, _config(vector=7), _config(vector=["zoom"]), _config(vector="nothing, here")):
            rail.dock.dockwidget.CONFIG_DATA = config
            rail.dock._rail_kind = "vector"
            rail.dock.apply_tool_choice()
            assert _hidden_keys(rail, "vector") == ({"zoom"} if config == _config(vector=["zoom"]) else set())

    def test_the_setting_changing_shows_a_button_again(self, rail):
        rail.dock._rail_kind = "vector"
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="zoom, follow")
        rail.dock.apply_tool_choice()
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="follow")
        rail.dock.apply_tool_choice()
        assert _hidden_keys(rail, "vector") == {"follow"}

    def test_the_choice_of_one_kind_does_not_touch_the_buttons_of_another(self, rail):
        """Zoom hidden for vector layers is shown on a raster: the shared button follows the kind shown."""
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="zoom")
        rail.dock._rail_kind = "vector"
        rail.dock.apply_tool_choice()
        assert not rail.buttons["pushButton_exploring_zoom"].visible
        rail.dock._rail_kind = "raster"
        rail.dock.apply_tool_choice()
        assert rail.buttons["pushButton_exploring_zoom"].visible
        assert rail.buttons["pushButton_checkable_exploring_raster_pipette"].visible

    def test_showing_a_layer_applies_the_choice_after_the_kind_buttons(self, rail, monkeypatch):
        monkeypatch.setattr(extras.CoverageDockExtras, "ensure_strip", lambda self: None)
        monkeypatch.setattr(extras.CoverageDockExtras, "_update_card", lambda self, layer, kind: None)
        monkeypatch.setattr(extras.CoverageDockExtras, "_watch_strip_panels", lambda self: None)
        monkeypatch.setattr(extras.CoverageDockExtras, "schedule_strip", lambda self: None)
        monkeypatch.setattr(extras.CoverageDockExtras, "_watch_panel", lambda self: None)
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="zone, follow")
        rail.dock.show_vector(None)
        assert rail.dock._rail_kind == "vector" and _hidden_keys(rail, "vector") == {"follow"}


class TestToolsPutDown:
    def test_a_map_tool_is_released_before_its_button_goes(self, rail):
        released = []
        pipette = rail.buttons["pushButton_checkable_exploring_raster_pipette"]
        pipette.slot = released.append
        pipette.checked = True
        rail.dock.dockwidget.CONFIG_DATA = _config(raster="pipette")
        rail.dock._rail_kind = "raster"
        rail.dock.apply_tool_choice()
        assert released == [False] and not pipette.visible

    @pytest.mark.parametrize("kind, key, name", [
        ("raster", "preview", "pushButton_checkable_exploring_selecting"),
        ("point_cloud", "preview", "pushButton_checkable_exploring_selecting"),
        ("vector", "sync", "pushButton_checkable_exploring_selecting"),
        ("vector", "follow", "pushButton_checkable_exploring_tracking"),
        ("vector", "link", "pushButton_checkable_exploring_linking_widgets"),
        ("raster", "link", "pushButton_checkable_exploring_raster_link")])
    def test_a_mode_keeps_its_state_when_its_button_goes(self, rail, kind, key, name):
        """Audit 24/11 #10: hiding a button is display-only; the state slot never runs, so nothing is written
        to the layer nor to the project."""
        released = []
        button = rail.buttons[name]
        button.slot = released.append
        button.checked = True
        rail.dock.dockwidget.CONFIG_DATA = _config(**{kind: key})
        rail.dock._rail_kind = kind
        rail.dock.apply_tool_choice()
        assert released == [] and button.checked and not button.visible

    def test_a_mode_hidden_then_shown_again_is_still_on(self, rail):
        """Audit 24/11 #10: showing the link button again finds the linkage as left (never turned off)."""
        button = rail.buttons["pushButton_checkable_exploring_linking_widgets"]
        button.checked = True
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="link")
        rail.dock._rail_kind = "vector"
        rail.dock.apply_tool_choice()
        assert button.checked and not button.visible
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="")
        rail.dock.apply_tool_choice()
        assert button.checked and button.visible

    def test_a_mode_whose_button_is_kept_is_left_on(self, rail):
        preview = rail.buttons["pushButton_checkable_exploring_selecting"]
        preview.checked = True
        rail.dock.dockwidget.CONFIG_DATA = _config(raster="zoom")
        rail.dock._rail_kind = "raster"
        rail.dock.apply_tool_choice()
        assert preview.checked and preview.visible

    def test_the_class_pipette_of_a_point_cloud_leaves_the_map(self, rail):
        calls = []
        controller = rail.controller
        controller._tool_on_map = lambda tool: True
        controller._class_tool = object()
        controller._pc_pick_mode = "class"
        controller._on_class_pick_toggled = lambda enabled, mode="class": calls.append(enabled)
        rail.buttons["pushButton_exploring_identify"].checkable = False
        rail.dock.dockwidget.CONFIG_DATA = _config(point_cloud="identify")
        rail.dock._rail_kind = "point_cloud"
        rail.dock.apply_tool_choice()
        assert calls == [False]

    def test_the_value_pipette_on_the_map_is_not_taken_off_by_hiding_the_class_pipette(self, rail):
        calls = []
        controller = rail.controller
        controller._tool_on_map = lambda tool: True
        controller._class_tool = object()
        controller._pc_pick_mode = "value"
        controller._on_class_pick_toggled = lambda enabled, mode="class": calls.append(enabled)
        rail.dock.dockwidget.CONFIG_DATA = _config(point_cloud="identify")
        rail.dock._rail_kind = "point_cloud"
        rail.dock.apply_tool_choice()
        assert calls == []


class TestPipetteTargetsWithHiddenButtons:
    def test_the_target_of_a_hidden_button_shows_down_on_a_button_that_is_kept(self, rail):
        rail.dock.dockwidget.CONFIG_DATA = _config(raster="detector")
        rail.dock._rail_kind = "raster"
        rail.dock.set_pipette_checked(True, "object")
        down = {key for key, name in rail.table["raster"].items() if rail.buttons[name].checked}
        assert down == {"pipette"}

    def test_with_the_three_hidden_the_target_keeps_its_own_button(self, rail):
        rail.dock.dockwidget.CONFIG_DATA = _config(raster="pipette, detector, similar")
        rail.dock._rail_kind = "raster"
        rail.dock.set_pipette_checked(True, "similar_objects")
        assert rail.buttons["pushButton_checkable_exploring_raster_similar"].checked

    def test_nothing_hidden_changes_nothing(self, rail):
        rail.dock._rail_kind = "raster"
        rail.dock.set_pipette_checked(True, "object")
        assert rail.buttons["pushButton_checkable_exploring_raster_detector"].checked
        assert not rail.buttons["pushButton_checkable_exploring_raster_pipette"].checked


class TestSetToolShown:
    def _manager(self, rail, fail=False):
        applied = []

        def apply_settings(values):
            if fail:
                raise RuntimeError("the panel is not ready")
            applied.append(values)
            for path, text in values.items():
                kind = path.rsplit(".", 1)[-1][: -len("_hidden")]
                rail.dock.dockwidget.CONFIG_DATA = _config(**{kind: text})

        rail.dock.dockwidget._config_model_manager = types.SimpleNamespace(apply_settings=apply_settings)
        return applied

    def test_hiding_a_button_writes_the_setting_of_its_kind(self, rail):
        applied = self._manager(rail)
        rail.dock._rail_kind = "raster"
        assert rail.dock.set_tool_shown("raster", "similar", False)
        assert applied == [{"APP.DOCKWIDGET.EXPLORING_TOOLS.raster_hidden": "similar"}]

    def test_the_names_are_kept_in_the_order_of_the_rail(self, rail):
        applied = self._manager(rail)
        rail.dock.set_tool_shown("vector", "reset", False)
        rail.dock.set_tool_shown("vector", "zoom", False)
        assert applied[-1] == {"APP.DOCKWIDGET.EXPLORING_TOOLS.vector_hidden": "zoom, reset"}

    def test_showing_a_button_takes_it_out_of_the_setting(self, rail):
        applied = self._manager(rail)
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="zoom, reset")
        rail.dock.set_tool_shown("vector", "zoom", True)
        assert applied == [{"APP.DOCKWIDGET.EXPLORING_TOOLS.vector_hidden": "reset"}]

    def test_a_panel_that_cannot_apply_it_is_told_to_the_caller(self, rail):
        self._manager(rail, fail=True)
        assert rail.dock.set_tool_shown("vector", "zoom", False) is False
        rail.dock.dockwidget._config_model_manager = None
        assert rail.dock.set_tool_shown("vector", "zoom", False) is False


class TestVectorSelectionControl:

    @pytest.fixture
    def vector(self, rail):
        dock = rail.dock
        dock.tr = lambda text, *_args: text
        sync = rail.buttons["pushButton_checkable_exploring_selecting"]
        layer = types.SimpleNamespace(id=lambda: "roads", isSpatial=lambda: True)
        dock.dockwidget.current_layer = layer
        dock._rail_kind = "vector"
        pan = object()
        canvas = types.SimpleNamespace(tool=pan)
        canvas.mapTool = lambda: canvas.tool
        canvas.setMapTool = lambda tool: setattr(canvas, "tool", tool)
        canvas.unsetMapTool = lambda tool: canvas.setMapTool(None)
        triggered = []

        def action(names):
            triggered.append(names)
            canvas.setMapTool(object())

        dock._main_window_action = lambda names: types.SimpleNamespace(trigger=lambda: action(names))
        rail.controller._iface = lambda: types.SimpleNamespace(mapCanvas=lambda: canvas, setActiveLayer=lambda layer: None)
        return types.SimpleNamespace(dock=dock, sync=sync, canvas=canvas, pan=pan, triggered=triggered)

    def test_the_combined_button_starts_rectangle_and_returns_to_the_previous_tool(self, vector):
        vector.dock._on_vector_selection_clicked(True)
        assert vector.triggered == [extras.ACTION_SELECT_RECTANGLE] and vector.sync.checked
        assert vector.canvas.tool is not vector.pan
        vector.dock._on_vector_selection_clicked(False)
        assert vector.canvas.tool is vector.pan

    @pytest.mark.parametrize("kind", ["raster", "point_cloud"])
    def test_the_preview_click_never_starts_rectangle(self, vector, kind):
        vector.dock._rail_kind = kind
        vector.dock._on_vector_selection_clicked(True)
        assert not vector.triggered and vector.canvas.tool is vector.pan

    def test_hiding_the_combined_button_releases_its_tool_and_keeps_sync(self, rail, vector):
        vector.dock._on_vector_selection_clicked(True)
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="sync")
        vector.dock.apply_tool_choice()
        assert vector.sync.checked and not vector.sync.visible and vector.canvas.tool is vector.pan

    def test_another_shape_in_the_more_menu_keeps_sync_and_restores_the_original_tool(self, vector):
        vector.dock._on_vector_selection_clicked(True)
        vector.dock._select_with_qgis(("mActionSelectPolygon",), mode=True, map_tool=True)
        assert vector.sync.checked and vector.triggered[-1] == ("mActionSelectPolygon",)
        vector.dock._on_vector_selection_clicked(False)
        assert vector.canvas.tool is vector.pan

    def test_the_more_menu_leaves_the_sync_off_while_its_button_is_hidden(self, rail, vector):
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="sync")
        vector.dock._select_with_qgis(extras.ACTION_SELECT_RECTANGLE, mode=True, map_tool=True)
        assert not vector.sync.checked and vector.triggered == [extras.ACTION_SELECT_RECTANGLE]


class TestReleasingAPipetteKeepsTheTarget:
    """The button of the target is hidden, the pipette shows down on a lent one: its release changes no target."""

    @pytest.fixture
    def picks(self, rail):
        calls = []
        rail.controller._on_color_pick_toggled = lambda enabled, target=None: calls.append((enabled, target))
        return calls

    @pytest.mark.parametrize("handler, target", [("_on_pipette_toggled", "similar"), ("_on_detector_toggled", "object"),
                                                 ("_on_similar_toggled", "similar_objects")])
    def test_putting_a_tool_on_chooses_its_target_and_putting_it_off_none(self, rail, picks, handler, target):
        getattr(rail.dock, handler)(True)
        getattr(rail.dock, handler)(False)
        assert picks == [(True, target), (False, None)]


class FakeRail:
    def __init__(self):
        self.customContextMenuRequested = FakeSignal()
        self.policy = None

    def setContextMenuPolicy(self, policy):
        self.policy = policy

    def mapToGlobal(self, position):
        return position


class TestTheRailBeforeAnyLayer:
    """A project with no layer at the start: the setting applies and the right-click menu is there."""

    def test_the_setting_applies_with_no_layer_shown_and_no_tool_built(self, rail):
        rail.dock._tools = {}  # the buttons of the kinds are built by the first layer shown
        rail.dock.dockwidget.CONFIG_DATA = _config(vector="zoom, identify")
        rail.dock.apply_tool_choice()
        assert not rail.buttons["pushButton_exploring_zoom"].visible
        assert not rail.buttons["pushButton_exploring_identify"].visible
        assert rail.buttons["pushButton_checkable_exploring_selecting"].visible

    def test_the_menu_is_connected_as_soon_as_the_rail_exists_and_once(self, rail):
        fake = FakeRail()
        rail.dock.dockwidget.widget_exploring_keys = fake
        rail.dock._tools = {}
        rail.dock.apply_tool_choice()
        rail.dock.apply_tool_choice()
        assert len(fake.customContextMenuRequested.slots) == 1 and fake.policy is not None

    def test_teardown_disconnects_the_menu(self, rail):
        fake = FakeRail()
        rail.dock.dockwidget.widget_exploring_keys = fake
        rail.dock._tools = {}
        rail.dock.apply_tool_choice()
        assert fake.customContextMenuRequested.slots
        rail.dock.teardown()
        assert fake.customContextMenuRequested.slots == [] and rail.dock._rail_menu_rail is None
        rail.dock._tools = {}
        rail.dock.apply_tool_choice()  # a rail rebuilt is connected again
        assert len(fake.customContextMenuRequested.slots) == 1

    def test_the_dock_applies_the_tools_when_it_is_built(self):
        source = (_ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8")
        init = source[source.index("self.widgetsInitialized.emit(); self._setup_keyboard_shortcuts()"):]
        assert init.index("self.apply_exploring_tools()") < init.index("if self._pending_layers_update:")


class TestTheMenuOfTheRail:
    @pytest.fixture
    def menus(self, monkeypatch):
        made = []

        class Menu:
            failing = False

            def __init__(self, parent=None):
                self.actions, self.exec_calls, self.deleted = [], [], False
                made.append(self)

            def addAction(self, text):
                action = types.SimpleNamespace(text=text, enabled=True, checkable=False, checked=False,
                                               triggered=FakeSignal())
                action.setEnabled = lambda on: setattr(action, "enabled", on)
                action.setCheckable = lambda on: setattr(action, "checkable", on)
                action.setChecked = lambda on: setattr(action, "checked", on)
                action.setObjectName = lambda name: setattr(action, "name", name)
                action.setIcon = lambda icon: setattr(action, "icon", icon)
                self.actions.append(action)
                return action

            def addSeparator(self):
                self.actions.append("-")

            def exec(self, position):
                self.exec_calls.append(position)
                if Menu.failing:
                    raise RuntimeError("menu failed")

            def deleteLater(self):
                self.deleted = True

        Menu.made = made
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtWidgets"], "QMenu", Menu, raising=False)
        return Menu

    def test_the_title_is_a_disabled_action_not_a_section(self, rail, menus):
        rail.dock._show_tool_choice_menu(FakeRail(), (1, 2))
        first = menus.made[0].actions
        assert first[0].enabled is False and not first[0].checkable and first[1] == "-"

    def test_the_menu_is_destroyed_after_it_ran_even_when_it_failed(self, rail, menus):
        rail.dock._show_tool_choice_menu(FakeRail(), (1, 2))
        assert menus.made[0].exec_calls == [(1, 2)] and menus.made[0].deleted
        menus.failing = True
        with pytest.raises(RuntimeError):
            rail.dock._show_tool_choice_menu(FakeRail(), (1, 2))
        assert menus.made[1].deleted

    def test_the_locked_button_is_a_checked_disabled_box(self, rail, menus):
        rail.dock._show_tool_choice_menu(FakeRail(), (0, 0))
        boxes = [a for a in menus.made[0].actions if a != "-" and a.checkable]
        locked = [a for a in boxes if not a.enabled]
        # Reset is not offered there: it is in More tools, and only the layout of a project pins it to the rail.
        assert len(boxes) == 6 and len(locked) == 1 and locked[0].checked

    @pytest.mark.parametrize("kind", ["vector", "raster", "point_cloud"])
    def test_reset_in_the_menu_runs_the_original_kind_handler(self, rail, menus, kind):
        rail.dock._rail_kind = kind
        original = rail.buttons[rail.table[kind]['reset']]
        original.isEnabled = lambda: True
        original.click = MagicMock()
        menu = menus()
        rail.dock._append_reset_action(menu)
        assert len(menu.actions) == 2 and menu.actions[0] == '-'
        action = menu.actions[1]
        assert action.enabled and len(action.triggered.slots) == 1 and action.name == 'action_exploring_reset'
        action.triggered.slots[0](False)
        original.click.assert_called_once_with()

    def test_reset_is_in_the_menu_whatever_the_setting_of_the_workstation(self, rail, menus):
        rail.dock._rail_kind = 'vector'
        rail.buttons[rail.table['vector']['reset']].isEnabled = lambda: True
        for text in ('reset', ''):
            rail.dock.dockwidget.CONFIG_DATA = _config(vector=text)
            menu = menus()
            rail.dock._append_reset_action(menu)
            assert len(menu.actions) == 2, text

    def test_reset_pinned_to_the_rail_is_not_in_the_menu_too(self, rail, menus):
        rail.dock._rail_kind = 'vector'
        rail.dock.dockwidget._fm_layout_editor = types.SimpleNamespace(
            exploring_hidden=lambda _kind: frozenset(), exploring_shortcuts=lambda _kind: ('reset',))
        menu = menus()
        rail.dock._append_reset_action(menu)
        assert not menu.actions
