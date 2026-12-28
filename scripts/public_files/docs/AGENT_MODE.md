# The agent of FilterMate (experimental)

AGENT is a section of the panel: you write or dictate a request ("buildings above 1200 m in the selected commune"), and
the agent filters, selects, styles, brings data in, draws charts, makes layouts and exports, with the tools of
FilterMate and QGIS. The step by step is in the [user guide](https://www.filtermate.cloud/guide.html#agent)
([in French](https://www.filtermate.cloud/guide.fr.html#agent)).

It works with a [FilterMate Cloud](https://www.filtermate.cloud/cloud.html) account, signed in from its settings. Its
recipes and the Processing algorithms of FilterMate need the account too, without a plan. Filtering, exploring, exporting
and the panels you set up by hand need none. What a request sends, to whom and when is in [AI_AND_DATA.md](AI_AND_DATA.md).

The main instructions of the agent, the descriptions of its tools and the instructions of its skills are held by the
service. The source has a reference in their place, `{{fm:…}}`; the service puts the text back before the model reads the
request. The state of the project, the sources you ticked and how to call them, the mode of the request, the limits
reached and what a tool answers are written by the plugin, in the source.

Up to 5.1.4 the agent worked with a key of your own or a local model, and had an MCP server:
[the page of that version](https://github.com/imagodata/filter_mate/blob/v5.1.4/docs/AGENT_MODE.md).

## What it does alone, and what it asks

You choose the mode with the button under the line of the chat:

| Mode | Runs alone | Asks | Refuses |
|---|---|---|---|
| Answer | reading the project | loading a connector | every change: it describes the steps |
| Propose | reading the project | every change | |
| Act (default) | what the turn can undo, edits left in the buffer, the sources you enabled | what cannot be undone (exports, removals, deletions), any other address, connectors, code, settings | |
| Auto | the same, what cannot be undone, and data from **any address**, enabled or not | connectors, code, settings and the enabling of a source | |

- Auto is chosen by you alone, after a question the first time.
- The Permissions tab of the settings says *Always allow*, *Always ask* or *Never* for each tool, and holds the layers the agent
  must never change. *Never* and *Always ask* hold in every mode, Auto included.
- Every run of a script the agent wrote is asked, in every mode.
- Undo takes back a whole turn. A file written, features deleted from a source or a script that ran may not come back:
  that is why they are asked.

## Recipes

A recipe keeps the changes of one request under a name and runs them again **without any model**: nothing is sent and
nothing is counted. Save one from **History > This project** or by asking for it; run it from **History > Recipes**, where
its steps are listed first. Recipes are kept in the project and travel with it. To run one, FilterMate must be signed in
to a FilterMate Cloud account; no plan is needed, and no network.

## Sources

Nothing is enabled by default. The Sources tab of the settings lists open data portals, WFS, WMS and WMTS services,
elevation, population, OpenStreetMap, satellite scenes, basemaps, geocoders, the databases of QGIS and your own
connectors. The agent can propose to enable one; you confirm.

## Regional basemaps and local backgrounds

These sources were checked on 26 November 2026, without a key. Enable them in **Settings > Sources > Basemaps**; the
terms and the attribution are those of their producers.

| Territory, producer | Backgrounds | Source ids |
|---|---|---|
| [Brittany, GéoBretagne](https://tile.geobretagne.fr/photo/demo/) | Orthophotography | `geobretagne_ortho` |
| [Basque Country, geoEuskadi](https://www.geo.euskadi.eus/servicios-estandar/webgeo00-content/es/) | Topographic map, orthophotography | `euskadi_map`, `euskadi_ortho` |
| [Spain, IGN](https://www.ign.es/web/ign/portal/ide-area-nodo-ide-ign) | National topographic map, PNOA orthophotography | `ign_es_map`, `ign_es_ortho` |
| [Switzerland, swisstopo](https://docs.geo.admin.ch/visualize-data/xyz.html) | National map, grey map, SWISSIMAGE | `swisstopo_map`, `swisstopo_gray`, `swisstopo_ortho` |
| [Austria, basemap.at](https://basemap.at/en/) | Standard, grey, orthophotography | `basemap_at`, `basemap_at_gray`, `basemap_at_ortho` |
| [Netherlands, PDOK](https://www.pdok.nl/achtergrondkaarten1) | BRT standard, grey, pastel, current orthophotography | `pdok_brt`, `pdok_brt_gray`, `pdok_brt_pastel`, `pdok_ortho` |
| [Japan, GSI](https://maps.gsi.go.jp/development/ichiran.html) | Standard, pale, seamless orthophotography | `gsi_map`, `gsi_pale`, `gsi_ortho` |
| [United States, USGS](https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer) | The National Map topographic background, aerial photographs | `usgs_topo`, `usgs_imagery` |

A raster already on your disk (GeoTIFF, MBTiles, GeoPackage) works as a background too.

## Agent library

**Agent library**, in the menu ⋯, finds collections, the recipes of the project, skills, Processing models, data products
and references. A skill shows the Processing algorithms it needs and whether QGIS has them. A collection prepares a
request or a Processing run you review before it starts; it travels as one JSON file, whose preview shows its content
before you import it.

## Your own skills

A team can give the agent its own instructions: a folder with a `SKILL.md`, in `FilterMate/skills` of the QGIS profile or
in `filtermate_skills` beside the project. You read a skill and allow it before the agent can use it. The format is in
[skills/README.md](../skills/README.md), with [an example](examples/skills/local-network-access/SKILL.md).

**Agent library** → **Your skills** writes a skill in a form. **Save this conversation as a skill…** has the agent fill
it with the method of the discussion; you read it, and nothing is saved until you click **Save**.
