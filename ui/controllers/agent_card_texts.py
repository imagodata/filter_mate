# -*- coding: utf-8 -*-
"""The words of the cards that ask the user before a tool runs (2026-11-29).

The user approves what the card says, so what it says must be true of this call, not of its tool: a file of the
computer is not "a remote source", a layer removed is undone with the turn (unless it lives in memory only), an export
says its folder and its format and whether a file is replaced, the arguments of a filter are words, never JSON, and
"Yes for this conversation" says what it covers.

No QGIS here but the translation function: the controller looks the layers and the folders up, this module words them.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent import undo_report as report
from ...core.agent.call_words import SEPARATOR, named_arguments, plain_number
from ...core.modules.page_state import DASHBOARD, MAP, NAMING, RELATIONS
from ...infrastructure.wording import labelled

# Where an address of add_layer leads.
LOCAL_FILE = "local"  # a file of this computer
ENABLED_SOURCE = "enabled"  # an https address on the host of a source the user enabled
OTHER_ADDRESS = "other"  # any other https address


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


_WHOLE = 10 ** 6  # an expression is approved on the card, to its end


def shorten(text: str, limit: int) -> str:
    """``text`` on one line, cut at ``limit`` characters with an ellipsis: what is not shown is told, not dropped."""
    flat = " ".join("".join(char if char.isprintable() else " " for char in str(text)).split())
    return flat if len(flat) <= limit else flat[:max(1, limit - 1)].rstrip() + "…"


# --- the arguments of a filter, in words ------------------------------------------------------------------------------

def readable(value: Any, yes: str = "Yes", no: str = "No") -> str:
    """Any value as a person reads it, never as JSON: a boolean as yes or no, a list with commas, an object as
    ``name: value; name: value``."""
    if isinstance(value, bool):
        return yes if value else no
    if isinstance(value, (int, float)):
        return plain_number(value)
    if isinstance(value, Mapping):
        return "; ".join(labelled(str(name).replace('_', ' '), readable(item, yes, no)) for name, item in value.items()
                         if item is not None and item != "" and item != [] and item != {})
    if isinstance(value, (list, tuple)):
        return ", ".join(readable(item, yes, no) for item in value)
    return str(value)


def _number(value: Any) -> Optional[str]:
    """A number as a person writes it (10 digits at most: 0.1 + 0.2 is 0.3); None for what is not a finite number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return f"{value:.10g}" if isinstance(value, float) else str(value)


def _bounds(label: str, low: Any, high: Any, unit: str = "") -> str:
    """``Slope from 5 to 15 %``, ``Slope ≤ 10 %``, ``Slope ≥ 30 %``; "" when no bound is a number."""
    first, last = _number(low), _number(high)
    if first is not None and last is not None:
        return _tr("{} from {} to {}").format(label, first + unit, last + unit)
    if first is not None:
        return _tr("{} ≥ {}").format(label, first + unit)
    if last is not None:
        return _tr("{} ≤ {}").format(label, last + unit)
    return ""


def _quantities() -> Mapping[str, tuple]:
    """What the bounds of a raster selection apply to: the label and the unit written after each bound."""
    return {"value": (_tr("Values"), ""), "slope_degrees": (_tr("Slope"), "°"),
            "slope_percent": (_tr("Slope"), " %"), "aspect": (_tr("Aspect"), "°"),
            "hillshade": (_tr("Hillshade"), ""), "roughness": (_tr("Roughness"), "")}


def _rest(rest: Mapping[str, Any], yes: str, no: str) -> List[str]:
    """What a selection holds that no case above knew, as ``name value``: nothing is left out, nothing is JSON."""
    parts = []
    for name, value in rest.items():
        if value is None or value == "" or value == [] or value == {}:
            continue
        parts.append(f"{str(name).replace('_', ' ')} {readable(value, yes, no)}")
    return parts


def raster_selection_words(selection: Any, yes: str = "Yes", no: str = "No") -> str:
    """The pixels a raster source keeps (the ``raster_selection`` of a cross filter), in words: ``Slope ≤ 10 %``,
    ``Aspect from 135° to 225°``, ``Pixel classes 1, 3, 5``, ``Raster calculator: "mnt@1" > 1200``."""
    if not isinstance(selection, Mapping):
        return readable(selection, yes, no)
    rest = dict(selection)
    mode = rest.pop("mode", None) or "range"
    band = rest.pop("band", None)
    derivative = rest.pop("derivative", None) or "value"
    low, high = rest.pop("minimum", None), rest.pop("maximum", None)
    classes, expression = rest.pop("classes", None), rest.pop("expression", None)
    segments, dock_objects = rest.pop("segments", None), rest.pop("dock_objects", None)
    parts: List[str] = []
    if dock_objects is True:
        parts.append(_tr("the objects drawn in the dock"))
    if isinstance(segments, (list, tuple)) and segments:
        parts.append(_tr("inside {} polygon(s)").format(len(segments)))
    if mode == "range":
        label, unit = _quantities().get(str(derivative)) or (str(derivative).replace("_", " ").capitalize(), "")
        text = _bounds(label, low, high, unit)
        if not text and low is None and high is None:
            if not parts:
                text = _tr("{} (no bound given)").format(label)
        elif not text:  # a bound that is no number
            text = f"{label} {readable([bound for bound in (low, high) if bound is not None])}"
        if text:
            parts.insert(0, text)
        # What the tool does not read in this mode (``classes``, ``expression``) is not shown as if it acted.
    elif mode == "classes":
        parts.insert(0, _tr("Pixel classes {}").format(readable(classes)) if classes else _tr("Pixel classes (none given)"))
    elif mode == "expression":
        parts.insert(0, _tr("Raster calculator: {}").format(shorten(expression or "", _WHOLE)))
    else:
        parts.insert(0, _tr("Selection mode {}").format(readable(mode)))
        for name, value in (("minimum", low), ("maximum", high), ("classes", classes), ("expression", expression)):
            if value not in (None, "", []):
                rest[name] = value
    if band not in (None, 1):
        parts.append(_tr("band {}").format(readable(band)))
    parts.extend(_rest(rest, yes, no))
    return SEPARATOR.join(part for part in parts if part)


def _asprs_names() -> Mapping[int, str]:
    return {1: _tr("Unclassified"), 2: _tr("Ground"), 3: _tr("Low vegetation"), 4: _tr("Medium vegetation"),
            5: _tr("High vegetation"), 6: _tr("Building"), 7: _tr("Low point (noise)"), 9: _tr("Water"),
            10: _tr("Rail"), 11: _tr("Road surface"), 17: _tr("Bridge deck"), 18: _tr("High noise")}


def point_cloud_words(criteria: Any, yes: str = "Yes", no: str = "No") -> str:
    """The points a point cloud keeps (``point_cloud_criteria`` or the ``criteria`` of ``point_cloud_filter``), in
    words: ``Classes 2 (Ground), 6 (Building) · Elevation (Z) ≥ 100``."""
    if not isinstance(criteria, Mapping):
        return readable(criteria, yes, no)
    rest = dict(criteria)
    classes = rest.pop("classes", None)
    z_min, z_max = rest.pop("z_min", None), rest.pop("z_max", None)
    low, high = rest.pop("intensity_min", None), rest.pop("intensity_max", None)
    returned, expression = rest.pop("return_number", None), rest.pop("expression", None)
    parts: List[str] = []
    if isinstance(classes, (list, tuple)) and classes:
        names = _asprs_names()
        parts.append(_tr("Classes {}").format(", ".join(
            f"{code} ({names[code]})" if isinstance(code, int) and not isinstance(code, bool) and code in names
            else readable(code)
            for code in classes)))
    elif classes:
        rest["classes"] = classes
    for label, first, last in ((_tr("Elevation (Z)"), z_min, z_max), (_tr("Intensity"), low, high)):
        text = _bounds(label, first, last)
        if text:
            parts.append(text)
        elif first is not None or last is not None:
            parts.append(f"{label} {readable([bound for bound in (first, last) if bound is not None])}")
    if returned is not None:
        parts.append(_tr("Return number {}").format(readable(returned)))
    if expression:
        parts.append(_tr("Expression: {}").format(shorten(expression, _WHOLE)))
    parts.extend(_rest(rest, yes, no))
    return SEPARATOR.join(part for part in parts if part)


def coverage_words(value: Any, yes: str = "Yes", no: str = "No") -> str:
    """The share of a polygon target that must lie inside the source (``coverage_min``)."""
    shown = _number(value)
    return _tr("at least {} % of the area of the feature").format(shown) if shown is not None \
        else f"{_tr('coverage')} {readable(value, yes, no)}"


def masked_source_words() -> str:
    """``filter_source`` of a raster source: its pixels outside the selection are masked."""
    return _tr("the source is masked outside the selection")


# --- the page of the dashboard and the margin of a panel (set_module) ----------------------------------------------------

def _panels_tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)  # as the window of the panels says it


def page_named(dashboard: Any) -> List[str]:
    """The page a call shows again, forgets, renames or keeps under a name, for the title of its step: ``Dashboard``,
    ``Kept: Meeting``; nothing when it names none."""
    if not isinstance(dashboard, Mapping):
        return []
    said = {"use": _tr("Shown: {}"), "forget": labelled(_tr("Forget"), "{}"), "save": _tr("Kept: {}")}
    parts: List[str] = []
    for key in NAMING:
        name = dashboard.get(key)
        if key == "rename" and isinstance(name, Mapping):
            parts.extend(_tr("{} renamed {}").format(shorten(old, 40), shorten(readable(new), 40)) for old, new in name.items())
        elif name is not None:
            parts.append(said.get(key, "{}").format(shorten(readable(name), 40)))
    return [_panels_tr("Dashboard"), *parts] if parts else []


def dashboard_words(dashboard: Mapping, yes: str = "Yes", no: str = "No") -> str:
    """What else a call sets of that page: the panel sent there or brought back, the map, the tab shown, the tiles."""
    rest = {name: value for name, value in dashboard.items() if name not in NAMING}  # the title says them
    tabs = {DASHBOARD: _panels_tr("Dashboard"), RELATIONS: _panels_tr("Relations")}
    parts: List[str] = []
    if isinstance(rest.get("on"), bool):
        parts.append(yes if rest.pop("on") else _panels_tr("Bring back to the dock"))
    if isinstance(rest.get(MAP), bool):
        parts.append((_tr("Shown: {}") if rest.pop(MAP) else _tr("Hidden: {}")).format(_panels_tr("Map")))
    if rest.get("show") in tuple(tabs):
        parts.append(_tr("Shown: {}").format(tabs[rest.pop("show")]))
    if isinstance(rest.get("tiles"), Mapping):
        parts.extend("{} ({})".format(_panels_tr("Map") if name == MAP else name, ", ".join(
            f"{part} {readable(number, yes, no)}" for part, number in cell.items())
            if isinstance(cell, Mapping) else readable(cell, yes, no)) for name, cell in rest.pop("tiles").items())
    parts.extend(_rest(rest, yes, no))
    return labelled(_panels_tr("Dashboard"), ", ".join(parts)) if parts else ""


def margin_words(margin: Mapping, yes: str = "Yes", no: str = "No") -> str:
    """The buttons beside a panel a call shows and hides; none named: its choice is forgotten, which is said too."""
    from .panel_actions import _tool_word  # the names of the menu of the margin

    def named(shown: bool) -> str:
        return ", ".join(_tool_word(str(name)) for name, on in margin.items() if on is shown)

    parts = [words.format(names) for words, names in ((_tr("Shown: {}"), named(True)), (_tr("Hidden: {}"), named(False)))
             if names]
    parts.extend(_rest({name: on for name, on in margin.items() if not isinstance(on, bool)}, yes, no))
    return labelled(QCoreApplication.translate("DockChrome", "Buttons of this panel"), ", ".join(parts) or (
        QCoreApplication.translate("DockChrome", "As for every panel of its layers")))


# --- add_layer ----------------------------------------------------------------------------------------------------------

def add_layer_body(kind: str, shown: str) -> str:
    """The question of ``add_layer``; ``shown``: the path of the file, or the host and address."""
    if kind == LOCAL_FILE:
        return _tr("The agent wants to add this file of your computer to the project:\n{}\n\nThe agent can then read "
                   "what it holds, and what it reads can be sent to FilterMate Cloud. Do you agree?").format(shown)
    if kind == ENABLED_SOURCE:
        return _tr("The agent wants to add this layer to the project, from the server of a source you enabled:\n{}\n\n"
                   "QGIS reads it from that server, and what the layer holds can be sent to FilterMate Cloud. Do you "
                   "agree?").format(shown)
    return _tr("The agent wants to add this layer to the project, from an address that is none of your enabled "
               "sources:\n{}\n\nQGIS reads it from that server, and what the layer holds can be sent to FilterMate "
               "Cloud. Do you agree?").format(shown)


def unknown_site_body(site: str, shown: str) -> str:
    """The question of Auto before an address goes to a site for the first time; ``shown``: the address, whole."""
    return _tr("The agent wants to add a layer from {}, a site that none of your sources or layers come from:\n{}\n\n"
               "The whole address is sent to that site, and it can hold data of your project. What the layer holds can "
               "be sent to FilterMate Cloud. The agent asks once for each site. Do you agree?").format(site, shown)


def redirected_site_body(site: str, shown: str) -> str:
    """The same question when the address asked for, ``shown``, was seen to lead to another site."""
    return _tr("The address of this layer leads to {}, a site that none of your sources or layers come from:\n{}\n\n"
               "The request goes to that site. What the layer holds can be sent to FilterMate Cloud. The agent asks "
               "once for each site. Do you agree?").format(site, shown)


def add_layer_undo(kind: str) -> str:
    """How reversible ``add_layer`` is: a file only joins the project; an address is also a request that went out."""
    if kind == LOCAL_FILE:
        return _tr("↩ Undoable: Undo this turn takes it back.")
    if kind == ENABLED_SOURCE:
        return network_undo()
    return _tr("⚠ Not one of your sources: the request reaches that server, and Undo cannot take it back.")


def network_undo() -> str:
    """How reversible a layer read from a server is: Undo removes the layer, not the request."""
    return _tr("↩ Undo this turn removes the layer; the request to the server cannot be taken back.")


# --- undo and redo ------------------------------------------------------------------------------------------------------

def left_as_is(left: Sequence[str], undo: Optional[bool] = None) -> str:
    """What an undo (``undo``), a redo (False) or a go-back (None) left as it is and why (``core/agent/undo_report.py``),
    after the words that tell what it did; "" when it left nothing. What may be put back another time says how: the other
    way makes the turn the next one again. (A protected layer is left by the undo of the agent alone, which tells the
    model.)"""
    kept: Dict[str, List[str]] = {}
    for name in left:
        kept.setdefault(report.why(name) or report.FAILED, []).append(name)

    def said(*texts) -> List[str]:
        return [text.format(", ".join(kept[why])) for why, text in texts if why in kept]
    parts = said((report.CHANGED, _tr("Changed since, left as is: {}.")),
                 (report.SAVED, _tr("Left as is, edits were saved in them since: {}.")),
                 (report.UNEDITED, _tr("Their edits cannot be applied again: {}.")),
                 (report.GONE, _tr("Could not be put back, the file of their local copy is gone: {}.")),
                 (report.REPLACED, _tr("Could not be put back, a newer local copy replaced the one they read: {}.")),
                 (report.BARE, _tr("Shown without their filter, their source refused it: {}. Filter them again.")),
                 (report.REFUSED, _tr("Could not be put back, their source refused the filter: {}.")),
                 (report.UNOPENED, _tr("Could not be put back, their source did not open: {}.")),
                 (report.FAILED, _tr("Could not be put back: {}.")))
    if undo is not None and report.RETRIED & set(kept):
        parts.append(_tr("Redo, then Undo tries again.") if undo else _tr("Undo, then Redo tries again."))
    parts += said((report.EDITING, _tr("Being edited: {}. Save or discard the edits, then try again.")),
                  (report.MEMORY, _tr("Held in memory only, lost for good: {}")),
                  (report.UNSAVED, _tr("Not removed, they have unsaved edits: {}")))
    return "".join(" " + part for part in parts)


# --- remove_layers ------------------------------------------------------------------------------------------------------

def remove_layers_body(layers: str, memory: Sequence[str] = (), unsaved: Sequence[str] = ()) -> str:
    """The question of ``remove_layers``: the layers, and what is lost beyond the layer itself. A layer with unsaved
    edits is not removed (the tool refuses it: undoing would not bring its edit buffer back)."""
    text = _tr("The agent wants to remove these layers from the project:\n{}").format(layers)
    if memory:
        text += "\n\n" + _tr("Held in memory only, lost for good: {}").format(", ".join(shorten(name, 80) for name in memory))
    if unsaved:
        text += "\n\n" + _tr("Not removed, they have unsaved edits: {}").format(
            ", ".join(shorten(name, 80) for name in unsaved))
    return text + "\n\n" + _tr("Do you agree?")


def remove_layers_undo(memory: Sequence[str], total: int) -> str:
    """What Undo gives back of the layers removed: all but those that live in memory only."""
    if not memory:
        return _tr("↩ Undoable: Undo this turn brings them back, with their style and filter. Their data files are not "
                   "deleted.")
    if len(memory) >= total:
        return _tr("⚠ Undo cannot bring them back: their data lives in memory only.")
    return _tr("⚠ Undo brings back the other layers, not {}: their data lives in memory only.").format(
        ", ".join(shorten(name, 60) for name in memory))


# --- exports ------------------------------------------------------------------------------------------------------------

def export_folder_text(folder: Optional[str], subfolder: str) -> str:
    """Where an export writes: the folder, or the sub-folder below the export folder that is asked for next."""
    if folder:
        return folder
    return _tr("{}, inside the export folder you choose next").format(shorten(subfolder, 100))


def export_layers_body(layers: str, folder: str, formats: str, replaced: str) -> str:
    return _tr("The agent wants to export these layers to files:\n{}\n\nFolder: {}\nFormat: {}\n{}\n\nDo you "
               "agree?").format(layers, folder, formats, replaced)


def export_format_words(vector: Optional[str], raster: Optional[str], cloud: Optional[str], package: str = "",
                        single: str = "", styles: str = "") -> str:
    """The format of each kind of layer exported, and how the files are packed."""
    parts = []
    if vector:
        parts.append(_tr("{} for vector layers").format(vector))
    if raster:
        parts.append(_tr("{} for rasters").format(raster))
    if cloud:
        parts.append(_tr("{} for point clouds").format(cloud))
    if single:
        parts.append(_tr("all vector layers together in {}.gpkg").format(single))
    if package:
        parts.append(_tr("packed in {}.zip").format(package))
    if styles and styles != "none":
        parts.append(_tr("with a {} style file for each layer").format(styles))
    return ", ".join(parts)


def replaced_words(existing: Sequence[str], predicted: bool, zipped: bool) -> str:
    """Whether the export replaces a file: the files it will replace when they can be told, else the rule."""
    if zipped:
        return _tr("The zip replaces nothing: a number is added to its name when it exists.")
    if not predicted:  # the names could not be told exactly: the rule, not a list that may be incomplete
        return _tr("A file of the same name already in this folder is replaced.")
    if existing:
        return _tr("These files are replaced: {}").format(", ".join(existing))
    return _tr("No file of this folder is replaced.")


def export_undo() -> str:
    return _tr("⚠ Writes files: Undo this turn does not delete them.")


def export_layout_body(name: str, file_format: str, folder: str, atlas: bool) -> str:
    rule = _tr("A file already there is kept: the new one takes another name (…_2).")
    if atlas:
        rule = _tr("Its atlas pages are written in a new sub-folder of this folder.")
    return _tr("The agent wants to export the layout {} as a {} file, into:\n{}\n\n{}\nDo you agree?").format(
        shorten(name, 100), file_format, folder, rule)


def export_layout_undo() -> str:
    return _tr("⚠ Writes a file: Undo this turn does not delete it.")


# --- other cards --------------------------------------------------------------------------------------------------------

def matching_features(count: int) -> str:
    return _tr("Matching features: {}").format(f"{count:,}".replace(",", " "))


def connector_undo() -> str:
    return _tr("⚠ Acts outside QGIS: Undo this turn does not reach it.")


def connector_arguments(arguments: Any, yes: str = "Yes", no: str = "No", limit: int = 500) -> str:
    """The arguments of an action of a connector, in words (``name value · name value``), cut with an ellipsis."""
    if not isinstance(arguments, Mapping):
        return shorten(readable(arguments, yes, no), limit)
    # A value that holds the separator, or a structure, keeps the marks of JSON: it cannot pass for two arguments.
    return shorten(SEPARATOR.join(named_arguments(arguments, (), yes, no)), limit)


# --- what "Yes for this conversation" covers -----------------------------------------------------------------------------

def scope_line(scope: str) -> str:
    """The sentence under the buttons, naming ``scope`` and when it ends."""
    return _tr("Yes for this conversation covers {}, until a new conversation, another project or another "
               "mode.").format(scope)


def scope_of(key: str, name: str, label: str = "") -> str:
    """What a grant covers, from its key (``core.agent.permissions.grant_key``): ``add_layer@local``,
    ``add_layer@<host>``, ``delete_features@<layer>`` or the name of a tool."""
    tool, _, target = key.partition("@")
    if tool == "add_layer":
        if target == "local":
            return _tr("every file of this computer that the agent adds to the project")
        return _tr("every layer the agent adds from {}").format(shorten(target, 80))
    if tool == "delete_features":
        return _tr("the deletion of features in the layer {}").format(shorten(target, 100))
    if tool == "remove_layers":
        return _tr("the removal of any layer from the project")
    if tool == "export_layers":
        return _tr("the export of any layer to files, in any sub-folder and format")
    if tool == "export_layout":
        return _tr("the export of any layout to files")
    return _tr("every later call of the tool {}").format(shorten(label or name, 100))


# --- the answers beyond Yes: what each covers, written on the card -------------------------------------------------------

def more_label() -> str:
    return _tr("Yes, and…")


def option_title(answer: str) -> str:
    """The name of an option of "Yes, and…" (``answer``: rest, conversation or always)."""
    if answer == "rest":
        return _tr("Allow the rest of this request")
    if answer == "conversation":
        return _tr("Allow for this conversation")
    return _tr("Never ask again")


def option_note(answer: str, scope: str, bound: bool = False) -> str:
    """What an option covers, in a sentence. ``scope``: the noun phrase of ``scope_of`` for this call; ``bound``: the
    tool is allowed by what it reaches (an address, a layer), so "the rest" covers that and not another one."""
    if answer == "rest":
        if bound:
            return _tr("Yes to {}, and to every other question of this request that can be allowed, except another "
                       "address or layer. The next request asks again.").format(scope)
        return _tr("Yes to every other question of this request that can be allowed: not code, settings or "
                   "connectors. The next request asks again.")
    if answer == "conversation":
        return scope_line(scope)
    return _tr("Yes to {} in every conversation. Written in the settings, tab Permissions: remove it there.").format(scope)


def result_words() -> dict:
    """What a card says once answered (``ConfirmCard._RESULT_WORDS``)."""
    return {"allowed": _tr("Allowed"), "allowed_rest": _tr("Allowed for the rest of this request"),
            "allowed_always": _tr("Allowed for this conversation"),
            "allowed_standing": _tr("Allowed, and never asked again"), "refused": _tr("Refused")}


def lines(parts: Iterable[str]) -> str:
    return "\n".join(part for part in parts if part)
