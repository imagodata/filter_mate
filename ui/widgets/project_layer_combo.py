# -*- coding: utf-8 -*-
"""The layers of the project in the combo box of QGIS, one that can be made at any time.

2026-12-29: QGIS announces a removal (``layersWillBeRemoved``) with the layers still in the project, and Qt does not call
a slot connected while a signal is being said. When a script, another extension or the agent removes the layer shown, the
dock turns to the next one within that signal. The first raster or point cloud of the session builds its panel then: its
list of terrain models kept the layer that QGIS deleted right after, and QGIS died when it read that one: to measure the
list, or at a later removal, which reads them all.
"""
from qgis.core import QgsProject
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import Q_ARG, QMetaObject, Qt


class ProjectLayerCombo(QgsMapLayerComboBox):
    """``QgsMapLayerComboBox`` whose list also lets go of the layers that were leaving while it was made."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # Said for each layer right before its deletion, once layersWillBeRemoved is over
        QgsProject.instance().layerWillBeRemoved[str].connect(self._forget)

    def _forget(self, layer_id):
        """Take the layer out of the list, unless QGIS did it already."""
        # A protected slot: Python may not call it, Qt does by its name
        QMetaObject.invokeMethod(self.model().sourceModel(), "removeLayers", Qt.ConnectionType.DirectConnection,
                                 Q_ARG("QStringList", [layer_id]))
