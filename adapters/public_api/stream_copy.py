# -*- coding: utf-8 -*-
"""The local copy of a web service layer for the agent (2026-11-22).

``local_copy`` copies a WFS, WMS, WMTS or XYZ layer over the visible map (or an area) to the project's store
and makes the layer read it, or puts it back on its service. It goes through the copies of the dock
(``ui/controllers/stream_copy_actions``), so that the button of the rail and the menu of the layers see the copy
under way, and waits for its end while the event loop turns; Stop cancels it.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict

from ..agent.bounded_http import on_abort
from .operations import busy_reason, resolve_layer, running

ACTIONS = ('copy', 'back', 'again')
# After the time the read is allowed, a service that hands nothing back is given this long, then the task is cancelled;
# after Stop, or that, the chat gets its hand back within this grace while the task winds down.
_OVERTIME_SECONDS = 20.0
_GRACE_SECONDS = 1.5


NOT_COMPLETE = ("This copy is not complete: use it only if the part copied is enough (its notes say how much). To copy "
                "more, call local_copy with action back, then action copy over a smaller extent_wkt. Never add the "
                "layer again to copy it by pieces.")


def _too_many(name: str, count: int, limit: int, piece: int) -> str:
    how = f" ({piece:,} in one read, more in pieces)" if limit > piece else ""
    return (f"'{name}' holds {count:,} features in this area: a copy made by the agent takes {limit:,} at most{how}; more "
            "would read for many minutes. Nothing was copied and the layer stays on its service. Give a smaller extent_wkt "
            "(zoom in; a copy reads the whole area, whatever the filter of the layer); or keep working on the service: "
            "apply_filter and cross_filter are applied by its server, the layer then draws only what they keep. The "
            "user can copy more from the dock. Never add the layer again to copy it by pieces.")


class _TooMany(ValueError):
    """More features in the area than the chat copies."""


def _not_kept(name: str, why: str) -> str:
    return (f"'{name}' was not copied completely ({why}): the layer reads its service again and no partial copy is kept. "
            "Give a smaller extent_wkt, or keep working on the service (apply_filter and cross_filter are applied by "
            "its server). Never add the layer again to copy it by pieces.")


def _actions():
    from ...ui.controllers.stream_copy_actions import get
    actions = get()
    if actions is None:
        raise ValueError("the local copies are not available: FilterMate is not started in QGIS")
    return actions


def _answer(layer, record, notes=(), area: str = '') -> Dict[str, Any]:
    from ...adapters.qgis.stream_copy import copy_text
    answer: Dict[str, Any] = {'layer_id': layer.id(), 'name': layer.name(), 'reads': 'service'}
    if record is not None:
        # The name of its folder only: the path of the user's home does not go to the provider of the model.
        answer.update({'reads': 'local copy', 'kind': record.kind, 'file': os.path.basename(record.path),
                       'folder': os.path.basename(os.path.dirname(record.path)), 'complete': record.complete,
                       'summary': copy_text(record)})
        if record.kind == 'features':
            answer['feature_count'] = record.features
        else:
            answer['resolution'] = record.resolution
            answer['holes'] = record.holes
        if record.notes:
            notes = tuple(notes) + tuple(record.notes)
        if not record.complete:
            answer['advice'] = NOT_COMPLETE
    if area:
        answer['area'] = area
    if notes:
        answer['notes'] = list(notes)
    return answer


def plan_for(layer, extent_wkt: str = '', crs: str = '', area: Any = None, server_filter: bool = False):
    """The plan of the copy of ``layer`` (a project layer) over the work area, what the question of the chat shows
    before the copy. Nothing is read from the service. The area is what ``area`` (a layer, a box, a WKT) or
    ``extent_wkt`` + ``crs`` says, else the extent a cross filter cut the layer by, else the cascade of the work area
    (the data of the project, then the visible map): ``plan.area_words`` says which.

    Raises:
        ValueError: ``extent_wkt``, ``area`` or ``crs`` cannot be read, or there is no area to take.
    """
    from ...adapters.qgis import stream_copy
    from ...core.agent import work_area as rules
    try:
        from ...filtermate_core.domain.source_capability import split_extent_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import split_extent_subset
    from ...adapters.qgis.work_area_cut import kept_cut
    from .work_area import resolve
    given = bool((extent_wkt or '').strip()) or rules.parse_area(area)[0] != 'empty'
    clip = None
    if not given:
        _rest, clip, clean = split_extent_subset(layer.subsetString() if hasattr(layer, 'subsetString') else '')
        # Its work area when a filter took the place of that cut: never the data of the project, nor the map.
        clip = clip or split_extent_subset(kept_cut(layer))[1] if clean else None
    if clip is not None:
        from qgis.core import QgsRectangle
        extent, extent_crs, words, screen = QgsRectangle(*clip), layer.crs(), "the extent this layer is cut to", 1000
    else:
        found = resolve(area=area, extent_wkt=extent_wkt, crs=crs)
        words = found.words
        if found.kind == rules.VIEW:  # the map as the window shows it: its own size gives the detail of a web map
            extent = extent_crs = None
            screen = 0
        else:
            extent, extent_crs, screen = found.rect, found.crs, 1000  # a WMS: at most twice the detail of 1000 pixels
    plan = stream_copy.plan_copy(layer, extent, extent_crs, screen, in_memory=True, server_filter=server_filter,
                                 work_area=kept_cut(layer) if given else '')
    plan.area_words = words
    return plan


def local_copy(layer: str, action: str = 'copy', extent_wkt: str = '', crs: str = '', area: Any = None,
               server_filter: bool = False, counted: bool = False, geojson=None) -> Dict[str, Any]:
    """Copy ``layer`` (a web service) over the visible map, or ``extent_wkt``, and make it read the copy; with
    ``action`` back, make it read its service again (the file stays); with ``action`` again, copy the area of its
    copy anew at the same detail (the previous file replaced; read again when the new copy is not made).

    For the code of the plugin only (not the tools): ``server_filter`` copies what the filter of the layer keeps, asked
    of the server, instead of the whole area with the filter put back on the copy; ``counted`` says the caller counted
    the area already, under that filter: it is not counted a second time. ``geojson`` is a verified WFS response for
    the same extent, obtained by the acquisition tool.

    Raises:
        ValueError: An unknown layer, a layer that is no web service, a copy refused (terms of the server, nothing
            in the area, too old a QGIS) or failed; the message says why.
    """
    from ...adapters.qgis import stream_copy
    from ...core.agent import work_area as work_area_rules
    action = (action or 'copy').strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"action is one of {', '.join(ACTIONS)}")
    found = resolve_layer(layer)
    if found is None:
        raise ValueError(f"layer {layer!r} not found")
    if action != 'copy' and ((extent_wkt or '').strip() or area):
        # 2026-11-29: a model that wanted other tiles of a layer was refused this and added the layer eight times.
        raise ValueError(f"area and extent_wkt are for action copy: action {action} keeps the area of the copy. To copy another "
                         f"area of '{found.name()}', call local_copy with action back (it reads its service again), "
                         "then action copy with the new area: one layer holds one area, never add the layer "
                         "again to copy it by pieces")
    actions = _actions()
    if action == 'back':
        try:
            # A file of the agent stays until its project closes: the undo of this very step reads it again. Not the
            # image of a web map: undone, it opens by its source alone, without the record that leads to its service.
            from ..agent import data_store
            record = stream_copy.record_of(found)
            kept = record is not None and record.kind == 'features' and data_store.is_managed(record.path)
            notes = stream_copy.leave_copy(found) if kept else stream_copy.switch_to_stream(found)
        except RuntimeError as exc:
            raise ValueError(str(exc)) from None
        actions._changed(found.id())
        return _answer(found, None, notes)
    busy = busy_reason()
    if busy:
        raise ValueError(busy)
    previous = None
    before = found.subsetString() if hasattr(found, 'subsetString') else ''
    if action == 'again':
        if not stream_copy.is_local_copy(found):
            raise ValueError(f"'{found.name()}' does not read a local copy: call local_copy with action copy")
        try:
            # The new copy goes where the one it replaces is. A copy the user made from the dock is kept next to
            # the project: sent to the temporary files of QGIS, it was gone with them once QGIS closed, the
            # durable one deleted as "replaced" (audit of 2026-11-30).
            from ..agent import data_store
            record = stream_copy.record_of(found)
            plan, previous = stream_copy.recopy_plan(
                found, in_memory=record is None or data_store.is_managed(record.path))
        except RuntimeError as exc:
            raise ValueError(str(exc)) from None
        actions._changed(found.id())
        if (not plan.refusal and plan.kind == 'features' and previous is not None
                and previous.features > plan.limits.auto_features
                and plan.limits.chat_max_features > plan.limits.auto_features):
            # 2026-11-30: a copy made in pieces is made in pieces again (one read would stop at the bound of the chat).
            try:
                _count_before_copying(found, plan)
            except ValueError:
                from ..agent import data_store
                data_store.discard(plan.path)
                stream_copy.back_to(found, previous)
                actions._changed(found.id())
                raise
    elif stream_copy.is_local_copy(found):
        raise ValueError(f"'{found.name()}' already reads its local copy: call local_copy with action again to copy "
                         "the same area anew, or back to read its service")
    else:
        plan = plan_for(found, extent_wkt, crs, area, server_filter)
        if not plan.refusal and not counted:
            try:
                _count_before_copying(found, plan)  # a copy again is counted only when it was made in pieces
            except ValueError as exc:
                from ..agent import data_store
                data_store.discard(plan.path)  # the folder the plan reserved, for a copy that is not made
                if not (isinstance(exc, _TooMany) and _moved_on_its_service(found, plan)):
                    raise
                # 2026-12-25: refused, the layer stayed on the area it had, and nothing could take it out of there:
                # not clear_filters, which keeps that area, nor a second layer.
                actions._changed(found.id())
                return _answer(found, None, (str(exc), work_area_rules.MOVED_ON_SERVICE), area=plan.area_words)
    if plan.refusal:
        raise ValueError(plan.refusal)
    if geojson is not None:
        try:
            from ...filtermate_core.domain.source_capability import extent_expression
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import extent_expression

        plan.geojson = geojson
        rect = plan.area
        plan.subset = extent_expression(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()) or ''
        plan.work_area = plan.subset
    from dataclasses import replace
    from qgis.PyQt.QtCore import QEventLoop, QTimer
    # 2026-11-29 (audit P7): the chat waits for its service the time the chat allows, not the 600 s of the dock (two
    # copies of 600 s, one of 1,117 s in a day), and Stop hands the hand back at once. A copy in pieces: that time for
    # each piece it needs, never more than the bound of the dock (2026-11-30).
    try:
        from ...filtermate_core.domain import stream_copy as copy_rules
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain import stream_copy as copy_rules
    chat = (copy_rules.pieces_seconds(plan.pieces_total, plan.limits.auto_features, plan.limits.chat_seconds,
                                      plan.limits.timeout_seconds) if plan.pieces_total else plan.limits.chat_seconds)
    plan.limits = replace(plan.limits, timeout_seconds=min(plan.limits.timeout_seconds, chat))
    bound = plan.limits.timeout_seconds
    done = []
    state = {'stopped_at': None, 'why': ''}
    with running('local_copy'):
        refusal = actions.copy(found, confirm=False, plan=plan, on_done=done.append, restore=previous)
        if refusal:
            raise ValueError(refusal)
        found_id = found.id()
        task = actions._tasks.get(found_id)
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(100)
        started = time.monotonic()

        def stop(why: str) -> None:
            if state['stopped_at'] is None:
                state['stopped_at'], state['why'] = time.monotonic(), why
                _cancel(task)

        def tick() -> None:
            # Its end, or the plugin stopped meanwhile (its copies cancelled without a word: no end to wait for).
            if done or found_id not in actions._tasks or _get() is not actions:
                loop.quit()
                return
            now = time.monotonic()
            # The read stops by itself at ``bound``; the rest is for what a service does not hand back (a reply that
            # never ends): the task is cancelled, and the hand given back a moment later, whatever it does.
            if state['stopped_at'] is None and now - started > bound + _OVERTIME_SECONDS:
                stop(f"it took more than {bound:.0f} s")
            if state['stopped_at'] is not None and now - state['stopped_at'] > _GRACE_SECONDS:
                loop.quit()

        timer.timeout.connect(tick)
        forget = on_abort(lambda: stop('canceled'))
        try:
            timer.start()
            if not done:
                loop.exec()
        finally:
            timer.stop()
            forget()
    ended = done[0] if done else None
    try:
        name = found.name()
    except RuntimeError:  # removed meanwhile (the project closed)
        raise ValueError(f"{layer!r} was removed during its copy") from None
    if (ended is None or ended.result.record is None) and state['stopped_at'] is not None:
        # A task that has not ended winds down by itself (its file is removed when it ends): the layer is not changed.
        advice = ("" if state['why'] == 'canceled'
                  else ". Nothing was changed: copy a smaller area, or filter the layer first")
        raise ValueError(f"'{name}' was not copied: {state['why']}{advice}")
    if ended is None or ended.result.record is None:
        raise ValueError(f"'{name}' was not copied: {_why_not_copied(ended)}")
    record = stream_copy.record_of(found)
    if record is None:
        raise ValueError(f"'{name}' was copied to {os.path.basename(ended.plan.path)} but does not read it")
    if record.kind == 'features' and not record.complete and previous is None:
        # 2026-11-29: a copy that stopped at its bound was kept, said "not complete" in a field the model did not read, and
        # analysed as if it held everything. The layer reads its service again; the copy is not kept. (A copy again keeps
        # what it made: the previous one is gone by then, and "not complete" is said in the answer.)
        try:
            stream_copy.switch_to_stream(found)
        except RuntimeError as exc:
            raise ValueError(f"'{name}' was copied only partly and could not go back to its service: {exc}") from None
        refused = ''
        if geojson is None and getattr(plan, 'work_area', '') and found.subsetString() != before:
            # Nothing was kept: not the area of that copy either.
            if not found.setSubsetString(before):
                refused = " Its service did not take back the filter it had: the layer is cut to the area of that copy."
        actions._changed(found.id())
        raise ValueError(_not_kept(name, '; '.join(record.notes) or 'the service stopped answering') + refused)
    pieces = getattr(ended, 'pieces', 0)
    notes = ((f"The server counted {plan.pieces_total:,} features in the area, more than {plan.limits.auto_features:,}: "
              f"they were copied in {pieces} pieces into one file, each feature once.",) if pieces else ())
    if getattr(plan, 'work_area', ''):
        from ...adapters.qgis.work_area_cut import remember_cut
        remember_cut(found, plan.work_area)  # the area of the copy is the one its service comes back with
        notes += (work_area_rules.MOVED,) if geojson is None else ()
    return _answer(found, record, notes, area=getattr(plan, 'area_words', ''))


def _moved_on_its_service(layer, plan) -> bool:
    """The layer cut to the area asked, on its service, when that area took the place of the work area it was cut to.

    Another area, never a larger one around it: the map zoomed out to a country would open the layer on all of it."""
    if not getattr(plan, 'work_area', ''):
        return False
    from qgis.core import QgsRectangle
    from ...adapters.qgis.work_area_cut import kept_cut
    try:
        from ...filtermate_core.domain.source_capability import split_extent_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import split_extent_subset
    bounds = split_extent_subset(kept_cut(layer))[1]
    if bounds is None or plan.area.contains(QgsRectangle(*bounds)):
        return False
    from .project_control import _cut_layer_to_rect
    return _cut_layer_to_rect(layer, plan.area)


def _count_before_copying(layer, plan) -> None:
    """Ask the server how many features it holds in the area of a copy of features; refuse over the limit of the chat.

    2026-11-29: a metropolis of buildings was copied for 605 s, "not complete", then cut in eight layers by the model. The
    count is one small request (resultType=hits): few features are copied in one read, more in pieces
    (``plan.pieces_total``, 2026-11-30), too many never. A server that does not count is not blocked: the copy is bounded
    in time anyway.

    Raises:
        ValueError: The server holds more features in the area than the chat copies (see ``_too_many``).
    """
    if plan.kind != 'features' or plan.area is None:
        return
    from ...adapters.qgis import service_area
    try:
        from ...filtermate_core.domain import stream_copy as copy_rules
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain import stream_copy as copy_rules
    # What the copy reads: the whole area, or what the filter of the layer keeps when the server applies it.
    counted = service_area.count(layer, plan.area, filtered=plan.server_filter)
    if counted.reason == 'canceled':  # Stop while the server was asked: nothing is copied
        raise ValueError(f"'{layer.name()}' was not copied: canceled")
    if counted.reason.startswith('it took more than'):
        raise ValueError(f"'{layer.name()}' was not copied: the service did not say how many features it holds in the "
                         f"area ({counted.reason}). It is too slow or the area too large for a copy by the agent: give "
                         "a smaller extent_wkt, or filter the layer. Never add the layer again to copy it by pieces.")
    way = copy_rules.copy_in(counted.count, plan.limits.auto_features, plan.limits.chat_max_features)
    if way == copy_rules.TOO_MANY:
        raise _TooMany(_too_many(layer.name(), counted.count, plan.limits.chat_max_features,
                                 plan.limits.auto_features))
    plan.pieces_total = counted.count if way == copy_rules.PIECES else 0


def _get():
    from ...ui.controllers.stream_copy_actions import get
    return get()


def tell_changed(layer_id: str) -> None:
    """An undo made ``layer_id`` read its copy, or its service, again: the button of the dock and the marks follow."""
    actions = _get()
    if actions is not None:
        actions._changed(layer_id)


def _why_not_copied(ended) -> str:
    """Why the copy of ``ended`` was not made (None: the plugin stopped).

    Canceled is said in English, whoever canceled: project_control reads it, and the error of the task is in the language
    of QGIS. In French, an add that was stopped went on (2026-12-30).
    """
    if ended is None:
        return 'FilterMate stopped during the copy'
    return 'canceled' if ended.stopped else ended.result.error


def _cancel(task) -> None:
    try:
        if task is not None:
            task.cancel()
    except RuntimeError:  # deleted with its end
        pass
