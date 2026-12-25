# -*- coding: utf-8 -*-
"""Why a call of the agent is certain to fail, told before the user is asked about it (2026-11-29).

A card was put in the thread before a check the tool makes anyway: a layout that is not in the project, a sub-folder no
export accepts (``../evil``), a deletion that matches no feature, an address ``add_layer`` refuses, a removal of layers
that are not there. The user said yes, then read the error. ``ToolExecutor`` asks this module first (its ``checks``):
a call that fails for sure is never asked, and its answer is the reason, as the tool would have said it.

Read only, on the main thread. Anything that cannot be told without running the call, or that may pass by itself (FilterMate
busy), is left to the tool: the answer is "".
"""
from __future__ import annotations

import logging
import os
from typing import Any, Callable, Mapping, Optional, Tuple

logger = logging.getLogger("FilterMate.agent")


class CallChecks:
    """``checks(call) -> reason or ""``; ``allow_remote``: whether add_layer may read an https address at all (an
    open data source is enabled), as the handler of the chat is built."""

    def __init__(self, allow_remote: Callable[[], bool], export_root: Callable[[], Optional[Any]],
                 catalogue_sources: Optional[Tuple[Mapping[str, str], str]] = None) -> None:
        self._allow_remote = allow_remote
        self._export_root = export_root  # the folder the user chose, None when none (nothing is asked here)
        self._catalogue_sources = catalogue_sources or ({}, "")

    def __call__(self, call) -> str:
        arguments = call.arguments if isinstance(call.arguments, dict) else {}
        check = {"export_layout": self._export_layout, "export_layers": self._export_layers,
                 "delete_features": self._delete_features, "add_layer": self._add_layer,
                 "remove_layers": self._remove_layers}.get(call.name)
        if check is not None and (problem := check(arguments)):
            return problem
        if call.name in ("add_layer", "add_service_layer") and arguments.get("fallback_from") is not None:
            from .card_facts import catalogue_replacement_facts
            try:
                catalogue_replacement_facts(call.name, arguments, *self._catalogue_sources)
            except ValueError as exc:
                return str(exc)
        return ""

    @staticmethod
    def _subfolder(arguments, default: str) -> str:
        from ...filtermate_api.export_root import valid_subfolder
        subfolder = arguments.get("subfolder")
        subfolder = default if subfolder is None else subfolder
        return "" if valid_subfolder(str(subfolder)) else "Invalid subfolder."

    def _export_layout(self, arguments) -> str:
        from ...adapters.public_api.layouts import _layout
        problem = self._subfolder(arguments, "layouts")
        if problem:
            return problem
        try:
            _layout(arguments.get("name"))
        except ValueError as exc:
            return str(exc)
        return ""

    def _export_layers(self, arguments) -> str:
        problem = self._subfolder(arguments, "export")
        if problem:
            return problem
        from ...adapters.public_api.operations import resolve_layer
        references = [reference for reference in (arguments.get("layers") or []) if isinstance(reference, str)]
        if references and all(resolve_layer(reference) is None for reference in references):
            return "None of these layers is in the project: nothing to export."
        return ""

    def _delete_features(self, arguments) -> str:
        from ...adapters.public_api.operations import busy_reason
        from ...adapters.public_api.feature_edits import count_to_delete
        if busy_reason():  # may pass by itself: the tool says so if it is still the case
            return ""
        layer = str(arguments.get("layer") or "")
        try:
            count = count_to_delete(layer, str(arguments.get("expression") or ""), bool(arguments.get("selected_only")))
        except ValueError as exc:
            return str(exc)
        if count == 0:
            from .layer_names import shown
            return f"No feature of '{shown(layer)}' matches: nothing to delete."
        from . import card_facts
        card_facts.remember_count(arguments, count)  # the card says it without counting again
        return ""

    def _add_layer(self, arguments) -> str:
        from ...core.agent.open_data import source_problem
        source = str(arguments.get("source") or "")
        problem = source_problem(source, bool(self._allow_remote()))
        if problem:
            return f"This layer cannot be added: {problem}."
        if source.lower().startswith("https://"):
            return ""
        path = source.split("|", 1)[0]
        if os.path.isabs(path):  # a file of the computer: it exists or it does not
            return "" if os.path.isfile(path) else "This layer cannot be added: this file does not exist."
        root = self._export_root()
        if root is None:  # a name below the export folder, which is not chosen yet: the tool answers
            return ""
        from ...filtermate_api.export_root import ExportRootError, resolve_exported_file
        try:
            resolve_exported_file(root, source)
        except ExportRootError:
            return "The export folder is not available."
        except ValueError as exc:
            return f"This layer cannot be added: {exc}."
        return ""

    def _remove_layers(self, arguments) -> str:
        from qgis.core import QgsVectorLayer
        from ...adapters.public_api.operations import resolve_layer
        references = [reference for reference in (arguments.get("layers") or []) if isinstance(reference, str)]
        if not references:
            return ""
        reasons = {}
        for reference in references:
            layer = resolve_layer(reference)
            if layer is None:
                reasons[reference] = "layer not found"
            elif isinstance(layer, QgsVectorLayer) and layer.isEditable() and layer.isModified():
                reasons[layer.name()] = "has unsaved edits: the user saves or drops them in QGIS first"
            else:
                return ""  # one at least is removed: asked
        return "Nothing is removed: " + "; ".join(f"{name}: {why}" for name, why in reasons.items()) + "."
