"""Shared statistics/chart reads on real layers and edit signals, without the full dock or a provider key.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_widget_summary_cache.py
"""
import os
from pathlib import Path
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_widget_reads_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
ROOT = Path(os.environ.get("FM_REPO") or Path(__file__).resolve().parents[2])
(WORK / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsExpressionContextUtils, QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QWidget  # noqa: E402

RESULTS = []


def check(label, condition):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} widget reads: {label}", flush=True)


class Host:
    def __init__(self, name, rows):
        self.name, self.rows = name, rows
        self.values, self.bars = {}, {}

    def host_id(self):
        return self.name

    def widgets(self):
        return self.rows

    def immediate(self):
        return False

    def in_view(self):
        return True

    def set_widgets(self, rows):
        pass

    def set_error(self, widget_id, text):
        pass

    def set_value(self, widget_id, value):
        self.values[widget_id] = value

    def set_bars(self, widget_id, bars):
        self.bars[widget_id] = bars


def main():
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.core.agent import widgets
    from filter_mate.ui.controllers.widgets_driver import WidgetsDriver
    from filter_mate.ui.widgets.row_controls import number_text

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=n:integer&field=group:string", "readings", "memory")
    features = []
    for index, value in enumerate((1, 4, 9)):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([value, "A" if index < 2 else "B"])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(index, 0)))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    project.addMapLayer(layer)
    stat = widgets.make([], "stat", layer.id(), layer.name(), field="n", aggregate="sum")
    chart = widgets.make([stat], "chart", layer.id(), layer.name(), field="group")
    parent = QWidget()
    driver = WidgetsDriver(parent, lambda: None)
    counts = dict(stat=0, chart=0)
    original_stat, original_chart = agent_widgets.stat_value, agent_widgets.chart_bars

    def read_stat(row):
        counts["stat"] += 1
        return original_stat(row)

    def read_chart(row):
        counts["chart"] += 1
        return original_chart(row)

    agent_widgets.stat_value, agent_widgets.chart_bars = read_stat, read_chart
    try:
        first, second = Host("first", [stat, chart]), Host("second", [dict(stat), dict(chart)])
        driver.add_host(first)
        driver.add_host(second)
        project.setDirty(False)
        driver.refresh_stats()
        check("sum and categories are read correctly", first.values[stat["id"]] == number_text(14)
              and [(bar["value"], bar["count"]) for bar in first.bars[chart["id"]]] == [("A", 2), ("B", 1)])
        check("two hosts share one read", counts == dict(stat=1, chart=1))
        for _ in range(20):
            driver.refresh_stats()
        check("twenty refreshes read no unchanged data", counts == dict(stat=1, chart=1))
        check("reading changes neither filters nor project state", not layer.subsetString() and not project.isDirty())
        check("second host receives its values", second.values == first.values and second.bars == first.bars)
        layer.setSubsetString('"n" >= 4')
        driver.refresh_stats()
        check("a filter invalidates the readings", first.values[stat["id"]] == number_text(13)
              and counts == dict(stat=2, chart=2))
        layer.setSubsetString("")
        layer.startEditing()
        fid = next(feature.id() for feature in layer.getFeatures() if feature["n"] == 1)
        layer.changeAttributeValue(fid, 0, 5)
        driver.refresh_stats()
        check("attribute edits invalidate the readings", first.values[stat["id"]] == number_text(18))
        layer.renameAttribute(0, "height")
        driver.refresh_stats()
        check("a renamed field cannot display the old sum", first.values[stat["id"]] == number_text(None))
        layer.rollBack()
        driver.refresh_stats()
        check("rollback restores the sum", first.values[stat["id"]] == number_text(14))
        before = dict(counts)
        layer.dataChanged.emit()
        driver.refresh_stats()
        check("reload notifications invalidate the readings", counts == {key: value + 1 for key, value in before.items()})
        field = QgsField(layer.fields().at(0))
        field.setName("computed")
        QgsExpressionContextUtils.setProjectVariable(project, "factor", 2)
        layer.addExpressionField('"n" * @factor', field)
        virtual = widgets.make([stat, chart], "stat", layer.id(), layer.name(), field="computed", aggregate="sum")
        first.rows.append(virtual)
        driver.refresh_stats()
        check("virtual field is read", first.values[virtual["id"]] == number_text(28))
        QgsExpressionContextUtils.setProjectVariable(project, "factor", 3)
        driver.refresh_stats()
        check("virtual values stay current when the expression context changes",
              first.values[virtual["id"]] == number_text(42))
        driver.remove_host("first")
        driver.remove_host("second")
        check("the last host releases its cached results", not getattr(driver, "_summaries", {}) and not driver._layers)
        driver.teardown()
        project.clear()
        check("teardown and project clear are safe", driver._closed)
    finally:
        agent_widgets.stat_value, agent_widgets.chart_bars = original_stat, original_chart
        driver.teardown()


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
