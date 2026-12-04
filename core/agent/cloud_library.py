"""Portable objects for the Cloud library, without project IDs, data sources or live approvals."""
from __future__ import annotations

import json
import unicodedata

from . import recipes
from .json_schema import validate
from .sql_guard import filter_problem
from .tool_catalog import chat_tools

PORTABLE_TOOLS = {
    'apply_filter': 'layer_name',
    'select_features': 'layer',
    'clear_filters': 'layers',
    'set_layers_visibility': 'layers',
}


def library_name_key(name):
    return unicodedata.normalize('NFC', name.strip().casefold())


def copy_name(name, existing, limit=60):
    taken = {library_name_key(other) for other in existing}
    candidate = name
    number = 2
    while library_name_key(candidate) in taken:
        suffix = ' (' + str(number) + ')'
        candidate = name[:limit - len(suffix)].rstrip() + suffix
        number += 1
    return candidate


def favorite_content(favorite):
    """Travel with the main subset only when it represents a single layer."""
    if favorite.remote_layers or (favorite.spatial_config or {}).get('coverage_layers'):
        return None
    if not favorite.layer_name or filter_problem(favorite.expression):
        return None
    return {'expression': favorite.expression, 'layer_name': favorite.layer_name,
            'description': favorite.description or '', 'tags': list(favorite.tags or [])}


def recipe_content(recipe, layer_name):
    """Preserve every supported step. Resolve source-project IDs to unique names."""
    specs = {tool.name: tool for tool in chat_tools() if tool.name in PORTABLE_TOOLS}
    steps = []
    for step in recipe['steps']:
        tool = step['tool']
        if tool not in specs or step.get('made'):
            raise recipes.RecipeError('This recipe uses steps outside the cloud library format')
        args = dict(step['arguments'])
        target = PORTABLE_TOOLS[tool]
        if validate(args, specs[tool].input_schema):
            raise recipes.RecipeError('This recipe has invalid arguments')
        if tool == 'apply_filter' and filter_problem(args['expression']):
            raise recipes.RecipeError('This recipe has an incompatible filter expression')
        if target == 'layers':
            if not isinstance(args.get(target), list) or not args[target] or len(args[target]) > 32:
                raise recipes.RecipeError('This recipe has invalid layer references')
            args[target] = [layer_name(reference) for reference in args[target]]
        else:
            args[target] = layer_name(args[target])
        steps.append({'tool': tool, 'arguments': args})
    return {'steps': steps}


def import_recipe(existing, name, content, layer_name):
    """Import as a fresh, manual recipe using the existing project store format."""
    raw_steps = content['steps']
    checked = recipes.parse(json.dumps([{'id': 'import', 'name': name, 'steps': raw_steps}]))
    if not checked or len(checked[0]['steps']) != len(raw_steps):
        raise recipes.RecipeError('The cloud recipe contains incompatible steps')
    portable = recipe_content(checked[0], layer_name)
    steps = [dict(step, label=step['tool']) for step in portable['steps']]
    return recipes.saved(existing, copy_name(name, [row['name'] for row in existing]), '', steps)
