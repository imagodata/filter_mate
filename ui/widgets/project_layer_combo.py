# -*- coding: utf-8 -*-
"""The layers of the project in the combo box of QGIS, one that can be made while QGIS removes a layer.

2026-12-29: QGIS announces a removal (``layersWillBeRemoved``) with the layers still in the project, and Qt does not call
a slot connected while a signal is being said. When a script, another extension or the agent removes the layer shown, the
dock turns to the next one within that signal. The first raster or point cloud of the session builds its panel then: its
list of terrain models kept the layer that QGIS deleted right after, and QGIS died when it read that one: to measure the
list, or at a later removal, which reads them all.

Two cases stay as QGIS leaves them, the layer gone is still in the list:

- the list is made in a slot of ``layerWillBeRemoved(QgsMapLayer*)``, the last word of QGIS before it deletes the layer;
- the list is made during the removal, and another layer comes first in it whose id begins with the one that leaves. A
  list just made has the order of the ids, only their case can do that (``DTM_2019`` before ``dtm``). ``removeLayers``
  would take that other one out, a layer of the project: it is not called.

In a list made before, QGIS itself takes that other layer out, as in its own lists. The one gone leaves this one after
it when a single such layer came first; with two or more, it stays here too, as in the lists of QGIS.
"""
from qgis.core import QgsMapLayer, QgsMapLayerModel, QgsProject
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import Q_ARG, QMetaObject, Qt


class ProjectLayerCombo(QgsMapLayerComboBox):
    """``QgsMapLayerComboBox`` whose list also lets go of the layers that were leaving while it was made."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # The last word of QGIS for each layer, right before its deletion: after layersWillBeRemoved, and after
        # layerWillBeRemoved(str), where another extension may turn the dock to another layer too (2026-12-30)
        QgsProject.instance().layerWillBeRemoved[QgsMapLayer].connect(self._forget)

    def _forget(self, layer):
        """Take the layer out of the list, unless QGIS did it already."""
        layer_id = layer.id()
        model = self.model().sourceModel()
        role = QgsMapLayerModel.LayerIdRole
        # removeLayers takes out the first row whose id begins with this one (the search of match() by default): once
        # « dtm » is out, that would be « dtm_2019 »
        found = model.match(model.index(0, 0), role, layer_id, 1)
        if found and found[0].data(role) == layer_id:
            # A protected slot: Python may not call it, Qt does by its name
            QMetaObject.invokeMethod(model, "removeLayers", Qt.ConnectionType.DirectConnection,
                                     Q_ARG("QStringList", [layer_id]))
