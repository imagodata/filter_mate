"""The spatial filter of a panel: a choice of source features, its targets and its settings, stored as plain data."""
import math

try:
    from ...filtermate_core.domain.filter_options import BUFFER_TYPES, COMBINE_OPERATORS, PREDICATE_LABELS
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.domain.filter_options import BUFFER_TYPES, COMBINE_OPERATORS, PREDICATE_LABELS
if __package__ == "modules":
    from agent.panel_options import MAX_BUFFER
else:
    from ..agent.panel_options import MAX_BUFFER
from .cross import MAX_CHOSEN, MAX_TARGETS, clean_cross, make_cross
from .errors import WidgetError

SPATIAL = "spatial"
SINGLE, MULTIPLE, CUSTOM = "single_selection", "multiple_selection", "custom_selection"
MODES = (SINGLE, MULTIPLE, CUSTOM)  # those of adapters/native_filter/choice.py, which a test pins
# The part of FILTERING's settings a row stores; the layers to filter, the centroid layers and every has_* flag
# are derived from the targets when the row is used.
SETTING_KEYS = ("geometric_predicates", "source_layer_combine_operator", "other_layers_combine_operator",
                "buffer_value", "buffer_type", "buffer_segments", "buffer_value_expression",
                "use_centroids_source_layer", "simplify_tolerance")
MAX_EXPRESSION, MAX_SEGMENTS = 1000, 100
DEFAULT_SETTINGS = dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                        other_layers_combine_operator="", buffer_value=0.0, buffer_type="Round", buffer_segments=5,
                        buffer_value_expression="", use_centroids_source_layer=False, simplify_tolerance=0.0)


def make_spatial(entry, *, mode=MULTIPLE, expression="", key="", key_numeric=True, targets=(), settings=None,
                 filter_source=True, **_args):
    row = dict(entry, mode=mode, expression=expression, key=key, key_numeric=key_numeric, chosen=[],
               targets=list(targets), settings=dict(settings or {}), filter_source=filter_source, by_layer={})
    result = clean_spatial(row, entry)
    if result is None:
        raise WidgetError("A spatial filter needs a known mode, 1–50 other vector targets, valid predicates, "
                          "operators, buffer (type, 1–100 segments) and a true or false filter_source.")
    return result


def _number(value):
    """A finite float, or None for a bool, a non-number or a value that is not finite."""
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    try:
        value = float(value)
    except (ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def _clean_settings(stored):
    if not isinstance(stored, dict):
        return None
    own = dict(DEFAULT_SETTINGS, **{key: value for key, value in stored.items() if key in SETTING_KEYS})
    predicates = own["geometric_predicates"]
    if not isinstance(predicates, (list, tuple)) or not predicates or any(
            not isinstance(p, str) or p not in PREDICATE_LABELS for p in predicates):
        return None
    for key in ("source_layer_combine_operator", "other_layers_combine_operator"):
        if not isinstance(own[key], str) or own[key] not in ("",) + COMBINE_OPERATORS:
            return None
    value, tolerance = _number(own["buffer_value"]), _number(own["simplify_tolerance"])
    if value is None or abs(value) > MAX_BUFFER or tolerance is None or tolerance < 0:
        return None
    segments = own["buffer_segments"]
    if isinstance(segments, bool) or not isinstance(segments, int) or not 1 <= segments <= MAX_SEGMENTS:
        return None
    if not isinstance(own["buffer_type"], str) or own["buffer_type"] not in BUFFER_TYPES:
        return None
    expression = own["buffer_value_expression"]
    if not isinstance(expression, str) or len(expression) > MAX_EXPRESSION:
        return None
    if not isinstance(own["use_centroids_source_layer"], bool):
        return None
    return dict(geometric_predicates=list(dict.fromkeys(predicates)),
                source_layer_combine_operator=own["source_layer_combine_operator"],
                other_layers_combine_operator=own["other_layers_combine_operator"], buffer_value=value,
                buffer_type=own["buffer_type"], buffer_segments=segments, buffer_value_expression=expression,
                use_centroids_source_layer=own["use_centroids_source_layer"], simplify_tolerance=tolerance)


def _clean_targets(targets, source):
    if not isinstance(targets, (list, tuple)) or not 1 <= len(targets) <= MAX_TARGETS:
        return None
    clean, seen = [], set()
    for target in targets:
        layer_id = target.get("layer_id") if isinstance(target, dict) else None
        if not isinstance(layer_id, str) or not layer_id or layer_id == source:
            return None
        if layer_id not in seen:
            clean.append(dict(layer_id=layer_id, layer_name=str(target.get("layer_name") or ""),
                              centroid=bool(target.get("centroid", False))))
            seen.add(layer_id)
    return clean


def _clean_chosen(chosen):
    """The keys of a choice: scalars only, each once in the order given, at most MAX_CHOSEN."""
    keys = []
    for value in chosen:
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            continue
        if isinstance(value, float) and not math.isfinite(value):
            continue
        if value not in keys:
            keys.append(value)
        if len(keys) == MAX_CHOSEN:
            break
    return keys


def clean_spatial(stored, base):
    mode, expression, key = stored.get("mode", MULTIPLE), stored.get("expression", ""), stored.get("key", "")
    key_numeric, filter_source = stored.get("key_numeric", True), stored.get("filter_source", True)
    if not isinstance(mode, str) or mode not in MODES:
        return None
    if not isinstance(expression, str) or len(expression) > MAX_EXPRESSION or not isinstance(key, str):
        return None
    if not isinstance(key_numeric, bool) or not isinstance(filter_source, bool):
        return None
    targets = _clean_targets(stored.get("targets"), base.get("layer_id"))
    settings = _clean_settings(stored.get("settings", {}))
    chosen = stored.get("chosen", [])
    if targets is None or settings is None or not isinstance(chosen, list):
        return None
    by_layer = stored.get("by_layer")
    return dict(base, mode=mode, expression=expression, key=key, key_numeric=key_numeric,
                chosen=_clean_chosen(chosen), targets=targets, settings=settings, filter_source=filter_source,
                by_layer=by_layer if isinstance(by_layer, dict) else {})


def summary_spatial(row, share_values):
    return dict(mode=row["mode"], expression=row["expression"] if share_values else "",
                targets=[t["layer_name"] for t in row["targets"]],
                chosen=list(row["chosen"]) if share_values else len(row["chosen"]))


def convert_cross(stored, base):
    """Read a spatial list stored by 5.1.5 (a ``cross`` row) as the spatial filter it has become.

    Args:
        stored: The row as the project holds it.
        base: Its identity: id, layer, title and field.

    Returns:
        The row of kind ``spatial`` (a choice of several features, the same key, targets and filter_source), or
        None when the stored row is damaged.
    """
    cross = clean_cross(stored, base)
    if cross is None:
        return None
    settings = dict(geometric_predicates=cross["predicates"], buffer_value=cross["buffer"])
    row = dict(base, kind=SPATIAL, mode=MULTIPLE, expression=cross["display"], key=cross["key"],
               chosen=cross["chosen"], targets=cross["targets"], settings=settings,
               filter_source=cross["filter_source"])
    return clean_spatial(row, dict(base, kind=SPATIAL))


def make_converted_cross(entry, **args):
    """What the agent's ``cross`` rows come out as: a spatial filter choosing several features."""
    result = convert_cross(make_cross(entry, **args), entry)
    if result is None:
        raise WidgetError("A cross list needs a unique key, 1–50 other vector targets, valid predicates and buffer.")
    return result
