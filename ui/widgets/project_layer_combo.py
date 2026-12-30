# -*- coding: utf-8 -*-
"""The layers of the project in the combo box of QGIS, one that can be made while QGIS removes a layer.

2026-12-29: QGIS announces a removal (``layersWillBeRemoved``) with the layers still in the project, and Qt does not call
a slot connected while a signal is being said. When a script, another extension or the agent removes the layer shown, the
dock turns to the next one within that signal. The first raster or point cloud of the session builds its panel then: its
list of terrain models kept the layer that QGIS deleted right after, and QGIS died when it read that one: to measure the
list, or at a later removal, which reads them all.

2026-12-30: the row of the layer that leaves is taken out by its place (``removeRows``), found by its whole id. QGIS
finds a row by the beginning of its id, whatever the case, and takes the first one out: with ``DTM_2019`` before ``dtm``
in the list, it took out a layer of the project and kept the one it deleted.

Two cases stay as QGIS leaves them:

- the list is made in a slot of ``layerWillBeRemoved(QgsMapLayer*)``, the last word of QGIS before it deletes the layer
  (it takes another extension to turn the dock there): the layer gone is still in the list, and it is offered, one that
  was left out too (``leave_out``) once the layers to leave out are told again. QGIS reads it at the next removal; a
  list that leaves layers out reads it one step sooner, when a layer to leave out arrives;
- a list made before the removal, with another layer first in it whose id begins with the one that leaves: QGIS itself
  takes that other layer out, as in its own lists. It is missing here until the project is read again, or until that
  layer is taken out and put back: the panel is made once in a session.
"""
from qgis.core import QgsMapLayer, QgsMapLayerModel, QgsProject
from qgis.gui import QgsMapLayerComboBox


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
        # Every row whose id begins with this one (the search of match() by default), then the one that has it whole:
        # the first found may be « dtm_2019 » when « dtm » leaves
        for index in model.match(model.index(0, 0), role, layer_id, -1):
            if index.data(role) == layer_id:
                model.removeRows(index.row(), 1)
                break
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
        if self._unwanted is not None and self._unwanted(layer):  # no other layer changes what is left out
            self._tell_left_out()

    def _tell_left_out(self, leaving=None):
        """``leaving``: the id of the layer about to be deleted, which is still in the project."""
        layers = {layer_id: layer for layer_id, layer in QgsProject.instance().mapLayers().items()
                  if layer_id != leaving and self._unwanted(layer)}
        self._left_out = tuple(layers)
        self.setExceptedLayerList(list(layers.values()))
