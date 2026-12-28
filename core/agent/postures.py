# -*- coding: utf-8 -*-
"""The modes of the agent the user picks under the line of the chat (S1): one axis, four positions.

Ask/Plan/Act (``modes``) and the levels of the Autonomy tab (``permissions``) made two axes the user had to cross:
nobody knew why a confirmation was asked. Since 5.1.4 the mode says everything, and the level is an inner detail
of it (``posture_level``), no longer a setting:

- ``RESPOND`` (Répondre): answers and reads, changes nothing;
- ``PROPOSE`` (Proposer): shows each change before applying it, even an allowed tool;
- ``ACT`` (Agir): changes the project at once, and brings in the data of the sources the user enabled; asks for an
  address no enabled source gives, the files written, the layers removed, the features deleted, code, the settings
  of FilterMate and the connectors;
- ``AUTO``: asks only for code, the settings of FilterMate, the connectors, a file of the user an export would
  replace and the first address sent to a site it does not know. Only the user picks it, in the menu
  of the mode button: never a default, a migration from anything but the autonomous level, nor the model.

Pure: no QGIS. What the settings keep is the pair an older version reads, the legacy mode (``ask``/``plan``/``act``)
and the level: ``saved_pair`` writes it, ``posture_from_saved`` reads it back, the migration of a profile of 5.1.3 or
before included.
"""
from __future__ import annotations

from typing import Tuple

from .modes import ACT as MODE_ACT
from .modes import ASK, PLAN, mode_note
from .permissions import ADVISOR, AUTONOMOUS, CAREFUL, LEVELS, STANDARD

RESPOND = "respond"
PROPOSE = "propose"
ACT = "act"
AUTO = "auto"
POSTURES = (RESPOND, PROPOSE, ACT, AUTO)
DEFAULT_POSTURE = ACT

PROPOSE_NOTE = ("Mode chosen by the user for this request: Propose. Read what the request needs, then call the tool "
                "to open its confirmation card. Use propose_processing to open the editable review of a Processing "
                "algorithm or chain. The card asks for approval. A question in your answer cannot open it. "
                "A refusal changes nothing: respect it and do not try another tool to do the same thing. "
                "Do not wait for a separate Go: each change is approved separately before it runs.")
ACT_NOTE = ("Mode chosen by the user for this request: Act. Make the requested changes and use enabled data sources. "
            "The interface asks for confirmation where required.")
AUTO_NOTE = ("Mode chosen by the user for this request: Auto. Data of the network, exports, removals and deletions "
             "run unasked; only code, settings, connectors, new sites and replaced files are confirmed. Say what "
             "you downloaded, wrote, removed or deleted.")

# The legacy mode each posture runs the request with (core/agent/modes.py).
_POSTURE_MODES = {RESPOND: ASK, PROPOSE: PLAN, ACT: MODE_ACT, AUTO: MODE_ACT}

# The level of autonomy each posture runs at (core/agent/permissions.py): an inner detail of the mode.
_POSTURE_LEVELS = {RESPOND: ADVISOR, PROPOSE: CAREFUL, ACT: STANDARD, AUTO: AUTONOMOUS}

# A legacy Act at a saved level, as it ran up to 5.1.3: Act followed the level of the Autonomy tab.
_ACT_AT_LEVEL = {ADVISOR: RESPOND, CAREFUL: PROPOSE, STANDARD: ACT, AUTONOMOUS: AUTO}


def posture_or_default(posture) -> str:
    """``posture`` when it is one of ``POSTURES``, else ``DEFAULT_POSTURE``."""
    text = str(posture or "").strip().lower()
    return text if text in POSTURES else DEFAULT_POSTURE


def posture_from_mode(mode) -> str:
    """The posture a legacy mode (``ask``/``plan``/``act``) names, Act at the usual level."""
    from .modes import mode_or_default

    return {ASK: RESPOND, PLAN: PROPOSE, MODE_ACT: ACT}[mode_or_default(mode)]


def as_posture(value) -> str:
    """A posture, or a legacy mode, as a posture: ``ask`` is Respond, ``plan`` Propose; anything else Act."""
    text = str(value or "").strip().lower()
    return text if text in POSTURES else posture_from_mode(text)


def posture_from_saved(mode, level) -> str:
    """The posture the settings hold: the legacy mode and the level saved beside it (``saved_pair``).

    Up to 5.1.3 Act followed the level of the Autonomy tab, so a profile of then migrates by what it did: Act at the
    autonomous level is Auto, at the standard level Act, careful Propose, advisor Respond. Ask and Plan read only,
    whatever the level: Respond and Propose. Nothing saved, or what cannot be read: Act. The same pair always gives
    the same posture, so a profile read again, by this version or after an older one, never moves on its own.
    """
    from .modes import mode_or_default

    legacy = mode_or_default(mode)
    if legacy != MODE_ACT:
        return posture_from_mode(legacy)
    # As 5.1.3 read it (permissions.level_or_default): another spelling was the standard level there.
    return _ACT_AT_LEVEL[level if level in LEVELS else STANDARD]


def saved_pair(posture) -> Tuple[str, str]:
    """``(legacy mode, level)`` to save for ``posture``: what ``posture_from_saved`` reads back, and the nearest
    behavior for a version that still has the levels (Auto is Act at the autonomous level there; Respond and Propose
    keep the standard level, so an Act picked there runs as it used to)."""
    posture = posture_or_default(posture)
    return _POSTURE_MODES[posture], AUTONOMOUS if posture == AUTO else STANDARD


def posture_to_mode(posture: str) -> str:
    """The legacy mode a posture runs the request with (``modes``)."""
    return _POSTURE_MODES[posture_or_default(posture)]


def posture_level(posture: str) -> str:
    """The level of autonomy a posture runs at: advisor, careful, standard or autonomous."""
    return _POSTURE_LEVELS[posture_or_default(posture)]


def posture_note(posture: str) -> str:
    """What the model is told of the mode of the request."""
    posture = posture_or_default(posture)
    if posture == PROPOSE:
        return PROPOSE_NOTE
    if posture == AUTO:
        return AUTO_NOTE
    if posture == ACT:
        return ACT_NOTE
    return mode_note(posture_to_mode(posture))


def is_posture(value) -> bool:
    """Whether ``value`` unambiguously names a posture (``respond``/``propose``/``auto``).

    ``act`` names both the posture and the legacy mode, with the same behavior either way,
    so callers map it through ``posture_or_default`` without needing this check.
    """
    return str(value or "").strip().lower() in (RESPOND, PROPOSE, AUTO)
