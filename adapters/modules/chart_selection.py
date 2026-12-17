"""Write a chart's transient selection with QGIS expressions, without filtering or history."""
import logging

from qgis.core import Qgis, QgsExpression, QgsVectorLayer

try:
    from ...filtermate_core.domain.source_capability import classify_layer
except ImportError:  # stand-alone core imports
    from filtermate_core.domain.source_capability import classify_layer

logger = logging.getLogger("FilterMate.Charts")
quote_field = QgsExpression.quotedColumnRef
quote_value = QgsExpression.quotedValue


def select(layer, expression: str, *, extent=None) -> bool:
    """Set or clear a valid layer's selection; refuse invalid expressions and remote-service reads."""
    try:
        if layer is None or not layer.isValid():
            return False
        if not expression:
            layer.removeSelection()
            return True
        if classify_layer(layer).is_remote_service:
            logger.debug("Chart selection refused on a web service")
            return False
        parsed = QgsExpression(expression)
        if parsed.hasParserError():
            logger.debug("Chart selection expression could not be parsed")
            return False
        behavior = getattr(Qgis, "SelectBehavior", None)
        if behavior is None:
            behavior = QgsVectorLayer.SelectBehavior
        if extent is None:
            layer.selectByExpression(expression, behavior.SetSelection)
        else:
            from qgis.core import QgsFeatureRequest
            from ..public_api.introspection import MAX_STAT_FEATURES
            request = QgsFeatureRequest().setFilterExpression(expression).setFilterRect(extent)
            flags = QgsFeatureRequest.Flag.ExactIntersect
            if not parsed.needsGeometry():
                flags |= QgsFeatureRequest.Flag.NoGeometry
            request.setFlags(flags)
            request.setExpressionContext(layer.createExpressionContext())
            request.setNoAttributes()
            request.setLimit(MAX_STAT_FEATURES + 1)
            ids = [feature.id() for feature in layer.getFeatures(request)]
            if len(ids) > MAX_STAT_FEATURES:
                return False
            layer.selectByIds(ids, behavior.SetSelection)
        return True
    except (RuntimeError, AttributeError, TypeError, ValueError):
        logger.debug("Chart selection could not be applied", exc_info=True)
        return False


def select_ids(layer, _expression: str = "", *, ids=()) -> bool:
    """Set the selection of a valid layer to the features ``ids``, none for no id."""
    try:
        if layer is None or not layer.isValid():
            return False
        if not ids:
            layer.removeSelection()
            return True
        behavior = getattr(Qgis, "SelectBehavior", None) or QgsVectorLayer.SelectBehavior
        layer.selectByIds(list(ids), behavior.SetSelection)
        return True
    except (RuntimeError, AttributeError, TypeError, ValueError):
        logger.debug("Features could not be selected", exc_info=True)
        return False
