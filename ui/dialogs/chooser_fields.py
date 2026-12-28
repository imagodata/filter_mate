# -*- coding: utf-8 -*-
"""The settings of the widgets of a duo, in the form of a widget (``module_editor.WidgetEditor``): a choice in a list, a
period, the card of a feature, the results, the part of some values, a count for each feature of another layer, the card
several widgets share.

Each setting is a row of the form, shown for the widgets that take it. What the form does not ask (the key a list
chooses by, the values counted in a linked layer) stays as it is while the widget reads the same field.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.gui import QgsFieldExpressionWidget
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QSpinBox, QWidget

from ...core.modules import model
from ...core.modules.choosers import (
    CHOOSE_ONE, LEAST_LINES, LINES, MAX_COLUMNS, MAX_FIELDS, MAX_RELATED, MOST_LINES, OTHER_VIEW, PERIOD, PICK, RECORD,
    RELATED, RESULTS, TITLE,
)
from ...core.modules.spatial import SPATIAL
from ...core.modules.widget_types import COMPARE, PER, SEGMENTS, SHARE
from ...adapters.modules import chooser_rows, links
from ..widgets.check_field import CheckField

KINDS = ((PICK, "Choice in a list"), (PERIOD, "Period"), (RECORD, "Feature card"), (RESULTS, "Results"))
AGGREGATES = ((SHARE, "Share of some values"), (PER, "Number for each feature of another layer"))
VALUES_LISTED = 50
MOST_SHOWN = {RECORD: MAX_FIELDS, RESULTS: MAX_COLUMNS}
LIST_ROWS = 10  # shown at once in a list that opens
STAT, VALUES = "stat", "values"


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


class Ticks(CheckField):
    """A list with boxes that a field opens; ``most`` of them at most, the first ones ticked first."""

    def __init__(self, parent: QWidget, name: str, label: str, changed: Any) -> None:
        super().__init__(parent, name, label)
        self._changed, self.most = changed, 0
        self._order: List[Any] = []
        self.list = QListWidget(self)
        self.list.setObjectName(name + "_list")
        self.set_content(self.list)
        self.list.itemChanged.connect(self._ticked)
        self.all_wanted.connect(self._all)

    def offer(self, choices: Sequence[Tuple[Any, str]], ticked: Sequence[Any]) -> None:
        """``choices``: ``(value, name)``."""
        self.list.blockSignals(True)
        self.list.clear()
        for value, name in choices:
            item = QListWidgetItem(name, self.list)
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value in ticked else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        offered = [value for value, _name in choices]
        self._order = [value for value in ticked if value in offered]
        row = self.list.sizeHintForRow(0) if choices else 0
        self.list.setMinimumHeight(min(len(choices), LIST_ROWS) * max(row, 22) + 4)
        self._limit()

    def values(self) -> List[Any]:
        """Those ticked, in the order they were."""
        return list(self._order)

    def _items(self) -> List[Any]:
        return [self.list.item(index) for index in range(self.list.count())]

    def _ticked(self, *_args: Any) -> None:
        on = [item.data(Qt.ItemDataRole.UserRole) for item in self._items()
              if item.checkState() == Qt.CheckState.Checked]
        self._order = [value for value in self._order if value in on] + [value for value in on
                                                                         if value not in self._order]
        self._limit()
        self._changed()

    def _all(self, on: bool) -> None:
        self.list.blockSignals(True)
        kept = len(self._order)
        for item in self._items():
            ticked = item.checkState() == Qt.CheckState.Checked
            if on and not ticked and (not self.most or kept < self.most):
                item.setCheckState(Qt.CheckState.Checked)
                kept += 1
            elif not on and ticked:
                item.setCheckState(Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._ticked()

    def _limit(self) -> None:
        """With ``most`` ticked, the others wait for one of them to be unticked; and the field says the names."""
        full = bool(self.most) and len(self._order) >= self.most
        self.list.blockSignals(True)
        names = {}
        for item in self._items():
            value = item.data(Qt.ItemDataRole.UserRole)
            names[value] = item.text()
            flags = item.flags() | Qt.ItemFlag.ItemIsEnabled
            item.setFlags(flags & ~Qt.ItemFlag.ItemIsEnabled if full and value not in self._order else flags)
        self.list.blockSignals(False)
        self.set_names([names[value] for value in self._order])


class ChooserFields:
    """Args: the form, which calls ``show`` when its widget, its layer or its field changes."""

    def __init__(self, editor: Any) -> None:
        self._editor = editor
        self._read: Dict[str, Tuple] = {}  # what each list was filled for
        self._sorted = False  # the order of the results was read from the widget edited
        self._labels: Dict[QWidget, QWidget] = {}  # of the rows out of the form
        self.among = Ticks(editor, "comboBox_module_among", _tr("Values counted"), self._changed)
        self.per = self._combo("comboBox_module_per")
        self.look = self._combo("comboBox_module_look")
        self.fields = Ticks(editor, "comboBox_module_shown_fields", _tr("Fields shown"), self._fields_changed)
        self.subtitle = QgsFieldExpressionWidget(editor)
        self.subtitle.setObjectName("widget_module_subtitle")
        self.subtitle.setAllowEmptyFieldName(True)
        self.related = self._combo("comboBox_module_related")
        self.related_fields = Ticks(editor, "comboBox_module_related_fields", _tr("Fields of the linked layer"),
                                    self._changed)
        self.related_fields.most = MAX_RELATED
        self.sort = self._combo("comboBox_module_sort")
        self.descending = QCheckBox(_tr("The greatest first"), editor)
        self.descending.setObjectName("checkBox_module_descending")
        self.lines = QSpinBox(editor)
        self.lines.setObjectName("spinBox_module_lines")
        self.lines.setRange(LEAST_LINES, MOST_LINES)
        self.lines.setValue(self._view(RESULTS).get("lines", LINES))
        self.card = QLineEdit(self._row.get("card", ""), editor)
        self.card.setObjectName("lineEdit_module_card")
        self.card.setMaxLength(model.MAX_ROW_TITLE)
        self.card.setPlaceholderText(_tr("Alone in its card"))
        self.card.setToolTip(_tr("Widgets that follow one another with the same card name stand in one card"))

    @property
    def _row(self) -> Dict[str, Any]:
        """The widget as it was saved last."""
        return self._editor._row

    def _combo(self, name: str) -> QComboBox:
        combo = QComboBox(self._editor)
        combo.setObjectName(name)
        combo.setMinimumWidth(0)
        combo.setMinimumContentsLength(12)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        return combo

    def _put(self, control: QWidget, shown: bool) -> None:
        """A row of the form, or out of it: with Qt 5 a hidden row keeps its spacing, and these are eleven."""
        form, place = self._editor.form, self._editor.form.getWidgetPosition(control)[0]
        if shown == (place >= 0):
            return
        if not shown:
            taken = form.takeRow(control)
            self._labels[control] = taken.labelItem.widget() if taken.labelItem is not None else None
        else:
            controls = self._controls
            after = [*controls[controls.index(control) + 1:], self._editor.show_title]
            form.insertRow(next(row for row in (form.getWidgetPosition(other)[0] for other in after) if row >= 0),
                           self._labels[control], control)
        for widget in (control, self._labels[control]):
            if widget is not None:
                widget.setVisible(shown)

    @property
    def _controls(self) -> List[QWidget]:
        return [self.among, self.per, self.look, self.fields, self.subtitle, self.related, self.related_fields,
                self.sort, self.descending, self.lines, self.card]

    def wrap_labels(self) -> None:
        """The labels on several lines when they need it, those out of the form too."""
        for label in self._labels.values():
            if isinstance(label, QLabel):
                label.setWordWrap(True)

    def rows(self) -> List[Tuple[str, QWidget]]:
        """``(label, control)``, in the order of the form."""
        return [(_tr("Values counted"), self.among), (_tr("For each feature of"), self.per),
                (_tr("Shown as"), self.look), (_tr("Fields shown"), self.fields), (_tr("Subtitle"), self.subtitle),
                (_tr("Linked layer"), self.related), (_tr("Fields of the linked layer"), self.related_fields),
                (_tr("Sorted by"), self.sort), ("", self.descending), (_tr("Lines"), self.lines),
                (_tr("Card"), self.card)]

    def connect(self, validate: Any, edited: Any) -> None:
        """Once the form is filled: what the user changes from now on is an edit."""
        self._validate, self._edited = validate, edited
        for combo in (self.per, self.look, self.sort):
            combo.currentIndexChanged.connect(self._changed)
        self.related.currentIndexChanged.connect(self._related_changed)
        self.subtitle.fieldChanged[str, bool].connect(self._changed)
        self.descending.toggled.connect(self._changed)
        self.lines.valueChanged.connect(self._changed)
        self.card.textChanged.connect(self._changed)

    _validate = _edited = None
    _unlinked = ""  # the linked layer of the widget edited, when nothing links it any more

    def _changed(self, *_args: Any) -> None:
        if self._validate is not None:
            self._validate()
            self._edited()

    def _related_changed(self, *_args: Any) -> None:
        self._offer_related_fields()
        self._offer_sort()
        self._show_related()
        self._changed()

    def _fields_changed(self) -> None:
        self._offer_sort()
        self._changed()

    # --- what the form shows ----------------------------------------------------------------------------

    def _state(self) -> Tuple[str, str, Optional[Any], str]:
        """The widget, the figure, the layer and the field of the form."""
        editor = self._editor
        kind, aggregate = editor.kind.currentData(), editor.aggregate.currentData()
        layer = editor._layers.get(editor.layer.currentData())
        text, is_expression, _valid = editor.field.currentField()
        return kind, aggregate if kind == STAT else "", (
            layer if hasattr(layer, "fields") else None), "" if is_expression else text

    def _once(self, what: str, *about: Any) -> bool:
        """Whether a list is to be filled again: not for a change that says nothing new about it."""
        if self._read.get(what) == about:
            return False
        self._read[what] = about
        return True

    def _stored(self, layer: Optional[Any], *kinds: str) -> Dict[str, Any]:
        """The widget edited, while the form still shows its kind and its layer; {} otherwise."""
        row = self._row
        return row if layer is not None and row.get("layer_id") == layer.id() and row.get("kind") in kinds else {}

    def _view(self, kind: str) -> Dict[str, Any]:
        """What the results, or the card, of the widget edited have of their own: its row when it is that view, else
        what that view keeps beside the row since « List · Card » turned it (``choosers.OTHER_VIEW``); {} for a
        widget that is neither, or was never that view."""
        row = self._row
        if row.get("kind") == kind:
            return row
        kept = row.get(OTHER_VIEW) if row.get("kind") in (RECORD, RESULTS) else None
        return kept if isinstance(kept, dict) else {}

    def show(self) -> None:
        """The settings the widget takes, filled for its layer and its field."""
        kind, aggregate, layer, field = self._state()
        show, known = self._put, layer is not None
        show(self.among, aggregate == SHARE)
        show(self.per, aggregate == PER)
        show(self.look, kind in (STAT, VALUES) and known)
        show(self.card, kind != SPATIAL)  # a form of its own, as wide as the panel
        for control, wanted in ((self.fields, (RECORD, RESULTS)), (self.subtitle, (RECORD,)), (self.sort, (RESULTS,)),
                                (self.descending, (RESULTS,)), (self.lines, (RESULTS,))):
            show(control, kind in wanted)
        self._offer_look(kind)
        if aggregate == SHARE:
            self._offer_among(layer, field)
        if aggregate == PER:
            self._offer_per(layer)
        if kind in (RECORD, RESULTS):
            self._offer_fields(kind, layer, field)
            self._offer_related(kind, layer)
            self._offer_related_fields()
            self._offer_sort()
        self._show_related()

    def _show_related(self) -> None:
        kind = self._state()[0]
        linked = kind in (RECORD, RESULTS) and self.related.count() > 1
        self._put(self.related, linked)
        self._put(self.related_fields, linked and kind == RECORD and bool(self.related.currentData()))

    @staticmethod
    def _fill(combo: QComboBox, choices: Sequence[Tuple[str, Any]], chosen: Any) -> None:
        combo.blockSignals(True)
        combo.clear()
        for name, value in choices:
            combo.addItem(name, value)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))
        combo.blockSignals(False)

    def _offer_look(self, kind: str) -> None:
        if not self._once("look", kind):
            return
        row = self._row if self._row.get("kind") == kind else {}
        if kind == STAT:
            self._fill(self.look, [(_tr("A figure"), ""), (_tr("Compared with the whole layer"), COMPARE)],
                       row.get("look", ""))
        elif kind == VALUES:
            self._fill(self.look, [(_tr("A list"), ""), (_tr("Side by side, for two or three values"), SEGMENTS)],
                       row.get("look", "") if row.get("values") else SEGMENTS)

    def _offer_among(self, layer: Optional[Any], field: str) -> None:
        if not self._once("among", layer.id() if layer is not None else "", field):
            return
        index = layer.fields().lookupField(field) if layer is not None and field and not self._editor.remote(
            layer) else -1
        found = [value for value in layer.uniqueValues(index, VALUES_LISTED) if _plain(value)] if index >= 0 else []
        row = self._stored(layer, STAT)
        ticked = list(row.get("among") or ()) if row.get("field") == field else []
        values = sorted(dict.fromkeys(found + ticked), key=lambda value: (isinstance(value, str), value))
        self.among.offer([(value, str(value)) for value in values], ticked)

    def _offer_per(self, layer: Optional[Any]) -> None:
        own = layer.id() if layer is not None else ""
        others = sorted((other.name(), other.id()) for other in self._editor._layers.values()
                        if hasattr(other, "fields") and other.id() != own)
        if self._once("per", own, tuple(others)):
            held = self.per.currentData() or (self._stored(layer, STAT).get("per") or {}).get("layer_id")
            self._fill(self.per, [(_tr("Select a layer"), "")] + others, held)

    def _offer_fields(self, kind: str, layer: Optional[Any], field: str) -> None:
        self.fields.most = MOST_SHOWN[kind]
        own = layer.id() if layer is not None else ""
        if self._once("subtitle", own):
            self.subtitle.blockSignals(True)
            self.subtitle.setLayer(layer)
            self.subtitle.setField(self._view(RECORD).get("subtitle", "") if self._stored(layer, RECORD, RESULTS)
                                   else "")
            self.subtitle.blockSignals(False)
        before = self._read.get("fields")
        if not self._once("fields", kind, own, field):
            return
        names = [(item.name(), layer.attributeDisplayName(index) or item.name())
                 for index, item in enumerate(layer.fields()) if item.name() != field] if layer is not None else []
        row = self._stored(layer, RECORD, RESULTS)
        if before is not None and before[:2] == (kind, own):
            shown = self.fields.values()  # another title: what was ticked stays
        elif row:
            # Those of the view asked: its own, or those it had before the widget was turned into the other
            shown = list((self._view(kind) or row).get("fields") or ())
        else:
            shown = [name for name, _said in names][:chooser_rows.FIRST_FIELDS] if kind == RECORD else []
        self.fields.offer(names, shown[:MOST_SHOWN[kind]])

    def _offer_related(self, kind: str, layer: Optional[Any]) -> None:
        """The layers linked under this one: the relations of the project, the foreign keys of its database, what the
        forms and the joins of its layers say."""
        if not self._once("related", kind, layer.id() if layer is not None else ""):
            return
        vectors = [other for other in self._editor._layers.values() if hasattr(other, "fields")]
        linked = {link.child for link in links.between(vectors, self._editor._project)
                  if link.parent == layer.id()} if layer is not None else ()
        # That of the view asked: its own, or the one it had before the widget was turned into the other
        row = self._stored(layer, RECORD, RESULTS)
        held = ((self._view(kind) or row).get("related") or {}).get("layer_id", "")
        # The one it had stays offered when its relation is gone: the widget keeps it until the relation is back
        self._unlinked = held if held and held not in linked else ""
        names = sorted((other.name(), other.id()) for other in vectors if other.id() in (*linked, held))
        self._fill(self.related, [(_tr("None"), "")] + names, held)

    def _offer_related_fields(self) -> None:
        other = self._editor._layers.get(self.related.currentData() or "")
        if not self._once("related_fields", other.id() if other is not None else ""):
            return
        held = (self._view(RECORD) or self._row).get("related") or {}  # a card tells them, not a list
        ticked = held.get("fields") or () if other is not None and held.get("layer_id") == other.id() else ()
        self.related_fields.offer([(item.name(), other.attributeDisplayName(index) or item.name())
                                   for index, item in enumerate(other.fields())] if other is not None else [], ticked)

    def _offer_sort(self) -> None:
        if self._state()[0] != RESULTS:
            return  # a card has no order: that of its results is read the day the form shows them
        shown, other = self.fields.values(), self.related.currentData() or ""
        if not self._once("sort", tuple(shown), other):
            return
        first, self._sorted = not self._sorted, True
        row = self._view(RESULTS)
        held = row.get("sort") if first else self.sort.currentData()
        names = dict(zip(shown, self.fields.names()))
        self._fill(self.sort, [(_tr("Title"), TITLE)] + ([(self.related.currentText(), RELATED)] if other else [])
                   + [(names.get(name, name), name) for name in shown], held or (RELATED if other else TITLE))
        if first:
            self.descending.setChecked(bool(row.get("descending", bool(other))))

    # --- what it says -------------------------------------------------------------------------------------

    def valid(self) -> bool:
        kind, aggregate, layer, field = self._state()
        if aggregate == SHARE:
            return bool(self.among.values())
        if aggregate == PER:
            return bool(self.per.currentData())
        if kind == PERIOD:
            index = layer.fields().lookupField(field) if layer is not None and field else -1
            return index >= 0 and chooser_rows.holds_days(layer.fields().at(index))
        if kind == RECORD:
            text, _is_expression, valid = self.subtitle.currentField()
            return not text.strip() or valid
        return True

    def described(self) -> Dict[str, Any]:
        """Its part of ``WidgetEditor.description``: the arguments of ``rows.create_row``."""
        kind, aggregate, layer, field = self._state()
        found: Dict[str, Any] = {}
        if self.card.text().strip():
            found["card"] = self.card.text().strip()
        if kind == VALUES and layer is not None:
            found["look"] = self.look.currentData() or ""
        if kind == STAT and self.look.currentData():
            found["look"] = self.look.currentData()
        if aggregate == SHARE:
            found["among"] = self.among.values()
        if aggregate == PER:
            found["per"] = self.per.currentData()
        held = self._stored(layer, *CHOOSE_ONE)
        if kind in CHOOSE_ONE and held.get("field") == field and held.get("key"):
            found["key"] = held["key"]
        if kind in (RECORD, RESULTS):
            found["fields"] = self.fields.values()
            if self.related.currentData():
                found["related"] = self._related(kind)
        if kind == RECORD and self.subtitle.asExpression().strip():
            found["subtitle"] = self.subtitle.asExpression().strip()
        if kind == RESULTS:
            found.update(sort=self.sort.currentData() or TITLE, descending=self.descending.isChecked(),
                         lines=self.lines.value())
        return found

    def _related(self, kind: str) -> Dict[str, Any]:
        """The linked layer, with what the form does not ask: the values counted there, what they are called."""
        chosen, held = self.related.currentData(), (self._view(kind) or self._row).get("related") or {}
        kept = {name: held[name] for name in ("field", "among", "title") if name in held} \
            if held.get("layer_id") == chosen else {}
        return dict(kept, layer=chosen, fields=self.related_fields.values() if kind == RECORD else [],
                    **({"held": True} if chosen == self._unlinked else {}))


def _plain(value: Any) -> bool:
    return isinstance(value, (str, int, float)) and not (isinstance(value, float) and value != value)
