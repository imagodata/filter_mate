"""Dashboards the agent proposes for the project (propose_panels): a card of the thread, and Create on it.

Asked by Simon: « + » and the agent offer the same list (16/12/2026), the agent asks which dashboard the user wants
before it builds one, and what it makes has its upper panel (18/12/2026). The tool reads the duos « + » offers
(adapters/modules/ready_duos.py) and changes nothing. The card keeps the offers in its closures: Create makes the
duos of those ticked through the checks of the agent's tools (``ModuleTools``), as a step of the history of its own,
as Apply of a card of the settings does (``AgentChatController._apply_settings_card``): the undo of the turns takes
them back. A link only guessed is confirmed in « + »: the card makes the duos without it.

The plan of the panels the agent would build (show_plan, 26/12/2026, core/agent/plan_card.py) is the same card: Build
on it makes nothing, it sends the order of the user as their next request, with the panels and the widgets ticked.
"""
from __future__ import annotations

import logging
from uuid import uuid4

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsProject

from ...adapters.agent import modules_tools
from ...infrastructure.wording import labelled
from ...adapters.agent.turn_checkpoint import TurnCheckpoint
from ...core.agent import plan_card
from ...core.agent.messages import ToolCallPart
from ...core.agent.postures import RESPOND
from ...core.agent.tool_catalog import CREATE_MODULE
from ...core.agent.tool_executor import ToolFailure
from ...core.modules import model, ready_duos
from ...core.agent.shown_text import NO_UNDO_POINT
from .ready_duos import forms as duo_forms, placed, show_made, words as duo_words

logger = logging.getLogger("FilterMate.agent")


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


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


def _duo_line(duo):
    """A duo of an offer in a few words, as « + » says it: its name, what stands above, what stands below."""
    above, below = duo.said(duo_words)
    return labelled(duo.named(duo_words), f"{above} / {below}")


def propose(chat, arguments):
    """propose_panels: the dashboards « + » offers for the project, on a card; the model reads them in a few words.

    Raises:
        ToolFailure: The layer given is not in the project.
    """
    from ...adapters.modules import ready_duos as adapter
    reference = str(arguments.get("layer") or "").strip()
    layer = chat._memory_layer(reference) if reference else chat._active_layer()
    if reference and layer is None:
        raise ToolFailure(f"No layer {reference!r}: give the id of a layer, or a name only one layer has.")
    limit = min(int(arguments.get("limit", ready_duos.MOST_OFFERS)), ready_duos.MOST_OFFERS)
    # An offer that would make nothing without its guessed links is for « + », where they are confirmed
    offers = adapter.offers(current=layer.id() if layer is not None else "", limit=limit, named=bool(reference),
                            unconfirmed=False)
    board = bool(offers) and _window_takes(chat._parent_widget)
    if offers:
        _show(chat, offers, board)
    return modules_tools.offers_answer(offers, duo_words, board)  # the titles the card shows, to speak of them


def plan(chat, arguments):
    """show_plan: the plan of the panels the agent would build, on a card; Build sends the order of the user.

    Raises:
        ToolFailure: The plan names no panel.
    """
    panels = plan_card.shown(arguments)
    if not panels:
        raise ToolFailure("The plan names no panel: give each one a title and its widgets.")
    # A new plan replaces the one before: two cards with Build made the panels twice (review of 26/12/2026)
    close_plans(chat)
    heading = _tr("Plan of the panels")
    texts = {"heading": heading, "create": _tr("Build"), "dismiss": _tr("Dismiss")}
    chat._flush_answer()
    card = chat.panel.add_panels_card(texts, panels)
    generation = chat._memory_generation
    titles = [title for title, _where, _widgets in panels]
    chat._plan_cards = getattr(chat, "_plan_cards", []) + [card]
    card.create_requested.connect(lambda ranks: _build(chat, card, panels, list(ranks), generation))
    card.dismiss_requested.connect(lambda: _dismiss_plan(chat, card, titles))
    chat._record("note", labelled(heading, ", ".join(titles)))
    return plan_card.answer(panels)


def close_plans(chat):
    """The plans still waiting on their cards: replaced by a new one, or built by the request that just made a panel
    (the user answered in words). They can be clicked no more."""
    waiting, chat._plan_cards = getattr(chat, "_plan_cards", []), []
    for card in waiting:
        try:
            if not card.done:
                card.finish(_tr("This plan is no longer waiting."))
        except RuntimeError:  # it went with the thread
            pass


def _build(chat, card, panels, ranks, generation):
    """Build on the card of a plan: the order of the user, sent as their next request with the panels ticked. The
    agent builds them with its tools, in the mode chosen, as for an order typed."""
    if card.done:
        return
    if generation != chat._memory_generation:
        card.finish(_tr("These panels were proposed for another project or conversation: ask the agent again."))
        return
    if chat._posture == RESPOND:
        card.say(_tr("The Answer mode changes nothing: choose another mode, then click Build again."))
        return
    if chat.chat_busy():
        card.say(QCoreApplication.translate("AgentChat", "Wait for the end of the request, then click again."))
        return
    order = _tr("Build these panels of the plan: {}.").format(plan_card.quoted(panels, ranks))
    card.say("")  # a « wait » of an earlier click says nothing of this one
    told = plan_card.accepted(panels, ranks, card.kept())
    chat._settings_outcomes.append(told)  # read with the order, by ``_on_send``
    if chat._on_send(order):
        card.finish(order)
        return
    for held in (chat._settings_outcomes, getattr(chat, "_outcomes_sent", [])):
        if told in held:
            held.remove(told)
    # refused (no connection, a settings dialog open): the line under the thread says why, the card stays open


def _dismiss_plan(chat, card, titles):
    card.finish(_tr("Dismissed: no panel was created."))
    chat._settings_outcomes.append("the user dismissed the plan shown on the card: " + ", ".join(titles))


def _window_takes(dock):
    """Whether panels made now can go to the panels window (``SectionPanels.can_open_window``): there is a window
    or a main window to put one on, and the dock keeps a section when they leave it."""
    sections = getattr(dock, "_fm_panels", None)
    try:
        return sections is not None and bool(sections.can_open_window())
    except Exception:  # noqa: BLE001 - a card is shown whatever the window says
        logger.debug("Agent: the panels window could not be asked whether it takes panels", exc_info=True)
        return False


def _place(dock, made, uppers, form):
    """``(the panels that are in the dock, the first ones to open there)`` once those made as « Dashboard » are on
    the page of the panels window, as « + » puts them there (``ready_duos.placed``)."""
    controller = getattr(dock, "_fm_modules", None)
    if form == ready_duos.DASHBOARD and getattr(controller, "_dock", None) is not None:
        try:  # the panels are made: one the window does not take is no failure of Create
            return placed(controller, made, uppers, form)
        except Exception:  # noqa: BLE001
            logger.exception("Agent: the panels made from a card did not go to the panels window")
    return [module["id"] for module in made], list(uppers)


def _show(chat, proposals, board=False):
    texts = {"heading": _tr("Panels proposed for this project"), "create": _tr("Create"), "dismiss": _tr("Dismiss"),
             # A duo, a panel above and one below, or a single one: the choice of « + », without « Above FILTERING »,
             # which only the page sets FILTERING for (ReadyDuos._ready_filtering). « Dashboard » where the panels
             # window can take them (26/12/2026): chosen on the card, the window is one the user asked for
             "forms": duo_forms(above=False, dashboard=board)}
    shown = [(offer.named(duo_words), offer.reason(duo_words), " · ".join(_duo_line(duo) for duo in offer.made()))
             for offer in proposals]
    chat._flush_answer()
    card = chat.panel.add_panels_card(texts, shown)
    generation = chat._memory_generation
    card.create_requested.connect(lambda ranks: _create(chat, card, [proposals[rank] for rank in ranks], generation))
    card.dismiss_requested.connect(lambda: _dismiss(chat, card, proposals))
    chat._record("note", _tr("Panels proposed: {}").format(", ".join(offer.named(duo_words) for offer in proposals)))


def _dismiss(chat, card, proposals):
    card.finish(_tr("Dismissed: no panel was created."))
    chat._settings_outcomes.append("the user dismissed the panels proposed on the card: "
                                   + ", ".join(offer.named() for offer in proposals))


def _open(dock, made, uppers, form):
    """The first panels made, opened as « + » opens those it makes (``ready_duos.show_made``)."""
    controller = getattr(dock, "_fm_modules", None)
    if getattr(dock, "_fm_sections", None) is None or not hasattr(controller, "section_opened"):
        return
    try:  # the panels are made: a section that does not open is no failure of Create
        show_made(controller, made, uppers, form)
    except Exception:  # noqa: BLE001
        logger.exception("Agent: the panel %s made from a card could not be opened", uppers[0])


def _create(chat, card, chosen, generation):
    """Create on the card: the panels of the offers ticked, in the form chosen on it (a duo, a panel above and one
    below, a single one, or single ones put on the page of the panels window), all or none, as a step of the history
    of its own (undoable); the first ones open."""
    if card.done:
        return
    if generation != chat._memory_generation:
        card.finish(_tr("These panels were proposed for another project or conversation: ask the agent again."))
        return
    if chat._posture == RESPOND:
        card.say(_tr("The Answer mode changes nothing: choose another mode, then click Create again."))
        return
    if chat.chat_busy():
        card.say(_tr("Wait for the end of the request, then click Create again."))
        return
    busy = TurnCheckpoint.busy()
    if busy:
        card.say(busy)
        return
    call = ToolCallPart(uuid4().hex, CREATE_MODULE, {"title": ", ".join(offer.named(duo_words) for offer in chosen)})
    checkpoint = TurnCheckpoint()
    checkpoint.describe = chat.describe_call
    checkpoint.label = chat.describe_call(call)
    try:
        checkpoint.begin(call)
    except Exception:  # noqa: BLE001 - nothing is made without its undo point
        logger.exception("Agent: undo point of a card failed")
        chat._say(NO_UNDO_POINT, error=True)
        return
    made, uppers, error, form = [], [], "", card.form()
    form = form if form in (ready_duos.DUO, ready_duos.APART, ready_duos.SINGLE,
                            ready_duos.DASHBOARD) else ready_duos.DUO
    try:
        made, uppers = modules_tools.ModuleTools(chat._parent_widget, chat._protection).create_offered(
            chosen, QgsProject.instance().mapLayers(), duo_words, form)
    except ToolFailure as exc:
        error = str(exc)
    finally:
        checkpoint.commit()
    if error:
        said, again = _refusal(error)
        (card.say if again else card.finish)(said)
        return
    titles = ", ".join(dict.fromkeys(module["title"] for module in made))  # a duo: two panels of one name
    label = checkpoint.label
    chat._flush_answer()
    chat.panel.begin_step()  # a step of the history on its own
    action = chat.panel.add_action(label, True, "", "", ())
    item = chat._record("action", label, ok=True, detail="", count="", strong=())
    if checkpoint.recorded is not None:  # its line says when the step is undone (_sync_undone_cards)
        item["turn"] = checkpoint.recorded[0]
    chat._action_cards.append((action, item))
    card.finish(_tr("Created: {}. Undoing the step takes them back.").format(titles))
    # « Dashboard »: on the page of the panels window, which comes to the front on them
    stayed, shown = _place(chat._parent_widget, made, uppers, form)
    if shown:  # those the window did not take open in the dock, as the panels of the other forms
        _open(chat._parent_widget, made, shown, form)
    said = {ready_duos.DUO: "in duos (upper, lower) that open together",
            ready_duos.APART: "an upper and a lower one each chosen on its own, no duo",
            ready_duos.SINGLE: "each a single panel",
            ready_duos.DASHBOARD: "each a single panel, on the Dashboard page of the panels window"}[form]
    if form == ready_duos.DASHBOARD and stayed:
        said += f" (but {', '.join(stayed)}, which the window could not take: they stay in the dock)"
    chat._settings_outcomes.append(f"panels created by the user from the card, {said}: " + ", ".join(
        f"{module['id']} ({module['title']}, {module['place']})" for module in made))
    chat._save_transcript()
    chat.history_changed()
