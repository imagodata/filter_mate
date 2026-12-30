# ![FilterMate](https://github.com/imagodata/filter_mate/blob/main/icon.png?raw=true) FilterMate

**🧭 Explore, 🔍 filter and 📦 export vector 🗺️, raster 🏔️ and LiDAR point cloud ☁️ layers in QGIS, from one panel.**

[![QGIS Plugin](https://img.shields.io/badge/QGIS%20plugin-5.2.0-589632?logo=qgis&logoColor=white)](https://plugins.qgis.org/plugins/filter_mate)
[![QGIS 3.22 → 4.x](https://img.shields.io/badge/QGIS-3.22%20%E2%86%92%204.x%20%C2%B7%20Qt5%20%2F%20Qt6-589632)](https://plugins.qgis.org/plugins/filter_mate)
[![Website](https://img.shields.io/badge/docs-website-16232b)](https://www.filtermate.cloud)
[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue)](LICENSE)

**Your feedback shapes FilterMate:** [how you use it](https://www.filtermate.cloud/feedback.html?ref=readme#usage) · [a quick review](https://www.filtermate.cloud/feedback.html?ref=readme#review) · [suggest a feature](https://www.filtermate.cloud/feedback.html?ref=readme#feature) · [become a tester](https://www.filtermate.cloud/feedback.html?ref=readme#testers) · [training and services](https://www.filtermate.cloud/feedback.html?ref=readme#services)

Pick a layer, select what matters on it, and FilterMate filters every other layer of the project by its relation to
that selection: buildings near main roads, parcels on steep slopes, LiDAR points beneath rooftops, a DTM
clipped around a church. The filters stay on the existing project layers, keep their styles, can be undone, saved as favorites, exported,
and replayed from a script. Or ask for them in a sentence: the AGENT section filters, selects and
exports from a typed or dictated request, with a FilterMate Cloud account.

<p align="center">
  <img src="https://www.filtermate.cloud/img/guide/fm5_filtering_targets.png?v=1" alt="FilterMate panel with a vector layer: a building chosen, then the layers to filter, a LiDAR point cloud and a DTM among them" width="260">
  &nbsp;
  <img src="https://www.filtermate.cloud/img/guide/fm5_raster_exploring.png?v=4" alt="FilterMate panel with a raster layer: value range and histogram, then the layers to filter" width="260">
  &nbsp;
  <img src="https://www.filtermate.cloud/img/guide/fm5_pointcloud_exploring.png?v=4" alt="FilterMate panel with a LiDAR point cloud: classes and attribute ranges" width="260">
</p>
<p align="center"><em>The panel follows the current layer: a building of a vector layer filtering a point cloud and a DTM, a raster with its histogram, a LiDAR point cloud.</em></p>

<p align="center">
  <img src="https://www.filtermate.cloud/img/guide/agent-chat.png?v=7" alt="AGENT: two requests in a sentence, each with a filter card that gives the features kept" width="260">
  &nbsp;
  <img src="https://www.filtermate.cloud/img/guide/agent-question.png?v=7" alt="AGENT asks which of two road layers is meant, with choices to click" width="260">
</p>
<p align="center"><em>AGENT (experimental): a request in a sentence and its filters, and a question with choices when the decision is yours.</em></p>

🌐 [Website](https://www.filtermate.cloud) ·
📖 [User guide](https://www.filtermate.cloud/guide.html) ·
🇫🇷 [Guide utilisateur](https://www.filtermate.cloud/guide.fr.html) ·
💡 [Use cases](https://www.filtermate.cloud/stories.html) ·
📥 [Install from the QGIS repository](https://plugins.qgis.org/plugins/filter_mate)

---

## ✨ New in 5.2.0

- **Custom panels.** Create project panels from the **+** of the row of tabs, without the agent: give a title, start
  with groups, rows or a copy of a panel, and pick an icon. Add range, values, spatial-list, statistic and chart
  widgets: each is a card with its name and its layer. A choice selects on the map, **Filter** filters by it (or at
  once, with *Apply automatically*). Panels open in pairs, a tab for each pair, one panel on each side of the splitter,
  which finds its place from what they hold; a band says what the pair chooses. The margin of the upper panel zooms to
  the choice, follows it, chooses or draws a zone on the map, and writes the choice to a new layer. Panels share the
  dock's Filter, Undo, Redo, Unfilter and Compare buttons, travel with the project and can be detached; the agent can
  create and fill them too.
- **An application in one file.** A GeoPackage export can take the panels along: whoever opens the file in a QGIS that
  has FilterMate finds the layers, the map and the panels that filter them
  ([how to build one](https://www.filtermate.cloud/gis-app.html)).
- **Panel editing by drag.** The layout button of the title bar, or **Ctrl+Shift+E**, edits the panel in use and
  leaves the others live. Rows, rail buttons and EXPLORING tools move by their drag handles, their context menus or
  **Alt+Up / Alt+Down**; the order of the EXPLORING tools is kept per layer kind and per project, and commands of
  More tools can be pinned to the rail. **Discard** asks before losing changes. Scripts, Processing and the agent wait
  while a panel is edited.
- **A lighter EXPLORING.** Five tools plus More by default for vector, raster and point cloud layers, and one control
  for rectangle selection and selection sync. Multiple stays active when the selection shrinks.
- **An Unfilter that asks.** When the target is not obvious, Unfilter clears the only filtered layer, or opens a
  bubble to pick the last agent request, all filtered layers or some of them. The agent asks which layers before a
  vague unfilter.
- **Code cards.** Scripts and Processing models the agent writes are checked without running, then shown in a card
  with **Install in the toolbox**, **Save as…** and **Copy**. Every run of a script the agent wrote is asked, in every
  mode.
- **A more helpful agent.** Suggestions follow the map, recent requests, notes and sources, with *Other ideas* and
  *Guide me step by step*. Every change of settings, enabling a source included, is asked with its values. The map
  zooms on the place of the first layer added, and data tools take the area you name.
- **A window for the panels.** Every panel on one page beside a map, and a *Relations* tab that draws which widget
  filters which layer. Panels also read rasters, point clouds and orthophotos.
- **Layouts by name.** Classic, Hybrid or Separate panels; *Filter directly* makes each choice filter at once.
- **Dictation.** By the system (Windows, macOS), else by a local Whisper downloaded only on consent, else by FilterMate Cloud after
  your yes, when the service offers it.
- **FilterMate Cloud for the agent.** An account tab with browser sign-in, plan, usage and a private library of
  favorites and recipes. The agent works with this account and a monthly
  plan, with trial credit first when the service offers one; its recipes and the Processing algorithms of FilterMate need the account too, without a
  plan; filtering, exploring, exporting and the panels you set
  up by hand stay free and open source, with no account.

See [the 5.2.0 release notes](docs/releases/5.2.0.md) and [the agent documentation](docs/AGENT_MODE.md) for details.

## ⚙️ How it works

The panel has five sections in two stacks, one section open at a time in each: 🤖 AGENT and 🧭 EXPLORING above the
splitter handle, 🔍 FILTERING, 📦 EXPORTING and 🔧 CONFIGURATION below. One row of tabs opens them: AGENT, EXPLORING with
FILTERING, then your own panels two by two.

| Section | What you do there |
|---|---|
| 🤖 **AGENT** (experimental) | Type or dictate a request: "buildings above 1200 m in the selected commune". The agent reads the project, filters, selects, zooms, styles and labels layers, edits features (in the edit buffer: you save them), makes print layouts, sets the CRS of the project, brings in the elevation, the OpenStreetMap features, the population or the natural risks (France) of an area, adds web basemaps and open data, runs compatible Processing algorithms and models, draws objects with SAM and exports; each step can be undone. It also organizes the layer tree, makes sliders and charts under the conversation, helps set FilterMate up, asks with choices to click when the decision is yours, and keeps a request as a recipe you run again without calling the chat model. See [docs/AGENT_MODE.md](docs/AGENT_MODE.md). |
| 🧭 **EXPLORING** | Choose on the source layer; the choice is selected on the map. Vector: one feature, several, or an expression. Raster: a band, a pixel value (picked on the map), a value range on a live histogram, classes of a paletted raster, a raster calculator expression. Point cloud: ASPRS / LiDAR HD classes, Z, intensity and return ranges, chained attribute conditions, height above a DTM. |
| 🔍 **FILTERING** | Check the layers to filter, and say whether the new filter replaces, refines, adds to or excludes from the one already set. The band between the two sections holds the relation (intersects, within, disjoint…) and the distance, and says how many features the choice would keep. Options: the shape of the buffer, centroids, a minimum coverage for polygons. |
| 📦 **EXPORTING** | Write the filtered layers as they are: vector formats, GeoTIFF / COG for rasters, LAZ / LAS / COPC / GPKG / CSV for point clouds, or a GeoPackage with an embedded QGIS project, your panels included. |
| 🔧 **CONFIGURATION** | Backends, theme, layer kinds, cache and other options, from the panel. |

**Nine combinations. One panel.** Every kind of layer can be the source or a target. Each cell links to a detailed use case:

| Source ↓ / Target → | 🗺️ Vector | 🏔️ Raster | ☁️ Point cloud |
|---|---|---|---|
| 🗺️ **Vector** (features) | [Buildings near main roads](https://www.filtermate.cloud/stories.html#s2) | [DTM around the church](https://www.filtermate.cloud/stories.html#s12) | [Point cloud around the church](https://www.filtermate.cloud/stories.html#s12) |
| 🏔️ **Raster** (value range, classes…) | [Parcels on steep slopes](https://www.filtermate.cloud/stories.html#s9) | [NDVI mask on an RGB orthophoto](https://www.filtermate.cloud/stories.html#s13) | [LiDAR points beneath rooftops](https://www.filtermate.cloud/stories.html#s14) |
| ☁️ **Point cloud** (classes, ranges…) | [Building heights measured by LiDAR](https://www.filtermate.cloud/stories.html#s10) | [DTM beneath ground points](https://www.filtermate.cloud/stories.html#s15) | [High vegetation near power lines](https://www.filtermate.cloud/stories.html#s16) |

Filtered layers keep their id, style and place in the layer tree. Unfilter, Undo / Redo and unloading the plugin put
the original source back, and project files are always saved with the original sources.

## ✨ Features

- ⚡ **Fast on large data.** Filters run as SQL on PostgreSQL / PostGIS, SpatiaLite and GeoPackage (spatial index used,
  no reload), with an OGR path for everything else. In the [documented Saint-Gaudens run](https://www.filtermate.cloud/stories.html#s1),
  12 layers from a 2.9 GB department-wide GeoPackage were filtered in under a second. Timings depend on the data, hardware and cache.
- 🌐 **Web services and remote files** (WFS, OGC API Features, ArcGIS, WMS / WMTS / XYZ, WCS, vector tiles, remote COPC / EPT): filtered and explored with bounded, cancellable reads, never on the main thread, and with an explicit refusal rather than a silently partial result. A WMS, a WMTS or a tile basemap can itself be a layer to filter: captured over the area, then cut like a local raster.
- 🤖 **AGENT** (experimental): a chat in the panel that drives FilterMate and QGIS from a sentence, Processing algorithms included, with a FilterMate
  Cloud account (sign in from its settings). Filters apply at once
  and each step can be undone; exports and added or removed layers are confirmed in the thread, without stopping QGIS, and its history keeps the requests of every project. Choose Answer, Propose, Act or Auto;
  every mode follows the rules per tool and the layers it must never change. Recipes keep a request in the project and run
  it again without any model, or by themselves each time the edits of their source are saved. When a choice is yours
  it asks with choices to click; *Set up FilterMate* asks the main settings with a few choices, with no model at all
  (from the welcome of the AGENT section, and from the menu Vector > FilterMate), and *How FilterMate works* is five short
  steps, each with the button that opens it; a team can give it its own skills, a `SKILL.md` you read and allow first. When the
  project has no such layer, it brings in what a request needs: the elevation of an area (a relief map with its
  contours in one sentence), OpenStreetMap features by tags, the population of an area, the natural risks of France. An expert mode, off by default, lets it run Python code in QGIS, shown and confirmed at each run and not undone. Optional sources: web basemaps (OpenStreetMap, Carto, IGN,
  Google Satellite, OpenTopoMap, Esri light/dark grey / imagery / topographic / street maps), a geocoder, the tables of a PostgreSQL connection of QGIS, open data portals, WFS, WMS and WMTS
  services (IGN, Géorisques), Sentinel-2 scenes, Copernicus elevation, OpenStreetMap (Overpass),
  a population grid, remote MCP connectors ([docs/AGENT_MODE.md](docs/AGENT_MODE.md)).
  CARTO now requires a [personal API key](https://www.carto.com/basemaps/apikey/); use a custom XYZ source with your
  key, or enable an Esri alternative in **Settings > Sources > Basemaps**. Hide an existing CARTO notice layer
  in QGIS's Layers panel before adding another background below it.
  The **basemaps** skill also finds official regional backgrounds (Brittany, Basque Country, Spain, Switzerland,
  Austria, Netherlands, Japan, United States), searches enabled local catalogs and reuses local raster files.
  See the [regional source list](docs/AGENT_MODE.md#regional-basemaps-and-local-backgrounds).
- 💾 **Agent data and result links.** Downloaded and generated data are files in QGIS's temporary folder until you
  choose where to save the project and its agent datasets. Choose the default export folder in **⋯ → Settings… → Permissions**.
  Layer links reveal the exact layer in the tree; output actions open the file or its folder. Sources on the web
  open only when you click their links.
- 🌐 **Dataset and source discovery.** Compare suitable sources from the local catalog, including disabled ones,
  then search the enabled services for actual datasets. Optional Web search returns unverified candidates for
  review in Sources. A recommendation does not enable a source or add a layer.
- 🗂️ **Conversation history.** Archive exchanges with **New conversation**, then reopen them from
  **History → Conversations**, or delete one, or all of them. Conversations from other projects remain available for
  consultation without changing the current project. Past actions are never replayed when opening a conversation.
- 🧩 **Processing models and providers.** The agent searches installed providers and registered models, describes
  their parameters and steps, and runs compatible treatments on project layers.
- 🎙️ **Microphone dictation.** The dictation of your system (Windows, macOS), Whisper installed on this computer, or
  FilterMate Cloud when the service offers it (counted in your units). Choose the device, the way and the language in
  **⋯ → Settings… → Integrations → Set up the microphone…**. Test the microphone level and a short transcription there
  before saving. Click again to transcribe, or press Esc to discard or cancel.
  Audio stays in memory; recognized text is inserted in the editable draft. You press Send yourself.
- 🎯 **Pipettes on the map**: similar pixels, the clicked object or every similar object on a raster, a value condition
  on a point cloud attribute.
- 🧩 **Objects drawn by SAM** (experimental): on an orthophoto, a click or a box and the SAM 2.1 model draws the object,
  locally on your CPU; similar objects are proposed, to keep or reject. The objects filter other layers, become a
  polygon layer, or are drawn from a layer of points or footprints in Processing ([docs/SEGMENTATION.md](docs/SEGMENTATION.md)).
- ✏️ **Zone on the map**: draw a rectangle, polygon, freehand shape or circle; on a vector layer it selects the features it touches, on a raster it keeps the pixels inside it, on a point cloud it cuts the targets.
- 🎨 **Raster bands**: tick the bands that drive the pipette and the value range, and display one in grey or up to three as a colour composite (false colour included).
- ↩️ **Undo / Redo** of every filter, per layer, and the history of the project in one panel, where you go back to
  before any step. **Compare** shows the map before and after the last filter, or a state you pinned, on each side
  of a line across the map.
- ⭐ **Favorites**: save a filter with its layers and settings, replay it in a click; favorites and the settings of
  each layer are saved in the project, so they travel with it. Share them with a team through a git
  repository ([docs/favorites_sharing/USER_GUIDE.md](docs/favorites_sharing/USER_GUIDE.md)).
- ⚙️ **Automation**: a Python API for scripts and other plugins; with a FilterMate Cloud account, twelve Processing
  algorithms and four ready-made models, in the toolbox, in your own models and in `qgis_process`
  ([docs/AUTOMATION.md](docs/AUTOMATION.md)).
- 🪟 **Sections as panels of QGIS**: one row of tabs lists the sections of the panel (or a rail of chips for each
  stack, or headers one above the other, if you prefer). Any section leaves the panel for a panel of QGIS, alone or grouped with others, by a right-click on its tab
  or by dragging it, and comes back the same way; QGIS puts each panel back where you left it. EXPLORING in its own
  panel shows its own list to choose the current layer. The buttons can sit under each section, and FILTERING or
  EXPORTING can be turned off. Nothing moves unless you ask.
- 🔧 **Configuration**: search a setting by name; display profile automatic from the screen or chosen (compact, normal, hidpi).
- 🧩 **QGIS 3.22 to 4.x**, Qt5 and Qt6, 🌗 light and dark themes, 🌍 34 languages.

## 📥 Installation

In QGIS: **Plugins → Manage and Install Plugins**, search for **FilterMate**, then **Install Plugin**. The FilterMate
button appears in the plugin toolbar.

Manual install: download a zip from [GitHub Releases](https://github.com/imagodata/filter_mate/releases) and use
**Plugins → Manage and Install Plugins → Install from ZIP**.

### 🖥️ Without QGIS: the standalone application

The same dock, unchanged, in a window of its own (a map, a layer panel, the QGIS libraries as the engine):

```bash
# macOS, Linux
curl -LsSf https://raw.githubusercontent.com/imagodata/filter_mate/main/standalone/install.sh | sh
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/imagodata/filter_mate/main/standalone/install.ps1 | iex"
# or, with pip or pipx already there, in any Python 3.9+
pipx install https://github.com/imagodata/filter_mate/archive/refs/heads/main.zip

filtermate parcels.gpkg dem.tif
```

`filtermate` uses the QGIS of the machine (3.22 to 4.x, found by itself), or installs a runtime of its own without
administrator rights (`filtermate setup`). A Docker image serves it in a browser. See
[docs/STANDALONE.md](docs/STANDALONE.md).

### 📋 Requirements

| | |
|---|---|
| 🟢 QGIS | 3.22 or later, QGIS 4.x included. Point cloud layers need QGIS 3.26+. |
| 🐘 PostgreSQL / PostGIS (optional) | `psycopg2`, shipped with most QGIS installs; otherwise `pip install psycopg2-binary` in the QGIS Python. |
| ☁️ PDAL (optional) | PDAL 2.4+ (`pdal` command, shipped with QGIS on Windows) for the height above a DTM and direct COPC writing. Without it, point clouds are clipped by the QGIS exporter. |
| 🧩 SAM (optional) | `onnxruntime`, installed into your QGIS profile after one confirmation, and the model (62 MB), downloaded on request. |
| 🤖 AGENT, its recipes, Processing algorithms of FilterMate | A FilterMate Cloud account, signed in from the agent settings (its tokens stay in the QGIS authentication database). No provider SDK is required. |
| 🧩 Agent Processing providers (optional) | The provider and its dependencies must be installed and active in QGIS. Agent runs that require files need QGIS 3.32+ to keep working files in the chosen project-data folder. |
| 🎙️ Microphone dictation (optional) | The dictation of the system (Windows, macOS), or Qt Multimedia for the Qt version used by QGIS plus Whisper installed from the microphone settings, a FilterMate Cloud account when the service offers dictation, or a local OpenAI-compatible transcription server. |

## 🤖 Automation in two lines

```python
from qgis.utils import plugins

api = plugins["filter_mate"].get_public_api()
api.cross_filter("mnt", ["parcelle", "lhd"], coverage_min=50,
                 raster_selection={"band": 1, "mode": "range", "minimum": 1200, "maximum": 1300})
```

With a FilterMate Cloud account, the same operation is the `filtermate:cross_filter_from_raster` algorithm of
Processing, also in `qgis_process`. See [docs/AUTOMATION.md](docs/AUTOMATION.md).

## 📚 Documentation

| | |
|---|---|
| 📖 [User guide](https://www.filtermate.cloud/guide.html) · [Guide utilisateur](https://www.filtermate.cloud/guide.fr.html) | Step by step: first filter, exploring, predicates and buffers, rasters and point clouds, favorites, export, backends, configuration. |
| 💡 [Use cases](https://www.filtermate.cloud/stories.html) · [Cas d'usage](https://www.filtermate.cloud/stories.fr.html) | Sixteen business questions covering all nine combinations: twelve QGIS recordings and four illustrated recipes, in English and French. |
| 🤖 [docs/AGENT_MODE.md](docs/AGENT_MODE.md) | The AGENT section: the FilterMate Cloud account, modes and permissions, undo, recipes, sources, library. |
| 🔒 [docs/AI_AND_DATA.md](docs/AI_AND_DATA.md) | AI and data: what the AGENT sends, to whom and when; what FilterMate Cloud keeps; no plugin telemetry. |
| 🧩 [docs/SEGMENTATION.md](docs/SEGMENTATION.md) | Objects drawn by SAM: set up, use, Processing, what it is good at, with measured results. |
| 🖥️ [docs/STANDALONE.md](docs/STANDALONE.md) | FilterMate without the QGIS application: the `filtermate` command, its engine, the browser image. |
| ⚙️ [docs/AUTOMATION.md](docs/AUTOMATION.md) | Processing algorithms and models, `qgis_process`, Python API. |
| ⭐ [docs/favorites_sharing/](docs/favorites_sharing/USER_GUIDE.md) | Sharing favorites through git repositories. |
| 🏗️ [CONTRIBUTING.md](https://github.com/imagodata/filter_mate/blob/main/CONTRIBUTING.md) | Reporting a bug, proposing a change, running FilterMate from its source. |
| 📝 [CHANGELOG.md](CHANGELOG.md) | Release notes. |

## 🛠️ Source

[github.com/imagodata/filter_mate](https://github.com/imagodata/filter_mate) holds the source of each published version,
one commit for each since 5.2.0: the files plugins.qgis.org delivers, the sources of the translations, the standalone application and
the documentation. The instructions, tools and skills of the agent are described by FilterMate Cloud; the source has a reference in the
place of those texts. What the plugin observes, the sources you ticked and how to call them, the mode of the request, the
limits reached and what a tool answers are written in the source.

🐛 Bugs and 💬 ideas: [GitHub issues](https://github.com/imagodata/filter_mate/issues) · 💬 Questions and news: [Discord](https://discord.gg/Z8hsCVndUd).

## 📄 License

GNU General Public License v3.0, see [LICENSE](LICENSE); the name and the logo are covered by
[TRADEMARKS.md](TRADEMARKS.md). Developed by [imagodata](https://github.com/imagodata) · [contact](https://filtermate.cloud/contact?lang=en).
Map data in the screenshots: BD TOPO® and LiDAR HD © IGN, Licence Ouverte 2.0.
