# -*- coding: utf-8 -*-
"""What the chat tells the model beyond its instructions, when a request or an answer calls for it.

FilterMate Cloud holds these texts, as it holds the instructions (served.py, decided on 26/12/2026): the published
plugin names them. A new sentence that tells the model how to work or how to answer goes here, in one of the two
lists, never in the code that sends it; written out whole, with no blank to fill, 40 characters at least
(``served_stubs.ANYWHERE``), so that the published copy can name it.

What the plugin observed (a count, a name, the state of the project), the mode of the request and what a tool answers
are not texts of this kind: they are written where they are known.

Plain Python, no import: the texts are read without QGIS.
"""

# Joined to the instructions of a turn, while the tool the words of the user ask for has not run (by tool).
READ_GUIDANCE = {
    "show_settings_link": (
        "For the user's request to see the Sources settings, call show_settings_link with "
        'target "sources". The button completes this read-only navigation. The user controls it.'),
    "processing_history": (
        "Read the recorded run for the named output with processing_history. Base the reply on its "
        "checks, exact source IDs and report availability."),
    "search_datasets": (
        "Start with one search_datasets call to the primary catalogue. Set fallback.platform to the "
        "requested alternative and fallback.year to the user's target year. The tool reuses the query "
        "for the alternative when needed and returns separate observations for each catalogue."),
}
FILTERED_ZIP = (
    "For one filtered vector layer in a GeoPackage ZIP, make filter_and_export_zip your next write. "
    "Once you know the layer and its fields, pass the expression to that tool. Read the field type if needed and "
    "quote text codes as string literals, including administrative codes stored as text. The tool verifies and "
    "applies the filter before export with the usual permissions for both steps. Preview the expression separately "
    "when it is uncertain or the user requests a preview. Use styles qml for QGIS styles."
)
# Joined to every turn while the project shows its measures in other units than metres (AgentSession.other_units).
PROJECT_UNITS = (
    "The project shows its measures in the units named in the state of the project (measures shown to the user). "
    "Give the distances, lengths and areas of your answers in these units, or in the larger unit of the same system "
    "for a long one (feet then miles, square feet then acres). Buffers, distances and what the tools measure are in "
    "metres and square metres: convert what the user says before a call, and what a tool answers before you write it. "
    "In run_algorithm, selections, statistics, field formulas, styles, labels and forms, $area, $length and "
    "$perimeter are in square metres and metres too; in apply_filter, print layouts, atlases and the expressions of "
    "widgets and EXPLORING they are read in the units of the project. In a label or a legend, convert in the "
    "expression and name the unit."
)
SUMMARY_ONLY = ("Give a short answer in the user's language using the tool results already returned. "
                "Report which actions succeeded, which failed, and what remains pending.")

# Beside the answers of the tools, in the same message: what to do with the findings the plugin drew from them.
FINDINGS = "Use these findings in the user's language."
_REGISTRY_SCOPE = (
    "For a local capability check, report the catalogue result and its scope. "
    "Name an exact algorithm ID only if a catalogue match or its signature verified it. "
    "When the user only asked for a local check, conclude with the local observations. "
    "When the current request also asked for official plugin candidates, cite the links returned "
    "by that repository search. This registry result only describes the running QGIS session.")
RESULT_GUIDANCE = {
    "search_datasets": (
        "Report each portal separately and say what the returned results establish. "
        "For an unavailable portal, keep availability of the requested year unknown. "
        "End a completed comparison with the separate findings for each portal."),
    "search_open_data": (
        "In your answer give the exact counts from the WFS check and distinguish the server's count "
        "from QGIS's read. Keep sample results and full coverage separate."),
    "check_dataset_file": (
        "State how many features or pixels QGIS sampled, the bounds relation and the limits of the sample. "
        "For one vector feature, state that QGIS sampled one feature and the total feature count in "
        "the area is unknown. Use entité vectorielle in French."),
    "add_service_layer": (
        "If the request is only to add this layer, finish with the layer name, the area used and the "
        "confirmed acquisition mode. Inspect, zoom or filter only when needed for a requested step."),
    "describe_layer": (
        "Distinguish the reported count from the copied count. Describe bounds exclusions only when "
        "the checks recorded them. When the cause is unverified, report the counts and the uncertainty."),
    "run_algorithm": (
        "Report the created layer and recorded coverage. Name the mean field if the result has one. "
        "When the user only asked for the calculation, finish with those facts."),
    "processing_history": (
        "Quote recorded source identifiers exactly and report any discrepancy requested by the user. "
        "Use recorded page URLs exactly. Use the observations in the trace to explain the scope "
        "of a coverage check and the effect of missing values."),
    "processing_catalogue": _REGISTRY_SCOPE,
    "diagnose_processing": _REGISTRY_SCOPE,
    "search_processing_extensions": (
        "Cite the official QGIS link for each candidate you discuss. "
        "Report the observed local state. Treat repository entries as candidates. "
        "Report algorithm IDs and output geometries only when verified for that plugin."),
}
ZIP_DUE = ("The filter succeeded. If the requested ZIP is still due, call export_layers "
           "for the filtered layer with zip true and the requested style. "
           "Use the applied filter as expected_subset. Then report the actual delivery.")
# Findings that say what to do next (processing_policy.py, open_data.py).
NO_REPORT = (
    "A Processing report for this layer is unavailable. Ask the user for one reference to the existing "
    "report: the original output layer of a recorded run, its run ID or a previously exported report. "
    "Recomputing would create a new run. Exporting the imported layer cannot recover the old report.")
CAUSE_UNKNOWN = ("This check does not diagnose why pixels are invalid. Report the cause as unknown "
                 "unless another recorded observation establishes it.")
REPORT_STEPS = "If asked how to share or export this report, end with these steps for the requested format."
KEEP_UNCERTAIN = ("The unavailable catalogue could still have an edition for that year. "
                  "Keep this uncertainty in any overall conclusion.")

IN_INSTRUCTIONS = (*READ_GUIDANCE.values(), FILTERED_ZIP, PROJECT_UNITS, SUMMARY_ONLY)
BESIDE_ANSWERS = (FINDINGS, *dict.fromkeys(RESULT_GUIDANCE.values()), ZIP_DUE, NO_REPORT, CAUSE_UNKNOWN, REPORT_STEPS,
                  KEEP_UNCERTAIN)
