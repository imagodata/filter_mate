"""Rebuild a reusable Processing model from the trace of a successful run."""
from __future__ import annotations

import re

from ...core.agent.processing_policy import INTERPOLATION_TYPES, LAYER_DESTINATIONS, LAYER_INPUTS, MULTI_LAYER_INPUTS
from . import processing_tools as tools
from .processing_models import MAX_STEPS, build_model

_LAYERS = LAYER_INPUTS | MULTI_LAYER_INPUTS | INTERPOLATION_TYPES


def _chain(runs, final_id):
    producers, chain = {}, []
    selected, visiting = set(), set()

    def visit(run):
        run_id = run["run_id"]
        if run_id in visiting:
            raise ValueError("The Processing trace contains a circular layer dependency.")
        if run_id in selected:
            return
        if len(visiting) + len(selected) >= MAX_STEPS:
            raise ValueError("The Processing model would exceed the supported number of steps.")
        visiting.add(run_id)
        for row in run.get("inputs", ()):
            parent = producers.get(row["layer"])
            if parent is not None:
                if row["selected_only"] or row.get("filtered"):
                    raise ValueError("An intermediate layer used a selection or filter. Keep this chain as an Agent recipe.")
                visit(parent)
        visiting.remove(run_id)
        selected.add(run_id)
        chain.append(run)

    for run in runs:
        if run.get("status") != "succeeded":
            continue
        if run["run_id"] == final_id:
            visit(run)
            return chain
        producers.update({row["layer_id"]: run for row in run["layers"]})
    raise ValueError("Choose a successful Processing run in this project.")


def from_runs(runs, final_id, name):
    chain = _chain(runs, final_id)
    if not chain[-1].get("layers"):
        raise ValueError("The selected Processing run produced no layer to expose in the model.")
    inputs, steps, outputs = [], [], []
    made = {}
    for number, run in enumerate(chain, 1):
        if run.get("omitted"):
            raise ValueError("Some values were omitted from the Processing trace. Review and prepare the model manually.")
        step = f"step{number}"
        algorithm = tools._algorithm(run["algorithm_id"])
        current = {definition.name(): definition for definition in algorithm.parameterDefinitions()}
        parameters = {}
        values, unavailable = tools.replay_parameters(algorithm, run)
        if unavailable:
            raise ValueError(f"{algorithm.id()}: review the recorded options for {', '.join(unavailable)} "
                             "before preparing a reusable model.")
        layer_bindings = {}
        for row in run.get("inputs", ()):
            layer_bindings.setdefault(row["parameter"], []).append(row)
        for key, value in values.items():
            definition = current.get(key)
            if definition is None:
                raise ValueError(f"{algorithm.id()}: the recorded parameter {key} has changed.")
            if definition.type() in LAYER_DESTINATIONS or key in tools.forced_values(algorithm.id()):
                continue
            kind = definition.type()
            refs = layer_bindings.get(key, [])
            links = [made[row["layer"]] for row in refs if row["layer"] in made]
            if kind in LAYER_INPUTS and len(links) == 1:
                parameters[key] = links[0]
            elif links:
                raise ValueError("A multi-layer or derived input combines earlier outputs. Keep this chain as an Agent recipe.")
            elif kind in _LAYERS or kind in ("point", "extent", "crs"):
                input_name = f"S{number}_{re.sub(r'[^A-Za-z0-9_]', '_', key)}"
                item = {"name": input_name, "step": step, "parameter": key,
                        "description": definition.description()}
                if kind not in _LAYERS:
                    item["default"] = value
                inputs.append(item)
                parameters[key] = {"input": input_name}
            else:
                parameters[key] = value
        steps.append({"id": step, "algorithm_id": algorithm.id(), "parameters": parameters})
        for layer in run.get("layers", ()):
            made[layer["layer_id"]] = {"step": step, "output": layer["output"]}
            if run is chain[-1]:
                outputs.append({"name": f"RESULT_{len(outputs) + 1}", **made[layer["layer_id"]],
                                "description": layer["name"]})
    result = {"name": name, "inputs": inputs, "steps": steps, "outputs": outputs}
    build_model(result)
    return result
