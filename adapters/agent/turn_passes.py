# -*- coding: utf-8 -*-
"""The passes of the panels in the steps of a turn of the agent, for « back to before this step ».

With « Filter directly », the passes the calls of a turn ask run once, at its end (``TurnCheckpoint.settle``): their
filters, and what the panels then hold as applied, were those of its last step. Going back to before that one gave a
layer the filter of a widget that an earlier step had removed, and that no panel showed any more (review of #188). They
are recorded here as if each had run at the end of the last step that changed what its panel asks: the steps after it
find the layers and the panels as the pass left them.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...core.modules import model, turn_panels
from ...core.modules.apply_plan import follows, settings

_APPLIED = ("applied", "applied_settings")  # what a pass writes in its panel (``adapters/modules/runner.py``)

Panel = Dict[str, Any]  # as ``model.dumps`` writes it
Effect = Tuple[Any, ...]
Effects = Tuple[Effect, ...]
Steps = List[Tuple[str, Dict[str, Any]]]


class _Texts:
    """The panels of the project as the effects of a turn hold them, each text read once: on the main thread, a project
    of many panels would wait for them otherwise."""

    def __init__(self) -> None:
        self._read: Dict[str, Dict[str, Any]] = {}

    def value(self, text: str) -> Dict[str, Any]:
        if text not in self._read:
            self._read[text] = json.loads(text)
        return self._read[text]

    def panels(self, text: str) -> Dict[str, Panel]:
        return {panel["id"]: panel for panel in self.value(text)["modules"]}

    def asks(self, text: str, name: str) -> str:
        """What the panel ``name`` of ``text`` asks, "" without one."""
        value, panel = self.value(text), self.panels(text).get(name)
        read = [] if panel is None else model.parse(json.dumps(dict(value, modules=[panel])))[0]
        return settings(read[0]) if read else ""

    def without(self, text: str, was: Dict[str, Panel], now: Dict[str, Panel], names: Sequence[str]) -> str:
        """``text``, that saw the passes run, with the panels ``names`` as they were before them."""
        value = self.value(text)
        return json.dumps(dict(value, modules=[
            was[panel["id"]] if panel["id"] in names and panel == now[panel["id"]] else panel
            for panel in value["modules"]]), ensure_ascii=False, sort_keys=True, allow_nan=False)

    def passed(self, text: str, was: Dict[str, Panel], now: Dict[str, Panel], names: Sequence[str]) -> str:
        """``text`` with the panels ``names`` as their passes left them: what they applied, and the rows they wrote (a
        key no longer proposed, a choice of a chart that waited), but for those the step holds otherwise."""
        value = self.value(text)
        if not any(panel["id"] in names for panel in value["modules"]):
            return text
        kept = []
        for panel in value["modules"]:
            name = panel["id"]
            if name in names:
                before = {row["id"]: row for row in was[name]["rows"]}
                after = {row["id"]: row for row in now[name]["rows"]}
                panel = {**{key: held for key, held in panel.items() if key not in _APPLIED},
                         **{key: now[name][key] for key in _APPLIED if key in now[name]},
                         "rows": [after.get(row["id"], row) if row == before.get(row["id"]) else row
                                  for row in panel["rows"]]}
            kept.append(panel)
        return json.dumps(dict(value, modules=kept), ensure_ascii=False, sort_keys=True, allow_nan=False)


def _asked_by(texts: _Texts, name: str, effects: Sequence[Effects]) -> Optional[int]:
    """The last step that changed what the panel ``name`` asks, or turned « Filter directly » on; None when none did."""
    found = None
    for index, done in enumerate(effects):
        for effect in done:
            if effect[0] == "direct" and effect[3] is True or effect[0] == "modules" \
                    and texts.panels(effect[2]).get(name) != texts.panels(effect[3]).get(name) \
                    and texts.asks(effect[2], name) != texts.asks(effect[3], name):
                found = index
    return found


def _written(was: Dict[str, Panel], now: Dict[str, Panel], names: Sequence[str], steps: Steps, held: Dict[str, Any],
             final: Dict[str, Any]) -> Dict[str, List[str]]:
    """{layer id: the panels whose passes wrote it}, one back as it was too: a condition can go from a panel to another.
    One written back as its panel already said it was (a step had cleared it) counts for the panels that say so. One
    the turn removed or added counts as well: going back gives it with the filter of then."""
    found = {}
    known = {*held, *(layer_id for _label, states in steps for layer_id in states)}
    for name in names:
        first, then = was[name]["applied"], now[name]["applied"]
        for layer_id in {*first, *then}:
            if first.get(layer_id) != then.get(layer_id) and (layer_id in known or layer_id in then):
                found.setdefault(layer_id, []).append(name)
    for layer_id, state in final.items():
        if layer_id not in found and layer_id in held and not state.same_state(held[layer_id]):
            holding = [name for name in names if layer_id in now[name]["applied"]]
            if holding:
                found[layer_id] = holding
    return found


def _together(ran: Dict[str, int], on: Dict[str, List[str]], steps: Steps, held: Dict[str, Any], final: Dict[str, Any],
              last: int) -> None:
    """The panels whose passes wrote one layer go at one step, the last of theirs: a layer has one state at each step.
    At the last one of the turn when a step after theirs changed that layer too, or removed or added it: its state then
    is not the one the passes left."""
    moved = True
    while moved:
        moved = False
        for layer_id, names in on.items():
            at = max(ran[name] for name in names)
            if layer_id not in held or layer_id not in final or not all(
                    layer_id in states and states[layer_id].same_state(held[layer_id])
                    for _label, states in steps[at + 1:]):
                at = last
            for name in names:
                if ran[name] != at:
                    ran[name], moved = at, True


def in_their_steps(steps: Sequence[Tuple[str, Dict[str, Any]]], effects: Sequence[Effects], before: str, after: str,
                   held: Dict[str, Any], final: Dict[str, Any]) -> Tuple[Steps, List[Effects]]:
    """``(steps, effects)`` with each pass at the end of the step that asked it last.

    Args:
        steps: ``(label, {layer id: its state before the step})``.
        effects: What each step did beside the filters; the last one holds the passes too when it changed the panels.
        before: The panels when the passes started, as ``model.dumps`` writes them.
        after: The panels once they were over.
        held: {layer id: its state when the passes started}.
        final: {layer id: its state once they were over}.

    A pass no step asked ran after the one of a panel it follows, and goes with it; or was asked by the user meanwhile:
    it goes with the last of those the steps asked. Of a panel the user made otherwise while they ran, only what its
    pass applied goes with a step.
    """
    placed, told, last = [(label, dict(states)) for label, states in steps], list(effects), len(effects) - 1
    texts = _Texts()
    was, now = texts.panels(before), texts.panels(after)
    for name in turn_panels.of_the_turn(*(model.parse(text)[0] for text in (before, after)))[1]:
        if name in was and name in now:
            now[name] = {**was[name], **{key: now[name][key] for key in _APPLIED if key in now[name]}}
    names = [name for name, panel in now.items() if name in was
             and any(was[name].get(key) != panel.get(key) for key in (*_APPLIED, "rows"))]
    if not names:
        return placed, told
    # The last step without the passes, which it saw run
    told[last] = tuple(effect[:3] + (texts.without(effect[3], was, now, names),) + effect[4:]
                       if effect[0] == "modules" else effect for effect in told[last])
    asked = {name: _asked_by(texts, name, told) for name in names}
    other = max((index for index in asked.values() if index is not None), default=last)
    ran = {name: index if index is not None else max(
        (at for one, at in asked.items() if at is not None and follows(was[name]["rows"], was[one]["rows"])),
        default=other) for name, index in asked.items()}
    on = _written(was, now, names, placed, held, final)
    _together(ran, on, placed, held, final, last)
    for layer_id, found in on.items():
        for _label, states in placed[ran[found[0]] + 1:]:  # none for a layer not in ``final``
            states[layer_id] = final[layer_id]
    following = before  # the panels as the step after found them
    for index in range(last, -1, -1):
        opening = [name for name, step in ran.items() if step < index]
        closing = [name for name, step in ran.items() if step <= index]
        found = next((effect[2] for effect in told[index] if effect[0] == "modules"), None)
        if found is None and len(closing) > len(opening):  # this step wrote no panel: the passes it asked did
            told[index] += (("modules", "", following, following),)
            found = following
        told[index] = tuple(
            effect[:2] + (texts.passed(effect[2], was, now, opening), texts.passed(effect[3], was, now, closing))
            + effect[4:] if effect[0] == "modules" else effect for effect in told[index])
        told[index] = tuple(effect for effect in told[index] if effect[0] != "modules" or effect[2] != effect[3])
        following = following if found is None else found
    return placed, told
