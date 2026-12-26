"""Nonmodal editors for the same project descriptions used by the agent."""
from qgis.core import QgsFieldProxyModel, QgsProject, QgsVectorLayer
from qgis.gui import QgsFieldExpressionWidget
from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
    QScrollArea,
    QFrame, QHeaderView, QSizePolicy,
)

from ...core.agent.panel_options import MAX_BUFFER
from ...core.domain.api_requests import PREDICATES
from ...core.modules import catalogue, kinds, model
from ...core.modules.creation import copy_title
from ...core.modules.duos import FILTERING
from ...core.modules.choosers import PERIOD, PICK, RECORD, RESULTS
from ...core.modules.spatial import CUSTOM, DEFAULT_SETTINGS, MAX_EXPRESSION, MAX_SEGMENTS, MULTIPLE, SINGLE
from ...core.modules.clicked_object import CLICKED_OBJECT
from ...core.modules.similar_objects import SIMILAR_OBJECTS
from ...core.modules.cloud_cut import CLOUD_CUT
from ...core.modules.widget_types import (
    COUNTS, HISTOGRAM, MAX_WIDGET_EXPRESSION, NO_FEATURES, NUMBER, PER, SELECTION, SUMMARY, SUMMARY_DEFAULTS,
    SUMMARY_STATISTICS, chart_format,
)
from ...core.modules.zone_values import ZONE_VALUES
from ...adapters.agent.agent_widgets import field_value_type
from ...adapters.modules import chooser_rows, coverage_rows, store
from ...adapters.modules.rows import proposed_kind
from ..widgets.checkable_menu import CheckableMenu
from ..widgets.end_caps import end_cap_word
from ..widgets.row_controls import chart_formats, statistic_names, summary_scopes
from ..widgets.segments import Segments
from ..widgets.spatial_row import predicate_word
from .chooser_fields import AGGREGATES, KINDS, ChooserFields

try:
    from ...filtermate_core.domain.filter_options import BUFFER_TYPES, COMBINE_OPERATORS
    from ...filtermate_core.domain.source_capability import classify_layer
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_options import BUFFER_TYPES, COMBINE_OPERATORS
    from filtermate_core.domain.source_capability import classify_layer


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def _word(context, text):
    """A word the plugin already translates in another context (FILTERING's, EXPLORING's)."""
    return QCoreApplication.translate(context, text)


def _select(combo, value):
    index = combo.findData(value)
    if index >= 0:
        combo.setCurrentIndex(index)


class _Editor(QDialog):
    submitted = pyqtSignal()

    def __init__(self, title, parent, embedded=False):
        super().__init__(parent)
        self._embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
        self.setWindowTitle(title)
        self.setProperty("fm_own_style", True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.column = QVBoxLayout(self)
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setHorizontalSpacing(12)
        self.form.setVerticalSpacing(8)
        self.column.addLayout(self.form)
        self.error = QLabel(self)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        self.column.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self)
        self.buttons.accepted.connect(self.submitted.emit)
        self.buttons.rejected.connect(self.close)
        self.column.addWidget(self.buttons)
        self.buttons.setVisible(not embedded)
        self._save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self._save.setDefault(not embedded)
        self.resize(440, 220)

    def show_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def setVisible(self, visible):  # noqa: N802
        """In place, folded as a plain widget is: a QDialog of Qt 6.8 alone (that of the QGIS 4.4 image of the benches)
        does not keep that it was hidden, and Qt shows it a moment after it is put in a page on screen, or in another
        one: every widget of a panel had its settings unfolded."""
        if self._embedded and not visible:
            QWidget.setVisible(self, False)
        else:
            super().setVisible(visible)

    def showEvent(self, event):  # noqa: N802
        from ..styles.editor_style import style_editor
        style_editor(self)
        super().showEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if self._embedded:
            QWidget.keyPressEvent(self, event)
        else:
            super().keyPressEvent(event)


TARGET_ROWS = 8  # the target layers the editor of a spatial widget shows without scrolling
# The three choice modes, worded as the groupboxes of EXPLORING (the dock's own, already translated).
MODE_WORDS = ((SINGLE, "SINGLE SELECTION"), (MULTIPLE, "MULTIPLE SELECTION"), (CUSTOM, "CUSTOM SELECTION"))
# The EXPLORING option that keeps the expression a layer is shown with, by choice mode.
EXPLORING_EXPRESSIONS = {SINGLE: "single_selection_expression", MULTIPLE: "multiple_selection_expression"}
ROWS, GROUPS = "__rows__", "__groups__"  # the two empty models of a panel; any other is the panel to copy


class ModuleEditor(_Editor):
    """Create a panel: its title and what it starts with. No icon is asked (« Empty panel… » of the menu of « + »,
    22/12/2026): a new panel takes the one of its subject (``ModulesController.create``), a copy the one of the panel it
    copies, held by the grid ``icon``, which stays hidden (the icon of a panel changes from its tab).

    Where it goes is not asked: what it starts with says it, in a line under it (``_where``). As EXPLORING, it
    stands above and opens with FILTERING (asked by the user on 20/12/2026: « filtering doit venir souvent avec des
    pannels optimisé spé widgets (mode exploring en haut), donc faciliter duo avec filtering en bas »), below as
    before in a dock that has no FILTERING to show (``filtering``); as FILTERING, below; a copy, where the panel it
    copies is. With ``allow_empty`` the panel is created with no widget, for the session that opens on it; without,
    its first widget is asked here. ``mate``: the panel it will open with; it goes in the other stack.
    """

    def __init__(self, modules, icons=None, source_id="", parent=None, project=None, allow_empty=False,
                 exploring=None, mate="", filtering=True):
        super().__init__(_tr("Create panel"), parent)
        self.setObjectName("dialog_module_editor")
        self._allow_empty = allow_empty
        self._filtering = filtering  # FILTERING is there to open with: a dock that has it turned off has none
        self.title = QLineEdit(self)
        self.title.setMaxLength(model.MAX_TITLE)
        self.title.setObjectName("lineEdit_module_title")
        self.source = QComboBox(self)
        self.source.setObjectName("comboBox_module_source")
        for value, word, reference in ((GROUPS, "Groups", "EXPLORING"), (ROWS, "Rows", "FILTERING")):
            self.source.addItem(QCoreApplication.translate("SetupWizard", word) + " · " + reference, value)
        for module in modules:
            self.source.addItem(_tr("Copy of {title}").format(title=module["title"]), module["id"])
        self.source.setMinimumContentsLength(12)
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        from ..widgets.icon_grid import IconGrid
        self.icon = IconGrid(icons, self)
        self.icon.setAccessibleName(_tr("Icon"))
        self.icon.hide()
        self.form.addRow(_tr("Title"), self.title)
        self.form.addRow(_tr("Start with"), self.source)
        self.where = QLabel(self)
        self.where.setObjectName("label_module_place")
        self.where.setProperty("fm_muted", "true")
        self.where.setWordWrap(True)
        self.form.addRow("", self.where)
        self._mate = next((module for module in modules if module["id"] == mate), None)
        if self._mate is not None:
            beside = QLabel(self._mate["title"], self)
            beside.setObjectName("label_module_mate")
            beside.setTextFormat(Qt.TextFormat.PlainText)
            self.form.addRow(_tr("Duo with"), beside)
        self.widget_editor = WidgetEditor(parent=self, embedded=True, project=project, exploring=exploring)
        self.fields_area = QScrollArea(self)
        self.fields_area.setFrameShape(QFrame.Shape.NoFrame)
        self.fields_area.setWidgetResizable(True)
        self.fields_area.setMinimumHeight(180)
        self.fields_area.setWidget(self.widget_editor)
        self.column.insertWidget(1, self.fields_area, 1)
        self.widget_editor.validity_changed.connect(self._validate)
        self._modules = {module["id"]: module for module in modules}
        self._named = ""  # the title this dialog wrote itself, from the panel to copy
        self._pictured = ""  # and the icon
        self.source.currentIndexChanged.connect(self._source_changed)
        _select(self.source, source_id or GROUPS)
        self.title.textChanged.connect(self._validate)
        self._source_changed()
        self.resize(460, 300 if allow_empty else 520)

    def _source_changed(self):
        module = self._modules.get(self.source.currentData())
        if module is not None:
            # The title of the copy is proposed, never written over one the user typed.
            if self.title.text() in ("", self._named):
                # « X (copy) », a title of its own (« Autour », 22/12/2026)
                self.title.setText(copy_title(list(self._modules.values()), module["title"], _tr("{} (copy)")))
                # As the field holds it: it counts its length in UTF-16, the title in characters (an emoji)
                self._named = self.title.text()
            # Its icon as well: one picked by hand is not the default nor the one of the copy before.
            if self.icon.currentData() in (model.DEFAULT_ICON, self._pictured) and self.icon.select(module["icon"]):
                self._pictured = self.icon.currentData()
        else:
            # No longer a copy: what the copy proposed goes with it, what the user typed or picked stays.
            if self._named and self.title.text() == self._named:
                self.title.clear()
            if self._pictured and self.icon.currentData() == self._pictured:
                self.icon.select(model.DEFAULT_ICON)
            self._named = self._pictured = ""
        self.where.setText(self._where())
        self.where.setVisible(bool(self.where.text()))
        # The first widget is asked here only where no session can open on an empty panel.
        show_fields = not self._allow_empty and (module is None or not module["rows"])
        self.widget_editor.setVisible(show_fields)
        self.fields_area.setVisible(show_fields)
        self._validate()

    def _validate(self):
        source = self._modules.get(self.source.currentData())
        ready = self._allow_empty or bool(source and source["rows"]) or self.widget_editor.is_valid()
        self._save.setEnabled(bool(self.title.text().strip()) and ready)

    def _place(self):
        """``(the stack the panel goes in, what it opens with or "")``: beside its mate; where the panel it copies
        is; above with FILTERING when it starts as EXPLORING, below when it starts as FILTERING."""
        chosen = self.source.currentData()
        source = self._modules.get(chosen)
        if self._mate is not None:
            return ("bottom" if self._mate["place"] == "top" else "top"), self._mate["id"]
        if source is not None:
            return source["place"], ""
        return ("top", FILTERING) if chosen == GROUPS and self._filtering else ("bottom", "")

    def _where(self):
        """The place the panel takes, said under what it starts with; "" beside a mate, which has its own row."""
        if self._mate is not None:
            return ""
        place, mate = self._place()
        if mate == FILTERING:
            return _tr("At the top, with FILTERING below.")
        return _tr("At the top.") if place == "top" else _tr("At the bottom.")

    def description(self):
        chosen = self.source.currentData()
        source = self._modules.get(chosen)
        asked = not self._allow_empty and not (source and source["rows"])
        icon = self.icon.currentData()
        if source is not None:
            # The copy keeps the icon its panel has: its name where a pair shows one cell, and one the grid holds no
            # cell for (no grid to see since 22/12/2026: nothing would say it was lost)
            icon = source["icon"]
        place, mate = self._place()
        return dict(title=self.title.text().strip(), source_id=chosen if source is not None else "",
                    icon=icon, place=place,
                    layout=None if source is not None else "groups" if chosen == GROUPS else "rows",
                    widget=self.widget_editor.description() if asked else None,
                    **({"mate": mate} if mate else {}))


class WidgetEditor(_Editor):
    validity_changed = pyqtSignal(bool)
    edited = pyqtSignal()

    def __init__(self, row=None, parent=None, project=None, embedded=False, kind="", exploring=None, fixed_source=False,
                 default_layer=""):
        """Args:
            row: The widget to edit, None for a new one.
            parent: The parent widget.
            project: The project whose vector layers are offered, its point clouds with them: one takes a range or a
                list of values, the other widgets are greyed once it is chosen.
            embedded: Shown in place, without its own buttons.
            kind: The kind a new widget starts with (``cross``, the spatial list of 5.1.5, is a ``spatial`` one).
            exploring: ``layer_id -> {option: value}``, the EXPLORING options the project keeps for a layer; a spatial
                filter takes its display expression from them when its source changes.
            fixed_source: Only the widget properties, including its field, are editable.
            default_layer: The preferred layer ID for a new widget.
        """
        super().__init__(_tr("Edit widget") if row else _tr("Add widget"), parent, embedded)
        self.setObjectName("dialog_module_widget_editor")
        kind = "spatial" if kind == "cross" else kind
        self._row = row or ({"kind": kind} if kind else {})  # ``kind``: the one a new widget starts with
        self._exploring = exploring or (lambda layer_id: {})
        self._loading = True  # the source being set from the widget edited is not a change of source
        self._refusal_shown = False
        # A new widget with no kind asked: the field is chosen first, and says which widget suits it.
        self._kind_chosen = bool(self._row.get("kind"))
        self._proposing = False
        self._project = QgsProject.instance() if project is None else project
        self._layers = self._offered()
        self.kind = QComboBox(self)
        for name, title in (("range", "Numeric range"), ("values", "Values"), *KINDS, ("spatial", "Spatial filter"),
                            ("stat", "Statistic"), (SUMMARY, "Statistics"), ("chart", "Chart"),
                            (ZONE_VALUES, "Values of the zone"), (CLOUD_CUT, "Section"),
                            (CLICKED_OBJECT, "Clicked object"), (SIMILAR_OBJECTS, "Similar objects")):
            descriptor = kinds.get(name)
            if descriptor is not None:
                self.kind.addItem(_tr(title), name)
        _select(self.kind, self._row.get("kind"))
        # ``self.kind`` holds the kind of the widget, as the project keeps it, and is not shown. ``self.entry`` shows
        # one line for the kinds the catalogue merges (core/modules/catalogue.py, asked on 21/12/2026), and under it
        # ``self.variants`` says which of them the widget is where the user chooses: a list or a card, a figure or
        # its table. A range of numbers or a period: the field chosen says it (_follow_field).
        self.kind.hide()
        self._entry_shown = not fixed_source
        self.entry = QComboBox(self)
        self.entry.setObjectName("comboBox_module_widget_entry")
        words = {"range": _word("RasterExploringPanel", "Range"), RESULTS: _tr("Results"), "stat": _tr("Figures"),
                 PICK: _word("DockChrome", "Choose")}
        for name in catalogue.entries():
            index = self.kind.findData(name)
            if index >= 0:
                self.entry.addItem(words.get(name) or self.kind.itemText(index), name)
        self.variants = {
            RESULTS: Segments(((RESULTS, _tr("List"), ""), (RECORD, _word("ReadyDuos", "Card"), "")), self),
            "stat": Segments((("stat", _tr("A figure"), ""), (SUMMARY, _tr("Statistics"), "")), self),
            # « One · Several » is in the list itself: here a list, or values to tick with their counts (lot 5)
            PICK: Segments(((PICK, _tr("List"), ""), ("values", _tr("Values"), "")), self)}
        for name, segments in self.variants.items():
            segments.setObjectName("frame_module_widget_variant_" + name)
            segments.chosen.connect(self._take)
        self.layer = QComboBox(self)
        self.layer.addItem(_tr("Select a layer"), "")
        for layer in sorted(self._layers.values(), key=lambda layer: layer.name().casefold()):
            self.layer.addItem(layer.name(), layer.id())
        self.title = QLineEdit(self._row.get("title", ""), self)
        self.title.setMaxLength(model.MAX_ROW_TITLE)
        self.field = QgsFieldExpressionWidget(self)
        self.field.setObjectName("widget_module_field_expression")
        self.label_expression = QgsFieldExpressionWidget(self)
        self.label_expression.setObjectName("widget_module_chart_label_expression")
        self.label_expression.setAllowEmptyFieldName(True)
        self.aggregate = QComboBox(self)
        for value, text in (("count", "Count"), ("sum", "Sum"), ("mean", "Mean"), ("min", "Minimum"), ("max", "Maximum"),
                            *AGGREGATES):
            self.aggregate.addItem(_tr(text), value)
        _select(self.aggregate, self._row.get("aggregate", "count"))
        self.chart_format = QComboBox(self)
        self.chart_format.addItem(_word("AgentPanel", "Automatic"), "")
        for value, label in chart_formats():
            self.chart_format.addItem(label, value)
        if self._row.get("kind") == "chart":
            _select(self.chart_format, chart_format(self._row))
        self.summary_scope = QComboBox(self)
        for value, label in summary_scopes():
            self.summary_scope.addItem(label, value)
        _select(self.summary_scope, self._row.get("scope", SELECTION))
        # The statistics of a summary widget: those of the type of its field, ticked as it names them (_statistics).
        self.statistics = QWidget(self)
        self.statistics.setObjectName("widget_module_statistics")
        self._statistics_grid = QGridLayout(self.statistics)
        self._statistics_grid.setContentsMargins(0, 0, 0, 0)
        self._statistics_grid.setHorizontalSpacing(12)
        self._statistics_grid.setVerticalSpacing(2)
        self._statistic_boxes = {}
        self._statistics_type = ""
        self._stored_statistics = list(self._row.get("statistics") or []) if self._row.get("kind") == SUMMARY else []
        # The values of a zone also say the part of it from a value up: left empty, they do not.
        self.above = QLineEdit("" if self._row.get("above") is None else f"{self._row['above']:.15g}", self)
        self.above.setObjectName("lineEdit_module_share_above")
        self.above.setPlaceholderText(_tr("None"))
        self.choosers = ChooserFields(self)
        for label, control in ((_tr("Layer"), self.layer), (_tr("Field"), self.field), (_tr("Widget"), self.entry),
                               *(("", segments) for segments in self.variants.values()),
                               (_tr("Share of the zone above"), self.above),
                               (_tr("Aggregate"), self.aggregate), (_word("AgentWidgets", "Chart format"), self.chart_format),
                               (_tr("Chart label"), self.label_expression), (_tr("Statistics"), self.statistics),
                               (_word("AgentWidgets", "Data scope"), self.summary_scope), *self.choosers.rows(),
                               (_tr("Title"), self.title)):
            self.form.addRow(label, control)
            if label:  # a check box says its own words
                control.setAccessibleName(label)
        # A new chart, range or list of values shows its name (kinds.named_when_new), until the box is changed: a
        # change of kind follows it before. A widget edited keeps what it has; stored without it, it shows its name.
        self.show_title = QCheckBox(_tr("Show the name above the widget"), self)
        self.show_title.setObjectName("checkBox_module_show_title")
        self.show_title.setChecked(bool(self._row.get("show_title", bool(row))))
        self._title_default = not row  # the box follows the kind of a new widget until it is changed
        self.show_title.toggled.connect(self._title_toggled)
        self.form.addRow("", self.show_title)
        if fixed_source:
            self._visible(self.layer, False)
            self._visible(self.entry, False)
        self._named = not fixed_source  # whether the name above the widget is a choice of this form
        if fixed_source:
            self.show_title.hide()
        self.spatial = QWidget(self)
        spatial_form = self.spatial_form = QFormLayout(self.spatial)
        spatial_form.setContentsMargins(0, 0, 0, 0)
        settings = dict(DEFAULT_SETTINGS, **(self._row.get("settings") or {}))

        def ask(label, control):
            spatial_form.addRow(label, control)
            control.setAccessibleName(label)
            return control

        self.mode = QComboBox(self.spatial)
        self.mode.setObjectName("comboBox_module_choice_mode")
        for value, word in MODE_WORDS:
            self.mode.addItem(_word("FilterMateDockWidgetBase", word), value)
        _select(self.mode, self._row.get("mode", MULTIPLE))
        ask(_tr("Choice of features"), self.mode)
        self.display = QgsFieldExpressionWidget(self.spatial)
        self.display.setObjectName("comboBox_module_display_expression")
        self.display.setAllowEmptyFieldName(True)
        self._display_label = QLabel(self.spatial)  # its words follow the mode (``_mode_words``)
        spatial_form.addRow(self._display_label, self.display)
        self.targets = QTreeWidget(self.spatial)
        self.targets.setHeaderLabels([_tr("Target layers"), _tr("Representative point")])
        self.targets.setRootIsDecorated(False)
        self.targets.setUniformRowHeights(True)
        # The list a spatial widget is made for: about eight layers in view (``_fit_lists``), and the height the
        # dialog is given when it is made taller; the name of a layer takes the width the check of its point leaves.
        self.targets.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        header = self.targets.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        spatial_form.addRow(self.targets)
        self.predicates = QListWidget(self.spatial)
        for name in PREDICATES:
            item = QListWidgetItem(predicate_word(name), self.predicates)  # its label of the catalog is its data
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in settings["geometric_predicates"]
                               else Qt.CheckState.Unchecked)
        spatial_form.addRow(_tr("Spatial predicates"), self.predicates)
        # In a panel, the eight settings most widgets leave as they are (how the filters combine, the buffer, the
        # simplification) fold under one line: the form of a spatial filter was three screens of a dock high.
        self.more = QPushButton(self.spatial)
        self.more.setObjectName("pushButton_module_more_settings")
        self.more.setCheckable(True)
        self.more.setFlat(True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setStyleSheet("text-align: left;")
        spatial_form.addRow(self.more)
        self.source_operator = self._operators(settings["source_layer_combine_operator"])
        ask(_tr("Combine with the filter of the source layer"), self.source_operator)
        self.other_operator = self._operators(settings["other_layers_combine_operator"])
        ask(_tr("Combine with the filters of the other layers"), self.other_operator)
        self.buffer = QDoubleSpinBox(self.spatial)
        self.buffer.setRange(-MAX_BUFFER, MAX_BUFFER)  # a negative buffer shrinks, as in FILTERING
        self.buffer.setDecimals(2)
        self.buffer.setValue(settings["buffer_value"])
        spatial_form.addRow(_tr("Buffer (m)"), self.buffer)
        self.buffer_type = QComboBox(self.spatial)
        for name in BUFFER_TYPES:
            self.buffer_type.addItem(end_cap_word(name), name)  # « Rond », kept by its key (FILTERING's words)
        _select(self.buffer_type, settings["buffer_type"])
        ask(_word("FilterMateDockWidget", "Buffer type"), self.buffer_type)
        self.segments = QSpinBox(self.spatial)
        self.segments.setRange(1, MAX_SEGMENTS)
        self.segments.setValue(settings["buffer_segments"])
        spatial_form.addRow(_tr("Buffer segments"), self.segments)
        self.buffer_expression = QgsFieldExpressionWidget(self.spatial)
        self.buffer_expression.setAllowEmptyFieldName(True)
        self.buffer_expression.setFilters(QgsFieldProxyModel.Numeric)
        self._initial_buffer_expression = settings["buffer_value_expression"]
        spatial_form.addRow(_tr("Buffer distance expression"), self.buffer_expression)
        self.centroids = QCheckBox(_tr("Use the centroids of the source features"), self.spatial)
        self.centroids.setChecked(settings["use_centroids_source_layer"])
        spatial_form.addRow(self.centroids)
        self.simplify = QDoubleSpinBox(self.spatial)
        self.simplify.setRange(0, MAX_BUFFER)
        self.simplify.setDecimals(4)
        self.simplify.setValue(settings["simplify_tolerance"])
        spatial_form.addRow(_tr("Simplify tolerance"), self.simplify)
        self._more_settings = (self.source_operator, self.other_operator, self.buffer, self.buffer_type,
                               self.segments, self.buffer_expression, self.centroids, self.simplify)
        # Shown at once when one of them was set: a buffer of 150 m must not hide under a folded line.
        changed = any(settings[key] != DEFAULT_SETTINGS[key] for key in DEFAULT_SETTINGS
                      if key != "geometric_predicates")
        self.more.setVisible(embedded)
        self.more.toggled.connect(self._show_more)
        self.more.setChecked(changed or not embedded)
        self._show_more(self.more.isChecked())
        self.filter_source = QCheckBox(_tr("Also filter the source layer on the chosen features"), self.spatial)
        self.filter_source.setObjectName("checkBox_module_filter_source")
        self.filter_source.setChecked(bool(self._row.get("filter_source", True)))
        spatial_form.addRow(self.filter_source)
        self._mode_words()
        self._spatial_area = None
        if embedded:  # the editor of a panel scrolls its whole form
            self.column.insertWidget(1, self.spatial, 1)
        else:  # its 13 rows scroll on a short screen, Save stays in view
            area = self._spatial_area = QScrollArea(self)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # its width: _fit_lists
            area.setWidget(self.spatial)
            self.column.insertWidget(1, area, 1)
        self.kind.currentIndexChanged.connect(self._kind_picked)
        self.kind.activated.connect(self._kind_picked)  # the widget already shown, picked: no change of index
        self.entry.currentIndexChanged.connect(self._entry_picked)
        self.entry.activated.connect(self._entry_picked)
        self.aggregate.currentIndexChanged.connect(self._kind_changed)
        self.chart_format.currentIndexChanged.connect(self._validate)
        self.layer.currentIndexChanged.connect(self._source_picked)
        self.mode.currentIndexChanged.connect(self._mode_picked)
        self.field.fieldChanged[str, bool].connect(self._field_changed)
        for picker in (self.label_expression, self.display, self.buffer_expression):
            picker.fieldChanged[str, bool].connect(self._validate)
        self.targets.itemChanged.connect(self._validate)
        self.predicates.itemChanged.connect(self._validate)
        self._targets_menu = CheckableMenu(self.targets, self._validate, columns=(0, 1))
        self._predicates_menu = CheckableMenu(self.predicates, self._validate)
        for control in (self.entry, self.layer, self.aggregate, self.chart_format, self.summary_scope):
            control.setMinimumWidth(0)
            control.setMinimumContentsLength(12)
            control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for label, control in (("Widget", self.entry), ("Layer", self.layer), ("Title", self.title),
                               ("Field", self.field), ("Aggregate", self.aggregate),
                               ("Target layers", self.targets), ("Spatial predicates", self.predicates)):
            control.setAccessibleName(_tr(label))
        found = store.layer_of(self._row, self._project) if row else None
        if found is not None:
            _select(self.layer, found.id())
        elif row and row.get("layer_id") in self._layers:
            _select(self.layer, row["layer_id"])
        elif row is None and default_layer and not (
                coverage_rows.is_coverage(self._layers.get(default_layer)) and kind
                and kind not in coverage_rows.kinds(self._layers[default_layer])):
            _select(self.layer, default_layer)  # not a cloud or a raster for a widget asked that it does not take
        self._layer_changed()
        self._loading = False
        self.choosers.connect(self._validate, self._edited)
        # Observe the native pickers through their signals so restoring their state stays silent.
        for picker in (self.field, self.label_expression, self.display, self.buffer_expression):
            picker.fieldChanged[str, bool].connect(self._edited)
        for control in (self.kind, self.layer, self.aggregate, self.chart_format, self.summary_scope,
                        self.mode, self.source_operator, self.other_operator, self.buffer_type):
            control.currentIndexChanged.connect(self._edited)
        self.title.textChanged.connect(self._edited)
        self.above.textChanged.connect(self._edited)
        self.above.textChanged.connect(self._validate)
        for control in (self.show_title, self.centroids, self.filter_source):
            control.toggled.connect(self._edited)
        for control in (self.buffer, self.segments, self.simplify):
            control.valueChanged.connect(self._edited)
        self.targets.itemChanged.connect(self._edited)
        self.predicates.itemChanged.connect(self._edited)
        if embedded:
            from ..layout.mockup_layout import ROW_GAP
            self.column.setContentsMargins(0, 0, 0, 0)
            self.column.setSpacing(ROW_GAP)
            self.form.setVerticalSpacing(ROW_GAP)
            self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.choosers.wrap_labels()
            for form in (self.form, self.spatial_form):
                for index in range(form.rowCount()):
                    item = form.itemAt(index, QFormLayout.ItemRole.LabelRole)
                    if item is not None and isinstance(item.widget(), QLabel):
                        item.widget().setWordWrap(True)
        if not embedded:
            self.resize(460, self.height())

    def _offered(self):
        """The layers of the project a widget can read, by id."""
        return {layer.id(): layer for layer in self._project.mapLayers().values()
                if layer.isValid() and (isinstance(layer, QgsVectorLayer) or coverage_rows.offered(layer))}

    def _fields(self, layer):
        """The fields of the layer chosen; of a point cloud, its attributes that the widget chosen can filter; of a
        raster, its band."""
        if layer is None:
            return []
        if coverage_rows.is_coverage(layer):
            return list(coverage_rows.fields(layer, self.kind.currentData() if self._kind_chosen else ""))
        return list(layer.fields())

    @staticmethod
    def _taken(layer):
        return coverage_rows.kinds(layer) if layer is not None and coverage_rows.is_coverage(layer) else ()

    def _offer_kinds(self, layer):
        """A point cloud or a raster takes a range or a list of values, and the widgets made for it alone (the values
        of a zone, a section): the others are greyed while it is the layer, as those are for a layer of features. One
        of them chosen before gives way to the widget that suits the attribute."""
        taken = coverage_rows.kinds(layer) if coverage_rows.is_coverage(layer) else None

        def offered(name):
            return name in taken if taken is not None else name not in NO_FEATURES
        for index in range(self.kind.count()):
            self.kind.model().item(index).setEnabled(offered(self.kind.itemData(index)))
        for index in range(self.entry.count()):  # a line of the catalogue: as soon as one of its kinds is taken
            self.entry.model().item(index).setEnabled(
                any(offered(name) for name in catalogue.members(self.entry.itemData(index))))
        if not offered(self.kind.currentData()):
            self._kind_chosen, self._proposing = False, True
            try:
                _select(self.kind, taken[-1] if taken is not None else "values")
            finally:
                self._proposing = False
        self._show_entry()  # « List · Values » under « Choose »: not for a raster or a cloud

    def _edited(self, *_args):
        if not self._loading:
            self.edited.emit()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)  # styled first: the rows of the lists have the height they are shown with
        if self.kind.currentData() == "spatial":
            self._fit_lists()

    def _operators(self, chosen):
        """The combine operators of the catalog; "" (shown « — ») replaces the filter of before."""
        combo = QComboBox(self.spatial)
        combo.addItem("\u2014", "")
        for name in COMBINE_OPERATORS:
            combo.addItem(_word("FilterMateDockWidgetBase", name), name)
        _select(combo, chosen)
        return combo

    def _mode_words(self):
        """The words of the expression row follow the mode: a custom choice is a selection expression."""
        custom = self.mode.currentData() == CUSTOM
        label = _tr("Selection expression") if custom else _tr("Display field or expression")
        self._display_label.setText(label)
        self.display.setAccessibleName(label)
        self.display.setExpressionDialogTitle(label)

    def _fit_lists(self):
        """The heights of the lists of a spatial widget, from their rows as styled.

        Every predicate in view, BBOX the last of them included, and about ``TARGET_ROWS`` target layers. Measured
        once the dialog is styled: its style sheet sets the height of the rows, the padding and a minimum height
        that replaces one set before. On a screen too short for both, the target layers give back rows, never
        below three, so that Save stays in view.
        """
        targets, predicates = self.targets, self.predicates
        targets.ensurePolished()
        predicates.ensurePolished()
        row = max(predicates.sizeHintForRow(0), targets.sizeHintForRow(0) if targets.topLevelItemCount() else 0,
                  targets.fontMetrics().height() + 4)
        # In a panel each list is as high as what it lists: sized for the dialog, they left blank rows to scroll.
        own = predicates.sizeHintForRow(0) if self._embedded and predicates.sizeHintForRow(0) > 0 else row
        every = own * predicates.count() + 2 * predicates.frameWidth() + 2
        predicates.setMinimumHeight(every)
        predicates.setMaximumHeight(every)
        chrome = 2 * targets.frameWidth() + targets.header().sizeHint().height() + 2
        room = self._room()
        rows = TARGET_ROWS
        if self._embedded:
            rows = min(rows, max(3, targets.topLevelItemCount()))
        targets.setMinimumHeight(rows * row + chrome)
        while room and rows > 3 and self._whole("minimumSizeHint") > room:
            rows -= 1
            targets.setMinimumHeight(rows * row + chrome)
        shown = predicates.count()
        while room and shown > 4 and self._whole("minimumSizeHint") > room:
            shown -= 1  # then the predicates, down to four in view and a scroll bar
            predicates.setMinimumHeight(every - (predicates.count() - shown) * row)
        if not self._embedded:  # still too tall: the spatial form scrolls
            area = self._spatial_area  # as wide as its form, a scroll bar beside it: only the height scrolls
            area.setMinimumWidth(self.spatial.minimumSizeHint().width() + area.verticalScrollBar().sizeHint().width())
            self.layout().activate()  # the hints below at that width
            wanted = max(self.height(), self._whole("sizeHint"), self._whole("minimumSizeHint"))
            self.resize(self.width(), min(wanted, room) if room else wanted)
            self._keep_on_screen()

    def _keep_on_screen(self):
        """Qt placed the dialog at the height it had before it was shown: grown since, it is moved up into its
        screen."""
        screen = self.screen() if hasattr(self, "screen") else None
        if screen is None:
            return
        room, frame = screen.availableGeometry(), self.frameGeometry()
        top = max(room.top(), min(frame.top(), room.bottom() - frame.height() + 1))
        if top != frame.top():
            self.move(self.x(), self.y() + top - frame.top())

    def _whole(self, hint):
        """The height ``hint`` ("sizeHint" or "minimumSizeHint") of the window with its spatial form unscrolled.

        Each widget's own hint, called bound: ``QWidget.sizeHint(area)`` would skip QScrollArea's (no layout: -1).
        """
        def height_of(widget):
            return getattr(widget, hint)().height()
        height = height_of(self.window())
        if self._spatial_area is not None and self._spatial_area.isVisible():
            height += height_of(self.spatial) - height_of(self._spatial_area)
        return height

    def _room(self):
        """The height the dialog may take: nine tenths of its screen, 0 where none is known."""
        screen = self.window().screen() if hasattr(self, "screen") else None
        return int(screen.availableGeometry().height() * 0.9) if screen is not None else 0

    def _visible(self, widget, visible):
        widget.setVisible(visible)
        label = self.form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)

    def _propose_kind(self):
        """The widget that suits the field (``proposed_kind``): a range for a number, a list of values otherwise.

        Only while no widget was chosen, by the user or by what opened the editor: a choice is kept.
        """
        layer = self._layers.get(self.layer.currentData())
        name, is_expression, _valid = self.field.currentField()
        if self._kind_chosen or layer is None or not name or is_expression:
            return
        wanted = proposed_kind(layer, name)
        if kinds.get(wanted) is not None and self.kind.currentData() != wanted:
            self._proposing = True
            try:
                _select(self.kind, wanted)
            finally:
                self._proposing = False

    def _follow_field(self):
        """A range of numbers or a period, as the field chosen holds numbers or days: they are one line of the
        catalogue, where the user chooses neither. True when the kind changed: the form was said again for it."""
        kind = self.kind.currentData()
        entry = catalogue.entry_of(kind)
        layer = self._layers.get(self.layer.currentData())
        name, is_expression, _valid = self.field.currentField()
        if (not self._kind_chosen or not self._entry_shown or not catalogue.by_field(entry) or layer is None
                or not name or is_expression or coverage_rows.is_coverage(layer)):
            return False  # a form that shows no line of the catalogue (a source that is fixed) keeps its kind
        field = next((item for item in self._fields(layer) if item.name() == name), None)
        days = field is not None and chooser_rows.holds_days(field)
        if field is None or not (days or field.isNumeric()):
            return False  # a field kept that is neither: the form says so, as before
        wanted = catalogue.for_field(entry, days)
        index = self.kind.findData(wanted)
        if wanted == kind or index < 0 or not self.kind.model().item(index).isEnabled():
            return False
        self.kind.setCurrentIndex(index)  # said again by _kind_picked
        return True

    def _entry_picked(self, *_args):
        """A line of the catalogue picked by the user: the kind it stands for. The one it shows already when picked
        again, else the one its segments showed last, else the one it starts with (a range, until its field says a
        period)."""
        entry = self.entry.currentData()
        kinds_of_it, segments = catalogue.members(entry), self.variants.get(entry)

        def offered(name):
            index = self.kind.findData(name)
            return index >= 0 and self.kind.model().item(index).isEnabled()
        asked = (self.kind.currentData(), segments.current() if segments is not None else "", *kinds_of_it)
        # Never one that is greyed for the layer: the line is offered as soon as one of its kinds is
        self._take(next((name for name in asked if name in kinds_of_it and offered(name)), entry))

    def _take(self, kind):
        """``kind`` is the widget from now on, by the user: a line of the catalogue, one of its segments."""
        if self.kind.currentData() == kind:
            self._kind_picked()
        else:
            _select(self.kind, kind)  # said by _kind_picked

    def _show_entry(self):
        """The line of the catalogue that stands for the kind of now and, under it, which of its kinds it is."""
        kind = self.kind.currentData()
        entry = catalogue.entry_of(kind)
        self.entry.blockSignals(True)
        _select(self.entry, entry)
        self.entry.blockSignals(False)
        layer = self._layers.get(self.layer.currentData()) if hasattr(self, "layer") else None
        for name, segments in self.variants.items():
            # A raster or a point cloud takes values alone (its classes): no list to choose between
            shown = self._entry_shown and name == entry and not (
                name == PICK and layer is not None and coverage_rows.is_coverage(layer))
            self._visible(segments, shown)
            if shown:
                segments.set_current(kind)

    def _field_changed(self, *_args):
        self._propose_kind()
        if self._follow_field():
            return
        self._statistics()
        self.choosers.show()
        self._validate()

    def _kind_picked(self, *_args):
        if not self._proposing:
            self._kind_chosen = True  # by the user: the fields follow the widget from now on
        self._kind_changed()
        if self.kind.currentData() == "spatial" and not self.display.asExpression().strip():
            self.display.setField(self._exploring_expression())

    def _mode_picked(self, *_args):
        self._mode_words()
        self._validate()

    def _exploring_expression(self):
        """What EXPLORING shows the source with, in the mode asked: its display expression (a field is quoted).

        A custom choice is its expression: the one of a layer is not taken, the choice starts empty.
        """
        option = EXPLORING_EXPRESSIONS.get(self.mode.currentData())
        layer = self._layers.get(self.layer.currentData())
        expression = (self._exploring(self.layer.currentData()) or {}).get(option, "") if option else ""
        if layer is None or not isinstance(expression, str):
            return ""
        if any(field.name() == expression for field in layer.fields()):
            return '"' + expression.replace('"', '""') + '"'
        return expression

    def _title_toggled(self, _checked):
        self._title_default = False  # changed by the user, or for them (the options of a widget): theirs from now on

    def _kind_changed(self):
        kind = self.kind.currentData()
        self._visible(self.aggregate, kind == "stat")
        self._visible(self.chart_format, kind == "chart")
        self._visible(self.label_expression, kind == "chart")
        self._visible(self.statistics, kind == SUMMARY)
        self._visible(self.above, kind == ZONE_VALUES)
        self._visible(self.summary_scope, kind in ("stat", "chart", SUMMARY))
        # A count, statistics: always in a titled group, so no name to show or hide above it.
        self.show_title.setVisible(self._named and not kinds.shows_only(kind))
        if self._title_default:
            self.show_title.blockSignals(True)  # not a choice of the user
            self.show_title.setChecked(kinds.named_when_new(kind))
            self.show_title.blockSignals(False)
        self._visible(self.field, kind != "spatial" and self._uses_field())
        self.spatial.setVisible(kind == "spatial")
        if self._spatial_area is not None:
            self._spatial_area.setVisible(kind == "spatial")
        if kind == "spatial" and self.isVisible():
            self._fit_lists()  # picked in a dialog laid out for a field: it grows to show the target layers
        layer = self._layers.get(self.layer.currentData())
        previous, is_expression, _valid = self.field.currentField()
        if not previous:
            previous = self._row.get("data_expression") or self._row.get("field", "")
            is_expression = bool(self._row.get("data_expression"))
        # A range of numbers and a period are one line of the catalogue: its fields are the numbers and the days, and
        # the one chosen says which of the two the widget is (_follow_field). Where that line is not shown (a source
        # that is fixed), the kind stays: the numbers of a range, the days of a period.
        ranged = self._kind_chosen and self._entry_shown and catalogue.by_field(catalogue.entry_of(kind))
        numeric = self._kind_chosen and (
            (kind == "range" and not ranged) or (kind == "stat" and self.aggregate.currentData() not in COUNTS)
            or (kind == "chart" and self.chart_format.currentData() == HISTOGRAM))
        dated = self._kind_chosen and kind == PERIOD and not ranged
        self.field.blockSignals(True)
        self.field.setFilters(QgsFieldProxyModel.Numeric | QgsFieldProxyModel.Date if ranged
                              else QgsFieldProxyModel.Numeric if numeric
                              else QgsFieldProxyModel.Date if dated else QgsFieldProxyModel.AllTypes)
        if coverage_rows.is_coverage(layer):
            self.field.setLayer(None)
            self.field.setFields(coverage_rows.fields(layer, kind if self._kind_chosen else ""))
        else:
            self.field.setLayer(layer)
        days = ([field.name() for field in self._fields(layer) if chooser_rows.holds_days(field)]
                if ranged or dated else [])
        available = [field.name() for field in self._fields(layer)
                     if (not numeric or field.isNumeric()) and (not dated or field.name() in days)
                     and (not ranged or field.isNumeric() or field.name() in days)]
        retain_text = self._stored_field_is_missing(layer, previous) or (
            previous and is_expression and kind in ("chart", "stat", SUMMARY))
        if previous not in available and not retain_text:
            # Of the kind shown: a range asked for stays one of numbers where the layer has some
            own = [name for name in available if (name in days) == (kind == PERIOD)]
            previous = (own or available)[0] if available else ""
        self.field.setField(previous)
        self.field.setEnabled(layer is not None)
        self.field.blockSignals(False)
        if ranged and self._follow_field():
            return  # a period or a range of numbers, as the field kept says: said again from there
        if not self._proposing:
            self._propose_kind()  # the first field of a layer is selected without a signal
        self._statistics()
        self.choosers.show()
        self._show_entry()
        self._validate()

    def _statistics(self):
        """The statistics a summary widget may show, ticked: those of the type of its field (of a number for an
        expression, which has no type until it is read), as the widget edited names them, else the defaults of that
        type. Made again only when that type changes: another type starts from its own (a median is no text's)."""
        if self.kind.currentData() != SUMMARY:
            return
        layer = self._layers.get(self.layer.currentData())
        text, is_expression, _valid = self.field.currentField()
        known = layer is not None and text and not is_expression
        value_type = (field_value_type(layer, text) if known else "") or NUMBER
        if value_type == self._statistics_type:
            return
        self._statistics_type = value_type
        for box in self._statistic_boxes.values():
            self._statistics_grid.removeWidget(box)
            box.deleteLater()
        allowed = SUMMARY_STATISTICS[value_type]
        ticked = [key for key in self._stored_statistics if key in allowed] or list(SUMMARY_DEFAULTS[value_type])
        names = statistic_names()
        self._statistic_boxes = {}
        for index, key in enumerate(allowed):
            box = QCheckBox(names[key], self.statistics)
            box.setObjectName("checkBox_module_statistic_" + key)
            box.setChecked(key in ticked)
            box.toggled.connect(self._statistic_toggled)
            self._statistics_grid.addWidget(box, index // 2, index % 2)
            self._statistic_boxes[key] = box

    def _ticked_statistics(self):
        return [key for key, box in self._statistic_boxes.items() if box.isChecked()]

    def _statistic_toggled(self, *_args):
        self._validate()
        self._edited()

    def _source_picked(self, *_args):
        """The source of the widget was changed: a spatial filter empties its choice (spec 2).

        The list of targets is made again without the new source, and the display expression is the one EXPLORING
        keeps for the layer. Not while the editor sets up the layer of the widget it edits.
        """
        self._layer_changed()
        if not self._loading and self.kind.currentData() == "spatial":
            self.display.setField(self._exploring_expression())

    def _layer_changed(self):
        layer = self._layers.get(self.layer.currentData())
        self._offer_kinds(layer)
        if coverage_rows.is_coverage(layer):
            layer = None  # the pickers of the widgets it does not take
        for picker, saved in ((self.display, self._row.get("expression", "")),
                              (self.buffer_expression, self._initial_buffer_expression),
                              (self.label_expression, self._row.get("label_expression", ""))):
            expression = saved if self._loading else picker.asExpression()
            picker.blockSignals(True)
            picker.setLayer(layer)
            picker.setField(expression)
            picker.setEnabled(layer is not None)
            picker.blockSignals(False)
        held = {self.targets.topLevelItem(n).data(0, Qt.ItemDataRole.UserRole):
                (self.targets.topLevelItem(n).checkState(0) == Qt.CheckState.Checked,
                 self.targets.topLevelItem(n).checkState(1) == Qt.CheckState.Checked)
                for n in range(self.targets.topLevelItemCount())}
        # As the pass and the row find them (``layer_of``): by its id, else by its name. By its id alone, a target
        # whose layer was taken away and added again was listed unticked, and dropped at the next save
        # (review of 20/12/2026).
        stored = {}
        for target in self._row.get("targets", []):
            found = store.layer_of(target, self._project)
            stored.setdefault(found.id() if found is not None else target.get("layer_id"), target)
        self.targets.blockSignals(True)
        self.targets.clear()
        for layer in sorted(self._layers.values(), key=lambda layer: layer.name().casefold()):
            if layer.id() == self.layer.currentData() or coverage_rows.is_coverage(layer):
                continue
            spatial = getattr(layer, "isSpatial", None)
            if callable(spatial) and not spatial():
                continue  # a table without geometries: no spatial filter reaches it, and the row does not list it
            item = QTreeWidgetItem(self.targets, [layer.name(), ""])
            item.setData(0, Qt.ItemDataRole.UserRole, layer.id())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            target = stored.get(layer.id(), {})
            for column, checked in enumerate(held.get(layer.id(), (bool(target), target.get("centroid", False)))):
                item.setCheckState(column, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.targets.blockSignals(False)
        self._kind_changed()

    def refresh_layers(self):
        selected = self.layer.currentData()
        self._layers = self._offered()
        self.layer.blockSignals(True)
        self.layer.clear()
        self.layer.addItem(_tr("Select a layer"), "")
        for layer in sorted(self._layers.values(), key=lambda layer: layer.name().casefold()):
            self.layer.addItem(layer.name(), layer.id())
        _select(self.layer, selected)
        self.layer.blockSignals(False)
        self._layer_changed()

    def _validate(self, *_args):
        kind = self.kind.currentData()
        valid = bool(self.layer.currentData())
        refusal = self._refusal() if kind == "spatial" else ""
        if kind == ZONE_VALUES and self.above.text().strip() and self._above() is None:
            refusal, valid = _tr("“{0}” is not a number.").format(self.above.text().strip()), False
        if refusal or self._refusal_shown:  # the error of a save that failed is not ours to clear
            self.show_error(refusal)
            self._refusal_shown = bool(refusal)
        if kind == "spatial":
            # No predicate checked is Intersect (spec §2): the summary says it, the row stores it. No target ticked
            # is no refusal since 20/12/2026: the layers to filter are ticked in the row of the panel, as in
            # FILTERING, and the row says to tick them while it has none.
            valid = valid and not refusal
            valid = valid and all(self._valid_optional_expression(picker, MAX_EXPRESSION)
                                  for picker in (self.display, self.buffer_expression))
        elif kind in (CLOUD_CUT, CLICKED_OBJECT, SIMILAR_OBJECTS):
            valid = valid and kind in self._taken(self._layers.get(self.layer.currentData()))
        elif self._uses_field():
            text, is_expression, field_valid = self.field.currentField()
            layer = self._layers.get(self.layer.currentData())
            valid = valid and field_valid and bool(text.strip()) and not self._stored_field_is_missing(layer, text)
            if is_expression:
                valid = (valid and kind in ("stat", "chart", SUMMARY) and len(text) <= MAX_WIDGET_EXPRESSION
                         and (kind != "stat" or self.aggregate.currentData() not in COUNTS))
            elif (kind == "range" or kind == "stat" and self.aggregate.currentData() not in COUNTS
                  or kind == "chart" and self.chart_format.currentData() == HISTOGRAM):
                valid = valid and any(field.name() == text and field.isNumeric() for field in self._fields(layer))
            if valid and coverage_rows.is_coverage(layer):
                valid = text in coverage_rows.names(layer, kind)
        if kind == "chart":
            valid = valid and self._valid_optional_expression(self.label_expression, MAX_WIDGET_EXPRESSION)
        if kind == SUMMARY:
            valid = valid and bool(self._ticked_statistics())
        valid = valid and self.choosers.valid()
        self._valid = bool(valid)
        self._save.setEnabled(self._valid)
        self.validity_changed.emit(self._valid)

    def _stored_field_is_missing(self, layer, field):
        """Keep a deleted field visible for repair when editing the same source."""
        if layer is None or layer.id() != self._row.get("layer_id") or field != self._row.get("field"):
            return False
        # Of a cloud, every attribute: one the widget chosen does not take is not a missing one
        names = (coverage_rows.names(layer) if coverage_rows.is_coverage(layer)
                 else [definition.name() for definition in layer.fields()])
        return field not in names

    @staticmethod
    def _valid_optional_expression(picker, maximum):
        text, _is_expression, valid = picker.currentField()
        return not text.strip() or valid and len(picker.asExpression()) <= maximum

    def _uses_field(self):
        """Whether the widget reads a field: a number of features needs none, nor the section of a cloud, that draws
        its elevations, nor the object clicked in an orthophoto, read as it is drawn."""
        kind = self.kind.currentData()
        return kind not in (CLOUD_CUT, CLICKED_OBJECT, SIMILAR_OBJECTS) and (kind != "stat" or self.aggregate.currentData() not in (
            "count", PER))

    @staticmethod
    def remote(layer):
        """Whether the layer is a web service, whose values are not read to fill a form."""
        return classify_layer(layer).is_remote_service

    def _refusal(self):
        """Why the source cannot be the one of a spatial filter, "" when it can: a web service lists no features."""
        layer = self._layers.get(self.layer.currentData())
        if layer is not None and self.remote(layer):
            return _tr("A web service layer cannot be the source of a spatial filter: use a local copy of it.")
        return ""

    def is_valid(self):
        return self._valid

    def _show_more(self, shown):
        """Unfold or fold the settings of a spatial filter that few widgets change (``self._more_settings``)."""
        self.more.setText(("▾ " if shown else "▸ ") + _tr("More settings"))
        for control in self._more_settings:
            control.setVisible(shown)
            label = self.spatial_form.labelForField(control)
            if label is not None:
                label.setVisible(shown)

    def settings_line(self):
        """One line that stands for these settings while a panel shows them folded: what the widget is (the
        shape of a chart, what a count computes), its layer, its field or expression."""
        kind = self.kind.currentData()
        entry = catalogue.entry_of(kind)
        if kind in ("chart", "stat"):
            what = {"chart": self.chart_format, "stat": self.aggregate}[kind].currentText()
        elif kind != entry and entry in self.variants:
            what = self.variants[entry].button(kind).text()  # a card, the statistics: the word of its segment
        else:
            what = self.entry.itemText(self.entry.findData(entry)) or self.kind.currentText()  # as the form names it
        parts = [what, self.layer.currentText()]
        if kind != "spatial" and self._uses_field():
            parts.append(self.field.currentField()[0])
        return " · ".join(part.strip() for part in parts if part and part.strip())

    def _above(self):
        """The value typed, with a comma or a point; None for none, and for what is no number (``_refusal``)."""
        try:
            return float("".join(self.above.text().split()).replace(",", "."))
        except ValueError:
            return None

    def description(self):
        kind = self.kind.currentData()
        result = dict(kind=kind, layer=self.layer.currentData(), title=self.title.text().strip(),
                      show_title=self.show_title.isChecked())
        if kind != "spatial":
            text, is_expression, _valid = self.field.currentField()
            uses_field = self._uses_field()
            result["field"] = text if uses_field and not is_expression else ""
            if uses_field and is_expression and text.strip():
                result["data_expression"] = text.strip()
        if kind == ZONE_VALUES:
            result["above"] = self._above()
        if kind == "stat":
            result["aggregate"] = self.aggregate.currentData()
        if kind == SUMMARY:
            result["statistics"] = self._ticked_statistics()
        if kind in ("stat", "chart", SUMMARY):
            result["scope"] = self.summary_scope.currentData()
        if kind == "chart":
            result["shape"] = self.chart_format.currentData()
            result["label_expression"] = self.label_expression.asExpression().strip()
        if kind == "spatial":
            checked = [self.targets.topLevelItem(n) for n in range(self.targets.topLevelItemCount())
                       if self.targets.topLevelItem(n).checkState(0) == Qt.CheckState.Checked]
            result.update(
                mode=self.mode.currentData(), expression=self.display.asExpression().strip(),
                targets=[t.data(0, Qt.ItemDataRole.UserRole) for t in checked],
                centroid_targets=[t.data(0, Qt.ItemDataRole.UserRole) for t in checked
                                  if t.checkState(1) == Qt.CheckState.Checked],
                settings=dict(
                    geometric_predicates=[self.predicates.item(n).data(Qt.ItemDataRole.UserRole)
                                          for n in range(self.predicates.count())
                                          if self.predicates.item(n).checkState() == Qt.CheckState.Checked],
                    source_layer_combine_operator=self.source_operator.currentData(),
                    other_layers_combine_operator=self.other_operator.currentData(),
                    buffer_value=self.buffer.value(), buffer_type=self.buffer_type.currentData(),
                    buffer_segments=self.segments.value(), buffer_value_expression=self.buffer_expression.asExpression().strip(),
                    use_centroids_source_layer=self.centroids.isChecked(), simplify_tolerance=self.simplify.value()),
                filter_source=self.filter_source.isChecked())
        result.update(self.choosers.described())
        return result
