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
    module_id = active_module_id(dock)
    if module_id is None or command not in MODULE_ACTIONS:
        return False
    walks = getattr(dock, "undo_walks_agent", None)
    if command in ("undo", "redo") and callable(walks) and walks(command == "redo") is True:
        return False  # AGENT is open over the panel, and its last step is the newest one
    dock._fm_modules.act(module_id, command)
    return True
