# -*- coding: utf-8 -*-
"""Install a script or a model in the folders Processing reads (``adapters.public_api.processing_install``).

Same harness as test_processing_tools.py: the module loads for real under a synthetic package, QGIS stays mocked by
the root conftest. Processing is a set of stand-ins: a scripts provider that loads every ``.py`` of its folders and
reads the name of the algorithm from a line ``NAME = '...'`` of the file (``RAISE`` in a file makes it fail to load),
a models provider that loads every ``.model3``, and the settings of QGIS as a dict.
"""
import importlib
import os
import pathlib
import re
import sys
import types
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_processing_install_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".core.services", _ROOT / "core" / "services"),
                       (".adapters", _ROOT / "adapters"), (".adapters.public_api", _ROOT / "adapters" / "public_api"),
                       (".adapters.qgis", _ROOT / "adapters" / "qgis"),
                       (".adapters.qgis.coverage_layers", _ROOT / "adapters" / "qgis" / "coverage_layers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.public_api.processing_install")


install = _load()
_NAMED = re.compile(r"NAME = '([^']+)'")


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *arguments):
        for slot in list(self.slots):
            slot(*arguments)


class _Algorithm:
    def __init__(self, algorithm_id, name, children=(), source=""):
        self._id, self._name, self.children, self.source = algorithm_id, name, children, source

    def id(self):
        return self._id

    def name(self):
        return self._name

    def sourceFilePath(self):
        return self.source


class _Model(_Algorithm):
    """A model; a child given as a text is a step whose algorithm is missing from this QGIS."""

    def childAlgorithms(self):
        return {f"step{index}": SimpleNamespace(
                    isActive=lambda: True,
                    algorithm=lambda child=child: None if isinstance(child, str) else child,
                    algorithmId=lambda child=child: child if isinstance(child, str) else child.id())
                for index, child in enumerate(self.children)}


class _World:
    """Processing in a few lines: two providers that load from the folders, and the log of QGIS."""

    def __init__(self, tmp_path):
        self.scripts_default = tmp_path / "profile" / "scripts"
        self.models_default = tmp_path / "profile" / "models"
        self.scripts_default.mkdir(parents=True)
        self.models_default.mkdir(parents=True)
        self.scripts_setting, self.models_setting = None, None
        self.sources = {}  # ScriptUtils.scriptsRegistry: algorithm name -> file
        self.algorithms = {}
        self.refreshed = []
        self.log = _Signal()

    # ScriptUtils
    def scriptsFolders(self):
        return self.scripts_setting.split(";") if self.scripts_setting is not None else [str(self.scripts_default)]

    def defaultScriptsFolder(self):
        return str(self.scripts_default)

    def findAlgorithmSource(self, name):
        return self.sources.get(name)

    # ModelerUtils
    def modelsFolders(self):
        return self.models_setting.split(";") if self.models_setting is not None else [str(self.models_default)]

    def defaultModelsFolder(self):
        return str(self.models_default)

    def refresh(self, provider):
        self.refreshed.append(provider)
        for key in [key for key in self.algorithms if key.startswith(provider + ":")]:
            del self.algorithms[key]
        if provider == "script":
            folders = self.scriptsFolders() + [str(self.scripts_default)]
            for folder in dict.fromkeys(folders):
                for path in sorted(pathlib.Path(folder).glob("*.py")) if os.path.isdir(folder) else ():
                    text = path.read_text(encoding="utf-8")
                    if "RAISE" in text:
                        self.log.emit(f"Could not import script algorithm '{path.stem}' from '{path}'\nboom", "Processing", 2)
                        continue
                    found = _NAMED.search(text)
                    name = found.group(1) if found else path.stem
                    self.sources[name] = str(path)  # the last file of that name, as scriptsRegistry
                    loaded = _Algorithm(f"script:{name}", name)
                    namespace = {}
                    exec(compile("def processAlgorithm(): pass", str(path), "exec"), namespace)
                    loaded._func = namespace["processAlgorithm"]  # its code comes from that file, as with @alg
                    self.algorithms.setdefault(loaded.id(), loaded)  # the toolbox keeps the first one
        else:
            for folder in self.modelsFolders():
                for path in sorted(pathlib.Path(folder).glob("*.model3")) if os.path.isdir(folder) else ():
                    self.algorithms[f"model:{path.stem}"] = _Model(f"model:{path.stem}", path.stem, source=str(path))

    def provider(self, provider_id):
        world = self
        return SimpleNamespace(id=lambda: provider_id, refreshAlgorithms=lambda: world.refresh(provider_id),
                               algorithms=lambda: [alg for key, alg in world.algorithms.items()
                                                   if key.startswith(provider_id + ":")])


class _Settings:
    store = {}

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


@pytest.fixture
def world(tmp_path, monkeypatch):
    world = _World(tmp_path)
    processing = types.ModuleType("processing")
    script = types.ModuleType("processing.script")
    script_utils = types.ModuleType("processing.script.ScriptUtils")
    for name in ("scriptsFolders", "defaultScriptsFolder", "findAlgorithmSource"):
        setattr(script_utils, name, getattr(world, name))
    script.ScriptUtils = script_utils
    modeler = types.ModuleType("processing.modeler")
    modeler_utils = types.ModuleType("processing.modeler.ModelerUtils")
    modeler_utils.ModelerUtils = SimpleNamespace(modelsFolders=world.modelsFolders,
                                                 defaultModelsFolder=world.defaultModelsFolder)
    modeler.ModelerUtils = modeler_utils
    for name, module in (("processing", processing), ("processing.script", script),
                         ("processing.script.ScriptUtils", script_utils), ("processing.modeler", modeler),
                         ("processing.modeler.ModelerUtils", modeler_utils)):
        monkeypatch.setitem(sys.modules, name, module)
    registry = SimpleNamespace(
        providerById=lambda provider_id: world.provider(provider_id) if provider_id in ("script", "model") else None,
        algorithmById=lambda algorithm_id: world.algorithms.get(algorithm_id))
    monkeypatch.setattr(install.tools, "_registry", lambda: registry)
    monkeypatch.setattr(install.tools, "_why_not", lambda algorithm, ancestors=(): "")
    core = sys.modules["qgis.core"]
    _Settings.store = {}
    monkeypatch.setattr(core, "QgsSettings", _Settings, raising=False)
    monkeypatch.setattr(core, "QgsApplication", SimpleNamespace(messageLog=lambda: SimpleNamespace(
        messageReceived=world.log)), raising=False)
    # QGIS 3.x: no model folders in QgsProcessingUtils, ModelerUtils of the Processing plugin.
    monkeypatch.setattr(core, "QgsProcessingUtils", SimpleNamespace(), raising=False)
    return world


def _recorded():
    return list(_Settings.store.get(install.RECORD_KEY) or [])


SCRIPT = "NAME = 'count_points'\n"


def test_without_the_processing_plugin_nothing_is_available(world, monkeypatch):
    monkeypatch.setitem(sys.modules, "processing", None)
    monkeypatch.setitem(sys.modules, "processing.script", None)
    assert install.processing_available() is False
    assert install.is_agent_script("script:count_points") is False


def test_with_the_processing_plugin_it_is_available(world):
    assert install.processing_available() is True


def test_a_script_goes_to_the_first_folder_read_that_exists_and_can_be_written(world, tmp_path):
    readonly, chosen = tmp_path / "readonly", tmp_path / "mine"
    readonly.mkdir()
    chosen.mkdir()
    readonly.chmod(0o555)
    try:
        if os.access(readonly, os.W_OK):
            pytest.skip("this user writes in a read-only folder (root)")
        world.scripts_setting = ";".join([str(tmp_path / "missing"), "", str(readonly), str(chosen)])
        assert install.target_path("processing_script", "count_points") == str(chosen / "count_points.py")
    finally:
        readonly.chmod(0o755)


def test_a_script_goes_to_the_default_folder_when_no_folder_read_can_be_written(world, tmp_path):
    world.scripts_setting = str(tmp_path / "missing")
    assert install.target_path("processing_script", "count_points") == str(world.scripts_default / "count_points.py")


def test_a_model_goes_to_the_first_models_folder_read_that_exists(world, tmp_path):
    (tmp_path / "models").mkdir()
    world.models_setting = ";".join([str(tmp_path / "missing"), str(tmp_path / "models")])
    assert install.target_path("model", "buffered") == str(tmp_path / "models" / "buffered.model3")


def test_no_models_folder_read_can_be_written_refuses_install(world, tmp_path):
    # QGIS 3: once the setting is set, the models provider reads only its folders, never the default one.
    world.models_setting = str(tmp_path / "missing")
    with pytest.raises(install.InstallError, match="no models folder Processing reads can be written") as caught:
        install.target_path("model", "buffered")
    assert caught.value.reason == install.NO_FOLDER and caught.value.details["kind"] == "model"


def test_no_scripts_folder_read_can_be_written_refuses_install(world, tmp_path):
    world.scripts_setting = str(tmp_path / "missing")
    world.scripts_default.chmod(0o555)
    try:
        if os.access(world.scripts_default, os.W_OK):
            pytest.skip("this user writes in a read-only folder (root)")
        with pytest.raises(ValueError, match="no scripts folder Processing reads can be written"):
            install.target_path("processing_script", "count_points")
    finally:
        world.scripts_default.chmod(0o755)


def test_qgis_4_reads_the_model_folders_of_qgis_itself(world, tmp_path, monkeypatch):
    (tmp_path / "models4").mkdir()
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProcessingUtils", SimpleNamespace(
        modelFolders=lambda: [str(tmp_path / "models4")], defaultModelFolder=lambda: str(world.models_default)),
        raising=False)
    monkeypatch.setitem(sys.modules, "processing.modeler", None)  # QGIS 4.3: no Python modeler
    assert install.target_path("model", "buffered") == str(tmp_path / "models4" / "buffered.model3")


def test_qgis_4_makes_the_default_models_folder_of_a_new_profile(world, tmp_path, monkeypatch):
    fresh = tmp_path / "new_profile" / "models"  # QGIS 4 does not make it before a model is saved
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProcessingUtils", SimpleNamespace(
        modelFolders=lambda: [str(fresh)], defaultModelFolder=lambda: str(fresh)), raising=False)
    monkeypatch.setitem(sys.modules, "processing.modeler", None)
    monkeypatch.setattr(install, "build_model", lambda definition: _Built(definition["name"]))
    monkeypatch.setattr(world, "modelsFolders", lambda: [str(fresh)])
    installed = install.install_model({"name": "buffered"})
    assert installed.path == str(fresh / "buffered.model3") and os.path.isfile(installed.path)


@pytest.mark.parametrize("kind, name", [("processing_script", "1abc"), ("processing_script", "a b"),
                                        ("processing_script", "../up"), ("pyqgis", "fine"), ("model", ""),
                                        ("processing_script", "CON"), ("model", "nul"), ("processing_script", "Com1"),
                                        ("model", "LPT9"), ("processing_script", "aux"), ("processing_script", "prn")])
def test_a_bad_name_or_kind_is_refused(world, kind, name):
    with pytest.raises(ValueError):
        install.target_path(kind, name)


def test_a_script_is_installed_found_by_its_file_and_recorded(world):
    installed = install.install_script("count_points", "NAME = 'counted_otherwise'\n")
    path = str(world.scripts_default / "count_points.py")
    assert installed.path == path and installed.algorithm_ids == ("script:counted_otherwise",)
    assert installed.runnable == ""
    assert world.refreshed == ["script"]
    assert _recorded() == [path]
    assert install.is_agent_script("script:counted_otherwise") is True


def test_runnable_says_why_run_algorithm_would_refuse_it(world, monkeypatch):
    monkeypatch.setattr(install.tools, "_why_not", lambda algorithm, ancestors=(): "it makes no layer")
    assert install.install_script("count_points", SCRIPT).runnable == "it makes no layer"


def test_an_existing_file_is_not_replaced_without_asking(world):
    existing = world.scripts_default / "count_points.py"
    existing.write_text("NAME = 'mine'\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        install.install_script("count_points", SCRIPT)
    assert existing.read_text(encoding="utf-8") == "NAME = 'mine'\n"
    assert world.refreshed == [] and _recorded() == []


def test_replace_writes_over_the_existing_file(world):
    existing = world.scripts_default / "count_points.py"
    existing.write_text("NAME = 'mine'\n", encoding="utf-8")
    installed = install.install_script("count_points", SCRIPT, replace=True)
    assert existing.read_text(encoding="utf-8") == SCRIPT
    assert installed.algorithm_ids == ("script:count_points",)


def test_a_script_that_does_not_load_is_removed_and_says_why(world):
    with pytest.raises(install.InstallError, match="did not load.*boom") as caught:
        install.install_script("count_points", "RAISE\n")
    assert caught.value.reason == install.DID_NOT_LOAD
    assert caught.value.details["file"] == "count_points.py" and "boom" in caught.value.details["why"]
    assert caught.value.details["restored"] is False
    assert not (world.scripts_default / "count_points.py").exists()
    assert world.refreshed == ["script", "script"]  # once with it, once without it
    assert _recorded() == []


def test_a_script_raising_out_of_the_provider_says_why(world, monkeypatch):
    loading = world.refresh

    def raising(provider):
        # As in QGIS: the exception stops loadAlgorithms, so no script at all is listed.
        if any(path.read_text(encoding="utf-8").startswith("1 / 0") for path in world.scripts_default.glob("*.py")):
            world.refreshed.append(provider)
            world.algorithms = {key: value for key, value in world.algorithms.items() if not key.startswith("script:")}
            world.log.emit("Script folder /gone does not exist", "Processing", 1)  # said, but not the reason
            path = world.scripts_default / "count_points.py"
            try:
                exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {})  # the script's own code
            except ZeroDivisionError:
                sys.excepthook(*sys.exc_info())  # what SIP does with an exception of a Python virtual
            return
        loading(provider)
    monkeypatch.setattr(world, "refresh", raising)
    hook = sys.excepthook
    with pytest.raises(ValueError, match="did not load.*ZeroDivisionError at line 1"):
        install.install_script("count_points", "1 / 0\n")
    assert sys.excepthook is hook
    assert not (world.scripts_default / "count_points.py").exists()


def test_an_exception_raised_elsewhere_during_the_reload_reaches_the_hook_of_qgis(world, monkeypatch):
    shown = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, value, trace: shown.append(kind))
    loading = world.refresh

    def slot_of_another_plugin(provider):
        loading(provider)
        try:
            raise KeyError("not the script")
        except KeyError:
            sys.excepthook(*sys.exc_info())
    monkeypatch.setattr(world, "refresh", slot_of_another_plugin)
    installed = install.install_script("count_points", SCRIPT)
    assert installed.algorithm_ids == ("script:count_points",)
    assert shown == [KeyError]  # one reload, shown by QGIS, not taken as the reason


def test_a_failed_replace_puts_the_previous_file_back_and_keeps_it_recorded(world):
    existing = world.scripts_default / "count_points.py"
    existing.write_text("NAME = 'mine'\n", encoding="utf-8")
    with pytest.raises(install.InstallError, match="did not load") as caught:
        install.install_script("count_points", "RAISE\n", replace=True)
    assert caught.value.details["restored"] is True
    assert existing.read_text(encoding="utf-8") == "NAME = 'mine'\n"
    assert _recorded() == [str(existing)]  # the safe side: each run of the file put back is asked


def test_the_script_is_recorded_before_its_code_first_runs(world, monkeypatch):
    """A crash while the module loads: the file stays, and loads at the next start; it is the agent's already."""
    def crash(provider):
        assert _recorded() == [str(world.scripts_default / "count_points.py")]  # recorded before the load
        raise RuntimeError("QGIS went away while the script loaded")
    monkeypatch.setattr(world, "refresh", crash)
    with pytest.raises(RuntimeError):
        install.install_script("count_points", SCRIPT)
    assert (world.scripts_default / "count_points.py").exists()
    assert install._recorded() == [str(world.scripts_default / "count_points.py")]


def test_a_script_that_cannot_be_removed_after_a_failed_load_stays_recorded(world, monkeypatch):
    """Locked on Windows: the removal fails, the file loads at the next start, and each run of it is asked."""
    def locked(path, previous):
        raise PermissionError(f"the file is used by another process: {path}")
    monkeypatch.setattr(install, "_undo", locked)
    with pytest.raises(PermissionError):
        install.install_script("count_points", "RAISE\n")
    assert (world.scripts_default / "count_points.py").exists()
    assert install._recorded() == [str(world.scripts_default / "count_points.py")]


def test_a_script_whose_folder_is_out_of_reach_stays_recorded(world, tmp_path):
    """A network share offline, a removable drive taken out: the file may come back with it, still the agent's."""
    offline = str(tmp_path / "share" / "scripts" / "count_points.py")  # its folder is not there now
    _Settings.store[install.RECORD_KEY] = [offline]
    assert install._recorded() == [offline]
    assert _recorded() == [offline]


def test_a_name_already_in_the_toolbox_from_another_file_is_not_installed(world):
    other = world.scripts_default / "a_theirs.py"
    other.write_text("NAME = 'count'\n", encoding="utf-8")
    world.refresh("script")
    world.refreshed.clear()
    with pytest.raises(install.InstallError, match="did not load.*already.*a_theirs.py") as caught:
        install.install_script("z_mine", "NAME = 'count'\n")
    assert caught.value.reason == install.NAME_TAKEN
    assert caught.value.details["algorithm"] == "count" and caught.value.details["source"] == str(other)
    assert not (world.scripts_default / "z_mine.py").exists()
    assert world.sources["count"] == str(other)  # the reload without it gives the toolbox back to theirs
    assert _recorded() == []


def test_a_gone_file_is_forgotten(world):
    installed = install.install_script("count_points", SCRIPT)
    os.remove(installed.path)
    assert install.is_agent_script("script:count_points") is False
    assert _recorded() == []


def test_a_check_that_cannot_complete_raises_once_a_script_of_the_agent_is_recorded(world, monkeypatch):
    """Fail closed: Processing gone half way (the scripts of ScriptUtils, the registry) never reads as "not the
    agent's" while a script of the agent may be loaded; the policy then asks, the REST API refuses."""
    install.install_script("count_points", SCRIPT)
    monkeypatch.setitem(sys.modules, "processing", None)
    monkeypatch.setitem(sys.modules, "processing.script", None)
    with pytest.raises(ImportError):
        install.is_agent_script("script:count_points")
    monkeypatch.setattr(install.tools, "_registry", lambda: (_ for _ in ()).throw(ImportError("no registry")))
    with pytest.raises(ImportError):
        install.is_agent_script("native:buffer")


def test_with_no_script_recorded_nothing_is_the_agents_even_unchecked(world, monkeypatch):
    monkeypatch.setattr(install.tools, "_registry", lambda: (_ for _ in ()).throw(ImportError("no registry")))
    assert install.is_agent_script("script:count_points") is False


def test_a_script_of_the_user_is_not_one_of_the_agent(world):
    install.install_script("count_points", SCRIPT)  # a script of the agent is recorded: the files are compared
    (world.scripts_default / "theirs.py").write_text("NAME = 'theirs'\n", encoding="utf-8")
    world.refresh("script")
    assert install.is_agent_script("script:theirs") is False
    assert install.is_agent_script("script:unknown") is False
    assert install.is_agent_script("") is False


def test_a_copy_of_the_agents_script_loaded_after_it_does_not_hide_it(world):
    # The toolbox runs the first file of a name; the registry of ScriptUtils names the last one.
    installed = install.install_script("a_agent", SCRIPT)
    (world.scripts_default / "b_copy.py").write_text(SCRIPT, encoding="utf-8")
    world.refresh("script")
    assert world.sources["count_points"] == str(world.scripts_default / "b_copy.py")
    assert installed.path == str(world.scripts_default / "a_agent.py")
    assert install.is_agent_script("script:count_points") is True


def test_a_script_edited_by_the_user_stays_one_of_the_agent(world):
    installed = install.install_script("count_points", SCRIPT)
    pathlib.Path(installed.path).write_text(SCRIPT + "# edited\n", encoding="utf-8")
    assert install.is_agent_script("script:count_points") is True


def test_a_model_with_a_step_the_agent_wrote_is_one_of_the_agent(world):
    install.install_script("count_points", SCRIPT)
    script = world.algorithms["script:count_points"]
    native = _Algorithm("native:buffer", "buffer")
    world.algorithms["model:wraps"] = _Model("model:wraps", "wraps", children=(native, script))
    world.algorithms["model:outer"] = _Model("model:outer", "outer", children=(world.algorithms["model:wraps"],))
    world.algorithms["model:plain"] = _Model("model:plain", "plain", children=(native,))
    assert install.is_agent_script("model:wraps") is True
    assert install.is_agent_script("model:outer") is True
    assert install.is_agent_script("model:plain") is False


def test_models_nested_too_deep_are_counted_as_the_agents(world):
    install.install_script("count_points", SCRIPT)  # with none recorded, nothing is the agent's
    native = _Algorithm("native:buffer", "buffer")
    model = _Model("model:m0", "m0", children=(native,))
    for depth in range(1, install.tools._MAX_MODEL_DEPTH + 2):
        model = _Model(f"model:m{depth}", f"m{depth}", children=(model,))
    world.algorithms[model.id()] = model
    assert install.is_agent_script(model.id()) is True


class _Built:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name

    def toFile(self, path):
        pathlib.Path(path).write_text(f"<!DOCTYPE model>\n<model name='{self._name}'/>\n", encoding="utf-8")
        return True


def test_a_model_is_written_reloaded_found_and_not_recorded(world, monkeypatch):
    monkeypatch.setattr(install, "build_model", lambda definition: _Built(definition["name"]))
    installed = install.install_model({"name": "buffered"})
    assert installed.path == str(world.models_default / "buffered.model3")
    assert installed.algorithm_ids == ("model:buffered",)
    assert world.refreshed == ["model"]
    assert _recorded() == []


def test_a_model_is_not_replaced_without_asking(world, monkeypatch):
    monkeypatch.setattr(install, "build_model", lambda definition: _Built(definition["name"]))
    existing = world.models_default / "buffered.model3"
    existing.write_text("theirs", encoding="utf-8")
    with pytest.raises(FileExistsError):
        install.install_model({"name": "buffered"})
    assert existing.read_text(encoding="utf-8") == "theirs"


def test_a_model_that_does_not_load_is_removed(world, monkeypatch):
    monkeypatch.setattr(install, "build_model", lambda definition: _Built(definition["name"]))
    monkeypatch.setattr(world, "refresh", lambda provider: world.refreshed.append(provider))
    with pytest.raises(ValueError, match="did not load"):
        install.install_model({"name": "buffered"})
    assert not (world.models_default / "buffered.model3").exists()


def test_an_invalid_model_writes_nothing(world, monkeypatch):
    def refused(definition):
        raise ValueError("a model needs 1 to 30 steps")
    monkeypatch.setattr(install, "build_model", refused)
    with pytest.raises(ValueError, match="1 to 30 steps"):
        install.install_model({"name": "buffered"})
    assert list(world.models_default.iterdir()) == [] and world.refreshed == []


def test_model_text_is_the_file_install_writes(world, monkeypatch):
    monkeypatch.setattr(install, "build_model", lambda definition: _Built(definition["name"]))
    assert install.model_text({"name": "buffered"}) == "<!DOCTYPE model>\n<model name='buffered'/>\n"
    assert list(world.models_default.iterdir()) == []


def test_model_text_says_a_file_it_could_not_write(world, monkeypatch):
    built = _Built("buffered")
    built.toFile = lambda path: False
    monkeypatch.setattr(install, "build_model", lambda definition: built)
    with pytest.raises(OSError, match="could not be written"):
        install.model_text({"name": "buffered"})


@pytest.mark.parametrize("parts, read", [
    (("scripts", "mine.py"), True), (("scripts", "sub", "deeper", "mine.py"), True), (("scripts", "MINE.PY"), True),
    (("scripts", "notes.txt"), False), (("scripts", "mine.model3"), False), (("models", "chain.model3"), True),
    (("models", "sub", "chain.model3"), True), (("models", "mine.py"), False), (("elsewhere", "mine.py"), False),
    (("scripts_old", "mine.py"), False)])
def test_read_by_processing_says_what_processing_would_load_unasked(world, tmp_path, parts, read):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "models").mkdir()
    world.scripts_setting = ";".join([str(tmp_path / "missing"), "", str(tmp_path / "scripts")])
    world.models_setting = str(tmp_path / "models")
    assert install.read_by_processing(str(tmp_path.joinpath(*parts))) is read


def test_read_by_processing_reads_the_default_scripts_folder_and_links(world, tmp_path):
    assert install.read_by_processing(str(world.scripts_default / "mine.py")) is True
    link = tmp_path / "link"
    link.symlink_to(world.scripts_default, target_is_directory=True)
    assert install.read_by_processing(str(link / "mine.py")) is True


def test_read_by_processing_without_processing_reads_the_options_kept_in_the_settings(world, monkeypatch, tmp_path):
    """2026-12-01: with the plugin turned off, its folders are those it will read once it starts."""
    monkeypatch.setitem(sys.modules, "processing", None)
    monkeypatch.setitem(sys.modules, "processing.script", None)
    monkeypatch.setitem(sys.modules, "processing.modeler", None)
    monkeypatch.setitem(sys.modules, "processing.modeler.ModelerUtils", None)
    (tmp_path / "team" / "sub").mkdir(parents=True)
    _Settings.store["Processing/Configuration/SCRIPTS_FOLDERS"] = str(tmp_path / "missing") + ";" + str(tmp_path / "team")
    _Settings.store["Processing/Configuration/MODELS_FOLDER"] = str(tmp_path / "chains")
    assert install.read_by_processing(str(tmp_path / "team" / "sub" / "mine.py")) is True
    assert install.read_by_processing(str(tmp_path / "chains" / "a.model3")) is True
    assert install.read_by_processing(str(tmp_path / "elsewhere" / "mine.py")) is False
    assert install.read_by_processing(str(tmp_path / "team" / "notes.txt")) is False


def test_read_by_processing_before_processing_read_its_options_still_sees_them(world, tmp_path):
    """The plugin not started yet: ScriptUtils gives only its default folder; the settings name the others."""
    (tmp_path / "team").mkdir()
    _Settings.store["Processing/Configuration/SCRIPTS_FOLDERS"] = [str(tmp_path / "team")]  # a list, as QSettings may
    assert install.read_by_processing(str(tmp_path / "team" / "mine.py")) is True


def test_read_by_processing_reads_the_default_folders_of_the_profile(world, monkeypatch, tmp_path):
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsApplication", SimpleNamespace(
        messageLog=core.QgsApplication.messageLog, qgisSettingsDirPath=lambda: str(tmp_path / "profile2")),
        raising=False)
    monkeypatch.setitem(sys.modules, "processing", None)
    monkeypatch.setitem(sys.modules, "processing.script", None)
    monkeypatch.setitem(sys.modules, "processing.modeler", None)
    monkeypatch.setitem(sys.modules, "processing.modeler.ModelerUtils", None)
    assert install.read_by_processing(str(tmp_path / "profile2" / "processing" / "scripts" / "mine.py")) is True
    assert install.read_by_processing(str(tmp_path / "profile2" / "processing" / "models" / "m.model3")) is True


def test_read_by_processing_that_cannot_read_anything_raises(world, monkeypatch):
    """Processing half loaded and the settings unreadable: the caller refuses (agent_chat_controller)."""
    monkeypatch.setattr(install, "_folders", lambda kind: (_ for _ in ()).throw(RuntimeError("half loaded")))
    with pytest.raises(RuntimeError):
        install.read_by_processing("/somewhere/mine.py")


def test_a_model_step_whose_algorithm_is_missing_is_counted_as_the_agents(world):
    install.install_script("count_points", SCRIPT)  # with none recorded, nothing is the agent's
    world.algorithms["model:lost"] = _Model("model:lost", "lost", children=("script:gone",))
    assert install.is_agent_script("model:lost") is True
    os.remove(str(world.scripts_default / "count_points.py"))  # the record forgets it: no script of the agent left
    assert install.is_agent_script("model:lost") is False


def test_a_cycle_of_models_is_counted_as_the_agents(world):
    install.install_script("count_points", SCRIPT)  # with none recorded, nothing is the agent's
    first = _Model("model:first", "first")
    second = _Model("model:second", "second", children=(first,))
    first.children = (second,)
    world.algorithms[first.id()] = first
    assert install.is_agent_script(first.id()) is True
