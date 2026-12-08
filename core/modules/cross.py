"""A bounded list of source keys and its spatial targets, stored as plain data."""
import hashlib
import math

if __package__ == "modules":  # standalone evaluation imports core/ as its root
    from domain.api_requests import PREDICATES
else:
    from ..domain.api_requests import PREDICATES
from .errors import WidgetError

CROSS = "cross"
MAX_CHOSEN, MAX_TARGETS = 200, 50


def make_cross(entry, display="", key="", targets=(), predicates=("Intersect",), buffer=0.0, filter_source=True,
               **_args):
    row = dict(entry, display=display, key=key, targets=list(targets), predicates=list(predicates), buffer=buffer,
               filter_source=filter_source, chosen=[])
    result = clean_cross(row, entry)
    if result is None:
        raise WidgetError("A cross list needs a unique key, 1–50 other vector targets, valid predicates and buffer.")
    return result


def clean_cross(stored, base):
    key, display = stored.get("key"), stored.get("display", "")
    targets, predicates = stored.get("targets"), stored.get("predicates", ["Intersect"])
    buffer = stored.get("buffer", 0.0)
    # The source is filtered on the chosen features too, unless the widget says not to (a row stored before
    # 08/12/2026 has no word for it, and filters its source as the new ones).
    filter_source = stored.get("filter_source", True)
    if not isinstance(filter_source, bool):
        return None
    if not isinstance(key, str) or not key or not isinstance(display, str) or len(display) > 1000:
        return None
    if not isinstance(targets, (list, tuple)) or not 1 <= len(targets) <= MAX_TARGETS:
        return None
    if not isinstance(predicates, (list, tuple)) or not predicates or any(p not in PREDICATES for p in predicates):
        return None
    if isinstance(buffer, bool) or not isinstance(buffer, (float, int)):
        return None
    try:
        buffer = float(buffer)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(buffer) or not 0 <= buffer <= 1_000_000:
        return None
    clean_targets, seen = [], set()
    for target in targets:
        layer_id = target.get("layer_id") if isinstance(target, dict) else None
        if not isinstance(layer_id, str) or not layer_id or layer_id == base.get("layer_id"):
            return None
        if layer_id not in seen:
            clean_targets.append(dict(layer_id=layer_id, layer_name=str(target.get("layer_name") or ""),
                                      centroid=bool(target.get("centroid", False))))
            seen.add(layer_id)
    chosen = stored.get("chosen", [])
    if not isinstance(chosen, list):
        return None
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
    return dict(base, key=key, display=display, targets=clean_targets, predicates=list(dict.fromkeys(predicates)),
                buffer=float(buffer), filter_source=filter_source, chosen=keys)


def summary_cross(row, share_values):
    return dict(display=row["display"], targets=[t["layer_name"] for t in row["targets"]],
                chosen=list(row["chosen"]) if share_values else len(row["chosen"]))


def fingerprint(subset):
    return hashlib.sha256(subset.encode("utf-8")).hexdigest()[:16] if subset else ""
