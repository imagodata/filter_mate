"""
``filtermate:detect_classes`` - the buildings, pools, greenhouses... of an orthophoto, found without a click.

FLAIR-HUB (IGN, Etalab 2.0) gives each pixel one of 15 classes; the patches of the classes asked become
polygons with their class and their area. Like ``filtermate:segment_from_features`` it runs in the background
and changes no layer of the project.

Author: FilterMate Team
"""

import logging
import time

from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingOutputNumber,
    QgsProcessingParameterEnum,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterLayer,
)

from .common import FilterMateAlgorithm
from .segmentation_algorithm import _double_field, _multipolygon


logger = logging.getLogger(__name__)


def _field(name, kind):
    """An 'int' or 'text' field: ``QMetaType`` (QGIS 3.38+), ``QVariant`` before."""
    from qgis.core import QgsField
    try:
        from qgis.PyQt.QtCore import QMetaType
        return QgsField(name, {'int': QMetaType.Type.Int, 'text': QMetaType.Type.QString}[kind])
    except (ImportError, AttributeError, TypeError):
        from qgis.PyQt.QtCore import QVariant
        return QgsField(name, {'int': QVariant.Int, 'text': QVariant.String}[kind])


class DetectClassesAlgorithm(FilterMateAlgorithm):
    """One polygon per object of the classes asked, on the whole raster or an extent of it."""

    RASTER = "RASTER"
    CLASSES = "CLASSES"
    EXTENT = "EXTENT"
    MIN_AREA = "MIN_AREA"
    OUTPUT = "OUTPUT"
    OBJECTS = "OBJECTS"
    HIDDEN_PERCENT = "HIDDEN_PERCENT"
    FAILED_TILES = "FAILED_TILES"
    COARSE_IMAGE = "COARSE_IMAGE"

    def flags(self):
        """Nothing of the project is changed: it may run in the background, the dock stays usable."""
        return QgsProcessingAlgorithm.flags(self)

    def class_names(self):
        """The classes in the order of the model, as the user reads them."""
        from ...adapters.qgis.coverage_layers.class_detection import class_labels
        return class_labels()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer(self.RASTER, self.tr("Orthophoto (about 20 cm a pixel)")))
        self.addParameter(QgsProcessingParameterEnum(
            self.CLASSES, self.tr("Classes to find"), options=self.class_names(), allowMultiple=True, defaultValue=[0]))
        self.addParameter(QgsProcessingParameterExtent(
            self.EXTENT, self.tr("Area to read (the whole raster when empty)"), optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.MIN_AREA, self.tr("Least area of an object, in m² (8 m² at most for the pools)"),
            type=QgsProcessingParameterNumber.Type.Double, defaultValue=20.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, self.tr("Objects found"), QgsProcessing.SourceType.TypeVectorPolygon))
        self.addOutput(QgsProcessingOutputNumber(self.OBJECTS, self.tr("Number of objects")))
        self.addOutput(QgsProcessingOutputNumber(self.HIDDEN_PERCENT, self.tr("Part of the area hidden under a mosaic (%)")))
        self.addOutput(QgsProcessingOutputNumber(self.FAILED_TILES, self.tr("Tiles that could not be read")))
        self.addOutput(QgsProcessingOutputNumber(self.COARSE_IMAGE, self.tr("Image of plain blocks (1) or not (0)")))

    def prepareAlgorithm(self, parameters, context, feedback):
        """What the background needs of the raster, and the model: see ``SegmentFromFeaturesAlgorithm``."""
        super().prepareAlgorithm(parameters, context, feedback)  # the account
        from ...adapters.qgis.coverage_layers import class_detection, flair_model
        from ...adapters.qgis.coverage_layers.segmentation import raster_look
        layer = self.parameterAsRasterLayer(parameters, self.RASTER, context)
        if layer is None or not layer.isValid():
            raise QgsProcessingException(self.tr("The raster cannot be read"))
        missing = class_detection.missing_reason()
        if missing == 'runtime':
            raise QgsProcessingException(self.tr(
                "onnxruntime is not installed: choose Clicked object in the PIPETTE group of a raster in the FilterMate "
                "dock, and accept the installation"))
        if missing:
            raise QgsProcessingException(self.tr("The FLAIR model is missing: put the file {0} in filtermate/models/{1} of the folder of the QGIS profiles").format(
                flair_model.MODEL_FILE, flair_model.MODEL_FOLDER))  # no full path: the agent may read this message
        self._model = class_detection.find_detector()
        if self._model is None:
            raise QgsProcessingException(self.tr("The FLAIR model cannot be read"))
        extent, crs = layer.extent(), layer.crs()
        asked = self.parameterAsExtent(parameters, self.EXTENT, context, crs)
        if asked is not None and not asked.isNull() and not asked.isEmpty():
            extent = extent.intersect(asked)
            if extent.isEmpty():
                raise QgsProcessingException(self.tr("The area asked is off the raster"))
        bounds = (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        try:
            unit = class_detection.ground_cell(crs, bounds, context.transformContext(), 1.0)  # map units in a metre
            grid = class_detection.plan_grid(bounds, flair_model.CELL_METRES * unit)
        except ValueError as exc:
            raise QgsProcessingException(self._area_reason(str(exc), crs))
        full = layer.extent()
        box = (full.xMinimum(), full.yMinimum(), full.xMaximum(), full.yMaximum())
        native = full.width() / layer.width() / unit if layer.width() > 0 else 0.0  # 0: a service without a size
        self._raster = dict(source=layer.source(), provider=layer.providerType(), crs=crs, look=raster_look(layer),
                            grid=grid, unit=unit, native=native, cells=class_detection.raster_cells(grid, box))
        return True

    def _logged(self):
        """Never the text of the error: it may hold a path of the profile, and the agent reads these messages."""
        return self.tr("(the reason is in the FilterMate log)")

    def _area_reason(self, reason, crs):
        if crs is not None and crs.isValid() and crs.isGeographic():
            return self.tr("The raster is in degrees: reproject it in metres first")
        if 'million' in reason:
            return self.tr("The area is too large for one run (16 km² at most): give a smaller extent")
        return self.tr("The raster cannot be read")

    def processAlgorithm(self, parameters, context, feedback):
        from qgis.core import QgsFeature, QgsFeatureSink, QgsFields
        from ...adapters.qgis.coverage_layers import class_detection, flair_model, segmentation
        raster, model, grid = self._raster, self._model, self._raster['grid']
        codes = list(dict.fromkeys(self.parameterAsEnums(parameters, self.CLASSES, context)))
        if not codes:
            raise QgsProcessingException(self.tr("No class to find"))
        least = self.parameterAsDouble(parameters, self.MIN_AREA, context)
        fields = QgsFields()
        for field in (_field("object", 'int'), _field("class", 'text'), _field("class_code", 'int'), _double_field("area_m2")):
            fields.append(field)
        sink, sink_id = self.parameterAsSink(parameters, self.OUTPUT, context, fields, _multipolygon(), raster['crs'])
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, self.OUTPUT))
        if raster['native'] > 0.5:
            feedback.pushWarning(self.tr(
                "This raster has pixels of {0:.1f} m: FLAIR was trained at 0.2 m, the objects will be poor").format(raster['native']))
        feedback.pushInfo(self.tr("{0} tile(s) to read").format(grid.count(model.input_size)))
        pipe = segmentation.open_drawing(raster['source'], raster['provider'], raster['look'])
        if pipe is None:
            raise QgsProcessingException(self.tr("The raster cannot be read"))

        def read(x_min, y_max, cell, size):
            window = segmentation.SegmentationWindow(x_min, y_max, cell, size)
            return segmentation.image_to_rgba(segmentation.render_drawing(pipe, window, feedback.isCanceled, True))

        begin = time.time()
        try:
            result = class_detection.classify(
                model, read, grid, flair_model.CELL_METRES, raster['native'] <= class_detection.HIDDEN_MAX_CELL,
                feedback.isCanceled, lambda done: feedback.setProgress(0.95 * done), raster['cells'], raster['native'] > 0)
        except flair_model.ModelLoadError as exc:
            logger.warning(f"[FM5] FLAIR not loaded: {exc}", exc_info=True)
            raise QgsProcessingException(self.tr("The FLAIR model cannot be read") + ' ' + self._logged()) from None
        finally:
            read = pipe = None  # noqa: F841 - its provider goes in the thread that made it
        if result.canceled:
            feedback.pushWarning(self.tr("Canceled: no object was drawn"))
            return {self.OUTPUT: sink_id}
        if result.failed == result.tiles:
            raise QgsProcessingException(self.tr("No tile could be read") + ' ' + self._logged())
        if result.failed:
            feedback.pushWarning(self.tr("{0} of {1} tile(s) could not be read, nothing was looked for there").format(
                result.failed, result.tiles) + ' ' + self._logged())
        if result.hidden_share > 0:
            feedback.pushWarning(self.tr(
                "{0:.0f} % of the area is hidden under a mosaic (a sensitive site): nothing was looked for there").format(
                    max(1.0, 100.0 * result.hidden_share)))
        if result.coarse:
            feedback.pushWarning(self.tr("This image is drawn in plain blocks: its pixels are too large for FLAIR, or the site is "
                                         "hidden. Do not rely on the objects"))
        square, number, counts = raster['unit'] ** 2, 0, []  # map units² in a square metre
        for code in codes:
            if feedback.isCanceled():
                break
            limit = min(least, class_detection.POOL_MIN_AREA) if flair_model.CLASSES[code] == 'swimming_pool' else least
            found = class_detection.class_objects(result, code, limit * square, feedback.isCanceled)
            for geometry in found:
                number += 1
                feature = QgsFeature(fields)
                feature.setAttributes([number, flair_model.CLASSES[code], code, round(geometry.area() / square, 2)])
                geometry.convertToMultiType()
                feature.setGeometry(geometry)
                sink.addFeature(feature, QgsFeatureSink.Flag.FastInsert)
            counts.append(f"{self.class_names()[code]}: {len(found)}")
        feedback.setProgress(100.0)
        feedback.pushInfo(self.tr("{0} object(s) found in {1:.0f} s").format(number, time.time() - begin) + f" ({', '.join(counts)})")
        return {self.OUTPUT: sink_id, self.OBJECTS: number, self.HIDDEN_PERCENT: round(100.0 * result.hidden_share, 1),
                self.FAILED_TILES: result.failed, self.COARSE_IMAGE: int(result.coarse)}

    def name(self):
        return "detect_classes"

    def displayName(self):
        return self.tr("Find the buildings, pools or other classes of an orthophoto (FLAIR)")

    def shortHelpString(self):
        return self.tr(
            "FLAIR-HUB, a model of IGN (France), gives each pixel of an orthophoto one of 15 classes of land cover. The "
            "patches of the classes asked become polygons, with their class and their area.\n\n"
            "On three zones of 1 km² in France, two buildings found out of three were right, and six buildings out of ten "
            "were found. Trained on French orthophotos of 20 cm a pixel: elsewhere, or at another resolution, check the "
            "objects.\n\n"
            "The raster is drawn as in the map, in true colours. It runs on the CPU, 1 to 3 minutes a km², 16 km² at "
            "most. The sites IGN hides under a mosaic are left out.")
