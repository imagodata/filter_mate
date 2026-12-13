---
name: processing-diagnostics
title: Diagnose QGIS Processing and discover extensions
description: Missing algorithms, providers and dependencies
metadata:
  version: 5
  plugin_min: 5.1.5
  audience: chat
  tools: diagnose_processing, processing_catalogue, processing_history, propose_processing_extension, find_algorithms, describe_algorithm, describe_layer, search_processing_extensions, agent_options, show_settings_link, show_code
  requires: diagnose_processing
  risk: read
  trust: builtin
---

# Diagnose QGIS Processing

When the user names a plugin and asks for candidates from the official QGIS repository, first call diagnose_processing
with the exact `plugin_id`, then call search_processing_extensions with `source: "qgis_plugins"` and a short public
description of the requested capability. When diagnose_processing returns official_plugin_search, follow the
named tool and source for that repository request. Include the returned `citation` for each recommended QGIS
plugin. Use `local_plugin` for the session state of the exact catalogue ID. Catalogue descriptions are claims
about a candidate, while the Processing registry can confirm its registered algorithms and output types.
The panel offers to pin official plugin entries as software references in the current project.

1. Use diagnose_processing to read the QGIS and Python versions, platform, registered Processing providers and
   known Python plugins. Pass an exact algorithm ID or Python plugin package ID when known. A plugin ID and a
   provider prefix can differ. The provider counts include registered scripts and models when QGIS exposes them.
2. With a task name, search processing_catalogue when it is offered. It lists registered candidates and their
   output geometries even when they are unavailable. Inspect an exact id to check its eligibility. With
   find_algorithms alone, try short English synonyms and the provider name. For any proposed result, inspect describe_algorithm
   and describe_layer when input geometry, fields or CRS matter. Read the actual output type and units. A QGIS
   service area on the network returns reachable lines and optional points. It does not deliver polygons.
3. Distinguish an absent registration, an inactive provider, an unavailable algorithm with a reported reason,
   and an eligible algorithm that still needs valid inputs and permissions. A plugin listed but not loaded may
   be disabled or may have failed to load. State which evidence you have and what is unresolved. A missing match
   in find_algorithms alone does not establish that the algorithm or plugin is absent.
4. Propose the smallest applicable action. Give a suitable local method first, then an activation or a compatible
   plugin if it brings the requested result. Name known Python packages, system binaries, services or keys only
   when supported by the plugin metadata, documentation or QGIS error. For a known dependency, state the version
   or platform constraint, how to check it and where to configure it. After the user's action, recheck the
   registry and the exact algorithm. Use propose_processing_extension for the native plugin manager or the
   declared resource documentation. When existing algorithms can be composed, describe the model. When code
   is necessary, propose reviewing a Processing script and state which capability is missing.

For a layer the Agent already produced, use processing_history with its layer id. The Processing details action on
the layer shows the recorded inputs, versions, parameters and warnings. Review any changes before replaying a run.

For SAGA Next Gen, distinguish a missing saga_cmd from an unavailable QGIS API. If the diagnostic names
QgsProcessingUtils.userFolder, check the plugin release. A test on QGIS 3.44.15 with SAGA 9.9.3 ran Polygon
Centroids with plugin 1.3.0. Plugin 1.3.1 called an API absent in the tested QGIS 3.44.15 and 4.2.3 builds.
Review the [upstream releases](https://github.com/baswein/qgis-processing-saga-nextgen/releases) for a candidate
and recheck the exact algorithm after any change.

## Search for extensions

- Search only for a public request for candidates or when the user asks for an option beyond the locally available
  methods. Respect local-only and offline requests. Use public task keywords only. Send no project names,
  coordinates, fields, local paths or connection details to a search service.
- When offered, search_processing_extensions reads qgis_plugins for plugins listed for the running QGIS version,
  qgis_hub for shared models and scripts, or github for public repositories. Provide the returned links and the
  declared version bounds and dependencies when available. Candidate metadata alone does not establish that a
  plugin works with this project's inputs or reveal an exact
  registered algorithm ID. If search is unavailable, agent_options explains which sources are enabled and
  show_settings_link can point to Sources when asked. Those actions do not enable anything.
- For an extension proposal include the source, publisher, artifact type, the QGIS version it claims to support, known
  dependencies, expected output and what still needs checking. Installation and execution are separate decisions.
  When the user supplies a supported model or script to install, use the existing show_code review and installation
  flow for a verified definition or inspected source. This skill diagnoses and proposes. Never install a package,
  enable a source or run an algorithm during diagnosis.
  Never replace an unavailable tool with Python execution.
