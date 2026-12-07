# filtermate_api

FilterMate for programs: a REST API, the tools of the AGENT chat and a stdio MCP server, all on one seam to QGIS.
How to use them is in [docs/AUTOMATION.md](../docs/AUTOMATION.md) and [docs/AGENT_MODE.md](../docs/AGENT_MODE.md).

## Layout

| Path | Contents |
|---|---|
| `accessors/` | **the seam to QGIS.** `protocol.py`: `FilterMateAccessor`, the operations every surface calls. `results.py` and `errors.py`: what an accessor answers and raises. `memory.py`: `InMemoryAccessor`, for the tests and a server without QGIS. `qgis.py`: `QGISFilterMateAccessor`, on the running plugin. `main_thread.py`: runs its calls on the Qt main thread |
| `server/` | **the REST surface.** `factory.py`: `create_app`. `middleware.py` and `auth.py`: body size, loopback `Host`, cross-site writes, API key. `routers/`: the routes. `filtermate_api.server` gives `create_app` and `app` (built on first use, for `uvicorn filtermate_api.server:app`) |
| `agent_tools.py` | **the chat surface**: one handler per tool of the AGENT chat and of the MCP server built in the plugin |
| `mcp/` | **the stdio MCP surface**: a server started by an MCP client outside QGIS, which relays each tool to the REST API |
| `export_root.py`, `filter_combine.py`, `layer_listing.py`, `raster_selection.py`, `source_gate.py` | rules the surfaces share: where an export may be written, how a filter adds to the one in place, how layers are listed, what a raster selection by objects may hold, which sources may be read |
| `config.py` | `APIConfig`: host, port, key, CORS, export folder |
| `run_api.py`, `__main__.py` | `python -m filtermate_api` |
| `plugin_package.py` | the names under which the plugin is imported in this process |

## Rules

Checked by `tests/unit/api/test_api_layout.py`:

* **FastAPI stays in `server/`** (and uvicorn in `run_api.py`), and no other module imports from `server/`.
  The stdio MCP server runs in the Python of its
  client, where only `mcp` is installed: `mcp/` and what it imports (`layer_listing.py`, `raster_selection.py`,
  `accessors` for the header of a refusal) are plain Python. A rule the routes share with another surface goes in a
  module of the root, not in `server/`.
* **No module imports QGIS or Qt at its top**: `accessors/main_thread.py` tries Qt there and goes without;
  `accessors/qgis.py` imports QGIS inside the functions that run there. It does not make every module importable
  without QGIS: `agent_tools.py` and `accessors/qgis.py` take rules from the `core` package of the plugin, which
  imports `qgis.core` (the tests give it a stand-in).
* **A moved module leaves no alias at its former path**: the imports follow.

And by convention:

* A surface never touches QGIS: it calls a `FilterMateAccessor`. Only `accessors/qgis.py` reaches for the running
  plugin (its dock, its layers, its tasks), through `_plugin_module`, and every call runs on the Qt main thread.
  Other modules take rules from the plugin (`core.agent`, `core.domain`, `adapters.agent.settings`): by a relative
  import first, then by name, the plugin root being on the path when the package is loaded on its own.
* Imports inside the package are relative: it is `filter_mate.filtermate_api` in QGIS and `filtermate_api` under
  uvicorn. A module one package deeper has one more dot to the plugin (`...core`), and `_plugin_module` counts them.
  `mcp/__main__.py` alone names the package: run as a script, it puts the plugin root on the path first.
