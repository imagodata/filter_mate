# -*- coding: utf-8 -*-
"""The mark of a local copy in the layer tree of QGIS, while its nodes come and go: no crash, the mark follows.

2026-11-29: QGIS 4.2.3 died on signal 11 in ``QIcon::paint``, called by the delegate of the layer tree, after a layer
on its local copy was moved as a drag and drop moves it (a clone of the node inserted, the node removed). The view
keeps its indicators by the address of their node (``QgsLayerTreeView::mIndicators``, raw pointers). The node was
deleted before its mark was taken off: ``removeIndicator`` raised (sip knew the node was gone), the indicator was
deleted all the same, and the next node QGIS made at the same address (the very next one: the allocator hands the
freed block back) was drawn with that deleted indicator.

No network, no model, no dock: the controller of the copies (``ui/controllers/stream_copy_actions``) on the layer tree
of a real QGIS window, and two layers on a copy (a web map of tiles on a GeoTIFF, put there by ``switch_to_copy``;
a WFS on a GeoPackage, its record written as the copy writes it). One case per run, chosen by FM_MARK_CASE:

    move      the layer moved by clone + removal, again and again
    remove    the layer removed from the project, made again
    group     a group holding the layer moved by clone + removal
    reopen    the project written, closed and read again
    reload    the controller stopped and started again (the plugin unloaded and loaded again)
    source    the source changed (Change Data Source) and put back on the copy
    exit      QGIS quits with the marks shown and the controller still started (the view goes first)
    exit_unloaded   the same after the controller stopped, as an unload stops it (the control of exit)
    all       every case but exit, in a row (default)

Each round: what the case does, the events let run (the refresh of the marks, the deferred deletions), nodes made and
removed (other layers: they take the freed addresses), then the layer tree painted (``repaint`` and ``grab``). After
each round: the mark is on the node of each layer on its copy, and on no other node. FM_MARK_ROUNDS rounds (200).

    docker run --rm --network none --user 1000:1000 -v "$PWD:/src:ro" -e FM_MARK_CASE=move qgis/qgis:stable bash -c \\
      "export HOME=/tmp/home TMPDIR=/tmp/qt FM_MARK_DATA=/tmp/home/data; mkdir -p /tmp/home /tmp/qt; \\
       dbus-run-session -- xvfb-run -a -s '-screen 0 1280x900x24' qgis --nologo --noversioncheck \\
       --profiles-path /tmp/profiles --code /src/tests/qgis_headless/check_stream_copy_marks.py; echo EXIT=\\$?"

QGIS 3.22: without ``dbus-run-session`` (its image has no user 1000 for the bus). The data must not be under the
temporary folder of QGIS (TMPDIR): ``exit`` by ``close`` would wait on the question about temporary layers.

Prints ``MARKCHECK`` lines (one per case and round reached, PASS / FAIL); QGIS ends with 0 when every check passed,
1 when one failed, 2 on the watchdog, 134 or 139 when it crashed (QGIS says "died on signal 11"; the round reached is
the last line printed).

2026-11-29, main (c4cfd12b): signal 11 in every run of move, remove, group, reopen, reload and source on QGIS 3.22,
3.44 and 4.2 (18 runs out of 18, between the 1st and the 86th round). Move alone, 12 runs out of 12 (those 3 and 9
more): by the 3rd round on 3.44 and 4.2, the 21st to the 142nd on 3.22. Exit and exit_unloaded end with 0. With the
fix: every case 200 rounds without a crash or a wrong mark on the three (move 4 times each); reopen on 3.22 is slower
(4 s a round): 150 rounds when the watchdog stopped it, then FM_MARK_ROUNDS=100 to its end.
"""
import faulthandler
import os
import random
import sys
import tempfile
import traceback

from qgis.core import (Qgis, QgsApplication, QgsProject, QgsProjectBadLayerHandler, QgsRasterLayer, QgsVectorLayer,
                       QgsVectorFileWriter, QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsPointXY)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QTimer
from qgis.utils import iface

REPO = os.environ.get('FM_REPO') or (os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                                     if '__file__' in globals() else '/src')
CASE = os.environ.get('FM_MARK_CASE', 'all')
ROUNDS = int(os.environ.get('FM_MARK_ROUNDS', '200'))
RESULTS = []
STATE = {}
faulthandler.enable(all_threads=True)
random.seed(int(os.environ.get('FM_SEED', '1129')))


def say(text):
    print(f'MARKCHECK {text}', flush=True)


def check(name, condition, detail=''):
    RESULTS.append(bool(condition))
    say(f"{'PASS' if condition else 'FAIL'} {name}" + ('' if condition else f'  -- {detail}'))


def _watchdog():
    say('FAIL watchdog: the cases did not reach their end in 10 minutes')
    os._exit(2)


QTimer.singleShot(10 * 60 * 1000, _watchdog)


# --- the plugin package, the layers on a copy -----------------------------------------------------------------

def plugin_package():
    root = tempfile.mkdtemp(prefix='fm_marks_pkg_')
    os.symlink(REPO, os.path.join(root, 'filter_mate'))
    sys.path.insert(0, root)
    sys.dont_write_bytecode = True


def write_tif(path):
    from osgeo import gdal
    dataset = gdal.GetDriverByName('GTiff').Create(path, 16, 16, 4, gdal.GDT_Byte)
    dataset.SetGeoTransform((100000.0, 1000.0, 0.0, 116000.0, 0.0, -1000.0))
    from osgeo import osr
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    dataset.SetProjection(srs.ExportToWkt())
    for band in range(1, 5):
        dataset.GetRasterBand(band).Fill(200)
    dataset = None


def write_gpkg(path):
    memory = QgsVectorLayer('Point?crs=EPSG:3857&field=num:integer', 'copie', 'memory')
    features = []
    for number in range(20):
        feature = QgsFeature(memory.fields())
        feature.setAttributes([number])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(100000 + number * 500, 110000)))
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = 'GPKG'
    options.layerName = os.path.splitext(os.path.basename(path))[0]
    if hasattr(QgsVectorFileWriter, 'writeAsVectorFormatV3'):
        QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsCoordinateTransformContext(), options)
    else:  # QGIS < 3.20
        QgsVectorFileWriter.writeAsVectorFormatV2(memory, path, QgsCoordinateTransformContext(), options)


def copied_layers(folder):
    """A web map of tiles on its GeoTIFF (through switch_to_copy) and a WFS on its GeoPackage (its record)."""
    from filter_mate.adapters.qgis import stream_copy
    from filter_mate.filtermate_core.domain import stream_copy as rules
    project = QgsProject.instance()
    tif = os.path.join(folder, 'tuiles_copie.tif')
    write_tif(tif)
    uri = 'type=xyz&url=http://127.0.0.1:9/tiles/{z}/{x}/{y}.png&zmin=0&zmax=14&crs=EPSG:3857'
    tiles = QgsRasterLayer(uri, 'Tuiles copiees', 'wms')
    project.addMapLayer(tiles)
    record = rules.LocalCopy(rules.KIND_IMAGE, uri, 'wms', tif, (100000.0, 100000.0, 116000.0, 116000.0),
                             'EPSG:3857', '2026-11-29T18:00:00', resolution=1000.0)
    stream_copy.switch_to_copy(tiles, record)
    gpkg = os.path.join(folder, 'parcelles_copie.gpkg')
    write_gpkg(gpkg)
    parcels = QgsVectorLayer(f'{gpkg}|layername=parcelles_copie', 'Parcelles copiees', 'ogr')
    service = "pagingEnabled='true' typename='fm:parcelles' url='http://127.0.0.1:9/wfs' version='2.0.0'"
    parcels.setCustomProperty(rules.PROPERTY, rules.LocalCopy(
        rules.KIND_FEATURES, service, 'WFS', gpkg, (100000.0, 110000.0, 110000.0, 110000.0), 'EPSG:3857',
        '2026-11-29T18:00:00', features=20).to_json())
    # Kept as a durable local layer: unloaded, FilterMate leaves it on its copy (no service to open here).
    parcels.setCustomProperty(stream_copy.data_store.PERSISTENT_PROPERTY, True)
    project.addMapLayer(parcels)
    return tiles, parcels


# --- one round: events, churn, paint, the marks checked -------------------------------------------------------

def settle(times=4):
    """The refresh queued by the signals of the tree runs, and the indicators deleted later are deleted."""
    for _ in range(times):
        QgsApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def churn():
    """Nodes made and removed: the next layer node takes the address the allocator just freed."""
    project = QgsProject.instance()
    made = [QgsVectorLayer('Point?crs=EPSG:3857', f'passant {index}', 'memory') for index in range(3)]
    project.addMapLayers(made)
    settle(1)
    paint()
    for layer in made[:2]:
        project.removeMapLayer(layer.id())
    STATE.setdefault('passing', []).append(made[2].id())
    if len(STATE['passing']) > 6:
        project.removeMapLayer(STATE['passing'].pop(0))


def paint():
    view = iface.layerTreeView()
    view.expandAll()
    view.viewport().repaint()
    view.grab()
    iface.mainWindow().grab()


def marks_follow(where, layers):
    """The mark on the node of each layer on its copy, and FilterMate's indicator on no other node."""
    from filter_mate.adapters.qgis import stream_copy
    view = iface.layerTreeView()
    root = QgsProject.instance().layerTreeRoot()
    actions = STATE['actions']
    wrong = []
    for layer in layers:
        if layer is None or QgsProject.instance().mapLayer(layer.id()) is None:
            continue
        node = root.findLayer(layer.id())
        mark = actions.mark_of(layer.id())
        if node is None:
            continue
        if stream_copy.record_of(layer) is not None:
            if mark is None or mark not in view.indicators(node):
                wrong.append(f'{layer.name()}: no mark on its node')
        elif mark is not None:
            wrong.append(f'{layer.name()}: marked, not on a copy')
    ours = {id(mark) for mark in (actions.mark_of(layer.id()) for layer in layers if layer is not None) if mark}
    for node in root.findLayers():
        for indicator in view.indicators(node):
            try:
                text = indicator.toolTip() or ''
            except (AttributeError, RuntimeError) as exc:  # the view holds a deleted indicator (another object now)
                wrong.append(f'a deleted indicator on {node.name()}: {exc}')
                continue
            if 'FilterMate reads this file' in text and id(indicator) not in ours:
                wrong.append(f'a FilterMate mark on {node.name()}')
    STATE.setdefault('wrong', []).extend(f'{where}: {text}' for text in wrong)
    return not wrong


def move(node, into=None):
    """As a drag and drop: a clone inserted where the node goes, then the node removed."""
    root = QgsProject.instance().layerTreeRoot()
    parent = node.parent()
    into = into or root
    clone = node.clone()
    into.insertChildNode(random.randint(0, len(into.children())), clone)
    if random.random() < 0.5:
        settle(1)  # the dock may let the events run between the two (a refresh then marks the node about to go)
        paint()
    parent.removeChildNode(node)
    return clone


def rounds(name, body):
    STATE['wrong'] = []
    for number in range(1, ROUNDS + 1):
        say(f'case {name} round {number}')
        body(number)
        settle()
        churn()
        paint()
        if not marks_follow(f'{name} round {number}', STATE['layers']):
            break
    check(f'{name}: {ROUNDS} rounds without a crash, the mark on the layer and nowhere else', not STATE['wrong'],
          STATE['wrong'][:3])


# --- the cases ------------------------------------------------------------------------------------------------

def case_move():
    root = QgsProject.instance().layerTreeRoot()

    def body(number):
        layer = STATE['layers'][number % 2]
        move(root.findLayer(layer.id()))
    rounds('move', body)


def case_remove():
    project = QgsProject.instance()

    def body(number):
        tiles, parcels = STATE['layers']
        project.removeMapLayer(parcels.id())
        settle(1)
        paint()
        folder = tempfile.mkdtemp(prefix='fm_marks_again_', dir=STATE['folder'])
        made_tiles, made_parcels = copied_layers(folder)
        project.removeMapLayer(made_tiles.id())
        STATE['layers'] = [tiles, made_parcels]
    rounds('remove', body)


def case_group():
    root = QgsProject.instance().layerTreeRoot()

    def body(number):
        group = STATE.get('group')
        if group is None:  # the layers on their copy grouped (each node moved into the group)
            group = root.insertGroup(0, 'Copies locales')
            for layer in STATE['layers']:
                move(root.findLayer(layer.id()), into=group)
        if number % 10 == 0:  # out of the group again, and the group removed
            for node in list(group.findLayers()):
                move(node)
            group.parent().removeChildNode(group)
            STATE['group'] = None
        else:  # the group moved: cloned with the layers in it, then removed with them
            STATE['group'] = move(group)
    STATE['group'] = None
    rounds('group', body)
    group = STATE.pop('group', None)
    if group is not None:
        for node in list(group.findLayers()):
            move(node)
        group.parent().removeChildNode(group)


def case_reopen():
    project = QgsProject.instance()
    path = os.path.join(STATE['folder'], 'marques.qgz')

    def body(number):
        ids = [layer.id() for layer in STATE['layers']]
        project.write(path)
        project.clear()
        STATE['passing'] = []
        settle(1)
        paint()
        project.read(path)
        STATE['layers'] = [project.mapLayer(layer_id) for layer_id in ids]
        root = project.layerTreeRoot()
        node = root.findLayer(ids[number % 2])
        if node is not None:
            move(node)
    rounds('reopen', body)


def case_reload():
    from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions

    def body(number):
        STATE['actions'].stop()
        settle(1)
        paint()
        STATE['actions'] = StreamCopyActions(iface, ask=lambda title, text, buttons: len(buttons) - 1)
        STATE['actions'].start()
        layer = STATE['layers'][number % 2]
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is not None:
            move(node)
    rounds('reload', body)


def case_source():
    from qgis.core import QgsDataProvider
    from filter_mate.adapters.qgis import stream_copy
    root = QgsProject.instance().layerTreeRoot()

    def body(number):
        tiles = STATE['layers'][0]
        record = stream_copy.record_of(tiles)
        if record is not None:  # Change Data Source of QGIS: to the service, the mark goes
            tiles.setDataSource(record.stream_source, tiles.name(), 'wms', QgsDataProvider.ProviderOptions())
            STATE['record'] = record
        else:  # and back on its copy
            stream_copy.switch_to_copy(tiles, STATE['record'])
        settle(1)
        move(root.findLayer(tiles.id()))
    rounds('source', body)


def case_exit():
    """QGIS quits, the marks shown, the controller still started (``exit``) or stopped first as an unload stops it
    (``exit_unloaded``, the control: what QGIS does at its end without the marks). FM_MARK_EXIT_HOW: ``close`` (the
    main window closed, as a user does; the default) or ``quit`` (QgsApplication.quit(), as the recordings do). By
    ``quit``, QGIS 3.44 dies on signal 11 in its own teardown with the marks taken off as well (the control, on main
    c4cfd12b: ``QgisApp::updateNewLayerInsertionPoint`` on its deleted layer tree view, from ~QgsProject)."""
    if CASE == 'exit_unloaded':
        STATE['actions'].stop()
        settle()
    say(f"leaving by {os.environ.get('FM_MARK_EXIT_HOW', 'close')}, the marks "
        + ('taken off' if CASE == 'exit_unloaded' else 'shown'))
    QgsProject.instance().setDirty(False)
    QTimer.singleShot(45 * 1000, lambda: (say('FAIL still running 45 s after the way out'), os._exit(4)))
    if os.environ.get('FM_MARK_EXIT_HOW', 'close') == 'close':
        iface.mainWindow().close()
    else:
        QgsApplication.instance().quit()


CASES = {'move': case_move, 'remove': case_remove, 'group': case_group, 'reopen': case_reopen,
         'reload': case_reload, 'source': case_source}


def main():
    try:
        say(f'QGIS {Qgis.QGIS_VERSION}, case {CASE}, {ROUNDS} rounds')
        plugin_package()
        from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions
        QgsProject.instance().setBadLayerHandler(QgsProjectBadLayerHandler())  # never a dialog
        # Not under the temporary folder of QGIS: it takes such layers for temporary ones and asks before closing.
        data = os.environ.get('FM_MARK_DATA') or None
        if data:
            os.makedirs(data, exist_ok=True)
        STATE['folder'] = tempfile.mkdtemp(prefix='fm_marks_', dir=data)
        QgsProject.instance().setFileName(os.path.join(STATE['folder'], 'marques.qgz'))
        STATE['actions'] = StreamCopyActions(iface, ask=lambda title, text, buttons: len(buttons) - 1)
        STATE['actions'].start()
        STATE['layers'] = list(copied_layers(STATE['folder']))
        settle()
        paint()
        check('the two layers on their copy are marked', marks_follow('start', STATE['layers']), STATE.get('wrong'))
        if CASE in ('exit', 'exit_unloaded'):
            case_exit()
            return
        for name in (CASES if CASE == 'all' else [CASE]):
            CASES[name]()
        STATE['actions'].stop()
        settle()
        paint()
        check('stopped, no mark left in the layer tree',
              not any(indicator for node in QgsProject.instance().layerTreeRoot().findLayers()
                      for indicator in iface.layerTreeView().indicators(node)
                      if 'FilterMate reads this file' in (indicator.toolTip() or '')))
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    say(f'{len(RESULTS) - failed}/{len(RESULTS)} passed')
    os._exit(1 if failed else 0)


QTimer.singleShot(1500, main)
