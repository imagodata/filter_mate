"""The icons a panel of the project can take, shown as pictures to click."""
from qgis.PyQt.QtCore import QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QPushButton

from ...core.modules import model

CELL = 32  # px: one icon of the grid, its margin included
ROWS = 3  # shown without scrolling


def shown_icons(names=model.ICONS):
    """``names`` with one member of a black / white pair: the theme picks the artwork, whichever is named."""
    return [name for name in names
            if not (name.endswith("_white.png") and name[:-len("_white.png")] + "_black.png" in names)]


def icon_label(name):
    """What a screen reader and a tooltip say for the file ``name``."""
    words = name.rsplit(".", 1)[0]
    for ending in ("_black", "_white"):
        if words.endswith(ending):
            words = words[:-len(ending)]
    return words.replace("_", " ")


class IconGrid(QListWidget):
    """A grid of the icons of the plugin; ``chosen`` when the user picks one.

    A list of file names (``filter_multi.png``) asked to know the artwork by its name.
    """

    chosen = pyqtSignal(str)

    def __init__(self, icons=None, parent=None, names=model.ICONS, rows=ROWS, columns=0):
        """``rows`` shown without scrolling; ``columns`` fixes the width (a menu), 0 lets the layout give it."""
        super().__init__(parent)
        self.setObjectName("listWidget_module_icons")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setIconSize(QSize(CELL - 12, CELL - 12))
        self.setGridSize(QSize(CELL, CELL))
        self.setFixedHeight(rows * CELL + 2 * self.frameWidth() + 2)
        if columns:
            self.setFixedWidth(columns * CELL + 2 * self.frameWidth() + 2)
        sample = QPushButton(self) if icons is not None else None
        if sample is not None:
            sample.hide()
        for name in shown_icons(names):
            item = QListWidgetItem(self)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setToolTip(icon_label(name))
            item.setData(Qt.ItemDataRole.AccessibleTextRole, icon_label(name))
            item.setSizeHint(QSize(CELL, CELL))
            if sample is not None:
                # The same themed artwork as the buttons of the rows and the chips of the rails.
                icons.set_button_icon(sample, name)
                item.setIcon(sample.icon())
        if sample is not None:
            sample.deleteLater()
        self._emitted = False
        self.itemClicked.connect(self._picked)
        self.itemActivated.connect(self._picked)
        self.itemSelectionChanged.connect(self._keep_selected)
        self.select(model.DEFAULT_ICON)

    def _picked(self, item):
        # Where one click activates an item (a setting of the desktop), a click is both signals: said once.
        if self._emitted:
            return
        self._emitted = True
        QTimer.singleShot(0, self._again)
        self.chosen.emit(item.data(Qt.ItemDataRole.UserRole))

    def _again(self):
        self._emitted = False

    def _keep_selected(self):
        """One icon is always chosen: Ctrl+click took the mark off the cell, which stayed the one saved."""
        item = self.currentItem()
        if item is not None and not self.selectedItems():
            item.setSelected(True)

    def showEvent(self, event):  # noqa: N802 - Qt
        super().showEvent(event)
        if self.currentItem() is not None:
            self.scrollToItem(self.currentItem())  # the cell selected before the grid had its size

    def currentData(self):  # noqa: N802 - the name a combo box gives it
        """The file name of the icon selected."""
        item = self.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else model.DEFAULT_ICON

    def shown_name(self, name):
        """The name of the cell that shows ``name``: itself, or the member of its pair the grid holds."""
        if name.endswith("_white.png"):
            twin = name[:-len("_white.png")] + "_black.png"
            return twin if self._row_of(twin) >= 0 else name
        return name

    def select(self, name):
        """Select ``name``, or the member of its pair the grid shows; False when it shows neither."""
        row = self._row_of(self.shown_name(name))
        if row < 0:
            return False
        self.setCurrentRow(row)
        self.scrollToItem(self.item(row))
        return True

    def _row_of(self, name):
        return next((row for row in range(self.count())
                     if self.item(row).data(Qt.ItemDataRole.UserRole) == name), -1)
