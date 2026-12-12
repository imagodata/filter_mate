"""NDVI on an explicit reflectance grid using the in-process QGIS raster calculator."""
from __future__ import annotations

import math
from pathlib import Path

from qgis.PyQt.QtCore import QCoreApplication
from qgis.analysis import QgsRasterCalculator, QgsRasterCalculatorEntry
from qgis.core import (QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingParameterBand,
                       QgsProcessingParameterExtent, QgsProcessingParameterRasterDestination,
                       QgsProcessingParameterRasterLayer, QgsRasterFileWriter, QgsRectangle)


class NdviAlgorithm(QgsProcessingAlgorithm):
    @staticmethod
    def tr(text):
        return QCoreApplication.translate("Processing", text)

    def name(self):
        return "ndvi"

    def displayName(self):
        return self.tr("NDVI from red and near-infrared reflectance")

    def group(self):
        return self.tr("Raster analysis")

    def groupId(self):
        return "raster_analysis"

    def tags(self):
        return ["ndvi", "sentinel", "vegetation", "reflectance"]

    def shortHelpString(self):
        return self.tr("Calculate (NIR − red) / (NIR + red) on aligned reflectance layers from the same acquisition. "
                       "The optional extent is clipped to the input and snapped to its pixel grid. Missing values "
                       "and division by zero produce NoData. Apply any required radiometric conversion first.")

    def createInstance(self):
        return NdviAlgorithm()

    def initAlgorithm(self, config=None):
        for key, title, band in (("RED", self.tr("Red reflectance"), self.tr("Red band")),
                                 ("NIR", self.tr("Near-infrared reflectance"), self.tr("Near-infrared band"))):
            self.addParameter(QgsProcessingParameterRasterLayer(key, title))
            self.addParameter(QgsProcessingParameterBand(key + "_BAND", band, 1, key, optional=True))
        self.addParameter(QgsProcessingParameterExtent("EXTENT", self.tr("Analysis extent"), optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", self.tr("NDVI")))

    def _analysis_inputs(self, parameters, context):
        red = self.parameterAsRasterLayer(parameters, "RED", context)
        nir = self.parameterAsRasterLayer(parameters, "NIR", context)
        if red is None or nir is None or not red.isValid() or not nir.isValid():
            raise QgsProcessingException(self.tr("Choose valid red and near-infrared rasters."))
        crs, extent = red.crs(), red.extent()
        width, height = red.width(), red.height()
        if (not crs.isValid() or nir.crs() != crs or nir.extent() != extent or nir.width() != width
                or nir.height() != height or width < 1 or height < 1 or extent.isEmpty()):
            raise QgsProcessingException(self.tr("Align both inputs to the same coordinate system and pixel grid before calculating NDVI."))
        if parameters.get("EXTENT"):
            clip = extent.intersect(self.parameterAsExtent(parameters, "EXTENT", context, crs))
            if clip.isEmpty():
                raise QgsProcessingException(self.tr("The analysis extent does not overlap the input rasters."))
            dx, dy = extent.width() / width, extent.height() / height
            xmin, ymin = extent.xMinimum(), extent.yMinimum()
            left = max(0, math.floor((clip.xMinimum() - xmin) / dx))
            right = min(width, math.ceil((clip.xMaximum() - xmin) / dx))
            bottom = max(0, math.floor((clip.yMinimum() - ymin) / dy))
            top = min(height, math.ceil((clip.yMaximum() - ymin) / dy))
            extent = QgsRectangle(xmin + left * dx, ymin + bottom * dy, xmin + right * dx, ymin + top * dy)
            width, height = right - left, top - bottom
        entries = []
        for key, layer in (("RED", red), ("NIR", nir)):
            band = key + "_BAND"
            number = self.parameterAsInt(parameters, band, context) if parameters.get(band) is not None else 1
            if not 1 <= number <= layer.bandCount():
                raise QgsProcessingException(self.tr("The selected band is missing from one of the inputs."))
            entry = QgsRasterCalculatorEntry()
            entry.ref, entry.raster, entry.bandNumber = key.lower() + "@1", layer, number
            entries.append(entry)
        if red.source() == nir.source() and entries[0].bandNumber == entries[1].bandNumber:
            raise QgsProcessingException(self.tr("Choose distinct red and near-infrared bands."))
        return entries, extent, crs, width, height

    def checkParameterValues(self, parameters, context):
        valid, reason = super().checkParameterValues(parameters, context)
        if not valid:
            return valid, reason
        try:
            self._analysis_inputs(parameters, context)
        except QgsProcessingException as exc:
            return False, str(exc)
        return True, ""

    def processAlgorithm(self, parameters, context, feedback):
        entries, extent, crs, width, height = self._analysis_inputs(parameters, context)
        destination = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        driver = QgsRasterFileWriter.driverForExtension(Path(destination).suffix.lstrip("."))
        if not driver:
            raise QgsProcessingException(self.tr("Choose an output raster format supported by QGIS."))
        calculator = QgsRasterCalculator('(\"nir@1\" - \"red@1\") / (\"nir@1\" + \"red@1\")', destination, driver,
                                         extent, crs, width, height, entries, context.transformContext())
        status = calculator.processCalculation(feedback)
        if feedback.isCanceled():
            return {}
        if int(status) != 0:
            raise QgsProcessingException(calculator.lastError() or self.tr("The QGIS raster calculation failed."))
        return {"OUTPUT": destination}
