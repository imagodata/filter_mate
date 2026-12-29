# -*- coding: utf-8 -*-
"""What a turn of the agent changes beside the filters: layers added or removed, selections, visibility.

Kept as plain tuples in the operation of the turn, so undo and redo reach them with the filters:

* ``("added", layer_id, definition, place, name)`` and ``("removed", layer_id, definition, place, name)``:
  ``definition`` is the layer definition (QLR) text, ``place`` the names of its groups from the root and its index;
* ``("selection", layer_id, before, after)``: selected feature ids;
* ``("visibility", layer_id, before, after)``: checked in the layer tree or not;
* ``("style", layer_id, before, after, name)``: the symbology, labels and rendering of the layer, as XML;
* ``("local_copy", layer_id, before, after, name)``: what a vector layer of a web service reads (its service or its local
  copy), with the work area kept with it and its filter (``adapters/qgis/stream_copy.what_it_reads``, as JSON), around the
  local_copy of the turn: its snapshots hold its filter alone. Put back with the filters, by the checkpoint
  (``TurnCheckpoint._apply``): the source and its filter go together; :func:`apply_effects` passes it over;
* ``("notes", "", before, after)``: the notes of the agent kept in the project (lists of texts);
* ``("join", layer_id, spec, "", name)``: a join the turn added to a layer (``fields_joins.join_specs``);
  ``("join", layer_id, spec, "removed", name)``: a join QGIS took away from a layer when the turn removed the layer it
  joined (undone, it comes back once that layer is back);
* ``("relation", "", xml, "", name)``: a relation of the project QGIS took away when the turn removed one of its
  layers, or the turn removed (relations), as XML (undone, it comes back once both layers are back);
  ``("relation", "", xml, "added", name)``: a relation the turn added (undone, it goes; applied again, it comes back);
* ``("form", layer_id, before, after, name)``: the attribute form of a vector layer (aliases, widgets, constraints,
  default values, fields read only: set_form), as the XML of its style categories Fields and Forms;
* ``("tree", "", before, after)``: where each layer is in the layer tree and the groups, checked or not (JSON);
* ``("layer_name", layer_id, before, after)``: the name of a layer;
* ``("bookmarks", "", before, after)``: the spatial bookmarks of the project, as XML;
* ``("themes", "", before, after)``: the map themes of the project, as XML;
* ``("current_style", layer_id, before, after)``: the style of its style manager a layer has on (a theme sets it);
* ``("widgets", "", before, after)``: the widgets of the dashboard of AGENT a turn changed, until 2026-12-13: they are
  rows of a custom panel since (``adapters/modules/dashboard.py``), and such an effect recorded before is passed over,
  neither done nor left (the rest of its turn is undone as it was);
* ``("modules", "", before, after)``: the custom panels of the project (``core/modules/model.py``), as JSON, a turn
  that made, changed or removed one or a widget of one (``MODULE_TOOLS``), one more where the user made something of
  them between two of its calls (``core/modules/turn_panels.py``). Undone, all at once, each panel the turn changed goes
  back to what it was, unless the user made something of it, during the turn or since: then it stays as it is, and so
  does one a widget went to or came from (a split). Done again, they are as the Undo found them;
* ``("tabs", "", before, after)``: the order of the tabs of the dock (``LayoutEditor.tab_order``, as JSON), around the
  calls of such a turn that changed it (one more where the user moved some between two calls): it is kept beside the
  panels, and a panel that comes back came last. Applied after the panels, the tabs the user moved since left where they
  are;
* ``("rows", "", before, after, panel)``: the widgets shown in a panel, in their order (``LayoutEditor.row_lines``, as
  JSON), around the calls of such a turn that moved some (set_widget, create_widget with a position), removed one, or
  removed the panel (``after`` empty: it comes back with its widgets where a session or an earlier turn had put
  them): their place is kept by the layout of the dock, as the one a session gives, beside the order of the rows of
  the panel in the project, which the panels' effect gives back. Applied after the panels and their tabs, and only
  while they stand as the turn left them: moved by the user since, or in a panel left as the user has it, they stay
  and it is said (``LayoutEditor.rows_back``). A widget made after the others is the panels' effect alone;
* ``("dashboard", "", before, after)``: where the panels are (the dock, a panel of QGIS, the page of the panels window),
  how that window shows its own (columns or the page, its tiles, its map, its tab in view) and the pages kept under a
  name (``adapters/agent/dashboard_page.state``, as JSON), around the calls of such a turn that changed it: set_module
  with ``dashboard``, a panel or a widget removed from the page, a split. Applied once, after the panels, their tabs and
  their widgets, from what it was before them (they are read again, and the page with them): what still stands as the
  turn left it goes back, what the user moved since stays and is named (``core/modules/page_state.taken_back``). A panel
  back in the dock is folded there: the section open then stays, unless the panels are read again (``_panels_back``).
  Empty when a call that set the page could not be read before or after: its page is named among what is left;
* ``("direct", "", before, after)``: « Filter directly » of the dock (``adapters/modules/store.direct``), on or off, a
  turn whose create_module or set_module asked it (``auto``): one option for every panel, kept beside them in the
  project. Applied after the panels, undone or again (the option writes them too), once for several steps, only while
  it is as the turn left it, and without a pass in the middle of the undo; the panels are compared without the ``auto``
  the option writes on each of them;
* ``("favorite", "", data, "", name)``: a favorite the turn made (save_favorite), as the dict of its fields: undone, it
  goes (unless changed since); applied again, it comes back with its id;
* ``("recipes", "", before, after)``: the recipes kept in the project (``core/agent/recipes.py``), as JSON;
* ``("edits", layer_id, before, after, name, opened)``: the index of the undo stack of a layer being edited, before
  and after the commands of the turn (``adapters/public_api/feature_edits.py``); ``opened``: the layer was not being
  edited before them (the turn put it in editing mode, and undoing the turn takes it out: ``_closable``);
* ``("layout", "", xml, "", name)``: a print layout the turn added to the project;
* ``("layout_state", "", before, after, name)``: a print layout of the project the turn changed (its atlas, its items), as
  its XML before and after; a layout the turn made is the effect "layout" alone;
* ``("layout_item", "", xml, uuid, layout name)``: a chart the turn put in a print layout (add_chart_to_layout), as
  the XML of its item;
* ``("project_crs", "", before, after)``: the CRS of the project, as an authid or ``WKT:`` and its WKT (set_project_crs,
  or QGIS giving an empty project the CRS of the first layer a call added);
* ``("settings", "", before, after, step)``: settings of FilterMate (config.json) the turn changed, as JSON
  ``{path: value}``, one effect per step that first changed them; ``step`` is the call of the turn (0, 1...) and,
  once committed, the number of recorded steps up to that call (TurnCheckpoint.commit), so that "back to before a
  step" restores the settings changed from it. Not of the project, but undone with the turn that changed them.
* ``("layer_options", layer_id, before, after, name)``: what a layer shows in EXPLORING and how it filters, in
  FilterMate's panel (``adapters/public_api/panel_options.py``): the options the turn changed only, before and after
  (``core.agent.panel_options.state_change``), as sorted JSON; the panel sets others itself; set_layer_options sets
  them, and so does a cross filter for its source (``follow_cross_filter``), which the panel then shows;
* ``("export_options", "", before, after)``: the export options of the project in that panel, the same way.
* ``("exploring", "", changes, "")``: what set_exploring changed in the EXPLORING panel, in order, as JSON (the layer
  shown, a button of the rail turned on or off: ``adapters/public_api/exploring_drive.py``), and the source of a cross
  filter the panel showed after it, with the active layer of QGIS it moved; each one is taken back
  only while the panel is still as the call left it.

A layer kept in memory has no definition that holds its features: removing it cannot be undone, and adding it
cannot be redone once undone (it would come back empty); both say so. The layers the agent makes are files.

What the user changed since in QGIS (the visibility of a layer, the CRS, a name, the style of a vector layer or the
style it has on) is theirs: undo and redo put back only what is still as the turn left it, and name the rest
(``_CHECKED``). Not checked: what is read as a whole collection (the tree, the bookmarks, the themes: a group ticked
or a theme of the user's elsewhere would keep the agent's from being undone, and QGIS writes the themes back in
another order), a selection (a filter empties it by itself), the style of a raster (its XML follows the filter), the
notes (the agent's own), the form of a layer (a field the turn added in the edit buffer, then taken back
with its edits, changes its XML too). The edits, recipes and settings check in their own way.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from qgis.core import QgsLayerDefinition, QgsLayerTree, QgsProject, QgsReadWriteContext, QgsVectorLayer
from qgis.PyQt.QtXml import QDomDocument
from ...core.agent.limits import MAX_SELECTION_IDS
from ...core.agent.undo_report import CHANGED, FAILED, MEMORY, PROTECTED, UNEDITED, UNSAVED, Told

logger = logging.getLogger("FilterMate.agent")

MAX_SELECTION = MAX_SELECTION_IDS
Place = Tuple[Tuple[str, ...], int]
# The tools that change the custom panels of the project: they are kept before the first of them in a turn.
MODULE_TOOLS = ("create_module", "set_module", "remove_module", "create_widget", "remove_widget", "set_widget",
                "split_module")
# The tools that change how a layer is drawn: its style is kept before their first call in a turn.
STYLE_TOOLS = ("set_layer_style", "set_labels", "design_style", "apply_style_preset")
NOTE_TOOLS = ("add_project_note", "remove_project_note")
RECIPE_TOOLS = ("save_recipe", "remove_recipe")
FAVORITE_TOOLS = ("save_favorite",)
TREE_TOOLS = ("group_layers", "map_theme")
EDIT_TOOLS = ("update_features", "delete_features", "add_features", "add_field")
LAYOUT_TOOLS = ("create_layout",)
CHART_LAYOUT_TOOLS = ("add_chart_to_layout",)
LAYOUT_STATE_TOOLS = ("set_atlas", "edit_layout")
CRS_TOOLS = ("set_project_crs",)
SETTINGS_TOOLS = ("change_settings", "apply_settings_profile")
PANEL_TOOLS = ("set_layer_options",)
EXPORT_PANEL_TOOLS = ("set_export_options",)
EXPLORING_TOOLS = ("set_exploring",)
# The tools whose source the panel then shows with their options (panel_options.follow_cross_filter).
PANEL_FOLLOW_TOOLS = ("cross_filter",)
FORM_TOOLS = ("set_form",)
RELATION_TOOLS = ("relations",)
COPY_TOOLS = ("local_copy",)
# The tools whose layers come in by code FilterMate did not write: all those that came while they ran are theirs.
CODE_TOOLS = ("run_pyqgis",)


def _exploring_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "EXPLORING panel")


def _export_options_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "export options of the panel")


def _panel_json(value: Any) -> str:
    import json
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _page_json(value: Any) -> str:
    """The state of the dashboard page (``_dashboard``), the pages kept under a name in their order, that of the project."""
    import json
    return json.dumps(value, ensure_ascii=False)


def _settings_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "settings of FilterMate")


def _setting_paths(arguments: Dict[str, Any]) -> List[str]:
    """The settings a change_settings call may change, as their full paths: an unknown one, or one the agent may
    not change (its own settings, private values), is left out, so an undo never writes it."""
    from .plugin_settings import planned_profile, settings_rows
    from ...core.agent.settings_reference import get, refusal
    rows = settings_rows()
    by_path = {row.path: row for row in rows}
    paths = []
    if "changes" not in arguments:  # apply_settings_profile: the settings of its file the profile may set
        try:
            return [row["path"] for row in planned_profile(arguments)[0]]
        except ValueError:
            return []
    for change in _listed(arguments.get("changes")):
        try:
            path = get(rows, str(change.get("path", "")))["path"]
        except (LookupError, AttributeError):
            continue
        if not refusal(by_path[path]):
            paths.append(path)
    return paths


def _crs_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "project CRS")


def _layout_names(project: QgsProject) -> Set[str]:
    return {layout.name() for layout in project.layoutManager().printLayouts()}


def _tree_state(project: QgsProject) -> str:
    """Where each layer is in the tree, and the groups with whether they are checked and their place, as JSON."""
    import json
    root = project.layerTreeRoot()
    layers = []
    for node in root.findLayers():
        path, index = _place(project, node.layerId())
        layers.append([node.layerId(), list(path), index])
    groups = []

    def walk(group, path):
        for place, child in enumerate(group.children()):
            if QgsLayerTree.isGroup(child):
                groups.append(["/".join(path + [child.name()]), bool(child.itemVisibilityChecked()), place])
                walk(child, path + [child.name()])
    walk(root, [])
    return json.dumps({"layers": layers, "groups": groups})


def _set_tree_state(project: QgsProject, text: str, stay: FrozenSet[str] = frozenset()) -> None:
    """Put the layers and the groups back where ``text`` says, make or check its groups, and remove the empty groups
    it had not. The layers of ``stay`` keep the place they have.

    Each group is put in order from its first child: the nodes that have their place are never moved by the next one
    (a layer put back by its index alone, with a group still out of place, landed one place off). A state kept before
    the groups had a place (two values) puts the layers only."""
    import json
    from ..public_api.layer_tree import ensure_group, move_layer
    state = json.loads(text)
    root = project.layerTreeRoot()
    wanted = {row[0]: row[1] for row in state["groups"]}
    for path, checked in wanted.items():
        group, _made = ensure_group(path.split("/"))
        group.setItemVisibilityChecked(checked)
    parents: Dict[Tuple[str, ...], List[Tuple[int, str, str]]] = {}
    for layer_id, path, index in state["layers"]:
        if layer_id in stay:
            path, index = _place(project, layer_id)
        if root.findLayer(layer_id) is not None and index >= 0:
            parents.setdefault(tuple(path), []).append((index, "layer", layer_id))
    for row in state["groups"]:
        if len(row) > 2 and row[2] >= 0:
            parents.setdefault(tuple(row[0].split("/")[:-1]), []).append((row[2], "group", row[0]))
    for parent_path in sorted(parents, key=len):  # the outer groups first
        group = ensure_group(list(parent_path))[0] if parent_path else root
        for position, (_index, kind, key) in enumerate(sorted(parents[parent_path])):
            if kind == "layer":
                move_layer(key, group, position)
                continue
            node = _group(project, key.split("/"))
            if node is root or node.parent() is None:
                continue
            if not (node.parent() is group and group.children().index(node) == position):
                parent = node.parent()
                group.insertChildNode(position, node.clone())
                parent.removeChildNode(node)
    stale = [row[0] for row in json.loads(_tree_state(project))["groups"] if row[0] not in wanted]
    for path in sorted(stale, key=lambda item: -item.count("/")):  # the deepest first
        group = _group(project, path.split("/"))
        if group is not project.layerTreeRoot() and not group.children():
            group.parent().removeChildNode(group)


def _tree_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "layer tree")


def _bookmarks_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "bookmarks")


def _themes_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "map themes")


def _modules_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("Modules", "Custom panels")


def _dashboard_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("SectionPanels", "Dashboard")


TABS_FOUND = 50  # undone or done again, their tabs kept (and their panels)
# (undone, ids of « tabs » effects) -> (these effects, [(the tabs as their last move left them, those it found)])
_TABS_FOUND: Dict[Tuple[bool, FrozenSet[int]], Tuple[Any, List[Tuple[Dict[str, Any], Dict[str, Any]]]]] = {}


# {ids of « modules » effects: (these effects, whether they are undone now, the panels as this last move left them,
# those it found, {id: title} of those their Undo left to the user)}. Without one, they are not
_PANELS_FOUND: Dict[FrozenSet[int], Tuple[Any, ...]] = {}


def _tab_order() -> Optional[Dict[str, Any]]:
    """The order of the tabs of the dock; None without a dock that keeps one. It never refuses a call of the agent."""
    try:
        from ..public_api.panel_options import running_dock, tab_order
        return tab_order(running_dock())
    except Exception:  # noqa: BLE001
        logger.debug("Agent undo: the order of the tabs not read", exc_info=True)
        return None


def _panels_text(project: QgsProject) -> str:
    """The custom panels of the project, as the operation of a turn keeps them."""
    from ..modules.store import read_modules
    from ...core.modules.model import dumps
    return dumps(read_modules(project))


def _row_lines() -> Optional[Dict[str, Any]]:
    """The widgets shown in each panel, in their order; None without a dock that keeps one. It never refuses a call
    of the agent."""
    try:
        from ..public_api.panel_options import row_lines, running_dock
        return row_lines(running_dock())
    except Exception:  # noqa: BLE001
        logger.debug("Agent undo: the order of the widgets not read", exc_info=True)
        return None


def _layout_editor() -> Any:
    from ..public_api.panel_options import running_dock
    return getattr(running_dock(), "_fm_layout_editor", None)


def _without_layout() -> Optional[Dict[str, Any]]:
    """What a project that has no layout of its own shows (``LayoutEditor.without_layout``); None in one that has."""
    try:
        return _layout_editor().without_layout()
    except Exception:  # noqa: BLE001 - no dock, one going away: its layout is no part of the turn
        logger.debug("Agent undo: the layout of the dock was not read", exc_info=True)
        return None


def _layout_of_turn(found: Dict[str, Any]) -> None:
    """The call that just ran found the project without a layout, showing ``found`` (``LayoutEditor.layout_of_turn``)."""
    try:
        _layout_editor().layout_of_turn(found)
    except Exception:  # noqa: BLE001 - the layout stays, as before
        logger.debug("Agent undo: the layout of the dock was not kept", exc_info=True)


def _follow_again() -> None:
    """The layout a call gave to a project that had none goes with its turn (``LayoutEditor.follow_again``)."""
    try:
        _layout_editor().follow_again()
    except Exception:  # noqa: BLE001 - the turn is undone whatever becomes of it
        logger.debug("Agent undo: the layout of the dock was left", exc_info=True)


def _dashboard() -> Optional[Dict[str, Any]]:
    """Where the panels are and the page of the panels window; None without a dock that has one, {} when it cannot be
    read. It never refuses a call of the agent."""
    import json
    try:
        from ..public_api.panel_options import running_dock
        from .dashboard_page import state
        found = state(running_dock())
        return None if found is None else json.loads(_page_json(found))  # as an effect keeps it
    except Exception:  # noqa: BLE001
        logger.warning("Agent undo: the dashboard page not read", exc_info=True)
        return {}


class _Names(list):
    """The names :func:`apply_effects` gives back, each with the layer ``of`` the effect being applied and why it is there:
    ``why``, unless the line that adds it says another reason."""

    def __init__(self, why: str = "") -> None:
        super().__init__()
        self.of, self.why = "", why

    def append(self, name: str, why: str = "") -> None:
        super().append(Told(name, self.of, why or self.why))


def _left_name(project: QgsProject, effect: Tuple[Any, ...]) -> str:
    """What the user reads of an effect that failed."""
    kind = effect[0]
    label = {"modules": _modules_label, "tabs": _modules_label, "rows": _modules_label, "direct": _direct_label,
             "dashboard": _dashboard_label, "tree": _tree_label, "bookmarks": _bookmarks_label,
             "themes": _themes_label, "notes": _notes_label, "recipes": _recipes_label, "settings": _settings_label,
             "exploring": _exploring_label}.get(kind)
    if label is not None:
        return label()
    # A layer still there under its name now; else (it is gone, a layout, a relation, a favorite) the name kept
    layer = project.mapLayer(effect[1]) if effect[1] else None
    return effect[4] if layer is None and len(effect) > 4 else _as_left(project, effect)


def _panels_back(project: QgsProject, effects: Sequence[Tuple[Any, ...]], undo: bool, stayed: Dict[str, str]
                 ) -> Optional[Tuple[bool, bool]]:
    """The panels once the ``effects`` on them, the last first, are undone (or done again): whether some changed, and
    whether their order did. None when they cannot be written. ``stayed``: ``{id: title}``, receives those left as the
    user has them.

    Redo of what was just undone gives them back as they were found then, and so on: the rules that tell what the user
    made from what the turn did (``turn_panels.taken_back``) have then only what changed since to tell. The history goes
    on when a move is refused (a layout session open) or stops before the panels, and an Undo can leave them all to the
    user: the panels are not undone then, a Redo has nothing to do.
    """
    from ..modules import store
    from ...core.modules import model, turn_panels
    from ..public_api.panel_options import running_dock
    dock = running_dock()
    editor = getattr(dock, "_fm_layout_editor", None)
    same = frozenset(id(one) for one in effects)
    last = _PANELS_FOUND.get(same)
    if undo is (last is not None and last[1]):
        return False, False
    # A layout session open: reloading the tabs would close it, and its Discard would undo them again.
    if not store.writable(project) or (editor is not None and editor.editing is True):
        return None
    found = panels = store.read_modules(project)
    if last is not None:
        _effects, _undone, left, wanted, names = last
        panels = turn_panels.taken_back(panels, left, wanted, stayed)
        titles = {panel["id"]: panel["title"] for panel in panels}
        for name, title in names.items() if undo else ():
            stayed.setdefault(name, titles.get(name, title))
    else:  # undone for the first time
        for effect in effects:
            before, after = (model.parse(text)[0] for text in effect[2:4])
            panels = turn_panels.taken_back(panels, after, before, stayed)
        names = dict(stayed)
    if len(panels) > model.MAX_MODULES:  # read again, the last ones would be gone
        return None
    store.write_modules(panels, project)
    try:
        controller = getattr(dock, "_fm_modules", None)
        if controller is not None:
            controller.reload()
    finally:
        # A dashboard of 5.1 whose layer came back becomes a panel as the panels are read again (``reload``): it is no
        # part of this move, and the next one would have removed it
        ours = {panel["id"] for panel in (*found, *panels)}
        now = [panel for panel in store.read_modules(project) if panel["id"] in ours]
        if now != found:  # else as before: an Undo that changed nothing can be asked again
            _PANELS_FOUND.pop(same, None)
            _PANELS_FOUND[same] = (effects, undo, now, found, names)
            for old in list(_PANELS_FOUND)[:-TABS_FOUND]:
                del _PANELS_FOUND[old]
    was, are = ({panel["id"]: panel for panel in those} for those in (found, now))
    return (was.keys() != are.keys() or any(not turn_panels.same(was[name], are[name]) for name in was),
            list(was) != list(are))


def _direct_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("Modules", "Filter directly")


def _recipes_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "recipes of the agent")


def _notes_label() -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("AgentChat", "project notes")


def _favorites_service() -> Any:
    from ..public_api.operations import find_favorites_service
    return find_favorites_service()


def _favorites_by_id() -> Optional[Dict[str, Any]]:
    """The favorites of the project as the plugin holds them now ({id: favorite}); None when they cannot be told: no
    plugin, favorites not bound to the project (they would all look new once it is), a store that fails."""
    service = _favorites_service()
    if service is None or not getattr(service, "is_bound", False):
        return None
    try:
        return {favorite.id: favorite for favorite in service.get_all_favorites() or []}
    except Exception:  # noqa: BLE001 - a store not ready has nothing to undo
        logger.debug("Agent undo: favorites not read", exc_info=True)
        return None


# What a favorite says (its use count and dates are no change of the user's).
_FAVORITE_FIELDS = ("name", "expression", "layer_id", "layer_name", "description", "tags", "spatial_config",
                    "remote_layers")


def _same_favorite(favorite: Any, data: Dict[str, Any]) -> bool:
    """Whether a favorite is still what the turn made: nothing the user could have changed since."""
    return all(getattr(favorite, key, None) == data.get(key) for key in _FAVORITE_FIELDS)


def _turn_favorite(service: Any, data: Dict[str, Any]) -> Any:
    """The favorite the turn made, as the plugin holds it now. Its id is another one once the project was saved as
    another (2026-12-24, FavoritesService.follow_saved_file): it is then the one of its name that says the same."""
    found = service.get_favorite(data["id"])
    if found is None:
        named = service.get_favorite_by_name(data["name"])
        found = named if named is not None and _same_favorite(named, data) else None
    return found


def _listed(value: Any) -> Sequence[Any]:
    """``value`` when it is a list or a tuple, else nothing: the arguments are what the model wrote, and a malformed
    call (``layers`` a number or a string) is refused by the executor before its tool, with nothing to keep."""
    return value if isinstance(value, (list, tuple)) else ()


def _resolve(project: QgsProject, reference: Any) -> Any:
    if not isinstance(reference, str) or not reference:
        return None
    layer = project.mapLayer(reference)
    if layer is not None:
        return layer
    named = project.mapLayersByName(reference)
    return named[0] if named else None


def _definition(layer: Any) -> str:
    try:
        return QgsLayerDefinition.exportLayerDefinitionLayers([layer], QgsReadWriteContext()).toString()
    except Exception:
        logger.debug("Layer definition not exported", exc_info=True)
        return ""


def _place(project: QgsProject, layer_id: str) -> Place:
    node = project.layerTreeRoot().findLayer(layer_id)
    if node is None:
        return (), -1
    path: List[str] = []
    parent = node.parent()
    index = parent.children().index(node) if parent is not None else -1
    while parent is not None and parent is not project.layerTreeRoot():
        path.insert(0, parent.name())
        parent = parent.parent()
    return tuple(path), index


def _group(project: QgsProject, path: Sequence[str]) -> Any:
    """The group at ``path`` from the root (direct children only, as the path was read), else the root."""
    from ..public_api.layer_tree import child_group
    group = project.layerTreeRoot()
    for name in path:
        child = child_group(group, name)
        if child is None:
            return project.layerTreeRoot()
        group = child
    return group


def _bring_back(project: QgsProject, layer_id: str, definition: str, place: Place) -> bool:
    """The layer from its definition, at its place in the tree; False when it could not come back."""
    if not definition or project.mapLayer(layer_id) is not None:
        return project.mapLayer(layer_id) is not None
    document = QDomDocument()
    document.setContent(definition)
    # After an explicit save, a redo uses the durable source. Old virtual files stay available until
    # the project closes, for snapshots of filters that still refer to them.
    from .data_store import store_for
    from .source_metadata import relocate_source_binding
    store = store_for(project)
    rewritten = {}
    sources = document.elementsByTagName("datasource")
    for index in range(sources.count()):
        node = sources.at(index).toElement()
        source = node.text()
        resolved = store.resolve(source)
        if resolved != source:
            element = node.parentNode().toElement()
            if element.tagName() == "maplayer":
                rewritten[element.firstChildElement("id").text()] = source
            while not node.firstChild().isNull():
                node.removeChild(node.firstChild())
            node.appendChild(document.createTextNode(resolved))
    result = QgsLayerDefinition.loadLayerDefinition(document, project, project.layerTreeRoot(), QgsReadWriteContext())
    loaded = result[0] if isinstance(result, tuple) else bool(result)
    layer = project.mapLayer(layer_id)
    if not loaded or layer is None:
        return False
    if layer_id in rewritten:
        relocate_source_binding(layer, rewritten[layer_id], project.fileName())
    path, index = place
    node = project.layerTreeRoot().findLayer(layer_id)
    group = _group(project, path)
    if node is not None and (group is not node.parent() or index >= 0):
        # The copy goes in before the node comes out, as layer_tree.move_layer does: a layer with no node at all, for
        # a moment, is taken out of the project by QGIS. In the same group, a node above the place (the one QGIS put at
        # the top) shifts the copy one place up when it comes out: the index asked is one more then (2026-11-29: redo
        # put layers one place too high).
        clone = node.clone()
        wanted = max(0, min(index, len(group.children()))) if index >= 0 else 0
        parent = node.parent()
        if parent is group and group.children().index(node) < wanted:
            wanted += 1
        group.insertChildNode(wanted, clone)
        parent.removeChildNode(node)
    return True


def _style_categories():
    """Symbology, labels and rendering (opacity, scales): what the style tools change, nothing of the data."""
    from qgis.core import QgsMapLayer
    category = getattr(QgsMapLayer, "StyleCategory", QgsMapLayer)
    return category.Symbology | category.Labeling | category.Rendering


def _form_categories():
    """Aliases, widgets, constraints, default values (Fields) and the form itself (Forms): what set_form changes."""
    from qgis.core import QgsMapLayer
    category = getattr(QgsMapLayer, "StyleCategory", QgsMapLayer)
    return category.Fields | category.Forms


def _style(layer: Any, categories: Any = None) -> Optional[str]:
    """The style of ``layer`` as XML (the categories the style tools change by default); None when it cannot be
    read."""
    document = QDomDocument("qgis")
    try:
        error = layer.exportNamedStyle(document, QgsReadWriteContext(), categories or _style_categories())
    except (RuntimeError, TypeError):
        logger.debug("Agent undo: style not read", exc_info=True)
        return None
    return None if error else document.toString()


def _set_style(layer: Any, xml: str, categories: Any = None) -> bool:
    document = QDomDocument("qgis")
    if not document.setContent(xml):
        return False
    result = layer.importNamedStyle(document, categories or _style_categories())
    loaded = result[0] if isinstance(result, tuple) else bool(result)
    if loaded:
        layer.triggerRepaint()
        layer.emitStyleChanged()
    return bool(loaded)


def _edit_index(layer: Any) -> int:
    """Where the undo stack of a layer stands; 0 when it is not being edited (the stack starts empty then)."""
    stack = layer.undoStack() if layer.isEditable() else None
    return stack.index() if stack is not None else 0


def _closable(layer: Any, effect: Tuple[Any, ...]) -> bool:
    """Whether undoing an ``edits`` effect takes its layer out of editing mode: the turn put it in (``opened``), its
    undo stack is back where it began with the commands of the turn still above (not saved since), and nothing else
    is pending. QGIS refuses a filter on a layer being edited; leaving the editing mode drops the undo stack, so the
    commands of the turn cannot be applied again afterwards."""
    if len(effect) < 6 or not effect[5] or effect[2] != 0:
        return False
    if not isinstance(layer, QgsVectorLayer) or not layer.isEditable():
        return False
    stack = layer.undoStack()
    return stack.index() == 0 and stack.count() >= effect[3] and not layer.isModified()


def _relation_xml(relation: Any) -> str:
    document = QDomDocument()
    root = document.createElement("relations")
    document.appendChild(root)
    relation.writeXml(root, document)
    return document.toString()


def _relation_of(project: QgsProject, xml: str) -> Any:
    """The relation ``xml`` holds, read against the layers of the project now: invalid while one of them is missing."""
    from qgis.core import QgsRelation, QgsRelationContext
    document = QDomDocument()
    document.setContent(xml)
    node = document.documentElement().firstChildElement("relation")
    return QgsRelation.createFromXml(node, QgsReadWriteContext(), QgsRelationContext(project))


def _relations_xml(project: QgsProject) -> Dict[str, Tuple[str, str]]:
    """The relations of the project: {id: (XML, name)}."""
    return {relation_id: (_relation_xml(relation), relation.name())
            for relation_id, relation in project.relationManager().relations().items()}


def _visible(project: QgsProject, layer_id: str) -> Optional[bool]:
    node = project.layerTreeRoot().findLayer(layer_id)
    return None if node is None else bool(node.itemVisibilityChecked())


def _selection(layer: Any) -> Optional[Tuple[int, ...]]:
    if not isinstance(layer, QgsVectorLayer) or layer.selectedFeatureCount() > MAX_SELECTION:
        return None
    return tuple(sorted(layer.selectedFeatureIds()))


class EffectsRecorder:
    """Watches one turn: the state before its first touch of each thing, compared with the end of the turn."""

    def __init__(self, settings: bool = True) -> None:
        # False for the recorder of one step: the settings of a turn are recorded per call by the recorder of the turn,
        # which alone takes what the agent applied (take_applied empties it).
        self._record_settings = settings
        self._ids_before: Optional[Set[str]] = None
        # The layers that came during a call (``after_call``): a layer the user loads while the model thinks is not
        # one the turn added. None while no call was closed; ``_call_ids``: the layers when the call under way began.
        self._added_in_calls: Optional[Set[str]] = None
        self._call_ids: Optional[Set[str]] = None
        self._unclosed = False  # a call began before the one before it was closed: the whole turn is compared
        self._removed: Dict[str, Tuple[str, Place, str, str]] = {}
        # What QGIS takes away with a layer removed: the joins of other layers to it (removed id, layer, spec, name),
        # the relations of the project that cite it (by relation id: removed id, XML, name).
        self._unjoined: List[Tuple[str, str, Dict[str, Any], str]] = []
        self._relations: Dict[str, Tuple[str, str, str]] = {}
        # The ids of the relations of the project at the first call of the turn: a relation the turn added and QGIS
        # took away with a layer it removed was not there before, and does not come back with an undo.
        self._relation_ids: Optional[Set[str]] = None
        # The relations before the first call of the tool relations: {id: (XML, name)}.
        self._relations_before: Optional[Dict[str, Tuple[str, str]]] = None
        self._forms: Dict[str, str] = {}  # {layer id: the XML of its form before the turn changed it}
        self._selection: Dict[str, Tuple[int, ...]] = {}
        self._selection_at_call: Optional[Tuple[str, Tuple[int, ...]]] = None
        self._visibility: Dict[str, bool] = {}
        self._styles: Dict[str, str] = {}
        self._copies: Dict[str, Dict[str, Any]] = {}  # {layer id: what it read before the turn copied it}
        # {layer id: what it read when the turn then removed it, its name}
        self._copies_removed: Dict[str, Tuple[Dict[str, Any], str]] = {}
        self._notes: Optional[Tuple[str, ...]] = None
        # The custom panels, as the calls on them found them; as the last one left them (None while it runs, or when
        # its end is not said); and the effects of the calls before the user made something of them in between.
        self._modules: Optional[str] = None
        self._modules_left: Optional[str] = None
        self._modules_done: List[Tuple[Any, ...]] = []
        self._modules_open = False  # a call on them is under way
        # (before, after) of the calls that changed the order of the tabs, one for those that follow each other
        self._tabs: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        self._tabs_at_call: Optional[Dict[str, Any]] = None
        self._tabs_open = False  # a call from the first one on the panels is under way
        # (panel, before, after) of the calls that moved widgets among those shown in a panel, as the tabs
        self._rows: List[Tuple[str, List[str], List[str]]] = []
        self._rows_at_call: Optional[Dict[str, Any]] = None
        # (before, after) of the calls that moved a panel or changed the page of the panels window, as the tabs
        self._pages: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        self._page_at_call: Optional[Dict[str, Any]] = None
        self._page_asked = False  # the call under way sets the page (``dashboard``)
        self._page_unread = False  # one that did was not read: what it changed is not known
        # What the project showed before the call under way, when it had no layout of its own (``without_layout``)
        self._no_layout: Optional[Dict[str, Any]] = None
        self._direct: Optional[bool] = None  # « Filter directly » before the first call that asked it (``auto``)
        # The ids of the favorites when the save_favorite under way began, and those that came during such calls.
        self._favorite_call: Optional[Set[str]] = None
        self._favorites: Optional[Set[str]] = None
        self._recipes: Optional[str] = None
        self._tree: Optional[str] = None
        self._joins: Dict[str, Set[str]] = {}
        self._names: Dict[str, str] = {}
        self._themes: Optional[str] = None
        self._bookmarks: Optional[str] = None
        self._current_styles: Dict[str, Optional[str]] = {}
        self._edits: Dict[str, Tuple[int, bool]] = {}  # index of the undo stack, and not being edited then
        self._layouts: Optional[Set[str]] = None
        self._chart_items: Optional[Dict[str, Set[str]]] = None  # {layout: uuids of its charts} before the turn
        self._layout_states: Dict[str, str] = {}  # {layout name: its XML before the turn first touched it}
        self._state_layouts: Set[str] = set()  # the layouts a tool of LAYOUT_STATE_TOOLS changed
        self._crs: Optional[str] = None
        # The CRS of the project when a call began on a map without any layer: the first layer it adds gives the
        # project its own CRS (QGIS), which the turn then undoes with the layer (``after_call``).
        self._crs_before_first: Optional[str] = None
        # (call of the turn, path, value before that call), in order: a setting changed twice has two records.
        self._settings_calls: List[Tuple[int, str, Any]] = []
        # The options of FilterMate's panels before the turn first set them: by layer id (JSON, name), and the export
        # ones (JSON).
        self._panel_layers: Dict[str, Tuple[str, str]] = {}
        self._export_panel: Optional[str] = None
        # The parts of the journal of set_exploring written during the calls of the turn: (start, end) marks, end None
        # while the call runs. What the user sets in the panel meanwhile is not the turn.
        self._exploring_windows: List[List[Optional[int]]] = []
        # The layers whose selection is put back whatever the turn left: sync turned off by the undo empties it, even
        # when the turn left it as it found it.
        self._kept_selection: Set[str] = set()

    def before_call(self, call: Any, step: int = 0) -> None:
        if getattr(call, "name", "") in PANEL_FOLLOW_TOOLS and self._record_settings:
            # The panel follows the call only once what it changes there is kept, at the end of its branch below: a
            # capture that fails before (the checkpoint lets a filter run without it) leaves it as it is.
            from ..public_api.panel_options import arm_follow
            arm_follow(None)
        self._selection_at_call = None
        project = QgsProject.instance()
        if self._ids_before is None:
            self._ids_before = set(project.mapLayers())
            self._relation_ids = set(project.relationManager().relations())
        if self._call_ids is not None:
            self._unclosed = True
        self._call_ids = set(project.mapLayers())
        self._crs_before_first = None
        if self._crs is None:
            from ..public_api.project_control import crs_definition, map_has_layer
            if not map_has_layer():
                self._crs_before_first = crs_definition(project.crs())
        name = getattr(call, "name", "")
        arguments = getattr(call, "arguments", {}) or {}
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            if self._modules_open:  # who runs the calls does not say when they end
                self._modules_after_call()
            # create_widget without a panel goes to the one open or to a new one: every widget is a row of a panel.
            if name in MODULE_TOOLS:
                self._modules_before_call(project)
            if self._modules is not None:
                self._tabs_before_call()
                self._page_asked = name == "set_module" and bool(arguments.get("dashboard"))
            if self._direct is None and name in ("create_module", "set_module") \
                    and isinstance(arguments.get("auto"), bool):
                # Only a call that asks it: in a project of before the option is read from the panels, and a panel
                # removed or made would seem to change it
                from ..modules.store import direct
                self._direct = direct(project)
            if name == "remove_layers":
                for reference in _listed(arguments.get("layers")):
                    layer = _resolve(project, reference)
                    if layer is not None and layer.id() not in self._removed:
                        self._removed[layer.id()] = (_definition(layer), _place(project, layer.id()), layer.providerType(),
                                                     layer.name())
                        self._taken_with(project, layer.id())
                        if layer.id() in self._copies:
                            from ..qgis.stream_copy import what_it_reads
                            self._copies_removed[layer.id()] = (what_it_reads(layer), layer.name())
            elif name == "select_features":
                layer = _resolve(project, arguments.get("layer"))
                selected = _selection(layer) if layer is not None else None
                if layer is not None and isinstance(layer, QgsVectorLayer) and selected is None:
                    raise ValueError('the existing selection is too large to capture for Undo')
                if selected is not None:
                    self._selection_at_call = (layer.id(), selected)
                if selected is not None and layer.id() not in self._selection:
                    self._selection[layer.id()] = () if self._moved(layer) else selected
            elif name in SETTINGS_TOOLS and self._record_settings:
                from .plugin_settings import current_values
                paths = _setting_paths(arguments)
                values = current_values(paths)
                self._settings_calls.extend((step, path, values[path]) for path in paths if path in values)
            elif name in CRS_TOOLS:
                if self._crs is None:
                    from ..public_api.project_control import crs_definition
                    self._crs = crs_definition(project.crs())
            elif name in LAYOUT_TOOLS:
                if self._layouts is None:
                    self._layouts = _layout_names(project)
            elif name in LAYOUT_STATE_TOOLS:
                layout_name = str(arguments.get("layout") or "")
                self._keep_layout_state(project, layout_name)
                self._state_layouts.add(layout_name)
            elif name in CHART_LAYOUT_TOOLS:
                # The layout as it was before a chart came: a set_atlas or an edit_layout after it in the same turn
                # puts back this one, which has no chart yet (2026-11-22, review: the chart came back on undo).
                self._keep_layout_state(project, str(arguments.get("layout") or ""))
                if self._chart_items is None:
                    from ..public_api.charts import layout_chart_uuids
                    self._chart_items = layout_chart_uuids()
            elif name in EDIT_TOOLS:
                layer = _resolve(project, arguments.get("layer"))
                if isinstance(layer, QgsVectorLayer) and layer.id() not in self._edits:
                    self._edits[layer.id()] = (_edit_index(layer), not layer.isEditable())
            elif name == "join_layers":
                layer = _resolve(project, arguments.get("layer"))
                if isinstance(layer, QgsVectorLayer) and layer.id() not in self._joins:
                    self._joins[layer.id()] = {join.joinLayerId() for join in layer.vectorJoins()}
            elif name == "bookmark":
                if self._bookmarks is None:
                    from ..public_api.layer_tree import bookmarks_xml
                    self._bookmarks = bookmarks_xml()
            elif name == "rename_layer" and arguments.get("group"):
                if self._tree is None:  # a group renamed: its path changes, the tree brings it back
                    self._tree = _tree_state(project)
            elif name == "rename_layer":
                layer = _resolve(project, arguments.get("layer"))
                if layer is not None and layer.id() not in self._names:
                    self._names[layer.id()] = layer.name()
            elif name in TREE_TOOLS:
                if self._tree is None:
                    self._tree = _tree_state(project)
                if name == "map_theme":
                    from ..public_api.layer_tree import current_style, themes_xml
                    if self._themes is None:
                        self._themes = themes_xml()
                    for layer_id, layer in project.mapLayers().items():  # a theme applied shows and styles any
                        visible = _visible(project, layer_id)
                        if visible is not None and layer_id not in self._visibility:
                            self._visibility[layer_id] = visible
                        if layer_id not in self._current_styles:
                            self._current_styles[layer_id] = current_style(layer)
            elif name in FAVORITE_TOOLS:
                known = _favorites_by_id()
                if known is None:
                    # No project bound (Project > Close, then layers): the favorite about to be saved would bind the
                    # one on screen. Bind it first, so that what is there before the call can be read.
                    binder = getattr(_favorites_service(), "bind_if_needed", None)
                    if callable(binder) and binder():
                        known = _favorites_by_id()
                if known is None:  # the favorite saved could not be told from the others, nor undone (L8)
                    raise ValueError('the favorites could not be captured for undo')
                self._favorite_call = set(known)
                self._favorites = self._favorites or set()
            elif name in RECIPE_TOOLS:
                if self._recipes is None:
                    from .recipes_store import read_recipes
                    from ...core.agent.recipes import dumps as recipes_dumps
                    self._recipes = recipes_dumps(read_recipes(project))
            elif name in NOTE_TOOLS:
                if self._notes is None:
                    from .project_notes_store import read_notes
                    self._notes = tuple(read_notes(project))
            elif name in STYLE_TOOLS:
                layer = _resolve(project, arguments.get("layer"))
                style = _style(layer) if layer is not None and layer.id() not in self._styles else None
                if layer is not None and layer.id() not in self._styles and style is None:
                    raise ValueError('the layer style could not be captured for undo')
                if style is not None:
                    self._styles[layer.id()] = style
            elif name in COPY_TOOLS:
                layer = _resolve(project, arguments.get("layer"))
                if isinstance(layer, QgsVectorLayer) and layer.id() not in self._copies:
                    from ..qgis.stream_copy import what_it_reads
                    self._copies[layer.id()] = what_it_reads(layer)
            elif name in FORM_TOOLS:
                layer = _resolve(project, arguments.get("layer"))
                form = _style(layer, _form_categories()) \
                    if isinstance(layer, QgsVectorLayer) and layer.id() not in self._forms else None
                if isinstance(layer, QgsVectorLayer) and layer.id() not in self._forms and form is None:
                    raise ValueError('the layer form could not be captured for undo')
                if form is not None:
                    self._forms[layer.id()] = form
            elif name in RELATION_TOOLS:
                if self._relations_before is None and arguments.get("action") in ("add", "remove"):
                    self._relations_before = _relations_xml(project)
            elif name in PANEL_TOOLS:
                from ..public_api.panel_options import layer_state, running_dock
                dock = running_dock()
                for item in _listed(arguments.get("layers")):
                    layer = _resolve(project, item.get("layer")) if isinstance(item, dict) else None
                    state = layer_state(dock, layer.id()) if layer is not None else None
                    if state is not None and layer.id() not in self._panel_layers:
                        self._panel_layers[layer.id()] = (_panel_json(state), layer.name())
            elif name in EXPORT_PANEL_TOOLS:
                from ..public_api.panel_options import export_state, running_dock
                state = export_state(running_dock())
                if state is not None and self._export_panel is None:
                    self._export_panel = _panel_json({"EXPORTING": state})
            elif name in EXPLORING_TOOLS:
                from ..public_api.exploring_drive import journal_mark
                from ..public_api.panel_options import running_dock
                self._exploring_windows.append([journal_mark(), None])
                # sync replaces the selection of the map by that of the lists (and takes it away when turned off): the
                # selection of the layer the call names, or of the one EXPLORING shows, is kept as select_features
                # keeps it.
                layer = _resolve(project, arguments.get("layer"))
                if layer is None:
                    layer = getattr(running_dock(), "current_layer", None)
                selected = _selection(layer) if layer is not None else None
                if selected is not None and layer.id() not in self._selection:
                    self._selection[layer.id()] = () if self._moved(layer) else selected
                if selected is not None:
                    self._kept_selection.add(layer.id())
            elif name in PANEL_FOLLOW_TOOLS:
                # The panel then says the filter: the options of its source and the layer it shows (with the active
                # layer of QGIS, which a legend linked to the panel follows), as set_layer_options and set_exploring
                # keep them. Never EXPLORING nor the selection of the source: the panel leaves them as they are.
                from ..public_api.exploring_drive import journal_mark
                from ..public_api.panel_options import arm_follow, layer_state, running_dock
                layer = _resolve(project, arguments.get("source_layer"))
                state = layer_state(running_dock(), layer.id()) if layer is not None else None
                if state is not None:
                    if layer.id() not in self._panel_layers:
                        self._panel_layers[layer.id()] = (_panel_json(state), layer.name())
                    self._exploring_windows.append([journal_mark(), None])
                    if self._record_settings:  # the recorder of the turn, not of one of its steps
                        arm_follow(layer.id())
            elif name == "set_layers_visibility":
                for reference in _listed(arguments.get("layers")):
                    layer = _resolve(project, reference)
                    visible = _visible(project, layer.id()) if layer is not None else None
                    if visible is not None and layer.id() not in self._visibility:
                        self._visibility[layer.id()] = visible
        except RuntimeError:
            logger.warning("Agent undo: a layer could not be read before a step", exc_info=True)
            raise

    def _keep_layout_state(self, project: QgsProject, layout_name: str) -> None:
        layout = project.layoutManager().layoutByName(layout_name)
        if layout is None or layout_name in self._layout_states:
            return
        from ..public_api.layouts import layout_xml
        try:
            self._layout_states[layout_name] = layout_xml(layout)
        except Exception:  # noqa: BLE001 - refuse a layout change whose previous state cannot be restored
            logger.debug("Agent undo: layout %s not kept", layout_name, exc_info=True)
            raise

    def _moved(self, layer: Any) -> bool:
        """Whether ``layer`` reads the copy the turn made of it: its features have other ids there than on its service,
        where those of a selection would name other features."""
        if layer.id() not in self._copies:
            return False
        from ..qgis.stream_copy import reads_another, what_it_reads
        return reads_another(self._copies[layer.id()], what_it_reads(layer))

    def cancel_failed_selection(self) -> None:
        """A refused selection did not write: a manual change during its wait belongs to the user."""
        if self._selection_at_call is not None:
            layer_id, before = self._selection_at_call
            layer = QgsProject.instance().mapLayer(layer_id)
            current = _selection(layer) if layer is not None else None
            if current != before:
                self._selection.pop(layer_id, None)
                self._kept_selection.discard(layer_id)
            self._selection_at_call = None

    def after_call(self, tool: str = "") -> None:
        """The call under way ended: the layers that came during it are those the turn added; of a ``tool`` named, those
        it added itself (``map_coherence.note_added``): the user may load one while it downloads or computes."""
        if self._exploring_windows and self._exploring_windows[-1][1] is None:
            from ..public_api.exploring_drive import journal_mark
            self._exploring_windows[-1][1] = journal_mark()
        if self._crs_before_first is not None:
            from ..public_api.project_control import map_has_layer
            if self._crs is None and map_has_layer():  # this call brought the first layer, and with it its CRS
                self._crs = self._crs_before_first
            self._crs_before_first = None
        if self._favorite_call is not None:
            self._favorites = (self._favorites or set()) | self._favorites_since(self._favorite_call)
            self._favorite_call = None
        if self._call_ids is not None:
            came = set(QgsProject.instance().mapLayers()) - self._call_ids
            if came and tool and tool not in CODE_TOOLS:
                from ..public_api.map_coherence import ADDED
                came &= ADDED
            self._added_in_calls = (self._added_in_calls or set()) | came
            self._call_ids = None
        if self._tabs_open:
            self._tabs_after_call()
        if self._modules_open:
            self._modules_after_call()

    def _modules_before_call(self, project: QgsProject) -> None:
        """A call on the custom panels begins: what the user made of them since the one before is not its own."""
        from ..modules.store import writable
        if self._modules is None:
            if not writable(project):
                raise ValueError("The custom tabs use a newer format.")
            self._modules = _panels_text(project)
        else:
            found = _panels_text(project)
            if self._modules_of_user(found):
                self._modules = found
        self._modules_left, self._modules_open = None, True

    def _modules_after_call(self) -> None:
        self._modules_left, self._modules_open = _panels_text(QgsProject.instance()), False

    def _modules_of_user(self, found: str) -> bool:
        """Whether the user made something of the panels, ``found`` now, since the last call on them ended: what the
        turn did to them until then is then an effect of its own."""
        from ...core.modules import model, turn_panels
        if self._modules_left in (None, found):
            return False
        kept, theirs = turn_panels.of_the_turn(*(model.parse(text)[0] for text in (self._modules_left, found)))
        if theirs:
            self._modules_done.append(("modules", "", self._modules, model.dumps(kept)))
        return bool(theirs)

    def _tabs_before_call(self) -> None:
        """Each call from the first one on the panels: what the user moved since the one before is not its own."""
        if self._tabs_open:  # who runs the calls does not say when they end
            self._tabs_after_call()
        self._no_layout = _without_layout()
        self._tabs_at_call, self._tabs_open = _tab_order(), True
        self._rows_at_call = _row_lines()
        self._page_at_call = _dashboard()

    def _rows_after_call(self) -> None:
        """The widgets shown in a panel a call left otherwise: moved, or removed (it comes back where it was shown,
        not last). One made after the others moves none: the panels say it."""
        before, after = self._rows_at_call, _row_lines()
        if before is None or after is None:
            return
        for host in sorted(before):
            # A panel gone keeps the order it showed: back with the turn undone, it would show the order of its rows
            # in the project, not the one a session gave them
            was, now = list(before[host]), list(after.get(host, ()))
            if now[:len(was)] == was or host not in after and len(was) < 2:
                continue
            last = next((at for at in range(len(self._rows) - 1, -1, -1) if self._rows[at][0] == host), None)
            if last is not None and self._rows[last][2] == was:
                was = self._rows.pop(last)[1]
            if was != now:
                self._rows.append((host, was, now))

    def _page_after_call(self) -> None:
        """The panels on the page of the panels window, its tiles, its map, the pages kept, as a call left them."""
        before, after = self._page_at_call, _dashboard()
        if before is None or after is None:
            return
        if not before or not after:
            self._page_unread = self._page_unread or self._page_asked
            return
        if self._pages and self._pages[-1][1] == before:
            before = self._pages.pop()[0]
        if before != after:
            self._pages.append((before, after))

    def _tabs_after_call(self) -> None:
        self._tabs_open = False
        if self._no_layout is not None:
            _layout_of_turn(self._no_layout)
        self._rows_after_call()
        self._page_after_call()
        before, after = self._tabs_at_call, _tab_order()
        if before is None or after is None:
            return
        if self._tabs and self._tabs[-1][1] == before:
            before = self._tabs.pop()[0]
        if before != after:
            self._tabs.append((before, after))

    @staticmethod
    def _favorites_since(before: Set[str]) -> Set[str]:
        """The ids of the favorites that came since ``before`` (the favorites at the start of a call)."""
        now = _favorites_by_id()
        return set(now) - before if now is not None else set()

    def _added_ids(self, now: Set[str]) -> Set[str]:
        """The layers the turn added: those that came during its calls when each was closed (``after_call``), else
        every layer that came since its first call (who runs the calls does not say when they end)."""
        if self._added_in_calls is None or self._unclosed or self._call_ids is not None:
            return now - (self._ids_before or set())
        return now & self._added_in_calls

    def _taken_with(self, project: QgsProject, layer_id: str) -> None:
        """What QGIS takes away when the layer ``layer_id`` is removed: the joins of the other layers to it and the
        relations of the project that cite it."""
        from ..public_api.fields_joins import join_specs
        for owner in project.mapLayers().values():
            if isinstance(owner, QgsVectorLayer) and owner.id() != layer_id:
                self._unjoined.extend((layer_id, owner.id(), spec, owner.name()) for spec in join_specs(owner)
                                      if spec["join_layer_id"] == layer_id)
        for relation_id, relation in project.relationManager().relations().items():
            if layer_id in (relation.referencingLayerId(), relation.referencedLayerId()) \
                    and relation_id not in self._relations:
                self._relations[relation_id] = (layer_id, _relation_xml(relation), relation.name())

    def finish(self) -> Tuple[Tuple[Any, ...], ...]:
        """What the turn did beside the filters, in the order to apply it again."""
        if self._ids_before is None:
            return ()
        project = QgsProject.instance()
        effects: List[Tuple[Any, ...]] = []
        now = set(project.mapLayers())
        # What QGIS took away with a layer removed goes before the layer in the list: undone (the list is read from
        # its end), the layer comes back first, then the joins to it and the relations that cite it.
        for removed_id, owner_id, spec, owner_name in self._unjoined:
            owner = project.mapLayer(owner_id)
            if removed_id not in now and isinstance(owner, QgsVectorLayer) and not any(
                    join.joinLayerId() == removed_id for join in owner.vectorJoins()):
                effects.append(("join", owner_id, spec, "removed", owner_name))
        relations = project.relationManager().relations() \
            if self._relations or self._relations_before is not None else {}
        for relation_id, (removed_id, xml, name) in self._relations.items():
            # A relation the turn added (relations) and took away with a layer: nothing to bring back.
            if removed_id not in now and relation_id not in relations and relation_id in (self._relation_ids or ()):
                effects.append(("relation", "", xml, "", name))
        # The relations the turn removed: undone, they come back after their layers.
        for relation_id, (xml, name) in (self._relations_before or {}).items():
            if relation_id not in relations and relation_id not in self._relations:
                effects.append(("relation", "", xml, "", name))
        for layer_id, (definition, place, provider, name) in self._removed.items():
            if layer_id not in now:
                effects.append(("removed", layer_id, "" if provider == "memory" else definition, place, name))
        # In the order of the tree, top first: applied again, each layer is put at its place with the ones above it
        # already in (sorted by id, three layers of one tool came back in the order of their names).
        added = sorted(self._added_ids(now), key=lambda found: (_place(project, found), found))
        for layer_id in added:
            layer = project.mapLayer(layer_id)
            if layer is not None:
                # A layer kept in memory: its definition would bring it back empty.
                definition = "" if layer.providerType() == "memory" else _definition(layer)
                effects.append(("added", layer_id, definition, _place(project, layer_id), layer.name()))
        # The relations the turn added, after the layers they link: applied again, the layers come back first.
        linked = set(relations) - set(self._relations_before) if self._relations_before is not None else set()
        for relation_id in sorted(linked):
            effects.append(("relation", "", _relation_xml(relations[relation_id]), "added",
                            relations[relation_id].name()))
        exploring: List[Dict[str, Any]] = []
        if self._exploring_windows:
            from ..public_api.exploring_drive import journal_since, net
            exploring = net([entry for start, end in self._exploring_windows for entry in journal_since(start, end)])
        # Only a layer whose sync the turn turned on or off: the undo of sync empties its selection.
        synced = {entry.get("layer") for entry in exploring if entry.get("kind") == "tool" and entry.get("key") == "sync"}
        for layer_id, before in self._selection.items():
            layer = project.mapLayer(layer_id)
            after = _selection(layer) if layer is not None else None
            if after is not None and (after != before or (layer_id in self._kept_selection and layer_id in synced)):
                effects.append(("selection", layer_id, before, after))
        for layer_id in added:  # a layer the turn made with a selection (duplicate_layer): its definition holds none
            try:
                after = _selection(project.mapLayer(layer_id))
            except (RuntimeError, TypeError):  # a layer gone or odd: nothing to keep of its selection
                after = None
            if after and not any(effect[0] == "selection" and effect[1] == layer_id for effect in effects):
                effects.append(("selection", layer_id, (), after))
        for layer_id, before in self._visibility.items():
            after = _visible(project, layer_id)
            if after is not None and after != before:
                effects.append(("visibility", layer_id, before, after))
        applied: Dict[str, Any] = {}
        if self._record_settings:
            from .plugin_settings import take_applied
            applied = take_applied()  # what the agent set: a value the user put meanwhile stays theirs at undo
        if self._settings_calls:
            import json
            # Each call of the turn from the value before it to the value before the next call of the same setting
            # (the last one: what the agent applied): undo walks them back, "back to a step" stops in between.
            by_path: Dict[str, List[Tuple[int, Any]]] = {}
            for step, path, before in self._settings_calls:
                by_path.setdefault(path, []).append((step, before))
            by_step: Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]] = {}
            for path, calls in by_path.items():
                if path not in applied:
                    continue
                for index, (step, before) in enumerate(calls):
                    after = calls[index + 1][1] if index + 1 < len(calls) else applied[path]
                    if before != after:
                        befores, afters = by_step.setdefault(step, ({}, {}))
                        befores[path], afters[path] = before, after
            for step, (befores, afters) in sorted(by_step.items()):
                effects.append(("settings", "", json.dumps(befores), json.dumps(afters), step))
        if self._crs is not None:
            from ..public_api.project_control import crs_definition
            after_crs = crs_definition(project.crs())
            if after_crs != self._crs:
                effects.append(("project_crs", "", self._crs, after_crs))
        if self._layouts is not None:
            from ..public_api.layouts import layout_xml
            for name in sorted(_layout_names(project) - self._layouts):
                layout = project.layoutManager().layoutByName(name)
                if layout is not None:
                    effects.append(("layout", "", layout_xml(layout), "", name))
        if self._layout_states:
            from ..public_api.layouts import layout_xml
            made = (_layout_names(project) - self._layouts) if self._layouts is not None else set()
            for name, before in sorted(self._layout_states.items()):
                layout = project.layoutManager().layoutByName(name)
                # Removed since, made by the turn (its own effect says it), or only given charts (layout_item).
                if layout is None or name in made or name not in self._state_layouts:
                    continue
                after = layout_xml(layout)
                if after != before:
                    effects.append(("layout_state", "", before, after, name))
        if self._chart_items is not None:
            from ..public_api.charts import find_item, item_xml, layout_chart_uuids
            replaced = {effect[4] for effect in effects if effect[0] == "layout_state"}
            for layout_name, uuids in sorted(layout_chart_uuids().items()):
                if layout_name in replaced:  # its state before the chart came is put back as a whole
                    continue
                for uuid in sorted(uuids - self._chart_items.get(layout_name, set())):
                    item = find_item(layout_name, uuid)
                    if item is not None:
                        effects.append(("layout_item", "", item_xml(item), uuid, layout_name))
        for layer_id, (before, opened) in self._edits.items():
            layer = project.mapLayer(layer_id)
            after = _edit_index(layer) if layer is not None else before
            if after != before:
                effects.append(("edits", layer_id, before, after, layer.name(), opened))
        for layer_id, before_joins in self._joins.items():
            layer = project.mapLayer(layer_id)
            if isinstance(layer, QgsVectorLayer):
                from ..public_api.fields_joins import join_specs
                for spec in join_specs(layer):
                    if spec["join_layer_id"] not in before_joins:
                        effects.append(("join", layer_id, spec, "", layer.name()))
        if self._tree is not None:
            after_tree = _tree_state(project)
            if after_tree != self._tree:
                effects.append(("tree", "", self._tree, after_tree))
        for layer_id, before in self._names.items():
            layer = project.mapLayer(layer_id)
            if layer is not None and layer.name() != before:
                effects.append(("layer_name", layer_id, before, layer.name()))
        if self._bookmarks is not None:
            from ..public_api.layer_tree import bookmarks_xml
            after_bookmarks = bookmarks_xml()
            if after_bookmarks != self._bookmarks:
                effects.append(("bookmarks", "", self._bookmarks, after_bookmarks))
        if self._themes is not None:
            from ..public_api.layer_tree import current_style, themes_xml
            after_themes = themes_xml()
            if after_themes != self._themes:
                effects.append(("themes", "", self._themes, after_themes))
            for layer_id, before in self._current_styles.items():
                layer = project.mapLayer(layer_id)
                after = current_style(layer) if layer is not None else before
                if after != before and before is not None and after is not None:
                    effects.append(("current_style", layer_id, before, after))
        if self._modules is not None:
            after_modules = _panels_text(project)
            if not self._modules_of_user(after_modules):
                self._modules_done.append(("modules", "", self._modules, after_modules))
            effects.extend(effect for effect in self._modules_done if effect[2] != effect[3])
            if self._tabs_open:
                self._tabs_after_call()
            effects.extend(("tabs", "", _panel_json(before), _panel_json(after)) for before, after in self._tabs)
            effects.extend(("rows", "", _panel_json(was), _panel_json(now), host) for host, was, now in self._rows)
            effects.extend(("dashboard", "", _page_json(before), _page_json(after)) for before, after in self._pages)
            if self._page_unread:
                effects.append(("dashboard", "", "", ""))
        if self._direct is not None:
            from ..modules.store import direct
            after_direct = direct(project)
            if after_direct != self._direct:
                effects.append(("direct", "", self._direct, after_direct))
        if self._recipes is not None:
            from .recipes_store import read_recipes
            from ...core.agent.recipes import dumps as recipes_dumps
            after_recipes = recipes_dumps(read_recipes(project))
            if after_recipes != self._recipes:
                effects.append(("recipes", "", self._recipes, after_recipes))
        if self._favorites is not None or self._favorite_call is not None:
            # The favorites the calls of the turn made; a call not closed is read to the end of the turn.
            made = (self._favorites or set()) | (
                self._favorites_since(self._favorite_call) if self._favorite_call is not None else set())
            known = _favorites_by_id() or {}
            for favorite_id in sorted(made, key=lambda found: (known[found].name, found) if found in known else ("", found)):
                if favorite_id in known:
                    effects.append(("favorite", "", known[favorite_id].to_dict(), "", known[favorite_id].name))
        if self._notes is not None:
            from .project_notes_store import read_notes
            after_notes = tuple(read_notes(project))
            if after_notes != self._notes:
                effects.append(("notes", "", self._notes, after_notes))
        for layer_id, before in self._styles.items():
            layer = project.mapLayer(layer_id)
            after = _style(layer) if layer is not None else None
            if after is not None and after != before:
                effects.append(("style", layer_id, before, after, layer.name()))
        for layer_id, before in self._copies.items():
            from ..qgis.stream_copy import reads_another, what_it_reads
            layer = project.mapLayer(layer_id)
            # Removed by the turn since, it comes back on what it read then: that is the copy to leave
            after, name = self._copies_removed.get(layer_id, (None, "")) if layer is None \
                else (what_it_reads(layer), layer.name())
            if after is not None and (after["area"] != before["area"] or reads_another(before, after)):
                before = {**before, "saved": after["saved"]}  # what counts is what is saved from now on
                effects.append(("local_copy", layer_id, _panel_json(before), _panel_json(after), name))
        for layer_id, before in self._forms.items():
            layer = project.mapLayer(layer_id)
            after = _style(layer, _form_categories()) if isinstance(layer, QgsVectorLayer) else None
            if after is not None and after != before:
                effects.append(("form", layer_id, before, after, layer.name()))
        if self._panel_layers or self._export_panel is not None:
            import json
            from ..public_api.panel_options import export_state, layer_state, running_dock
            from ...core.agent.panel_options import state_change
            dock = running_dock()
            for layer_id, (before, name) in self._panel_layers.items():
                state = layer_state(dock, layer_id)
                was, made = state_change(json.loads(before), state) if state is not None else (None, None)
                if made and (made["values"] or made["absent"]):
                    effects.append(("layer_options", layer_id, _panel_json(was), _panel_json(made), name))
            state = export_state(dock) if self._export_panel is not None else None
            if state is not None:
                was, made = state_change(json.loads(self._export_panel), {"EXPORTING": state})
                if made["values"] or made["absent"]:
                    effects.append(("export_options", "", _panel_json(was), _panel_json(made)))
        if exploring:
            effects.append(("exploring", "", _panel_json(exploring), ""))
        self.__init__(self._record_settings)
        return tuple(effects)


# What the user may change in QGIS after a turn: put back only when still as the turn left it.
_CHECKED = frozenset({"visibility", "project_crs", "layer_name", "current_style", "style", "layer_options",
                      "export_options"})
_GONE = object()  # the layer of an effect is no longer in the project


def _same(first: Any, second: Any) -> bool:
    """Equal, a list and a tuple of the same items included (an effect may have gone through JSON)."""
    def plain(value):
        return tuple(plain(item) for item in value) if isinstance(value, (list, tuple)) else value
    return plain(first) == plain(second)


def _now(project: QgsProject, effect: Tuple[Any, ...]) -> Any:
    """What the thing of a ``_CHECKED`` effect is now, read as the recorder reads it; ``_GONE`` without its layer."""
    kind, layer_id = effect[0], effect[1]
    if kind == "project_crs":
        from ..public_api.project_control import crs_definition
        return crs_definition(project.crs())
    if kind == "visibility":
        visible = _visible(project, layer_id)
        return _GONE if visible is None else visible
    if kind in ("layer_options", "export_options"):
        import json
        from ..public_api.panel_options import export_state, layer_state, running_dock
        from ...core.agent.panel_options import state_part
        dock = running_dock()
        state = layer_state(dock, layer_id) if kind == "layer_options" else export_state(dock)
        if state is None:
            return _GONE
        # the keys the turn changed only, read as the effect keeps them
        return _panel_json(state_part(state if kind == "layer_options" else {"EXPORTING": state}, json.loads(effect[2])))
    layer = project.mapLayer(layer_id)
    if layer is None:
        return _GONE
    if kind == "layer_name":
        return layer.name()
    if kind == "current_style":
        from ..public_api.layer_tree import current_style
        return current_style(layer)
    # style: the XML of a raster follows its filter (a clip adds an alpha band), so only a vector one tells
    return _style(layer) if isinstance(layer, QgsVectorLayer) else _GONE


def _as_left(project: QgsProject, effect: Tuple[Any, ...]) -> str:
    """The name of what an effect touched, as a list of what is left as it is says it."""
    if effect[0] == "project_crs":
        return _crs_label()
    if effect[0] == "export_options":
        return _export_options_label()
    if not effect[1]:
        return effect[0]
    layer = project.mapLayer(effect[1])
    return layer.name() if layer is not None else effect[1]


# Layers a copy of which opens nothing slow: memory and local files. A copy of any other (a database, a service, a
# file read from an address) would open its provider again: an empty layer stands for it (a style holds no data).
_CHEAP_PROVIDERS = frozenset({"memory", "ogr"})


def _style_as_left(project: QgsProject, layer_id: str, left_as: str, now: str) -> bool:
    """Whether the style ``now`` is the one the turn left, written again: QGIS does not write back what it read
    exactly (a graduated renderer reads trimtrailingzeroes="1" and writes "0"), so a style put back by an undo or a
    redo reads differently from the text kept. Compared on a copy of the layer: ``left_as`` read into it, written
    again, is ``now``. False when it cannot be told. (2026-12-28: a layer of a service or of a database was never
    compared so; one copied and restyled in one turn is back on its service by then.)"""
    layer = project.mapLayer(layer_id)
    if not isinstance(layer, QgsVectorLayer):
        return False
    far = layer.providerType() not in _CHEAP_PROVIDERS or (
        layer.providerType() == "ogr" and any(mark in layer.source().lower() for mark in ("http", "/vsi", "wfs:")))
    try:
        if far:
            from qgis.core import QgsWkbTypes
            copy = QgsVectorLayer(QgsWkbTypes.displayString(layer.wkbType()), "", "memory")
        else:
            copy = layer.clone()
        if copy is None:
            return False
        try:
            return _set_style(copy, left_as) and _style(copy) == now
        finally:
            copy.deleteLater()
    except Exception:  # noqa: BLE001 - the check that fails leaves the style as "changed", as before
        logger.debug("Agent undo: style not compared again", exc_info=True)
        return False


def _where(project: QgsProject, effect: Tuple[Any, ...], undo: bool) -> str:
    """"there" when the thing of a ``_CHECKED`` effect is already as wanted, "changed" when the user changed it
    since the turn (or since it was undone), "" when it is as the turn left it, its layer is gone (the kind says what
    then) or it cannot be read (put back as before these checks)."""
    wanted, left_as = (effect[2], effect[3]) if undo else (effect[3], effect[2])
    try:
        now = _now(project, effect)
    except Exception:  # noqa: BLE001 - a check that fails must not stop an undo half way
        logger.debug("Agent undo: %s not checked", effect[0], exc_info=True)
        return ""
    if now is _GONE:
        return ""
    if _same(now, wanted):
        return "there"
    if _same(now, left_as) or (effect[0] == "style" and isinstance(now, str)
                               and _style_as_left(project, effect[1], left_as, now)):
        return ""
    return "changed"


# What changes a layer itself (protected layers are left as they are); a selection or visibility only shows it.
_LAYER_CHANGES = frozenset({"added", "removed", "style", "join", "layer_name", "current_style", "edits",
                            "layer_options", "form"})


def takes_away(effect: Tuple[Any, ...], undo: bool) -> bool:
    """Whether undoing (or applying again) ``effect`` removes a layer from the project."""
    return effect[0] in ("added", "removed") and (effect[0] == "removed") != undo


def apply_effects(effects: Sequence[Tuple[Any, ...]], undo: bool, keep: FrozenSet[str] = frozenset(),
                  presence: Optional[bool] = None, edits: Optional[bool] = None,
                  close: FrozenSet[str] = frozenset(), coming: Optional[bool] = None,
                  stay: FrozenSet[str] = frozenset()) -> Tuple[List[str], List[str]]:
    """Undo (or apply again) what a turn did beside the filters: names of what changed, and of what could not, each with
    its layer and why (``core/agent/undo_report.py``).

    What would change a layer whose id is in ``keep`` (protected from the agent) is left as it is; a layer of ``stay``
    (it holds edits not saved) is left whole, its selection and its place in the tree included. ``presence``: only
    the layers added or removed (True), only the rest (False), or all (None): the layers come back before their
    filters, and a selection after them (a filter empties it). ``edits``: only the edits (True), all but them (False),
    or all (None): undone, they go before the filters (a layer being edited refuses a filter). ``close``: the ids of
    the layers whose filter is restored next: undone, such a layer leaves the editing mode the turn put it in
    (``_closable``), and its edits can no longer be applied again; any other layer stays in editing mode, where
    applying the turn again finds its commands. ``coming``, among the layers added or removed: only those that come
    back (True) or only those that go away (False): a layer goes away once the filters are restored, never before (a
    filter that refuses must leave it in the project, as it is).
    """
    project = QgsProject.instance()
    done, left = _Names(), _Names(FAILED)
    stayed: Dict[str, str] = {}  # the panels left as the user has them: {id: title}
    leaving = {effect[1] for effect in effects if takes_away(effect, undo) and effect[1] not in keep | stay}
    ordered = [effect for effect in (reversed(effects) if undo else effects)
               if effect[0] not in ("direct", "tabs", "rows", "dashboard", "local_copy")]
    # « Filter directly » writes the panels too: after them, whichever way (their own effect checks what they hold),
    # and once for the steps that changed it, from what the first found to what the last left
    directs = [effect for effect in effects if effect[0] == "direct"]
    if directs and directs[0][2] != directs[-1][3]:
        ordered.append(("direct", "", directs[0][2], directs[-1][3]))
    # The panels at once, whatever the number of steps, where the last of these would
    panels = [effect for effect in ordered if effect[0] == "modules"]
    if panels:
        ordered = [effect if effect[0] != "modules" else ("modules", "", panels) for effect in ordered
                   if effect[0] != "modules" or effect is panels[-1]]
    # The tabs last, once the panels are there or gone, all the steps together, from what they are now
    tabs = [effect for effect in (reversed(effects) if undo else effects) if effect[0] == "tabs"]
    tabs_now = _tab_order() if tabs else None
    if tabs_now is not None:
        ordered.append(("tabs", "", tabs_now, tabs))
    # Then the widgets in their order in each panel, once the panels hold them again
    ordered.extend(effect for effect in (reversed(effects) if undo else effects) if effect[0] == "rows")
    # The page of the panels window last, all the steps together, from what it is now: the panels read again put it back
    # as the project keeps it, their widgets are what its tiles hold
    pages = [effect for effect in (reversed(effects) if undo else effects) if effect[0] == "dashboard" and effect[2]]
    if pages:
        ordered.append(("dashboard", "", _dashboard(), pages))
    ordered.extend(effect for effect in effects if effect[0] == "dashboard" and not effect[2])
    # Done again, what changes the panels gives a layout to a project that has none, as the call did (``_follow_again``)
    arranged = any(effect[0] in ("modules", "tabs", "rows", "dashboard") for effect in ordered)
    found = _without_layout() if arranged and not undo else None
    panels_left = False  # the panels could not be put back: nor the page that holds them
    rows_left = False  # the widgets of a panel stayed as the user has them: said once, and the others still go back
    for effect in ordered:
        kind, layer_id = effect[0], effect[1]
        done.of = left.of = layer_id
        if presence is not None and (kind in ("added", "removed")) != presence:
            continue
        if kind not in ("added", "removed") and layer_id in leaving and project.mapLayer(layer_id) is None:
            continue  # what the turn did to a layer this very undo (or redo) removed: nothing left to put back
        if edits is not None and (kind == "edits") != edits:
            continue
        if coming is not None and kind in ("added", "removed") and takes_away(effect, undo) == coming:
            continue
        if layer_id in stay:
            left.append(project.mapLayer(layer_id).name(), UNSAVED)
            continue
        if kind in _LAYER_CHANGES and layer_id in keep:
            layer = project.mapLayer(layer_id)
            if layer is not None or len(effect) > 4:  # one that is gone may have no name left to say
                left.append(layer.name() if layer is not None else effect[4], PROTECTED)
            continue
        try:
            if kind in _CHECKED:
                where = _where(project, effect, undo)
                if where == "changed":
                    left.append(_as_left(project, effect), CHANGED)
                if where:  # already as wanted: nothing done, nothing to say
                    continue
            if kind in ("added", "removed"):
                definition, place = effect[2], effect[3]
                bring_back = (kind == "removed") == undo
                if bring_back:
                    if _bring_back(project, layer_id, definition, place):
                        done.append(project.mapLayer(layer_id).name())
                    else:
                        left.append(effect[4] if len(effect) > 4 else layer_id, FAILED if definition else MEMORY)
                else:
                    layer = project.mapLayer(layer_id)
                    if layer is not None:
                        done.append(layer.name())
                        project.removeMapLayer(layer_id)
            elif kind == "selection":
                layer = project.mapLayer(layer_id)
                if isinstance(layer, QgsVectorLayer):
                    layer.selectByIds(list(effect[2] if undo else effect[3]))
                    done.append(layer.name())
            elif kind == "visibility":
                node = project.layerTreeRoot().findLayer(layer_id)
                if node is not None:
                    node.setItemVisibilityChecked(bool(effect[2] if undo else effect[3]))
                    done.append(node.name())
            elif kind == "project_crs":
                from ..public_api.project_control import crs_from_definition
                wanted = crs_from_definition(effect[2] if undo else effect[3])
                if wanted.isValid() or not (effect[2] if undo else effect[3]):
                    project.setCrs(wanted)
                    done.append(_crs_label())
                else:
                    left.append(_crs_label())
            elif kind == "layout_state":
                from ..public_api.layouts import fingerprint, fingerprint_of_xml, layout_from_xml
                manager = project.layoutManager()
                layout = manager.layoutByName(effect[4])
                left_as = effect[3] if undo else effect[2]
                if layout is None:
                    left.append(effect[4], CHANGED)
                elif fingerprint(layout) != fingerprint_of_xml(left_as):
                    # Changed in the designer since the turn (2026-11-22, review): the user's own work stays, and
                    # the layout is named among what is left as it is.
                    left.append(effect[4], CHANGED)
                else:
                    manager.removeLayout(layout)
                    (done if layout_from_xml(effect[2] if undo else effect[3]) else left).append(effect[4])
            elif kind == "layout_item":
                from ..public_api.charts import find_item, remove_item, restore_item
                if undo:
                    if remove_item(effect[4], effect[3]):
                        done.append(effect[4])
                    else:
                        left.append(effect[4], CHANGED)  # the user removed it, or its layout
                elif find_item(effect[4], effect[3]) is None:
                    (done if restore_item(effect[4], effect[2]) else left).append(effect[4])
                else:
                    done.append(effect[4])
            elif kind == "layout":
                from ..public_api.layouts import fingerprint, fingerprint_of_xml
                manager = project.layoutManager()
                layout = manager.layoutByName(effect[4])
                if undo:
                    if layout is None:
                        done.append(effect[4])  # the user removed it meanwhile: nothing to take away
                    elif fingerprint(layout) != fingerprint_of_xml(effect[2]):
                        # Retouched in the designer, or another layout of the same name made since the turn made
                        # it (audit of 2026-11-24): their work stays, named among what is left as it is.
                        left.append(effect[4], CHANGED)
                    else:
                        manager.removeLayout(layout)
                        done.append(effect[4])
                elif layout is None:
                    from ..public_api.layouts import layout_from_xml
                    (done if layout_from_xml(effect[2]) else left).append(effect[4])
                else:
                    left.append(effect[4], CHANGED)  # another layout took its name meanwhile
            elif kind == "edits":
                layer = project.mapLayer(layer_id)
                start, end = (effect[3], effect[2]) if undo else (effect[2], effect[3])
                stack = layer.undoStack() if isinstance(layer, QgsVectorLayer) and layer.isEditable() else None
                # Only over the commands of the turn: saved, discarded or edited since, the layer is left as it is.
                if stack is not None and stack.index() == start and stack.count() >= max(start, end):
                    stack.setIndex(end)
                    if undo and layer_id in close and _closable(layer, effect):
                        layer.rollBack()  # out of the editing mode the turn opened: a filter can change again
                    layer.triggerRepaint()
                    done.append(layer.name())
                else:  # also applying again after an undo that left the editing mode: its undo stack went with it
                    left.append(effect[4] if len(effect) > 4 else layer_id,
                                CHANGED if undo or stack is not None else UNEDITED)
            elif kind == "join":
                from ..public_api.fields_joins import add_join, remove_join
                layer = project.mapLayer(layer_id)
                spec = effect[2]
                present = isinstance(layer, QgsVectorLayer) and any(
                    join.joinLayerId() == spec["join_layer_id"] for join in layer.vectorJoins())
                # A join the turn added goes with an undo; one QGIS took away with the layer removed comes back.
                wanted = (effect[3] == "removed") == undo
                if not isinstance(layer, QgsVectorLayer):
                    left.append(effect[4], CHANGED)  # removed since
                elif not wanted:
                    if present:
                        remove_join(layer, spec["join_layer_id"])
                    done.append(layer.name())
                elif present or add_join(layer, spec):
                    done.append(layer.name())
                else:
                    left.append(layer.name())  # the join layer went away meanwhile
            elif kind == "relation":
                manager = project.relationManager()
                document = QDomDocument()
                document.setContent(effect[2])
                relation_id = document.documentElement().firstChildElement("relation").attribute("id")
                # One the turn added goes with an undo; one it removed, or QGIS took away with a layer the turn
                # removed, goes when the turn is applied again (QGIS takes it away with its layer by itself).
                if (effect[3] == "added") == undo:
                    if relation_id in manager.relations():
                        manager.removeRelation(relation_id)
                    done.append(effect[4])
                elif relation_id in manager.relations():
                    done.append(effect[4])
                else:
                    relation = _relation_of(project, effect[2])
                    if relation.isValid():
                        manager.addRelation(relation)
                        done.append(effect[4])
                    else:
                        left.append(effect[4])  # one of its layers did not come back
            elif kind == "tree":
                _set_tree_state(project, effect[2] if undo else effect[3], stay)
                done.append(_tree_label())
            elif kind == "layer_name":
                layer = project.mapLayer(layer_id)
                if layer is not None:
                    layer.setName(effect[2] if undo else effect[3])
                    done.append(layer.name())
                else:
                    left.append(effect[3] if undo else effect[2], CHANGED)  # removed since
            elif kind == "bookmarks":
                from ..public_api.layer_tree import set_bookmarks_xml
                (done if set_bookmarks_xml(effect[2] if undo else effect[3]) else left).append(_bookmarks_label())
            elif kind == "themes":
                from ..public_api.layer_tree import set_themes_xml
                (done if set_themes_xml(effect[2] if undo else effect[3]) else left).append(_themes_label())
            elif kind == "current_style":
                layer = project.mapLayer(layer_id)
                manager = layer.styleManager() if layer is not None else None
                if manager is not None and manager.setCurrentStyle(effect[2] if undo else effect[3]):
                    done.append(layer.name())
                elif layer is not None:
                    left.append(layer.name())
            elif kind == "modules":
                panels_left = True  # until they are, an error included
                changed = _panels_back(project, effect[2], undo, stayed)
                panels_left = changed is None
                if changed is None:
                    left.append(_modules_label())
                elif changed[0] or changed[1] and tabs_now is None:  # only moved, they are said with their tabs
                    done.append(_modules_label())
            elif kind == "tabs":
                import json
                from ..public_api.panel_options import running_dock
                from ...core.modules.model import section_key
                editor, label = getattr(running_dock(), "_fm_layout_editor", None), _modules_label()
                if editor is None or label in left and label not in done:
                    continue  # the panels could not be put back (a layout edited): nor their tabs
                # Redo of what was just undone gives the tabs back as they were found then, and so on: the place the
                # user had given to a panel that left comes back with it
                same = frozenset(id(one) for one in effect[3])  # of effects that the entry holds: nothing else has them
                changes = _TABS_FOUND[(undo, same)][1] if (undo, same) in _TABS_FOUND else [
                    tuple(json.loads(text) for text in ((one[3], one[2]) if undo else (one[2], one[3])))
                    for one in effect[3]]
                editor.tabs_back(effect[2], changes, {section_key(name) for name in stayed})
                # A panel that came as the panels were read again (``_panels_back``) is no part of this move either
                ours = {key for order in (effect[2], *(order for change in changes for order in change))
                        for line in order.values() for key in line}
                now = {zone: [key for key in line if key in ours] for zone, line in editor.tab_order().items()}
                wanted = changes[-1][1]
                if now != effect[2]:
                    _TABS_FOUND.pop((undo, same), None)
                    _TABS_FOUND[(not undo, same)] = (effect[3], [(now, effect[2])])
                    for old in list(_TABS_FOUND)[:-TABS_FOUND]:
                        del _TABS_FOUND[old]
                    done.extend([] if label in done else [label])
                elif label not in done and not stayed and any(  # named already with the panels left to the user
                        [key for key in now[zone] if key in line] != [key for key in line if key in now[zone]]
                        for zone, line in wanted.items() if any(was[zone] != to[zone] for was, to in changes)):
                    left.append(label, CHANGED)  # moved by the user since
            elif kind == "rows":
                import json
                from ..public_api.panel_options import running_dock
                from ...core.modules.model import section_key
                back = getattr(getattr(running_dock(), "_fm_layout_editor", None), "rows_back", None)
                label = _modules_label()
                if not callable(back) or label in left and label not in done and not rows_left:
                    continue  # the panels could not be put back (a layout edited): nor their widgets in their order
                if effect[4] in {section_key(name) for name in stayed}:
                    continue  # a panel left as the user has it keeps its widgets where they are
                was, to = (json.loads(text) for text in ((effect[3], effect[2]) if undo else (effect[2], effect[3])))
                found = back(effect[4], was, to)
                if found == "back" and label not in done:
                    done.append(label)
                elif found == "left" and label not in done and label not in left:
                    # Moved by the user since, or a layout session is open: they stay, and it is said (as the tabs)
                    left.append(label, CHANGED)
                    rows_left = True
            elif kind == "dashboard":
                import json
                from ..modules import store
                from ..public_api.panel_options import running_dock
                from .dashboard_page import put_back
                from ...core.modules import page_state
                from ...core.modules.model import section_key
                dock, label = running_dock(), _dashboard_label()
                editor = getattr(dock, "_fm_layout_editor", None)
                if not effect[2] or panels_left or editor is not None and editor.editing is True:
                    # Not read when the turn set it, nor now; its panels did not come back; or a layout session is open,
                    # whose Discard puts the panels back as it found them
                    if label not in left:
                        left.append(label, FAILED)
                    continue
                changes = [tuple(json.loads(text) for text in ((one[3], one[2]) if undo else (one[2], one[3])))
                           for one in effect[3]]
                titles = {section_key(panel["id"]): panel["title"] for panel in store.read_modules(project)}
                wanted, moved, page_left = page_state.taken_back(
                    effect[2], changes, {section_key(name) for name in stayed})
                back = put_back(dock, wanted)
                if wanted != effect[2] and back:
                    done.append(label)
                for key in (key for key in moved if key in titles):
                    left.append(titles[key], CHANGED)  # put elsewhere by the user since
                if page_left:
                    left.append(label, CHANGED)  # by the user since
                elif not back:
                    left.append(label, FAILED)  # the window or the project did not take it
            elif kind == "direct":
                from ..modules import store
                from ...core.modules import model
                from ..public_api.panel_options import running_dock
                label, wanted = _direct_label(), effect[2] if undo else effect[3]
                if store.direct(project) != (effect[3] if undo else effect[2]):
                    left.append(label, CHANGED)  # set by the user since: theirs
                    continue
                controller = getattr(running_dock(), "_fm_modules", None)
                try:
                    if controller is not None:
                        # As its entry in a menu, the panels follow it; but what waits keeps waiting
                        controller.set_direct(wanted, quiet=True)
                    elif store.writable(project):
                        store.set_direct(wanted, project)
                except (model.ModuleError, RuntimeError):  # a pass running, a layout edited, a dock going away
                    pass
                # A dock still loading the panels takes nothing: said as left
                (done if store.direct(project) == wanted else left).append(label)
            elif kind == "widgets":
                # The dashboard of AGENT is a custom panel since 2026-12-13: what its widgets did is not taken back
                # nor said, the filters and the rest of the turn are (an old turn still undoes).
                continue
            elif kind == "favorite":
                service = _favorites_service()
                data = effect[2]
                found = (_turn_favorite(service, data) if service is not None else None)
                if service is None or (found is not None) != undo:  # no plugin, or already as wanted
                    pass
                elif undo and not _same_favorite(found, data):  # renamed or re-written since: the user's
                    left.append(effect[4], CHANGED)
                elif undo:
                    (done if service.remove_favorite(found.id) else left).append(effect[4])
                elif service.get_favorite_by_name(data["name"]) is not None:  # another one took its name meanwhile
                    left.append(effect[4], CHANGED)
                else:
                    (done if service.restore_favorite(data) else left).append(effect[4])
            elif kind == "recipes":
                from .recipes_store import read_recipes, write_recipes
                from ...core.agent.recipes import dumps as recipes_dumps, parse as recipes_parse
                # Kept or removed from the menu since: that is the user's, left as it is.
                if recipes_dumps(read_recipes(project)) != (effect[3] if undo else effect[2]):
                    left.append(_recipes_label(), CHANGED)
                else:
                    write_recipes(recipes_parse(effect[2] if undo else effect[3]), project)
                    done.append(_recipes_label())
            elif kind == "settings":
                import json
                from .plugin_settings import apply_values, current_values, settings_rows
                from ...core.agent.settings_reference import refusal
                wanted, expected = json.loads(effect[2] if undo else effect[3]), json.loads(effect[3] if undo else effect[2])
                allowed = {row.path for row in settings_rows() if not refusal(row)}
                # A setting the user changed since is theirs: left as it is, the others put back. Never one the
                # agent may not change, whatever the history holds.
                now = current_values(wanted)
                kept = {path: value for path, value in wanted.items()
                        if path in allowed and now.get(path) == expected.get(path)}
                try:
                    apply_values(kept)
                except Exception:  # apply_settings put the configuration back: the history stays in step
                    logger.warning("Agent undo: settings of FilterMate not restored", exc_info=True)
                    left.append(_settings_label())
                else:
                    (done if len(kept) == len(wanted) else left).append(
                        _settings_label(), "" if len(kept) == len(wanted) else CHANGED)
            elif kind in ("layer_options", "export_options"):
                import json
                from ..public_api.panel_options import restore_export_state, restore_layer_state, running_dock
                state = json.loads(effect[2] if undo else effect[3])
                if kind == "layer_options":
                    (done if restore_layer_state(running_dock(), layer_id, state) else left).append(effect[4])
                else:
                    (done if restore_export_state(running_dock(), state) else left).append(_export_options_label())
            elif kind == "exploring":
                import json
                from ..public_api.exploring_drive import replay
                from ..public_api.panel_options import running_dock
                outcome = replay(running_dock(), json.loads(effect[2]), undo)
                if outcome == "done":
                    done.append(_exploring_label())
                elif outcome:  # "" when the panel is already as wanted: nothing done, nothing to say
                    left.append(_exploring_label(), CHANGED)
            elif kind == "notes":
                from .project_notes_store import read_notes, write_notes
                from ...core.agent.project_notes import rebased as rebased_notes
                write_notes(rebased_notes(read_notes(project), effect[3] if undo else effect[2],
                                          effect[2] if undo else effect[3]), project)
                done.append(_notes_label())
            elif kind == "form":
                layer = project.mapLayer(layer_id)
                if isinstance(layer, QgsVectorLayer) and _set_style(layer, effect[2] if undo else effect[3],
                                                                    _form_categories()):
                    done.append(layer.name())
                elif layer is not None:
                    left.append(layer.name())
                else:
                    left.append(effect[4], CHANGED)  # removed since
            elif kind == "style":
                layer = project.mapLayer(layer_id)
                if layer is not None and _set_style(layer, effect[2] if undo else effect[3]):
                    done.append(layer.name())
                elif layer is not None:
                    left.append(layer.name())
        except RuntimeError:
            logger.debug("Agent undo: %s of %s not applied", kind, layer_id, exc_info=True)
            left.append(_left_name(project, effect))
        except Exception:  # noqa: BLE001 - one effect that fails must not stop the others, nor the undo half way
            logger.warning("Agent undo: %s not put back", kind, exc_info=True)
            left.append(_left_name(project, effect))
    if arranged and undo:
        _follow_again()
    elif found is not None:
        _layout_of_turn(found)
    left.of = ""
    for title in stayed.values():  # once each, though several calls changed them
        left.append(title, CHANGED)
    label = _settings_label()  # one settings effect per step: their label once
    return _once(done, label), _once(left, label)


def _once(names: List[str], label: str) -> List[str]:
    kept, seen = [], False
    for name in names:
        if name == label:
            if seen:
                continue
            seen = True
        kept.append(name)
    return kept
