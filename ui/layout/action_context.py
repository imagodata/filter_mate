"""The active project tab served by the dock's original action buttons."""

MODULE_ACTIONS = {
    "filter": "pushButton_action_filter", "undo": "pushButton_action_undo_filter",
    "redo": "pushButton_action_redo_filter", "unfilter": "pushButton_action_unfilter",
}


def active_module_id(dock):
    editor = getattr(dock, "_fm_layout_editor", None)
    context = getattr(editor, "_context", None)
    if isinstance(context, str):
        return context[7:] if context.startswith("module_") else None
    controller = getattr(dock, "_fm_modules", None)
    active = getattr(controller, "active_id", None)
    value = active() if callable(active) else None
    return value if isinstance(value, str) and value else None


def section_open(dock, key):
    """Whether ``key`` is offered and in view. A section of the lower stack is a page of it (``is_open`` knows those of
    the upper one), or a panel of its own that must be on screen. Without the sections, all of the dock is in view."""
    sections = getattr(dock, "_fm_sections", None)
    if sections is None:
        return True
    if not sections.section_shown(key):
        return False
    if key in getattr(sections, "detached", ()) or key == "exploring":
        return bool(sections.is_open(key))
    return sections.bottom_key() == key


def take_module_action(dock, command):
    """The custom panels take ``command`` of the action bar: the one that has the buttons, and for Undo and Redo any of
    them, whose filters are one history with those of the dock (HistoryController.focus). False: the dock takes it."""
    module_id = active_module_id(dock)
    if command not in MODULE_ACTIONS:
        return False
    if command in ("undo", "redo"):
        agent = getattr(dock, "undo_walks_agent", None)
        if callable(agent) and agent(command == "redo") is True:
            return False  # AGENT is open over the panel, and its last step is the newest one
        walks = getattr(dock, "undo_walks", None)
        where, takes = walks()[command == "redo"] if callable(walks) else ("", None)
        if module_id is None and where != "panels":
            return False
        if module_id is not None and where in ("vector", "coverage", "unfilter") and takes:
            return False  # a filter of the dock is newer than those of the panels
    elif module_id is None:
        return False
    dock._fm_modules.act(module_id, command)
    return True
