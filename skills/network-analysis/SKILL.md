---
name: network-analysis
title: Prepare travel-time service areas
description: Isochrones and reachable streets
metadata:
  version: 9
  plugin_min: 5.1.5
  audience: chat
  tools: propose_service_area, processing_catalogue, diagnose_processing, describe_algorithm, describe_layer, agent_options, show_settings_link, ask_user, processing_history
  requires: propose_service_area, processing_catalogue
  risk: read
  trust: builtin
---

# Network service areas

## Review timed reachable lines

1. When the request supplies a known route layer, origin, minutes and speed, open the review with `propose_service_area`
   immediately. If the current request contains one point written as `x,y [CRS]`, use `"origin":"request_point"`.
   This also works for a point inserted from the map. For another point, give `origin` with x, y and crs.
   Copy the layer name or ID, minutes, speed in km/h and snap tolerance in metres. The review optimizes travel time and
   checks the network and snap distance. Example: `{"network":"footpaths","origin":"request_point","minutes":15,"speed_kmh":4}`.
2. Read layers with describe_layer when the network is unclear or the request invokes a speed or direction field.
   Choose a line network suited to the requested travel mode. Ask for the network or offer an available data source
   if that suitability is unknown. Explain an assumed speed when proposing one. The review card asks for approval to run.
3. If the user needs polygons, use `processing_catalogue` with `{"query":"isochrone","geometry":"polygon"}`. For a
   capability-only question, finish with the registered matches or say the catalogue found no match for that geometry.
   A result with `matches_with_other_outputs` already shows the incompatible geometries. Use those records in the
   answer. Use `describe_algorithm` when you need the exact signature of a registered candidate. Before proposing a
   polygon-producing algorithm, validate the time units, network and role of interpolation. Native service area
   tools return reachable lines and optional points. Buffering those outputs does not produce a travel-time isochrone.
4. If a requested workflow lacks a provider, use diagnose_processing to inspect its local state.
   QNEAT3 targets QGIS 3 and QNEAT targets QGIS 4. Check declared compatibility and dependencies for the
   candidate. For an explicit installation request, follow the Processing diagnostics skill's installation review.
   A routing service is an option when the user has authorized it.
   Show the service, travel profile and coordinates that would be sent. A search result or this skill gives no
   authority to install, configure or send project data.
5. After a native run, use processing_history for the result evidence. Read the connectivity check per start area,
   distinguish reached points from upper and lower boundary markers, and report any start points QGIS could not route.
   A connected output does not independently prove network permissions, speed assumptions or the travel time of each edge.

For reachable lines with boundary points or a print layout, follow the workflows skill for a general Processing proposal.
Use `boundary: true` within `service_area` for requested points, or top-level `layout_name` for a requested print layout.
