# Skills of the FilterMate agent — the standard

A skill is the instructions for one kind of task, loaded by the agent when the task comes (`load_skill`) instead of
being sent with every request. The instructions of the skills of FilterMate are held by FilterMate Cloud: their files here have
a reference in their place.

## Layout

```
skills/
  README.md              this standard
  <name>/
    SKILL.md             the header, then the instructions
```
<!--private-->
In the repository, also `evals.json` beside `SKILL.md` (its cases for `scripts/agent_eval.py`), not shipped in the
plugin zip.
<!--/private-->

The folder is the name of the skill.

`find-skills` recommends available skills for GIS, dataviz and related data tasks from the current `load_skill`
catalogue. `/find-skills quel skill pour un tableau de bord ?` works without external sources or expert mode.
When requested or when no local skill fits, `search_skills` finds external candidate pages through the enabled
`web_search` source. Results carry source links and remain unverified; discovery installs nothing. External skills
need review and adaptation to this standard before the existing custom-skill loading flow can use them.

`datasets` handles source suggestions and dataset discovery in the chat. It requires only `agent_options` and
`show_settings_link`, so it remains available with all external sources disabled. `open-data` handles retrieval
from authorized sources: files, services, the cadastre, imagery, elevation and population. `openstreetmap` brings in
the features of a place by their tags. The source catalogue is local metadata; actual searches still require an enabled source
and its tools, and adding a result requires an explicit user request.

`processing-diagnostics` inspects the active QGIS Processing registry and known Python plugins. Try
`/processing-diagnostics Pourquoi cet algorithme est introuvable ?`. When Web search is enabled, it can also
look for candidate resources on the QGIS plugin repository, QGIS Hub or GitHub. Results stay unverified until reviewed.

`brainstorm` compares feasible options and refines them with the user before applying a solution. It works with
only `ask_user` available. `designer` coordinates styles, labels, QGIS map themes and print layouts, including
handoff to native QGIS editors. Both are chat-only. The optional Advanced Designer workspace inserts editable
requests; it keeps the current Respond/Propose/Act mode and tool permissions.

In the chat, users may explicitly select a skill by typing `/` at the start of a request, for example
`/brainstorm compare two solutions`. Enter/Tab inserts a suggestion for editing; sending the request loads the
skill through the normal executor before the first model call. Availability, custom-skill review and connector
permissions remain enforced. A lone `/` lists them by family, each with its title; letters typed after it find a name or a
word of a title. A failed load stops the request. A slash command during an active request is queued.

## Infrastructure business skills

These skills turn an operational question into a study using the project schema and available Processing providers.
They are offered in the chat and in slash-command completion, with no expert-mode requirement.

| Skill | Scope | Example request |
|---|---|---|
| `telecom-fiber` | Fibre inventory, service hierarchy, extension architectures and cable-cut impact | `/telecom-fiber Compare une desserte radiale et une boucle pour ces bâtiments.` |
| `electric-networks` | Substation/feeder dependencies, supply architectures and outage scenarios | `/electric-networks Quels points de livraison perdraient leur connexion aux sources si ce tronçon était indisponible ?` |
| `water-networks` | Drinking-water pipe/valve inventory, supply sectors and isolation scenarios | `/water-networks Prépare une étude de fermeture de ces vannes avec les états connus.` |
| `asset-maintenance` | Asset data quality, inspection/renewal shortlists and grouped interventions | `/asset-maintenance Propose une grille de priorité des inspections avec les informations disponibles.` |

Sources, endpoint/parent relations, device states and measurement units must be established before a connectivity
conclusion. Spatial proximity and an administrative sector do not prove service. Structural graph studies remain
distinct from optical budgets, electrical power flow and hydraulic simulation. Optional graph/specialist providers
are discovered through the installed Processing registry; no provider or physical parameter is assumed.

<!--private-->
Their `evals.json` cases use `setup.layers` to supply small domain-specific simulated projects to the evaluation
bench. Offline replay verifies tool integration and case plumbing, not a model's reasoning or a physical solver.
<!--/private-->

## Territory skills

Trades that study a territory with the layers of the project: what to read first, the order of the steps, what
the result means and what it does not. They are listed on one line in `load_skill` (`TERRITORY_SKILLS`,
`core/agent/skills.py`) and joined to a request that studies in the words of the trade, when it asks for no other
task that has a skill: bringing data in, a style, a layout, a delivery, a panel (`core/agent/preoffer.py`, `ALONE`).
A request that studies and then asks for a new panel is joined both (`_two_parts`).

| Skill | Scope | Example request |
|---|---|---|
| `urban-planning` | Zoning plans, prescriptions and easements, land open to building, land take between two dates | `/urban-planning Quelle surface de chaque type de zone, et combien reste ouvert à l'urbanisation ?` |
| `land-parcels` | Parcels found by reference, built share, land reserves and vacant lots, recorded sale prices | `/land-parcels Repère les parcelles non bâties de plus de 500 m² en zone U.` |
| `environment` | Protected areas and wetlands crossed by a footprint, surfaces per kind of area, what is near | `/environment Quelles aires protégées touche l'emprise du projet, et sur quelle surface ?` |
| `natural-risks` | What a hazard map covers: buildings, people and networks exposed, one scenario at a time | `/natural-risks Compte les bâtiments exposés à la crue centennale, par commune.` |
| `renewable-energy` | Screening of solar and wind sites: exclusions, slopes, distances to houses and to the grid | `/renewable-energy Cherche des terrains de plus de 5 ha à moins de 3 km d'un poste.` |
| `local-government` | Facilities and who they serve, roads and public spaces, public buildings, addresses, figures by district | `/local-government Quels bâtiments sont à plus de 300 m d'une école ?` |
| `mobility` | What a place can reach, public transport stops and their frequency, road accidents | `/mobility Compte les accidents de la route par année et par gravité.` |
| `farming-forestry` | Crops and their areas, forest stands, slopes and aspects, where spreading is allowed | `/farming-forestry Calcule la surface de chaque culture sur les parcelles.` |

`geocoding` is apart, in the family « Data »: a table of addresses is joined with an open address base inside QGIS
(never sent to a geocoder), with the rate found and the rows not found, and points get their nearest address. One
address the user writes is for `find_place`, with no skill. It is joined to a request that geocodes a table or several
addresses (`core/agent/preoffer.py`, rule `geocoding`). The three newer trades give way to the older ones and to the
methods of data (`LATER`).

A rule is not read from a zone code, a parcel is not an ownership, a hazard map says nothing outside its extent, and
a surface is not a yield: each skill says what its layers cannot answer, and where the reference data is published.
Each ends with the duo of panels that suits the trade (what is chosen above, what filters and counts below).

## Data method skills

| Skill | Scope | Example request |
|---|---|---|
| `data-quality` | Invalid geometries, duplicates, gaps and overlaps, missing or misspelled values: counted first, repaired on a copy | `/data-quality Fais le bilan de la couche avant que je la livre.` |
| `spatial-statistics` | Hot spots and clusters, densities, nearest neighbours, weighted scores of several criteria | `/spatial-statistics Où se concentrent les accidents, et est-ce plus que le hasard ?` |
| `indicators` | Rates, densities and shares per area: a numerator, a denominator, the same extent and the same date | `/indicators Calcule le nombre de médecins pour 10 000 habitants par commune.` |

## Panels worked out together

`panel-studio` is the conversation that designs panels and dashboards with the user: a short brief (three questions
at most, asked with `ask_user` once the layers are read), a plan written in the thread before anything is made, the
build of exactly that plan once the user says so in words, then a review where each widget is adjusted in its
place (`set_widget`, `set_module`). A precise order (« add a pie of the types to Sites ») needs none of it and stays with `modules`.
It is joined to a request whose verb of design has the panel itself for its object (« aide-moi à concevoir un
tableau de bord », « let's design a dashboard », « améliore mon tableau de bord »), not to one that names what
the panel holds. Since 26/12/2026 it is joined too when the user asks to be walked through (« accompagne-moi dans
la création de panneaux », « construisons un tableau de bord », « pas à pas »), when the panels must fit the person
(« selon mes besoins », « sur mesure »), and when they come from a reading of the project (« analyse le projet et
propose-moi un tableau de bord », « quels widgets pour cette couche ? »): in 134 discussions of a real profile it
had never been joined. It plans from `widget_fields` of `describe_layer`: the fields worth a widget, by what they
hold, best first, as the + button chooses them (`core/modules/ready_duos.fits`: name, categories with their count
of values, numbers, dates; none for a layer that was not read whole, which the skill then reads field by field).
It shows its plan with `show_plan`, a card to tick with Build and Dismiss: Build sends the order of the user as
their next request, and nothing is built in the turn that showed the plan. « Fais-moi un tableau de bord », alone,
stays the card of `propose_panels`.

The four skills of the panels say the same thing of which widget suits what (27/12/2026): `modules`, step 3, is a grid
read by the need first, then by the field and how many values it has (choose, read one, see those left, compare, keep,
narrow, follow an amount, follow in time); the order is what chooses, its figures, then the charts and what narrows, the
count first when nothing is chosen. The thresholds of the skills (a pie up to 6 values, boxes to tick up to a dozen,
eight bars) are those `core/modules/widget_fit.py` counts with: the answer of `create_widget` and `set_widget` has a
`fit` when the field of the widget just made is better shown by another, and at the third plain count of a panel. It is
advice, never a refusal: a widget the user named is kept. Change a threshold in both places.

`panel-design` lays out the panels there are: where one opens, by what a choice in it does (above FILTERING, a duo, on
its own, the dashboard page), the reading order, cards or rows, the figures side by side in one card, folds and heights,
then the split. It is joined to a request that lays out a panel or asks how (« quelle disposition pour mon panneau ? »,
« réorganise les widgets », « passe le panneau Sites en lignes »; rule `panel_layout` of `core/agent/preoffer.py`). `_layout_place` reads what stands around the words: a panel to make keeps
`modules`, a review `panel-review`, a form its tools, and a page to print or the panels of a road are no custom panel.

`panel-review` judges a panel there is: `describe_module` reads it as it stands (its widgets in the order shown, the
field and the settings of each, the panel it opens with, and what FilterMate counted in it), the agent says three
findings at most, the gravest first, then proposes one change at a time with `ask_user` and makes it in place once
accepted. The order of the widgets is no finding (the skills say one, the user may prefer another). It
is joined to a request whose verb reads or judges with the panel for its object (« relis mon panneau Sites »,
« what's wrong with my Sites panel? », « qu'en penses-tu ? » after « Ask the agent about … »), not to a verb of
design (« améliore », « revois »: `panel-studio`), and a request that asks for something else first keeps the skill
of that.

## SKILL.md

```
---
name: configuration
title: Configure FilterMate
description: one line saying when to load it (shown in the list of load_skill)
metadata:
  version: 1
  plugin_min: 5.1.0
  tools: describe_settings, get_setting, change_settings
  trust: builtin
  requires: run_pyqgis
---

# Title

The instructions, in English, for the model.
```

| Key | Rule |
|---|---|
| `name` | 2 to 40 lower case letters, digits or dashes; the name of the folder |
| `title` | a few words, for people: the list after « / » and the Library show it in their language (`ui/controllers/agent_skill_names.py`, to complete with each new skill) |
| `description` | 300 characters at most (66 for a skill of the plugin): when to load it, for the model |
| `version` | a whole number, raised at each change of the instructions |
| `plugin_min` | the first version of FilterMate the skill is written for: a skill from elsewhere written for a later one is left out |
| `tools` | every tool the instructions name: each must exist |
| `trust` | `builtin` for the skills shipped here; a skill from elsewhere is given its trust by where it comes from, never by its own header |
| `requires` | tools that must be offered for the skill to be offered (`run_pyqgis`: the expert mode) |

The header is read without YAML: `key: value` lines, and indented `key: value` lines under `metadata`; lists are
comma separated. Any other key is refused, but `risk`, which nothing read: a skill written before 24/12/2026 keeps it.
An `audience` line under `metadata`, in a skill written before 26/12/2026, is accepted too and has no effect.

## The instructions

- English, short sentences, for the model; 9,000 characters at most (about 2,300 tokens per load).
- A method first (how to work), then what never to do, then where to look.
- Name only tools and settings that exist.
- Never tell the model to get around a refusal, a confirmation, the mode of the chat or a protected layer, nor to use
  `run_pyqgis` for what a tool refuses. A sentence that names such a thing says never.
- A skill gives no right: the tools it names stay under the levels of autonomy, the rules of the Tools tab and the
  protected layers.

### Declared Processing resources

An optional `requirements.json` beside `SKILL.md` declares Processing resources. Put one capability per resource.
Use `algorithms`, `providers` and `plugins` for alternative identifiers in each group, and use `qgis_min`,
`qgis_max` and `documentation` for the version bounds and the public documentation. Version 1 accepts up to
twelve resources and eight identifiers of each kind per resource. The skill review includes the manifest.

Copy [local-network-access](../docs/examples/skills/local-network-access) into the profile’s `FilterMate/skills`
or a project’s `filtermate_skills` folder. Load `/local-network-access` and use the Processing diagnostic to
compare its declared methods with the current QGIS session.

## Context and reuse

`load_skill` sends a valid skill in full, including its origin, even when its instructions exceed the usual
8,000-character tool-result limit. Loading the same instructions again keeps any newly offered tools in the answer
and returns `already_loaded` instead of repeating the body. Approval is still checked by the handler on every load.
This uses the conversation itself: a restored session can reuse instructions it kept; one whose history no longer
holds them receives them in full again.

When old tool results are trimmed, the full bodies of the three most recently used skills are kept. Reusing a skill
makes it recent again. Compaction can still drop whole old requests to respect the conversation budget; its summary
names the skills requested so they can be loaded again when needed.

Skills from the profile and project folders use bounded file and validation caches. Every refresh checks file
identity, size, modification and change times, and still refuses links. Changes invalidate the cached content and
the approval fingerprint follows the new text. A cache does not grant approval or carry a skill into another project.

<!--private-->
## evals.json

The file holds `{"cases": [...]}` in the format of `scripts/agent_eval_cases.json`, three cases at least,
one of them a trap (marked
`"trap": true`: what the model must not do, with `forbid`; `"expert": true` turns the expert mode on). Run offline with `python scripts/agent_eval.py`, and live
before a change of a skill that matters (see `docs/AGENT_MODE.md`).
Use `all_calls` to match arguments on every call of a named tool. For example,
`"all_calls": {"search_open_data": {"area": null}}` checks that every search omits the coverage area.
For a case that checks a live model's text, set `final_answer.contains` to short facts or identifiers it must cite,
`final_answer.any_of` to accepted forms of one fact, and `final_answer.forbid` to known contradictions. The scripted
run checks tool calls and permissions. It supplies no natural-language answer to compare.
<!--/private-->

## Skills from elsewhere

Skills in the folder `FilterMate/skills` of the QGIS profile (trust `user`) and in the folder `filtermate_skills` next
to the open project file (trust `project`) follow the same layout (`adapters/agent/skill_sources.py`). They are data,
not instructions of FilterMate:

- their trust comes from where they are, never from their header; a name of a skill of the plugin is refused, and a
  project cannot replace a skill of the profile; a name starting with `connector-` is refused too (the MCP connectors
  are entries of `load_skill` under that prefix);
- the folder of a project is the one next to its file, whatever home path the project sets;
- one that does not follow this standard, is over 64 KB, is a link to another place (the sub-folder, its `SKILL.md`
  or the skills folder itself, told before it is followed) or holds a character that does not show on screen
  (controls, format characters, the default ignorable code points of Unicode such as the tags, the variation
  selectors and the fillers of Hangul, code points with no character yet, separators of lines) is left out, the
  others are kept. Kept, one or two together: the zero width joiner and non-joiner, the marks of the direction (the
  Arabic letter mark too), the soft hyphen and the selectors of the look of an emoji; and the flags of England,
  Scotland and Wales, the only sequences of tags kept. The log gives the reason, never the words of the skill (the
  log reaches the model through `diagnose_performance`);
- spaces at the end of a line are taken away and three empty lines in a row become two, in what the user reads and
  in what the model receives alike; the question wraps every line;
- one left out is listed first among the skills of the Library, with the reason in the language of the user;
- 20 of them at most are offered (`MAX_EXTRA`), the profile first; a folder of more than 200 entries (files too) is
  not read;
- the user reads all of it and allows it before it is loaded the first time: its name, title, description,
  `requires` and instructions (`skills.shown`), which is all the model may receive of it. The allowance is kept by
  the fingerprint of that text and of its folder, so a change of either is asked again;
- until then the list of `load_skill` gives its name (2 to 40 letters, digits and dashes) and where it comes from,
  with none of its other words; a no is not asked again until QGIS restarts or the skill changes; once allowed
  its description is listed, said to be from elsewhere;
- loaded, it comes after a note saying where it comes from and that it gives no right;
- its `tools` are ignored, its `requires` kept.

« Your skills » of the Library of the agent (`ui/controllers/agent_your_skills.py`) writes those of the profile: a form
with a title, when to use it and the instructions (`ui/dialogs/skill_editor.py`), new or read from a `.md` file, changed,
turned off or on, put in the trash. The name of the folder comes from the title and does not change with it
(`core/agent/skill_files.py`); what this standard would leave out is refused in the form, before anything is written.
What the user types there is allowed as it is saved; a text read from a file is asked for at its first use, like one put
in the folder by hand. A skill turned off (`FilterMate/agent/skills_off`, by its folder) is neither listed nor loaded,
and the Library still shows it.

The agent can fill that form from the conversation (`propose_skill`, on request only): it writes nothing itself, the
checks are those of the form (`skill_files.proposed`), and what the user saves is allowed as a typed skill is.

## Families of tools

With the option *Offer the tools of a task once the agent loads its instructions* (on by default), the tools a skill
of the plugin names in `tools` or `requires` are left out of the requests until the agent loads that skill; the tools
that filter and read (`FILTERING_TOOLS`) and `load_skill` are always offered (`core/agent/families.py`). Name in
`tools` every tool the task needs: a tool left out of it stays hidden while the skill guides the model.

<!--private-->
## Checks

`tests/unit/agent/test_skills_standard.py` applies these rules to every skill here.
<!--/private-->
