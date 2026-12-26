"""
``filtermate:terrain_buildings_trees`` - the terrain, the buildings and the trees of a point cloud, without a model.

The PDAL shipped with QGIS gives grids of 0.5 m; the classes of the file are used when it has them, and
the ground, the roofs and the crowns are found by their shape otherwise (``point_cloud_chain``). Like
``filtermate:detect_classes`` it runs in the background and changes no layer of the project.

Author: FilterMate Team
"""

import logging
import math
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
    QgsProcessingParameterRasterDestination,
)

from .class_detection_algorithm import _field
from .common import FilterMateAlgorithm, QgsProcessingParameterPointCloudLayer
from .segmentation_algorithm import _double_field, _multipolygon

logger = logging.getLogger(__name__)


def _is_metric(crs):
    """Whether the coordinates of ``crs`` are metres: the settings of the chain are."""
    from qgis.core import Qgis, QgsUnitTypes
    units = getattr(Qgis, 'DistanceUnit', None) or QgsUnitTypes
    metres = getattr(units, 'Meters', None)
    return crs.isValid() and not crs.isGeographic() and crs.mapUnits() == (
        metres if metres is not None else QgsUnitTypes.DistanceMeters)


def _true_scale(crs, extent, context):
    """Whether a metre of the map is one on the ground, within 2 %: areas and heights would be wrong in Web Mercator."""
    from qgis.core import QgsDistanceArea, QgsPointXY
    measure = QgsDistanceArea()
    measure.setSourceCrs(crs, context)
    measure.setEllipsoid(crs.ellipsoidAcronym() or 'EPSG:7030')
    centre = extent.center()
    for dx, dy in ((50.0, 0.0), (0.0, 50.0)):
        length = measure.measureLine(QgsPointXY(centre.x() - dx, centre.y() - dy), QgsPointXY(centre.x() + dx, centre.y() + dy))
        if not abs(length - 100.0) <= 2.0:
            return False
    return True


def _heights_in_metres(crs):
    """False when the vertical part of ``crs`` says another unit; a CRS without one says nothing."""
    from osgeo import osr
    system = osr.SpatialReference()
    try:
        if system.ImportFromWkt(crs.toWkt()) != 0 or not system.IsCompound():
            return True
        return abs(system.GetTargetLinearUnits('VERT_CS') - 1.0) < 1e-6
    except RuntimeError:  # GDAL exceptions turned on
        return True


class TerrainBuildingsTreesAlgorithm(FilterMateAlgorithm):
    """Terrain and heights as rasters, one polygon per building and per tree, from a point cloud."""

    CLOUD = "CLOUD"
    WAY = "WAY"
    EXTENT = "EXTENT"
    MIN_BUILDING = "MIN_BUILDING"
    MIN_TREE = "MIN_TREE"
    TERRAIN = "TERRAIN"
    HEIGHTS = "HEIGHTS"
    BUILDINGS = "BUILDINGS"
    TREES = "TREES"
    BUILDING_COUNT = "BUILDING_COUNT"
    TREE_COUNT = "TREE_COUNT"
    CLASSES_USED = "CLASSES_USED"

    def flags(self):
        """Nothing of the project is changed: it may run in the background, the dock stays usable."""
        return QgsProcessingAlgorithm.flags(self)

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterPointCloudLayer(
            self.CLOUD, self.tr("Point cloud (a LAS, LAZ, COPC or EPT file)")))
        self.addParameter(QgsProcessingParameterEnum(self.WAY, self.tr("Classes of the points"), options=[
            self.tr("Used when the file has them"), self.tr("Those of the file only"), self.tr("Not used: found again by their shape")],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterExtent(
            self.EXTENT, self.tr("Area to read (the whole cloud when empty, 4 km² at most)"), optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.MIN_BUILDING, self.tr("Least area of a building, in m²"),
            type=QgsProcessingParameterNumber.Type.Double, defaultValue=20.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.MIN_TREE, self.tr("Least height of a tree, in metres"),
            type=QgsProcessingParameterNumber.Type.Double, defaultValue=3.0, minValue=2.0))
        self.addParameter(QgsProcessingParameterRasterDestination(self.TERRAIN, self.tr("Terrain (altitude)"), optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.HEIGHTS, self.tr("Height above the terrain"), optional=True, createByDefault=False))
        for key, text in ((self.BUILDINGS, self.tr("Buildings")), (self.TREES, self.tr("Trees"))):
            self.addParameter(QgsProcessingParameterFeatureSink(
                key, text, QgsProcessing.SourceType.TypeVectorPolygon, optional=True))
        self.addOutput(QgsProcessingOutputNumber(self.BUILDING_COUNT, self.tr("Number of buildings")))
        self.addOutput(QgsProcessingOutputNumber(self.TREE_COUNT, self.tr("Number of trees")))
        self.addOutput(QgsProcessingOutputNumber(self.CLASSES_USED, self.tr("Ground read from the classes of the file (1) or not (0)")))

    def prepareAlgorithm(self, parameters, context, feedback):
        """What the background needs of the layer, read on the main thread."""
        super().prepareAlgorithm(parameters, context, feedback)  # the account
        from ...adapters.qgis.coverage_layers import pdal_cli
        from ...adapters.qgis.coverage_layers.snapshots import registry
        layer = self.parameterAsLayer(parameters, self.CLOUD, context)
        if layer is None or not layer.isValid() or not hasattr(layer, 'pointCount'):
            raise QgsProcessingException(self.tr("The point cloud cannot be read"))
        reason = pdal_cli.copc_unavailable_reason()  # 2.4 writes the grids of some points only
        if reason:
            logger.warning(f"[FM5] terrain of a point cloud: {reason}")
            raise QgsProcessingException(self.tr("PDAL 2.4 or later is needed: it comes with QGIS on Windows and macOS, and is a package on Linux"))
        crs = layer.crs()
        if not crs.isValid():
            raise QgsProcessingException(self.tr("The point cloud has no coordinate system: set the one of the layer first"))
        snapshot = registry().get(layer.id())
        filtered = bool(layer.subsetString()) or snapshot is not None
        source = layer.source()
        if snapshot is not None and snapshot.pristine_source:  # a copy made by a filter: the file it comes from is read
            source = snapshot.pristine_source
            whole = type(layer)(source, 'pristine', snapshot.pristine_provider or layer.providerType())
            layer = whole if whole.isValid() else layer
        extent = full = layer.extent()
        if not _is_metric(crs) or not _heights_in_metres(crs):
            raise QgsProcessingException(self.tr("The coordinates of the point cloud must be in metres: reproject it first"))
        if not _true_scale(crs, full, context.transformContext()):
            raise QgsProcessingException(self.tr(
                "A metre of this projection is not one on the ground (Web Mercator is so): reproject the point cloud first"))
        asked = self.parameterAsExtent(parameters, self.EXTENT, context, crs)
        if asked is not None and not asked.isNull() and not asked.isEmpty():
            extent = full.intersect(asked)
            if extent.isEmpty():
                raise QgsProcessingException(self.tr("The area asked is off the point cloud"))
        area = full.width() * full.height()
        share = extent.width() * extent.height() / area if area > 0 else 1.0
        self._cloud = dict(
            source=source, crs=crs,
            bounds=(extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()),
            points=max(0.0, float(layer.pointCount() or 0)) * share, filtered=filtered)
        return True

    def _said(self, error):
        """A sentence for a ChainError. Never its text: it may hold a path, and the agent reads these messages."""
        return {
            'area': self.tr("The area to read is empty"),
            'too_large': self.tr("The area is too large for one run (4 km² at most): give a smaller extent"),
            'too_many_points': self.tr("Too many points to find the ground without classes (60 million at most): give a smaller extent"),
            'format': self.tr("This point cloud cannot be read by PDAL: choose a LAS, LAZ, COPC or EPT file (COPC or EPT on a server), "
                              "not a virtual point cloud"),
            'empty': self.tr("No point of a laser pulse in this area: it is empty, or the cloud was made from photographs"),
            'no_ground': self.tr("No ground in this area: no point there has the ground class, or nothing low enough was found"),
        }.get(error.reason) or self.tr("The point cloud could not be read") + ' ' + self.tr("(the reason is in the FilterMate log)")

    def processAlgorithm(self, parameters, context, feedback):
        from ...adapters.qgis.coverage_layers import point_cloud_chain as chain
        cloud, crs = self._cloud, self._cloud['crs']
        asked = {key: parameters.get(key) not in (None, '') for key in (self.TERRAIN, self.HEIGHTS, self.BUILDINGS, self.TREES)}
        if not any(asked.values()):
            raise QgsProcessingException(self.tr("Nothing to write: choose at least one output"))
        if cloud['filtered']:
            feedback.pushWarning(self.tr("The filter of the layer is not used: every point of the file is read"))
        begin, done = time.time(), {'classes': 5, 'ground': 25, 'buildings': 70, 'trees': 80}
        said = {'classes': self.tr("Reading the points…"), 'ground': self.tr("Finding the ground without classes…"),
                'buildings': self.tr("Looking for the buildings…"), 'trees': self.tr("Looking for the trees…")}

        def step(name):
            feedback.setProgress(done[name])
            feedback.pushInfo(said[name])

        try:
            result = chain.compute(
                cloud['source'], cloud['bounds'], self.parameterAsEnum(parameters, self.WAY, context), cloud['points'],
                asked[self.BUILDINGS], asked[self.TREES], self.parameterAsDouble(parameters, self.MIN_BUILDING, context),
                self.parameterAsDouble(parameters, self.MIN_TREE, context), feedback.isCanceled, step)
        except chain.ChainError as exc:
            logger.warning(f"[FM5] terrain of a point cloud: {exc.reason}: {exc}")
            raise QgsProcessingException(self._said(exc)) from None
        if result.canceled:
            feedback.pushWarning(self.tr("Canceled: nothing was written"))
            return {}
        feedback.setProgress(90)
        found = {self.BUILDING_COUNT: 0, self.TREE_COUNT: 0, self.CLASSES_USED: int(result.ground_from_classes)}
        for key, values in ((self.TERRAIN, result.ground), (self.HEIGHTS, result.height)):
            if asked[key] and not feedback.isCanceled():
                path = self.parameterAsOutputLayer(parameters, key, context)
                try:
                    chain.write_grid(path, values, result.grid, crs.toWkt())
                except (chain.ChainError, RuntimeError) as exc:
                    logger.warning(f"[FM5] terrain of a point cloud not written: {exc}")
                    raise QgsProcessingException(self.tr("A raster could not be written") + ' '
                                                 + self.tr("(the reason is in the FilterMate log)")) from None
                found[key] = path
        for key, count, labels, height, names in (
                (self.BUILDINGS, self.BUILDING_COUNT, result.buildings, result.height, ("building", "area_m2", "height_m")),
                (self.TREES, self.TREE_COUNT, result.trees, result.tree_height, ("tree", "crown_m2", "height_m", "crown_diameter_m"))):
            if asked[key] and not feedback.isCanceled():
                found[key], found[count] = self._write(parameters, key, context, feedback, names, chain.objects(labels, height, result.grid), crs)
        self._report(result, asked, found, feedback, time.time() - begin)
        feedback.setProgress(100.0)
        return found

    def _write(self, parameters, key, context, feedback, names, objects, crs):
        """One multipolygon per object; ``(the sink, how many)``."""
        from qgis.core import QgsFeature, QgsFeatureSink, QgsFields, QgsGeometry
        fields = QgsFields()
        for name in names:
            fields.append(_field(name, 'int') if name == names[0] else _double_field(name))
        sink, sink_id = self.parameterAsSink(parameters, key, context, fields, _multipolygon(), crs)
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, key))
        for number, (parts, area, highest, median) in enumerate(objects, 1):
            if feedback.isCanceled():
                break
            pieces = []
            for wkb in parts:
                piece = QgsGeometry()
                piece.fromWkb(wkb)
                pieces.append(piece)
            geometry = pieces[0] if len(pieces) == 1 else QgsGeometry.collectGeometry(pieces)
            geometry.convertToMultiType()
            values = [number, round(area, 2)]
            # a building by its middle height (its highest point may be an antenna), a tree by its summit
            values += [round(median, 2)] if key == self.BUILDINGS else [round(highest, 2), round(2 * math.sqrt(area / math.pi), 2)]
            feature = QgsFeature(fields)
            feature.setAttributes([None if value != value else value for value in values])
            feature.setGeometry(geometry)
            if not sink.addFeature(feature, QgsFeatureSink.Flag.FastInsert):
                raise QgsProcessingException(self.writeFeatureError(sink, parameters, key))
        return sink_id, len(objects)

    def _report(self, result, asked, found, feedback, seconds):
        """Where each output comes from, and what it is worth."""
        shaped = []
        if not result.ground_from_classes:
            shaped.append(self.tr("ground"))
        if asked[self.BUILDINGS] and not result.buildings_from_classes:
            shaped.append(self.tr("buildings"))
        if asked[self.TREES] and not result.trees_from_classes:
            shaped.append(self.tr("trees"))
        if shaped:
            feedback.pushWarning(self.tr("Found by their shape, without the classes of the file: {0}. Check them").format(", ".join(shaped)))
        if result.single_return and ((asked[self.TREES] and not result.trees_from_classes)
                                     or (asked[self.BUILDINGS] and not result.buildings_from_classes)):
            feedback.pushWarning(self.tr("No pulse came back twice in this area: its trees cannot be told from the rest"))
        feedback.pushInfo(self.tr("{0} points read, {1} building(s), {2} tree(s), in {3:.0f} s").format(
            f"{result.points:,}".replace(",", " "), found[self.BUILDING_COUNT], found[self.TREE_COUNT], seconds))

    def name(self):
        return "terrain_buildings_trees"

    def displayName(self):
        return self.tr("Terrain, buildings and trees of a point cloud")

    def tags(self):
        return ["lidar", "las", "laz", "copc", "dtm", "mnt", "chm", "mnh", "smrf", "pdal", "crown", "houppier", "roof"]

    def shortHelpString(self):
        return self.tr(
            "From a LiDAR file: the altitude of the terrain and the height above it (rasters of 0.5 m), the "
            "outline of the buildings and the crown of each tree, with their height.\n\n"
            "The classes of the file are used when the area read has them. Without classes the ground, the roofs and the crowns are "
            "found by their shape, without a model.\n\n"
            "Checked on five tiles of 1 km² of LiDAR HD (IGN, France), against the terrain of IGN, the buildings of BD TOPO "
            "and the trees of Lyon. Without classes: terrain within 5 cm for half of the cells, but several metres off under "
            "some very large halls; six buildings found out of ten, eight out of ten of those found were right; nine trees "
            "out of ten in the streets of Lyon. Woods were not checked: crowns there merge more.\n\n"
            "PDAL reads the file outside QGIS: 10 to 30 s a km², and without classes up to 5.5 GB of memory. QGIS then takes 1 GB "
            "for 1 km², 3 GB for 4 km². A cloud made from "
            "photographs has no pulse to tell a tree from a roof.")
