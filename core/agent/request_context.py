# -*- coding: utf-8 -*-
"""The context sent with each request of the user: the state of the project, the notes, the memory kept from one
project to the next, the custom panels, the recipes, the layers protected, the settings decided, the mode of the chat.

Plain Python, out of ui/controllers/agent_chat_controller.py (token diet, lot 3, 2026-11-16) so that the measuring
scripts compose it as the chat does.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, fields, replace
from typing import Optional, Sequence


@dataclass
class ContextParts:
    """The parts of the context, in the order they are sent."""

    summary: str = ""
    notes: str = ""
    memory: str = ""  # core/agent/memory.py: the notes kept from one project to the next, for this project
    modules: str = ""
    recipes: str = ""
    protected: str = ""
    decided: str = ""
    level: str = ""


def compose(parts: ContextParts) -> str:
    """The parts that say something, one paragraph each, in their order."""
    return "\n\n".join(getattr(parts, item.name) for item in fields(parts) if getattr(parts, item.name))


# core/modules/map_choice.py, map_zone.py: choices no widget shows, told by the selection and the filter of the layer
ON_THE_MAP = ("map_choice", "map_zone")


def modules_part(modules, pages=()):
    """The custom panels as the request says them; ``pages``: the names of the dashboard pages the project keeps."""
    tabs = [{"id": tab["id"], "title": tab["title"], "place": tab["place"], "rows": [
        {key: row.get(key, True if key == "on" else "") for key in
         ("id", "kind", "title", "layer_name", "on")} for row in tab["rows"]
        if row.get("kind") not in ON_THE_MAP]} for tab in modules]
    return ("Custom tabs of the project (data, made with create_module and create_widget): "
            + json.dumps(tabs, ensure_ascii=False)
            + (". Dashboard pages kept: " + json.dumps(list(pages), ensure_ascii=False) if pages else "")) if tabs else ""


def protected_part(names: Sequence[str]) -> str:
    return ("Layers the user protected from the agent (read them, use them as a source, never change them): "
            + json.dumps(list(names), ensure_ascii=False) if names else "")


class PassStopped(str):
    """What became of a pass of a panel, among what goes with the next request: a fact, no decision of the user."""


def pass_stopped(title: str, layers: Sequence[str], whole: bool = True) -> PassStopped:
    """A pass one of the calls of the agent asked, that a layer protected from it stopped once its turn was over: it told
    the user that the panel filters (review of 28/12/2026).

    Args:
        layers: The names of the protected layers; none when they could not be read.
        whole: False when the panel filtered its other layers, without these, linked to one of its choices.
    """
    names = json.dumps(list(layers), ensure_ascii=False)
    if not whole:
        return PassStopped(f"The panel {title!r} filtered at the end of your turn, but not {names}, linked to its "
                           "layers and protected from you: they are left as they are.")
    why = f"it would change the filter of {names}, protected from you" if layers \
        else "the layers protected from you could not be read"
    return PassStopped(f"The panel {title!r} did not filter at the end of your turn: {why}. Its layers keep the filter "
                       "they had: say so if you said otherwise. The user can click Filter in it.")


def decided_part(outcomes: Sequence[str]) -> str:
    stopped = [said for said in outcomes if isinstance(said, PassStopped)]
    decided = [said for said in outcomes if not isinstance(said, PassStopped)]
    return "\n".join(("What you proposed on a card, as the user decided it in the thread: " + "; ".join(decided),)
                     * bool(decided) + tuple(stopped))


# Said once when a part that was sent is gone, instead of nothing (the model would keep the last one it read).
REMOVED = {"notes": "The notes of this project were all removed.",
           "memory": "The notes kept from one project to the next are no longer sent: do not rely on them.",
           "modules": "The custom tabs of this project were all removed.",
           "recipes": "No recipe is kept in this project any more.",
           "protected": "No layer is protected from the agent any more."}
# The mode accompanies every request, including after a change within the previous request or a history rewrite.
_REPEATED = ("notes", "memory", "modules", "recipes", "protected")


class ContextMemory:
    """What the requests of a conversation sent already, so that the next one sends only what changed (lot 3)."""

    def __init__(self) -> None:
        self._sent: Optional[ContextParts] = None
        self._pending: Optional[ContextParts] = None

    @property
    def empty(self) -> bool:
        """Nothing sent yet in this conversation: the next request carries everything."""
        return self._sent is None

    def delta(self, parts: ContextParts, full: bool) -> ContextParts:
        """``parts`` without what the conversation was sent already and did not change; everything when ``full`` or
        nothing was sent yet. Held until ``sent()``: a request that fails sends it again."""
        self._pending = parts
        sent = self._sent
        if full or sent is None:
            return parts
        changes = {}
        for name in _REPEATED:
            now, before = getattr(parts, name), getattr(sent, name)
            changes[name] = "" if now == before else (now or REMOVED.get(name, ""))
        return replace(parts, **changes)

    def sent(self) -> None:
        """The request went to the model: what it carried is known from now on."""
        if self._pending is not None:
            self._sent, self._pending = self._pending, None

    def drop(self) -> None:
        """The request was taken out of the conversation with its context: what it was to send was never said. What
        the earlier requests sent stays known, and the next one tells what changed since (the removals too)."""
        self._pending = None

    def forget(self) -> None:
        """Another conversation with the model: it knows nothing yet."""
        self._sent = self._pending = None
