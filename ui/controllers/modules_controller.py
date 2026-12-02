"""Project tabs in the dock; their edits are saved without applying filters."""
from qgis.core import QgsFeedback, QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QCursor
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget, QWidgetAction

from ...adapters.modules import store
from ...core.modules import model
from ...core.modules.apply_plan import status
from ..layout.section_registry import REGISTRY, Section
from ..widgets.module_tab import ModuleTab


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def menu_label(command, place):
    if command == "rename":
        return _tr("Rename…")
    if command == "delete":
        return _tr("Delete this tab")
    return _tr("Move to the top") if place == "bottom" else _tr("Move to the bottom")


class ModulesController(QObject):
    def __init__(self, dock, driver):
        super().__init__(dock)
        self._dock, self._driver = dock, driver
        self._tabs, self._menus, self._rendered = {}, [], {}
        self._generation, self._loading, self._closed = 0, False, False
        self._feedback = None
        self._project = QgsProject.instance()
        self._project.cleared.connect(self.reload)
        self._project.readProject.connect(self.reload)
        driver.layer_changed.connect(self._layer_changed)
        dock._fm_sections.on_reordered = self.reorder
        self.reload()
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(500)
        self._status_timer.timeout.connect(self.refresh_status)
        self._status_timer.start()

    def modules(self):
        return store.read_modules()

    def _layer_changed(self, layer_id):
        for tab in list(self._tabs.values()):
            for row in tab.widgets():
                if row.get("kind") == "cross" and row.get("layer_id") == layer_id:
                    tab.control(row["id"]).refill()
        self.refresh_status()

    def tab(self, module_id):
        return self._tabs.get(module_id)

    def _close_menus(self):
        for menu in list(self._menus):
            try:
                menu.close()
            except RuntimeError:
                pass
        self._menus.clear()

    def _remove(self, module_id):
        tab = self._tabs.pop(module_id)
        self._rendered.pop(module_id, None)
        tab.blockSignals(True)
        self._driver.remove_host(tab.host_id())
        self._dock._fm_sections.remove_section(tab.host_id())
        tab.hide()
        tab.deleteLater()

    def reload(self, *_args):
        if self._closed:
            return
        self._generation += 1
        if self._feedback is not None:
            self._feedback.cancel()
        self._loading = True
        try:
            self._close_menus()
            for module_id in list(self._tabs):
                self._remove(module_id)
            self._sync(self.modules())
        finally:
            self._loading = False

    def _sync(self, modules):
        wanted = {module["id"] for module in modules}
        for module_id in set(self._tabs) - wanted:
            self._remove(module_id)
        sections = self._dock._fm_sections
        for module in modules:
            module_id, key = module["id"], model.section_key(module["id"])
            tab = self._tabs.get(module_id)
            if tab is None:
                tab = ModuleTab(module, self._dock._icon_manager, self._dock)
                tab.layer_resolver = store.layer_of
                tab.set_module(module)
                self._tabs[module_id] = tab
                generation = self._generation
                tab.changed.connect(lambda row, token=generation, page=tab: self._row_changed(token, page, row))
                tab.shown.connect(lambda host=key: self._driver.host_shown(host))
                tab.command.connect(lambda command, page=tab: self.run(page.module_id(), command))
                tab.cancel_requested.connect(self.cancel)
                sections.add_section(Section(key, module["title"], module["icon"], module["place"], custom=True), tab)
                self._driver.add_host(tab)
            elif self._rendered.get(module_id) != module:
                tab.set_module(module)
                section = REGISTRY.get(key)
                if (section.title, section.stack, section.icon) != (module["title"], module["place"], module["icon"]):
                    sections.change_section(key, title=module["title"], stack=module["place"], icon=module["icon"])
                self._driver.refresh(key)
            self._rendered[module_id] = model._copy(module)
        self._order(modules)

    def _order(self, modules):
        keys = [model.section_key(module["id"]) for module in modules]
        REGISTRY.reorder(keys)
        sections = self._dock._fm_sections
        for rail, stack in ((sections.top_rail, "top"), (sections.bottom_rail, "bottom")):
            plugin = [key for key in rail.sections() if REGISTRY.get(key) is not None and not REGISTRY.get(key).custom]
            rail.set_sections(plugin + [model.section_key(m["id"]) for m in modules if m["place"] == stack])
        sections.refresh_rails()

    def save(self, modules):
        if self._closed or self._loading:
            return
        if self._feedback is not None and not getattr(self, "_saving_result", False):
            raise model.ModuleError("Wait for this tab's filtering operation to finish.")
        if not store.writable():
            raise model.ModuleError(_tr("This project uses a newer custom tab format."))
        checked = []
        for module in modules:
            checked = model.with_module(checked, module)
        if not store.write_modules(checked) and store.read_modules() != checked:
            raise model.ModuleError(_tr("The custom tabs could not be saved in this project."))
        self._sync(checked)

    def _row_changed(self, generation, tab, row):
        if self._closed or self._loading or generation != self._generation or self._tabs.get(tab.module_id()) is not tab:
            return
        try:
            self.save(model.replaced_row(self.modules(), row))
        except model.ModuleError as exc:
            saved = next((module for module in self.modules() if module["id"] == tab.module_id()), None)
            if saved is not None:
                tab.set_module(saved)
            tab.set_status(str(exc), error=True)

    def rename(self, module_id, title):
        self.save(model.changed_module(self.modules(), module_id, title=title))

    def move(self, module_id, place):
        self.save(model.changed_module(self.modules(), module_id, place=place))

    def delete(self, module_id):
        module = next(item for item in self.modules() if item["id"] == module_id)
        if module.get("applied"):
            from ...adapters.modules.runner import unfilter
            result = unfilter(module)
            if result.error:
                raise model.ModuleError(result.error)
        self.save(model.without_module(self.modules(), module_id))

    def cancel(self):
        if self._feedback is not None:
            self._feedback.cancel()

    def refresh_status(self):
        if self._closed or self._feedback is not None:
            return
        from ...adapters.modules import runner
        for module in self.modules():
            tab = self.tab(module["id"])
            if tab is None:
                continue
            tab.buttons["undo"].setEnabled(runner.can_undo(module["id"]))
            tab.buttons["redo"].setEnabled(runner.can_redo(module["id"]))
            subsets = {key: self._project.mapLayer(key).subsetString() or "" for key in module.get("applied", {})
                       if self._project.mapLayer(key) is not None}
            state = status(module, subsets)
            if not tab._status.property("error"):
                tab.set_status(_tr("Filter applied · {count} layer(s)").format(count=len(module["applied"]))
                               if state == "applied" else _tr("The layers no longer carry this filter")
                               if state == "changed" else "")

    def run(self, module_id, command, confirmed=False):
        if self._closed or self._feedback is not None or command not in ("filter", "unfilter", "undo", "redo"):
            return None
        from ...adapters.modules import runner
        tab = self.tab(module_id)
        if tab is None:
            return None
        for row in tab.widgets():
            control = tab.control(row["id"])
            if hasattr(control, "flush"):
                control.flush()
        module = next(item for item in self.modules() if item["id"] == module_id)
        if command == "filter" and not confirmed:
            targets = [store.layer_of(target) for row in module["rows"] if row.get("kind") == "cross"
                       and row.get("on", True) and row.get("chosen") for target in row["targets"]]
            slow = [layer.name() for layer in targets if layer is not None and layer.featureCount() > runner.SLOW_KEPT]
            if slow:
                self._confirm_filter(module_id, slow)
                return None
        generation = self._generation
        feedback = QgsFeedback()
        self._feedback = feedback
        for page in self._tabs.values():
            page.set_busy(True)
        feedback.progressChanged.connect(lambda value: tab.progress.setValue(int(value))
                                         if not self._closed and generation == self._generation
                                         and self.tab(module_id) is tab else None)
        try:
            if command == "filter":
                result = runner.apply(module, feedback=feedback)
            elif command == "unfilter":
                result = runner.unfilter(module)
            else:
                result = getattr(runner, command)(module_id)
            if self._closed or generation != self._generation or self.tab(module_id) is not tab:
                return result
            if not result.error:
                self._saving_result = True
                try:
                    self.save(model.with_module(self.modules(), dict(module, applied=result.applied)))
                finally:
                    self._saving_result = False
            text = result.error
            if result.skipped:
                text = (text + " " if text else "") + _tr("Left as they are: {names}").format(
                    names=", ".join(result.skipped))
            tab.set_status(text, bool(text))
            return result
        finally:
            self._feedback = None
            if not self._closed:
                for page in self._tabs.values():
                    page.set_busy(False)
                self.refresh_status()

    def _confirm_filter(self, module_id, names):
        generation = self._generation
        menu = QMenu(self._dock)
        form = QWidget(menu)
        layout = QVBoxLayout(form)
        label = QLabel(_tr("This may take a while on {names}. Filter?").format(names=", ".join(dict.fromkeys(names))), form)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        confirm = QPushButton(QCoreApplication.translate("FilterMateDockWidget", "Filter"), form)
        cancel = QPushButton(_tr("Cancel"), form)
        layout.addWidget(confirm)
        layout.addWidget(cancel)
        action = QWidgetAction(menu)
        action.setDefaultWidget(form)
        menu.addAction(action)

        def accepted():
            menu.close()
            if generation == self._generation:
                self.run(module_id, "filter", confirmed=True)
        confirm.clicked.connect(accepted)
        cancel.clicked.connect(menu.close)
        self._menus.append(menu)
        menu.popup(QCursor.pos())

    def reorder(self, keys):
        if self._closed or self._loading:
            return
        modules = self.modules()
        by_key = {model.section_key(module["id"]): module for module in modules}
        order = list(dict.fromkeys(key for key in keys if key in by_key))
        if not order:
            return
        indices = [index for index, module in enumerate(modules) if model.section_key(module["id"]) in order]
        for index, key in zip(indices, order):
            modules[index] = by_key[key]
        self.save(modules)

    def menu_command(self, module_id, command):
        tab = self.tab(module_id)
        if tab is None:
            return
        if command == "move":
            section = REGISTRY.get(model.section_key(module_id))
            try:
                self.move(module_id, "bottom" if section.stack == "top" else "top")
            except model.ModuleError as exc:
                tab.set_status(str(exc), error=True)
            return
        if command not in ("rename", "delete"):
            return
        generation = self._generation
        module = next(item for item in self.modules() if item["id"] == module_id)
        menu = QMenu(self._dock)
        form = QWidget(menu)
        column = QVBoxLayout(form)
        label = QLabel(_tr("Rename…") if command == "rename" else
                       _tr("Delete “{title}”? Its filter is removed from the layers.").format(title=module["title"]), form)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        column.addWidget(label)
        field = QLineEdit(module["title"], form) if command == "rename" else None
        if field is not None:
            field.setMaxLength(model.MAX_TITLE)
            field.selectAll()
            column.addWidget(field)
        buttons = QHBoxLayout()
        cancel = QPushButton(_tr("Cancel"), form)
        confirm = QPushButton(_tr("Rename…") if command == "rename" else _tr("Delete"), form)
        confirm.setObjectName("pushButton_module_confirm")
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        column.addLayout(buttons)
        action = QWidgetAction(menu)
        action.setDefaultWidget(form)
        menu.addAction(action)

        def accepted():
            if field is not None and not field.text().strip():
                return
            if not self._closed and generation == self._generation and self.tab(module_id) is tab:
                try:
                    self.rename(module_id, field.text()) if command == "rename" else self.delete(module_id)
                except model.ModuleError as exc:
                    tab.set_status(str(exc), error=True)
                    return
            menu.close()

        confirm.clicked.connect(accepted)
        cancel.clicked.connect(menu.close)
        if field is not None:
            field.returnPressed.connect(accepted)
            field.textChanged.connect(lambda text: confirm.setEnabled(bool(text.strip())))
        self._menus.append(menu)

        def closed():
            if menu in self._menus:
                self._menus.remove(menu)
            menu.deleteLater()
        menu.aboutToHide.connect(closed)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)
        menu.popup(QCursor.pos())
        if field is not None:
            field.setFocus()

    def teardown(self):
        if self._closed:
            return
        self._closed, self._loading = True, True
        self.cancel()
        self._status_timer.stop()
        self._generation += 1
        self._driver.layer_changed.disconnect(self._layer_changed)
        self._close_menus()
        for module_id in list(self._tabs):
            self._remove(module_id)
        for name in ("cleared", "readProject"):
            try:
                getattr(self._project, name).disconnect(self.reload)
            except (RuntimeError, TypeError):
                pass
        self._dock._fm_sections.on_reordered = None
