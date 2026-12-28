# filtermate_core

The filtering semantics of FilterMate, free of any host: no QGIS, no Qt, no GDAL.
It is the part of the plugin another GIS (or a plain Python program) can embed.

## Layout

| Package | Contents |
|---|---|
| `domain/` | value objects and criteria: filter expressions and results, layer descriptions, raster and point-cloud criteria, centroid targets; `datasource_uri` reads the table and geometry column of a QGIS URI as `QgsDataSourceUri` does; `wkt_bounds` boxes a linear WKT as `QgsGeometry.boundingBox()` does (or answers None) |
| `filter/` | expression combination (`expression_combiner`), sanitisation, SQL quoting, server dialects, transfer policy |
| `optimization/` | query analysis, combined-query optimiser, performance advisor |
| `services/` | host-free application services: filter, expression, buffer, source-subset buffer |
| `ports/` | the interfaces a host implements for the core: backend, filter executor, repository, cache, materialized views, geometric filter backends, host layer and geometry (`qgis_port`, kept under its historical name) |
| `geometry/` | `IGeometry` on shapely (`ShapelyGeometry`, reprojection with pyproj) and the spatial filter's semantics: `source_union` + `matches` (see below) |
| `sql/postgresql/` | **the PostGIS SQL of the spatial filters** (`PostgreSQLSqlBuilder`, see below), the filter-chain optimiser, QGIS expression → PostGIS (`qgis_expression`), object names (`naming`), SQL safety checks, optimiser, materialized-view reference tracking |
| `sql/identifiers.py` | `sanitize_sql_identifier` |
| `sql/spatialite/` | **the SpatiaLite / GeoPackage SQL of the spatial filters** (`SpatialiteSqlBuilder`, GeoPackage R-tree prefilter read with `sqlite3`), QGIS expression → SpatiaLite (`qgis_expression`), index and temp-table managers, cache, Spatialite connection |
| `tasks/builders/` | subset-string builder shared with the host's task layer |
| `log.py`, `constants.py`, `digest.py` | logger access, the constants the SQL generation needs, the MD5 of names and cache keys |

## Rules

<!--private-->Checked by `tests/test_filtermate_core_is_host_free.py`:
<!--/private-->

* no import of `qgis`, `PyQt*`, `osgeo`, `sip` or the QGIS `processing` package,
  not even lazily or inside `try`;
* no import of the plugin's other packages (`core`, `adapters`, `infrastructure`,
  `config`, `ui`, ...): the core is imported by them, never the reverse;
* only relative imports inside the package, so it works both vendored in the
  plugin (`filter_mate.filtermate_core`) and standalone (`import filtermate_core`
  with the repository root on `sys.path`).

A function that receives a host object (a layer, a field) treats it as
duck-typed and documents the methods it calls.

## Importing the core from the plugin

The modules that moved here have no alias at their former paths
(`core/filter/expression_combiner.py`, `adapters/backends/postgresql/sql_safety.py`, ...)
since 2026-12-07: in QGIS, one name for each class and for each `mock.patch`
target. A module of the plugin imports the core by a relative import, then by
its top-level name:

```python
try:
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
```

In QGIS the first line gives the core of the plugin
(`filter_mate.filtermate_core` in a folder named `filter_mate`); the second
serves a module imported from the repository root, or by a test that builds a
package of its own. Where the import already sat in a `try` that does without
the core, or under `TYPE_CHECKING`, it is the relative line alone.

A unit test can therefore meet two copies of the core, `filtermate_core.*` and
`<package>.filtermate_core.*`:

- it patches the copy the module under test imported
  (`filtermate_core.domain.layer_kind` when its package is a bare stand-in);
- a stand-in it registers under `<package>.filtermate_core.*` is removed from
  `sys.modules` once the module under test is loaded: the modules of the core
  import each other by these names, and `filter_mate` is a package many test
  files share.

<!--private-->`tests/test_filtermate_core_imports.py` holds the form of these imports.<!--/private-->

## Standalone use

```python
import sys
sys.path.insert(0, "/path/to/filter_mate")  # the repository root

from filtermate_core.filter.expression_combiner import combine_expressions
```

Everything a host must provide is declared in `ports/`.

## PostGIS SQL for any host

`sql.postgresql.expression_builder.PostgreSQLSqlBuilder` writes the PostGIS
expression of a spatial filter (simple WKT, `EXISTS` against the source
table, filter chaining, union semantics, buffers, reprojection). A host
subclasses it and provides:

| Method | Abstract / default | QGIS (`adapters.backends.postgresql.expression_builder`) |
|---|---|---|
| `supports_layer`, `apply_filter` | abstract | provider check, subset string on the layer |
| `_connection_for_layer(layer)` | `None`: no statement timeout, no pre-computed buffer table (a dynamic buffer is inlined, or `None` is returned in filter chaining, where only the table works) | the layer's psycopg2 connection |
| `_notify_user_warning(message)` | the log | the QGIS message log |
| `_authid_to_srid`, `_srid_is_geographic` | `EPSG:<n>` and known lon/lat SRIDs | the QGIS CRS database, then the defaults |

Layers are duck-typed: `dataProvider().dataSourceUri()`, `crs().postgisSrid()`,
`fields()`.<!--private--> `tests/unit/core/sql/test_postgresql_sql_builder.py` checks that the
core alone writes the SQL the plugin writes in QGIS.<!--/private-->

## SpatiaLite / GeoPackage SQL for any host

`sql.spatialite.expression_builder.SpatialiteSqlBuilder` writes the SpatiaLite
expression (inlined source WKT, GeoPackage R-tree prefilter, inline cost
budget, OGR fallback sentinel). A host subclasses it:

| Method | Abstract / default | QGIS (`adapters.backends.spatialite.expression_builder`) |
|---|---|---|
| `supports_layer`, `apply_filter` | abstract | provider check, subset string on the layer |
| `_wkt_bounds_in_target_crs(wkt, source_srid, target_srid)` | `domain.wkt_bounds` in the source CRS, None when the SRIDs differ (no prefilter) | `QgsGeometry` + `QgsCoordinateTransform` |
| `_json1_available()` | False: a costly source stays inline | GDAL's SQLite JSON1 probe |

<!--private-->`tests/unit/core/sql/test_spatialite_sql_builder.py` checks that the core
alone writes the plugin's SQL, R-tree prefilter included.<!--/private-->

## The spatial filter without a database

`filtermate_core.geometry` (needs `shapely>=2.0`; `pyproj` to reproject)
applies the rule the SQL backends implement: a target is kept when one of the
enabled predicates holds between it and the **union** of the selected source
features, each made valid, the union grown (or eroded) by the buffer. A target
without geometry is never kept.

```python
from filtermate_core.geometry import ShapelyGeometry, matches, source_union

source = source_union([ShapelyGeometry.from_wkt(w) for w in selected_wkts], buffer_distance=50)
kept = [f for f in targets if matches(f.geometry, source, {"intersects": True, "touches": False})]
```

Testing each source feature alone gives other answers for `within`,
`coveredby`, `touches`, `contains`, `covers`, `equals`, `overlaps`, `crosses`
and `disjoint`, and for a negative buffer.
