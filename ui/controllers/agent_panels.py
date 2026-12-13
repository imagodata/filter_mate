"""Custom panels the agent proposes for the project (propose_panels): a card of the thread, and Create on it.

The tool reads the project (adapters/modules/project_profile.py) and changes nothing. The card keeps the proposals in
its closures: Create makes the panels ticked through the checks of the agent's tools (``ModuleTools``), as a step of
the history of its own, as Apply of a card of the settings does (``AgentChatController._apply_settings_card``): the
undo of the turns takes them back.
"""
from __future__ import annotations

import logging
from uuid import uuid4

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsProject

from ...adapters.agent import modules_tools
from ...adapters.agent.turn_checkpoint import TurnCheckpoint
from ...core.agent.messages import ToolCallPart
from ...core.agent.postures import RESPOND
from ...core.agent.tool_catalog import CREATE_MODULE
from ...core.agent.tool_executor import ToolFailure
from ...core.modules import model, profile
from .agent_mcp_bridge import NO_UNDO_POINT

logger = logging.getLogger("FilterMate.agent")


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


def _words(message):
    """A message of the profile (core/modules/profile.py) in the words of the user; itself when it is not one."""
    return {
        profile.ZONES_TITLE: _tr("Zones"),
        profile.SHARED_TITLE: _tr("By {}"),
        profile.EXPLORE_TITLE: _tr("Explore {}"),
        profile.ZONES_NETWORK_REASON: _tr("{} → {} network layers."),
        profile.ZONES_ONE_NETWORK_REASON: _tr("{} → {} network layer."),
        profile.SHARED_REASON: _tr("{} layers, each filtered by its own {} field."),
        profile.EXPLORE_REASON: _tr("{}: number of features."),
        profile.EXPLORE_CHART_REASON: _tr("{}: number of features, chart of {}."),
        profile.EXPLORE_RANGE_REASON: _tr("{}: number of features, range of {}."),
        profile.EXPLORE_BOTH_REASON: _tr("{}: number of features, chart of {}, range of {}."),
        profile.FEATURES: _tr("Features"),
    }.get(message, message)


def _refusal(error):
    """A refusal of ``ModuleTools.create_proposed`` in the words of the user, and whether the card may be clicked
    again (``False``: these proposals will never be made)."""
    said = {
        modules_tools.EDITING_REFUSAL: (_tr("The panels of FilterMate are being rearranged: click Create again once "
                                            "the layout is done."), True),
        modules_tools.NEWER_FORMAT: (_tr("This project uses a newer custom panel format."), False),
        modules_tools.PROPOSALS_STALE: (_tr("The layers of the project changed since these panels were proposed: ask "
                                            "the agent again."), False),
        modules_tools.PROPOSALS_THERE: (_tr("The project has one of these panels already: ask the agent again."),
                                        False),
        modules_tools.PROPOSALS_FULL: (_tr("A project holds at most {} panels: untick some, or delete a panel.").format(
            model.MAX_MODULES), True),
    }
    return said.get(error, (error, True))


def _widget_line(spec):
    """A widget of a proposal in a few words, as the card lists it."""
    layer, options = spec["layer_name"], spec["options"]
    if spec["kind"] == "spatial":
        names = [target["layer_name"] for target in options.get("targets", ())]
        shown = ", ".join(names[:profile.MAX_TARGETS_SHOWN]) + (
            f" (+{len(names) - profile.MAX_TARGETS_SHOWN})" if len(names) > profile.MAX_TARGETS_SHOWN else "")
        return _tr("list of {} → {}").format(layer, shown)
    if spec["kind"] == "stat":
        return _tr("number of features of {}").format(layer)
    return {"values": _tr("values of {} ({})"), "range": _tr("range of {} ({})"),
            "chart": _tr("chart of {} ({})")}.get(spec["kind"], "{} ({})").format(spec["title"], layer)


def propose(chat, arguments):
    """propose_panels: the panels the profile of the project offers, on a card; the model reads them in a few words.

    Raises:
        ToolFailure: The layer given is not in the project.
    """
    from ...adapters.modules.project_profile import propose_panels
    reference = str(arguments.get("layer") or "").strip()
    layer = chat._memory_layer(reference) if reference else chat._active_layer()
    if reference and layer is None:
        raise ToolFailure(f"No layer {reference!r}: give the id of a layer, or a name only one layer has.")
    found = propose_panels(limit=arguments.get("limit", profile.DEFAULT_PROPOSALS),
                           current_layer_id=layer.id() if layer is not None else "")
    found = profile.Proposals(tuple(profile.worded(proposal, _words) for proposal in found.proposals), found.reason)
    if found.proposals:
        _show(chat, found.proposals)
    return modules_tools.proposals_answer(found)


def _show(chat, proposals):
    texts = {"heading": _tr("Panels proposed for this project"), "create": _tr("Create"), "dismiss": _tr("Dismiss")}
    shown = [(proposal.title, proposal.reason, " · ".join(_widget_line(spec) for spec in proposal.rows))
             for proposal in proposals]
    chat._flush_answer()
    card = chat.panel.add_panels_card(texts, shown)
    generation = chat._memory_generation
    card.create_requested.connect(lambda ranks: _create(chat, card, [proposals[rank] for rank in ranks], generation))
    card.dismiss_requested.connect(lambda: _dismiss(chat, card, proposals))
    chat._record("note", _tr("Panels proposed: {}").format(", ".join(proposal.title for proposal in proposals)))


def _dismiss(chat, card, proposals):
    card.finish(_tr("Dismissed: no panel was created."))
    chat._settings_outcomes.append("the user dismissed the panels proposed on the card: "
                                   + ", ".join(proposal.title for proposal in proposals))


def _open(dock, module_id):
    """The first panel made, opened as the dock opens a panel it made (ModulesController.create)."""
    sections, controller = getattr(dock, "_fm_sections", None), getattr(dock, "_fm_modules", None)
    if sections is None or not hasattr(controller, "section_opened"):
        return
    key = model.section_key(module_id)
    try:  # the panels are made: a section that does not open is no failure of Create
        sections.open_section(key)
        controller.section_opened(key)
    except Exception:  # noqa: BLE001
        logger.exception("Agent: the panel %s made from a card could not be opened", module_id)


def _create(chat, card, chosen, generation):
    """Create on the card: the panels ticked, all or none, as a step of the history of its own (undoable)."""
    if card.done:
        return
    if generation != chat._memory_generation:
        card.finish(_tr("These panels were proposed for another project or conversation: ask the agent again."))
        return
    if chat._posture == RESPOND:
        card.say(_tr("The Respond mode changes nothing: choose another mode, then click Create again."))
        return
    if chat.chat_busy() or chat._mcp.busy:
        card.say(_tr("Wait for the end of the request, then click Create again."))
        return
    busy = TurnCheckpoint.busy()
    if busy:
        card.say(busy)
        return
    call = ToolCallPart(uuid4().hex, CREATE_MODULE, {"title": ", ".join(proposal.title for proposal in chosen)})
    checkpoint = TurnCheckpoint()
    checkpoint.describe = chat.describe_call
    checkpoint.label = chat.describe_call(call)
    try:
        checkpoint.begin(call)
    except Exception:  # noqa: BLE001 - nothing is made without its undo point
        logger.exception("Agent: undo point of a card failed")
        chat._say(NO_UNDO_POINT, error=True)
        return
    made, error = [], ""
    try:
        made = modules_tools.ModuleTools(chat._parent_widget, chat._protection).create_proposed(
            chosen, QgsProject.instance().mapLayers())
    except ToolFailure as exc:
        error = str(exc)
    finally:
        checkpoint.commit()
    if error:
        said, again = _refusal(error)
        (card.say if again else card.finish)(said)
        return
    titles = ", ".join(module["title"] for module in made)
    label = checkpoint.label
    chat._flush_answer()
    chat.panel.begin_step()  # a step of the history on its own
    action = chat.panel.add_action(label, True, "", "", ())
    item = chat._record("action", label, ok=True, detail="", count="", strong=())
    if checkpoint.recorded is not None:  # its line says when the step is undone (_sync_undone_cards)
        item["turn"] = checkpoint.recorded[0]
    chat._action_cards.append((action, item))
    card.finish(_tr("Created: {}. Undoing the step takes them back.").format(titles))
    _open(chat._parent_widget, made[0]["id"])
    chat._settings_outcomes.append("panels created by the user from the card: " + ", ".join(
        f"{module['id']} ({module['title']})" for module in made))
    chat._save_transcript()
    chat.history_changed()
