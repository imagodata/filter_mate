"""Bulk checking for the lists used by widget forms and shared row controls."""
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt
from qgis.PyQt.QtWidgets import QMenu, QTreeWidget


class CheckableMenu(QObject):
    """Change check states once per gesture, without confusing them with row selection."""

    def __init__(self, view, changed, columns=(0,)):
        super().__init__(view)
        self.view, self.changed, self.columns = view, changed, columns
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        view.customContextMenuRequested.connect(self.popup)

    def items(self):
        if isinstance(self.view, QTreeWidget):
            return [self.view.topLevelItem(n) for n in range(self.view.topLevelItemCount())]
        return [self.view.item(n) for n in range(self.view.count())]

    def set_checked(self, column, checked):
        if not self.view.isEnabled():
            return
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        blocked = self.view.blockSignals(True)
        modified = False
        try:
            for item in self.items():
                if not item.flags() & Qt.ItemFlag.ItemIsEnabled or not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    continue
                before = item.checkState(column) if isinstance(self.view, QTreeWidget) else item.checkState()
                if before != state:
                    if isinstance(self.view, QTreeWidget):
                        item.setCheckState(column, state)
                    else:
                        item.setCheckState(state)
                    modified = True
        finally:
            self.view.blockSignals(blocked)
        if modified and not blocked:
            self.changed()

    def menu(self):
        menu = QMenu(self.view)
        for column in self.columns:
            target = menu
            if len(self.columns) > 1:
                target = menu.addMenu(self.view.headerItem().text(column))
            items = [item for item in self.items() if item.flags() & Qt.ItemFlag.ItemIsEnabled
                     and item.flags() & Qt.ItemFlag.ItemIsUserCheckable]
            for checked, source in ((True, "Select All"), (False, "De-select All")):
                action = target.addAction(QCoreApplication.translate("QgsCheckableComboBoxLayer", source))
                state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                action.setEnabled(self.view.isEnabled() and any(
                    (item.checkState(column) if isinstance(self.view, QTreeWidget) else item.checkState()) != state
                    for item in items))
                action.triggered.connect(lambda _checked=False, col=column, value=checked: self.set_checked(col, value))
        return menu

    def popup(self, position):
        menu = self.menu()
        try:
            from .bubble_menu import CURSOR, bubble
            bubble(menu, CURSOR)
            menu.exec(self.view.viewport().mapToGlobal(position))
        finally:
            menu.deleteLater()
