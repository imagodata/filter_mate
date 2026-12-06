"""The icons a panel of the project can take, shown as pictures to click."""
from qgis.PyQt.QtCore import QSize, Qt, pyqtSignal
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
        self.itemClicked.connect(self._picked)
        self.itemActivated.connect(self._picked)
        self.select(model.DEFAULT_ICON)

    def _picked(self, item):
        self.chosen.emit(item.data(Qt.ItemDataRole.UserRole))

    def currentData(self):  # noqa: N802 - the name a combo box gives it
        """The file name of the icon selected."""
        item = self.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else model.DEFAULT_ICON

    def select(self, name):
        """Select ``name``, or the member of its pair the grid shows; False when it shows neither."""
        if name.endswith("_white.png"):
            twin = name[:-len("_white.png")] + "_black.png"
            name = twin if self._row_of(twin) >= 0 else name
        row = self._row_of(name)
        if row < 0:
            return False
        self.setCurrentRow(row)
        return True

    def _row_of(self, name):
        return next((row for row in range(self.count())
                     if self.item(row).data(Qt.ItemDataRole.UserRole) == name), -1)
