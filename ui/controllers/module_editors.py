"""Persistent settings forms inside custom rows, governed by the existing layout session."""
import logging

from qgis.PyQt.QtCore import QCoreApplication, QPoint, QTimer
from qgis.PyQt.QtWidgets import QCheckBox, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget, QWidgetAction

from ...core.modules import kinds, model
from ...core.modules.errors import WidgetError

logger = logging.getLogger("FilterMate.Modules")
EDIT_DELAY_MS = 400
_PARAMETERS = ("kind", "layer_id", "field", "title", "show_title", "aggregate", "mode", "expression", "key",
               "targets", "settings", "filter_source", "display")


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def _parameters(row):
    return {name: model._copy(row[name]) for name in _PARAMETERS if name in row}


class ModuleEditors:
    def __init__(self, controller):
        self.controller = controller
        self.forms = {}
        self._drafts = {}
        self._refreshing = self._saving = False

    def form(self, row_id):
        return self.forms.get(row_id)

    def draft(self, module_id):
        return self._drafts.get(module_id)

    def _active(self, form):
        ctrl = self.controller
        tab = ctrl.tab(form._module_id)
        registered = (self.forms.get(form._row_id) is form if form._row_id
                      else self._drafts.get(form._module_id) is form)
        return (registered and not ctrl._closed and not ctrl._loading and form._generation == ctrl._generation and tab is not None
                and ctrl._editing(ctrl._widget_host(form._module_id, form._row_id)))

    def _make(self, tab, row=None, kind=""):
        from ..dialogs.module_editor import WidgetEditor
        ctrl = self.controller
        current = getattr(ctrl._dock, "current_layer", None)
        default = current.id() if current is not None else ""
        form = WidgetEditor(row, tab, project=ctrl._project, embedded=True, kind=kind,
                            exploring=ctrl._exploring_of, default_layer=default)
        form._row_id = row["id"] if row is not None else ""
        form._module_id, form._generation = tab.module_id(), ctrl._generation
        form._saved_parameters = _parameters(row or {})
        form._saved_description = model._copy(form.description())
        form._dirty = False
        form._apply_timer = QTimer(form)
        form._apply_timer.setSingleShot(True)
        form._apply_timer.setInterval(EDIT_DELAY_MS)
        form._apply_timer.timeout.connect(lambda: self.commit(form))
        form.edited.connect(lambda: self._edited(form))
        # Kept for accessibility/keyboard callers of the common form; there is no per-widget Save button.
        form.submitted.connect(lambda: self.commit(form, force=True))
        return form

    def _edited(self, form):
        if self._active(form):
            form._dirty = True
            form._apply_timer.start()

    def refresh(self):
        ctrl = self.controller
        if self._refreshing or self._saving or ctrl._closed or ctrl._loading:
            return
        layout = getattr(ctrl._dock, "_fm_layout_editor", None)
        if layout is not None and (layout.restoring or layout._project_changing or layout._updating_modules):
            return
        self._refreshing = True
        try:
            wanted = {}
            for module in ctrl.modules():
                for row in module["rows"]:
                    if kinds.get(row.get("kind")) is None:
                        continue
                    host = ctrl._widget_host(module["id"], row["id"])
                    layout = getattr(ctrl._dock, "_fm_layout_editor", None)
                    tab = ctrl.tab(module["id"])
                    editing = layout.is_editing(host) if layout is not None else tab._local_editing
                    if editing:
                        wanted[row["id"]] = (tab, row)
            for row_id, form in list(self.forms.items()):
                current = wanted.get(row_id)
                if current is None or _parameters(current[1]) != form._saved_parameters:
                    self._close(form)
            for row_id, (tab, row) in wanted.items():
                form = self.forms.get(row_id)
                if form is None:
                    form = self.forms[row_id] = self._make(tab, row)
                tab.set_editor(row_id, form)
            for form in list(self._drafts.values()):
                if not self._active(form):
                    self._close(form)
            for tab in ctrl._tabs.values():
                tab._style_rows(tab._editing())
        finally:
            self._refreshing = False

    def open(self, module_id, row_id="", kind=""):
        self.refresh()
        form = self.form(row_id) if row_id else self.draft(module_id)
        tab = self.controller.tab(module_id)
        if form is None and not row_id and tab is not None:
            form = self._drafts[module_id] = self._make(tab, kind=kind)
            tab.add_editor(form)
        if form is not None:
            form.show()
            form.layer.setFocus()
            layout = getattr(self.controller._dock, "_fm_layout_editor", None)
            if layout is not None and row_id:
                layout._selected = row_id
                layout._reveal_selected()
        return form

    def menu(self, row_id):
        """The row header edits its name, title visibility and icon without opening a widget window."""
        form = self.form(row_id)
        if form is None or not self._active(form):
            return None
        ctrl = self.controller
        menu = QMenu(ctrl._dock)
        menu.setObjectName("menu_module_widget_options")
        body = QWidget(menu)
        column = QVBoxLayout(body)
        column.addWidget(QLabel(_tr("Title"), body))
        title = QLineEdit(form.title.text(), body)
        title.setObjectName("lineEdit_module_widget_title")
        title.setMaxLength(model.MAX_ROW_TITLE)
        title.setAccessibleName(_tr("Title"))
        title.textChanged.connect(lambda text: form.title.setText(text) if self._active(form) else None)
        column.addWidget(title)
        named = QCheckBox(_tr("Show the name above the widget"), body)
        named.setChecked(form.show_title.isChecked())
        named.toggled.connect(lambda value: form.show_title.setChecked(value) if self._active(form) else None)
        column.addWidget(named)
        column.addWidget(QLabel(_tr("Icon"), body))
        from ..widgets.icon_grid import IconGrid
        grid = IconGrid(getattr(ctrl._dock, "_icon_manager", None), body)
        row = model.find_row(ctrl.modules(), row_id)[1]
        grid.select(row["icon"])
        column.addWidget(grid)

        def icon_chosen(name):
            if not self._active(form):
                return
            self.commit(form)
            try:
                current = model.find_row(ctrl.modules(), row_id)[1]
                ctrl.save(model.replaced_row(ctrl.modules(), dict(current, icon=name)))
                menu.close()
            except (model.ModuleError, WidgetError) as exc:
                form.show_error(str(exc))
        grid.chosen.connect(icon_chosen)
        action = QWidgetAction(menu)
        action.setDefaultWidget(body)
        menu.addAction(action)

        def closed():
            if self._active(form):
                self.commit(form)
            if menu in ctrl._menus:
                ctrl._menus.remove(menu)
            menu.deleteLater()
        menu.aboutToHide.connect(closed)
        ctrl._menus.append(menu)
        anchor = form.parentWidget().findChild(QPushButton, "toolButton_module_row_edit_" + row_id.replace(".", "_")) or form
        from ..widgets.bubble_menu import bubble
        bubble(menu, anchor)
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height())))
        return menu

    def commit(self, form, force=False):
        form._apply_timer.stop()
        if not self._active(form) or self._saving:
            return False
        if not form._dirty and not force:
            return True
        if not form.is_valid():
            form.show_error(_tr("Complete the widget settings before they can be saved."))
            return False
        description = form.description()
        if form._row_id and description == form._saved_description and not force:
            form._dirty = False
            return True
        ctrl = self.controller
        previous_id, previous = form._row_id, form._saved_parameters
        try:
            modules, row = ctrl._prepared_widget(form._module_id, description, previous_id)
            form._saved_parameters = _parameters(row)
            if not previous_id:
                form._row_id = row["id"]
                self._drafts.pop(form._module_id, None)
                self.forms[row["id"]] = form
            ctrl.tab(form._module_id).set_editor(row["id"], form)
            self._saving = True
            ctrl.save(model.with_row(modules, form._module_id, row))
            form._saved_description = model._copy(description)
            form._dirty = False
            form.show_error("")
            return True
        except (model.ModuleError, WidgetError, ValueError, RuntimeError) as exc:
            form._saved_parameters = previous
            if not previous_id and form._row_id:
                ctrl.tab(form._module_id).set_editor(form._row_id, None)
                self.forms.pop(form._row_id, None)
                form._row_id = ""
                self._drafts[form._module_id] = form
                ctrl.tab(form._module_id).add_editor(form)
            form.show_error(str(exc))
            return False
        finally:
            self._saving = False
            self.refresh()

    def flush(self, say=False):
        """Keep valid edits before Done/project save. Incomplete drafts never replace saved settings."""
        ready = True
        for form in list(self.forms.values()) + list(self._drafts.values()):
            if form._dirty and not self.commit(form):
                ready = False
        if not ready and say:
            from ...infrastructure.feedback import show_warning
            show_warning(_tr("Incomplete widget settings were not saved."))
        return ready

    def close_inactive(self):
        for form in list(self.forms.values()) + list(self._drafts.values()):
            if not self._active(form):
                self._close(form)

    def close_all(self):
        for form in list(self.forms.values()) + list(self._drafts.values()):
            self._close(form)

    def _close(self, form):
        form._apply_timer.stop()
        self.forms.pop(form._row_id, None)
        if self._drafts.get(form._module_id) is form:
            self._drafts.pop(form._module_id, None)
        tab = self.controller.tab(form._module_id)
        if tab is not None and form._row_id:
            tab.set_editor(form._row_id, None)
        form.close()
