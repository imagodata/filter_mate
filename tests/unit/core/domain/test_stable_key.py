# -*- coding: utf-8 -*-
"""
Stable key of a layer (2026-10-17).

The Géoplateforme communes (WFS ``ADMINEXPRESS-COG.LATEST:commune``, read
in QGIS 3.44) declare no key and have no ``gml_id`` field: cleabs,
nom_officiel, ..., code_insee (text), population (int). The layer
registration and the OGR backend both took ``population`` ("the first
integer field"): ``"population" IN (...)`` kept every commune sharing a
population with a selected one.

On a local layer a field named like a key is kept only when its values are
proven unique and never NULL; otherwise the QGIS feature id (``$id``, never a
field name: a WFS may expose a real, unreliable ``fid``).

Module tested: filtermate_core.domain.stable_key, adapters.qgis.source_capability_probe
(key_field_is_unique, stable_key_for_layer), core.tasks.layer_management_task
(search_primary_key_from_layer and the stored-key migration, extracted with ast).
"""
import ast
import importlib.util
import logging
import sqlite3
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from filtermate_core.domain.stable_key import (
    DECLARED, FEATURE_ID, FEATURE_ID_KEY, NAMED, NONE, choose_key, is_feature_id_key, looks_like_key_name,
    names_feature_id,
)
from filtermate_core.domain import layer_facts

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
COMMUNE_FIELDS = ['cleabs', 'nom_officiel', 'nom_officiel_en_majuscules', 'statut', 'code_insee', 'population',
                  'date_du_recensement', 'code_postal', 'superficie_cadastrale']
WFS_URI = "typename='ADMINEXPRESS-COG.LATEST:commune' url='https://data.geopf.fr/wfs/ows' version='auto'"


def _unique(*names):
    return lambda name: name in names


class TestChooseKey:
    def test_feature_id_key_is_no_field_name(self):
        assert FEATURE_ID_KEY == '$id'
        assert is_feature_id_key('$id', ['fid']) and is_feature_id_key('fid', ['nom'])
        assert not is_feature_id_key('fid', ['fid', 'nom'])

    def test_declared_key_first(self):
        choice = choose_key(['code', 'id', 'population'], declared=['code'], local=False)
        assert (choice.name, choice.origin) == ('code', DECLARED) and choice.is_field

    def test_local_named_key_needs_proven_unique_values(self):
        choice = choose_key(['NOM', 'ID', 'POPULATION'], is_unique=_unique('ID'))
        assert (choice.name, choice.origin) == ('ID', NAMED)
        assert choose_key(['NOM', 'ID'], is_unique=_unique()).origin == FEATURE_ID      # duplicates / NULL
        assert choose_key(['NOM', 'ID'], is_unique=lambda name: None).origin == FEATURE_ID  # unknown
        assert choose_key(['NOM', 'ID']).origin == FEATURE_ID                           # no checker: no proof

    def test_local_patterns_are_candidates(self):
        choice = choose_key(['nom', 'commune_id', 'population'], is_unique=_unique('commune_id'))
        assert (choice.name, choice.origin) == ('commune_id', NAMED)
        assert choose_key(['nom', 'commune_id'], is_unique=_unique()).origin == FEATURE_ID

    @pytest.mark.parametrize("name, expected", [
        ('id', True), ('ID_COMMUNE', True), ('commune_id', True), ('uuid_bati', True), ('GUID', True),
        ('objectid', True), ('fid', True), ('population', False), ('nom', False), ('identite', False),
    ])
    def test_key_names(self, name, expected):
        assert looks_like_key_name(name) is expected

    @pytest.mark.parametrize("name, quoted, fields, expected", [
        ('$id', False, ['fid'], True), ('fid', False, ['nom'], True), ('FID', True, ['nom'], True),
        ('FID', False, ['fid', 'nom'], True),     # what FilterMate writes next to a field "fid"
        ('fid', True, ['fid', 'nom'], False), ('fid', False, ['Fid'], False), ('FID', True, ['fid'], False),
        ('nom', True, ['nom'], False),
    ])
    def test_the_feature_id_in_a_list_of_keys(self, name, quoted, fields, expected):
        """2026-12-28: a filter of the user on a field "fid" was read as a list of FilterMate."""
        assert names_feature_id(name, quoted, fields) is expected

    def test_never_the_first_integer_field(self):
        assert choose_key(['nom', 'population'], is_unique=_unique('population', 'nom')).origin == FEATURE_ID

    def test_web_service_trusts_known_names_only(self):
        assert choose_key(COMMUNE_FIELDS, local=False).name == 'cleabs'
        assert choose_key(['gml_id', 'population'], local=False).name == 'gml_id'
        for fields in (['fid', 'population'], ['commune_id', 'population'], ['nom', 'population']):
            assert choose_key(fields, local=False).origin == NONE, fields


# ---------------------------------------------------------------------------
# Fake QGIS layers
# ---------------------------------------------------------------------------

class _Field:
    def __init__(self, name, numeric):
        self._name, self._numeric = name, numeric

    def name(self):
        return self._name

    def isNumeric(self):
        return self._numeric

    def typeName(self):
        return 'Integer' if self._numeric else 'String'


class _Fields:
    def __init__(self, fields):
        self._fields = fields

    def __iter__(self):
        return iter(self._fields)

    def __getitem__(self, index):
        return self._fields[index]

    at = __getitem__

    def count(self):
        return len(self._fields)

    def indexFromName(self, name):
        return next((i for i, field in enumerate(self._fields) if field.name() == name), -1)

    indexOf = indexFromName

    def lookupField(self, name):
        return next((i for i, field in enumerate(self._fields) if field.name().lower() == name.lower()), -1)


class _Null:
    """A null QVariant (QGIS 3 / PyQt5 NULL attribute)."""

    def isNull(self):
        return True


class _Layer:
    count = 0

    def __init__(self, provider, source, fields, rows=(), declared=(), subset=''):
        _Layer.count += 1
        self._id = f"layer{_Layer.count}"
        self._provider, self._source, self._subset = provider, source, subset
        self._fields = _Fields([_Field(name, numeric) for name, numeric in fields])
        self._rows = [dict(zip([name for name, _ in fields], row)) for row in rows]
        self._declared = list(declared)
        self.scans = 0

    def id(self):
        return self._id

    def name(self):
        return 'layer'

    def providerType(self):
        return self._provider

    def source(self):
        return self._source

    def subsetString(self):
        return self._subset

    def fields(self):
        return self._fields

    def primaryKeyAttributes(self):
        return self._declared

    def getFeatures(self, request=None):
        self.scans += 1
        return iter(self._rows)

    def featureCount(self):
        raise AssertionError("featureCount() during key detection")


class _File(_Layer):
    """A file read by OGR: its storage type, and the fields that are not of the file (``computed``)."""

    def __init__(self, storage, fields, rows=(), declared=(), subset='', computed=()):
        super().__init__('ogr', '/data/communes', fields, rows, declared, subset)
        self._storage = storage
        names = [name for name, _ in fields]
        # QgsFields.FieldOrigin: OriginProvider 1, OriginExpression 4
        self._fields.fieldOrigin = lambda index: 4 if names[index] in computed else 1

    def dataProvider(self):
        return SimpleNamespace(storageType=lambda: self._storage)


def _probe():
    path = ROOT / "adapters" / "qgis" / "source_capability_probe.py"
    spec = importlib.util.spec_from_file_location("fm_test_stable_key_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROBE = _probe()
COMMUNES = [("L'Isle-Jourdain", '32160', 9000, 1), ('Auch', '32013', 800, 2), ('Ambérieu', '01004', 800, 3)]
COMMUNE_COLUMNS = [('nom', False), ('code', False), ('population', True), ('id', True)]


class TestUniqueness:
    def test_unique_values(self):
        layer = _Layer('ogr', '/data/communes.shp', COMMUNE_COLUMNS, COMMUNES)
        assert PROBE.key_field_is_unique(layer, 'id') is True
        assert PROBE.key_field_is_unique(layer, 'population') is False
        assert PROBE.key_field_is_unique(layer, 'id') is True and layer.scans == 2, "cached"

    def test_a_key_that_repeats_is_read_again_when_asked(self, monkeypatch):
        """29/12/2026: no signal of QGIS says that another program put a table right."""
        rows = [('a', 1), ('b', 1)]
        layer = _Layer('ogr', '/data/again.gpkg', [('nom', False), ('id', True)], rows)
        assert PROBE.key_field_is_unique(layer, 'id') is False and layer.scans == 1
        assert PROBE.key_field_is_unique(layer, 'id', again=True) is False and layer.scans == 2
        layer._rows[1]['id'] = 2
        assert PROBE.key_field_is_unique(layer, 'id') is False and layer.scans == 2, "cached"
        with monkeypatch.context() as slow:  # what is known stays when the time is up before the end
            slow.setattr(PROBE, "MAIN_THREAD_SECONDS", -1.0)
            slow.setattr(PROBE, "_CLOCK_EVERY", 1)
            assert PROBE.key_field_is_unique(layer, 'id', again=True) is None
        assert PROBE.key_field_is_unique(layer, 'id', scan=False) is False
        assert PROBE.key_field_is_unique(layer, 'id', again=True) is True
        assert PROBE.key_field_is_unique(layer, 'id') is True
        scans = layer.scans
        assert PROBE.key_field_is_unique(layer, 'id', again=True) is True and layer.scans == scans  # a key is kept

    def test_null_value_is_no_key(self):
        rows = [('a', '1', 1, 1), ('b', '2', 2, _Null())]
        assert PROBE.key_field_is_unique(_Layer('ogr', '/data/x.shp', COMMUNE_COLUMNS, rows), 'id') is False

    def test_subset_only_proves_duplicates(self):
        layer = _Layer('ogr', '/data/x.shp', COMMUNE_COLUMNS, COMMUNES, subset='"nom" = \'Auch\'')
        assert PROBE.key_field_is_unique(layer, 'id') is None
        assert PROBE.key_field_is_unique(layer, 'population') is False

    def test_web_service_is_never_scanned(self):
        layer = _Layer('WFS', WFS_URI, COMMUNE_COLUMNS, COMMUNES)
        assert PROBE.key_field_is_unique(layer, 'id') is None and layer.scans == 0

    def test_cache_only(self):
        layer = _Layer('ogr', '/data/y.shp', COMMUNE_COLUMNS, COMMUNES)
        assert PROBE.key_field_is_unique(layer, 'id', scan=False) is None and layer.scans == 0

    @pytest.mark.parametrize("provider, source, columns, rows, expected", [
        ('ogr', '/data/communes.shp', COMMUNE_COLUMNS, COMMUNES, ('id', NAMED)),
        ('ogr', '/data/communes.shp', COMMUNE_COLUMNS[:3], COMMUNES, (FEATURE_ID_KEY, FEATURE_ID)),
        ('memory', 'Point?crs=EPSG:2154', [('nom', False), ('population', True)], [('a', 1), ('b', 1)],
         (FEATURE_ID_KEY, FEATURE_ID)),
        ('virtual', '?query=SELECT * FROM mem', [('nom', False), ('population', True)], [], (None, NONE)),
        ('WFS', WFS_URI, [(name, False) for name in COMMUNE_FIELDS], [], ('cleabs', NAMED)),
        ('WFS', WFS_URI, [('fid', True), ('population', True)], [], (None, NONE)),
        ('ogr', '/vsicurl/https://example.org/communes.fgb', [('nom', False)], [], (FEATURE_ID_KEY, FEATURE_ID)),
    ])
    def test_stable_key_for_layer(self, provider, source, columns, rows, expected):
        rows = [row[:len(columns)] for row in rows]
        choice = PROBE.stable_key_for_layer(_Layer(provider, source, columns, rows))
        assert (choice.name, choice.origin) == expected


class TestVerdictThroughASubset:
    """2026-12-27: the verdict of a file first read through a filter stayed "unknown" for the layer, once unfiltered."""

    def test_an_unknown_verdict_is_kept_for_its_subset_alone(self):
        layer = _Layer('ogr', '/data/z.shp', COMMUNE_COLUMNS, COMMUNES, subset='"nom" = \'Auch\'')
        assert PROBE.key_field_is_unique(layer, 'id') is None
        assert PROBE.key_field_is_unique(layer, 'id') is None and layer.scans == 1, "cached for this subset"
        layer._subset = ''
        assert PROBE.key_field_is_unique(layer, 'id') is True
        layer._subset = '"nom" = \'Auch\''
        assert PROBE.key_field_is_unique(layer, 'id', scan=False) is True, "proven on the whole layer: true through it"

    def test_an_unknown_verdict_is_kept_whatever_the_filter(self):
        """One verdict for all its filters: kept by the text of each one, the layer was read again for every new one."""
        layer = _Layer('spatialite', 'dbname=/data/z.sqlite table="z"', COMMUNE_COLUMNS, COMMUNES, subset='"id" = 1')
        assert PROBE.key_field_is_unique(layer, 'id') is None
        layer._subset = '"id" = 2'
        assert PROBE.key_field_is_unique(layer, 'id') is None and layer.scans == 1

    def test_a_file_is_read_without_its_subset(self, monkeypatch):
        """The copy holds a duplicate the filter hides, or proves the key."""
        layer = _Layer('ogr', '/data/z.shp', COMMUNE_COLUMNS, COMMUNES[:1], subset='"nom" = \'Auch\'')
        whole = _Layer('ogr', '/data/z.shp', COMMUNE_COLUMNS, COMMUNES)
        monkeypatch.setattr(PROBE, '_without_subset', lambda asked: whole if asked is layer else None)
        assert PROBE.key_field_is_unique(layer, 'id') is True
        assert PROBE.key_field_is_unique(layer, 'population') is False
        assert (layer.scans, whole.scans) == (0, 2)


class TestWhenAKeyIsProvenAgain:
    """2026-12-28: a verdict was kept for the whole session."""

    def test_data_changed(self):
        layer = _File('ESRI Shapefile', COMMUNE_COLUMNS, COMMUNES)
        assert PROBE.stable_key_for_layer(layer).name == 'id'
        layer._rows.append(dict(layer._rows[0], nom='copy'))  # a feature copied, saved with the same id
        assert PROBE.stable_key_for_layer(layer).name == 'id', "kept until the layer is forgotten"
        turns, saved = PROBE.data_turns(layer.id()), PROBE.edits_saved(layer.id())
        PROBE.forget_keys(layer.id())
        assert PROBE.stable_key_for_layer(layer).name == FEATURE_ID_KEY
        assert PROBE.data_turns(layer.id()) == turns + 1  # what else was read of its data is old too
        assert PROBE.edits_saved(layer.id()) == saved  # its data read anew: no edit
        PROBE.forget_keys(layer.id(), saved=True)
        assert (PROBE.data_turns(layer.id()), PROBE.edits_saved(layer.id())) == (turns + 2, saved + 1)

    def test_the_other_layers_keep_theirs(self):
        first, second = (_File('ESRI Shapefile', COMMUNE_COLUMNS, COMMUNES) for _ in range(2))
        for layer in (first, second):
            assert PROBE.key_field_is_unique(layer, 'id') is True
        PROBE.forget_keys(first.id())
        assert PROBE.key_field_is_unique(second, 'id', scan=False) is True
        assert PROBE.key_field_is_unique(first, 'id', scan=False) is None

    def test_data_changed_while_it_was_read(self):
        """The verdict of a reading started before the change is not kept."""
        layer = _File('ESRI Shapefile', COMMUNE_COLUMNS, COMMUNES)
        rows = list(layer._rows)

        def read(request=None):
            yield from rows
            PROBE.forget_keys(layer.id())

        layer.getFeatures = read
        PROBE.key_field_is_unique(layer, 'id')
        assert PROBE.key_field_is_unique(layer, 'id', scan=False) is None

    def test_a_copy_opened_for_a_filter_keeps_the_verdict_of_its_layer(self):
        layer, copy = (_File('GPKG', [('my_id', True)], [(1,), (2,)]) for _ in range(2))
        assert PROBE.stable_key_for_layer(copy, layer_id=layer.id()).name == 'my_id'
        assert PROBE.stable_key_for_layer(layer, scan=False).name == 'my_id' and layer.scans == 0


class TestTheMainThreadIsNotHeld:
    """2026-12-28: a filtered file is read whole to prove its key: on the main thread, for MAIN_THREAD_SECONDS."""

    @pytest.fixture
    def layer(self, monkeypatch):
        clock = iter(range(10 ** 6))  # one second at each look
        monkeypatch.setattr(PROBE, 'time', SimpleNamespace(monotonic=lambda: float(next(clock))))
        monkeypatch.setattr(PROBE, '_CLOCK_EVERY', 2)
        return _File('ESRI Shapefile', [('id', True), ('uuid', True)], [(number, number) for number in range(50)])

    def test_the_proof_is_left_to_a_task(self, layer):
        assert PROBE.stable_key_for_layer(layer).name == FEATURE_ID_KEY
        assert layer.scans == 2 and PROBE.key_field_is_unique(layer, 'id', scan=False) is None, "nothing is concluded"
        found = []
        task = threading.Thread(target=lambda: found.append(PROBE.stable_key_for_layer(layer).name))
        task.start()
        task.join()
        assert found == ['id'] and PROBE.stable_key_for_layer(layer, scan=False).name == 'id'


FID_COLUMNS = [('fid', True), ('nom', False)]


class TestFeatureIdsOfAFile:
    """2026-12-27: what a subset of OGR reads as the feature id (measured with GDAL 3.4, 3.10 and 3.12)."""

    @pytest.fixture(autouse=True)
    def texts(self, monkeypatch):
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                            SimpleNamespace(translate=lambda context, text: text))

    @pytest.mark.parametrize("storage, columns, computed, refused", [
        ('ESRI Shapefile', [('nom', False)], (), False),
        ('ESRI Shapefile', FID_COLUMNS, (), False),            # FID, in capitals, still reads the feature id
        ('GeoJSON', [('Fid', True)], (), False),
        ('GeoJSON', [('FID', True), ('nom', False)], (), True),  # each spelling reads the field
        ('ESRI Shapefile', [('nom', False), ('FID', True)], ('FID',), False),  # a virtual field: not in the file
    ])
    def test_a_field_of_exactly_that_name_hides_them(self, storage, columns, computed, refused):
        text = PROBE.feature_ids_refusal(_File(storage, columns, computed=computed))
        assert bool(text) is refused
        assert not refused or 'layer' in text and 'FID' in text and 'Rename' in text

    @pytest.mark.parametrize("storage", ['GPKG', 'SQLite'])
    def test_a_view_that_declares_no_key_has_no_column_for_them(self, storage):
        assert 'No field tells them apart' in PROBE.feature_ids_refusal(_File(storage, [('nom', False)]))
        assert PROBE.feature_ids_refusal(_File(storage, FID_COLUMNS, declared=[0])) == ''

    @pytest.mark.parametrize("layer, refused", [
        (_Layer('spatialite', 'dbname=/data/z.sqlite table="v"', FID_COLUMNS), True),  # its column fid is not the id
        (_Layer('spatialite', 'dbname=/data/z.sqlite table="v"', FID_COLUMNS, declared=[0]), False),
        (_File('MySQL', FID_COLUMNS), True),       # SQL of the database: FID is a column like another
        (_File('MySQL', FID_COLUMNS, declared=[0]), False),
    ])
    def test_a_database_without_key_is_refused(self, layer, refused):
        """2026-12-28: FID IN (...) read a column of that name, or none."""
        assert bool(PROBE.feature_ids_refusal(layer)) is refused

    def test_other_providers_are_not_concerned(self):
        assert PROBE.feature_ids_refusal(_Layer('memory', 'Point?crs=EPSG:2154', [('FID', True)])) == ''

    @pytest.mark.parametrize("rows, expected", [
        ([(1, 'a'), (1, 'b')], (None, NONE)),              # duplicates: no key, and no feature id either
        ([(1, 'a'), (_Null(), 'b')], (None, NONE)),        # a gap
        ([(1, 'a'), (2, 'b')], ('FID', NAMED)),            # unique: the field is the key
    ])
    def test_a_file_with_a_field_FID(self, rows, expected):
        choice = PROBE.stable_key_for_layer(_File('ESRI Shapefile', [('FID', True), ('nom', False)], rows))
        assert (choice.name, choice.origin) == expected

    def test_a_field_fid_with_duplicates_leaves_the_feature_id(self):
        choice = PROBE.stable_key_for_layer(_File('ESRI Shapefile', FID_COLUMNS, [(1, 'a'), (1, 'b')]))
        assert (choice.name, choice.origin) == (FEATURE_ID_KEY, FEATURE_ID)

    def test_a_view_without_key_takes_a_field_proven_unique(self):
        columns = [('my_id', True), ('nom', False)]
        assert PROBE.stable_key_for_layer(_File('GPKG', columns, [(1, 'a'), (2, 'b')])).name == 'my_id'
        assert PROBE.stable_key_for_layer(_File('GPKG', columns, [(1, 'a'), (1, 'b')])).origin == NONE

    @pytest.mark.parametrize("name", ['fid', 'id'])
    def test_a_virtual_field_is_no_key_of_a_file(self, name):
        """"fid" IN (10, 20) of a virtual field "fid" kept the features 10 and 20: OGR does not see the field."""
        layer = _File('ESRI Shapefile', [('nom', False), (name, True)], [('a', 10), ('b', 20)], computed=(name,))
        assert PROBE.stable_key_for_layer(layer).name == FEATURE_ID_KEY

    @pytest.mark.parametrize("name", ['my"_id', 'my\\_id'])
    def test_a_name_ogr_sql_cannot_quote_is_left_for_the_feature_id(self, name):
        rows = [(1, 'a'), (2, 'b')]
        columns = [(name, True), ('nom', False)]
        assert PROBE.stable_key_for_layer(_File('ESRI Shapefile', columns, rows)).name == FEATURE_ID_KEY
        assert PROBE.stable_key_for_layer(_File('SQLite', columns, rows)).name == name  # SQLite: quotes doubled

    def test_a_date_is_no_key(self):
        """2026-12-28: unique, it was written "QDate(...)" in the list: nothing was kept, without a word."""
        layer = _File('ESRI Shapefile', [('date_id', False), ('nom', False)], [('2026-01-01', 'a'), ('2026-01-02', 'b')])
        assert PROBE.stable_key_for_layer(layer).name == 'date_id'  # a text
        for number in (14, 15, 16):  # QMetaType.QDate, QTime, QDateTime
            layer.fields()[0].type = lambda number=number: number
            assert PROBE.stable_key_for_layer(layer).name == FEATURE_ID_KEY

    def test_a_text_that_was_not_read_in_its_encoding_is_no_key(self):
        """2026-12-28: "\ufffd" stands for the bytes QGIS could not read: written in the list, it finds nothing."""
        columns, rows = [('id', False), ('nom', False)], [('caf\ufffd', 'a'), ('thé', 'b')]
        assert PROBE.stable_key_for_layer(_File('ESRI Shapefile', columns, rows)).name == FEATURE_ID_KEY
        assert PROBE.stable_key_for_layer(_File('ESRI Shapefile', columns, rows[1:])).name == 'id'

    @pytest.mark.parametrize("names, beyond", [(['nom'], False), (['nom', 'NOTE'], True), (['gone'], False)])
    def test_a_virtual_field_is_not_read_by_the_source(self, names, beyond):
        layer = _File('GPKG', [('nom', False), ('note', True)], computed=('note',))
        assert PROBE.reads_beyond_source(layer, names) is beyond


class TestTheKeyOfAView:
    """2026-12-28: GDAL takes the column "fid" of a view for its key, which a join repeats (a real file is asked)."""

    @pytest.fixture
    def file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                            SimpleNamespace(translate=lambda context, text: text))
        path = tmp_path / 'données & co.gpkg'
        with sqlite3.connect(path) as database:
            database.executescript("""
                CREATE TABLE gpkg_contents (table_name TEXT);
                CREATE TABLE points (fid INTEGER PRIMARY KEY, my_id INTEGER);
                CREATE VIEW vue AS SELECT * FROM points;
            """)
        database.close()

        def layer(table, rows, columns=FID_COLUMNS):
            found = _File('GPKG', columns, rows, declared=[0])
            found._source = f'{path}|layername={table}'
            return found

        return layer

    def test_its_key_is_proven(self, file):
        assert PROBE.stable_key_for_layer(file('vue', [(1, 'a'), (3, 'b')])).name == 'fid'
        repeated = file('vue', [(3, 'a'), (3, 'b')])
        assert PROBE.stable_key_for_layer(repeated).origin == NONE
        assert 'No field tells them apart' in PROBE.feature_ids_refusal(repeated)
        assert PROBE.renumbers_ids(repeated)

    def test_another_field_tells_its_features_apart(self, file):
        rows, columns = [(3, 11), (3, 12)], [('fid', True), ('my_id', True)]
        assert PROBE.stable_key_for_layer(file('VUE', rows, columns)).name == 'my_id'  # SQLite: names without case

    def test_the_key_of_a_table_is_not_read(self, file):
        table = file('points', [(1, 'a')])
        assert PROBE.stable_key_for_layer(table).name == 'fid' and table.scans == 0
        assert not PROBE.renumbers_ids(table) and PROBE.feature_ids_refusal(table) == ''

    def test_a_file_that_cannot_be_asked_keeps_its_key(self):
        layer = _File('GPKG', FID_COLUMNS, [(1, 'a')], declared=[0])
        layer._source = '/nowhere/x.gpkg|layername=vue'
        assert PROBE.stable_key_for_layer(layer).name == 'fid'


class TestTheKeyKeptForALayer:
    """keeps_key: the key of PROJECT_LAYERS, looked at again when a filter lists features by it (2026-12-28)."""

    @pytest.fixture(autouse=True)
    def texts(self, monkeypatch):
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                            SimpleNamespace(translate=lambda context, text: text))

    @pytest.mark.parametrize("storage, name, rows, computed, declared, kept", [
        ('ESRI Shapefile', 'id', [(1, 'a'), (2, 'b')], (), (), True),
        ('ESRI Shapefile', 'id', [(1, 'a'), (1, 'b')], (), (), False),       # repeated since
        ('ESRI Shapefile', 'id', [(1, 'a'), (2, 'b')], ('id',), (), False),  # a virtual field
        ('ESRI Shapefile', '$id', [], (), (), True),
        ('GPKG', '$id', [], (), (), False),                                  # a view: nothing reads the feature id
        ('GPKG', 'id', [(1, 'a'), (1, 'b')], (), (0,), True),                # declared by a table: not read
    ])
    def test_it_still_tells_the_features_apart(self, storage, name, rows, computed, declared, kept):
        layer = _File(storage, [('id', True), ('nom', False)], rows, declared=declared, computed=computed)
        assert PROBE.keeps_key(layer, name) is kept


class TestTextsOgrSqlFindsEqual:
    """2026-12-27: OGR SQL compares a-z without the case: "id" IN ('ab') keeps 'ab' and 'AB'."""

    ROWS = [('ab', 'x'), ('AB', 'y')]
    COLUMNS = [('id', False), ('nom', False)]

    @pytest.mark.parametrize("storage, unique", [('ESRI Shapefile', False), ('GeoJSON', False), ('GPKG', True)])
    def test_two_keys_that_differ_by_their_case(self, storage, unique):
        layer = _File(storage, self.COLUMNS, self.ROWS)
        assert PROBE.key_field_is_unique(layer, 'id') is unique is not PROBE.folds_case(layer)

    def test_the_other_providers_keep_the_case(self):
        layer = _Layer('memory', 'Point?crs=EPSG:2154', self.COLUMNS, self.ROWS)
        assert PROBE.key_field_is_unique(layer, 'id') is True and PROBE.folds_case(layer) is False


# ---------------------------------------------------------------------------
# layer_management_task: search_primary_key_from_layer and the stored-key migration
# ---------------------------------------------------------------------------

def _task_class():
    path = ROOT / "core" / "tasks" / "layer_management_task.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "LayersManagementEngineTask")
    wanted = {"search_primary_key_from_layer", "_search_postgresql_key_without_declared_key",
              "_migrate_unreliable_primary_key", "PG_PK_EXACT_NAMES", "PG_UUID_PATTERNS", "PG_ID_PATTERNS"}
    body = [item for item in cls.body
            if (isinstance(item, ast.FunctionDef) and item.name in wanted)
            or (isinstance(item, ast.Assign) and item.targets[0].id in wanted)]
    module = ast.Module(body=[ast.ClassDef(name="Task", bases=[], keywords=[], body=body, decorator_list=[])],
                        type_ignores=[])
    namespace = {"__name__": "core.tasks._fm_test_search_pk", "__package__": "core.tasks",
                 "logger": logging.getLogger("fm.test.search_pk"),
                 "provider_key_of": layer_facts.provider_key_of, "name_of": layer_facts.name_of}
    exec(compile(ast.fix_missing_locations(module), str(path), "exec"), namespace)
    task = namespace["Task"]
    task.isCanceled = lambda self: False
    task._stable_key_choice = staticmethod(PROBE.stable_key_for_layer)
    task._key_field_is_unique = staticmethod(PROBE.key_field_is_unique)
    task._key_fields = staticmethod(PROBE.key_fields)
    task._declares_unproven_key = staticmethod(PROBE.declares_unproven_key)
    return task


TASK = _task_class()()


def test_local_layer_without_a_unique_key_is_keyed_by_feature_id():
    """Before: ("population", ...) - the first integer field."""
    layer = _Layer('ogr', '/data/communes.shp', COMMUNE_COLUMNS[:3], [row[:3] for row in COMMUNES])
    assert TASK.search_primary_key_from_layer(layer) == (FEATURE_ID_KEY, -1, 'Integer64', True)


def test_local_layer_with_a_unique_id():
    layer = _Layer('ogr', '/data/communes.shp', COMMUNE_COLUMNS, COMMUNES)
    assert TASK.search_primary_key_from_layer(layer) == ('id', 3, 'Integer', True)


def test_local_id_with_duplicates_is_no_key():
    rows = [('a', '1', 1, 7), ('b', '2', 2, 7)]
    layer = _Layer('ogr', '/data/communes.shp', COMMUNE_COLUMNS, rows)
    assert TASK.search_primary_key_from_layer(layer)[0] == FEATURE_ID_KEY


def test_declared_key_still_wins():
    layer = _Layer('ogr', '/data/x.gpkg|layername=x', [('fid', True), ('population', True)], [(1, 5), (2, 5)],
                   declared=[0])
    assert TASK.search_primary_key_from_layer(layer)[0] == 'fid'


def test_commune_web_service_is_keyed_by_cleabs():
    layer = _Layer('WFS', WFS_URI, [(name, name == 'population') for name in COMMUNE_FIELDS])
    assert TASK.search_primary_key_from_layer(layer) == ('cleabs', 0, 'String', False)


def test_web_service_fid_field_is_not_trusted():
    layer = _Layer('OAPIF', "url='https://example.org/ogcapi' typename='x'", [('fid', True), ('population', True)])
    assert TASK.search_primary_key_from_layer(layer) == (FEATURE_ID_KEY, -1, 'Integer64', True)


@pytest.mark.parametrize("columns, expected", [
    ([('nom', False), ('population', True)], ('ctid', -1, 'tid', False)),
    ([('nom', False), ('commune_id', True)], ('commune_id', 1, 'Integer', True)),     # unchanged PG rules
    ([('code_uuid', False), ('population', True)], ('code_uuid', 0, 'String', False)),
])
def test_postgres_without_declared_key_is_unchanged(columns, expected):
    layer = _Layer('postgres', "dbname='x' table=\"public\".\"v\" (geom)", columns)
    layer.featureCount = lambda: 10
    assert TASK.search_primary_key_from_layer(layer) == expected


@pytest.mark.parametrize("stored, columns, rows, expected", [
    ("population", COMMUNE_COLUMNS[:3], [r[:3] for r in COMMUNES], FEATURE_ID_KEY),   # proven duplicated
    ("population", COMMUNE_COLUMNS, COMMUNES, "id"),                                   # ... a unique id exists
    ("nom", [('nom', False)], [('a',), ('b',)], "nom"),             # unique values: never replaced
    ("virtual_id", [('nom', False)], [('a',)], FEATURE_ID_KEY),     # the field is gone
    ("fid", [('nom', False)], [('a',)], FEATURE_ID_KEY),            # legacy pseudo fid (no field)
])
def test_local_stored_key_replaced_only_when_proven_no_key(stored, columns, rows, expected):
    layer = _Layer('ogr', '/data/communes.shp', columns, rows)
    variables = {"infos": {"primary_key_name": stored}}
    TASK._migrate_unreliable_primary_key(variables, layer)
    assert variables["infos"]["primary_key_name"] == expected


@pytest.mark.parametrize("stored, columns, computed, rows, expected", [
    # 2026-12-28: the key of a project saved by a version that took a virtual field: OGR SQL read the feature id
    ("fid", [("fid", True), ("nom", False)], ("fid",), [(10, "a"), (20, "b")], FEATURE_ID_KEY),
    ("fid", [("fid", True), ("id", True)], ("fid",), [(10, 1), (20, 2)], "id"),
    # ... or registered through a filter, before its key could be proven
    (FEATURE_ID_KEY, [("FID", True), ("nom", False)], (), [(10, "a"), (20, "b")], "FID"),
    (FEATURE_ID_KEY, [("nom", False)], (), [("a",), ("b",)], FEATURE_ID_KEY),
])
def test_stored_key_of_a_file_is_chosen_again(stored, columns, computed, rows, expected):
    layer = _File('ESRI Shapefile', columns, rows, computed=computed)
    variables = {"infos": {"primary_key_name": stored, "primary_key_idx": layer.fields().indexOf(stored)}}
    TASK._migrate_unreliable_primary_key(variables, layer)
    assert variables["infos"]["primary_key_name"] == expected
    assert variables["infos"]["primary_key_idx"] == layer.fields().indexOf(expected)


@pytest.mark.parametrize("stored", [None, "fid"])
def test_the_key_of_a_view_is_proven_when_it_is_registered(monkeypatch, stored):
    """2026-12-28: "always trusted", where a join repeats it: a feature chosen kept those of the same number."""
    monkeypatch.setitem(PROBE._VIEWS, '/data/communes', True)
    layer = _File('GPKG', [('fid', True), ('my_id', True)], [(3, 11), (3, 12)], declared=[0])
    if stored is None:
        assert TASK.search_primary_key_from_layer(layer)[0] == 'my_id'
    else:
        variables = {"infos": {"primary_key_name": stored}}
        TASK._migrate_unreliable_primary_key(variables, layer)
        assert variables["infos"]["primary_key_name"] == 'my_id'


def test_the_log_does_not_promise_spatial_filters(caplog):
    """2026-12-28: "spatial filters still work", where they are refused."""
    with caplog.at_level(logging.WARNING, "fm.test.search_pk"):
        TASK.search_primary_key_from_layer(_File('GPKG', [('nom', False)], [('a',)]))
    (record,) = caplog.records
    assert "the spatial ones among them, will be refused" in record.getMessage()


@pytest.mark.parametrize("stored, expected", [
    ("population", "cleabs"),   # not a key name
    ("fid", "cleabs"),          # fid is never trusted on a service
    ("cleabs", "cleabs"),
    ("code_insee", "cleabs"),
])
def test_web_service_stored_key(stored, expected):
    columns = [(name, name == 'population') for name in COMMUNE_FIELDS] + [('fid', True)]
    layer = _Layer('WFS', WFS_URI, columns)
    variables = {"infos": {"primary_key_name": stored}}
    TASK._migrate_unreliable_primary_key(variables, layer)
    assert variables["infos"]["primary_key_name"] == expected


def test_postgres_stored_key_is_kept():
    layer = _Layer('postgres', "dbname='x' table=\"public\".\"t\"", [('nom', False), ('population', True)])
    variables = {"infos": {"primary_key_name": "population"}}
    TASK._migrate_unreliable_primary_key(variables, layer)
    assert variables["infos"]["primary_key_name"] == "population"
