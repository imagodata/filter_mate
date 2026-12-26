# -*- coding: utf-8 -*-
"""Real QGIS: the algorithms of FilterMate wait for an account of FilterMate Cloud in the published plugin.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_account_lock.py

The provider is registered as the plugin registers it, as in the copy published (``served.CLOUD_ONLY``): signed out, no
algorithm runs, by processing.run, by a step of a shipped model or in the list of the agent, and no layer is changed;
signed in (the reference of the session in the settings, no key read, no network), the same calls run. With ``REPOSITORY``
as argument: the copy of the repository, where nothing is asked for and the search by class is listed.
"""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import types
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = tempfile.mkdtemp(prefix="fm_lock_")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.environ["QGIS_AUTH_DB_DIR_PATH"] = HOME
os.environ.setdefault("FILTERMATE_LOG_DIR", HOME)
import faulthandler  # noqa: E402
faulthandler.enable()

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProcessingContext,  # noqa: E402
                       QgsProcessingException, QgsProcessingFeedback, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import Qt, QTimer  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QMessageBox, QPushButton  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "fm_account_lock_check"
PUBLISHED = "REPOSITORY" not in sys.argv[1:]
WORDS = "FilterMate Cloud account"
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" -- {detail}" if detail != "" and not condition else ""), flush=True)
    if not condition:
        failures.append(name)


for part in ("", "core", "core.agent", "core.domain", "core.ports", "infrastructure", "adapters", "adapters.agent",
             "adapters.public_api", "adapters.qgis", "adapters.qgis.coverage_layers", "processing", "processing.algorithms", "ui",
             "ui.controllers", "ui.widgets"):
    module = types.ModuleType(PACKAGE + ("." + part if part else ""))
    module.__path__ = [str(ROOT / part.replace(".", "/"))]
    sys.modules[module.__name__] = module

app = QgsApplication([], False)
app.initQgis()
sys.path.insert(0, "/usr/share/qgis/python/plugins")
from processing.core.Processing import Processing  # noqa: E402
import processing  # noqa: E402
Processing.initialize()
print(f"QGIS {Qgis.QGIS_VERSION}, {'published plugin' if PUBLISHED else 'repository'}", flush=True)


def load(name):
    return importlib.import_module(PACKAGE + "." + name)


served = load("core.agent.served")
if PUBLISHED:  # what core/agent/served_sizes.json says of the copy published
    served.CLOUD_ONLY, served.CLASS_DETECTION = True, False
settings = load("adapters.agent.settings")
provider = load("processing.provider").FilterMateProcessingProvider()
registry = QgsApplication.processingRegistry()
registry.addProvider(provider)
mine = {algorithm.name(): algorithm for algorithm in provider.algorithms()}
models = {path.stem for path in (ROOT / "processing" / "models").glob("*.model3")}
algorithms = {name: each for name, each in mine.items() if name not in models}

points = QgsVectorLayer("Point?crs=EPSG:2154&field=n:integer", "points", "memory")
rows = []
for number in range(4):
    row = QgsFeature(points.fields())
    row.setAttribute("n", number)
    row.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(number, number)))
    rows.append(row)
points.dataProvider().addFeatures(rows)
path = os.path.join(HOME, "points.gpkg")
processing.run("native:savefeatures", {"INPUT": points, "OUTPUT": path})
layer = QgsVectorLayer(path, "points", "ogr")
QgsProject.instance().addMapLayer(layer)


def run(name, parameters):
    """The layers it says it handled, or the words of its refusal."""
    try:
        return processing.run("filtermate:" + name, parameters)
    except QgsProcessingException as exc:
        return str(exc)


def ask(expression="n > 1"):
    return run("batch_filter", {"INPUT_LAYERS": [layer], "EXPRESSION": expression})


class Heard(QgsProcessingFeedback):
    def __init__(self):
        super().__init__(False)
        self.errors = []

    def reportError(self, error, fatalError=False):
        self.errors.append(error)


def step_of_a_model():
    """A shipped model: its first step is an algorithm of FilterMate. (it ran, what it said)."""
    context, heard = QgsProcessingContext(), Heard()
    context.setProject(QgsProject.instance())
    model = registry.createAlgorithmById("filtermate:extraction_par_emprise")
    values = {definition.name(): layer.id() if "Layer" in type(definition).__name__ or "Source" in type(definition).__name__
              else [layer.id()] for definition in model.parameterDefinitions()
              if definition.type() in ("source", "vector", "multilayer")}
    values["dossier_de_sortie"] = os.path.join(HOME, "out")
    _results, ran = model.run(values, context, heard)
    return ran, " ".join(heard.errors)


def catalogue(name):
    """What the agent is told of the algorithm: "" when it may run it."""
    return load("adapters.public_api.processing_tools")._why_not(registry.algorithmById("filtermate:" + name))


index = load("adapters.public_api.processing_catalogue").ProcessingCatalogue(registry, QgsProject.instance())
library = load("ui.controllers.agent_library")
details = load("ui.controllers.agent_processing")


def listed():
    """The state of the NDVI in the list of Processing, kept from one look to the next."""
    return [row["status"] for row in index.search("ndvi", provider="filtermate", check=True)["algorithms"]]


def treatment():
    """What the library shows of the NDVI: (its button, how the choice ends, whether its state says the account)."""
    dialog = library.LibraryDialog(types.SimpleNamespace(panel=QMainWindow(), _memory_generation=1))
    row = next(row for row in range(dialog.rows.count())
               if (((dialog.rows.item(row).data(Qt.ItemDataRole.UserRole) or ({}, ""))[0] or {}).get("recipe") or {}
                   ).get("algorithm") == "filtermate:ndvi")
    dialog.rows.setCurrentRow(row)
    with patch.object(library, "_parameters", return_value=None):  # the window that asks for the bands
        dialog._choose_recipe()
    found = dialog.recipe.text(), dialog.chosen, WORDS in dialog.details.toPlainText()
    dialog.deleteLater()
    return found


def run_again():
    """« Run again with other inputs » in the details of a run, opened from the menu of a layer: (warned, reviewed)."""
    warned, reviewed = [], []

    def click():
        button = next(button for button in QApplication.activeModalWidget().findChildren(QPushButton)
                      if button.text() == "Run again with other inputs")
        button.click()
    QTimer.singleShot(0, click)
    chat = types.SimpleNamespace(_memory_generation=1)
    with patch.object(load("adapters.agent.processing_trace"), "find", return_value={"status": "failed"}), \
            patch.object(details, "_trace_text", return_value=""), patch.object(details, "_replay_plan", return_value={}), \
            patch.object(details, "_review", lambda *args: reviewed.append(args)), \
            patch.object(QMessageBox, "warning", lambda parent, title, text: warned.append(text)):
        details.open_trace(None, "run", lambda: chat)
    return warned, reviewed


check("the shipped models are listed", models <= set(mine), str(sorted(mine)))
check("the search by class is listed in the repository alone", ("detect_classes" in mine) is not PUBLISHED, str(sorted(mine)))
check("the others are all there", len(algorithms) == (12 if PUBLISHED else 13), str(sorted(algorithms)))
readiness = load("adapters.qgis.coverage_layers.class_detection").panel_readiness()
if PUBLISHED:
    check("the dock offers no search by class", readiness == (False, 0), str(readiness))
    said = {name: registry.createAlgorithmById("filtermate:" + name).canExecute() for name in algorithms}
    check("signed out, none can run, and each says why",
          all(answer[0] is False and WORDS in answer[1] for answer in said.values()), str(said))
    answer = ask()
    check("processing.run is refused with the same words", isinstance(answer, str) and WORDS in answer, str(answer))
    check("no layer was filtered", layer.subsetString() == "" and layer.featureCount() == 4, layer.subsetString())
    ran, words = step_of_a_model()
    check("a shipped model stops at its first step", ran is False and WORDS in words, f"{ran} {words}")
    check("the agent reads the same reason", WORDS in catalogue("ndvi"), catalogue("ndvi"))
    check("the list of Processing says it cannot run", listed() == ["unavailable"], str(listed()))
    check("the library keeps its button, and leads to the account",
          treatment() == ("Prepare treatment", ("account", None), True), str(treatment()))
    warned, reviewed = run_again()
    check("the details of a run say it where the click was", len(warned) == 1 and WORDS in warned[0] and not reviewed,
          f"{warned} {reviewed}")
    check("the algorithms of QGIS are free",
          processing.run("native:centroids", {"INPUT": layer, "OUTPUT": "memory:"})["OUTPUT"].featureCount() == 4)
    origin = settings.load_settings().target
    settings.set_cloud_ref(origin, "abc1234")
check("they can run", all(registry.createAlgorithmById("filtermate:" + name).canExecute() == (True, "") for name in algorithms))
answer = ask()
check("a filter runs", not isinstance(answer, str) and layer.featureCount() == 2, str(answer))
ran, words = step_of_a_model()
check("a model is no longer stopped by the account", WORDS not in words, words)
check("the agent may run them", catalogue("ndvi") == "", catalogue("ndvi"))
check("the list read before says it at once", listed() == ["eligible"], str(listed()))
check("the library prepares the treatment", treatment() == ("Prepare treatment", None, False), str(treatment()))
warned, reviewed = run_again()
check("a run opens again", not warned and len(reviewed) == 1, f"{warned} {reviewed}")
if PUBLISHED:
    settings.set_cloud_ref(origin, "")  # what Disconnect does
    answer = ask("n > 2")
    check("signed out again, refused again", isinstance(answer, str) and WORDS in answer and layer.featureCount() == 2, str(answer))
    check("and the list says it", listed() == ["unavailable"], str(listed()))

index.close()
registry.removeProvider(provider)
print(f"{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
