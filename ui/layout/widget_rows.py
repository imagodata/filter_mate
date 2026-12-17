"""Adapters for moving the original Qt controls as complete visual rows."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .mockup_layout import EXPORTING_PAIRS, FILTERING_PAIRS

GRIP = 24  # px: the handle of a row, both ways

NATIVE_TITLES = {
    "filtering": ("Source layer", "Layers to filter", "Combine operators", "Geometric predicates", "Buffer"),
    "exporting": ("Layers to export", "Output projection", "Styles", "Output format", "Output folder", "ZIP archive"),
}
NATIVE_KEYS = {
    "filtering": ("source", "targets", "combine", "predicates", "buffer"),
    "exporting": ("layers", "projection", "styles", "format", "folder", "zip"),
}


def tr(text):
    return QCoreApplication.translate("LayoutEditor", text)


@dataclass
class Row:
    key: str
    owner: str
    button: Any
    holder: Any
    control: Any
    title: str
    handles: list = field(default_factory=list)
    heading: Any = None
    native: bool = False
    anchor: Any = None  # what its button is centred on, instead of the whole holder: the band of its card
    card: Any = None  # shown instead of its fields (ui/layout/native_filtering.py)


@dataclass
class Host:
    key: str
    page: Any
    keys: Any
    values: Any
    aligner: Any
    extras: list = field(default_factory=list)


def _contains(layout, anchor):
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is anchor or (item.layout() is not None and _contains(item.layout(), anchor)):
            return True
    return False


def native_hosts(dock, skip=()):
    """Wrap each original top-level row without replacing its named widgets or layouts."""
    hosts, rows = {}, {}
    for key, pairs in (("filtering", FILTERING_PAIRS), ("exporting", EXPORTING_PAIRS)):
        page = getattr(dock, key.upper(), None)
        keys = getattr(dock, f"verticalLayout_{key}_keys", None)
        values = getattr(dock, f"verticalLayout_{key}_values", None)
        if page is None or keys is None or values is None:
            continue
        host = hosts[key] = Host(key, page, keys, values, getattr(dock, f"_fm_aligner_{key}", None))
        for number, (button_name, anchor_name) in enumerate(pairs):
            if key + "." + NATIVE_KEYS[key][number] in skip:
                continue
            button, anchor = getattr(dock, button_name, None), getattr(dock, anchor_name, None)
            if button is None or anchor is None:
                continue
            at = next((i for i in range(values.count()) if values.itemAt(i).widget() is anchor
                       or (values.itemAt(i).layout() is not None and _contains(values.itemAt(i).layout(), anchor))), -1)
            if at < 0:  # FILTERING off lends the source chooser to EXPLORING; it stays there.
                continue
            item = values.takeAt(at)
            holder = QWidget(page)
            holder.setObjectName("widget_layout_row_" + key + "_" + NATIVE_KEYS[key][number])
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(4)
            heading = QWidget(holder)
            head = QHBoxLayout(heading)
            head.setContentsMargins(0, 0, 0, 0)
            title = QLabel(tr(NATIVE_TITLES[key][number]), heading)
            title.setTextFormat(Qt.TextFormat.PlainText)
            title.setWordWrap(True)
            head.addWidget(title, 1)
            grip = QPushButton("⠿", heading)
            grip.setObjectName("toolButton_layout_row_grip")
            grip.setFixedSize(GRIP, GRIP)
            grip.setToolTip(tr("Move the complete row, including its button"))
            grip.setAccessibleName(grip.toolTip())
            if getattr(dock, "_icon_manager", None) is not None:
                dock._icon_manager.set_button_icon(grip, "layout_grip.svg")
                if not grip.icon().isNull():
                    grip.setText("")
            head.addWidget(grip)
            column.addWidget(heading)
            content = QWidget(holder)
            body = QVBoxLayout(content)
            body.setContentsMargins(0, 0, 0, 0)
            body.setSpacing(0)
            if item.layout() is not None:
                child = item.layout()
                child.setParent(None)
                body.addLayout(child)
            else:
                body.addWidget(item.widget())
            column.addWidget(content)
            heading.hide()
            values.insertWidget(at, holder)
            row_id = key + "." + NATIVE_KEYS[key][number]
            rows[row_id] = Row(row_id, key, button, holder, content, tr(NATIVE_TITLES[key][number]),
                               [button, holder, title, grip], heading, True)
        host.extras = [values.itemAt(i).widget() for i in range(values.count())
                       if values.itemAt(i).widget() is not None
                       and all(values.itemAt(i).widget() is not row.holder for row in rows.values())]
    return hosts, rows


def module_host(tab):
    return Host(tab.host_id(), tab, tab._keys, tab._values, tab._aligner)


def module_rows(tab):
    rows = {}
    for row_id in tab._row_order:
        button, control, _error, holder = tab._views[row_id]
        description = tab._rows[row_id]
        title = str(description.get("title") or description.get("field") or description.get("layer_name") or row_id)
        grip = holder.findChild(QPushButton, "toolButton_layout_row_grip")
        if grip is None:
            grip = QPushButton("⠿", holder)
            grip.setObjectName("toolButton_layout_row_grip")
            grip.setFixedSize(GRIP, GRIP)
            grip.setToolTip(tr("Move the complete row, including its button"))
            grip.setAccessibleName(grip.toolTip())
            holder.layout().itemAt(0).layout().addWidget(grip)
        if tab._icons is not None:
            tab._icons.set_button_icon(grip, "layout_grip.svg")
            if not grip.icon().isNull():
                grip.setText("")
        grip.hide()
        handles = [button, holder, grip]
        heading = holder.layout().itemAt(0).layout()
        handles.extend(heading.itemAt(i).widget() for i in range(heading.count())
                       if isinstance(heading.itemAt(i).widget(), QLabel))
        rows[row_id] = Row(row_id, tab.host_id(), button, holder, control, title, handles)
    return rows
