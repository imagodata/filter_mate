# -*- coding: utf-8 -*-
"""The question about the personal keys an earlier version left in QGIS: asked once, as the settings of the agent open."""
from typing import Callable

from qgis.PyQt.QtCore import QCoreApplication

from ...adapters.agent.former_keys import delete_former_keys, former_keys, set_asked
from ...adapters.agent.settings import KeyStoreError


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


def offer_to_delete(ask: Callable[[str, str], bool], say: Callable[..., object]) -> None:
    """Ask whether to delete them, and delete them on a yes only.

    Args:
        ask: The title and the text of a question; True for yes.
        say: A line for the user; ``error=True`` for a failure.
    """
    keys = former_keys()
    if not keys:
        return
    set_asked(True)  # first: what opens the settings again while the question waits does not ask it twice
    text = _tr("The authentication database of QGIS still holds keys of yours: {}. An earlier version of FilterMate kept "
               "them there. The agent now works with your FilterMate Cloud account and no longer uses them.").format(
        ", ".join(sorted(set(keys.values()))))
    text += "\n\n" + _tr("Delete them from QGIS? Your accounts with these services do not change. This question is asked "
                         "only once: later, you can delete them in the options of QGIS (Authentication).")
    if not ask(_tr("FilterMate agent"), text):
        return
    try:
        if delete_former_keys(keys):
            say(_tr("The keys were deleted from QGIS."))
        else:
            say(_tr("A key could not be deleted. You can delete it in the options of QGIS (Authentication)."), error=True)
    except KeyStoreError as exc:  # locked: the yes was not followed, the question comes back
        set_asked(False)
        say(str(exc), error=True)
