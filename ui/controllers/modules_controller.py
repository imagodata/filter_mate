"""Project tabs in the dock; their edits are saved without applying filters."""
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt
from qgis.PyQt.QtGui import QCursor
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget, QWidgetAction

from ...adapters.modules import store
from ...core.modules import model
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
        self._project = QgsProject.instance()
        self._project.cleared.connect(self.reload)
        self._project.readProject.connect(self.reload)
        dock._fm_sections.on_reordered = self.reorder
        self.reload()

    def modules(self):
        return store.read_modules()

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
        self.save(model.without_module(self.modules(), module_id))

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
        self._generation += 1
        self._close_menus()
        for module_id in list(self._tabs):
            self._remove(module_id)
        for name in ("cleared", "readProject"):
            try:
                getattr(self._project, name).disconnect(self.reload)
            except (RuntimeError, TypeError):
                pass
        self._dock._fm_sections.on_reordered = None
