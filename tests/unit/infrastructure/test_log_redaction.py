# -*- coding: utf-8 -*-
"""
Passwords must never reach filtermate.log, the console, config.json or the
project database.

QGIS puts ``password='...'`` in the source of a PostgreSQL layer that has no
authentication config, and FilterMate logged ``layer.source()`` (and, through
the datasource tracking, saved the URI in config.json). A filter on the
FilterMate handlers masks it whatever the message.
"""
import io
import logging
import os
import sys
import time
import types

import pytest

from infrastructure import logging as fm_logging
from infrastructure.logging.redaction import (
    SecretMaskingFilter, _folder_pattern, mask_for_model, mask_home_dir, mask_sensitive_text, mask_uri_secrets, scrub_secrets_in_place)

pytestmark = pytest.mark.unit

SOURCE = ("dbname='gis' host=db.example port=5432 user='bob' password='s3cret' "
          "sslmode=disable key='id' table=\"public\".\"roads\" (geom)")


class TestMaskSensitiveText:
    def test_quoted_password_of_a_postgresql_source(self):
        masked = mask_sensitive_text(SOURCE)
        assert "s3cret" not in masked
        assert "password='***'" in masked
        # the rest stays readable
        assert "dbname='gis' host=db.example" in masked
        assert 'table="public"."roads" (geom)' in masked

    @pytest.mark.parametrize("text", [
        "host=h password=hunter2 port=5432",
        "host=h PASSWORD = 'hunter2' port=5432",
        'password="hunter2"',
        "password='it\\'s hunter2'",
        "{'user': 'bob', 'password': 'hunter2'}",
        '{"user": "bob", "password": "hunter2"}',
        "passwd=hunter2",
        "postgresql://bob:hunter2@db.example/gis",
        "sslpassword=hunter2",
        "pwd=hunter2",
        "PGPASSWORD=hunter2",
        "user_password=hunter2",
        "DB_PASSWORD = 'hunter2'",
        "https://user:hunter2@github.com/org/repo.git",
        "url='https://u:hunter2@h/wfs'",
    ])
    def test_forms(self, text):
        masked = mask_sensitive_text(text)
        assert "hunter2" not in masked
        assert "hunter2"[1:] not in masked

    @pytest.mark.parametrize("text", [
        "Missing password: please configure",
        "password policy ok",
        'WHERE "passwd" = \'abc\' AND "x" = 1',
        "C:\\Users\\passwords\\file.gpkg",
        "pwd is /home/user",
    ])
    def test_prose_and_column_names_are_left_alone(self, text):
        assert mask_sensitive_text(text) == text

    def test_text_without_secret_is_returned_unchanged(self):
        text = "Layer 'roads' filtered: 120 features, password policy ok"
        assert mask_sensitive_text(text) == text

    def test_non_strings_pass_through(self):
        assert mask_sensitive_text(None) is None
        assert mask_sensitive_text(12) == 12

    def test_idempotent(self):
        once = mask_sensitive_text(SOURCE)
        assert mask_sensitive_text(once) == once


def _logger_with_stream(name, stream, with_filter=True):
    logger = logging.getLogger(name)
    logger.handlers = []
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    if with_filter:
        handler.addFilter(SecretMaskingFilter())
    logger.addHandler(handler)
    return logger


class TestSecretMaskingFilter:
    def test_preformatted_message(self):
        stream = io.StringIO()
        _logger_with_stream("fm.test.redact1", stream).warning(f"Layer source: {SOURCE}")
        assert "s3cret" not in stream.getvalue()
        assert "password='***'" in stream.getvalue()

    def test_lazy_arguments(self):
        stream = io.StringIO()
        _logger_with_stream("fm.test.redact2", stream).warning("Layer source: %s", SOURCE)
        assert "s3cret" not in stream.getvalue()

    def test_exception_text(self):
        stream = io.StringIO()
        logger = _logger_with_stream("fm.test.redact3", stream)
        try:
            raise RuntimeError(f"could not connect: {SOURCE}")
        except RuntimeError:
            logger.exception("connection failed")
        assert "s3cret" not in stream.getvalue()
        assert "connection failed" in stream.getvalue()

    def test_without_the_filter_the_secret_leaks(self):
        """Guard for the tests above: the stream really would carry it."""
        stream = io.StringIO()
        _logger_with_stream("fm.test.redact4", stream, with_filter=False).warning(SOURCE)
        assert "s3cret" in stream.getvalue()

    def test_a_record_that_cannot_be_formatted_is_kept(self):
        stream = io.StringIO()
        logger = _logger_with_stream("fm.test.redact5", stream)
        logger.handlers[0].setFormatter(logging.Formatter("%(message)s"))
        logger.warning("%d items", "not a number")  # logging reports its own error
        # the filter must not raise nor swallow the record


class TestHandlersOfTheFilterMateLoggers:
    @pytest.fixture(autouse=True)
    def _restore(self, monkeypatch):
        names = ("FilterMate", fm_logging._PACKAGE_LOGGER_NAME)
        saved = {n: (logging.getLogger(n).level, list(logging.getLogger(n).handlers)) for n in names}
        yield
        for name, (level, handlers) in saved.items():
            target = logging.getLogger(name)
            for handler in list(target.handlers):
                if handler not in handlers:
                    target.removeHandler(handler)
            target.setLevel(level)

    def test_root_handlers_carry_the_filter(self, monkeypatch, tmp_path):
        monkeypatch.setattr(fm_logging, "_root_logger_configured", False)
        monkeypatch.setattr(fm_logging, "_file_handler", None)
        monkeypatch.setattr(fm_logging, "_LOG_FILE", str(tmp_path / "filtermate.log"))
        for name in ("FilterMate", fm_logging._PACKAGE_LOGGER_NAME):
            logging.getLogger(name).handlers = []

        fm_logging._ensure_root_logger_configured()

        for name in ("FilterMate", fm_logging._PACKAGE_LOGGER_NAME):
            handlers = logging.getLogger(name).handlers
            assert handlers
            for handler in handlers:
                assert any(isinstance(f, SecretMaskingFilter) for f in handler.filters), handler

    def test_a_message_logged_through_get_logger_is_masked_in_the_file(self, monkeypatch, tmp_path):
        log_file = tmp_path / "filtermate.log"
        monkeypatch.setattr(fm_logging, "_root_logger_configured", False)
        monkeypatch.setattr(fm_logging, "_file_handler", None)
        monkeypatch.setattr(fm_logging, "_LOG_FILE", str(log_file))
        for name in ("FilterMate", fm_logging._PACKAGE_LOGGER_NAME):
            logging.getLogger(name).handlers = []

        logger = fm_logging.get_logger("FilterMate.RedactionTest")
        logger.info(f"source: {SOURCE}")
        fm_logging.flush_logs()

        written = log_file.read_text(encoding="utf-8")
        assert "source:" in written
        assert "s3cret" not in written

    def test_standalone_logger_file_and_console_handlers_carry_the_filter(self, tmp_path):
        name = "standalone.redaction.test"
        logging.getLogger(name).handlers = []
        logger = fm_logging.setup_logger(name, log_file=str(tmp_path / "x.log"))
        assert logger.handlers
        for handler in logger.handlers:
            assert any(isinstance(f, SecretMaskingFilter) for f in handler.filters)


class _FakeCursor:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        pass


class _FakeConnection:
    def __init__(self):
        self.closed_calls = 0
        self.rollbacks = 0

    def cursor(self):
        return _FakeCursor()

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed_calls += 1


class _FailingPgLayer:
    """A PostgreSQL layer without authcfg whose setSubsetString fails."""

    def name(self):
        return "roads"

    def providerType(self):
        return "postgres"

    def source(self):
        return SOURCE

    def isValid(self):
        return True

    def featureCount(self):
        return 0

    def subsetString(self):
        return ""

    def dataProvider(self):
        return types.SimpleNamespace(
            error=lambda: None, errors=lambda: [], reloadData=lambda: None)

    def setSubsetString(self, expression):
        return False


class TestSafeSetSubsetStringDiagnostics:
    @pytest.fixture
    def fake_probe(self, monkeypatch):
        connection = _FakeConnection()
        for name in ("filter_mate", "filter_mate.infrastructure"):
            monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
        utils = types.ModuleType("filter_mate.infrastructure.utils")
        utils.get_datasource_connexion_from_layer = lambda layer: (connection, None)
        monkeypatch.setitem(sys.modules, "filter_mate.infrastructure.utils", utils)
        # sql_utils imports ...infrastructure.utils relatively: re-root it under the fake filter_mate package
        from tests.unit.extensions.plugin_alias import alias_package
        alias_package(monkeypatch, "infrastructure.database.sql_utils")
        return connection

    def test_failure_diagnostics_do_not_log_the_password(self, fake_probe):
        from infrastructure.database import sql_utils

        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.addFilter(SecretMaskingFilter())  # as on the real handlers: the log call itself is masked
        previous_level = sql_utils.logger.level
        sql_utils.logger.setLevel(logging.DEBUG)
        sql_utils.logger.addHandler(handler)
        raw = []

        class _Raw(logging.Handler):
            def emit(self, record):
                raw.append(record.getMessage())

        raw_handler = _Raw()
        sql_utils.logger.addHandler(raw_handler)
        try:
            assert sql_utils.safe_set_subset_string(_FailingPgLayer(), "") is False
        finally:
            sql_utils.logger.removeHandler(handler)
            sql_utils.logger.removeHandler(raw_handler)
            sql_utils.logger.setLevel(previous_level)

        # even before any handler filter, the message built by FilterMate is clean
        assert any("Layer source" in m for m in raw)
        assert not [m for m in raw if "s3cret" in m]

    def test_the_probe_connection_is_closed(self, fake_probe):
        from infrastructure.database import sql_utils

        sql_utils.safe_set_subset_string(_FailingPgLayer(), "")

        assert fake_probe.closed_calls == 1


class _LostPgLayer(_FailingPgLayer):
    """The server gone: the provider adds "no result buffer" at each refused setSubsetString."""

    def __init__(self):
        self.errors, self.reloads, self.counts = [], 0, 0
        self.provider = types.SimpleNamespace(error=lambda: None, errors=lambda: list(self.errors),
                                              reloadData=self._reload)

    def _reload(self):
        self.reloads += 1

    def dataProvider(self):
        return self.provider

    def featureCount(self):
        self.counts += 1
        return 0

    def setSubsetString(self, expression):
        self.errors.append("no result buffer")
        return False


class TestLostConnectionDiagnostics:
    """2026-11-16: the server gone, the retry, the count and the probe each waited for it (~30 s a layer)."""

    @staticmethod
    def _loaded(monkeypatch):
        """sql_utils with the reasons of a refusal beside it, and the connection its probe would open."""
        import importlib.util
        import pathlib
        connection = _FakeConnection()
        for name in ("filter_mate", "filter_mate.infrastructure", "filter_mate.adapters", "filter_mate.adapters.qgis"):
            monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
        utils = types.ModuleType("filter_mate.infrastructure.utils")
        utils.get_datasource_connexion_from_layer = lambda layer: (connection, None)
        monkeypatch.setitem(sys.modules, "filter_mate.infrastructure.utils", utils)
        path = pathlib.Path(__file__).resolve().parents[3] / "adapters" / "qgis" / "subset_failure_reason.py"
        spec = importlib.util.spec_from_file_location("filter_mate.adapters.qgis.subset_failure_reason", path)
        reasons = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reasons)
        monkeypatch.setitem(sys.modules, "filter_mate.adapters.qgis.subset_failure_reason", reasons)
        from tests.unit.extensions.plugin_alias import alias_package
        alias_package(monkeypatch, "infrastructure.database.sql_utils")
        from infrastructure.database import sql_utils
        return sql_utils, connection

    def test_nothing_reconnects(self, monkeypatch):
        sql_utils, connection = self._loaded(monkeypatch)
        layer = _LostPgLayer()
        assert sql_utils.safe_set_subset_string(layer, "") is False
        assert (layer.reloads, layer.counts, connection.closed_calls) == (0, 0, 0)
        assert layer.errors == ["no result buffer"]  # one attempt only

    def test_the_log_says_what_the_provider_said(self, monkeypatch):
        """21/12/2026: sixteen layers refused every filter, « connection lost », while a new connection to the same
        server had just opened in 890 ms. Nothing in the log told what the provider had said to be read so."""
        sql_utils, _connection = self._loaded(monkeypatch)
        said = []

        class _Said(logging.Handler):
            def emit(self, record):
                said.append(record.getMessage())

        handler = _Said()
        sql_utils.logger.addHandler(handler)
        try:
            layer = _LostPgLayer()
            layer.errors.append("an error of before this filter")
            sql_utils.safe_set_subset_string(layer, "")
        finally:
            sql_utils.logger.removeHandler(handler)
        lost = [line for line in said if "PostgreSQL server lost" in line]
        assert len(lost) == 1 and lost[0].endswith("; the provider said: no result buffer")


class TestMaskUriSecrets:
    """The narrow variant for saved data: connection-string passwords only."""

    @pytest.mark.parametrize("text", [
        SOURCE,
        "host=h password=hunter2 port=5432",
        "sslpassword='hunter2' sslmode=require",
        "postgresql://bob:hunter2@db.example/gis",
        "note: password='hunter2' was typed",
    ])
    def test_connection_strings(self, text):
        assert "hunter2" not in mask_uri_secrets(text) and "s3cret" not in mask_uri_secrets(text)

    @pytest.mark.parametrize("text", [
        'WHERE "passwd" = \'abc\' AND "x" = 1',
        "passwd = 'abc'",
        "pwd=abc",
        "PGPASSWORD=abc",
        "user_password=abc",
        '"password": "abc"',
        "password: abc",
        "Missing password: please configure",
        "the_password='abc'",
    ])
    def test_everything_else_is_left_alone(self, text):
        assert mask_uri_secrets(text) == text

    def test_idempotent_and_non_strings(self):
        once = mask_uri_secrets(SOURCE)
        assert mask_uri_secrets(once) == once
        assert mask_uri_secrets(None) is None and mask_uri_secrets(3) == 3


class TestScrubSecretsInPlace:
    """What an older version saved: URIs with their password, in config.json and the project settings."""

    def test_nested_structures_are_cleaned_and_counted(self):
        data = {
            "CURRENT_PROJECT": {"OPTIONS": {"ACTIVE_POSTGRESQL": [SOURCE], "IS_ACTIVE_POSTGRESQL": True,
                                            "note": f"was {SOURCE}"}},
            "APP": {"remotes": ["https://user:hunter2@github.com/x.git", "clean"]},
        }

        corrections = scrub_secrets_in_place(data)

        assert corrections == 3
        assert "s3cret" not in repr(data) and "hunter2" not in repr(data)
        assert data["CURRENT_PROJECT"]["OPTIONS"]["ACTIVE_POSTGRESQL"] == ""
        assert data["CURRENT_PROJECT"]["OPTIONS"]["IS_ACTIVE_POSTGRESQL"] is True
        assert data["APP"]["remotes"][1] == "clean"

    def test_clean_data_is_untouched_and_counts_zero(self):
        data = {"a": 1, "b": ["x", {"c": 'WHERE "passwd" = \'abc\''}], "ACTIVE_POSTGRESQL": None, "d": ""}
        before = repr(data)

        assert scrub_secrets_in_place(data) == 0
        assert repr(data) == before

    def test_second_pass_finds_nothing(self):
        data = {"x": SOURCE}
        assert scrub_secrets_in_place(data) == 1
        assert scrub_secrets_in_place(data) == 0


class TestMaskHomeDir:
    """Audit of 2026-11-24: the messages of a failed export sent the absolute path of the machine."""

    def test_home_becomes_tilde(self):
        import os
        home = os.path.expanduser("~")
        assert mask_home_dir(f"not written: {home}/out/carte.pdf is a symbolic link") == \
            "not written: ~/out/carte.pdf is a symbolic link"

    def test_similar_prefix_untouched(self):
        import os
        home = os.path.expanduser("~").rstrip(os.path.sep)
        assert mask_home_dir(f"{home}2/out/x.pdf") == f"{home}2/out/x.pdf"
        assert mask_home_dir("/tmp/out/x.pdf") == "/tmp/out/x.pdf"
        assert mask_home_dir(f"{home}.old and {home}-2") == f"{home}.old and {home}-2"

    @pytest.mark.parametrize("after", ["'", '"', ":", ",", ")", "\n", ".", " ", "", ". It", "?x=1"])
    def test_a_folder_that_ends_the_path_is_masked(self, after):
        """Only a folder followed by a separator was masked: ``repr(path)`` or "home: not found" sent the name."""
        import os
        home = os.path.expanduser("~")
        assert mask_home_dir(f"in '{home}{after}") == f"in '~{after}"

    @pytest.mark.parametrize("written, masked", [
        (r"C:\Users\Zoé Roy\data\x.shp", r"~\data\x.shp"),
        (repr(r"C:\Users\Zoé Roy\data"), r"'~\\data'"),
        ("c:/users/zoé roy/data", "~/data"),
        ("file:///C:/Users/Zo%C3%A9%20Roy/x.csv?type=csv", "file:///~/x.csv?type=csv"),
        (r'{"path": "C:\\Users\\Zo\u00e9 Roy"}', '{"path": "~"}'),
        (r"C:\Users\Zoé Royer\data", r"C:\Users\Zoé Royer\data"),
        (r"D:\Users\Zoé Roy\data", r"D:\Users\Zoé Roy\data"),
    ])
    def test_a_windows_folder_in_every_writing(self, written, masked):
        assert _folder_pattern(r"c:\users\zoé roy", True).sub("~", written) == masked

    def test_non_strings_pass_through(self):
        assert mask_home_dir(None) is None
        assert mask_home_dir("") == ""


@pytest.mark.parametrize("text, expected", [
    ("https://h/wfs?token=ABC123", "https://h/wfs?token=***"),
    ("https://h/wfs?apikey=ABC123&f=json", "https://h/wfs?apikey=***&f=json"),
    ("Cannot open apikey=ABC123", "Cannot open apikey=***"),
    ("https://h/cog.tif?key=ABC", "https://h/cog.tif?key=***"),
    ("key=AIzaSyD4abc123456", "key=***"),
    ("https://h/c.tif?sv=2026&sig=xY%2Bz%3D", "https://h/c.tif?sv=2026&sig=***"),
    ("https://h/b?X-Amz-Credential=AKIA%2F1&X-Amz-Signature=deadbeef",
     "https://h/b?X-Amz-Credential=***&X-Amz-Signature=***"),
    ("url=https%3A%2F%2Fh%2Fw%3Fkey%3DSECRET123%26v%3D1", "url=https%3A%2F%2Fh%2Fw%3Fkey%3D***%26v%3D1"),
    ("Authorization: Bearer eyJhbGciOiJ.eyJzdWIi.sig-1", "Authorization: Bearer ***"),
    ("headers {'Authorization': 'Basic dXNlcjpwYXNz'}", "headers {'Authorization': 'Basic ***'}"),
    ("Authorization: 0123456789abcdef", "Authorization: ***"),
    ("X-Api-Key: abcdef123", "X-Api-Key: ***"),
    ("sent Bearer abcdefgh12345678xyz", "sent Bearer ***"),
    ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG", "AWS_SECRET_ACCESS_KEY=***"),
    ("gdal --config AWS_SECRET_ACCESS_KEY abc/def", "gdal --config AWS_SECRET_ACCESS_KEY ***"),
    ("AZURE_STORAGE_CONNECTION_STRING=AccountName=a;AccountKey=abc==", "AZURE_STORAGE_CONNECTION_STRING=***"),
    ("https://user:pa@ss@host/x", "https://user:***@host/x"),
    ("http://localhost:8080/geoserver/ows?authkey=1b2c3d4e-ffff", "http://localhost:8080/geoserver/ows?authkey=***"),
    ("https://h/x?a=1&appkey=AB12", "https://h/x?a=1&appkey=***"),
    ("https://h/x?pass=s3cret", "https://h/x?pass=***"),
])
def test_the_secrets_of_an_address_and_of_a_header_are_masked(text, expected):
    """Audit of 2026-12-27: they went to the service in the messages of Processing."""
    assert mask_sensitive_text(text) == expected
    assert mask_sensitive_text(expected) == expected


@pytest.mark.parametrize("text", [
    '"key" = 3', "map_get(@m, 'key') = 1", "key = 3 AND sig = 'a'", "key='id' srid=2154", "key=population",
    "\"token\" = 'abc'", "token='abc'", '"secret" IS NULL', "Missing token: give one", "Authorization: required",
    "see the signature of the function", "a bearer of bad news", "https://host:8080/a@b",
    "https://host/x?mail=a@b.fr", '{"secret_field": 1}',
    "https://h/wms?layer=monkey&style=default", "authkey = 3 AND pass = 'a'",
])
def test_a_text_that_only_names_a_key_stays_readable(text):
    assert mask_sensitive_text(text) == text


def test_for_the_model_neither_secret_nor_home_folder():
    path = os.path.join(os.path.expanduser("~"), "town", "a.tif")
    assert mask_for_model(f"{path}: https://h/x?token=ABC123") == os.path.join("~", "town", "a.tif") + ": https://h/x?token=***"
    assert mask_for_model(None) is None


def test_saved_data_keeps_the_key_of_an_address():
    """A saved source must still open: only passwords are taken out of it."""
    source = "https://h/wfs?apikey=ABC123"
    assert mask_uri_secrets(source) == source


@pytest.mark.parametrize("text", [
    # headers in the source of a layer (WMS, WFS, ArcGIS, /vsicurl)
    "crs=EPSG:3857&http-header:X-Api-Key=ZZsecretZZ&layers=a&url=https://h/wms",
    "http-header:X-Api-Key='ZZsecretZZ' typename='a:b' url='https://h/wfs'",
    "crs=EPSG:3857&http-header:X-Auth-Token=ZZsecretZZ&layers=a&url=https://h/wms",
    "crs=EPSG:3857&http-header:Ocp-Apim-Subscription-Key=ZZsecretZZ&layers=a&url=https://h/wms",
    "crs=EPSG:3857&http-header:Authorization=Bearer%20ZZsecretZZ&url=https://h/wms",
    "http-header:Authorization='ZZsecretZZ' url='https://h/wfs'",
    "/vsicurl?header.X-Api-Key=ZZsecretZZ&url=https%3A%2F%2Fh%2Fx.tif",
    # quoted values, JSON, dicts, pairs
    "crs='EPSG:4326' url='https://h/arcgis/FeatureServer/0' token='ZZsecretZZ'",
    "secret='ZZsecret1ZZ'", 'apikey="ZZsecret1ZZ"',
    '{"error":"x","access_token":"ZZsecretZZ","token":"ZZsecretZZ"}', "{'client_secret': 'ZZsecretZZ'}",
    '{"api_key": "ZZsecretZZ"}', "[('host','h'),('password','ZZsecretZZ')]", "(b'Authorization', b'Bearer ZZsecretZZ')",
    # virtual layer, XML, MSSQL
    "?layer=postgres:dbname%3D%27gis%27%20password%3D%27ZZsecretZZ%27%20key%3D%27id%27:a:UTF-8&query=select%20*",
    "password=&apos;ZZsecretZZ&apos; key=", "Driver={x};PWD={ZZsecretZZ ZZsecretZZ};", "password => 'ZZsecretZZ'",
    # addresses
    "https://:ZZsecretZZ@h/x", "url=https%3A%2F%2Fuser%3AZZsecretZZ%40h%2Fx", "https://user:ZZsecret/ZZ@host.example.org/x",
    "https://h/x?session=ZZsecretZZ", "https://h/x?jwt=ZZsecretZZ", "https://h/x?auth=ZZsecretZZ",
    "http://127.0.0.1:8080/?state=x&code=ZZsecretZZ", "https://d/x?Expires=1&Key-Pair-Id=ZZsecretZZ",
    # headers of several values
    'Authorization: Digest username="u", response="ZZsecretZZ"',
    "Authorization: AWS4-HMAC-SHA256 Credential=ZZsecretZZ/2026, SignedHeaders=host, Signature=ZZsecretZZ",
    # cut before the closing quote
    "dbname='gis' user='ana' password='ZZsecretZZ-and-mo",
])
def test_a_secret_in_a_real_form_of_a_source_is_masked(text):
    """Review of 2026-12-28: forms QGIS, its providers and servers write (invented values)."""
    masked = mask_for_model(text)
    assert "ZZsecret" not in masked, masked
    assert mask_for_model(masked) == masked


@pytest.mark.parametrize("text", [
    "AWS_SECRET_ACCESS_KEY: not set", "Invalid api-key: please give one", "x-api-key: required", "key=2024-01-12",
    "key=commune_2024", "https://h/x?monkey=1&style=a", "https://h/q?primaryKey=id&foreignKey=ref", "token=None",
    "CODE_SAS = 'A12'", "Authorization: Basic authentication is required", "--config GDAL_HTTP_TOKEN\nnext line",
    "https://h/wfs?code=31555", "token='abc'",
])
def test_a_message_is_not_damaged(text):
    assert mask_sensitive_text(text) == text


@pytest.mark.parametrize("text", [
    "key " + "a-" * 20000, "key " + "a." * 20000, "token " + "Ab1-_" * 20000,
    "SELECT key FROM t WHERE id IN (" + ",".join(f"'{n:032x}'" for n in range(8000)) + ")",
], ids=["dashes", "dots", "base64url", "long-list"])
def test_masking_a_long_text_takes_a_moment_only(text):
    """It was quadratic: 28 s for 40 KB, on the thread that logs."""
    started = time.perf_counter()
    mask_sensitive_text(text)
    assert time.perf_counter() - started < 0.5
