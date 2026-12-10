"""Choose, configure and preview a widget before adding it to the dashboard."""
from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QStyle, QVBoxLayout, QWidget,
)

from ...adapters.qgis.source_capability_probe import capability_for_layer
from ...core.agent.widgets import CHART, MAX_WIDGETS, RANGE, STAT, VALUES, has_field_filter
from ...core.modules.widget_types import chart_format
from ..widgets.agent_widgets_strip import default_title
from ..widgets.row_controls import ChartView, number_text, value_text
from .module_editor import WidgetEditor, _select


def _tr(text):
    return QCoreApplication.translate("AgentWidgets", text)


def _label(parent):
    label = QLabel(parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _remote(layer):
    capability = capability_for_layer(layer) if layer is not None else None
    return capability is not None and capability.is_remote_service


class DashboardWidgetCreator(WidgetEditor):
    preview_requested = pyqtSignal()

    def __init__(self, parent, project, default_layer, widgets):
        super().__init__(parent=parent, project=project, dashboard=True, default_layer=default_layer)
        self.setObjectName("dialog_dashboard_widget_creator")
        self._widgets = widgets
        self._visible(self.kind, False)

        types = QWidget(self)
        grid = QGridLayout(types)
        grid.setContentsMargins(0, 0, 0, 0)
        self._buttons_by_kind = {}
        group = QButtonGroup(self)
        purposes = {
            RANGE: _tr("Filter a numeric field between two bounds."),
            VALUES: _tr("Filter a field by ticking the values to keep."),
            STAT: _tr("Show a count or a numeric summary."),
            CHART: _tr("Explore the distribution of a field or expression."),
        }
        for index in range(self.kind.count()):
            kind = self.kind.itemData(index)
            button = QPushButton(self.kind.itemText(index), types)
            button.setObjectName("pushButton_dashboard_kind_" + kind)
            button.setProperty("fm_widget_kind", True)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setToolTip(purposes[kind])
            button.clicked.connect(lambda _checked=False, name=kind: self._choose_kind(name))
            group.addButton(button)
            grid.addWidget(button, index // 2, index % 2)
            self._buttons_by_kind[kind] = button
        self.form.insertRow(1, QCoreApplication.translate("Modules", "Widget"), types)
        self._purpose = _label(self)
        self.form.insertRow(2, "", self._purpose)
        self._purposes = purposes

        options = QWidget(self)
        disclosure = QHBoxLayout(options)
        disclosure.setContentsMargins(0, 0, 0, 0)
        self.details = QPushButton(_tr("Widget options"), options)
        self.details.setCheckable(True)
        self.details.setAutoDefault(False)
        self.details.toggled.connect(self._toggle_options)
        disclosure.addWidget(self.details)
        disclosure.addStretch(1)
        position, _ = self.form.getWidgetPosition(self.aggregate)
        self.form.insertRow(position + 1, "", options)

        self._hint = _label(self)
        self._hint.setObjectName("label_dashboard_widget_creation_hint")
        self.column.insertWidget(self.column.indexOf(self.error), self._hint)
        self._preview_area = QWidget(self)
        self._preview_layout = QVBoxLayout(self._preview_area)
        self._preview_layout.setContentsMargins(0, 0, 0, 0)
        self._preview_label = _label(self._preview_area)
        self._preview_label.setObjectName("label_dashboard_widget_preview")
        self._preview_layout.addWidget(self._preview_label)
        self._preview_chart = None
        self._preview_area.hide()
        self.column.insertWidget(self.column.indexOf(self.buttons), self._preview_area)
        self.preview = self.buttons.addButton(_tr("Preview"), QDialogButtonBox.ButtonRole.ActionRole)
        self.preview.setObjectName("pushButton_dashboard_widget_preview")
        self.preview.setAutoDefault(False)
        self.preview.clicked.connect(self.preview_requested.emit)
        self._save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self._save.setText(QCoreApplication.translate("Modules", "Add widget"))
        tab_order = (self.layer, *self._buttons_by_kind.values(), self.field, self.aggregate, self.details,
                     self.chart_format, self.label_expression, self.summary_scope, self.title,
                     self.preview, self._save, self.buttons.button(QDialogButtonBox.StandardButton.Cancel))
        for before, after in zip(tab_order, tab_order[1:]):
            QWidget.setTabOrder(before, after)
        self.layer.setFocus()

        self.validity_changed.connect(self._configuration_changed)
        self.title.textChanged.connect(self._configuration_changed)
        self.chart_format.currentIndexChanged.connect(self._kind_changed)
        self.summary_scope.currentIndexChanged.connect(self._configuration_changed)
        for signal_name in ("layersAdded", "layersRemoved"):
            signal = getattr(project, signal_name, None)
            if signal is not None:
                signal.connect(self.refresh_layers)
        if not self.layer.currentData():
            supported = [layer for layer in self._layers.values() if not _remote(layer)]
            if len(supported) == 1:
                _select(self.layer, supported[0].id())
        self._configuration_changed()

    def _choose_kind(self, kind):
        if self.kind.currentData() == kind:
            self._kind_picked()
        else:
            _select(self.kind, kind)

    def _toggle_options(self, expanded):
        self._show_options(expanded)
        self._fit_content()

    def _show_options(self, expanded):
        kind = self.kind.currentData()
        arrow = QStyle.StandardPixmap.SP_ArrowDown if expanded else QStyle.StandardPixmap.SP_ArrowRight
        self.details.setIcon(self.details.style().standardIcon(arrow))
        for control in (self.chart_format, self.label_expression, self.summary_scope, self.title):
            available = control is self.title or kind == CHART or (kind == STAT and control is self.summary_scope)
            self._visible(control, expanded and available)

    def _configuration_changed(self, *_args):
        layer = self._layers.get(self.layer.currentData())
        kind = self.kind.currentData()
        has_numbers = layer is not None and any(field.isNumeric() for field in layer.fields())
        self._buttons_by_kind[RANGE].setEnabled(layer is None or has_numbers)
        self._buttons_by_kind[VALUES].setEnabled(layer is None or bool(layer.fields()))
        self._buttons_by_kind[kind].setChecked(True)
        self._purpose.setText(self._purposes[kind])
        self._show_options(self.details.isChecked())

        description = self.description()
        if kind == STAT or description.get("field") or description.get("data_expression"):
            self.title.setPlaceholderText(default_title(description))
        else:
            self.title.setPlaceholderText("")
        hint = self._creation_hint(layer, kind, description)
        ready = self.is_valid() and not hint
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))
        self._save.setEnabled(ready)
        self.preview.setEnabled(ready)
        self.show_error("")
        self._clear_preview()

    def _creation_hint(self, layer, kind, description):
        rows = self._widgets()
        if len(rows) >= MAX_WIDGETS:
            return _tr("The dashboard is full. Remove a widget to add another.")
        if not self._layers:
            return _tr("Add a vector layer to the project to create a widget.")
        if layer is None:
            return QCoreApplication.translate("Modules", "Select a layer")
        if _remote(layer):
            return _tr("Choose a local layer or make a local copy of this service.")
        if kind in (RANGE, VALUES) and description.get("field") and has_field_filter(rows, layer.id(), description["field"]):
            return _tr("This field already has a filter widget. Choose another field or a chart or statistic.")
        if self.is_valid():
            return ""
        if kind == RANGE:
            return _tr("Choose a numeric field for the range.")
        if kind == CHART:
            return _tr("Check the chart field and any expressions in Widget options.")
        if kind == STAT:
            return _tr("Choose a field or a valid expression.")
        return _tr("Choose a field.")

    def _clear_preview(self):
        self._preview_area.hide()
        if self._preview_chart is not None:
            chart, self._preview_chart = self._preview_chart, None
            self._preview_layout.removeWidget(chart)
            chart.hide()
            chart.deleteLater()

    def show_preview(self, row, total=None, selection=None):
        self._clear_preview()
        caption = row["title"] or default_title(row)
        kind = row["kind"]
        if kind == RANGE:
            caption += " · " + f'{row["minimum"]:.12g} – {row["maximum"]:.12g}'
        elif kind == VALUES:
            values = [value_text(item)[:40] for item in row["values"][:5]]
            if len(row["values"]) > len(values):
                values.append("…")
            caption += " · " + _tr("{} values").format(len(row["values"])) + "\n" + ", ".join(values)
        elif kind == STAT and total is not None:
            shown = number_text(total)
            if selection and not selection["limited"]:
                shown = number_text(selection["value"]) + " / " + shown
            caption += " · " + shown
        elif kind == CHART and total:
            chart = ChartView(row["mode"], self._preview_area, shape=chart_format(row))
            chart.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            chart.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chart.setToolTip("")
            chart.set_bars(total)
            if selection and not selection["limited"]:
                chart.set_selection(selection["counts"])
            self._preview_layout.addWidget(chart)
            self._preview_chart = chart
        else:
            caption += "\n" + (_tr("No data in this scope.") if total == [] else _tr("Preview data is unavailable."))
        self._preview_label.setText(caption)
        self._preview_area.show()
        self._fit_content()

    def _fit_content(self):
        hint = self.sizeHint()
        self.resize(max(self.width(), hint.width()), hint.height())
        self._keep_on_screen()
