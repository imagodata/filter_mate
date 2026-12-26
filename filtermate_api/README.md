# filtermate_api

The junction between the agent of FilterMate and QGIS. The tools of the AGENT chat are handlers that call an accessor,
and the accessor acts on the running plugin. The agent is described in [docs/AGENT_MODE.md](../docs/AGENT_MODE.md).

## Layout

| Path | Contents |
|---|---|
| `accessors/` | **the seam to QGIS.** `protocol.py`: `FilterMateAccessor`, the operations the tools call. `results.py` and `errors.py`: what an accessor answers and raises. `qgis.py`: `QGISFilterMateAccessor`, on the running plugin. `main_thread.py`: runs its calls on the Qt main thread. The tests have their own, `tests/memory_accessor.py` |
| `agent_tools.py` | one handler per tool of the AGENT chat |
| `export_root.py` | where an export may be written |
| `config.py` | the export folder of the agent |
| `filter_combine.py` | how a filter adds to the one in place |
| `layer_listing.py` | how layers are listed |
| `plugin_package.py` | the names under which the plugin is imported in this process |

## Rules

Checked by `tests/unit/api/test_api_layout.py`:

* **No module imports QGIS or Qt at its top**: `accessors/main_thread.py` tries Qt there and goes without;
  `accessors/qgis.py` imports QGIS inside the functions that run there. It does not make every module importable
  without QGIS: `agent_tools.py` and `accessors/qgis.py` take rules from the `core` package of the plugin, which
  imports `qgis.core` (the tests give it a stand-in).
* **Every relative import leads to a module.** Imports inside the package are relative, and a module one package
  deeper has one more dot to the plugin (`...core`).
* **A moved module leaves no alias at its former path**: the imports follow.

And by convention:

* A surface never touches QGIS: it calls a `FilterMateAccessor`. Only `accessors/qgis.py` reaches for the running
  plugin (its dock, its layers, its tasks), through `_plugin_module`, and every call runs on the Qt main thread.
