# -*- coding: utf-8 -*-
"""The web sites the agent may send an address to in Auto without asking (core/agent/permissions.py). Plain Python.

A site is the host of an address. Known to a conversation: that of a source the user ticked, of a layer already in the
project, or one the user agreed to. Only what the tool itself reads is told apart here: an address it refuses (user in
it, another port, a name that is not plain ASCII, an address of the local network) is no site, and nothing leaves.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlsplit

from .open_data import source_problem

# The providers whose source names the server it reads in a ``url`` parameter.
_URL_PROVIDERS = frozenset({"wms", "wcs", "wfs", "oapif", "arcgisfeatureserver", "arcgismapserver", "vectortile",
                            "xyzvectortiles", "mbtilesvectortiles", "cesiumtiles"})
# Those whose source is the address itself, behind the virtual file systems of GDAL or not.
_PATH_PROVIDERS = frozenset({"ogr", "gdal", "copc", "ept", "pdal"}) | _URL_PROVIDERS
_VSI = re.compile(r"^(?:/vsi[a-z0-9_]+/)+")
# One ``key=value`` of a data source address of QGIS, a quoted value taken whole: what it holds is no key of its own.
_PAIR = re.compile(r"(?:^|\s)([\w.:-]+)=('(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|[^\s'\"]*)")


def host_of(address: str) -> str:
    """The host of an http or https address, "" for anything else."""
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        return ""
    return host.rstrip(".") if parts.scheme in ("http", "https") else ""


def site_of(source) -> str:
    """The site ``add_layer`` would send ``source`` to; "" for a file, and for an address the tool refuses."""
    if not isinstance(source, str) or not source.lower().startswith("https://") or source_problem(source, True):
        return ""
    return host_of(source)


def layer_address(provider: str, source: str) -> str:
    """The web address a layer is read from, "" when it is read from none.

    Only the place where a source names its server is read: an address inside another one (a parameter of a query, the
    text of a filter) is no server of the layer.
    """
    provider, source = str(provider or "").lower(), str(source or "")
    path = _VSI.sub("", source)
    if provider in _PATH_PROVIDERS and path.lower().startswith(("https://", "http://")):
        return path.split("|", 1)[0]
    if provider not in _URL_PROVIDERS:
        return ""
    if re.match(r"[\w.:-]+=[^\s'\"&]*(&|$)", source):  # the form of the web maps: key=value&key=value, encoded
        return next((value for key, value in parse_qsl(source) if key == "url"), "")
    for match in _PAIR.finditer(source):
        key, value = match.group(1), match.group(2)
        if key == "sql":  # the filter of the layer comes last: its words are not the address
            break
        if key == "url":
            return value[1:-1] if value[:1] in ("'", '"') else value
    return ""


def sites_of_layers(layers: Iterable[Tuple[str, str, Optional[str]]]) -> Set[str]:
    """The sites of ``layers``, each ``(provider, source, served)``; ``served``: the address a file copied from the web
    came from, "" or None when it came from none."""
    found = set()
    for provider, source, served in layers:
        found.update((host_of(layer_address(provider, source)), host_of(served or "")))
    found.discard("")
    return found
