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

2026-12-30: a layer that is never offered (``leave_out``) and stays in the list that way keeps its address left out:
from then on QGIS is told nothing more, or it would offer a deleted layer and read it.
"""
from qgis.core import QgsMapLayer, QgsMapLayerModel, QgsProject
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import Q_ARG, QMetaObject, Qt


class ProjectLayerCombo(QgsMapLayerComboBox):
    """``QgsMapLayerComboBox`` whose list also lets go of the layers that were leaving while it was made."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._unwanted, self._left_out = None, ()  # which layers are never offered, the ids of those (``leave_out``)
        # The last word of QGIS for each layer, right before its deletion: after layersWillBeRemoved, and after
        # layerWillBeRemoved(str), where another extension may turn the dock to another layer too (2026-12-30)
        QgsProject.instance().layerWillBeRemoved[QgsMapLayer].connect(self._forget)
        # Said for each layer before ``layersAdded``, where the list reads it: one to leave out is never in the list,
        # even for a moment
        QgsProject.instance().layerWasAdded.connect(self._arrived)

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
        elif found and layer_id in self._left_out:
            # Another layer comes first. Behind it, this one stays in the list once deleted (the second case above):
            # what QGIS leaves out then stays as it is, this address in it
            if any(index.data(role) == layer_id for index in model.match(model.index(0, 0), role, layer_id, -1)):
                self._unwanted, self._left_out = None, ()
        if layer_id in self._left_out:
            self._tell_left_out(leaving=layer_id)

    def leave_out(self, unwanted):
        """Never offer the layers of the project that ``unwanted(layer)`` says, those added later included.

        2026-12-30: QGIS keeps the layers to leave out by their addresses. Once one of them was removed, a layer added
        next often took its address: a terrain model was not offered. QGIS is told them again, from the project, when
        one comes or goes. What it holds is never read back: ``exceptedLayerList()`` makes Python objects of layers that
        may be deleted, and QGIS 3.22 dies of it.
        """
        self._unwanted = unwanted
        self._tell_left_out()

    def _arrived(self, layer):
        if self._unwanted is not None and self._unwanted(layer):
            self._tell_left_out()

    def _tell_left_out(self, leaving=None):
        """``leaving``: the id of the layer about to be deleted, which is still in the project."""
        layers = {layer_id: layer for layer_id, layer in QgsProject.instance().mapLayers().items()
                  if layer_id != leaving and self._unwanted(layer)}
        self._left_out = tuple(layers)
        self.setExceptedLayerList(list(layers.values()))
