# -*- coding: utf-8 -*-
"""
FilterMate 5 - screenshots of the real dock for the website (user guide section 13 and landing page).

Drives the dock in QGIS 4.2 with its GUI and saves PNGs into ``website/img/guide`` (override with
``FM5_SITE_OUT``). Run it with ``qgis --code``; it quits QGIS when it is done.

Images written (``fm5_<topic>.png``):

* ``fm5_vector_multiple``      dock, vector layer as the current layer: several features ticked in MULTIPLE SELECTION
* ``fm5_raster_exploring``     dock, raster as the current layer: band, pixel value, value range with the whole histogram (BANDS folded)
* ``fm5_pointcloud_exploring`` dock, point cloud as the current layer: classes (building), attribute ranges
* ``fm5_filtering_targets``    dock, vector source with raster and point cloud layers in the targets list
* ``fm5_vector_to_raster``     map canvas after a vector -> raster clip (clipped VRT)
* ``fm5_raster_to_vector``     map canvas after a raster value range -> vector filter
* ``fm5_pointcloud_to_vector`` map canvas after a point cloud class -> vector filter
* ``fm5_export_tab``           dock, EXPORTING tab with a raster, a point cloud and a vector layer
* ``fm5_configuration``        dock, Configuration tab at the RASTER / POINT_CLOUD options

Data. With ``FM5_DATA`` / ``FM5_GPKG`` / ``FM5_TILE`` set, the script uses real data: the square kilometre of
Fenouillet and Saint-Alban (Toulouse Métropole) of the site's videos, IGN BD TOPO buildings, roads and parcels
(``estavar.gpkg``, the name is kept for the scripts that read it), RGE ALTI DTM (``FM5_DTM``, default
``mnt_village.tif``) and LiDAR HD COPC (``estavar_village.copc.laz``). Without them it
falls back to the synthetic fixtures of ``tests/qgis_headless/make_fixtures.py`` (``FM_FIXTURES`` folder), so it
also runs in the official QGIS Docker images. Images made on synthetic data are INTERIM: regenerate them on the
real data before publishing the site.

Without a screen (Docker, Xvfb, a 1.5 scale; the data folder is mounted on /data)::

    scripts/guide_screenshots_headless.sh fm5        # PNGs in ~/dev/fm-guide/out/fm5, then ``publish``

Windows, real data (PowerShell; QGIS 4.2, plugin loaded from the repository through QGIS_PLUGINPATH)::

    $env:QGIS_PLUGINPATH = "\\\\wsl.localhost\\Ubuntu\\home\\simon\\dev"   # folder that contains filter_mate/
    $env:FM5_DATA = "<...>\\data_tm"                                       # mnt_village.tif
    $env:FM5_GPKG = "<...>\\data_tm\\estavar.gpkg"                          # batiment / parcelle / troncon_de_route
    $env:FM5_TILE = "<...>\\data_tm\\estavar_village.copc.laz"
    $env:FM5_SITE_OUT = "<repo>\\website\\img\\guide"
    qgis-bin.exe --nologo --noversioncheck --lang en --profiles-path "$env:TEMP\\fm5\\profiles" --profile fm5 `
        --code <repo>\\scripts\\fm5_site_screenshots.py

(on Windows ``REPO`` is found from this file; set ``FM_REPO`` when QGIS runs the script without ``__file__``).

Docker, synthetic data (from the repository root; the container writes into ``website/img/guide``)::

    docker run --rm -v "$PWD:/src" -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONUNBUFFERED=1 -e FM_FIXTURES=/tmp/fm \\
        qgis/qgis:stable bash -c 'python3 /src/tests/qgis_headless/make_fixtures.py /tmp/fm >/dev/null && \\
        timeout 900 xvfb-run -a -s "-screen 0 1920x1080x24" qgis --nologo --noversioncheck --lang en \\
        --profiles-path /tmp/profiles --code /src/scripts/fm5_site_screenshots.py; \\
        chown -R $(stat -c %u:%g /src) /src/website/img/guide'

The step engine and its helpers (waiting ``switched_to()`` after a current-layer change, ``targets_ready()``,
QSettings keys that avoid modal dialogs, the ``showException`` patch, ``os._exit``) come from
``tests/qgis_headless/run_gui_smoke.py``.
"""
import faulthandler
import json
import os
import shutil
import sys
import tempfile
import time
import traceback

from qgis.core import (Qgis, QgsApplication, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils,
                       QgsProject, QgsProviderRegistry, QgsRasterLayer, QgsVectorLayer)
from qgis.PyQt.QtCore import QPoint, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QPainter, QPixmap
from qgis.PyQt.QtWidgets import QApplication, QScrollArea
from qgis.utils import iface
import qgis.utils

STATE = {'results': [], 'python_errors': [], 'started': time.time(), 'rendered': False}
if sys.stdout is None or sys.stderr is None:  # qgis-bin started with no console (start /min): log to a file instead
    _log_dir = os.environ.get('FM5_SITE_OUT') or os.path.join(tempfile.gettempdir(), 'fm5')
    os.makedirs(_log_dir, exist_ok=True)
    sys.stdout = sys.stderr = open(os.path.join(_log_dir, 'fm5_site_screenshots.log'), 'w', encoding='utf-8')
faulthandler.enable(all_threads=True)


def _show_exception(type_, value, tb, msg=None, messagebar=False, level=None):
    """qgis.utils.showException opens a modal dialog that would block the run: record and print instead."""
    text = ''.join(traceback.format_exception(type_, value, tb)).strip()
    STATE['python_errors'].append(f"{msg or ''} {text.splitlines()[-1] if text else value}".strip())
    print(f"   [Python exception] {msg or ''}\n{text}", flush=True)


qgis.utils.showException = _show_exception


def _watchdog():
    print('FAIL   watchdog: the run did not finish in 12 minutes', flush=True)
    os._exit(2)


QTimer.singleShot(12 * 60 * 1000, _watchdog)

REPO = os.environ.get('FM_REPO') or (os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                                     if '__file__' in globals() else '/src')
PACKAGE = 'filter_mate'
EXCLUDED = ('.git', '.github', '.claude', '.serena', '_bmad', '_bmad-output', 'dist', 'build', 'scripts',
            'knowledge', 'website', 'tests', 'docs', 'logs', '__pycache__', '*.pyc', 'test_*.py')
POINT_CLOUD_MIN_VERSION = 32600
OUT = os.environ.get('FM5_SITE_OUT') or os.path.join(REPO, 'website', 'img', 'guide')
STEP_TIMEOUT = float(os.environ.get('FM_STEP_TIMEOUT', '90'))
REAL = bool(os.environ.get('FM5_DATA') and os.environ.get('FM5_GPKG') and os.environ.get('FM5_TILE'))
os.makedirs(OUT, exist_ok=True)
project = QgsProject.instance()

if REAL:
    # name of the layers in the project, as in fm5_gui_check.py
    # Fenouillet / Saint-Alban: the DTM spans 123 to 134 m; the range keeps the low ground (above 130 m there are
    # only the embankments of the roads)
    DS = {'vector': 'batiment', 'other_vector': 'parcelle', 'raster': 'mnt', 'cloud': 'lhd', 'multi': 'parcelle',
          'multi_display': '"id"', 'vector_display': '"usage_1"', 'raster_range': (123.0, 126.0), 'cloud_class': 6}
else:
    FIXTURES = os.environ.get('FM_FIXTURES', '/tmp/fm')
    try:
        with open(os.path.join(FIXTURES, 'manifest.json'), encoding='utf-8') as _stream:
            M = json.load(_stream)
    except Exception as _exc:
        print(f"FAIL   fixtures not readable in {FIXTURES}: {_exc} (run make_fixtures.py first)", flush=True)
        os._exit(3)
    DS = {'vector': 'zones', 'other_vector': None, 'raster': 'dem', 'cloud': 'cloud', 'multi': 'zones', 'multi_display': '',
          'vector_display': '',
          'raster_range': tuple(M['east_range']), 'cloud_class': 6}


def report(status, name, detail=''):
    STATE['results'].append((status, name))
    print(f"{status:<5}  {name}  {detail}".rstrip(), flush=True)


def check(name, condition, detail=''):
    report('PASS' if condition else 'FAIL', name, detail)
    return bool(condition)


def _on_log(message, tag, level):
    if tag == 'Python error':
        STATE['python_errors'].append(f"[{tag}] {message[:400]}")
        print(f"   [QGIS log {tag}] {message[:400]}", flush=True)


QgsApplication.messageLog().messageReceived.connect(_on_log)


# --- helpers -------------------------------------------------------------

def app():
    return qgis.utils.plugins[PACKAGE].app


def dock():
    return app().dockwidget


def coverage():
    return dock()._controller_integration.coverage_controller


def layer(name):
    found = project.mapLayersByName(name)
    return found[0] if found else None


def has_point_clouds():
    return Qgis.QGIS_VERSION_INT >= POINT_CLOUD_MIN_VERSION


def set_targets(target_names):
    combo = dock().checkableComboBoxLayer_filtering_layers_to_filter
    model = combo.model()
    for row in range(model.rowCount()):
        item = model.item(row)
        wanted = any(item.text().startswith(name + ' [') for name in target_names)
        item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
    button = dock().pushButton_checkable_filtering_layers_to_filter
    if not button.isChecked():
        button.setChecked(True)


def set_predicates(labels):
    d = dock()
    if not d.pushButton_checkable_filtering_geometric_predicates.isChecked():
        d.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
    d.comboBox_filtering_geometric_predicates.setCheckedItems(labels)


def run_task(name):
    dock().launchTaskEvent(False, name)


def tasks_idle():
    try:
        own = set(app().tasks_descriptions.values())
    except Exception:
        own = set()
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith('FilterMate') or task.description() in own]


def settled():
    """The post-filter window (the dock puts the source layer back in the combo for about 2 s) is over."""
    since = time.time()
    return lambda: tasks_idle() and time.time() - since > 2.5


def switched_to(name, coverage_page):
    """``name`` is current with its EXPLORING page and the delayed restore of its FILTERING settings is over."""
    since = time.time()

    def done():
        active = coverage().active_layer
        if coverage_page:
            right = active is not None and active.name() == name
        else:
            right = active is None and dock().mGroupBox_exploring_single_selection.isVisible()
        return right and tasks_idle() and time.time() - since > 2.5
    return done


def targets_ready(target_names):
    def done():
        d = dock()
        ids = {layer(name).id() for name in target_names}
        return (ids <= set(d.get_layers_to_filter() or [])
                and d.pushButton_checkable_filtering_layers_to_filter.isChecked()
                and d.pushButton_checkable_filtering_geometric_predicates.isChecked())
    return done


def registered(*layer_names):
    ids = [layer(name).id() for name in layer_names if layer(name) is not None]
    return len(ids) == len(layer_names) and all(layer_id in app().PROJECT_LAYERS for layer_id in ids)


def show_only(*names):
    """Visibility of the layers in the layer tree (the canvas shows what is checked)."""
    root = project.layerTreeRoot()
    for node in root.findLayers():
        node.setItemVisibilityChecked(node.layer().name() in names)


def refresh_canvas():
    """Condition: the canvas finished rendering after a refresh."""
    STATE['rendered'] = False
    for item in project.mapLayers().values():
        item.triggerRepaint()  # also invalidates the cached render of a layer whose renderer changed
    iface.mapCanvas().refresh()
    since = time.time()
    return lambda: STATE['rendered'] and time.time() - since > 1.0


def save(widget, name, crop_to=None):
    """Grab a widget to ``OUT/fm5_<name>.png`` (``crop_to`` is an optional QRect in widget coordinates)."""
    pixmap = widget.grab()
    if crop_to is not None:
        pixmap = pixmap.copy(crop_to)
    path = os.path.join(OUT, f'fm5_{name}.png')
    ok = pixmap.save(path, 'PNG')
    check(f'saved fm5_{name}.png', ok and os.path.getsize(path) > 2000, f'{pixmap.width()}x{pixmap.height()}')


def save_dock(name):
    save(dock(), name)


CROP_RATIO = 886 / 1431  # height / width of the map images (save_map)


def framed(extent, scale, minimum=150.0):
    """``extent`` grown by ``scale``, at least ``minimum`` map units wide, with the aspect of the map images."""
    from qgis.core import QgsRectangle
    centre = extent.center()
    width = max(extent.width() * scale, minimum)
    height = max(extent.height() * scale, minimum * CROP_RATIO)
    width = max(width, height / CROP_RATIO)
    return QgsRectangle(centre.x() - width / 2, centre.y() - width * CROP_RATIO / 2,
                        centre.x() + width / 2, centre.y() + width * CROP_RATIO / 2)


def kept_extent(name):
    """Bounding box of the features a filter kept (``extent()`` of a filtered OGR layer can be the full one)."""
    from qgis.core import QgsRectangle
    box = QgsRectangle()
    box.setMinimal()
    for feature in layer(name).getFeatures():
        if feature.hasGeometry():
            box.combineExtentWith(feature.geometry().boundingBox())
    return box if not box.isEmpty() else STATE['extent']


def save_map(name, extent, names):
    """Render ``names`` (top first) over ``extent`` into ``fm5_<name>.png``, away from the canvas.

    Grabbing the canvas gave stale images (an earlier extent, no point cloud drawn yet); a sequential
    render job with explicit settings waits for every layer, point clouds included.
    """
    from qgis.core import QgsMapRendererSequentialJob, QgsMapSettings
    from qgis.PyQt.QtCore import QSize
    from qgis.PyQt.QtGui import QColor
    settings = QgsMapSettings(iface.mapCanvas().mapSettings())
    settings.setLayers([layer(item) for item in names if layer(item) is not None])
    settings.setBackgroundColor(QColor('#ffffff'))
    settings.setOutputSize(QSize(1431, 886))  # 954 x 591 in the guide; 2147 x 1329 px at the 1.5 pixel ratio
    settings.setOutputDpi(144)
    settings.setExtent(extent)
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    path = os.path.join(OUT, f'fm5_{name}.png')
    ok = job.renderedImage().save(path, 'PNG')
    check(f'saved fm5_{name}.png', ok and os.path.getsize(path) > 2000, f'{settings.outputSize().width()}x'
          f'{settings.outputSize().height()} over {extent.toString(0)}')


def style_layers():
    """Readable colours: transparent polygons with a slate outline (LiDAR buildings are red), grey-scale raster."""
    from qgis.PyQt.QtGui import QColor
    from qgis.core import QgsFillSymbol
    for item in project.mapLayers().values():
        if isinstance(item, QgsVectorLayer):
            item.renderer().setSymbol(QgsFillSymbol.createSimple({
                'style': 'no', 'outline_color': '#16232b', 'outline_width': '0.6'}))
            item.triggerRepaint()
        elif type(item).__name__ == 'QgsPointCloudLayer' and item.renderer() is not None:
            pixels = getattr(getattr(Qgis, 'RenderUnit', None), 'Pixels', None)
            if pixels is None:  # QGIS < 3.30
                from qgis.core import QgsUnitTypes
                pixels = QgsUnitTypes.RenderPixels
            item.renderer().setPointSize(2.5)  # default 1 px points vanish once the canvas is scaled down
            item.renderer().setPointSizeUnit(pixels)
            item.triggerRepaint()


# --- steps: each returns None, or a condition polled until true (or STEP_TIMEOUT) ---

def s_setup():
    mw = iface.mainWindow()
    WIN = [int(v) for v in os.environ.get('FM5_WIN', '1700x950').split('x')]
    mw.resize(*WIN)  # the dock shows EXPLORING, FILTERING and the tabs together, with no empty band under the rows
    mw.show()
    iface.mapCanvas().renderComplete.connect(lambda painter: STATE.update(rendered=True))
    layers = []
    if REAL:
        data, gpkg, tile = os.environ['FM5_DATA'], os.environ['FM5_GPKG'], os.environ['FM5_TILE']
        for name in ('batiment', 'parcelle', 'troncon_de_route'):
            layers.append(QgsVectorLayer(f'{gpkg}|layername={name}', name, 'ogr'))
        layers.append(QgsRasterLayer(os.path.join(data, os.environ.get('FM5_DTM', 'mnt_village.tif')), 'mnt', 'gdal'))
        if has_point_clouds():
            from qgis.core import QgsPointCloudLayer
            layers.append(QgsPointCloudLayer(tile, 'lhd', 'copc'))
    else:
        layers.append(QgsVectorLayer(M['zones'] + '|layername=zones', 'zones', 'ogr'))
        layers.append(QgsRasterLayer(M['dem'], 'dem', 'gdal'))
        if has_point_clouds():
            from qgis.core import QgsPointCloudLayer
            if 'pdal' in QgsProviderRegistry.instance().providerList():
                layers.append(QgsPointCloudLayer(M['las'], 'cloud', 'pdal'))
            else:
                layers.append(QgsPointCloudLayer(M['ept'], 'cloud', 'ept'))
    project.addMapLayers(layers)
    style_layers()
    STATE['extent'] = layer(DS['raster']).extent()
    iface.mapCanvas().setExtent(STATE['extent'])
    check('data layers load', all(item.isValid() for item in layers), str([item.name() for item in layers]))


def expected_layers():
    names = [DS['vector'], DS['raster']] + ([DS['cloud']] if has_point_clouds() else [])
    return names + ([DS['other_vector']] if DS['other_vector'] else [])


def s_open_plugin():
    settings = QSettings()
    settings.setValue('FilterMate/discord_welcome_dismissed', True)  # modal dialogs would block the run
    settings.setValue('FilterMate/whats_new_seen', 99)
    settings.setValue('qgis/digitizing/validate_geometries', 0)
    plugins = os.path.join(tempfile.mkdtemp(prefix='fm_site_'), 'plugins')
    if os.environ.get('FM_PLUGIN_LOADED'):  # the headless runner put a copy on QGIS_PLUGINPATH: QGIS started it
        started = PACKAGE in qgis.utils.plugins or (qgis.utils.loadPlugin(PACKAGE) and qgis.utils.startPlugin(PACKAGE))
    else:
        shutil.copytree(REPO, os.path.join(plugins, PACKAGE), ignore=shutil.ignore_patterns(*EXCLUDED))
        sys.path.insert(0, plugins)
        qgis.utils.plugin_paths.insert(0, plugins)
        qgis.utils.updateAvailablePlugins()
        started = qgis.utils.loadPlugin(PACKAGE) and qgis.utils.startPlugin(PACKAGE)
    check('plugin starts with iface', started and PACKAGE in qgis.utils.plugins)
    from filter_mate.adapters.qgis.coverage_layers import cache
    cache.set_cache_root(os.path.join(os.path.dirname(plugins), 'cache'))
    qgis.utils.plugins[PACKAGE].run()
    return lambda: dock() is not None and registered(*expected_layers()) and tasks_idle()


def s_dock_ready():
    """The dock of a new install, 440 px wide: the rail of sections, every section in it, EXPLORING and FILTERING
    open."""
    d = dock()
    if d._fm_panels.detached():
        d._fm_panels.attach_all()
    d._fm_sections.open_top('exploring')
    d.toolBox_tabTools.setCurrentWidget(d.FILTERING)
    d.setMinimumWidth(0)
    mw = iface.mainWindow()
    mw.resizeDocks([d], [440], Qt.Orientation.Horizontal)
    check('dock open', d.isVisible())
    return settled()


# -- vector source -> raster / point cloud targets
def s_vector_source():
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['vector']))
    return switched_to(DS['vector'], coverage_page=False)


def s_vector_select():
    d = dock()
    d.toolBox_tabTools.setCurrentWidget(d.FILTERING)
    d.mGroupBox_exploring_single_selection.setChecked(True)
    source = layer(DS['vector'])
    if REAL:  # the largest building inside the DTM: its clip reads at site scale
        inside = [f for f in source.getFeatures()
                  if f.hasGeometry() and STATE['extent'].contains(f.geometry().boundingBox())]
        feature = max(inside, key=lambda f: f.geometry().area())
    else:
        feature = next(f for f in source.getFeatures() if f['name'] == 'east_a')
    STATE['selection_box'] = feature.geometry().boundingBox()
    STATE['selection_fid'] = feature.id()
    if DS['vector_display']:  # a readable label in the picker (the use of the building, not its number of homes)
        d.mFieldExpressionWidget_exploring_single_selection.setExpression(DS['vector_display'])
    d.mFeaturePickerWidget_exploring_single_selection.setFeature(feature.id())
    STATE['targets'] = [DS['raster']] + ([DS['cloud']] if has_point_clouds() else [])
    set_targets(STATE['targets'])
    set_predicates(['Intersect'])
    d.pushButton_checkable_filtering_buffer_value.setChecked(True)
    # 30 m around one building on the real data; the synthetic zones are small squares in a 1 km DEM
    d.mQgsDoubleSpinBox_filtering_buffer_value.setValue(30.0 if REAL else 150.0)
    ready = targets_ready(STATE['targets'])
    since = time.time()  # and the selection strip told the feature (it follows a moment later)
    return lambda: bool(dock().get_current_features()[0]) and ready() and time.time() - since > 3.0


def dump_rows(tag):
    from filter_mate.ui.layout.mockup_layout import FILTERING_PAIRS, EXPORTING_PAIRS
    d = dock()
    print(f'   [{tag}] toolBox index={d.toolBox_tabTools.currentIndex()} size={d.size().width()}x{d.size().height()}', flush=True)
    for button, value in FILTERING_PAIRS + EXPORTING_PAIRS:
        for name in (button, value):
            w = getattr(d, name, None)
            print(f'   [{tag}] {name}: visible={w.isVisible() if w else None} geom={w.geometry().getRect() if w else None}', flush=True)


def s_shot_filtering():
    dump_rows('filtering')
    save_dock('filtering_targets')
    STATE['cloud_source'] = layer(DS['cloud']).source() if layer(DS['cloud']) else ''
    show_only(DS['vector'], DS['raster'])
    run_task('filter')
    return lambda: layer(DS['raster']).source().endswith('.vrt') and tasks_idle()


def s_shot_vector_to_raster():
    check('vector -> raster: clipped VRT', layer(DS['raster']).source().endswith('.vrt'))
    STATE['frame'] = framed(STATE['selection_box'], 2.4)  # the clip, with room around it
    raster = layer(DS['raster'])
    STATE['raster_renderer'] = raster.renderer().clone()
    enhancement = getattr(raster.renderer(), 'contrastEnhancement', lambda: None)()
    if enhancement is not None:  # stretch the grey on the clipped pixels, not on the whole DTM
        stats = raster.dataProvider().bandStatistics(1)
        enhancement.setMinimumValue(stats.minimumValue)
        enhancement.setMaximumValue(stats.maximumValue)
    return None


def s_save_vector_to_raster():
    save_map('vector_to_raster', STATE['frame'], [DS['vector'], DS['raster']])
    layer(DS['raster']).setRenderer(STATE.pop('raster_renderer'))
    run_task('undo')
    return lambda: not layer(DS['raster']).source().endswith('.vrt') and tasks_idle()


def s_after_undo():
    return settled()


# -- vector layer, MULTIPLE SELECTION (first image of the README)
def s_multi_source():
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['multi']))
    return switched_to(DS['multi'], coverage_page=False)


def labelled_features(source, picks):
    """Ids of the features at the ``picks`` ranks of the picker list (sorted by label), among those with a label."""
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(source))
    expression = QgsExpression(source.displayExpression() or '')
    found = []
    for feature in source.getFeatures():
        context.setFeature(feature)
        label = str(expression.evaluate(context) or '').strip()
        if label and label != 'NULL':
            found.append((label, feature.id()))
    found.sort()
    return [found[rank][1] for rank in picks if rank < len(found)]


def s_multi_select():
    d = dock()
    d.toolBox_tabTools.setCurrentWidget(d.FILTERING)
    d.mGroupBox_exploring_multiple_selection.setChecked(True)
    if DS['multi_display']:  # a readable label per row in the picker (the cadastre id, not the commune name)
        layer(DS['multi']).setDisplayExpression(DS['multi_display'])
        d.mFieldExpressionWidget_exploring_multiple_selection.setExpression(DS['multi_display'])
    STATE['multi_ids'] = labelled_features(layer(DS['multi']), (0, 2, 3, 5, 6))  # ticked rows among unticked ones
    check('features to tick', len(STATE['multi_ids']) >= 3, str(STATE['multi_ids']))
    targets = [DS['raster']] + ([DS['cloud']] if has_point_clouds() else [])
    set_targets(targets)
    set_predicates(['Intersect'])
    picker = d.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection

    since = time.time()

    def ticked():  # the picker rebuilds its list asynchronously: tick again until it holds the layer
        if time.time() - since < 3.0:  # let the new display expression rebuild the list first
            return False
        picker.setCheckedFeatureIds(STATE['multi_ids'])
        return len(d.get_current_features()[0] or []) == len(STATE['multi_ids'])
    return ticked


def s_multi_shot():
    save_dock('vector_multiple')
    dock().mGroupBox_exploring_single_selection.setChecked(True)
    return settled()


# -- raster source (value range) -> vector targets
def s_raster_source():
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['raster']))
    return switched_to(DS['raster'], coverage_page=True)


def s_raster_select():
    d, ctrl = dock(), coverage()
    check('raster panel visible', ctrl._raster_panel.isVisible() and not d.mGroupBox_exploring_single_selection.isVisible())
    from filter_mate.filtermate_core.domain.raster_filter_criteria import RasterSelection
    low, high = DS['raster_range']
    ctrl._raster_panel.set_selection(RasterSelection(band=1, minimum=float(low), maximum=float(high)))
    targets = [DS['vector']] + ([DS['other_vector']] if DS['other_vector'] else [])
    set_targets(targets)
    set_predicates(['Intersect'])
    ctrl._coverage_spin.setValue(50)  # minimum coverage of the vector targets
    show_only(DS['raster'], *targets)
    d.pushButton_checkable_exploring_selecting.setChecked(True)  # live preview: other pixels hidden
    return targets_ready(targets)


def s_raster_histogram():
    panel = coverage()._raster_panel
    since = time.time()
    return lambda: bool(panel._histograms) and time.time() - since > 1.5  # the histogram arrives asynchronously


def exploring_scroll_area(widget):
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    return parent


def histogram_hidden_by(area, group):
    """Pixels of ``group`` (the value range with its histogram) below the visible part of the scrolled EXPLORING page."""
    top = group.mapTo(area.widget(), QPoint(0, 0)).y()
    return top + group.height() - area.verticalScrollBar().value() - area.viewport().height()


def s_raster_room():
    """Room for the whole histogram in the EXPLORING height of the other shots: BANDS folded (one band, nothing to
    read in it), then the page scrolled to the bottom of the value range (:func:`s_raster_scroll`)."""
    group = coverage()._raster_panel._range_group
    area = exploring_scroll_area(group)
    check('EXPLORING scroll area found', area is not None)
    STATE['bands_folded'] = False
    if area is None:
        return None
    area.verticalScrollBar().setValue(0)
    bands = coverage()._raster_panel._bands_group
    if histogram_hidden_by(area, group) > 0 and hasattr(bands, 'setCollapsed') and not bands.isCollapsed():
        bands.setCollapsed(True)
        STATE['bands_folded'] = True
    since = time.time()
    return lambda: time.time() - since > 1.0


def s_raster_scroll():
    group = coverage()._raster_panel._range_group
    area = exploring_scroll_area(group)
    if area is None:
        return None
    bar = area.verticalScrollBar()
    needed = bar.value() + histogram_hidden_by(area, group) + 8
    if needed > 0:  # scroll past the whole card (BANDS on top) rather than cut it, when that is enough
        bands = coverage()._raster_panel._bands_group.mapTo(area.widget(), QPoint(0, 0)).y() - 6
        bar.setValue(min(bar.maximum(), max(needed, bands)))
    print(f'   [room] BANDS folded={STATE["bands_folded"]} scrolled={bar.value()} px', flush=True)
    since = time.time()
    return lambda: time.time() - since > 0.5


def s_raster_shot():
    group = coverage()._raster_panel._range_group
    area = exploring_scroll_area(group)
    hidden = histogram_hidden_by(area, group) if area is not None else 1
    check('raster: histogram fully visible', hidden <= 0, f'{hidden} px below the visible part')
    save_dock('raster_exploring')
    if STATE.get('bands_folded'):  # back to the panel as the user left it
        coverage()._raster_panel._bands_group.setCollapsed(False)
    if area is not None:
        area.verticalScrollBar().setValue(0)
    return refresh_canvas()


def s_raster_filter():
    run_task('filter')
    targets = [DS['vector']] + ([DS['other_vector']] if DS['other_vector'] else [])
    return lambda: layer(DS['vector']).subsetString() != '' and tasks_idle()


def s_raster_to_vector():
    check('raster -> vector: target filtered', layer(DS['vector']).subsetString() != '')
    STATE['frame'] = framed(kept_extent(DS['vector']), 1.15)
    return None


def s_raster_save():
    targets = [DS['vector']] + ([DS['other_vector']] if DS['other_vector'] else [])
    save_map('raster_to_vector', STATE['frame'], targets + [DS['raster']])
    dock().pushButton_checkable_exploring_selecting.setChecked(False)
    run_task('unfilter')
    return lambda: layer(DS['vector']).subsetString() == '' and tasks_idle()


def s_raster_settled():
    return settled()


# -- point cloud source (class 6) -> vector targets
def s_cloud_source():
    if not has_point_clouds():
        report('SKIP', 'point cloud screenshots', f'QGIS {Qgis.QGIS_VERSION} < 3.26')
        return None
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['cloud']))
    return switched_to(DS['cloud'], coverage_page=True)


def s_cloud_select():
    if not has_point_clouds():
        return None
    ctrl = coverage()
    check('point cloud panel visible', ctrl._pc_panel.isVisible())
    panel = ctrl._pc_panel
    state = dict(panel.state())
    state.update({'classes_enabled': True, 'classes': [DS['cloud_class']], 'checked_classes': [DS['cloud_class']]})
    panel.restore_state(state)
    targets = [DS['vector']]
    set_targets(targets)
    set_predicates(['Intersect'])
    show_only(DS['cloud'], DS['vector'])
    return targets_ready(targets)


def s_cloud_shot():
    if not has_point_clouds():
        return None
    save_dock('pointcloud_exploring')
    run_task('filter')
    return lambda: layer(DS['vector']).subsetString() != '' and tasks_idle()


def s_cloud_to_vector():
    if not has_point_clouds():
        return None
    cloud = layer(DS['cloud'])
    print(f"   [cloud] visible={project.layerTreeRoot().findLayer(cloud.id()).isVisible()} "
          f"subset={cloud.subsetString()!r} source={cloud.source()[-60:]!r} extent={cloud.extent().toString(0)} "
          f"renderer={cloud.renderer().type() if cloud.renderer() else None}", flush=True)
    STATE['frame'] = framed(kept_extent(DS['vector']), 1.15)
    return None


def s_cloud_save():
    if not has_point_clouds():
        return None
    save_map('pointcloud_to_vector', STATE['frame'], [DS['vector'], DS['cloud']])
    run_task('undo')
    return lambda: layer(DS['vector']).subsetString() == '' and tasks_idle()


def s_cloud_settled():
    return settled()


# -- EXPORTING and Configuration tabs

def save_groups(name, groups, gap=8, fit=False):
    """The cards ``groups`` of an EXPLORING panel one above the other in one image (a card is rendered whole, scrolled
    out of view or not), each cut to what it holds: what a sub-section of the guide shows, without the rest of the
    panel and without the room a card is given beyond its rows."""
    pixmaps = []
    for group in groups:
        if group is None or not group.isVisibleTo(dock()):
            continue
        pm = group.grab()
        ratio = pm.width() / max(group.width(), 1)  # the grab is in device pixels, whatever ratio the pixmap reports
        if fit:  # a card the panel stretched (BANDS with a single band) is cut to what it holds
            wanted = min(group.height(), max(group.sizeHint().height(), group.minimumSizeHint().height()) + 4)
            pm = pm.copy(0, 0, pm.width(), round(wanted * ratio))
        pm.setDevicePixelRatio(1.0)  # drawn in device pixels below
        pixmaps.append((pm, round(gap * ratio)))
    if not pixmaps:
        check(f'{name}: a card to show', False)
        return
    width = max(pm.width() for pm, _ in pixmaps)
    height = sum(pm.height() for pm, _ in pixmaps) + sum(space for _, space in pixmaps[:-1])
    canvas = QPixmap(width, height)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    y = 0
    for pm, space in pixmaps:
        painter.drawPixmap(0, y, pm)
        y += pm.height() + space
    painter.end()
    path = os.path.join(OUT, f'fm5_{name}.png')
    ok = canvas.save(path, 'PNG')
    check(f'saved fm5_{name}.png', ok and os.path.getsize(path) > 2000, f'{canvas.width()}x{canvas.height()}')


# -- the sub-sections Raster and Point cloud of the guide (20 November 2026): cards of the panels, on the orthophoto
# (three colour bands) and on the LiDAR square
def s_ortho_source():
    if not REAL:
        return None
    from qgis.core import QgsRasterLayer
    ortho = QgsRasterLayer(os.path.join(os.environ['FM5_DATA'], os.environ.get('FM5_ORTHO', 'ortho_rvb.tif')), 'ortho', 'gdal')
    check('orthophoto loads', ortho.isValid())
    project.addMapLayer(ortho)
    dock().comboBox_filtering_current_layer.setLayer(ortho)
    return switched_to('ortho', coverage_page=True)


def s_ortho_shot():
    """The pipette card opened (the modes of the panel exclude each other: the expression comes in the next step)."""
    if not REAL:
        return None
    panel = coverage()._raster_panel
    panel._pipette_group.setChecked(True)
    panel._pipette_group.setCollapsed(False)
    since = time.time()
    return lambda: time.time() - since > 2.5


def s_ortho_save():
    if not REAL:
        return None
    panel = coverage()._raster_panel
    print(f'   [raster cards] bands {panel._bands_group.isVisible()}, pipette {panel._pipette_group.isVisible()}', flush=True)
    save_groups('raster_bands', [panel._bands_group, panel._pipette_group], fit=True)
    panel._insert_spectral('exg_vegetation')  # the expression of the spectral preset, written in the box
    panel._expression_histogram.hide()  # empty until the pixels are read: the card shows the expression and its menu
    since = time.time()
    return lambda: time.time() - since > 2.5


def s_ortho_expression_menu():
    if not REAL:
        return None
    panel = coverage()._raster_panel
    menu = panel._insert_button.menu()
    menu.popup(QPoint(0, 0))
    QApplication.processEvents()
    menu.move(panel._insert_button.mapToGlobal(QPoint(0, panel._insert_button.height())))
    STATE['insert_menu'] = menu
    since = time.time()
    return lambda: time.time() - since > 1.2


def s_ortho_expression_save():
    if not REAL:
        return None
    panel = coverage()._raster_panel
    group, menu = panel._expression_group, STATE.pop('insert_menu')
    button = panel._insert_button
    pm = group.grab()  # laid out again at its own size: the card the guide shows, without the room the panel gave it
    ratio = pm.width() / max(group.width(), 1)
    shown = menu.grab()
    shown.setDevicePixelRatio(1.0)  # drawn in device pixels, as the card
    overlap = round(8 * ratio)  # the menu opens under the button, on the foot of the card
    canvas = QPixmap(max(pm.width(), round(button.x() * ratio) + shown.width()), pm.height() + shown.height() - overlap)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    pm.setDevicePixelRatio(1.0)
    painter.drawPixmap(0, 0, pm)
    painter.drawPixmap(round(button.x() * ratio), pm.height() - overlap, shown)
    painter.end()
    ok = canvas.save(os.path.join(OUT, 'fm5_raster_expression.png'), 'PNG')
    check('saved fm5_raster_expression.png', ok, f'{canvas.width()}x{canvas.height()}')
    menu.close()
    project.removeMapLayer(layer('ortho').id())
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['vector']))
    return switched_to(DS['vector'], coverage_page=False)


def s_cloud_cards_source():
    if not has_point_clouds():
        return None
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['cloud']))
    return switched_to(DS['cloud'], coverage_page=True)


def s_cloud_classes():
    """The classes of the vegetation and of the buildings: the groups of the panel exclude each other (classes,
    attributes, expression), so the attributes come in the next step."""
    if not has_point_clouds():
        return None
    panel = coverage()._pc_panel
    state = dict(panel.state())
    state.update({'classes_enabled': True, 'classes': [3, 4, 5, 6], 'checked_classes': [3, 4, 5, 6], 'ranges_enabled': False,
                  'hag_enabled': False})
    panel.restore_state(state)
    panel._classes_group.setChecked(True)
    panel._classes_group.setCollapsed(False)
    since = time.time()
    return lambda: time.time() - since > 2.5


def s_cloud_classes_save():
    if not has_point_clouds():
        return None
    save_groups('pointcloud_classes', [coverage()._pc_panel._classes_group])
    return None


def s_cloud_cards():
    """An intensity range, and the height above the DTM, which is always combined with the active group."""
    if not has_point_clouds():
        return None
    panel = coverage()._pc_panel
    state = dict(panel.state())
    state.update({'classes_enabled': False, 'ranges_enabled': True, 'hag_enabled': True, 'hag_min': 7.0,
                  'hag_layer_id': layer(DS['raster']).id(),
                  'conditions': [{'attribute': 'Intensity', 'op': 'between', 'low': 20.0, 'high': 140.0, 'join': 'and'}]})
    panel.restore_state(state)
    for group in (panel._ranges_group, panel._hag_group):
        group.setCollapsed(False)
    since = time.time()
    return lambda: time.time() - since > 2.5


def s_cloud_cards_save():
    if not has_point_clouds():
        return None
    panel = coverage()._pc_panel
    save_groups('pointcloud_conditions', [panel._ranges_group, panel._hag_group])
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['vector']))
    return switched_to(DS['vector'], coverage_page=False)


def s_back_to_vector():
    dock().comboBox_filtering_current_layer.setLayer(layer(DS['vector']))
    return switched_to(DS['vector'], coverage_page=False)


def s_export_tab():
    d = dock()
    d.mGroupBox_exploring_single_selection.setChecked(True)
    d.mFeaturePickerWidget_exploring_single_selection.setFeature(STATE['selection_fid'])  # the building of the clip
    d.toolBox_tabTools.setCurrentWidget(d.EXPORTING)
    d.pushButton_checkable_exporting_layers.setChecked(True)
    combo = d.checkableComboBoxLayer_exporting_layers
    wanted = [DS['raster'], DS['vector']] + ([DS['cloud']] if has_point_clouds() else [])
    model = combo.model()
    for row in range(model.rowCount()):
        item = model.item(row)
        if any(item.text().startswith(name + ' [') or item.text() == name for name in wanted):
            item.setCheckState(Qt.CheckState.Checked)
    combo.checkedItemsChangedEvent()
    d.pushButton_checkable_exporting_output_folder.setChecked(True)
    d.lineEdit_exporting_output_folder.setText('export')
    return settled()


def s_export_shot():
    save_dock('export_tab')


def s_config_tab():
    from qgis.PyQt.QtCore import QModelIndex
    from qgis.PyQt.QtWidgets import QAbstractItemView, QTreeView
    d = dock()
    d.toolBox_tabTools.setCurrentWidget(d.CONFIGURATION)
    page = d.CONFIGURATION
    found = []

    def walk(view, model, parent):
        for row in range(model.rowCount(parent)):
            index = model.index(row, 0, parent)
            if str(model.data(index)) in ('RASTER', 'POINT_CLOUD'):
                found.append((view, index))
            walk(view, model, index)

    for view in page.findChildren(QTreeView):
        view.expandAll()
        model = view.model() if callable(view.model) else view.model
        walk(view, model, QModelIndex())
    if found:
        view, first = min(found, key=lambda pair: pair[1].row() if str((pair[0].model() if callable(pair[0].model) else pair[0].model).data(pair[1])) == 'POINT_CLOUD' else 99)
        view.scrollTo(first, QAbstractItemView.ScrollHint.PositionAtTop)
    check('Configuration tab lists RASTER / POINT_CLOUD options', len(found) >= 2, str(len(found)))
    return settled()


def s_config_shot():
    save_dock('configuration')


def s_finish():
    check('no Python error in the log', not STATE['python_errors'], '; '.join(STATE['python_errors'][:3]))
    failed = [name for status, name in STATE['results'] if status == 'FAIL']
    print(f"\n{len(STATE['results'])} checks, {len(failed)} failed in {time.time() - STATE['started']:.1f}s "
          f"(QGIS {Qgis.QGIS_VERSION}, {'real' if REAL else 'synthetic'} data, images in {OUT})", flush=True)
    if failed:
        print('FAILED: ' + '; '.join(failed), flush=True)
    os._exit(1 if failed else 0)


STEPS = [s_setup, s_open_plugin, s_dock_ready,
         s_vector_source, s_vector_select, s_shot_filtering, s_shot_vector_to_raster, s_save_vector_to_raster,
         s_after_undo,
         s_multi_source, s_multi_select, s_multi_shot,
         s_raster_source, s_raster_select, s_raster_histogram, s_raster_room, s_raster_scroll, s_raster_shot,
         s_raster_filter, s_raster_to_vector, s_raster_save,
         s_raster_settled,
         s_cloud_source, s_cloud_select, s_cloud_shot, s_cloud_to_vector, s_cloud_save, s_cloud_settled,
         s_ortho_source, s_ortho_shot, s_ortho_save, s_ortho_expression_menu, s_ortho_expression_save,
         s_cloud_cards_source, s_cloud_classes, s_cloud_classes_save, s_cloud_cards, s_cloud_cards_save,
         s_back_to_vector, s_export_tab, s_export_shot, s_config_tab, s_config_shot, s_finish]


def run_step(index=0):
    step = STEPS[index]
    try:
        until = step()
    except Exception:
        report('FAIL', f"{step.__name__} raised", traceback.format_exc().strip().splitlines()[-1])
        print(traceback.format_exc(), flush=True)
        until = None
        if step in (s_setup, s_open_plugin, s_dock_ready):
            QTimer.singleShot(0, lambda: run_step(STEPS.index(s_finish)))
            return
    wait(index, until, time.time())


def wait(index, until, since):
    """Poll ``until`` every 250 ms, then move on (a timeout is reported, the next check tells what failed)."""
    if until is not None:
        try:
            done = until()
        except Exception:
            done = False
        if not done and time.time() - since < STEP_TIMEOUT:
            QTimer.singleShot(250, lambda: wait(index, until, since))
            return
        if not done:
            print(f"   (timeout after {STEP_TIMEOUT:.0f}s at the end of {STEPS[index].__name__})", flush=True)
    QTimer.singleShot(300, lambda: run_step(index + 1))


QTimer.singleShot(2000, run_step)
