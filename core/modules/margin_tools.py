# -*- coding: utf-8 -*-
"""Which buttons the margin of a duo shows (ui/widgets/action_margin.py), as the user chose them (18/12/2026).

The buttons a duo can have go by what its layers are (``PanelActions._tools``). Of those, the user hides some, for one
panel (``margin`` of the panel, kept in the project with it) or for every panel that reads a kind of layer (kept in the
settings of QGIS, ``adapters/modules/margin_defaults.py``). The choice of the panel wins over that of the kind; a button
no choice speaks of shows, so that a button of a later version comes in shown. A duo that reads two kinds of layers
shows a button one of them shows. One button at least always shows: the margin is where its menu is opened.

No Qt here: the names are those of the margin, as strings.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

FEATURES, RASTER, CLOUD = "features", "raster", "cloud"
KINDS = (FEATURES, RASTER, CLOUD)
# The buttons each kind of layer can give a duo, in the order of the margin (``PanelActions._tools``)
OF_KIND = {
    FEATURES: ("flash", "zoom", "follow", "pick", "zone", "layer"),
    RASTER: ("zoom", "follow", "drop", "object", "alike", "zone", "layer"),
    CLOUD: ("zoom", "follow", "drop", "object", "zone", "cut"),
}
MOST = 16  # names kept in one choice: more is no choice of the user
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
