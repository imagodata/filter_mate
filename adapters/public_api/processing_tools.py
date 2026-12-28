# -*- coding: utf-8 -*-
"""Processing for the agent: find an algorithm, read its parameters, run it on the layers of the project.

Main thread only, plain dicts out. What may run is decided by ``core/agent/processing_policy.py``. Output layers
are files of the project's store, in the temporary folder of QGIS, whatever the provider: undoing the turn of the chat
removes them and redoing it opens the file again, until the project closes. An algorithm that can run in the background does, while the event loop turns
and the user can press Stop; one that cannot (``FlagNoThreading``) holds QGIS until it ends.
"""
from __future__ import annotations

import logging
import math
import os
import platform
import re
import shutil
import tempfile
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

from ...core.agent.processing_policy import (
    COMMAND_PARAMETERS, FILE_DESTINATIONS, GIVEN_TYPES, INTERPOLATION_TYPES, LAYER_DESTINATIONS, LAYER_INPUTS,
    MEMORY_PROVIDERS, MULTI_LAYER_INPUTS, PLAIN_TYPES, REQUIRED_LAYER_DESTINATION_NOTE, ZONAL_STATISTICS,
    enum_parameter_details, forced_values, layer_destination_choice, layer_destination_problem, matches, named_layer_destinations,
    outside_value_problem, refusal, restore_enum_parameters, runs_outside, unknown_parameter_problem, zonal_raster_problem,
)
from ...core.agent.sql_guard import processing_expression_problem
try:
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
from . import map_coherence, measures
from .operations import _RUNNING, busy_reason, layer_kind, resolve_layer

logger = logging.getLogger('FilterMate.Processing')

MAX_FOUND = 50
MAX_SUMMARY_CHARS = 200
MAX_HELP_CHARS = 1500
MAX_TEXT_CHARS = 2000
MAX_MESSAGES = 10
MAX_OPTIONS = 60
RUNNING_LABEL = 'a Processing algorithm'
_NUMBER = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
_CRS_SUFFIX = r'(?:\s*\[[A-Za-z]+:[A-Za-z0-9_.]+\])?'
_EXTENT = re.compile(rf'^\s*{_NUMBER}\s*,\s*{_NUMBER}\s*,\s*{_NUMBER}\s*,\s*{_NUMBER}{_CRS_SUFFIX}\s*$')
_POINT = re.compile(rf'^\s*{_NUMBER}\s*,\s*{_NUMBER}{_CRS_SUFFIX}\s*$')
_AUTHID = re.compile(r'^[A-Za-z]+:[A-Za-z0-9_.]+$')
_INTEGER = re.compile(r'^\s*-?\d+\s*$')
_ROW, _FIELD = '::|::', '::~::'  # how QGIS splits the inputs of an interpolation
# What FilterMate writes itself from what the model gave (the id of a layer of the project, numbers checked by a
# pattern, an authority id): safe for a program outside QGIS as it is. Every other value is checked there.
_REWRITTEN_KINDS = LAYER_INPUTS | MULTI_LAYER_INPUTS | INTERPOLATION_TYPES | frozenset({'extent', 'point', 'crs'})
# The model inputs and the outputs of an earlier step that a step outside QGIS may read as a plain value: checked
# when the model runs (an input), or a number or a flag by their type (an output).
_OUTSIDE_INPUT_KINDS = PLAIN_TYPES | frozenset({'enum', 'expression'})
_OUTSIDE_OUTPUT_KINDS = frozenset({'outputNumber', 'outputBoolean'})
_MAX_MODEL_DEPTH = 12
_PLAIN_VALUES = (str, int, float, bool, list, tuple)
_TAGS = re.compile(r'<[^>]+>')


# --- the registry ----------------------------------------------------------------------------------------------

def _registry():
    from qgis.core import QgsApplication
    return QgsApplication.processingRegistry()


def _flag(scope: str, new: str, old: str):
    """A flag of Qgis (3.36 and later) or of the old class enum (3.22 - 3.34)."""
    from qgis.core import Qgis
    found = getattr(getattr(Qgis, scope, None), new, None)
    if found is not None:
        return found
    from qgis.core import QgsProcessingAlgorithm, QgsProcessingParameterDefinition
    owner = QgsProcessingAlgorithm if scope == 'ProcessingAlgorithmFlag' else QgsProcessingParameterDefinition
    return getattr(getattr(owner, 'Flag', owner), old)


def _has(flags, flag) -> bool:
    try:
        return bool(flags & flag)
    except TypeError:
        return bool(int(flags) & int(flag))


def _optional(parameter) -> bool:
    return _has(parameter.flags(), _flag('ProcessingParameterFlag', 'Optional', 'FlagOptional'))


def _hidden(parameter) -> bool:
    return _has(parameter.flags(), _flag('ProcessingParameterFlag', 'Hidden', 'FlagHidden'))


def _described(algorithm) -> List[Tuple[str, str, bool]]:
    return [(item.name(), item.type(), _optional(item)) for item in algorithm.parameterDefinitions()]


def _is_model(algorithm) -> bool:
    return callable(getattr(algorithm, 'childAlgorithms', None))


def _children(algorithm):
    return {key: child for key, child in algorithm.childAlgorithms().items() if child.isActive()}


def _child_algorithm(child):
    return child.algorithm() or _registry().algorithmById(child.algorithmId())


def _model_source_kind(source, name):
    from qgis.core import Qgis, QgsProcessingModelChildParameterSource
    scope = getattr(Qgis, 'ProcessingModelChildParameterSource', QgsProcessingModelChildParameterSource)
    return source.source() == getattr(scope, name)


def _runs_outside(algorithm, ancestors=()) -> bool:
    """Whether a value given to the algorithm may reach a program outside QGIS: by its provider, or for a model by
    any of its steps. What cannot be told (no provider, a step that is missing, models nested too deep) counts as
    outside: the strict rule."""
    if _is_model(algorithm):
        if algorithm.id() in ancestors or len(ancestors) >= _MAX_MODEL_DEPTH:
            return True
        for child in _children(algorithm).values():
            resolved = _child_algorithm(child)
            if resolved is None or _runs_outside(resolved, ancestors + (algorithm.id(),)):
                return True
        return False
    provider = getattr(algorithm, 'provider', None)
    provider = provider() if callable(provider) else None
    return provider is None or runs_outside(provider.id())


def _registration_flags(algorithm):
    flags = algorithm.flags()
    deprecated = _has(flags, _flag('ProcessingAlgorithmFlag', 'Deprecated', 'FlagDeprecated'))
    hidden = _has(flags, _flag('ProcessingAlgorithmFlag', 'HideFromToolbox', 'FlagHideFromToolbox'))
    return deprecated, hidden


def _registration_problem(algorithm, deprecated, hidden) -> str:
    provider = algorithm.provider()
    if provider is not None and not provider.isActive():
        return f"provider '{provider.id()}' is not active in this QGIS"
    if hidden:
        return 'it is not offered in the Processing toolbox'
    return refusal(algorithm.id(), provider.id() if provider is not None else '', _described(algorithm), deprecated)


def _why_not(algorithm, ancestors=()) -> str:
    """Why the agent cannot run the algorithm; empty when it is available."""
    reason = _registration_problem(algorithm, *_registration_flags(algorithm))
    if reason:
        return reason
    provider = algorithm.provider()
    if provider is not None and provider.id() == 'sagang':
        reason = _saga_problem()
        if reason:
            return reason
    if _is_model(algorithm):
        if algorithm.id() in ancestors or len(ancestors) >= _MAX_MODEL_DEPTH:
            return 'its model dependencies contain a cycle or are nested too deeply'
        for key, child in _children(algorithm).items():
            resolved = _child_algorithm(child)
            if resolved is None:
                return f"step '{key}' needs missing algorithm '{child.algorithmId()}'"
            reason = _why_not(resolved, ancestors + (algorithm.id(),))
            if not reason:
                reason = _model_sources_problem(child, resolved, algorithm)
            if reason:
                return f"step '{key}' ({child.algorithmId()}): {reason}"
    can_execute = getattr(algorithm, 'canExecute', None)
    if callable(can_execute):
        available = can_execute()
        if isinstance(available, tuple) and not available[0]:
            return str(available[1]) or 'its dependencies are not available'
        if available is False:
            return 'its dependencies are not available'
    return ''


def _saga_problem():
    """Check the SAGA Next Gen runtime without running its executable."""
    from sys import modules

    from processing.core.ProcessingConfig import ProcessingConfig
    from qgis.core import QgsProcessingUtils

    utils = modules.get('processing_saga_nextgen.processing.utils')
    folder = ProcessingConfig.getSetting('SAGA_FOLDER')
    if not folder or not os.path.isdir(folder):
        # Use the loaded provider's platform defaults when they are available.
        folder = utils.SagaUtils.findSagaFolder() if utils is not None else None
    binary = 'saga_cmd.exe' if os.name == 'nt' else 'saga_cmd'
    if not shutil.which(os.path.join(folder, binary) if folder else binary):
        return 'SAGA Next Gen needs the saga_cmd executable in PATH or in the SAGA folder in Processing settings'
    # SAGA Next Gen 1.3.1 can register and then fail if this API is absent when it builds its batch file.
    helper = getattr(getattr(utils, 'userFolder', None), '__code__', None)
    if helper and {'QgsProcessingUtils', 'userFolder'}.issubset(helper.co_names) \
            and not hasattr(QgsProcessingUtils, 'userFolder'):
        return 'this SAGA Next Gen build requires QgsProcessingUtils.userFolder, which this QGIS does not provide'
    return ''


def _model_sources_problem(child, algorithm, model):
    definitions = {item.name(): item for item in algorithm.parameterDefinitions()}
    checked = LAYER_INPUTS | MULTI_LAYER_INPUTS | INTERPOLATION_TYPES | {'extent', 'point', 'crs', 'expression'}
    variables = {'@' + item.name() for item in model.parameterDefinitions()}
    outside = _runs_outside(algorithm)  # this step hands its values to a program outside QGIS
    for name, sources in child.parameterSources().items():
        definition = definitions.get(name)
        if definition is None:
            return f"unknown parameter '{name}'"
        kind = definition.type()
        if kind in LAYER_DESTINATIONS | FILE_DESTINATIONS or name in forced_values(algorithm.id()):
            continue  # all destinations and forced values are replaced before running the model
        for source in sources:
            if _model_source_kind(source, 'StaticValue'):
                value = source.staticValue()
                if value in (None, '', []):
                    continue
                if name.upper() in COMMAND_PARAMETERS:
                    return f"'{name}' contains extra command-line options or SQL"
                if outside and isinstance(value, _PLAIN_VALUES) and value == definition.defaultValue():
                    continue  # the provider's own default, written in the model as it is
                try:
                    _value(definition, value, outside)
                except ValueError as exc:
                    return str(exc)
            elif _model_source_kind(source, 'Expression') or _model_source_kind(source, 'ExpressionText'):
                if kind in checked or name.upper() in COMMAND_PARAMETERS:
                    return f"'{name}' must be wired to a model input or a child output"
                if outside:  # computed when the model runs: nothing here can read what the program would be given
                    return (f"'{name}' is computed by an expression, and this step runs outside QGIS: give it a fixed "
                            "simple value or wire it to a model input")
                expression = source.expression() if _model_source_kind(source, 'Expression') else source.expressionText()
                expressions = ([expression] if _model_source_kind(source, 'Expression') else
                               re.findall(r'\[%\s*(.*?)\s*%\]', expression, re.DOTALL))
                problem = next((why for part in expressions
                                if (why := processing_expression_problem(part, variables=variables))), '')
                if problem:
                    return f"'{name}': {problem}"
            elif _model_source_kind(source, 'ModelParameter') and kind in checked:
                parent = model.parameterDefinition(source.parameterName())
                compatible = LAYER_INPUTS if kind in LAYER_INPUTS else {kind}
                if parent is None or parent.type() not in compatible:
                    return f"'{name}' must be connected to a model input of the same checked type"
            elif _model_source_kind(source, 'ChildOutput') and kind in checked:
                parent = model.childAlgorithms().get(source.outputChildId())
                parent_algorithm = _child_algorithm(parent) if parent is not None else None
                output = parent_algorithm.outputDefinition(source.outputName()) if parent_algorithm is not None else None
                layer_outputs = {'outputVector', 'outputRaster', 'outputLayer', 'outputPointCloud', 'outputMesh'}
                compatible = layer_outputs if kind in LAYER_INPUTS else {'outputMultilayers'} if kind in MULTI_LAYER_INPUTS else set()
                if output is None or output.type() not in compatible:
                    return f"'{name}' cannot take that child output as a checked parameter"
            elif kind not in GIVEN_TYPES or name.upper() in COMMAND_PARAMETERS:
                return f"'{name}' ({kind}) cannot be supplied by a model"
            elif outside:
                reason = _outside_wiring_problem(source, name, model)
                if reason:
                    return reason
    return ''


def _outside_wiring_problem(source, name, model) -> str:
    """Why a plain parameter of a step that runs outside QGIS cannot read this model input or this output of an
    earlier step; '' when it can. An input is checked when the model runs (``_parameters``), so it must be of a
    type checked there; an output is computed by another step, and only a number or a flag is safe by its type."""
    if _model_source_kind(source, 'ModelParameter'):
        parent = model.parameterDefinition(source.parameterName())
        if parent is None or parent.type() not in _OUTSIDE_INPUT_KINDS:
            return f"'{name}' of a step that runs outside QGIS must be wired to a model input that is a plain value"
        return ''
    if _model_source_kind(source, 'ChildOutput'):
        parent = model.childAlgorithms().get(source.outputChildId())
        parent_algorithm = _child_algorithm(parent) if parent is not None else None
        output = parent_algorithm.outputDefinition(source.outputName()) if parent_algorithm is not None else None
        if output is None or output.type() not in _OUTSIDE_OUTPUT_KINDS:
            return (f"'{name}' of a step that runs outside QGIS cannot read a text computed by another step: only a "
                    "number or a flag")
        return ''
    return f"'{name}' of a step that runs outside QGIS takes a fixed simple value or a model input"


def _needs_disk(algorithm) -> bool:
    if _is_model(algorithm):
        return any(_needs_disk(_child_algorithm(child)) for child in _children(algorithm).values())
    provider = algorithm.provider()
    kinds = {item.type() for item in algorithm.parameterDefinitions()}
    if 'pointCloudDestination' in kinds or provider is None:
        return True
    if provider.id() in MEMORY_PROVIDERS:
        return False
    non_file = getattr(provider, 'supportsNonFileBasedOutput', None)
    # The provider flag covers vector sinks. Foreign raster writers still need a shared filesystem path.
    return 'rasterDestination' in kinds or not (callable(non_file) and non_file())


def _identity(algorithm):
    provider = algorithm.provider()
    return {'provider': provider.id() if provider is not None else '',
            'provider_name': provider.name() if provider is not None else '',
            'is_model': _is_model(algorithm), 'requires_disk': _needs_disk(algorithm)}


def _plain(text: str, size: int) -> str:
    text = ' '.join(_TAGS.sub(' ', text or '').split())
    return text if len(text) <= size else text[:size] + '…'


def _algorithm(algorithm_id: str):
    """The algorithm a model may run.

    Raises:
        ValueError: Unknown, or refused (the reason says why).
    """
    algorithm = _registry().algorithmById(str(algorithm_id or ''))
    if algorithm is None:
        raise ValueError(f"no Processing algorithm {algorithm_id!r}: find_algorithms gives the ids")
    reason = _why_not(algorithm)
    if reason:
        raise ValueError(f"'{algorithm.id()}' cannot be run by the agent: {reason}")
    return algorithm


def find_algorithms(query: str, limit: int = 20) -> Dict[str, Any]:
    """The algorithms a model may run whose id, name, group or tags hold every word of ``query``."""
    limit = max(1, min(int(limit), MAX_FOUND))
    found: List[Dict[str, Any]] = []
    total = 0
    for algorithm in sorted(_registry().algorithms(), key=lambda item: item.id()):
        provider = algorithm.provider()
        if not matches(query, [algorithm.id(), algorithm.displayName(), algorithm.group(), ' '.join(algorithm.tags()),
                               provider.name() if provider is not None else '', 'model modèle' if _is_model(algorithm) else '']):
            continue
        if _why_not(algorithm):
            continue
        total += 1
        if len(found) < limit:
            summary = algorithm.shortDescription() or algorithm.shortHelpString()
            found.append({'id': algorithm.id(), 'name': algorithm.displayName(), 'group': algorithm.group(),
                          'summary': _plain(summary, MAX_SUMMARY_CHARS), **_identity(algorithm)})
    answer: Dict[str, Any] = {'query': query, 'algorithms': found, 'total': total}
    if not _registry().algorithms():
        answer['note'] = 'Processing is not available in this QGIS (the Processing plugin may be turned off).'
    elif total > limit:
        answer['note'] = 'More algorithms match: add a word to the query.'
    return answer


def python_plugin_registry():
    """Python packages listed and loaded in the current QGIS session."""
    from qgis.utils import active_plugins, available_plugins

    loaded = set(active_plugins)
    return loaded | set(available_plugins), loaded


def diagnose_processing(algorithm_id: str = '', plugin_id: str = '') -> Dict[str, Any]:
    """Inspect the Processing registry and known Python plugins in this QGIS session."""
    from qgis.core import Qgis
    from qgis.utils import pluginMetadata

    from .processing_catalogue import catalogue

    index = catalogue()
    registered, algorithm_count = index.overview()
    known, loaded = python_plugin_registry()
    answer: Dict[str, Any] = {
        'qgis_version': Qgis.QGIS_VERSION, 'python_version': platform.python_version(),
        'platform': platform.system(),
        'providers': registered[:MAX_FOUND], 'provider_count': len(registered),
        'algorithm_count': algorithm_count,
        'python_plugins': [{'id': key, 'loaded': key in loaded} for key in sorted(known)[:MAX_FOUND]],
        'python_plugin_count': len(known),
    }
    if plugin_id:
        plugin = {'id': plugin_id, 'listed': plugin_id in known, 'loaded': plugin_id in loaded}
        if plugin_id in known:
            for key, field in (('name', 'name'), ('version', 'version'), ('qgisMinimumVersion', 'qgis_min'),
                               ('qgisMaximumVersion', 'qgis_max'), ('plugin_dependencies', 'plugin_dependencies')):
                value = pluginMetadata(plugin_id, key)
                if value and value != '__error__':
                    plugin[field] = _plain(value, MAX_SUMMARY_CHARS)
            if str(pluginMetadata(plugin_id, 'hasProcessingProvider')).lower() in {'true', 'yes', '1'}:
                plugin['declares_processing_provider'] = True
        answer['plugin'] = plugin
    if algorithm_id:
        row = index.detail(algorithm_id)
        answer['algorithm'] = {key: row[key] for key in ('id', 'status', 'reason', 'provider_registered')
                               if key in row and (key != 'reason' or row[key])}
    return answer


# --- reading the parameters --------------------------------------------------------------------------------------

def _json(value: Any) -> Any:
    """A default value or a result as JSON; None for what has no plain form."""
    if value is None or isinstance(value, bool) or isinstance(value, int) or isinstance(value, str):
        return value[:MAX_TEXT_CHARS] if isinstance(value, str) else value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        return [_json(item) for item in list(value)[:MAX_OPTIONS]]
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in list(value.items())[:MAX_OPTIONS]}
    is_null = getattr(value, 'isNull', None)
    if callable(is_null):
        try:
            if is_null():
                return None
        except TypeError:
            pass
    return None


def _parameter(definition) -> Dict[str, Any]:
    kind = definition.type()
    row: Dict[str, Any] = {'name': definition.name(), 'type': kind, 'description': definition.description(),
                           'optional': _optional(definition)}
    if kind in LAYER_DESTINATIONS:
        row['destination'] = ('FilterMate chooses its storage. Pass false to skip this optional layer.'
                              if row['optional'] else REQUIRED_LAYER_DESTINATION_NOTE)
        row['created_by_default'] = bool(definition.createByDefault())
        return row
    default = _json(definition.defaultValue())
    if default not in (None, '', []):
        row['default'] = default
    options = getattr(definition, 'options', None)
    if kind == 'enum' and callable(options):
        labels = list(options())
        row.update(enum_parameter_details(labels[:MAX_OPTIONS], bool(definition.allowMultiple())))
        if len(labels) > MAX_OPTIONS:
            row['options_truncated'] = True
    for name, key in (('parentLayerParameterName', 'parent'), ('allowMultiple', 'multiple')):
        getter = getattr(definition, name, None)
        if callable(getter) and key not in row:
            value = getter()
            if value:
                row[key] = value
    for name in ('minimum', 'maximum'):
        getter = getattr(definition, name, None)
        if callable(getter):
            value = getter()
            if isinstance(value, (int, float)) and math.isfinite(value) and abs(value) < 1e15:
                row[name] = value
    if kind in ('source', 'vector'):
        row['value'] = 'a layer of the project (name or id); {"layer": ..., "selected_only": true} for its selection' \
            if kind == 'source' else 'a layer of the project (name or id)'
    elif kind in LAYER_INPUTS:
        row['value'] = 'a layer of the project (name or id)'
    elif kind in MULTI_LAYER_INPUTS:
        row['value'] = 'a list of layers of the project'
    elif kind == 'extent':
        row['value'] = ('[xmin, ymin, xmax, ymax] in the project CRS, "xmin,xmax,ymin,ymax [EPSG:2154]" (note the '
                        'order of the text), or a layer of the project')
    elif kind == 'point':
        row['value'] = '"x,y [EPSG:2154]" or {"x": number, "y": number, "crs": "EPSG:2154"}'
    elif kind == 'crs':
        row['value'] = '"EPSG:2154", or a layer of the project for its CRS'
    elif kind == 'expression':
        row['value'] = 'a QGIS expression (plain conditions and computations; functions outside a list are refused)'
    elif kind in INTERPOLATION_TYPES:
        row['value'] = ('one row per input, joined by "::|::": "layer::~::value source::~::field index::~::source type", '
                        'the layer a vector layer of the project (name or id), value source 0 a field (its index from '
                        '0), 1 the Z or 2 the M of the geometries (field index -1), source type 0 points, 1 structure '
                        'lines, 2 break lines; e.g. "points::~::0::~::3::~::0"')
    return row


def describe_algorithm(algorithm_id: str) -> Dict[str, Any]:
    """What an algorithm does, its parameters and its outputs.

    Raises:
        ValueError: Unknown, or refused.
    """
    algorithm = _algorithm(algorithm_id)
    parameters, left_out = [], []
    forced = forced_values(algorithm.id())
    for definition in algorithm.parameterDefinitions():
        if _hidden(definition) or definition.name() in forced:
            continue
        if definition.name().upper() in COMMAND_PARAMETERS:
            left_out.append(definition.name())
            continue
        if definition.type() not in GIVEN_TYPES and definition.type() not in LAYER_DESTINATIONS:
            left_out.append(definition.name())
            continue
        parameters.append(_parameter(definition))
    outputs = [{'name': item.name(), 'type': item.type(), 'description': item.description()}
               for item in algorithm.outputDefinitions()]
    answer: Dict[str, Any] = {
        'id': algorithm.id(), 'name': algorithm.displayName(), 'group': algorithm.group(),
        'help': _plain(algorithm.shortHelpString() or algorithm.shortDescription(), MAX_HELP_CHARS),
        'parameters': parameters, 'outputs': outputs,
        **_identity(algorithm),
    }
    if _is_model(algorithm):
        answer['steps'] = [{'id': key, 'algorithm_id': child.algorithmId()}
                           for key, child in _children(algorithm).items()]
    if left_out:
        answer['left_out'] = left_out
        answer['note'] = ('The parameters in left_out (files, folders, connections, types the agent cannot give) '
                          'cannot be given: they stay unset.')
    if _runs_outside(algorithm):
        answer['outside_note'] = ('It runs outside QGIS: besides layers, extents and CRS, give only numbers, true or '
                                  'false, or a simple name with no space (a field, an option). Filter or prepare the '
                                  'data with a native algorithm first.')
    if answer['requires_disk']:
        answer['storage_note'] = ("This provider writes files: they go to QGIS' temporary folder, nothing to choose "
                                  'first. Save project and layers in the agent menu keeps them.')
    return answer


# --- running -----------------------------------------------------------------------------------------------------

def _project_layer(reference: Any, name: str):
    """The project layer ``reference`` names; never a path, a URI or a URL, which QGIS would open.

    Raises:
        ValueError: Not a layer of the project.
    """
    layer = resolve_layer(reference) if isinstance(reference, str) and reference else None
    if layer is None:
        raise ValueError(f"{name}: {reference!r} is not a layer of the project (list_layers gives their names)")
    return layer


def _interpolation_data(name: str, value: Any) -> str:
    """The inputs of an interpolation written again, each source the id of a vector layer of the project.

    QGIS opens each source from its text (``QgsProcessingUtils.variantToSource``), a path or a URL included.

    Raises:
        ValueError: A row that is not four fields, a field after the source that is not an integer or out of its
            range (value source and source type 0 to 2, field index -1 to the last field), a source that is not a
            vector layer of the project.
    """
    rows = value.split(_ROW) if isinstance(value, str) and value.strip() else [None]
    written = []
    for row in rows:
        fields = row.split(_FIELD) if row is not None else []
        if len(fields) != 4 or not all(_INTEGER.match(item) for item in fields[1:]):
            raise ValueError(f'{name}: rows "layer::~::value source::~::field index::~::source type" joined by "::|::",'
                             ' the last three integers (describe_algorithm says which)')
        layer = _project_layer(fields[0], name)
        if layer_kind(layer) is not LayerKind.VECTOR:
            raise ValueError(f"{name}: '{layer.name()}' is not a vector layer")
        if _ROW in layer.id() or _FIELD in layer.id():  # an id of a project file, written by anyone
            raise ValueError(f"{name}: the id of '{layer.name()}' cannot be written in a row")
        source, field, kind = (int(item) for item in fields[1:])
        if not 0 <= source <= 2:
            raise ValueError(f"{name}: the value source is 0 (a field), 1 (the Z) or 2 (the M), not {source}")
        if not 0 <= kind <= 2:
            raise ValueError(f"{name}: the source type is 0 (points), 1 (structure lines) or 2 (break lines), not {kind}")
        if not -1 <= field < layer.fields().count():
            raise ValueError(f"{name}: the field index of '{layer.name()}' is -1 or 0 to {layer.fields().count() - 1}, "
                             f"not {field}")
        written.append(_FIELD.join([layer.id(), str(source), str(field), str(kind)]))
    return _ROW.join(written)


def _enum_value(definition, value: Any) -> Any:
    """An index, or an option given by its text or the start of it ("Integer" for "Integer (32 bit)")."""
    options = [str(item).casefold() for item in definition.options()]

    def one(item: Any) -> Any:
        if isinstance(item, str) and not item.strip().lstrip('-').isdigit():
            wanted = item.strip().casefold()
            if wanted in options:
                return options.index(wanted)
            starting = [index for index, option in enumerate(options) if option.startswith(wanted + ' (')]
            if len(starting) != 1:
                starting = [index for index, option in enumerate(options) if option.startswith(wanted)]
            if len(starting) != 1:
                raise ValueError(f"{definition.name()}: {item!r} is not one of its options "
                                 f"({'; '.join(definition.options()[:MAX_OPTIONS])})")
            return starting[0]
        return item
    return [one(item) for item in value] if isinstance(value, list) else one(value)


def replay_parameters(algorithm, record):
    values = {**record.get("defaults", {}), **record.get("parameters", {})}
    selections = record.get("enum_selections", {})
    if not selections:
        return values, []
    enums = {item.name(): (item.options(), item.allowMultiple())
             for item in algorithm.parameterDefinitions() if item.type() == "enum"}
    return restore_enum_parameters(values, selections, enums)


def _value(definition, value: Any, outside: bool = False) -> Any:
    """What QGIS takes for ``value`` of this parameter.

    ``outside``: the algorithm hands its parameters to a program outside QGIS (``_runs_outside``). Whatever
    FilterMate does not write itself is then a number, a flag or a simple name, never a text a command line or a
    shell script would read (``processing_policy.outside_value_problem``).

    Raises:
        ValueError: A value this parameter cannot be given by a model.
    """
    converted = _converted(definition, value)
    if outside and definition.type() not in _REWRITTEN_KINDS:
        problem = outside_value_problem(converted)
        if problem:
            raise ValueError(f"{definition.name()}: {problem}")
    return converted


def _numbers(name: str, items: List[Any], what: str) -> List[Any]:
    if not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in items):
        raise ValueError(f"{name}: {what}")
    return items


def point_text(point: Dict[str, Any]) -> str:
    from qgis.core import QgsCoordinateReferenceSystem

    if set(point) != {"x", "y", "crs"}:
        raise ValueError("A point object takes x, y and a CRS identifier.")
    x, y, crs = point["x"], point["y"], point["crs"]
    try:
        finite = all(type(number) in (float, int) and math.isfinite(number) for number in (x, y))
    except OverflowError:
        finite = False
    if not finite or not isinstance(crs, str) or not _AUTHID.fullmatch(crs):
        raise ValueError("Provide finite coordinates and a QGIS CRS identifier.")
    if not QgsCoordinateReferenceSystem(crs).isValid():
        raise ValueError(f"Unknown CRS {crs}.")
    return f"{x},{y} [{crs}]"


def _converted(definition, value: Any) -> Any:
    from qgis.core import QgsProcessingFeatureSourceDefinition
    kind, name = definition.type(), definition.name()
    if kind not in GIVEN_TYPES:  # a file, a connection, a PROJ operation, a type not known here
        raise ValueError(f"{name} ({kind}) cannot be given: it stays unset")
    if isinstance(value, dict) and kind not in ('source', 'point'):
        raise ValueError(f"{name}: an object is only taken by a source layer or a point")
    if kind == 'source' and isinstance(value, dict):
        unknown = set(value) - {'layer', 'selected_only'}
        if unknown:
            raise ValueError(f"{name}: unknown keys {sorted(unknown)}")
        layer = _project_layer(value.get('layer'), name)
        if value.get('selected_only'):
            if not layer.selectedFeatureCount():
                raise ValueError(f"{name}: no feature is selected on '{layer.name()}'")
            return QgsProcessingFeatureSourceDefinition(layer.id(), True)
        return layer.id()
    if kind in LAYER_INPUTS:
        return _project_layer(value, name).id()
    if kind in MULTI_LAYER_INPUTS:
        if not isinstance(value, list):
            raise ValueError(f"{name}: a list of layers")
        return [_project_layer(item, name).id() for item in value]
    if kind == 'extent':
        if isinstance(value, list) and len(value) == 4:
            xmin, ymin, xmax, ymax = _numbers(name, value, 'an extent is [xmin, ymin, xmax, ymax], four numbers')
            return f"{xmin},{xmax},{ymin},{ymax}"
        if isinstance(value, str) and _EXTENT.match(value):
            return value
        return _project_layer(value, name).id()
    if kind == 'point':
        if isinstance(value, dict):
            return point_text(value)
        if isinstance(value, list) and len(value) == 2:
            x, y = _numbers(name, value, 'a point is [x, y], two numbers')
            return f"{x},{y}"
        if isinstance(value, str) and _POINT.match(value):
            return value
        raise ValueError(f'{name}: a point is "x,y" or "x,y [EPSG:4326]"')
    if kind == 'crs':
        if isinstance(value, str) and (_AUTHID.match(value) or value == 'ProjectCrs'):
            return value
        return _project_layer(value, name).crs().authid()
    if kind == 'expression':
        from qgis.core import Qgis
        expression_type = getattr(definition, 'expressionType', None)
        qgis_type = getattr(getattr(Qgis, 'ExpressionType', None), 'Qgis', None)
        plain_qgis = True
        if callable(expression_type) and qgis_type is not None:
            # 3.32 and later: raster calculator and point cloud expressions have their own parser, with no function
            # that reads a file or the environment.
            plain_qgis = expression_type() == qgis_type
        if plain_qgis and isinstance(value, str) and value.strip():
            problem = processing_expression_problem(value)
            if problem:
                raise ValueError(f"{name}: this expression cannot be used: {problem}")
        return value
    if kind == 'enum':
        return _enum_value(definition, value)
    if kind in INTERPOLATION_TYPES:
        return _interpolation_data(name, value)
    if isinstance(value, (dict,)):
        raise ValueError(f"{name}: an object is not taken here")
    return value  # PLAIN_TYPES: numbers, texts, fields...


def _destination_path(definition, disk=False) -> str:
    """A new file of the project's store (the temporary folder of QGIS) for an output, whatever its provider."""
    from ..agent.data_store import new_path
    extension = definition.defaultFileExtension() or ('tif' if definition.type() == 'rasterDestination' else 'gpkg')
    name = re.sub(r'[^\w. -]', '_', definition.name().lower()).strip('. ') or 'output'
    return new_path(f"{name}.{extension}")


def _named_outputs(algorithm, parameters, names):
    keys = (item.name() for item in algorithm.parameterDefinitions() if item.type() in LAYER_DESTINATIONS)
    return named_layer_destinations(parameters, names, keys)


def _resolve_parameters(algorithm, given: Dict[str, Any], *, deferred=()) -> Tuple[Dict[str, Any], List[Any]]:
    """Resolve and validate values without allocating output destinations.

    Raises:
        ValueError: An unknown parameter, or a value that cannot be given.
    """
    definitions = {item.name(): item for item in algorithm.parameterDefinitions()}
    if problem := unknown_parameter_problem(given, definitions):
        raise ValueError(problem)
    values: Dict[str, Any] = {}
    made: List[Any] = []
    outside = _runs_outside(algorithm)
    for name, definition in definitions.items():
        kind = definition.type()
        if kind in LAYER_DESTINATIONS:
            wanted = layer_destination_choice(given.get(name))
            optional = _optional(definition)
            if problem := layer_destination_problem(name, wanted, optional=optional):
                raise ValueError(problem)
            if wanted is True or (wanted is None and (not optional or definition.createByDefault())):
                # Models rebuild destination definitions when children change or run. Keep an owned copy, not
                # a borrowed C++ pointer (a dangling definition can crash older QGIS after a nested model).
                made.append(definition.clone())
            continue
        if kind in FILE_DESTINATIONS:
            values[name] = None  # optional (refusal() leaves out the rest): no file is written
            continue
        if name.upper() in COMMAND_PARAMETERS:
            if given.get(name) not in (None, '', []):
                raise ValueError(f"{name}: extra command-line options or SQL cannot be supplied")
            values[name] = None
            continue
        if name in deferred:
            continue  # a reviewed chain supplies this input from a previous step at execution
        if name in given and given[name] is not None:
            values[name] = _value(definition, given[name], outside)
        elif kind in LAYER_INPUTS | MULTI_LAYER_INPUTS | INTERPOLATION_TYPES:
            default = definition.defaultValue()
            if default not in (None, '', []):
                # A registered model can contain a stored file path as a default. Defaults obey the input rule too.
                values[name] = _value(definition, default, outside)
        elif outside and _is_model(algorithm) and kind in GIVEN_TYPES and kind not in _REWRITTEN_KINDS:
            # The default of a model input was written with the model, by a model maybe: it obeys the same rule as a
            # value given now (the defaults of a provider's own algorithm are its own).
            default = definition.defaultValue()  # an object of Qt (a colour, a date, a null) is no text
            if isinstance(default, _PLAIN_VALUES) and outside_value_problem(default):
                raise ValueError(f"{name}: its default cannot be used by a step that runs outside QGIS; give a "
                                 "number, true or false, or a simple name")
    algorithm_id = algorithm.id()
    if algorithm_id == ZONAL_STATISTICS and values.get("INPUT_RASTER"):
        from ..qgis.stream_copy import is_rendered_map_copy
        raster = _project_layer(values["INPUT_RASTER"], "INPUT_RASTER")
        if problem := zonal_raster_problem(raster.providerType(), rendered_map_copy=is_rendered_map_copy(raster)):
            raise ValueError(f"INPUT_RASTER: {problem}")
    values.update(forced_values(algorithm_id))  # whatever was given: see processing_policy.FORCED
    return values, made


def _parameters(algorithm, given: Dict[str, Any], disk=False) -> Tuple[Dict[str, Any], List[Any]]:
    values, definitions = _resolve_parameters(algorithm, given)
    made = []
    for definition in definitions:
        path = _destination_path(definition, disk=True) if disk else _destination_path(definition)
        values[definition.name()] = path
        made.append((definition, path))
    return values, made


def _prepare_model_outputs(model, disk):
    """Give internal outputs managed paths too: TEMPORARY_OUTPUT would use QGIS' global temp folder."""
    from qgis.core import QgsProcessingModelChildParameterSource as Source
    paths = []
    for child in _children(model).values():
        algorithm = _child_algorithm(child)
        if _is_model(algorithm):
            paths.extend(_prepare_model_outputs(algorithm, disk))
        for definition in algorithm.parameterDefinitions():
            name, kind = definition.name(), definition.type()
            if kind in LAYER_DESTINATIONS:
                # An exposed model output takes precedence over this source at execution time.
                # Context-owned vector sinks also flush correctly between children in older QGIS versions.
                value = 'memory:' if kind == 'sink' and not disk else _destination_path(definition, disk=disk)
                if value != 'memory:':
                    paths.append(value)
            elif kind in FILE_DESTINATIONS or name.upper() in COMMAND_PARAMETERS:
                value = None
            elif name in forced_values(algorithm.id()):
                value = forced_values(algorithm.id())[name]
            else:
                continue
            child.addParameterSources(name, [Source.fromStaticValue(value)])
        model.setChildAlgorithm(child)
    return paths


def _disk_inputs(algorithm, values, context, reprojected=()):
    """External programs cannot read memory layers, nor the filter or the selection of a layer: export snapshots.

    The snapshots are files of the project's store, in the temporary folder of QGIS. The project layers, their filters and their selections keep their state. Copies belong to the context, not
    to the project. Each vector snapshot honours the source filter and, when requested, its selection.
    """
    from qgis.core import (QgsProcessingFeatureSourceDefinition, QgsRasterFileWriter, QgsRasterPipe,
                           QgsVectorFileWriter, QgsVectorLayer, QgsRasterLayer)
    from ..agent.data_store import store_for
    store, copies = store_for(), {}

    def copy(reference):
        selected = isinstance(reference, QgsProcessingFeatureSourceDefinition) and reference.selectedFeaturesOnly
        original = reference.source.staticValue() if isinstance(reference, QgsProcessingFeatureSourceDefinition) else reference
        layer = context.getMapLayer(original)
        if layer is None and isinstance(original, str) and original in reprojected:
            return original  # a file of the store made for this run (_measure_in_metres): readable as it is
        if layer is None:
            raise ValueError(f"Processing input {original!r} is no longer available")
        key = layer.id(), selected
        if key in copies:
            return copies[key]
        kind = layer_kind(layer)
        if kind is LayerKind.VECTOR:
            path = store.new_path('input.gpkg')
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName = 'GPKG'
            options.onlySelectedFeatures = bool(selected)
            error = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, context.transformContext(), options)
            if error[0] != QgsVectorFileWriter.WriterError.NoError:
                raise ValueError(f"the input '{layer.name()}' could not be copied for this provider: {error[1]}")
            snapshot = QgsVectorLayer(path, layer.name(), 'ogr')
        elif kind is LayerKind.RASTER:
            # Already durable GDAL sources can be read by the external process without a second copy.
            source = layer.source().split('|', 1)[0]
            if layer.providerType() == 'gdal' and os.path.isfile(source):
                return source
            path = store.new_path('input.tif')
            writer = QgsRasterFileWriter(path)
            pipe = QgsRasterPipe()
            if not pipe.set(layer.dataProvider().clone()):
                raise ValueError(f"the input '{layer.name()}' could not be read")
            error = writer.writeRaster(pipe, layer.width(), layer.height(), layer.extent(), layer.crs(),
                                       context.transformContext())
            if int(error) != 0:
                raise ValueError(f"the input '{layer.name()}' could not be copied for this provider ({error})")
            snapshot = QgsRasterLayer(path, layer.name(), 'gdal')
        else:
            return layer.id()  # point clouds and meshes already have file-backed providers
        if not snapshot.isValid():
            raise ValueError(f"the copied input '{layer.name()}' could not be opened")
        context.temporaryLayerStore().addMapLayer(snapshot)
        copies[key] = snapshot.source()
        return snapshot.source()

    for definition in algorithm.parameterDefinitions():
        name, kind = definition.name(), definition.type()
        if name not in values or values[name] is None:
            continue
        if kind in LAYER_INPUTS:
            values[name] = copy(values[name])
        elif kind in MULTI_LAYER_INPUTS:
            values[name] = [copy(value) for value in values[name]]


def _message(text) -> str:
    """An error of a run, for the model: GDAL quotes the connection it could not open, password included, and the path of
    a file names the user of this computer."""
    from ...infrastructure.logging.redaction import mask_for_model
    return mask_for_model(str(text))


def _feedback_class():
    from qgis.core import QgsProcessingFeedback
    from qgis.PyQt.QtCore import pyqtSignal

    class Feedback(QgsProcessingFeedback):
        """Keeps the errors and warnings of the run: they say why it failed."""

        cancel_requested = pyqtSignal()

        def __init__(self) -> None:
            super().__init__()
            self.messages: List[str] = []
            self.cancel_requested.connect(self.cancel)

        def request_cancel(self):
            self.cancel_requested.emit()

        def reportError(self, error, fatalError=False):  # noqa: N802 - Qt name
            self.messages.append(_message(error))
            super().reportError(error, fatalError)

        def pushWarning(self, warning):  # noqa: N802 - Qt name
            self.messages.append(_message(warning))
            super().pushWarning(warning)
    return Feedback


@contextmanager
def _working_folder(folder):
    """Keep Python/provider subprocess scratch files in the same explicitly chosen workspace.

    The busy guard prevents concurrent agent runs. Restore process settings even after a stop or provider error.
    Providers using QGIS' utilities receive the folder through the Processing context as well.
    """
    if not folder:
        yield
        return
    previous = {key: os.environ.get(key) for key in ('TMPDIR', 'TMP', 'TEMP')}
    previous_python = tempfile.tempdir
    try:
        for key in previous:
            os.environ[key] = folder
        tempfile.tempdir = folder
        yield
    finally:
        tempfile.tempdir = previous_python
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _adds_no_layer(algorithm) -> bool:
    """Whether the code of the algorithm is known never to add a layer to the project itself: the one of QGIS (GDAL and
    PDAL are run by its own plugins) and of FilterMate (without a provider: made by one of its tools)."""
    provider = algorithm.provider()
    return provider is None or provider.id() in ('gdal', 'pdal') or not _runs_outside(algorithm)


def _run(algorithm, values: Dict[str, Any], context, feedback) -> Tuple[bool, Dict[str, Any]]:
    """Run, in a task while the event loop turns, or here for an algorithm that cannot leave the main thread.

    The layers an algorithm adds to the project itself are the turn's, its Undo takes them away: all those that came
    while QGIS was held, or while a script or the algorithm of another plugin ran, which may add some (as it ends too:
    ``postProcessAlgorithm``). One the user loads during those cannot be told from them."""
    from qgis.core import QgsApplication, QgsProcessingAlgRunnerTask, QgsProject
    from qgis.PyQt.QtCore import QEventLoop
    from ..agent.bounded_http import on_abort
    project = QgsProject.instance()
    before = set(project.mapLayers())

    def note_added() -> None:
        for layer_id in set(project.mapLayers()) - before:
            map_coherence.note_added(project.mapLayer(layer_id))
    if _has(algorithm.flags(), _flag('ProcessingAlgorithmFlag', 'NoThreading', 'FlagNoThreading')):
        try:
            results, ok = algorithm.run(values, context, feedback)
        finally:
            note_added()
        return bool(ok), dict(results or {})
    done: Dict[str, Any] = {}
    loop = QEventLoop()
    task = QgsProcessingAlgRunnerTask(algorithm, values, context, feedback)

    def executed(ok, results) -> None:
        done.update(ok=bool(ok), results=dict(results or {}))
        loop.quit()
    task.executed.connect(executed)
    forget = on_abort(feedback.cancel)
    try:
        QgsApplication.taskManager().addTask(task)
        if not done:
            loop.exec()
    finally:
        forget()
        if not _adds_no_layer(algorithm):
            note_added()
    return done.get('ok', False), done.get('results', {})


def _add_output(definition, path: str, name: str, attempt=None) -> Optional[Dict[str, Any]]:
    """The layer at ``path``, added to the project; None when it could not be opened (an empty output)."""
    from qgis.core import QgsRasterLayer, QgsVectorLayer
    kind = definition.type()
    if kind == 'rasterDestination':
        layer, layer_kind = QgsRasterLayer(path, name), 'raster'
    elif kind == 'pointCloudDestination':
        from qgis.core import QgsPointCloudLayer
        provider = 'copc' if path.lower().endswith('.copc.laz') else 'pdal'
        layer, layer_kind = QgsPointCloudLayer(path, name, provider), 'point_cloud'
    else:
        from ..agent.data_store import vector_source
        layer, layer_kind = QgsVectorLayer(vector_source(path), name, 'ogr'), 'vector'
    if not layer.isValid():
        return None
    if attempt is not None:
        from ..agent.processing_trace import LAYER_PROPERTY
        layer.setCustomProperty(LAYER_PROPERTY, attempt.id)
    row: Dict[str, Any] = {'output': definition.name(), 'layer_id': layer.id(), 'name': layer.name(),
                           'layer_kind': layer_kind, 'arranged': map_coherence.settle(layer)}
    if layer_kind == 'vector':
        row['feature_count'] = layer.featureCount()
    if attempt is not None:
        row['trace_id'] = attempt.id
        attempt.layer(row, layer)
    return row


def _values(algorithm, results: Dict[str, Any], made_names) -> Dict[str, Any]:
    """The outputs that are values (numbers, text), not layers or paths."""
    paths = ('outputHtml', 'outputFile', 'outputFolder', 'outputLayer', 'outputVector', 'outputRaster',
             'outputMultilayers', 'outputPointCloud', 'outputVectorTile')
    kinds = {item.name(): item.type() for item in algorithm.outputDefinitions()}
    answer: Dict[str, Any] = {}
    for name, value in results.items():
        if name in made_names or kinds.get(name) in paths or name not in kinds:
            continue
        plain = _json(value)
        if isinstance(plain, str):  # an output in words may quote the source the algorithm read
            plain = _message(plain)
        if plain is not None:
            answer[name] = plain
    return answer


# --- measures: metres, on the ellipsoid ------------------------------------------------------------------------

# Functions that measure on the coordinates as they are: in degrees on a layer in degrees. ``length`` also counts
# characters: it is planar only when it reads a geometry. ``transform`` in an expression is a reprojection already asked.
_PLANAR_FUNCTIONS = frozenset({'area', 'perimeter', 'buffer', 'bounds_width', 'bounds_height', 'distance'})
_ELLIPSOIDAL = re.compile(r'\$(?:area|length|perimeter)\b')
_GEOMETRY_READ = re.compile(r'\$geometry|\bgeometry\s*\(', re.IGNORECASE)


def _expressions(algorithm, values: Dict[str, Any]) -> List[str]:
    """The QGIS expressions given to the parameters of ``algorithm``."""
    return [values[item.name()] for item in algorithm.parameterDefinitions()
            if item.type() == 'expression' and isinstance(values.get(item.name()), str)]


def _planar_functions(text: str) -> set:
    """The functions of the expression that measure a geometry on its coordinates: area, buffer, length($geometry)..."""
    from qgis.core import QgsExpression
    expression = QgsExpression(text)
    if expression.hasParserError():
        return set()
    functions = {str(name).lower() for name in expression.referencedFunctions()}
    if 'transform' in functions:
        return set()
    found = functions & _PLANAR_FUNCTIONS
    if 'length' in functions and _GEOMETRY_READ.search(text):
        found.add('length')
    return found


def _vector_layer(value, context):
    """The vector layer a source parameter was given (an id, or a source definition: selected features)."""
    from qgis.core import QgsProcessingFeatureSourceDefinition, QgsVectorLayer
    reference = value.source.staticValue() if isinstance(value, QgsProcessingFeatureSourceDefinition) else value
    layer = context.getMapLayer(reference) if isinstance(reference, str) else None
    return layer if isinstance(layer, QgsVectorLayer) else None


def _vector_inputs(algorithm, values, context) -> Dict[str, Any]:
    """``{parameter: layer}`` of the single vector layers the run reads."""
    found = {}
    for definition in algorithm.parameterDefinitions():
        name = definition.name()
        if definition.type() in LAYER_INPUTS and values.get(name) is not None:
            layer = _vector_layer(values[name], context)
            if layer is not None:
                found[name] = layer
    return found


def _reprojected(value, layer, crs, context, feedback) -> str:
    """A copy of ``value`` (the layer, or its selected features) in ``crs``: a file of the store, its path.

    A file, not a memory layer: the run goes on in a task, which cannot read the temporary layers of the context.
    It runs as the algorithm does (``_run``): in a task while the event loop turns, under the busy guard, Stop ends it.
    Run here on the main thread (until 2026-11-30), a layer of a WFS in degrees was read whole: QGIS froze, Stop did
    nothing.

    Raises:
        ValueError: Stopped, or the copy could not be made.
    """
    from ..agent.data_store import store_for
    algorithm = _registry().createAlgorithmById('native:reprojectlayer')
    path = store_for().new_path('metres.gpkg')
    ok, results = _run(algorithm, {'INPUT': value, 'TARGET_CRS': crs, 'OUTPUT': path}, context, feedback)
    if feedback.isCanceled():
        raise ValueError('stopped')
    produced = results.get('OUTPUT') if ok else None
    if not isinstance(produced, str) or not os.path.isfile(produced.split('|', 1)[0]):
        raise ValueError(f"'{layer.name()}' could not be reprojected to {measures.crs_label(crs)} to measure it in metres")
    return produced


def _measures_by_default(definition) -> bool:
    """Whether a distance left out still measures: a default that is a number other than zero."""
    try:
        return float(definition.defaultValue()) != 0.0
    except (TypeError, ValueError):
        return False


def _measure_in_metres(algorithm, values, context, feedback) -> Tuple[Optional[Dict[str, Any]], set]:
    """Make every measure of the run square metres and metres.

    Returns:
        What to tell the model (None when nothing is measured), and the files of the store made by a reprojection.

    Before 2026-11-29 the context of a run had no variables of the project: ``$area`` measured in the units of the CRS of
    the layer (``$area >= 10000`` kept nothing on a layer in degrees). The ellipsoid and the units are now those of the
    agent (measures.measure_scope), without changing the project. What measures on the coordinates (area($geometry),
    buffer, the distance of an algorithm) cannot be made right that way: an input in degrees, in feet or in Web Mercator
    is reprojected first to a CRS in metres, and the answer says so.

    Raises:
        ValueError: An input that has to be measured in metres has no CRS in metres to go to.
    """
    from qgis.core import QgsExpressionContext, QgsExpressionContextUtils, QgsProject
    texts = _expressions(algorithm, values)
    planar_functions = set().union(*(_planar_functions(text) for text in texts)) if texts else set()
    planar = bool(planar_functions)
    ellipsoidal = any(_ELLIPSOIDAL.search(text) for text in texts)
    # A distance left out is its default, in the units of the layer too (native:buffer: 10, in degrees on EPSG:4326).
    # A default of zero measures nothing (the offsets of native:pointsalonglines): no reprojection for it alone.
    distances = [item for item in algorithm.parameterDefinitions()
                 if item.type() == 'distance' and (values.get(item.name()) is not None
                                                   or _measures_by_default(item))]
    inputs = _vector_inputs(algorithm, values, context)
    answer: Dict[str, Any] = {}
    changed: List[Dict[str, str]] = []
    files: set = set()
    wanted = set(inputs) if planar else set()
    for definition in distances:
        parent = getattr(definition, 'parentParameterName', lambda: '')()
        if parent in inputs:
            wanted.add(parent)
        elif parent:
            crs = values.get(parent)
            if isinstance(crs, str) and crs not in ('ProjectCrs', ''):
                from qgis.core import QgsCoordinateReferenceSystem
                given = QgsCoordinateReferenceSystem(crs)
                if measures.needs_metric_crs(given):
                    answer.setdefault('warnings', []).append(
                        f"{definition.name()} is in the units of {measures.crs_label(given)}, not metres: give a CRS in metres")
    target = None
    for name in sorted(wanted):
        layer = inputs[name]
        if not measures.needs_metric_crs(layer.crs()):
            continue
        if target is None:
            target = measures.metric_crs_for(layer, 'areas' if planar_functions == {'area'} and not distances else 'distances')
        if target is None:
            raise ValueError(f"'{layer.name()}' is in {measures.crs_label(layer.crs())}, not in metres, and no CRS in metres "
                             f"could be chosen for it: reproject it first (set_project_crs, or suggest_crs for a CRS)")
        before = layer.crs()
        values[name] = _reprojected(values[name], layer, target, context, feedback)
        files.add(values[name])
        changed.append({'layer': layer.name(), 'from': measures.crs_label(before), 'to': measures.crs_label(target),
                        'why': 'Web Mercator inflates lengths and areas away from the equator' if measures.is_web_mercator(before)
                               else 'its units are not metres'})
    # The ellipsoid of the CRS the run measures in (an input reprojected is a file now: no longer a layer of the context).
    crs = target if changed else next((layer.crs() for layer in inputs.values()), None)
    project = context.project() or QgsProject.instance()
    ellipsoid = measures.measure_ellipsoid(crs, project)
    context.setEllipsoid(ellipsoid)
    for setter, unit in (('setDistanceUnit', measures.metres()), ('setAreaUnit', measures.square_metres())):
        if callable(getattr(context, setter, None)):  # QGIS 3.32 and later
            getattr(context, setter)(unit)
    expression = QgsExpressionContext()
    expression.appendScope(QgsExpressionContextUtils.globalScope())
    expression.appendScope(QgsExpressionContextUtils.projectScope(project))
    expression.appendScope(measures.measure_scope(crs, project))
    context.setExpressionContext(expression)
    if not (planar or ellipsoidal or distances or changed):
        return answer or None, files
    answer['unit'] = 'metres and square metres' + (f', on the ellipsoid {ellipsoid}' if ellipsoid else '')
    if changed:
        answer['reprojected'] = changed
    return answer, files


def run_algorithm(algorithm_id: str, parameters: Optional[Dict[str, Any]] = None,
                  names: Optional[Dict[str, str]] = None, share_values: bool = True,
                  record_trace: bool = False) -> Dict[str, Any]:
    """Run an algorithm on the layers of the project; the layers it makes are added to the project.

    Args:
        names: Name of the layer made by each output, by output name; the algorithm's name by default.
        share_values: False leaves the values the algorithm answers (statistics) out of the answer.

    Raises:
        ValueError: Refused, a bad parameter, busy, or the algorithm failed (with what it said).
    """
    reason = busy_reason()
    if reason:
        raise ValueError(reason)
    if record_trace:
        from ..agent.processing_trace import ProcessingAttempt
        with ProcessingAttempt(algorithm_id) as attempt:
            return _run_algorithm(algorithm_id, parameters, names, share_values, attempt)
    return _run_algorithm(algorithm_id, parameters, names, share_values)


def _run_algorithm(algorithm_id, parameters, names, share_values, attempt=None):
    from qgis.core import QgsProcessingContext, QgsProject

    algorithm = _algorithm(algorithm_id).create()
    if attempt is not None:
        attempt.identify(algorithm)
    given, names = _named_outputs(algorithm, parameters, names)
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    disk = _needs_disk(algorithm)
    folder = ''
    if disk:
        # The working files of the provider go in the project's store too, removed with it. Before QGIS 3.32 the
        # context has no folder of its own: QGIS' temporary folder is used, which QGIS removes when it closes.
        from ..agent.data_store import store_for
        folder = os.path.dirname(store_for().new_path('processing'))
        if callable(getattr(context, 'setTemporaryFolder', None)):
            context.setTemporaryFolder(folder)
    values, made = _parameters(algorithm, given, disk=disk)
    if attempt is not None:
        attempt.resolved(algorithm, values, names, given, context)
    output_paths = [path for _definition, path in made]
    if _is_model(algorithm):
        output_paths.extend(_prepare_model_outputs(algorithm, disk))
    feedback = _feedback_class()()
    # Held from the reprojection to metres on: it waits in the event loop as the run does, where a call queued
    # meanwhile would otherwise run nested.
    _RUNNING.append(RUNNING_LABEL)
    try:
        measured, reprojected = _measure_in_metres(algorithm, values, context, feedback)
        if disk:
            _disk_inputs(algorithm, values, context, reprojected)
        from ..agent.data_store import store_for
        with store_for().native_outputs(output_paths, feedback):
            ok, message = algorithm.checkParameterValues(values, context)
            if not ok:
                raise ValueError(f"invalid parameters: {message}")
            with _working_folder(folder):
                ok, results = _run(algorithm, values, context, feedback)
            if feedback.isCanceled():
                raise ValueError('stopped')
            if not ok:
                said = '; '.join(feedback.messages[-3:])
                raise ValueError(f"the algorithm failed{': ' + said if said else ''}")
            if attempt is not None:
                attempt.ensure_project()
    finally:
        if RUNNING_LABEL in _RUNNING:
            _RUNNING.remove(RUNNING_LABEL)
    names = names or {}
    layers, skipped = [], []
    single = len(made) == 1
    for definition, path in made:
        if attempt is not None:
            attempt.ensure_project()
        produced = results.get(definition.name()) or path
        if not isinstance(produced, str):
            produced = path
        name = names.get(definition.name()) or (algorithm.displayName() if single else
                                                f"{definition.description()} ({algorithm.displayName()})")
        row = (_add_output(definition, produced, str(name)[:200], attempt)
               if attempt is not None else _add_output(definition, produced, str(name)[:200]))
        (layers.append(row) if row is not None else skipped.append(definition.name()))
    answer: Dict[str, Any] = {'algorithm': algorithm.id(), 'name': algorithm.displayName(), 'layers': layers}
    if skipped:
        answer['not_made'] = skipped  # an output the algorithm left empty, or did not write
    if share_values:
        found = _values(algorithm, results, {definition.name() for definition, _ in made})
        if found:
            answer['values'] = found
    if measured:
        warnings = measured.pop('warnings', None)
        if measured:
            answer['measures'] = measured
        if warnings:
            answer['warnings'] = warnings
    if feedback.messages:
        answer['messages'] = [_plain(item, 300) for item in feedback.messages[-MAX_MESSAGES:]]
    if attempt is not None:
        attempt.finish(answer, feedback.messages)
        answer['trace_id'] = attempt.id
        if attempt.record.get('enum_selections'):
            answer['enum_selections'] = attempt.record['enum_selections']
        discrepancies = [check for check in attempt.record['checks'] if check['status'] == 'mismatch']
        if discrepancies:
            answer['output_discrepancies'] = discrepancies
    return answer
