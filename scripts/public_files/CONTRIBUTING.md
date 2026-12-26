# Contributing to FilterMate

This repository holds the source of each published version of FilterMate, one commit for each version since 5.2.0: the files of
the plugin as plugins.qgis.org delivers them, the sources of the translations, the standalone application and the
documentation. The work between two versions is done elsewhere, with the tests.

## Reporting a bug

Open an issue at <https://github.com/imagodata/filter_mate/issues>. Give the FilterMate and QGIS versions, the
operating system, the data source (PostgreSQL, GeoPackage, Shapefile, raster, point cloud), the steps, and the relevant
lines of the FilterMate log or of QGIS's Log Messages panel. Remove what is private from them first.

## Proposing a change

Open an issue before you write code: it says whether the change fits, and what it touches. A pull request is read here,
then applied to the next version by hand, with your name in the changelog; it is not merged with the button, since each
version replaces the files of `main`. For a first contribution of code, we send you a short contributor agreement in
the issue.

## Running it from the source

The root of this repository is the folder of the plugin, which must be called `filter_mate`. Link or copy it into the
plugins folder of your QGIS profile, restart QGIS, then enable FilterMate in the plugin manager. The application without
QGIS is described in [docs/STANDALONE.md](docs/STANDALONE.md).

## Code rules

- FilterMate runs in QGIS 3.22 to 4.x, with Qt5 and Qt6. Import Qt through `qgis.PyQt`, never `PyQt5` or `PyQt6`.
- Use scoped enums: `Qt.ItemDataRole.UserRole`, not `Qt.UserRole`.
- `QAction`, `QShortcut` and the other classes Qt6 moved to `QtGui` are imported from there, with a `QtWidgets` fallback
  in `except ImportError`.
- Call `setSubsetString` on the main thread only.
- PEP 8, lines of 200 characters at most.

## Translations

`i18n/FilterMate.pro` lists the source files and the 34 `FilterMate_<locale>.ts` files; `lrelease` compiles them to the
`.qm` files the plugin reads. A correction of a wording is welcome as an issue: the language, the text shown, the text
you expect.

## Instructions of the agent

The main instructions of AGENT, the descriptions of its tools and the instructions of its skills are held by FilterMate
Cloud. Their places in the source hold a reference, `{{fm:…}}`, which the service replaces. What a request sends, and to whom, is in
[docs/AI_AND_DATA.md](docs/AI_AND_DATA.md).

## License

FilterMate is under the GNU General Public License v3.0 ([LICENSE](LICENSE)); the name and the logo are covered by
[TRADEMARKS.md](TRADEMARKS.md).
