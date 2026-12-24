# -*- coding: utf-8 -*-
"""The options of an export the user turned off: Export leaves them off.

Export reads the fields of EXPORTING when it starts, and turns on the key of each one that holds something: a value typed
without its key counts (22/01/2026). The projection and the styles always hold something: turned off by the user, they
came back at each export (audit of 23/12/2026, A13). What is kept here, in the options of the project, tells a key turned
off from one that was never touched. The format has no such choice: nothing is written without one. The folder and the
archive have none to keep: their field is emptied with their key.
"""
from typing import Any, Dict

KEPT_OFF = "KEYS_TURNED_OFF"
OPTIONAL = ("HAS_PROJECTION_TO_EXPORT", "HAS_STYLES_TO_EXPORT")


def note(exporting: Dict[str, Any], key: str, on: bool) -> None:
    """The user turned the key ``key`` of the export options ``exporting`` on or off."""
    if key not in OPTIONAL:
        return
    kept = [name for name in exporting.get(KEPT_OFF) or () if name in OPTIONAL and name != key]
    exporting[KEPT_OFF] = kept if on else kept + [key]


def is_kept_off(exporting: Dict[str, Any], key: str) -> bool:
    """The user turned it off, and nothing turned it on since (the agent writes the options, not the keys)."""
    return key in (exporting.get(KEPT_OFF) or ()) and not exporting.get(key)
