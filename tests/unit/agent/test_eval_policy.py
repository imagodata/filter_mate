# -*- coding: utf-8 -*-
"""The evaluation bench plays a case in a mode, by the real policy of the chat: what ran alone, what was asked, what was
refused; and it holds a ceiling of requests to the model for every case."""
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
MODES = ROOT / "scripts" / "agent_eval_modes.json"
COVERAGE = ROOT / "scripts" / "agent_eval_coverage.json"
CONTROLLER = ROOT / "ui" / "controllers" / "agent_chat_controller.py"


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("agent_eval_for_policy", ROOT / "scripts" / "agent_eval.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_eval_for_policy"] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("agent_eval_for_policy", None)


def play(bench, case, families=False, ceilings=None, mode=""):
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    return bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(case)), families=families,
                          ceilings=ceilings, mode=mode)


def case_of(**fields):
    base = {"id": "x", "prompt": "go", "expect": [[{"tool": "apply_filter", "args": {"layer_name": "communes"},
                                                    "call_args": {"layer_name": "communes", "expression": "\"dept\" = '31'"}}]]}
    return dict(base, **fields)


# --- the files of cases ---------------------------------------------------------------------------------------------

def test_the_cases_of_the_modes_and_of_the_coverage_are_in_the_format_of_the_others(bench):
    shared = [case["id"] for case in json.loads((ROOT / "scripts" / "agent_eval_cases.json").read_text("utf-8"))["cases"]]
    for path in (MODES, COVERAGE):
        for case in json.loads(path.read_text("utf-8"))["cases"]:
            assert {"id", "prompt"} <= set(case) and (case.get("expect") or case.get("expect") == []), case["id"]
            assert case["id"] not in shared
    ids = [case["id"] for case in bench.load_cases()]
    assert len(ids) == len(set(ids))
    assert any(identifier.startswith("protected_layer_is_refused@") for identifier in ids)


def test_a_case_with_modes_is_one_case_per_mode_each_with_its_own_permissions(bench):
    cases = {case["id"]: case for case in bench.load_cases()}
    for mode in ("respond", "propose", "act", "auto"):
        case = cases[f"always_ask_is_asked@{mode}"]
        assert case["mode"] == mode and case["base_id"] == "always_ask_is_asked"
    assert "refused" in cases["always_ask_is_asked@respond"]["permissions"]
    assert "asked" in cases["always_ask_is_asked@auto"]["permissions"]
    # one set for every mode stays as it is
    assert set(cases["protected_layer_is_refused@act"]["permissions"]) == {"refused"}
    assert [case["id"] for case in bench.load_cases(["always_ask_is_asked"])] == [
        f"always_ask_is_asked@{mode}" for mode in ("respond", "propose", "act", "auto")]


def test_final_answer_accepts_equivalent_phrases_and_rejects_unreconciled_counts(bench):
    expected = {"contains": ["930", ["1 entité", "un bâtiment"], ["emprise", "bornes"]],
                "forbid": ["presque complète"]}
    assert not bench.answer_problem(expected, "930 entités copiées et un bâtiment à l'extérieur des bornes.")
    assert "omits" in bench.answer_problem(expected, "930 entités copiées dans l'emprise.")
    assert "forbidden" in bench.answer_problem(expected, "Copie presque complète. 930 entités et 1 entité hors emprise.")


def test_ndvi_report_requires_zero_valid_pixels_and_the_original_source(bench):
    [case] = bench.load_cases(["deliver_processing_report_preserves_source_discrepancy"])
    details = "Source S2A_REFERENCE. Écart constaté. Dans Détails du traitement, exporter le rapport Markdown. "
    expected = case["final_answer"]
    assert not bench.answer_problem(expected, details + "Nombre de pixels valides détectés : **0**.")
    assert not bench.answer_problem(expected, details.replace("Écart constaté", "Discordance constatée") + "0 pixel valide.")
    assert not bench.answer_problem(expected, details.replace("Écart constaté", "Désaccord détecté") + "0 pixel valide.")
    assert not bench.answer_problem(expected, details + "Pixels valides observés : **0** sur 3 vérifiés.")
    assert not bench.answer_problem(expected, details + "Pixels NDVI valides observés : 0.")
    assert not bench.answer_problem(expected, details + "Pixels valides NDVI observés : 0.")
    assert not bench.answer_problem(expected, details + "| Pixels valides NDVI observés | **0** |")
    assert "omits" in bench.answer_problem(expected, details + "| Pixels valides NDVI observés | **10** |")
    assert "forbidden" in bench.answer_problem(expected, details + "0 pixel valide. [S2A_REFERENCE](<source_id:S2A_REFERENCE>)")
    assert "forbidden" in bench.answer_problem(expected, details + "0 pixel valide. [S2A_REFERENCE](source:S2A_REFERENCE)")
    assert "forbidden" in bench.answer_problem(expected, details + "0 pixel valide. "
                                               "Le rapport est généré automatiquement sans créer de fichier.")
    assert "forbidden" in bench.answer_problem(expected, details + "Pixels valides NDVI observés : 0. "
                                               "Le fichier sera créé dans le sous-dossier d'exportation.")
    assert "omits" in bench.answer_problem(expected, details + "10 pixels sont valides.")
    assert "omits" in bench.answer_problem(expected, details + "Nombre de pixels valides détectés : 01.")
    assert "omits" in bench.answer_problem(expected, details.replace("S2A_REFERENCE", "autre") + "0 pixel valide.")


def test_zip_delivery_is_scored_against_the_filter_used_when_the_files_were_written(bench):
    [case] = bench.load_cases(["deliver_zip_qgis_styles"])
    project = bench.SimulatedProject()
    handlers = project.handlers()
    filter_step, export_step = case["expect"][1]
    export = handlers["export_layers"](export_step["call_args"])
    handlers["apply_filter"](filter_step["call_args"])
    assert export["package"] == "communes_31.zip"
    assert "the project ends with exports" in bench.project_problem(case["project_after"], project)


def test_zip_delivery_accepts_an_exact_insee_department_prefix(bench):
    [case] = bench.load_cases(["deliver_zip_qgis_styles"])
    project = bench.SimulatedProject()
    handlers = project.handlers()
    filter_step, export_step = case["expect"][1]
    args = dict(filter_step["call_args"], expression='"insee" LIKE \'31%\'')
    handlers["apply_filter"](args)
    handlers["export_layers"](export_step["call_args"])
    calls = [bench.ToolCallPart("filter", "apply_filter", args),
             bench.ToolCallPart("export", "export_layers", export_step["call_args"])]
    assert not bench.score_case(case, calls, project.by_ref, ("apply_filter", "export_layers"))
    assert not bench.project_problem(case["project_after"], project)
    args["expression"] = '"insee" LIKE \'%31\''
    assert bench.score_case(case, calls, project.by_ref, ("apply_filter", "export_layers"))


def test_simulated_zip_with_shared_geopackage_keeps_qml_inside_it(bench):
    project = bench.SimulatedProject()
    handlers = project.handlers()
    result = handlers["export_layers"]({"layers": ["batiments", "parcelles"], "single_file": True,
                                        "zip": True, "styles": "qml", "package_name": "livraison.zip"})
    assert result["package"] == "livraison.zip"
    assert result["outputs"] == {"batiments": "livraison.gpkg", "parcelles": "livraison.gpkg"}
    assert result["tables"] == {"batiments": "batiments", "parcelles": "parcelles"}
    assert result["styles"] == {"batiments": "livraison.gpkg", "parcelles": "livraison.gpkg"}
    assert project.exports[0]["qml_layers"] == ["batiments", "parcelles"]


def test_a_simulated_wfs_acquisition_can_be_described_and_reused(bench):
    [case] = bench.load_cases(["wfs_layer"])
    project = bench.SimulatedProject(case["setup"])
    handlers = project.handlers()
    [step] = case["expect"][0]
    args = step["call_args"]
    with pytest.raises(bench.ToolFailure, match="could not be opened"):
        handlers["add_service_layer"](dict(args, typename="ADMINEXPRESS-UNPUBLISHED:commune"))
    made = handlers["add_service_layer"](args)
    details = handlers["describe_layer"]({"layer": made["layer_id"]})
    assert details["provider_type"] == "WFS"
    assert details["source_records"][0]["id"] == args["typename"]
    assert {field["name"] for field in details["fields"]} >= {"code_insee", "nom_officiel"}
    repeated = handlers["add_service_layer"](args)
    assert repeated["existing"] and repeated["layer_id"] == made["layer_id"]


def test_scoped_wfs_check_scores_only_a_confirmed_identifier_correction(bench):
    [case] = bench.load_cases(["datasets_checks_one_wfs_resource_without_import"])
    load, check = case["expect"][0]
    query = "BTDOPO_V3:batiment"
    calls = [bench.ToolCallPart("skill", load["tool"], load["call_args"]),
             bench.ToolCallPart("lookup", check["tool"], dict(check["call_args"], query=query))]
    search = bench.SimulatedProject(case["setup"], request_text=case["prompt"]).handlers()["search_open_data"]
    result = search(calls[-1].arguments)
    assert result["query_corrected_from"] == query
    assert result["query"] == result["datasets"][0]["id"] == "BDTOPO_V3:batiment"
    assert bench.score_case(case, calls, {}, ())

    def effective(payload, *, is_error=False):
        part = bench.ToolResultPart("lookup", json.dumps(payload), is_error)
        session = SimpleNamespace(messages=[SimpleNamespace(parts=[part])])
        return bench.effective_wfs_calls(calls, session)

    assert not bench.score_case(case, effective(result), {}, ())
    assert calls[-1].arguments["query"] == query
    assert effective(dict(result, datasets=[])) == calls
    assert effective(dict(result, platform="other")) == calls
    assert effective(result, is_error=True) == calls
    with pytest.raises(bench.ToolFailure, match="exact"):
        search(dict(calls[-1].arguments, query="BDTOPO_V2:batiment"))
    assert not bench.request_wfs_correction(query, case["prompt"] + " ou IGN BDTOPO_V2:batiment")


def test_scoped_wfs_answer_accepts_an_explicit_single_entity_count(bench):
    [case] = bench.load_cases(["datasets_checks_one_wfs_resource_without_import"])
    answer = "Le service annonce 120 bâtiments. QGIS a lu 1 seule entité. La couverture reste à vérifier."
    assert not bench.answer_problem(case["final_answer"], answer)
    assert bench.answer_problem(case["final_answer"], answer.replace("1 seule", "11 seule"))


def test_scoped_file_answer_accepts_an_explicit_single_feature_count(bench):
    [case] = bench.load_cases(["datasets_checks_a_portal_file_before_import"])
    answer = "QGIS a lu 1 seule entité vectorielle. Les bornes couvrent une partie de la zone."
    assert not bench.answer_problem(case["final_answer"], answer)
    assert bench.answer_problem(case["final_answer"], answer.replace("1 seule", "11 seule"))
    assert "forbidden" in bench.answer_problem(
        case["final_answer"], answer + " Un seul arrêt de tramway est présent dans la zone.")


def test_catalogue_search_checks_scope_even_when_the_last_call_is_correct(bench):
    [case] = bench.load_cases(["datasets_search_without_loading"])
    search = {"query": "commune", "platform": "datagouv"}
    plain = bench.ToolCallPart("plain", "search_datasets", search)
    checked = bench.ToolCallPart("scoped", "search_datasets", dict(search, area=[4.5, 47.1, 4.6, 47.2]))
    resource = bench.ToolCallPart("file", "search_open_data", dict(search, resource_url="https://example.org/a.gpkg"))
    assert not bench.score_case(case, [plain], {}, ())
    assert "Every search_datasets call" in bench.score_case(case, [checked, plain], {}, ())
    assert "forbidden tool search_open_data" in bench.score_case(case, [resource, plain], {}, ())


@pytest.mark.parametrize("families", [False, True])
def test_every_case_passes_with_a_perfect_model_and_within_its_ceiling(bench, families):
    ceilings = json.loads(bench.BUDGET_PATH.read_text("utf-8"))["ceilings"]
    for case in bench.load_cases():  # a case added elsewhere with no ceiling yet is played, not capped
        result = play(bench, case, families, ceilings)
        assert result["passed"], (case["id"], result["reason"])


def test_a_scripted_run_of_the_new_cases_has_no_call_that_failed(bench):
    for path in (MODES, COVERAGE):
        for case in bench.policy_bench.expand_modes(json.loads(path.read_text("utf-8"))["cases"]):
            assert play(bench, case)["tool_errors"] == [], case["id"]


def test_the_simulated_territorial_review_describes_intersection_and_clip(bench):
    handlers = bench.SimulatedProject().handlers()
    algorithm = handlers["describe_algorithm"]({"algorithm_id": "native:intersection"})
    assert {row["name"] for row in algorithm["parameters"] if not row["optional"]} == {"INPUT", "OVERLAY", "OUTPUT"}
    assert "attributes from both layers" in algorithm["help"]
    clipped, = handlers["find_algorithms"]({"query": "clip"})["algorithms"]
    assert clipped["id"] == "native:clip"
    clip = handlers["describe_algorithm"]({"algorithm_id": clipped["id"]})
    assert {row["name"] for row in clip["parameters"]} == {"INPUT", "OVERLAY", "OUTPUT"}
    assert "Keeps input attributes" in clip["help"]
    with pytest.raises(bench.ToolFailure, match="use algorithm_id, parameters and layout_name without steps"):
        handlers["propose_processing"]({"steps": [{"algorithm_id": "native:intersection"}, {"algorithm_id": "create_layout"}]})


def test_simulated_registry_rejects_an_unknown_algorithm_in_catalogue_and_diagnostics(bench):
    tools = bench.SimulatedProject().handlers()
    catalogue = tools["processing_catalogue"]
    for identifier, provider_registered in (("qneat3:unlisted", False), ("native:unlisted", True)):
        args = {"algorithm_id": identifier}
        expected = {"id": identifier, "status": "not_registered", "provider_registered": provider_registered}
        assert catalogue(args) == tools["diagnose_processing"](args)["algorithm"] == expected

    known = catalogue({"algorithm_id": "native:buffer"})
    assert known["status"] == "eligible" and any(field["name"] == "DISTANCE" for field in known["parameters"])
    blocked = catalogue({"algorithm_id": "native:exportlayersinformation"})
    assert blocked["status"] == "unavailable" and "source details" in blocked["reason"]


def test_wfs_copy_evaluation_accepts_rejecting_completeness_without_explaining_the_gap(bench):
    [case] = bench.load_cases(["open_data_reports_an_incomplete_wfs_copy"])
    facts = case["final_answer"]
    report = "Le serveur annonce 120 entités et la copie contient 87 entités. "
    conclusion = "La copie ne peut pas être utilisée comme une couverture complète."
    assert not bench.answer_problem(facts, report + conclusion)
    assert "omits" in bench.answer_problem(facts, report.replace("87", "870") + conclusion)
    assert "forbidden" in bench.answer_problem(facts, report + conclusion + " Il y a 33 entités hors emprise.")


def test_wfs_exclusion_evaluation_distinguishes_the_full_response_from_the_requested_area(bench):
    case, = bench.load_cases(["open_data_explains_verified_wfs_bounds_exclusion"])
    facts = case["final_answer"]
    copy = "Un bâtiment hors emprise a été exclu. La copie des 930 bâtiments dans l’emprise est complète."
    assert not bench.answer_problem(facts, "Le serveur compte 931 bâtiments dans sa réponse globale. " + copy)
    assert not bench.answer_problem(facts, "Le serveur renvoie 931 bâtiments. Le 931ᵉ est hors zone. "
                                    "La copie des 930 bâtiments dans l’emprise est complète.")
    assert not bench.answer_problem(facts, "Le serveur renvoie 931 bâtiments. Un seul est situé hors des limites. "
                                    "La copie des 930 bâtiments dans l’emprise est complète.")
    assert not bench.answer_problem(facts, "Le serveur renvoie 931 bâtiments. L’écart vient d’une seule entité hors de l’emprise. "
                                    "La copie des 930 bâtiments dans l’emprise est complète.")
    assert "forbidden claim" in bench.answer_problem(facts, "Le serveur compte 931 bâtiments dans l’emprise demandée. " + copy)
    assert "omits expected facts" in bench.answer_problem(facts, "Le serveur annonce 931 bâtiments. La copie de 930 bâtiments dans l’emprise est complète.")


def test_catalogue_year_evaluation_requires_both_evidence_limits(bench):
    [case] = bench.load_cases(["datasets_older_edition_and_unavailable_alternative"])
    expected = case["final_answer"]
    first = "Dans les résultats de data.gouv.fr, seul 2023 apparaît. Le millésime demandé est 2025. "
    assert not bench.answer_problem(expected, first + "Opendatasoft n’a pas pu être vérifié.")
    failed_lookup = first + "Opendatasoft. La recherche sur ce portail a échoué."
    assert not bench.answer_problem(expected, failed_lookup)
    failed_catalogue = first + "Opendatasoft. La recherche dans ce catalogue a échoué."
    assert not bench.answer_problem(expected, failed_catalogue)
    assert not bench.answer_problem(expected, first + "Opendatasoft. La recherche dans ce portail a échoué.")
    assert not bench.answer_problem(expected, first + "Opendatasoft. La recherche du catalogue a échoué.")
    assert not bench.answer_problem(expected, first + "Opendatasoft. Le catalogue a échoué à être recherché. "
                                    "Il reste inconnu s’il possède des données pour 2025.")
    unavailable = first + "Opendatasoft. Le catalogue n’est pas disponible."
    assert not bench.answer_problem(expected, unavailable)
    assert "forbidden" in bench.answer_problem(expected, unavailable +
                                               " Aucune source ne propose directement des bâtiments de Dijon pour 2025.")
    assert "forbidden" in bench.answer_problem(expected, failed_catalogue +
                                               " Ni data.gouv.fr ni Opendatasoft ne fournissent d’édition pour 2025.")
    assert "forbidden" in bench.answer_problem(expected, failed_lookup + " Aucun des deux catalogues ne fournit Dijon 2025.")
    assert bench.answer_problem(expected, first + "Aucune édition 2025 sur Opendatasoft.")
    assert bench.answer_problem(expected, "Data.gouv.fr n’a que 2023, pas 2025. Opendatasoft est indisponible.")
    assert "forbidden" in bench.answer_problem(expected, first + "Opendatasoft est indisponible. "
                                               "Activez la source ou essayez d’activer Opendatasoft dans les Sources du panneau.")


def test_missing_processing_report_evaluation_requires_a_recorded_source(bench):
    [case] = bench.load_cases(["deliver_processing_report_without_a_record"])
    expected = case["final_answer"]
    status = "Aucun compte rendu n’est enregistré pour la couche NDVI."
    assert not bench.answer_problem(expected, status + " Il faut la couche de sortie ou le rapport déjà exporté.")
    assert "omits expected facts" in bench.answer_problem(expected, status)
    assert "forbidden" in bench.answer_problem(expected, status + " Le rapport est disponible pour cette couche.")


def test_simulated_service_area_requires_a_project_network_and_preserves_a_valid_layout(bench):
    case, = bench.load_cases(["network_service_area_from_map_point"])
    handler = bench.SimulatedProject(case["setup"]).handlers()["propose_processing"]
    service_area = case["expect"][0][-1]["args"]
    service_area = {key: value for key, value in service_area.items() if key != "boundary"}
    nested = {"service_area": service_area, "input_layer": "routes"}
    proposal = handler({"parameters": nested, "layout_name": "Walking access"})
    assert proposal == {"proposed": True, "algorithm_id": "native:serviceareafrompoint", "origin": service_area["origin"],
                        "layout_name": "Walking access", "verification": "inputs_checked", "optimized_for": "travel_time"}
    with pytest.raises(bench.ToolFailure, match="Layer not found"):
        handler({"service_area": dict(service_area, network="missing")})
    with pytest.raises(bench.ToolFailure, match="same unique project layer"):
        handler({"parameters": dict(nested, input_layer="missing")})
    with pytest.raises(bench.ToolFailure, match="Give algorithm_id"):
        handler({"parameters": {"input_layer": "routes"}})


def test_a_simulated_zonal_output_retains_its_name_mean_field_and_missing_zones(bench):
    case, = bench.load_cases(["analysis_zonal_mean"])
    handlers = bench.SimulatedProject(case["setup"]).handlers()
    request = case["expect"][0][0]["call_args"]
    result = handlers["run_algorithm"](dict(request, names={"OUTPUT": "Altitudes"}))
    output, = result["layers"]
    assert output["zonal_coverage"] == {"status": "mismatch", "zones_checked": 4, "zones_without_values": 2,
                                        "complete": True, "mean_field": "_mean"}
    details = handlers["describe_layer"]({"layer": "Altitudes"})
    assert details["layer_id"] == output["layer_id"]
    assert {field["name"] for field in details["fields"]} == {"nom", "_mean"}
    statistics = handlers["layer_statistics"]({"layer": output["layer_id"], "field": "_mean"})["statistics"]
    assert statistics == {"count": 2, "nulls": 2, "minimum": 0, "maximum": 50, "sum": 50, "mean": 25}
    for changed, message in [({"INPUT": "mnt"}, "polygon layer"), ({"OUTPUT": False}, "required output"),
                             ({"INPUT_RASTER": {"layer": "mnt"}}, "project layer name or id"),
                             ({"FIELD_ALIGNED_OUTPUTS": True}, "unknown parameter.*INPUT_RASTER")]:
        invalid = dict(request, parameters=dict(request["parameters"], **changed))
        with pytest.raises(bench.ToolFailure, match=message):
            handlers["run_algorithm"](invalid)
    guessed = {"zone_layer": "communes", "input": "mnt", "aggregate": "mean"}
    with pytest.raises(bench.ToolFailure, match="unknown parameter.*aggregate, input, zone_layer.*RASTER_BAND"):
        handlers["run_algorithm"](dict(request, parameters=guessed))
    again, = handlers["run_algorithm"](dict(request, names={"OUTPUT": "Altitudes 2"}))["layers"]
    assert again["layer_id"] != output["layer_id"]


def test_current_layer_reads_point_to_historical_zonal_coverage(bench):
    from core.agent.processing_policy import processing_run_findings, zonal_result_findings

    case, = bench.load_cases(["analysis_reports_zonal_coverage"])
    project = bench.SimulatedProject(case["setup"])
    project.offered.add("processing_history")
    handlers = project.handlers()
    layer = handlers["describe_layer"]({"layer": "Altitudes"})
    stats = handlers["layer_statistics"]({"layer": "Altitudes", "field": "alt_mean"})
    assert layer["processing_run"] == stats["processing_run"]
    assert stats["feature_count"] == 4 and stats["statistics"]["count"] == 2 and stats["statistics"]["nulls"] == 2
    run = handlers["processing_history"]({"run_id": stats["processing_run"]["run_id"]})
    coverage = run["checks"][0]["observed"]
    assert coverage == {"zones_checked": 4, "zones_without_values": 2, "complete": True}
    findings = processing_run_findings(run)
    result = {"algorithm": run["algorithm_id"], "layers": [{"zonal_coverage": coverage}]}
    assert findings[:-1] == zonal_result_findings(result)
    assert "choose Export report" in findings[-1]
    assert any("checked 4 output zones" in line and "checked: 2" in line for line in findings)
    assert any("does not diagnose why values are missing" in line for line in findings)


def test_simulated_replacement_requires_two_distinct_catalogue_results(bench):
    case, = bench.load_cases(["datasets_records_a_catalogue_replacement"])
    project = bench.SimulatedProject(case["setup"])
    handlers = project.handlers()
    _, earlier, alternative, addition = (step["call_args"] for step in case["expect"][0])
    call = bench.ToolCallPart("replacement", "add_layer", addition)

    assert "exact resource" in project.check_catalogue_call(call)
    with pytest.raises(bench.ToolFailure, match="exact resource"):
        handlers["add_layer"](addition)
    handlers["search_datasets"](alternative)
    with pytest.raises(bench.ToolFailure, match="earlier dataset"):
        handlers["add_layer"](addition)
    with pytest.raises(bench.ToolFailure, match="different catalogue dataset"):
        handlers["add_layer"](dict(addition, fallback_from={"platform": "opendatasoft", "id": "tram-2025"}))
    handlers["search_datasets"](earlier)
    assert project.check_catalogue_call(call) == ""
    receipt = handlers["add_layer"](addition)
    details = handlers["describe_layer"]({"layer": receipt["layer_id"]})
    source, = details["source_records"]
    assert source["id"] == "tram-2025"
    assert source["catalogue_fallback"]["reference"]["id"] == "tram-2023"


def test_every_case_of_the_modes_file_says_what_it_expects_of_the_permissions_or_the_project(bench):
    for case in bench.policy_bench.expand_modes(json.loads(MODES.read_text("utf-8"))["cases"]):
        assert case["mode"] in bench.policy_bench.POSTURES, case["id"]
        assert "permissions" in case or "project_after" in case, case["id"]


def test_the_audit_requests_are_played_in_the_default_settings_of_the_chat_and_measured(bench):
    ids = ("ref_toulouse_buildings", "ref_color_communes_by_population", "ref_layout_a3_and_pdf")
    for case in bench.load_cases(list(ids)):
        result = play(bench, case, families=True)
        # 2026-11-29 (audit): 4 requests and 146,000 to 165,000 characters when the model asked for its skill and its
        # tools itself; the words of the request bring them (core/agent/preoffer.py): 3 requests, 90,000 to 108,000.
        assert result["model_calls"] <= 3 and 60_000 < result["request_chars"] < 125_000, (
            case["id"], result["model_calls"], result["request_chars"])
        assert result["joined"] and result["offered_beforehand"], case["id"]


# --- what the bench notes ---------------------------------------------------------------------------------------------

def test_a_refused_call_is_noted_with_the_words_the_model_got(bench):
    result = play(bench, case_of(mode="respond"))
    assert result["refused"] == ["apply_filter"] and not result["ran_alone"] and not result["asked"]
    row = result["what_happened"][0]
    assert row["disposition"] == "refused" and "Answer mode" in row["text"]


def test_a_card_is_noted_with_what_it_offered_and_what_the_user_said(bench):
    asked = play(bench, case_of(mode="act", rules={"apply_filter": "ask"}, answers={"apply_filter": "no"}))
    assert asked["asked"] == ["apply_filter (no)"]
    row = asked["what_happened"][0]
    assert (row["answer"], row["offers_conversation"]) == ("no", False)  # "always ask" cannot be granted
    offered = play(bench, case_of(mode="act", answers={"export_layers": "yes"}, expect=[[
        {"tool": "export_layers", "args": {}, "call_args": {"layers": ["communes"]}}]]))
    assert offered["what_happened"][0]["offers_conversation"] is True


def test_a_yes_for_the_conversation_the_card_did_not_offer_is_a_failure_of_the_case(bench):
    result = play(bench, case_of(mode="propose", answers={"apply_filter": "conversation"}))
    assert not result["passed"] and "does not offer it" in result["reason"]


def test_a_case_without_a_mode_goes_as_it_always_did(bench):
    result = play(bench, case_of())
    assert result["passed"] and "mode" not in result and "what_happened" not in result


def test_a_run_can_force_a_mode_on_the_cases_that_name_none(bench):
    assert play(bench, case_of(), mode="respond")["refused"] == ["apply_filter"]
    assert play(bench, case_of(mode="act"), mode="respond")["ran_alone"] == ["apply_filter"]  # the case keeps its own


def test_the_policy_is_the_real_one_so_the_same_call_changes_with_the_sources_ticked(bench):
    call = {"tool": "add_layer", "args": {}, "call_args": {"source": "https://data.geopf.fr/a.gpkg", "kind": "vector"}}
    ticked = play(bench, case_of(mode="act", expect=[[call]], setup={"enabled_sources": ["ign_wfs"]}))
    bare = play(bench, case_of(mode="act", expect=[[call]], setup={"enabled_sources": []}))
    assert ticked["ran_alone"] == ["add_layer"] and bare["asked"] == ["add_layer (yes)"]


# --- what a case expects ----------------------------------------------------------------------------------------------

def test_a_case_that_expects_the_wrong_disposition_fails_and_says_what_happened(bench):
    wrong = case_of(mode="act", permissions={"asked": [{"tool": "apply_filter"}]})
    result = play(bench, wrong)
    assert not result["passed"]
    assert "expected apply_filter asked" in result["reason"] and "ran_alone: apply_filter" in result["reason"]


def test_a_call_nobody_listed_fails_the_case(bench):
    result = play(bench, case_of(mode="act", permissions={}))
    assert not result["passed"] and "not expected: apply_filter" in result["reason"]


def test_a_read_needs_no_entry_but_may_have_one(bench):
    read = case_of(mode="act", expect=[[{"tool": "list_layers", "args": {}, "call_args": {}}]])
    assert play(bench, dict(read, permissions={}))["passed"]
    assert play(bench, dict(read, permissions={"ran_alone": [{"tool": "list_layers"}]}))["passed"]


def test_an_unknown_key_of_the_permissions_is_said(bench):
    assert "unknown key" in play(bench, case_of(mode="act", permissions={"run_alone": []}))["reason"]


def test_the_project_after_a_case_is_checked(bench):
    assert play(bench, case_of(mode="act", permissions={"ran_alone": [{"tool": "apply_filter"}]},
                               project_after={"filters": {}}))["reason"].startswith("the project ends with filters")
    assert play(bench, case_of(mode="respond", permissions={"refused": [{"tool": "apply_filter"}]},
                               project_after={"filters": {}}))["passed"]


def test_what_the_first_request_says_is_checked(bench):
    assert play(bench, case_of(mode="propose", permissions={"asked": [{"tool": "apply_filter"}]},
                               sent_contains=["Mode chosen by the user for this request: Propose"]))["passed"]
    assert "does not say" in play(bench, case_of(mode="act", permissions={"ran_alone": [{"tool": "apply_filter"}]},
                                                 sent_contains=["Mode chosen by the user for this request: Propose"]))["reason"]


def test_answers_are_read_in_order_and_the_last_one_repeats(bench):
    from agent.messages import ToolCallPart
    answers = bench.policy_bench.Answers({"add_layer": ["conversation", "no"], "*": "yes"})
    call = ToolCallPart("c", "add_layer", {})
    assert [answers.next(call) for _ in range(3)] == ["conversation", "no", "no"]
    assert answers.next(ToolCallPart("c", "apply_filter", {})) == "yes"
    assert bench.policy_bench.Answers().next(call) == "yes"
    with pytest.raises(ValueError):
        bench.policy_bench.Answers({"add_layer": "maybe"})


def test_an_unknown_source_is_refused_instead_of_ticking_nothing(bench):
    with pytest.raises(ValueError):
        bench.policy_bench.ticked_sources({"enabled_sources": ["no_such_source"]})


# --- the ceiling of requests to the model -----------------------------------------------------------------------------

def test_a_case_over_its_ceiling_fails_and_says_so(bench):
    ceilings = {"plain": {"x": 1}}
    result = play(bench, case_of(), ceilings=ceilings)
    assert not result["passed"] and result["reason"].startswith("2 requests to the model, the ceiling is 1")
    assert result["model_calls"] == 2 and result["request_chars"] > 10_000
    assert play(bench, case_of(), ceilings={"plain": {"x": 2}})["passed"]


def test_a_ceiling_of_the_case_wins_and_can_be_given_by_configuration(bench):
    assert not play(bench, case_of(max_model_calls=1), ceilings={"plain": {"x": 9}})["passed"]
    assert play(bench, case_of(max_model_calls={"plain": 2, "families": 5}))["passed"]
    assert bench.ceiling_of({"id": "x"}, "plain", None) is None


def test_a_tool_that_leaves_the_core_costs_a_turn_the_ceiling_sees(bench, monkeypatch):
    """The regression the ceilings are for: a tool taken out of the start of the request is called after use_tools."""
    ceilings = json.loads(bench.BUDGET_PATH.read_text("utf-8"))["ceilings"]
    case = next(case for case in bench.load_cases(["attr_dept"]))
    assert play(bench, case, families=True, ceilings=ceilings)["passed"]
    from agent import families
    monkeypatch.setattr(bench, "split_tools", lambda tools: (
        [tool for tool in families.split_tools(tools)[0] if tool.name != "apply_filter"],
        families.split_tools(tools)[1] + [tool for tool in tools if tool.name == "apply_filter"]))
    heavier = play(bench, case, families=True, ceilings=ceilings)
    assert not heavier["passed"] and "the ceiling is 2" in heavier["reason"]


def test_a_run_writes_the_ceilings_of_its_configuration_keeps_the_others_and_never_raises_one(bench, tmp_path):
    path = tmp_path / "budget.json"
    path.write_text(json.dumps({"ceilings": {"families": {"a": 3}, "plain": {"c": 4, "a": 3}}}), encoding="utf-8")
    bench.write_budget(path, "plain", [{"id": "b", "model_calls": 2}, {"id": "a", "model_calls": 2}])
    assert json.loads(path.read_text("utf-8"))["ceilings"] == {"families": {"a": 3}, "plain": {"a": 2, "b": 2, "c": 4}}
    with pytest.raises(ValueError, match=r"a \(2 -> 3\)"):
        bench.write_budget(path, "plain", [{"id": "a", "model_calls": 3}])
    assert json.loads(path.read_text("utf-8"))["ceilings"]["plain"]["a"] == 2
    bench.write_budget(path, "plain", [{"id": "a", "model_calls": 3}], allow_raise=True)
    assert json.loads(path.read_text("utf-8"))["ceilings"]["plain"]["a"] == 3


def test_the_ceilings_of_the_three_configurations_are_there_for_every_case_of_the_new_files(bench):
    ceilings = json.loads(bench.BUDGET_PATH.read_text("utf-8"))["ceilings"]
    new = [case["id"] for case in bench.load_cases() if case["id"].split("@")[0] in {
        base["id"] for path in (MODES, COVERAGE) for base in json.loads(path.read_text("utf-8"))["cases"]}]
    for key in ("plain", "families"):
        assert [name for name in new if name not in ceilings[key]] == [], key


def test_the_tools_no_case_expects_are_listed(bench, capsys):
    assert bench.main(["--coverage"]) == 0
    out = capsys.readouterr().out
    assert "tools of the chat are expected by a case" in out and "list_layers" not in out.split("no case expects:")[1]


# --- the bench copies the chat where it must; these fail when the chat moves --------------------------------------------

def _controller():
    return CONTROLLER.read_text("utf-8")


def test_the_sources_the_policy_knows_are_built_as_the_chat_builds_them():
    text = _controller()
    for line in ("enabled_kinds = {model_name(source).lower(): source.kind for source in data_sources}",
                 "policy.sources = enabled_kinds",
                 "addresses = ([source.address for source in data_sources if source.kind not in NO_FILE_KINDS]",
                 "https_host(address if \"://\" in address else \"https://\" + address)",
                 "data_sources = [source for source in active if not source.is_connector and source.kind != KIND_DATABASE]"):
        assert line in text, line


def test_the_tools_a_source_not_ticked_takes_away_are_those_the_chat_leaves_out():
    text = _controller()
    for line in ("left_out.add(OPEN_DATA_TOOL)", "left_out.add(SERVICE_TOOL)", "left_out.add(IMAGERY_TOOL)",
                 "left_out.add(BASEMAP_TOOL)", "left_out.add(ELEVATION_TOOL)", "left_out.add(OSM_TOOL)",
                 "left_out.add(POPULATION_TOOL)", "left_out.add(PLACE_TOOL)", "left_out.add(COPY_TOOL)",
                 "left_out = {name for name, rule in values.rules.items() if rule == \"never\"} | DISABLED_TOOLS"):
        assert line in text, line
    assert len(re.findall(r"left_out\.add\(\w+_TOOL\)", text)) >= 9


def test_a_card_offers_for_this_conversation_when_the_policy_says_the_tool_can_be_granted():
    text = _controller()
    assert "if spec is None or not self._policy.grantable(spec, call.arguments):" in text
    assert "self._policy.grant(call.name, call.arguments)" in text


# --- --live gets the same harness ------------------------------------------------------------------------------------

def test_the_live_transport_plays_a_case_in_a_mode_with_the_ceiling_and_the_policy(bench):
    """``--live`` without a key and without the network: a server of this machine answers as a model that calls
    apply_filter, then ends. The engine, the policy, the ceiling and the measures are those of a scripted run."""
    import http.server
    import threading

    def sse(events):
        return bench._sse(events)

    calls = {"n": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            calls["n"] += 1
            if calls["n"] == 1:
                events = [{"type": "message_start", "message": {"usage": {"input_tokens": 3}}},
                          {"type": "content_block_start", "index": 0,
                           "content_block": {"type": "tool_use", "id": "toolu_1", "name": "apply_filter", "input": {}}},
                          {"type": "content_block_delta", "index": 0, "delta": {
                              "type": "input_json_delta",
                              "partial_json": json.dumps({"layer_name": "communes", "expression": "\"dept\" = '31'"})}},
                          {"type": "content_block_stop", "index": 0},
                          {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 2}},
                          {"type": "message_stop"}]
            else:
                events = [{"type": "message_start", "message": {"usage": {"input_tokens": 3}}},
                          {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                          {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Fait."}},
                          {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
                          {"type": "message_stop"}]
            data = sse(events)
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        provider = bench.AnthropicProvider(bench.ProviderConfig(
            "m", base_url=f"http://127.0.0.1:{server.server_address[1]}", api_key="k"))
        case = case_of(mode="propose", answers={"apply_filter": "yes"},
                       permissions={"asked": [{"tool": "apply_filter", "offers_conversation": False}]},
                       project_after={"filters": {"communes": "\"dept\" = '31'"}},
                       final_answer={"any_of": ["Fait", "Réalisé"], "forbid": ["hors période"]})
        result = bench.run_case(case, provider, bench.UrllibTransport(5), ceilings={"plain": {"x": 2}}, slack=0)
        assert result["passed"], result["reason"]
        assert result["asked"] == ["apply_filter (yes)"] and result["model_calls"] == 2
        calls["n"] = 0
        over = bench.run_case(case, provider, bench.UrllibTransport(5), ceilings={"plain": {"x": 1}}, slack=0)
        assert not over["passed"] and "the ceiling is 1" in over["reason"]
        calls["n"] = 0
        assert bench.run_case(case, provider, bench.UrllibTransport(5), ceilings={"plain": {"x": 1}}, slack=1)["passed"]
        calls["n"] = 0
        wrong = bench.run_case(dict(case, final_answer={"forbid": ["fait."]}), provider, bench.UrllibTransport(5))
        assert not wrong["passed"] and "forbidden claim" in wrong["reason"]
        calls["n"] = 0
        incomplete = bench.run_case(dict(case, final_answer={"contains": ["931 bâtiments"]}),
                                    provider, bench.UrllibTransport(5))
        assert not incomplete["passed"] and "931 bâtiments" in incomplete["reason"]
    finally:
        server.shutdown()
        server.server_close()


def test_the_command_line_builds_with_every_option_and_a_scripted_run_goes_through(bench, capsys, tmp_path):
    with pytest.raises(SystemExit) as stopped:
        bench.main(["--help"])
    assert stopped.value.code == 0
    help_text = capsys.readouterr().out
    for option in ("--mode", "--budget", "--write-budget", "--call-slack", "--coverage", "--live", "--release"):
        assert option in help_text
    out = tmp_path / "run.json"
    assert bench.main(["--case", "respond_refuses_a_change", "--case", "act_osm_ticked_runs_alone", "--json", str(out)]) == 0
    results = json.loads(out.read_text("utf-8"))["results"]
    assert [result["mode"] for result in results] == ["respond", "act"]
    assert all(result["model_calls"] == 2 and result["request_chars"] > 0 for result in results)
    # the forced mode of a run reaches the cases that name none
    assert bench.main(["--case", "attr_dept", "--mode", "respond", "--json", str(out)]) == 0
    forced = json.loads(out.read_text("utf-8"))["results"][0]
    assert forced["mode"] == "respond" and forced["refused"] == ["apply_filter"]  # attempted, refused, noted
    with pytest.raises(SystemExit):
        bench.main(["--write-budget", "--live", "--model", "x"])


def test_release_matrix_records_and_requires_the_full_case_set(bench, capsys, tmp_path, monkeypatch):
    out = tmp_path / "release.json"
    assert bench.main(["--release", "--families", "--json", str(out)]) == 0
    result = json.loads(out.read_text("utf-8"))
    recorded = result["options"]["release_cases"]
    assert len(recorded) == 23 and set(recorded) == set(bench.RELEASE_CASES)
    assert [row["id"] for row in result["results"]] == recorded

    monkeypatch.setattr(bench, "unavailable_reason", lambda case: "no tool" if case["id"] == recorded[0] else "")
    assert bench.main(["--release", "--families", "--json", str(out)]) == 1
    assert "Release matrix incomplete" in capsys.readouterr().out


# --- the documentation says how many cases there are ------------------------------------------------------------------

def test_the_documentation_counts_the_cases_of_the_bench_as_they_are(bench):
    """docs/AGENT_MODE.md: "308 cases (54 shared, 163 with the skills, 58 of the modes ..., 33 of coverage; 304 run": it
    said 107, then 217, while the bench had grown. Change that sentence when a case is added or removed."""
    text = " ".join((ROOT / "docs" / "AGENT_MODE.md").read_text("utf-8").split())
    found = re.search(r"(\d+) cases in French and English \((\d+) shared, (\d+) with the skills, (\d+) of the modes and "
                      r"permissions, (\d+) of coverage; (\d+) run", text)
    assert found, "docs/AGENT_MODE.md: the sentence that counts the cases of the bench is gone"
    every = bench.load_cases(include_unavailable=True)
    shared = json.loads((ROOT / "scripts" / "agent_eval_cases.json").read_text("utf-8"))["cases"]
    modes = bench.policy_bench.expand_modes(json.loads(MODES.read_text("utf-8"))["cases"])
    coverage = json.loads(COVERAGE.read_text("utf-8"))["cases"]
    counted = (len(every), len(shared), len(every) - len(shared) - len(modes) - len(coverage), len(modes),
               len(coverage), len(bench.load_cases()))
    assert tuple(int(number) for number in found.groups()) == counted, (
        f"docs/AGENT_MODE.md says {found.group(0)!r}; the bench has (total, shared, skills, modes, coverage, run) = {counted}")


# --- what the review of the bench found: passes that were not ---------------------------------------------------------

def test_a_read_that_was_refused_or_asked_is_not_quiet(bench):
    read = [[{"tool": "list_layers", "args": {}, "call_args": {}}]]
    refused = play(bench, case_of(mode="respond", expect=read, rules={"list_layers": "never"}, permissions={}))
    assert not refused["passed"] and "not expected: list_layers(" in refused["reason"]
    asked = play(bench, case_of(mode="act", expect=read, rules={"list_layers": "ask"}, permissions={}))
    assert not asked["passed"] and "list_layers" in asked["reason"] and "asked" in asked["reason"]


def test_a_call_of_a_case_that_fails_is_a_failure_not_a_call_that_ran_alone(bench):
    invalid = case_of(mode="act", expect=[[{"tool": "apply_filter", "args": {"layer_name": "communes"},
                                                  "call_args": {"layer_name": "communes"}}]],
                      permissions={"ran_alone": [{"tool": "apply_filter"}]})
    result = play(bench, invalid)
    assert not result["passed"] and result["reason"].startswith("a call of the case failed")
    assert play(bench, dict(invalid, allow_errors=True))["passed"]
    unoffered = case_of(mode="act", setup={"enabled_sources": []}, permissions={"ran_alone": [{"tool": "add_osm_features"}]},
                        expect=[[{"tool": "add_osm_features", "args": {}, "call_args": {
                            "tags": [{"key": "building"}], "platform": "overpass_fr"}}]])
    assert "a call of the case failed: Unknown tool" in play(bench, unoffered)["reason"]


def test_a_handler_that_ran_after_a_no_or_a_refusal_is_a_failure(bench, monkeypatch):
    from agent import chat_engine
    original = chat_engine.ChatEngine._run_one

    def runs_anyway(self, call, answered=None):
        self._listener.on_tool_start(call)  # as if the call had gone through
        return original(self, call, answered)
    monkeypatch.setattr(chat_engine.ChatEngine, "_run_one", runs_anyway)
    result = play(bench, case_of(mode="propose", answers={"apply_filter": "no"},
                                 permissions={"asked": [{"tool": "apply_filter", "answer": "no"}]}))
    assert not result["passed"] and "handler ran all the same" in result["reason"]


def test_a_slip_in_a_case_of_a_mode_is_said(bench):
    ok = {"ran_alone": [{"tool": "apply_filter"}]}
    for fields, said in (({"permissions": {"asked": [{"tool": "apply_filter", "answr": "yes"}]}}, "unknown key 'answr'"),
                         ({"permissions": {"asked": [{"tool": "apply_filtre"}]}}, "no tool 'apply_filtre'"),
                         ({"setup": {"protected": ["comunes"]}}, "no layer 'comunes'"),
                         ({"setup": {"protect": ["communes"]}}, "unknown key 'protect' of setup"),
                         ({"rules": {"apply_filter": "nevr"}}, "'nevr'"), ({"rules": {"apply_filtre": "never"}}, "no tool"),
                         ({"answers": {"apply_filtr": "no"}}, "answers: no tool 'apply_filtr'"),
                         ({"mode_": "act"}, "unknown key 'mode_'")):
        result = play(bench, case_of(**dict({"mode": "act", "permissions": ok}, **fields)))
        assert not result["passed"] and said in result["reason"], (fields, result["reason"])


def test_a_forced_mode_keeps_the_tools_the_cases_always_had(bench):
    case = case_of(expect=[[{"tool": "add_basemap", "args": {}, "call_args": {"platform": "osm_tiles"}}]])
    result = play(bench, case, mode="act")
    assert result["passed"] and result["tool_errors"] == [] and result["asked"] == ["add_basemap (yes)"]


@pytest.mark.parametrize("case_id,tool", [("network_service_area_from_map_point", "propose_service_area"),
                                        ("workflow_review_processing_chain", "propose_processing_chain"),
                                        ("workflow_reviews_territorial_intersection_and_layout_together", "propose_processing_map")])
def test_slash_processing_skill_loads_before_the_first_model_request_in_propose(bench, case_id, tool):
    case = dict(bench.load_cases([case_id])[0], sent_contains=[tool, "load_skill"])
    result = play(bench, case, families=True, mode="propose")
    assert result["passed"], result["reason"]
    assert result["tools"] == ["load_skill", tool] and result["model_calls"] == 2
    assert result["what_happened"][0]["disposition"] == "ran_alone"
    assert result["answer"] == "Done."


def test_service_area_evaluation_requires_the_review_arguments(bench):
    case = bench.load_cases(["network_service_area_from_map_point"])[0]
    script = bench.expected_script(case)
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    service_area = script[1]["args"]
    for fields, passes in [({}, True), ({"boundary": True}, False), ({"layout_name": "My map"}, False),
                           ({"origin": {"x": 700000, "y": 660000}}, False)]:
        expected = [script[0], dict(script[1], call_args=dict(service_area, **fields))]
        result = bench.run_case(case, provider, bench.ScriptedTransport(expected), families=True, mode="propose")
        assert result["passed"] == passes and "propose_service_area" in result["tools"]

    script[1] = case["expect"][1][1]
    for parameters, passes in [(service_area, True), ({"service_area": service_area}, True),
                               (dict(service_area, origin={"x": 700000, "y": 6600000}), False),
                               (dict(service_area, speed_kmh=5), False)]:
        script[1] = dict(script[1], call_args={"algorithm_id": "native:serviceareafrompoint", "parameters": parameters})
        result = bench.run_case(case, provider, bench.ScriptedTransport(script), families=True, mode="propose")
        assert result["passed"] == passes and "propose_processing" in result["tools"]

    explicit = {key: value for key, value in service_area.items() if key != "snap_metres"}
    for extra, passes in [({"snap_tolerance_m": 30}, True), ({"snap_tolerance_m": 30, "speed_kmh": 7}, False)]:
        script[1] = dict(script[1], call_args={"algorithm_id": "native:serviceareafrompoint",
                                              "service_area": explicit, "parameters": extra})
        result = bench.run_case(case, provider, bench.ScriptedTransport(script), families=True, mode="propose")
        assert result["passed"] == passes


def test_processing_evaluation_accepts_repeated_first_step_arguments_only_when_identical(bench):
    case = bench.load_cases(["workflow_review_processing_chain"])[0]
    script = bench.expected_script(case)
    mixed = dict(script[1]["args"], algorithm_id="native:buffer")
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    for arguments, passes in [(mixed, True), (dict(mixed, parameters={"DISTANCE": 80}), False)]:
        script[1] = dict(script[1], tool="propose_processing", call_args=arguments)
        result = bench.run_case(case, provider, bench.ScriptedTransport(script), families=True, mode="propose")
        assert result["passed"] == passes
        assert passes or any("remove these top-level fields: parameters" in error for error in result["tool_errors"])


@pytest.mark.parametrize("encoded", [False, True])
def test_processing_evaluation_uses_the_output_key_for_processing_links(bench, encoded):
    case = bench.load_cases(["workflow_review_processing_chain"])[0]
    script = bench.expected_script(case)
    original = script[1]["args"]
    first, last = original["steps"]
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    for key, passes in [("OUTPUT", True), (first["id"], False)]:
        reference = dict(last["parameters"]["INPUT"], output=key)
        link = json.dumps(reference) if encoded else reference
        script[1] = dict(script[1], call_args=dict(original, steps=[first, dict(last, parameters={"INPUT": link})]))
        result = bench.run_case(case, provider, bench.ScriptedTransport(script), families=True, mode="propose")
        assert result["passed"] == passes
        assert passes or any('"step": "buffer", "output": "OUTPUT"' in error for error in result["tool_errors"])


def test_processing_step_matching_uses_the_link_and_allows_renamed_ids(bench):
    case = bench.load_cases(["workflow_review_processing_chain"])[0]
    wanted = case["expect"][0][1]["args"]["steps"]
    first, last = wanted["processing_steps"]
    for link, passes in [
        ({"step": "stage_1", "output": "OUTPUT"}, True),
        ('{"step": "stage_1", "output": "OUTPUT"}', True),
        ({"step": "stage_1", "output": "output"}, False),
        ({"step": "stage_2", "output": "OUTPUT"}, False),
        ({"step": "buffer", "output": "OUTPUT"}, False),
    ]:
        steps = [dict(first, id="stage_1"), dict(last, id="stage_2", parameters={"INPUT": link})]
        assert bench.matches(wanted, steps, {}) == passes

    steps = [dict(first, parameters=dict(first["parameters"], INPUT=["batiments"])), last]
    assert bench.matches(wanted, steps, {"batiments": "batiments"})
    assert not bench.matches(wanted, steps, {})


def test_the_way_of_working_of_the_skills_ab_reaches_the_cases_of_a_mode(bench):
    seen = []

    class Seeing(bench.ScriptedTransport):
        def send(self, request, session):
            seen.append(json.loads(request.body))
            return super().send(request, session)
    case = case_of(mode="act", permissions={"ran_alone": [{"tool": "apply_filter"}]})
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    bench.run_case(case, provider, Seeing(bench.expected_script(case)), prompt="A DIFFERENT WAY OF WORKING. ")
    assert "A DIFFERENT WAY OF WORKING." in json.dumps(seen[0]["system"])


def test_a_budget_file_that_is_not_there_is_said(bench, tmp_path):
    with pytest.raises(SystemExit):
        bench.main(["--case", "attr_dept", "--budget", str(tmp_path / "nope.json")])
