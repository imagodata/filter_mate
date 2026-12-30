"""Bounded visible-selected widget summaries; total summaries and filtering are independent."""
import logging
from typing import Optional

from ..agent import agent_widgets
from ...core.modules.selection_summary import selected_counts

logger = logging.getLogger("FilterMate.Charts")


def read(row: dict, bars=None, ahead=None) -> Optional[dict]:
    """A selected value/count overlay, None when inactive/unavailable, or limited before any oversized read.
    ``ahead``: as for ``agent_widgets._field_values``."""
    from ..public_api.introspection import MAX_STAT_FEATURES, _refuse_web_service
    try:
        layer = agent_widgets.widget_layer(row)
        if layer is None or not layer.selectedFeatureCount():
            return None
        _refuse_web_service(layer)
        if layer.selectedFeatureCount() > MAX_STAT_FEATURES:
            return dict(value=None, counts=None, limited=True)
        if row["kind"] == "stat":
            return dict(value=agent_widgets.stat_value(row, selected_only=True, ahead=ahead), counts=None, limited=False)
        if row["kind"] == "summary":
            return dict(value=agent_widgets.summary_statistics(row, selected_only=True, ahead=ahead), counts=None,
                        limited=False)
        if bars is None or (not row.get("data_expression") and layer.fields().lookupField(row.get("field", "")) < 0):
            return None
        counts = agent_widgets._field_values(row, selected_only=True, ahead=ahead, then=lambda values: selected_counts(
            bars, row["mode"], values))
        if counts is None:
            # A provider may understate the size. _field_values still stops after the limit plus one.
            return dict(value=None, counts=None, limited=True)
        return dict(value=None, counts=counts, limited=False)
    except (RuntimeError, ValueError, TypeError, AttributeError):
        logger.debug("Selected widget summary could not be read", exc_info=True)
        return None
