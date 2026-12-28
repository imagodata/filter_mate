# -*- coding: utf-8 -*-
"""Single source of truth for ``QgsMapLayer`` → portable signature.

Replaces three near-identical implementations that used to live in
``favorites_controller._layer_signature_for``,
``favorites_manager._backfill_remote_layer_signatures`` and
``favorites_service._resolve_signature_to_layer_id`` — every fix to the
provider parsing rules had to be applied three times. Centralising it
here means the logic can evolve in one place and the
:class:`LayerSignatureIndex` can build a project-wide map once per
operation instead of each caller re-walking ``QgsProject``.

A *signature* is a portable, project-independent string identifier of
the form ``"<provider>::<resource>"`` that survives moving a favorite
between projects whose ``QgsMapLayer`` UUIDs differ. The provider
parsing rules are:

* ``postgres`` → ``"postgres::<schema>.<table>"``
* ``spatialite`` → ``"spatialite::<table>"``
* ``ogr`` (GPKG with ``layername=``) → ``"ogr::<layername>"``
* ``ogr`` (file-based) → ``"ogr::<basename-without-extension>"``
* anything else → ``"<provider-or-unknown>::<layer.name()>"``
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

try:
    from ...filtermate_core.domain.layer_facts import provider_key_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import provider_key_of

logger = logging.getLogger(__name__)


def _holds_a_connection(source: str) -> bool:
    """Whether an OGR source is a connection string (``MySQL:db,password=...``, ``PG:...``) or an address: it may hold a
    user, a password or a key, and the signature goes into favorites, which are exported and shared."""
    head = source.split('|', 1)[0]
    prefix, colon, _rest = head.partition(':')
    if colon and len(prefix) > 1 and prefix.isalnum() and not head.startswith('/'):  # not a Windows drive
        return True
    tail = head.replace('\\', '/').rsplit('/', 1)[-1]
    return '://' in head or any(mark in tail for mark in ('=', '?', '&', '@', ';'))


class LayerSignature:
    """Stateless ``QgsMapLayer`` → signature compute. The only place that
    parses provider-specific URI conventions; both forward (layer →
    signature) and inverse (signature → layer) flows funnel through it.
    """

    @staticmethod
    def compute(layer: Any, legacy: bool = False) -> str:
        """Return the portable signature for ``layer``.

        Never raises. Falls back to ``"<provider>::<layer.name()>"`` (or
        ``"unknown::?"`` as last resort) when URI parsing fails — the
        caller can still use the value as a dict key, it just won't
        resolve across projects.

        ``legacy``: the signature as written before 2026-12-28, which for an OGR connection string held the string;
        read only, so that a favorite saved then still finds its layer.
        """
        try:
            provider = provider_key_of(layer) if hasattr(layer, 'providerType') else ''
        except (RuntimeError, AttributeError):
            provider = ''

        try:
            from qgis.core import QgsDataSourceUri
            if provider == 'postgres':
                uri = QgsDataSourceUri(layer.source())
                schema = uri.schema() or 'public'
                table = uri.table() or ''
                if table:
                    return f"postgres::{schema}.{table}"
            elif provider == 'spatialite':
                uri = QgsDataSourceUri(layer.source())
                table = uri.table() or ''
                if table:
                    return f"spatialite::{table}"
            elif provider == 'ogr':
                src = layer.source() or ''
                if '|layername=' in src:
                    tail = src.split('|layername=', 1)[1]
                    layername = tail.split('|', 1)[0]
                    return f"ogr::{layername}"
                base = os.path.basename(src.split('|', 1)[0])
                if base and (legacy or not _holds_a_connection(src)):
                    stem, _ = os.path.splitext(base)
                    return f"ogr::{stem}"
        except Exception:  # nosec B110 - fall back to generic provider::name signature below
            pass

        try:
            return f"{provider or 'unknown'}::{layer.name()}"
        except (RuntimeError, AttributeError):
            return f"{provider or 'unknown'}::?"


class LayerSignatureIndex:
    """Project-wide signature lookup, built once per operation.

    Walks ``QgsProject.instance().mapLayers()`` at construction time and
    caches both forward (id/name → signature) and inverse (signature →
    id) maps. Callers that resolve many signatures in one pass (import,
    backfill, restore) avoid re-enumerating the project for each entry.

    Outside QGIS (e.g. headless tests) the index is constructible but
    empty — every ``resolve`` returns ``None`` and consumers degrade to
    legacy / signature-less behaviour, matching the previous fallbacks.
    """

    def __init__(self, qgs_project: Any = None) -> None:
        """Build the project-wide signature index.

        Args:
            qgs_project: A QGIS project handle exposing ``mapLayers()``.
                Pass ``QgsProject.instance()`` from any service / adapter
                layer that has access to QGIS. Pass ``None`` (default) to
                construct an empty index — useful in headless tests and in
                domain callers that legitimately have no project to walk.

        A2 hardening (audit 2026-04-29): the previous version fell back to
        ``QgsProject.instance()`` here when ``qgs_project`` was None,
        smuggling a hard dependency on QGIS into the pure-domain module.
        Resolution failed silently outside QGIS but the import lived in
        the domain. Now the caller decides: explicit ``None`` ⇒ empty
        index, no implicit project lookup.
        """
        self._id_to_signature: Dict[str, str] = {}
        self._signature_to_id: Dict[str, str] = {}
        self._name_to_signature: Dict[str, str] = {}

        if qgs_project is None:
            return

        try:
            layers = qgs_project.mapLayers()
        except (RuntimeError, AttributeError):
            return

        older = []
        for lid, layer in layers.items():
            try:
                signature = LayerSignature.compute(layer)
                self._id_to_signature[lid] = signature
                self._signature_to_id.setdefault(signature, lid)
                older.append((LayerSignature.compute(layer, legacy=True), lid))
                try:
                    self._name_to_signature.setdefault(layer.name(), signature)
                except (RuntimeError, AttributeError):
                    pass
            except (RuntimeError, AttributeError):
                continue
        for signature, lid in older:  # after the signatures of today: they win
            self._signature_to_id.setdefault(signature, lid)

    def resolve(self, signature: Optional[str]) -> Optional[str]:
        """Return the layer id matching ``signature`` in this project, or
        ``None`` if the signature is empty/unknown. First match wins —
        signatures should be unique within a project, but if the same
        ``schema.table`` is loaded twice we still pick deterministically.
        """
        if not signature:
            return None
        return self._signature_to_id.get(signature)

    def signature_for_id(self, lid: Optional[str]) -> Optional[str]:
        """Inverse lookup, used by ``RemoteLayersNormalizer.backfill``."""
        if not lid:
            return None
        return self._id_to_signature.get(lid)

    def signature_for_name(self, name: Optional[str]) -> Optional[str]:
        """Best-effort name lookup for legacy entries that only stored
        ``layer.name()``. Ambiguous (two layers with the same name return
        only the first) — kept for backfill of pre-signature payloads,
        not for new code.
        """
        if not name:
            return None
        return self._name_to_signature.get(name)

    @property
    def id_to_signature(self) -> Dict[str, str]:
        return self._id_to_signature

    @property
    def name_to_signature(self) -> Dict[str, str]:
        return self._name_to_signature
