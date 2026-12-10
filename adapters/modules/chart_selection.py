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


def select(layer, expression: str) -> bool:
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
        if QgsExpression(expression).hasParserError():
            logger.debug("Chart selection expression could not be parsed")
            return False
        behavior = getattr(Qgis, "SelectBehavior", None)
        if behavior is None:
            behavior = QgsVectorLayer.SelectBehavior
        layer.selectByExpression(expression, behavior.SetSelection)
        return True
    except (RuntimeError, AttributeError, TypeError, ValueError):
        logger.debug("Chart selection could not be applied", exc_info=True)
        return False
