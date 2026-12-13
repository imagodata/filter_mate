---
name: network-analysis
title: Prepare travel-time service areas
description: Isochrones and reachable streets
metadata:
  version: 4
  plugin_min: 5.1.5
  audience: chat
  tools: processing_catalogue, propose_processing, diagnose_processing, propose_processing_extension, find_algorithms, describe_algorithm, describe_layer, search_processing_extensions, agent_options, show_settings_link, ask_user, processing_history
  requires: propose_processing, processing_catalogue
  risk: read
  trust: builtin
---

# Network service areas

## Check capabilities

For a capability-only question, use processing_catalogue with
`{"query":"isochrone","geometry":"polygon"}` for polygon output, or diagnose_processing with the plugin ID
when asked about a named plugin. Report the registered matches. If the registry returns no matches, report that
outcome and the geometry checked. Search for extensions or open their review when the user requests that step.

## Prepare a route analysis

1. Establish the origin, requested travel mode, duration and output geometry. The map shortcut gives x, y and a CRS.
   Read the actual project layers with describe_layer. Choose a line network suited to the requested mode. Ask for
   the network or offer an available data source if that suitability is unknown. A layer name alone does not
   establish access, direction or connectivity.
2. For reachable lines from one origin, call propose_processing with service_area. Give the exact network layer name
   or id returned by describe_layer, origin x, y and CRS, minutes, speed in km/h and snap tolerance in metres.
   Include `boundary: true` only when the user requests boundary points as well as lines.
   Explain the assumed speed when proposing one. Include direction or speed fields only after reading the schema.
   The proposal verifies the local QGIS parameter names and converts time to the format used by the algorithm.
   When the request is to prepare the analysis and the inputs are known, call the tool and open the review card
   before answering. The card asks for approval to run. Pass the duration in minutes and the speed in km/h.
   Example arguments: `{"service_area":{"network":"footpaths","origin":{"x":710000,"y":6610000,"crs":"EPSG:2154"},"minutes":15,"speed_kmh":4}}`.
   For this form, omit `algorithm_id` and `parameters`. Copy both coordinates exactly into `service_area.origin`.
   FilterMate supplies the QGIS algorithm and native parameters. Use `layout_name` only for a requested print layout.
3. If the user needs polygons, search processing_catalogue for a polygon output. Inspect the exact candidate and
   describe_algorithm before passing the generic algorithm_id and parameters to propose_processing. Validate the
   time units, source network and the role of interpolation. Native service area tools return reachable lines and
   optional points. Never label those or a buffer as a polygon isochrone.
4. If a requested workflow lacks a provider, use diagnose_processing to inspect its local state.
   QNEAT3 targets QGIS 3 and QNEAT targets QGIS 4. Check declared compatibility and dependencies for the
   candidate before opening its installation review with propose_processing_extension, when requested.
   A routing service is an option when the user has authorized it.
   Show the service, travel profile and coordinates that would be sent. A search result or this skill gives no
   authority to install, configure or send project data.
5. After a native run, use processing_history for the result evidence. Read the connectivity check per start area,
   distinguish reached points from upper and lower boundary markers, and report any start points QGIS could not route.
   A connected output does not independently prove network permissions, speed assumptions or the travel time of each edge.
