"""The gestures of one who replays a panel, on the real QgsFeaturePickerWidget. Run with python3 in a qgis/qgis image.

    docker run --rm --init --network none -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_panel_gestures.py

The keys go where Qt sends them: to the popup of the completer while it is open (QGIS opens it once the list of the
name typed is read), else to the field. A layer holds more features than the picker lists (its fetch limit, 1000),
and the picker reads its list again when it likes: every wait is for a condition, never a pause alone.

FM_GESTURES_BIG=200000 also times the steps on a layer of that many features (printed, not checked).
"""
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_panel_gestures_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
(WORK / "filter_mate").symlink_to(Path(__file__).resolve().parents[2], target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, Qt  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QAbstractItemView, QApplication, QLineEdit, QVBoxLayout, QWidget  # noqa: E402

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} panel gestures: {label}"
          + (f"  -- {str(detail)[:400]}" if not condition and detail != "" else ""), flush=True)


def until(condition, seconds=10.0):
    """Process events until ``condition`` holds; whether it does."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(condition())


def routed():
    """The widget Qt sends a key to: the focus widget of the popup open (the view of a list, the popup of a
    completer), else the focus widget."""
    popup = QApplication.activePopupWidget()
    return (popup.focusWidget() or popup) if popup is not None else QApplication.focusWidget()


def zones(names, name="zones"):
    layer = QgsVectorLayer("Polygon?crs=EPSG:2154&field=name:string&field=id:integer", name, "memory")
    features = []
    for index, text in enumerate(names):
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(700000 + index * 2000, 6600000,
                                                              701000 + index * 2000, 6601000)))
        feature.setAttributes([text, index + 1])
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


def target():
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "poles", "memory")
    QgsProject.instance().addMapLayer(layer)
    return layer


def row_for(layer, poles, chosen=()):
    return dict(id="m1.w1", kind="spatial", layer_id=layer.id(), layer_name=layer.name(), title="Zones", field="",
                on=True, icon="layers.png", show_title=False, mode="single_selection", expression='"name"', key="id",
                key_numeric=True, chosen=list(chosen), targets=[dict(layer_id=poles.id(), layer_name=poles.name())],
                settings=dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                              other_layers_combine_operator="", buffer_value=0.0, buffer_type="Round",
                              buffer_segments=5, buffer_value_expression="", use_centroids_source_layer=False,
                              simplify_tolerance=0.0),
                filter_source=True, by_layer={})


class Panel:
    """A spatial row of one feature in a window, a field beside it to click, and what it said (``said``)."""

    def __init__(self, layer, poles, chosen=()):
        from filter_mate.ui.widgets.spatial_row import SpatialRow
        self.host = QWidget()
        column = QVBoxLayout(self.host)
        self.row = SpatialRow(row_for(layer, poles, chosen), self.host)
        self.other = QLineEdit(self.host)
        column.addWidget(self.row)
        column.addWidget(self.other)
        self.host.resize(520, 220)
        self.host.show()
        self.host.activateWindow()
        self.said = []
        self.row.changed.connect(lambda widget: self.said.append(list(widget.get("chosen") or [])))
        self.layer, self.model = layer, self.row._picker_model()
        until(self.read)

    def read(self):
        """The picker has read its whole list (up to its fetch limit) and shows the choice, whose feature it has read
        too (beyond its list, a while after). Before its first read it lists the choice alone and says it is not
        loading."""
        whole = min(self.layer.featureCount(), self.model.fetchLimit()) if self.model is not None else 1
        return (self.model is not None and not self.model.isLoading() and not self.model.filterValue()
                and len(self.row._shown()) >= whole and self.row._current_id() == self.row._fid
                and (self.row._fid is None or self.row.control.feature().id() == self.row._fid))

    @property
    def line(self):
        return self.row._line()

    def name(self, fid):
        return self.layer.getFeature(fid)["name"] if fid is not None else None

    def chosen(self):
        """The names of the keys chosen (the ``id`` field)."""
        return [next(self.layer.getFeatures(f'"id" = {key}'))["name"] for key in self.row.widget.get("chosen") or []]

    def type(self, text, popup=True):
        """The user selects the name shown and types ``text``, each key where Qt sends it; with ``popup``, until the
        popup of the completer is open on the list of the name typed."""
        self.line.setFocus()
        until(lambda: self.line.hasFocus(), 3)
        self.line.selectAll()
        for character in text:
            QTest.keyClick(routed(), character)
        if popup:
            until(lambda: isinstance(QApplication.activePopupWidget(), QAbstractItemView)
                  and not self.model.isLoading() and self.model.filterValue() == self.line.text()[:len(text)], 10)

    def key(self, key):
        """A key where Qt sends it; the class of the widget that got it."""
        widget = routed()
        QTest.keyClick(widget, key)
        return type(widget).__name__

    def settled(self):
        """The name typed is done with, and the picker read its whole list again and shows the choice."""
        return until(lambda: not self.row._typed and self.read(), 10)

    def close(self):
        self.host.close()
        self.host.deleteLater()
        until(lambda: True, 0.05)


def popup_gestures(poles):
    from filter_mate.ui.widgets.spatial_row import FEATURE_ID_ROLE, FID_NULL
    names = ["Zone 12 bis", "Zone 13", "Zone 15 bis", "Zone 16", "Zone 17", "Old zone 13"]
    layer = zones(names)
    for typed, expected in (("bis", "Zone 12 bis"), ("13", "Old zone 13"), ("ZONE 17", "Zone 17")):
        panel = Panel(layer, poles, chosen=[4])
        panel.type(typed)
        popup = QApplication.activePopupWidget()
        opened = isinstance(popup, QAbstractItemView) and not popup.currentIndex().isValid()
        where = panel.key(Qt.Key.Key_Return)
        panel.settled()
        check(f"Enter at the open popup after « {typed} » chooses what the name names ({expected})",
              opened and where != "QgsFilterLineEdit" and panel.chosen() == [expected], (opened, where, panel.chosen()))
        check(f"after « {typed} », Enter: the field shows the name chosen and the list is whole",
              panel.line.text() == expected and not panel.model.filterValue() and not popup.isVisible()
              and panel.said == [[names.index(expected) + 1]], (panel.line.text(), panel.said))
        panel.close()

    panel = Panel(layer, poles, chosen=[4])
    panel.type("zone 1")
    popup = QApplication.activePopupWidget()
    moved = None
    for _ in range(len(names)):  # the completer moves in its popup, to an entry that « zone 1 » does not name
        panel.key(Qt.Key.Key_Down)
        moved = popup.currentIndex().data(FEATURE_ID_ROLE) if isinstance(popup, QAbstractItemView) else None
        if moved not in (None, 1, FID_NULL):  # 1: « Zone 12 bis », the first by name that starts with it; then the empty entry
            break
    panel.key(Qt.Key.Key_Return)
    panel.settled()
    check("Enter on the entry the user moved to in the popup chooses it",
          moved not in (None, 1, FID_NULL) and panel.row.widget["chosen"] == [moved] and panel.line.text() == panel.name(moved),
          (moved, panel.chosen()))
    panel.close()

    panel = Panel(layer, poles, chosen=[4])
    panel.type("zone 1")
    popup = QApplication.activePopupWidget()
    entries = [popup.model().index(number, 0) for number in range(popup.model().rowCount())] if isinstance(
        popup, QAbstractItemView) else []
    clicked = next((index for index in entries if index.data(FEATURE_ID_ROLE) not in (None, 1, FID_NULL)), None)
    if clicked is not None:
        fid = clicked.data(FEATURE_ID_ROLE)
        QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         popup.visualRect(clicked).center())
        panel.settled()
    check("an entry clicked in the popup is chosen, not what the name typed names",
          clicked is not None and panel.row.widget["chosen"] == [fid] and panel.line.text() == panel.name(fid)
          and panel.said == [[fid]], (clicked is not None, panel.chosen(), panel.said))
    panel.close()

    panel = Panel(layer, poles, chosen=[4])
    panel.type("zone 13")
    where = panel.key(Qt.Key.Key_Escape)
    panel.settled()
    check("Escape at the open popup forgets the name typed: the field shows the choice",
          where != "QgsFilterLineEdit" and not panel.row._typed and panel.line.text() == "Zone 16", (where,))
    QTest.mouseClick(panel.other, Qt.MouseButton.LeftButton)
    panel.other.setFocus(Qt.FocusReason.MouseFocusReason)
    until(lambda: panel.other.hasFocus(), 3)
    check("then the field left: nothing chosen, nothing said", panel.chosen() == ["Zone 16"] and panel.said == [],
          (panel.chosen(), panel.said))
    panel.close()

    for how in ("Filter clicked", "the field left", "Escape at the field"):
        panel = Panel(layer, poles, chosen=[4])
        panel.type("zone 1")
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.hide()  # closed by a click outside
        if how == "Filter clicked":
            panel.row.flush()
        elif how == "the field left":
            panel.other.setFocus(Qt.FocusReason.MouseFocusReason)
        else:
            panel.key(Qt.Key.Key_Escape)
        panel.settled()
        check(f"a fragment then {how}: the field shows the name of the choice the pass filters",
              panel.line.text() == "Zone 16" and panel.chosen() == ["Zone 16"] and panel.said == [],
              (panel.line.text(), panel.chosen()))
        panel.close()

    panel = Panel(layer, poles, chosen=[4])
    panel.type("bis")
    panel.key(Qt.Key.Key_Return)
    panel.key(Qt.Key.Key_Down)  # at once: the picker still reads its list
    check("a step right after Enter goes from the feature chosen, by name, not in the list still searched",
          panel.chosen() == ["Zone 13"], panel.chosen())
    panel.close()

    panel = Panel(layer, poles, chosen=[2])
    panel.type("bis")
    panel.row.next.click()
    panel.settled()
    check("a step while a name is typed forgets it: the list is whole, the next one offered",
          panel.chosen() == ["Zone 15 bis"] and not panel.model.filterValue() and panel.row.next.isEnabled(),
          (panel.chosen(), panel.model.filterValue()))
    panel.close()

    panel = Panel(layer, poles, chosen=[4])
    panel.line.setFocus()
    panel.line.setCursorPosition(0)
    panel.key(Qt.Key.Key_Backspace)
    check("Backspace at the start of the field begins no name", not panel.row._typed and panel.line.text() == "Zone 16")
    QTest.mouseClick(panel.line, Qt.MouseButton.LeftButton)
    panel.line.clearValue()  # its button
    panel.settled()
    check("the button of the field chooses nothing, and the field shows the empty entry",
          panel.chosen() == [] and panel.said == [[]] and panel.row._current_id() is None, (panel.chosen(), panel.said))
    panel.close()

    panel = Panel(layer, poles, chosen=[2])
    combo = panel.row._combo()
    combo.showPopup()
    until(lambda: QApplication.activePopupWidget() is not None, 3)
    listing = QApplication.activePopupWidget()
    panel.key(Qt.Key.Key_Down)
    unchanged = panel.chosen() == ["Zone 13"]
    panel.key(Qt.Key.Key_Return)
    until(lambda: not listing.isVisible(), 3)
    panel.settled()
    check("Down then Enter in the popup of the list (Alt+Down) choose its entry, as before",
          unchanged and panel.row.widget["chosen"] == [panel.row._current_id()] and panel.chosen() != ["Zone 13"]
          and panel.line.text() == panel.chosen()[0], panel.chosen())
    panel.close()

    for key in (Qt.Key.Key_Escape, Qt.Key.Key_Return):
        panel = Panel(layer, poles, chosen=[4])
        panel.type("zone 1")
        QApplication.activePopupWidget().hide()  # the popup of the completer closed
        panel.key(Qt.Key.Key_F4)  # F4 / Alt+Down: the list of the picker
        listing = QApplication.activePopupWidget()
        opened = until(lambda: listing is not None and listing.isVisible(), 3) and panel.row._typed
        if key == Qt.Key.Key_Return:
            panel.key(Qt.Key.Key_Down)
        entry = panel.row._combo().view().currentIndex().data(FEATURE_ID_ROLE)
        panel.key(key)
        panel.settled()
        if key == Qt.Key.Key_Escape:
            check("Alt+Down over a name typed, then Escape in the list: the name is forgotten, nothing chosen",
                  opened and panel.chosen() == ["Zone 16"] and panel.line.text() == "Zone 16" and panel.said == [],
                  (opened, panel.chosen(), panel.line.text(), panel.said))
        else:
            check("Alt+Down over a name typed, then Enter on an entry of the list: that entry is chosen",
                  opened and entry not in (None, FID_NULL) and panel.row.widget["chosen"] == [entry]
                  and panel.line.text() == panel.name(entry), (opened, entry, panel.chosen(), panel.line.text()))
        panel.close()


def homonyms(poles):
    layer = zones(["Zone 16", "Zone 17", "Zone 17", "Zone 18"], name="homonyms")
    panel = Panel(layer, poles, chosen=[3])
    panel.type("Zone 17")
    panel.key(Qt.Key.Key_Return)
    panel.settled()
    check("the name of the choice typed again keeps it, not its first homonym",
          panel.row.widget["chosen"] == [3] and panel.said == [], (panel.row.widget["chosen"], panel.said))
    panel.row.step(-1)
    panel.row.flush()
    check("the homonyms in the order of their ids", panel.row.widget["chosen"] == [2], panel.row.widget["chosen"])
    panel.close()


def one_order(poles):
    from filter_mate.ui.widgets import spatial_row
    layer = zones(["zone b", "Zone A", "Écluse", "Eau", "zone 10", "zone 9"], name="mixed")
    panel = Panel(layer, poles)
    seen = []
    while panel.row.step(1):
        seen.append(panel.chosen()[0])
    check("previous and next go by name without regard to case, the same on every QGIS",
          seen == ["Eau", "zone 10", "zone 9", "Zone A", "zone b", "Écluse"], seen)
    check("their tooltips say so", panel.row.next.toolTip() == spatial_row._tr("Next by name (Down)")
          and panel.row.previous.toolTip() == spatial_row._tr("Previous by name (Up)"))
    panel.close()


def beyond_the_fetch_limit(poles):
    from filter_mate.ui.widgets import spatial_row
    count = 1500
    names = ["Parcel %04d" % (count - index) for index in range(count)]  # fid 1: Parcel 1500 … fid 1500: Parcel 0001
    layer = zones(names, name="parcels")
    panel = Panel(layer, poles)
    check("the picker lists its fetch limit only", len(panel.row._shown()) == 1000, len(panel.row._shown()))
    panel.type("Parcel 0001")
    where = panel.key(Qt.Key.Key_Return)
    panel.settled()
    until(lambda: len(panel.row._shown()) >= 1000 and panel.read(), 10)  # its list read again, without it
    feature = panel.row.control.feature()
    check(f"a name typed beyond the fetch limit then Enter ({where}): chosen, and the picker stays on it",
          panel.row.widget["chosen"] == [count] and panel.row._current_id() == count and feature.isValid()
          and feature.id() == count and panel.line.text() == "Parcel 0001",
          (panel.row.widget["chosen"], panel.row._current_id(), panel.line.text()))
    check("the first by name: no previous", not panel.row.previous.isEnabled() and panel.row.next.isEnabled())
    panel.row.step(1)
    panel.row.flush()
    check("next goes to the one after it by name", panel.chosen() == ["Parcel 0002"], panel.chosen())
    order = panel.row._ordered().fids
    shown = [fid for fid, _ in panel.row._shown()]
    rank = {fid: order.index(fid) for fid in shown}
    edges = {shown[0], shown[-1], min(shown, key=rank.get), max(shown, key=rank.get)} - {order[0], order[-1]}
    offered = []
    for fid in sorted(edges):
        panel.row._choose(fid, at_once=True)
        panel.settled()
        offered.append((panel.name(fid), panel.row.previous.isEnabled(), panel.row.next.isEnabled()))
    check("previous and next are offered at either end of what the picker loaded, by name or in its list",
          edges and all(before and after for _, before, after in offered), offered)
    panel.row._choose(1, at_once=True)  # Parcel 1500, the last by name
    panel.settled()
    check("the last by name: no next", not panel.row.next.isEnabled() and panel.row.previous.isEnabled())
    panel.close()

    panel = Panel(layer, poles)
    panel.line.setFocus()
    panel.line.selectAll()
    QApplication.clipboard().setText("Parcel 0001")
    panel.line.paste()  # then Filter at once, before QGIS reads the list of the name
    check("a name pasted then Filter at once, before the picker reads its list: chosen",
          panel.row.flush() is True and panel.row.widget["chosen"] == [count], panel.row.widget["chosen"])
    panel.close()

    panel = Panel(layer, poles, chosen=[1400])  # Parcel 0101, beyond the list
    panel.row.step(1)
    panel.row.flush()
    check("from a choice beyond the list, next goes to the next by name", panel.chosen() == ["Parcel 0102"],
          panel.chosen())
    panel.close()

    limit = spatial_row.MAX_ORDERED
    spatial_row.MAX_ORDERED = 1000  # the layer is « too large to go through »
    try:
        panel = Panel(layer, poles, chosen=[2])
        until(lambda: "1,000" in panel.row.next.toolTip() or "1000" in panel.row.next.toolTip(), 3)
        check("on a layer too large to go through, no steps, and the tooltip says why",
              not panel.row.next.isEnabled() and not panel.row.previous.isEnabled()
              and panel.row.step(1) is False, panel.row.next.toolTip())
        panel.type("Parcel 0001")
        panel.key(Qt.Key.Key_Return)
        panel.settled()
        check("there a name typed then Enter is looked for by the provider",
              panel.row.widget["chosen"] == [count] and panel.line.text() == "Parcel 0001", panel.row.widget["chosen"])
        panel.close()
    finally:
        spatial_row.MAX_ORDERED = limit


def stage(poles):
    layer = zones(["Zone %d" % number for number in range(10, 22)], name="staged")
    panel = Panel(layer, poles, chosen=[2])
    panel.row.set_stage('"id" < 5')  # a pass: the picker reads the stage, its choice alone for a while
    enabled = panel.row.next.isEnabled() and panel.row.previous.isEnabled()
    panel.row.next.click()  # at once
    check("right after a pass the buttons are on and a click is not lost", enabled and panel.chosen() == ["Zone 12"],
          (enabled, panel.chosen()))
    panel.row.next.click()
    panel.row.next.click()
    panel.settled()
    check("the steps keep to the stage", panel.chosen() == ["Zone 13"] and not panel.row.next.isEnabled(),
          panel.chosen())
    layer.startEditing()
    feature = QgsFeature(layer.fields())
    feature.setAttributes(["Zone 135", 99])
    feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(0, 0, 1, 1)))
    panel.row.set_stage(None)
    until(lambda: panel.row.next.isEnabled(), 3)
    layer.addFeature(feature)  # an edit: the order is read again
    panel.row.step(1)
    panel.row.flush()
    check("a feature added since is in the order", panel.chosen() == ["Zone 135"], panel.chosen())
    layer.rollBack()
    panel.close()


def big(poles, count):
    from filter_mate.ui.widgets import spatial_row
    layer = QgsVectorLayer("Polygon?crs=EPSG:2154&field=name:string&field=id:integer", "big", "memory")
    features = []
    for index in range(count):
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(index, 0, index + 1, 1)))
        feature.setAttributes(["Parcel %06d" % ((index * 7919) % count), index + 1])
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    QgsProject.instance().addMapLayer(layer)
    panel = Panel(layer, poles, chosen=[count // 2])
    started = time.perf_counter()
    panel.row.step(1)
    first = time.perf_counter() - started
    times = []
    for _ in range(20):
        started = time.perf_counter()
        panel.row.step(1)
        times.append(time.perf_counter() - started)
    print(f"INFO panel gestures: {count} features (eager up to {spatial_row.EAGER_ORDERED}): first step "
          f"{first * 1000:.0f} ms, next steps {max(times) * 1000:.1f} ms at most", flush=True)
    started = time.perf_counter()
    panel.type("Parcel 000017", popup=False)
    panel.row.flush()
    print(f"INFO panel gestures: {count} features: an exact name then Filter "
          f"{(time.perf_counter() - started) * 1000:.0f} ms (typing included)", flush=True)
    panel.close()


def main():
    poles = target()
    popup_gestures(poles)
    homonyms(poles)
    one_order(poles)
    beyond_the_fetch_limit(poles)
    stage(poles)
    if os.environ.get("FM_GESTURES_BIG"):
        big(poles, int(os.environ["FM_GESTURES_BIG"]))


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    print("QGIS " + Qgis.QGIS_VERSION, flush=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
