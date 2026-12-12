# -*- coding: utf-8 -*-
"""What ``run_algorithm`` answers fits the type the accessor builds from it (2026-11-29).

The answer of ``adapters/public_api/processing_tools.run_algorithm`` got ``measures`` and ``warnings`` (every measure of
the agent in metres) and ``AlgorithmRun`` did not: the run did its work, then the agent read "Unexpected error in
QGIS" (``TypeError: AlgorithmRun.__init__() got an unexpected keyword argument 'measures'``).
"""
import dataclasses
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _accessor():
    name = "fm_processing_answer_accessor"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "filtermate_api" / "accessors" / "results.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _keys_of_the_answer():
    source = (ROOT / "adapters" / "public_api" / "processing_tools.py").read_text(encoding="utf-8")
    body = source[source.index("def _run_algorithm("):]
    following = body.find("\ndef ", 1)
    body = body if following < 0 else body[:following]
    keys = set(re.findall(r"answer\[['\"](\w+)['\"]\]", body))
    keys |= set(re.findall(r"answer\.setdefault\(['\"](\w+)['\"]", body))
    literal = re.search(r"answer: Dict\[str, Any\] = \{([^}]*)\}", body)
    keys |= set(re.findall(r"['\"](\w+)['\"]\s*:", literal.group(1)))
    return keys


def test_every_key_of_the_answer_is_a_field_of_the_type():
    fields = {item.name for item in dataclasses.fields(_accessor().AlgorithmRun)}
    keys = _keys_of_the_answer()
    assert {"algorithm", "layers", "measures", "warnings", "trace_id", "output_discrepancies"} <= keys, keys
    assert keys <= fields, sorted(keys - fields)


def test_a_run_that_measured_is_built_with_what_it_says():
    run = _accessor().AlgorithmRun(
        algorithm="native:extractbyexpression", name="Extract by expression", layers=[],
        measures={"unit": "metres", "ellipsoid": "EPSG:7019", "reprojected": []}, warnings=["a distance in degrees"])
    assert run.measures["unit"] == "metres" and run.warnings == ["a distance in degrees"]
    assert _accessor().AlgorithmRun(algorithm="native:buffer").measures == {}
