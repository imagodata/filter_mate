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

It reads the version from `metadata.txt` and writes `dist/filter_mate_v<VERSION>.zip` without tests, scripts, website, `.ts` files and development folders. This zip is for a QGIS of ours: it is **never published** (`scripts/publish_qgis.py` refuses it), the one of FilterMate Cloud below is. `scripts/publish_qgis.py <zip> --validate-only` scans the unpacked zip with Bandit, detect-secrets and flake8 (what plugins.qgis.org blocks a version for, whatever the severity; B404 `import subprocess` is not counted); it uses the installed tools, else `uvx`, else `pip --target`. Accept a false positive with `# nosec Bxxx - reason`, `# pragma: allowlist secret` or `# noqa: Exxx`, never by skipping the scan. Describe user-visible changes in `CHANGELOG.md`.

### The zip of FilterMate Cloud

```bash
python3 scripts/export_agent_texts.py --out ../filtermate-cloud/filtermate_cloud/agent_texts.json \
    --merge ../filtermate-cloud/filtermate_cloud/agent_texts.json
bash scripts/prepare_plugin_zip.sh --cloud --served ../filtermate-cloud/filtermate_cloud/agent_texts.json
```

The plugin of FilterMate Cloud does not ship the texts of its agent: the instructions, the descriptions of the tools and of their arguments, and the instructions of the skills are references the service puts back (`core/agent/served.py`). `--cloud` writes `dist/filter_mate_v<VERSION>-cloud.zip`: `scripts/served_stubs.py` names the texts in the copy and writes `core/agent/served_sizes.json`, then stops the build if a request of the copy to FilterMate Cloud is not, byte for byte, the one this repository sends, or if a file of the copy still holds a text (half of its sentences). That copy goes with an account of FilterMate Cloud (`served.CLOUD_ONLY`, true when `served_sizes.json` is there). The eval cases of the skills stay in the repository (`OUT_OF_CLOUD` of `scripts/served_stubs.py`, which removes what it lists and checks that none is left). `--served` checks that the file of texts of the service names every text of this version; that file goes to the repository of the service and is deployed before the zip is published, or the service answers 422 `agent_text_unknown`. `tests/qgis_headless/check_cloud_build.py` (python3 in a QGIS image) loads such a copy and talks to a local service that composes requests by the same rules. `.github/workflows/release.yml` builds this zip and no other: it reads the file of the texts in the repository of the service (secrets `CLOUD_SERVICE_REPOSITORY`, its name, and `CLOUD_SERVICE_TOKEN`, read-only on that repository alone) and stops without them; `scripts/check_service_texts.py` also stops it, dry run included, while the service in production does not hold that version of the texts. `scripts/publish_qgis.py` replays the checks of the build on the files of the zip before any upload.

## Releasing a version

One list, in this order. Each step says who does it, the command, what proves it, and what undoes it. GitHub Actions is off on the development repository, so **a person runs every step**, from the root of this repository, on the commit to release, with `V` set to the version (`V=5.2.0`) and the repository of the service cloned beside it (`../filtermate-cloud`). If Actions is turned on again, the tag of step 7 starts `.github/workflows/release.yml`, which checks, builds, sends the zip to plugins.qgis.org and creates a Release in the development repository: do not push that tag before step 6 is done, and do not send the zip a second time at step 8.

**Never push this repository or one of its tags where anyone can read it**: GitHub joins the whole tree to every tag (« Source code »), with the texts of the agent in words, whatever the zip holds. The public repository takes a tag `v<version>` too, on the commit of the copy of step 6 and on no other.

**Rehearse it first**, on the commit to release, as often as needed: `bash scripts/rehearse_release.sh ../rehearsal-$V` plays every step below that sends nothing (the section of the CHANGELOG, the invitation to Discord, the texts, the site, the promises, the zip, its validation, the public copy with its commit and its tag, the addresses) in a new directory, and gives the result of each in one line. The public clone it makes has no address to push to.

0. **Prepare the version.** *A person.*
   - `docs/releases/$V.md`: what a user has to know, on one page (the Release takes 125,000 characters at most). One section `## [$V] - <date>` in `CHANGELOG.md` with the whole list; a version that gathers numbers never published has them in its own section. Keep `## [Unreleased]` above it.
   - `version=` and `changelog=` of `metadata.txt` (no `%` there: the configuration parser reads it), the badge of `README.md`, the tag named by `standalone/install.sh` and `install.ps1`.
   - `description=`, `about=` and `tags=` of `metadata.txt` are the page of the plugin on plugins.qgis.org: step 8 replaces what is there, and a text typed on that site is lost. The search of QGIS looks for the exact words typed in the name, the description, the author and the tags, never in `about`.
   - `python3 scripts/check_release_links.py --invitations`: the invitation to Discord is still valid and has no date of end (its page answers 200 either way).
   - A new minor version with its upgrade page: `website/upgrade-<minor>.html` and `.fr.html`, then `UPGRADE_SERIES` and `UPGRADE_SEEN` of `filter_mate.py` (the dialog of what is new opens that page).
   - The legal pages and the page for teams stay drafts in `website/`, with their blanks. What fills them is a sheet **outside the repository**: `cp scripts/release_site.example.ini ~/.config/filtermate/release-site.ini`, then complete it. `scripts/build_release_site.py` (step 2) names each value still missing and the pages that wait for it. A draft that is not ready is left out by `leave_out`, with every link to it; it joins the site once its review has a date in the sheet. A new page of its own must have neither mark nor `noindex`, and be in the list `urls` of `scripts/build_site_translations.py`.
   - Proof: `python -m pytest tests/ -o "addopts="`, the headless scripts in the QGIS Docker images (`tests/qgis_headless/`) on 3.22, the LTR and the latest stable, a real QGIS run of what changed. Commit and merge.
   - Undo: nothing has left the repository.

1. **Deploy the texts of the agent.** *A person.*
   ```bash
   python3 scripts/export_agent_texts.py --out ../filtermate-cloud/filtermate_cloud/agent_texts.json \
       --merge ../filtermate-cloud/filtermate_cloud/agent_texts.json
   (cd ../filtermate-cloud && python3 ops/published_texts.py check)   # then commit, merge
   # the server, in /opt/filtermate-cloud holding that revision (README of the service):
   sudo docker compose build api && sudo docker compose up -d --no-deps api
   # back here:
   python3 scripts/check_service_texts.py --served ../filtermate-cloud/filtermate_cloud/agent_texts.json
   ```
   - Proof: the last command says the service holds the texts of this plugin.
   - Undo: deploy the former revision of the service, after `python3 ops/published_texts.py check --texts <its agent_texts.json>`. `--merge` keeps the texts of the versions before, which stay served.

2. **Build the site, and check the promises.** *Scripts, run by a person.* The service must already offer what the texts promise firmly (trial, dictation, sales, units, prices): open it first, or write « when the service offers it ». `sales = closed` of the sheet says the prices « once sales open ». It must have the contact form too (`https://filtermate.cloud/contact`), where every page leads: no page prints an email address, robots gather them.
   ```bash
   python3 scripts/build_release_site.py --out build/site-$V           # a new directory
   python3 scripts/check_release_promises.py --url https://filtermate.cloud --site build/site-$V
   python3 scripts/build_release_site.py --server-lines                # what .env of the service must hold
   ```
   - Proof: « Site ready to publish », then « Every firm promise is confirmed », exit status 0 for both. It reads English and French; the other home pages are generated from `website/index.html`. The third command gives its lines in two groups: the durations go in `.env` of the service **before** step 3 (its README, « Données gardées et durées »), so that what the privacy policy says is true; the addresses of the legal pages **after** it, once they answer.
   - Undo: delete the directory; nothing has left this computer.

3. **Publish the site.** *A person.* A push of `website/` publishes nothing: the script of the service copies the site of step 2 to the server, and refuses a page that still holds a mark. **Never give it `website/` itself**: it holds the drafts.
   ```bash
   ssh filtermate-vps cat /opt/filtermate-cloud/DEPLOYED_SITE          # note it: the way back
   (cd ../filtermate-cloud && SITE_REVISION=$(git -C ../filter_mate rev-parse HEAD) ops/deploy_site.sh ../filter_mate/build/site-$V)
   curl --fail --head https://www.filtermate.cloud/upgrade-5.2.html    # the upgrade page of this series
   ```
   - Proof: « Site published on … », and the page answers 200.
   - Undo: publish again the directory of the site before (keep it), or build it from the revision noted. For a revision before 5.2.0, check it out and run `ops/deploy_site.sh` on its `website/`.
   - The day sales open: `sales = open` in the sheet, `terms` out of `leave_out`, then steps 2 and 3 again.

4. **Build the zip.** *A script, run by a person.*
   ```bash
   bash scripts/prepare_plugin_zip.sh --cloud --served ../filtermate-cloud/filtermate_cloud/agent_texts.json
   ```
   - Proof: « Build complete! » and `dist/filter_mate_v$V-cloud.zip`. Steps 5 to 9 use this file and no other.
   - Undo: delete `dist/`.

5. **Validate the zip.** *A script, run by a person.*
   ```bash
   python3 scripts/publish_qgis.py dist/filter_mate_v$V-cloud.zip --validate-only
   ```
   - Proof: « Validated FilterMate $V », exit status 0 (read its own, not the one of a pipe).
   - Undo: nothing to undo.

6. **The public copy and the public tag.** *A person*; `scripts/public_copy.py` writes and stages the files, it never commits nor pushes, and nothing else creates the public tag. Nothing may be left to commit here.
   ```bash
   git clone https://github.com/imagodata/filter_mate.git ../filter_mate-public
   python3 scripts/public_copy.py dist/filter_mate_v$V-cloud.zip ../filter_mate-public
   git -C ../filter_mate-public commit -m "FilterMate $V"
   git -C ../filter_mate-public tag v$V
   git -C ../filter_mate-public push origin HEAD:main v$V
   ```
   - Proof: « FilterMate $V in … staged, not committed », then `curl --fail -L -o /dev/null https://github.com/imagodata/filter_mate/archive/refs/tags/v$V.zip` (what the installers download).
   - Undo: `git -C ../filter_mate-public push origin :refs/tags/v$V`, then a commit that reverts the copy. What was public may already have been copied: it cannot be taken back.

7. **The tag of the development.** *A person*, on the merge commit of step 0, to the development remote only (`private` here; **never `origin` where it is the public repository**: that push would publish the whole tree).
   ```bash
   git tag v$V && git push private v$V
   ```
   - Proof: `git ls-remote --tags private v$V` names the commit.
   - Undo: `git push private :refs/tags/v$V && git tag -d v$V`.

8. **Send the zip to plugins.qgis.org.** *A person* (the release job when Actions is on).
   ```bash
   OSGEO_USERNAME=… OSGEO_PASSWORD=… python3 scripts/publish_qgis.py dist/filter_mate_v$V-cloud.zip
   ```
   - Proof: « QGIS accepted upload for $V », then the version on <https://plugins.qgis.org/plugins/filter_mate/> once approved, with the description and the tags of `metadata.txt`.
   - Undo: none from here. plugins.qgis.org refuses a version number it has already received, even after a failed upload: a correction takes a new number.

9. **The public Release, with the zip.** *A person: a missing link, no script nor workflow creates it* (the one of `release.yml` is in the repository where it runs).
   ```bash
   gh release create v$V dist/filter_mate_v$V-cloud.zip --repo imagodata/filter_mate --verify-tag \
       --title "FilterMate v$V" --notes-file docs/releases/$V.md
   ```
   - Proof: the address it prints shows the notes and the zip.
   - Undo: `gh release delete v$V --repo imagodata/filter_mate` (the tag stays).

   Then the head of the page of the repository, which no file holds (350 characters and 20 topics at most). The first command keeps what it says now, the way back:
   ```bash
   gh repo view imagodata/filter_mate --json description,homepageUrl,repositoryTopics | tee ../github-page-before-$V.json
   gh repo edit imagodata/filter_mate --homepage "https://www.filtermate.cloud/" \
       --description "Build your own GIS app inside QGIS: filter multiple layers at once by location, buffer or expression, add panels, widgets and charts, then export. Vector, raster and LiDAR. Free and open source; the optional AI agent works with a FilterMate Cloud account." \
       --remove-topic data,exploratory-data-analysis,vector-database,ogr,sql \
       --add-topic pyqgis,gis,spatial-analysis,vector,raster,lidar,point-cloud,geopackage,openstreetmap,ai-agent,dashboard,no-code
   ```
   - Proof: `gh repo view imagodata/filter_mate --json description,homepageUrl,repositoryTopics` shows the new description, the site and 20 topics.
   - Undo: `gh repo edit` with the values kept.

10. **Register the published texts.** *A person*, the same day, from the very zip that was sent.
    ```bash
    (cd ../filtermate-cloud && python3 ops/published_texts.py add ../filter_mate/dist/filter_mate_v$V-cloud.zip \
        && git add filtermate_cloud/published_texts.json && git commit -m "chore: texts of FilterMate $V registered")
    ```
    It refuses when a text of the zip is missing from the service. Merge the commit as any other.
    - Proof: exit status 0 and the version in `filtermate_cloud/published_texts.json`.
    - Undo: `python3 ops/published_texts.py remove $V`, never by hand.

11. **Check what is out.** *A script, then a person.*
    ```bash
    python3 scripts/check_release_links.py --online
    ```
    - Proof: « the … addresses answer », exit status 0 (a 200 does not say the page is the new one: open `docs/AI_AND_DATA.md` of the public repository and the upgrade page). Then install the version in a QGIS from plugins.qgis.org and open the dialog of what is new.
    - Undo: nothing to undo; an address that does not answer points at the step above to do again.

## Commits and pull requests

- Branch from `main`; pull requests target `main` and are merged with a merge commit once the checks pass. The Tests and QGIS headless workflows are turned off on GitHub for now: run them locally (pytest, flake8, headless scripts in Docker) and say so in the pull request.
- Write the commit subject in English, as a sentence about the behaviour, not the diff. The history reads, for example, "A removed layer no longer breaks the panel update, and its history goes too". A short prefix for an area is fine (`i18n:`, `Favorites sharing:`).
- Keep one subject per commit. Explain the cause in the body when the fix is not obvious.
- In the pull request, say what a user sees before and after, and how you tested (unit tests, headless run, real QGIS version).
