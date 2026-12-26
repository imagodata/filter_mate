# Contributing to FilterMate

FilterMate is a QGIS plugin (QGIS 3.22 to 4.x, Qt5 and Qt6). This page covers what you need to change the code and get a pull request merged. The source tree is described in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Reporting a bug

Open an issue at <https://github.com/imagodata/filter_mate/issues>. Give the FilterMate and QGIS versions, the operating system, the data source (PostgreSQL, GeoPackage, Shapefile, raster, point cloud), the steps, and the relevant lines of the FilterMate log or of QGIS's Log Messages panel.

## Environment

The unit tests run without QGIS: `tests/conftest.py` replaces the `qgis.*` modules with mocks.

```bash
python -m pip install -r requirements-test.txt     # pytest, pytest-cov, pytest-mock
python -m pytest tests/ -v -o "addopts="
```

CI (`.github/workflows/test.yml`) runs flake8 and the tests on Python 3.10 and 3.12. Use one of them locally. `-o "addopts="` drops the `addopts` of `pytest.ini`, as in CI.

Lint the plugin code with the CI command:

```bash
pip install flake8
python -m flake8 --extend-exclude=tests,scripts,website,docs --count
```

The REST API tests in `tests/api/` are skipped when `fastapi` is missing. CI does not install it; to run them, also install `requirements-api.txt`.

## Tests in a real QGIS

Mocks cannot show what QGIS does, so the scripts in `tests/qgis_headless/` run inside the official QGIS Docker images. They are not pytest modules. The header of `.github/workflows/qgis-headless.yml` has the commands; from the repository root:

```bash
# Engine: Processing and the public API on synthetic data
docker run --rm -v "$PWD:/src:ro" qgis/qgis:ltr bash -c \
  'python3 /src/tests/qgis_headless/make_fixtures.py /tmp/fm && python3 /src/tests/qgis_headless/run_smoke.py /tmp/fm'

# Dock: QGIS with its GUI under Xvfb
docker run --rm -v "$PWD:/src:ro" -e FM_FIXTURES=/tmp/fm qgis/qgis:ltr bash -c \
  'python3 /src/tests/qgis_headless/make_fixtures.py /tmp/fm && xvfb-run -a qgis --nologo --noversioncheck \
   --profiles-path /tmp/profiles --code /src/tests/qgis_headless/run_gui_smoke.py'
```

Each check prints `PASS`, `FAIL`, `SKIP` or `XFAIL`; only `FAIL` fails the run. CI runs the scripts on QGIS 3.22, 3.28, 3.34, 3.44 (with and without PDAL), 4.2 and the nightly image. Run them when you touch the dock, the coverage code (`adapters/qgis/coverage_layers/`) or anything that loads at plugin start.

## Code rules

- Python 3.10 or later, PEP 8, Google-style docstrings. flake8 is configured in `.flake8` (line length 200).
- Import Qt through `qgis.PyQt`, never `PyQt5` or `PyQt6` directly.
- Qt5/Qt6 and old QGIS versions are protected by tests that parse the source (AST) and fail on a known bad pattern. They apply to the whole plugin:
  - `tests/test_no_unscoped_qt_enums.py`: use scoped enums (`Qt.ItemDataRole.UserRole`, not `Qt.UserRole`).
  - `tests/test_no_qtwidgets_relocated_symbols.py`: `QAction`, `QShortcut` and the other classes moved to `QtGui` in Qt6 are imported from `QtGui` with a `QtWidgets` fallback in `except ImportError`.
  - `tests/test_no_unguarded_sip_import.py`: `import sip` sits in a `try`.
  - `tests/test_no_bare_disconnect_on_qgis_signals.py`: disconnect your own slot, not every receiver of a QGIS signal.
  - `tests/test_no_clear_on_map_layer_combobox.py`: do not call `clear()` on `QgsMapLayerComboBox`.
  - `tests/test_no_layout_insert_item_temporaries.py`: use `insertSpacerItem` or `addItem` for spacers.
  - `tests/test_package_import_exports.py`: a name imported from a plugin package must exist in its `__init__.py`.
- Call `setSubsetString` on the main thread only. A `QgsTask` queues subset requests and applies them in `finished()`.
- The plugin must load on QGIS 3.22 (see `metadata.txt`). Check a new QGIS API against the oldest version, or let the headless job do it.
- Add a test with a fix, as the guards above do. Put it under `tests/unit/` next to the module's tests; a bug that only a real QGIS shows goes into a `tests/qgis_headless/` script.

## Translations

Strings shown to users go through `tr()` or `QCoreApplication.translate`. `i18n/FilterMate.pro` lists the source files and the 34 `FilterMate_<locale>.ts` files; the compiled `.qm` files are committed. When you add a file with translatable strings, add it to the `SOURCES` of `FilterMate.pro`. Update the `.ts` files with Qt's `pylupdate` and compile them with `lrelease` (the repository has no script for it), and commit both `.ts` and `.qm`.

## Building the zip

```bash
bash scripts/prepare_plugin_zip.sh
```

It reads the version from `metadata.txt` and writes `dist/filter_mate_v<VERSION>.zip` without tests, scripts, website, `.ts` files and development folders. This zip is for a QGIS of ours: it is **never published** (`scripts/publish_qgis.py` refuses it), the one of FilterMate Cloud below is. Releases are made by pushing a `v<version>` tag; `.github/workflows/release.yml` checks the tag against `metadata.txt`, tests, builds the zip of FilterMate Cloud and publishes. The release job also runs `scripts/publish_qgis.py <zip> --validate-only`, which scans the unpacked zip with Bandit, detect-secrets and flake8 (what plugins.qgis.org blocks a version for, whatever the severity; B404 `import subprocess` is not counted). Run it before tagging; it uses the installed tools, else `uvx`, else `pip --target`. Accept a false positive with `# nosec Bxxx - reason`, `# pragma: allowlist secret` or `# noqa: Exxx`, never by skipping the scan. Describe user-visible changes in `CHANGELOG.md`.

### The zip of FilterMate Cloud

```bash
python3 scripts/export_agent_texts.py --out ../filtermate-cloud/filtermate_cloud/agent_texts.json \
    --merge ../filtermate-cloud/filtermate_cloud/agent_texts.json
bash scripts/prepare_plugin_zip.sh --cloud --served ../filtermate-cloud/filtermate_cloud/agent_texts.json
```

The plugin of FilterMate Cloud does not ship the texts of its agent: the instructions, the descriptions of the tools and of their arguments, and the instructions of the skills are references the service puts back (`core/agent/served.py`). `--cloud` writes `dist/filter_mate_v<VERSION>-cloud.zip`: `scripts/served_stubs.py` names the texts in the copy and writes `core/agent/served_sizes.json`, then stops the build if a request of the copy to FilterMate Cloud is not, byte for byte, the one this repository sends, or if a file of the copy still holds a text (half of its sentences). That copy offers FilterMate Cloud alone (`served.CLOUD_ONLY`, true when `served_sizes.json` is there): the REST API and the MCP server of `filtermate_api`, the providers other than FilterMate Cloud with their keys and model lists, the MCP server built into the plugin and the eval cases of the skills stay in the repository (`OUT_OF_CLOUD` of `scripts/served_stubs.py`, which removes them and checks that none is left). Code the copy keeps reads those modules only where a fuller copy uses them, inside the function, never at the top of a module: `tests/unit/agent/test_cloud_only.py` and the bench below check it. `--served` checks that the file of texts of the service names every text of this version; that file goes to the repository of the service and is deployed before the zip is published, or the service answers 422 `agent_text_unknown`. `tests/qgis_headless/check_cloud_build.py` (python3 in a QGIS image) loads such a copy and talks to a local service that composes requests by the same rules. `.github/workflows/release.yml` builds this zip and no other: it reads the file of the texts in the repository of the service (secrets `CLOUD_SERVICE_REPOSITORY`, its name, and `CLOUD_SERVICE_TOKEN`, read-only on that repository alone) and stops without them; `scripts/check_service_texts.py` also stops it, dry run included, while the service in production does not hold that version of the texts. `scripts/publish_qgis.py` replays the checks of the build on the files of the zip before any upload.

Before tagging a release:

1. `docs/releases/<version>.md`: what a user has to know, on one page. The release job copies it into the GitHub release (which takes 125,000 characters at most). Then one section `## [<version>] - <date>` in `CHANGELOG.md` with the whole list; a version that gathers numbers never published has them in its own section. Keep `## [Unreleased]` above it.
2. `version=` and the `changelog=` field of `metadata.txt`, then the badge of `README.md`. No `%` in `metadata.txt`: the configuration parser reads it (a test checks this).
3. `python -m pytest tests/ -o "addopts="`, the headless scripts in the QGIS Docker images (`tests/qgis_headless/`) on 3.22, the LTR and the latest stable, and a real QGIS run of what changed.
4. The two commands of the zip of FilterMate Cloud above, the deployment of the texts, `python3 scripts/check_service_texts.py --served <agent_texts.json>`, then `python3 scripts/publish_qgis.py dist/filter_mate_v<version>-cloud.zip --validate-only`; read its own exit code, not the one of a pipe.
5. The sales and the trial of FilterMate Cloud are open, as the notes say.
6. Push the tag `v<version>` on the merge commit. **Never push this repository or its tag where anyone can read it**: GitHub joins the whole tree to every tag (« Source code »), with the texts of the agent in words, whatever the zip holds. What the public repository gets has to be decided before the first release of FilterMate Cloud. **The tag publishes**: plugins.qgis.org refuses a version number it has already received, even after a failed or manual upload, so never upload a zip by hand before the tag, and use a new number for any other try.
7. Merge the site changes for the release (`website/`) after the tag: every push to `main` that touches `website/` deploys GitHub Pages.

## Commits and pull requests

- Branch from `main`; pull requests target `main` and are merged with a merge commit once the checks pass. The Tests and QGIS headless workflows are turned off on GitHub for now: run them locally (pytest, flake8, headless scripts in Docker) and say so in the pull request.
- Write the commit subject in English, as a sentence about the behaviour, not the diff. The history reads, for example, "A removed layer no longer breaks the panel update, and its history goes too" and "REST API: web pages can no longer drive QGIS through the browser". A short prefix for an area is fine (`i18n:`, `Favorites sharing:`).
- Keep one subject per commit. Explain the cause in the body when the fix is not obvious.
- In the pull request, say what a user sees before and after, and how you tested (unit tests, headless run, real QGIS version).
