# -*- coding: utf-8 -*-
"""The map of the panels window: the layers of the project as the map of QGIS shows them, in the middle of the window.

* Hidden until the user shows it (« Map » in the banner, ui/layout/panels_window.py): with one screen, the map of QGIS
  is beside the dock already; on a second screen, the dashboard has a map of its own. Between the rail and the tiles
  in zones (over the tiles when the window is too narrow for the three), at the right of the columns otherwise
  (core/modules/panels_window.py says where, and how wide).
* The layers of the project, in the order and with the visibility of its layer tree, in its CRS, on its background,
  at the time and in the heights the map of QGIS shows, drawn with the options of rendering of QGIS: what the panels
  filter, and the features selected, show there as on the map of QGIS. It opens on the view of QGIS and keeps its own
  then (the wheel zooms, a drag moves it); « Same view as QGIS » takes that view again, and so does a project opened,
  or its first layers added (not layers shown again: the view stays its own). Nothing is selected from it.
* Its canvas is made the first time it shows, frozen while it is hidden (nothing is drawn for nothing), and let go
  when the window closes or the plugin unloads (``release``): made again the next time it shows. Nothing of it is
  written in the project file. A canvas that cannot be made is said once (``failed``): « Map » is greyed then.
* Escape goes on to the window (it leaves full screen), though the canvas takes every key.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QToolButton, QVBoxLayout, QWidget

logger = logging.getLogger("FilterMate.Layout")
FRAME_NAME = "frame_panels_window_map"
CANVAS_NAME = "mapCanvas_panels_window"


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


class _Follow(QObject):
    """What the canvas follows of the project: its layer tree (the layers, their order, their visibility), its CRS,
    its colours of background and of selection; and of the map of QGIS, the time and the heights it shows (its
    temporal controller, its elevation range). Its first layers (a project opened, a layer added to an empty one)
    bring the view of QGIS back. A child of the canvas: it goes with it."""

    def __init__(self, canvas: Any, owner: "WindowMap") -> None:
        super().__init__(canvas)
        from qgis.core import QgsProject
        from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapToolPan
        self.canvas, self.owner, self.main = canvas, owner, owner.main()
        self.project = QgsProject.instance()
        self.bridge = QgsLayerTreeMapCanvasBridge(self.project.layerTreeRoot(), canvas, self)
        automatic = getattr(self.bridge, "setAutoSetupOnFirstLayer", None)
        if callable(automatic):
            automatic(False)  # the CRS of the project and the view of QGIS are QGIS's own: never set from here
        self.tool = QgsMapToolPan(canvas)  # a drag moves the map: nothing is selected from it
        canvas.setMapTool(self.tool)
        self._had_layers = self._spatial_layers() > 0
        project = self.project
        self._signals: List[Tuple[Any, Callable[..., None]]] = [
            (self.bridge.canvasLayersChanged, self._layers), (project.crsChanged, self._crs),
            (project.backgroundColorChanged, self._colors), (project.selectionColorChanged, self._colors)]
        # The time and the heights the map of QGIS shows, as it changes them (its elevation range, where it has one).
        for name, slot in (("temporalRangeChanged", self._time), ("zRangeChanged", self._heights)):
            signal = getattr(self.main, name, None) if self.main is not None else None
            if signal is not None:
                self._signals.append((signal, slot))
                slot()
        for signal, slot in self._signals:
            signal.connect(slot)
        # After the canvas writes its view (connected after its own), as long as both live: a method of this child
        # of the canvas, not let go with the rest (``release``) while the canvas may still write.
        project.writeProject.connect(self._unwritten)
        self._crs()
        self._colors()

    def _spatial_layers(self) -> int:
        """The valid spatial layers of the layer tree, shown or not: what QGIS counts for its first layers
        (QgsLayerTreeMapCanvasBridge), whose view it sets on them."""
        layers = (node.layer() for node in self.project.layerTreeRoot().findLayers())
        return sum(1 for layer in layers if layer is not None and layer.isSpatial() and layer.isValid())

    def _layers(self, _layers: Any) -> None:
        # The first layers of the project, not the first ones shown: layers unticked then ticked again leave its view.
        had, self._had_layers = self._had_layers, self._spatial_layers() > 0
        if self._had_layers and not had:
            self.owner.same_view_soon()  # after QGIS has set its own view on them

    def _crs(self) -> None:
        self.canvas.setDestinationCrs(self.project.crs())

    def _colors(self) -> None:
        self.canvas.setCanvasColor(self.project.backgroundColor())
        self.canvas.setSelectionColor(self.project.selectionColor())
        self.canvas.refresh()

    def _unwritten(self, document: Any) -> None:
        """Its view out of the project file as it is written: a canvas writes its own there by its name, and reads it
        back as the project opens (QgsMapCanvas.writeProject and readProject, connected by QGIS as the canvas is made,
        in a way Python cannot disconnect). Its view is its own, and that of QGIS again when it is made again: with
        none of its own in the file, a project read gives it the view of QGIS."""
        canvases = document.elementsByTagName("mapcanvas")
        for index in reversed(range(canvases.count())):
            node = canvases.item(index)
            if node.toElement().attribute("name") == CANVAS_NAME:
                node.parentNode().removeChild(node)

    def _time(self) -> None:
        self.canvas.setTemporalRange(self.main.temporalRange())  # drawn again by the canvas when it changes

    def _heights(self) -> None:
        self.canvas.setZRange(self.main.zRange())

    def release(self) -> None:
        """Nothing of the project calls it any more (the canvas is let go)."""
        signals, self._signals = self._signals, []
        for signal, slot in signals:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # never connected, or gone with QGIS
                pass


def _drawn_as(canvas: Any, main: Any) -> None:
    """``canvas`` drawn with the options of rendering of the map of QGIS, the ones the user set in its options (in
    parallel, from a cache, smoothed, drawn again while it renders)."""
    from qgis.core import Qgis
    canvas.setParallelRenderingEnabled(main.isParallelRenderingEnabled())
    canvas.setCachingEnabled(main.isCachingEnabled())
    canvas.setMapUpdateInterval(main.mapUpdateInterval())
    smooth = getattr(getattr(Qgis, "MapSettingsFlag", None), "Antialiasing", None)
    if smooth is not None:
        canvas.enableAntiAliasing(main.mapSettings().testFlag(smooth))


def project_canvas(owner: "WindowMap") -> Tuple[Any, Callable[[], None]]:
    """A canvas of the layers of the project, drawn as QGIS draws them (``WindowMap.make``), and what lets it go."""
    from qgis.gui import QgsMapCanvas
    canvas = QgsMapCanvas(owner)
    canvas.setObjectName(CANVAS_NAME)
    # QGIS takes every canvas under its main window for one of its map views (QgisApp::mapCanvases), and freezes or
    # thaws them all as a project opens or closes: this one would be drawn while hidden. The preview of the Browser
    # is kept out of them by this property; so is this one.
    canvas.setProperty("browser_canvas", True)
    main = owner.main()
    if main is not None:
        _drawn_as(canvas, main)
    follow = _Follow(canvas, owner)
    return canvas, follow.release


def qgis_canvas() -> Any:
    """The map of QGIS, whose view the map of the window takes; None without the interface of QGIS."""
    try:
        from qgis.utils import iface
        return iface.mapCanvas() if iface is not None else None
    except Exception:  # noqa: BLE001 - QGIS closing: no view to take
        return None


def shown_box(centre_x: float, centre_y: float, width: int, height: int, step: float) -> Tuple[float, ...]:
    """What a map ``width`` x ``height`` pixels of ``step`` map units shows around its centre, as the extent a map
    turned as much takes (xmin, ymin, xmax, ymax): the rectangle it shows, not the box around it once turned."""
    half_width, half_height = width * step / 2, height * step / 2
    return centre_x - half_width, centre_y - half_height, centre_x + half_width, centre_y + half_height


def qgis_view(main: Any) -> Tuple[Any, float, Any]:
    """The view of the map of QGIS ``main``: its CRS, its rotation, and what it shows, as the extent a map turned as
    much takes (``shown_box``). Not its extent, the box around what it shows: larger as soon as it is turned."""
    from qgis.core import QgsRectangle
    settings = main.mapSettings()
    centre, size = settings.visibleExtent().center(), settings.outputSize()
    box = shown_box(centre.x(), centre.y(), size.width(), size.height(), settings.mapUnitsPerPixel())
    return settings.destinationCrs(), main.rotation(), QgsRectangle(*box)


class WindowMap(QFrame):
    """The map in its frame, under « Same view as QGIS »; its canvas made the first time it shows."""

    unavailable = pyqtSignal()  # its canvas could not be made (``failed`` says why): it cannot show

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName(FRAME_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Its canvas and what lets it go (a fake one in the tests), the map whose view it takes, and that view.
        self.make: Callable[["WindowMap"], Tuple[Any, Callable[[], None]]] = project_canvas
        self.main: Callable[[], Any] = qgis_canvas
        self.view: Callable[[Any], Tuple[Any, float, Any]] = qgis_view
        self.canvas: Any = None
        self._let_go: Optional[Callable[[], None]] = None
        self.failed: Optional[str] = None  # why its canvas could not be made: not tried again, said once
        column = QVBoxLayout(self)
        column.setContentsMargins(6, 4, 6, 6)
        column.setSpacing(4)
        head = QHBoxLayout()
        head.addStretch(1)
        self.same_view_button = QToolButton(self)
        self.same_view_button.setObjectName("toolButton_panels_window_same_view")
        self.same_view_button.setText(_tr("Same view as QGIS"))
        self.same_view_button.setToolTip(_tr("Show here what the map of QGIS shows"))
        self.same_view_button.setAccessibleName(_tr("Same view as QGIS"))
        self.same_view_button.setAutoRaise(True)
        self.same_view_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.same_view_button.clicked.connect(self.same_view)
        head.addWidget(self.same_view_button)
        column.addLayout(head)
        self._soon = QTimer(self)  # once its canvas is laid out: the view of QGIS fitted to its size, not to a guess
        self._soon.setSingleShot(True)
        self._soon.setInterval(0)
        self._soon.timeout.connect(self.same_view)

    def _make(self) -> None:
        if self.failed is not None:
            return  # it would fail again: said once
        try:
            self.canvas, self._let_go = self.make(self)
        except Exception as error:  # noqa: BLE001 - a map that cannot be made leaves the rest of the window as it is
            logger.warning("The map of the panels window could not be made", exc_info=True)
            self.canvas = self._let_go = None
            self.failed = str(error) or type(error).__name__
            self.unavailable.emit()
            return
        self.canvas.installEventFilter(self)  # its Escape goes on to the window (``eventFilter``)
        self.layout().addWidget(self.canvas, 1)
        self.canvas.show()
        self.same_view_soon()

    def same_view_soon(self) -> None:
        self._soon.start()

    def same_view(self) -> None:
        """The view of the map of QGIS (``qgis_view``): its CRS, its rotation, and what it shows, whole in the size
        of this one."""
        canvas, main = self.canvas, self.main()
        if canvas is None or main is None:
            return
        try:
            crs, rotation, extent = self.view(main)
            canvas.setDestinationCrs(crs)
            canvas.setRotation(rotation)
            canvas.setExtent(extent)
            canvas.refresh()
        except RuntimeError:  # the map of QGIS went away (QGIS closing)
            pass

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        # A canvas with a map tool takes every key (QgsMapCanvas.keyPressEvent): Escape, ignored here, goes on to the
        # window, which leaves full screen with it.
        if watched is self.canvas and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return True
        return False

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        if self.canvas is None:
            self._make()
        if self.canvas is not None:
            self.canvas.freeze(False)
            self.canvas.refresh()  # what changed while it was hidden (a filter, a layer, the selection)

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().hideEvent(event)
        if self.canvas is not None:
            self.canvas.freeze(True)

    def release(self) -> None:
        """The canvas let go, with all it follows of the project: the window closes, or the plugin unloads. Made
        again the next time the map shows, on the view of QGIS."""
        self._soon.stop()
        canvas, let_go = self.canvas, self._let_go
        self.canvas = self._let_go = None
        if let_go is not None:
            let_go()
        if canvas is None:
            return
        try:
            canvas.freeze(True)
            self.layout().removeWidget(canvas)
            canvas.hide()
            canvas.deleteLater()
        except RuntimeError:  # gone with the main window of QGIS
            pass
