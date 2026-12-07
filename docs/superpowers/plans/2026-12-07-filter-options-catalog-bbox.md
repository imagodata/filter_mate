# Catalogue d'options de filtrage et BBOX partout — plan d'implémentation (PR 1 de B + C)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** une seule définition des prédicats, types de tampon et opérateurs de combinaison, lue par tous les appelants, et le prédicat BBOX exécuté partout où un prédicat l'est.

**Architecture:** un module pur Python `filtermate_core/domain/filter_options.py` porte le catalogue (libellés, ordre, alias, forme SQL par dialecte, code QGIS, fonction d'expression QGIS, méthode `QgsGeometry`) et une fonction `sql_predicate_call` qui écrit l'appel SQL d'un prédicat. Les tables du moteur natif, du moteur cross, de l'API, du REST, du MCP, de l'agent et du dock en dérivent. BBOX s'écrit `&&` en PostGIS, `MbrIntersects` en Spatialite, `bbox()` en expression QGIS, `boundingBoxIntersects` en géométrie, et passe par un filtre rectangle élément par élément en OGR.

**Tech Stack:** Python 3.8+ (syntaxe vérifiée par la validation de l'archive), PyQGIS 3.22 à 4.x, Qt5/Qt6 via `qgis.PyQt`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-panel-spatial-filtering-design.md` (sections 1 et 2, « Livraison » point 1).

## Global Constraints

- Les libellés acceptés restent exactement « Intersect », « Contain », « Disjoint », « Equal », « Touch », « Overlap », « Are within », « Cross » ; **« BBOX » est ajouté en dernier** (index 8) : les index 0 à 7 de l'enum Processing et des favoris enregistrés ne bougent pas.
- BBOX : la boîte de la cible intersecte la boîte d'**au moins un élément source** (après tampon), **jamais la boîte de leur union**.
- Opérateurs de combinaison : « AND », « AND NOT », « OR » ; types de tampon : « Round », « Flat », « Square » (entiers 0, 1, 2 de `buffer_processor`).
- Aucun fichier hors du catalogue ne garde sa propre liste de prédicats, d'opérateurs ou de types de tampon (spec, objectif 2).
- FILTERING natif sans régression : résultats et messages identiques pour les 8 prédicats existants.
- Nouvelles chaînes visibles dans les 34 catalogues (skill i18n-pipeline) ; `publish_qgis.py --validate-only` vert avant fusion.

## Review Focus

1. Deux éléments source éloignés (type Paris et Lyon) et une cible entre les deux, hors de leurs boîtes : BBOX ne la garde pas, sur chaque backend et dans le moteur cross (tâches 3, 4, 6).
2. Un favori ou un appel d'API qui donne un prédicat par index (0 à 7) : même prédicat qu'avant ; l'index 8 donne BBOX (tâche 2).
3. BBOX coché avec un autre prédicat : une cible est gardée si l'un des deux tient (OU), comme pour les prédicats existants (tâches 3, 4).
4. BBOX avec un tampon : la boîte est celle de l'élément tamponné (tâches 3, 4).
5. Disjoint et BBOX ensemble sur une cible raster ou nuage de points : côté de couverture ALL (tâche 2).

---

### Task 1: Le catalogue

**Files:**
- Create: `filtermate_core/domain/filter_options.py`
- Test: `tests/unit/core/domain/test_filter_options.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Predicate: label: str; aliases: Tuple[str, ...]; sql: str; qgis_code: Optional[int]; expression: str; geometry_method: str; listed: bool = True`
  - `PREDICATES: Tuple[Predicate, ...]` dans l'ordre : Intersect(ST_Intersects, 0, intersects, intersects), Contain(ST_Contains, 1, contains, contains), Disjoint(ST_Disjoint, 2, disjoint, disjoint), Equal(ST_Equals, 3, equals, equals), Touch(ST_Touches, 4, touches, touches), Overlap(ST_Overlaps, 5, overlaps, overlaps), Are within(ST_Within, 6, within, within), Cross(ST_Crosses, 7, crosses, crosses), BBOX(sql `"BBOX"`, `None`, `bbox`, `boundingBoxIntersects`), puis non listés : covers(ST_Covers, 1), coveredby(ST_CoveredBy, 6) — ceux de `filter_task.py:430`.
  - `PREDICATE_LABELS: Tuple[str, ...]` (listés seulement), `BBOX = "BBOX"`
  - `predicate(value: Union[str, int]) -> Predicate` (libellé, alias en minuscules, nom SQL, index de `PREDICATE_LABELS`) ; `ValueError` sinon.
  - `sql_predicate_call(sql_name: str, target: str, source: str, dialect: str) -> str` : `"{sql_name}({target}, {source})"` ; pour `"BBOX"` : `"({target} && {source})"` si `dialect == "postgresql"`, `"MbrIntersects({target}, {source})"` si `"spatialite"` ; `ValueError` pour un autre dialecte.
  - `COMBINE_OPERATORS: Tuple[str, ...] = ("AND", "AND NOT", "OR")`
  - `BUFFER_TYPES: Tuple[str, ...] = ("Round", "Flat", "Square")` et `buffer_type_index(label: str) -> int`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_listed_labels_keep_their_indexes_and_end_with_bbox():
    assert PREDICATE_LABELS == ("Intersect", "Contain", "Disjoint", "Equal", "Touch", "Overlap",
                                "Are within", "Cross", "BBOX")

def test_a_predicate_is_found_by_label_alias_sql_name_or_index():
    assert predicate("Are within") is predicate("within") is predicate("ST_Within") is predicate(6)
    assert predicate(8).label == "BBOX" and predicate("bbox").qgis_code is None

def test_covers_and_coveredby_are_known_but_not_listed():
    assert predicate("covers").sql == "ST_Covers" and "covers" not in PREDICATE_LABELS

def test_an_unknown_predicate_is_refused():
    with pytest.raises(ValueError):
        predicate("Near")

def test_a_predicate_call_is_written_per_dialect():
    assert sql_predicate_call("ST_Intersects", "t.geom", "s.geom", "postgresql") == "ST_Intersects(t.geom, s.geom)"
    assert sql_predicate_call("BBOX", "t.geom", "s.geom", "postgresql") == "(t.geom && s.geom)"
    assert sql_predicate_call("BBOX", "t.geom", "s.geom", "spatialite") == "MbrIntersects(t.geom, s.geom)"

def test_operators_and_buffer_types():
    assert COMBINE_OPERATORS == ("AND", "AND NOT", "OR")
    assert [buffer_type_index(label) for label in BUFFER_TYPES] == [0, 1, 2]
```

- [ ] **Step 2: Run to verify it fails**

Run: `python3 -m pytest tests/unit/core/domain/test_filter_options.py -q -o addopts= -p no:cacheprovider`
Expected: FAIL, `ModuleNotFoundError: filtermate_core.domain.filter_options`

- [ ] **Step 3: Implement `filtermate_core/domain/filter_options.py`** (pur Python, aucun import QGIS ; ajouter un shim `core/domain/filter_options.py` sur le modèle de `core/domain/cross_filter.py` si les autres modules de `core/domain` le font).

- [ ] **Step 4: Run to verify it passes** — même commande, Expected: PASS.

- [ ] **Step 5: Commit** — `feat(core): one catalog of filter options (predicates with BBOX, operators, buffer types)`

### Task 2: Le domaine et l'API publique lisent le catalogue

**Files:**
- Modify: `core/domain/api_requests.py:23-31,155-180` (PREDICATES, OPERATORS, `normalize_predicates`)
- Modify: `filtermate_core/domain/cross_filter.py:31-56` (PREDICATE_METHODS, COMBINE_OPERATORS), `coverage_side_for_predicates`
- Modify: `core/ports/public_api_port.py` (sa liste de prédicats, s'il en a une)
- Test: `tests/unit/core/domain/test_api_requests.py`, `tests/unit/core/domain/test_cross_filter_domain.py`

**Interfaces:**
- Consumes: `PREDICATE_LABELS`, `predicate`, `COMBINE_OPERATORS` (tâche 1).
- Produces: `api_requests.PREDICATES == PREDICATE_LABELS` (BBOX compris) ; `PREDICATE_METHODS["BBOX"] == "boundingBoxIntersects"` ; `normalize_predicates` accepte « BBOX », « bbox » et 8.

- [ ] **Step 1: Write the failing tests**

```python
def test_bbox_is_a_predicate_of_the_api():          # test_api_requests.py
    assert normalize_predicates(["bbox", 8, "BBOX"]) == ("BBOX",)
    assert normalize_predicates([0, 6]) == ("Intersect", "Are within")

def test_bbox_is_tested_by_bounding_boxes():         # test_cross_filter_domain.py
    assert predicate_methods(["BBOX"]) == ["boundingBoxIntersects"]

def test_bbox_keeps_the_inside_of_a_coverage_and_with_disjoint_all_of_it():
    assert coverage_side_for_predicates(["BBOX"]) is CoverageSide.INSIDE
    assert coverage_side_for_predicates(["BBOX", "Disjoint"]) is CoverageSide.ALL
```

- [ ] **Step 2: Run to verify they fail** — `python3 -m pytest tests/unit/core/domain -q -o addopts= -p no:cacheprovider` ; Expected: les trois FAIL (BBOX inconnu).
- [ ] **Step 3: Derive the tables from the catalog** — `PREDICATES = PREDICATE_LABELS`, `OPERATORS = (None,) + …` dans l'ordre actuel `(None, "AND", "OR", "AND NOT")` (ordre de l'enum Processing : ne pas le changer), `PREDICATE_METHODS` construit depuis `Predicate.label` / `aliases` → `geometry_method`.
- [ ] **Step 4: Run** — même commande, Expected: PASS, et aucun autre test du dossier rouge.
- [ ] **Step 5: Commit** — `feat(api): BBOX in the predicates of the public API and the cross domain`

### Task 3: BBOX dans le moteur cross (élément par élément)

**Files:**
- Modify: `adapters/qgis/coverage_layers/geometry_tools.py:405-422` (`target_matches`, `prepared_engine`)
- Modify: `adapters/qgis/coverage_layers/target_appliers.py:661-693` (`VectorTargetJob._compute_local`) si la source y est fusionnée avant le test
- Test: `tests/unit/adapters/qgis/test_coverage_vector_target.py`

**Interfaces:**
- Consumes: `PREDICATE_METHODS["BBOX"] == "boundingBoxIntersects"` (tâche 2).
- Produces: une cible vecteur est gardée par BBOX si sa boîte intersecte la boîte d'un des éléments source (tamponnés) ; `QgsGeometryEngine` n'ayant pas de test de boîte, BBOX passe par `QgsGeometry.boundingBoxIntersects` sans moteur préparé.

- [ ] **Step 1: Write the failing tests**

```python
# source : deux carrés (0,0)-(1,1) et (10,0)-(11,1)
# cibles : "triangle" (0.8,2)-(2,2)-(2,0.8) — sa boîte recouvre celle du 1er carré, la géométrie ne le coupe pas ;
#          "touching_square" (1,0)-(2,1) — partage un côté du 1er carré ;
#          "between" (5,0)-(6,1) — entre les deux carrés, hors de leurs boîtes ;
#          "near_square" (1.5,-1.8)-(2,-1.5) — hors des boîtes, dans la boîte du 1er carré tamponné de 2
def test_bbox_keeps_a_target_whose_box_meets_one_element():
    assert kept(["BBOX"]) == {"triangle", "touching_square"}
    assert kept(["Intersect"]) == {"touching_square"}

def test_bbox_never_uses_the_box_of_the_union():
    assert "between" not in kept(["BBOX"])

def test_bbox_or_another_predicate_keeps_a_target_when_either_holds():
    assert kept(["BBOX", "Disjoint"]) == {"triangle", "touching_square", "between", "near_square"}

def test_bbox_uses_the_box_of_the_buffered_element():
    assert "near_square" in kept(["BBOX"], buffer=2.0) and "near_square" not in kept(["BBOX"])
```

(`kept` : aide de test qui lance `VectorTargetJob` sur des couches mémoire, comme les tests voisins du fichier.)

- [ ] **Step 2: Run to verify they fail** — `python3 -m pytest tests/unit/adapters/qgis/test_coverage_vector_target.py -q -o addopts= -p no:cacheprovider` ; Expected: FAIL.
- [ ] **Step 3: Implement** — dans `target_matches`, la méthode `boundingBoxIntersects` est appelée sur chaque géométrie source (jamais sur l'union) ; si `_compute_local` passe une union, il passe la liste des éléments pour BBOX.
- [ ] **Step 4: Run** — même commande, Expected: PASS ; `python3 -m pytest tests/unit/adapters/qgis -q -o addopts= -p no:cacheprovider` sans nouveau rouge.
- [ ] **Step 5: Commit** — `feat(cross): BBOX on the box of each source element`

### Task 4: BBOX dans le moteur natif (PostGIS, Spatialite, OGR, expressions QGIS)

**Files:**
- Modify: `core/tasks/filter_task.py:430-449` (`self.predicates` depuis le catalogue)
- Modify: `core/tasks/initialization_handler.py:353-364` (`sql_to_qgis_code` depuis le catalogue ; BBOX sans code)
- Modify (chaque `{predicate}(…)` écrit en SQL passe par `sql_predicate_call`) : `adapters/backends/postgresql/filter_executor.py:329`, `filtermate_core/sql/postgresql/filter_chain_optimizer.py:324`, `filtermate_core/optimization/combined_query_optimizer.py:708,725`, `filtermate_core/sql/postgresql/expression_builder.py:1342,1462`, `filtermate_core/sql/spatialite/expression_builder.py:477`, `filtermate_core/sql/spatialite/temp_table_manager.py:668`
- Modify: `adapters/qgis/filter_optimizer.py:631` (expression QGIS : `Predicate.expression`, `bbox`)
- Modify: `adapters/backends/ogr/filter_executor.py:1597-1606`, `adapters/backends/ogr/expression_builder.py:406-422` (codes depuis le catalogue ; BBOX par rectangle)
- Test: `tests/unit/core/tasks/test_bbox_predicate.py` (nouveau) et les tests existants des builders SQL

**Interfaces:**
- Consumes: `predicate`, `sql_predicate_call`, `BBOX` (tâche 1).
- Produces: le nom SQL de BBOX dans le moteur natif est `"BBOX"` ; tout SQL de prédicat est écrit par `sql_predicate_call(name, target, source, dialect)` ; en OGR, BBOX sélectionne les cibles par `QgsFeatureRequest().setFilterRect(boîte d'un élément source tamponné)` pour chaque élément, union des résultats, sans `selectbylocation`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_native_tables_come_from_the_catalog():
    task = make_filter_task()                       # aide existante des tests de filter_task, sinon FilterEngineTask.__new__
    assert task.predicates["BBOX"] == "BBOX" and task.predicates["Are within"] == "ST_Within"

def test_postgis_writes_bbox_with_the_index_operator():
    sql = build_postgis_distant_filter(predicates=["BBOX"])   # via le builder de filter_executor.py:329
    assert "&&" in sql and "BBOX(" not in sql

def test_spatialite_writes_bbox_with_mbrintersects():
    assert "MbrIntersects(" in build_spatialite_expression(predicates=["BBOX"])

def test_spatialite_does_not_merge_the_source_for_bbox():
    sql = build_spatialite_expression(predicates=["BBOX"])
    assert "MbrIntersects(" in sql and not re.search(r"(GUnion|ST_Union)\(", sql, re.IGNORECASE)

def test_qgis_expressions_use_bbox():
    assert optimizer_expression(["BBOX"]).startswith('bbox("geom"')

def test_ogr_selects_bbox_targets_by_rectangle_per_element():
    assert ogr_bbox_kept(source=TWO_SQUARES, targets=TARGETS) == {"triangle", "touching_square"}  # géométries de la tâche 3
```

Les aides (`build_postgis_distant_filter`, `build_spatialite_expression`, `optimizer_expression`, `ogr_bbox_kept`) appellent les fonctions réelles des fichiers ci-dessus avec des paramètres minimaux ; le constructeur les écrit d'après les tests existants de ces modules (`tests/unit/**/test_*expression_builder*.py`, `test_*filter_executor*.py`). Le test Spatialite exige que la source ne soit pas fusionnée (`GUnion`/`ST_Union`) quand le seul prédicat est BBOX ; le même test, écrit pour le builder PostGIS, vérifie `ST_Union` absent. Si le chemin fusionne aussi pour BBOX mêlé à d'autres prédicats, BBOX y est écrit dans une sous-requête par élément (`EXISTS … WHERE MbrIntersects(t, s)`).

- [ ] **Step 2: Run to verify they fail** — `python3 -m pytest tests/unit/core/tasks/test_bbox_predicate.py -q -o addopts= -p no:cacheprovider` ; Expected: FAIL.
- [ ] **Step 3: Implement** — tables depuis le catalogue ; chaque site listé appelle `sql_predicate_call` avec son dialecte ; `grep -rnE "\{(predicate|pred|predicate_func|spatial_predicate)\}\(" adapters core filtermate_core` ne doit plus rien trouver hors du catalogue ; le chemin OGR traite BBOX à part (rectangle par élément), les autres prédicats inchangés.
- [ ] **Step 4: Run** — le nouveau fichier, puis `python3 -m pytest tests/unit/core tests/unit/adapters -q -o addopts= -p no:cacheprovider > $WS/t4.log; tail -3 $WS/t4.log` ; Expected: PASS, aucun nouveau rouge (comparer à `main` en cas de rouge).
- [ ] **Step 5: Commit** — `feat(engine): BBOX on PostGIS (&&), Spatialite (MbrIntersects), OGR and QGIS expressions`

### Task 5: Le dock, les panneaux, REST, MCP et l'agent lisent le catalogue

**Files:**
- Modify: `ui/controllers/filtering_controller.py:1306-1335` (prédicats, types de tampon, opérateurs depuis le catalogue)
- Modify: `ui/managers/combobox_population_manager.py:74-92,152-161` (plus de liste de repli en dur : le catalogue, traduit dans le contexte `ComboboxPopulationManager`)
- Modify: `ui/dialogs/module_editor.py:217-222` (déjà `PREDICATES` : vérifier qu'il prend BBOX)
- Modify: `ui/dialogs/favorite_summary.py`, `filtermate_api/routers/filters.py:246-247`, `filtermate_api/mcp/server.py`, `core/agent/panel_options.py:17-18`, `adapters/public_api/panel_options.py:176`
- Modify: `core/agent/tool_catalog.json:610-625,897-910` (enum des prédicats + BBOX, et sa description : « BBOX = the bounding boxes meet »)
- Test: `tests/unit/core/domain/test_filter_options.py` (test de garde), `tests/unit/api/test_mcp_server.py`, tests existants du dock

**Interfaces:**
- Consumes: `PREDICATE_LABELS`, `COMBINE_OPERATORS`, `BUFFER_TYPES` (tâche 1).
- Produces: aucun fichier de `ui/`, `adapters/`, `core/`, `filtermate_api/`, `filtermate_core/` (hors catalogue) ne contient de tuple ou liste littérale de libellés de prédicats ; l'enum JSON de l'agent égale `PREDICATE_LABELS`.

- [ ] **Step 1: Write the failing tests**

```python
def test_no_module_keeps_its_own_list_of_predicates():
    # liste littérale contenant à la fois "Are within" et "Cross" (ou "within" et "crosses")
    offenders = scan_python_sources(roots=("ui", "adapters", "core", "filtermate_api", "filtermate_core"),
                                    pattern=r"[\(\[]\s*[\"']Intersect[\"']\s*,\s*[\"']Contain",
                                    allow=("filtermate_core/domain/filter_options.py",))
    assert offenders == []

def test_the_tools_of_the_agent_offer_the_catalog_predicates():
    catalog = json.load(open(ROOT / "core/agent/tool_catalog.json"))
    assert every_predicate_enum(catalog) == [list(PREDICATE_LABELS)]

def test_rest_and_mcp_accept_bbox():                 # test_mcp_server.py
    assert "BBOX" in mcp_cross_filter_schema()["properties"]["predicates"]["items"]["enum"]
```

- [ ] **Step 2: Run to verify they fail** — `python3 -m pytest tests/unit/core/domain/test_filter_options.py tests/unit/api/test_mcp_server.py -q -o addopts= -p no:cacheprovider` ; Expected: FAIL (listes en dur trouvées, BBOX absent).
- [ ] **Step 3: Implement** — chaque liste remplacée par le catalogue ; le combo des prédicats de FILTERING propose BBOX en 9e ; l'éditeur de widget le propose.
- [ ] **Step 4: Run** — même commande puis `python3 -m pytest tests/unit/ui/widgets tests/unit/ui/layout tests/unit/ui/dialogs tests/unit/ui/managers tests/unit/api tests/unit/agent -q -o addopts= -p no:cacheprovider` et, dans un autre processus, `tests/unit/ui/controllers` (segfault connu si les deux tournent ensemble) ; Expected: PASS.
- [ ] **Step 5: Commit** — `refactor: every list of predicates, operators and buffer types reads the catalog`

### Task 6: Banc, traductions, changelog, archive

**Files:**
- Create: `tests/qgis_headless/check_bbox_predicate.py` (sur le modèle de `check_cross_filter_key_lists.py`) ; il lance FILTERING natif (task de filtre) et `operations.cross_filter` sur les mêmes couches
- Modify: `i18n/FilterMate_*.ts/.qm` (libellé « BBOX » dans `ComboboxPopulationManager` et les contextes qui traduisent les libellés de prédicats), `CHANGELOG.md` ([Unreleased])

- [ ] **Step 1: Write the bench check** — fixtures GeoPackage et Spatialite : deux éléments source éloignés, une cible entre eux hors des boîtes, une cible dont la boîte touche un élément sans le couper, une cible proche gardée seulement avec un tampon. Pour chaque backend (OGR/GPKG, Spatialite) et pour le moteur cross (`operations.cross_filter`) : mêmes géométries que la tâche 3 : `check("<backend>: BBOX keeps the boxes that meet", kept == {"triangle", "touching_square"})`, `check("<backend>: BBOX never the box of the union", "between" not in kept)`, `check("<backend>: BBOX with a buffer", "near_square" in kept_buffered)`, et Intersect garde `{"touching_square"}` comme avant la branche.
- [ ] **Step 2: Run it on LTR and latest** — `run.sh qgis/qgis:ltr check_bbox_predicate.py bbox_ltr` puis `latest` (un QGIS à la fois) ; Expected: `checks N failed 0`. PostGIS : banc `pg-e2e` (mémoire [[pg-e2e-tests-pending]]) si Docker le permet ; sinon le dire dans la PR.
- [ ] **Step 3: Translations** — skill i18n-pipeline : « BBOX » reste « BBOX » dans les 34 langues sauf usage établi du catalogue ; compiler ; `python3 -m pytest tests/unit/test_i18n_runtime_contexts.py -q -o addopts= -p no:cacheprovider` PASS.
- [ ] **Step 4: Changelog and archive** — entrée [Unreleased] (« BBOX predicate everywhere; one catalog of filter options ») ; `bash scripts/prepare_plugin_zip.sh && python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only` ; Expected: `Validated FilterMate …`.
- [ ] **Step 5: Commit** — `bench, i18n and changelog: BBOX predicate`
