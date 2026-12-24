"""Persistent settings forms inside custom rows, governed by the existing layout session."""
import logging

from qgis.PyQt.QtCore import QCoreApplication, QPoint, QTimer
from qgis.PyQt.QtWidgets import QCheckBox, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget, QWidgetAction

from ...core.modules import kinds, model
from ...core.modules.errors import WidgetError

logger = logging.getLogger("FilterMate.Modules")
EDIT_DELAY_MS = 400
_PARAMETERS = ("kind", "layer_id", "field", "title", "show_title", "aggregate", "mode", "expression", "key",
               "targets", "settings", "filter_source", "display", "data_expression", "label_expression", "shape",
               "scope", "statistics", "card", "look", "among", "per", "fields", "subtitle", "related", "sort",
               "descending", "lines")


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def _parameters(row):
    return {name: model._copy(row[name]) for name in _PARAMETERS if name in row}


class ModuleEditors:
    def __init__(self, controller):
        self.controller = controller
        self.forms = {}
        self._drafts = {}
        self._pending = {}  # valid settings a project write refused; Retry must not lose the typed data
        self._save_message = None
        self._refreshing = self._saving = False
        # « Edit the page »: (panel, row) whose settings the drawer of the panels window shows, "" for a new widget
        self._drawn = None

    def form(self, row_id):
        return self.forms.get(row_id)

    def draft(self, module_id):
        return self._drafts.get(module_id)

    def _drawer(self):
        """The drawer of the panels window whose page is edited (« Edit the page », ui/layout/panels_board.Drawer): the
        settings of one widget show there, not in its row, its tile showing the widget. None in any other session."""
        layout = getattr(self.controller._dock, "_fm_layout_editor", None)
        page_window = getattr(layout, "page_window", None)
        return getattr(page_window(), "drawer", None) if callable(page_window) else None

    def drawn(self):
        """The form the drawer of the panels window shows, None when it is closed."""
        if self._drawn is None:
            return None
        module_id, row_id = self._drawn
        return self.forms.get(row_id) if row_id else self._drafts.get(module_id)

    def _active(self, form):
        ctrl = self.controller
        tab = ctrl.tab(form._module_id)
        registered = (self.forms.get(form._row_id) is form if form._row_id
                      else self._drafts.get(form._module_id) is form)
        return (registered and not ctrl._closed and not ctrl._loading and form._generation == ctrl._generation and tab is not None
                and ctrl._editing(ctrl._widget_host(form._module_id, form._row_id)))

    def _make(self, tab, row=None, kind="", drawer=None):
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
        form._drawer = drawer  # shown in the drawer of the panels window, not in its row
        form._apply_timer = QTimer(form)
        form._apply_timer.setSingleShot(True)
        form._apply_timer.setInterval(EDIT_DELAY_MS)
        form._apply_timer.timeout.connect(lambda: self.commit(form, typed=True))
        form.edited.connect(lambda: self._edited(form))
        form.finished.connect(lambda: self._finished(form))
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
            drawer = self._drawer()
            if drawer is None:
                self._drawn = None
            drawn = self._drawn[1] if self._drawn is not None else ""
            wanted = {}
            for module in ctrl.modules():
                for row in module["rows"]:
                    if kinds.get(row.get("kind")) is None or kinds.hidden(row["kind"]):
                        continue
                    host = ctrl._widget_host(module["id"], row["id"])
                    layout = getattr(ctrl._dock, "_fm_layout_editor", None)
                    tab = ctrl.tab(module["id"])
                    # Not on the page of the panels window being edited: its tiles show the widgets, not their forms
                    editing = (getattr(layout, "edits_rows", layout.is_editing)(host) if layout is not None
                               else tab._local_editing)
                    # The page edited: the one widget whose settings the drawer shows (« Edit widget », its tile)
                    if editing or (row["id"] == drawn and ctrl._editing(host)):
                        wanted[row["id"]] = (tab, row)
            for row_id, form in list(self.forms.items()):
                current = wanted.get(row_id)
                if current is None or _parameters(current[1]) != form._saved_parameters:
                    self._close(form)  # its settings changed elsewhere (Undo, Change to): made again below
            if drawn and drawn not in wanted:
                self._drawn = None  # its widget went (Undo, Remove widget), or left the panels of the window
            for row_id, (tab, row) in wanted.items():
                form = self.forms.get(row_id)
                if form is None:
                    form = self.forms[row_id] = self._make(tab, row, drawer=drawer if row_id == drawn else None)
                if form._drawer is not None:
                    self._hold(form, row)
                else:
                    tab.set_editor(row_id, form)
            for form in list(self._drafts.values()):
                if not self._active(form):
                    self._close(form)
            for tab in ctrl._tabs.values():
                tab._style_rows(tab._editing())
        finally:
            self._refreshing = False

    def open(self, module_id, row_id="", kind=""):
        if self._drawer() is not None:
            return self._open_drawn(module_id, row_id, kind)
        self.refresh()
        form = self.form(row_id) if row_id else self.draft(module_id)
        tab = self.controller.tab(module_id)
        if form is None and not row_id and tab is not None:
            form = self._drafts[module_id] = self._make(tab, kind=kind)
            tab.add_editor(form)
        if form is not None:
            if row_id and tab is not None:
                tab.open_form(row_id)  # the settings asked for, unfolded; those of the other rows fold
            form.show()
            form.layer.setFocus()
            layout = getattr(self.controller._dock, "_fm_layout_editor", None)
            if layout is not None and row_id:
                layout._selected = row_id
                # Once the form unfolded is laid out: revealed before, the view stopped short of it.
                QTimer.singleShot(0, layout._reveal_selected)
        return form

    def _open_drawn(self, module_id, row_id="", kind=""):
        """« Edit the page »: the settings of one widget at a time, in the drawer beside the page; its tile keeps showing
        the widget, drawn again as they are saved. Those shown before are kept first, as Done keeps them."""
        shown = self.drawn()
        if shown is not None and (shown._module_id, shown._row_id) != (module_id, row_id):
            if shown._dirty and self._active(shown) and not self.commit(shown):
                # Not complete (or not taken by the project): what was typed stays in the drawer and the widget asked
                # waits; closing the drawer puts it back, as Done does. It was lost here (review of lot 6).
                from ...infrastructure.feedback import show_warning
                show_warning(_tr("Complete these settings, or close the drawer to put them back, before editing "
                                 "another widget."))
                return None
            self._close(shown)
        self._drawn = (module_id, row_id)
        if row_id:
            self.refresh()  # its form, made and put in the drawer
        form = self.drawn()
        tab = self.controller.tab(module_id)
        drawer = self._drawer()
        if form is None and not row_id and tab is not None and drawer is not None:
            form = self._drafts[module_id] = self._make(tab, kind=kind, drawer=drawer)
            self._hold(form)
        if form is None:
            self._drawn = None
            return None
        form.layer.setFocus()
        return form

    def _hold(self, form, row=None):
        """``form`` in the drawer of the panels window, under the name of its widget (« Add widget » for a new one)."""
        name = str(row.get("title") or row.get("field") or row.get("layer_name") or "") if row else ""
        try:
            form._drawer.hold(form, name or (_tr("Edit widget") if row else _tr("Add widget")), self.close_drawn)
        except RuntimeError:  # the drawer went with its window
            pass

    def close_drawn(self):
        """The drawer closed (its button, Escape): what was typed and is valid is kept first, as Done keeps it; the page
        stays edited."""
        form = self.drawn()
        if form is not None:
            self._keep_and_close(form)
        self._drawn = None  # after: a new widget kept is the one the drawer shows until it closes

    def _keep_and_close(self, form):
        if form._dirty and self._active(form) and not self.commit(form):
            self.say_unsaved()  # not complete: not kept, as by Done
        self._close(form)

    def menu(self, row_id):
        """The row header edits its name, title visibility and icon without opening a widget window."""
        form = self.form(row_id)
        if form is None or not self._active(form):
            return None
        ctrl = self.controller
        menu = QMenu(ctrl._dock)
        menu.setObjectName("menu_module_widget_options")
        menu.setProperty("fm_inline_row", row_id)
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
        icon_label = QLabel(_tr("Icon"), body)
        column.addWidget(icon_label)
        from ..widgets.icon_grid import IconGrid
        grid = IconGrid(getattr(ctrl._dock, "_icon_manager", None), body)
        row = model.find_row(ctrl.modules(), row_id)[1]
        grid.select(model.row_icon(row))  # the one its button shows
        column.addWidget(grid)
        # A count, statistics: a titled group without a key, so neither a name to hide nor an icon to choose.
        for choice in (named, icon_label, grid):
            choice.setVisible(not kinds.shows_only(form.kind.currentData()))

        def icon_chosen(name):
            if not self._active(form):
                return
            self.commit(form)
            try:
                current = model.find_row(ctrl.modules(), row_id)[1]
                changed = dict(current, icon=model.icon_to_store(current, name))
                if grid.shown_name(model.row_icon(current)) != grid.shown_name(model.row_icon(changed)):
                    ctrl.save(model.replaced_row(ctrl.modules(), changed))
                menu.close()
            except (model.ModuleError, WidgetError) as exc:
                form.show_error(str(exc))
        grid.chosen.connect(icon_chosen)
        action = QWidgetAction(menu)
        action.setDefaultWidget(body)
        menu.addAction(action)
        editor = getattr(ctrl._dock, "_fm_layout_editor", None)
        if editor is not None:  # its height, its type, its half of a duo: without the editor of widgets
            editor.add_shape_commands(menu, row_id, later=True)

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

    def commit(self, form, force=False, typed=False):
        """Save what ``form`` holds. ``typed``: asked by the pause after a keystroke, not by Done or a save."""
        if not self._active(form) or self._saving:
            return False
        form._apply_timer.stop()
        if not form._dirty and not force:
            return True
        if not form.is_valid():
            form.show_error(_tr("Complete the widget settings before they can be saved."))
            if not typed:
                # Not after a pause in typing: the form is the one being filled, or the user opened another
                # meanwhile, which this would fold under their hands (review of 2026-12-14).
                self._unfold(form)
            return False
        description = form.description()
        if form._row_id and description == form._saved_description and not force:
            form._dirty = False
            return True
        ctrl = self.controller
        previous_id, previous = form._row_id, form._saved_parameters
        writing = False
        try:
            modules, row = ctrl._prepared_widget(form._module_id, description, previous_id)
            form._saved_parameters = _parameters(row)
            if not previous_id:
                form._row_id = row["id"]
                self._drafts.pop(form._module_id, None)
                self.forms[row["id"]] = form
                if form._drawer is not None:
                    self._drawn = (form._module_id, row["id"])  # the drawer shows the settings of the widget added
            if form._drawer is None:
                ctrl.tab(form._module_id).set_editor(row["id"], form)
            if not previous_id:
                self._unfold(form)  # a widget just added keeps the form it was typed in, open
            self._saving = True
            writing = True
            ctrl.save(model.with_row(modules, form._module_id, row))
            if previous_id:
                # A panel that applies by itself takes back the condition the widget wrote as it was and writes the new
                # one, at the end of the session of the form (``ModulesController.ask_moved``, review of #176)
                ctrl.ask_after_save(modules, form._module_id)
            self._pending.pop((form._module_id, previous_id), None)
            if not self._pending:
                self._drop_save_message()
            form._saved_description = model._copy(description)
            form._row = model._copy(row)
            form._dirty = False
            form.show_error("")
            return True
        except (model.ModuleError, WidgetError, ValueError, RuntimeError) as exc:
            if writing:
                self._pending[(form._module_id, previous_id)] = dict(
                    generation=form._generation, description=model._copy(description), parameters=model._copy(previous))
            form._saved_parameters = previous
            if not previous_id and form._row_id:
                if form._drawer is None:
                    ctrl.tab(form._module_id).set_editor(form._row_id, None)
                self.forms.pop(form._row_id, None)
                form._row_id = ""
                self._drafts[form._module_id] = form
                if form._drawer is None:
                    ctrl.tab(form._module_id).add_editor(form)
                else:
                    self._drawn = (form._module_id, "")
            form.show_error(str(exc))
            self._unfold(form)
            return False
        finally:
            self._saving = False
            self.refresh()

    def _unfold(self, form):
        """Show the settings of a row whose form has something to say (an error, a widget just added): a panel
        being edited folds every form but one, and an error in a folded one would not be seen."""
        tab = self.controller.tab(form._module_id)
        if tab is not None and form._row_id and form._drawer is None:  # in the drawer, it is the one shown
            tab.open_form(form._row_id)

    def flush(self, say=False):
        """Keep valid edits before Done/project save. Incomplete drafts never replace saved settings."""
        ready = True
        for form in list(self.forms.values()) + list(self._drafts.values()):
            if form._dirty and not self.commit(form):
                ready = False
        if not ready and say:
            self.say_unsaved()
        return ready

    def say_unsaved(self):
        """Say that settings were not kept (``flush``): the project did not take them (with Retry), or they are not
        complete."""
        from ...infrastructure.feedback import show_warning, show_warning_with_action
        if self._pending:
            if self._save_message is None:
                self._save_message = show_warning_with_action(
                    _tr("The custom panels could not be saved in this project."),
                    QCoreApplication.translate("LayoutEditor", "Retry"), self.retry_pending)
        else:
            show_warning(_tr("Incomplete widget settings were not saved."))

    def retry_pending(self):
        """Retry in a new editing session, preserving newer settings and project generations."""
        ctrl = self.controller
        for (module_id, row_id), pending in list(self._pending.items()):
            key = module_id, row_id
            if ctrl._closed or ctrl._loading or pending["generation"] != ctrl._generation:
                self._pending.pop(key, None)
                continue
            try:
                if row_id and _parameters(model.find_row(ctrl.modules(), row_id)[1]) != pending["parameters"]:
                    self._pending.pop(key, None)
                    raise model.ModuleError(_tr("The custom panels could not be saved in this project."))
                form = ctrl.edit_widget(module_id, row_id, pending["description"]["kind"])
                if form is None:
                    continue  # busy: opening the session already explains why; the settings stay retryable
                ctrl.save_widget(module_id, pending["description"], row_id)
                self._pending.pop(key, None)
                if not row_id:
                    self._close(form)  # the new widget has its own form; remove the empty creation draft
            except (model.ModuleError, WidgetError, ValueError, RuntimeError) as exc:
                from ...infrastructure.feedback import show_warning
                show_warning(str(exc))
        if not self._pending:
            self._drop_save_message()

    def discard_pending(self):
        self._pending.clear()
        self._drop_save_message()

    def _drop_save_message(self):
        message, self._save_message = self._save_message, None
        if message is not None:
            try:
                from qgis.utils import iface
                iface.messageBar().popWidget(message)
            except (RuntimeError, AttributeError, ImportError):
                pass  # the dock/message bar was closed

    def close_inactive(self):
        for form in list(self.forms.values()) + list(self._drafts.values()):
            if not self._active(form):
                self._close(form)

    def close_all(self):
        self._drawn = None
        for form in list(self.forms.values()) + list(self._drafts.values()):
            self._close(form)
        self.discard_pending()

    def layers_changed(self):
        for form in list(self.forms.values()) + list(self._drafts.values()):
            if not self._active(form):
                continue
            form._loading = True
            try:
                form.refresh_layers()
                if not form._dirty:
                    form._saved_description = model._copy(form.description())
            finally:
                form._loading = False

    def _finished(self, form):
        registered = (self.forms.get(form._row_id) is form if form._row_id
                      else self._drafts.get(form._module_id) is form)
        if registered:
            if self._drawn == (form._module_id, form._row_id):
                self._drawn = None  # closed: the refresh that follows does not open the drawer again
            self._close(form, close=False)
            if form._row_id:
                QTimer.singleShot(0, self.refresh)

    def _close(self, form, close=True):
        form._apply_timer.stop()
        if self.forms.get(form._row_id) is form:
            self.forms.pop(form._row_id, None)
        if self._drafts.get(form._module_id) is form:
            self._drafts.pop(form._module_id, None)
        tab = self.controller.tab(form._module_id)
        if form._drawer is not None:
            try:
                form._drawer.release(form, tab)
            except RuntimeError:  # the drawer went with its window
                pass
        elif tab is not None and form._row_id:
            tab.set_editor(form._row_id, None)
        for menu in list(self.controller._menus):
            if form._row_id and menu.property("fm_inline_row") == form._row_id:
                menu.close()
        if close:
            form.close()
