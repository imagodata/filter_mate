"""The state of a layer before a panel filtered it, and what a pass or Unfilter starts from. Pure: no Qt, no QGIS."""
from collections import Counter
from typing import List, Mapping, Optional, Sequence, Tuple

from ..agent.widgets import conjuncts, recomposed
from . import kinds
from .apply_plan import _ordered
from .cross import fingerprint
from .model import left_prints
from .shared_choice import read
from .spatial import acts


def _before_it(current: str, entry: Mapping, words: Optional[str]) -> str:
    """The subset the layer had before the panel wrote ``entry``: the ``base`` it kept, or for an entry of 5.1.5 that
    has none, nothing (a spatial pass replaced the filter) or the filter without the conditions of the panel.

    ``words`` is the filter in the words the widgets wrote it with, when the provider rewrote it (else ``current``).
    """
    if isinstance(entry.get("base"), str):
        return entry["base"]
    if entry.get("spatial") or not entry.get("conditions"):
        return ""
    # An older panel stored whole conditions ("a" >= 1 AND "a" <= 2), the filter holds them one by one.
    parts = [part for condition in entry.get("conditions", ()) for part in conjuncts(condition)]
    return recomposed(current if words is None else words, parts, ())


def starting_subset(current: str, entry: Optional[Mapping], words: Optional[str] = None) -> Tuple[str, bool]:
    """``(subset a pass starts from, changed since)`` for a layer whose subset is ``current`` and that the panel
    filtered before (``entry`` of ``applied``): the state before the panel while the layer still carries what the panel
    wrote, ``current`` (and True) once something else changed it."""
    if not entry:
        return current, False
    if fingerprint(current) != entry["print"]:
        return current, True
    return _before_it(current, entry, words), False


def unfilter_subset(current: str, entry: Mapping, words: Optional[str] = None,
                    claimed: Optional[Counter] = None, released: Optional[Counter] = None) -> Optional[str]:
    """The subset Unfilter writes into a layer filtered by the panel; None when it changed since (left as is).

    ``claimed`` and ``released``: what the other panels hold as their own on the layer (``own_prints``), those that
    stay and those unfiltered in the same click; of the base a spatial « — » replaced, what the panels of the click
    hold goes with them (``without_released``)."""
    subset, changed = starting_subset(current, entry, words)
    if changed:
        return None
    return without_released(subset, entry, claimed, released) if released else subset


def _own(entry: Mapping) -> Tuple[str, ...]:
    """The conditions the panel wrote, cut at their ANDs as the filter holds them (an older panel kept them whole)."""
    return tuple(part for condition in entry.get("conditions", ()) for part in conjuncts(condition))


def own_conditions(entry: Mapping) -> Tuple[str, ...]:
    """The conditions a panel wrote on a layer (``entry``, of its ``applied``), as the filter of the layer holds them."""
    return _own(entry)


def _holds(text: str, parts: Sequence[str]) -> bool:
    held = conjuncts(text)
    return all(held.count(part) >= parts.count(part) for part in parts)


def _found(text: str, prints: Sequence[str]) -> Optional[Tuple[str, ...]]:
    """The conditions of ``text`` whose fingerprints are ``prints``, each as many times; None when one is missing."""
    held, found = conjuncts(text), []
    for printed in prints:
        part = next((item for item in held if fingerprint(item) == printed), None)
        if part is None:
            return None
        held.remove(part)
        found.append(part)
    return tuple(found)


def starting_point(current: str, entry: Optional[Mapping], words: Optional[str] = None,
                   claimed: Optional[Counter] = None) -> Tuple[str, Tuple[str, ...], bool]:
    """Where a pass of the panel starts on a layer whose subset is ``current``: ``(text, own, left)``.

    The pass starts from ``text`` without the conditions ``own`` (``recomposed(text, own, ())``) and writes the
    conditions of its field widgets in their place. ``own`` is empty but on a layer changed since, whose filter keeps
    the panel's conditions where they stood among what others added. ``left`` is True when the layer changed since
    and the panel cannot take out all it wrote there: the pass builds on it.

    The filter a spatial pass left is taken out of a layer that still holds it, condition by condition, what others
    added since staying (``without_spatial``); a base it replaced that is no one's any more leaves the layer as it is.

    Args:
        current: The subset of the layer.
        entry: What the panel recorded on the layer (``applied``), None when it holds nothing there.
        words: The filter in the words the widgets wrote it with, when the provider rewrote it (else ``current``).
        claimed: What the other panels hold as their own on the layer (``own_prints``).
    """
    words = current if words is None else words
    if not entry:
        return words, (), False
    subset, changed = starting_subset(current, entry, words)
    if not changed:
        return subset, (), False
    own = _own(entry)
    if entry.get("spatial"):
        subset = without_spatial(current, entry, claimed)
        if subset is not None:
            return subset, (), False
        return words, own, True
    return words, own, not _holds(words, own)


def pass_base(text: str, own: Sequence[str], entry: Optional[Mapping], left: bool) -> str:
    """The base a pass records on a layer it starts from ``(text, own, left)`` (``starting_point``): where it starts,
    ``recomposed(text, own, ())``. On a layer a spatial pass of the panel (``entry``) filtered that it left as it is
    (``left``: a base it replaced is no one's any more), what that pass holds there as its own (``own_prints``, all of
    it found in ``text`` or none) stays on the layer, the base without it: else Unfilter would put it back, no one's
    (review of 21/12/2026). The base it replaced is still not guessed."""
    start = recomposed(text, own, ())
    if not (left and entry and entry.get("spatial")):
        return start
    found = _found(text, own_prints(entry))
    if not found:
        return start
    rest = list(found)  # its field conditions are among them, taken out once
    for part in own:
        if part in rest:
            rest.remove(part)
    return recomposed(text, list(own) + rest, ())


def _base(entry: Mapping) -> str:
    return entry["base"] if isinstance(entry.get("base"), str) else ""


def _under(entry: Mapping, left: Sequence[str]) -> Optional[List[str]]:
    """The fingerprints of the conditions of the base of a spatial pass (``entry``) that it kept under what it wrote, an
    operator adding to them: each found among what it left (``left``). None when it replaced them (« — »)."""
    prints = [fingerprint(part) for part in conjuncts(_base(entry))]
    return prints if not Counter(prints) - Counter(left) else None


def own_prints(entry: Mapping) -> List[str]:
    """What a panel holds as its own on a layer (``entry``, of its ``applied``), by the fingerprints of its conditions,
    each as many times as it wrote it: the conditions of its field widgets; of a spatial pass, what it left there
    (``left``) but the base it kept under it, an operator adding to it: that is the others'."""
    if not entry.get("spatial"):
        return [fingerprint(part) for part in _own(entry)]
    own = list(left_prints(entry.get("left")) or ())
    for printed in _under(entry, own) or ():
        own.remove(printed)
    return own


def holds_own(current: str, entry: Mapping) -> bool:
    """``current``, the subset of a layer a spatial pass of the panel filtered (``entry``, of its ``applied``), still
    holds each condition the pass holds there as its own (``own_prints``), whatever was added on it since."""
    own = own_prints(entry) if entry.get("spatial") else []
    return bool(own) and _found(current, own) is not None


def without_spatial(current: str, entry: Mapping, claimed: Optional[Counter] = None,
                    released: Optional[Counter] = None) -> Optional[str]:
    """``current``, the subset of a layer a spatial pass of the panel filtered (``entry``, of its ``applied``) and that
    changed since, without what the pass holds there as its own (``own_prints``), what others added since kept. None
    when the layer no longer holds all of it, or the entry is not one of a spatial pass: left as it is.

    A base the pass kept under what it wrote (an operator) stays as it is now. One it replaced (« — ») goes back where
    it is still someone's, never guessed: each of its conditions as many times as the other panels hold it as their own
    (``claimed``) beyond those the layer holds now; one the layer no longer holds that no panel holds, of those that
    stay or of those unfiltered in the same click (``released``: theirs goes with them), leaves the layer as it is."""
    if not entry.get("spatial"):
        return None
    left = left_prints(entry.get("left"))
    if not left:
        return None
    under = _under(entry, left)
    own = own_prints(entry)
    found = _found(current, own) if own else None
    if found is None:
        return None
    if under is not None:
        return recomposed(current, found, ())
    rest = conjuncts(current)
    for part in found:
        rest.remove(part)
    back = _put_back(rest, conjuncts(_base(entry)), claimed or Counter(), released or Counter())
    return None if back is None else recomposed(current, found, back)


def _put_back(rest: Sequence[str], base: Sequence[str], claimed: Counter, released: Counter) -> Optional[List[str]]:
    """The conditions of ``base`` a spatial « — » replaced that go back on a layer holding ``rest`` now: as many of each
    as the panels that stay hold beyond those of ``rest``. None when one of them is in neither ``rest`` nor what a
    panel holds (``claimed``, ``released``): no one's any more, it is not guessed."""
    here, back, seen = Counter(fingerprint(part) for part in rest), [], Counter()
    for part in base:
        printed = fingerprint(part)
        if not (here[printed] or claimed[printed] or released[printed]):
            return None
        if seen[printed] < claimed[printed] - here[printed]:
            back.append(part)
        seen[printed] += 1
    return back


def without_released(subset: str, entry: Mapping, claimed: Optional[Counter], released: Optional[Counter]) -> str:
    """``subset``, the base a spatial « — » of the panel (``entry``) replaced and Unfilter puts back on a layer that
    still holds what it wrote, without what the panels unfiltered in the same click hold as their own there
    (``released``): they take it back too. Each condition as many times as the panels that stay hold it (``claimed``)
    first; one no panel holds stays, as Unfilter puts the base back."""
    if not released or not entry.get("spatial") or _under(entry, left_prints(entry.get("left")) or ()) is not None:
        return subset
    claimed, kept, dropped, going = claimed or Counter(), Counter(), Counter(), []
    for part in conjuncts(subset):
        printed = fingerprint(part)
        if kept[printed] >= claimed[printed] and dropped[printed] < released[printed]:
            going.append(part)
            dropped[printed] += 1
        else:
            kept[printed] += 1
    return recomposed(subset, going, ()) if going else subset


def taken_in_click(text: str, entry: Mapping, claimed: Optional[Counter], released: Sequence[Optional[Mapping]]
                   ) -> bool:
    """Whether what a panel holds as its own on a layer (``entry``, ``own_prints``) went off it with the panels
    unfiltered in the same click (``released``: their entries on that layer, as they were before it): a spatial « — »
    of one of them replaced each of its conditions (its base holds them), and none of them stands on the layer
    (``text``) beyond what the panels that stay hold there (``claimed``). That one, first, did not put them back
    (``without_released``); last, takes its own off the layer: nothing of the panel is left there to take back, nor
    to say (« Changed since »). Its condition the layer holds once more, or one taken off before that « — », is not."""
    own = Counter(own_prints(entry))
    if not own:
        return False
    here, claimed = Counter(fingerprint(part) for part in conjuncts(text)), claimed or Counter()
    if any(here[printed] > claimed[printed] for printed in own):
        return False
    replaced = Counter()
    for other in released:
        if other and other.get("spatial") and _under(other, left_prints(other.get("left")) or ()) is None:
            replaced.update(fingerprint(part) for part in conjuncts(_base(other)))
    return not own - replaced


def derived_stages(module: Mapping, quote_field, quote_value, carried, order: Optional[Sequence[str]] = None,
                   *, quote_value_for_layer=None
                   ) -> dict:
    """What the source of each spatial filter held just before its step, worked out from what the panel recorded:
    for a panel no pass of this session explains (a project opened again, an Undo or a Redo whose pass is gone).

    The state before the panel (``base``) of a source that still holds what the panel left there, with the
    conditions the field widgets placed before the filter wrote on that layer: what the pass wrote before the
    first spatial step on a layer. Exact only there: a source an earlier spatial filter of the panel filtered (as
    a target, or as its source) held that filter at its step, or held none of the conditions before it when its
    « — » replaced them. Such a source gets no stage: its list reads the layer as it is, and keeps the choice
    (a stage would uncheck what it does not propose, spec §3).

    Args:
        module: The panel, with its ``applied``.
        quote_field: Quotes a field name, as for ``apply_plan.steps``.
        quote_value: Quotes a value, as for ``apply_plan.steps``.
        carried: The ids of the layers that still hold what the panel left there.
        order: The ids of the rows in the order the panel shows them (None: the order of the panel).
        quote_value_for_layer: Optional resolver of a value-quoting function by layer id, as in the pass.

    Returns:
        ``{row id: subset}`` for the active spatial filters whose source the panel holds and no spatial filter
        before them filtered; the others read the layer as it is.
    """
    applied, placed, found, filtered = module.get("applied") or {}, {}, {}, set()
    for row in _ordered(module.get("rows", ()), order):
        kind = kinds.get(row.get("kind"))
        if kind is None or not row.get("on", True):
            continue
        layer_id = row.get("layer_id")
        if kind.role in kinds.FILTERS and kind.condition is not None:
            quote = quote_value_for_layer(layer_id) if quote_value_for_layer is not None else quote_value
            placed.setdefault(layer_id, []).extend(conjuncts(kind.condition(row, quote_field, quote)))
        elif kind.role == kinds.SPATIAL:
            base = (applied.get(layer_id) or {}).get("base")
            if layer_id in carried and layer_id not in filtered and isinstance(base, str):
                found[row["id"]] = recomposed(base, (), placed.get(layer_id, ()))
            row = read(row, module.get("rows", ()))  # by the list of its layer, it leaves its source to the list
            if acts(row):
                filtered.update(target.get("layer_id") for target in row.get("targets", ()))
                if row.get("filter_source", True):
                    filtered.add(layer_id)
    return found


def without_unapplied_picks(module: Mapping, quote_field, quote_value_for_layer, layer_id_of=None) -> dict:
    """The panel without the chart choices that its applied conditions do not hold (spec § 3 bis), for a project read:
    such a choice would come back without the selection that showed it, and without the filter that made it a
    criterion (the pass that took it failed, or an Undo or an Unfilter took it back before the project was saved).

    Args:
        module: The panel, with its ``applied``.
        quote_field: Quotes a field name, as for ``apply_plan.steps``.
        quote_value_for_layer: The value-quoting function of a layer id, as in the pass.
        layer_id_of: The id of the layer of a row in the project, None when it is gone (its choice is kept: nothing
            says it is not applied); ``row["layer_id"]`` when not given.
    """
    applied, rows = module.get("applied") or {}, []
    for row in module.get("rows", ()):
        kind = kinds.get(row.get("kind"))
        if row.get("applied_pick") and kind is not None and kind.condition is not None:
            layer_id = layer_id_of(row) if layer_id_of is not None else row.get("layer_id")
            if layer_id is not None:
                own = conjuncts(kind.condition(row, quote_field, quote_value_for_layer(layer_id)))
                held = _own(applied.get(layer_id) or {})
                if not own or any(part not in held for part in own):
                    row = {key: value for key, value in row.items() if key != "applied_pick"}
        rows.append(row)
    return dict(module, rows=rows)
