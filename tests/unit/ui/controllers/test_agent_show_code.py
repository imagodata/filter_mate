# -*- coding: utf-8 -*-
"""Scripts and models of the agent shown as cards, installed or saved from the chat (2026-12-01).

``show_code`` checks the code (or builds the model) without running it, and the card is drawn when the tool ends.
Install asks first for a script (the agent wrote it: it runs with the user's rights), asks again before replacing a
file, and the model is told on its next request what was installed. Save as… writes where the user chooses, never
in a QGIS profile. The Copy and Save as links of a code block of an answer use the same ways, never Install.
"""
import os
import sys
import types
from unittest.mock import MagicMock

import pytest

from .test_agent_chat_lifecycle import _PKG, _module, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit

SCRIPT = '''from qgis.core import QgsProcessingAlgorithm


class Buffered(QgsProcessingAlgorithm):
    def name(self):
        return "buffered"

    def createInstance(self):
        return Buffered()

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        return {}
'''
MODEL = {"name": "buffer_centroids", "inputs": [{"name": "INPUT", "step": "buffer", "parameter": "INPUT"}],
         "steps": [{"id": "buffer", "algorithm_id": "native:buffer", "parameters": {}}],
         "outputs": [{"name": "RESULT", "step": "buffer", "output": "OUTPUT"}]}


class Installed:
    def __init__(self, path, algorithm_ids, runnable):
        self.path, self.algorithm_ids, self.runnable = path, algorithm_ids, runnable


class Card:
    def __init__(self):
        self.installed, self.failed = [], []

    def set_installed(self, text):
        self.installed.append(text)

    def set_failed(self, text):
        self.failed.append(text)


@pytest.fixture
def chat(ctrl_module, controller, monkeypatch, tmp_path):  # noqa: F811
    module = ctrl_module
    state = types.SimpleNamespace(available=True, installs=[], exists=False, fails=None, refused=None, cards=[],
                                  clipboard=[], saved_as=str(tmp_path / "chosen" / "buffered"), folders=[],
                                  read=[], read_fails=None, no_target=None,
                                  installed=Installed(str(tmp_path / "scripts" / "buffered.py"),
                                                      ("script:buffered",), ""))
    (tmp_path / "chosen").mkdir()

    def install(kind):
        def run(what, *args, replace=False):
            state.installs.append((kind, replace))
            if state.fails is not None:
                raise state.fails
            if state.exists and not replace:
                raise FileExistsError(str(tmp_path / "scripts" / "buffered.py"))
            return state.installed
        return run

    def build_model(definition):
        if state.refused:
            raise ValueError(state.refused)
        return object()

    def target_path(kind, name):
        if state.no_target is not None:
            raise ValueError(state.no_target)
        return str(tmp_path / "scripts" / (name + ".py"))

    def read_by_processing(path):
        """The folders Processing reads (state.read), subfolders included, as processing_install says."""
        if state.read_fails is not None:
            raise state.read_fails
        return any(os.path.commonpath([path, folder]) == folder for folder in map(str, state.read))
    _module(monkeypatch, ".adapters.public_api.processing_install", processing_available=lambda: state.available,
            target_path=target_path, read_by_processing=read_by_processing,
            install_script=lambda name, code, replace=False: install("script")(name, code, replace=replace),
            install_model=lambda definition, replace=False: install("model")(definition, replace=replace),
            model_text=lambda definition: "<!DOCTYPE model>\n<Option/>")
    _module(monkeypatch, ".adapters.public_api.processing_models", build_model=build_model)
    _module(monkeypatch, ".ui.widgets.agent_code", kind_words=lambda kind: {"model": "Processing model"}.get(kind, kind))
    _module(monkeypatch, ".ui.widgets.agent_markdown",
            code_suffix=lambda language, code: ".py" if language == "python" else ".txt")

    def add_code(title, kind, summary, code, outline, on_install, on_save, on_copy):
        card = Card()
        state.cards.append(types.SimpleNamespace(title=title, kind=kind, summary=summary, code=code, outline=outline,
                                                 install=on_install, save=on_save, copy=on_copy, card=card))
        return card
    controller.panel.add_code = add_code
    # The QGIS profile is under tmp/profiles: Save as… refuses it.
    monkeypatch.setattr(sys.modules[f"{_PKG}.filtermate_api.config"], "_qgis_profile_dir",
                        lambda: str(tmp_path / "profiles" / "default"), raising=False)
    monkeypatch.setattr(module, "_default_export_root", lambda: tmp_path)
    values = {}
    settings = types.SimpleNamespace(value=lambda key, default="", **kwargs: values.get(key, default),
                                     setValue=lambda key, value: values.update({key: value}))
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsSettings", lambda: settings, raising=False)
    # The toolbox: what the user sees of an installed algorithm (its group and name); an unknown id is None.
    state.toolbox = {"script:buffered": ("Vector", "Buffered")}

    def algorithm_by_id(algorithm_id):
        known = state.toolbox.get(algorithm_id)
        return types.SimpleNamespace(group=lambda: known[0], displayName=lambda: known[1]) if known else None
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsApplication", types.SimpleNamespace(
        processingRegistry=lambda: types.SimpleNamespace(algorithmById=algorithm_by_id)), raising=False)
    widgets = sys.modules["qgis.PyQt.QtWidgets"]

    def save_name(parent, title, default, names):
        state.folders.append((default, names))
        return state.saved_as, names
    monkeypatch.setattr(widgets, "QFileDialog", types.SimpleNamespace(getSaveFileName=save_name))
    monkeypatch.setattr(widgets, "QMessageBox", types.SimpleNamespace(warning=MagicMock()))
    clipboard = types.SimpleNamespace(setText=state.clipboard.append)
    monkeypatch.setattr(widgets, "QApplication", types.SimpleNamespace(clipboard=lambda: clipboard))
    # The questions: a script to install (with its code), a file to replace; every answer Yes unless set.
    state.answers, state.asked = [], []

    def ask(title, text):
        state.asked.append(text)
        return state.answers.pop(0) if state.answers else True
    controller._ask_user = ask
    controller._ask_code = lambda title, text, code: ask(title, text + "\n\n" + code)

    def show(arguments):
        """The tool, then its end as the engine reports it: the card is drawn then."""
        call = module.ToolCallPart("toolu_1", "show_code", arguments)
        try:
            answer = controller._show_code_tool(arguments)
        except module.ToolFailure as exc:
            controller.on_tool_end(call, module.ToolResultPart("toolu_1", str(exc), is_error=True))
            raise
        controller.on_tool_end(call, module.ToolResultPart("toolu_1", "{}"))
        return answer
    return types.SimpleNamespace(module=module, controller=controller, state=state, show=show, values=values,
                                 tmp=tmp_path, widgets=widgets)


def script(**more):
    return {"kind": "processing_script", "name": "buffered", "summary": "Buffers a layer", "code": SCRIPT, **more}


def test_a_broken_script_draws_no_card_and_says_the_line(chat):
    with pytest.raises(chat.module.ToolFailure, match="line 2"):
        chat.show(script(code="x = 1\ndef broken(:\n    pass\n"))
    assert chat.state.cards == []


def test_a_script_without_an_algorithm_draws_no_card(chat):
    with pytest.raises(chat.module.ToolFailure, match="QgsProcessingAlgorithm"):
        chat.show(script(code="print('hello')\n"))
    assert chat.state.cards == []


def test_code_longer_than_the_limit_draws_no_card(chat):
    with pytest.raises(chat.module.ToolFailure, match="at most"):
        chat.show(script(kind="pyqgis", code="x = 1\n" * 20_000))
    assert chat.state.cards == []


def test_a_processing_script_draws_an_installable_card(chat):
    answer = chat.show(script())
    assert answer == {"shown": True, "kind": "processing_script", "name": "buffered", "installable": True,
                      "note": "The card shows it with Install / Save as / Copy: do not repeat the code in your answer."}
    card, = chat.state.cards
    assert (card.title, card.kind, card.summary, card.code) == ("buffered", "processing_script", "Buffers a layer",
                                                                SCRIPT)
    assert card.install is not None
    assert chat.state.installs == []  # nothing runs before the click
    assert chat.controller._transcript[-1]["text"] == "Code: buffered (processing_script)"


def test_a_pyqgis_script_is_never_installable(chat):
    answer = chat.show(script(kind="pyqgis", code="print(iface.activeLayer())\n"))
    assert answer["installable"] is False
    assert chat.state.cards[0].install is None


def test_show_code_without_processing_is_not_installable(chat):
    chat.state.available = False
    answer = chat.show(script())
    assert answer["installable"] is False
    card, = chat.state.cards
    assert card.install is None and card.save is not None and card.copy is not None


def test_a_script_no_folder_of_processing_can_take_is_not_installable_and_says_why(chat):
    chat.state.no_target = "no scripts folder Processing reads can be written: /ro. Choose one in the Processing options"
    answer = chat.show(script())
    assert answer["installable"] is False and "no scripts folder" in answer["not_installable"]
    assert chat.state.cards[0].install is None


@pytest.mark.parametrize("name", ["CON", "nul", "Com1", "lpt9", "aux", "PRN"])
def test_a_name_windows_keeps_for_a_device_draws_no_card(chat, name):
    with pytest.raises(chat.module.ToolFailure, match="device on Windows"):
        chat.show(script(name=name))
    assert chat.state.cards == []


def test_a_card_that_cannot_be_drawn_shows_the_code_as_a_block_of_the_answer(chat):
    """The model was told the code is shown: when the card fails (an old Qt), the code is shown all the same."""
    def broken(*arguments):
        raise AttributeError("'QFont' object has no attribute 'setFamilies'")
    chat.controller.panel.add_code = broken
    chat.controller.panel.add_text.reset_mock()
    chat.show(script())
    shown = "".join(call.args[0] for call in chat.controller.panel.add_text.call_args_list)
    assert "```python\n" + SCRIPT.rstrip() + "\n```" in shown and "buffered" in shown
    assert chat.controller._transcript[-1]["text"] == shown
    assert chat.state.installs == []


def test_a_model_card_that_cannot_be_drawn_shows_its_definition(chat):
    def broken(*arguments):
        raise RuntimeError("no card")
    chat.controller.panel.add_code = broken
    chat.controller.panel.add_text.reset_mock()
    chat.show({"kind": "model", "name": "buffer_centroids", "summary": "Buffers", "definition": MODEL})
    shown = "".join(call.args[0] for call in chat.controller.panel.add_text.call_args_list)
    assert "```json\n" in shown and '"native:buffer"' in shown


def test_a_refused_model_draws_no_card(chat):
    chat.state.refused = "no Processing algorithm 'native:nothing': find_algorithms gives the ids"
    with pytest.raises(chat.module.ToolFailure, match="native:nothing"):
        chat.show({"kind": "model", "name": "buffer_centroids", "summary": "Buffers", "definition": MODEL})
    assert chat.state.cards == []


def test_a_model_draws_its_outline_and_installs_without_a_code_question(chat):
    chat.state.installed = Installed(str(chat.tmp / "models" / "buffer_centroids.model3"),
                                     ("model:buffer_centroids",), "")
    answer = chat.show({"kind": "model", "name": "buffer_centroids", "summary": "Buffers", "definition": MODEL})
    assert answer["installable"] is True
    card, = chat.state.cards
    assert card.code == ""
    assert card.outline == [("Inputs", ["INPUT"]), ("Steps", ["buffer: native:buffer"]), ("Outputs", ["RESULT"])]
    card.install()
    assert chat.state.asked == [] and chat.state.installs == [("model", False)]
    assert card.card.installed and not card.card.failed


def test_a_model_without_a_definition_draws_no_card(chat):
    with pytest.raises(chat.module.ToolFailure, match="definition"):
        chat.show({"kind": "model", "name": "buffer_centroids", "summary": "Buffers"})
    assert chat.state.cards == []


def test_install_asks_first_and_no_writes_nothing(chat):
    chat.show(script())
    chat.state.answers = [False]
    chat.state.cards[0].install()
    assert chat.state.installs == []
    asked, = chat.state.asked
    assert "written by the agent" in asked and "with your rights" in asked and SCRIPT in asked
    assert chat.controller._settings_outcomes == []


def test_install_over_an_existing_file_asks_and_no_keeps_it(chat):
    chat.show(script())
    chat.state.exists = True
    chat.state.answers = [True, False]  # the script: Yes; replace the file: No
    card = chat.state.cards[0]
    card.install()
    assert chat.state.installs == [("script", False)]
    assert "buffered.py" in chat.state.asked[1]
    assert card.card.installed == [] and card.card.failed == []
    assert chat.controller._settings_outcomes == []


def test_install_over_an_existing_file_replaces_it_on_yes(chat):
    chat.show(script())
    chat.state.exists = True
    chat.state.cards[0].install()
    assert chat.state.installs == [("script", False), ("script", True)]
    assert chat.state.cards[0].card.installed


def test_an_installed_script_is_told_to_the_model_next_request(chat):
    chat.state.installed = Installed(chat.state.installed.path, ("script:buffered",),
                                     "it writes a file output, which the agent cannot choose")
    chat.show(script())
    chat.controller.panel.add_note.reset_mock()
    card = chat.state.cards[0]
    card.install()
    assert card.card.installed == ["In the Processing toolbox: Vector / Buffered"]
    chat.controller.panel.add_note.assert_called_once_with("Installed: " + chat.state.installed.path)
    assert chat.controller._settings_outcomes == [
        "processing_script buffered installed by the user as script:buffered; run_algorithm would refuse it: it "
        "writes a file output, which the agent cannot choose"]


def test_a_runnable_install_says_nothing_of_refusal(chat):
    chat.show(script())
    chat.state.cards[0].install()
    assert chat.controller._settings_outcomes == [
        "processing_script buffered installed by the user as script:buffered"]


def test_the_card_installs_after_the_turn_ended(chat):
    """The click comes later: what Install needs is in its closure, not in the state of the turn."""
    chat.show(script())
    chat.show(script(kind="pyqgis", name="other", code="print(1)\n"))
    chat.controller._code_pending = None
    chat.state.cards[0].install()
    assert chat.state.installs == [("script", False)]
    assert SCRIPT in chat.state.asked[0]


class InstallError(ValueError):
    """As processing_install.InstallError: an English text, a reason and the values its sentence names."""

    def __init__(self, text, reason, **details):
        super().__init__(text)
        self.reason, self.details = reason, details


@pytest.mark.parametrize("failure, words", [
    (InstallError("did not load: buffered.py (SyntaxError at line 3); the file was removed", "did_not_load",
                  file="buffered.py", why="SyntaxError at line 3", restored=False),
     "Not installed: QGIS could not load buffered.py. QGIS said: SyntaxError at line 3 The file was removed."),
    (InstallError("did not load: buffered.py; the file was removed and the previous one put back", "did_not_load",
                  file="buffered.py", why="", restored=True),
     "Not installed: QGIS could not load buffered.py. The file was removed and the previous one put back."),
    (InstallError("did not load: buffered.py (an algorithm named 'buffered' is already in the toolbox, from "
                  "/s/mine.py); the file was removed", "name_taken", file="buffered.py", algorithm="buffered",
                  source="/s/mine.py", restored=False),
     "Not installed: an algorithm named buffered is already in the toolbox, from /s/mine.py. The file was removed."),
    (InstallError("no scripts folder Processing reads can be written: /ro", "no_folder", kind="processing_script",
                  folders=("/ro",)),
     "Not installed: no scripts folder read by Processing can be written. Choose one in the Processing options."),
    (InstallError("the Processing provider 'script' is not loaded", "provider_missing"),
     "Not installed: the Processing plugin is not loaded."),
    (ImportError("no processing"), "Not installed: the Processing plugin is not loaded."),
    (OSError(28, "No space left on device"), "Not installed: the file could not be written (No space left on device)."),
    (OSError("the model could not be written to /m/x.model3"),
     "Not installed: the file could not be written (the model could not be written to /m/x.model3)."),
    (ValueError("the code of a script is a text"), "Not installed: the code of a script is a text"),
])
def test_a_failed_install_is_said_on_the_card_in_the_users_words_and_not_told(chat, failure, words):
    """2026-12-01: the card showed the English text of the adapter; it says each failure through _tr now."""
    chat.show(script())
    chat.state.fails = failure
    card = chat.state.cards[0]
    card.install()
    assert card.card.failed == [words] and card.card.installed == []
    assert chat.controller._settings_outcomes == []


def test_the_words_of_a_failure_are_translated(chat, monkeypatch):
    seen = []
    monkeypatch.setattr(chat.module, "_tr", lambda text: seen.append(text) or "«" + text + "»")
    words = chat.module._install_failure_words(InstallError("x", "did_not_load", file="a.py", why="", restored=False))
    assert words == "«Not installed: QGIS could not load {}.» «The file was removed.»".replace("{}", "a.py")
    assert "Not installed: QGIS could not load {}." in seen


def test_save_as_writes_where_the_user_chose_and_remembers_the_folder(chat):
    chat.show(script())
    chat.state.cards[0].save()
    path = chat.tmp / "chosen" / "buffered.py"
    assert path.read_text(encoding="utf-8") == SCRIPT
    default, names = chat.state.folders[0]
    assert default == str(chat.tmp / "buffered.py") and "*.py" in names
    assert chat.values["FilterMate/agent/code_folder"] == str(chat.tmp / "chosen")
    chat.controller.panel.add_note.assert_called_with("Saved: buffered.py")
    chat.controller._outputs.show.assert_called_with(str(path))
    assert chat.state.installs == []


def test_save_as_of_a_model_writes_its_model3(chat):
    chat.show({"kind": "model", "name": "buffer_centroids", "summary": "Buffers", "definition": MODEL})
    chat.state.saved_as = str(chat.tmp / "chosen" / "buffer_centroids")
    chat.state.cards[0].save()
    assert (chat.tmp / "chosen" / "buffer_centroids.model3").read_text(encoding="utf-8").startswith("<!DOCTYPE model")
    assert "*.model3" in chat.state.folders[0][1]


def test_save_as_refuses_the_profile(chat):
    chat.show(script())
    profile = chat.tmp / "profiles" / "default" / "processing" / "scripts"
    profile.mkdir(parents=True)
    chat.state.saved_as = str(profile / "buffered.py")
    chat.state.cards[0].save()
    assert not (profile / "buffered.py").exists()
    chat.widgets.QMessageBox.warning.assert_called_once()
    assert "FilterMate/agent/code_folder" not in chat.values


@pytest.mark.parametrize("where", [(), ("sub", "deeper")])
def test_save_as_refuses_a_folder_processing_reads(chat, where):
    """Processing loads every script of its folders (subfolders included) at its next start: saved there, the code
    would run with no question and no record. Install is the way that asks."""
    scripts = chat.tmp / "my_scripts"
    target = scripts.joinpath(*where)
    target.mkdir(parents=True)
    chat.state.read = [scripts]
    chat.show(script())
    chat.state.saved_as = str(target / "buffered")
    chat.state.cards[0].save()
    assert not (target / "buffered.py").exists()
    chat.widgets.QMessageBox.warning.assert_called_once()
    assert "use Install, which asks first" in chat.widgets.QMessageBox.warning.call_args[0][2]
    assert "FilterMate/agent/code_folder" not in chat.values
    chat.controller._code_of_answer("save", "python", "print(1)\n")  # a code block of an answer neither
    assert not (target / "buffered.py").exists()  # the dialog answered the same folder; the suffix is .py
    assert chat.widgets.QMessageBox.warning.call_count == 2


def test_save_as_without_processing_writes_where_the_user_chose(chat):
    chat.state.read_fails = ImportError("no processing")
    chat.show(script())
    chat.state.cards[0].save()
    assert (chat.tmp / "chosen" / "buffered.py").read_text(encoding="utf-8") == SCRIPT


def test_save_as_refuses_when_the_folders_of_processing_cannot_be_read(chat):
    chat.state.read_fails = RuntimeError("wrapped C/C++ object has been deleted")
    chat.show(script())
    chat.state.cards[0].save()
    assert not (chat.tmp / "chosen" / "buffered.py").exists()
    chat.widgets.QMessageBox.warning.assert_called_once()


def test_save_as_cancelled_writes_nothing(chat):
    chat.show(script())
    chat.state.saved_as = ""
    chat.state.cards[0].save()
    assert not (chat.tmp / "chosen" / "buffered.py").exists() and chat.values == {}


def test_copy_puts_the_code_or_the_model3_on_the_clipboard(chat):
    chat.show(script())
    chat.show({"kind": "model", "name": "buffer_centroids", "summary": "Buffers", "definition": MODEL})
    chat.state.cards[0].copy()
    chat.state.cards[1].copy()
    assert chat.state.clipboard == [SCRIPT, "<!DOCTYPE model>\n<Option/>"]
    chat.controller.panel.set_status.assert_called_with("Copied")


def test_a_code_block_of_an_answer_copies_and_saves_but_never_installs(chat):
    assert chat.controller.panel.thread.on_code == chat.controller._code_of_answer
    chat.controller._code_of_answer("copy", "python", "print(1)\n")
    assert chat.state.clipboard == ["print(1)\n"]
    chat.state.saved_as = str(chat.tmp / "chosen" / "snippet")
    chat.controller._code_of_answer("save", "python", "print(1)\n")
    assert (chat.tmp / "chosen" / "snippet.py").read_text(encoding="utf-8") == "print(1)\n"
    assert "*.py" in chat.state.folders[0][1]
    chat.controller._code_of_answer("save", "text", "a\nb\nc\n")
    assert "*.txt" in chat.state.folders[1][1]
    assert chat.state.installs == [] and chat.state.asked == []


@pytest.mark.parametrize("posture", ["respond", "propose"])
def test_show_code_runs_at_every_level(chat, posture):
    chat.controller._policy.set_posture(posture)
    spec = next(tool for tool in chat.module.chat_tools() if tool.name == "show_code")
    assert chat.controller._policy.verdict(spec, script()) == chat.module.RUN


def test_the_card_shows_the_id_when_the_toolbox_does_not_know_it(chat):
    chat.state.toolbox = {}
    chat.show(script())
    card = chat.state.cards[0]
    card.install()
    assert card.card.installed == ["In the Processing toolbox: script:buffered"]
    assert chat.controller._settings_outcomes == [
        "processing_script buffered installed by the user as script:buffered"]


def test_a_second_click_while_install_waits_for_a_question_does_nothing(chat):
    """During a turn the question is a card of the thread in an event loop: Install can be clicked again."""
    chat.show(script())
    card = chat.state.cards[0]
    questions = []

    def ask_code(title, text, code):
        questions.append(text)
        card.install()  # the second click, while the first waits
        return True
    chat.controller._ask_code = ask_code
    card.install()
    assert len(questions) == 1 and chat.state.installs == [("script", False)]
    assert len(chat.controller._settings_outcomes) == 1
    card.install()  # once it ended, Install works again
    assert len(questions) == 2


@pytest.mark.parametrize("replace", [False, True])
def test_save_as_asks_before_replacing_a_file_of_the_name_with_its_suffix(chat, replace):
    """The user typed "buffered": the dialog asked nothing of buffered.py, which is there."""
    existing = chat.tmp / "chosen" / "buffered.py"
    existing.write_text("kept\n", encoding="utf-8")
    chat.show(script())
    chat.state.answers = [replace]
    chat.state.cards[0].save()
    assert "buffered.py" in chat.state.asked[-1]
    assert existing.read_text(encoding="utf-8") == (SCRIPT if replace else "kept\n")
    assert ("FilterMate/agent/code_folder" in chat.values) is replace


def test_save_as_with_the_suffix_typed_asks_nothing_more(chat):
    """The dialog itself asks about a name the user typed in full."""
    existing = chat.tmp / "chosen" / "buffered.py"
    existing.write_text("old\n", encoding="utf-8")
    chat.state.saved_as = str(existing)
    chat.show(script())
    chat.state.cards[0].save()
    assert chat.state.asked == [] and existing.read_text(encoding="utf-8") == SCRIPT
