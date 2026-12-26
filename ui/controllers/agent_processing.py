"""Processing catalogue actions from the Agent panel."""
from __future__ import annotations

import html
import json
import re
from uuid import uuid4

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsProject

from ...adapters.agent.account_gate import processing_refusal
from ...adapters.public_api.processing_catalogue import catalogue
from ...adapters.public_api.processing_proposals import (SERVICE_AREA, available_layout_name, console_command,
                                                         layer_fingerprint, prepare, prepare_chain, recipe_steps,
                                                         reviewed, revise, revise_chain, service_area)
from ...core.agent.mcp_shared import one_line
from ...core.agent.open_data import RASTER_GRID_NOTES, RASTER_RESOLUTION_NOTE, extent_note
from ...core.agent.postures import RESPOND
from ...core.agent.processing_policy import (
    PROCESSING_REPORT_NOTE, local_catalogue_scope, local_plugin_diagnosis, normalize_proposal)
from ...core.agent.tool_executor import ToolFailure
from .agent_error_texts import ACCOUNT_TAB


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


def reference_status(row):
    review = row.get("review")
    day = review.get("date") if isinstance(review, dict) else None
    return _tr("Reviewed by hand on {}").format(day) if day else _tr("Candidate reference")


def plugin_state_label(plugin):
    if plugin["loaded"]:
        return _tr("Plugin loaded")
    return _tr("Plugin installed") if plugin["listed"] else _tr("Plugin missing")


def catalogue_tool(arguments):
    index = catalogue()
    options = dict(arguments)
    algorithm_id = options.pop("algorithm_id", "")
    if algorithm_id:
        return index.detail(algorithm_id)
    answer = index.search(check=not options.get("status"), **options)
    geometry = options.get("geometry", "")
    related = ()
    if geometry and (options.get("query") or "").strip() and not answer["total"]:
        related = index.search(options["query"], provider=options.get("provider", ""), status=options.get("status", ""),
                               include_hidden=options.get("include_hidden", True), limit=3)["algorithms"]
    return local_catalogue_scope(answer, geometry=geometry, other_matches=related)


def diagnose(arguments, *, search_offered=False):
    from ...adapters.agent.skill_sources import approved
    from ...adapters.public_api.processing_tools import diagnose_processing
    from ...core.agent.skills import all_skills

    answer = local_plugin_diagnosis(diagnose_processing(arguments.get("algorithm_id", ""), arguments.get("plugin_id", "")),
                                    search_offered=search_offered)
    name = arguments.get("skill")
    if not name:
        return answer
    skill = all_skills().get(name)
    if skill is None or not approved(skill):
        raise ToolFailure("Load and review this skill before inspecting its declared Processing resources.")
    answer["skill"] = name
    answer["resources"] = skill_resource_states(skill)
    return answer


def skill_resource_states(skill):
    from dataclasses import asdict
    from qgis.core import Qgis
    from ...adapters.public_api.processing_tools import python_plugin_registry
    from ...core.agent.skill_resources import compatible

    if not skill.resources:
        return []
    index = catalogue()
    providers, _ = index.overview()
    by_id = {row["id"]: row for row in providers}
    known, loaded = python_plugin_registry()
    resources = []
    for requirement in skill.resources:
        row = asdict(requirement)
        row["compatible_qgis"] = compatible(Qgis.QGIS_VERSION_INT, requirement.qgis_min, requirement.qgis_max)
        row["algorithm_states"] = [{"id": item, "status": index.detail(item)["status"]} for item in requirement.algorithms]
        row["provider_states"] = [by_id.get(item, {"id": item, "active": False}) for item in requirement.providers]
        row["plugin_states"] = [{"id": item, "loaded": item in loaded, "listed": item in known}
                                for item in requirement.plugins]
        resources.append(row)
    return resources


def propose_extension(chat, arguments):
    from qgis.core import Qgis
    from qgis.PyQt.QtCore import QUrl
    from qgis.PyQt.QtGui import QDesktopServices
    from ...core.agent.skill_resources import compatible
    from ...core.agent.source_search import _public_url

    name, kind = arguments["name"], arguments["kind"]
    address = arguments.get("documentation", "")
    if address and (not address.startswith("https://") or _public_url(address) != address):
        raise ToolFailure("Give a public HTTPS documentation link.")
    minimum, maximum = arguments.get("qgis_min", ""), arguments.get("qgis_max", "")
    try:
        matches_version = compatible(Qgis.QGIS_VERSION_INT, minimum, maximum)
    except ValueError as exc:
        raise ToolFailure(str(exc)) from None
    algorithm_id, plugin_id = arguments.get("algorithm_id", ""), arguments.get("plugin_id", "")
    state = diagnose({"algorithm_id": algorithm_id, "plugin_id": plugin_id})
    lines = [name, kind.replace("_", " "), f"QGIS {state['qgis_version']}"]
    if arguments.get("publisher"):
        lines.append(_tr("Publisher · {}").format(arguments["publisher"]))
    if arguments.get("version"):
        lines.append(_tr("Candidate version · {}").format(arguments["version"]))
    if minimum or maximum:
        lines.append(_tr("Declared QGIS compatibility · {} to {}").format(minimum or "?", maximum or "?"))
    else:
        lines.append(_tr("Declared QGIS compatibility unknown"))
    if arguments.get("dependencies"):
        lines.append(_tr("Declared dependencies · {}").format(", ".join(arguments["dependencies"])))
    if arguments.get("expected_output"):
        lines.append(arguments["expected_output"])
    if address:
        lines.append(address)
    can_manage = kind == "plugin" and matches_version

    def recheck():
        index = catalogue()
        index.invalidate()
        now = diagnose({"algorithm_id": algorithm_id, "plugin_id": plugin_id})
        algorithm = now.get("algorithm", {})
        plugin = now.get("plugin", {})
        if algorithm:
            chat.panel.add_note(f"{algorithm['id']} · {algorithm['status']}"
                                + (f" · {algorithm['reason']}" if algorithm.get("reason") else ""))
            if algorithm["status"] == "eligible":
                chat.panel.add_link(_tr("Prepare in Agent"), lambda: chat.panel.insert_draft_text(
                    _tr("Prepare a Processing proposal for {}").format(algorithm["id"])))
        elif plugin:
            chat.panel.add_note(_tr("Plugin loaded · {}").format(plugin_id) if plugin["loaded"]
                                else _tr("Plugin has yet to load · {}").format(plugin_id))
        else:
            chat.panel.add_note(_tr("Processing catalogue refreshed."))

    plugin_manager = getattr(chat._plugin.iface, "pluginManagerInterface", None)
    use_manager = can_manage and callable(plugin_manager)
    if use_manager or address:
        texts = {"heading": _tr("Processing extension"), "apply": _tr("Open QGIS Plugin Manager") if use_manager else
                 _tr("Open documentation"), "cancel": _tr("Dismiss"), "accepted": _tr("Extension reviewed"),
                 "declined": _tr("Processing proposal dismissed"),
                 "note": _tr("Check the installed provider and algorithm after changing your QGIS setup.")}
        reason = "" if matches_version else _tr("This candidate declares a different QGIS version range.")
        card = chat.panel.add_settings_card(texts, lines, reason, offer=True)

        def open_resource():
            if use_manager:
                _open_plugin_manager(plugin_manager, plugin_id or name)
            else:
                QDesktopServices.openUrl(QUrl(address))

        card.apply_requested.connect(open_resource)
        card.cancel_requested.connect(lambda: card.finish(False))
    else:
        chat.panel.add_note("\n".join(lines))
    chat.panel.add_link(_tr("Recheck Processing availability"), recheck)
    return {"proposed": True, "compatible_qgis": matches_version if minimum or maximum else None,
            "plugin": state.get("plugin"), "algorithm": state.get("algorithm")}


def _open_plugin_manager(plugin_manager, search):
    manager = plugin_manager()
    try:
        manager.showPluginManager(-1, search)
    except TypeError:  # Older QGIS offers the same dialog without a search term.
        manager.showPluginManager()


def open_catalogue(chat, query=""):
    from ..widgets.agent_processing import ProcessingCatalogueDialog

    dialog = ProcessingCatalogueDialog(catalogue(), chat.panel, chat_of=lambda: chat)
    if query:
        dialog.query.setText(query)
    try:
        dialog.exec()
        if dialog.chosen:
            chat.panel.insert_draft_text(
                _tr("Prepare a Processing proposal for {}").format(dialog.chosen))
    finally:
        dialog.deleteLater()


def processing_closed(chat):
    """Whether a Processing run of the agent waits for an account of FilterMate Cloud here: said, with the way to it."""
    refusal = processing_refusal()
    if refusal:
        chat._say(refusal, error=True, offer_settings=ACCOUNT_TAB)
    return bool(refusal)


def _show_proposal(chat, plan):
    steps = plan.get("steps")
    lines = []
    for step in steps or [plan]:
        lines.append(f"{step['id']} · {step['algorithm_id']}" if steps else step["algorithm_id"])
        lines.extend(_tr("{} · {}").format(row["parameter"], row["name"]) for row in step["inputs"])
        lines.extend(f"{row['name']} · {_tr(note)}" for row in _input_warnings(step) for note in row["notes"])
        for key, unit in step["units"].items():
            if key in step["parameters"]:
                lines.append(f"{key} · {step['parameters'][key]} {unit}")
        lines.extend(f"{row['name']} · {row['geometry'] or row['type']}" for row in step["outputs"])
    if plan.get("layout_name"):
        lines.append(_tr("Then create a print layout of the output: {}").format(plan["layout_name"]))
    texts = {"heading": _tr("Processing chain") if steps else _tr("Processing proposal"),
             "apply": _tr("Review") if chat._posture == RESPOND else _tr("Review and edit"),
             "cancel": _tr("Dismiss"), "accepted": _tr("Processing completed"),
             "declined": _tr("Processing proposal dismissed"),
             "note": _tr("QGIS validates the run and its temporary inputs before calculation.")}
    card = chat.panel.add_settings_card(texts, lines, plan["objective"], offer=True)
    generation = chat._memory_generation
    card.apply_requested.connect(lambda: _review(chat, card, plan, generation))
    card.cancel_requested.connect(lambda: card.finish(False))


def _input_warnings(plan):
    notes = plan.get("source_notes", {})
    return [{"name": row["name"], "notes": notes[layer_id]}
            for layer_id, row in {row["layer"]: row for row in plan["inputs"]}.items() if layer_id in notes]


def _proposal_result(plan, keys):
    result = {key: plan[key] for key in keys}
    if warnings := _input_warnings(plan):
        result["input_warnings"] = warnings
    return result


def _network_identity(reference):
    project = QgsProject.instance()
    if layer := project.mapLayer(reference):
        return layer.id()
    matches = project.mapLayersByName(reference)
    return matches[0].id() if len(matches) == 1 else None


def propose(chat, arguments, *, require_layout=False):
    try:
        arguments = normalize_proposal(arguments, resolve_network=_network_identity,
                                      request_text=getattr(chat, "_last_request", ""))
        layout_name = arguments.get("layout_name", "")
        if "steps" in arguments:
            plan = prepare_chain(arguments["steps"], arguments.get("objective", ""), layout_name=layout_name)
        elif arguments.get("service_area"):
            plan = service_area(**arguments["service_area"])
            if arguments.get("names") or layout_name:
                plan = revise(plan, names=arguments.get("names"), layout_name=layout_name)
        else:
            plan = prepare(arguments.get("algorithm_id", ""), arguments.get("parameters"), arguments.get("names"),
                           objective=arguments.get("objective", ""), layout_name=layout_name)
    except ValueError as exc:
        raise ToolFailure(str(exc)) from None
    if require_layout and not plan.get("layout_name"):
        raise ToolFailure("Supply a non-blank print layout title.")
    _show_proposal(chat, plan)
    result = {"proposed": True}
    if arguments.get("service_area"):
        result["optimized_for"] = "travel_time"
        result["origin"] = arguments["service_area"]["origin"]
    if plan.get("layout_name"):
        result["layout_name"] = plan["layout_name"]
    if "steps" in plan:
        return {**result, "objective": plan["objective"], "steps": [
            _proposal_result(step, ("id", "algorithm_id", "outputs", "verification")) for step in plan["steps"]]}
    return {**result, **_proposal_result(plan, ("algorithm_id", "name", "objective", "units", "assumptions", "outputs",
                                                "verification", "deferred"))}


def _review(chat, card, plan, generation):
    from ...adapters.agent.source_metadata import layer_coverage_notes
    from ..widgets.agent_processing import ProcessingProposalDialog

    if chat.chat_busy() or chat._mcp.busy or generation != chat._memory_generation:
        chat._say(_tr("The Processing proposal is unavailable while the project or Agent is busy."), error=True)
        return
    if processing_closed(chat):
        return
    mode = chat._posture
    chain = "steps" in plan
    rebuild = revise_chain if chain else revise
    try:
        if plan["signature"]:
            latest = reviewed(plan)
        else:
            latest = plan  # Journal entries may have a missing input which the editor lets the user remap.
    except ValueError as exc:
        latest = dict(plan, review_note=str(exc))
        if chain:
            try:
                latest = dict(rebuild(plan), review_note=str(exc))
            except ValueError:
                pass  # The editor can remap a missing input.
    if collection := plan.get("collection"):
        latest = dict(latest, collection=collection)
    project = QgsProject.instance()
    layers = [{"id": layer.id(), "name": layer.name(), "source_notes": layer_coverage_notes(layer)}
              for layer in project.mapLayers().values() if layer.isValid()]
    dialog = ProcessingProposalDialog(latest, layers, rebuild, chat.panel, read_only=mode == RESPOND)
    try:
        with chat.panel.hold_queued():
            dialog.exec()
            if dialog.revised is None:
                return
            current = dialog.revised
            if chain and any(old["provider_revision"] != new["provider_revision"] or old["fields"] != new["fields"]
                             for old, new in zip(latest["steps"], current["steps"])):
                chat._say(_tr("The Processing provider changed. Review the updated proposal."))
                _show_proposal(chat, current)
                return
            if dialog.save_copy:
                if chat._memory_generation != generation or chat._posture != mode:
                    chat._say(_tr("The project or Agent mode changed. Review the Processing proposal again."), error=True)
                    return
                chat._save_recipe_from_steps(recipe_steps(current), current["objective"], collection=collection)
                return

            def validate(call):
                if chat._memory_generation != generation or chat._posture != mode:
                    raise ValueError(_tr("The project or Agent mode changed. Review the Processing proposal again."))
                reviewed(current)
                if chain and call.name == "run_algorithm":
                    prepare(call.arguments["algorithm_id"], call.arguments["parameters"], call.arguments.get("names"))

            name = _tr("Processing chain") if chain else current["name"]
            recipe = {"id": uuid4().hex, "name": name, "steps": recipe_steps(current)}
            if chat._run_steps(recipe, title=_tr("Processing · {}").format(name), validate=validate):
                if card is not None:
                    card.finish(True)
    finally:
        dialog.deleteLater()


def run_collection_recipe(chat, recipe):
    """Revalidate the destination roles at execution under the usual saved-recipe permissions."""
    project = QgsProject.instance()
    generation, mode = chat._memory_generation, chat._posture
    steps = list(recipe["steps"])
    if len(steps) == 2:
        step = steps[1]
        arguments = step["arguments"]
        if isinstance(name := arguments.get("name"), str):
            steps[1] = dict(step, arguments=dict(arguments, name=available_layout_name(name, project)))

    def validate(call):
        if chat._memory_generation != generation or chat._posture != mode:
            raise ValueError(_tr("The project or Agent mode changed. Run the recipe again to review it."))
        if call.name == "run_algorithm":
            prepare(call.arguments["algorithm_id"], call.arguments.get("parameters"), call.arguments.get("names"),
                    roles=recipe["collection"]["roles"])

    return chat._run_steps(dict(recipe, steps=steps), validate=validate)


def _visible_trace(row):
    return {key: row[key] for key in ("run_id", "name", "algorithm_id", "provider", "provider_version",
                                     "qgis_version", "status", "started", "elapsed_ms", "layers",
                                     "warnings", "measures", "model_steps", "error") if key in row}


def history_tool(arguments):
    from ...adapters.agent import processing_trace
    from ...adapters.public_api.operations import resolve_layer

    layer, run_id = arguments.get("layer"), arguments.get("run_id")
    if layer or run_id:
        output = resolve_layer(layer) if layer else None
        record = processing_trace.for_layer(output) if output is not None else processing_trace.find(run_id or layer)
        if record is None:
            if output is not None:
                return {"status": "no_recorded_run", "layer_id": output.id(), "layer_name": output.name()}
            raise ToolFailure("There is no matching Processing run in this project.")
        result = dict(_visible_trace(record), report_export=PROCESSING_REPORT_NOTE)
        if record.get("checks"):
            result["checks"] = record["checks"][:30]
        if record.get("enum_selections"):
            result["enum_selections"] = record["enum_selections"]
        if record.get("sources") or record.get("references"):
            report = processing_trace.report_payload(record)
            for key in ("sources", "references"):
                if key in report:
                    result[key] = report[key][:8]
        return result
    runs = [_visible_trace(row) for row in reversed(processing_trace.read()[-10:])]
    result = {"runs": runs}
    if runs:
        result["detail_note"] = "Give the output layer or run_id to read its recorded checks and sources."
    return result


def _link_trace(chat, run_id, *, export=False):
    generation = chat._memory_generation

    def show_details():
        if chat._memory_generation == generation:
            open_trace(chat.panel, run_id, lambda: chat)

    chat.panel.add_link(_tr("Processing details"), show_details)
    if export:
        def save_report():
            from ...adapters.agent.processing_trace import find

            if chat._memory_generation == generation and (record := find(run_id)) is not None:
                _export_trace(chat.panel, record)

        chat.panel.add_link(_tr("Export report…"), save_report)


def link_trace(chat, result):
    try:
        value = json.loads(result.content)
        run_id = value.get("trace_id")
    except (ValueError, AttributeError):
        return
    if run_id:
        _link_trace(chat, run_id)
        if value.get("output_discrepancies") or any(check.get("status") == "mismatch" for check in (value.get("checks") or ())):
            chat.panel.add_note(_tr("Processing reported a discrepancy. Open Processing details to see what was observed."))


def show_history(chat, result):
    """Show recorded facts in the thread as soon as the read completes."""
    try:
        value = json.loads(result.content)
    except ValueError:
        return
    if not isinstance(value, dict):
        return
    run_id = value.get("run_id")
    if value.get("status") == "no_recorded_run":
        note = _tr("No recorded Processing run for {}.").format(one_line(value["layer_name"], 150))
    elif run_id:
        name = one_line(value.get("name") or value["algorithm_id"], 150)
        lines = [f"{_tr('Processing report')} · {name}"]
        sources = dict.fromkeys(source for row in value.get("sources", ())
                                if isinstance(source := row.get("id"), str) and source.isprintable()
                                and 0 < len(source) <= 160 and source != "[redacted]")
        if sources:
            lines.append(f"{_tr('Sources')} · {', '.join(sources)}")
        # Keep the observations that explain the outcome. The details dialog retains the full trace.
        rules = {"ndvi_valid_pixels", "zonal_raster_coverage", "service_area_connectivity",
                 "service_area_reached_points", "service_area_non_routable", "planar_area_m2", "duplicate_geometries"}
        checks = [row for row in value.get("checks", ()) if row["rule"] in rules or row["status"] == "mismatch"]
        lines.extend(one_line(text, 220) for text in _check_lines(checks[:4]))
        note = "\n".join(lines)
    else:
        return
    chat.panel.add_note(note)
    chat._record("note", note)
    if run_id:
        _link_trace(chat, run_id, export=bool(value.get("report_export")))
    elif value.get("status") == "no_recorded_run":
        from ...adapters.agent.processing_trace import read

        if read():
            generation = chat._memory_generation

            def browse_runs():
                if chat._memory_generation == generation:
                    open_history(chat.panel, lambda: chat)

            chat.panel.add_link(_tr("Processing history"), browse_runs)


def _pixel_coverage_text(observed):
    if observed.get("method") == "sampled":
        return _tr("{} of {} sampled pixels are valid, out of {} pixels in the raster").format(
            observed.get("valid_pixels"), observed.get("checked_pixels"), observed.get("total_pixels"))
    return _tr("{} of {} pixels are valid").format(observed.get("valid_pixels"), observed.get("checked_pixels"))


def _file_access_text(source):
    access = source.get("file_access")
    if access == "download":
        return _tr("Downloaded file")
    if access == "remote":
        return _tr("File opened remotely")
    return ""


def _grid_details(source):
    product = source.get("grid_product")
    lines = [_tr("GMRT grid · {} · elevations in metres · vertical datum unknown").format(product)] if product else []
    grid = source.get("grid_observation")
    if not isinstance(grid, dict):
        return lines
    sizes = grid.get("pixel_size")
    if isinstance(sizes, list) and len(sizes) == 2:
        lines.append(_tr("Native pixel dimensions · {} × {} {}").format(*sizes, grid.get("map_unit", "")))
    relation = grid.get("extent_relation")
    if isinstance(relation, str) and relation in RASTER_GRID_NOTES:
        lines.append(_tr(RASTER_GRID_NOTES[relation]))
    if grid.get("resolution_differs"):
        lines.append(_tr(RASTER_RESOLUTION_NOTE))
    coverage = grid.get("coverage")
    if isinstance(coverage, dict):
        lines.append(_pixel_coverage_text(coverage))
        limits = coverage.get("value_range")
        if isinstance(limits, list) and len(limits) == 2:
            lines.append(_tr("Observed value range · {} to {}").format(*limits))
    return lines


def _vector_details(source):
    from ...adapters.agent.source_metadata import copy_count_differs, vector_observation
    from ...core.agent.open_data import wfs_bounds_counts

    record = source.get("vector_observation")
    if not isinstance(record, dict):
        return []
    lines = []
    if counted := vector_observation(record).get("count_scope"):
        bounds = ", ".join(map(str, counted["bbox"]))
        lines.append(_tr("WFS count bounds ({}) · {}").format(counted["crs"], bounds))
    reported, copied = record.get("server_count"), record.get("copied_count")
    scope = wfs_bounds_counts(record)
    if scope:
        lines.append(_tr("Features in the response within the requested bounds · {}").format(scope["within_requested_bounds"]))
        lines.append(_tr("Features received before checking the requested bounds · {}").format(reported))
        lines.append(_tr("Features excluded after checking the requested bounds · {}").format(scope["excluded_outside_bounds"]))
    elif reported is not None:
        lines.append(_tr("Features reported by the service for the request · {}").format(reported))
    if record.get("mode") == "copy":
        if copied is not None:
            lines.append(_tr("Features in the acquired copy · {}").format(copied))
        if copy_count_differs(record):
            lines.append(_tr("The acquired copy count differs from the count within the requested bounds.") if scope else
                         _tr("The copy count differs from the service count for that request."))
        elif record.get("copy_complete") is False:
            lines.append(_tr("Incomplete copy at acquisition"))
        elif scope:
            if record.get("copy_complete") is True:
                lines.append(_tr("Verified complete for the requested bounds"))
        elif record.get("outside_count"):
            lines.append(_tr("Features excluded after checking the requested bounds · {}").format(record["outside_count"]))
        elif reported is not None and copied is not None:
            lines.append(_tr("The copy count matches the service count for that request."))
    elif record.get("area_filter_applied") is False:
        lines.append(_tr("Requested area filter unconfirmed"))
    return lines


def _imagery_fallback_details(source):
    from ...adapters.agent.source_metadata import imagery_fallback

    fallback = imagery_fallback(source.get("imagery_fallback"))
    if not fallback:
        return []
    reason = (_tr("No compatible assets in the primary catalogue") if fallback["reason"] == "no_compatible_assets"
              else _tr("No matching scenes in the primary catalogue"))
    lines = [_tr("Imagery fallback · {} → {} · {}").format(fallback["primary_platform"], source.get("platform", ""), reason)]
    for row in fallback.get("references", ()):
        metadata = row["metadata"]
        values = [metadata.get("start"), metadata.get("end")]
        if size := metadata.get("resolution_metres"):
            values.append(_tr("Declared resolution · {} m").format(size))
        detail = " · ".join(dict.fromkeys(value for value in values if value))
        reference = " · ".join(value for value in (row["id"], detail) if value)
        lines.append(_tr("Primary scene reference · {}").format(reference))
    return lines


def _catalogue_fallback_details(source, *, show_area=True, before_acquisition=False):
    from ...adapters.agent.source_metadata import catalogue_comparison

    replacement = source.get("replacement_preview", {}) if before_acquisition else {}
    grid = replacement.get("grid") or source.get("grid_observation")
    schema = replacement.get("schema") or source.get("vector_schema")
    comparison = catalogue_comparison(source.get("catalogue_fallback"), source.get("metadata"),
                                      source.get("vector_observation"), grid=grid, schema=schema)
    if not comparison:
        return []
    reference = comparison["reference"]
    before = " · ".join(value for value in (reference["platform"], reference["id"]) if value)
    lines = [_tr("Catalogue replacement · {} → {}").format(before, source.get("id", ""))]
    reference_preview = reference.get("raster_preview" if "grid" in replacement else "vector_preview")
    if replacement and reference_preview:
        lines.append(_tr("File checks before acquisition · {} → {}").format(
            reference_preview["checked_at"], replacement["checked_at"]))
    labels = {"start": _tr("Declared start date"), "end": _tr("Declared end date"),
              "updated": _tr("Catalogue update"), "resolution_metres": _tr("Declared resolution (m)"),
              "licence": _tr("Licence"), "bbox": _tr("Declared bounds (EPSG:4326)")}

    def value_text(value):
        return ", ".join(map(str, value)) if isinstance(value, list) else str(value) if value is not None else _tr("Unknown")

    for field, difference in comparison.get("differences", {}).items():
        if field in labels:
            lines.append(f"{labels[field]} · {value_text(difference['reference'])} → {value_text(difference['acquired'])}")
    relative = {"within": _tr("Within bounds"), "partial": _tr("Partial overlap"), "outside": _tr("Outside bounds"),
                "unknown": _tr("Unknown")}
    if bbox := comparison.get("bbox"):
        if show_area:
            lines.append(_tr("Comparison area (EPSG:4326) · {}").format(value_text(bbox)))
        coverage = comparison.get("coverage", {})
        lines.append(_tr("Declared coverage · {} → {}").format(
            relative.get(coverage.get("reference"), _tr("Unknown")), relative.get(coverage.get("acquired"), _tr("Unknown"))))
    if counts := comparison.get("wfs_counts"):
        if counts["status"] in ("equal", "different"):
            lines.append(_tr("WFS counts in the compared area · {} → {}").format(
                counts["reference_count"], counts["acquired_count"]))
        else:
            preview = reference["wfs_preview"]
            if "server_count" in preview:
                lines.append(_tr("Earlier WFS count · {} · EPSG:4326 {}").format(
                    preview["server_count"], value_text(preview["bbox"])))
            if source.get("vector_observation"):
                reasons = {"different_area": _tr("The WFS counts cover different areas."),
                           "filtered": _tr("The replacement WFS count includes an attribute filter."),
                           "different_method": _tr("The WFS counts come from different methods."),
                           "unverified": _tr("Comparable WFS counts could not be verified.")}
                lines.append(reasons[counts["status"]])
    if raster := comparison.get("raster_grid"):
        preview = reference["raster_preview"]
        grid = preview["grid"]
        lines.append(_tr("Earlier raster pixel dimensions · {} × {} {} · checked {}").format(
            *grid["pixel_size"], grid["map_unit"], preview["checked_at"]))
        resolutions = {"different": _tr("Measured pixel dimensions changed."),
                       "equal": _tr("Measured pixel dimensions match."),
                       "different_crs": _tr("The grids use different coordinate systems or units."),
                       "unverified": _tr("Comparable pixel dimensions could not be verified.")}
        if not before_acquisition or "grid" in replacement:
            lines.append(resolutions[raster["resolution"]])
        if coverage := raster.get("coverage"):
            lines.append(_tr("Coverage of the observed raster bounds · {} → {}").format(
                relative[coverage["reference"]], relative[coverage["acquired"]]))
    if schema := comparison.get("vector_schema"):
        if schema["status"] == "unverified" and not before_acquisition:
            lines.append(_tr("The replacement vector schema could not be verified."))
        elif schema["status"] != "unverified":
            lines.append(_tr("Vector geometry · {} → {}").format(schema["reference_geometry"], schema["acquired_geometry"]))
            fields = (schema["fields_added"], schema["fields_removed"], schema["field_types_changed"])
            lines.append(_tr("Vector fields · added {} · removed {} · changed type {}").format(
                *(", ".join(names) or "—" for names in fields)))
            lines.append(_tr("Feature values were not compared."))
    return lines


def _check_lines(checks):
    labels = {"output": _tr("Readable output"), "geometry": _tr("Geometry"), "crs": _tr("Coordinate system"),
              "extent": _tr("Extent"), "feature_count": _tr("Features"), "inspection": _tr("Output inspection"),
              "duplicate_geometries": _tr("Identical geometries"), "planar_area_m2": _tr("Sum of planar areas (m²)"),
              "pixel_size": _tr("Pixel size in CRS units"), "nodata": _tr("NoData value"),
              "ndvi_valid_pixels": _tr("Valid vegetation index pixels"),
              "ndvi_requested_extent": _tr("Requested raster extent"),
              "zonal_raster_coverage": _tr("Raster results by zone"),
              "service_area_connectivity": _tr("Connectivity of reached lines"),
              "service_area_reached_points": _tr("Reached network points"),
              "service_area_non_routable": _tr("Start points that could not be routed")}
    states = {"passed": _tr("Verified"), "mismatch": _tr("Discrepancy"), "unverified": _tr("Not verified")}
    for row in checks:
        observed = row["observed"]
        if isinstance(observed, list):
            observed = ", ".join(str(value) for value in observed)
        elif isinstance(observed, dict) and row["rule"] == "ndvi_valid_pixels":
            observed = _pixel_coverage_text(observed)
        elif isinstance(observed, dict) and row["rule"] == "zonal_raster_coverage":
            details = _tr("{} of {} checked zones have no raster result").format(
                observed.get("zones_without_values"), observed.get("zones_checked"))
            observed = details if observed.get("complete") else details + " · " + _tr("Inspection limit reached")
        elif isinstance(observed, dict) and row["rule"] == "service_area_connectivity":
            details = _tr("{} areas checked, {} disconnected, {} empty").format(
                observed.get("areas_checked"), observed.get("disconnected_areas"), observed.get("empty_areas"))
            observed = details if observed.get("complete") else details + " · " + _tr("Inspection limit reached")
        line = f"{row['output']} · {labels.get(row['rule'], row['rule'])} · {states.get(row['status'], row['status'])}"
        if observed is not None:
            line += " · " + str(observed)
        if row["expected"] is not None and row["status"] == "mismatch":
            expected = row["expected"]
            line += " · " + _tr("Expected {}").format(_tr(expected) if isinstance(expected, str) else expected)
        yield line


def _trace_text(record):
    states = {"succeeded": _tr("Processing completed"), "cancelled": _tr("Cancelled"), "failed": _tr("Failed")}
    lines = [record.get("name", record.get("algorithm_id", "")), str(record.get("algorithm_id", "")),
             f"QGIS {record.get('qgis_version', '')} · {record.get('provider', '')} {record.get('provider_version', '')}",
             f"{record.get('started', '')} · {record.get('elapsed_ms', 0) / 1000:g} s",
             states.get(record.get("status", ""), "")]
    lines += [_tr("Inputs"), *[f"{row['parameter']} · {row['name']} [{row['crs']}]"
                                + (f" · {row['selected_count']} selected" if row["selected_only"] else "")
                                for row in record.get("inputs", ())]]
    for row in record.get("inputs", ()):
        layer = QgsProject.instance().mapLayer(row["layer"])
        if layer is None:
            lines.append(_tr("Input unavailable in this project: {}").format(row["name"]))
        elif layer_fingerprint(layer, sorted(getattr(layer, "selectedFeatureIds", tuple)())
                               if row["selected_only"] else ()) != row["fingerprint"]:
            lines.append(_tr("Input source, filter or selection changed: {}").format(row["name"]))
        else:
            lines.append(_tr("Source data revision unknown: {}").format(row["name"]))
    units = record.get("units", {})
    choices = record.get("enum_selections", {})
    for section, label in (("parameters", _tr("Parameters")), ("defaults", _tr("Defaults"))):
        lines += [label, *[f"{key} = {_enum_text(choices[key]) if key in choices else value} {units.get(key, '')}".rstrip()
                           for key, value in record.get(section, {}).items()]]
    for row in record.get("model_steps", ()):
        lines.append(f"{row['step']} · {row['algorithm_id']}")
    if record.get("measures"):
        lines.append(json.dumps(record["measures"], ensure_ascii=False))
    lines += [_tr("Outputs"), *[f"{row['output']} · {row['name']}" for row in record.get("layers", ())]]
    if record.get("checks"):
        lines += [_tr("Output checks"), *_check_lines(record["checks"])]
    if record.get("sources"):
        lines.append(_tr("Data sources"))
        for source in record["sources"]:
            metadata = source.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            identifier = source.get("id")
            title = source.get("title") or identifier
            fields = (title, identifier if identifier != title else None, source.get("publisher"), source.get("format"),
                      metadata.get("licence") or _tr("Licence unknown"), metadata.get("start") or metadata.get("updated"),
                      source.get("accessed"), source.get("page"))
            lines.append(" · ".join(str(value) for value in fields if value))
            if access := _file_access_text(source):
                lines.append(access)
            if source.get("raster"):
                lines.append(_tr("Declared raster metadata · {}").format(json.dumps(source["raster"], ensure_ascii=False)))
            if metadata.get("licence_reference"):
                lines.append(_tr("Licence reference · {}").format(metadata["licence_reference"]))
            if requested := metadata.get("requested_bbox"):
                lines.append(_tr("Requested bounds (EPSG:4326) · {}").format(", ".join(map(str, requested))))
            lines.extend(_imagery_fallback_details(source))
            lines.extend(_catalogue_fallback_details(source))
            lines.extend(_grid_details(source))
            lines.extend(_vector_details(source))
            coverage = extent_note(metadata)
            if coverage:
                lines.append(_tr(coverage))
    if record.get("references"):
        lines.append(_tr("References"))
        for row in record["references"]:
            lines.append(f"{row['title']} · {row['url']} · {reference_status(row)}")
    lines += record.get("warnings", []) + record.get("messages", [])
    if record.get("error"):
        lines.append(record["error"])
    return "\n".join(lines)


def _replay_plan(record):
    from ...adapters.public_api import processing_tools as tools

    schema = tools.describe_algorithm(record["algorithm_id"])
    fields = schema["parameters"]
    known = {row["name"] for row in fields}
    old, unavailable = tools.replay_parameters(tools._algorithm(schema["id"]), record)
    parameters = {key: value for key, value in old.items() if key in known}
    units = {"TRAVEL_COST2": "h", "TRAVEL_COST": "h", "DEFAULT_SPEED": "km/h",
             "POINT_TOLERANCE": "m", "TOLERANCE": "m"} if schema["id"] == SERVICE_AREA and old.get("STRATEGY") == 1 else {}
    plan = {"algorithm_id": schema["id"], "name": schema["name"], "parameters": parameters,
            "fields": fields, "names": record.get("names", {}), "objective": "", "units": units,
            "network": None, "signature": "", "assumptions": []}
    issues = []
    if unavailable:
        issues.append(_tr("Review Processing options that are no longer available · {}").format(", ".join(unavailable)))
    if set(old) - known:
        issues.append(_tr("The current algorithm has a different parameter signature."))
    if record.get("omitted"):
        issues.append(_tr("Some parameters were omitted from the trace. Review the inputs before running."))
    try:
        candidate = revise(plan)
        plan = candidate
        if candidate["inputs"] != record.get("inputs"):
            issues.append(_tr("Input layers or their selections changed since this run."))
    except ValueError as exc:
        issues.append(str(exc))
    if issues:
        plan["review_note"] = "\n".join(issues)
    return plan


def _enum_text(choices):
    return ", ".join(f"{row['label']} ({row['index']})" if row["label"] else str(row["index"]) for row in choices) or "[]"


def _markdown_report(payload, data):
    def plain(value):
        return re.sub(r"([\\`*_\[\]])", r"\\\1", html.escape(" ".join(str(value).split())))

    def citation(row, link):
        words = [row.get("title") or row.get("id"), row.get("publisher") or row.get("author"),
                 row.get("year"), row.get("version")]
        metadata = row.get("metadata", {})
        licence = metadata.get("licence")
        if link == "page":
            if row.get("id") and row["id"] != words[0]:
                words.append(row["id"])
            if row.get("accessed"):
                words.append(_tr("Accessed {}").format(row["accessed"]))
            if requested := metadata.get("requested_bbox"):
                words.append(_tr("Requested bounds (EPSG:4326) · {}").format(", ".join(map(str, requested))))
            words.append(_file_access_text(row))
            licence = licence or _tr("Licence unknown")
        words.extend((licence, metadata.get("start") or metadata.get("updated")))
        if metadata.get("licence_reference"):
            words.append(_tr("Licence reference · {}").format(metadata["licence_reference"]))
        coverage = extent_note(metadata)
        if coverage:
            words.append(_tr(coverage))
        words.extend(_imagery_fallback_details(row))
        words.extend(_catalogue_fallback_details(row))
        words.extend(_grid_details(row))
        words.extend(_vector_details(row))
        if link == "url":
            kinds = {"publication": _tr("Publication"), "software": _tr("Software"), "documentation": _tr("Documentation")}
            words.extend((kinds.get(row.get("kind")), reference_status(row)))
        text = " · ".join(plain(word) for word in words if word)
        url = row.get(link)
        if url:
            text += " <" + url.replace("<", "%3C").replace(">", "%3E") + ">"
        return text

    lines = ["# " + _tr("Processing report"), "", plain(payload.get("name", "")), "",
             " · ".join(plain(payload[key]) for key in ("algorithm_id", "status", "started") if payload.get(key))]
    for label, rows in ((_tr("Selected Processing options"), [plain(f"{key} · {_enum_text(choices)}")
                              for key, choices in payload.get("enum_selections", {}).items()]),
                        (_tr("Output checks"), [plain(line) for line in _check_lines(payload.get("checks", ()))]),
                        (_tr("Data sources"), [citation(row, "page") for row in payload.get("sources", ())]),
                        (_tr("References"), [citation(row, "url") for row in payload.get("references", ())])):
        if rows:
            lines.extend(("", "## " + label, ""))
            lines.extend("- " + row for row in rows)
    lines.extend(("", "```json", data, "```"))
    return "\n".join(lines) + "\n"


def _export_trace(parent, record):
    from qgis.PyQt.QtCore import QFileInfo, QIODevice, QSaveFile
    from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
    from ...adapters.agent.processing_trace import report_payload

    payload = report_payload(record)
    data = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    markdown, json_filter = _tr("Markdown (*.md)"), _tr("JSON (*.json)")
    path, chosen = QFileDialog.getSaveFileName(parent, _tr("Export Processing report"),
                                               f"processing-{record['run_id'][:8]}", f"{markdown};;{json_filter}")
    if not path:
        return
    use_json = path.lower().endswith(".json") or (not path.lower().endswith(".md") and chosen == json_filter)
    suffix = ".json" if use_json else ".md"
    if not path.lower().endswith(suffix):
        path += suffix
        if QFileInfo.exists(path) and QMessageBox.question(
                parent, _tr("Export Processing report"), _tr("Replace the existing report?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
    if not use_json:
        data = _markdown_report(payload, data)
    contents = (data.rstrip() + "\n").encode("utf-8")
    output = QSaveFile(path)
    if (not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(contents) != len(contents)
            or not output.commit()):
        QMessageBox.warning(parent, _tr("Export Processing report"), output.errorString())


def open_trace(parent, run_id, chat_of=None):
    from qgis.PyQt.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit, QVBoxLayout
    from ...adapters.agent import reference_store
    from ...adapters.agent.processing_trace import attach_reference, find

    record = find(run_id)
    if record is None:
        return
    dialog = QDialog(parent)
    dialog.setWindowTitle(_tr("Processing details"))
    dialog.resize(625, 480)
    layout = QVBoxLayout(dialog)
    view = QPlainTextEdit(dialog)
    view.setReadOnly(True)
    view.setPlainText(_trace_text(record))
    layout.addWidget(view)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
    buttons.rejected.connect(dialog.reject)
    export = buttons.addButton(_tr("Export report…"), QDialogButtonBox.ButtonRole.ActionRole)
    export.clicked.connect(lambda: _export_trace(dialog, record))
    if record.get("status") == "succeeded" and record.get("layers") and not record.get("omitted"):
        def copy_command():
            try:
                plan = _replay_plan(record)
                if plan.get("review_note"):
                    raise ValueError(plan["review_note"])
                QApplication.clipboard().setText(console_command(plan))
            except ValueError as exc:
                QMessageBox.warning(dialog, _tr("Processing details"), str(exc))

        copy = buttons.addButton(_tr("Copy QGIS command"), QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(copy_command)
    project = QgsProject.instance()
    references = reference_store.read(project)
    if references:
        def add_reference():
            from .agent_library import choose_reference
            item = choose_reference(dialog, references, _tr("Associate a project reference"))
            if item is None:
                return
            try:
                attach_reference(run_id, item, project)
            except ValueError as exc:
                QMessageBox.warning(dialog, _tr("Processing details"), str(exc))
                return
            record.update(find(run_id, project))
            view.setPlainText(_trace_text(record))

        reference_button = buttons.addButton(_tr("Add reference…"), QDialogButtonBox.ButtonRole.ActionRole)
        reference_button.clicked.connect(add_reference)
    choice = ""
    if chat_of is not None:
        def choose(action):
            nonlocal choice
            choice = action
            dialog.accept()

        run = buttons.addButton(_tr("Run again with other inputs"), QDialogButtonBox.ButtonRole.ActionRole)
        run.clicked.connect(lambda: choose("run"))
        if record.get("status") == "succeeded" and record.get("layers"):
            model = buttons.addButton(_tr("Prepare a reusable model"), QDialogButtonBox.ButtonRole.ActionRole)
            model.clicked.connect(lambda: choose("model"))
            if not record.get("omitted"):
                recipe = buttons.addButton(_tr("Save as a recipe"), QDialogButtonBox.ButtonRole.ActionRole)
                recipe.clicked.connect(lambda: choose("recipe"))
    layout.addWidget(buttons)
    try:
        accepted = dialog.exec()
    finally:
        dialog.deleteLater()
    if accepted and chat_of is not None and (chat := chat_of()) is not None and find(run_id) is not None:
        try:
            if choice == "run":
                if refusal := processing_refusal():  # here, where the click was: AGENT may be closed
                    raise ValueError(refusal)
                _review(chat, None, _replay_plan(record), chat._memory_generation)
            elif choice == "model":
                _show_model_from_trace(chat, run_id)
            elif choice == "recipe":
                plan = _replay_plan(record)
                if plan.get("review_note"):
                    raise ValueError(plan["review_note"])
                chat._save_recipe_from_steps([{"tool": "run_algorithm", "label": plan["name"],
                                              "arguments": {key: plan[key] for key in ("algorithm_id", "parameters", "names")}}],
                                             plan["name"])
        except (ValueError, ToolFailure) as exc:
            QMessageBox.warning(parent, _tr("Processing details"), str(exc))


def _show_model_from_trace(chat, run_id):
    from qgis.PyQt.QtWidgets import QInputDialog
    from ...adapters.agent.processing_trace import read
    from ...adapters.agent.settings import load_settings
    from ...adapters.public_api.processing_model_from_runs import from_runs
    from ...core.agent.messages import ToolCallPart, ToolResultPart
    from ...core.agent.tool_catalog import SHOW_CODE

    if chat.chat_busy() or chat._mcp.busy or load_settings().rules.get(SHOW_CODE) == "never":
        raise ValueError(_tr("Processing model review is unavailable in the current Agent settings."))
    generation = chat._memory_generation
    name, okay = QInputDialog.getText(chat.panel, _tr("Prepare a reusable model"), _tr("Model name"),
                                     text="Processing_result")
    if not okay or generation != chat._memory_generation or chat.chat_busy():
        return
    definition = from_runs(read(), run_id, name.strip())
    arguments = {"kind": "model", "name": definition["name"], "definition": definition,
                 "summary": _tr("Built from the recorded Processing inputs and outputs.")}
    answer = chat._show_code_tool(arguments)
    call = ToolCallPart(uuid4().hex, SHOW_CODE, arguments)
    chat._show_code_card(call, ToolResultPart(call.call_id, json.dumps(answer)))


def open_history(parent, chat_of=None):
    from qgis.PyQt.QtWidgets import QInputDialog
    from ...adapters.agent.processing_trace import read

    runs = list(reversed(read()[-50:]))
    labels = [f"{i + 1} · {row.get('name', row.get('algorithm_id', ''))} · {row.get('status', '')}"
              for i, row in enumerate(runs)]
    if labels:
        label, accepted = QInputDialog.getItem(parent, _tr("Processing history"), _tr("Processing run"), labels, editable=False)
        if accepted:
            open_trace(parent, runs[labels.index(label)]["run_id"], chat_of)


class ProcessingLayerAction:
    """Expose the processing journal on layers which are linked to a run."""

    def __init__(self, iface, chat_of):
        self.iface = iface
        self.chat_of = chat_of
        self.action = None

    def start(self):
        if not hasattr(self.iface, "addCustomActionForLayerType"):
            return
        from qgis.core import Qgis
        try:
            from qgis.PyQt.QtGui import QAction
        except ImportError:
            from qgis.PyQt.QtWidgets import QAction

        self.action = QAction(_tr("Processing details"), self.iface.mainWindow())
        self.action.triggered.connect(self._open)
        scope = getattr(Qgis, "LayerType", None)
        suffix = ""
        if scope is None:
            from qgis.core import QgsMapLayerType
            scope, suffix = QgsMapLayerType, "Layer"
        for kind in ("Vector", "Raster", "PointCloud", "Mesh"):
            layer_type = getattr(scope, kind + suffix, None)
            if layer_type is not None:
                self.iface.addCustomActionForLayerType(self.action, "", layer_type, False)
        project = QgsProject.instance()
        self._register(project.mapLayers().values())
        project.layersAdded.connect(self._register)

    def _register(self, layers):
        from ...adapters.agent.processing_trace import LAYER_PROPERTY
        for layer in layers:
            if self.action is not None and layer.customProperty(LAYER_PROPERTY, ""):
                self.iface.addCustomActionForLayer(self.action, layer)

    def _open(self):
        from ...adapters.agent.processing_trace import LAYER_PROPERTY
        layer = self.iface.activeLayer()
        if layer is not None:
            open_trace(self.iface.mainWindow(), layer.customProperty(LAYER_PROPERTY, ""), self.chat_of)

    def shutdown(self):
        if self.action is None:
            return
        try:
            QgsProject.instance().layersAdded.disconnect(self._register)
        except (RuntimeError, TypeError):
            pass
        self.iface.removeCustomActionForLayerType(self.action)
        self.action.deleteLater()
        self.action = None
