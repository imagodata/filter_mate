"""The work area submenu of the button "\u22ef" of the AGENT panel (ui/widgets/agent_area_menu.py), and the choice it keeps.

    docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/src qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_agent_area_menu.py

* nothing of it is on the row under the line (it was a chip there in 5.1.4); it is a submenu of the menu "\u22ef", whose
  title says the area in force: the data of the project, else the map, "(automatic)" when the user chose none;
* its entries offer automatic, the data of the project, the map and a layer; a choice is kept with the project, and
  every tool that takes an area reads it after what the request names (``work_area.resolve``);
* a request that names an area is not overridden; a layer that is gone, or a project with no data, gives the cascade.
"""
import os
import sys
import tempfile
import types

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('FILTERMATE_LOG_DIR', '/tmp/fm-area-chip-logs')
from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
                       QgsVectorLayer)
from qgis.PyQt.QtWidgets import QToolButton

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
    chip._fill()
    return chip.actions()


def pick(chip, title):
    chip._fill()
    for action in chip.actions():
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
    chip = panel.area_menu
    check("nothing of the area is on the row under the line", not hasattr(panel, "area_chip")
          and panel.findChild(QToolButton, "toolButton_agent_area") is None)
    check("the area is a submenu of the menu of the button \u22ef",
          chip.menuAction() in panel.more_menu.actions() and chip.parent() is panel.more_menu
          and panel.more_menu.actions().index(chip.menuAction()) > panel.more_menu.actions().index(
              panel.models_menu.menuAction()))
    panel.more_menu.aboutToShow.emit()
    check("a project with no data but a map: the area is the map, automatic", chip.state() == (rules.VIEW, "", False)
          and "Map" in chip.title() and "automatic" in chip.title(), (chip.state(), chip.title()))
    app.processEvents()
    near = points("Près", [(100000.0, 6500000.0), (100500.0, 6500400.0)])
    far = points("Loin", [(900000.0, 6900000.0), (900800.0, 6900300.0)])
    panel.more_menu.aboutToShow.emit()  # the title is read when the menu opens: it follows the layers added
    check("with data the area is the data of the project, still automatic", chip.state() == (rules.PROJECT, "", False)
          and "Project" in chip.title() and "automatic" in chip.title(), (chip.state(), chip.title()))
    checked = [a.text() for a in actions_of(chip) if a.isChecked()]
    check("the menu checks Automatic", checked == ["Automatic (the project, else the map)"], checked)
    area = work_area.resolve()
    check("a request that names nothing takes the project", area.kind == rules.PROJECT and not area.chosen
          and "chosen" not in area.words, area.words)

    pick(chip, "Visible map")
    app.processEvents()
    check("the map is chosen: the title says Map, no longer automatic, and it is kept with the project",
          "Map" in chip.title() and "automatic" not in chip.title() and work_area.choice() == "view",
          (chip.title(), work_area.choice()))
    area = work_area.resolve()
    check("a tool takes the map the user chose", area.kind == rules.VIEW and area.chosen
          and "chosen in the panel" in area.words and area.rect.xMinimum() == 300000.0, area.words)

    pick(chip, "Près")
    app.processEvents()
    app.processEvents()
    area = work_area.resolve()
    rect = area.rect
    check("a layer is chosen: the title says its name, the tools take its extent",
          "Près" in chip.title() and area.kind == rules.GIVEN and area.chosen and rect.xMaximum() < 200000
          and work_area.choice() == f"layer:{near.id()}", (chip.title(), area.words, work_area.choice()))
    given = work_area.resolve(area="Loin")
    check("a request that names an area is not overridden by the choice", given.kind == rules.GIVEN and not given.chosen
          and given.rect.xMinimum() > 800000, given.words)
    given = work_area.resolve(extent_wkt="POLYGON((1 1, 2 1, 2 2, 1 2, 1 1))", crs="EPSG:2154")
    check("an extent given is not overridden either", not given.chosen and given.rect.xMaximum() == 2.0)
    check("the menu checks the layer chosen",
          [a.text() for a in chip.actions() if a.isChecked()] == [] and any(
              inner.isChecked() and inner.text() == "Près"
              for action in actions_of(chip) if action.menu() is not None for inner in action.menu().actions()))

    project.removeMapLayer(near.id())
    panel.more_menu.aboutToShow.emit()
    app.processEvents()
    area = work_area.resolve()
    check("the layer chosen is gone: the cascade answers (the project), the title says so",
          area.kind == rules.PROJECT and not area.chosen and "Project" in chip.title() and "automatic" in chip.title(),
          (area.words, chip.title()))

    pick(chip, "Automatic (the project, else the map)")
    check("automatic: nothing is kept, the title says automatic", work_area.choice() == ""
          and "automatic" in chip.title(), (work_area.choice(), chip.title()))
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
    panel.more_menu.aboutToShow.emit()
    app.processEvents()
    check("no data and no map: the title says None", "None" in chip.title() and chip.state() == ("", "", False),
          (chip.title(), chip.state()))
    project_control._canvas = shown

    # a name with an ampersand is no shortcut, a long one is cut
    points("Eau & Co", [(100000.0, 6500000.0), (100500.0, 6500400.0)])
    points("Une couche au nom vraiment très long pour le menu", [(100000.0, 6500000.0), (100500.0, 6500400.0)])
    names = [a.text() for action in actions_of(chip) if action.menu() is not None for a in action.menu().actions()]
    check("a name with an ampersand is doubled in the entries", "Eau && Co" in names, names)
    pick(chip, "Une couche au nom vraiment très long pour le menu")
    check("a long layer name is cut in the title, the entry keeps it all", "…" in chip.title()
          and len(chip.title()) < 45, chip.title())
    work_area.set_choice("")
    # the row under the line keeps its buttons, in a narrow dock too
    panel.resize(260, 500)
    app.processEvents()
    check("a narrow dock: the mode and the effort stay inside the panel",
          panel.effort_button.geometry().right() <= panel.width(), (panel.effort_button.geometry(), panel.width()))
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
