"""NDVI on an explicit reflectance grid using the in-process QGIS raster calculator."""
from __future__ import annotations

import math
from pathlib import Path

from qgis.PyQt.QtCore import QCoreApplication
from qgis.analysis import QgsRasterCalculator, QgsRasterCalculatorEntry
from qgis.core import (QgsProcessingException, QgsProcessingParameterBand,
                       QgsProcessingParameterExtent, QgsProcessingParameterNumber, QgsProcessingParameterRasterDestination,
                       QgsProcessingParameterRasterLayer, QgsRasterFileWriter, QgsRectangle)

from .common import AccountAlgorithm


class NdviAlgorithm(AccountAlgorithm):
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
                       "and division by zero produce NoData. Any supplied scale and offset convert the values QGIS reads "
                       "to reflectance before the calculation.")

    def createInstance(self):
        return NdviAlgorithm()

    def initAlgorithm(self, config=None):
        number = QgsProcessingParameterNumber.Type.Double
        for key, title, band, scale, offset in (
                ("RED", self.tr("Red reflectance"), self.tr("Red band"), self.tr("Red scale"), self.tr("Red offset")),
                ("NIR", self.tr("Near-infrared reflectance"), self.tr("Near-infrared band"),
                 self.tr("Near-infrared scale"), self.tr("Near-infrared offset"))):
            self.addParameter(QgsProcessingParameterRasterLayer(key, title))
            self.addParameter(QgsProcessingParameterBand(key + "_BAND", band, 1, key, optional=True))
            self.addParameter(QgsProcessingParameterNumber(key + "_SCALE", scale, number, 1.0, optional=True, minValue=0.0))
            self.addParameter(QgsProcessingParameterNumber(key + "_OFFSET", offset, number, 0.0, optional=True))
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
        self._check_scene(red, nir)
        return entries, extent, crs, width, height

    def _check_scene(self, red, nir):
        from ...adapters.agent.source_metadata import stac_asset

        red_asset, nir_asset = stac_asset(red), stac_asset(nir)
        if red_asset and red_asset.get("format") != "red":
            raise QgsProcessingException(self.tr("Select the red reflectance band declared for this STAC scene."))
        if nir_asset and nir_asset.get("format") != "nir":
            raise QgsProcessingException(self.tr("Select the near-infrared reflectance band declared for this STAC scene."))
        catalogue = ("platform", "collection_id")
        if (red_asset and nir_asset and all(red_asset.get(key) == nir_asset.get(key) for key in catalogue)
                and red_asset["id"] != nir_asset["id"]):
            raise QgsProcessingException(self.tr("Choose red and near-infrared bands from the same STAC scene."))

    def _reflectance(self, parameters, context, key):
        scale = self.parameterAsDouble(parameters, key + "_SCALE", context)
        offset = self.parameterAsDouble(parameters, key + "_OFFSET", context)
        if not math.isfinite(scale) or scale <= 0 or not math.isfinite(offset):
            raise QgsProcessingException(self.tr("Reflectance requires a positive finite scale and a finite offset."))
        band = f'"{key.lower()}@1"'
        if scale == 1 and offset == 0:
            return band
        return f"({band} * {scale} + ({offset}))"

    def checkParameterValues(self, parameters, context):
        valid, reason = super().checkParameterValues(parameters, context)
        if not valid:
            return valid, reason
        try:
            self._analysis_inputs(parameters, context)
            for key in ("RED", "NIR"):
                self._reflectance(parameters, context, key)
        except QgsProcessingException as exc:
            return False, str(exc)
        return True, ""

    def processAlgorithm(self, parameters, context, feedback):
        entries, extent, crs, width, height = self._analysis_inputs(parameters, context)
        destination = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        driver = QgsRasterFileWriter.driverForExtension(Path(destination).suffix.lstrip("."))
        if not driver:
            raise QgsProcessingException(self.tr("Choose an output raster format supported by QGIS."))
        red, nir = (self._reflectance(parameters, context, key) for key in ("RED", "NIR"))
        calculator = QgsRasterCalculator(f"({nir} - {red}) / ({nir} + {red})", destination, driver,
                                         extent, crs, width, height, entries, context.transformContext())
        status = calculator.processCalculation(feedback)
        if feedback.isCanceled():
            return {}
        if int(status) != 0:
            raise QgsProcessingException(calculator.lastError() or self.tr("The QGIS raster calculation failed."))
        return {"OUTPUT": destination}
