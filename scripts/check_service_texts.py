#!/usr/bin/env python3
"""Whether FilterMate Cloud, as it runs now, holds the texts the plugin about to be published names.

The published plugin names the texts of its agent (scripts/served_stubs.py), and the service answers 422
``agent_text_unknown`` to a request that names one it does not hold. ``prepare_plugin_zip.sh --cloud --served`` checks the
file of the texts; this checks that the file is the one in service:

    python3 scripts/check_service_texts.py --served ../filtermate-cloud/filtermate_cloud/agent_texts.json

It reads the public document of the service (``/.well-known/filtermate-agent``) and sends nothing. Exit status: 0 when
both have the same version of the texts, 1 otherwise, also when the service does not answer.
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import served_stubs  # noqa: E402

DISCOVERY = "/.well-known/filtermate-agent"


def service_url() -> str:
    """The address the plugin has for the service."""
    served_stubs._import_agent(served_stubs.ROOT)  # the package, without QGIS
    return importlib.import_module("agent.cloud_session").DEFAULT_URL


def in_service(url: str) -> str:
    """The version of the texts the service says it holds."""
    if not url.startswith("https://"):
        raise ValueError("the service is read over https only")
    with urllib.request.urlopen(url + DISCOVERY, timeout=20) as answer:  # nosec B310 - https, checked above
        return str(json.load(answer).get("agent_texts") or "")


def problem(served: str, running: str) -> str:
    """Why the plugin cannot be published yet, "" when it can."""
    if not served:
        return "the file of the texts has no version: export it again (scripts/export_agent_texts.py --merge)"
    if served != running:
        return (f"the service holds the texts {running or 'of no version'}, this plugin was checked against {served}: "
                "deploy the texts first, or take the file of the version in service")
    return ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--served", required=True, type=Path, help="the agent_texts.json the zip was built with")
    args = parser.parse_args(argv)
    try:
        served = str(json.loads(args.served.read_text(encoding="utf-8")).get("version") or "")
        found = problem(served, in_service(service_url()))
    except (OSError, ValueError) as exc:
        found = f"not checked: {exc}"
    print(f"NOT READY: {found}" if found else f"FilterMate Cloud holds the texts of this plugin ({served})")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
