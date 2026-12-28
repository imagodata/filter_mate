# -*- coding: utf-8 -*-
"""What an undo, a redo or a go-back of the agent leaves as it is, and why (2026-12-28).

« Changed since, left as is » was said of everything that stayed: a filter its source refused, a file that is gone, an
effect that failed. The user looked for a change nobody made, and the model was told no reason. Each name now carries
the id of its layer (two layers may bear one name) and the reason it stayed; the words are
``ui/controllers/agent_card_texts.left_as_is`` for the user, :func:`for_model` for the model.
"""
from __future__ import annotations

from typing import Dict, Iterable, List

CHANGED = 'changed'  # since, by the user or by another filter
SAVED = 'saved'  # edits were saved in it since: put back on its other source, it would no longer show them
EDITING = 'editing'  # QGIS changes neither the filter nor the source of a layer being edited: the turn waits
UNSAVED = 'unsaved'  # not removed: the edits the user did not save would be lost
PROTECTED = 'protected'  # from the agent, by the user
REFUSED = 'refused'  # its source did not take its filter
BARE = 'bare'  # the same, once its source had changed: it could not go back either
UNOPENED = 'unopened'  # its source did not open
GONE = 'gone'  # the file of its local copy is no longer there
REPLACED = 'replaced'  # nor is that one, for a newer copy
MEMORY = 'memory'  # a layer kept in memory was removed: its data went with it
UNEDITED = 'unedited'  # its edits, once undone, went with its editing mode
FAILED = 'failed'  # any other error

RETRIED = frozenset({REFUSED, UNOPENED, FAILED})  # what the other way then this one again may put back

_FOR_MODEL = {
    CHANGED: 'changed since, by the user or another filter: left as it is',
    SAVED: 'edits were saved in it since: it keeps the source that holds them',
    EDITING: 'is being edited: the user saves or drops the edits first, the request is undone after',
    UNSAVED: 'has unsaved edits: the user saves or drops them in QGIS first',
    PROTECTED: 'protected from the agent by the user',
    REFUSED: 'could not be put back: its source refused the filter',
    BARE: 'reads its other source now, which refused its filter: it is shown without it, filter it again',
    UNOPENED: 'could not be put back: its source did not open',
    GONE: 'could not be put back: the file of its local copy is gone',
    REPLACED: 'could not be put back: a newer local copy replaced the one it read',
    MEMORY: 'was in memory only: its data is lost',
    UNEDITED: 'its edits cannot be applied again',
    FAILED: 'could not be put back',
}


class Told(str):
    """A name the user reads, of the layer ``of`` ("" for anything else), with ``why`` it stayed when it did."""

    def __new__(cls, name: str, of: str = '', why: str = '') -> 'Told':
        told = super().__new__(cls, name)
        told.of, told.why = of, why
        return told


def why(name: str) -> str:
    return getattr(name, 'why', '')


def merged(*lists: Iterable[str]) -> List[str]:
    """The names of ``lists`` in their order, a layer once for each reason."""
    found: Dict[tuple, str] = {}
    for names in lists:
        for name in names:
            found.setdefault((getattr(name, 'of', '') or str(name), why(name)), name)
    return list(found.values())


def held(left: Iterable[str]) -> bool:
    """Whether a layer being edited kept the turn where it was: it can be tried again."""
    return any(why(name) == EDITING for name in left)


def for_model(left: Iterable[str]) -> List[Dict[str, str]]:
    """Each thing left as it is with its reason, as a tool answers it."""
    return [{'name': str(name), **({'layer_id': name.of} if getattr(name, 'of', '') else {}),
             'reason': _FOR_MODEL[why(name) or FAILED]} for name in left]
