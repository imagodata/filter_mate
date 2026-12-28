# -*- coding: utf-8 -*-
"""The places of the review of 2026-12-28 where a secret left: answers that succeed, saved conversations, favorites,
the install of onnxruntime."""
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core.agent import session_io
from core.agent.messages import ROLE_USER, Message, TextPart, ToolResultPart
from core.domain.layer_signature import LayerSignature, LayerSignatureIndex

pytestmark = pytest.mark.unit


def _layer(provider, source, name="parcels"):
    layer = MagicMock()
    layer.providerType.return_value = provider
    layer.source.return_value = source
    layer.name.return_value = name
    return layer


@pytest.mark.parametrize("source", [
    "MySQL:gis,host=h,user=ana,password=ZZsecretZZ", "PG:dbname=gis password='ZZsecretZZ'",
    "https://h/ows?service=WFS&authkey=ZZsecretZZ", "/vsicurl/https://h/x.tif?sig=ZZsecretZZ",
])
def test_the_signature_of_a_connection_holds_no_secret(source):
    signature = LayerSignature.compute(_layer("ogr", source))
    assert signature == "ogr::parcels"
    # A favorite saved before still finds its layer
    project = MagicMock()
    project.mapLayers.return_value = {"id1": _layer("ogr", source)}
    index = LayerSignatureIndex(project)
    assert index.resolve(LayerSignature.compute(_layer("ogr", source), legacy=True)) == "id1"
    assert index.resolve(signature) == "id1" and index.signature_for_id("id1") == signature


def test_a_file_keeps_its_signature():
    for source in ("/data/town/plan.gpkg", "C:/data/a&b/plan.shp", "/data/x.gpkg|layername=roads"):
        assert LayerSignature.compute(_layer("ogr", source)) == LayerSignature.compute(_layer("ogr", source), True)


def test_a_conversation_taken_up_again_is_masked():
    messages = [Message(ROLE_USER, (TextPart("q"),)),
                Message(ROLE_USER, (ToolResultPart("c1", "refused https://h/w?token=ABC123", True),))]
    saved = session_io.parse(session_io.dump(messages, preset="preset", model="model"))
    assert saved.messages[-1].parts[0].content == "refused https://h/w?token=***"


def test_onnxruntime_comes_from_pypi_alone():
    # by file: the adapters package does not import outside the plugin
    spec = importlib.util.spec_from_file_location("fm_secrets_dependencies",
                                                  Path(__file__).resolve().parents[2] / "adapters/qgis/python_dependencies.py")
    dependencies = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dependencies)
    command = dependencies.pip_command("python", "/d", ["onnxruntime"])
    assert command[1:5] == ["-I", "-m", "pip", "--isolated"] and "onnxruntime<2" in command
    assert command[command.index("--index-url") + 1] == "https://pypi.org/simple"
    assert "onnxruntime<2" not in dependencies.pip_command("python", "/d", ["pdal"]) and "pdal" in dependencies.pip_command(
        "python", "/d", ["pdal"])
