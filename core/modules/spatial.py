"""The spatial filter of a panel: a choice of source features, its targets and its settings, stored as plain data."""
import math

try:
    from ...filtermate_core.domain.expression_kind import is_filter_expression
    from ...filtermate_core.domain.filter_options import BUFFER_TYPES, COMBINE_OPERATORS, PREDICATE_LABELS
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.domain.expression_kind import is_filter_expression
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
MAX_BY_LAYER, MAX_BY_LAYER_KEY = 50, 200  # the entries of by_layer and the length of a layer id in it
DEFAULT_SETTINGS = dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                        other_layers_combine_operator="", buffer_value=0.0, buffer_type="Round", buffer_segments=5,
                        buffer_value_expression="", use_centroids_source_layer=False, simplify_tolerance=0.0)


def is_display_expression(expression):
    """Whether an expression selects nothing by itself: empty, a field or a display function.

    The rule EXPLORING applies to the custom selection (adapters/native_filter/choice), without QGIS: anything
    that is not a boolean filter expression is a display expression.

    Args:
        expression: The custom expression of a choice.

    Returns:
        True for an empty expression, a field name, a function such as COALESCE or an arithmetic expression.
    """
    return not is_filter_expression(expression or "")


def chooses(row):
    """Whether a spatial row holds a choice of source features, so that the filter is a step of the pass.

    Args:
        row: A row of kind ``spatial``.

    Returns:
        True for one or several keys chosen with the field that holds them, or for a custom expression that
        selects (not an empty one, nor only a field).
    """
    if row.get("mode") == CUSTOM:
        return not is_display_expression(row.get("expression") or "")
    return bool(row.get("chosen")) and bool(row.get("key"))


def acts(row):
    """Whether a spatial row is a step of the pass: it holds a choice (``chooses``) and a layer to filter is ticked.

    With none ticked it filters nothing, its source neither, and reads as a filter without a choice everywhere a
    step counts (the plan, the order of two panels, the stages, the figures of a duo): its row says to tick them
    (decided on 20/12/2026: a duo filters the layers the user ticks, none by default). What is chosen in it stays a
    choice where the row is read alone (``chooses``): its chip, and the selection on the map of a panel that has
    filtered nothing else yet. Known limit (review of 20/12/2026): no step, so nothing that changes for the pass;
    EXPLORING and FILTERING take that choice, and a panel that has already filtered selects it, once a layer is
    ticked."""
    return chooses(row) and bool(row.get("targets"))


def form_targets(stored, asked, stands_for, source=""):
    """The targets of a row saved from its form, which lists the layers of the project by name.

    Those the row had keep their place, so that a save that changes none of them writes the same list (a pass for
    nothing otherwise, in a panel that filters by itself); a target whose layer is away, which no form can list,
    stays where it is until its layer comes back, as in its row (``SpatialRow._commit_targets``); the layers just
    ticked come after, in the order of the form. One the row had, whose layer is in the project and is not asked
    for, was unticked or is none the form offers: it goes. Review of 20/12/2026: saved from the form, the targets
    away were dropped, and the others were put in the order of the names.

    Args:
        stored: The targets the row had.
        asked: The targets the form gives, each a layer of the project.
        stands_for: ``target -> the id of the layer of the project it stands for now`` (by its id, else by its
            name), None when its layer is away.
        source: The id of the source of the row: never a target of itself.

    Returns:
        ``MAX_TARGETS`` targets at most: beyond, the last ones away go first.
    """
    asked = [target for target in asked or () if target.get("layer_id") != source]
    by_id = {target["layer_id"]: target for target in asked}
    merged, taken, away = [], set(), set()
    for target in stored or ():
        layer_id = stands_for(target)
        if layer_id is None and target.get("layer_id") not in by_id:
            if target.get("layer_id") != source and target.get("layer_id") not in away:
                merged.append((dict(target), True))
                away.add(target.get("layer_id"))
            continue
        layer_id = target.get("layer_id") if layer_id is None else layer_id
        if layer_id in by_id and layer_id not in taken:
            merged.append((by_id[layer_id], False))
            taken.add(layer_id)
    merged.extend((target, False) for target in asked if target["layer_id"] not in taken)
    spare = len(merged) - MAX_TARGETS
    for index in range(len(merged) - 1, -1, -1):
        if spare <= 0:
            break
        if merged[index][1]:
            del merged[index]
            spare -= 1
    return [target for target, _ in merged][:MAX_TARGETS]


def ticks_only(old, new):
    """Whether ``new`` is ``old`` with other layers to filter, ticked in its row, and nothing chosen: what its filter
    will reach is prepared, no choice is made in its panel."""
    def rest(row):
        return {key: value for key, value in row.items() if key != "targets"}
    return (new.get("kind") == SPATIAL and old.get("targets") != new.get("targets") and rest(old) == rest(new)
            and not chooses(new))


def takes_over(rows):
    """Whether the panel of ``rows`` has a spatial filter that is on and acts: its pass takes its targets over, so
    it goes before the pass of the panel it works with, whose conditions are then added to it. A filter that reads
    the list of its layer acts by what the list chooses (``shared_choice.read``)."""
    from .shared_choice import as_read  # it reads the kinds, which read this module
    return any(row.get("kind") == "spatial" and row.get("on", True) and acts(row) for row in as_read(rows))


def make_spatial(entry, *, mode=MULTIPLE, expression="", key="", key_numeric=True, targets=(), settings=None,
                 filter_source=True, **_args):
    row = dict(entry, mode=mode, expression=expression, key=key, key_numeric=key_numeric, chosen=[],
               targets=list(targets), settings=dict(settings or {}), filter_source=filter_source, by_layer={})
    result = clean_spatial(row, entry)
    if result is None:
        raise WidgetError("A spatial filter needs a known mode, 50 other vector targets at most, valid predicates, "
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
    if not isinstance(predicates, (list, tuple)) or any(
            not isinstance(p, str) or p not in PREDICATE_LABELS for p in predicates):
        return None
    predicates = predicates or ["Intersect"]  # none checked is Intersect (spec §2), as FILTERING reads it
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


def fits(name, value):
    """Whether ``value`` is one the setting ``name`` of a spatial filter takes, judged alone (``_clean_settings``)."""
    return name in SETTING_KEYS and _clean_settings({name: value}) is not None


def _clean_targets(targets, source):
    """The targets of a spatial filter, each once: ``MAX_TARGETS`` at most, and none while the user has ticked no
    layer to filter in its row (a duo of « + » starts so, as FILTERING does: decided on 20/12/2026). The row then
    says to tick them, and is no step of the pass (``acts``)."""
    if not isinstance(targets, (list, tuple)) or len(targets) > MAX_TARGETS:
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


def _clean_by_layer(stored):
    """What the layer selector will keep per layer, bounded: its contents are not read here."""
    if not isinstance(stored, dict):
        return {}
    kept = {}
    for key, value in stored.items():
        if isinstance(key, str) and len(key) <= MAX_BY_LAYER_KEY and isinstance(value, dict):
            kept[key] = value
            if len(kept) == MAX_BY_LAYER:
                break
    return kept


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
    return dict(base, mode=mode, expression=expression, key=key, key_numeric=key_numeric,
                chosen=_clean_chosen(chosen), targets=targets, settings=settings, filter_source=filter_source,
                by_layer=_clean_by_layer(stored.get("by_layer")))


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
    numeric = all(isinstance(key, (int, float)) and not isinstance(key, bool) for key in cross["chosen"])
    row = dict(base, kind=SPATIAL, mode=MULTIPLE, expression=cross["display"], key=cross["key"],
               key_numeric=numeric, chosen=cross["chosen"], targets=cross["targets"], settings=settings,
               filter_source=cross["filter_source"])
    return clean_spatial(row, dict(base, kind=SPATIAL))


def make_converted_cross(entry, **args):
    """What the agent's ``cross`` rows come out as: a spatial filter choosing several features."""
    return convert_cross(make_cross(entry, **args), entry)  # make_cross refuses what convert_cross would drop


def replacing(row):
    """Which filters a spatial row replaces at its step: ``(the source's, the targets')``.

    The combination « — » (no operator) replaces the filter a layer had before the step; an operator combines the
    new filter with it.
    """
    own = row.get("settings") or {}
    return not own.get("source_layer_combine_operator"), not own.get("other_layers_combine_operator")


def filtering_settings(row, target_ids):
    """The settings of a spatial row in the form FILTERING keeps them, which native_filter_parameters reads.

    Args:
        row: A row of kind ``spatial``.
        target_ids: The ids of the layers to filter, those of its targets that are still in the project.

    Returns:
        The stored settings, ``layers_to_filter``, ``centroid_layers`` and the ``has_*`` flags FILTERING deduces
        from the widgets: a buffer is on when its value is not 0 or it is an expression; no predicate checked
        is Intersect. With « — » on one side and an operator on the other, the « — » side is AND: FILTERING's
        engine reads it so once the other side has an operator, and the pass clears the layers of that side
        before the step (``replacing``, panel_pass.PanelPass._filter), so that AND keeps the new filter alone.
    """
    own = dict(DEFAULT_SETTINGS, **{key: value for key, value in (row.get("settings") or {}).items()
                                    if key in SETTING_KEYS})
    if len(set(replacing(row))) == 2:
        for key in ("source_layer_combine_operator", "other_layers_combine_operator"):
            own[key] = own[key] or "AND"
    ids = list(target_ids)
    centroids = [target["layer_id"] for target in row.get("targets", ()) if target.get("centroid")]
    centroid_layers = [layer_id for layer_id in ids if layer_id in centroids]
    own["geometric_predicates"] = list(own["geometric_predicates"] or ["Intersect"])
    buffered = own["buffer_value"] != 0 or bool(own["buffer_value_expression"])
    return dict(own, layers_to_filter=ids, centroid_layers=centroid_layers,
                use_centroids_distant_layers=bool(centroid_layers), has_layers_to_filter=bool(ids),
                has_geometric_predicates=True,
                has_combine_operator=bool(own["source_layer_combine_operator"] or own["other_layers_combine_operator"]),
                has_buffer_value=buffered, buffer_value_property=bool(own["buffer_value_expression"]),
                has_buffer_type=buffered, has_simplify_tolerance=own["simplify_tolerance"] > 0)


def neighbour(shown, current, step):
    """The feature before (``step`` -1) or after (+1) ``current`` in a list as it is shown: the gesture of one who
    goes through the zones one by one.

    Args:
        shown: The ids of the features the list shows, in its order (its empty entry left out).
        current: The id shown as chosen; None, or an id the list does not show, when nothing of it is chosen.
        step: -1 for the one before, 1 for the one after.

    Returns:
        The id next to ``current``; with nothing chosen, the first of the list going forward and the last going
        back. None at either end: the list is not walked round, the button that would do it is off.
    """
    shown = list(shown)
    if not shown:
        return None
    if current not in shown:
        return shown[0] if step > 0 else shown[-1]
    index = shown.index(current) + step
    return shown[index] if 0 <= index < len(shown) else None


def typed_match(labels, typed):
    """Which of the ``labels`` a typed name chooses (Enter in the list of a spatial filter): the first one equal to
    it, else the first that starts with it, else the first that contains it, without regard to case or to the
    spaces around it.

    Args:
        labels: The names the list shows, in its order.
        typed: What was typed.

    Returns:
        The index of the label chosen; None when nothing was typed or no label contains it.
    """
    needle = (typed or "").strip().casefold()
    if not needle:
        return None
    names = [str(label).strip().casefold() for label in labels]
    for found in (lambda name: name == needle, lambda name: name.startswith(needle), lambda name: needle in name):
        index = next((index for index, name in enumerate(names) if found(name)), None)
        if index is not None:
            return index
    return None
