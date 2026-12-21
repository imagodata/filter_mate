"""The icons a panel of the project can take, shown as pictures to click, under the title of their theme."""
from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QPushButton

from ...core.modules import icons as library, model

CELL = 32  # px: one icon of the grid, its margin included
ROWS = 3  # shown without scrolling
TITLE = 22  # px: the line of the title of a theme


def _tr(text):
    return QCoreApplication.translate("ModuleIcons", text)


def theme_titles():
    """What the grid writes over each theme of ``library.THEMES``."""
    return {
        "choose": _tr("Filter and choose"), "layers": _tr("Layers"), "figures": _tr("Figures and lists"),
        "map": _tr("Map and outputs"), "territory": _tr("Territory"), "nature": _tr("Water and nature"),
        "travel": _tr("Travel"), "networks": _tr("Networks"), "places": _tr("Places"), "follow_up": _tr("Follow-up"),
    }


def icon_labels():
    """What a tooltip and a screen reader say for each icon offered."""
    return {
        "filter_multi.png": _tr("Filter"), "select_black.png": _tr("Selection"), "identify.png": _tr("Target"),
        "zoom.png": _tr("Zoom"), "track.png": _tr("Follow the map"), "link.png": _tr("Link"),
        "geo_predicates.png": _tr("Spatial relation"), "buffer_value.png": _tr("Distance"),
        "layers.png": _tr("Layers"), "layer_polygon.svg": _tr("Polygons"), "layer_line.svg": _tr("Lines"),
        "layer_point.svg": _tr("Points"), "layer_raster.svg": _tr("Raster"), "layer_cloud.svg": _tr("Point cloud"),
        "layer_table.svg": _tr("Table"), "view_3d.svg": _tr("3D view"),
        "widget_range.svg": _tr("Range of values"), "widget_values.svg": _tr("Values to tick"),
        "chart_bars.svg": _tr("Bars"), "chart_columns.svg": _tr("Columns"),
        "chart_histogram.svg": _tr("Histogram"), "chart_pie.svg": _tr("Pie"), "history.png": _tr("History"),
        "star.svg": _tr("Favorite"),
        "map_black.png": _tr("Map"), "preview.svg": _tr("Preview"), "styles_black.png": _tr("Styles"),
        "projection_black.png": _tr("Projection"), "export.png": _tr("Export"), "folder_black.png": _tr("Folder"),
        "datatype.png": _tr("Format"), "parameters.png": _tr("Settings"),
        "theme_parcel.svg": _tr("Parcel"), "theme_boundary.svg": _tr("Boundary"), "theme_zoning.svg": _tr("Zoning"),
        "theme_building.svg": _tr("Building"), "theme_house.svg": _tr("Housing"), "theme_pin.svg": _tr("Address"),
        "theme_relief.svg": _tr("Relief"), "theme_worksite.svg": _tr("Worksite"),
        "theme_water.svg": _tr("Water"), "theme_river.svg": _tr("River"), "theme_flood.svg": _tr("Flooding"),
        "theme_tree.svg": _tr("Tree"), "theme_forest.svg": _tr("Forest"), "theme_leaf.svg": _tr("Natural area"),
        "theme_crop.svg": _tr("Farming"), "theme_soil.svg": _tr("Soil"),
        "theme_road.svg": _tr("Road"), "theme_route.svg": _tr("Route"), "theme_bus.svg": _tr("Bus"),
        "theme_train.svg": _tr("Train"), "theme_bike.svg": _tr("Cycling"), "theme_walk.svg": _tr("Walking"),
        "theme_truck.svg": _tr("Freight"), "theme_parking.svg": _tr("Parking"),
        "theme_power.svg": _tr("Electricity"), "theme_tap.svg": _tr("Drinking water"), "theme_pipe.svg": _tr("Pipes"),
        "theme_antenna.svg": _tr("Telecoms"), "theme_lamp.svg": _tr("Street lighting"),
        "theme_solar.svg": _tr("Solar power"), "theme_wind.svg": _tr("Wind power"), "theme_waste.svg": _tr("Waste"),
        "theme_school.svg": _tr("Education"), "theme_health.svg": _tr("Health"), "theme_shop.svg": _tr("Shops"),
        "theme_industry.svg": _tr("Industry"), "theme_heritage.svg": _tr("Heritage"), "theme_sport.svg": _tr("Sports"),
        "theme_food.svg": _tr("Restaurants"), "theme_tent.svg": _tr("Tourism"),
        "theme_calendar.svg": _tr("Dates"), "theme_survey.svg": _tr("Field survey"), "theme_photo.svg": _tr("Photos"),
        "theme_flag.svg": _tr("Flag"), "theme_tag.svg": _tr("Category"), "theme_people.svg": _tr("Population"),
        "theme_warning.svg": _tr("Risk"), "theme_fire.svg": _tr("Fire"),
    }


def icon_label(name):
    """The words of the icon ``name``; those of its file for one no longer offered."""
    words = icon_labels().get(library.shown_name(name))
    if words:
        return words
    words = name.rsplit(".", 1)[0]
    for ending in ("_black", "_white"):
        if words.endswith(ending):
            words = words[:-len(ending)]
    return words.replace("_", " ")


class IconGrid(QListWidget):
    """A grid of the icons a panel can take, by theme; ``chosen`` when the user picks one.

    A list of file names (``filter_multi.png``) asked to know the artwork by its name. An icon that is no longer
    offered but that the panel holds (a project of an earlier version) has a cell of its own, the last.
    """

    chosen = pyqtSignal(str)

    def __init__(self, icons=None, parent=None, rows=ROWS, columns=0):
        """``rows`` of icons shown without scrolling, 0 for all of them (as far as the screen goes); ``columns``
        fixes the width (a menu), 0 lets the layout give it."""
        super().__init__(parent)
        self.setObjectName("listWidget_module_icons")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setWrapping(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setIconSize(QSize(CELL - 12, CELL - 12))
        self.setSpacing(0)
        self._icons, self._titles, self._columns, self._every_row = icons, [], columns, not rows
        titles, labels = theme_titles(), icon_labels()
        for theme, names in library.THEMES:
            self._add_title(titles[theme])
            for name in names:
                self._add_cell(name, labels[name])
        if rows:
            self.setFixedHeight(TITLE + rows * CELL + 2 * self.frameWidth() + 2)
        self._fit()
        self._emitted = False
        self.itemClicked.connect(self._picked)
        self.itemActivated.connect(self._picked)
        self.itemSelectionChanged.connect(self._keep_selected)
        self.select(model.DEFAULT_ICON)

    def _add_title(self, text):
        """The title of a theme: a line of its own, as wide as the view, that is neither picked nor reached by a key."""
        item = QListWidgetItem(text, self)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setTextAlignment(int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignVCenter))
        self._titles.append(item)

    def _add_cell(self, name, label):
        item = QListWidgetItem(self)
        item.setData(Qt.ItemDataRole.UserRole, name)
        item.setToolTip(label)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, label)
        item.setSizeHint(QSize(CELL, CELL))
        if self._icons is not None:
            # The same themed artwork as the buttons of the rows and the chips of the rails.
            sample = QPushButton(self)
            sample.hide()
            self._icons.set_button_icon(sample, name)
            item.setIcon(sample.icon())
            sample.deleteLater()

    def _fit(self):
        """The size of a grid with a number of columns, and of one that shows every row."""
        edge = 2 * self.frameWidth() + 2
        width = self._columns * CELL + edge
        if self._every_row:
            columns = self._columns or 8
            lines = sum(-(-len(names) // columns) for _theme, names in library.THEMES)
            offered = len(library.OFFERED) + len(self._titles)
            lines += -(-(self.count() - offered) // columns)
            height = lines * CELL + len(self._titles) * TITLE + edge
            screen = QGuiApplication.primaryScreen()
            most = int(screen.availableGeometry().height() * .7) if screen is not None else height
            # Said, not left to Qt: a bar it shows for a moment takes the place of the eighth icon, whose line then wraps
            # and makes the grid long enough to keep the bar.
            scrolled = height > most  # a small screen: the end of the grid is scrolled to
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn if scrolled
                                            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            if scrolled:
                height = most
                width += self.verticalScrollBar().sizeHint().width()
            self.setFixedHeight(height)
        if self._columns:
            self.setFixedWidth(width)

    def resizeEvent(self, event):  # noqa: N802 - Qt
        self._stretch_titles()
        super().resizeEvent(event)

    def _stretch_titles(self):
        wide = QSize(max(CELL, self.viewport().width()), TITLE)
        for item in self._titles:
            if item.sizeHint() != wide:
                item.setSizeHint(wide)

    def _picked(self, item):
        name = item.data(Qt.ItemDataRole.UserRole)
        # Where one click activates an item (a setting of the desktop), a click is both signals: said once.
        if self._emitted or not name:
            return
        self._emitted = True
        QTimer.singleShot(0, self._again)
        self.chosen.emit(name)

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

    def names(self):
        """The file names of the cells, in their order."""
        held = (self.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.count()))
        return [name for name in held if name]

    def currentData(self):  # noqa: N802 - the name a combo box gives it
        """The file name of the icon selected."""
        item = self.currentItem()
        return (item.data(Qt.ItemDataRole.UserRole) if item is not None else None) or model.DEFAULT_ICON

    def shown_name(self, name):
        """The name of the cell that shows ``name``: itself, or the one offered with the same drawing."""
        return library.shown_name(name)

    def select(self, name):
        """Select the cell that shows ``name``, one more for an icon no longer offered; False for no icon."""
        name = self.shown_name(name)
        row = self._row_of(name)
        if row < 0:
            if name not in library.ICONS:
                return False
            self._add_cell(name, icon_label(name))
            self._fit()
            row = self.count() - 1
        self.setCurrentRow(row)
        self.scrollToItem(self.item(row))
        return True

    def _row_of(self, name):
        return next((row for row in range(self.count())
                     if self.item(row).data(Qt.ItemDataRole.UserRole) == name), -1)
