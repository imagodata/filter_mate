"""Run the two existing actions of a filtered ZIP delivery in their required order."""
from __future__ import annotations

import json
from typing import Any, Callable, Dict

from .messages import ToolCallPart, ToolResultPart
from .tool_executor import ToolFailure


def filtered_zip(call_id: str, arguments: Dict[str, Any],
                 run: Callable[[ToolCallPart], ToolResultPart]) -> Dict[str, Any]:
    result = run(ToolCallPart(f"{call_id}:filter", "apply_filter", {
        "layer_name": arguments["layer_name"], "expression": arguments["expression"],
    }))
    if result.is_error:
        raise ToolFailure(result.content)
    applied = json.loads(result.content)
    report = {key: applied[key] for key in ("layer_id", "layer_name", "expression", "feature_count", "warning")
              if key in applied}
    answer: Dict[str, Any] = {"filter": report, "exported": False}
    layer_id, subset = applied.get("layer_id"), applied.get("expression")
    if not applied.get("success") or not layer_id or not subset:
        answer["export_error"] = "The applied filter could not be verified. No ZIP was written."
        return answer

    export = {"layers": [layer_id], "expected_subset": subset, "zip": True, "styles": arguments["styles"],
              "subfolder": arguments["subfolder"], "package_name": arguments["package_name"]}
    # Beside the id, the name: a recipe kept from this delivery finds the layer by it once it was added again.
    written = {**export, "layers": [applied["layer_name"]]} if applied.get("layer_name") else None
    exported = run(ToolCallPart(f"{call_id}:export", "export_layers", export, written=written))
    if exported.is_error:
        answer["export_error"] = exported.content
        return answer
    delivery = json.loads(exported.content)
    answer.update(delivery, exported=bool(delivery.get("package")))
    return answer
