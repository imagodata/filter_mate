# Code cards of the agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tool `show_code` draws PyQGIS scripts, Processing scripts and Processing models as cards in the chat that
install into the Processing toolbox or save as a file, and code blocks the agent still writes get Copy / Save as….

**Architecture:** A plain checker (`core/agent/code_checks.py`) validates code without running it; an adapter
(`adapters/public_api/processing_install.py`) writes into the folders Processing reads, reloads the provider and keeps
the paths of scripts the agent wrote; the permission policy asks every run of those; the card is a widget of its own
(`ui/widgets/agent_code.py`) drawn by the chat controller from `on_tool_end`, as charts are.

**Tech Stack:** Python 3.10+, PyQGIS (QGIS 3.22 – 4.x, Qt5/Qt6), `processing` (ScriptUtils, ModelerUtils,
ProcessingConfig), pytest (unit), Docker `qgis/qgis` images (headless checks).

**Spec:** `docs/superpowers/specs/2026-12-01-agent-code-cards-design.md`

## Global Constraints

- Kinds: `pyqgis`, `processing_script`, `model`. Name: `^[A-Za-z][A-Za-z0-9_]{0,79}$`. Code: at most 60,000 characters.
- Nothing the model wrote runs before the user clicks Install; `show_code` is `read_only=True`, `chat_only`.
- Install writes only to the first folder Processing reads (`SCRIPTS_FOLDERS` / `MODELS_FOLDER`) that exists and can be
  written, else `ScriptUtils.defaultScriptsFolder()` / `ModelerUtils.defaultModelsFolder()`. This is the one place a
  file is written in the profile: Install does NOT go through `assert_export_destination`; Save as… does.
- Install of a `processing_script`: confirmation first (default No). Every `run_algorithm` of a script the agent
  installed, or of a model with such a step: ASK at every level (REFUSE at the advisor level); neither a Tools-tab
  "allow" nor a grant of the conversation covers it.
- A file of the same name: asked to replace (default No).
- Every user-facing string goes through `_tr` and into the 34 catalogs (skill `i18n-pipeline`).
- Qt5 and Qt6: enums fully qualified (skill `pyqgis-qt-pitfalls`); `processing` imports guarded.
- Merge only after `bash scripts/prepare_plugin_zip.sh && python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only` passes (separate command).

## Review Focus

1. A model whose step is a script the agent installed: `run_algorithm` on the model must still ASK (Task 3 test
   `test_a_model_with_an_agent_script_step_is_asked`).
2. A script that defines its algorithm under a `name()` different from the file name: the install check finds it by
   file, not by name (Task 2 headless check "an algorithm named otherwise is found by its file").
3. QGIS without the Processing plugin loaded: no Install button, Save as… and Copy still work, no exception (Task 4
   test `test_no_processing_no_install_button`, Task 5 test `test_show_code_without_processing_is_not_installable`).
4. A name the user already uses for a script of their own: replace asked, default No, nothing written on No (Task 5
   test `test_install_over_an_existing_file_asks_and_no_keeps_it`).
5. A very long script (60,000 characters, one 5,000-character line): the card folds it and stays responsive (Task 4
   test `test_a_long_script_is_folded`).

---

### Task 1: The checker and the tool

**Files:**
- Create: `core/agent/code_checks.py`
- Modify: `core/agent/tool_catalog.py` (add `SHOW_CODE = "show_code"`, its `ToolSpec` in `CHAT_ONLY`, family
  `FAMILY_OUTSIDE` with `run_pyqgis`)
- Modify: `core/agent/tool_index.py` (`SUMMARIES["show_code"] = "A script or a model as a card to install or save"`)
- Test: `tests/unit/agent/test_code_checks.py`

**Interfaces:**
- Produces:
  - `KINDS = ("pyqgis", "processing_script", "model")`, `MAX_CODE = 60_000`
  - `code_problem(kind: str, code: str) -> str` — "" when fine, else `"line N: <message>"` or a sentence.
  - `model_outline(definition: dict) -> List[Tuple[str, List[str]]]` — `[("Inputs", [...]), ("Steps", ["buffer: native:buffer", ...]), ("Outputs", [...])]`, no QGIS.
  - `SHOW_CODE` and its schema: `kind` (enum KINDS), `name` (pattern above), `summary` (string, max 200),
    `code` (string, max 60000, for `pyqgis`/`processing_script`), `definition` (object, for `model`);
    required `kind`, `name`, `summary`; `additionalProperties: false`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_syntax_error_names_its_line():
    assert code_problem("pyqgis", "x = 1\ny = (\n").startswith("line 2:")

def test_a_processing_script_needs_an_algorithm_class_or_alg():
    assert "QgsProcessingAlgorithm" in code_problem("processing_script", "print('hi')\n")
    assert code_problem("processing_script", ALGORITHM_CLASS) == ""   # class X(QgsProcessingAlgorithm) with name, createInstance, initAlgorithm, processAlgorithm
    assert code_problem("processing_script", ALG_DECORATED) == ""     # @alg(...) def f(...)

def test_a_class_missing_process_algorithm_is_named():
    assert "processAlgorithm" in code_problem("processing_script", ALGORITHM_CLASS.replace("def processAlgorithm", "def other"))

def test_too_long_code_is_refused():
    assert "60000" in code_problem("pyqgis", "x = 1\n" * 12_000).replace(",", "").replace(" ", "")

def test_the_outline_of_a_model_reads_its_definition():
    outline = dict(model_outline({"name": "m", "inputs": [{"name": "zone", "step": "b", "parameter": "INPUT"}],
                                  "steps": [{"id": "b", "algorithm_id": "native:buffer", "parameters": {}}],
                                  "outputs": [{"name": "out", "step": "b", "output": "OUTPUT"}]}))
    assert outline["Steps"] == ["b: native:buffer"] and outline["Inputs"] == ["zone"] and outline["Outputs"] == ["out"]

def test_show_code_is_read_only_chat_only_and_offered_outside_core():
    spec = next(tool for tool in chat_tools() if tool.name == "show_code")
    assert spec.read_only and spec.chat_only and "show_code" not in CORE
    assert spec.input_schema["properties"]["kind"]["enum"] == list(KINDS)
```

- [ ] **Step 2: Run them to see them fail** — `python3 -m pytest -q -p no:cacheprovider tests/unit/agent/test_code_checks.py` → ImportError.
- [ ] **Step 3: Implement** `code_checks.py` with `ast.parse` (no `exec`, no import of the code); `@alg` is a decorator
  named `alg` or `alg.<anything>`; the class is any base whose name ends with `QgsProcessingAlgorithm`. Add the spec.
- [ ] **Step 4: Run them to see them pass**, then `python3 -m pytest -q -p no:cacheprovider tests/unit/agent` (catalog
  and families tests that count tools may need the new name: update them, never delete them).
- [ ] **Step 5: Commit** `feat(agent): show_code, the checks of a script or a model without running it`.

### Task 2: Install in Processing

**Files:**
- Create: `adapters/public_api/processing_install.py`
- Create: `tests/qgis_headless/check_processing_install.py`
- Test: `tests/unit/adapters/public_api/test_processing_install.py` (stand-ins, as `test_project_control_crs.py`)

**Interfaces:**
- Consumes: `processing_models.build_model(definition)`; `processing_policy.refusal`.
- Produces:
  - `processing_available() -> bool`
  - `target_path(kind: str, name: str) -> str` — the file Install would write (`<folder>/<name>.py|.model3`).
  - `@dataclass Installed: path: str; algorithm_ids: Tuple[str, ...]; runnable: str` (`runnable` "" or why `run_algorithm` would refuse it)
  - `install_script(name: str, code: str, replace: bool = False) -> Installed`
  - `install_model(definition: dict, replace: bool = False) -> Installed`
  - `model_text(definition: dict) -> str` — the `.model3` XML (for Copy and Save as…)
  - `is_agent_script(algorithm_id: str) -> bool` — a `script:` algorithm whose file is in the record, or a model with
    such a step (recursively, depth ≤ 5)
  - Raises: `FileExistsError` (exists, `replace` False), `ValueError` ("did not load: …" — the file was removed)
  - Record: `QgsSettings` key `FilterMate/agent/installed_scripts` (list of absolute paths); a path whose file is gone
    is dropped when read.

- [ ] **Step 1: Write the unit tests** (stand-ins): folder choice (first readable+writable of the setting, else
  default), `FileExistsError` without replace, the record keeps the path, a gone file is forgotten,
  `is_agent_script` for a model whose child is a recorded script.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.** Script: write, `QgsApplication.processingRegistry().providerById("script").refreshAlgorithms()`,
  find the algorithms whose `ScriptUtils.scriptPath(alg.name())` is the file (not by name); none → remove the file,
  `ValueError` with the last QGIS message of the log if any. Model: `build_model(definition).toFile(path)`, refresh
  provider `"model"`, find `model:<name>`. Record the path only for scripts.
- [ ] **Step 4: Run the unit tests**, then the headless check on LTR and latest:
  `docker run --rm -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr python3 /src/tests/qgis_headless/check_processing_install.py`
  Checks: a script installs and is listed; "an algorithm named otherwise is found by its file"; a broken script
  (raises at import) is removed and says why; a model of `native:buffer` installs and runs with `processing.run`;
  `is_agent_script` true for both the script and a model wrapping it. Expected: all PASS, exit 0.
- [ ] **Step 5: Commit** `feat(agent): install a script or a model in the folders Processing reads`.

### Task 3: Scripts the agent wrote are asked at every run

**Files:**
- Modify: `core/agent/permissions.py` (`PermissionPolicy`: attribute `agent_script: Optional[Callable[[str], bool]] = None`; in `verdict`, right after the `TURNED_OFF` check)
- Modify: `ui/controllers/agent_chat_controller.py` (set `self._policy.agent_script = is_agent_script`; `_confirm_text_of` for such a call adds the line "This is a script the agent wrote: it runs with your rights.")
- Test: `tests/unit/agent/test_permissions_agent_scripts.py`

**Interfaces:**
- Consumes: `is_agent_script` (Task 2), passed as a callable so `core` stays without QGIS.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("level", [STANDARD, AUTONOMOUS])
def test_an_agent_script_is_asked_at_every_level(policy, level): ...   # verdict(run_algorithm, {"algorithm_id": "script:mine"}) == ASK
def test_allow_in_the_tools_tab_and_a_grant_do_not_cover_it(policy): ...  # rules {"run_algorithm": "allow"} + grant → ASK
def test_at_the_advisor_level_it_is_refused(policy): ...                 # REFUSE
def test_a_model_with_an_agent_script_step_is_asked(policy): ...         # agent_script("model:wrap") True → ASK
def test_other_algorithms_keep_their_verdict(policy): ...                # native:buffer unchanged
def test_a_failing_agent_script_callable_asks(policy): ...               # callable raises → ASK, never RUN
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement** the check in `verdict` for `spec.name == "run_algorithm"`.
- [ ] **Step 4: Run** the new tests and `tests/unit/agent/test_permissions*.py`.
- [ ] **Step 5: Commit** `feat(agent): a script the agent wrote is asked at every run`.

### Task 4: The code card

**Files:**
- Create: `ui/widgets/agent_code.py` (`CodeCard`, `PythonHighlighter`)
- Modify: `ui/widgets/agent_thread.py` (`add_code`), `ui/widgets/agent_panel.py` (`add_code`)
- Test: `tests/unit/ui/widgets/test_agent_code_card_qt.py`

**Interfaces:**
- Produces:
  - `CodeCard(title: str, kind: str, summary: str, code: str, outline: Sequence[Tuple[str, Sequence[str]]], palette: dict, dark: bool, parent, on_install: Optional[Callable[[], None]], on_save: Callable[[], None], on_copy: Callable[[], None])`; `card.set_installed(text: str)`, `card.set_failed(text: str)`.
  - `AgentThread.add_code(...) -> CodeCard` (same arguments minus palette/dark/parent), transcript line `"</> " + title + " (" + kind words + ")"`; `AgentPanel.add_code(...)` as `add_chart`.
  - Kind words: `pyqgis` "PyQGIS script", `processing_script` "Processing script", `model` "Processing model".
  - Buttons: Install in the toolbox (only when `on_install`), Save as…, Copy. A model shows its outline, not code.
  - Code shown read only, monospace, highlighted; more than 20 lines → folded with "Show all (N lines)".

- [ ] **Step 1: Write the failing Qt tests**: buttons per kind; `test_no_processing_no_install_button`;
  `test_a_long_script_is_folded` (60,000 chars, one 5,000-char line, builds under 1 s); model shows "native:buffer"
  and no code view; `set_installed` replaces the Install button by its text; restyle with dark palette.
- [ ] **Step 2: Run them to see them fail** — `python3 -m pytest -q -p no:cacheprovider tests/unit/ui/widgets/test_agent_code_card_qt.py`.
- [ ] **Step 3: Implement**, following `ChartCard` (object names `frame_agent_code`, buttons as there).
- [ ] **Step 4: Run them to see them pass.**
- [ ] **Step 5: Commit** `feat(agent): the code card`.

### Task 5: The chat draws, installs and saves

**Files:**
- Modify: `ui/controllers/agent_chat_controller.py` (`handlers[SHOW_CODE] = self._show_code_tool`; `_show_code_card(call, result)` called in `on_tool_end` next to `_show_chart_card`; `_install_code`, `_save_code`, `_copy_code`)
- Test: `tests/unit/ui/controllers/test_agent_show_code.py`

**Interfaces:**
- Consumes: Task 1 checks, Task 2 adapter, Task 4 `panel.add_code`.
- Produces:
  - `_show_code_tool(arguments) -> dict`: refuses with `ToolFailure(problem)` (no card); `model`: `build_model` errors as `ToolFailure`. Answer: `{"shown": True, "kind", "name", "installable": bool, "note": "The card shows it with Install / Save as / Copy: do not repeat the code in your answer."}`.
  - Install of a script: `_ask_code(title, text, code)` first (text: written by the agent, runs with your rights when QGIS loads it and at each run; the agent asks you before each run). Existing file: a Yes/No question, default No.
  - After install: `card.set_installed(...)`, a note in the thread, and `self._settings_outcomes.append(...)` telling the
    model `"<kind> <name> installed by the user as <algorithm ids>"` plus `runnable` when not "". Failure: `card.set_failed(str(exc))`, nothing told.
  - Save as…: `QFileDialog.getSaveFileName`, folder from `QgsSettings` `FilterMate/agent/code_folder`, filter `.py` or `.model3`, `assert_export_destination`, note "Saved: <file>", `self._outputs.show(path)`.
  - Copy: `QApplication.clipboard().setText(code or model_text)`, status "Copied".

- [ ] **Step 1: Write the failing tests** (stand-ins as in `test_agent_zoom_first_place.py`):
  `test_a_broken_script_draws_no_card_and_says_the_line`; `test_a_processing_script_draws_an_installable_card`;
  `test_show_code_without_processing_is_not_installable`; `test_install_asks_first_and_no_writes_nothing`;
  `test_install_over_an_existing_file_asks_and_no_keeps_it`; `test_an_installed_script_is_told_to_the_model_next_request`;
  `test_a_failed_install_is_shown_on_the_card_and_not_told`; `test_save_as_refuses_the_profile`;
  `test_show_code_runs_at_every_level` (respond/propose: verdict RUN).
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them, then `python3 -m pytest -q -p no:cacheprovider tests/unit/ui/controllers tests/unit/agent`.
- [ ] **Step 5: Commit** `feat(agent): scripts and models shown as cards, installed or saved from the chat`.

### Task 6: Code blocks of an answer get Copy and Save as…

**Files:**
- Modify: `ui/widgets/agent_markdown.py` (`_Blocks._code`: a header with links `fm-code:copy:<n>` and `fm-code:save:<n>` for blocks of 3 lines or more; `code_blocks(text: str) -> List[Tuple[str, str]]`, `(language, code)` in the order the renderer numbers them)
- Modify: `ui/widgets/agent_thread.py` (`_layer_clicked`: `fm-code:` links → `on_code(action, language, code)`; hover text)
- Modify: `ui/controllers/agent_chat_controller.py` or `agent_panel.py` (wire `thread.on_code` to Copy / Save as… of Task 5, suffix from the language: `python`/`py` → `.py`, `xml` → `.model3` only if it starts with `<!DOCTYPE model`, else `.txt`)
- Test: `tests/unit/ui/widgets/test_agent_markdown_code_links.py`

- [ ] **Step 1: Write the failing tests**: a 3-line block gets both links, a 2-line block none; numbering matches
  `code_blocks`; code with `</pre>` and `"` stays escaped; no "Install" link anywhere.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them and `tests/unit/ui/widgets`.
- [ ] **Step 5: Commit** `feat(agent): code blocks of an answer get Copy and Save as`.

### Task 7: Skills and instructions

**Files:**
- Modify: `skills/processing-models/SKILL.md` (`requires: show_code`, `tools:` with `show_code`, version 4; a section "Write a model": the definition, check ids with `describe_algorithm`, then `show_code` kind model; no `open_model`)
- Modify: `skills/pyqgis/SKILL.md` (one line: code the user wants to keep → `show_code`, code to run → `run_pyqgis`; a Processing script: write it runnable by `run_algorithm` when the user wants the agent to run it — makes a layer, no file output)
- Modify: `core/agent/chat_setup.py` (one sentence in the base instructions: "A script or a model the user asks for goes through show_code, never as code in your text.")
- Test: `tests/unit/agent/test_agent_skills.py` (processing-models loadable when `show_code` is offered); an instructions test.

- [ ] **Step 1: Write the failing tests.** - [ ] **Step 2: Run, fail.** - [ ] **Step 3: Edit.** - [ ] **Step 4: Run `tests/unit/agent`.**
- [ ] **Step 5: Commit** `feat(agent): the skills teach show_code`.

### Task 8: Translations

- [ ] **Step 1:** Follow skill `i18n-pipeline` for every `_tr` string of Tasks 3–6 (34 catalogs, `.qm` compiled in Docker).
- [ ] **Step 2:** Its checks pass; commit `i18n: the code cards`.

### Task 9: In QGIS, then the archive

- [ ] **Step 1:** Headless check of Task 2 on `ltr` and `latest`: all PASS.
- [ ] **Step 2:** `tests/qgis_headless/check_agent_chat.py` on `ltr` (see its docstring): no new FAIL against main.
- [ ] **Step 3:** `python3 -m pytest -q -p no:cacheprovider tests/unit`: all pass.
- [ ] **Step 4:** `bash scripts/prepare_plugin_zip.sh && python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only` → "Validated".
- [ ] **Step 5:** PR, then merge in a separate command.
