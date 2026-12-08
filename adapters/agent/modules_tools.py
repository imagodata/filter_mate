"""Agent tools create the same project descriptions the dock consumes."""
from ...core.agent.tool_executor import ToolFailure
from ...core.modules import kinds, model
from ...core.modules.errors import WidgetError
from ..modules import rows, runner, store

EDITING_REFUSAL = ("The user is rearranging the panels of FilterMate: the custom tabs cannot change until they finish "
                   "editing the layout. Nothing was changed; try again later.")


def summary(modules, share_values=True):
    return [dict(id=tab["id"], title=tab["title"], place=tab["place"], layout=tab.get("layout", "rows"), rows=[
        dict({key: row.get(key, True if key == "on" else "") for key in
              ("id", "kind", "title", "layer_name", "on")},
             **(kinds.get(row.get("kind")).summary(row, share_values) if kinds.get(row.get("kind")) else {}))
        for row in tab["rows"]]) for tab in modules]


class ModuleTools:
    def __init__(self, dock, protection):
        self.dock, self.protection = dock, protection

    def _save(self, modules):
        controller = getattr(self.dock, "_fm_modules", None)
        if controller is None:
            raise ToolFailure("The custom tabs of the dock are unavailable.")
        try:
            saved = controller.save(modules)
            if store.read_modules() != (saved if isinstance(saved, list) else modules):
                raise ToolFailure("The custom tabs could not be saved in this project.")
        except model.ModuleError as exc:
            raise ToolFailure(str(exc)) from None

    def _release(self, tab):
        if not tab.get("applied"):
            return
        for layer_id in tab["applied"]:
            name = self.protection.name_of(layer_id)
            if name is not None:
                raise ToolFailure(f"{name!r} is protected from the agent: its tab filter cannot be removed.")
        result = runner.unfilter(tab)
        if result.error:
            raise ToolFailure(result.error)

    @staticmethod
    def _panel(modules, given):
        """The id of the panel ``given`` names: its id, or its title when one panel alone bears it."""
        if any(tab["id"] == given for tab in modules):
            return given
        named = [tab["id"] for tab in modules if tab["title"].casefold() == str(given).strip().casefold()]
        if len(named) == 1:
            return named[0]
        if not modules:
            raise ToolFailure("This project has no custom panel yet: make one with create_module.")
        listed = ", ".join(f"{tab['id']} ({tab['title']})" for tab in (
            [tab for tab in modules if tab["id"] in named] or modules))
        raise ToolFailure((f"Several custom panels are titled {given!r}: give the id of one of " if named else
                           f"No custom panel {given!r}. Give the id of one of ") + listed + ".")

    def run(self, name, arguments, share_values=True):
        editor = getattr(self.dock, "_fm_layout_editor", None)
        if editor is not None and editor.editing is True:
            # Any session: its Discard puts the custom tabs back as they were, and its Undo would take this change.
            raise ToolFailure(EDITING_REFUSAL)
        modules = store.read_modules()
        if not store.writable():
            raise ToolFailure("This project uses a newer custom tab format.")
        module_id = arguments.get("module_id", arguments.get("module", ""))
        if name in ("set_module", "remove_module", "create_widget"):
            module_id = self._panel(modules, module_id)
        made = None
        try:
            if name == "create_module":
                tab = model.make_module(modules, arguments.get("title", ""), arguments.get("place", "bottom"),
                                        arguments.get("icon", model.DEFAULT_ICON), arguments.get("layout", "rows"))
                modules = model.with_module(modules, tab)
                module_id = tab["id"]
            elif name == "set_module":
                modules = model.changed_module(modules, module_id, **{
                    key: value for key, value in arguments.items() if key != "module_id"})
            elif name == "remove_module":
                self._release(next(tab for tab in modules if tab["id"] == module_id))
                modules = model.without_module(modules, module_id)
            elif name == "create_widget":
                row = rows.create_row(modules, module_id, **{key: value for key, value in arguments.items()
                                                            if key not in ("module", "position")})
                modules = model.with_row(modules, module_id, row, arguments.get("position"))
                made = row["id"]
            elif name == "remove_widget":
                module_id = arguments["widget_id"].split(".")[0]
                modules = model.without_row(modules, arguments["widget_id"])
            else:
                raise ToolFailure("Unknown custom tab tool.")
            self._save(modules)
        except (WidgetError, model.ModuleError, ValueError) as exc:
            raise ToolFailure(str(exc)) from None
        descriptions = summary(modules, share_values)
        answer = {"modules": descriptions}
        if name != "remove_module":
            answer["module"] = next(tab for tab in descriptions if tab["id"] == module_id)
        if made is not None:  # the row this call made: with a position it is not the last of its panel
            answer["widget"] = next(row for row in answer["module"]["rows"] if row["id"] == made)
        return answer
