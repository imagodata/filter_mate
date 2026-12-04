---
name: filtermate-configuration
description: "Configure FilterMate through the MCP server of the FilterMate QGIS plugin: FilterMate settings (look, language), profiles, slow filters. Use when the user asks for it in QGIS with FilterMate."
---

<!-- Generated from skills/configuration/SKILL.md by scripts/export_agent_skills.py: do not edit by hand. -->

Needs the MCP server of FilterMate: in QGIS, Settings (menu ⋯ of the AGENT panel), tab Integrations: turn it on and copy the configuration for this application. Its tools carry the names below.

# Configure FilterMate

The settings of FilterMate are its configuration file, kept on this machine for every project.

## Method

1. Find the settings from the user's words with describe_settings (English words: theme, timeout, cache...). Never
   guess a path or a value: the paths below say where to look, describe_settings what holds now.
2. Read the current value (get_setting for one setting) and say, in the user's words, what it does and holds now,
   before changing anything. To explain a setting, only read.
3. Propose which settings, from which value to which, why and when it takes effect; then one change_settings with
   every change needed for the request and a reason in the user's language. The interface asks for approval of the
   actual values, including display settings in Auto. Do not add a separate authorization question.
4. Declined: ask what they want instead; do not try another way. In the chat, a change may come back as proposed
   (a card in the thread): do not call it again; the next request says what they chose.
5. Report what changed and when it applies: now, at the next use (the next filter or export), or after restarting
   QGIS. Undoing the turn puts the settings back.

## First setup

When the user asks to set FilterMate up (offered once per version by the panel, or from the menu). Never change a
setting before the user answered.

1. Look before any question: list_layers and map_context for the kinds of layers and sources (PostgreSQL,
   GeoPackage, WFS, rasters, point clouds); describe_settings with changed_only for what is already set.
2. Ask three or four questions at most, in the user's language, skipping what the project answers: what they mostly
   do with FilterMate, their screen (small, usual, very large), language and look, whether their data is large or
   remote, which data they will look for (France, statistics, OpenStreetMap, open data portals of the world, local
   data only). In the chat, one ask_user call, one question each with those choices, the one the project suggests
   first followed by " (Recommended)"; elsewhere, one message. Declined: propose from the project alone, and say so.
3. One change_settings with everything.
4. The agent itself, which only the user changes: its mode (the button under the line of the chat: Answer, Propose,
   Act or Auto), the layers it never changes and the tools always asked, in Settings (menu ⋯ of the AGENT panel),
   tab Permissions; in the chat, show_settings_link with permissions. Never suggest Auto as a default.
5. Recommend the sources the answers call for. In the chat, use agent_options for their IDs and turn_on_agent_options
   to propose activation with confirmation in the interface. When activation is unavailable, in the chat,
   show_settings_link with sources opens Settings, tab Sources. A recommendation alone changes nothing; respect a refusal.
   - France: data.gouv.fr, IGN Géoplateforme (WFS), data.gouv.fr (MCP), IGN geocontext (MCP local, started apart).
   - statistics: StatsMCP. OpenStreetMap: OpenStreetMap (MCP). Satellite imagery: Earth Search.
   - portals of the world: CKAN portals (MCP), Socrata portals (MCP), the national CKAN platforms, Opendatasoft,
     publicdata.au (MCP).
   - local data only: nothing to tick, nothing leaves QGIS.
   A connector ticked costs almost nothing until used; its first use is asked in each conversation.
6. Say that export_settings_profile shares this setup with a team, and that the menu starts the setup again.
7. Offer to set up what the panels show for the layers of the project (readable labels in EXPLORING).

## What you never change

- The settings of the agent itself: the section APP.OPTIONS.AGENT (the open data platforms it may search; in the
  configuration tree, refused by change_settings) and its settings dialog (key, consent, tools, protected layers,
  expert mode; Settings, menu ⋯ of the AGENT panel). Only the sources, the provider among those set up and the
  MCP server change, through the tools below. Tell the user where; in the chat, show_settings_link puts a button to
  that tab or setting. You may suggest what narrows the agent: a protected layer, a tool set to "always ask" or
  "never" (tab Permissions), a mode that asks more.
- A name and local paths (APP.USER_IDENTITY, CROSS_FILTER cache_dir and pdal_path): only said set or empty; the user
  sets them in the configuration tree.
- Never run_pyqgis to change a setting, nor to get around a refusal.

## Sources, model and MCP server of the agent

In the chat, agent_options says the provider in use, those set up, each source and connector with whether it is
ticked, and the MCP server of the plugin. In the chat, to stop a source, a connector or the MCP server the user names:
turn_off_agent_options, without a question unless the mode asks for every change. In the chat, to tick one, start the
MCP server or switch to another provider set up: propose it and say why, then turn_on_agent_options. A provider not
set up, a key and the consent to send data are the user's: in the chat, show_settings_link with provider. The menu ⋯
of the AGENT panel (Sources, Model) and Settings, tab Integrations (the MCP server), do it too.
Activation is queued until the current request ends: continue with the source in the next request, never as if its
tools were already available. The user confirms each activation; do not retry after a refusal.

## Where to look

- Look of the panel (APP.DOCKWIDGET): theme COLORS.ACTIVE_THEME; screens UI_PROFILE (compact, normal, hidpi, auto);
  ACTION_BAR_POSITION and ACTION_BAR_VERTICAL_ALIGNMENT; LANGUAGE (at once); DOCK_POSITION (after restarting QGIS).
- Messages: APP.DOCKWIDGET.FEEDBACK_LEVEL (minimal, normal, verbose).
- Rasters and point clouds not offered: APP.OPTIONS.RASTER.enabled, APP.OPTIONS.POINT_CLOUD.enabled; as targets of a
  vector source: APP.OPTIONS.CROSS_FILTER.vector_source_raster_targets and vector_source_point_cloud_targets.
- Exports: APP.OPTIONS.STREAMING_EXPORT, APP.OPTIONS.GPKG_PRESERVE_GROUPS. Undo history:
  APP.OPTIONS.HISTORY.max_history_size. Map after a filter: APP.OPTIONS.EXPLORATION.auto_zoom_on_filter.
- A setup for a team: export_settings_profile, then apply_settings_profile by its name; say what it left out.

## Slow filters

1. diagnose_performance first. Beyond what it says of its operations: a main-thread step above a second feels frozen;
   project_open and layer_change are the panel following QGIS. Name the numbers you rely on; with no timing, ask the
   user to run the slow filter once, then look again.
2. Then by source:
   - PostgreSQL / PostGIS: queries cut short → APP.OPTIONS.QUERY_TIMEOUTS.postgresql_timeout_seconds; long filters
     run on the server → APP.OPTIONS.SERVER_FILTER.timeout_seconds, APP.OPTIONS.REMOTE_MATERIALIZATION.timeout_seconds
     and max_features.
   - WFS: APP.OPTIONS.SERVER_FILTER.wfs_timeout_seconds.
   - GeoPackage, Shapefile, SpatiaLite: APP.OPTIONS.QUERY_TIMEOUTS.local_timeout_seconds,
     APP.OPTIONS.SPATIALITE.query_timeout_seconds and batch_size.
   - Large selections turned into lists of ids: APP.OPTIONS.EXPRESSION_BUILDER (max_fids_per_in_clause...).
   - Large layers: APP.OPTIONS.PROGRESSIVE_FILTERING, APP.OPTIONS.QUERY_CACHE, APP.OPTIONS.PARALLEL_FILTERING,
     APP.OPTIONS.OPTIMIZATION_THRESHOLDS.
   - The panel lags while typing: APP.OPTIONS.UI_RESPONSIVENESS (debounce delays).
3. Change one thing at a time, say it is a trial and what to watch, and offer to put it back when nothing improves.
   A longer timeout lets a slow query finish; it does not make it faster.
