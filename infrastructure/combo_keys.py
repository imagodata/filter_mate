# -*- coding: utf-8 -*-
"""A combo that shows a word and is read by a key.

The ends of the buffer were shown as the filter reads them: « Round », « Flat », « Square » in every language
(audit of 23/12/2026, A9). What is shown is now a word of the language of the user (``ui.widgets.end_caps``); the
key stays in the data of the entry, the way the relation of a band keeps its predicate. The filter, the favorites
and what a project keeps still read « Round », « Flat », « Square ».

A combo whose entries carry no key is read by its text, as before: the generic handlers of the dock call
``chosen_key`` and ``index_of_key`` for every combo they sync. Nothing of Qt is imported here: the task builder
reads the combo of the dock too.
"""
from typing import Any, Callable, Iterable


def fill(combo: Any, keys: Iterable[str], word: Callable[[str], str]) -> None:
    """The entries of ``combo``: the word of each key, the key in its data."""
    combo.clear()
    for key in keys:
        combo.addItem(word(key), key)


def chosen_key(combo: Any) -> str:
    """What ``combo`` stands on: the key of its entry when it carries one, its text otherwise."""
    data = combo.currentData() if hasattr(combo, "currentData") else None
    if isinstance(data, str) and data:
        return data
    return combo.currentText()


def index_of_key(combo: Any, key: Any) -> int:
    """The entry of ``key`` in ``combo``, by its data first and by its text otherwise; -1 when it has none."""
    wanted = str(key) if key else ""
    if wanted and hasattr(combo, "findData"):
        found = combo.findData(wanted)
        if isinstance(found, int) and not isinstance(found, bool) and found >= 0:
            return found
    return combo.findText(wanted)
