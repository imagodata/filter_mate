"""Declarative Processing dependencies of a skill."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}\Z")
_VERSION = re.compile(r"\d{1,2}\.\d{1,2}(?:\.\d{1,2})?\Z")


@dataclass(frozen=True)
class Resource:
    capability: str
    algorithms: tuple = ()
    providers: tuple = ()
    plugins: tuple = ()
    qgis_min: str = ""
    qgis_max: str = ""
    documentation: str = ""


def version_code(text):
    if not isinstance(text, str) or not _VERSION.fullmatch(text):
        raise ValueError("use a QGIS version such as 3.44 or 3.44.15")
    numbers = [int(value) for value in text.split(".")]
    major, minor = numbers[:2]
    return major * 10000 + minor * 100 + (numbers[2] if len(numbers) == 3 else 0)


def compatible(version, minimum="", maximum=""):
    return (not minimum or version >= version_code(minimum)) and (
        not maximum or version <= version_code(maximum) + (99 if maximum.count(".") == 1 else 0))


def parse(text):
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("requirements.json is not valid JSON") from None
    if (not isinstance(payload, dict) or set(payload) != {"version", "resources"}
            or type(payload["version"]) is not int or payload["version"] != 1
            or not isinstance(payload["resources"], list) or not 1 <= len(payload["resources"]) <= 12):
        raise ValueError("requirements.json needs version 1 and between one and twelve resources")
    known = set(Resource.__dataclass_fields__)
    results = []
    for row in payload["resources"]:
        if not isinstance(row, dict) or set(row) - known:
            raise ValueError("a resource has unknown fields")
        name = row.get("capability")
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(char) < 32 for char in name):
            raise ValueError("a resource needs a short single-line capability name")
        ids = {}
        for key in ("algorithms", "providers", "plugins"):
            values = row.get(key, [])
            if not isinstance(values, list) or len(values) > 8 or not all(isinstance(item, str) and _ID.fullmatch(item) for item in values):
                raise ValueError("a resource allows up to eight identifiers per kind")
            ids[key] = tuple(dict.fromkeys(values))
        minimum, maximum = row.get("qgis_min", ""), row.get("qgis_max", "")
        for version in (minimum, maximum):
            if version != "":
                version_code(version)
        if minimum and maximum and not compatible(version_code(minimum), maximum=maximum):
            raise ValueError("the resource has inverted QGIS version bounds")
        doc = row.get("documentation", "")
        if doc != "":
            try:
                parts = urlsplit(doc) if isinstance(doc, str) else None
                valid = parts and parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
            except ValueError:
                valid = False
            if not valid or len(doc) > 350 or any(ord(char) < 33 for char in doc):
                raise ValueError("resource documentation needs a public HTTPS link")
        results.append(Resource(name.strip(), **ids, qgis_min=minimum, qgis_max=maximum, documentation=doc))
    return tuple(results)


def shown(resources):
    return json.dumps({"version": 1, "resources": [asdict(resource) for resource in resources]}, ensure_ascii=False,
                      indent=2)
