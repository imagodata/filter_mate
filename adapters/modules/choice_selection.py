"""What the choices of a panel that wait for Filter select on the map: the selection says what Filter would keep.

A panel filters when its Filter is clicked (asked on 16/12/2026): until then, a value ticked, a range moved or a zone
picked selects on its layer, as a bar clicked in a chart always did. The expressions are for QGIS
(``chart_selection.select``), not for the filter of a provider.
"""
from ...core.modules import kinds
from ...core.modules.apply_plan import settings
from ...core.modules.shared_choice import lists
from ...core.modules.spatial import chooses
from ...core.modules.widget_types import CHART
from ..agent import agent_widgets
from . import pick_expression, runner
from .chart_selection import quote_field, quote_value
from .long_reads import file_count, filtered_file
from .result_zoom import choice_expression

# Features of a layer past which a list, a range or a zone no longer selects: reading them takes more than a second
# at each tick (1.4 s for 300,000 of a GeoPackage), and the choice waits for Filter all the same.
MAX_FEATURES = 300000


def waiting(module, layer, pointed=False):
    """What the lists, the ranges and the spatial filters of a panel ask of ``layer`` and its Filter has not done.

    Args:
        module: The panel, its rows found in their layers (``ModuleTab.widgets``).
        layer: A layer of the project.
        pointed: The choices of the spatial filters that leave ``layer`` as it is (``filter_source`` false) instead:
            Filter keeps all its features, so they are shown while nothing else is asked of it, and never crossed.

    Returns:
        QGIS expressions, to cross; none for a panel that applies each choice by itself, nor for what the layer
        already holds (it would select everything the filter left). The charts are not in them: their choices are
        those they show (``ModuleTab.picks``).
    """
    if module.get("auto"):
        return []
    layer_id, held = layer.id(), set()
    state = module.get("applied", {}).get(layer_id)
    standing = state is not None and runner._carried(layer, state)
    if standing:
        held = set(runner._parts(state.get("conditions")))
    # A spatial filter is done when its panel filtered just this, whatever the other panels added to its source since
    done = bool(module.get("applied")) and module.get("applied_settings") == settings(module)
    found = []
    for row in module["rows"]:
        kind = kinds.get(row.get("kind"))
        if kind is None or row.get("layer_id") != layer_id or not row.get("on", True) or row["kind"] == CHART:
            continue
        if kind.role == kinds.SPATIAL and lists(row, module["rows"]):
            continue  # it reads the list of its layer, which selects what it chooses: nothing of its own
        if pointed != (kind.role == kinds.SPATIAL and not row.get("filter_source", True)):
            continue
        if kind.role == kinds.SPATIAL:
            expression = "" if done or not chooses(row) else choice_expression(row)
        elif kind.role in kinds.FILTERS and kind.condition is not None:
            written = kind.condition(row, agent_widgets.quote_field, agent_widgets.value_quoter(layer))
            if not written or set(runner._parts([written])) <= held:
                continue
            # A joined or virtual field: the layer holds the list of the features, not these words (pick_expression)
            if done and standing and pick_expression.beyond_source(layer, written):
                continue
            expression = kind.condition(row, quote_field, quote_value)
        else:
            continue
        if expression:
            found.append(expression)
    return found


def too_many(layer):
    """Whether a list, a range or a zone selects nothing in ``layer`` (``MAX_FEATURES``, or a count its provider does
    not know)."""
    file = filtered_file(layer)  # counted in a task already (``WidgetsDriver._count_first``)
    count = file_count(file, layer) if file is not None else None
    return not 0 <= (layer.featureCount() if count is None or count < 0 else count) <= MAX_FEATURES
