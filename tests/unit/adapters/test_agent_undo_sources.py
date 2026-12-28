# -*- coding: utf-8 -*-
"""The undo of a turn of the agent with the real local copies, snapshots and history over stand-ins of QGIS (2026-12-28).

The cases of the review of « Undo never stays stuck »: a filter set, copied under then taken off in one turn, edits saved
in the copy, a source the user chose since, a copy that is not made, a layer being edited in a go-back. With the copies a
stand-in too: ``test_agent_undo_never_stuck.py``; in a real QGIS: ``tests/qgis_headless/check_agent_undo_never_stuck.py``.
"""
import importlib
import os
import pathlib
import re
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_undo_sources_test"
SERVICE = "url='http://h/wfs' typename='parcels'"
ZONE = "intersects_bbox($geometry, geom_from_wkt('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'))"
AREA = "filtermate/work_area_cut"


class Uri:
    def __init__(self, text=""):
        self.text = text or ""

    def param(self, key):
        found = re.search(rf"(?:^|\s){key}='([^']*)'", self.text)
        return found.group(1) if found else ""

    def removeParam(self, key):
        self.text = re.sub(rf"\s*{key}='[^']*'", "", self.text)

    def setSql(self, _sql):
        pass

    def uri(self, *_):
        return self.text


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *values):
        for slot in list(self.slots):
            slot(*values)


class Layer:
    def __init__(self, layer_id, source, provider, subset="", name=""):
        self._id, self._source, self._provider, self._subset = layer_id, source, provider, subset
        self._name = name or layer_id
        self.props, self.editing, self.modified, self.selected = {}, False, False, []
        self.refuse = lambda text: False
        for signal in ("beforeCommitChanges", "afterCommitChanges", "committedFeaturesAdded", "committedFeaturesRemoved",
                       "committedGeometriesChanges", "committedAttributeValuesChanges", "committedAttributesAdded",
                       "committedAttributesDeleted"):
            setattr(self, signal, Signal())

    def id(self):
        return self._id

    def name(self):
        return self._name

    def source(self):
        return self._source

    def providerType(self):
        return self._provider

    def isValid(self):
        return True

    def isEditable(self):
        return self.editing

    def isModified(self):
        return self.modified

    def customProperty(self, key, default=None):
        return self.props.get(key, default)

    def setCustomProperty(self, key, value):
        self.props[key] = value

    def removeCustomProperty(self, key):
        self.props.pop(key, None)

    def triggerRepaint(self):
        pass

    def renderer(self):
        return None

    def setDataSource(self, source, _name, provider, _options=None, _load=False):
        self._source, self._provider, self._subset = source, provider, ""


class Vector(Layer):
    def subsetString(self):
        return self._subset

    def setSubsetString(self, text):
        """Refused while it is edited, and by a GeoPackage for the cut by extent of a service."""
        if self.editing or self.refuse(text) or (self._provider == "ogr" and "intersects_bbox" in text):
            return False
        self._subset = text
        return True

    def selectedFeatureCount(self):
        return len(self.selected)

    def selectedFeatureIds(self):
        return list(self.selected)

    def selectByIds(self, ids):
        self.selected = list(ids)

    def save(self):
        """The edits of its editing mode saved, as QGIS says it."""
        self.modified = True
        self.beforeCommitChanges.emit(True)
        self.modified = self.editing = False
        self.afterCommitChanges.emit()


class Raster(Layer):
    pass


class Project:
    def __init__(self):
        self.layers = {}
        self.cleared = Signal()

    def mapLayers(self):
        return dict(self.layers)

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def mapLayersByName(self, _name):
        return []

    def relationManager(self):
        return types.SimpleNamespace(relations=lambda: {})

    def crs(self):
        return None

    def layerTreeRoot(self):
        return types.SimpleNamespace(findLayer=lambda layer_id: None)

    def layoutManager(self):
        return types.SimpleNamespace(layoutByName=lambda name: None, printLayouts=lambda: [])

    def absoluteFilePath(self):
        return ""

    def fileName(self):
        return ""

    def add(self, *layers):
        self.layers.update({layer.id(): layer for layer in layers})
        return layers[0]


@pytest.fixture
def fm(monkeypatch, tmp_path):
    project = Project()

    def module(name, path=None, **names):
        made = types.ModuleType(name)
        if path is not None:
            made.__path__ = [str(path)]
        made.__dict__.update(names)
        monkeypatch.setitem(sys.modules, name, made)
        return made
    core = module(
        "qgis.core", QgsProject=types.SimpleNamespace(instance=lambda: project), QgsVectorLayer=Vector, QgsRasterLayer=Raster,
        QgsMapLayer=Layer, QgsTask=object, QgsLayerDefinition=object, QgsLayerTree=object, QgsReadWriteContext=object,
        QgsDataSourceUri=Uri, QgsProviderRegistry=object,
        QgsDataProvider=types.SimpleNamespace(ProviderOptions=lambda: None),
        QgsExpression=lambda text: types.SimpleNamespace(isValid=lambda: True),
        QgsProcessingUtils=types.SimpleNamespace(tempFolder=lambda: str(tmp_path / "processing")))
    module("qgis", "", core=core)
    qtcore = module("qgis.PyQt.QtCore", QCoreApplication=types.SimpleNamespace(translate=lambda context, text: text),
                    QDir=types.SimpleNamespace(tempPath=lambda: str(tmp_path)))
    module("qgis.PyQt", "", QtCore=qtcore)
    module("qgis.PyQt.QtXml", QDomDocument=object)
    for name in [name for name in sys.modules if name == _PKG or name.startswith(_PKG + ".")]:
        monkeypatch.delitem(sys.modules, name)
    for part in ("", ".adapters", ".adapters.qgis", ".adapters.qgis.coverage_layers", ".adapters.agent",
                 ".adapters.public_api", ".core", ".core.agent", ".core.services", ".core.domain", ".infrastructure",
                 ".infrastructure.logging"):
        module(_PKG + part, _ROOT.joinpath(*part.split(".")[1:]))
    module(_PKG + ".infrastructure.database", "")  # the filter goes straight to setSubsetString
    module(_PKG + ".infrastructure.logging.redaction", mask_uri_secrets=lambda text: text)
    kinds = importlib.import_module(_PKG + ".filtermate_core.domain.layer_kind").LayerKind
    service = importlib.import_module(_PKG + ".core.services.cross_filter_service").CrossFilterService()
    told = []
    module(_PKG + ".adapters.public_api.operations", _api_service=lambda: service, busy_reason=lambda: "",
           layer_kind=lambda layer: kinds.VECTOR if isinstance(layer, Vector) else kinds.RASTER,
           resolve_layer=project.mapLayer, running=lambda *args: None)
    module(_PKG + ".adapters.public_api.project_control", crs_definition=lambda crs: "", map_has_layer=lambda: True)
    module(_PKG + ".adapters.public_api.panel_options", running_dock=lambda: None)
    module(_PKG + ".adapters.public_api.fields_joins", join_specs=lambda layer: [])
    module(_PKG + ".adapters.public_api.map_coherence", ADDED=set())
    module(_PKG + ".adapters.agent.bounded_http", on_abort=lambda call: lambda: None)
    module(_PKG + ".adapters.qgis.coverage_layers.raster_adapter", clear_selection_preview=lambda layer: None,
           draw_calculator_nodata=lambda layer, on: None, set_user_nodata=lambda layer, value: None)
    module(_PKG + ".adapters.agent.plugin_settings", take_applied=lambda: {}, current_values=lambda paths: {})
    module(_PKG + ".ui", "")
    module(_PKG + ".ui.controllers", "")
    actions = types.SimpleNamespace(_changed=told.append)
    module(_PKG + ".ui.controllers.stream_copy_actions", get=lambda: actions)
    turns = importlib.import_module(_PKG + ".adapters.agent.turn_checkpoint")
    effects = importlib.import_module(_PKG + ".adapters.agent.turn_effects")
    copies = importlib.import_module(_PKG + ".adapters.qgis.stream_copy")
    monkeypatch.setattr(importlib.import_module(_PKG + ".adapters.qgis.coverage_layers.snapshots"), "_registry", None)
    monkeypatch.setattr(copies, "install", lambda project=None: None)
    monkeypatch.setattr(effects, "_place", lambda project, layer_id: ((), 0))
    monkeypatch.setattr(effects, "_definition", lambda layer: "<qlr/>")
    monkeypatch.setattr(effects, "_style", lambda *args: None)
    return types.SimpleNamespace(
        project=project, copies=copies, service=service, point=turns.TurnCheckpoint(), effects=effects, told=told, tmp=tmp_path,
        tool=importlib.import_module(_PKG + ".adapters.public_api.stream_copy"), history=service.history,
        key=turns.HISTORY_KEY, actions=actions)


def record(fm, name="a.gpkg", source=SERVICE, provider="WFS", kind="features", subset=""):
    path = fm.tmp / name
    path.touch()
    return fm.copies.rules.LocalCopy(kind, source, provider, str(path), (0, 0, 1, 1), "EPSG:3857", "2026-12-27T00:00:00",
                                     subset=subset)


def run(fm, *calls):
    """A turn of ``calls`` = (tool, the ids of the layers it names, what it does)."""
    for tool, layers, change in calls:
        call = types.SimpleNamespace(name=tool, arguments={"layer": layers, "layers": [layers]})
        fm.point.begin(call)
        change()
        fm.point.end_call(call, types.SimpleNamespace(is_error=False, content=""))
    return list(fm.point.commit())


def copying(fm, layer, name="a.gpkg"):
    return "local_copy", layer.id(), lambda: fm.copies.switch_to_copy(
        layer, record(fm, name, subset=layer.subsetString()))


def filtering(layer, text):
    return "apply_filter", layer.id(), lambda: layer.setSubsetString(text)


def why(answer):
    return {name.of or str(name): name.why for name in answer[1]}


def reads(layer):
    return layer.providerType(), layer.subsetString()


def test_a_copy_goes_back_and_forth(fm):
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    run(fm, copying(fm, layer))
    assert reads(layer) == ("ogr", "")
    assert fm.point.undo() == (["parcels"], []) and reads(layer) == ("WFS", ZONE)
    assert fm.point.redo() == (["parcels"], []) and reads(layer) == ("ogr", "")
    assert fm.told == ["parcels", "parcels"]  # the button of the dock follows


def test_undo_never_sets_a_filter_that_was_there_neither_before_nor_after_the_turn(fm):
    """A filter set, the layer copied, the filter taken off, in one request: Undo put that filter on the service, and the
    turns before then found the layer « changed since »."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS"))
    run(fm, filtering(layer, '"num" < 3'), copying(fm, layer), filtering(layer, ""))
    assert reads(layer) == ("ogr", "")
    assert fm.point.undo() == (["parcels"], []) and reads(layer) == ("WFS", "")
    assert fm.point.redo() == (["parcels"], []) and reads(layer) == ("ogr", "")
    run(fm, filtering(layer, '"num" < 9'))
    for expected in (("ogr", ""), ("WFS", "")):
        assert fm.point.undo() == (["parcels"], []) and reads(layer) == expected


def test_a_web_map_put_back_on_its_service_is_never_left_on_an_image_nothing_knows(fm, monkeypatch):
    """Undo of ``local_copy`` with action back: the image opened by its source alone, not known as a copy, the way to its
    service was lost and the project saved then named a file that goes. The image goes with the way back, as before
    27/12/2026; the features stay, for Undo reads them again."""
    source = "url=http://h/wms&layers=ortho"
    layer = fm.project.add(Raster("ortho", source, "wms"))
    kept = record(fm, "ortho.tif", source=source, provider="wms", kind="image")
    fm.copies.switch_to_copy(layer, kept)
    assert fm.copies.is_local_copy(layer)
    monkeypatch.setattr(fm.copies.data_store, "is_managed", lambda path: path == kept.path)  # a file of the agent
    layer.isValid = lambda: layer.providerType() == "wms" or os.path.isfile(layer.source())
    run(fm, ("local_copy", "ortho", lambda: fm.tool.local_copy("ortho", "back")))
    assert layer.providerType() == "wms" and not os.path.exists(kept.path)
    answer = fm.point.undo()
    assert layer.providerType() == "wms" or fm.copies.is_local_copy(layer)
    assert answer[0] == [] and why(answer) == {"ortho": "gone"} and not fm.point.can_undo()


def test_the_copy_of_features_put_back_on_its_service_is_read_again(fm, monkeypatch):
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    fm.copies.switch_to_copy(layer, record(fm, subset=ZONE))
    monkeypatch.setattr(fm.copies.data_store, "is_managed", lambda path: path.endswith("a.gpkg"))
    run(fm, ("local_copy", "parcels", lambda: fm.tool.local_copy("parcels", "back")))
    assert reads(layer) == ("WFS", ZONE)
    assert fm.point.undo() == (["parcels"], []) and reads(layer) == ("ogr", "") and fm.copies.is_local_copy(layer)


def test_edits_saved_in_the_copy_never_leave_the_map_without_a_word(fm):
    """By the user, or by the card « Save layer edits » of the agent: both save the layer."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    other = fm.project.add(Vector("roads", "/r.gpkg", "ogr"))
    run(fm, copying(fm, layer), filtering(other, "x"))
    layer.save()
    answer = fm.point.undo()
    assert why(answer) == {"parcels": "saved"} and reads(layer) == ("ogr", "")
    assert answer[0] == ["roads"] and not fm.point.can_undo()  # the rest is undone, the history goes on
    # A turn that finds them undoes what it did, no more
    fm.point.redo()
    run(fm, filtering(layer, '"num" < 3'))
    assert fm.point.undo() == (["parcels"], []) and reads(layer) == ("ogr", "")


def test_edits_saved_between_two_steps_stay_too_in_a_go_back(fm):
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS"))
    run(fm, copying(fm, layer), filtering(layer, '"num" < 3'))
    layer.save()
    assert why(fm.point.undo_to_step(0)) == {"parcels": "saved"} and layer.providerType() == "ogr"


def test_redo_leaves_the_layer_of_the_same_server_the_user_chose(fm):
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS"))
    run(fm, copying(fm, layer))
    fm.point.undo()
    layer._source = "url='http://h/wfs' typename='roads'"
    assert why(fm.point.redo()) == {"parcels": "changed"} and layer.source() == "url='http://h/wfs' typename='roads'"


def test_a_file_kept_with_the_project_survives_a_filter_its_service_refuses(fm):
    """Back on its copy without the mark of a file saved with the project, the way back of the dock deleted that file."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", '"num" < 3'))
    run(fm, copying(fm, layer), filtering(layer, ""))
    path = fm.copies.record_of(layer).path
    layer.setCustomProperty(fm.copies.data_store.PERSISTENT_PROPERTY, True)  # « Save the project and its data »
    layer.refuse = lambda text: layer.providerType() == "WFS" and bool(text)
    assert why(fm.point.undo()) == {"parcels": "refused"} and layer.providerType() == "ogr"
    fm.copies.switch_to_stream(layer)  # the user, from the dock
    assert os.path.isfile(path)


def test_a_layer_left_without_its_filter_is_said_so(fm, monkeypatch):
    """Its service refused its filter and its copy did not open again: it changed source, « left as is » was not true."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", '"num" < 3'))
    run(fm, copying(fm, layer))
    layer.refuse = lambda text: layer.providerType() == "WFS" and bool(text)
    monkeypatch.setattr(fm.copies, "switch_to_copy", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("no file")))
    assert why(fm.point.undo()) == {"parcels": "bare"} and reads(layer) == ("WFS", "") and fm.told == ["parcels"]


def test_a_copy_again_that_is_not_made_is_no_turn(fm):
    """The layer reads the very same file, its record written anew under the filter of then: one Undo did nothing, and
    what waited to be redone was gone."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    fm.copies.switch_to_copy(layer, record(fm, subset=ZONE))
    layer.setSubsetString('"num" < 3')

    def again():  # recopy_plan, then the new copy fails
        kept = fm.copies.record_of(layer)
        kept = kept.replaced(subset=fm.copies.for_service(layer, kept, layer.subsetString()))
        fm.copies.switch_to_stream(layer, keep_record=True)
        fm.copies.back_to(layer, kept)
    assert run(fm, ("local_copy", "parcels", again)) == [] and not fm.point.can_undo()
    assert reads(layer) == ("ogr", '"num" < 3')


def test_a_copy_again_replaced_is_said_replaced(fm):
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS"))
    fm.copies.switch_to_copy(layer, record(fm))

    def again():
        os.remove(fm.tmp / "a.gpkg")
        fm.copies.switch_to_copy(layer, record(fm, "b.gpkg"))
    run(fm, ("local_copy", "parcels", again))
    assert why(fm.point.undo()) == {"parcels": "replaced"} and layer.source().startswith(str(fm.tmp / "b.gpkg"))


def test_a_go_back_that_waits_has_moved_nothing(fm):
    """The first layer was on its service again, the second one being edited: no line of the history told it."""
    copied = fm.project.add(Vector("a", SERVICE, "WFS", ZONE))
    edited, other = Vector("b", "/b.gpkg", "ogr"), Vector("c", "/c.gpkg", "ogr")
    fm.project.add(edited, other)
    run(fm, filtering(other, "x"), copying(fm, copied), filtering(edited, "y"))
    edited.editing = True
    assert why(fm.point.undo_to_step(1)) == why(fm.point.undo()) == {"b": "editing"}
    assert (reads(copied), reads(other), reads(edited)) == (("ogr", ""), ("ogr", "x"), ("ogr", "y"))
    assert len(fm.history.undo_stack(fm.key)) == 1
    edited.editing = False
    assert fm.point.undo_to_step(1)[1] == [] and reads(copied) == ("WFS", ZONE) and reads(other) == ("ogr", "x")
    assert len(fm.history.undo_stack(fm.key)) == 2


def test_the_work_area_goes_back_with_its_filter_alone(fm):
    """The user went back to the service from the dock and filtered: their filter stays, and the area kept with it."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    layer.props[AREA] = "the area before"

    def copy():
        fm.copies.switch_to_copy(layer, record(fm, subset=ZONE))
        layer.props[AREA] = "the area of the copy"
    run(fm, ("local_copy", "parcels", copy))
    fm.copies.switch_to_stream(layer)
    layer.setSubsetString("the filter of the user")
    fm.point.undo()
    assert layer.props[AREA] == "the area of the copy" and layer.subsetString() == "the filter of the user"


def test_a_layer_copied_then_removed_comes_back_on_its_service(fm, monkeypatch):
    """Undo brought it back on its copy, not a word said."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    monkeypatch.setattr(fm.effects, "_bring_back", lambda project, layer_id, *_rest: bool(project.add(layer)))
    monkeypatch.setattr(fm.project, "removeMapLayer", lambda layer_id: fm.project.layers.pop(layer_id), raising=False)
    run(fm, copying(fm, layer), ("remove_layers", "parcels", lambda: fm.project.layers.pop("parcels")))
    fm.history.forget_layer("parcels")  # what QGIS says once it is removed
    for _again in range(2):
        assert fm.point.undo()[1] == [] and "parcels" in fm.project.layers and reads(layer) == ("WFS", ZONE)
        assert fm.point.redo()[1] == [] and "parcels" not in fm.project.layers
        fm.history.forget_layer("parcels")


def test_a_filter_already_as_wanted_does_not_keep_a_layer_on_its_copy(fm):
    """« Go back to before » a turn that copied then filtered, the filter put back by the user as it was before."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS"))
    run(fm, copying(fm, layer), filtering(layer, '"num" < 3'))
    layer.setSubsetString("")
    operation = fm.history.peek_undo(fm.key)
    assert fm.point.back_to({"parcels": operation.changes[0][0]}, operation.effects) == (["parcels"], [])
    assert reads(layer) == ("WFS", "")
    assert fm.point.undo() == (["parcels"], []) and reads(layer) == ("ogr", "")


def test_a_refused_filter_is_not_said_changed(fm):
    layer = fm.project.add(Vector("roads", "/r.gpkg", "ogr"))
    run(fm, filtering(layer, "x"))
    layer.refuse = lambda text: True
    assert why(fm.point.undo()) == {"roads": "refused"} and not fm.point.can_undo()
    layer.refuse = lambda text: False
    fm.point.redo()
    assert fm.point.undo() == (["roads"], [])  # what the message says to do


def test_a_restore_that_raises_on_a_layer_being_edited_holds_the_turn(fm):
    layer = fm.project.add(Vector("roads", "/r.gpkg", "ogr"))
    run(fm, filtering(layer, "x"))

    def raises(_text):
        layer.editing = True  # its editing mode starts as its filter is asked
        raise RuntimeError("being edited")
    layer.setSubsetString = raises
    assert why(fm.point.undo()) == {"roads": "editing"} and fm.point.can_undo()


def test_a_dock_that_raises_does_not_make_the_layer_left(fm):
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS", ZONE))
    run(fm, copying(fm, layer))
    fm.actions._changed = None  # not callable: the button is going away
    assert fm.point.undo() == (["parcels"], []) and reads(layer) == ("WFS", ZONE)


def test_the_selection_made_on_the_copy_is_not_put_on_the_service(fm):
    """Its ids are those of the GeoPackage: on the service they are other features."""
    layer = fm.project.add(Vector("parcels", SERVICE, "WFS"))
    layer.selected = [70]

    def copy():
        fm.copies.switch_to_copy(layer, record(fm))
        layer.selected = []  # the ids of the service go with it
    run(fm, ("local_copy", "parcels", copy), ("select_features", "parcels", lambda: layer.selectByIds([1, 2])))
    assert fm.point.undo()[1] == [] and layer.providerType() == "WFS" and layer.selected == []
    assert fm.point.redo()[1] == [] and layer.providerType() == "ogr" and layer.selected == [1, 2]
