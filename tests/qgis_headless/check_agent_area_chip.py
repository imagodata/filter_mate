"""The work area chip of the AGENT panel (ui/widgets/agent_area_chip.py), and the choice it keeps (2026-11-30).

    docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/src qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_agent_area_chip.py

* the chip is on the row under the line, after the mode and the effort, and says the area in force: the data of the
  project, else the map;
* its menu offers automatic, the data of the project, the map and a layer; a choice is kept with the project, and every
  tool that takes an area reads it after what the request names (``work_area.resolve``);
* a request that names an area is not overridden; a layer that is gone, or a project with no data, gives the cascade;
* in a narrow dock the chip shrinks to what is left and keeps its words in the tooltip.
"""
import os
import sys
import tempfile
import types

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('FILTERMATE_LOG_DIR', '/tmp/fm-area-chip-logs')
from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QEvent, QPoint
from qgis.PyQt.QtGui import QHelpEvent

app = QgsApplication([], False)
app.initQgis()
package = types.ModuleType('filter_mate')
package.__path__ = [os.environ.get('FM_REPO', '/src')]
sys.modules['filter_mate'] = package
from filter_mate.ui.widgets.agent_panel import AgentPanel  # noqa: E402
from filter_mate.adapters.public_api import work_area  # noqa: E402
from filter_mate.core.agent import work_area as rules  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -- {detail}"), flush=True)


def points(name, spots):
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", name, "memory")
    QgsProject.instance().addMapLayer(layer)
    layer.startEditing()
    for number, (x, y) in enumerate(spots):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([number])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        layer.addFeature(feature)
    layer.commitChanges()
    return layer


def actions_of(chip):
    chip._fill_menu()
    return chip._menu.actions()


def pick(chip, title):
    chip._fill_menu()
    for action in chip._menu.actions():
        if action.text() == title:
            action.trigger()
            return
        if action.menu() is not None:
            for inner in action.menu().actions():
                if inner.text() == title:
                    inner.trigger()
                    return
    raise AssertionError(f"no entry {title!r}")


class _Canvas:
    """A map window of a headless QGIS: a rectangle in Lambert-93 (no canvas is made here)."""

    def extent(self):
        return QgsRectangle(300000.0, 6600000.0, 301000.0, 6601000.0)

    def mapSettings(self):
        from qgis.core import QgsCoordinateReferenceSystem
        return types.SimpleNamespace(destinationCrs=lambda: QgsCoordinateReferenceSystem("EPSG:2154"))


def main():
    from filter_mate.adapters.public_api import project_control
    project_control._canvas = lambda: _Canvas()
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    project.setFileName(os.path.join(tempfile.mkdtemp(), "zone.qgz"))
    panel = AgentPanel()
    panel.resize(700, 500)
    panel.show()
    app.processEvents()
    chip = panel.area_chip
    check("the chip is on the row, after the mode and the effort",
          chip.parent() is panel and chip.isVisibleTo(panel)
          and chip.geometry().left() > panel.effort_button.geometry().right()
          and chip.geometry().top() > panel.input.geometry().bottom(), chip.geometry())
    check("a project with no data but a map: the area is the map", chip.state() == (rules.VIEW, "", False)
          and "Map" in chip.text(), (chip.state(), chip.text()))
    app.processEvents()
    near = points("Près", [(100000.0, 6500000.0), (100500.0, 6500400.0)])
    far = points("Loin", [(900000.0, 6900000.0), (900800.0, 6900300.0)])
    chip.refresh()
    app.processEvents()
    check("with data the area is the data of the project", chip.state() == (rules.PROJECT, "", False)
          and "Project" in chip.text() and "automatic" not in chip.text(), (chip.state(), chip.text()))
    area = work_area.resolve()
    check("a request that names nothing takes the project", area.kind == rules.PROJECT and not area.chosen
          and "chosen" not in area.words, area.words)

    pick(chip, "Visible map")
    app.processEvents()
    check("the map is chosen: the chip says Map, and it is kept with the project", "Map" in chip.text()
          and work_area.choice() == "view" and chip.property("fm_chosen") is True, (chip.text(), work_area.choice()))
    area = work_area.resolve()
    check("a tool takes the map the user chose", area.kind == rules.VIEW and area.chosen
          and "chosen in the panel" in area.words and area.rect.xMinimum() == 300000.0, area.words)

    pick(chip, "Près")
    app.processEvents()
    app.processEvents()
    area = work_area.resolve()
    rect = area.rect
    check("a layer is chosen: the chip says its name, the tools take its extent",
          "Près" in chip.text() and area.kind == rules.GIVEN and area.chosen and rect.xMaximum() < 200000
          and work_area.choice() == f"layer:{near.id()}", (chip.text(), area.words, work_area.choice()))
    given = work_area.resolve(area="Loin")
    check("a request that names an area is not overridden by the choice", given.kind == rules.GIVEN and not given.chosen
          and given.rect.xMinimum() > 800000, given.words)
    given = work_area.resolve(extent_wkt="POLYGON((1 1, 2 1, 2 2, 1 2, 1 1))", crs="EPSG:2154")
    check("an extent given is not overridden either", not given.chosen and given.rect.xMaximum() == 2.0)
    check("the menu checks the layer chosen",
          [a.text() for a in chip._menu.actions() if a.isChecked()] == [] and any(
              inner.isChecked() and inner.text() == "Près"
              for action in actions_of(chip) if action.menu() is not None for inner in action.menu().actions()))

    project.removeMapLayer(near.id())
    chip.refresh()
    app.processEvents()
    area = work_area.resolve()
    check("the layer chosen is gone: the cascade answers (the project), the chip says so",
          area.kind == rules.PROJECT and not area.chosen and "Project" in chip.text(), (area.words, chip.text()))

    pick(chip, "Automatic (the project, else the map)")
    check("automatic: nothing is kept", work_area.choice() == "" and chip.property("fm_chosen") is False,
          work_area.choice())
    pick(chip, "Data of the project")
    area = work_area.resolve()
    check("the data of the project chosen: said chosen", area.kind == rules.PROJECT and area.chosen and "chosen" in area.words,
          area.words)
    project.removeMapLayer(far.id())
    check("the project chosen and no data: the cascade, no error", _no_error(work_area.resolve))

    # it is kept with the project file
    work_area.set_choice("view")
    path = project.fileName()
    project.write()
    project.clear()
    project.read(path)
    check("the choice comes back with the project file", work_area.choice() == "view", work_area.choice())
    work_area.set_choice("")

    def no_map():
        raise ValueError("QGIS has no map here")
    from filter_mate.adapters.public_api import project_control
    shown = project_control._canvas
    project_control._canvas = no_map
    chip.refresh()
    app.processEvents()
    check("no data and no map: the chip says None, and its tooltip says why", "None" in chip.text()
          and chip.state() == ("", "", False), (chip.text(), chip.state()))
    project_control._canvas = shown

    # a narrow dock: the chip shrinks, the tooltip keeps the words
    points("Près 2", [(100000.0, 6500000.0), (100500.0, 6500400.0)])
    chip.refresh()
    panel.resize(260, 500)
    app.processEvents()
    check("a narrow dock: the chip stays inside the panel", chip.geometry().right() <= panel.width()
          and chip.width() >= 30, (chip.geometry(), panel.width()))
    chip.event(QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), chip.mapToGlobal(QPoint(5, 5))))
    check("the tooltip says the area in words", "Work area of the agent" in chip.toolTip() and "automatic" in chip.toolTip(),
          chip.toolTip())
    panel.close()


def _no_error(call):
    try:
        call()
        return True
    except ValueError as exc:
        return "no map" in str(exc) or "shows nothing" in str(exc)  # no data and no map: said, not crashed


if __name__ == "__main__":
    import logging
    logging.raiseExceptions = False
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
