#!/usr/bin/env python3
"""Export and compare the Processing inventory of a QGIS installation."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

SIGNATURES = (
    "native:serviceareafrompoint", "native:serviceareafromlayer", "native:buffer", "native:centroids",
)


def _read_cli(executable, *args):
    completed = subprocess.run([executable, "--json", *args], check=True, text=True, stdout=subprocess.PIPE)
    return json.loads(completed.stdout)


def capture(executable):
    overview = _read_cli(executable, "list")
    algorithms = {algorithm_id: {"provider": provider_id, "name": item.get("name", algorithm_id),
                                 "deprecated": item.get("deprecated", False)}
                  for provider_id, provider in overview["providers"].items()
                  for algorithm_id, item in provider["algorithms"].items()}
    signatures = {}
    for algorithm_id in SIGNATURES:
        if algorithm_id not in algorithms:
            continue
        detail = _read_cli(executable, "help", algorithm_id)
        signatures[algorithm_id] = {
            "parameters": {key: {k: item[k] for k in ("type", "is_optional", "is_hidden", "available_options")
                                  if k in item}
                           for key, item in detail.get("parameters", {}).items()},
            "outputs": {key: item.get("type") for key, item in detail.get("outputs", {}).items()},
        }
    return {"qgis_version": overview["qgis_version"], "algorithms": algorithms, "signatures": signatures}


def compare(before, after):
    old, new = before["algorithms"], after["algorithms"]
    old_signatures, new_signatures = before["signatures"], after["signatures"]
    return {"versions": [before["qgis_version"], after["qgis_version"]],
            "added": sorted(new.keys() - old.keys()),
            "removed": sorted(old.keys() - new.keys()),
            "signature_changes": {
                name: {"before": old_signatures.get(name), "after": new_signatures.get(name)}
                for name in sorted(old_signatures.keys() | new_signatures.keys())
                if old_signatures.get(name) != new_signatures.get(name)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="action", required=True)
    export = operations.add_parser("capture")
    export.add_argument("--qgis-process", default="qgis_process")
    delta = operations.add_parser("compare")
    delta.add_argument("before", type=Path)
    delta.add_argument("after", type=Path)
    args = parser.parse_args()
    value = (capture(args.qgis_process) if args.action == "capture" else
             compare(json.loads(args.before.read_text(encoding="utf-8")),
                     json.loads(args.after.read_text(encoding="utf-8"))))
    print(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
