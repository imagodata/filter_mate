# Code, scripts and models of the agent as cards that install — design

2026-12-01, with Simon. Approach **C** chosen (a tool of its own, and the code blocks of an answer as a fallback);
"Save" means **install in QGIS** (option 1), with "Save as…" next to it.

## Why

Asked for a PyQGIS script, a Processing script or a Processing model, the agent writes the code as raw text in its
answer: a monospace block (`ui/widgets/agent_markdown.py`, `_Blocks._code`) with no way to keep it but to select and
copy it. Simon wants a card that shows the code well and saves it straight from the chat: a Processing script or a
model lands in the toolbox, usable at once (by the user, and by the agent through `run_algorithm`).

## Found (main at 21daa4ff7)

- No tool writes a script or a model. `run_pyqgis` (expert mode) shows code only in its confirmation, to run it.
- `open_model` builds a model from a JSON definition (`adapters/public_api/processing_models.build_model`) and opens
  it in the QGIS model designer; the designer part was unstable and the tool is disabled since 5.1.3
  (`tool_catalog.DISABLED_TOOLS`, ed7609af6). `build_model` itself runs no child, embeds no path, and is checked.
- The skill `skills/processing-models` requires `open_model`: it can never be loaded today. The skill `skills/pyqgis`
  requires `run_pyqgis` (expert mode only).
- Cards of the thread: `ui/widgets/agent_thread.py` (`ChartCard`, `ConfirmCard`...), drawn from `on_tool_end`
  (`_show_chart_card`). Tools are offered by families (`core/agent/families.py`, token diet): outside `CORE`, a tool
  comes with a skill, `use_tools`, or when the model calls it.

## Goals

1. A tool `show_code` the agent calls instead of writing code in its text, for three kinds:
   - `pyqgis`: a script for the Python console;
   - `processing_script`: a Processing algorithm as a Python script;
   - `model`: a Processing model, given as the JSON definition `build_model` reads (never hand-written `.model3` XML).
2. A code card in the thread: title (name), kind, a short "what it does" line, the code with Python highlighting
   (scroll beyond ~20 lines, folded beyond that with "show all"), and buttons:

   | kind | buttons |
   |---|---|
   | `processing_script` | **Install in the toolbox** · Save as… · Copy |
   | `model` | **Install in the toolbox** · Save as… (.model3) · Copy (the .model3) |
   | `pyqgis` | Save as… (.py) · Copy |

   A model card shows its inputs, steps (id → algorithm name) and outputs as a readable list, not the JSON.
3. Checked before the card is drawn, without running anything the model wrote:
   - `pyqgis` and `processing_script`: `compile()`; for a Processing script, the AST holds a class deriving from
     `QgsProcessingAlgorithm` with `name`, `createInstance`, `initAlgorithm`, `processAlgorithm`, or a function
     decorated with `@alg`. A problem is a `ToolFailure` with the line: the model fixes it, the user sees no broken
     card.
   - `model`: `build_model(definition)` (real algorithm ids and parameter names, its limits).
4. Install:
   - Processing script: written to the scripts folder of the profile (`ScriptUtils.defaultScriptsFolder()`) as
     `<name>.py`; the script provider reloads (`refreshAlgorithms`); the card checks an algorithm from that file is
     now listed. If none: the file is removed and the card says it did not load (QGIS's message in the log). Loading is
     the first time the code runs, on the user's click.
   - Model: `build_model(...).toFile()` into the models folder (`ModelerUtils.defaultModelsFolder()`) as
     `<name>.model3`; the model provider reloads; same check.
   - A file of that name already there: the user is asked to replace it (default No).
   - After install the card shows "Installed: <toolbox group / name>", and the agent is told on its next request
     (so it can offer to run it with `run_algorithm`).
5. Save as…: a file dialog in the user's last folder (never a folder the agent picks), `.py` or `.model3`.
6. Fallback: a fenced code block of at least 3 lines that the agent still writes in an answer is drawn as a compact
   code block with **Copy** and **Save as…** links in its header. Never "Install": that code was not checked.
7. The chat instructions say: code, a script or a model the user asks for goes through `show_code`, never in the
   text. `show_code` is read only (it draws a card): offered at every level, expert mode or not.
8. The skill `processing-models` requires `show_code` instead of `open_model` and teaches the definition; `pyqgis`
   gets a line: code to keep goes through `show_code`, code to run through `run_pyqgis`.

## Decided by Simon: a script the agent wrote is asked at install and at every run by the agent

The builder check raised it (Q1): Install runs code the agent wrote (QGIS loads it), and `run_algorithm` would then run
it without a question in Act, around the rule of `run_pyqgis` (expert mode, asked at every run). Simon chose option 1:

- **Install of a `processing_script`** opens a confirmation first: the code was written by the agent, it runs with the
  user's rights when QGIS loads it and at every run. Default No. Expert mode is not required: the user read the code
  in the card and chose to install it.
- **Every `run_algorithm` of a script the agent installed** is asked, at every level (Act and Auto included), with a
  confirmation that says it is a script the agent wrote. What was allowed for the conversation does not cover it.
- The user runs it freely from the toolbox.
- The plugin keeps the paths of the scripts it installed (QSettings, by absolute path); a script at such a path is
  "written by the agent" even after the user edits it. A path whose file is gone is forgotten.
- Models are unchanged: a model chains installed algorithms and holds no code; it runs as models run today.

## Calls made after the builder check (the builder's, Simon may change them)

- **Folders** (builder Q3): Install writes to the first folder Processing actually reads (`SCRIPTS_FOLDERS`,
  `MODELS_FOLDER` of the Processing options) that exists and can be written, else the default folder of the profile.
  Writing to the default when the user moved the folder would ship a button that always fails.
- **Scripts the agent could not run** (builder Q2): a script `run_algorithm` would refuse (no layer made, a file
  output, a parameter type it does not know, a free text to an outside provider) is still accepted: it is the user's
  tool. After install, the answer to the agent says whether it can run it (`processing_policy.refusal` on the loaded
  algorithm) and, when not, why. The skill teaches the limits so the agent writes runnable scripts when the user wants
  the agent to run them.

## Non-goals

- Running a script from the card (run_pyqgis does that, in expert mode, with its own confirmation).
- Saving a model in the project `.qgz` (option 3, not chosen).
- Re-enabling `open_model` and the model designer.
- Editing the code in the card.

## Anti-goals

- Any code of the model executed before the user clicks Install.
- A file written anywhere but a scripts/models folder Processing reads or where the user chose in a dialog.
- A card offering Install for code that was not checked.

## Constraints

- QGIS 3.22 to 4.x, Qt5 and Qt6 (`pyqgis-qt-pitfalls`); `processing` imports guarded (a QGIS without the Processing
  plugin: Install hidden, Save as… stays).
- Every user-facing string in the 34 catalogs (`i18n-pipeline`).
- Token diet: `show_code` outside `CORE`; its description short.
- Size: code up to 60,000 characters; a model within `build_model`'s limits.

## Approaches

- **A — a tool of its own**: checked code, a well-formed model, an agent told of failures. One more tool.
- **B — code blocks of the answer as cards**: no tool, works with every model, but the kind is guessed, nothing is
  checked, a hand-written model is often wrong.
- **C — both (chosen)**: A for what the user asks, B so raw text never comes back when a model forgets the tool
  (frequent with local models), without Install.

## Left to the builder

- Highlighting (a small `QSyntaxHighlighter` for Python is enough; the model card has no code to highlight).
- How the card is restored when a conversation is reopened: as chart cards are, or at least a line naming the script.
- The exact wording of buttons and messages, the card's layout within the thread's style.
- Where the static checks live (a plain module under `core/agent/`, no QGIS, unit tested).
