# -*- coding: utf-8 -*-
"""Which buttons the margin of a duo shows (ui/widgets/action_margin.py), as the user chose them (18/12/2026).

The buttons a duo can have go by what its layers are (``PanelActions._tools``). Of those, the user hides some, for one
panel (``margin`` of the panel, kept in the project with it) or for every panel that reads a kind of layer (kept in the
configuration of FilterMate, ``APP.DOCKWIDGET.MARGIN_TOOLS`` in config.json, ``adapters/modules/margin_defaults.py``).
The choice of the panel wins over that of the kind; a button no choice speaks of shows, so that a button of a later
version comes in shown. A duo that reads two kinds of layers shows a button one of them shows. One button at least always shows: the margin is where its menu is opened.

No Qt here: the names are those of the margin, as strings.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

FEATURES, RASTER, CLOUD = "features", "raster", "cloud"
KINDS = (FEATURES, RASTER, CLOUD)
# The buttons each kind of layer can give a duo, in the order of the margin (``PanelActions._tools``). The first
# four of a panel of features stand where those of EXPLORING do (``AS_EXPLORING``); the buttons only a panel has
# (a zone, a layer written) come after them.
OF_KIND = {
    FEATURES: ("zoom", "pick", "flash", "follow", "zone", "layer"),
    RASTER: ("zoom", "follow", "drop", "object", "alike", "zone", "layer"),
    CLOUD: ("zoom", "follow", "drop", "object", "zone", "cut"),
}
# A button of a panel of features -> the button of the rail of EXPLORING at the same rank, for a vector layer
# (``core/domain/exploring_tools.py``), so that going from the EXPLORING tab to a panel moves none of them (asked on
# 21/12/2026). A choice of a panel selects on the map already: where EXPLORING keeps the selection in sync, a panel
# chooses on the map; where EXPLORING identifies, a panel flashes.
AS_EXPLORING = {"zoom": "zoom", "pick": "sync", "flash": "identify", "follow": "follow"}
# Those that are the same button on both sides: the same icon and the same words
SAME_AS_EXPLORING = ("zoom", "follow")
MOST = 16  # names kept in one choice: more is no choice of the user
# The choice of a kind in config.json, as the EXPLORING rail keeps its own (``core/domain/exploring_tools.py``): the
# names of the buttons to hide, as text (``"flash, zoom"``). The hidden ones, not the shown ones, so that a button of a
# later version comes in shown.
SECTION = "APP.DOCKWIDGET.MARGIN_TOOLS"
SETTING_PATHS = {kind: f"{SECTION}.{kind}_margin_hidden" for kind in KINDS}
_NAME = re.compile(r"^[a-z_]{1,24}$")


class MarginError(ValueError):
    pass


def clean(value: Any, strict: bool = False) -> Dict[str, bool]:
    """A choice as kept: ``{name of a button: shown}``. Read from a project or the settings, what is not one is
    dropped; written by FilterMate (``strict``), it is an error."""
    if value in (None, "", {}):
        return {}
    if not isinstance(value, Mapping):
        if strict:
            raise MarginError("margin must be an object of button names and true or false.")
        return {}
    kept: Dict[str, bool] = {}
    for name, shown in value.items():
        if isinstance(name, str) and _NAME.match(name) and isinstance(shown, bool) and len(kept) < MOST:
            kept[name] = shown
        elif strict:
            raise MarginError("margin must be an object of button names and true or false.")
    return kept


def shown(available: Sequence[str], kinds: Iterable[str], own: Optional[Mapping[str, bool]] = None,
          defaults: Optional[Mapping[str, Mapping[str, bool]]] = None) -> Tuple[str, ...]:
    """The buttons of ``available`` the margin shows, in their order.

    Args:
        kinds: The kinds of layers the duo reads (``KINDS``); none, as a duo that reads no layer yet.
        own: The choice of the panel.
        defaults: The choice of each kind.
    """
    own, defaults, kinds = own or {}, defaults or {}, tuple(kinds)
    kept = []
    for name in available:
        if name in own:
            wanted = own[name]
        else:
            said = [defaults.get(kind, {}).get(name) for kind in kinds]
            wanted = not said or any(value is not False for value in said)
        if wanted:
            kept.append(name)
    return tuple(kept) or tuple(available[:1])


def toggled(choice: Optional[Mapping[str, bool]], name: str, on: bool) -> Dict[str, bool]:
    """``choice`` with ``name`` shown or hidden."""
    result = dict(choice or {})
    result[name] = bool(on)
    return clean(result, strict=True)


# What the agent is told of the buttons it asked (set_module, ``margin``). No brace: the tool formats its notes
NO_BUTTON = "The layers of this panel give its margin no button {names}: kept for the day they do."
LAST_BUTTON = "One button of the margin always shows, it is where its menu opens: {names} stays."
NO_MARGIN = ("This panel shows no margin now (a panel below, on its own, has none): kept for the day it does.")


def asked(value: Any) -> Dict[str, bool]:
    """The buttons the agent shows or hides, ``{name: shown}``; none of them: as for every panel of its layers.

    Raises:
        MarginError: A name that is no button, or what is not true or false; the names there are.
    """
    names = tuple(dict.fromkeys(name for of_kind in OF_KIND.values() for name in of_kind))
    if not isinstance(value, Mapping) or any(name not in names or not isinstance(on, bool)
                                             for name, on in value.items()):
        raise MarginError(f"margin says of each button true (shown) or false, of {', '.join(names)}; {{}} for those "
                          f"of every panel of its layers.")
    return dict(value)


def unmet(wanted: Mapping[str, bool], available: Sequence[str], visible: Sequence[str]) -> str:
    """What the margin shows otherwise than ``wanted``, in words; "" when it shows it."""
    absent = [name for name, on in wanted.items() if on and name not in available]
    last = [name for name, on in wanted.items() if not on and name in visible]
    return " ".join(words.format(names=", ".join(names)) for words, names in (
        (NO_BUTTON, absent), (LAST_BUTTON, last)) if names)


_SEPARATORS = ",;|\n\r\t"
_QUOTES = "\"'[](){}`"


def hidden_names(kind: str, raw: Any) -> Tuple[str, ...]:
    """The buttons of ``kind`` a setting hides, in the order of the margin: ``"flash, Zoom"``, ``["flash"]``. A name no
    button of the kind has hides nothing; so does anything that is not text or a list."""
    if isinstance(raw, str):
        text = raw
        for separator in _SEPARATORS[1:]:
            text = text.replace(separator, _SEPARATORS[0])
        parts: Iterable[Any] = text.split(_SEPARATORS[0])
    elif isinstance(raw, (list, tuple, set, frozenset)):
        parts = raw
    else:
        return ()
    words = {"_".join(part.strip(_QUOTES + " ").lower().replace("-", " ").split())
             for part in parts if isinstance(part, str)}
    return tuple(name for name in OF_KIND.get(kind, ()) if name in words)


def choice_of_text(kind: str, raw: Any) -> Dict[str, bool]:
    """The choice of a kind a setting holds: ``{name: False}`` for each button it hides."""
    return {name: False for name in hidden_names(kind, raw)}


def text_of_choice(kind: str, choice: Optional[Mapping[str, bool]]) -> str:
    """The setting of a kind for ``choice``: the buttons it hides, in the order of the margin."""
    return ", ".join(name for name in OF_KIND.get(kind, ()) if (choice or {}).get(name) is False)
